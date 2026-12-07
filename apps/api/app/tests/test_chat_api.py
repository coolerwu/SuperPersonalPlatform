import functools

import pytest

from app.services import commands, session_catalog
from app.services.claude_runner import transcript_path
from app.services.session_registry import InterruptResult, SessionDeletingError
from app.services.turn_stream import TurnStream

SESSION_ID = "11111111-1111-1111-1111-111111111111"


def _store(client):
    return client.app.state.settings_store


def _call(client, function, /, *args, **kwargs):
    return client.portal.call(functools.partial(function, *args, **kwargs))


class RecordingRegistry:
    def __init__(
        self, *, busy=False, interrupted=False, submit_error=None, session_owner=None
    ):
        self.turns = []
        self.busy = busy
        self.interrupted = interrupted
        self.interrupt_calls = []
        self.cancel_calls = []
        self.cancel_result = True
        self.closed = []
        self.submit_error = submit_error
        self.session_owner = session_owner
        self.current_turn = None
        self.turn_streams: dict[tuple[str, str], TurnStream] = {}

    async def submit(self, turn):
        if self.submit_error is not None:
            raise self.submit_error
        self.turns.append(turn)
        return "turn-1"

    def is_busy(self, session_id):
        return self.busy

    def session_agent(self, session_id):
        return self.session_owner

    def current_turn_id(self, session_id):
        return self.current_turn

    def stream(self, turn_id, session_id=None):
        return self.turn_streams.get((turn_id, session_id))

    async def interrupt(self, session_id):
        self.interrupt_calls.append(session_id)
        return InterruptResult(self.interrupted)

    async def cancel_queued(self, session_id, turn_id):
        self.cancel_calls.append((session_id, turn_id))
        return self.cancel_result

    async def close_session(self, session_id):
        self.closed.append(session_id)


class RecordingCatalog:
    def __init__(
        self,
        *,
        deleted=True,
        messages=None,
        earlier=None,
        rename_error=None,
        set_archive_error=None,
    ):
        self.deleted = deleted
        self.rows = messages or []
        self.earlier_rows = earlier or []
        self.rename_error = rename_error
        self.set_archive_error = set_archive_error
        self.deleted_ids = []
        self.message_calls = []
        self.earlier_calls = []
        self.rename_calls = []
        self.archive_calls = []
        self.list_rows = []

    async def delete(self, agent_id, session_id):
        self.deleted_ids.append((agent_id, session_id))
        return self.deleted

    async def list_sessions(self, agent_id):
        return self.list_rows

    async def set_archived(self, session_id, archived, *, agent_id=None):
        self.archive_calls.append((session_id, archived, agent_id))
        if self.set_archive_error is not None:
            raise self.set_archive_error

    async def messages(self, session_id, *, agent_id=None):
        self.message_calls.append((session_id, agent_id))
        return self.rows

    async def earlier_messages(self, session_id, *, agent_id=None, before=""):
        self.earlier_calls.append((session_id, agent_id, before))
        return self.earlier_rows

    async def rename(self, session_id, title, *, agent_id=None):
        self.rename_calls.append((session_id, title, agent_id))
        if self.rename_error is not None:
            raise self.rename_error


@pytest.fixture
def fake_registry(client):
    registry = RecordingRegistry()
    client.app.state.registry = registry
    return registry


def test_send_message_enqueues(client, fake_registry):
    response = client.post(
        "/api/chat/messages",
        json={
            "agent_id": "default",
            "session_id": SESSION_ID,
            "content": "  hi  ",
        },
    )
    assert response.status_code == 201
    assert response.json() == {
        "session_id": SESSION_ID,
        "turn_id": "turn-1",
        "accepted": True,
    }
    turn = fake_registry.turns[0]
    assert turn.prompt == "hi"
    assert turn.session_id == SESSION_ID
    assert turn.agent_id == "default"
    assert turn.source == "manual"


