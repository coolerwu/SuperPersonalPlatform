import base64
import json
import os
from pathlib import Path

import pytest

from app.services import knowledge_mcp
from app.services.knowledge_notes import KnowledgeNotesEmpty, NoteEntry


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
async def test_read_rejects_unsupported_image_suffixes(tmp_path):
    (tmp_path / "image.svg").write_bytes(b"<svg/>")

    result = await _tools(tmp_path)["read"].handler({"path": "image.svg"})
    assert result["is_error"] is True


def test_allowed_tool_names_are_prefixed():
    assert knowledge_mcp.allowed_tool_names() == [
        f"mcp__knowledge__{name}" for name in knowledge_mcp.TOOL_NAMES
    ]
    assert len(knowledge_mcp.TOOL_NAMES) == 16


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

    missing_new = await tools["update"].handler(
        {"path": "missing.md", "old_text": "a"}
    )
    assert missing_new["is_error"] is True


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
    assert server["timeout"] == knowledge_mcp.TOOL_TIMEOUT_MS
    assert server["disableAutoBackground"] is True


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
    assert "唯一的约定与索引文件" in text
    assert "没有 index.md 时" in text
    assert "没有约定时放根目录" in text
    assert "YYYY-MM-DD-标题.md" in text
    assert "README.md" not in text
    assert "没有目录删除" in text
    assert "remove_attachment" in text
    assert "is_error" not in result


def test_descriptions_point_to_manual():
    for description in (
        knowledge_mcp._LIST_DESCRIPTION,
        knowledge_mcp._SEARCH_DESCRIPTION,
        knowledge_mcp._CREATE_DESCRIPTION,
    ):
        assert "manual" in description


def test_create_description_points_to_index():
    assert "index.md" in knowledge_mcp._CREATE_DESCRIPTION
    assert "README" not in knowledge_mcp._CREATE_DESCRIPTION


@pytest.mark.asyncio
async def test_manual_index_workflow_creates_skeleton_note_and_entry(tmp_path):
    tools = _tools(tmp_path)
    manual = await tools["manual"].handler({})
    assert "index.md" in manual["content"][0]["text"]

    created = await tools["create"].handler(
        {
            "path": "index.md",
            "content": "# 知识库索引\n\n## 约定\n\n## 索引\n",
        }
    )
    assert created.get("is_error") is not True

    note = await tools["create"].handler(
        {"path": "我的笔记.md", "content": "# 我的笔记\n\n正文\n"}
    )
    assert note.get("is_error") is not True

    updated = await tools["update"].handler(
        {
            "path": "index.md",
            "old_text": "## 索引\n",
            "new_text": "## 索引\n\n- [[我的笔记]]\n",
        }
    )
    assert updated.get("is_error") is not True
    assert "- [[我的笔记]]" in (tmp_path / "index.md").read_text("utf-8")


def test_manual_lists_every_tool():
    for name in knowledge_mcp.TOOL_NAMES:
        assert f"{name}(" in knowledge_mcp.MANUAL_TEXT


@pytest.mark.asyncio
async def test_read_offset_and_limit_return_requested_lines(tmp_path):
    _write(tmp_path, "a.md", "一\n二\n三\n四\n五\n")
    tools = _tools(tmp_path)

    result = await tools["read"].handler({"path": "a.md", "offset": 2, "limit": 2})
    text = result["content"][0]["text"]
    assert "2\t二" in text
    assert "3\t三" in text
    assert "1\t一" not in text
    assert "4\t四" not in text
    assert "共 5 行" in text

    beyond = await tools["read"].handler({"path": "a.md", "offset": 99})
    assert beyond.get("is_error") is not True
    assert "没有更多内容" in beyond["content"][0]["text"]
    zero = await tools["read"].handler({"path": "a.md", "offset": 0})
    assert zero["is_error"] is True


@pytest.mark.asyncio
async def test_list_reports_size_mtime_and_sorts_files(tmp_path):
    older = _write(tmp_path, "b.md", "123")
    newer = _write(tmp_path, "a.md", "12345")
    os.utime(older, (1_600_000_000, 1_600_000_000))
    os.utime(newer, (1_700_000_000, 1_700_000_000))
    (tmp_path / "dir").mkdir()
    tools = _tools(tmp_path)

    text = (
        await tools["list"].handler({"sort": "mtime", "order": "asc"})
    )["content"][0]["text"]
    lines = text.splitlines()
    assert lines[0] == "dir/"
    assert lines[1].startswith("b.md\t3 B\t")
    assert lines[2].startswith("a.md\t5 B\t")
    assert "T" in lines[1]

    desc = (
        await tools["list"].handler({"sort": "mtime", "order": "desc"})
    )["content"][0]["text"]
    assert desc.splitlines()[1].startswith("a.md")

    by_name = (await tools["list"].handler({}))["content"][0]["text"]
    assert by_name.splitlines()[1].startswith("a.md")

    invalid = await tools["list"].handler({"sort": "size"})
    assert invalid["is_error"] is True


