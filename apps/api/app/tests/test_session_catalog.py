import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import sdk_bridge, session_catalog
from app.services.claude_runner import transcript_path
from app.services.settings_store import PlatformSettings

SESSION_ID = "a1b2c3d4-e5f6-4789-abcd-ef0123456789"


class FakeStore:
    def __init__(self, conversations=None):
        if conversations is None:
            conversations = {
                "wx-1": {"session_id": "s1", "channel_id": "ch1", "display_name": "张三"}
            }
        self.raw = {"channel_conversations": conversations}
        self.mutations = 0

    async def get(self):
        return PlatformSettings(
            agents=[],
            channels=[],
            channel_conversations=dict(self.raw.get("channel_conversations") or {}),
        )

    async def mutate_raw(self, fn):
        fn(self.raw)
        self.mutations += 1
        return self.raw


def _session(session_id="s1", summary="hi", last_modified=10, cwd=None, tag=None):
    return SimpleNamespace(
        session_id=session_id,
        summary=summary,
        last_modified=last_modified,
        first_prompt=summary,
        cwd=str(cwd) if cwd is not None else None,
        tag=tag,
    )


@pytest.mark.asyncio
async def test_list_sessions_maps_channel_labels(tmp_path, monkeypatch):
    monkeypatch.setattr(
        sdk_bridge,
        "list_sessions",
        lambda directory=None: [
            _session(cwd=tmp_path / "workspaces" / "default"),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.list_sessions("default")
    assert rows[0]["id"] == "s1"
    assert rows[0]["channel_name"] == "张三"
    assert rows[0]["channel_type"] == "wechat"


@pytest.mark.asyncio
async def test_list_sessions_filters_sorts_and_falls_back(tmp_path, monkeypatch):
    workspace = tmp_path / "workspaces" / "default"
    monkeypatch.setattr(
        sdk_bridge,
        "list_sessions",
        lambda directory=None: [
            _session("s1", "first", 10, workspace),
            _session("s2", "", 30, workspace),
            _session("other", "elsewhere", 99, tmp_path / "workspaces" / "other"),
            _session("", "no id", 50, workspace),
            _session("s3", "no cwd", 60, None),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.list_sessions("default")
    assert [row["id"] for row in rows] == ["s2", "s1"]
    assert rows[0]["title"] == "新会话"


@pytest.mark.asyncio
async def test_list_sessions_truncates_long_titles(tmp_path, monkeypatch):
    workspace = tmp_path / "workspaces" / "default"
    monkeypatch.setattr(
        sdk_bridge,
        "list_sessions",
        lambda directory=None: [_session("s1", "标" * 100, 10, workspace)],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.list_sessions("default")
    assert rows[0]["title"] == "标" * 80 + "…"


@pytest.mark.asyncio
async def test_messages_extract_text_and_blocks(monkeypatch):
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            SimpleNamespace(
                type="user",
                uuid="u1",
                message={"role": "user", "content": "hi"},
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a1",
                message={
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "thinking": "hm"},
                        {"type": "text", "text": "hello"},
                    ],
                },
                parent_tool_use_id=None,
            ),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert rows[0] == {
        "id": "u1",
        "role": "user",
        "content": "hi",
        "blocks": [],
        "artifacts": [],
    }
    assert rows[1]["content"] == "hello"
    assert rows[1]["blocks"][0]["type"] == "thinking"


@pytest.mark.asyncio
async def test_messages_merge_consecutive_assistant_messages(monkeypatch):
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            SimpleNamespace(
                type="user",
                uuid="u1",
                message={"role": "user", "content": "hi"},
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a1",
                message={
                    "role": "assistant",
                    "content": [{"type": "thinking", "thinking": "hm"}],
                },
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a2",
                message={
                    "role": "assistant",
                    "content": [{"type": "text", "text": "hello"}],
                },
                parent_tool_use_id=None,
            ),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert len(rows) == 2
    assert rows[1]["id"] == "a1"
    assert rows[1]["content"] == "hello"
    assert [block["type"] for block in rows[1]["blocks"]] == ["thinking"]
    assert [
        [block["type"] for block in round_blocks]
        for round_blocks in rows[1]["rounds"]
    ] == [["thinking"], []]


@pytest.mark.asyncio
async def test_messages_keep_round_boundaries(monkeypatch):
    tool = {"type": "tool_use", "id": "t1", "name": "Read", "input": {}}
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            SimpleNamespace(
                type="user",
                uuid="u1",
                message={"role": "user", "content": "hi"},
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a1",
                message={
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "thinking": "hm"},
                        tool,
                    ],
                },
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a2",
                message={"role": "assistant", "content": [tool]},
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a3",
                message={
                    "role": "assistant",
                    "content": [{"type": "text", "text": "done"}],
                },
                parent_tool_use_id=None,
            ),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert len(rows) == 2
    assert [
        [block["type"] for block in round_blocks]
        for round_blocks in rows[1]["rounds"]
    ] == [["thinking", "tool_use"], ["tool_use"], []]
    assert [block["type"] for block in rows[1]["blocks"]] == [
        "thinking",
        "tool_use",
        "tool_use",
    ]


@pytest.mark.asyncio
async def test_messages_skips_tool_results_and_subagents(monkeypatch):
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            SimpleNamespace(
                type="user",
                uuid="u-tool",
                message={
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": "t", "content": "x"}
                    ],
                },
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="user",
                uuid="u-text",
                message={
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "a"},
                        {"type": "text", "text": "b"},
                    ],
                },
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a-sub",
                message={
                    "role": "assistant",
                    "content": [{"type": "text", "text": "sub"}],
                },
                parent_tool_use_id="t1",
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a-ok",
                message={
                    "role": "assistant",
                    "content": [{"type": "text", "text": "ok"}],
                },
                parent_tool_use_id=None,
            ),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert [row["id"] for row in rows] == ["u-text", "a-ok"]
    assert rows[0]["content"] == "a\nb"