@pytest.mark.parametrize("status", ["paused", "archived"])
def test_send_message_rejects_inactive_agent(client, fake_registry, status):
    agent = client.post("/api/agents", json={"name": f"Inactive-{status}"}).json()
    if status == "archived":
        assert client.delete(f"/api/agents/{agent['id']}").status_code == 200
    else:
        assert (
            client.put(
                f"/api/agents/{agent['id']}", json={"status": "paused"}
            ).status_code
            == 200
        )
    response = client.post(
        "/api/chat/messages",
        json={"agent_id": agent["id"], "session_id": SESSION_ID, "content": "hi"},
    )
    assert response.status_code == 409
    assert "暂停或归档" in response.json()["detail"]
    assert fake_registry.turns == []


def test_send_message_rejects_unknown_agent(client, fake_registry):
    response = client.post(
        "/api/chat/messages",
        json={"agent_id": "missing", "session_id": SESSION_ID, "content": "hi"},
    )
    assert response.status_code == 404
    assert fake_registry.turns == []


def test_send_message_rejects_session_owned_by_another_agent(client, fake_registry):
    other = client.post("/api/agents", json={"name": "Other"}).json()
    path = transcript_path(SESSION_ID, other["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n", "utf-8")
    try:
        response = client.post(
            "/api/chat/messages",
            json={"agent_id": "default", "session_id": SESSION_ID, "content": "hi"},
        )
        assert response.status_code == 409
        assert response.json()["detail"] == "session id belongs to another agent"
        assert fake_registry.turns == []
    finally:
        path.unlink(missing_ok=True)


def test_send_message_allows_the_session_owner(client, fake_registry):
    path = transcript_path(SESSION_ID, "default")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n", "utf-8")
    try:
        response = client.post(
            "/api/chat/messages",
            json={"agent_id": "default", "session_id": SESSION_ID, "content": "hi"},
        )
        assert response.status_code == 201
    finally:
        path.unlink(missing_ok=True)


def test_send_message_rejects_session_being_deleted(client):
    client.app.state.registry = RecordingRegistry(
        submit_error=SessionDeletingError("session is being deleted")
    )
    response = client.post(
        "/api/chat/messages",
        json={"agent_id": "default", "session_id": SESSION_ID, "content": "hi"},
    )
    assert response.status_code == 409
    assert "being deleted" in response.json()["detail"]


def test_send_message_rejects_blank_content(client, fake_registry):
    response = client.post(
        "/api/chat/messages",
        json={"session_id": SESSION_ID, "content": "   "},
    )
    assert response.status_code == 400
    assert fake_registry.turns == []


def test_send_message_rejects_invalid_session_id(client, fake_registry):
    response = client.post(
        "/api/chat/messages",
        json={
            "agent_id": "agent-x",
            "session_id": "../../../etc/passwd",
            "content": "hi",
        },
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "invalid session id"}
    assert fake_registry.turns == []


def test_send_message_without_registry_is_503(client):
    response = client.post(
        "/api/chat/messages",
        json={"session_id": SESSION_ID, "content": "hi"},
    )
    assert response.status_code == 503


def test_send_message_with_closed_registry_is_503(client):
    client.app.state.registry = RecordingRegistry(
        submit_error=RuntimeError("registry is closed")
    )
    response = client.post(
        "/api/chat/messages",
        json={"session_id": SESSION_ID, "content": "hi"},
    )
    assert response.status_code == 503


def test_interrupt_endpoint(client):
    client.app.state.registry = RecordingRegistry(interrupted=True)
    response = client.post(f"/api/sessions/{SESSION_ID}/interrupt")
    assert response.status_code == 200
    assert response.json() == {"interrupted": True, "cancelled_turn_ids": []}


def test_interrupt_without_registry_is_503(client):
    response = client.post(f"/api/sessions/{SESSION_ID}/interrupt")
    assert response.status_code == 503


def test_commands_without_registry_is_503(client):
    response = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "command": "/help"},
    )
    assert response.status_code == 503


def test_slash_commands_reads_the_runtime(client):
    class Runner:
        def slash_commands(self, agent_id):
            return ["compact", "context"] if agent_id == "default" else []

    client.app.state.runner = Runner()
    body = client.get(
        "/api/chat/slash-commands", params={"agent_id": "default"}
    ).json()
    assert body == {"commands": ["compact", "context"]}
    assert client.get(
        "/api/chat/slash-commands", params={"agent_id": "other"}
    ).json() == {"commands": []}


