"""API tests for the automatic entry, session modes and settings wiring."""

from __future__ import annotations

import functools

from app.services.claude_runner import transcript_path
from app.services.session_router import RouteCancelled, RouteDecision, RouteError

SESSION_ID = "11111111-1111-4111-8111-111111111111"
AUTO_SID = "22222222-2222-4222-8222-222222222222"
MANUAL_SID = "33333333-3333-4333-8333-333333333333"


def _call(client, function, /, *args, **kwargs):
    return client.portal.call(functools.partial(function, *args, **kwargs))


class FakeRegistry:
    def __init__(self, busy_ids=()):
        self.turns = []
        self.busy_ids = set(busy_ids)

    async def submit(self, turn):
        self.turns.append(turn)
        return "turn-1"

    def is_busy(self, session_id):
        return session_id in self.busy_ids

    def session_agent(self, session_id):
        return None

    def begin_delete(self, session_id):
        return True

    def finish_delete(self, session_id):
        return None

    async def close_session(self, session_id):
        return None


class FakeCatalog:
    def __init__(self, rows=None):
        self.rows = rows if rows is not None else [
            {
                "id": AUTO_SID,
                "title": "缠论中枢画法讨论",
                "last_modified": 1000,
                "channel_name": None,
                "channel_type": None,
                "archived": False,
            },
            {
                "id": MANUAL_SID,
                "title": "发布清单核对",
                "last_modified": 900,
                "channel_name": None,
                "channel_type": None,
                "archived": False,
            },
        ]
        self.deleted = []

    async def list_sessions(self, agent_id):
        return [dict(row) for row in self.rows]

    def owns(self, agent_id, session_id):
        if agent_id != "default":
            return False
        return any(row["id"] == session_id for row in self.rows)

    async def exists_anywhere(self, session_id):
        return any(row["id"] == session_id for row in self.rows)

    async def delete(self, agent_id, session_id):
        self.deleted.append((agent_id, session_id))
        self.rows = [row for row in self.rows if row["id"] != session_id]
        return True


class StubRouter:
    def __init__(self, *, decision=None, error=None, cancelled_after=False):
        self.decision = decision
        self.error = error
        self.cancelled_after = cancelled_after
        self.calls = []
        self.cancel_calls = []
        self.abandoned = []
        self.consume_count = 0

    async def route(self, agent_id, content, *, request_id):
        self.calls.append((agent_id, content, request_id))
        if self.error is not None:
            raise self.error
        return self.decision

    async def cancel(self, request_id):
        self.cancel_calls.append(request_id)
        return True

    def consume_cancelled(self, request_id):
        self.consume_count += 1
        return self.cancelled_after

    async def abandon(self, session_id):
        self.abandoned.append(session_id)


def _setup(client, stub, registry=None, catalog=None):
    client.app.state.registry = registry or FakeRegistry()
    client.app.state.session_catalog = catalog or FakeCatalog()
    client.app.state.session_router = stub
    return client.app.state.registry


def test_auto_message_continues_existing_session(client) -> None:
    stub = StubRouter(decision=RouteDecision(session_id=AUTO_SID))
    registry = _setup(client, stub)
    response = client.post(
        "/api/chat/auto/messages",
        json={
            "agent_id": "default",
            "content": "  盘整背驰怎么算  ",
            "request_id": "req-1",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body == {
        "session_id": AUTO_SID,
        "turn_id": "turn-1",
        "accepted": True,
        "created": False,
    }
    assert stub.calls == [("default", "盘整背驰怎么算", "req-1")]
    turn = registry.turns[0]
    assert turn.session_id == AUTO_SID
    assert turn.prompt == "盘整背驰怎么算"
    assert turn.source == "manual"


def test_auto_message_new_session_is_recorded_auto(client) -> None:
    new_sid = "55555555-5555-4555-8555-555555555555"
    stub = StubRouter(decision=RouteDecision(session_id=new_sid, created=True))
    registry = _setup(client, stub)
    modes = client.app.state.session_modes
    # The router records the new auto session before returning its decision.
    _call(client, modes.set_mode, new_sid, "auto")
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "default", "content": "今天适合做什么", "request_id": "req-2"},
    )
    assert response.status_code == 201
    assert response.json()["session_id"] == new_sid
    assert response.json()["created"] is True
    assert registry.turns[0].session_id == new_sid
    assert AUTO_SID not in _call(client, modes.auto_ids)