@pytest.mark.asyncio
async def test_messages_render_interrupt_marker_as_system_row(monkeypatch):
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            SimpleNamespace(
                type="user",
                uuid="u1",
                message={"role": "user", "content": "do it"},
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="user",
                uuid="u2",
                message={"role": "user", "content": "[Request interrupted by user]"},
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a1",
                message={
                    "role": "assistant",
                    "content": [{"type": "text", "text": "No response requested."}],
                },
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="user",
                uuid="u3",
                message={"role": "user", "content": "again"},
                parent_tool_use_id=None,
            ),
            SimpleNamespace(
                type="assistant",
                uuid="a2",
                message={
                    "role": "assistant",
                    "content": [{"type": "text", "text": "done"}],
                },
                parent_tool_use_id=None,
            ),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert [(row["role"], row["content"]) for row in rows] == [
        ("user", "do it"),
        ("system", "本轮对话已被中断"),
        ("user", "again"),
        ("assistant", "done"),
    ]


@pytest.mark.asyncio
async def test_messages_scope_to_agent_rejects_missing_transcript(
    tmp_path, monkeypatch
):
    called = []
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: called.append(session_id) or [],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    assert await catalog.messages("s1", agent_id="default") == []
    assert called == []


@pytest.mark.asyncio
async def test_rename_scope_to_agent(tmp_path, monkeypatch):
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    with pytest.raises(FileNotFoundError):
        await catalog.rename(SESSION_ID, "title", agent_id="default")

    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{}", "utf-8")
    calls = []
    monkeypatch.setattr(
        sdk_bridge,
        "rename_session",
        lambda session_id, title: calls.append((session_id, title)),
    )
    await catalog.rename(SESSION_ID, "title", agent_id="default")
    assert calls == [(SESSION_ID, "title")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("agent_id", "session_id"),
    [
        ("../x", SESSION_ID),
        ("/etc", SESSION_ID),
        ("default", "../../x"),
        ("default", SESSION_ID.upper()),
    ],
)
async def test_delete_rejects_unsafe_ids(
    tmp_path, monkeypatch, agent_id, session_id
):
    calls = []
    monkeypatch.setattr(
        sdk_bridge,
        "delete_session",
        lambda *args, **kwargs: calls.append(args),
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    assert await catalog.delete(agent_id, session_id) is False
    assert calls == []


@pytest.mark.asyncio
async def test_delete_missing_transcript_returns_false(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        sdk_bridge,
        "delete_session",
        lambda session_id: calls.append(session_id),
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    assert await catalog.delete("default", SESSION_ID) is False
    assert calls == []


@pytest.mark.asyncio
async def test_delete_tolerates_empty_transcript(tmp_path, monkeypatch):
    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("", "utf-8")

    def fake_delete(session_id):
        raise FileNotFoundError(session_id)

    monkeypatch.setattr(sdk_bridge, "delete_session", fake_delete)
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    assert await catalog.delete("default", SESSION_ID) is False


@pytest.mark.asyncio
async def test_delete_removes_transcript(tmp_path, monkeypatch):
    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{}", "utf-8")
    calls = []

    def fake_delete(session_id):
        calls.append(session_id)
        path.unlink()

    monkeypatch.setattr(sdk_bridge, "delete_session", fake_delete)
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    assert await catalog.delete("default", SESSION_ID) is True
    assert calls == [SESSION_ID]
    assert not path.exists()


@pytest.mark.asyncio
async def test_rename_rejects_invalid_uuid_before_sdk(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        sdk_bridge,
        "rename_session",
        lambda session_id, title: calls.append((session_id, title)),
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    with pytest.raises(ValueError):
        await catalog.rename("not-a-uuid", "title")
    assert calls == []


@pytest.mark.asyncio
async def test_rename_maps_sdk_value_error(tmp_path, monkeypatch):
    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{}", "utf-8")

    def boom(session_id, title):
        raise ValueError("unknown session")

    monkeypatch.setattr(sdk_bridge, "rename_session", boom)
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    with pytest.raises(ValueError):
        await catalog.rename(SESSION_ID, "title", agent_id="default")


@pytest.mark.asyncio
async def test_messages_without_agent_id_does_not_swallow_sdk_errors(monkeypatch):
    # Callers that pass agent_id are validated before the SDK call; anything
    # else must surface the SDK error instead of silently pretending the
    # session has no messages.
    def boom(session_id):
        raise ValueError("invalid session id")

    monkeypatch.setattr(sdk_bridge, "get_session_messages", boom)
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    with pytest.raises(ValueError):
        await catalog.messages("not-a-uuid")


@pytest.mark.asyncio
async def test_delete_cascades_screenshots_and_channel_bindings(tmp_path, monkeypatch):
    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{}", "utf-8")
    screenshots = (
        tmp_path / "workspaces" / "default" / "screenshots" / SESSION_ID
    )
    screenshots.mkdir(parents=True)
    (screenshots / "shot.png").write_text("x", "utf-8")
    store = FakeStore(
        {
            "wx-1": {"session_id": SESSION_ID, "channel_id": "ch1", "display_name": "甲"},
            "wx-2": {"session_id": "other", "channel_id": "ch2", "display_name": "乙"},
        }
    )

    def fake_delete(session_id):
        path.unlink()

    monkeypatch.setattr(sdk_bridge, "delete_session", fake_delete)
    catalog = session_catalog.SessionCatalog(store, home=tmp_path)
    assert await catalog.delete("default", SESSION_ID) is True
    assert not screenshots.exists()
    assert list(store.raw["channel_conversations"]) == ["wx-2"]
    assert store.mutations == 1


@pytest.mark.asyncio
async def test_messages_include_workspace_artifacts(tmp_path, monkeypatch):
    workspace = tmp_path / "workspaces" / "default"
    workspace.mkdir(parents=True)
    (workspace / "chart.png").write_bytes(b"png")
    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", "utf-8")
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            SimpleNamespace(
                type="assistant",
                uuid="a1",
                parent_tool_use_id=None,
                message={
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "done"},
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "Write",
                            "input": {"file_path": str(workspace / "chart.png")},
                        },
                    ],
                },
            )
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.messages(SESSION_ID, agent_id="default")
    assert rows[0]["artifacts"] == [
        {
            "path": "chart.png",
            "name": "chart.png",
            "size": 3,
            "kind": "image",
        }
    ]