@pytest.mark.asyncio
async def test_search_regex_and_directory_scope(tmp_path):
    _write(tmp_path, "缠论/背驰.md", "日线背驰\n盘整背驰\n")
    _write(tmp_path, "杂记.md", "背驰\n")
    tools = _tools(tmp_path)

    scoped = await tools["search"].handler({"query": "背驰", "path": "缠论"})
    text = scoped["content"][0]["text"]
    assert "缠论/背驰.md" in text
    assert "杂记.md" not in text

    regex = await tools["search"].handler({"query": r"^盘整", "regex": True})
    text = regex["content"][0]["text"]
    assert "缠论/背驰.md:2:" in text
    assert "缠论/背驰.md:1:" not in text

    bad = await tools["search"].handler({"query": "(", "regex": True})
    assert bad["is_error"] is True

    missing_scope = await tools["search"].handler({"query": "x", "path": "none"})
    assert missing_scope["is_error"] is True


@pytest.mark.asyncio
async def test_glob_matches_notes_by_pattern(tmp_path):
    _write(tmp_path, "缠论/a.md", "x")
    _write(tmp_path, "缠论/sub/b.md", "x")
    _write(tmp_path, "top.txt", "x")
    (tmp_path / "img.png").write_bytes(b"x")
    tools = _tools(tmp_path)

    flat = (await tools["glob"].handler({"pattern": "缠论/*.md"}))["content"][0]["text"]
    assert "缠论/a.md" in flat
    assert "缠论/sub/b.md" not in flat

    deep = (await tools["glob"].handler({"pattern": "**/*.md"}))["content"][0]["text"]
    assert "缠论/a.md" in deep
    assert "缠论/sub/b.md" in deep

    txt = (await tools["glob"].handler({"pattern": "*.txt"}))["content"][0]["text"]
    assert "top.txt" in txt

    scoped = (
        await tools["glob"].handler({"pattern": "*.md", "path": "缠论"})
    )["content"][0]["text"]
    assert "缠论/a.md" in scoped

    escape = await tools["glob"].handler({"pattern": "../*.md"})
    assert escape["is_error"] is True

    empty = await tools["glob"].handler({"pattern": "没有/*.md"})
    assert empty.get("is_error") is not True
    assert "没有匹配" in empty["content"][0]["text"]


@pytest.mark.asyncio
async def test_move_renames_moves_and_never_overwrites(tmp_path):
    _write(tmp_path, "a.md", "内容")
    _write(tmp_path, "b.md", "b")
    _write(tmp_path, "dest/exists.md", "x")
    tools = _tools(tmp_path)

    renamed = await tools["move"].handler({"path": "a.md", "new_path": "renamed.md"})
    assert renamed.get("is_error") is not True
    assert (tmp_path / "renamed.md").read_text("utf-8") == "内容"
    assert not (tmp_path / "a.md").exists()

    moved = await tools["move"].handler(
        {"path": "renamed.md", "new_path": "深/层/note.md"}
    )
    assert moved.get("is_error") is not True
    assert (tmp_path / "深" / "层" / "note.md").read_text("utf-8") == "内容"

    clash = await tools["move"].handler(
        {"path": "b.md", "new_path": "dest/exists.md"}
    )
    assert clash["is_error"] is True
    assert (tmp_path / "b.md").read_text("utf-8") == "b"

    missing = await tools["move"].handler({"path": "none.md", "new_path": "x.md"})
    assert missing["is_error"] is True
    assert not (tmp_path / "x.md").exists()

    directory = await tools["move"].handler({"path": "dest", "new_path": "d.md"})
    assert directory["is_error"] is True


@pytest.mark.asyncio
async def test_append_adds_text_and_separates_lines(tmp_path):
    note = _write(tmp_path, "a.md", "第一行")
    tools = _tools(tmp_path)

    result = await tools["append"].handler({"path": "a.md", "content": "第二行\n"})
    assert result.get("is_error") is not True
    assert note.read_bytes() == "第一行\n第二行\n".encode("utf-8")

    missing = await tools["append"].handler({"path": "new.md", "content": "x"})
    assert missing["is_error"] is True
    assert not (tmp_path / "new.md").exists()

    (tmp_path / "gbk.md").write_bytes("中文".encode("gbk"))
    bad = await tools["append"].handler({"path": "gbk.md", "content": "x"})
    assert bad["is_error"] is True


