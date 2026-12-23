from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import (
    StreamableHTTPASGIApp,
    StreamableHTTPSessionManager,
)
from mcp.shared.exceptions import MCPError
from mcp.types import (
    INVALID_PARAMS,
    CallToolResult,
    ListToolsResult,
    TextContent,
    Tool,
    ToolAnnotations,
)
from starlette.requests import Request
from starlette.responses import Response

from app.services import knowledge_mcp, mcp_oauth
from app.services.mcp_oauth import (
    DANGER_SCOPE,
    READ_SCOPE,
    WRITE_SCOPE,
    SlidingWindowLimiter,
    endpoint_base,
)
from app.services.mcp_state import McpAuthState
from app.services.settings_store import SettingsStore

logger = logging.getLogger(__name__)
audit_logger = logging.getLogger("mcp.audit")

READONLY_TOOL_NAMES = {"list", "read", "search", "find", "glob", "status"}
DESTRUCTIVE_TOOL_NAMES = {"remove", "remove_attachment"}
TOOL_SCOPES: dict[str, str] = {
    "list": READ_SCOPE,
    "read": READ_SCOPE,
    "search": READ_SCOPE,
    "find": READ_SCOPE,
    "glob": READ_SCOPE,
    "random": READ_SCOPE,
    "status": READ_SCOPE,
    "create": WRITE_SCOPE,
    "update": WRITE_SCOPE,
    "append": WRITE_SCOPE,
    "copy": WRITE_SCOPE,
    "move": WRITE_SCOPE,
    "move_many": WRITE_SCOPE,
    "remove": DANGER_SCOPE,
    "remove_attachment": DANGER_SCOPE,
}
IDEMPOTENT_TOOL_SCOPES = {WRITE_SCOPE, DANGER_SCOPE}
IDEMPOTENCY_TTL_SECONDS = 120.0
IDEMPOTENCY_MAX_ENTRIES = 256
MAX_TEXT_RESULT_BYTES = 512 * 1024

ALLOWED_ORIGINS = {
    "https://chatgpt.com",
    "https://chat.openai.com",
    "https://platform.openai.com",
}

REQUEST_RATE_LIMITER = SlidingWindowLimiter(limit=60, window_seconds=60.0)
_token_info: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "mcp_gateway_token", default=None
)


def reset_request_limits() -> None:
    """Test hook for the per-token request throttle."""
    REQUEST_RATE_LIMITER.reset()