@pytest.mark.asyncio
async def test_messages_without_agent_id_have_no_artifacts(monkeypatch):
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            SimpleNamespace(
                type="assistant",
                uuid="a1",
                parent_tool_use_id=None,
                message={
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "Write",
                            "input": {"file_path": "/tmp/x.png"},
                        }
                    ],
                },
            )
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert rows[0]["artifacts"] == []


@pytest.mark.asyncio
async def test_subagents_rebuild_transcripts(tmp_path, monkeypatch):
    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n")

    monkeypatch.setattr(
        sdk_bridge, "list_subagents", lambda session_id: ["agent-1"]
    )
    monkeypatch.setattr(
        sdk_bridge,
        "get_subagent_messages",
        lambda session_id, agent_id: [
            SimpleNamespace(
                type="user",
                parent_tool_use_id="tool-9",
                message={"content": "explore the repo"},
            ),
            SimpleNamespace(
                type="assistant",
                parent_tool_use_id=None,
                message={
                    "content": [
                        {"type": "text", "text": "done"},
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "Bash",
                            "input": {"command": "ls"},
                        },
                    ]
                },
            ),
        ],
    )

    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.subagents(SESSION_ID, "default")
    assert rows is not None
    assert rows[0]["id"] == "agent-1"
    assert rows[0]["parent_tool_use_id"] == "tool-9"
    assert rows[0]["messages"][0]["text"] == "explore the repo"
    assert rows[0]["messages"][1]["text"] == "done"
    assert rows[0]["messages"][1]["tools"][0]["name"] == "Bash"
    assert rows[0]["messages"][1]["tools"][0]["input"] == {"command": "ls"}

    assert await catalog.subagents(SESSION_ID, "other-agent") is None


