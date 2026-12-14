from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import ipaddress
import json
import secrets
import socket
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from app.services.mcp_state import McpAuthState
from app.services.settings_store import McpEndpointSection, PreRegisteredClientSection

READ_SCOPE = "knowledge:read"
WRITE_SCOPE = "knowledge:write"
DANGER_SCOPE = "knowledge:danger"
SUPPORTED_SCOPES: tuple[str, ...] = (READ_SCOPE, WRITE_SCOPE, DANGER_SCOPE)
DEFAULT_SELECTED_SCOPES: tuple[str, ...] = (READ_SCOPE, WRITE_SCOPE)
ACCESS_TOKEN_TTL_SECONDS = 3600
REFRESH_TOKEN_TTL_SECONDS = 30 * 24 * 3600
AUTHORIZATION_CODE_TTL_SECONDS = 60


def endpoint_base(section: McpEndpointSection) -> str:
    return section.public_base_url.rstrip("/")


def resource_url(section: McpEndpointSection) -> str:
    return f"{endpoint_base(section)}/mcp"


def authorization_server_metadata(section: McpEndpointSection) -> dict[str, Any]:
    base = endpoint_base(section)
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "scopes_supported": list(SUPPORTED_SCOPES),
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


def protected_resource_metadata(section: McpEndpointSection) -> dict[str, Any]:
    return {
        "resource": resource_url(section),
        "authorization_servers": [endpoint_base(section)],
        "scopes_supported": list(SUPPORTED_SCOPES),
        "bearer_methods_supported": ["header"],
    }


def parse_scopes(raw: str) -> list[str]:
    """Parse a space-delimited scope request into canonical order.

    An empty request means "all supported scopes"; unknown scopes are rejected
    so a client cannot silently widen or smuggle permissions.
    """
    values = [item for item in (raw or "").split() if item]
    if not values:
        return list(SUPPORTED_SCOPES)
    unknown = [item for item in values if item not in SUPPORTED_SCOPES]
    if unknown:
        raise ValueError("unsupported scope: " + ", ".join(unknown))
    return [scope for scope in SUPPORTED_SCOPES if scope in values]


def find_client(
    section: McpEndpointSection, client_id: str
) -> PreRegisteredClientSection | None:
    for client in section.pre_registered_clients:
        if client.client_id == client_id:
            return client
    return None


CIMD_CACHE_TTL_SECONDS = 3600
CIMD_MAX_BYTES = 64 * 1024
CIMD_TIMEOUT_SECONDS = 5.0


async def _cimd_url_allowed(url: str) -> bool:
    """Only public HTTPS origins may be fetched as client metadata documents.

    Resolving every address keeps a hostname from pointing at loopback or the
    LAN; there is no redirect following and non-default ports are rejected.
    """
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return False
    if parts.username or parts.password:
        return False
    if parts.port not in (None, 443):
        return False
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port or 443, type=socket.SOCK_STREAM
        )
    except OSError:
        return False
    for info in infos:
        try:
            address = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if not address.is_global:
            return False
    return True


async def _fetch_cimd_document(url: str) -> dict[str, Any] | None:
    if not await _cimd_url_allowed(url):
        return None
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(CIMD_TIMEOUT_SECONDS),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            async with client.stream(
                "GET", url, headers={"Accept": "application/json"}
            ) as response:
                if response.status_code != 200:
                    return None
                if "json" not in response.headers.get("content-type", ""):
                    return None
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > CIMD_MAX_BYTES:
                        return None
                    chunks.append(chunk)
    except httpx.HTTPError:
        return None
    try:
        document = json.loads(b"".join(chunks))
    except ValueError:
        return None
    return document if isinstance(document, dict) else None


def _client_from_cimd(
    client_id: str, document: dict[str, Any]
) -> PreRegisteredClientSection | None:
    declared = document.get("client_id")
    if declared is not None and declared != client_id:
        return None
    redirect_uris = document.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not redirect_uris:
        return None
    cleaned: list[str] = []
    for uri in redirect_uris:
        if not isinstance(uri, str) or not valid_redirect_uri(uri):
            return None
        cleaned.append(uri)
    method = document.get("token_endpoint_auth_method")
    if method not in (None, "none"):
        return None
    name = str(document.get("client_name") or "")[:200]
    return PreRegisteredClientSection(
        client_id=client_id, client_name=name, redirect_uris=cleaned
    )


