# Fantareal Auto Saga

Auto Saga 是面向 Fantareal 新 PC 架构的独立 Extension。它保留旧 WebUI mod 的核心产品语义：玩家可以保持沉默，故事仍由角色目标、关系和现场变化继续推进；模型每回合生成事件旁白和三个差异化方向，选择由 Fantareal 原生聊天页承接。

## 当前能力

- 从 Host API 读取当前角色与有限条最近聊天，不读取主程序私有路径或 API Key。
- 通过宿主管理的 `llm.generate` 使用用户已经配置的模型。
- 生成严格 JSON 的事件旁白、事件摘要和三个差异化选项。
- 把 `auto-saga.choice` 交给原生 ChatPage，并在用户选择后继续处理 completion。
- 支持旁观语义、选择后自动继续、回合重置和有限历史。
- 设置和状态只写入本扩展的 namespaced `storage.settings` / `storage.data`。

## 安装与使用

1. 在 Fantareal 的插件页选择“从本地目录安装”。
2. 选择本仓库根目录，确认五项权限和 trusted Python code 提示。
3. 启用并打开 Auto Saga。
4. 确保主程序已经选择角色卡，并已配置可用的模型 provider。
5. 点击“推进下一回合”；扩展生成后会自动返回原生聊天页显示旁白和选项。

公开仓库建立后，同一目录结构可以直接通过 GitHub URL 安装；插件不需要额外端口或 WebUI 服务。

## 权限

- `chat.context.read`：读取白名单化的当前角色和最近聊天。
- `llm.generate`：调用宿主管理的模型，不接触凭据。
- `chat.actions.publish`：发布原生 Auto Saga 选择并接收清洗后的结果。
- `storage.settings`：保存扩展设置。
- `storage.data`：保存回合、事件与有限历史。

本扩展不声明 network、文件选择、artifact、数据库或主程序 data 目录权限。

## 开发

需要 Python 3.11 与 [uv](https://docs.astral.sh/uv/)：

```powershell
uv sync --frozen --all-groups
uv run ruff check .
uv run pytest
```

运行时 Python package 没有第三方依赖。Web 页面只使用宿主注入的 `fantarealExtension` bridge。

## 来源与致谢

本项目迁移自 Fantareal 旧 WebUI 仓库中的 `mods/auto-saga`，保留 GPL-3.0 许可。感谢 Frischar、cOkieeman 以及 Fantareal / Auto Saga 的历任贡献者完成原始构思、实现和验证。迁移工作重写了运行时边界：旧 FastAPI、Jinja、DOM 注入、直接模型网络调用和主程序私有 data 访问均未进入新 Extension。

详见 [NOTICE.md](NOTICE.md) 与 [LICENSE](LICENSE)。
