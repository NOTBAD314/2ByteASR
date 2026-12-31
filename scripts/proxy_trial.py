"""Standalone Studio with private settings and a disposable project."""

import argparse
import json
import os
import subprocess as sp
import sys
import time
import uuid
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]
NATIVE = ROOT / "artifacts/rust-studio-2-dev/r2daily2b/2ByteASR/native"
TOOLS = ROOT / "dist/2ByteASR/tools"
now = time.perf_counter


def prepare(args):
    target = Path(
        os.environ.get("CARGO_TARGET_DIR", ROOT / "tmp/proxy-phase2/target")
    ).resolve()
    out = target.parent
    binaries = (
        args.binaries.resolve(strict=True) if args.binaries else target / "release"
    )
    out.mkdir(parents=True, exist_ok=True)
    for folder, exe in [
        ("rust-proxy", "tubai-proxy"),
        ("rust-document", "twobyte-document"),
    ]:
        if args.binaries:
            if not (binaries / (exe + ".exe")).is_file():
                raise FileNotFoundError(exe)
        elif not (target / "release" / (exe + ".exe")).is_file() or not args.test:
            sp.run(
                [
                    "cargo",
                    "build",
                    "--release",
                    "--locked",
                    "-j",
                    "2",
                    "--target-dir",
                    target,
                ],
                cwd=TREE / folder,
                check=True,
                timeout=300,
            )
    env = {
        **os.environ,
        "TWOBYTE_DOCUMENT_EXE": str(binaries / "twobyte-document.exe"),
        "TWOBYTE_RENDER_WORKER": str(NATIVE / "twobyte-render-worker.exe"),
        "TWOBYTEASR_GPU_ENGINE": str(NATIVE / "twobyte_gpu.cp310-win_amd64.pyd"),
        "TWOBYTEASR_MPV": str(TOOLS / "mpv/mpv.exe"),
        "TUBAI_PROXY_EXE": str(binaries / "tubai-proxy.exe"),
        "TUBAI_PROXY_TEST_OUTPUT": str(out),
        "TUBAI_PROXY_PORTABLE": "1" if args.portable else "0",
        "TUBAI_PROXY_MODE": args.mode,
        "TUBAI_PROXY_CACHE": str((args.cache or out / "preview").resolve()),
        "TUBAI_PROXY_CAP": str(args.gib << 30),
        "TWOBYTEASR_TEST_ROOT": str(out / "isolated"),
        "PATH": str(TOOLS / "ffmpeg/bin") + os.pathsep + os.environ["PATH"],
    }
    env.pop("PYTHONPATH", None)
    if not args.movie:
        from rust_trace_studio import barcode

        movie = out / "barcode.mp4"
        if not movie.exists():
            sp.run(
                [
                    TOOLS / "ffmpeg/bin/ffmpeg.exe",
                    "-nostdin",
                    "-v",
                    "error",
                    "-filter_threads",
                    "1",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=320x180:r=25:d=16",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=d=16:r=48000",
                    "-vf",
                    barcode() + ",scale=1280:720:flags=neighbor",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "2",
                    "-g",
                    "250",
                    "-bf",
                    "3",
                    "-preset",
                    "veryfast",
                    "-c:a",
                    "aac",
                    movie,
                ],
                check=True,
                timeout=40,
            )
        env["TRIAL_MOVIE"] = str(movie)
        if args.multi:
            other = out / "second.mkv"
            if not other.exists():
                sp.run(
                    [
                        TOOLS / "ffmpeg/bin/ffmpeg.exe",
                        "-nostdin",
                        "-v",
                        "error",
                        "-filter_threads",
                        "1",
                        "-i",
                        movie,
                        "-vf",
                        "hue=s=0",
                        "-c:v",
                        "libx264",
                        "-threads",
                        "2",
                        "-preset",
                        "ultrafast",
                        "-c:a",
                        "copy",
                        other,
                    ],
                    check=True,
                    timeout=45,
                )
            env["TRIAL_SECOND"] = str(other)
    else:
        env["TRIAL_MOVIE"] = str(args.movie.resolve(strict=True))
    cmd = [
        sys.executable,
        "-B",
        "-X",
        "utf8",
        TREE / "scripts/unified_sandbox.py",
        Path(__file__).resolve(),
        "--inside",
        *sys.argv[1:],
    ]
    if not args.test:
        return sp.call(cmd, cwd=TREE, env=env)
    if args.visible:
        proc = sp.Popen(cmd, cwd=TREE, env=env)
        try:
            return proc.wait(timeout=110)
        except sp.TimeoutExpired:
            sp.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                timeout=10,
                check=False,
                creationflags=sp.CREATE_NO_WINDOW,
            )
            raise
    from isolated_windows_desktop import run_on_desktop

    log = out / ("window-" + uuid.uuid4().hex[:8])
    print(log, flush=True)
    code = run_on_desktop(cmd, cwd=TREE, env=env, output=log, timeout=125)
    for name in ["stdout", "stderr"]:
        print(
            (log / (name + ".log")).read_text(encoding="utf8", errors="replace")[-2600:]
        )
    return code


