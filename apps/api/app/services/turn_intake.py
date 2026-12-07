"""Submission path for turns that should revive an archived session.

A new turn from the web, a channel or a cron job is a reason for its session
to leave the sidebar's archived group. Recovery resumes are excluded because
a session with a running turn was never archivable in the first place. The
archive clear lives here so the three sources do not each carry a copy.
"""

from __future__ import annotations

import logging
from typing import Any

from app.services import session_catalog

logger = logging.getLogger(__name__)


async def submit_turn(registry: Any, turn: Any) -> str:
    try:
        await session_catalog.clear_archive(turn.session_id)
    except Exception:
        # A failed tag write must never drop the user's message.
        logger.warning(
            "failed to clear session archive session=%s",
            turn.session_id,
            exc_info=True,
        )
    return await registry.submit(turn)