def test_slash_commands_without_runtime_is_empty(client):
    assert client.get(
        "/api/chat/slash-commands", params={"agent_id": "default"}
    ).json() == {"commands": []}


def _runtime_with_commands(client, names):
    class Runner:
        def slash_commands(self, agent_id):
            return names if agent_id == "default" else []

    client.app.state.runner = Runner()


def test_known_claude_command_is_forwarded(client, fake_registry):
    _runtime_with_commands(client, ["compact", "plugin:command"])
    for command in ("/compact", "/plugin:command"):
        body = client.post(
            "/api/chat/commands",
            json={"agent_id": "default", "command": command},
        ).json()
        assert body["forward"] is True, command
        assert body["reply"] == ""
    body = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "command": "/COMPACT"},
    ).json()
    assert body["forward"] is True
    assert body["command"] == "/compact"


def test_unknown_claude_command_lists_runtime_commands(client, fake_registry):
    _runtime_with_commands(client, ["compact", "context"])
    body = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "command": "/nope"},
    ).json()
    assert body["forward"] is False
    assert "未知命令" in body["reply"]
    assert "/compact" in body["reply"]
    assert "/context" in body["reply"]


def test_unknown_claude_command_before_init_is_not_ready(client, fake_registry):
    body = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "command": "/compact"},
    ).json()
    assert body["forward"] is False
    assert body["reply"] == commands.COMMANDS_NOT_READY_TEXT


def test_help_command(client, fake_registry):
    response = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "session_id": SESSION_ID, "command": "/help"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["command"] == "/help"
    assert body["reply"] == commands.HELP_TEXT


def test_status_command(client, fake_registry):
    response = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "session_id": SESSION_ID, "command": "/status"},
    )
    assert response.status_code == 200
    reply = response.json()["reply"]
    assert "Agent：default" in reply
    assert f"会话：{SESSION_ID}" in reply
    assert "状态：空闲" in reply
    assert "None" not in reply


def test_status_command_without_session(client, fake_registry):
    response = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "command": "/status"},
    )
    assert response.status_code == 200
    assert response.json()["reply"] == commands.NO_SESSION_TEXT


def test_stop_command(client, fake_registry):
    fake_registry.interrupted = True
    response = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "session_id": SESSION_ID, "command": "/stop"},
    )
    assert response.status_code == 200
    assert response.json()["reply"] == commands.STOP_REQUESTED_TEXT
    assert fake_registry.interrupt_calls == [SESSION_ID]


def test_stop_command_without_session(client, fake_registry):
    response = client.post(
        "/api/chat/commands",
        json={"agent_id": "default", "command": "/stop"},
    )
    assert response.status_code == 200
    assert response.json()["reply"] == commands.STOP_EMPTY_TEXT
    assert fake_registry.interrupt_calls == []


def test_stream_without_registry_is_503(client):
    response = client.get(f"/api/sessions/{SESSION_ID}/stream")
    assert response.status_code == 503


def test_stream_without_active_turn_is_409(client, fake_registry):
    fake_registry.current_turn_id = lambda session_id: None
    response = client.get(f"/api/sessions/{SESSION_ID}/stream")
    assert response.status_code == 409


def test_stream_replays_events_and_unsubscribes(client):
    stream = TurnStream()
    stream.publish({"type": "assistant_delta", "delta": "hello"})
    stream.publish({"type": "turn_end", "status": "completed"})

    class StreamRegistry:
        def current_turn_id(self, session_id):
            return "turn-1"

        def stream(self, turn_id, session_id=None):
            if turn_id == "turn-1" and session_id == SESSION_ID:
                return stream
            return None

    client.app.state.registry = StreamRegistry()
    with client.stream("GET", f"/api/sessions/{SESSION_ID}/stream") as response:
        body = "".join(response.iter_text())
    assert response.status_code == 200
    assert "id: 0" in body
    assert "id: 1" in body
    assert "assistant_delta" in body
    assert "turn_end" in body
    assert stream._subscribers == set()


