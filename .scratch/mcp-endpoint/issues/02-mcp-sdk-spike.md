# 02: MCP SDK 协议层 spike

**What to build:** 一份可复核的调研结论，回答 venv 里的 mcp SDK（2.3.0）如何承载 stateless Streamable HTTP、支持哪些协议版本、`MCP-Protocol-Version` 与 Origin 如何处理、如何挂进 FastAPI，以及是否需要在后端依赖里显式声明 `mcp`。不改产品代码；结论写入 feature 目录的 spike 文档并回报给 06 的实施者。

**Blocked by:** None (can start immediately).

**Status:** done

- [x] 用最小脚本验证：SDK 的 Streamable HTTP 会话管理组件可挂进 ASGI / FastAPI，并完成 initialize、tools/list、tools/call 往返
- [x] 确认 stateless 模式的行为（无 `Mcp-Session-Id`、无 GET 流）与 SDK 支持的协议版本清单；对 2026-07-28 的支持与否给出明确结论
- [x] 确认请求上下文（contextvar）在调用链中可用，供按 token 过滤工具使用
- [x] 给出后端依赖声明建议（是否显式钉 `mcp` 版本）
- [x] 结论写入 `.scratch/mcp-endpoint/spike-mcp-sdk.md`，并把关键事实同步进 design
