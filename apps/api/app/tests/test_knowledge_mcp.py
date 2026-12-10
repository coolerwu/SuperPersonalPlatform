from pathlib import Path

import pytest

from app.services import knowledge_mcp


def _tools(root):
    return {tool.name: tool for tool in knowledge_mcp._build_tools(root)}


def _write(root, rel: str, text: str):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    return path


@pytest.mark.asyncio
async def test_list_shows_entries_and_skips_hidden(tmp_path):
    _write(tmp_path, "README.md", "# 说明")
    _write(tmp_path, "缠论/背驰.md", "x")
    _write(tmp_path, ".hidden.md", "x")
    (tmp_path / ".obsidian").mkdir()

    result = await _tools(tmp_path)["list"].handler({})
    text = result["content"][0]["text"]

    assert "README.md" in text
    assert "缠论/" in text
    assert ".hidden.md" not in text
    assert ".obsidian" not in text


@pytest.mark.asyncio
async def test_list_subdirectory(tmp_path):
    _write(tmp_path, "缠论/背驰.md", "x")

    result = await _tools(tmp_path)["list"].handler({"path": "缠论"})
    assert "背驰.md" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_list_rejects_traversal(tmp_path):
    result = await _tools(tmp_path)["list"].handler({"path": "../"})
    assert result["is_error"] is True


@pytest.mark.asyncio
async def test_list_empty_and_missing_root_return_message(tmp_path):
    empty = tmp_path / "kb"
    empty.mkdir()
    result = await _tools(empty)["list"].handler({})
    assert result.get("is_error") is not True
    assert "知识库目录为空" in result["content"][0]["text"]

    missing = await _tools(tmp_path / "missing")["list"].handler({})
    assert missing.get("is_error") is not True
    assert "知识库目录为空" in missing["content"][0]["text"]


@pytest.mark.asyncio
async def test_read_returns_line_numbers(tmp_path):
    _write(tmp_path, "notes/a.md", "第一行\n第二行\n")

    result = await _tools(tmp_path)["read"].handler({"path": "notes/a.md"})
    text = result["content"][0]["text"]

    assert "1\t第一行" in text
    assert "2\t第二行" in text


