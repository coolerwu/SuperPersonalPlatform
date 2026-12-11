"""Bash sandbox capability detection for the Claude Code CLI.

The platform runs every Agent's Bash inside the CLI's OS sandbox. That sandbox
needs two things: a host that can back it (seatbelt on macOS, bubblewrap and
socat on Linux) and a CLI that understands ``sandbox.filesystem``. Both are
checked here so the runner can fail closed instead of running commands
unsandboxed, and so the status page can explain a failing Bash.
"""

from __future__ import annotations

import functools
import logging
import re
import shutil
import subprocess
import sys

from app.services import sdk_bridge

logger = logging.getLogger(__name__)

# The earliest CLI known to support ``sandbox.filesystem`` with the path
# semantics the fence relies on (both denyRead and denyWrite).
MIN_CLI_VERSION = (2, 1, 149)
_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def available() -> bool:
    """Whether this host can back the CLI's Bash sandbox."""
    if sys.platform == "darwin":
        return True
    if sys.platform.startswith("linux"):
        return (
            shutil.which("bwrap") is not None
            and shutil.which("socat") is not None
        )
    return False


@functools.lru_cache(maxsize=1)
def cli_version() -> str:
    """The bundled Claude Code CLI version, or an empty string if unknown."""
    path = sdk_bridge.cli_path()
    if not path:
        return ""
    try:
        proc = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        logger.warning("cannot read Claude CLI version", exc_info=True)
        return ""
    match = _VERSION_RE.search(f"{proc.stdout}\n{proc.stderr}")
    return match.group(0) if match else ""


def cli_supports_sandbox() -> bool:
    version = cli_version()
    if not version:
        return False
    parts = tuple(int(part) for part in version.split("."))
    return parts >= MIN_CLI_VERSION


def status() -> dict[str, object]:
    version = cli_version()
    deps = available()
    supported = cli_supports_sandbox()
    minimum = ".".join(str(part) for part in MIN_CLI_VERSION)
    if not deps:
        reason = "宿主机缺少 Bash 沙箱依赖：Linux 需要 bubblewrap 与 socat"
    elif not supported:
        reason = f"Claude CLI {version or '版本未知'} 低于最低要求 {minimum}"
    else:
        reason = ""
    return {
        "available": deps,
        "cli_version": version,
        "supported": supported,
        "minimum_cli_version": minimum,
        "reason": reason,
    }
