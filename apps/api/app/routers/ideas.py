from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.auth import require_auth
from app.schemas import IdeaItemCreate, IdeaItemUpdate
from app.services import ideas

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/ideas",
    tags=["ideas"],
    dependencies=[Depends(require_auth)],
)


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (ideas.IdeaItemNotFound, ideas.IdeaDraftNotFound)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ideas.IdeasError):
        return HTTPException(status_code=422, detail=str(exc))
    logger.exception("ideas request failed")
    return HTTPException(status_code=500, detail="想法操作失败")


async def _read_images(files: list[UploadFile] | None) -> list[bytes]:
    images: list[bytes] = []
    for upload in files or []:
        declared = upload.size
        if declared is not None and declared > ideas.MAX_IMAGE_BYTES:
            raise ideas.IdeasError(ideas.IMAGE_TOO_LARGE_MESSAGE)
        data = await upload.read()
        if len(data) > ideas.MAX_IMAGE_BYTES:
            raise ideas.IdeasError(ideas.IMAGE_TOO_LARGE_MESSAGE)
        images.append(data)
    return images


def _parse_keep_images(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise ideas.IdeasError("keep_images 不是合法 JSON") from exc
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise ideas.IdeasError("keep_images 必须是图片文件名的数组")
    return value


@router.get("/items")
async def list_items() -> dict:
    return {"items": await ideas.list_items()}


@router.post("/items", status_code=201)
async def create_item(payload: IdeaItemCreate) -> dict:
    try:
        return await ideas.create_item(payload.title)
    except Exception as exc:  # noqa: BLE001 - converted to an HTTP error
        raise _http_error(exc) from exc


@router.get("/items/{item_id}")
async def get_item(item_id: str) -> dict:
    try:
        return await ideas.get_item_detail(item_id)
    except Exception as exc:  # noqa: BLE001 - converted to an HTTP error
        raise _http_error(exc) from exc


@router.patch("/items/{item_id}")
async def update_item(item_id: str, payload: IdeaItemUpdate) -> dict:
    changes = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
        if value is not None
    }
    if not changes:
        raise HTTPException(status_code=422, detail="没有要修改的字段")
    try:
        return await ideas.update_item(item_id, **changes)
    except Exception as exc:  # noqa: BLE001 - converted to an HTTP error
        raise _http_error(exc) from exc


@router.delete("/items/{item_id}")
async def delete_item(item_id: str) -> dict:
    try:
        await ideas.delete_item(item_id)
    except Exception as exc:  # noqa: BLE001 - converted to an HTTP error
        raise _http_error(exc) from exc
    return {"deleted": True}


@router.post("/items/{item_id}/drafts", status_code=201)
async def create_draft(
    item_id: str,
    content: str = Form(default=""),
    images: list[UploadFile] | None = File(default=None),
) -> dict:
    try:
        files = await _read_images(images)
        return await ideas.create_draft(item_id, content, files)
    except Exception as exc:  # noqa: BLE001 - converted to an HTTP error
        raise _http_error(exc) from exc


@router.patch("/drafts/{draft_id}")
async def update_draft(
    draft_id: str,
    content: str | None = Form(default=None),
    keep_images: str | None = Form(default=None),
    images: list[UploadFile] | None = File(default=None),
) -> dict:
    try:
        return await ideas.update_draft(
            draft_id,
            content=content,
            keep_images=_parse_keep_images(keep_images),
            new_images=await _read_images(images),
        )
    except Exception as exc:  # noqa: BLE001 - converted to an HTTP error
        raise _http_error(exc) from exc


@router.delete("/drafts/{draft_id}")
async def delete_draft(draft_id: str) -> dict:
    try:
        await ideas.delete_draft(draft_id)
    except Exception as exc:  # noqa: BLE001 - converted to an HTTP error
        raise _http_error(exc) from exc
    return {"deleted": True}


@router.get("/images/{draft_id}/{filename}")
async def get_image(draft_id: str, filename: str) -> FileResponse:
    target = ideas.image_file(draft_id, filename)
    if target is None:
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(
        target,
        media_type=ideas.image_media_type(filename),
        headers={"Cache-Control": "private, max-age=86400"},
    )
