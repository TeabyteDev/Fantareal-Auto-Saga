from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO
from uuid import uuid4

EXTENSION_ID = "com.fantareal.auto-saga"
SCHEMA_VERSION = 1
MAX_EVENTS = 50
MAX_HISTORY = 120
ALLOWED_CANCEL_REASONS = {
    "user_cancelled",
    "replaced",
    "context_changed",
    "session_changed",
}
DEFAULT_SETTINGS = {
    "observerMode": False,
    "autoInteract": False,
    "messageLimit": 20,
    "temperature": 0.85,
    "maxOutputTokens": 2048,
}


class RpcFailure(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class StorageLayout:
    settings: Path
    data: Path

    @classmethod
    def from_initialize(cls, params: dict[str, Any]) -> StorageLayout:
        storage = params.get("storage")
        paths = storage.get("paths") if isinstance(storage, dict) else None
        if not isinstance(paths, dict):
            raise RpcFailure(-32602, "extension.initialize storage is invalid")
        values: dict[str, Path] = {}
        for name in ("settings", "data"):
            raw = paths.get(name)
            if not isinstance(raw, str) or not raw:
                raise RpcFailure(-32003, f"storage.{name} permission is required")
            values[name] = Path(raw).resolve()
        layout = cls(**values)
        layout.settings.mkdir(parents=True, exist_ok=True)
        layout.data.mkdir(parents=True, exist_ok=True)
        return layout


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def json_copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def clamp_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return default


def clamp_float(value: Any, minimum: float, maximum: float, default: float) -> float:
    try:
        return max(minimum, min(maximum, float(value)))
    except (TypeError, ValueError):
        return default


def clean_text(value: Any, limit: int) -> str:
    return str(value or "").replace("\x00", "").strip()[:limit]


def atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return json_copy(default)


def sanitize_settings(raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    return {
        "observerMode": bool(source.get("observerMode", DEFAULT_SETTINGS["observerMode"])),
        "autoInteract": bool(source.get("autoInteract", DEFAULT_SETTINGS["autoInteract"])),
        "messageLimit": clamp_int(
            source.get("messageLimit"), 6, 40, DEFAULT_SETTINGS["messageLimit"]
        ),
        "temperature": clamp_float(
            source.get("temperature"), 0.0, 2.0, DEFAULT_SETTINGS["temperature"]
        ),
        "maxOutputTokens": clamp_int(
            source.get("maxOutputTokens"), 512, 4096, DEFAULT_SETTINGS["maxOutputTokens"]
        ),
    }


def empty_state() -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "session": {
            "id": "",
            "cardUid": "",
            "cardName": "",
            "startedAt": "",
        },
        "turn": 0,
        "events": [],
        "lastChoice": None,
        "history": [],
    }


def sanitize_choice(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    status = clean_text(raw.get("status"), 24)
    if status not in {"pending", "selected", "cancelled"}:
        return None
    result: dict[str, Any] = {
        "status": status,
        "turn": clamp_int(raw.get("turn"), 0, 1_000_000, 0),
        "at": clean_text(raw.get("at"), 40),
    }
    if status == "pending":
        choices = []
        for item in raw.get("choices", []) if isinstance(raw.get("choices"), list) else []:
            if not isinstance(item, dict):
                continue
            choice_id = clean_text(item.get("id"), 80)
            label = clean_text(item.get("label"), 160)
            if re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", choice_id) and label:
                choices.append({"id": choice_id, "label": label})
        if len(choices) != 3:
            return None
        result["choices"] = choices
    elif status == "selected":
        result["choiceId"] = clean_text(raw.get("choiceId"), 80)
        result["label"] = clean_text(raw.get("label"), 160)
        if not result["choiceId"] or not result["label"]:
            return None
    else:
        reason = clean_text(raw.get("reason"), 40)
        if reason not in ALLOWED_CANCEL_REASONS:
            return None
        result["reason"] = reason
    return result


def sanitize_state(raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    session_raw = source.get("session") if isinstance(source.get("session"), dict) else {}
    events = [clean_text(item, 240) for item in source.get("events", []) if clean_text(item, 240)]
    history = []
    for item in source.get("history", []) if isinstance(source.get("history"), list) else []:
        if not isinstance(item, dict):
            continue
        role = clean_text(item.get("role"), 24)
        text = clean_text(item.get("text"), 3000)
        if role not in {"gm", "choice", "system"} or not text:
            continue
        history.append(
            {
                "turn": clamp_int(item.get("turn"), 0, 1_000_000, 0),
                "role": role,
                "text": text,
                "at": clean_text(item.get("at"), 40),
            }
        )
    return {
        "schemaVersion": SCHEMA_VERSION,
        "session": {
            "id": clean_text(session_raw.get("id"), 80),
            "cardUid": clean_text(session_raw.get("cardUid"), 160),
            "cardName": clean_text(session_raw.get("cardName"), 160),
            "startedAt": clean_text(session_raw.get("startedAt"), 40),
        },
        "turn": clamp_int(source.get("turn"), 0, 1_000_000, 0),
        "events": events[-MAX_EVENTS:],
        "lastChoice": sanitize_choice(source.get("lastChoice")),
        "history": history[-MAX_HISTORY:],
    }


def parse_generation(content: Any, turn: int) -> dict[str, Any]:
    text = clean_text(content, 64 * 1024)
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines.pop(0)
        if lines and lines[-1].strip() == "```":
            lines.pop()
        text = "\n".join(lines).strip()
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        raise RpcFailure(-32021, "模型没有返回有效 JSON，请重试本回合") from None
    if not isinstance(payload, dict):
        raise RpcFailure(-32021, "模型结果必须是 JSON object")
    narration = clean_text(payload.get("narration"), 3000)
    event = clean_text(payload.get("event"), 240)
    raw_choices = payload.get("choices")
    if not narration or not event or not isinstance(raw_choices, list) or len(raw_choices) != 3:
        raise RpcFailure(-32021, "模型结果缺少旁白、事件摘要或三个选项")
    choices = []
    seen_labels: set[str] = set()
    for index, item in enumerate(raw_choices):
        if not isinstance(item, dict):
            raise RpcFailure(-32021, "模型选项格式无效")
        label = clean_text(item.get("label"), 160)
        if not label or label in seen_labels:
            raise RpcFailure(-32021, "模型选项为空或重复")
        seen_labels.add(label)
        choices.append({"id": f"turn-{turn}-option-{index + 1}", "label": label})
    return {"narration": narration, "event": event, "choices": choices}


class AutoSagaService:
    def __init__(self) -> None:
        self.layout: StorageLayout | None = None
        self.should_stop = False

    @property
    def settings_path(self) -> Path:
        return self._require_layout().settings / "settings.json"

    @property
    def state_path(self) -> Path:
        return self._require_layout().data / "state.json"

    def initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        permissions = params.get("permissions")
        required = {"storage.settings", "storage.data"}
        if not isinstance(permissions, list) or not required.issubset(set(permissions)):
            raise RpcFailure(-32003, "required storage permissions were not granted")
        self.layout = StorageLayout.from_initialize(params)
        if not self.settings_path.exists():
            atomic_write_json(self.settings_path, DEFAULT_SETTINGS)
        if not self.state_path.exists():
            atomic_write_json(self.state_path, empty_state())
        return {
            "protocol": "fantareal.extension.v1",
            "extensionId": EXTENSION_ID,
            "schemaVersion": SCHEMA_VERSION,
        }

    def get_settings(self) -> dict[str, Any]:
        return sanitize_settings(read_json(self.settings_path, DEFAULT_SETTINGS))

    def get_state(self) -> dict[str, Any]:
        state = sanitize_state(read_json(self.state_path, empty_state()))
        state["settings"] = self.get_settings()
        return state

    def save_settings(self, raw: Any) -> dict[str, Any]:
        settings = sanitize_settings(raw)
        atomic_write_json(self.settings_path, settings)
        return settings

    def reset_session(self) -> dict[str, Any]:
        state = empty_state()
        atomic_write_json(self.state_path, state)
        state["settings"] = self.get_settings()
        return state

    def prepare_advance(self, context: Any) -> dict[str, Any]:
        if not isinstance(context, dict):
            raise RpcFailure(-32602, "context must be an object")
        card = context.get("activeCard")
        if not isinstance(card, dict):
            raise RpcFailure(-32602, "activeCard is required")
        card_uid = clean_text(card.get("cardUid"), 160)
        card_name = clean_text(card.get("name"), 160)
        if not card_uid or not card_name:
            raise RpcFailure(-32602, "activeCard identity is invalid")

        state = sanitize_state(read_json(self.state_path, empty_state()))
        if state["session"]["cardUid"] != card_uid:
            state = empty_state()
            state["session"] = {
                "id": uuid4().hex,
                "cardUid": card_uid,
                "cardName": card_name,
                "startedAt": utc_now(),
            }
            atomic_write_json(self.state_path, state)

        settings = self.get_settings()
        description = clean_text(card.get("description"), 5000)
        personality = clean_text(card.get("personality"), 5000)
        scenario = clean_text(card.get("scenario"), 5000)
        tags = card.get("tags") if isinstance(card.get("tags"), list) else []
        tag_text = "、".join(clean_text(item, 80) for item in tags[:20] if clean_text(item, 80))
        recent_rows = []
        recent_messages = context.get("recentMessages")
        if isinstance(recent_messages, list):
            for item in recent_messages[-settings["messageLimit"] :]:
                if not isinstance(item, dict):
                    continue
                role = "玩家" if item.get("role") == "user" else "角色"
                content = clean_text(item.get("content"), 3000)
                if content:
                    recent_rows.append(f"{role}：{content}")
        local_rows = [
            f"第 {item['turn']} 回合 {item['role']}：{item['text']}"
            for item in state["history"][-12:]
        ]
        last_choice = state.get("lastChoice") or {}
        if last_choice.get("status") == "selected":
            player_state = f"玩家上一回合选择：{last_choice.get('label')}"
        elif settings["observerMode"]:
            player_state = "玩家保持沉默，只旁观角色互动。"
        else:
            player_state = "玩家尚未选择行动，可以保持沉默。"

        system_prompt = (
            "你是沉浸式角色扮演故事的旁白与事件导演。玩家可以全程保持沉默并作为旁观者；"
            "玩家未行动时，让事件由角色自身目标、关系和现场变化继续推动，不要等待或追问玩家。"
            "事件必须贴合角色人设、场景和最近剧情，可以是日常插曲、关系变化、环境异动、人物需求、"
            "秘密线索或轻度危机，避免无缘由升级为世界毁灭。旁白只描述环境、事件和可观察结果，"
            "不要替玩家作决定。生成三个真正不同的后续方向：主动、谨慎、交流或情感。"
            "严格输出 JSON object，不要代码块或额外说明："
            '{"narration":"2-4句中文旁白","event":"一句事件摘要",'
            '"choices":[{"label":"选项短句"},{"label":"选项短句"},{"label":"选项短句"}]}。'
        )
        user_prompt = (
            f"当前角色：{card_name}\n"
            f"描述：{description or '未提供'}\n"
            f"性格：{personality or '未提供'}\n"
            f"场景：{scenario or '未提供'}\n"
            f"标签：{tag_text or '无'}\n\n"
            f"最近主聊天：\n{chr(10).join(recent_rows) or '尚无记录'}\n\n"
            f"Auto Saga 最近进展：\n{chr(10).join(local_rows) or '这是故事起点'}\n\n"
            f"本回合状态：{player_state}\n"
            "推进一个自然、具体且不会重复最近事件的新回合。"
        )
        return {
            "request": {
                "purpose": "auto-saga.advance",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": settings["temperature"],
                "maxOutputTokens": settings["maxOutputTokens"],
                "responseFormat": "json_object",
            },
            "state": {**state, "settings": settings},
        }

    def accept_generation(self, content: Any) -> dict[str, Any]:
        state = sanitize_state(read_json(self.state_path, empty_state()))
        if not state["session"]["id"]:
            raise RpcFailure(-32020, "请先读取当前角色和聊天上下文")
        next_turn = state["turn"] + 1
        generation = parse_generation(content, next_turn)
        now = utc_now()
        state["turn"] = next_turn
        state["events"] = [*state["events"], generation["event"]][-MAX_EVENTS:]
        state["history"] = [
            *state["history"],
            {"turn": next_turn, "role": "gm", "text": generation["narration"], "at": now},
        ][-MAX_HISTORY:]
        state["lastChoice"] = {
            "status": "pending",
            "turn": next_turn,
            "choices": generation["choices"],
            "at": now,
        }
        atomic_write_json(self.state_path, state)
        action_prompt = f"{generation['narration']}\n\n你希望下一步如何发展？"
        return {
            "state": {**state, "settings": self.get_settings()},
            "action": {
                "kind": "auto-saga.choice",
                "title": f"Auto Saga · 第 {next_turn} 回合",
                "prompt": action_prompt,
                "choices": generation["choices"],
            },
        }

    def record_choice(self, result: Any) -> dict[str, Any]:
        if not isinstance(result, dict):
            raise RpcFailure(-32602, "choice result must be an object")
        state = sanitize_state(read_json(self.state_path, empty_state()))
        pending = state.get("lastChoice") or {}
        if pending.get("status") != "pending":
            raise RpcFailure(-32022, "当前没有等待处理的 Auto Saga 选项")
        now = utc_now()
        status = clean_text(result.get("status"), 24)
        if status == "selected":
            choice_id = clean_text(result.get("choiceId"), 80)
            label = clean_text(result.get("label"), 160)
            expected = next(
                (
                    item
                    for item in pending.get("choices", [])
                    if item.get("id") == choice_id and item.get("label") == label
                ),
                None,
            )
            if expected is None:
                raise RpcFailure(-32602, "choice result does not match the pending action")
            state["lastChoice"] = {
                "status": "selected",
                "turn": state["turn"],
                "choiceId": choice_id,
                "label": label,
                "at": now,
            }
            state["history"] = [
                *state["history"],
                {"turn": state["turn"], "role": "choice", "text": label, "at": now},
            ][-MAX_HISTORY:]
        elif status == "cancelled":
            reason = clean_text(result.get("reason"), 40)
            if reason not in ALLOWED_CANCEL_REASONS:
                raise RpcFailure(-32602, "choice cancellation reason is invalid")
            state["lastChoice"] = {
                "status": "cancelled",
                "turn": state["turn"],
                "reason": reason,
                "at": now,
            }
        else:
            raise RpcFailure(-32602, "choice result status is invalid")
        atomic_write_json(self.state_path, state)
        state["settings"] = self.get_settings()
        return state

    def dispatch(self, method: str, params: Any) -> Any:
        values = params if isinstance(params, dict) else {}
        if method == "extension.initialize":
            return self.initialize(values)
        if method == "extension.health":
            return {"initialized": self.layout is not None, "schemaVersion": SCHEMA_VERSION}
        if method == "extension.shutdown":
            self.should_stop = True
            return {"stopping": True}
        self._require_layout()
        if method == "autoSaga.getState":
            return {"state": self.get_state()}
        if method == "autoSaga.saveSettings":
            return {"settings": self.save_settings(values.get("settings"))}
        if method == "autoSaga.resetSession":
            return {"state": self.reset_session()}
        if method == "autoSaga.prepareAdvance":
            return self.prepare_advance(values.get("context"))
        if method == "autoSaga.acceptGeneration":
            return self.accept_generation(values.get("content"))
        if method == "autoSaga.recordChoice":
            return {"state": self.record_choice(values.get("result"))}
        raise RpcFailure(-32601, "Method not found")

    def _require_layout(self) -> StorageLayout:
        if self.layout is None:
            raise RpcFailure(-32001, "extension.initialize must be called first")
        return self.layout


def error_response(request_id: Any, failure: RpcFailure) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": failure.code, "message": failure.message},
    }


def handle_request(service: AutoSagaService, payload: Any) -> dict[str, Any] | None:
    request_id = payload.get("id") if isinstance(payload, dict) else None
    try:
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            raise RpcFailure(-32600, "Invalid Request")
        method = payload.get("method")
        if not isinstance(method, str) or not method:
            raise RpcFailure(-32600, "Invalid Request")
        result = service.dispatch(method, payload.get("params", {}))
        if "id" not in payload:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except RpcFailure as exc:
        return error_response(request_id, exc)
    except Exception:
        return error_response(request_id, RpcFailure(-32603, "Internal error"))


def run(input_stream: TextIO, output_stream: TextIO) -> int:
    service = AutoSagaService()
    for line in input_stream:
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            payload = {"jsonrpc": "invalid", "id": None}
        response = handle_request(service, payload)
        if response is not None:
            encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
            output_stream.write(encoded + "\n")
            output_stream.flush()
        if service.should_stop:
            break
    return 0


def main() -> None:
    raise SystemExit(run(sys.stdin, sys.stdout))


if __name__ == "__main__":
    main()
