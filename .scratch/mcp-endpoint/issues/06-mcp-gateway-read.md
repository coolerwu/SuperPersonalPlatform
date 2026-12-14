# 06: /mcp 网关基线：读档工具

**What to build:** 平台对外出现 MCP 接入点：Streamable HTTP、无状态会话；请求只认 Bearer；未认证请求返回 401 并指向受保护资源元数据；带非法 Origin 返回 403。持有读档 scope 的 token 能看到并调用 7 个读工具（list / read / search / find / glob / random / status），工具描述与平台内 Agent 完全一致；调用写审计日志并受每分钟 60 次限流。知识库工具直接复用平台内实现。

**Blocked by:** 01, 02, 03.

**Status:** done

- [x] `/mcp` 接受 Streamable HTTP 的 POST（无会话、无 GET 流）；用 SDK 客户端完成 initialize / tools/list / tools/call
- [x] 读档 token 的 tools/list 恰好 7 个工具；未授予的工具不可见、直接调用被拒
- [x] 纯读工具带 readOnlyHint；`random` 不带
- [x] 未认证 401 + `WWW-Authenticate` 指向受保护资源元数据；非法 Origin 403；未启用时 404
- [x] 审计日志含 token 哈希前缀、client_id、工具名、耗时、结果大小、状态
- [x] 每 token 每分钟 60 次限流，超限 429
- [x] 知识库实现经公共入口复用，无逻辑分叉；测试覆盖可见性、调用、拒绝与审计
