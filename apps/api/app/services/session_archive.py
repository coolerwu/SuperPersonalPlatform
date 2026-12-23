"""Automatic archiving for idle sessions.

Every unarchived session with no new turn for the configured number of days
moves into the sidebar's archived group through the existing archive tag path.
Nothing is deleted here: transcript removal stays with Claude Code's cleanup
period (``session_retention_days``). A session's last activity is the
timestamp of its latest main-chain user/assistant transcript row; renaming,
tagging or opening a session does not count.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Callable

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL_SECONDS = 24 * 60 * 60
_MS_PER_DAY = 24 * 60 * 60 * 1000


class SessionArchiveService:
    def __init__(
        self,
        store: Any,
        catalog: Any,
        *,
        registry: Any | None = None,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._catalog = catalog
        self._registry = registry
        self._interval = max(1.0, float(interval_seconds))
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(), name="session-auto-archive")

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - shutdown must not raise
            logger.exception("session auto archive shutdown failed")

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the daily loop alive
                logger.exception("session auto archive sweep failed")
            await asyncio.sleep(self._interval)

    async def _activity_ms(self, row: dict[str, Any], agent_id: str) -> int:
        session_id = str(row.get("id") or "")
        reader = getattr(self._catalog, "last_turn_activity_ms", None)
        if reader is not None:
            try:
                found = await asyncio.to_thread(reader, session_id, agent_id)
                if isinstance(found, int) and found > 0:
                    return found
            except Exception:  # noqa: BLE001 - fall back to the row mtime
                logger.warning(
                    "auto archive: activity read failed agent=%s session=%s",
                    agent_id,
                    session_id,
                    exc_info=True,
                )
        return int(row.get("last_modified") or 0)

    async def run_once(self, *, now: datetime | None = None) -> list[str]:
        """Archive one sweep's worth of idle sessions; returns their ids."""
        settings = await self._store.get()
        days = int(settings.runtime.session_auto_archive_days)
        if days <= 0:
            return []
        moment = now or self._clock()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        now_ms = int(moment.timestamp() * 1000)
        cutoff_ms = days * _MS_PER_DAY
        archived: list[str] = []
        for agent in settings.agents:
            try:
                rows = await self._catalog.list_sessions(agent.id)
            except Exception:  # noqa: BLE001 - one Agent must not stop the rest
                logger.exception("auto archive: list sessions failed agent=%s", agent.id)
                continue
            for row in rows:
                session_id = str(row.get("id") or "")
                if not session_id or row.get("archived"):
                    continue
                activity_ms = await self._activity_ms(row, agent.id)
                if activity_ms <= 0:
                    continue
                if now_ms - activity_ms < cutoff_ms:
                    continue
                if self._registry is not None and self._registry.is_busy(
                    session_id
                ):
                    continue
                try:
                    await self._catalog.set_archived(
                        session_id, True, agent_id=agent.id
                    )
                except Exception:  # noqa: BLE001 - continue with the rest
                    logger.exception(
                        "auto archive: archive failed agent=%s session=%s",
                        agent.id,
                        session_id,
                    )
                    continue
                archived.append(session_id)
                logger.info(
                    "auto-archived idle session agent=%s session=%s days=%d",
                    agent.id,
                    session_id,
                    days,
                )
        return archived
