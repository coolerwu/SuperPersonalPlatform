"""User idea drafts grouped under themed idea items.

Only the user writes here through the web page. Agents reach the data through
the read-only ``ideas_list`` / ``ideas_read`` platform tools.
"""

from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import SessionLocal
from app.models import IdeaDraft, IdeaItem, new_id, utcnow
from app.services.attachments import detect_image_mime

logger = logging.getLogger(__name__)

MAX_TITLE_CHARS = 200
MAX_CONTENT_CHARS = 20_000
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGES_PER_DRAFT = 10
IMAGE_TOO_LARGE_MESSAGE = "单张图片不能超过 10 MB"

ITEM_STATUSES = ("open", "done")

IMAGE_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
IMAGE_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

_DRAFT_ID = re.compile(r"^[0-9a-f]{32}$")
_IMAGE_NAME = re.compile(r"^[0-9a-f]{12}\.(png|jpg|gif|webp)$")


class IdeasError(Exception):
    """Invalid idea item or draft input."""


class IdeaItemNotFound(IdeasError):
    pass


class IdeaDraftNotFound(IdeasError):
    pass


def uploads_root() -> Path:
    return settings.app_data_dir / "idea_uploads"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _as_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _image_url(draft_id: str, name: str) -> str:
    return f"/api/ideas/images/{draft_id}/{name}"


def _draft_out(draft: IdeaDraft) -> dict[str, Any]:
    return {
        "id": draft.id,
        "item_id": draft.item_id,
        "content": draft.content,
        "images": [
            {"name": name, "url": _image_url(draft.id, name)}
            for name in (draft.images or [])
        ],
        "created_at": _iso(draft.created_at),
        "updated_at": _iso(draft.updated_at),
        "edited": bool(draft.edited),
    }


def _item_out(
    item: IdeaItem, draft_count: int, last_draft_at: datetime | None
) -> dict[str, Any]:
    return {
        "id": item.id,
        "title": item.title,
        "status": item.status,
        "draft_count": draft_count,
        "last_draft_at": _iso(last_draft_at),
        "created_at": _iso(item.created_at),
        "updated_at": _iso(item.updated_at),
    }


async def _draft_stats(
    session: AsyncSession,
) -> dict[str, tuple[int, datetime | None]]:
    rows = (
        await session.execute(select(IdeaDraft.item_id, IdeaDraft.created_at))
    ).all()
    stats: dict[str, tuple[int, datetime | None]] = {}
    for item_id, created_at in rows:
        stamp = _as_utc(created_at)
        count, latest = stats.get(item_id, (0, None))
        if latest is None or (stamp is not None and stamp > latest):
            latest = stamp
        stats[item_id] = (count + 1, latest)
    return stats


def _activity_key(item: dict[str, Any]) -> tuple[int, int, float, float]:
    status_rank = 0 if item["status"] == "open" else 1
    latest = _as_utc(item.get("last_draft_at"))
    created = _as_utc(item["created_at"])
    # Items with drafts rank by their latest draft; empty items follow,
    # newest-first by creation time. The two time bases never mix.
    draft_rank = 0 if latest is not None else 1
    draft_stamp = latest.timestamp() if latest else 0.0
    created_stamp = created.timestamp() if created else 0.0
    return (status_rank, draft_rank, -draft_stamp, -created_stamp)


async def _item_summary(session: AsyncSession, item: IdeaItem) -> dict[str, Any]:
    stats = await _draft_stats(session)
    count, latest = stats.get(item.id, (0, None))
    return _item_out(item, count, latest)


def _clean_title(title: str) -> str:
    value = (title or "").strip()
    if not value:
        raise IdeasError("事项标题不能为空")
    if len(value) > MAX_TITLE_CHARS:
        raise IdeasError(f"事项标题不能超过 {MAX_TITLE_CHARS} 个字符")
    return value


def _clean_status(status: str) -> str:
    if status not in ITEM_STATUSES:
        raise IdeasError("事项状态只能是 open 或 done")
    return status