def test_auto_message_failure_has_no_fallback(client) -> None:
    stub = StubRouter(error=RouteError("路由失败：路由 Agent 调用出错（模型返回错误）"))
    registry = _setup(client, stub)
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "default", "content": "hi", "request_id": "req-3"},
    )
    assert response.status_code == 502
    assert "路由失败" in response.json()["detail"]
    assert registry.turns == []
    assert client.app.state.session_modes.path.exists() is False


def test_auto_message_cancelled_never_enqueues(client) -> None:
    stub = StubRouter(error=RouteCancelled())
    registry = _setup(client, stub)
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "default", "content": "hi", "request_id": "req-4"},
    )
    assert response.status_code == 409
    assert registry.turns == []


def test_auto_message_race_cancel_suppresses_enqueue(client) -> None:
    stub = StubRouter(
        decision=RouteDecision(session_id=AUTO_SID), cancelled_after=True
    )
    registry = _setup(client, stub)
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "default", "content": "hi", "request_id": "req-5"},
    )
    assert response.status_code == 409
    assert registry.turns == []


def test_auto_message_rejects_unknown_agent(client) -> None:
    stub = StubRouter(decision=RouteDecision(session_id=AUTO_SID))
    _setup(client, stub)
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "missing", "content": "hi", "request_id": "req-6"},
    )
    assert response.status_code == 404
    assert stub.calls == []


def test_auto_message_requires_router_runtime(client) -> None:
    client.app.state.registry = FakeRegistry()
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "default", "content": "hi", "request_id": "req-7"},
    )
    assert response.status_code == 503


def test_auto_cancel_delegates_to_router(client) -> None:
    stub = StubRouter()
    _setup(client, stub)
    response = client.post("/api/chat/auto/cancel", json={"request_id": "req-8"})
    assert response.status_code == 200
    assert response.json() == {"cancelled": True}
    assert stub.cancel_calls == ["req-8"]


def test_sessions_list_reports_mode(client) -> None:
    _setup(client, StubRouter())
    modes = client.app.state.session_modes
    _call(client, modes.set_mode, AUTO_SID, "auto")
    body = client.get("/api/agents/default/sessions").json()
    by_id = {row["id"]: row for row in body}
    assert by_id[AUTO_SID]["mode"] == "auto"
    assert by_id[MANUAL_SID]["mode"] == "manual"


def test_session_mode_endpoint_toggle_and_ownership(client) -> None:
    _setup(client, StubRouter())
    response = client.post(
        f"/api/sessions/{AUTO_SID}/mode?agent_id=default",
        json={"mode": "auto"},
    )
    assert response.status_code == 200
    assert response.json() == {"mode": "auto"}
    body = client.get("/api/agents/default/sessions").json()
    assert {row["id"]: row["mode"] for row in body}[AUTO_SID] == "auto"

    response = client.post(
        f"/api/sessions/{AUTO_SID}/mode?agent_id=default",
        json={"mode": "manual"},
    )
    assert response.status_code == 200
    body = client.get("/api/agents/default/sessions").json()
    assert {row["id"]: row["mode"] for row in body}[AUTO_SID] == "manual"

    # A brand-new session id (from 「新建会话」, no transcript yet) can switch
    # mode; another Agent's existing session and invalid ids are rejected.
    response = client.post(
        f"/api/sessions/{SESSION_ID}/mode?agent_id=default",
        json={"mode": "auto"},
    )
    assert response.status_code == 200
    response = client.post(
        f"/api/sessions/{AUTO_SID}/mode?agent_id=other",
        json={"mode": "auto"},
    )
    assert response.status_code == 404
    response = client.post(
        "/api/sessions/not-a-uuid/mode?agent_id=default",
        json={"mode": "auto"},
    )
    assert response.status_code == 404