async def _resolve_cimd_client(
    state: McpAuthState, client_id: str
) -> PreRegisteredClientSection | None:
    now = time.time()
    raw = await state.read()
    cache = raw.get("cimd_cache")
    if isinstance(cache, dict):
        entry = cache.get(client_id)
        if (
            isinstance(entry, dict)
            and float(entry.get("fetched_at") or 0) + CIMD_CACHE_TTL_SECONDS > now
            and isinstance(entry.get("document"), dict)
        ):
            return _client_from_cimd(client_id, entry["document"])
    document = await _fetch_cimd_document(client_id)
    if document is None:
        return None
    client = _client_from_cimd(client_id, document)
    if client is None:
        return None

    def mutate(data: dict[str, Any]) -> None:
        stored = data.get("cimd_cache")
        if not isinstance(stored, dict):
            stored = {}
            data["cimd_cache"] = stored
        stored[client_id] = {"document": document, "fetched_at": now}

    await state.update(mutate)
    return client


async def _resolve_dcr_client(
    state: McpAuthState, client_id: str
) -> PreRegisteredClientSection | None:
    raw = await state.read()
    clients = raw.get("dcr_clients")
    if not isinstance(clients, dict):
        return None
    entry = clients.get(client_id)
    if not isinstance(entry, dict):
        return None
    redirect_uris = entry.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not redirect_uris:
        return None
    try:
        return PreRegisteredClientSection(
            client_id=client_id,
            client_name=str(entry.get("client_name") or "")[:200],
            redirect_uris=[str(uri) for uri in redirect_uris],
        )
    except ValueError:
        return None


async def resolve_client(
    section: McpEndpointSection,
    state: McpAuthState,
    client_id: str,
) -> PreRegisteredClientSection | None:
    """Find a client in the pre-registered list, DCR state, or a CIMD URL."""
    if not client_id:
        return None
    client = find_client(section, client_id)
    if client is not None:
        return client
    client = await _resolve_dcr_client(state, client_id)
    if client is not None:
        return client
    if client_id.startswith("https://"):
        return await _resolve_cimd_client(state, client_id)
    return None


async def register_dcr_client(
    state: McpAuthState, *, client_name: str, redirect_uris: list[str]
) -> str:
    client_id = "dcr_" + secrets.token_hex(12)
    stamp = _now_iso()

    def mutate(raw: dict[str, Any]) -> None:
        clients = raw.get("dcr_clients")
        if not isinstance(clients, dict):
            clients = {}
            raw["dcr_clients"] = clients
        clients[client_id] = {
            "client_name": client_name,
            "redirect_uris": list(redirect_uris),
            "created_at": stamp,
        }

    await state.update(mutate)
    return client_id


def redirect_uri_allowed(client: PreRegisteredClientSection, redirect_uri: str) -> bool:
    return bool(redirect_uri) and redirect_uri in client.redirect_uris


LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def valid_redirect_uri(uri: str) -> bool:
    """https anywhere, or http on a loopback host (RFC 8252 desktop clients)."""
    if not uri:
        return False
    parts = urlsplit(uri)
    if not parts.netloc or not parts.hostname:
        return False
    if parts.username or parts.password or parts.fragment:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS


