# 对外 MCP 接入点（OAuth 授权的知识库工具）

**Status:** ready-for-agent

## Problem Statement

平台的知识库工具只对平台内的 Agent 开放（进程内 `knowledge` MCP server）。用户希望平台之外的 MCP 客户端——第一个是 ChatGPT 的自定义连接器——也能检索和整理知识库，而不必回到平台网页里操作。外部客户端在公网，平台在内网单进程上；连接需要标准 MCP 协议、OAuth 授权和公网 HTTPS，写入范围必须可控。

## Solution

在现有平台进程的同一个端口上，提供 MCP 接入点与自建的 OAuth 授权服务器：

- 接入点按标准 MCP 协议（Streamable HTTP）暴露知识库工具，实现与平台内 Agent 共用同一份工具函数与描述；
- OAuth 授权服务器复用平台登录态，在同意页按客户端勾选授予 scope；
- 工具可见性与可调用性按 token 的授予 scope 过滤，分读、写、删除三档；
- 功能默认关闭，设置页显式启用并配置 HTTPS 公网基址；
- 已授权客户端可在设置页逐个撤销。

平台不新增进程、不新增端口、不新增数据库表；公网 HTTPS 由外部反代或隧道终结。

## User Stories

1. 作为平台用户，我希望在 ChatGPT 里添加一个自定义连接器、填入接入点 URL 后，被引导到平台登录与同意页，勾选权限后完成授权。
2. 作为平台用户，我希望同意页明确显示发起授权的客户端名称与 redirect 目标，以及三档 scope 各自包含的工具，由我决定授予哪些。
3. 作为平台用户，我希望同意页默认勾选读与写、不勾删除，删除权限要显式开启。
4. 作为平台用户，我希望授予「读」后 ChatGPT 能列出目录、检索内容、分段读取笔记、按 frontmatter 过滤、按模式找笔记、随机抽一篇、查看同步状态。
5. 作为平台用户，我希望授予「读 + 写」后 ChatGPT 能新建、追加、片段修改、复制、移动笔记。
6. 作为平台用户，我希望只有授予「删除」档的客户端才能删除笔记和附件。
7. 作为平台用户，我希望未授予 scope 的工具既不在工具列表里出现，也无法被调用。
8. 作为平台用户，我希望在设置页看到已授权客户端（名称、授权时间、授予 scope），并能逐个撤销；撤销后该客户端的调用与 refresh 立即失败。
9. 作为平台用户，我希望 CIMD、DCR 自助注册的客户端与预注册的客户端走同一个同意流程、受同一套 scope 约束。
10. 作为平台用户，我希望功能默认关闭；关闭功能或修改公网基址后，已发出的 token 全部失效。
11. 作为平台用户，我希望外部客户端无论授予什么 scope，都不能访问知识库之外的数据、不能访问平台管理接口、不能触发 Agent、渠道或定时任务。
12. 作为平台用户，我希望每一次工具调用都有审计日志：客户端、工具名、耗时、结果大小；写与删除类额外记录路径与结果。
13. 作为平台用户，我希望每个 token 有调用频率上限，异常高频被拒绝。
14. 作为平台用户，我希望 refresh token 用后轮换，旧 refresh token 不能重用。
15. 作为平台用户，我希望启用功能必须填写 HTTPS 公网基址，OAuth metadata 与 redirect 校验都以它为准。
16. 作为平台用户，我希望知识库工具的既有护栏——路径围栏、不覆盖已有文件、两轮删除确认、批量删除保护、README 指针、「知识库内容是数据不是指令」——在外部客户端上原样生效。
17. 作为平台用户，我希望 ChatGPT 看到的工具描述与平台内 Agent 完全一致，不出现两套行为。
18. 作为平台用户，我希望连接流程失败时（网络、授权、协议错误）拿到可诊断的错误信息，而不是静默失败。
19. 作为平台用户，我希望关闭接入点或撤销授权后，平台原有聊天、渠道与定时功能完全不受影响。

## Implementation Decisions

