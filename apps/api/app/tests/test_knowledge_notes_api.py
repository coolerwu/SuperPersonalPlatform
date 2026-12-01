from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app
from app.services.knowledge_notes import NoteReadError, reset_index_cache


@pytest.fixture
def notes_dir(tmp_path, monkeypatch):
    root = tmp_path / "knowledge"
    root.mkdir()
    monkeypatch.setattr(settings, "app_knowledge_dir", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    reset_index_cache()
    yield root
    reset_index_cache()


def test_random_note_returns_content(client, notes_dir):
    (notes_dir / "note.md").write_text("# 标题\n正文", encoding="utf-8")
    response = client.get("/api/knowledge/notes/random")
    assert response.status_code == 200
    body = response.json()
    assert body["note"] == {
        "path": "note.md",
        "title": "标题",
        "content": "# 标题\n正文",
        "size": len("# 标题\n正文".encode("utf-8")),
        "attachments": {},
    }
    assert body["meta"] == {"seen": 1, "total": 1, "notice": ""}


def test_consecutive_draws_differ(client, notes_dir):
    (notes_dir / "a.md").write_text("# A", encoding="utf-8")
    (notes_dir / "b.md").write_text("# B", encoding="utf-8")
    first = client.get("/api/knowledge/notes/random").json()["note"]["path"]
    second = client.get(
        "/api/knowledge/notes/random", params={"exclude": first}
    ).json()["note"]["path"]
    assert {first, second} == {"a.md", "b.md"}


def test_random_note_empty_knowledge(client, notes_dir):
    response = client.get("/api/knowledge/notes/random")
    assert response.status_code == 404
    assert "知识库没有可用的笔记" in response.json()["detail"]


def test_random_note_requires_auth():
    with TestClient(create_app(start_worker=False)) as unauthenticated:
        assert unauthenticated.get("/api/knowledge/notes/random").status_code == 401


def test_random_note_read_error_maps_to_500(client, monkeypatch):
    async def fake_draw(exclude):
        raise NoteReadError("boom")

    monkeypatch.setattr("app.routers.knowledge.draw_random_note", fake_draw)
    response = client.get("/api/knowledge/notes/random")
    assert response.status_code == 500
    assert "读取笔记失败" in response.json()["detail"]


def test_random_note_includes_attachments(client, notes_dir):
    theme = notes_dir / "99附件" / "标题"
    theme.mkdir(parents=True)
    (theme / "file-1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (notes_dir / "note.md").write_text(
        "# 标题\n\n![[file-1.png|294]]\n", encoding="utf-8"
    )
    body = client.get("/api/knowledge/notes/random").json()
    assert body["note"]["attachments"] == {"file-1.png": "99附件/标题/file-1.png"}
    assert body["note"]["content"] == "# 标题\n\n![[file-1.png|294]]\n"


def test_random_note_omits_unresolved_embeds(client, notes_dir):
    (notes_dir / "note.md").write_text("# 标题\n\n![[missing.png]]", encoding="utf-8")
    body = client.get("/api/knowledge/notes/random").json()
    assert body["note"]["attachments"] == {}


def test_attachment_resolution_prefers_theme_folder(client, notes_dir):
    theme = notes_dir / "99附件" / "标题"
    theme.mkdir(parents=True)
    (theme / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    other = notes_dir / "other"
    other.mkdir()
    (other / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (notes_dir / "note.md").write_text("# 标题\n\n![[pic.png]]", encoding="utf-8")
    body = client.get("/api/knowledge/notes/random").json()
    assert body["note"]["attachments"] == {"pic.png": "99附件/标题/pic.png"}


def test_attachment_resolution_accepts_path_reference(client, notes_dir):
    theme = notes_dir / "99附件" / "主题"
    theme.mkdir(parents=True)
    (theme / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (notes_dir / "note.md").write_text(
        "# 标题\n\n![[99附件/主题/pic.png]]", encoding="utf-8"
    )
    body = client.get("/api/knowledge/notes/random").json()
    assert body["note"]["attachments"] == {"99附件/主题/pic.png": "99附件/主题/pic.png"}


def test_attachment_resolution_ignores_case(client, notes_dir):
    theme = notes_dir / "99附件" / "标题"
    theme.mkdir(parents=True)
    (theme / "Pic.PNG").write_bytes(b"\x89PNG\r\n\x1a\n")
    (notes_dir / "note.md").write_text("# 标题\n\n![[pic.png]]", encoding="utf-8")
    body = client.get("/api/knowledge/notes/random").json()
    assert body["note"]["attachments"] == {"pic.png": "99附件/标题/Pic.PNG"}