class McpGateway:
    """Owns the MCP server, transport manager and per-request auth wrapper."""

    def __init__(self) -> None:
        self._store: SettingsStore | None = None
        self._state: McpAuthState | None = None
        self._tools: dict[str, Any] = {}
        self._manager: StreamableHTTPSessionManager | None = None
        self._asgi: StreamableHTTPASGIApp | None = None
        self._run_context: Any = None
        self._replay: dict[str, tuple[float, CallToolResult]] = {}

    async def start(
        self,
        store: SettingsStore,
        state: McpAuthState,
        knowledge_root: Path,
        runtime: Any,
    ) -> None:
        self._store = store
        self._state = state
        self._replay.clear()
        tools = knowledge_mcp.external_tools(knowledge_root, runtime)
        self._tools = {tool.name: tool for tool in tools}
        server = Server(
            name="knowledge",
            version="1.0",
            instructions=knowledge_mcp.KNOWLEDGE_INSTRUCTIONS,
            on_list_tools=self._list_tools,
            on_call_tool=self._call_tool,
        )
        self._manager = StreamableHTTPSessionManager(
            app=server,
            stateless=True,
            json_response=True,
        )
        self._asgi = StreamableHTTPASGIApp(self._manager)
        self._run_context = self._manager.run()
        await self._run_context.__aenter__()
        logger.info("mcp gateway started with %d tools", len(self._tools))

    async def stop(self) -> None:
        if self._run_context is not None:
            try:
                await self._run_context.__aexit__(None, None, None)
            finally:
                self._run_context = None

    async def _list_tools(self, _context: Any, _params: Any) -> ListToolsResult:
        scopes = _current_scopes()
        tools: list[Tool] = []
        for name, tool in self._tools.items():
            if TOOL_SCOPES.get(name) not in scopes:
                continue
            schema = tool.input_schema if isinstance(tool.input_schema, dict) else {}
            tools.append(
                Tool(
                    name=name,
                    description=tool.description or "",
                    input_schema=schema or {"type": "object"},
                    annotations=ToolAnnotations(
                        read_only_hint=name in READONLY_TOOL_NAMES,
                        destructive_hint=(
                            True if name in DESTRUCTIVE_TOOL_NAMES else None
                        ),
                    ),
                )
            )
        return ListToolsResult(tools=tools)

    async def _call_tool(self, _context: Any, params: Any) -> CallToolResult:
        name = str(getattr(params, "name", "") or "")
        info = _token_info.get()
        scopes = _current_scopes()
        started = time.monotonic()
        tool = self._tools.get(name)
        scope = TOOL_SCOPES.get(name)
        if tool is None or scope not in scopes:
            _audit(info, name, started, 0, "denied")
            raise MCPError(INVALID_PARAMS, f"工具不可用：{name}")
        arguments = getattr(params, "arguments", None) or {}
        audit_path = _audit_path(scope, arguments)
        replay_key = (
            _replay_key(info, name, arguments)
            if scope in IDEMPOTENT_TOOL_SCOPES
            else None
        )
        if replay_key is not None:
            cached = self._replay_get(replay_key)
            if cached is not None:
                _audit(
                    info,
                    name,
                    started,
                    _content_bytes(cached),
                    "replayed",
                    audit_path,
                )
                return cached
        try:
            result = await tool.handler(dict(arguments))
        except Exception:
            _audit(info, name, started, 0, "error", audit_path)
            logger.exception("mcp tool call failed: %s", name)
            raise MCPError(-32603, "工具调用失败") from None
        payload = (
            CallToolResult.model_validate(result)
            if isinstance(result, dict)
            else result
        )
        payload, truncated = _truncate_text(payload)
        if truncated:
            logger.warning("mcp tool result truncated: %s", name)
        if replay_key is not None and not payload.is_error:
            self._replay_put(replay_key, payload)
        _audit(
            info, name, started, _content_bytes(payload), "ok", audit_path
        )
        return payload

    def _replay_get(self, key: str) -> CallToolResult | None:
        entry = self._replay.get(key)
        if entry is None:
            return None
        expires_at, payload = entry
        if expires_at <= time.monotonic():
            self._replay.pop(key, None)
            return None
        return payload

    def _replay_put(self, key: str, payload: CallToolResult) -> None:
        now = time.monotonic()
        if len(self._replay) >= IDEMPOTENCY_MAX_ENTRIES:
            for stale in [
                existing
                for existing, (expires_at, _) in self._replay.items()
                if expires_at <= now
            ]:
                self._replay.pop(stale, None)
        while len(self._replay) >= IDEMPOTENCY_MAX_ENTRIES:
            oldest = next(iter(self._replay), None)
            if oldest is None:
                break
            self._replay.pop(oldest, None)
        self._replay[key] = (now + IDEMPOTENCY_TTL_SECONDS, payload)

    async def dispatch(self, scope, receive, send) -> None:
        """ASGI entry point: auth/gates here, protocol handling in the SDK."""
        if scope["type"] != "http":
            return
        request = Request(scope, receive=receive)
        if request.method != "POST":
            await Response(status_code=405, headers={"Allow": "POST"})(
                scope, receive, send
            )
            return
        if self._store is None or self._state is None or self._asgi is None:
            await Response(status_code=404)(scope, receive, send)
            return
        section = (await self._store.get()).mcp_endpoint
        if not section.enabled or not section.public_base_url:
            await Response(status_code=404)(scope, receive, send)
            return
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            await Response(status_code=403)(scope, receive, send)
            return
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        info = (
            await mcp_oauth.validate_access_token(self._state, token)
            if token
            else None
        )
        if info is None or info.get("issuer") != endpoint_base(section):
            metadata_url = (
                endpoint_base(section)
                + "/.well-known/oauth-protected-resource"
            )
            await Response(
                status_code=401,
                headers={
                    "WWW-Authenticate": (
                        f'Bearer resource_metadata="{metadata_url}", '
                        'scope="knowledge:read knowledge:write knowledge:danger"'
                    )
                },
            )(scope, receive, send)
            return
        token_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if not REQUEST_RATE_LIMITER.allow(token_key[:16]):
            await Response(
                status_code=429, headers={"Retry-After": "60"}
            )(scope, receive, send)
            return
        info = {
            **info,
            "token_hash_prefix": token_key[:8],
            "token_key": token_key,
        }
        reset_token = _token_info.set(info)
        try:
            await self._asgi(scope, receive, send)
        finally:
            _token_info.reset(reset_token)