@pytest.mark.asyncio
async def test_read_rejects_traversal_symlink_and_missing(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", "utf-8")
    root = tmp_path / "kb"
    root.mkdir()
    (root / "a.md").write_text("x", "utf-8")
    (root / "link.md").symlink_to(outside)
    tools = _tools(root)

    for rel in ("../outside.txt", "link.md", "/etc/passwd", "missing.md", ""):
        result = await tools["read"].handler({"path": rel})
        assert result["is_error"] is True, rel


@pytest.mark.asyncio
async def test_read_on_empty_or_missing_library_returns_message(tmp_path):
    missing = await _tools(tmp_path / "missing")["read"].handler(
        {"path": "README.md"}
    )
    assert missing.get("is_error") is not True
    assert "知识库目录为空" in missing["content"][0]["text"]

    empty = tmp_path / "kb"
    empty.mkdir()
    result = await _tools(empty)["read"].handler({"path": "README.md"})
    assert result.get("is_error") is not True
    assert "知识库目录为空" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_search_on_existing_empty_library_returns_hint(tmp_path):
    root = tmp_path / "kb"
    root.mkdir()

    result = await _tools(root)["search"].handler({"query": "x"})
    assert result.get("is_error") is not True
    assert "知识库目录为空" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_search_and_list_skip_configured_exclude_dirs(tmp_path, monkeypatch):
    _write(tmp_path, "drafts/hidden.md", "needle")
    _write(tmp_path, "note.md", "needle")
    monkeypatch.setattr(knowledge_mcp, "_excluded_dirs", lambda: {"drafts"})
    tools = _tools(tmp_path)

    search = await tools["search"].handler({"query": "needle"})
    assert "drafts/" not in search["content"][0]["text"]
    assert "note.md:1:" in search["content"][0]["text"]

    listing = await tools["list"].handler({})
    assert "drafts/" not in listing["content"][0]["text"]
    assert "note.md" in listing["content"][0]["text"]


@pytest.mark.asyncio
async def test_absolute_paths_are_not_reinterpreted(tmp_path):
    _write(tmp_path, "etc/passwd.md", "x")

    result = await _tools(tmp_path)["read"].handler({"path": "/etc/passwd.md"})
    assert result["is_error"] is True


@pytest.mark.asyncio
async def test_read_rejects_non_note_files(tmp_path):
    (tmp_path / "image.png").write_bytes(b"x")

    result = await _tools(tmp_path)["read"].handler({"path": "image.png"})
    assert result["is_error"] is True


def test_allowed_tool_names_are_prefixed():
    assert knowledge_mcp.allowed_tool_names() == [
        "mcp__knowledge__manual",
        "mcp__knowledge__list",
        "mcp__knowledge__read",
        "mcp__knowledge__search",
        "mcp__knowledge__create",
        "mcp__knowledge__update",
    ]


@pytest.mark.asyncio
async def test_search_finds_hits_with_path_line_and_text(tmp_path):
    _write(tmp_path, "缠论/背驰.md", "无关\n日线背驰的判断\n")

    result = await _tools(tmp_path)["search"].handler({"query": "背驰"})
    text = result["content"][0]["text"]

    assert "缠论/背驰.md:2:" in text
    assert "日线背驰的判断" in text


@pytest.mark.asyncio
async def test_search_is_case_insensitive(tmp_path):
    _write(tmp_path, "a.md", "DeepSeek endpoint\n")

    result = await _tools(tmp_path)["search"].handler({"query": "deepseek"})
    assert "a.md:1:" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_search_zero_hits_and_missing_root_return_message(tmp_path):
    _write(tmp_path, "a.md", "hello")

    result = await _tools(tmp_path)["search"].handler({"query": "不存在"})
    assert result.get("is_error") is not True
    assert "没有找到匹配" in result["content"][0]["text"]

    missing = await _tools(tmp_path / "missing")["search"].handler({"query": "x"})
    assert missing.get("is_error") is not True
    assert "知识库目录为空" in missing["content"][0]["text"]


@pytest.mark.asyncio
async def test_search_skips_dotfiles_and_non_notes(tmp_path):
    _write(tmp_path, ".hidden.md", "needle")
    (tmp_path / "img.png").write_bytes(b"needle")
    _write(tmp_path, "note.md", "needle")

    result = await _tools(tmp_path)["search"].handler({"query": "needle"})
    text = result["content"][0]["text"]

    assert "note.md:1:" in text
    assert ".hidden.md" not in text
    assert "img.png" not in text


@pytest.mark.asyncio
async def test_search_caps_at_fifty_hits(tmp_path):
    _write(tmp_path, "many.md", "\n".join(f"needle {i}" for i in range(60)))

    result = await _tools(tmp_path)["search"].handler({"query": "needle"})
    text = result["content"][0]["text"]

    assert text.count("many.md:") == 50
    assert "上限" in text


@pytest.mark.asyncio
async def test_search_requires_a_query(tmp_path):
    result = await _tools(tmp_path)["search"].handler({"query": "  "})
    assert result["is_error"] is True


@pytest.mark.asyncio
async def test_create_writes_note_and_reports_local_save(tmp_path):
    result = await _tools(tmp_path)["create"].handler(
        {"path": "缠论/new.md", "content": "# 新笔记\n正文"}
    )
    text = result["content"][0]["text"]

    assert result.get("is_error") is not True
    assert "已新建 缠论/new.md" in text
    assert "本地镜像" in text
    assert "conflict-local" in text
    assert (tmp_path / "缠论" / "new.md").read_text("utf-8") == "# 新笔记\n正文"
    assert not list(tmp_path.rglob(".tmp-*"))


@pytest.mark.asyncio
async def test_create_refuses_existing_file(tmp_path):
    _write(tmp_path, "a.md", "x")

    result = await _tools(tmp_path)["create"].handler(
        {"path": "a.md", "content": "y"}
    )

    assert result["is_error"] is True
    assert "文件已存在" in result["content"][0]["text"]
    assert (tmp_path / "a.md").read_text("utf-8") == "x"


@pytest.mark.asyncio
async def test_create_rejects_bad_paths_and_suffixes(tmp_path):
    tools = _tools(tmp_path)

    for rel in ("../escape.md", "/abs.md", ".hidden/x.md", "image.png"):
        result = await tools["create"].handler({"path": rel, "content": "x"})
        assert result["is_error"] is True, rel


@pytest.mark.asyncio
async def test_create_rejects_symlinked_parent(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "kb"
    root.mkdir()
    (root / "linkdir").symlink_to(outside)

    result = await _tools(root)["create"].handler(
        {"path": "linkdir/x.md", "content": "x"}
    )

    assert result["is_error"] is True
    assert not (outside / "x.md").exists()


@pytest.mark.asyncio
async def test_create_rejects_missing_knowledge_root(tmp_path):
    result = await _tools(tmp_path / "missing")["create"].handler(
        {"path": "a.md", "content": "x"}
    )

    assert result["is_error"] is True
    assert not (tmp_path / "missing").exists()


@pytest.mark.asyncio
async def test_update_replaces_unique_fragment(tmp_path):
    _write(tmp_path, "a.md", "第一段\n错别字\n第三段\n")

    result = await _tools(tmp_path)["update"].handler(
        {"path": "a.md", "old_text": "错别字", "new_text": "正确字"}
    )

    assert result.get("is_error") is not True
    assert "已更新 a.md" in result["content"][0]["text"]
    assert (tmp_path / "a.md").read_text("utf-8") == "第一段\n正确字\n第三段\n"
    assert not list(tmp_path.rglob(".tmp-*"))


@pytest.mark.asyncio
async def test_update_rejects_non_unique_or_missing_fragment(tmp_path):
    _write(tmp_path, "a.md", "重复\n重复\n")
    tools = _tools(tmp_path)

    ambiguous = await tools["update"].handler(
        {"path": "a.md", "old_text": "重复", "new_text": "x"}
    )
    assert ambiguous["is_error"] is True
    assert "2 次" in ambiguous["content"][0]["text"]

    absent = await tools["update"].handler(
        {"path": "a.md", "old_text": "没有", "new_text": "x"}
    )
    assert absent["is_error"] is True
    assert "没有找到" in absent["content"][0]["text"]


@pytest.mark.asyncio
async def test_update_rejects_missing_file_and_empty_fragment(tmp_path):
    tools = _tools(tmp_path)

    missing = await tools["update"].handler(
        {"path": "missing.md", "old_text": "a", "new_text": "b"}
    )
    assert missing["is_error"] is True

    empty = await tools["update"].handler(
        {"path": "missing.md", "old_text": "", "new_text": "b"}
    )
    assert empty["is_error"] is True


@pytest.mark.asyncio
async def test_update_preserves_bom_crlf_and_mode(tmp_path):
    note = tmp_path / "a.md"
    note.write_bytes(b"\xef\xbb\xbfone\r\ntwo\r\n")
    note.chmod(0o604)

    result = await _tools(tmp_path)["update"].handler(
        {"path": "a.md", "old_text": "two", "new_text": "line1\nline2"}
    )

    assert result.get("is_error") is not True
    assert note.read_bytes() == b"\xef\xbb\xbfone\r\nline1\r\nline2\r\n"
    assert (note.stat().st_mode & 0o777) == 0o604


@pytest.mark.asyncio
async def test_update_rejects_non_utf8_notes(tmp_path):
    (tmp_path / "gbk.md").write_bytes("中文笔记".encode("gbk"))

    result = await _tools(tmp_path)["update"].handler(
        {"path": "gbk.md", "old_text": "中文", "new_text": "英文"}
    )

    assert result["is_error"] is True
    assert "UTF-8" in result["content"][0]["text"]


def test_build_server_uses_sdk():
    server = knowledge_mcp.build_server(Path("/nonexistent"))
    assert server["type"] == "sdk"
    assert server["name"] == "knowledge"


def test_tool_names_cover_all_tools(tmp_path):
    tools = knowledge_mcp._build_tools(tmp_path)
    assert [tool.name for tool in tools] == list(knowledge_mcp.TOOL_NAMES)
    assert "mcp__knowledge__manual" in knowledge_mcp.allowed_tool_names()


@pytest.mark.asyncio
async def test_manual_returns_workflow_without_touching_files(tmp_path):
    result = await _tools(tmp_path / "missing")["manual"].handler({})

    text = result["content"][0]["text"]
    assert "知识库使用手册" in text
    assert "## 首次使用顺序" in text
    assert "index.md" in text
    assert "没有删除、改名、移动" in text
    assert "is_error" not in result


def test_descriptions_point_to_manual():
    for description in (
        knowledge_mcp._LIST_DESCRIPTION,
        knowledge_mcp._SEARCH_DESCRIPTION,
        knowledge_mcp._CREATE_DESCRIPTION,
    ):
        assert "manual" in description
