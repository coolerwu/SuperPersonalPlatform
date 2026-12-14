import json
import stat

from fastapi.testclient import TestClient

from app.main import create_app
from app.services.mcp_state import default_state_path

_CLIENT = {
    "client_id": "chatgpt",
    "client_name": "ChatGPT",
    "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
}


def _reset(client):
    path = default_state_path()
    path.unlink(missing_ok=True)
    path.with_name(path.name + ".bak").unlink(missing_ok=True)
    client.put(
        "/api/mcp-endpoint",
        json={"enabled": False, "public_base_url": "", "pre_registered_clients": []},
    )


def test_defaults_after_boot(client):
    _reset(client)
    response = client.get("/api/mcp-endpoint")
    assert response.status_code == 200
    assert response.json() == {
        "config": {
            "enabled": False,
            "public_base_url": "",
            "pre_registered_clients": [],
        },
        "clients": [],
    }


def test_requires_auth():
    with TestClient(create_app(start_worker=False)) as unauthenticated:
        assert unauthenticated.get("/api/mcp-endpoint").status_code == 401
        assert (
            unauthenticated.put(
                "/api/mcp-endpoint",
                json={"enabled": False, "public_base_url": ""},
            ).status_code
            == 401
        )


def test_save_roundtrip_and_persist_across_restart(client):
    _reset(client)
    response = client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": True,
            "public_base_url": "https://mcp.example.com/",
            "pre_registered_clients": [_CLIENT],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["config"]["enabled"] is True
    assert body["config"]["public_base_url"] == "https://mcp.example.com"
    assert body["config"]["pre_registered_clients"] == [_CLIENT]

    data = json.loads(client.app.state.settings_store.path.read_text("utf-8"))
    assert data["mcp_endpoint"]["enabled"] is True
    assert data["mcp_endpoint"]["public_base_url"] == "https://mcp.example.com"

    assert client.get("/api/mcp-endpoint").json()["config"] == body["config"]

    with TestClient(create_app(start_worker=False)) as restarted:
        restarted.post("/api/auth/login", json={"token": "test-token"})
        assert restarted.get("/api/mcp-endpoint").json()["config"] == body["config"]
    _reset(client)


def test_enabled_requires_https_root_base_url(client):
    _reset(client)
    for base_url in (
        "",
        "http://mcp.example.com",
        "https://mcp.example.com/mcp",
        "https://mcp.example.com?x=1",
        "https://user:pass@mcp.example.com",
    ):
        response = client.put(
            "/api/mcp-endpoint",
            json={"enabled": True, "public_base_url": base_url},
        )
        assert response.status_code == 400, base_url
        assert response.json()["detail"]

    response = client.put(
        "/api/mcp-endpoint",
        json={"enabled": False, "public_base_url": "https://mcp.example.com"},
    )
    assert response.status_code == 200
    assert response.json()["config"]["public_base_url"] == "https://mcp.example.com"
    _reset(client)


def test_pre_registered_client_validation(client):
    _reset(client)
    duplicate = client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": False,
            "public_base_url": "",
            "pre_registered_clients": [_CLIENT, _CLIENT],
        },
    )
    assert duplicate.status_code == 400

    no_redirect = client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": False,
            "public_base_url": "",
            "pre_registered_clients": [{"client_id": "x", "redirect_uris": []}],
        },
    )
    assert no_redirect.status_code == 400

    insecure = client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": False,
            "public_base_url": "",
            "pre_registered_clients": [
                {"client_id": "x", "redirect_uris": ["http://example.com/cb"]}
            ],
        },
    )
    assert insecure.status_code == 400

    loopback = client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": False,
            "public_base_url": "",
            "pre_registered_clients": [
                {"client_id": "x", "redirect_uris": ["http://127.0.0.1:33418/cb"]}
            ],
        },
    )
    assert loopback.status_code == 200

    blank_id = client.put(
        "/api/mcp-endpoint",
        json={
            "enabled": False,
            "public_base_url": "",
            "pre_registered_clients": [
                {"client_id": "   ", "redirect_uris": ["https://example.com/cb"]}
            ],
        },
    )
    assert blank_id.status_code == 400
    _reset(client)


def test_state_file_is_created_private_and_empty():
    path = default_state_path()
    path.unlink(missing_ok=True)
    path.with_name(path.name + ".bak").unlink(missing_ok=True)
    with TestClient(create_app(start_worker=False)) as fresh:
        fresh.post("/api/auth/login", json={"token": "test-token"})
        assert path.is_file()
        data = json.loads(path.read_text("utf-8"))
        assert data == {
            "issuer": "",
            "dcr_clients": {},
            "cimd_cache": {},
            "grants": [],
        }
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_mcp_endpoint_keeps_other_settings(client):
    _reset(client)
    client.put("/api/settings", json={"session_retention_days": 11})
    client.put(
        "/api/mcp-endpoint",
        json={"enabled": False, "public_base_url": ""},
    )
    assert client.get("/api/settings").json()["session_retention_days"] == 11
    client.put("/api/settings", json={"session_retention_days": 30})
