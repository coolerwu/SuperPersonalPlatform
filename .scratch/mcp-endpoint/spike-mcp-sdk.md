# MCP SDK 协议层 spike（ticket 02）

环境：mcp 2.3.0（mcp-types 2.3.0）、claude-agent-sdk 0.2.193、Python 3.12；实测脚本 `/tmp/mcp_spike_02/spike.py`（未入库）。
`SP` = `.venv/lib/python3.12/site-packages`。

## 结论摘要

- 承载 Streamable HTTP 的组件是 `StreamableHTTPSessionManager` + `StreamableHTTPASGIApp`。mcp 2.x 已无 `FastMCP`（导入即抛错），改名 `MCPServer`；`MCPServer.streamable_http_app(...)` 是旧 `FastMCP.streamable_http_app` 的等价物，返回带 `/mcp` 路由与 lifespan 的 Starlette。
- 协议版本：四个 handshake 版 + 一个 modern 版全部支持，包含 2025-06-18、2025-11-25、2026-07-28。
- `stateless_http=True`：无 `Mcp-Session-Id`、每请求新建 transport；但 legacy 时代 GET 仍返回 200 SSE（无跨请求状态，实际推不了东西），modern 时代 GET 才 405。要「无 GET 流」需外层 ASGI 自行拒绝。
- contextvar 可用且按请求隔离：SDK 的 HTTP transport 显式捕获发送方 contextvars 并在 handler 任务里恢复；stateless/stateful/modern 三条路径、4 路并发实测各拿各的 Authorization。
- SDK 有可选内建 Origin/Host 校验（Origin 非法 403、Host 非法 421）；`streamable_http_app` 默认 host=127.0.0.1 会自动启用 localhost 白名单，部署到反代后会 421，必须显式关闭或配置。
- 依赖建议：`apps/api/pyproject.toml` 显式加 `mcp>=2.3.0,<2.4`（见第 6 节）。

## 1. 组件与挂法

- `MCPServer.streamable_http_app(*, streamable_http_path="/mcp", json_response=False, stateless_http=False, transport_security=None, host="127.0.0.1", ...)` → Starlette（`SP/mcp/server/mcpserver/server.py:1288`，委托 `SP/mcp/server/lowlevel/server.py:732`）。
- 会话管理：`StreamableHTTPSessionManager(app=lowlevel_server, stateless=..., security_settings=...)`（`SP/mcp/server/streamable_http_manager.py:45,86`）；ASGI 入口是 `StreamableHTTPASGIApp(manager)`，内部转发 `manager.asgi_app`（同文件 `:420-427`；`handle_request` 同义，`:176`）。
- `run()` 必须进入且只能一次；manager 的 lifespan 只在这里跑（`:131`）。

最小骨架（FastAPI 主应用内，路由须在 SPA 兜底之前）：

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI
from starlette.routing import Route
from mcp.server.mcpserver import MCPServer, Context
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp

mcp = MCPServer("knowledge")

@mcp.tool(description="...")
async def read_note(path: str, ctx: Context) -> str: ...

mcp.streamable_http_app(json_response=False, stateless_http=False, host="0.0.0.0")
manager = mcp.session_manager            # 调用一次创建 manager；返回的 Starlette 可丢弃（官方说明 mcpserver/server.py:314-324）

@asynccontextmanager
async def lifespan(app: FastAPI):
    async with manager.run():
        yield