@pytest.mark.asyncio
async def test_append_preserves_crlf(tmp_path):
    note = tmp_path / "a.md"
    note.write_bytes(b"one\r\ntwo\r\n")

    result = await _tools(tmp_path)["append"].handler(
        {"path": "a.md", "content": "three\n"}
    )

    assert result.get("is_error") is not True
    assert note.read_bytes() == b"one\r\ntwo\r\nthree\r\n"


@pytest.mark.asyncio
async def test_copy_preserves_bytes_and_refuses_overwrite(tmp_path):
    source = _write(tmp_path, "a.md", "原文")
    source.write_bytes(b"\xef\xbb\xbfone\r\n")
    tools = _tools(tmp_path)

    result = await tools["copy"].handler({"path": "a.md", "new_path": "副本/a.md"})
    assert result.get("is_error") is not True
    assert (tmp_path / "副本" / "a.md").read_bytes() == b"\xef\xbb\xbfone\r\n"

    clash = await tools["copy"].handler({"path": "a.md", "new_path": "副本/a.md"})
    assert clash["is_error"] is True

    missing = await tools["copy"].handler({"path": "none.md", "new_path": "b.md"})
    assert missing["is_error"] is True


@pytest.mark.asyncio
async def test_random_returns_path_title_and_preview(tmp_path, monkeypatch):
    async def fake_random(exclude):
        assert exclude is None
        content = "\n".join(f"行{i}" for i in range(25))
        return NoteEntry(path="缠论/背驰.md", title="背驰", size=10), content, {}

    monkeypatch.setattr(knowledge_mcp, "draw_random_note", fake_random)
    result = await _tools(tmp_path)["random"].handler({})
    text = result["content"][0]["text"]
    assert "缠论/背驰.md\t背驰" in text
    assert "行0" in text
    assert "行19" in text
    assert "行20" not in text
    assert "共 25 行" in text

    async def empty_random(exclude):
        raise KnowledgeNotesEmpty()

    monkeypatch.setattr(knowledge_mcp, "draw_random_note", empty_random)
    empty = await _tools(tmp_path)["random"].handler({})
    assert empty.get("is_error") is not True
    assert "还没有笔记" in empty["content"][0]["text"]


@pytest.mark.asyncio
async def test_find_filters_frontmatter_tags_and_aliases(tmp_path):
    _write(
        tmp_path,
        "a.md",
        "---\ntags: [缠论, 交易]\naliases: 背驰, divergence\n---\n# 背驰\n",
    )
    _write(tmp_path, "b.md", "---\ntags:\n  - 缠论\n---\n# 盘整\n")
    _write(tmp_path, "c.md", "# 没有 frontmatter\n")
    _write(tmp_path, "bad.md", "---\ntags: [unclosed\n---\n")
    tools = _tools(tmp_path)

    by_tag = await tools["find"].handler({"tags": "缠论"})
    text = by_tag["content"][0]["text"]
    assert "a.md" in text
    assert "b.md" in text
    assert "c.md" not in text
    assert "背驰" in text

    both = await tools["find"].handler({"tags": "缠论,交易"})
    assert "a.md" in both["content"][0]["text"]
    assert "b.md" not in both["content"][0]["text"]

    alias = await tools["find"].handler({"aliases": "DIVERGENCE"})
    assert "a.md" in alias["content"][0]["text"]

    none = await tools["find"].handler({"tags": "不存在"})
    assert "没有匹配" in none["content"][0]["text"]

    empty = await tools["find"].handler({})
    assert empty["is_error"] is True

    missing_scope = await tools["find"].handler({"tags": "缠论", "path": "missing"})
    assert missing_scope["is_error"] is True


@pytest.mark.asyncio
async def test_status_reports_runtime_and_unavailable(tmp_path):
    class Runtime:
        def status(self):
            return {
                "enabled": True,
                "configured": True,
                "blocked": False,
                "syncing": False,
                "retry_at": None,
                "interval_seconds": 60,
                "last_sync_at": "2026-12-10T00:00:00+00:00",
                "last_error": "上次失败",
                "last_result": {
                    "downloaded": 1,
                    "uploaded": 2,
                    "conflicts": 0,
                    "removed_local": 0,
                    "removed_remote": 0,
                    "skipped": 0,
                    "errors": 0,
                },
            }

    tools = {
        tool.name: tool
        for tool in knowledge_mcp._build_tools(tmp_path, Runtime())
    }
    text = (await tools["status"].handler({}))["content"][0]["text"]
    assert "启用：是" in text
    assert "上次同步：2026-12-10T00:00:00+00:00" in text
    assert "上次错误：上次失败" in text
    assert "下载：1" in text
    assert "上传：2" in text

    unavailable = (await _tools(tmp_path)["status"].handler({}))["content"][0]["text"]
    assert "不可用" in unavailable


