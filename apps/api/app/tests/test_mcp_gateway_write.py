import logging

from app.config import settings as app_settings
from app.services import mcp_gateway
from app.tests.mcp_gateway_support import (
    DANGER_TOOLS,
    READ_TOOLS,
    WRITE_TOOLS,
    access_token,
    call,
    disable,
    list_tools,
)


def test_scope_surfaces_and_annotations(client):
    read_token = access_token(client, ("knowledge:read",))
    assert set(list_tools(client, read_token)) == READ_TOOLS

    write_token = access_token(
        client, ("knowledge:read", "knowledge:write")
    )
    write_surface = list_tools(client, write_token)
    assert set(write_surface) == READ_TOOLS | WRITE_TOOLS
    assert write_surface["create"]["annotations"]["readOnlyHint"] is False
    assert write_surface["create"]["annotations"].get("destructiveHint") in (
        None,
        False,
    )

    all_token = access_token(
        client, ("knowledge:read", "knowledge:write", "knowledge:danger")
    )
    all_surface = list_tools(client, all_token)
    assert set(all_surface) == READ_TOOLS | WRITE_TOOLS | DANGER_TOOLS
    for name in DANGER_TOOLS:
        assert all_surface[name]["annotations"]["destructiveHint"] is True
        assert all_surface[name]["annotations"]["readOnlyHint"] is False
    disable(client)


def test_write_scope_creates_and_retries_append_idempotently(client, caplog):
    token = access_token(client, ("knowledge:read", "knowledge:write"))
    note = app_settings.knowledge_dir / "gateway-write.md"
    try:
        created = call(
            client,
            token,
            "create",
            {"path": "gateway-write.md", "content": "seed\n"},
        )
        assert created["result"]["isError"] is False
        assert note.read_text("utf-8") == "seed\n"

        caplog.set_level(logging.INFO, logger="mcp.audit")
        first = call(
            client,
            token,
            "append",
            {"path": "gateway-write.md", "content": "retry-safe\n"},
        )
        second = call(
            client,
            token,
            "append",
            {"path": "gateway-write.md", "content": "retry-safe\n"},
        )
        assert first["result"]["content"] == second["result"]["content"]
        assert note.read_text("utf-8") == "seed\nretry-safe\n"

        messages = [record.getMessage() for record in caplog.records]
        assert any(
            "tool=append" in message and "status=ok" in message
            for message in messages
        )
        assert any(
            "tool=append" in message and "status=replayed" in message
            for message in messages
        )
        assert any(
            "path=gateway-write.md" in message for message in messages
        )
    finally:
        note.unlink(missing_ok=True)
        disable(client)


def test_write_and_danger_scopes_are_enforced(client):
    note = app_settings.knowledge_dir / "gateway-guarded.md"
    note.write_text("guarded\n", "utf-8")
    try:
        read_token = access_token(client, ("knowledge:read",))
        denied_create = call(
            client, read_token, "create", {"path": "x.md", "content": "x"}
        )
        assert denied_create["error"]["code"] == -32602
        assert not (app_settings.knowledge_dir / "x.md").exists()

        # A second consent replaces the client's credentials, so the read
        # token above is already retired at this point.
        write_token = access_token(
            client, ("knowledge:read", "knowledge:write")
        )
        denied_remove = call(
            client,
            write_token,
            "remove",
            {"path": "gateway-guarded.md"},
        )
        assert denied_remove["error"]["code"] == -32602
        assert note.exists()
    finally:
        note.unlink(missing_ok=True)
        disable(client)


def test_danger_scope_removes_note(client):
    token = access_token(
        client, ("knowledge:read", "knowledge:write", "knowledge:danger")
    )
    note = app_settings.knowledge_dir / "gateway-remove.md"
    note.write_text("bye\n", "utf-8")
    try:
        removed = call(
            client, token, "remove", {"path": "gateway-remove.md"}
        )
        assert removed["result"]["isError"] is False
        assert not note.exists()
    finally:
        note.unlink(missing_ok=True)
        disable(client)


def test_large_text_result_is_truncated(client):
    token = access_token(client)
    note = app_settings.knowledge_dir / "gateway-big.md"
    note.write_text("x" * (600 * 1024), "utf-8")
    try:
        body = call(client, token, "read", {"path": "gateway-big.md"})
        text = body["result"]["content"][0]["text"]
        assert "已截断" in text
        assert len(text.encode("utf-8")) <= (
            mcp_gateway.MAX_TEXT_RESULT_BYTES + 128
        )
    finally:
        note.unlink(missing_ok=True)
        disable(client)


def test_gateway_keeps_knowledge_guardrails(client):
    token = access_token(
        client, ("knowledge:read", "knowledge:write", "knowledge:danger")
    )
    note = app_settings.knowledge_dir / "guardrail.md"
    note.write_text("original\n", "utf-8")
    outside = app_settings.knowledge_dir.parent / "escape.md"
    directory = app_settings.knowledge_dir / "guardrail-dir"
    directory.mkdir(exist_ok=True)
    try:
        overwrite = call(
            client,
            token,
            "create",
            {"path": "guardrail.md", "content": "clobber"},
        )
        assert overwrite["result"]["isError"] is True
        assert note.read_text("utf-8") == "original\n"

        escape = call(
            client, token, "create", {"path": "../escape.md", "content": "x"}
        )
        assert escape["result"]["isError"] is True
        assert not outside.exists()

        outside_read = call(
            client, token, "read", {"path": "../escape.md"}
        )
        assert outside_read["result"]["isError"] is True

        denied_remove = call(
            client, token, "remove", {"path": "guardrail-dir"}
        )
        assert denied_remove["result"]["isError"] is True
        assert directory.exists()
    finally:
        note.unlink(missing_ok=True)
        outside.unlink(missing_ok=True)
        directory.rmdir()
        disable(client)


def test_audit_logs_new_path_and_move_many(client, caplog):
    token = access_token(client, ("knowledge:read", "knowledge:write"))
    note = app_settings.knowledge_dir / "audit-src.md"
    copy_target = app_settings.knowledge_dir / "audit-copy.md"
    target_dir = app_settings.knowledge_dir / "audit-target"
    target_dir.mkdir(exist_ok=True)
    try:
        call(
            client,
            token,
            "create",
            {"path": "audit-src.md", "content": "x\n"},
        )
        caplog.set_level(logging.INFO, logger="mcp.audit")
        call(
            client,
            token,
            "copy",
            {"path": "audit-src.md", "new_path": "audit-copy.md"},
        )
        call(
            client,
            token,
            "move_many",
            {"paths": ["audit-copy.md"], "target_dir": "audit-target"},
        )
        messages = [record.getMessage() for record in caplog.records]
        assert any(
            "tool=copy" in message and "new_path=audit-copy.md" in message
            for message in messages
        )
        assert any(
            "tool=move_many" in message
            and "paths=audit-copy.md" in message
            and "target_dir=audit-target" in message
            for message in messages
        )
    finally:
        note.unlink(missing_ok=True)
        copy_target.unlink(missing_ok=True)
        target_dir.rmdir()
        disable(client)
