"""Source tree media tools must not leak into a package or explicit install."""
import sys
from types import SimpleNamespace

import pytest

from twobyteasr import runtime_paths
from twobyteasr.system import platform_media


@pytest.mark.parametrize("name", ["ffmpeg", "ffprobe"])
def test_source_tool_resolution(tmp_path, monkeypatch, name):
    tree = tmp_path / "sources" / "worktree"
    tree.mkdir(parents=True)
    monkeypatch.setattr(platform_media, "__file__", str(tree / "twobyteasr/system/platform_media.py"))
    monkeypatch.setattr(runtime_paths, "get_runtime_paths", lambda: SimpleNamespace(install_root=tree))
    shared = platform_media.ffmpeg_tool(name, root=tmp_path)
    shared.parent.mkdir(parents=True)
    shared.touch()
    local = platform_media.ffmpeg_tool(name, root=tree)
    assert platform_media.ffmpeg_tool(name) == local
    (tree.parent / "CURRENT.json").touch()
    assert platform_media.ffmpeg_tool(name) == shared
    assert platform_media.ffmpeg_tool(name, root=tree) == local
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert platform_media.ffmpeg_tool(name) == local
    monkeypatch.setattr(sys, "frozen", False)
    local.parent.mkdir(parents=True)
    local.touch()
    assert platform_media.ffmpeg_tool(name) == local


@pytest.mark.parametrize("name", ["ffmpeg", "ffprobe"])
def test_registered_development_worktree_uses_shared_tools(tmp_path, monkeypatch, name):
    tree = tmp_path / "worktrees" / "production"
    entry = tmp_path / "repositories" / "2ByteASR.git" / "worktrees" / "production"
    tree.mkdir(parents=True)
    entry.mkdir(parents=True)
    monkeypatch.setattr(platform_media, "__file__", str(tree / "twobyteasr/system/platform_media.py"))
    monkeypatch.setattr(runtime_paths, "get_runtime_paths", lambda: SimpleNamespace(install_root=tree))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    shared = platform_media.ffmpeg_tool(name, root=tmp_path)
    shared.parent.mkdir(parents=True)
    shared.touch()
    local = platform_media.ffmpeg_tool(name, root=tree)
    marker = tree / ".git"
    assert platform_media.ffmpeg_tool(name) == local
    marker.write_text(f"gitdir: {entry.as_posix()}\n", encoding="utf-8")
    (entry / "gitdir").write_text(str(tree.parent / "other" / ".git"), encoding="utf-8")
    assert platform_media.ffmpeg_tool(name) == local
    (entry / "gitdir").write_text(marker.as_posix() + "\n", encoding="utf-8")
    assert platform_media.ffmpeg_tool(name) == shared
    assert platform_media.ffmpeg_tool(name, root=tree) == local
    monkeypatch.setattr(sys, "frozen", True)
    assert platform_media.ffmpeg_tool(name) == local
    monkeypatch.setattr(sys, "frozen", False)
    local.parent.mkdir(parents=True)
    local.touch()
    assert platform_media.ffmpeg_tool(name) == local