def _message(type_, uuid, content, parent_tool_use_id=None):
    role = "user" if type_ == "user" else "assistant"
    return SimpleNamespace(
        type=type_,
        uuid=uuid,
        message={"role": role, "content": content},
        parent_tool_use_id=parent_tool_use_id,
    )


@pytest.mark.asyncio
async def test_messages_render_forwarded_commands(monkeypatch):
    # Exact shapes the CLI writes for a forwarded /compact (captured from a
    # transcript): a command invocation row plus a local stdout row.
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            _message(
                "user",
                "u1",
                "<command-name>/compact</command-name>\n"
                "            <command-message>compact</command-message>\n"
                "            <command-args></command-args>",
            ),
            _message(
                "user",
                "u2",
                "<local-command-stdout>Compacted </local-command-stdout>",
            ),
            _message(
                "assistant", "a1", [{"type": "text", "text": "ok"}]
            ),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert [(row["role"], row["content"]) for row in rows] == [
        ("user", "/compact"),
        ("system", "上下文已压缩"),
        ("assistant", "ok"),
    ]


@pytest.mark.asyncio
async def test_messages_unwrap_command_arguments(monkeypatch):
    content = (
        "<command-message>superpowers:brainstorming</command-message>\n"
        "<command-name>/superpowers:brainstorming</command-name>\n"
        "<command-args>来源\t状态\n小红书\t打不开</command-args>"
    )
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [_message("user", "u1", content)],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert rows[0]["role"] == "user"
    assert rows[0]["content"] == "/superpowers:brainstorming 来源\t状态\n小红书\t打不开"


@pytest.mark.asyncio
async def test_messages_keep_text_outside_command_tags(monkeypatch):
    content = "<command-name>/x</command-name> 后面还有用户的话"
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [_message("user", "u1", content)],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert rows[0]["content"] == content


@pytest.mark.asyncio
async def test_messages_truncate_long_local_command_output(monkeypatch):
    output = "x" * 500
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            _message(
                "user",
                "u1",
                f"<local-command-stdout>{output}</local-command-stdout>",
            )
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert rows[0]["role"] == "system"
    assert rows[0]["content"].endswith("…")
    assert len(rows[0]["content"]) == 201


