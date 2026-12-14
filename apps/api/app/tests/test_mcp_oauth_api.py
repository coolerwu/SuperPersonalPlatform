import asyncio
from urllib.parse import parse_qs, urlparse

from app.services import mcp_oauth
from app.services.mcp_state import default_state_path
from app.tests.mcp_gateway_support import (
    BASE,
    CLIENT,
    CLIENT_ID,
    REDIRECT,
    RESOURCE,
    enable as _enable,
    pkce as _pkce,
)


def _issue(client):
    verifier, challenge = _pkce()
    _, query = _approve(client, challenge)
    response = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": query["code"][0],
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert response.status_code == 200
    return response.json()


def _authorize_params(challenge, **overrides):
    params = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "state-1",
        "resource": RESOURCE,
    }
    params.update(overrides)
    return params


def _approve(client, challenge, scopes=("knowledge:read", "knowledge:write"), **overrides):
    data = _authorize_params(challenge, **overrides)
    data.update(
        {
            "requested_scope": "",
            "scope": list(scopes),
            "decision": "allow",
        }
    )
    response = client.post("/oauth/authorize", data=data, follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    return location, parse_qs(urlparse(location).query)


def test_metadata_endpoints_require_enabled(client):
    assert client.get("/.well-known/oauth-authorization-server").status_code == 404
    assert client.get("/.well-known/oauth-protected-resource").status_code == 404
    _enable(client)

    metadata = client.get("/.well-known/oauth-authorization-server").json()
    assert metadata["issuer"] == BASE
    assert metadata["authorization_endpoint"] == f"{BASE}/oauth/authorize"
    assert metadata["token_endpoint"] == f"{BASE}/oauth/token"
    assert metadata["registration_endpoint"] == f"{BASE}/oauth/register"
    assert metadata["client_id_metadata_document_supported"] is True
    assert metadata["code_challenge_methods_supported"] == ["S256"]
    assert metadata["grant_types_supported"] == [
        "authorization_code",
        "refresh_token",
    ]
    assert metadata["authorization_response_iss_parameter_supported"] is True
    assert metadata["scopes_supported"] == [
        "knowledge:read",
        "knowledge:write",
        "knowledge:danger",
    ]

    for path in (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
    ):
        resource = client.get(path).json()
        assert resource["resource"] == RESOURCE
        assert resource["authorization_servers"] == [BASE]
        assert resource["bearer_methods_supported"] == ["header"]
    _enable(client, enabled=False)


def test_authorize_requires_login(client):
    _enable(client)
    _, challenge = _pkce()
    anonymous = client
    anonymous.cookies.clear()
    response = anonymous.get(
        "/oauth/authorize", params=_authorize_params(challenge), follow_redirects=False
    )
    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("/?next=")
    target = parse_qs(urlparse(location).query)["next"][0]
    assert target.startswith("/oauth/authorize?")
    client.post("/api/auth/login", json={"token": "test-token"})
    _enable(client, enabled=False)


def test_consent_page_and_token_exchange(client):
    _enable(client)
    verifier, challenge = _pkce()
    with_data = _authorize_params(challenge, client_id="chatgpt")
    page = client.get("/oauth/authorize", params=with_data)
    assert page.status_code == 200
    text = page.text
    assert "ChatGPT" in text
    assert 'value="knowledge:read" checked' in text
    assert 'value="knowledge:write" checked' in text
    assert 'value="knowledge:danger" checked' not in text
    assert "list、read、search" in text
    assert "remove_attachment" in text

    location, query = _approve(client, challenge)
    assert query["iss"] == [BASE]
    assert query["state"] == ["state-1"]
    code = query["code"][0]
    assert location.startswith(REDIRECT)

    response = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert response.status_code == 200
    tokens = response.json()
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] == 3600
    assert tokens["scope"] == "knowledge:read knowledge:write"
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert response.headers["cache-control"] == "no-store"

    info = asyncio.run(
        mcp_oauth.validate_access_token(
            client.app.state.mcp_state, tokens["access_token"]
        )
    )
    assert info is not None
    assert info["client_id"] == CLIENT_ID
    assert info["scopes"] == ["knowledge:read", "knowledge:write"]
    assert info["issuer"] == BASE
    assert (
        asyncio.run(
            mcp_oauth.validate_access_token(client.app.state.mcp_state, "bogus")
        )
        is None
    )

    replay = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert replay.status_code == 400
    assert replay.json()["error"] == "invalid_grant"
    _enable(client, enabled=False)


