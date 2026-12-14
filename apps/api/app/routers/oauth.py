from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.auth import is_authenticated
from app.services import mcp_oauth
from app.services.mcp_oauth import (
    DEFAULT_SELECTED_SCOPES,
    append_query,
    endpoint_base,
    issue_authorization_code,
    parse_scopes,
    redirect_uri_allowed,
    render_consent_page,
    render_error_page,
    resource_url,
    verify_pkce,
)
from app.services.mcp_state import McpAuthState, get_mcp_state
from app.services.settings_store import (
    McpEndpointSection,
    PreRegisteredClientSection,
    SettingsStore,
    get_settings_store,
)

router = APIRouter(tags=["oauth"])
_NO_STORE = {"Cache-Control": "no-store"}


def _store(request: Request) -> SettingsStore:
    store = getattr(request.app.state, "settings_store", None)
    return store if store is not None else get_settings_store()


def _state(request: Request) -> McpAuthState:
    state = getattr(request.app.state, "mcp_state", None)
    return state if state is not None else get_mcp_state()


async def _enabled_section(request: Request) -> McpEndpointSection:
    section = (await _store(request).get()).mcp_endpoint
    if not section.enabled or not section.public_base_url:
        raise HTTPException(status_code=404, detail="not found")
    return section


def _login_redirect(request: Request) -> RedirectResponse:
    target = request.url.path
    if request.url.query:
        target = f"{target}?{request.url.query}"
    return RedirectResponse(
        url=f"/?next={quote(target, safe='')}", status_code=302
    )


def _error_page(status_code: int, message: str) -> HTMLResponse:
    return HTMLResponse(
        render_error_page(message), status_code=status_code, headers=_NO_STORE
    )


def _oauth_error(status_code: int, error: str, description: str = "") -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=status_code,
        headers=_NO_STORE,
    )


def _valid_challenge(value: str) -> bool:
    return 43 <= len(value) <= 128


async def _authorize_client(
    request: Request,
    section: McpEndpointSection,
    *,
    response_type: str,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    code_challenge_method: str,
    resource: str,
) -> tuple[PreRegisteredClientSection | None, str | None]:
    if response_type != "code":
        return None, "response_type 必须是 code。"
    client = await mcp_oauth.resolve_client(
        section, _state(request), client_id
    )
    if client is None:
        return None, "客户端未注册。"
    if not redirect_uri_allowed(client, redirect_uri):
        return client, "redirect_uri 与注册值不一致。"
    if code_challenge_method != "S256" or not _valid_challenge(code_challenge):
        return client, "需要 PKCE 的 S256 code_challenge。"
    if resource != resource_url(section):
        return client, "resource 与接入点不一致。"
    return client, None


@router.get("/.well-known/oauth-authorization-server")
async def authorization_server_metadata(request: Request) -> JSONResponse:
    section = await _enabled_section(request)
    return JSONResponse(mcp_oauth.authorization_server_metadata(section))


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource_metadata(request: Request) -> JSONResponse:
    section = await _enabled_section(request)
    return JSONResponse(mcp_oauth.protected_resource_metadata(section))


