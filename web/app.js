(() => {
  "use strict";

  const host = window.fantarealExtension;
  const elements = {
    statusDot: document.getElementById("status-dot"),
    statusTitle: document.getElementById("status-title"),
    statusDetail: document.getElementById("status-detail"),
    cardName: document.getElementById("card-name"),
    turnCount: document.getElementById("turn-count"),
    eventList: document.getElementById("event-list"),
    eventEmpty: document.getElementById("event-empty"),
    observerMode: document.getElementById("observer-mode"),
    autoInteract: document.getElementById("auto-interact"),
    messageLimit: document.getElementById("message-limit"),
    temperature: document.getElementById("temperature"),
    advanceButton: document.getElementById("advance-button"),
    resetButton: document.getElementById("reset-button"),
    saveButton: document.getElementById("save-button"),
  };
  let sagaState = null;
  let running = false;

  function setStatus(kind, title, detail) {
    elements.statusDot.className = `status-dot ${kind || ""}`.trim();
    elements.statusTitle.textContent = title;
    elements.statusDetail.textContent = detail;
  }

  function setBusy(value) {
    running = value;
    elements.advanceButton.disabled = value;
    elements.resetButton.disabled = value;
    elements.saveButton.disabled = value;
  }

  function render() {
    if (!sagaState) return;
    elements.cardName.textContent = sagaState.session?.cardName || "尚未开始";
    elements.turnCount.textContent = `${sagaState.turn || 0} 回合`;
    elements.observerMode.checked = Boolean(sagaState.settings?.observerMode);
    elements.autoInteract.checked = Boolean(sagaState.settings?.autoInteract);
    elements.messageLimit.value = sagaState.settings?.messageLimit ?? 20;
    elements.temperature.value = sagaState.settings?.temperature ?? 0.85;
    const events = Array.isArray(sagaState.events) ? sagaState.events.slice(-8).reverse() : [];
    elements.eventList.replaceChildren();
    for (const event of events) {
      const item = document.createElement("li");
      item.textContent = String(event);
      elements.eventList.appendChild(item);
    }
    elements.eventEmpty.hidden = events.length > 0;
  }

  async function invoke(method, params = {}) {
    if (!host) throw new Error("Fantareal Extension Host bridge 不可用");
    return host.invoke(method, params);
  }

  async function loadState() {
    const result = await invoke("autoSaga.getState");
    sagaState = result.state;
    render();
    setStatus("ready", "扩展已就绪", "点击“推进下一回合”后，叙事选项会交给原生聊天页。 ");
  }

  async function saveSettings() {
    if (running) return;
    setBusy(true);
    try {
      const result = await invoke("autoSaga.saveSettings", {
        settings: {
          observerMode: elements.observerMode.checked,
          autoInteract: elements.autoInteract.checked,
          messageLimit: Number(elements.messageLimit.value),
          temperature: Number(elements.temperature.value),
          maxOutputTokens: sagaState?.settings?.maxOutputTokens ?? 2048,
        },
      });
      sagaState.settings = result.settings;
      render();
      setStatus("ready", "设置已保存", "新的叙事参数会从下一回合开始生效。 ");
    } catch (error) {
      setStatus("error", "保存失败", error.message || String(error));
    } finally {
      setBusy(false);
    }
  }

  async function resetSession() {
    if (running || !window.confirm("确定重置 Auto Saga 的回合、事件和选择记录吗？")) return;
    setBusy(true);
    try {
      const result = await invoke("autoSaga.resetSession");
      sagaState = result.state;
      render();
      setStatus("ready", "会话已重置", "设置已保留，下次推进会读取当前角色。 ");
    } catch (error) {
      setStatus("error", "重置失败", error.message || String(error));
    } finally {
      setBusy(false);
    }
  }

  async function runTurnLoop() {
    if (running) return;
    setBusy(true);
    try {
      let continueAutomatically = false;
      do {
        setStatus("", "正在读取聊天上下文", "只读取当前角色和最近聊天的白名单字段。 ");
        const context = await host.getChatContext({
          include: ["activeCard", "recentMessages"],
          messageLimit: Number(sagaState?.settings?.messageLimit || 20),
        });
        const prepared = await invoke("autoSaga.prepareAdvance", { context });
        sagaState = prepared.state;
        render();
        setStatus("", "正在生成下一回合", "请求由 Fantareal 当前配置的模型处理。 ");
        const completion = await host.generate(prepared.request);
        const accepted = await invoke("autoSaga.acceptGeneration", { content: completion.content });
        sagaState = accepted.state;
        render();

        const choiceCompletion = host.publishChatAction(accepted.action);
        await host.presentChat();
        const choiceResult = await choiceCompletion;
        const recorded = await invoke("autoSaga.recordChoice", { result: choiceResult });
        sagaState = recorded.state;
        continueAutomatically =
          choiceResult.status === "selected" && Boolean(sagaState.settings?.autoInteract);
      } while (continueAutomatically);
      await host.close();
    } catch (error) {
      setStatus("error", "推进失败", error.message || String(error));
      try {
        if (host) await host.close();
      } catch (_) {
        // The host may already have closed the session.
      }
    } finally {
      setBusy(false);
    }
  }

  elements.advanceButton.addEventListener("click", runTurnLoop);
  elements.resetButton.addEventListener("click", resetSession);
  elements.saveButton.addEventListener("click", saveSettings);

  loadState().catch((error) => {
    setStatus("error", "扩展初始化失败", error.message || String(error));
    setBusy(true);
  });
})();