def test_stream_after_skips_seen_events(client):
    stream = TurnStream()
    stream.publish({"type": "assistant_delta", "delta": "old"})
    stream.publish({"type": "assistant_delta", "delta": "new"})
    stream.publish({"type": "turn_end", "status": "completed"})

    class StreamRegistry:
        def current_turn_id(self, session_id):
            return "turn-1"

        def stream(self, turn_id, session_id=None):
            return stream if turn_id == "turn-1" else None

    client.app.state.registry = StreamRegistry()
    with client.stream(
        "GET", f"/api/sessions/{SESSION_ID}/stream?turn_id=turn-1&after=1"
    ) as response:
        body = "".join(response.iter_text())
    assert response.status_code == 200
    assert '"old"' not in body
    assert "id: 0" not in body
    assert "id: 1" in body
    assert '"new"' in body


def test_delete_busy_session_conflicts(client):
    client.app.state.registry = RecordingRegistry(busy=True)
    response = client.delete(f"/api/sessions/{SESSION_ID}?agent_id=default")
    assert response.status_code == 409


def test_delete_success_closes_cached_client(client):
    registry = RecordingRegistry()
    catalog = RecordingCatalog(deleted=True)
    client.app.state.registry = registry
    client.app.state.session_catalog = catalog
    response = client.delete(f"/api/sessions/{SESSION_ID}?agent_id=default")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert catalog.deleted_ids == [("default", SESSION_ID)]
    assert registry.closed == [SESSION_ID]


def test_delete_missing_session_returns_404(client):
    registry = RecordingRegistry()
    client.app.state.registry = registry
    client.app.state.session_catalog = RecordingCatalog(deleted=False)
    response = client.delete(f"/api/sessions/{SESSION_ID}?agent_id=default")
    assert response.status_code == 404
    assert registry.closed == []


def test_rename_invalid_id_returns_400(client):
    client.app.state.session_catalog = RecordingCatalog(rename_error=ValueError("bad"))
    response = client.post(
        f"/api/sessions/{SESSION_ID}/rename?agent_id=default",
        json={"title": "new"},
    )
    assert response.status_code == 400


def test_rename_missing_session_returns_404(client):
    client.app.state.session_catalog = RecordingCatalog(
        rename_error=FileNotFoundError("missing")
    )
    response = client.post(
        f"/api/sessions/{SESSION_ID}/rename?agent_id=default",
        json={"title": "new"},
    )
    assert response.status_code == 404


def test_rename_requires_agent_id(client):
    client.app.state.session_catalog = RecordingCatalog()
    response = client.post(
        f"/api/sessions/{SESSION_ID}/rename",
        json={"title": "new"},
    )
    assert response.status_code == 422


def test_rename_success(client):
    catalog = RecordingCatalog()
    client.app.state.session_catalog = catalog
    response = client.post(
        f"/api/sessions/{SESSION_ID}/rename?agent_id=default",
        json={"title": " new "},
    )
    assert response.status_code == 200
    assert response.json() == {"renamed": True}
    assert catalog.rename_calls == [(SESSION_ID, "new", "default")]


def test_messages_requires_agent_id(client):
    client.app.state.session_catalog = RecordingCatalog()
    response = client.get(f"/api/sessions/{SESSION_ID}/messages")
    assert response.status_code == 422


def test_messages_returns_transcript(client):
    catalog = RecordingCatalog(
        messages=[{"id": "m1", "role": "user", "content": "hi", "blocks": []}]
    )
    client.app.state.session_catalog = catalog
    response = client.get(
        f"/api/sessions/{SESSION_ID}/messages?agent_id=default"
    )
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": "m1",
            "role": "user",
            "content": "hi",
            "blocks": [],
            "rounds": [],
            "variant": "",
            "artifacts": [],
        }
    ]
    assert catalog.message_calls == [(SESSION_ID, "default")]


def test_messages_before_compaction_loads_earlier_history(client):
    boundary = "11111111-2222-4333-8444-555555555555"
    catalog = RecordingCatalog(
        earlier=[{"id": "m0", "role": "user", "content": "旧问题", "blocks": []}]
    )
    client.app.state.session_catalog = catalog
    response = client.get(
        f"/api/sessions/{SESSION_ID}/messages?agent_id=default&before={boundary}"
    )
    assert response.status_code == 200
    assert response.json()[0]["content"] == "旧问题"
    assert catalog.earlier_calls == [(SESSION_ID, "default", boundary)]
    assert catalog.message_calls == []