def test_scope_subset_is_respected(client):
    _enable(client)
    verifier, challenge = _pkce()
    params = _authorize_params(challenge, scope="knowledge:read")
    page = client.get("/oauth/authorize", params=params)
    assert page.status_code == 200
    assert 'value="knowledge:read" checked' in page.text
    assert 'value="knowledge:write"' not in page.text

    data = _authorize_params(challenge, scope="knowledge:read")
    data.update(
        {
            "requested_scope": "knowledge:read",
            "scope": ["knowledge:read"],
            "decision": "allow",
        }
    )
    response = client.post("/oauth/authorize", data=data, follow_redirects=False)
    assert response.status_code == 302
    code = parse_qs(urlparse(response.headers["location"]).query)["code"][0]

    token = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert token.status_code == 200
    assert token.json()["scope"] == "knowledge:read"
    _enable(client, enabled=False)


def test_deny_redirects_with_access_denied(client):
    _enable(client)
    _, challenge = _pkce()
    data = _authorize_params(challenge)
    data.update({"requested_scope": "", "decision": "deny"})
    response = client.post("/oauth/authorize", data=data, follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    query = parse_qs(urlparse(location).query)
    assert location.startswith(REDIRECT)
    assert query["error"] == ["access_denied"]
    assert query["state"] == ["state-1"]
    assert query["iss"] == [BASE]
    _enable(client, enabled=False)


def test_authorize_rejects_bad_requests(client):
    _enable(client)
    _, challenge = _pkce()
    for overrides in (
        {"redirect_uri": "https://evil.example/cb"},
        {"resource": "https://other.example/mcp"},
        {"code_challenge_method": "plain"},
        {"response_type": "token"},
        {"client_id": "unknown"},
        {"scope": "knowledge:admin"},
    ):
        response = client.get(
            "/oauth/authorize", params=_authorize_params(challenge, **overrides)
        )
        assert response.status_code == 400, overrides
    _enable(client, enabled=False)


def test_token_rejects_mismatches(client):
    _enable(client)
    verifier, challenge = _pkce()
    _, query = _approve(client, challenge)
    code = query["code"][0]
    base_data = {
        "grant_type": "authorization_code",
        "client_id": CLIENT_ID,
        "code": code,
        "redirect_uri": REDIRECT,
        "code_verifier": verifier,
        "resource": RESOURCE,
    }
    wrong_resource = client.post(
        "/oauth/token", data={**base_data, "resource": "https://evil.example/mcp"}
    )
    assert wrong_resource.status_code == 400
    assert wrong_resource.json()["error"] == "invalid_target"
    # The failed attempt consumed the code.
    retry = client.post("/oauth/token", data=base_data)
    assert retry.status_code == 400
    _enable(client, enabled=False)


def test_state_file_lives_with_hashes_only(client):
    _enable(client)
    verifier, challenge = _pkce()
    _, query = _approve(client, challenge)
    response = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": query["code"][0],
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    access = response.json()["access_token"]
    raw = default_state_path().read_text("utf-8")
    assert access not in raw
    assert BASE in raw
    _enable(client, enabled=False)


def _refresh(client, refresh_token):
    return client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": refresh_token,
            "resource": RESOURCE,
        },
    )


def test_refresh_rotation_retires_old_pair(client):
    _enable(client)
    tokens = _issue(client)
    state = client.app.state.mcp_state
    refreshed = _refresh(client, tokens["refresh_token"])
    assert refreshed.status_code == 200
    newer = refreshed.json()
    assert newer["refresh_token"] != tokens["refresh_token"]
    assert newer["access_token"] != tokens["access_token"]
    assert newer["scope"] == tokens["scope"]

    assert (
        asyncio.run(mcp_oauth.validate_access_token(state, tokens["access_token"]))
        is None
    )
    assert (
        asyncio.run(mcp_oauth.validate_access_token(state, newer["access_token"]))
        is not None
    )
    replay = _refresh(client, tokens["refresh_token"])
    assert replay.status_code == 400
    assert replay.json()["error"] == "invalid_grant"
    _enable(client, enabled=False)