app = FastAPI(lifespan=lifespan)
app.router.routes.insert(0, Route("/mcp", endpoint=StreamableHTTPASGIApp(manager)))
```

实测要点：
- `Route` 的 endpoint 必须是 ASGI 对象（`StreamableHTTPASGIApp(manager)`）；直接传 `manager.handle_request` 会被 Starlette 当 request-endpoint 调用。
- `app.mount("/mcp", ...)` 对精确 `/mcp` 会 307 到 `/mcp/`；挂「返回的 Starlette 子应用」不会执行其 lifespan，实测报 `RuntimeError: Task group is not initialized`。
- `stateless_http=False` 一套配置即可：handshake 版本走有状态会话；带 `MCP-Protocol-Version: 2026-07-28` 的请求在时代路由处直接走 modern 单请求入口，自动无会话（实测无 `Mcp-Session-Id`）。

## 2. 版本清单（`SP/mcp_types/version.py:33-59`）

- `HANDSHAKE_PROTOCOL_VERSIONS` = (`2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`)
- `MODERN_PROTOCOL_VERSIONS` = (`2026-07-28`,)
- `SUPPORTED_PROTOCOL_VERSIONS` = 上述五项（已标 deprecated 的合并别名）
- `LATEST_HANDSHAKE_VERSION` = `2025-11-25`；`LATEST_PROTOCOL_VERSION` = `2026-07-28`
- initialize 协商：`runner.py:421-427`，请求版本在 handshake 列表内则原样返回，否则回退 `LATEST_HANDSHAKE_VERSION`。实测正文写 `2025-12-01` → 返回 `2025-11-25`。
- 结论：2025-06-18、2025-11-25、2026-07-28 全部支持；2026-07-28 无 initialize（modern 连接上收到 initialize 报 `-32022`，`runner.py:772-777`）。

## 3. `MCP-Protocol-Version` 与 stateless 行为

- 常量：header 名 `mcp-protocol-version`（`SP/mcp/shared/inbound.py:60`）。
- 时代路由只按 header：header 存在且不在 handshake 列表 → modern 入口；否则（含无 header）→ `stateless ? 无状态 : 有状态`（`streamable_http_manager.py:183-201`）。
- legacy 时代**不校验**该 header，也不与会话协商版本比对（`streamable_http.py:895-898`）。实测：协商 2025-06-18 后带 `2025-03-26` 发 tools/list 仍 200。
- modern 入口校验（`SP/mcp/shared/inbound.py:390-460`）：先要求 `params._meta` 带 `io.modelcontextprotocol/protocolVersion` 与 `.../clientCapabilities`（缺失则 400 `-32602`）；header 必须等于 `_meta` 版本（否则 400 `-32020`）；版本必须是 `2026-07-28`（否则 400 `-32022`，data 含 `supported: ["2026-07-28"]`）。HTTP 状态映射见 `inbound.py:308-321`。
- 因此「非法值」不会静默通过：带任意非 handshake 值但没有 modern envelope 的 POST → modern 分类器第一关失败，400 `-32602`。
- stateless 实测：initialize 200 回显协议版本、无 `Mcp-Session-Id`；tools/list、tools/call 无需 initialize/会话直接可用。DELETE 无会话 → 405（`streamable_http.py:825-837`）。GET：legacy stateless 仍接受并返回 200 `text/event-stream`（`streamable_http.py:520-524,728`）；modern 时代 GET → 405 `Allow: POST`（`SP/mcp/server/_streamable_http_modern.py:399-403`）。
- 有状态实测：initialize 返回 `Mcp-Session-Id`，notifications/initialized 202，未知/过期会话 404 JSON-RPC `-32600`；默认 30 分钟空闲回收、最多 10000 会话（`streamable_http_manager.py:38-41`）。
- spike 全程用 `json_response=True` 便于解析响应；默认 SSE 只影响响应 framing，不改变版本路由与上下文行为。

## 4. contextvar 与请求上下文

- 可用。SDK 专门解决跨任务传播：transport 用 `ContextSendStream`/`ContextReceiveStream` 在 send 时 `copy_context()`、receive 时存 `last_context`（`SP/mcp/shared/_context_streams.py:5-10,28-37,61-72`；HTTP transport 接入见 `streamable_http.py:1044-1045`）；dispatcher 用 `sender_ctx.run(self._tg.start_soon, run)` 在 handler 任务里恢复（`SP/mcp/shared/jsonrpc_dispatcher.py:517-524,688-707`）。
- modern 单请求入口在 ASGI 请求任务内 inline 执行 handler（`_streamable_http_modern.py:375+`），contextvar 天然可见。
- 实测：外层 ASGI 中间件把 `Authorization` 写进 contextvar，tools/call 与 lowlevel `on_list_tools` 都读到；stateless 与 stateful 各 4 路并发（handler 内 sleep 0.2s）均各拿各的 token，无串扰。
- 另可直接读 `ctx.request_context.request`（Starlette Request，`SP/mcp/server/context.py:31-52`），进而读 headers/scope。注意 2.3.0 的 `ctx.request_context.headers` 有缺陷：其实现引用不存在的 `self.transport`，实测 AttributeError（`context.py:101-106`），请用 `.request.headers`。高层 `MCPServer` 的 `Context` 也没有 `transport`/`can_send_request`/`session_id` 属性。

## 5. Origin / Host 校验

- SDK 内建但可选：`TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=[...], allowed_origins=[...])`（`SP/mcp/server/transport_security.py:20-39`）；直接构造 manager 且不传 settings 时默认关闭（`:43-48`）。开启后 Host 非法 421、Origin 非法 403、缺 Origin 放行（`:98-122`）；modern 入口同样校验（实测 evil Origin → 403）；POST Content-Type 非 json 始终 400。
- 注意：`streamable_http_app` 在 `host in ("127.0.0.1","localhost","::1")`（默认值）时自动启用 localhost 白名单（`lowlevel/server.py:752-756`），反代下 Host 不是 localhost 会 421（实测 Host=testserver → 421）。部署时必须传 `host="0.0.0.0"` 或显式 settings。
- 建议：按 spec 在外层 ASGI 按配置的公网基址做 Origin 403（可同时把同一白名单传给 SDK 做纵深防御）。

## 6. 依赖建议

- `apps/api/pyproject.toml` 显式声明 `mcp>=2.3.0,<2.4`（开发期钉同一 minor；稳定后可放宽 `<3`）。代码直接 import `mcp`，不应只靠 claude-agent-sdk 的传递依赖。
- 兼容性：claude-agent-sdk 0.2.193 声明 `mcp<3.0.0,>=1.23.0`（`SP/claude_agent_sdk-0.2.193.dist-info/METADATA:24`），且 `SP/claude_agent_sdk/_internal/_mcp_compat.py:36` 明确按 major 适配 1.x/2.x；两者均要求 Python>=3.10，项目 3.12 满足。
- mcp 2.3.0 依赖：`mcp-types==2.3.0`、`httpx2>=2.10`、`sse-starlette>=3`、`pydantic>=2.12`、`starlette>=0.27`（`SP/mcp-2.3.0.dist-info/METADATA:23-36`）。当前 venv（fastapi 0.146、starlette 1.9、pydantic 2.12+）`pip check` 无冲突；注意现有 `pydantic>=2.8` 下限会被抬高到 2.12。

## 7. 关键源码引用

- `SP/mcp/server/streamable_http_manager.py:45,86,114,131,176,183-201,206-220,420-427`
- `SP/mcp/server/streamable_http.py:501-526,728,825-837,895-898,1044-1045`
- `SP/mcp/server/_streamable_http_modern.py:375-403`
- `SP/mcp/server/lowlevel/server.py:732,752-756`
- `SP/mcp/server/mcpserver/server.py:314-324,1288`
- `SP/mcp/server/runner.py:421-427,772-777`
- `SP/mcp/shared/inbound.py:60,308-321,371-387,390-460`
- `SP/mcp/shared/_context_streams.py:5-10,28-37,61-72`
- `SP/mcp/shared/jsonrpc_dispatcher.py:517-524,688-707`
- `SP/mcp/server/transport_security.py:20-48,98-122`
- `SP/mcp/server/context.py:31-52,101-106`
- `SP/mcp_types/version.py:33-59`
- `SP/claude_agent_sdk/_internal/_mcp_compat.py:36`
