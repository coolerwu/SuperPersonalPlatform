"""Session directory backed by SDK transcripts.

Session metadata and history come straight from the Claude Agent SDK
transcripts (``list_sessions`` / ``get_session_messages``); deletion goes
through the SDK so the transcript and its subagent transcript directory are
removed together. Deleting a session also removes artifacts the platform owns
outside the SDK: screenshot directories, channel delivery rows, and channel
conversation bindings in the settings store.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services import sdk_bridge, transcript_history
from app.services.claude_env import workspace_for
from app.services.claude_runner import transcript_path
from app.services.identifiers import is_canonical_uuid, valid_agent_id
from app.services.session_service import cleanup_session_artifacts
from app.services.tool_artifacts import collect_artifacts

_TITLE_LIMIT = 80
# Session tag that marks a session archived in the sidebar. The SDK keeps the
# last tag row per session, so archiving writes this tag and unarchiving
# clears it (ADR-0008).
ARCHIVE_TAG = "__hidden"
# Claude Code writes these two synthetic messages into the transcript when the
# user stops a turn. They are protocol noise, not conversation: the marker is
# shown as a system line and the acknowledgement is dropped.
INTERRUPT_MARKER = "[Request interrupted by user]"
NO_REPLY_TEXT = "No response requested."
INTERRUPT_SYSTEM_TEXT = "本轮对话已被中断"
# A forwarded slash command leaves a <command-name> row and a
# <local-command-stdout> row in the transcript; replay unwraps them instead of
# showing protocol XML as chat bubbles. Long local output is cut to one line.
COMPACT_SYSTEM_TEXT = "上下文已压缩"
# The SDK keeps the compaction summary as a user row (it is the model's only
# post-compaction context) but never exposes its flag; its opening sentence is
# stable CLI output. The prefix lives beside the pre-compaction reader because
# both need to recognize the boundary.
COMPACT_SUMMARY_PREFIX = transcript_history.COMPACT_SUMMARY_PREFIX
_LOCAL_COMMAND_LIMIT = 200
_COMMAND_NAME = re.compile(r"<command-name>(.*?)</command-name>", re.S)
_COMMAND_MESSAGE = re.compile(r"<command-message>.*?</command-message>", re.S)
_COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_LOCAL_STDOUT = re.compile(
    r"^<local-command-stdout>(.*)</local-command-stdout>$", re.S
)


def _command_protocol_row(content: str) -> tuple[str, str] | None:
    """Map a CLI slash-command transcript row to a displayable (role, text).

    Forwarded slash commands are recorded as user messages wrapped in
    ``<command-name>`` / ``<command-args>`` tags, and their local output as
    ``<local-command-stdout>`` rows. Rendering those raw shows protocol XML as
    chat bubbles: the invocation becomes the command the user sent, and the
    output becomes a short system note.

    ``None`` means the content is ordinary conversation (including user text
    that merely mentions the tags but continues outside them).
    """
    text = content.strip()
    name = _COMMAND_NAME.search(text)
    if name is not None:
        rest = _COMMAND_MESSAGE.sub("", _COMMAND_NAME.sub("", text))
        args_match = _COMMAND_ARGS.search(rest)
        rest = _COMMAND_ARGS.sub("", rest)
        if rest.strip():
            return None
        command = name.group(1).strip()
        args = (args_match.group(1) if args_match else "").strip()
        return ("user", f"{command} {args}".rstrip() if args else command)
    stdout = _LOCAL_STDOUT.match(text)
    if stdout is not None:
        output = stdout.group(1).strip()
        if output == "Compacted":
            return ("system", COMPACT_SYSTEM_TEXT)
        if len(output) > _LOCAL_COMMAND_LIMIT:
            output = output[:_LOCAL_COMMAND_LIMIT] + "…"
        return ("system", output)
    return None


def _append_system(
    rows: list[dict[str, Any]],
    message_id: str,
    text: str,
    *,
    variant: str = "",
) -> None:
    """Append a system note, collapsing an adjacent duplicate."""
    if (
        rows
        and rows[-1]["role"] == "system"
        and rows[-1]["content"] == text
        and rows[-1].get("variant", "") == variant
    ):
        return
    row: dict[str, Any] = {
        "id": message_id,
        "role": "system",
        "content": text,
        "blocks": [],
        "artifacts": [],
    }
    if variant:
        row["variant"] = variant
    rows.append(row)


def _text_from_message(message: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    content = message.get("content")
    if isinstance(content, str):
        return content, []
    blocks: list[dict[str, Any]] = []
    texts: list[str] = []
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "text":
                texts.append(str(block.get("text") or ""))
            elif kind in ("thinking", "tool_use"):
                blocks.append(block)
    return "\n".join(part for part in texts if part), blocks


def _session_title(summary: Any) -> str:
    title = str(summary or "") or "新会话"
    if len(title) > _TITLE_LIMIT:
        return title[:_TITLE_LIMIT] + "…"
    return title


def _merge_artifacts(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {item["path"]: item for item in existing}
    for item in incoming:
        merged[item["path"]] = item
    return list(merged.values())


def _shape_messages(
    raw_messages: list[Any], workspace: Path | None
) -> list[dict[str, Any]]:
    """Turn transcript entries (SDK or raw JSONL) into chat rows."""
    rows: list[dict[str, Any]] = []
    # One compaction leaves a summary row and a "Compacted" output row around
    # the command invocation; the invocation between them does not close the
    # event, so the shared note is emitted once.
    compact_pending = False
    for message in raw_messages:
        if getattr(message, "parent_tool_use_id", None):
            continue
        if str(getattr(message, "type", "")) == "user":
            content, _ = _text_from_message(getattr(message, "message", {}) or {})
            if not content.strip():
                continue
            message_id = str(getattr(message, "uuid", ""))
            if content.strip() == INTERRUPT_MARKER:
                _append_system(rows, message_id, INTERRUPT_SYSTEM_TEXT)
                continue
            if content.strip().startswith(COMPACT_SUMMARY_PREFIX):
                _append_system(
                    rows, message_id, COMPACT_SYSTEM_TEXT, variant="compaction"
                )
                compact_pending = True
                continue
            protocol = _command_protocol_row(content)
            if protocol is not None:
                role, text = protocol
                if not text:
                    continue
                if role == "system":
                    if compact_pending and text == COMPACT_SYSTEM_TEXT:
                        continue
                    _append_system(rows, message_id, text)
                else:
                    rows.append(
                        {
                            "id": message_id,
                            "role": role,
                            "content": text,
                            "blocks": [],
                            "artifacts": [],
                        }
                    )
                continue
            compact_pending = False
            rows.append(
                {
                    "id": message_id,
                    "role": "user",
                    "content": content,
                    "blocks": [],
                    "artifacts": [],
                }
            )
        elif str(getattr(message, "type", "")) == "assistant":
            content, blocks = _text_from_message(
                getattr(message, "message", {}) or {}
            )
            if content.strip() == NO_REPLY_TEXT and not blocks:
                continue
            if not content.strip() and not blocks:
                continue
            compact_pending = False
            artifacts = (
                collect_artifacts(blocks, workspace)
                if workspace is not None
                else []
            )
            # One turn can emit several assistant messages (thinking first,
            # then the answer, and one per tool round). The chat renders a
            # bubble per entry, so merge consecutive assistant messages
            # into the turn's single bubble. Each message is one display
            # round; ``rounds`` keeps those boundaries while ``blocks``
            # stays the flat list other consumers (artifacts) already use.
            if rows and rows[-1]["role"] == "assistant":
                previous = rows[-1]
                merged = "\n\n".join(
                    part for part in (previous["content"], content) if part
                )
                previous["content"] = merged
                previous["blocks"].extend(blocks)
                # Copy: the flat list grows as later messages merge in.
                previous["rounds"].append(list(blocks))
                previous["artifacts"] = _merge_artifacts(
                    previous["artifacts"], artifacts
                )
                continue
            rows.append(
                {
                    "id": str(getattr(message, "uuid", "")),
                    "role": "assistant",
                    "content": content,
                    "blocks": blocks,
                    "rounds": [list(blocks)],
                    "artifacts": artifacts,
                }
            )
    return rows


def _entry_timestamp_ms(raw: bytes) -> int | None:
    try:
        entry = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(entry, dict):
        return None
    if entry.get("type") not in ("user", "assistant"):
        return None
    if entry.get("isSidechain") or entry.get("isMeta"):
        return None
    stamp = entry.get("timestamp")
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp() * 1000)


def _last_turn_timestamp_ms(path: Path) -> int | None:
    """Read a transcript backwards in blocks for the latest turn timestamp."""
    try:
        handle = path.open("rb")
        size = path.stat().st_size
    except OSError:
        return None
    with handle:
        position = size
        remainder = b""
        chunk = 65536
        while position > 0:
            step = min(chunk, position)
            position -= step
            handle.seek(position)
            data = handle.read(step) + remainder
            lines = data.split(b"\n")
            remainder = lines[0]
            for raw in reversed(lines[1:]):
                if not raw.strip():
                    continue
                found = _entry_timestamp_ms(raw)
                if found is not None:
                    return found
        if remainder.strip():
            return _entry_timestamp_ms(remainder)
        return None


class SessionCatalog:
    def __init__(self, store: Any, *, home: Path | None = None) -> None:
        self._store = store
        self._home = home

    def _owns(self, agent_id: str, session_id: str) -> bool:
        # Validate both ids before splicing them into a filesystem path.
        if not valid_agent_id(agent_id):
            return False
        if not is_canonical_uuid(session_id):
            return False
        return transcript_path(session_id, agent_id, home=self._home).is_file()

    def owns(self, agent_id: str, session_id: str) -> bool:
        """Whether the Agent's project holds this session's transcript."""
        return self._owns(agent_id, session_id)

    def last_turn_activity_ms(self, session_id: str, agent_id: str) -> int | None:
        """Timestamp of the latest user/assistant transcript row, in UTC ms.

        Used for auto-archive idleness: rename/tag rows also bump the file's
        mtime, so only a real conversation row counts as activity.
        """
        if not self._owns(agent_id, session_id):
            return None
        path = transcript_path(session_id, agent_id, home=self._home)
        return _last_turn_timestamp_ms(path)

    async def exists_anywhere(self, session_id: str) -> bool:
        """Whether any configured Agent holds this session's transcript."""
        if not is_canonical_uuid(session_id):
            return False
        settings = await self._store.get()
        return any(
            transcript_path(session_id, agent.id, home=self._home).is_file()
            for agent in settings.agents
            if valid_agent_id(agent.id)
        )

    async def subagents(
        self, session_id: str, agent_id: str
    ) -> list[dict[str, Any]] | None:
        """Rebuild a session's subagent transcripts for the chat history.

        ``None`` means the session does not belong to this Agent; an empty
        list means the session never spawned a subagent.
        """
        if not self._owns(agent_id, session_id):
            return None
        subagent_ids = await asyncio.to_thread(
            sdk_bridge.list_subagents, session_id
        )
        rows: list[dict[str, Any]] = []
        for subagent_id in subagent_ids:
            messages = await asyncio.to_thread(
                sdk_bridge.get_subagent_messages, session_id, subagent_id
            )
            parent: str | None = None
            items: list[dict[str, Any]] = []
            for message in messages:
                parent_tool_use_id = getattr(message, "parent_tool_use_id", None)
                if parent_tool_use_id and parent is None:
                    parent = str(parent_tool_use_id)
                raw = getattr(message, "message", None)
                text, blocks = _text_from_message(raw if isinstance(raw, dict) else {})
                tools = [
                    {
                        "id": block.get("id"),
                        "name": str(block.get("name") or "工具调用"),
                        "input": block.get("input")
                        if isinstance(block.get("input"), dict)
                        else {},
                    }
                    for block in blocks
                    if block.get("type") == "tool_use"
                ]
                items.append(
                    {
                        "type": str(getattr(message, "type", "")),
                        "text": text,
                        "tools": tools,
                    }
                )
            rows.append(
                {
                    "id": subagent_id,
                    "parent_tool_use_id": parent,
                    "messages": items,
                }
            )
        return rows

    async def list_sessions(self, agent_id: str) -> list[dict[str, Any]]:
        settings = await self._store.get()
        labels = {
            entry.session_id: entry
            for entry in settings.channel_conversations.values()
        }
        sessions = await asyncio.to_thread(sdk_bridge.list_sessions)
        workspace = workspace_for(agent_id, self._home).resolve()
        rows: list[dict[str, Any]] = []
        for session in sessions:
            session_cwd = str(getattr(session, "cwd", "") or "")
            if not session_cwd or Path(session_cwd).resolve() != workspace:
                continue
            session_id = str(getattr(session, "session_id", ""))
            if not session_id:
                continue
            conversation = labels.get(session_id)
            rows.append(
                {
                    "id": session_id,
                    "title": _session_title(getattr(session, "summary", "")),
                    "last_modified": int(getattr(session, "last_modified", 0) or 0),
                    "channel_name": conversation.display_name if conversation else None,
                    "channel_type": "wechat" if conversation else None,
                    "archived": getattr(session, "tag", None) == ARCHIVE_TAG,
                }
            )
        rows.sort(key=lambda item: item["last_modified"], reverse=True)
        return rows

    async def messages(
        self, session_id: str, *, agent_id: str | None = None
    ) -> list[dict[str, Any]]:
        if agent_id is not None and not self._owns(agent_id, session_id):
            return []
        workspace = (
            workspace_for(agent_id, self._home) if agent_id is not None else None
        )
        raw_messages = await asyncio.to_thread(
            sdk_bridge.get_session_messages, session_id
        )
        return _shape_messages(raw_messages, workspace)

    async def earlier_messages(
        self, session_id: str, *, agent_id: str, before: str
    ) -> list[dict[str, Any]]:
        """History before a compaction summary, read from the raw transcript.

        The SDK chain starts at the summary, so this is the only path to the
        conversation that compaction hid.
        """
        if not self._owns(agent_id, session_id):
            return []
        path = transcript_path(session_id, agent_id, home=self._home)
        entries = await asyncio.to_thread(
            transcript_history.earlier_messages, path, before
        )
        return _shape_messages(entries, workspace_for(agent_id, self._home))

    async def rename(
        self, session_id: str, title: str, *, agent_id: str | None = None
    ) -> None:
        if not is_canonical_uuid(session_id):
            raise ValueError(f"invalid session id {session_id!r}")
        if agent_id is not None and not self._owns(agent_id, session_id):
            raise FileNotFoundError(
                f"session {session_id} not found for agent {agent_id}"
            )
        await asyncio.to_thread(sdk_bridge.rename_session, session_id, title)

    async def set_archived(
        self, session_id: str, archived: bool, *, agent_id: str | None = None
    ) -> None:
        if not is_canonical_uuid(session_id):
            raise ValueError(f"invalid session id {session_id!r}")
        if agent_id is not None and not self._owns(agent_id, session_id):
            raise FileNotFoundError(
                f"session {session_id} not found for agent {agent_id}"
            )
        await asyncio.to_thread(
            sdk_bridge.tag_session,
            session_id,
            ARCHIVE_TAG if archived else None,
        )

    async def delete(self, agent_id: str, session_id: str) -> bool:
        if not self._owns(agent_id, session_id):
            return False
        # The SDK removes the transcript and its subagent directory. An empty
        # transcript or a concurrent delete surfaces as FileNotFoundError.
        try:
            await asyncio.to_thread(sdk_bridge.delete_session, session_id)
        except FileNotFoundError:
            return False
        await self._cleanup(agent_id, session_id)
        return True

    async def _cleanup(self, agent_id: str, session_id: str) -> None:
        """Remove per-session artifacts nothing else will reference again."""
        await cleanup_session_artifacts(
            agent_id, session_id, home=self._home, store=self._store
        )


async def clear_archive(session_id: str) -> bool:
    """Drop the archive tag if the session carries it.

    Reads one session's metadata instead of scanning the catalog, so a new
    turn can cheaply pull its session back into the sidebar.
    """
    if not is_canonical_uuid(session_id):
        return False
    info = await asyncio.to_thread(sdk_bridge.get_session_info, session_id)
    if info is None or getattr(info, "tag", None) != ARCHIVE_TAG:
        return False
    await asyncio.to_thread(sdk_bridge.tag_session, session_id, None)
    return True