def test_reauthorization_retires_previous_tokens(client):
    _enable(client)
    first = _issue(client)
    state = client.app.state.mcp_state

    verifier, challenge = _pkce()
    _, query = _approve(client, challenge, scopes=("knowledge:read",))
    second = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": query["code"][0],
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert second.status_code == 200
    assert second.json()["scope"] == "knowledge:read"

    assert (
        asyncio.run(mcp_oauth.validate_access_token(state, first["access_token"]))
        is None
    )
    assert _refresh(client, first["refresh_token"]).status_code == 400
    assert (
        asyncio.run(
            mcp_oauth.validate_access_token(state, second.json()["access_token"])
        )
        is not None
    )
    clients = client.get("/api/mcp-endpoint").json()["clients"]
    assert len(clients) == 1
    assert clients[0]["scopes"] == ["knowledge:read"]
    _enable(client, enabled=False)


def test_revoke_client_invalidates_every_token(client):
    _enable(client)
    tokens = _issue(client)
    state = client.app.state.mcp_state
    response = client.post(
        "/api/mcp-endpoint/revoke", json={"client_id": CLIENT_ID}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["revoked"] is True
    assert body["clients"] == []
    assert (
        asyncio.run(mcp_oauth.validate_access_token(state, tokens["access_token"]))
        is None
    )
    assert _refresh(client, tokens["refresh_token"]).status_code == 400
    again = client.post("/api/mcp-endpoint/revoke", json={"client_id": CLIENT_ID})
    assert again.json()["revoked"] is False
    _enable(client, enabled=False)


def test_disable_and_base_change_invalidate_tokens(client):
    _enable(client)
    tokens = _issue(client)
    state = client.app.state.mcp_state
    client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": False,
            "public_base_url": BASE,
            "pre_registered_clients": [CLIENT],
        },
    )
    assert (
        asyncio.run(mcp_oauth.validate_access_token(state, tokens["access_token"]))
        is None
    )
    assert client.get("/api/mcp-endpoint").json()["clients"] == []

    _enable(client)
    second = _issue(client)
    moved_base = "https://mcp2.example.com"
    client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": True,
            "public_base_url": moved_base,
            "pre_registered_clients": [CLIENT],
        },
    )
    assert client.get("/api/mcp-endpoint").json()["clients"] == []
    assert (
        asyncio.run(mcp_oauth.validate_access_token(state, second["access_token"]))
        is None
    )
    _enable(client, enabled=False)


def test_token_endpoint_rate_limit(client):
    _enable(client)
    payload = {
        "grant_type": "authorization_code",
        "client_id": CLIENT_ID,
        "code": "not-a-code",
        "redirect_uri": REDIRECT,
        "code_verifier": "verifier",
        "resource": RESOURCE,
    }
    for _ in range(20):
        assert client.post("/oauth/token", data=payload).status_code == 400
    blocked = client.post("/oauth/token", data=payload)
    assert blocked.status_code == 429
    assert blocked.json()["error"] == "too_many_requests"
    _enable(client, enabled=False)


def _register(client, **overrides):
    payload = {
        "client_name": "自注册客户端",
        "redirect_uris": ["https://example.com/callback"],
        "token_endpoint_auth_method": "none",
    }
    payload.update(overrides)
    return client.post("/oauth/register", json=payload)