def authorized_clients(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Project persisted grants into the management API's client list."""
    grants = raw.get("grants")
    if not isinstance(grants, list):
        return []
    clients: list[dict[str, Any]] = []
    for grant in grants:
        if not isinstance(grant, dict):
            continue
        clients.append(
            {
                "client_id": grant.get("client_id", ""),
                "client_name": grant.get("client_name", ""),
                "scopes": grant.get("scopes", []),
                "created_at": grant.get("created_at"),
                "last_used_at": grant.get("last_used_at"),
            }
        )
    return clients


def append_query(uri: str, params: dict[str, str]) -> str:
    parts = urlsplit(uri)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    for key, value in params.items():
        if value:
            query[key] = value
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_pkce(code_verifier: str, code_challenge: str) -> bool:
    if not code_verifier or not code_challenge:
        return False
    digest = hashlib.sha256(code_verifier.encode("utf-8")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(expected, code_challenge)


_authorization_codes: dict[str, dict[str, Any]] = {}


def reset_authorization_codes() -> None:
    """Test hook; codes live in memory for at most one minute."""
    _authorization_codes.clear()


def issue_authorization_code(
    *,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    scopes: list[str],
    resource: str,
) -> str:
    code = secrets.token_urlsafe(32)
    _authorization_codes[code] = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": code_challenge,
        "scopes": list(scopes),
        "resource": resource,
        "expires_at": time.time() + AUTHORIZATION_CODE_TTL_SECONDS,
    }
    return code


def consume_authorization_code(code: str) -> dict[str, Any] | None:
    entry = _authorization_codes.pop(code or "", None)
    if entry is None:
        return None
    if float(entry.get("expires_at", 0)) < time.time():
        return None
    return entry


def _token_entry(
    token: str,
    *,
    now: float,
    ttl_seconds: float,
    scopes: list[str],
    resource: str,
    pair: str,
    track_usage: bool = False,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "hash": _hash_token(token),
        "expires_at": now + ttl_seconds,
        "scopes": list(scopes),
        "resource": resource,
        "pair": pair,
    }
    if track_usage:
        entry["last_used_at"] = None
    return entry


async def issue_tokens(
    state: McpAuthState,
    *,
    issuer: str,
    client: PreRegisteredClientSection,
    scopes: list[str],
    resource: str,
) -> dict[str, Any]:
    """Mint an access/refresh pair and persist only their hashes."""
    access_token = secrets.token_urlsafe(32)
    refresh_token = secrets.token_urlsafe(48)
    now = time.time()
    # Access and refresh tokens minted together share a pair id so rotating a
    # refresh token can retire exactly the access token it was issued with.
    pair = secrets.token_hex(8)
    access_entry = _token_entry(
        access_token,
        now=now,
        ttl_seconds=ACCESS_TOKEN_TTL_SECONDS,
        scopes=scopes,
        resource=resource,
        pair=pair,
        track_usage=True,
    )
    refresh_entry = _token_entry(
        refresh_token,
        now=now,
        ttl_seconds=REFRESH_TOKEN_TTL_SECONDS,
        scopes=scopes,
        resource=resource,
        pair=pair,
    )
    stamp = _now_iso()

    def mutate(raw: dict[str, Any]) -> None:
        raw["issuer"] = issuer
        grants = raw.get("grants")
        if not isinstance(grants, list):
            grants = []
            raw["grants"] = grants
        grant = next(
            (
                item
                for item in grants
                if isinstance(item, dict) and item.get("client_id") == client.client_id
            ),
            None,
        )
        if grant is None:
            grant = {
                "client_id": client.client_id,
                "client_name": client.client_name,
                "redirect_uris": list(client.redirect_uris),
                "scopes": list(scopes),
                "created_at": stamp,
                "last_used_at": None,
                "access_tokens": [],
                "refresh_tokens": [],
            }
            grants.append(grant)
        else:
            grant["client_name"] = client.client_name
            grant["redirect_uris"] = list(client.redirect_uris)
            grant["scopes"] = list(scopes)
            # A new consent replaces the authorization: credentials from an
            # earlier consent must not outlive a narrower grant.
            grant["access_tokens"] = []
            grant["refresh_tokens"] = []
        grant["access_tokens"].append(access_entry)
        grant["refresh_tokens"].append(refresh_entry)

    await state.update(mutate)
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "refresh_token": refresh_token,
        "scope": " ".join(scopes),
    }


async def validate_access_token(
    state: McpAuthState, token: str
) -> dict[str, Any] | None:
    if not token:
        return None
    digest = _hash_token(token)
    raw = await state.read()
    grants = raw.get("grants")
    if not isinstance(grants, list):
        return None
    now = time.time()
    issuer = str(raw.get("issuer") or "")
    for grant in grants:
        if not isinstance(grant, dict):
            continue
        entries = grant.get("access_tokens")
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            stored = str(entry.get("hash") or "")
            if not stored or not secrets.compare_digest(stored, digest):
                continue
            if float(entry.get("expires_at") or 0) < now:
                return None
            scopes = entry.get("scopes")
            if not isinstance(scopes, list):
                scopes = grant.get("scopes") if isinstance(grant.get("scopes"), list) else []
            return {
                "client_id": str(grant.get("client_id") or ""),
                "client_name": str(grant.get("client_name") or ""),
                "scopes": [str(scope) for scope in scopes],
                "issuer": issuer,
                "expires_at": entry.get("expires_at"),
            }
    return None


