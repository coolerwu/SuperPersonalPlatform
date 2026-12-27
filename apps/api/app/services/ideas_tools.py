"""Read-only Agent tools for the user's idea drafts."""

from __future__ import annotations

import base64
import logging
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool

from app.config import settings
from app.services import ideas
from app.services.attachments import MAX_MODEL_IMAGE_BYTES, compress_image_for_model
from app.services.skill_tools import (
    SKILL_TOOL_REGISTRY,
    SkillToolContext,
    SkillToolRegistry,
)

logger = logging.getLogger(__name__)

TOOL_NAMES = ("ideas_list", "ideas_read")

STATUS_LABELS = {"open": "进行中", "done": "已完成"}


def _error(exc: Exception) -> str:
    if isinstance(exc, ideas.IdeasError):
        return f"Error: {exc}"
    logger.exception("idea tool failed")
    return f"Error: 读取想法草稿失败：{exc}"


def _format_item_line(item: dict[str, Any]) -> str:
    status = STATUS_LABELS.get(item["status"], item["status"])
    last = item.get("last_draft_at") or "暂无草稿"
    return (
        f"- {item['title']}｜id：{item['id']}｜{status}｜"
        f"草稿 {item['draft_count']} 条｜最后记录：{last}"
    )


def _make_list_tool(context: SkillToolContext) -> BaseTool:
    del context

    async def ideas_list() -> str:
        """列出全部事项摘要。"""
        try:
            items = await ideas.list_items()
        except Exception as exc:  # noqa: BLE001 - tools return errors as text
            return _error(exc)
        if not items:
            return "还没有事项。"
        lines = ["事项列表（进行中在前，最近有记录的在前）："]
        lines.extend(_format_item_line(item) for item in items)
        lines.append("用 ideas_read 指定事项 id，读取该事项的全部想法草稿（含时间与图片）。")
        return "\n".join(lines)

    return StructuredTool.from_function(
        name="ideas_list",
        description=(
            "列出用户「想法」页的全部事项摘要：标题、id、状态（进行中/已完成）、"
            "草稿条数、最后记录时间；不含草稿正文。只读。"
            "要读某个事项的想法草稿时，先用本工具拿到事项 id，再调用 ideas_read。"
        ),
        coroutine=ideas_list,
    )


def _image_blocks(draft_id: str, names: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    blocks: list[dict[str, Any]] = []
    skipped: list[str] = []
    for name in names:
        path = ideas.image_file(draft_id, name)
        if path is None:
            skipped.append(f"{name}（文件缺失）")
            continue
        try:
            data = path.read_bytes()
        except OSError:
            skipped.append(f"{name}（读取失败）")
            continue
        mime = ideas.image_media_type(name)
        if len(data) > MAX_MODEL_IMAGE_BYTES:
            compressed = compress_image_for_model(
                data,
                max_bytes=MAX_MODEL_IMAGE_BYTES,
                max_edge=settings.vision_max_image_edge,
            )
            if compressed is None:
                skipped.append(f"{name}（图片过大且无法压缩）")
                continue
            data, mime = compressed, "image/jpeg"
        blocks.append(
            {
                "type": "image",
                "data": base64.b64encode(data).decode("ascii"),
                "mimeType": mime,
            }
        )
    return blocks, skipped


def _make_read_tool(context: SkillToolContext) -> BaseTool:
    del context

    async def ideas_read(item_id: str) -> str | dict[str, Any]:
        """读取某个事项下的全部想法草稿。"""
        try:
            item = await ideas.get_item(item_id)
            drafts = await ideas.list_drafts(item_id, newest_first=False)
        except Exception as exc:  # noqa: BLE001 - tools return errors as text
            return _error(exc)
        status = STATUS_LABELS.get(item["status"], item["status"])
        blocks: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"事项：{item['title']}（id：{item['id']}，{status}），"
                    f"共 {len(drafts)} 条想法草稿，按保存时间正序。"
                ),
            }
        ]
        if not drafts:
            blocks.append({"type": "text", "text": "该事项下还没有想法草稿。"})
            return {"__mcp_content__": blocks}
        for index, draft in enumerate(drafts, start=1):
            edited = "（之后编辑过，保存时间仍为首次记录时间）" if draft["edited"] else ""
            header = f"### 草稿 {index}｜保存时间：{draft['created_at']}{edited}"
            body = draft["content"].strip() or "（没有文字）"
            blocks.append({"type": "text", "text": f"{header}\n{body}"})
            image_names = [image["name"] for image in draft["images"]]
            image_blocks, skipped = _image_blocks(draft["id"], image_names)
            blocks.extend(image_blocks)
            if skipped:
                blocks.append(
                    {
                        "type": "text",
                        "text": "以下图片未能提供给你，你看不到它们：" + "；".join(skipped),
                    }
                )
        return {"__mcp_content__": blocks}

    return StructuredTool.from_function(
        name="ideas_read",
        description=(
            "读取用户某个事项下的全部想法草稿（按保存时间正序），每条包含首次保存时间、"
            "正文和当时的图片（图片直接以图片返回）。item_id 由 ideas_list 给出。"
            "只读，不能修改或新增任何内容。"
        ),
        coroutine=ideas_read,
    )


def register_ideas_tools(
    registry: SkillToolRegistry = SKILL_TOOL_REGISTRY,
) -> None:
    specs = (
        ("ideas_list", _make_list_tool, "列出想法事项摘要"),
        ("ideas_read", _make_read_tool, "读取一个事项下的想法草稿"),
    )
    for name, factory, description in specs:
        if registry.has(name):
            continue
        registry.register_factory(name, factory, description=description)


register_ideas_tools()