def test_dcr_client_can_authorize_and_exchange(client):
    _enable(client)
    registered = _register(client)
    assert registered.status_code == 201
    body = registered.json()
    client_id = body["client_id"]
    assert client_id.startswith("dcr_")
    assert body["token_endpoint_auth_method"] == "none"

    verifier, challenge = _pkce()
    params = _authorize_params(
        challenge, client_id=client_id, redirect_uri="https://example.com/callback"
    )
    page = client.get("/oauth/authorize", params=params)
    assert page.status_code == 200
    assert "自注册客户端" in page.text

    data = {
        **params,
        "requested_scope": "",
        "scope": ["knowledge:read"],
        "decision": "allow",
    }
    response = client.post("/oauth/authorize", data=data, follow_redirects=False)
    assert response.status_code == 302
    code = parse_qs(urlparse(response.headers["location"]).query)["code"][0]
    token = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": "https://example.com/callback",
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert token.status_code == 200
    assert token.json()["scope"] == "knowledge:read"
    assert client.get("/api/mcp-endpoint").json()["clients"][0]["client_id"] == client_id
    _enable(client, enabled=False)


def test_dcr_validation_and_rate_limit(client):
    _enable(client)
    for payload in (
        {"redirect_uris": []},
        {"redirect_uris": ["http://example.com/callback"]},
        {
            "redirect_uris": ["https://x.example/cb"],
            "token_endpoint_auth_method": "client_secret_basic",
        },
    ):
        assert _register(client, **payload).status_code == 400
    loopback = _register(
        client, redirect_uris=["http://127.0.0.1:33418/callback"]
    )
    assert loopback.status_code == 201
    statuses = [
        _register(client, redirect_uris=["https://y.example/cb"]).status_code
        for _ in range(10)
    ]
    assert statuses[0] == 201
    assert statuses[-1] == 429
    _enable(client, enabled=False)


def test_cimd_client_authorizes_and_caches(client, monkeypatch):
    _enable(client)
    url = "https://client.example/oauth/client.json"
    calls = {"count": 0}

    async def fake_fetch(_url):
        calls["count"] += 1
        return {
            "client_id": url,
            "client_name": "CIMD 客户端",
            "redirect_uris": ["https://client.example/cb"],
            "token_endpoint_auth_method": "none",
        }

    monkeypatch.setattr(mcp_oauth, "_fetch_cimd_document", fake_fetch)
    verifier, challenge = _pkce()
    params = _authorize_params(
        challenge, client_id=url, redirect_uri="https://client.example/cb"
    )
    page = client.get("/oauth/authorize", params=params)
    assert page.status_code == 200
    assert "CIMD 客户端" in page.text

    again = client.get("/oauth/authorize", params=params)
    assert again.status_code == 200
    assert calls["count"] == 1

    data = {
        **params,
        "requested_scope": "",
        "scope": ["knowledge:read"],
        "decision": "allow",
    }
    approved = client.post("/oauth/authorize", data=data, follow_redirects=False)
    code = parse_qs(urlparse(approved.headers["location"]).query)["code"][0]
    token = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": url,
            "code": code,
            "redirect_uri": "https://client.example/cb",
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert token.status_code == 200

    async def failing_fetch(_url):
        return None

    monkeypatch.setattr(mcp_oauth, "_fetch_cimd_document", failing_fetch)
    unknown = client.get(
        "/oauth/authorize",
        params=_authorize_params(
            challenge,
            client_id="https://unknown.example/c.json",
            redirect_uri="https://unknown.example/cb",
        ),
    )
    assert unknown.status_code == 400
    _enable(client, enabled=False)


def test_cimd_fetch_rejects_non_public_targets():
    cases = (
        "http://client.example/c.json",
        "https://127.0.0.1/c.json",
        "https://10.0.0.5/c.json",
        "https://user:pass@client.example/c.json",
        "https://client.example:8443/c.json",
    )
    for url in cases:
        assert asyncio.run(mcp_oauth._cimd_url_allowed(url)) is False, url


def test_cimd_document_validation():
    assert (
        mcp_oauth._client_from_cimd(
            "https://a.example/c.json", {"redirect_uris": ["http://a.example/cb"]}
        )
        is None
    )
    assert (
        mcp_oauth._client_from_cimd(
            "https://a.example/c.json",
            {
                "client_id": "https://b.example/c.json",
                "redirect_uris": ["https://a.example/cb"],
            },
        )
        is None
    )
