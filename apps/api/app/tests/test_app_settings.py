from __future__ import annotations

import json

from app.services.claude_settings import CLEANUP_DISABLED_DAYS, settings_path


def test_settings_api_default_and_update(client) -> None:
    assert client.get("/api/settings").json() == {
        "session_retention_days": 0,
        "session_auto_archive_days": 14,
    }
    client.put("/api/settings", json={"session_retention_days": 30})

    body = client.get("/api/settings").json()
    assert body == {
        "session_retention_days": 30,
        "session_auto_archive_days": 14,
    }

    response = client.put("/api/settings", json={"session_retention_days": 7})
    assert response.status_code == 200
    assert response.json()["session_retention_days"] == 7
    assert client.get("/api/settings").json()["session_retention_days"] == 7

    assert (
        client.put("/api/settings", json={"session_retention_days": -1}).status_code
        == 422
    )
    assert (
        client.put("/api/settings", json={"session_retention_days": 3651}).status_code
        == 422
    )

    client.put("/api/settings", json={"session_retention_days": 30})


def test_session_auto_archive_days_roundtrip_and_bounds(client) -> None:
    response = client.put(
        "/api/settings",
        json={"session_retention_days": 30, "session_auto_archive_days": 3},
    )
    assert response.status_code == 200
    assert response.json()["session_auto_archive_days"] == 3
    assert client.get("/api/settings").json()["session_auto_archive_days"] == 3

    # 0 turns automatic archiving off; out-of-range values are rejected.
    response = client.put(
        "/api/settings",
        json={"session_retention_days": 30, "session_auto_archive_days": 0},
    )
    assert response.status_code == 200
    assert response.json()["session_auto_archive_days"] == 0
    assert (
        client.put(
            "/api/settings",
            json={"session_retention_days": 30, "session_auto_archive_days": 366},
        ).status_code
        == 422
    )
    # Sending only the retention keeps the archive threshold untouched.
    client.put(
        "/api/settings",
        json={"session_retention_days": 30, "session_auto_archive_days": 21},
    )
    client.put("/api/settings", json={"session_retention_days": 30})
    assert client.get("/api/settings").json()["session_auto_archive_days"] == 21

    client.put(
        "/api/settings",
        json={"session_retention_days": 30, "session_auto_archive_days": 14},
    )


def test_settings_roundtrip(client) -> None:
    response = client.put("/api/settings", json={"session_retention_days": 7})
    assert response.status_code == 200
    assert client.get("/api/settings").json()["session_retention_days"] == 7
    client.put("/api/settings", json={"session_retention_days": 30})


def test_settings_persist_to_settings_file(client) -> None:
    store = client.app.state.settings_store
    client.put("/api/settings", json={"session_retention_days": 9})
    assert store.path.is_file()
    data = json.loads(store.path.read_text("utf-8"))
    assert data["runtime"]["session_retention_days"] == 9
    client.put("/api/settings", json={"session_retention_days": 30})


def test_settings_sync_cleanup_period_to_claude(client) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enabledPlugins": {"a@b": True}}), "utf-8")
    try:
        client.put("/api/settings", json={"session_retention_days": 7})
        data = json.loads(path.read_text("utf-8"))
        assert data["cleanupPeriodDays"] == 7
        assert data["enabledPlugins"] == {"a@b": True}

        client.put("/api/settings", json={"session_retention_days": 0})
        assert json.loads(path.read_text("utf-8"))["cleanupPeriodDays"] == (
            CLEANUP_DISABLED_DAYS
        )

        client.put("/api/settings", json={"session_retention_days": 30})
        assert json.loads(path.read_text("utf-8"))["cleanupPeriodDays"] == 30
    finally:
        # Do not leak a fake plugin into the shared test home.
        path.write_text("{}\n", "utf-8")
        client.put("/api/settings", json={"session_retention_days": 30})


def test_settings_update_reports_unwritable_claude_settings(client) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", "utf-8")
    try:
        response = client.put("/api/settings", json={"session_retention_days": 7})
        assert response.status_code == 500
        assert "Claude 设置" in response.json()["detail"]
    finally:
        path.write_text("{}\n", "utf-8")
        client.put("/api/settings", json={"session_retention_days": 30})
