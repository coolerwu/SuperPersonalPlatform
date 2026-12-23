"""Platform-side auto/manual routing mode per session.

The mode decides whether the automatic entry may route new questions into a
session. It is a platform routing concept, not a Claude session attribute, so
it lives in its own local file instead of an SDK session tag. Only ``auto``
sessions are recorded: a session missing from the file (including every
session created before this feature) is ``manual``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

from app.config import settings as app_settings
from app.services.identifiers import is_canonical_uuid
from app.services.settings_store import JsonStore

logger = logging.getLogger(__name__)

SessionMode = Literal["auto", "manual"]


class SessionModeStore:
    def __init__(self, path: Path | None = None) -> None:
        self._json = JsonStore(path or (app_settings.app_data_dir / "session_modes.json"))

    @property
    def path(self) -> Path:
        return self._json.path

    @staticmethod
    def _auto_ids(data: dict) -> set[str]:
        raw = data.get("auto")
        if not isinstance(raw, list):
            return set()
        return {item for item in raw if isinstance(item, str) and is_canonical_uuid(item)}

    async def auto_ids(self) -> set[str]:
        return self._auto_ids(await self._json.read())

    async def is_auto(self, session_id: str) -> bool:
        if not is_canonical_uuid(session_id):
            return False
        return session_id in await self.auto_ids()

    async def mode(self, session_id: str) -> SessionMode:
        return "auto" if await self.is_auto(session_id) else "manual"

    async def set_mode(self, session_id: str, mode: SessionMode) -> None:
        if not is_canonical_uuid(session_id):
            raise ValueError(f"invalid session id {session_id!r}")
        if mode not in ("auto", "manual"):
            raise ValueError(f"invalid session mode {mode!r}")

        def mutate(data: dict) -> None:
            ids = self._auto_ids(data)
            if mode == "auto":
                ids.add(session_id)
            else:
                ids.discard(session_id)
            data["version"] = 1
            data["auto"] = sorted(ids)

        await self._json.update(mutate)

    async def remove(self, session_id: str) -> None:
        """Forget a deleted session's mode entry (no-op when absent)."""
        if not is_canonical_uuid(session_id):
            return

        def mutate(data: dict) -> None:
            ids = self._auto_ids(data)
            if session_id not in ids:
                return
            ids.discard(session_id)
            data["version"] = 1
            data["auto"] = sorted(ids)

        await self._json.update(mutate)


_session_modes: SessionModeStore | None = None


def get_session_modes() -> SessionModeStore:
    global _session_modes
    if _session_modes is None:
        _session_modes = SessionModeStore()
    return _session_modes


def session_modes_for(request: Any) -> SessionModeStore:
    """The app's bound mode store, falling back to the process singleton."""
    modes = getattr(request.app.state, "session_modes", None)
    return modes if modes is not None else get_session_modes()


def reset_session_modes() -> None:
    """Test hook: drop the singleton so the next call binds fresh paths."""
    global _session_modes
    _session_modes = None
