from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any


def cli_path() -> str | None:
    """Resolve the CLI binary the SDK spawns.

    The SDK prefers the wheel-bundled binary; platform-side plugin management
    must use the same one so marketplace/plugin files stay compatible.
    """
    import claude_agent_sdk

    package = Path(claude_agent_sdk.__file__).resolve().parent
    name = "claude.exe" if os.name == "nt" else "claude"
    bundled = package / "_bundled" / name
    if bundled.is_file():
        return str(bundled)
    return shutil.which("claude")


def sdk_version() -> str:
    import claude_agent_sdk

    return str(getattr(claude_agent_sdk, "__version__", "unknown"))


def claude_client_class() -> Any:
    from claude_agent_sdk import ClaudeSDKClient

    return ClaudeSDKClient


def options_class() -> Any:
    from claude_agent_sdk import ClaudeAgentOptions

    return ClaudeAgentOptions


def hook_matcher_class() -> Any:
    from claude_agent_sdk import HookMatcher

    return HookMatcher


def list_sessions(directory: str | None = None) -> list[Any]:
    # ``directory=None`` scans every project dir, which is what the session
    # catalog needs: ``CLAUDE_CODE_PROJECT_DIR_NAME`` decouples the on-disk
    # project dir name from cwd, so filtering by cwd would miss our sessions.
    from claude_agent_sdk import list_sessions as _list_sessions

    return list(_list_sessions(directory=directory))


def get_session_messages(session_id: str) -> list[Any]:
    from claude_agent_sdk import get_session_messages as _get_messages

    return list(_get_messages(session_id))


def list_subagents(session_id: str) -> list[str]:
    # directory=None scans every project dir; CLAUDE_CODE_PROJECT_DIR_NAME
    # decouples the on-disk project dir name from cwd.
    from claude_agent_sdk import list_subagents as _list

    return list(_list(session_id))


def get_subagent_messages(session_id: str, agent_id: str) -> list[Any]:
    from claude_agent_sdk import get_subagent_messages as _get_messages

    return list(_get_messages(session_id, agent_id))


def rename_session(session_id: str, title: str) -> None:
    from claude_agent_sdk import rename_session as _rename

    _rename(session_id, title)


def get_session_info(session_id: str) -> Any | None:
    # Single-session metadata read (no directory scan); the result carries
    # the session's tag, which the sidebar uses for the archived group.
    from claude_agent_sdk import get_session_info as _info

    return _info(session_id)


def tag_session(session_id: str, tag: str | None) -> None:
    # The SDK appends a tag row and reads the last one on listing; ``None``
    # appends a cleared marker. Used for archive state (ADR-0008).
    from claude_agent_sdk import tag_session as _tag

    _tag(session_id, tag)


def delete_session(session_id: str, directory: str | None = None) -> None:
    # The SDK validates the UUID and removes both the transcript and its
    # sibling subagent transcript directory.
    from claude_agent_sdk import delete_session as _delete

    _delete(session_id, directory=directory)