def inside(args):
    import av
    from verify_document_matched import fixture

    from twobyteasr.app.settings_profile import configure_gui_settings_profile

    home = Path(os.environ["TWOBYTE_UNIFIED_HOME"])
    assert (home / f"roots-{os.getpid()}.json").is_file()
    os.environ.update(
        TWOBYTE_UNIFIED_STUDIO="1",
        TUBAI_JOURNAL_MODE="native",
        QT_QPA_PLATFORM="windows",
        TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
    )
    assert configure_gui_settings_profile()
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QMainWindow

    from twobyteasr.projects.unified_document import attached, release
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication([])
    movie = Path(os.environ["TRIAL_MOVIE"])
    with av.open(str(movie)) as f:
        v = f.streams.video[0]
        w, h, fps, duration = (
            v.width,
            v.height,
            float(v.average_rate or 30),
            int(f.duration / 1000),
        )
    project = fixture(movie, 2, 3)
    project["cues"] = []
    project["project_id"] = "proxy-" + uuid.uuid4().hex
    project["media"].update(duration_ms=duration, width=w, height=h)
    asset = project["media_pool"][0]
    asset.update(
        duration_ms=duration,
        video_metadata={"width": w, "height": h, "fps": fps, "vfr": False},
    )
    project["edit_sequence"]["source_duration_ms"] = duration
    for track in (
        project["edit_sequence"]["segments"],
        project["video_tracks"][0]["clips"],
        project["audio_tracks"][0]["clips"],
    ):
        if duration <= 8000 or args.movie:
            del track[1:]
        track[-1].update(timeline_out_ms=duration, source_out_ms=duration)
    if args.multi:
        import copy

        second = copy.deepcopy(asset)
        second.update(asset_id="second", canonical_source=os.environ["TRIAL_SECOND"])
        project["media_pool"].append(second)
        project["edit_sequence"]["segments"][1]["source_path"] = second[
            "canonical_source"
        ]
        project["video_tracks"][0]["clips"][1]["asset_id"] = "second"
        project["audio_tracks"][0]["clips"][1]["asset_id"] = "second"
        extra = copy.deepcopy(project["audio_tracks"][0]["clips"][0])
        extra.update(id="bed", link_group_id="", linked_video_clip_id="")
        project["audio_tracks"].append(
            {"id": "A2", "name": "第二音軌", "clips": [extra]}
        )
        project["studio_state"]["audio_master_mode"] = "mix_all"
    path = home / "proxy-trial.2byteproj"
    path.write_text(json.dumps(project), encoding="utf8")
    window = QMainWindow()
    page = SubtitleStudioPage()
    window.setCentralWidget(page)
    window.resize(1280, 800)
    if args.test and args.visible:
        window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    page.open_project(path)
    window.show()
    window.activateWindow()
    preview = page.proxy_preview
    video = page.video
    print("isolated", home, flush=True)

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def wait(fn, limit=3):
        start = now()
        while not fn():
            if now() - start > limit:
                return False
            pump(4)
        return True

    if not args.test:
        page.return_requested.connect(window.close)

        def shutdown():
            preview.reset()
            preview.engine.close()
            if page.project:
                current = page.project
                page.close_page()
                release(current)

        app.aboutToQuit.connect(shutdown)
        return app.exec()
    try:
        assert wait(
            lambda: (
                page.project
                and attached(page.project)
                and video.controller
                and video.controller.running
                and getattr(getattr(page, "_readiness", None), "ready", True)
            ),
            40,
        ), "not ready"
        pump(900)
        video.set_paused(True)
        video.controller.set_paused(True)
        pump(200)
        from proxy_window_check import run

        run(page, args, pump, wait, home)
    finally:
        preview.engine.close()
        window.hide()
        current = page.project
        if current:
            page.close_page()
            release(current)
        pump(300)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("movie", nargs="?", type=Path)
    parser.add_argument("--mode", choices=["auto", "off", "fast"], default="auto")
    parser.add_argument("--gib", type=int, default=8)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--binaries", type=Path)
    parser.add_argument("--multi", action="store_true")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--inside", action="store_true")
    parser.add_argument("--visible", action="store_true")
    args = parser.parse_args()
    if args.multi and args.movie:
        parser.error("--multi uses the built-in fixture")
    if args.gib < 1:
        parser.error("positive capacity required")
    if args.inside:
        import traceback

        try:
            status = inside(args)
        except Exception:  # noqa: BLE001 - report trial bootstrap failure before exiting Qt
            traceback.print_exc()
            status = 1
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(status)
    raise SystemExit(prepare(args))
