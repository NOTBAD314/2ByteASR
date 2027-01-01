from __future__ import annotations

import json
from pathlib import Path

from twobyteasr.diagnostics.build_identity import (
    _is_source_file,
    about_build_text,
    load_build_identity,
    source_snapshot_sha256,
    startup_identity_lines,
)


def test_empty_source_inventory_is_identified_as_unknown(tmp_path):
    assert source_snapshot_sha256(tmp_path, ()) == ("unknown", 0)


def test_gui_and_diagnostics_share_one_build_scan(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from twobyteasr.diagnostics import build_identity as identity
    entered, release = Event(), Event()
    calls = []
    expected = object()
    def scan():
        calls.append(1)
        entered.set()
        assert release.wait(2)
        return expected
    monkeypatch.setattr(identity, "_DEFAULT_IDENTITY_CACHE", None)
    monkeypatch.setattr(identity, "_compute_build_identity", scan)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(identity.load_build_identity)
        assert entered.wait(2)
        second = workers.submit(identity.load_build_identity)
        release.set()
        assert first.result() is second.result() is expected
    assert calls == [1]


def test_git_inventory_retains_unicode_paths_and_skips_removed_files(tmp_path):
    import hashlib
    import subprocess
    from twobyteasr.diagnostics.build_identity import _git_revision

    def git(*args):
        return subprocess.check_output(["git","-C",str(tmp_path),*args],text=True).strip()
    git("init","-q")
    src = tmp_path/"twobyteasr"
    src.mkdir()
    live, gone = src/"字幕.py", src/"gone.py"
    live.write_bytes(b"first")
    gone.write_bytes(b"older")
    git("add",".")
    git("-c","user.name=test","-c","user.email=test@local","commit","-qm","initial")
    head = git("rev-parse","HEAD")
    assert _git_revision(tmp_path) == (head,False)
    gone.unlink()
    assert _git_revision(tmp_path) == (head,True)
    name = live.relative_to(tmp_path).as_posix().encode("utf8")
    data = live.read_bytes()
    expected = hashlib.sha256(len(name).to_bytes(4,"big")+name+len(data).to_bytes(8,"big")+data).hexdigest()
    assert source_snapshot_sha256(tmp_path) == (expected,1)


def test_source_snapshot_excludes_renderer_dependencies_and_outputs():
    assert _is_source_file("renderer/src/index.tsx") is True
    assert _is_source_file("renderer/service.mjs") is True
    assert _is_source_file("renderer/node_modules/react/index.js") is False
    assert _is_source_file("renderer/tmp/render.js") is False


def test_native_sources_cover_daily_and_optional_workers_without_build_outputs(tmp_path):
    import subprocess

    from scripts.studio_worker_identity import SEARCH_SOURCES, TEMPO_SOURCE
    from twobyteasr.diagnostics.build_identity import source_snapshot_files

    sources = {
        *SEARCH_SOURCES, TEMPO_SOURCE, "rust-render/snapshot.py", "twobyteasr/projects/project_fields.json",
        "sensevoice_worker.py", "mlx_worker.py", "native/media_index/engine.py",
        "native/twobyte_engine/crates/tb-py/Cargo.toml", "native/twobyte_engine/vendor/hokusai/src/lib.rs",
        "native/twobyte_engine/crates/tb-gpu/src/shaders/layer.wgsl", "twobyteasr/exports/cut_caption.cu",
        "twobyteasr/exports/cuda_effect_kernels.cu", "rust-document/build.rs",
        "native/tb_caption_fx/fonts/NotoColorEmoji-flagsonly-OFL.txt",
        "native/tb_caption_fx/fonts/NotoColorEmoji-flagsonly-SOURCE.json",
        "native/tb_caption_fx/fonts/NotoColorEmoji-flagsonly.ttf",
        "native/tb_hwencode/src/driver.c", "native/tb_hwencode/vendor/nvEncodeAPI.h",
        "native/tb_media_runtime/src/bin/tb_media_export.rs", "native/tb_caption_fx/src/draw.wgsl", "native/tb_playback/src/gpu/video.wgsl",
        "native/tb_timeline_canvas/src/timeline.wgsl", "native/tb_chaos_fuzz/src/main.rs",
    }
    for crate in ("rust-document", "rust-render", "rust-timeline", "rust-subtitles", "rust-proxy",
                  "rust-cut-plan", "native/media_index", "native/twobyte_engine", "native/tubai_core",
                  "native/tb_caption_fx", "native/tb_playback", "native/tb_timeline_canvas", "native/tb_chaos_fuzz"):
        sources.update(f"{crate}/{leaf}" for leaf in ("Cargo.lock", "Cargo.toml", "src/lib.rs"))
    outputs = {
        "rust-render/target/debug/build/dep/out/generated.rs", "rust-proxy/target/release/tubai-proxy.exe",
        "native/media_index/target/Cargo.lock", "native/twobyte_engine/artifacts/twobyte_gpu.pyd",
        "native/twobyte_engine/artifacts/debug.wgsl", "native/tb_tempo/artifacts/tb_tempo.json",
        "native/subtitle_search/target/crates/test/src/main.rs", "rust-timeline/README.md",
        "native/tb_caption_fx/target/release/draw.wgsl", "native/tb_playback/target/debug/build/generated.rs",
        "native/tb_timeline_canvas/artifacts/tb_timeline_canvas.pyd", "native/tb_chaos_fuzz/target/Cargo.lock",
    }
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, timeout=10)
    for name in sources | outputs:
        assert _is_source_file(name.replace("/", "\\")) == (name in sources), name
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"before")
    files = source_snapshot_files(tmp_path)
    assert {p.relative_to(tmp_path).as_posix() for p in files} == sources
    before = source_snapshot_sha256(tmp_path)
    assert before == source_snapshot_sha256(tmp_path, files)
    for name in outputs:
        (tmp_path / name).write_bytes(b"after")
    assert before == source_snapshot_sha256(tmp_path)
    for name in ("rust-document/src/lib.rs", "native/twobyte_engine/crates/tb-gpu/src/shaders/layer.wgsl",
                 "rust-timeline/Cargo.lock", "twobyteasr/exports/cuda_effect_kernels.cu"):
        (tmp_path / name).write_bytes(b"after")
        after = source_snapshot_sha256(tmp_path)
        assert before[0] != after[0] and before[1] == after[1] == len(sources)
        before = after


