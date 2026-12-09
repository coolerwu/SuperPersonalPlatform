"""Knowledge-base file serving and Obsidian image-embed resolution."""

from __future__ import annotations

import os
import re
import time
import unicodedata
from pathlib import Path

from app.config import settings

IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif"})
ATTACHMENT_TTL_SECONDS = 60.0

# Obsidian embeds such as ``![[file-1.png|294]]``.
EMBED_PATTERN = re.compile(r"!\[\[([^\[\]\n]+)\]\]")

_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
}


def media_type_for(path: Path) -> str:
    return _MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")


def clean_relative(
    rel_path: str, *, allow_hidden: bool = True, allow_root: bool = False
) -> str | None:
    """Sanitize a root-relative path; ``None`` when it cannot be trusted."""
    value = unicodedata.normalize("NFC", str(rel_path or "").strip())
    if not value:
        return "" if allow_root else None
    if "\x00" in value or "\\" in value:
        return None
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    if not allow_hidden and any(part.startswith(".") for part in parts):
        return None
    if parts[0].endswith(":"):
        return None
    return value


def confine_file(root: Path, value: str, suffixes: frozenset[str]) -> Path | None:
    """Resolve a sanitized relative path to an existing file confined to ``root``."""
    root = root.resolve()
    raw = root / value
    # Same rule as the workspace files route: no symlink at the final component.
    if raw.is_symlink():
        return None
    try:
        candidate = raw.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    if candidate.suffix.lower() not in suffixes:
        return None
    return candidate


def resolve_relative_file(
    root: Path, rel_path: str, suffixes: frozenset[str]
) -> Path | None:
    """Resolve a root-relative file path confined to ``root``; ``None`` when unsafe."""
    value = clean_relative(rel_path)
    if value is None:
        return None
    return confine_file(root, value, suffixes)


def resolve_knowledge_file(root: Path, rel_path: str) -> Path | None:
    """Resolve a knowledge-relative image path; ``None`` when it cannot be served."""
    return resolve_relative_file(root, rel_path, IMAGE_SUFFIXES)


def scan_attachments(root: Path) -> dict[str, list[str]]:
    """Index image files under root by lower-cased file name (Obsidian is case-insensitive)."""
    index: dict[str, list[str]] = {}
    if not root.is_dir():
        return index
    root = root.resolve()
    excluded = {
        part.strip() for part in settings.kb_exclude_dirs.split(",") if part.strip()
    }
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(".") and name not in excluded
        )
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            target = Path(dirpath) / name
            if target.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            try:
                if target.is_symlink() or not target.is_file():
                    continue
            except OSError:
                continue
            index.setdefault(name.lower(), []).append(
                target.relative_to(root).as_posix()
            )
    return index


_index_root: Path | None = None
_index: dict[str, list[str]] = {}
_index_at = 0.0


def reset_attachment_index() -> None:
    """Clear the module-level attachment index cache (test hook)."""
    global _index_root, _index, _index_at
    _index_root = None
    _index = {}
    _index_at = 0.0


def attachment_index(
    root: Path, *, ttl: float = ATTACHMENT_TTL_SECONDS
) -> dict[str, list[str]]:
    """Return the cached attachment index, rescanning when stale."""
    global _index_root, _index, _index_at
    if not root.is_dir():
        return {}
    if _index_root == root and time.monotonic() - _index_at < ttl:
        return dict(_index)
    index = scan_attachments(root)
    _index_root = root
    _index = index
    _index_at = time.monotonic()
    return dict(index)


def _resolve_token(
    root: Path,
    token: str,
    index: dict[str, list[str]],
    note_dir: str,
    theme_attachments: str,
) -> str | None:
    if "/" in token:
        target = resolve_knowledge_file(root, token)
        if target is None:
            return None
        return target.relative_to(root.resolve()).as_posix()
    candidates = index.get(token.lower()) or []
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    preferred = [f"{theme_attachments}/{token}"]
    if note_dir:
        preferred.append(f"{note_dir}/{token}")
    for wanted in preferred:
        for candidate in candidates:
            if candidate.lower() == wanted.lower():
                return candidate
    return None


def resolve_note_embeds(
    root: Path, content: str, note_rel_path: str, note_title: str
) -> dict[str, str]:
    """Map each resolvable ``![[target]]`` in the note to a knowledge-relative path."""
    tokens: list[str] = []
    for match in EMBED_PATTERN.finditer(content):
        target = match.group(1).split("|", 1)[0].strip()
        if target and target not in tokens:
            tokens.append(target)
    if not tokens:
        return {}
    index = attachment_index(root)
    note_dir = note_rel_path.rsplit("/", 1)[0] if "/" in note_rel_path else ""
    theme_attachments = f"99附件/{note_title.strip()}"
    resolved: dict[str, str] = {}
    for token in tokens:
        rel = _resolve_token(root, token, index, note_dir, theme_attachments)
        if rel is not None:
            resolved[token] = rel
    return resolved
