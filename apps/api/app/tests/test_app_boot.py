import asyncio
import json
import os
import stat

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.config import APP_HOME, settings as app_settings
from app.db import Base
from app.main import create_app
from app.services import (
    browser_service as browser_service_module,
    claude_runner,
    recovery,
    session_registry,
)
from app.services.backtest_worker import BacktestWorker
from app.services.claude_settings import cleanup_period_days
from app.services.cron_service import CronRuntime
from app.services.knowledge_sync import KnowledgeSyncRuntime
from app.services.settings_store import get_settings_store
from app.services.weixin_runtime import WeixinRuntime


@pytest.fixture
def quiet_background_workers(monkeypatch):
    """Keep startup/shutdown wiring tests off background loops and the network."""

    async def noop(self):
        return None

    for worker_class in (
        WeixinRuntime,
        CronRuntime,
        KnowledgeSyncRuntime,
        BacktestWorker,
    ):
        monkeypatch.setattr(worker_class, "start", noop)


def _patch_browser_service(monkeypatch, order=None, *, fail_startup=False):
    """Replace BrowserService where the lifespan imports it, recording calls."""
    instances = []

    class FakeBrowserService:
        fail_startup = False

        def __init__(self):
            self.startup_calls = 0
            self.shutdown_calls = 0
            self.fail_startup = type(self).fail_startup
            instances.append(self)

        async def startup(self):
            self.startup_calls += 1
            if self.fail_startup:
                raise RuntimeError("browser startup boom")

        async def shutdown(self):
            self.shutdown_calls += 1
            if order is not None:
                order.append("browser.shutdown")

    FakeBrowserService.fail_startup = fail_startup
    monkeypatch.setattr(
        browser_service_module, "BrowserService", FakeBrowserService
    )
    return instances


def _patch_runtime_classes(monkeypatch, order, *, browser_fail_startup=False):
    browser_instances = _patch_browser_service(
        monkeypatch, order, fail_startup=browser_fail_startup
    )

    class FakeRunner:
        def __init__(
            self,
            store,
            *,
            deliver_callback=None,
            session_tasks=None,
            browser_service=None,
            knowledge_runtime=None,
        ):
            self.store = store
            self.deliver_callback = deliver_callback
            self.session_tasks = session_tasks
            self.browser_service = browser_service
            self.knowledge_runtime = knowledge_runtime

        async def close_all(self):
            order.append("runner.close_all")

    class FakeRegistry:
        def __init__(self, runner, *, concurrency=5):
            self.runner = runner
            self.concurrency = concurrency

        async def submit(self, turn):
            return turn.id

        async def close(self):
            order.append("registry.close")

    monkeypatch.setattr(claude_runner, "ClaudeTurnRunner", FakeRunner)
    monkeypatch.setattr(session_registry, "SessionRegistry", FakeRegistry)
    return FakeRunner, FakeRegistry, browser_instances


def test_app_boots_with_settings_store(client):
    assert client.get("/api/health").json() == {"ok": True}
    assert client.app.state.settings_store is not None


def test_settings_file_and_claude_dirs_seeded(client):
    store = get_settings_store()
    assert store.path == app_settings.app_data_dir / "settings.json"
    assert store.path.exists()
    settings = asyncio.run(store.get())
    assert settings.agents[0].id == "default"
    assert (APP_HOME / "claude").is_dir()
    assert (APP_HOME / "tmp").is_dir()
    assert (APP_HOME / "workspaces").is_dir()
    mode = stat.S_IMODE((APP_HOME / "claude").stat().st_mode)
    assert mode == 0o700
    claude_settings = json.loads(
        (APP_HOME / "claude" / "settings.json").read_text("utf-8")
    )
    assert claude_settings["cleanupPeriodDays"] == cleanup_period_days(
        settings.runtime.session_retention_days
    )


def test_worker_app_wires_runtime_state(quiet_background_workers, monkeypatch):
    browser_instances = _patch_browser_service(monkeypatch)

    with TestClient(create_app(start_worker=True)) as client:
        assert client.get("/api/health").json() == {"ok": True}
        assert os.environ["CLAUDE_CONFIG_DIR"] == str(APP_HOME / "claude")
        state = client.app.state
        assert state.settings_store is not None
        assert state.runner is not None
        assert state.registry is not None
        assert state.session_catalog is not None
        assert state.session_tasks is not None
        assert state.session_tasks._writer is not None
        assert state.session_tasks._cleaner is not None
        browser_service = browser_instances[0]
        assert state.browser_service is browser_service
        assert browser_service.startup_calls == 1
        assert state.runner._browser_service is browser_service


def test_non_worker_app_creates_task_service_without_loops(client):
    service = client.app.state.session_tasks
    assert service is not None
    assert service._writer is None
    assert service._cleaner is None


def test_shutdown_closes_registry_before_runner(
    quiet_background_workers, monkeypatch
):
    order = []
    _, registry_class, _ = _patch_runtime_classes(monkeypatch, order)

    with TestClient(create_app(start_worker=True)) as client:
        assert client.get("/api/health").json() == {"ok": True}
        assert isinstance(client.app.state.registry, registry_class)

    assert order == ["registry.close", "runner.close_all", "browser.shutdown"]


def test_shutdown_stops_turn_producers_before_registry(
    quiet_background_workers, monkeypatch
):
    order = []
    _patch_runtime_classes(monkeypatch, order)

    async def fake_cron_stop(self):
        order.append("cron.stop")

    async def fake_weixin_stop(self):
        order.append("weixin.stop")

    monkeypatch.setattr(CronRuntime, "stop", fake_cron_stop)
    monkeypatch.setattr(WeixinRuntime, "stop", fake_weixin_stop)

    with TestClient(create_app(start_worker=True)) as client:
        assert client.get("/api/health").json() == {"ok": True}

    assert order[:2] == ["cron.stop", "weixin.stop"]
    assert order.index("registry.close") > order.index("weixin.stop")
    assert order.index("registry.close") < order.index("runner.close_all")


def test_startup_failure_still_tears_down_runtime(
    quiet_background_workers, monkeypatch
):
    order = []
    market_closed = []
    _, _, browser_instances = _patch_runtime_classes(monkeypatch, order)

    async def boom_recovery(registry, store):
        raise RuntimeError("recovery boom")

    async def fake_market_close():
        market_closed.append(True)

    monkeypatch.setattr(recovery, "recover_running_sessions", boom_recovery)
    monkeypatch.setattr(main_module.market_service, "close", fake_market_close)

    with pytest.raises(RuntimeError, match="recovery boom"):
        with TestClient(create_app(start_worker=True)):
            raise AssertionError("startup should have failed")

    assert order == ["registry.close", "runner.close_all", "browser.shutdown"]
    assert browser_instances[0].shutdown_calls == 1
    assert market_closed == [True]


def test_browser_startup_failure_still_tears_down_browser(
    quiet_background_workers, monkeypatch
):
    order = []
    _, _, browser_instances = _patch_runtime_classes(
        monkeypatch, order, browser_fail_startup=True
    )

    with pytest.raises(RuntimeError, match="browser startup boom"):
        with TestClient(create_app(start_worker=True)):
            raise AssertionError("startup should have failed")

    assert browser_instances[0].startup_calls == 1
    assert browser_instances[0].shutdown_calls == 1
    assert order == ["browser.shutdown"]


def test_database_metadata_tables():
    assert set(Base.metadata.tables) == {
        "backtests",
        "channel_deliveries",
        "channel_inbounds",
        "cron_jobs",
        "idea_drafts",
        "idea_items",
        "running_sessions",
    }
