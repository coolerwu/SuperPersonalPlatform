from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.auth import require_auth
from app.schemas import (
    SessionArchiveIn,
    SessionModeIn,
    SessionSummaryOut,
    SessionTasksOut,
    TranscriptMessageOut,
)
from app.services.identifiers import is_canonical_uuid, valid_agent_id
from app.services.session_modes import session_modes_for

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["sessions"], dependencies=[Depends(require_auth)])


def _catalog(request: Request):
    catalog = getattr(request.app.state, "session_catalog", None)
    if catalog is None:
        raise HTTPException(status_code=503, detail="session catalog is not ready")
    return catalog


def _session_tasks(request: Request):
    service = getattr(request.app.state, "session_tasks", None)
    if service is None:
        raise HTTPException(
            status_code=503, detail="session task service is not ready"
        )
    return service


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.get("/agents/{agent_id}/sessions", response_model=list[SessionSummaryOut])
async def list_sessions(agent_id: str, request: Request) -> list[SessionSummaryOut]:
    catalog = _catalog(request)
    registry = getattr(request.app.state, "registry", None)
    rows = await catalog.list_sessions(agent_id)
    auto_ids = await session_modes_for(request).auto_ids()
    return [
        SessionSummaryOut(
            **row,
            busy=bool(registry and registry.is_busy(row["id"])),
            mode="auto" if row["id"] in auto_ids else "manual",
        )
        for row in rows
    ]


@router.get("/sessions/{session_id}/messages", response_model=list[TranscriptMessageOut])
async def list_messages(
    session_id: str,
    request: Request,
    agent_id: str,
    before: str | None = None,
) -> list[TranscriptMessageOut]:
    catalog = _catalog(request)
    if before:
        # Pre-compaction history: the SDK chain starts at the summary, so the
        # earlier conversation is rebuilt from the raw transcript file.
        if not is_canonical_uuid(before):
            raise HTTPException(status_code=400, detail="invalid message id")
        rows = await catalog.earlier_messages(
            session_id, agent_id=agent_id, before=before
        )
    else:
        rows = await catalog.messages(session_id, agent_id=agent_id)
    return [TranscriptMessageOut(**row) for row in rows]


