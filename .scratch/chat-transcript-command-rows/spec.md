# 聊天历史里的 CLI 命令协议行

## 意图

网页聊天把 Claude Code 写入 transcript 的命令协议行原样渲染成了聊天气泡：转发 `/compact` 后，历史里出现 `<command-name>/compact</command-name>…` 的用户气泡和 `<local-command-stdout>Compacted </local-command-stdout>` 的另一条气泡。这些是 CLI 的协议文本，不是对话内容。

## 场景

1. 网页转发 `/compact` 后，历史里该行显示为用户消息 `/compact`，`Compacted` 输出显示为系统行「上下文已压缩」。
2. 转发带参数的插件命令（如 `/superpowers:brainstorming 参数…`），历史显示 `/superpowers:brainstorming` 加原参数，不显示 XML 标签。
3. 其他本地命令的输出显示为系统行；超过 200 字符截断并加省略号。
4. 用户正文里只是提到 `<command-name>` 之类标签、但标签外还有自己文字的消息，原样显示。
5. `/compact` 的压缩摘要不显示原文：它与 `Compacted` 输出合并为一条系统行「上下文已压缩」（相邻重复合并）。

## 边界

- 只在历史回放层（`SessionCatalog.messages`）处理；实时视图与 SDK transcript 不变。
- 压缩摘要靠内容前缀识别（SDK 不暴露 `isCompactSummary`），摘要原文不进聊天历史；模型上下文不受影响。
- 命令协议行不进入 thinking/工具执行过程。

## 成功标准

- `test_session_catalog.py`：命令调用行转用户命令行、stdout 转系统行（含 Compacted →「上下文已压缩」）、带参数命令、超长输出截断、标签外有正文时原样保留。
- 全量 `pytest`、`ruff` 通过；不再有 XML 标签作为聊天气泡。