def _clean_content(content: str) -> str:
    value = content or ""
    if len(value) > MAX_CONTENT_CHARS:
        raise IdeasError(f"想法草稿不能超过 {MAX_CONTENT_CHARS} 个字符")
    return value


def _validate_image(data: bytes) -> str:
    if not data:
        raise IdeasError("图片是空的")
    if len(data) > MAX_IMAGE_BYTES:
        raise IdeasError(IMAGE_TOO_LARGE_MESSAGE)
    mime = detect_image_mime(data)
    extension = IMAGE_EXTENSIONS.get(mime or "")
    if extension is None:
        raise IdeasError("只支持 png、jpg、gif、webp 图片")
    return extension


def _prepare_images(
    files: list[bytes], *, existing_count: int = 0
) -> list[tuple[bytes, str]]:
    if existing_count + len(files) > MAX_IMAGES_PER_DRAFT:
        raise IdeasError(f"每条想法草稿最多 {MAX_IMAGES_PER_DRAFT} 张图片")
    return [(data, _validate_image(data)) for data in files]


def _require_body(content: str, image_count: int) -> None:
    if not content.strip() and image_count == 0:
        raise IdeasError("想法草稿至少要有文字或一张图片")


def _save_images(draft_id: str, prepared: list[tuple[bytes, str]]) -> list[str]:
    directory = uploads_root() / draft_id
    directory.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    try:
        for data, extension in prepared:
            name = f"{new_id()[:12]}{extension}"
            (directory / name).write_bytes(data)
            names.append(name)
    except Exception:
        for name in names:
            (directory / name).unlink(missing_ok=True)
        if not any(directory.iterdir()):
            directory.rmdir()
        raise
    return names


def _remove_draft_dir(draft_id: str) -> None:
    shutil.rmtree(uploads_root() / draft_id, ignore_errors=True)


async def list_items() -> list[dict[str, Any]]:
    async with SessionLocal() as session:
        items = (await session.execute(select(IdeaItem))).scalars().all()
        stats = await _draft_stats(session)
    result = []
    for item in items:
        count, latest = stats.get(item.id, (0, None))
        result.append(_item_out(item, count, latest))
    result.sort(key=_activity_key)
    return result


async def _drafts_for_item(
    session: AsyncSession, item_id: str, *, newest_first: bool
) -> list[IdeaDraft]:
    if newest_first:
        order = (IdeaDraft.created_at.desc(), IdeaDraft.id.desc())
    else:
        order = (IdeaDraft.created_at.asc(), IdeaDraft.id.asc())
    return list(
        (
            await session.execute(
                select(IdeaDraft).where(IdeaDraft.item_id == item_id).order_by(*order)
            )
        )
        .scalars()
        .all()
    )


async def _item_with_drafts(item_id: str, *, newest_first: bool) -> dict[str, Any]:
    async with SessionLocal() as session:
        item = await session.get(IdeaItem, item_id)
        if item is None:
            raise IdeaItemNotFound("事项不存在")
        drafts = await _drafts_for_item(session, item_id, newest_first=newest_first)
        summary = await _item_summary(session, item)
    summary["drafts"] = [_draft_out(draft) for draft in drafts]
    return summary


async def get_item_detail(item_id: str) -> dict[str, Any]:
    """The web page's view: drafts newest first."""
    return await _item_with_drafts(item_id, newest_first=True)


async def get_item_for_reading(item_id: str) -> dict[str, Any]:
    """The Agent tools' view: drafts in chronological order."""
    return await _item_with_drafts(item_id, newest_first=False)


async def create_item(title: str) -> dict[str, Any]:
    clean = _clean_title(title)
    async with SessionLocal() as session:
        item = IdeaItem(title=clean)
        session.add(item)
        await session.commit()
        await session.refresh(item)
        return await _item_summary(session, item)


