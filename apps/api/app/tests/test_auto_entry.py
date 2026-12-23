"""Tests for the auto entry's routing agent and session auto archive."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.claude_runner import transcript_path
from app.services.session_archive import SessionArchiveService
from app.services.session_catalog import SessionCatalog
from app.services.session_router import (
    MAX_EARLY_USER_MESSAGES,
    MAX_RECENT_MESSAGES,
    MAX_SEARCH_CHARS,
    RouteCancelled,
    RouteError,
    RouteState,
    RouteView,
    SessionRouter,
    build_router_server,
)
from app.services.settings_store import SettingsStore

S1 = "11111111-1111-4111-8111-111111111111"
S2 = "22222222-2222-4222-8222-222222222222"
S3 = "33333333-3333-4333-8333-333333333333"
ARCHIVED = "44444444-4444-4444-8444-444444444444"


async def _seeded_store(tmp_path) -> SettingsStore:
    store = SettingsStore(tmp_path / "settings.json")
    await store.ensure_seeded()
    return store


class FakeCatalog:
    def __init__(self, rows=None, messages=None):
        self.rows = [
            {
                "id": S1,
                "title": "缠论中枢画法讨论",
                "last_modified": 1000,
                "channel_name": None,
                "channel_type": None,
                "archived": False,
            },
            {
                "id": S2,
                "title": "上周回测参数对比",
                "last_modified": 900,
                "channel_name": None,
                "channel_type": None,
                "archived": False,
            },
            {
                "id": S3,
                "title": "发布清单核对",
                "last_modified": 800,
                "channel_name": None,
                "channel_type": None,
                "archived": False,
            },
            {
                "id": ARCHIVED,
                "title": "旧回测脚本",
                "last_modified": 700,
                "channel_name": None,
                "channel_type": None,
                "archived": True,
            },
        ] if rows is None else rows
        self.messages_by = messages or {}
        self.archived_calls = []
        self.deleted = []

    async def list_sessions(self, agent_id):
        return [
            dict(row)
            for row in self.rows
            if row.get("agent_id", "default") == agent_id
        ]

    async def messages(self, session_id, *, agent_id=None):
        return list(self.messages_by.get(session_id, []))

    async def set_archived(self, session_id, archived, *, agent_id=None):
        self.archived_calls.append((agent_id, session_id, archived))
        for row in self.rows:
            if row["id"] == session_id:
                row["archived"] = archived

    def owns(self, agent_id, session_id):
        return any(
            row["id"] == session_id and row.get("agent_id", "default") == agent_id
            for row in self.rows
        )

    async def delete(self, agent_id, session_id):
        self.deleted.append((agent_id, session_id))
        self.rows = [row for row in self.rows if row["id"] != session_id]
        return True


def _conversation(count: int) -> list[dict]:
    rows = []
    for index in range(count):
        role = "user" if index % 2 == 0 else "assistant"
        rows.append({"role": role, "content": f"消息{index}"})
    return rows


# ------------------------------------------------------------------ route view


def test_route_view_lists_all_unarchived_sessions_as_candidates() -> None:
    async def run():
        catalog = FakeCatalog()
        view = await RouteView.collect(
            "default",
            catalog,
            SimpleNamespace(is_busy=lambda sid: sid == S1),
        )
        payload = await view.list_payload()
        candidates = {row["session_id"]: row for row in payload["candidates"]}
        others = {row["session_id"]: row for row in payload["not_selectable"]}
        assert set(candidates) == {S1, S2, S3}
        assert candidates[S1]["title"] == "缠论中枢画法讨论"
        assert candidates[S1]["busy"] is True
        assert candidates[S2]["busy"] is False
        assert "mode" not in candidates[S1]
        assert "message_count" not in candidates[S1]
        assert set(others) == {ARCHIVED}
        assert others[ARCHIVED]["archived"] is True
        assert view.selectable_ids() == {S1, S2, S3}

    asyncio.run(run())


def test_route_view_recent_returns_tail_and_earliest_users() -> None:
    async def run():
        catalog = FakeCatalog(messages={S1: _conversation(30)})
        view = await RouteView.collect("default", catalog)
        payload = await view.recent(S1)
        messages = payload["messages"]
        # 10 most recent + the 2 earliest user messages (not repeated).
        assert len(messages) <= MAX_RECENT_MESSAGES + MAX_EARLY_USER_MESSAGES
        contents = [row["content"] for row in messages]
        assert contents[:2] == ["消息0", "消息2"]
        assert contents[-1] == "消息29"
        assert payload["truncated"] is False
        assert len(set(contents)) == len(contents)
        with pytest.raises(ValueError):
            await view.recent(ARCHIVED)

    asyncio.run(run())


def test_route_view_recent_enforces_char_cap() -> None:
    async def run():
        catalog = FakeCatalog(
            messages={S1: [{"role": "user", "content": "长" * 20000}]}
        )
        view = await RouteView.collect("default", catalog)
        payload = await view.recent(S1)
        assert payload["truncated"] is True
        assert len(payload["messages"][0]["content"]) == 8000

    asyncio.run(run())


def test_route_view_search_only_candidates_and_bounded() -> None:
    async def run():
        many = [
            {"role": "user", "content": f"背驰问题 {index}"} for index in range(60)
        ]
        catalog = FakeCatalog(
            messages={
                S1: many,
                S2: [{"role": "user", "content": "背驰另一条"}],
                ARCHIVED: [{"role": "user", "content": "背驰只在归档会话"}],
            }
        )
        view = await RouteView.collect("default", catalog)
        payload = await view.search("背驰")
        assert payload["truncated"] is True
        assert len(payload["hits"]) == 20
        assert all(hit["session_id"] in {S1, S2} for hit in payload["hits"])
        assert all("背驰" in hit["snippet"] for hit in payload["hits"])
        # An archived session may never be searched directly.
        with pytest.raises(ValueError):
            await view.search("背驰", ARCHIVED)
        # Empty keyword yields no hits.
        empty = await view.search("   ")
        assert empty["hits"] == []

    asyncio.run(run())


def test_route_view_search_respects_char_cap() -> None:
    async def run():
        keyword = "关键词" * 200
        long_text = keyword + ("x" * 400)
        catalog = FakeCatalog(
            messages={
                S1: [{"role": "user", "content": long_text} for _ in range(25)]
            }
        )
        view = await RouteView.collect("default", catalog)
        payload = await view.search(keyword)
        assert payload["truncated"] is True
        assert payload["hits"]
        total = sum(len(hit["snippet"]) for hit in payload["hits"])
        assert total <= MAX_SEARCH_CHARS

    asyncio.run(run())


def test_route_state_accepts_only_candidates_and_new() -> None:
    state = RouteState()
    selectable = {S1}
    assert state.selectable_error("new", selectable) is None
    assert state.selectable_error(S1, selectable) is None
    assert "不是可选候选" in (state.selectable_error(ARCHIVED, selectable) or "")
    state.accept(S1, "same topic")
    state.accept("new", "second call ignored")
    assert state.decision == S1
    assert state.reason == "same topic"


def test_router_server_exposes_only_router_tools() -> None:
    async def run():
        catalog = FakeCatalog()
        view = await RouteView.collect("default", catalog)
        server = build_router_server(view, RouteState())
        # The SDK MCP server config is a dict carrying the in-process instance.
        assert isinstance(server, dict)
        assert server.get("type") == "sdk"

    asyncio.run(run())


# -------------------------------------------------------------- session router


def test_router_empty_candidates_still_runs_agent(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog(rows=[])
        calls = []

        async def runner(agent, content, view, state):
            calls.append((content, view.selectable_ids()))
            await view.list_payload()
            state.accept("new")

        router = SessionRouter(store, catalog, agent_runner=runner)
        decision = await router.route("default", "今天适合做什么", request_id="r1")
        assert calls == [("今天适合做什么", set())]
        assert decision.created is True
        assert decision.session_id

    asyncio.run(run())


def test_router_continues_any_existing_session(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog()

        async def runner(agent, content, view, state):
            assert view.selectable_ids() == {S1, S2, S3}
            state.accept(S2, "回测话题")

        router = SessionRouter(store, catalog, agent_runner=runner)
        decision = await router.route("default", "参数对比", request_id="r2")
        assert decision.session_id == S2
        assert decision.created is False

    asyncio.run(run())


@pytest.mark.parametrize("target", [None, ARCHIVED, "no-such-id"])
def test_router_rejects_missing_or_invalid_target(tmp_path, target) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog()

        async def runner(agent, content, view, state):
            if target is not None:
                state.accept(target)

        router = SessionRouter(store, catalog, agent_runner=runner)
        with pytest.raises(RouteError):
            await router.route("default", "hi", request_id="r3")

    asyncio.run(run())


def test_router_isolation_between_agents(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        rows = [
            {"id": S1, "title": "默认会话", "last_modified": 1000, "agent_id": "default"},
            {"id": S2, "title": "别的会话", "last_modified": 900, "agent_id": "other"},
        ]
        catalog = FakeCatalog(rows=rows)
        view = await RouteView.collect("other", catalog)
        assert view.selectable_ids() == {S2}
        payload = await view.list_payload()
        assert [item["session_id"] for item in payload["candidates"]] == [S2]

        async def runner(agent, content, view, state):
            # Even if the router tries another Agent's session, it is refused.
            state.accept(S1)

        router = SessionRouter(store, catalog, agent_runner=runner)
        with pytest.raises(RouteError):
            await router.route("other", "hi", request_id="iso1")

    asyncio.run(run())


def test_router_wraps_agent_failure(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog()

        class FailingClient:
            def __init__(self, options):
                self.options = options

            async def connect(self):
                raise RuntimeError("boom")

            async def disconnect(self):
                pass

        cleaned = []
        router = SessionRouter(
            store,
            catalog,
            client_factory=FailingClient,
            session_cleaner=cleaned.append,
        )
        with pytest.raises(RouteError) as excinfo:
            await router.route("default", "hi", request_id="r4")
        assert "路由 Agent 调用出错" in str(excinfo.value)
        assert "boom" in str(excinfo.value)
        assert len(cleaned) == 1

    asyncio.run(run())


def test_router_inspects_router_options(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog()
        seen = {}

        class InspectingClient:
            def __init__(self, options):
                seen["options"] = options

            async def connect(self):
                raise RuntimeError("not needed")

            async def disconnect(self):
                pass

        router = SessionRouter(
            store,
            catalog,
            client_factory=InspectingClient,
            session_cleaner=lambda _sid: None,
        )
        with pytest.raises(RouteError):
            await router.route("default", "hi", request_id="r6")
        options = seen["options"]
        assert options.tools == []
        assert options.permission_mode == "bypassPermissions"
        assert options.strict_mcp_config is True
        assert options.setting_sources == []
        assert options.mcp_servers and "session_router" in options.mcp_servers
        names = {name.split("__")[-1] for name in options.allowed_tools}
        assert names == {
            "list_sessions",
            "read_session_recent",
            "search_sessions",
            "route",
        }
        assert options.env["CLAUDE_CODE_PROJECT_DIR_NAME"] == "_router"
        assert "路由" in options.system_prompt["append"]

    asyncio.run(run())


def test_router_cancel_aborts_and_marks_cancelled(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog()
        started = asyncio.Event()

        async def slow_runner(agent, content, view, state):
            started.set()
            await asyncio.sleep(60)

        router = SessionRouter(store, catalog, agent_runner=slow_runner)
        task = asyncio.create_task(
            router.route("default", "hi", request_id="r-cancel")
        )
        await started.wait()
        assert await router.cancel("r-cancel") is True
        with pytest.raises(RouteCancelled):
            await task
        assert router.consume_cancelled("r-cancel") is True

    asyncio.run(run())


def test_router_cancel_before_route_starts_stays_cancelled(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog()

        async def runner(agent, content, view, state):
            state.accept("new")

        router = SessionRouter(store, catalog, agent_runner=runner)
        assert await router.cancel("r-pre") is False
        with pytest.raises(RouteCancelled):
            await router.route("default", "hi", request_id="r-pre")

    asyncio.run(run())


def test_router_cancel_after_decision_discards_it(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog()
        started = asyncio.Event()

        async def accept_then_wait(agent, content, view, state):
            state.accept("new")
            started.set()
            await asyncio.sleep(60)

        router = SessionRouter(store, catalog, agent_runner=accept_then_wait)
        task = asyncio.create_task(
            router.route("default", "hi", request_id="r-late")
        )
        await started.wait()
        assert await router.cancel("r-late") is True
        with pytest.raises(RouteCancelled):
            await task

    asyncio.run(run())


def test_router_serial_per_agent_and_pending_session_visible(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog(rows=[])
        release = asyncio.Event()
        started_one = asyncio.Event()
        calls = []

        async def runner(agent, content, view, state):
            calls.append(content)
            if content == "one":
                started_one.set()
                await release.wait()
                state.accept("new")
            else:
                # The new session created by the first routing is already a
                # visible candidate, even though no transcript exists yet.
                visible = view.selectable_ids()
                assert len(visible) == 1
                state.accept(next(iter(visible)))

        router = SessionRouter(store, catalog, agent_runner=runner)
        first = asyncio.create_task(router.route("default", "one", request_id="a1"))
        await started_one.wait()
        second = asyncio.create_task(router.route("default", "two", request_id="a2"))
        await asyncio.sleep(0.02)
        # Serial: the second routing waits for the first to finish.
        assert calls == ["one"]
        release.set()
        d1 = await first
        d2 = await second
        assert calls == ["one", "two"]
        assert d1.created is True
        assert d2.session_id == d1.session_id
        assert d2.created is False

    asyncio.run(run())


def test_router_pending_created_expires_unless_busy(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog(rows=[])
        now = [1000.0]
        busy: set[str] = set()
        seen: list[set[str]] = []

        async def runner(agent, content, view, state):
            if content == "one":
                state.accept("new")
            else:
                seen.append(set(view.selectable_ids()))
                state.accept("new")

        router = SessionRouter(
            store,
            catalog,
            registry=SimpleNamespace(is_busy=busy.__contains__),
            agent_runner=runner,
            clock=lambda: now[0],
        )
        await router.route("default", "one", request_id="p1")
        now[0] += 3601
        second = await router.route("default", "two", request_id="p2")
        assert seen == [set()]
        busy.add(second.session_id)
        now[0] += 7200
        await router.route("default", "three", request_id="p3")
        assert seen[1] == {second.session_id}

    asyncio.run(run())


def test_router_abandon_forgets_created_session(tmp_path) -> None:
    async def run():
        store = await _seeded_store(tmp_path)
        catalog = FakeCatalog(rows=[])

        async def runner(agent, content, view, state):
            state.accept("new")

        router = SessionRouter(store, catalog, agent_runner=runner)
        decision = await router.route("default", "hi", request_id="ab1")
        assert decision.created is True
        await router.abandon(decision.session_id)
        seen = []

        async def inspect(agent, content, view, state):
            seen.append(view.selectable_ids())
            state.accept("new")

        router2 = SessionRouter(store, catalog, agent_runner=inspect)
        await router2.route("default", "again", request_id="ab2")
        assert seen == [set()]

    asyncio.run(run())


# --------------------------------------------------------------- auto archive


class ArchiveStore:
    def __init__(self, agents, days):
        self._settings = SimpleNamespace(
            runtime=SimpleNamespace(session_auto_archive_days=days),
            agents=[SimpleNamespace(id=agent_id) for agent_id in agents],
        )

    async def get(self):
        return self._settings


NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
DAY_MS = 24 * 60 * 60 * 1000


def _ms(days_ago: float) -> int:
    return int(NOW.timestamp() * 1000 - days_ago * DAY_MS)


class _Busy:
    def __init__(self, busy_ids: set[str]) -> None:
        self._busy = busy_ids

    def is_busy(self, session_id: str) -> bool:
        return session_id in self._busy


def _archive_catalog():
    return FakeCatalog(
        rows=[
            {
                "id": S1,
                "title": "15 天前的会话",
                "last_modified": _ms(15),
                "archived": False,
            },
            {
                "id": S2,
                "title": "13 天前的会话",
                "last_modified": _ms(13),
                "archived": False,
            },
            {
                "id": S3,
                "title": "很旧的会话",
                "last_modified": _ms(99),
                "archived": False,
            },
            {
                "id": ARCHIVED,
                "title": "已归档",
                "last_modified": _ms(99),
                "archived": True,
            },
        ]
    )


def test_session_archive_archives_all_idle_unarchived_sessions() -> None:
    async def run():
        catalog = _archive_catalog()
        service = SessionArchiveService(
            ArchiveStore(["default"], 14), catalog, clock=lambda: NOW
        )
        archived = await service.run_once()
        assert archived == [S1, S3]
        assert catalog.archived_calls == [
            ("default", S1, True),
            ("default", S3, True),
        ]
        rows = {row["id"]: row for row in catalog.rows}
        assert rows[S1]["archived"] is True
        assert rows[S2]["archived"] is False
        assert rows[S3]["archived"] is True
        assert rows[ARCHIVED]["archived"] is True

        # A busy session is still active; the sweep leaves it alone.
        catalog_busy = _archive_catalog()
        service_busy = SessionArchiveService(
            ArchiveStore(["default"], 14),
            catalog_busy,
            registry=_Busy({S1}),
            clock=lambda: NOW,
        )
        assert await service_busy.run_once() == [S3]
        assert ("default", S1, True) not in catalog_busy.archived_calls

    asyncio.run(run())


def test_session_archive_boundary_and_disabled() -> None:
    async def run():
        catalog = _archive_catalog()
        # Exactly 14 days idle counts as expired.
        catalog.rows[0]["last_modified"] = _ms(14)
        service = SessionArchiveService(
            ArchiveStore(["default"], 14), catalog, clock=lambda: NOW
        )
        assert await service.run_once() == [S1, S3]

        # 0 disables automatic archiving entirely.
        catalog2 = _archive_catalog()
        disabled = SessionArchiveService(
            ArchiveStore(["default"], 0), catalog2, clock=lambda: NOW
        )
        assert await disabled.run_once() == []
        assert catalog2.archived_calls == []

    asyncio.run(run())


def test_session_archive_threshold_change_and_activity_timestamps() -> None:
    async def run():
        # Lowering the threshold archives both 15-day and 13-day sessions.
        catalog = _archive_catalog()
        service = SessionArchiveService(
            ArchiveStore(["default"], 10), catalog, clock=lambda: NOW
        )
        assert set(await service.run_once()) == {S1, S2, S3}

        # A catalog turn-timestamp overrides the file mtime: a recently
        # renamed idle session stays, while an old-but-just-touched file goes.
        catalog2 = _archive_catalog()
        stamps = {S1: _ms(1), S2: _ms(20), S3: _ms(30)}
        catalog2.last_turn_activity_ms = lambda sid, agent: stamps.get(sid)
        service2 = SessionArchiveService(
            ArchiveStore(["default"], 14), catalog2, clock=lambda: NOW
        )
        assert set(await service2.run_once()) == {S2, S3}

    asyncio.run(run())


def test_session_archive_respects_agents() -> None:
    async def run():
        catalog = _archive_catalog()
        service = SessionArchiveService(
            ArchiveStore(["other-agent"], 14), catalog, clock=lambda: NOW
        )
        assert await service.run_once() == []
        assert catalog.archived_calls == []

    asyncio.run(run())


def test_catalog_last_turn_activity_ignores_tags_and_sidechains(tmp_path) -> None:
    old = NOW - timedelta(days=20)
    old_row = {"type": "user", "timestamp": old.isoformat(), "message": {"content": "hi"}}
    tag_time = NOW.isoformat()
    lines = [
        json.dumps(old_row),
        json.dumps(
            {
                "type": "user",
                "timestamp": tag_time,
                "isMeta": True,
                "message": {"content": "meta"},
            }
        ),
        json.dumps(
            {
                "type": "assistant",
                "timestamp": tag_time,
                "isSidechain": True,
                "message": {"content": "side"},
            }
        ),
        json.dumps({"type": "tag", "timestamp": tag_time, "tag": "__hidden"}),
        json.dumps(
            {
                "type": "custom-title",
                "timestamp": tag_time,
                "customTitle": "renamed",
            }
        ),
    ]
    path = transcript_path(S1, "default", home=tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not json\n" + "\n".join(lines) + "\n", encoding="utf-8")
    catalog = SessionCatalog(store=None, home=tmp_path)
    assert catalog.last_turn_activity_ms(S1, "default") == int(old.timestamp() * 1000)
    assert catalog.last_turn_activity_ms(S2, "default") is None
