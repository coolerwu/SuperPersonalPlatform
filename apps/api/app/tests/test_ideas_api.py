from __future__ import annotations

import json
import time
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import delete

from app.config import settings
from app.db import SessionLocal, init_db
from app.main import create_app
from app.models import IdeaDraft, IdeaItem


def _png(color: str = "red") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (3, 3), color).save(buffer, format="PNG")
    return buffer.getvalue()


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


def _item(client, title: str = "装修") -> dict:
    response = client.post("/api/ideas/items", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


def _draft(client, item_id: str, content: str = "", images: list[bytes] | None = None):
    files = [
        ("images", (f"shot-{index}.png", data, "image/png"))
        for index, data in enumerate(images or [])
    ]
    return client.post(
        f"/api/ideas/items/{item_id}/drafts",
        data={"content": content},
        files=files or None,
    )


def test_item_and_draft_lifecycle_keeps_first_saved_time(client, tmp_path) -> None:
    item = _item(client)
    item_id = item["id"]
    assert item["status"] == "open"
    assert item["draft_count"] == 0
    assert item["last_draft_at"] is None

    image = _png()
    created = _draft(client, item_id, "先定地板", [image])
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["content"] == "先定地板"
    assert draft["edited"] is False
    assert len(draft["images"]) == 1
    first_saved_at = draft["created_at"]
    assert first_saved_at
    image_name = draft["images"][0]["name"]

    served = client.get(draft["images"][0]["url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"
    assert served.content == image

    listed = client.get("/api/ideas/items").json()["items"]
    assert [row["id"] for row in listed] == [item_id]
    assert listed[0]["draft_count"] == 1
    assert listed[0]["last_draft_at"] == first_saved_at

    unchanged = client.patch(
        f"/api/ideas/drafts/{draft['id']}",
        data={"content": "先定地板", "keep_images": json.dumps([image_name])},
    )
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["edited"] is False

    edited = client.patch(
        f"/api/ideas/drafts/{draft['id']}",
        data={"content": "先定木地板", "keep_images": json.dumps([image_name])},
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["content"] == "先定木地板"
    assert body["edited"] is True
    assert body["created_at"] == first_saved_at
    assert [image["name"] for image in body["images"]] == [image_name]

    dropped = client.patch(
        f"/api/ideas/drafts/{draft['id']}",
        data={"keep_images": "[]"},
    )
    assert dropped.status_code == 200, dropped.text
    assert dropped.json()["images"] == []
    assert client.get(draft["images"][0]["url"]).status_code == 404
    assert not list((tmp_path / "idea_uploads" / draft["id"]).glob("*.png"))

    detail = client.get(f"/api/ideas/items/{item_id}").json()
    assert detail["draft_count"] == 1
    assert detail["drafts"][0]["content"] == "先定木地板"

    done = client.patch(f"/api/ideas/items/{item_id}", json={"status": "done"})
    assert done.status_code == 200
    assert done.json()["status"] == "done"

    deleted = client.delete(f"/api/ideas/drafts/{draft['id']}")
    assert deleted.status_code == 200
    assert client.get(f"/api/ideas/items/{item_id}").json()["drafts"] == []

    second = _draft(client, item_id, "", [image]).json()
    assert second["content"] == ""
    assert client.get(f"/api/ideas/items/{item_id}").json()["draft_count"] == 1
    assert client.delete(f"/api/ideas/items/{item_id}").status_code == 200
    assert client.get(f"/api/ideas/items/{item_id}").status_code == 404
    assert not (tmp_path / "idea_uploads" / second["id"]).exists()


def test_validation_and_auth(client) -> None:
    item_id = _item(client)["id"]

    assert client.post("/api/ideas/items", json={"title": "   "}).status_code == 422
    assert client.post("/api/ideas/items", json={"title": ""}).status_code == 422
    assert (
        client.patch(f"/api/ideas/items/{item_id}", json={"status": "closed"}).status_code
        == 422
    )
    assert client.patch(f"/api/ideas/items/{item_id}", json={}).status_code == 422
    assert (
        client.patch(f"/api/ideas/items/{item_id}", json={"status": None}).status_code
        == 422
    )

    empty = _draft(client, item_id, "   ")
    assert empty.status_code == 422
    bad_image = _draft(client, item_id, "带图", [b"not an image"])
    assert bad_image.status_code == 422
    assert client.post("/api/ideas/items/missing/drafts", data={"content": "x"}).status_code == 404
    assert client.patch("/api/ideas/drafts/missing", data={"content": "x"}).status_code == 404
    assert client.delete("/api/ideas/items/missing").status_code == 404

    draft = _draft(client, item_id, "文字").json()
    blanked = client.patch(f"/api/ideas/drafts/{draft['id']}", data={"content": "  "})
    assert blanked.status_code == 422

    with TestClient(create_app(start_worker=False)) as anon:
        assert anon.get("/api/ideas/items").status_code == 401
        assert anon.post("/api/ideas/items", json={"title": "x"}).status_code == 401
        assert anon.get("/api/ideas/images/" + "0" * 32 + "/a.png").status_code == 401


def test_ordering_open_first_then_latest_draft(client) -> None:
    first = _item(client, "先建的事项")
    second = _item(client, "后建的事项")
    _draft(client, first["id"], "先的想法")
    time.sleep(0.02)
    _draft(client, second["id"], "后补的想法")

    items = client.get("/api/ideas/items").json()["items"]
    assert [row["id"] for row in items] == [second["id"], first["id"]]

    client.patch(f"/api/ideas/items/{second['id']}", json={"status": "done"})
    items = client.get("/api/ideas/items").json()["items"]
    assert [row["id"] for row in items] == [first["id"], second["id"]]

    time.sleep(0.02)
    _draft(client, second["id"], "已完成事项又记一条")
    items = client.get("/api/ideas/items").json()["items"]
    assert [row["id"] for row in items] == [first["id"], second["id"]]

    time.sleep(0.02)
    _draft(client, first["id"], "第一条的后续")
    detail = client.get(f"/api/ideas/items/{first['id']}").json()
    assert [draft["content"] for draft in detail["drafts"]] == ["第一条的后续", "先的想法"]
    assert detail["drafts"][0]["created_at"] > detail["drafts"][1]["created_at"]

    empty = _item(client, "空事项")
    items = client.get("/api/ideas/items").json()["items"]
    assert [row["id"] for row in items] == [first["id"], empty["id"], second["id"]]


def test_item_rename_and_validation(client) -> None:
    item = _item(client, "装修")
    item_id = item["id"]
    _draft(client, item_id, "先定地板")

    renamed = client.patch(
        f"/api/ideas/items/{item_id}", json={"title": "  装修第二版  "}
    )
    assert renamed.status_code == 200, renamed.text
    body = renamed.json()
    assert body["title"] == "装修第二版"
    assert body["status"] == "open"
    assert body["draft_count"] == 1

    both = client.patch(
        f"/api/ideas/items/{item_id}", json={"title": "完工", "status": "done"}
    )
    assert both.status_code == 200, both.text
    assert both.json()["title"] == "完工"
    assert both.json()["status"] == "done"

    listed = client.get("/api/ideas/items").json()["items"]
    assert listed[0]["title"] == "完工"
    detail = client.get(f"/api/ideas/items/{item_id}").json()
    assert detail["title"] == "完工"
    assert [draft["content"] for draft in detail["drafts"]] == ["先定地板"]

    assert (
        client.patch(f"/api/ideas/items/{item_id}", json={"title": "   "}).status_code
        == 422
    )
    assert (
        client.patch(f"/api/ideas/items/{item_id}", json={"title": ""}).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/ideas/items/{item_id}", json={"title": "x" * 201}
        ).status_code
        == 422
    )
    assert (
        client.patch(f"/api/ideas/items/{item_id}", json={"title": None}).status_code
        == 422
    )
    assert (
        client.patch("/api/ideas/items/missing", json={"title": "x"}).status_code
        == 404
    )
    # Missing items win over title validation.
    assert (
        client.patch(
            "/api/ideas/items/missing", json={"title": "   "}
        ).status_code
        == 404
    )
    # Rejected updates leave the item untouched.
    assert client.get(f"/api/ideas/items/{item_id}").json()["title"] == "完工"


def test_draft_content_stores_markdown_source_verbatim(client) -> None:
    item_id = _item(client, "Markdown")["id"]
    source = (
        "## 改版方向\n\n"
        "- **加粗** 和 *斜体* 与 `行内代码`\n"
        "- [x] 待办\n\n"
        "```ts\nconst hello = \"markdown\";\n```\n\n"
        "| 部位 | 现状 |\n| --- | --- |\n| 输入框 | textarea |\n\n"
        "> 引用\n\n$$\\int_0^1 x^2 dx$$\n"
    )
    created = _draft(client, item_id, source)
    assert created.status_code == 201, created.text
    assert created.json()["content"] == source

    detail = client.get(f"/api/ideas/items/{item_id}").json()
    assert detail["drafts"][0]["content"] == source

    draft_id = created.json()["id"]
    edited_source = source + "\n补一句 **原样**。"
    edited = client.patch(
        f"/api/ideas/drafts/{draft_id}", data={"content": edited_source}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["content"] == edited_source
    assert edited.json()["edited"] is True
