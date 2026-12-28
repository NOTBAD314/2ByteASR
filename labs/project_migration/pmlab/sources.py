"""Historical source trees: taken from git tags of this repository, or named by the caller.

Every tree is an exact ``git archive`` of its tag. The only thing added is ``assets/fonts``: the two bundled
Source Han faces are not in the tags (the release build downloads them), and a style cannot be normalised without
their identity. ``fonts.py`` writes files that hold that identity and no glyphs.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

LAB = Path(__file__).resolve().parents[1]
REPOSITORY = LAB.parents[1]
CACHE = Path(os.environ.get("PMLAB_CACHE") or LAB / ".cache")
_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
# What a tree needs to read and write projects. Models, renderer and pictures stay behind.
_WANTED = ("twobyteasr", "subtitle_core.py", "moss_firered_pipeline.py", "lexicons", "game_profiles.json",
           "2byteasr_version.json", "glossary.txt")


@dataclass(frozen=True)
class Source:
    name: str
    root: Path
    commit: str = ""
    adapter: str = ""                       # module file that drives a source with another way in, or ""
    env: dict = field(default_factory=dict, hash=False, compare=False)

    @property
    def order(self):
        match = _TAG.match(self.name)
        return tuple(map(int, match.groups())) if match else (99, 0, 0)


def _git(*args, binary=False):
    done = subprocess.run(("git", "-C", str(REPOSITORY), *args), capture_output=True, check=True)
    return done.stdout if binary else done.stdout.decode("utf-8")


def tags() -> list[str]:
    """Every release tag that has a Studio project format (v0.1.5 has none), oldest first."""
    found = [name for name in _git("tag").split() if _TAG.match(name) and name != "v0.1.5"]
    if not found:
        raise SystemExit("這個倉庫沒有版本標籤。請先執行：git fetch --filter=blob:none origin 'refs/tags/*:refs/tags/*'")
    return sorted(found, key=lambda name: tuple(map(int, _TAG.match(name).groups())))


def one_per_minor(names) -> list[str]:
    """The last patch of every minor line: 0.6, 0.7, 0.8 ..."""
    last = {}
    for name in names:
        last[_TAG.match(name).groups()[:2]] = name
    return list(last.values())


def _unpack(archive, root):
    """Extract inside ``root`` only. Python 3.10.11, the last 3.10 with a Windows installer, has no filters yet."""
    if hasattr(tarfile, "data_filter"):
        return archive.extractall(root, filter="data")
    inside = root.resolve()
    for member in archive.getmembers():
        if not (member.isfile() or member.isdir()) or not (inside / member.name).resolve().is_relative_to(inside):
            raise SystemExit(f"版本封存檔裡有不該出現的項目，沒有解開：{member.name}")
    archive.extractall(root)


def checkout(tag: str) -> Source:
    commit = _git("rev-list", "-n", "1", tag).strip()
    root = CACHE / "sources" / f"{tag}-{commit[:10]}"
    if not (root / ".complete").is_file():
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        have = set(_git("ls-tree", "--name-only", commit).split("\n"))
        data = _git("archive", commit, *(name for name in _WANTED if name in have), binary=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            _unpack(archive, root)
        from .fonts import write_identities
        write_identities(root / "assets" / "fonts")
        (root / ".complete").write_text(commit, encoding="ascii")
    return Source(tag, root, commit)


def extra() -> list[Source]:
    """Sources outside this repository: ``PMLAB_EXTRA=name=/tree|/adapter.py;name2=/tree2``.

    A tree that is not published here (the Rust 2.0 line) is only ever named by its path. Nothing of it is copied
    into this repository."""
    result = []
    for entry in filter(None, os.environ.get("PMLAB_EXTRA", "").split(";")):
        name, _, rest = entry.partition("=")
        root, _, adapter = rest.partition("|")
        path = Path(root)
        if not (path / "twobyteasr").is_dir():
            raise SystemExit(f"PMLAB_EXTRA：{name} 指向的資料夾沒有 twobyteasr：{path}")
        result.append(Source(name, path, adapter=adapter))
    return result


def select(names=None) -> list[Source]:
    outside = {source.name: source for source in extra()}
    names = list(names) if names else tags() + list(outside)
    return [outside[name] if name in outside else checkout(name if name.startswith("v") else "v" + name)
            for name in names]
