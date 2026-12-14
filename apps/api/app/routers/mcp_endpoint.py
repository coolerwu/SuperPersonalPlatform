from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import require_auth
from app.schemas import (
    McpClientRevokeRequest,
    McpEndpointUpdate,
    McpPreRegisteredClientUpdate,
)
from app.services import mcp_oauth
from app.services.mcp_state import McpAuthState, get_mcp_state
from app.services.settings_store import (
    McpEndpointSection,
    SettingsStore,
    get_settings_store,
)

router = APIRouter(
    prefix="/api/mcp-endpoint",
    tags=["mcp-endpoint"],
    dependencies=[Depends(require_auth)],
)


def _store(request: Request) -> SettingsStore:
    store = getattr(request.app.state, "settings_store", None)
    return store if store is not None else get_settings_store()


def _state(request: Request) -> McpAuthState:
    state = getattr(request.app.state, "mcp_state", None)
    return state if state is not None else get_mcp_state()


def _normalize_base_url(value: str, *, enabled: bool) -> str:
    value = value.strip()
    if not value:
        if enabled:
            raise HTTPException(
                status_code=400,
                detail="启用 MCP 接入点前需要填写 HTTPS 公网基址",
            )
        return ""
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc:
        raise HTTPException(
            status_code=400, detail="公网基址必须是完整的 https URL"
        )
    if parts.username or parts.password:
        raise HTTPException(
            status_code=400, detail="公网基址不能包含用户名或密码"
        )
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise HTTPException(
            status_code=400,
            detail="公网基址只能是站点根地址，不能带路径、查询或片段",
        )
    return f"https://{parts.netloc}"


def _normalize_clients(
    items: list[McpPreRegisteredClientUpdate],
) -> list[dict[str, object]]:
    seen: set[str] = set()
    clients: list[dict[str, object]] = []
    for item in items:
        client_id = item.client_id.strip()
        if not client_id:
            raise HTTPException(status_code=400, detail="client_id 不能为空")
        if client_id in seen:
            raise HTTPException(
                status_code=400, detail=f"client_id 重复：{client_id}"
            )
        seen.add(client_id)
        redirect_uris = [uri.strip() for uri in item.redirect_uris if uri.strip()]
        if not redirect_uris:
            raise HTTPException(
                status_code=400,
                detail=f"客户端 {client_id} 至少需要一个 redirect URI",
            )
        for uri in redirect_uris:
            if not mcp_oauth.valid_redirect_uri(uri):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "redirect URI 必须是 https URL，"
                        "或 http 的本机环回地址："
                        f"{uri}"
                    ),
                )
        clients.append(
            {
                "client_id": client_id,
                "client_name": item.client_name.strip(),
                "redirect_uris": redirect_uris,
            }
        )
    return clients


def _config_out(section: McpEndpointSection) -> dict[str, object]:
    return {
        "enabled": section.enabled,
        "public_base_url": section.public_base_url,
        "pre_registered_clients": [
            client.model_dump() for client in section.pre_registered_clients
        ],
    }


@router.get("")
async def get_mcp_endpoint(request: Request) -> dict[str, object]:
    section = (await _store(request).get()).mcp_endpoint
    state = await _state(request).read()
    return {
        "config": _config_out(section),
        "clients": mcp_oauth.authorized_clients(state),
    }


@router.put("")
async def update_mcp_endpoint(
    payload: McpEndpointUpdate, request: Request
) -> dict[str, object]:
    store = _store(request)
    previous = (await store.get()).mcp_endpoint
    base_url = _normalize_base_url(payload.public_base_url, enabled=payload.enabled)
    clients = _normalize_clients(payload.pre_registered_clients)
    await store.update_mcp_endpoint(
        enabled=payload.enabled,
        public_base_url=base_url,
        pre_registered_clients=clients,
    )
    section = (await store.get()).mcp_endpoint
    if (previous.enabled and not section.enabled) or (
        previous.public_base_url != section.public_base_url
    ):
        # Disabling the endpoint or moving it to another origin makes every
        # token minted under the old issuer meaningless.
        await mcp_oauth.revoke_all(_state(request))
    state = await _state(request).read()
    return {
        "config": _config_out(section),
        "clients": mcp_oauth.authorized_clients(state),
    }


@router.post("/revoke")
async def revoke_client(
    payload: McpClientRevokeRequest, request: Request
) -> dict[str, object]:
    removed = await mcp_oauth.revoke_client(_state(request), payload.client_id)
    section = (await _store(request).get()).mcp_endpoint
    state = await _state(request).read()
    return {
        "revoked": removed,
        "config": _config_out(section),
        "clients": mcp_oauth.authorized_clients(state),
    }