def test_messages_before_requires_message_id(client):
    client.app.state.session_catalog = RecordingCatalog()
    response = client.get(
        f"/api/sessions/{SESSION_ID}/messages?agent_id=default&before=oops"
    )
    assert response.status_code == 400


class DeletingRegistry(RecordingRegistry):
    def __init__(self, *, busy=False):
        super().__init__(busy=busy)
        self.deleting: set[str] = set()
        self.delete_attempts: list[str] = []
        self.finished: list[str] = []

    def begin_delete(self, session_id):
        self.delete_attempts.append(session_id)
        if self.busy:
            return False
        self.deleting.add(session_id)
        return True

    def finish_delete(self, session_id):
        self.finished.append(session_id)
        self.deleting.discard(session_id)


def test_delete_uses_atomic_begin_delete_and_finishes(client):
    registry = DeletingRegistry()
    client.app.state.registry = registry
    client.app.state.session_catalog = RecordingCatalog(deleted=True)

    response = client.delete(f"/api/sessions/{SESSION_ID}?agent_id=default")

    assert response.status_code == 200
    assert registry.delete_attempts == [SESSION_ID]
    assert registry.finished == [SESSION_ID]
    assert registry.deleting == set()


def test_delete_refused_when_begin_delete_fails(client):
    registry = DeletingRegistry(busy=True)
    client.app.state.registry = registry
    client.app.state.session_catalog = RecordingCatalog(deleted=True)

    response = client.delete(f"/api/sessions/{SESSION_ID}?agent_id=default")

    assert response.status_code == 409
    assert registry.finished == []
    registry.finish_delete(SESSION_ID)


def test_delete_releases_delete_marker_when_catalog_raises(client):
    class RaisingCatalog(RecordingCatalog):
        async def delete(self, agent_id, session_id):
            raise RuntimeError("sdk delete failed")

    registry = DeletingRegistry()
    client.app.state.registry = registry
    client.app.state.session_catalog = RaisingCatalog()

    with pytest.raises(RuntimeError):
        client.delete(f"/api/sessions/{SESSION_ID}?agent_id=default")

    assert registry.finished == [SESSION_ID]
    assert registry.deleting == set()


