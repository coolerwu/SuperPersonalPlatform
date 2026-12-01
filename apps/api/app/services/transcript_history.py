"""Rebuild pre-compaction history from the raw transcript file.

SDK session messages start at the compaction summary: earlier messages stay
in the JSONL but are off the returned chain, and the summary's ``parentUuid``
points at a boundary system row rather than a chat message. This module
rebuilds the earlier segments by walking each segment's head back through
``parentUuid`` and stepping above every compaction boundary it meets.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

COMPACT_SUMMARY_PREFIX = (
    "This session is being continued from a previous conversation "
    "that ran out of context."
)


def _read(path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    try:
        handle = path.open(encoding="utf-8")
    except OSError:
        return [], {}
    order: list[dict[str, Any]] = []
    by_uuid: dict[str, dict[str, Any]] = {}
    with handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            order.append(entry)
            uuid = entry.get("uuid")
            if isinstance(uuid, str) and uuid:
                by_uuid[uuid] = entry
    return order, by_uuid


def _visible(entry: dict[str, Any]) -> bool:
    if entry.get("type") not in ("user", "assistant"):
        return False
    return not (
        entry.get("isSidechain") or entry.get("isMeta") or entry.get("teamName")
    )


def _content_text(entry: dict[str, Any]) -> str:
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(parts)
    return ""


def _is_compaction_summary(entry: dict[str, Any]) -> bool:
    return _content_text(entry).strip().startswith(COMPACT_SUMMARY_PREFIX)


def _segment(
    head_uuid: str, by_uuid: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Walk one conversation segment from its head back to its root."""
    segment: list[dict[str, Any]] = []
    cursor: str | None = head_uuid
    seen: set[str] = set()
    while cursor and cursor in by_uuid and cursor not in seen:
        seen.add(cursor)
        entry = by_uuid[cursor]
        if _visible(entry):
            segment.append(entry)
        parent = entry.get("parentUuid")
        cursor = parent if isinstance(parent, str) else None
    segment.reverse()
    return segment


def _first_position(order: list[dict[str, Any]], entry_uuid: Any) -> int | None:
    if not isinstance(entry_uuid, str) or not entry_uuid:
        return None
    for index, entry in enumerate(order):
        if entry.get("uuid") == entry_uuid:
            return index
    return None


def earlier_messages(path: Path, before_uuid: str) -> list[SimpleNamespace]:
    """Every visible message before the compaction summary ``before_uuid``.

    Returns oldest-first entries duck-typed like the SDK ``SessionMessage``
    (``type``, ``uuid``, ``message``, ``parent_tool_use_id``); an empty list
    when the boundary is unknown or nothing earlier exists.
    """
    order, by_uuid = _read(path)
    boundary = _first_position(order, before_uuid)
    if boundary is None:
        return []
    segments: list[list[dict[str, Any]]] = []
    cursor = boundary - 1
    while cursor >= 0:
        while cursor >= 0 and not _visible(order[cursor]):
            cursor -= 1
        if cursor < 0:
            break
        segment = _segment(str(order[cursor].get("uuid") or ""), by_uuid)
        if not segment:
            break
        segments.append(segment)
        if not _is_compaction_summary(segment[0]):
            break
        root = _first_position(order, segment[0].get("uuid"))
        if root is None:
            break
        cursor = root - 1
    rows: list[SimpleNamespace] = []
    for segment in reversed(segments):
        for entry in segment:
            message = entry.get("message")
            rows.append(
                SimpleNamespace(
                    type=entry.get("type"),
                    uuid=str(entry.get("uuid") or ""),
                    message=message if isinstance(message, dict) else {},
                    parent_tool_use_id=None,
                )
            )
    return rows
