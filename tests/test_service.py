from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from fantareal_auto_saga.service import AutoSagaService, RpcFailure, run


@pytest.fixture
def initialized_service(tmp_path: Path) -> tuple[AutoSagaService, dict[str, object]]:
    params: dict[str, object] = {
        "permissions": ["storage.settings", "storage.data"],
        "storage": {
            "paths": {
                "settings": str(tmp_path / "settings"),
                "data": str(tmp_path / "data"),
            }
        },
    }
    service = AutoSagaService()
    service.initialize(params)
    return service, params


def chat_context() -> dict[str, object]:
    return {
        "activeCard": {
            "cardUid": "card-ada",
            "name": "Ada",
            "description": "一位谨慎的调查员",
            "personality": "冷静、好奇",
            "scenario": "雨夜车站",
            "tags": ["推理"],
        },
        "recentMessages": [
            {"id": "m1", "role": "user", "content": "我保持沉默。"},
            {"id": "m2", "role": "assistant", "content": "列车缓缓停下。"},
        ],
    }


def valid_generation() -> str:
    return json.dumps(
        {
            "narration": "站台尽头传来金属摩擦声，Ada 注意到时刻表上的一行字正在褪色。",
            "event": "异常时刻表引起了 Ada 的注意。",
            "choices": [
                {"label": "走近检查时刻表"},
                {"label": "先观察站台上的其他人"},
                {"label": "低声询问 Ada 的判断"},
            ],
        },
        ensure_ascii=False,
    )


def test_initialize_creates_namespaced_state(
    initialized_service: tuple[AutoSagaService, dict[str, object]],
) -> None:
    service, _ = initialized_service

    state = service.get_state()

    assert state["schemaVersion"] == 1
    assert state["turn"] == 0
    assert service.settings_path.is_file()
    assert service.state_path.is_file()


def test_prepare_advance_uses_context_without_persisting_card_body(
    initialized_service: tuple[AutoSagaService, dict[str, object]],
) -> None:
    service, _ = initialized_service

    prepared = service.prepare_advance(chat_context())
    persisted = service.state_path.read_text(encoding="utf-8")

    assert prepared["request"]["purpose"] == "auto-saga.advance"
    assert prepared["request"]["responseFormat"] == "json_object"
    assert "雨夜车站" in prepared["request"]["messages"][1]["content"]
    assert prepared["state"]["session"]["cardUid"] == "card-ada"
    assert "一位谨慎的调查员" not in persisted
    assert "列车缓缓停下" not in persisted


@pytest.mark.parametrize("content", ["not-json", "{}", '{"narration":"only"}'])
def test_accept_generation_rejects_invalid_model_output(
    initialized_service: tuple[AutoSagaService, dict[str, object]], content: str
) -> None:
    service, _ = initialized_service
    service.prepare_advance(chat_context())

    with pytest.raises(RpcFailure, match="模型"):
        service.accept_generation(content)


def test_generation_choice_round_trip(
    initialized_service: tuple[AutoSagaService, dict[str, object]],
) -> None:
    service, _ = initialized_service
    service.prepare_advance(chat_context())

    accepted = service.accept_generation(valid_generation())
    action = accepted["action"]
    selected = action["choices"][1]
    state = service.record_choice(
        {"status": "selected", "choiceId": selected["id"], "label": selected["label"]}
    )

    assert action["kind"] == "auto-saga.choice"
    assert len(action["choices"]) == 3
    assert state["turn"] == 1
    assert state["lastChoice"]["status"] == "selected"
    assert state["lastChoice"]["choiceId"] == "turn-1-option-2"
    assert state["history"][-1]["role"] == "choice"


def test_record_choice_rejects_mismatched_completion(
    initialized_service: tuple[AutoSagaService, dict[str, object]],
) -> None:
    service, _ = initialized_service
    service.prepare_advance(chat_context())
    service.accept_generation(valid_generation())

    with pytest.raises(RpcFailure, match="does not match"):
        service.record_choice(
            {"status": "selected", "choiceId": "other", "label": "伪造选项"}
        )


def test_stdio_jsonrpc_smoke(tmp_path: Path) -> None:
    params = {
        "permissions": ["storage.settings", "storage.data"],
        "storage": {
            "paths": {
                "settings": str(tmp_path / "settings"),
                "data": str(tmp_path / "data"),
            }
        },
    }
    input_stream = io.StringIO(
        "\n".join(
            [
                json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "method": "extension.initialize", "params": params}
                ),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "autoSaga.getState"}),
                json.dumps({"jsonrpc": "2.0", "id": 3, "method": "extension.shutdown"}),
            ]
        )
    )
    output_stream = io.StringIO()

    assert run(input_stream, output_stream) == 0
    responses = [json.loads(line) for line in output_stream.getvalue().splitlines()]
    assert responses[0]["result"]["extensionId"] == "com.fantareal.auto-saga"
    assert responses[1]["result"]["state"]["schemaVersion"] == 1
    assert responses[2]["result"]["stopping"] is True
