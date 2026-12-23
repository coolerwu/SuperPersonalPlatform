import logging

from app.config import settings as app_settings
from app.services import knowledge_mcp, mcp_gateway
from app.tests.mcp_gateway_support import (
    READ_TOOLS,
    access_token,
    call,
    disable,
    enable,
    initialize,
    list_tools,
    rpc,
)


def test_read_token_lists_only_read_tools(client):
    token = access_token(client)
    init = initialize(client, token)
    assert init.status_code == 200
    result = init.json()["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["instructions"] == knowledge_mcp.KNOWLEDGE_INSTRUCTIONS

    tools = list_tools(client, token)
    assert set(tools) == READ_TOOLS
    assert tools["read"]["annotations"]["readOnlyHint"] is True
    assert tools["random"]["annotations"]["readOnlyHint"] is False
    assert "README" not in tools["read"]["description"]
    disable(client)


def test_tool_call_reads_note_and_denies_unregistered_tools(client):
    token = access_token(client)
    note = app_settings.knowledge_dir / "gateway-note.md"
    app_settings.knowledge_dir.mkdir(parents=True, exist_ok=True)
    note.write_text("hello gateway read", "utf-8")
    try:
        body = call(
            client, token, "read", {"path": "gateway-note.md"}
        )
        assert body["result"]["content"][0]["type"] == "text"
        assert "hello gateway read" in body["result"]["content"][0]["text"]

        denied = call(
            client, token, "create", {"path": "x.md", "content": "x"}
        )
        assert denied["error"]["code"] == -32602
        assert not (app_settings.knowledge_dir / "x.md").exists()
    finally:
        note.unlink(missing_ok=True)
        disable(client)


def test_unauthenticated_requests_advertise_the_authorization_server(client):
    enable(client)
    missing = rpc(
        client, "", {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    assert missing.status_code == 401
    header = missing.headers["www-authenticate"]
    assert "resource_metadata=" in header
    assert "/.well-known/oauth-protected-resource" in header

    bogus = rpc(
        client,
        "not-a-token",
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert bogus.status_code == 401
    disable(client)


def test_origin_and_method_gates(client):
    token = access_token(client)
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    evil = client.post(
        "/mcp",
        json=payload,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "Origin": "https://evil.example",
        },
    )
    assert evil.status_code == 403
    allowed = client.post(
        "/mcp",
        json=payload,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "Origin": "https://chatgpt.com",
        },
    )
    assert allowed.status_code == 200
    get_response = client.get(
        "/mcp", headers={"Authorization": f"Bearer {token}"}
    )
    assert get_response.status_code == 405
    assert get_response.headers["allow"] == "POST"
    disable(client)


def test_disabled_endpoint_is_not_reachable(client):
    access_token(client)
    disable(client)
    response = rpc(
        client,
        "",
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert response.status_code == 404


def test_audit_log_and_rate_limit(client, caplog):
    token = access_token(client)
    caplog.set_level(logging.INFO, logger="mcp.audit")
    rpc(
        client,
        token,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "status", "arguments": {}},
        },
    )
    records = [record.getMessage() for record in caplog.records]
    assert any("tool=status" in message and "status=ok" in message for message in records)

    mcp_gateway.REQUEST_RATE_LIMITER.set_limit(2)
    mcp_gateway.reset_request_limits()
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    first = rpc(client, token, payload)
    second = rpc(client, token, payload)
    third = rpc(client, token, payload)
    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert third.headers["retry-after"] == "60"
    disable(client)