@router.post("/oauth/register")
async def register_client(request: Request) -> JSONResponse:
    await _enabled_section(request)
    client_host = request.client.host if request.client else "unknown"
    if not mcp_oauth.REGISTER_RATE_LIMITER.allow(client_host):
        return _oauth_error(429, "too_many_requests", "注册请求过于频繁，请稍后再试")
    try:
        payload = await request.json()
    except ValueError:
        return _oauth_error(400, "invalid_client_metadata", "请求体必须是 JSON")
    if not isinstance(payload, dict):
        return _oauth_error(400, "invalid_client_metadata")
    method = payload.get("token_endpoint_auth_method", "none")
    if method not in (None, "none"):
        return _oauth_error(
            400, "invalid_client_metadata", "只支持 public client（none）"
        )
    redirect_uris = payload.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not redirect_uris:
        return _oauth_error(400, "invalid_redirect_uri", "至少需要一个 redirect URI")
    cleaned: list[str] = []
    for uri in redirect_uris:
        if not isinstance(uri, str) or not mcp_oauth.valid_redirect_uri(uri):
            return _oauth_error(
                400,
                "invalid_redirect_uri",
                "redirect URI 必须是 https URL，或 http 的本机环回地址",
            )
        cleaned.append(uri)
    client_name = str(payload.get("client_name") or "")[:200]
    client_id = await mcp_oauth.register_dcr_client(
        _state(request),
        client_name=client_name,
        redirect_uris=cleaned,
    )
    return JSONResponse(
        {
            "client_id": client_id,
            "client_name": client_name,
            "redirect_uris": cleaned,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
        status_code=201,
        headers=_NO_STORE,
    )


@router.get("/oauth/authorize")
async def authorize_get(request: Request) -> HTMLResponse:
    section = await _enabled_section(request)
    if not is_authenticated(request):
        return _login_redirect(request)
    params = request.query_params
    client_id = params.get("client_id", "")
    redirect_uri = params.get("redirect_uri", "")
    resource = params.get("resource", "")
    code_challenge = params.get("code_challenge", "")
    code_challenge_method = params.get("code_challenge_method", "")
    client, problem = await _authorize_client(
        request,
        section,
        response_type=params.get("response_type", ""),
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        resource=resource,
    )
    if problem or client is None:
        return _error_page(400, problem or "客户端未注册。")
    try:
        requested = parse_scopes(params.get("scope", ""))
    except ValueError as exc:
        return _error_page(400, str(exc))
    selected = [scope for scope in DEFAULT_SELECTED_SCOPES if scope in requested]
    page = render_consent_page(
        client_name=client.client_name,
        client_id=client.client_id,
        redirect_uri=redirect_uri,
        offered_scopes=requested,
        selected_scopes=selected,
        hidden={
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": params.get("state", ""),
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
            "resource": resource,
            "requested_scope": params.get("scope", ""),
        },
    )
    return HTMLResponse(page, headers=_NO_STORE)


@router.post("/oauth/authorize")
async def authorize_post(request: Request):
    section = await _enabled_section(request)
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="authentication required")
    form = await request.form()
    client_id = str(form.get("client_id") or "")
    redirect_uri = str(form.get("redirect_uri") or "")
    resource = str(form.get("resource") or "")
    code_challenge = str(form.get("code_challenge") or "")
    code_challenge_method = str(form.get("code_challenge_method") or "")
    state_value = str(form.get("state") or "")
    client, problem = await _authorize_client(
        request,
        section,
        response_type="code",
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        resource=resource,
    )
    if problem or client is None:
        return _error_page(400, problem or "客户端未注册。")
    issuer = endpoint_base(section)
    if str(form.get("decision") or "") != "allow":
        return RedirectResponse(
            url=append_query(
                redirect_uri,
                {"error": "access_denied", "state": state_value, "iss": issuer},
            ),
            status_code=302,
        )
    try:
        offered = parse_scopes(str(form.get("requested_scope") or ""))
    except ValueError as exc:
        return _error_page(400, str(exc))
    checked = set(str(value) for value in form.getlist("scope"))
    granted = [scope for scope in offered if scope in checked]
    code = issue_authorization_code(
        client_id=client.client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        scopes=granted,
        resource=resource,
    )
    return RedirectResponse(
        url=append_query(
            redirect_uri,
            {"code": code, "state": state_value, "iss": issuer},
        ),
        status_code=302,
    )


@router.post("/oauth/token")
async def token_endpoint(request: Request) -> JSONResponse:
    section = await _enabled_section(request)
    form = await request.form()
    client_id = str(form.get("client_id") or "")
    if not mcp_oauth.TOKEN_RATE_LIMITER.allow(client_id or "anonymous"):
        return _oauth_error(429, "too_many_requests", "请求过于频繁，请稍后再试")
    grant_type = str(form.get("grant_type") or "")
    if grant_type == "authorization_code":
        return await _exchange_code(request, section, form)
    if grant_type == "refresh_token":
        return await _refresh_tokens(request, section, form, client_id)
    return _oauth_error(400, "unsupported_grant_type")


async def _exchange_code(
    request: Request, section: McpEndpointSection, form: Any
) -> JSONResponse:
    client_id = str(form.get("client_id") or "")
    code = str(form.get("code") or "")
    redirect_uri = str(form.get("redirect_uri") or "")
    code_verifier = str(form.get("code_verifier") or "")
    resource = str(form.get("resource") or "")
    entry = mcp_oauth.consume_authorization_code(code)
    if entry is None:
        return _oauth_error(400, "invalid_grant", "授权码无效或已过期")
    if entry.get("client_id") != client_id:
        return _oauth_error(400, "invalid_grant")
    if entry.get("redirect_uri") != redirect_uri:
        return _oauth_error(400, "invalid_grant", "redirect_uri 不一致")
    if resource != entry.get("resource"):
        return _oauth_error(400, "invalid_target", "resource 不一致")
    if not verify_pkce(code_verifier, str(entry.get("code_challenge") or "")):
        return _oauth_error(400, "invalid_grant", "PKCE 校验失败")
    client = await mcp_oauth.resolve_client(
        section, _state(request), client_id
    )
    if client is None:
        return _oauth_error(400, "invalid_client")
    scopes = entry.get("scopes")
    if not isinstance(scopes, list):
        return _oauth_error(400, "invalid_grant")
    tokens = await mcp_oauth.issue_tokens(
        _state(request),
        issuer=endpoint_base(section),
        client=client,
        scopes=[str(scope) for scope in scopes],
        resource=str(entry.get("resource") or resource_url(section)),
    )
    return JSONResponse(tokens, headers=_NO_STORE)


async def _refresh_tokens(
    request: Request, section: McpEndpointSection, form: Any, client_id: str
) -> JSONResponse:
    client = await mcp_oauth.resolve_client(
        section, _state(request), client_id
    )
    if client is None:
        return _oauth_error(400, "invalid_client")
    tokens = await mcp_oauth.rotate_refresh_token(
        _state(request),
        refresh_token=str(form.get("refresh_token") or ""),
        client_id=client_id,
        resource=str(form.get("resource") or ""),
    )
    if tokens is None:
        return _oauth_error(400, "invalid_grant", "refresh token 无效或已过期")
    return JSONResponse(tokens, headers=_NO_STORE)