def test_send_message_rejects_session_claimed_by_another_registry_owner(client):
    client.app.state.registry = RecordingRegistry(session_owner="another-agent")
    response = client.post(
        "/api/chat/messages",
        json={"agent_id": "default", "session_id": SESSION_ID, "content": "hi"},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "session id belongs to another agent"


def test_send_message_allows_session_claimed_by_the_same_registry_owner(client):
    registry = RecordingRegistry(session_owner="default")
    client.app.state.registry = registry
    response = client.post(
        "/api/chat/messages",
        json={"agent_id": "default", "session_id": SESSION_ID, "content": "hi"},
    )
    assert response.status_code == 201
    assert len(registry.turns) == 1


def test_session_turn_without_registry_is_503(client):
    client.app.state.registry = None
    response = client.get(f"/api/sessions/{SESSION_ID}/turn")
    assert response.status_code == 503


def test_session_turn_reports_idle_session(client, fake_registry):
    fake_registry.busy = False
    fake_registry.current_turn = None
    response = client.get(f"/api/sessions/{SESSION_ID}/turn")
    assert response.status_code == 200
    assert response.json() == {"turn_id": None, "busy": False, "alive": False}


def test_session_turn_reports_running_and_queued_sessions(client, fake_registry):
    fake_registry.busy = True
    fake_registry.current_turn = "turn-9"
    response = client.get(f"/api/sessions/{SESSION_ID}/turn")
    assert response.json() == {"turn_id": "turn-9", "busy": True, "alive": False}

    fake_registry.current_turn = None
    response = client.get(f"/api/sessions/{SESSION_ID}/turn")
    assert response.json() == {"turn_id": None, "busy": True, "alive": False}


def test_session_turn_reports_whether_a_turn_is_alive(client, fake_registry):
    stream = TurnStream()
    fake_registry.turn_streams[("turn-9", SESSION_ID)] = stream
    response = client.get(f"/api/sessions/{SESSION_ID}/turn?turn_id=turn-9")
    assert response.json() == {"turn_id": None, "busy": False, "alive": True}

    stream.close()
    response = client.get(f"/api/sessions/{SESSION_ID}/turn?turn_id=turn-9")
    assert response.json()["alive"] is False

    response = client.get(f"/api/sessions/{SESSION_ID}/turn?turn_id=missing")
    assert response.json()["alive"] is False


def test_cancel_queued_turn_returns_result(client, fake_registry):
    response = client.post(
        f"/api/sessions/{SESSION_ID}/turns/turn-2/cancel"
    )
    assert response.status_code == 200
    assert response.json() == {"cancelled": True}
    assert fake_registry.cancel_calls == [(SESSION_ID, "turn-2")]

    fake_registry.cancel_result = False
    response = client.post(
        f"/api/sessions/{SESSION_ID}/turns/turn-2/cancel"
    )
    assert response.json() == {"cancelled": False}


def test_cancel_queued_turn_without_registry_is_503(client):
    client.app.state.registry = None
    response = client.post(
        f"/api/sessions/{SESSION_ID}/turns/turn-2/cancel"
    )
    assert response.status_code == 503


def test_session_list_includes_archived_flag(client, fake_registry):
    catalog = RecordingCatalog()
    catalog.list_rows = [
        {"id": "s1", "title": "archived", "last_modified": 2, "archived": True},
        {"id": "s2", "title": "active", "last_modified": 1, "archived": False},
    ]
    client.app.state.session_catalog = catalog
    response = client.get("/api/agents/default/sessions")
    assert response.status_code == 200
    assert [(row["id"], row["archived"]) for row in response.json()] == [
        ("s1", True),
        ("s2", False),
    ]


def test_archive_and_unarchive_session(client, fake_registry):
    catalog = RecordingCatalog()
    client.app.state.session_catalog = catalog
    response = client.post(
        f"/api/sessions/{SESSION_ID}/archive?agent_id=default",
        json={"archived": True},
    )
    assert response.status_code == 200
    assert response.json() == {"archived": True}

    fake_registry.busy = True
    response = client.post(
        f"/api/sessions/{SESSION_ID}/archive?agent_id=default",
        json={"archived": False},
    )
    assert response.status_code == 200
    assert catalog.archive_calls == [
        (SESSION_ID, True, "default"),
        (SESSION_ID, False, "default"),
    ]


def test_archive_rejects_busy_session(client, fake_registry):
    catalog = RecordingCatalog()
    client.app.state.session_catalog = catalog
    fake_registry.busy = True
    response = client.post(
        f"/api/sessions/{SESSION_ID}/archive?agent_id=default",
        json={"archived": True},
    )
    assert response.status_code == 409
    assert catalog.archive_calls == []


def test_archive_missing_or_invalid_session(client, fake_registry):
    catalog = RecordingCatalog(set_archive_error=FileNotFoundError("missing"))
    client.app.state.session_catalog = catalog
    response = client.post(
        f"/api/sessions/{SESSION_ID}/archive?agent_id=default",
        json={"archived": True},
    )
    assert response.status_code == 404

    catalog.set_archive_error = ValueError("bad")
    response = client.post(
        f"/api/sessions/{SESSION_ID}/archive?agent_id=default",
        json={"archived": True},
    )
    assert response.status_code == 400


def test_send_message_clears_archive(client, fake_registry, monkeypatch):
    calls = []

    async def fake_clear(session_id):
        calls.append(session_id)
        return True

    monkeypatch.setattr(session_catalog, "clear_archive", fake_clear)
    response = client.post(
        "/api/chat/messages",
        json={
            "agent_id": "default",
            "session_id": SESSION_ID,
            "content": "hi",
        },
    )
    assert response.status_code == 201
    assert calls == [SESSION_ID]
    assert len(fake_registry.turns) == 1


def test_send_message_survives_archive_clear_failure(
    client, fake_registry, monkeypatch
):
    async def boom(session_id):
        raise OSError("disk")

    monkeypatch.setattr(session_catalog, "clear_archive", boom)
    response = client.post(
        "/api/chat/messages",
        json={
            "agent_id": "default",
            "session_id": SESSION_ID,
            "content": "hi",
        },
    )
    assert response.status_code == 201
    assert len(fake_registry.turns) == 1
