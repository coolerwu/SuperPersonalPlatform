# 08: 端到端验证与文档同步

**What to build:** 一套能证明整条链路成立的端到端测试：从 OAuth 授权到 MCP 工具调用，覆盖协议版本矩阵、三档 scope、撤销与失效；同时把行为、接口与配置变化同步进 README、CLAUDE.md、GLOSSARY 与 capabilities 文档，补上部署侧的反代路径放行说明，并在后端依赖里显式声明 mcp。

**Blocked by:** 04, 05, 07.

**Status:** done

- [x] 用 SDK 客户端按协议版本矩阵（至少 2025-06-18）跑通 authorize → token → initialize → tools/list → tools/call
- [x] 覆盖 CIMD / DCR / 预注册三种客户端与三档 scope；撤销、关闭开关、改基址后请求被拒
- [x] 全套后端测试、ruff、前端测试与构建通过
- [x] README、CLAUDE.md、GLOSSARY、capabilities 与 design 同步；后端依赖显式声明并锁定兼容版本
- [x] 部署文档写明反代只放行 `/mcp`、`/.well-known/*`、`/oauth/*`，TLS 在应用外