class SlidingWindowLimiter:
    """Process-local sliding-window throttle for OAuth and gateway requests."""

    def __init__(self, limit: int, window_seconds: float = 60.0) -> None:
        self._limit = limit
        self._window = window_seconds
        self._events: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self._window
        events = self._events.setdefault(key, [])
        while events and events[0] < cutoff:
            events.pop(0)
        if len(events) >= self._limit:
            return False
        events.append(now)
        return True

    def set_limit(self, limit: int) -> None:
        self._limit = limit

    def reset(self) -> None:
        self._events.clear()


TOKEN_RATE_LIMITER = SlidingWindowLimiter(limit=20)
REGISTER_RATE_LIMITER = SlidingWindowLimiter(limit=10)


def reset_rate_limits() -> None:
    """Test hook for the token and registration throttles."""
    TOKEN_RATE_LIMITER.reset()
    REGISTER_RATE_LIMITER.reset()


async def rotate_refresh_token(
    state: McpAuthState,
    *,
    refresh_token: str,
    client_id: str,
    resource: str,
) -> dict[str, Any] | None:
    """Exchange a refresh token for a new pair, retiring the old one.

    Rotation is atomic under the state lock: a refresh token can be redeemed
    once, and the access token minted with it stops working immediately.
    """
    digest = _hash_token(refresh_token)
    now = time.time()
    outcome: dict[str, Any] | None = None

    def mutate(raw: dict[str, Any]) -> None:
        nonlocal outcome
        grants = raw.get("grants")
        if not isinstance(grants, list):
            return
        for grant in grants:
            if not isinstance(grant, dict):
                continue
            if grant.get("client_id") != client_id:
                continue
            entries = grant.get("refresh_tokens")
            if not isinstance(entries, list):
                continue
            for index, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    continue
                stored = str(entry.get("hash") or "")
                if not stored or not secrets.compare_digest(stored, digest):
                    continue
                if float(entry.get("expires_at") or 0) < now:
                    return
                stored_resource = str(entry.get("resource") or "")
                if resource and stored_resource and resource != stored_resource:
                    return
                scopes = entry.get("scopes")
                if not isinstance(scopes, list):
                    scopes = (
                        grant.get("scopes")
                        if isinstance(grant.get("scopes"), list)
                        else []
                    )
                pair = entry.get("pair")
                del entries[index]
                accesses = grant.get("access_tokens")
                if isinstance(accesses, list) and pair:
                    grant["access_tokens"] = [
                        item
                        for item in accesses
                        if not (isinstance(item, dict) and item.get("pair") == pair)
                    ]
                new_access = secrets.token_urlsafe(32)
                new_refresh = secrets.token_urlsafe(48)
                new_pair = secrets.token_hex(8)
                access_entry = _token_entry(
                    new_access,
                    now=now,
                    ttl_seconds=ACCESS_TOKEN_TTL_SECONDS,
                    scopes=scopes,
                    resource=stored_resource,
                    pair=new_pair,
                    track_usage=True,
                )
                refresh_entry = _token_entry(
                    new_refresh,
                    now=now,
                    ttl_seconds=REFRESH_TOKEN_TTL_SECONDS,
                    scopes=scopes,
                    resource=stored_resource,
                    pair=new_pair,
                )
                grant.setdefault("access_tokens", []).append(access_entry)
                entries.append(refresh_entry)
                grant["last_used_at"] = _now_iso()
                outcome = {
                    "access_token": new_access,
                    "token_type": "Bearer",
                    "expires_in": ACCESS_TOKEN_TTL_SECONDS,
                    "refresh_token": new_refresh,
                    "scope": " ".join(str(scope) for scope in scopes),
                }
                return

    await state.update(mutate)
    return outcome


async def revoke_client(state: McpAuthState, client_id: str) -> bool:
    """Remove one client's grant and every token under it."""
    removed = False

    def mutate(raw: dict[str, Any]) -> None:
        nonlocal removed
        grants = raw.get("grants")
        if not isinstance(grants, list):
            return
        kept = [
            item
            for item in grants
            if not (isinstance(item, dict) and item.get("client_id") == client_id)
        ]
        removed = len(kept) != len(grants)
        raw["grants"] = kept

    if not client_id:
        return False
    await state.update(mutate)
    return removed