def test_packaged_identity_loads_embedded_metadata(tmp_path: Path):
    metadata = tmp_path / "2byteasr_build.json"
    metadata.write_text(
        json.dumps(
            {
                "app_version": "0.2.0",
                "git_sha": "a" * 40,
                "git_dirty": True,
                "build_time": "2026-08-27T08:15:00Z",
                "build_channel": "p8a-r1",
                "source_sha256": "b" * 64,
                "source_file_count": 123,
            }
        ),
        encoding="utf-8",
    )
    exe = tmp_path / "dist" / "2ByteASR.exe"
    build = load_build_identity(
        metadata_path=metadata,
        packaged=True,
        executable_path=exe,
        project_root=tmp_path,
    )
    assert build.packaged is True
    assert build.git_sha == "a" * 40
    assert build.source_sha256 == "b" * 64
    assert build.source_file_count == 123
    about = about_build_text(build)
    assert "Runtime: packaged" in about
    assert f"Executable path: {exe.resolve()}" in about
    assert "Git SHA: " + "a" * 40 in about
    assert "Dirty state:" not in about


def test_source_snapshot_hash_covers_path_and_content(tmp_path: Path):
    first = tmp_path / "twobyteasr" / "a.py"
    second = tmp_path / "quick_start.py"
    first.parent.mkdir()
    first.write_text("value = 1\n", encoding="utf-8")
    second.write_text("main = True\n", encoding="utf-8")
    before, count = source_snapshot_sha256(tmp_path, (second, first))
    assert count == 2
    first.write_text("value = 2\n", encoding="utf-8")
    after, _ = source_snapshot_sha256(tmp_path, (second, first))
    assert before != after


def test_startup_identity_contains_required_runtime_fields(tmp_path: Path):
    metadata = tmp_path / "2byteasr_build.json"
    metadata.write_text(
        json.dumps(
            {
                "app_version": "0.2.0",
                "git_sha": "c" * 40,
                "git_dirty": False,
                "build_time": "2026-08-27T08:15:00Z",
                "build_channel": "stable",
                "source_sha256": "d" * 64,
                "source_file_count": 99,
            }
        ),
        encoding="utf-8",
    )
    build = load_build_identity(
        metadata_path=metadata,
        packaged=True,
        executable_path=tmp_path / "2ByteASR.exe",
        project_root=tmp_path,
    )
    lines = startup_identity_lines(
        build,
        model_root=tmp_path / "models",
        project_root=tmp_path / "Projects",
    )
    keys = {line.partition("=")[0] for line in lines}
    assert {
        "APP_VERSION",
        "GIT_SHA",
        "BUILD_TIME",
        "BUILD_CHANNEL",
        "PACKAGED",
        "EXECUTABLE_PATH",
        "MODEL_ROOT",
        "PROJECT_ROOT",
        "SOURCE_SHA256",
        "PROCESS_ROLE",
        "PID",
        "PARENT_PID",
    } <= keys