@pytest.mark.asyncio
async def test_remove_reports_referenced_attachments_without_deleting(tmp_path):
    (tmp_path / "attachments").mkdir()
    (tmp_path / "attachments" / "photo.jpg").write_bytes(b"x")
    (tmp_path / "img.png").write_bytes(b"x")
    _write(
        tmp_path,
        "a.md",
        "![[img.png]]\n![](attachments/photo.jpg)\n![[img.png|200]]\n",
    )

    result = await _tools(tmp_path)["remove"].handler({"path": "a.md"})
    text = result["content"][0]["text"]

    assert result.get("is_error") is not True
    assert not (tmp_path / "a.md").exists()
    assert (tmp_path / "img.png").exists()
    assert (tmp_path / "attachments" / "photo.jpg").exists()
    assert text.count("img.png") == 1
    assert "attachments/photo.jpg" in text
    assert "两轮" in text


@pytest.mark.asyncio
async def test_remove_without_attachments_and_rejects_bad_paths(tmp_path):
    _write(tmp_path, "plain.md", "正文")
    (tmp_path / "dir").mkdir()
    tools = _tools(tmp_path)

    text = (await tools["remove"].handler({"path": "plain.md"}))["content"][0]["text"]
    assert "没有发现附件引用" in text

    for rel in ("dir", "missing.md", "../x.md"):
        result = await tools["remove"].handler({"path": rel})
        assert result["is_error"] is True, rel


@pytest.mark.asyncio
async def test_remove_attachment_deletes_one_non_note_file(tmp_path):
    (tmp_path / "img.png").write_bytes(b"x")
    _write(tmp_path, "a.md", "x")
    (tmp_path / "dir").mkdir()
    tools = _tools(tmp_path)

    result = await tools["remove_attachment"].handler({"path": "img.png"})
    assert result.get("is_error") is not True
    assert not (tmp_path / "img.png").exists()

    for rel in ("a.md", "dir", "missing.png", "../x.png", ""):
        refused = await tools["remove_attachment"].handler({"path": rel})
        assert refused["is_error"] is True, rel


@pytest.mark.asyncio
async def test_remove_attachment_rejects_symlinks(tmp_path):
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"x")
    root = tmp_path / "kb"
    root.mkdir()
    (root / "link.png").symlink_to(outside)

    result = await _tools(root)["remove_attachment"].handler({"path": "link.png"})

    assert result["is_error"] is True
    assert outside.exists()


@pytest.mark.asyncio
async def test_move_many_dry_run_then_executes(tmp_path):
    _write(tmp_path, "a.md", "a")
    _write(tmp_path, "b.md", "b")
    (tmp_path / "dest").mkdir()
    tools = _tools(tmp_path)

    preview = await tools["move_many"].handler(
        {"paths": ["a.md", "b.md"], "target_dir": "dest"}
    )
    text = preview["content"][0]["text"]
    assert preview.get("is_error") is not True
    assert "预演" in text
    assert "a.md → dest/a.md" in text
    assert (tmp_path / "a.md").exists()
    assert (tmp_path / "b.md").exists()

    executed = await tools["move_many"].handler(
        {"paths": ["a.md", "b.md"], "target_dir": "dest", "dry_run": False}
    )
    assert executed.get("is_error") is not True
    assert (tmp_path / "dest" / "a.md").read_text("utf-8") == "a"
    assert (tmp_path / "dest" / "b.md").read_text("utf-8") == "b"
    assert not (tmp_path / "a.md").exists()