@router.get("/sessions/{session_id}/stream")
async def stream_session(
    session_id: str,
    request: Request,
    turn_id: str | None = None,
    after: int = 0,
) -> StreamingResponse:
    registry = getattr(request.app.state, "registry", None)
    if registry is None:
        raise HTTPException(status_code=503, detail="agent runtime is not running")
    # `after` is the buffer index of the first event to replay (inclusive).
    resolved = turn_id or registry.current_turn_id(session_id)
    stream = registry.stream(resolved, session_id) if resolved else None
    if stream is None:
        raise HTTPException(status_code=409, detail="no active turn for session")

    async def generator():
        queue = await stream.subscribe(after)
        if stream.closed and queue.empty():
            # The requested offset is past the terminal event; nothing will
            # ever arrive, so do not hold the connection open with pings.
            return
        try:
            while True:
                if await request.is_disconnected():
                    return
                try:
                    index, event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                payload = json.dumps(event, ensure_ascii=False)
                yield f"id: {index}\ndata: {payload}\n\n"
                if event.get("type") == "turn_end":
                    return
        finally:
            stream.unsubscribe(queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get(
    "/sessions/{session_id}/tasks",
    response_model=SessionTasksOut,
)
async def session_tasks_snapshot(
    session_id: str, request: Request
) -> SessionTasksOut:
    service = _session_tasks(request)
    snapshot = await service.snapshot(session_id)
    return SessionTasksOut(**snapshot)


@router.get("/sessions/{session_id}/subagents")
async def session_subagents(
    session_id: str, request: Request, agent_id: str
) -> dict[str, object]:
    catalog = _catalog(request)
    rows = await catalog.subagents(session_id, agent_id)
    if rows is None:
        raise HTTPException(status_code=404, detail="session not found")
    return {"subagents": rows}


@router.get("/sessions/{session_id}/context-usage")
async def session_context_usage(
    session_id: str, request: Request, agent_id: str
) -> dict[str, object]:
    runner = getattr(request.app.state, "runner", None)
    if runner is None:
        raise HTTPException(status_code=503, detail="agent runtime is not running")
    return {"usage": await runner.context_usage(session_id, agent_id)}


@router.post("/sessions/{session_id}/tasks/{task_id}/stop")
async def stop_session_task(
    session_id: str, task_id: str, request: Request, agent_id: str
) -> dict[str, bool]:
    runner = getattr(request.app.state, "runner", None)
    if runner is None:
        raise HTTPException(status_code=503, detail="agent runtime is not running")
    stopped = await runner.stop_session_task(session_id, task_id, agent_id)
    return {"stopped": bool(stopped)}


@router.get("/sessions/{session_id}/events")
async def session_events(
    session_id: str, request: Request
) -> StreamingResponse:
    service = _session_tasks(request)
    queue = service.subscribe(session_id)
    try:
        snapshot = SessionTasksOut(**await service.snapshot(session_id)).model_dump()
    except BaseException:
        service.unsubscribe(session_id, queue)
        raise

    async def generator():
        try:
            yield _sse({"type": "tasks_snapshot", **snapshot})
            while True:
                if await request.is_disconnected():
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if event is None:
                    return
                yield _sse(event)
        finally:
            service.unsubscribe(session_id, queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions/{session_id}/turn")
async def session_turn(
    session_id: str, request: Request, turn_id: str | None = None
) -> dict[str, object]:
    registry = getattr(request.app.state, "registry", None)
    if registry is None:
        raise HTTPException(status_code=503, detail="agent runtime is not running")
    probe = registry.stream(turn_id, session_id) if turn_id else None
    return {
        "turn_id": registry.current_turn_id(session_id),
        "busy": registry.is_busy(session_id),
        "alive": bool(probe is not None and not probe.closed),
    }


@router.post("/sessions/{session_id}/turns/{turn_id}/cancel")
async def cancel_queued_turn(
    session_id: str, turn_id: str, request: Request
) -> dict[str, bool]:
    registry = getattr(request.app.state, "registry", None)
    if registry is None:
        raise HTTPException(status_code=503, detail="agent runtime is not running")
    cancelled = await registry.cancel_queued(session_id, turn_id)
    return {"cancelled": bool(cancelled)}


@router.post("/sessions/{session_id}/interrupt")
async def interrupt_session(session_id: str, request: Request) -> dict[str, object]:
    registry = getattr(request.app.state, "registry", None)
    if registry is None:
        raise HTTPException(status_code=503, detail="agent runtime is not running")
    result = await registry.interrupt(session_id)
    return {
        "interrupted": result.cancelled,
        "cancelled_turn_ids": list(result.cancelled_turn_ids),
    }


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, agent_id: str, request: Request) -> dict[str, bool]:
    registry = getattr(request.app.state, "registry", None)
    started = False
    if registry is not None:
        begin = getattr(registry, "begin_delete", None)
        if begin is not None:
            started = begin(session_id)
            if not started:
                raise HTTPException(status_code=409, detail="session has an active turn")
        elif registry.is_busy(session_id):
            raise HTTPException(status_code=409, detail="session has an active turn")
    catalog = _catalog(request)
    try:
        deleted = await catalog.delete(agent_id, session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="session not found")
        service = getattr(request.app.state, "session_tasks", None)
        if service is not None:
            try:
                await service.forget(session_id)
            except Exception:
                logger.exception(
                    "session task cleanup failed session=%s", session_id
                )
        if registry is not None:
            await registry.close_session(session_id)
        try:
            await session_modes_for(request).remove(session_id)
        except Exception:
            logger.warning(
                "session mode cleanup failed session=%s", session_id, exc_info=True
            )
    finally:
        # Keep the delete marker until the cached client is released, so a
        # submit cannot slip in between the unlink and close_session.
        if registry is not None and started:
            finish = getattr(registry, "finish_delete", None)
            if finish is not None:
                finish(session_id)
    return {"deleted": True}


@router.post("/sessions/{session_id}/mode")
async def set_session_mode(
    session_id: str,
    payload: SessionModeIn,
    request: Request,
    agent_id: str,
) -> dict[str, str]:
    """接管 (auto -> manual) or 交还自动 (manual -> auto)."""
    catalog = _catalog(request)
    if not valid_agent_id(agent_id) or not is_canonical_uuid(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    # A session freshly created from 「新建会话」 has no transcript until its
    # first turn, so its owner cannot be checked yet; allow the mode change as
    # long as no other Agent holds the id.
    if not catalog.owns(agent_id, session_id) and await catalog.exists_anywhere(
        session_id
    ):
        raise HTTPException(status_code=404, detail="session not found")
    try:
        await session_modes_for(request).set_mode(session_id, payload.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid session id") from exc
    return {"mode": payload.mode}


@router.post("/sessions/{session_id}/archive")
async def archive_session(
    session_id: str,
    payload: SessionArchiveIn,
    request: Request,
    agent_id: str,
) -> dict[str, bool]:
    catalog = _catalog(request)
    if payload.archived:
        registry = getattr(request.app.state, "registry", None)
        if registry is not None and registry.is_busy(session_id):
            raise HTTPException(status_code=409, detail="session has an active turn")
    try:
        await catalog.set_archived(session_id, payload.archived, agent_id=agent_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid session id") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return {"archived": payload.archived}


@router.post("/sessions/{session_id}/rename")
async def rename_session(
    session_id: str,
    payload: dict[str, str],
    request: Request,
    agent_id: str,
) -> dict[str, bool]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")
    try:
        await _catalog(request).rename(session_id, title, agent_id=agent_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid session id") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    return {"renamed": True}
