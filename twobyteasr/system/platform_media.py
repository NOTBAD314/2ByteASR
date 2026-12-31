# SPDX-License-Identifier: GPL-3.0-only
"""Names and installed paths of native media executables, never libmpv."""
from __future__ import annotations
import os
import sys
from pathlib import Path


def executable_name(name: str, *, windows: bool | None = None) -> str:
    return name + (".exe" if (os.name == "nt" if windows is None else windows) else "")


def _shares_checkout_tools(root: Path) -> bool:
    if root.parent.name == "sources":
        return (root.parent / "CURRENT.json").is_file()
    if root.parent.name != "worktrees":
        return False
    # Restored development trees use a separate bare repository. Require
    # both sides of the local Git registration before using sibling tools.
    registry = root.parents[1] / "repositories" / "2ByteASR.git" / "worktrees"
    marker = root / ".git"
    try:
        prefix, _, target = marker.read_text(encoding="utf-8").strip().partition(": ")
        entry = Path(target)
        return (prefix == "gitdir" and entry.parent == registry
                and Path((entry / "gitdir").read_text(encoding="utf-8").strip()) == marker)
    except (OSError, ValueError):
        return False


def ffmpeg_tool(name: str = "ffmpeg", *, root: Path | None = None) -> Path:
    if name not in {"ffmpeg", "ffprobe"}:
        raise ValueError("Unsupported media tool: " + name)
    relative = Path("tools") / "ffmpeg" / "bin" / executable_name(name)
    if root is None:
        from ..runtime_paths import get_runtime_paths
        root = Path(get_runtime_paths().install_root)
        # Never search PATH, another install or a packaged application's parent.
        if (not getattr(sys, "frozen", False) and root == Path(__file__).resolve().parents[2]
                and not (root / relative).is_file() and _shares_checkout_tools(root)):
            shared = root.parents[1] / relative
            if shared.is_file():
                return shared
    return Path(root) / relative
