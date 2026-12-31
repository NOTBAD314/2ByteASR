"""Windows Studio bootstrap of the daily and of the released program. The same frozen folder supports marked
acceptance runs."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys


RESEARCH = ('TUBAI_PROXY_EXE', 'TUBAI_PROXY_CACHE', 'TWOBYTE_MEDIA_INDEX', 'TWOBYTE_OWNED_PREVIEW',
            'TWOBYTE_PREVIEW_DLL', 'TWOBYTE_SUBTITLE_INDEX', 'TWOBYTEASR_SUBTITLE_SEARCH')


def _profile(home):
    from scripts.unified_candidate_entry import profile
    root = next((p.parent for p in home.parents if p.name == 'tmp' and
                 (p.parent/'sources/CURRENT.json').is_file()), None)
    if root is None or not os.environ.get('TWOBYTEASR_RC1_AUDIT_ROOT') or (
            profile(root, 'daily-check', os.environ) != home):
        raise RuntimeError("未标记的验收目录")
    return root


def _install(app, home, root, *, isolated_role=False):
    from scripts import unified_sandbox
    unified_sandbox.TREE, unified_sandbox.ROOT = app, root
    unified_sandbox.BASE = root / 'tmp/rust7'
    unified_sandbox.TRIAL = root / 'artifacts/rust-studio-2-dev/trials'
    if isolated_role:
        unified_sandbox.install(home, isolated_role=True)
    else:
        unified_sandbox.install(home)
    os.environ['TWOBYTE_STUDIO_AUDIT_APP'] = str(app)
    os.environ['PYTHONPATH'] = os.pathsep.join((str(app/'scripts/candidate_guard'), str(app)))


def install_worker(app, *, isolated_role=False):
    home = Path(os.environ['TWOBYTE_UNIFIED_HOME'])
    if not home.is_absolute() or not home.is_dir() or app.resolve() != app:
        raise RuntimeError("工作器缺少隔离环境")
    _install(app, home, _profile(home), isolated_role=isolated_role)


def release_channel(info):
    """``release-<version>``: scripts/release_pipeline.py. Such a program runs wherever people install it."""
    return info.get("build_channel") == f"release-{info.get('app_version')}" and bool(info.get("app_version"))


def _incomplete(names):
    """Say it in words before anything else runs: a virus scanner took a file, or a copy stopped half way."""
    message = ("兔白字幕的程序文件不完整或被改动，无法启动：\n\n" + "\n".join(names[:6])
               + "\n\n请重新运行安装包覆盖安装，工程、设置和模型都会保留。"
                 "如果安装后又出现，请检查杀毒软件的隔离区，把兔白字幕的安装文件夹加入信任。")
    if not os.environ.get("TWOBYTEASR_TEST_ROOT"):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, "2ByteASR 兔白字幕", 0x10 | 0x10000)
        except Exception:
            pass
    raise SystemExit(message)


def _activate_release(app, info, body, expected):
    """The installed program. Every part must be the one it was built with; the folder is the user's choice."""
    from scripts import studio_worker_identity as workers
    commit, tree, stamp = expected
    if (hashlib.sha256(body).hexdigest() != stamp or not commit or not tree or info.get("git_sha") != commit
            or info.get("studio_tree") != tree):
        _incomplete(["2byteasr_build.json"])
    files = info["studio_core"]
    required = {*map(workers.bundled, workers.NATIVE), "twobyteasr/projects/project_fields.json",
                "rust-render/snapshot.py"}
    wrong = []
    for rel in sorted(required):
        try:
            same = hashlib.sha256((app / rel).read_bytes()).hexdigest() == files.get(rel)
        except OSError:
            same = False
        if not same:
            wrong.append(rel)
    if wrong:
        _incomplete(wrong)
    from twobyteasr.system.studio_mode import activate_release
    activate_release(app)


