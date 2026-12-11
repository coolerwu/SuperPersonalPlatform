from types import SimpleNamespace

import pytest

from app.services import sandbox_status


@pytest.fixture(autouse=True)
def _clear_cli_version_cache():
    sandbox_status.cli_version.cache_clear()
    yield
    sandbox_status.cli_version.cache_clear()


def test_available_platforms(monkeypatch):
    monkeypatch.setattr(sandbox_status.sys, "platform", "darwin")
    assert sandbox_status.available() is True

    monkeypatch.setattr(sandbox_status.sys, "platform", "linux")
    monkeypatch.setattr(
        sandbox_status.shutil, "which", lambda name: f"/usr/bin/{name}"
    )
    assert sandbox_status.available() is True

    monkeypatch.setattr(sandbox_status.shutil, "which", lambda name: None)
    assert sandbox_status.available() is False

    monkeypatch.setattr(sandbox_status.sys, "platform", "win32")
    assert sandbox_status.available() is False


def test_cli_version_reads_the_bundled_binary(monkeypatch):
    monkeypatch.setattr(
        sandbox_status.sdk_bridge, "cli_path", lambda: "/opt/claude"
    )
    calls: list[list[str]] = []

    def run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(stdout="2.1.332 (Claude Code)\n", stderr="")

    monkeypatch.setattr(sandbox_status.subprocess, "run", run)

    assert sandbox_status.cli_version() == "2.1.332"
    assert calls == [["/opt/claude", "--version"]]


def test_cli_version_is_empty_when_unknown(monkeypatch):
    monkeypatch.setattr(sandbox_status.sdk_bridge, "cli_path", lambda: "")
    assert sandbox_status.cli_version() == ""

    monkeypatch.setattr(
        sandbox_status.sdk_bridge, "cli_path", lambda: "/opt/claude"
    )

    def run(argv, **kwargs):
        raise OSError("missing")

    monkeypatch.setattr(sandbox_status.subprocess, "run", run)
    assert sandbox_status.cli_version() == ""


def test_cli_supports_sandbox_compares_minimum(monkeypatch):
    monkeypatch.setattr(sandbox_status, "cli_version", lambda: "2.1.332")
    assert sandbox_status.cli_supports_sandbox() is True

    monkeypatch.setattr(sandbox_status, "cli_version", lambda: "2.1.149")
    assert sandbox_status.cli_supports_sandbox() is True

    monkeypatch.setattr(sandbox_status, "cli_version", lambda: "2.1.100")
    assert sandbox_status.cli_supports_sandbox() is False

    monkeypatch.setattr(sandbox_status, "cli_version", lambda: "")
    assert sandbox_status.cli_supports_sandbox() is False


def test_status_reports_dependency_and_version_reasons(monkeypatch):
    monkeypatch.setattr(sandbox_status, "available", lambda: False)
    monkeypatch.setattr(sandbox_status, "cli_version", lambda: "2.1.332")
    status = sandbox_status.status()
    assert status["available"] is False
    assert status["supported"] is True
    assert "bubblewrap" in str(status["reason"])

    monkeypatch.setattr(sandbox_status, "available", lambda: True)
    monkeypatch.setattr(sandbox_status, "cli_version", lambda: "2.1.100")
    status = sandbox_status.status()
    assert status["supported"] is False
    assert "最低要求" in str(status["reason"])

    monkeypatch.setattr(sandbox_status, "cli_version", lambda: "2.1.332")
    status = sandbox_status.status()
    assert status["reason"] == ""
