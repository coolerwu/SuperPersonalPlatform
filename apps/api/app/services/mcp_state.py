from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.config import settings as app_settings
from app.services.settings_store import JsonStore

# Configuration (feature switch, public base URL, pre-registered clients) lives
# in settings.json. Everything that changes while tokens are in flight lives in
# this runtime state file: client registrations, authorization grants and token
# hashes are not configuration and must survive without being served to the UI.
DEFAULT_STATE: dict[str, Any] = {
    "issuer": "",
    "dcr_clients": {},
    "cimd_cache": {},
    "grants": [],
}


def default_state_path() -> Path:
    return app_settings.app_data_dir / "mcp_auth.json"


class McpAuthState:
    """Runtime state for the external MCP endpoint.

    Writes reuse the settings store's atomic writer (temp file + fsync +
    replace, owner-only permissions); the file holds hashed tokens only.
    """

    def __init__(self, path: Path) -> None:
        self._json = JsonStore(path)

    @property
    def path(self) -> Path:
        return self._json.path

    async def read(self) -> dict[str, Any]:
        raw = await self._json.read()
        return _normalized(raw)

    async def update(
        self, mutate: Callable[[dict[str, Any]], None]
    ) -> dict[str, Any]:
        def apply(raw: dict[str, Any]) -> None:
            raw.update(_normalized(raw))
            mutate(raw)

        await self._json.update(apply)
        return await self.read()

    async def ensure(self) -> dict[str, Any]:
        """Create the state file with its empty structure when missing."""
        if not self.path.exists():
            await self.update(lambda raw: None)
        return await self.read()


def _normalized(raw: dict[str, Any]) -> dict[str, Any]:
    state = copy.deepcopy(DEFAULT_STATE)
    for key, default in DEFAULT_STATE.items():
        value = raw.get(key)
        if isinstance(value, type(default)):
            state[key] = value
    return state


_mcp_state: McpAuthState | None = None


def get_mcp_state() -> McpAuthState:
    global _mcp_state
    path = default_state_path()
    # Tests may point app_data_dir at a temporary directory between cases;
    # keep the singleton bound to the current runtime home.
    if _mcp_state is None or _mcp_state.path != path:
        _mcp_state = McpAuthState(path)
    return _mcp_state
