"""隔離副本：變異測試只在這裡執行；正式原始碼前後的雜湊必須完全相同。"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# tmp/ 已在 .gitignore；所有產物都放在這裡，可整個刪除。
WORK = Path(os.environ.get("TWOBYTEASR_MUTATION_WORK") or REPO / "tmp" / "mutation")
MARKER = ".mutation-sandbox"


def tracked_files(repo: Path = REPO):
    """已追蹤與尚未忽略的新檔案（工作區目前的樣子，含未提交的修改）。"""
    output = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=repo,
                            check=True, capture_output=True).stdout
    names = [name.decode("utf-8") for name in output.split(b"\0") if name]
    return [name for name in names if (repo / name).is_file()]


def tree_hash(repo: Path, names) -> str:
    digest = hashlib.sha256()
    for name in sorted(names):
        path = repo / name
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b"missing")
    return digest.hexdigest()


def file_hashes(repo: Path, names) -> dict:
    return {name: tree_hash(repo, [name]) for name in names}


def executable_inputs(names):
    """會影響測試結果的檔案；純文件與授權文字不算。"""
    skipped = ("licenses/", "website/", "docs/assets/")
    return [name for name in names if not name.startswith(skipped)]


def make_sandbox(index: int = 0, names=None) -> Path:
    """複製（或增量更新）第 index 份副本。只會動有標記檔的資料夾。"""
    names = names if names is not None else tracked_files()
    target = WORK / "sandboxes" / f"copy{index}"
    if target.exists() and not (target / MARKER).is_file():
        raise RuntimeError(f"{target} is not a mutation sandbox; refusing to touch it")
    target.mkdir(parents=True, exist_ok=True)
    (target / MARKER).write_text("disposable copy made by scripts/mutation_testing\n", "utf-8")
    wanted = set(names)
    for name in names:
        source, copy = REPO / name, target / name
        stat = source.stat()
        if copy.is_file() and copy.stat().st_size == stat.st_size and copy.stat().st_mtime_ns == stat.st_mtime_ns:
            continue
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, copy)
    manifest = target / ".mutation-files"
    if manifest.is_file():
        for name in manifest.read_text("utf-8").splitlines():
            if name and name not in wanted:
                (target / name).unlink(missing_ok=True)
    manifest.write_text("\n".join(sorted(wanted)), "utf-8")
    link_extras(target)
    if not (target / ".git").exists():
        # 有些測試會問 git；給副本自己的空倉庫，不接觸正式的 .git。
        subprocess.run(["git", "init", "-q"], cwd=target, capture_output=True)
    return target


def link_extras(target: Path):
    """把 ``extras/`` 的內容連進副本：倉庫不收、但測試需要的工具（FFmpeg、node_modules、Rust 內核）。

    資料夾若在副本裡不存在就整個連結，否則往下一層一層補；倉庫自己的檔案永遠優先。
    """
    extras = WORK / "extras"

    def link(source, copy):
        if source.is_dir() and not source.is_symlink() and copy.is_dir() and not copy.is_symlink():
            for item in source.iterdir():
                link(item, copy / item.name)
        elif not os.path.lexists(copy):
            copy.symlink_to(source.resolve() if source.is_symlink() else source, target_is_directory=source.is_dir())
    if extras.is_dir():
        for item in extras.iterdir():
            link(item, target / item.name)


class IntegrityGuard:
    """with 區塊結束時確認正式原始碼與副本都沒有被改動，並指出是哪些檔案。

    變異測試跑很久，期間人可以繼續寫測試、改這個平台與文件；這些變動只列在 ``edited_tests``。
    """

    def __init__(self, sandboxes, names=None):
        self.names = names if names is not None else tracked_files()
        self.sandboxes = list(sandboxes)

    def __enter__(self):
        self.before = file_hashes(REPO, self.names)
        self.copies = [tree_hash(path, self.names) for path in self.sandboxes]
        return self

    def __exit__(self, kind, value, trace):
        after = file_hashes(REPO, self.names)
        changed = [name for name in self.names if after[name] != self.before[name]]
        self.edited_tests = [name for name in changed if name.startswith(("tests/", "docs/", "scripts/mutation_testing/")) or "/tests/" in name]
        self.changed = [name for name in changed if name not in self.edited_tests]
        self.clean = not self.changed
        self.dirty_sandboxes = [str(path) for path, digest in zip(self.sandboxes, self.copies)
                                if tree_hash(path, self.names) != digest]
        if kind is None and not self.clean:
            raise RuntimeError("source files changed while mutants were running: " + ", ".join(self.changed[:10]))
        return False
