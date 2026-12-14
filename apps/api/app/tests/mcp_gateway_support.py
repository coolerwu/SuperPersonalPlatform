"""Shared OAuth and JSON-RPC helpers for external MCP endpoint tests."""

from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlparse

BASE = "https://mcp.example.com"
RESOURCE = f"{BASE}/mcp"
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
CLIENT_ID = "chatgpt"
CLIENT = {
    "client_id": CLIENT_ID,
    "client_name": "ChatGPT",
    "redirect_uris": [REDIRECT],
}

READ_TOOLS = {"list", "read", "search", "find", "glob", "random", "status"}
WRITE_TOOLS = {"create", "update", "append", "copy", "move", "move_many"}
DANGER_TOOLS = {"remove", "remove_attachment"}


def enable(client, *, enabled=True, public_base_url=BASE):
    client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": enabled,
            "public_base_url": public_base_url,
            "pre_registered_clients": [CLIENT],
        },
    )


def disable(client):
    enable(client, enabled=False)


def pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    return verifier, challenge


def consent_and_exchange(
    client,
    *,
    client_id=CLIENT_ID,
    redirect_uri=REDIRECT,
    scopes=("knowledge:read",),
):
    verifier, challenge = pkce()
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "gw",
        "resource": RESOURCE,
    }
    approved = client.post(
        "/oauth/authorize",
        data={
            **params,
            "requested_scope": "",
            "scope": list(scopes),
            "decision": "allow",
        },
        follow_redirects=False,
    )
    assert approved.status_code == 302
    code = parse_qs(urlparse(approved.headers["location"]).query)["code"][0]
    response = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def access_token(client, scopes=("knowledge:read",), **kwargs):
    enable(client)
    return consent_and_exchange(client, scopes=scopes, **kwargs)


def rpc(client, token, payload):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return client.post("/mcp", json=payload, headers=headers)


def initialize(client, token, protocol_version="2025-06-18"):
    return rpc(
        client,
        token,
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
    )


def list_tools(client, token):
    response = rpc(
        client,
        token,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert response.status_code == 200
    return {tool["name"]: tool for tool in response.json()["result"]["tools"]}


def call(client, token, name, arguments):
    response = rpc(
        client,
        token,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert response.status_code == 200
    return response.json()