async def update_item(
    item_id: str, *, status: str | None = None, title: str | None = None
) -> dict[str, Any]:
    async with SessionLocal() as session:
        item = await session.get(IdeaItem, item_id)
        if item is None:
            raise IdeaItemNotFound("事项不存在")
        # Validate before mutating so a rejected update leaves the row intact.
        clean_title = _clean_title(title) if title is not None else None
        clean_status = _clean_status(status) if status is not None else None
        if clean_title is not None:
            item.title = clean_title
        if clean_status is not None:
            item.status = clean_status
        item.updated_at = utcnow()
        await session.commit()
        await session.refresh(item)
        return await _item_summary(session, item)


async def delete_item(item_id: str) -> None:
    async with SessionLocal() as session:
        item = await session.get(IdeaItem, item_id)
        if item is None:
            raise IdeaItemNotFound("事项不存在")
        drafts = (
            (
                await session.execute(
                    select(IdeaDraft).where(IdeaDraft.item_id == item_id)
                )
            )
            .scalars()
            .all()
        )
        draft_ids = [draft.id for draft in drafts]
        for draft in drafts:
            await session.delete(draft)
        await session.delete(item)
        await session.commit()
    for draft_id in draft_ids:
        _remove_draft_dir(draft_id)


async def create_draft(
    item_id: str, content: str, images: list[bytes] | None = None
) -> dict[str, Any]:
    content = _clean_content(content)
    prepared = _prepare_images(images or [])
    _require_body(content, len(prepared))
    draft_id = new_id()
    async with SessionLocal() as session:
        item = await session.get(IdeaItem, item_id)
        if item is None:
            raise IdeaItemNotFound("事项不存在")
        names = _save_images(draft_id, prepared)
        draft = IdeaDraft(
            id=draft_id,
            item_id=item_id,
            content=content,
            images=names,
            edited=False,
        )
        session.add(draft)
        try:
            await session.commit()
        except Exception:
            _remove_draft_dir(draft_id)
            raise
        await session.refresh(draft)
        return _draft_out(draft)


async def update_draft(
    draft_id: str,
    *,
    content: str | None = None,
    keep_images: list[str] | None = None,
    new_images: list[bytes] | None = None,
) -> dict[str, Any]:
    files = new_images or []
    if content is not None:
        content = _clean_content(content)
    async with SessionLocal() as session:
        draft = await session.get(IdeaDraft, draft_id)
        if draft is None:
            raise IdeaDraftNotFound("想法草稿不存在")
        existing = list(draft.images or [])
        if keep_images is None:
            kept = existing
        else:
            wanted = set(keep_images)
            kept = [name for name in existing if name in wanted]
        prepared = _prepare_images(files, existing_count=len(kept))
        final_content = draft.content if content is None else content
        _require_body(final_content, len(kept) + len(prepared))
        if final_content == draft.content and kept == existing and not prepared:
            return _draft_out(draft)
        added = _save_images(draft_id, prepared)
        removed = [name for name in existing if name not in kept]
        draft.content = final_content
        draft.images = kept + added
        draft.edited = True
        draft.updated_at = utcnow()
        try:
            await session.commit()
        except Exception:
            for name in added:
                (uploads_root() / draft_id / name).unlink(missing_ok=True)
            raise
        for name in removed:
            (uploads_root() / draft_id / name).unlink(missing_ok=True)
        await session.refresh(draft)
        return _draft_out(draft)


async def delete_draft(draft_id: str) -> None:
    async with SessionLocal() as session:
        draft = await session.get(IdeaDraft, draft_id)
        if draft is None:
            raise IdeaDraftNotFound("想法草稿不存在")
        await session.delete(draft)
        await session.commit()
    _remove_draft_dir(draft_id)


def image_file(draft_id: str, filename: str) -> Path | None:
    if not _DRAFT_ID.match(draft_id) or not _IMAGE_NAME.match(filename):
        return None
    directory = (uploads_root() / draft_id).resolve()
    target = (directory / filename).resolve()
    if target.parent != directory or not target.is_file():
        return None
    return target


def image_media_type(filename: str) -> str:
    return IMAGE_MEDIA_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")