class GatewayASGI:
    """Starlette route endpoint; keeps the ASGI callable out of FastAPI's
    request/response machinery."""

    def __init__(self, gateway: McpGateway) -> None:
        self._gateway = gateway

    async def __call__(self, scope, receive, send) -> None:
        await self._gateway.dispatch(scope, receive, send)


def _current_scopes() -> set[str]:
    info = _token_info.get()
    if not isinstance(info, dict):
        return set()
    scopes = info.get("scopes")
    return set(scopes) if isinstance(scopes, list) else set()


def _content_bytes(result: Any) -> int:
    total = 0
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            total += len(text.encode("utf-8"))
        data = getattr(block, "data", None)
        if isinstance(data, str):
            total += len(data)
    return total


def _replay_key(
    info: dict[str, Any] | None, tool_name: str, arguments: Any
) -> str:
    token_key = (info or {}).get("token_key") or (info or {}).get(
        "token_hash_prefix", ""
    )
    material = json.dumps(
        [token_key, tool_name, arguments],
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _truncate_text(result: CallToolResult) -> tuple[CallToolResult, bool]:
    remaining = MAX_TEXT_RESULT_BYTES
    truncated = False
    blocks: list[Any] = []
    for block in result.content or []:
        if not isinstance(block, TextContent):
            blocks.append(block)
            continue
        if truncated:
            continue
        encoded = block.text.encode("utf-8")
        if len(encoded) > remaining:
            cut = encoded[:remaining].decode("utf-8", "ignore")
            blocks.append(
                TextContent(
                    type="text",
                    text=cut + "\n\n（结果超过 512 KiB，已截断。）",
                )
            )
            truncated = True
            remaining = 0
            continue
        remaining -= len(encoded)
        blocks.append(block)
    if not truncated:
        return result, False
    return result.model_copy(update={"content": blocks}), True


def _clean_audit_value(value: str) -> str:
    return value.replace("\r", "\\r").replace("\n", "\\n")[:200]


def _audit_path(scope: str | None, arguments: Any) -> str:
    if scope not in IDEMPOTENT_TOOL_SCOPES or not isinstance(arguments, dict):
        return ""
    parts: list[str] = []
    for key in ("path", "new_path", "target_dir"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            parts.append(f"{key}={_clean_audit_value(value)}")
    paths = arguments.get("paths")
    if isinstance(paths, list):
        cleaned = [
            _clean_audit_value(item)
            for item in paths
            if isinstance(item, str) and item
        ]
        if cleaned:
            parts.append("paths=" + ",".join(cleaned[:50]))
    return " ".join(parts)


def _audit(
    info: dict[str, Any] | None,
    tool_name: str,
    started: float,
    size: int,
    status: str,
    path: str = "",
) -> None:
    payload = info or {}
    audit_logger.info(
        "client=%s token_hash=%s tool=%s%s scopes=%s status=%s duration_ms=%d bytes=%d",
        payload.get("client_id", ""),
        payload.get("token_hash_prefix", ""),
        tool_name,
        f" {path}" if path else "",
        ",".join(sorted(payload.get("scopes") or [])),
        status,
        int((time.monotonic() - started) * 1000),
        size,
    )