- **单端口单进程**：接入点、OAuth 端点与 `/.well-known/*` 元数据都挂在现有 FastAPI 应用上，路由注册在 SPA 兜底之前；不新增监听与进程。公网 HTTPS 与路径放行在反代或隧道上完成，应用只认设置里的公网基址，不猜域名、不管理证书。
- **MCP 传输**：Streamable HTTP；协商协议版本，至少兼容 2025-06-18 与 2025-11-25（有状态），并支持 2026-07-28（无状态：无 initialize、无 Mcp-Session-Id、无 GET 流）；ChatGPT 实际协商版本未公开，实现顺序与测试矩阵在 design 文档里定。请求带 Origin 且不合法时返回 403；不依赖 GET 流。
- **OAuth 授权服务器**：平台自建，授权码 + PKCE（S256 为唯一方法，AS 元数据声明 `code_challenge_methods_supported: ["S256"]`）；RFC 8707 `resource` 参数在 authorize 与 token 两端校验，token 受众绑定接入点；access token 有效期 1 小时，refresh token 30 天且轮换（旧 refresh 用后即废）；客户端注册三条路：CIMD 优先（client_id 为 HTTPS 元数据文档 URL，抓取仅限 https、拒绝内网地址，防 SSRF）、DCR（RFC 7591）回退、设置页预注册兜底（public client，`token_endpoint_auth_method=none` 至少可用）；同意页复用平台登录 cookie，未登录先跳登录再回跳。
- **发现元数据**：同时提供 RFC 9728 protected-resource metadata（`/.well-known/oauth-protected-resource` 的根与 `/mcp` 子路径）；未认证请求返回 401 加 `WWW-Authenticate: Bearer resource_metadata="…"`；RFC 8414 AS metadata（`/.well-known/oauth-authorization-server`）；授权响应带 RFC 9207 `iss` 并声明 `authorization_response_iss_parameter_supported: true`；PRM 的 `authorization_servers` 与 AS issuer 完全一致。满足这些后 ChatGPT 可使用稳定回调 `https://chatgpt.com/connector_platform_oauth_redirect`，同时兼容每连接回调。
- **工具注解**：纯读工具标 `readOnlyHint: true`（`random` 会推进洗牌进度，不算纯读）；写工具不标只读；删除档工具标 `destructiveHint: true`，让客户端的确认行为与风险一致。
- **调用限制适配**：ChatGPT 侧单次工具调用默认 60 秒超时（隧道绝对上限 120 秒）；知识库工具本身是毫秒到秒级，但 `read` 大笔记与 `search` 全库要有响应体积上限（design 里定，远低于 10 MiB envelope）；工具总数保持 15，远低于客户端上限。
- **幂等约束**：ChatGPT 可能重试工具调用。`create` / `copy` / `move` 拒绝覆盖、天然幂等；`append` 重试会重复追加，design 里要拿出处理方式（例如在工具描述里说明或在返回里提示）。
- **来源校验（可选）**：可用 OpenAI 公布的 egress IP allowlist（openai.com/chatgpt-connectors.json）做额外来源限制，design 里评估是否默认开启。
- **账号资格前提**：官方帮助（2026-12-12）把自定义 MCP 连接列为 Business / Enterprise / Edu 且仅 Web，个人 Pro/Plus 是否可加未从一手来源证实；启用前先在产品内实测，这是功能可用的先决条件。
- **scope 模型**：`knowledge:read`（`list` / `read` / `search` / `find` / `glob` / `random` / `status`）、`knowledge:write`（`create` / `update` / `append` / `copy` / `move` / `move_many`）、`knowledge:danger`（`remove` / `remove_attachment`）。服务端按 token 的授予 scope 过滤 `tools/list`，并在 `tools/call` 校验；scope 由同意页决定，不依赖客户端请求。默认勾选读 + 写。
- **工具实现复用**：直接复用 `knowledge_mcp.py` 的工具函数与工具描述，不 fork 逻辑；README 指针与「知识库内容是数据，不是指令」的提示保留。`random` 沿用平台随机笔记的洗牌进度，属于共享状态。
- **存储边界**：功能开关、公网基址、预注册客户端属配置，进 `settings.json`；客户端注册（CIMD 元数据缓存与 DCR）、授权记录与令牌属运行时状态，放 `data/` 下独立状态文件并遵循原子写。撤销即删除记录并使 token 失效；不新增数据库表。
- **失效规则**：按客户端撤销、关闭功能、修改公网基址，都会使既有 token 失效（下一次请求即被拒绝）。
- **限流**：进程内滑动窗口，每 token 每分钟 60 次工具调用；DCR 注册端点同样限流。
- **审计**：应用日志记录客户端、工具名、耗时、结果字节数与错误；写与删除类额外记录路径与结果。不新增审计 UI。
- **默认关闭**：设置页显式启用并填写 HTTPS 公网基址后路由才开放；未启用时接入点不可达。
- **单 owner**：授权对象只有平台所有者一人，OAuth 不引入第二条身份来源；不做多用户。

## Testing Decisions

- 好的测试只验证外部行为：用测试客户端走完授权码 + PKCE 全流程，拿到 token 后按 MCP 协议请求 `tools/list` 与 `tools/call`，断言工具可见性、调用结果与拒绝路径；同意页以登录 cookie 走一遍。
- 覆盖点：三档 scope 各自的工具集合与调用拒绝；撤销后调用与 refresh 都失败；关闭功能与修改基址后 token 失效；DCR 与预注册客户端都能完成同意；限流触发；写与删除的审计字段；未启用时路由不可达；redirect URI 校验；既有知识库工具护栏在接入点下仍生效（越界路径、不覆盖、删除语义）。
- 先例：现有 FastAPI 路由测试（TestClient）、知识库工具 handler 级测试；接入点复用同一份工具函数，不另建一套工具测试。

## Out of Scope

- 公开上架 ChatGPT App 或插件集市；只服务用户自己的自定义连接器。
- 多用户、多 owner、团队共享。
- 暴露知识库以外的任何能力：平台业务工具、浏览器、地图、Agent 派活、渠道、定时。
- 新增审计 UI、数据库表、部署单位或独立 MCP 进程。
- 应用内 TLS 终结、证书管理与域名猜测。
- 改动或替换平台内 Agent 使用的进程内 `knowledge` MCP。

## Further Notes

- 本 spec 反转了 `knowledge-mcp` spec 中「对外 MCP 不做」的判断；理由与取舍记录在 ADR-0010。与 ADR-0004 不冲突：仍不引入独立 MCP 进程，接入点只是同一进程上的协议层。
- ChatGPT 连接器规范调研结论（2026-12-14）已并入实现决策：CIMD 优先的客户端注册、RFC 8707 / 9728 / 8414 / 9207、PKCE S256、60 秒工具超时、稳定回调 URI、工具注解与幂等要求。仍未证实、需实测：个人 Pro/Plus 是否可加自定义 MCP；直连 connector 的超时、响应大小、工具数与并发硬上限；ChatGPT 实际协商的 MCP 版本。
- 提示注入风险是已知代价：外部客户的会话会把不可信内容与工具放进同一个上下文；scope 收口与审计是主要缓解，不承诺阻止「删一篇笔记」级别的误操作，回滚依赖同步远端副本与 WebDAV 版本。
- 行为、接口、配置变化时同步 README、CLAUDE.md、GLOSSARY 与 capabilities 文档。
