import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import settings as app_settings
from app.services import knowledge_mcp, mcp_oauth
from app.tests.mcp_gateway_support import (
    CLIENT_ID,
    DANGER_TOOLS,
    READ_TOOLS,
    WRITE_TOOLS,
    access_token,
    consent_and_exchange,
    disable,
    enable,
    initialize,
    list_tools,
    rpc,
)

SUPPORTED_VERSIONS = {"2025-06-18", "2025-11-25", "2026-07-28"}


async def _sdk_session(app, token, requests):
    """Drive the endpoint with the official MCP SDK client."""
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
        trust_env=False,
    ) as http_client:
        async with streamable_http_client(
            "http://testserver/mcp", http_client=http_client
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                initialized = await session.initialize()
                listing = await session.list_tools()
                results = [
                    await session.call_tool(name, arguments)
                    for name, arguments in requests
                ]
                return initialized, listing, results


def test_sdk_client_scope_matrix(client):
    read_token = access_token(client, ("knowledge:read",))
    initialized, listing, results = client.portal.call(
        _sdk_session, client.app, read_token, []
    )
    assert initialized.protocol_version in SUPPORTED_VERSIONS
    assert initialized.instructions == knowledge_mcp.KNOWLEDGE_INSTRUCTIONS
    assert {tool.name for tool in listing.tools} == READ_TOOLS
    assert results == []

    write_token = access_token(
        client, ("knowledge:read", "knowledge:write")
    )
    _, listing, _ = client.portal.call(
        _sdk_session, client.app, write_token, []
    )
    assert {tool.name for tool in listing.tools} == READ_TOOLS | WRITE_TOOLS

    all_token = access_token(
        client, ("knowledge:read", "knowledge:write", "knowledge:danger")
    )
    _, listing, _ = client.portal.call(
        _sdk_session, client.app, all_token, []
    )
    assert {tool.name for tool in listing.tools} == (
        READ_TOOLS | WRITE_TOOLS | DANGER_TOOLS
    )
    disable(client)


def test_sdk_client_reads_writes_and_removes(client):
    token = access_token(
        client, ("knowledge:read", "knowledge:write", "knowledge:danger")
    )
    note = app_settings.knowledge_dir / "e2e-sdk.md"
    try:
        _, _, results = client.portal.call(
            _sdk_session,
            client.app,
            token,
            [
                ("create", {"path": "e2e-sdk.md", "content": "sdk body\n"}),
                ("read", {"path": "e2e-sdk.md"}),
                ("append", {"path": "e2e-sdk.md", "content": "more\n"}),
                ("read", {"path": "e2e-sdk.md"}),
                ("remove", {"path": "e2e-sdk.md"}),
            ],
        )
        assert all(result.is_error is False for result in results)
        assert "sdk body" in results[1].content[0].text
        assert "more" in results[3].content[0].text
        assert not note.exists()
    finally:
        note.unlink(missing_ok=True)
        disable(client)


def test_protocol_version_matrix(client):
    token = access_token(client)
    for version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
        response = initialize(client, token, protocol_version=version)
        assert response.status_code == 200, response.text
        assert response.json()["result"]["protocolVersion"] == version
    # The modern era has no initialize; the SDK client above negotiates it.
    disable(client)


def test_dcr_client_reaches_the_gateway(client):
    enable(client)
    registered = client.post(
        "/oauth/register",
        json={
            "client_name": "E2E 客户端",
            "redirect_uris": ["https://example.com/callback"],
            "token_endpoint_auth_method": "none",
        },
    )
    assert registered.status_code == 201
    client_id = registered.json()["client_id"]
    token = consent_and_exchange(
        client,
        client_id=client_id,
        redirect_uri="https://example.com/callback",
    )
    assert set(list_tools(client, token)) == READ_TOOLS
    disable(client)


def test_cimd_client_reaches_the_gateway(client, monkeypatch):
    enable(client)
    url = "https://e2e-client.example/oauth/client.json"

    async def fake_fetch(_url):
        return {
            "client_id": url,
            "client_name": "CIMD 客户端",
            "redirect_uris": ["https://e2e-client.example/cb"],
            "token_endpoint_auth_method": "none",
        }

    monkeypatch.setattr(mcp_oauth, "_fetch_cimd_document", fake_fetch)
    token = consent_and_exchange(
        client,
        client_id=url,
        redirect_uri="https://e2e-client.example/cb",
    )
    assert set(list_tools(client, token)) == READ_TOOLS
    disable(client)


def test_revoked_disabled_and_rebased_tokens_stop_working(client):
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    token = access_token(client)
    assert rpc(client, token, payload).status_code == 200

    revoked = client.post(
        "/api/mcp-endpoint/revoke", json={"client_id": CLIENT_ID}
    )
    assert revoked.status_code == 200
    assert rpc(client, token, payload).status_code == 401

    token = access_token(client)
    disable(client)
    assert rpc(client, token, payload).status_code == 404

    token = access_token(client)
    client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": True,
            "public_base_url": "https://alt.example.com",
            "pre_registered_clients": [
                {
                    "client_id": CLIENT_ID,
                    "client_name": "ChatGPT",
                    "redirect_uris": [
                        "https://chatgpt.com/connector_platform_oauth_redirect"
                    ],
                }
            ],
        },
    )
    assert rpc(client, token, payload).status_code == 401
    disable(client)
