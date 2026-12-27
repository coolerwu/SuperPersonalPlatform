from __future__ import annotations

import asyncio
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import delete

from app.config import settings
from app.db import SessionLocal, init_db
from app.models import IdeaDraft, IdeaItem
from app.services import ideas, platform_mcp
from app.services.skill_tools import SKILL_TOOL_REGISTRY, SkillToolContext


def _png(color: str = "blue") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _context() -> SkillToolContext:
    return SkillToolContext(api_key="", base_url="", agent_id="default", session_id="s")


def _adapted(name: str):
    spec = next(spec for spec in SKILL_TOOL_REGISTRY.specs() if spec.name == name)
    return platform_mcp._adapt_tool(spec.factory(_context()))


@pytest.fixture(autouse=True)
async def _clean_ideas(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "app_data_dir", tmp_path)
    await init_db()
    async with SessionLocal() as session:
        await session.execute(delete(IdeaDraft))
        await session.execute(delete(IdeaItem))
        await session.commit()
    yield
    async with SessionLocal() as session:
        await session.execute(delete(IdeaDraft))
        await session.execute(delete(IdeaItem))
        await session.commit()


def test_ideas_tools_registered_read_only() -> None:
    assert "ideas_list" in platform_mcp.BUSINESS_TOOL_NAMES
    assert "ideas_read" in platform_mcp.BUSINESS_TOOL_NAMES
    assert {"ideas_list", "ideas_read"} <= platform_mcp.READ_ONLY_TOOLS
    names = platform_mcp.allowed_tool_names()
    assert "mcp__platform_tools__ideas_list" in names
    assert "mcp__platform_tools__ideas_read" in names
    registered = {spec.name for spec in SKILL_TOOL_REGISTRY.specs()}
    assert {"ideas_list", "ideas_read"} <= registered


@pytest.mark.asyncio
async def test_ideas_list_returns_item_summaries() -> None:
    empty = await _adapted("ideas_list").handler({})
    assert "还没有事项" in empty["content"][0]["text"]

    item = await ideas.create_item("装修")
    await ideas.create_draft(item["id"], "先定地板")
    result = await _adapted("ideas_list").handler({})
    text = result["content"][0]["text"]
    assert "装修" in text
    assert item["id"] in text
    assert "进行中" in text
    assert "想法草稿 1 条" in text
    assert "先定地板" not in text


@pytest.mark.asyncio
async def test_ideas_read_returns_chronological_text_and_images() -> None:
    item = await ideas.create_item("换工作")
    image = _png()
    first = await ideas.create_draft(item["id"], "先问猎头", [image])
    await asyncio.sleep(0.01)
    second = await ideas.create_draft(item["id"], "再谈薪资")
    await ideas.update_draft(first["id"], content="先问猎头，约下周")

    result = await _adapted("ideas_read").handler({"item_id": item["id"]})
    blocks = result["content"]
    text_blocks = [block["text"] for block in blocks if block["type"] == "text"]
    joined = "\n".join(text_blocks)
    assert "换工作" in text_blocks[0]
    assert "共 2 条" in text_blocks[0]
    assert joined.index("先问猎头，约下周") < joined.index("再谈薪资")
    assert first["created_at"] in joined
    assert "之后编辑过" in joined
    assert second["created_at"] in joined

    image_blocks = [block for block in blocks if block["type"] == "image"]
    assert len(image_blocks) == 1
    assert image_blocks[0]["mimeType"] == "image/png"
    import base64

    assert base64.b64decode(image_blocks[0]["data"]) == image


@pytest.mark.asyncio
async def test_ideas_read_reports_missing_item() -> None:
    result = await _adapted("ideas_read").handler({"item_id": "missing"})
    assert result.get("is_error") is not True
    assert "Error" in result["content"][0]["text"]