@pytest.mark.asyncio
async def test_messages_collapse_compact_summary(monkeypatch):
    summary = (
        "This session is being continued from a previous conversation "
        "that ran out of context. The summary below covers the earlier "
        "portion of the conversation.\n\nSummary:\n聊到了日记回顾。\n\n"
        "If you need specific details from before compaction, read the "
        "full transcript at: /tmp/session.jsonl\nContinue the conversation "
        "from where it left off without asking the user any further "
        "questions."
    )
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            _message(
                "user",
                "u1",
                "<command-name>/compact</command-name>\n"
                "<command-message>compact</command-message>\n"
                "<command-args></command-args>",
            ),
            _message("user", "u2", summary),
            _message(
                "user",
                "u3",
                "<local-command-stdout>Compacted </local-command-stdout>",
            ),
            _message("assistant", "a1", [{"type": "text", "text": "ok"}]),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert [(row["role"], row["content"]) for row in rows] == [
        ("user", "/compact"),
        ("system", "上下文已压缩"),
        ("assistant", "ok"),
    ]


def _write_transcript(home, rows):
    path = transcript_path(SESSION_ID, "default", home=home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows),
        encoding="utf-8",
    )
    return path


def _chat(uuid, type_, content, parent=None):
    role = "user" if type_ == "user" else "assistant"
    body = content if isinstance(content, str) else content
    return {
        "uuid": uuid,
        "type": type_,
        "parentUuid": parent,
        "message": {"role": role, "content": body},
    }


def _summary(uuid, parent, label):
    return _chat(
        uuid,
        "user",
        session_catalog.COMPACT_SUMMARY_PREFIX + f" {label}",
        parent,
    )


