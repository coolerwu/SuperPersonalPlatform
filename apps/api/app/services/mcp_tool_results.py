"""Shared result envelopes for in-process SDK MCP tools."""

from __future__ import annotations

from typing import Any


def text_result(value: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": value}]}


def error_result(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": f"error: {message}"}],
        "is_error": True,
    }