def test_mark_auto_on_manual_send_records_mode(client) -> None:
    registry = _setup(client, StubRouter())
    session_id = "66666666-6666-4666-8666-666666666666"
    response = client.post(
        "/api/chat/messages",
        json={
            "agent_id": "default",
            "session_id": session_id,
            "content": "hi",
            "mark_auto": True,
        },
    )
    assert response.status_code == 201
    modes = client.app.state.session_modes
    assert _call(client, modes.is_auto, session_id) is True
    assert registry.turns[0].session_id == session_id

    # Without the flag the session stays manual (unknown = manual).
    other = "77777777-7777-4777-8777-777777777777"
    response = client.post(
        "/api/chat/messages",
        json={"agent_id": "default", "session_id": other, "content": "hi"},
    )
    assert response.status_code == 201
    assert _call(client, modes.is_auto, other) is False


def test_delete_session_clears_mode(client) -> None:
    catalog = FakeCatalog()
    _setup(client, StubRouter(), catalog=catalog)
    modes = client.app.state.session_modes
    _call(client, modes.set_mode, AUTO_SID, "auto")
    response = client.delete(f"/api/sessions/{AUTO_SID}?agent_id=default")
    assert response.status_code == 200
    assert catalog.deleted == [("default", AUTO_SID)]
    assert _call(client, modes.is_auto, AUTO_SID) is False


def test_auto_message_routes_by_text_and_enqueues_full_content(client) -> None:
    stub = StubRouter(decision=RouteDecision(session_id=AUTO_SID))
    registry = _setup(client, stub)
    content = "附件已上传到工作区：\n- a.png（工作区路径：uploads/a.png，大小：12 字节）\n\n看看这个图"
    response = client.post(
        "/api/chat/auto/messages",
        json={
            "agent_id": "default",
            "content": content,
            "route_text": "看看这个图",
            "request_id": "req-text",
        },
    )
    assert response.status_code == 201
    # The router sees the typed text; the destination gets the full message.
    assert stub.calls == [("default", "看看这个图", "req-text")]
    assert registry.turns[0].prompt == content


def test_auto_message_abandons_created_session_when_enqueue_fails(client) -> None:
    new_sid = "77777777-7777-4777-8777-777777777777"
    stub = StubRouter(decision=RouteDecision(session_id=new_sid, created=True))

    class FailingRegistry(FakeRegistry):
        async def submit(self, turn):
            raise RuntimeError("shutting down")

    _setup(client, stub, registry=FailingRegistry())
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "default", "content": "hi", "request_id": "req-fail"},
    )
    assert response.status_code == 503
    assert stub.abandoned == [new_sid]


def test_auto_message_race_cancel_abandons_created_session(client) -> None:
    new_sid = "88888888-8888-4888-8888-888888888888"
    stub = StubRouter(
        decision=RouteDecision(session_id=new_sid, created=True),
        cancelled_after=True,
    )
    registry = _setup(client, stub)
    response = client.post(
        "/api/chat/auto/messages",
        json={"agent_id": "default", "content": "hi", "request_id": "req-race"},
    )
    assert response.status_code == 409
    assert registry.turns == []
    assert stub.abandoned == [new_sid]


def test_mark_auto_rejected_for_existing_session(client) -> None:
    registry = _setup(client, StubRouter())
    path = transcript_path(SESSION_ID, "default")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    try:
        response = client.post(
            "/api/chat/messages",
            json={
                "agent_id": "default",
                "session_id": SESSION_ID,
                "content": "hi",
                "mark_auto": True,
            },
        )
    finally:
        path.unlink(missing_ok=True)
    assert response.status_code == 400
    assert registry.turns == []