def activate(*, expected=None):
    entry = Path(sys.executable)
    if getattr(sys, "frozen", False) and expected is not None and not os.environ.get("TWOBYTEASR_RC1_AUDIT_ROOT"):
        try:
            body = (entry.parent / "2byteasr_build.json").read_bytes()
            info = json.loads(body)
        except (OSError, ValueError):
            _incomplete(["2byteasr_build.json"])
        if release_channel(info):
            for key in RESEARCH:
                os.environ.pop(key, None)
            _activate_release(entry.parent, info, body, expected)
            return
    if entry.name != "2ByteASR.exe" or not entry.is_absolute() or entry.resolve() != entry:
        raise RuntimeError("日常程序入口位置不符")
    app = entry.parent
    if not getattr(sys, "frozen", False) or app.name != "2ByteASR":
        raise RuntimeError("日常核心只能从完整的 Windows 程序目录启动")
    metadata = app / "2byteasr_build.json"
    if metadata.resolve() != metadata:
        raise RuntimeError("日常构建信息路径不符")
    body = metadata.read_bytes()
    info = json.loads(body)
    if ((info.get("build_channel") != "studio-2-daily-rc" and not release_channel(info))
            or info.get("git_dirty") is not False):
        raise RuntimeError("日常核心版本信息不完整")
    # Do not silently pick up a research worker from a parent development shell.
    for key in RESEARCH:
        os.environ.pop(key, None)
    files = info["studio_core"]
    # A daily build embeds the signed-off pair directly in its runtime hook.
    if expected is not None:
        from scripts import studio_worker_identity as workers
        commit, tree, stamp = expected
        if hashlib.sha256(body).hexdigest() != stamp:
            raise RuntimeError("日常程序与构建清册不符")
        if (not commit or not tree or info.get("git_sha") != commit
                or info.get("studio_tree") != tree or set(info.get("studio_workers", {})) != set(workers.ROLES)):
            raise RuntimeError("日常程序与源代码版本不符")
        for name, role in workers.ROLES.items():
            row = info["studio_workers"][name]
            if (row.get("role") != role or row.get("commit") != commit or row.get("tree") != tree
                    or not row.get("version")):
                raise RuntimeError("工作器版本不符")
        required = {*map(workers.bundled, workers.NATIVE), workers.TEMPO_SOURCE, "sensevoice_worker.py",
                    "scripts/candidate_guard/sitecustomize.py", "scripts/studio_daily_entry.py",
                    "scripts/unified_sandbox.py", "scripts/unified_candidate_entry.py"}
        required.add('scripts/studio_audit_worker.py')
        for rel in required:
            path = app / rel
            if path.resolve() != path or hashlib.sha256(path.read_bytes()).hexdigest() != files.get(rel):
                raise RuntimeError("核心文件核对失败：" + rel)
    for rel in ("native/twobyte-document.exe", "native/twobyte-render-worker.exe",
                "native/twobyte_gpu.cp310-win_amd64.pyd", "twobyteasr/projects/project_fields.json",
                "rust-render/snapshot.py"):
        path = app / rel
        if path.resolve() != path or hashlib.sha256(path.read_bytes()).hexdigest() != files[rel]:
            raise RuntimeError("日常核心文件与构建记录不符：" + rel)
    audit = os.environ.get('TWOBYTEASR_RC1_AUDIT_ROOT')
    if audit:
        # Qualification of the *same executable*, without bringing in a live profile.
        from scripts.unified_candidate_entry import configure
        home = Path(audit)
        root = _profile(home)
        configure(os.environ, app, home)
        _install(app, home, root)
        return
    pointer = app.parent.parent/'sources/CURRENT.json'
    if (app.parent.name != 'dist' or pointer.resolve() != pointer or not pointer.is_file()
            or 'TWOBYTEASR_RC1_AUDIT_ROOT' in os.environ or os.environ.get('TWOBYTEASR_ACCEPTANCE_SCENARIO')
            or os.environ.get('TWOBYTEASR_ACCEPTANCE_DIR')):
        raise RuntimeError("此候选尚未换入日常，请从原日常入口启动")
    from twobyteasr.system.studio_mode import activate_daily
    activate_daily(app)