@pytest.mark.asyncio
async def test_earlier_messages_rebuilds_pre_compaction_segment(tmp_path):
    _write_transcript(
        tmp_path,
        [
            _chat("u1", "user", "旧问题"),
            _chat(
                "a1",
                "assistant",
                [{"type": "text", "text": "旧回答"}],
                parent="u1",
            ),
            {"uuid": "b1", "type": "system", "parentUuid": None},
            _summary("s2", "b1", "第二段摘要"),
            _chat(
                "u3",
                "user",
                "<command-name>/compact</command-name>",
                parent="s2",
            ),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.earlier_messages(SESSION_ID, agent_id="default", before="s2")
    assert [(row["role"], row["content"]) for row in rows] == [
        ("user", "旧问题"),
        ("assistant", "旧回答"),
    ]


@pytest.mark.asyncio
async def test_earlier_messages_steps_above_every_boundary(tmp_path):
    _write_transcript(
        tmp_path,
        [
            _summary("s0", None, "第一段摘要"),
            _chat("u1", "user", "第一段问题", parent="s0"),
            _chat(
                "a1",
                "assistant",
                [{"type": "text", "text": "第一段回答"}],
                parent="u1",
            ),
            {"uuid": "b1", "type": "system", "parentUuid": None},
            _summary("s1", "b1", "第二段摘要"),
            _chat("u2", "user", "第二段问题", parent="s1"),
            _chat(
                "a2",
                "assistant",
                [{"type": "text", "text": "第二段回答"}],
                parent="u2",
            ),
            {"uuid": "b2", "type": "system", "parentUuid": None},
            _summary("s2", "b2", "第三段摘要"),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.earlier_messages(SESSION_ID, agent_id="default", before="s2")
    assert [(row["role"], row["content"]) for row in rows] == [
        ("system", session_catalog.COMPACT_SYSTEM_TEXT),
        ("user", "第一段问题"),
        ("assistant", "第一段回答"),
        ("system", session_catalog.COMPACT_SYSTEM_TEXT),
        ("user", "第二段问题"),
        ("assistant", "第二段回答"),
    ]
    assert rows[0]["variant"] == "compaction"


@pytest.mark.asyncio
async def test_earlier_messages_unknown_boundary(tmp_path):
    _write_transcript(tmp_path, [_chat("u1", "user", "hi")])
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.earlier_messages(SESSION_ID, agent_id="default", before="nope")
    assert rows == []


@pytest.mark.asyncio
async def test_messages_merge_compact_event_into_one_note(monkeypatch):
    # Real chain order: the summary row comes first, then the command
    # invocation and its "Compacted" output.
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_messages",
        lambda session_id: [
            _message(
                "user",
                "s1",
                session_catalog.COMPACT_SUMMARY_PREFIX + " 摘要",
            ),
            _message(
                "user",
                "u2",
                "<command-name>/compact</command-name>\n"
                "<command-message>compact</command-message>",
            ),
            _message(
                "user",
                "u3",
                "<local-command-stdout>Compacted </local-command-stdout>",
            ),
            _message("assistant", "a1", [{"type": "text", "text": "ok"}]),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=Path("/tmp"))
    rows = await catalog.messages("s1")
    assert [(row["role"], row["content"]) for row in rows] == [
        ("system", "上下文已压缩"),
        ("user", "/compact"),
        ("assistant", "ok"),
    ]
    assert rows[0]["variant"] == "compaction"


@pytest.mark.asyncio
async def test_list_sessions_maps_archive_tag(tmp_path, monkeypatch):
    workspace = tmp_path / "workspaces" / "default"
    monkeypatch.setattr(
        sdk_bridge,
        "list_sessions",
        lambda directory=None: [
            _session("s1", "archived", 10, workspace, tag=session_catalog.ARCHIVE_TAG),
            _session("s2", "active", 20, workspace),
            _session("s3", "other tag", 30, workspace, tag="experiment"),
        ],
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    rows = await catalog.list_sessions("default")
    assert [(row["id"], row["archived"]) for row in rows] == [
        ("s3", False),
        ("s2", False),
        ("s1", True),
    ]


@pytest.mark.asyncio
async def test_set_archived_writes_tag_scoped_to_agent(tmp_path, monkeypatch):
    path = transcript_path(SESSION_ID, "default", home=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{}", "utf-8")
    calls = []
    monkeypatch.setattr(
        sdk_bridge,
        "tag_session",
        lambda session_id, tag: calls.append((session_id, tag)),
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    await catalog.set_archived(SESSION_ID, True, agent_id="default")
    await catalog.set_archived(SESSION_ID, False, agent_id="default")
    assert calls == [
        (SESSION_ID, session_catalog.ARCHIVE_TAG),
        (SESSION_ID, None),
    ]


@pytest.mark.asyncio
async def test_set_archived_rejects_unknown_or_invalid_session(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        sdk_bridge,
        "tag_session",
        lambda session_id, tag: calls.append((session_id, tag)),
    )
    catalog = session_catalog.SessionCatalog(FakeStore(), home=tmp_path)
    with pytest.raises(FileNotFoundError):
        await catalog.set_archived(SESSION_ID, True, agent_id="default")
    with pytest.raises(ValueError):
        await catalog.set_archived("not-a-uuid", True)
    assert calls == []


@pytest.mark.asyncio
async def test_clear_archive_clears_only_archived_sessions(monkeypatch):
    tags = []
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_info",
        lambda session_id: SimpleNamespace(tag=session_catalog.ARCHIVE_TAG),
    )
    monkeypatch.setattr(
        sdk_bridge,
        "tag_session",
        lambda session_id, tag: tags.append((session_id, tag)),
    )
    assert await session_catalog.clear_archive(SESSION_ID) is True
    assert tags == [(SESSION_ID, None)]


@pytest.mark.asyncio
async def test_clear_archive_leaves_other_tags_alone(monkeypatch):
    tags = []
    monkeypatch.setattr(
        sdk_bridge,
        "get_session_info",
        lambda session_id: SimpleNamespace(tag="experiment"),
    )
    monkeypatch.setattr(
        sdk_bridge,
        "tag_session",
        lambda session_id, tag: tags.append((session_id, tag)),
    )
    assert await session_catalog.clear_archive(SESSION_ID) is False
    monkeypatch.setattr(sdk_bridge, "get_session_info", lambda session_id: None)
    assert await session_catalog.clear_archive(SESSION_ID) is False
    assert await session_catalog.clear_archive("not-a-uuid") is False
    assert tags == []