async def revoke_all(state: McpAuthState) -> None:
    """Drop every grant and token; used when the endpoint is disabled or
    moved to a different public base URL."""
    def mutate(raw: dict[str, Any]) -> None:
        raw["issuer"] = ""
        raw["grants"] = []

    await state.update(mutate)


_CONSENT_STYLE = """
body{margin:0;font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;
background:#0f1115;color:#e7e9ee;display:flex;justify-content:center;padding:48px 16px}
.card{width:100%;max-width:460px;background:#171a21;border:1px solid #2a2f3a;border-radius:14px;padding:28px}
h1{font-size:18px;margin:0 0 6px}p{color:#9aa3b2;font-size:13px;line-height:1.6;margin:8px 0}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;word-break:break-all;color:#c7cdd8}
label.scope{display:flex;gap:10px;align-items:flex-start;border:1px solid #2a2f3a;border-radius:10px;
padding:10px 12px;margin:8px 0;font-size:13px}
label.scope small{display:block;color:#9aa3b2;font-size:11px;margin-top:2px}
.actions{display:flex;gap:10px;margin-top:18px}
button{border:0;border-radius:9px;padding:10px 16px;font-size:13px;cursor:pointer}
.allow{background:#3b82f6;color:#fff}.deny{background:#262b35;color:#e7e9ee}
.error{color:#f87171;font-size:13px}
"""

_SCOPE_DESCRIPTIONS = {
    READ_SCOPE: (
        "list、read、search、find、glob、random、status："
        "列出目录、检索、读取笔记、按标签过滤、随机抽一篇、查看同步状态"
    ),
    WRITE_SCOPE: (
        "create、update、append、copy、move、move_many："
        "新建、片段修改、追加、复制、移动笔记"
    ),
    DANGER_SCOPE: (
        "remove、remove_attachment："
        "删除单篇笔记与附件（不可撤销；同步会在两轮确认后传播）"
    ),
}


def render_consent_page(
    *,
    client_name: str,
    client_id: str,
    redirect_uri: str,
    offered_scopes: list[str],
    selected_scopes: list[str],
    hidden: dict[str, str],
    error: str = "",
) -> str:
    redirect_host = urlsplit(redirect_uri).netloc or redirect_uri
    scope_html = []
    for scope in offered_scopes:
        checked = " checked" if scope in selected_scopes else ""
        scope_html.append(
            "<label class=\"scope\">"
            f"<input type=\"checkbox\" name=\"scope\" value=\"{html.escape(scope)}\"{checked}>"
            f"<span><strong>{html.escape(scope)}</strong>"
            f"<small>{html.escape(_SCOPE_DESCRIPTIONS.get(scope, ''))}</small>"
            "</span></label>"
        )
    hidden_html = "".join(
        f"<input type=\"hidden\" name=\"{html.escape(key)}\" value=\"{html.escape(value)}\">"
        for key, value in hidden.items()
        if key
    )
    error_html = f"<p class=\"error\">{html.escape(error)}</p>" if error else ""
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>授权 MCP 接入点</title><style>{_CONSENT_STYLE}</style></head>
<body><div class="card">
<h1>授权一个 MCP 客户端</h1>
<p><strong>{html.escape(client_name or client_id)}</strong> 请求访问你的知识库工具。</p>
<p>回跳地址：<span class="mono">{html.escape(redirect_host)}</span></p>
<p class="mono">{html.escape(redirect_uri)}</p>
{error_html}
<form method="post" action="/oauth/authorize">
{hidden_html}
<p>选择授权范围（未授予的工具不会出现在客户端里）：</p>
{''.join(scope_html)}
<div class="actions">
<button class="allow" type="submit" name="decision" value="allow">允许</button>
<button class="deny" type="submit" name="decision" value="deny">拒绝</button>
</div>
</form>
</div></body></html>"""


def render_error_page(message: str) -> str:
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>授权失败</title>
<style>{_CONSENT_STYLE}</style></head>
<body><div class="card"><h1>授权失败</h1>
<p class="error">{html.escape(message)}</p></div></body></html>"""
