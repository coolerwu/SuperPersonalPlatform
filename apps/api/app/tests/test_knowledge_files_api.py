from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app
from app.services.knowledge_files import reset_attachment_index

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


@pytest.fixture
def files_dir(tmp_path, monkeypatch):
    root = tmp_path / "knowledge"
    root.mkdir()
    monkeypatch.setattr(settings, "app_knowledge_dir", root)
    reset_attachment_index()
    yield root
    reset_attachment_index()


def _write_image(root, rel_path: str) -> None:
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(PNG_BYTES)


def test_serves_knowledge_image(client, files_dir):
    _write_image(files_dir, "99附件/主题/pic.png")
    response = client.get("/api/knowledge/files/99附件/主题/pic.png")
    assert response.status_code == 200
    assert response.content == PNG_BYTES
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-cache"


def test_knowledge_file_requires_auth(files_dir):
    _write_image(files_dir, "pic.png")
    with TestClient(create_app(start_worker=False)) as unauthenticated:
        response = unauthenticated.get("/api/knowledge/files/pic.png")
    assert response.status_code == 401


def test_rejects_traversal(client, files_dir, tmp_path):
    (tmp_path / "secret.png").write_bytes(PNG_BYTES)
    for path in (
        "/api/knowledge/files/%2e%2e%2fsecret.png",
        "/api/knowledge/files/..%2Fsecret.png",
    ):
        response = client.get(path)
        assert response.status_code == 404
        assert response.content != PNG_BYTES


def test_rejects_absolute_paths(client, files_dir):
    response = client.get("/api/knowledge/files//etc/passwd")
    assert response.status_code == 404


def test_rejects_symlinks_escaping_the_root(client, files_dir, tmp_path):
    secret = tmp_path / "secret.png"
    secret.write_bytes(PNG_BYTES)
    (files_dir / "link.png").symlink_to(secret)
    response = client.get("/api/knowledge/files/link.png")
    assert response.status_code == 404
    assert response.content != PNG_BYTES


def test_rejects_non_image_files(client, files_dir):
    (files_dir / "note.md").write_text("# hi", encoding="utf-8")
    response = client.get("/api/knowledge/files/note.md")
    assert response.status_code == 404


def test_missing_file_returns_404(client, files_dir):
    response = client.get("/api/knowledge/files/nope.png")
    assert response.status_code == 404