@pytest.mark.asyncio
async def test_move_many_refuses_duplicates_conflicts_and_oversize(tmp_path):
    _write(tmp_path, "a.md", "a")
    _write(tmp_path, "sub/a.md", "a")
    _write(tmp_path, "b.md", "b")
    _write(tmp_path, "dest/b.md", "b")
    (tmp_path / "dest").mkdir(exist_ok=True)
    tools = _tools(tmp_path)

    duplicate = await tools["move_many"].handler(
        {"paths": ["a.md", "sub/a.md"], "target_dir": "dest"}
    )
    assert duplicate["is_error"] is True
    assert "同名" in duplicate["content"][0]["text"]

    conflict = await tools["move_many"].handler(
        {"paths": ["b.md"], "target_dir": "dest"}
    )
    assert conflict["is_error"] is True
    assert "已存在" in conflict["content"][0]["text"]
    assert (tmp_path / "b.md").exists()

    missing_dir = await tools["move_many"].handler(
        {"paths": ["a.md"], "target_dir": "nope"}
    )
    assert missing_dir["is_error"] is True

    too_many = await tools["move_many"].handler(
        {"paths": [f"n{i}.md" for i in range(51)], "target_dir": "dest"}
    )
    assert too_many["is_error"] is True


@pytest.mark.asyncio
async def test_move_many_refuses_batch_that_would_trip_sync_guard(
    tmp_path, monkeypatch
):
    for index in range(20):
        _write(tmp_path, f"n{index:02d}.md", "x")
    (tmp_path / "dest").mkdir()
    paths = [f"n{index:02d}.md" for index in range(20)]
    tools = _tools(tmp_path)

    monkeypatch.setattr(knowledge_mcp, "_tracked_file_count", lambda *_args: 30)
    refused = await tools["move_many"].handler(
        {"paths": paths, "target_dir": "dest"}
    )
    assert refused["is_error"] is True
    assert "批量删除保护" in refused["content"][0]["text"]
    assert (tmp_path / "n00.md").exists()

    monkeypatch.setattr(knowledge_mcp, "_tracked_file_count", lambda *_args: 100)
    allowed = await tools["move_many"].handler(
        {"paths": paths, "target_dir": "dest"}
    )
    assert allowed.get("is_error") is not True
    assert "预演" in allowed["content"][0]["text"]


@pytest.mark.asyncio
async def test_move_many_uses_runtime_state_path(tmp_path):
    state_path = tmp_path / "state.json"
    tracked = {f"n{index:02d}.md": {} for index in range(30)}
    state_path.write_text(json.dumps({"files": tracked}), "utf-8")
    for index in range(20):
        _write(tmp_path, f"n{index:02d}.md", "x")
    (tmp_path / "dest").mkdir()

    class Runtime:
        pass

    runtime = Runtime()
    runtime.state_path = state_path
    tools = {
        tool.name: tool
        for tool in knowledge_mcp._build_tools(tmp_path, runtime)
    }

    result = await tools["move_many"].handler(
        {
            "paths": [f"n{index:02d}.md" for index in range(20)],
            "target_dir": "dest",
        }
    )

    assert result["is_error"] is True
    assert "批量删除保护" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_glob_skips_symlinked_directories(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    _write(tmp_path, "real/a.md", "x")
    (tmp_path / "linkdir").symlink_to(real)

    result = await _tools(tmp_path)["glob"].handler({"pattern": "linkdir/*.md"})

    assert result.get("is_error") is not True
    assert "没有匹配" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_write_tools_reject_symlink_sources(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("secret", "utf-8")
    root = tmp_path / "kb"
    root.mkdir()
    (root / "link.md").symlink_to(outside)
    tools = _tools(root)

    moved = await tools["move"].handler({"path": "link.md", "new_path": "x.md"})
    copied = await tools["copy"].handler({"path": "link.md", "new_path": "y.md"})
    removed = await tools["remove"].handler({"path": "link.md"})

    assert moved["is_error"] is True
    assert copied["is_error"] is True
    assert removed["is_error"] is True
    assert outside.exists()


@pytest.mark.asyncio
async def test_read_returns_image_content_block(tmp_path):
    data = b"\x89PNG\r\n\x1a\nfake"
    (tmp_path / "图片.png").write_bytes(data)

    result = await _tools(tmp_path)["read"].handler({"path": "图片.png"})
    assert result.get("is_error") is not True
    block = result["content"][0]
    assert block["type"] == "image"
    assert block["mimeType"] == "image/png"
    assert base64.b64decode(block["data"]) == data

    conflict = await _tools(tmp_path)["read"].handler(
        {"path": "图片.png", "offset": 1}
    )
    assert conflict["is_error"] is True

    (tmp_path / "big.jpg").write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    too_big = await _tools(tmp_path)["read"].handler({"path": "big.jpg"})
    assert too_big["is_error"] is True
    assert "5 MB" in too_big["content"][0]["text"]

    missing = await _tools(tmp_path)["read"].handler({"path": "missing.png"})
    assert missing["is_error"] is True
