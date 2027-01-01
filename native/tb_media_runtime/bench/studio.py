"""Run the frozen W15 scene through the real SubtitleStudioPage.

    python native/tb_media_runtime/bench/studio.py run-name [--seconds 2]

Use .venv-main 3.10. Defaults to 10 s, a Windows desktop that is never
switched to, and a process-tree-only WASAPI loopback. All artefacts go
under tmp/opt-w15-evidence/studio/<run-name>. No mixer changes.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback

from scene_media import digest
from studio_metrics import loopback, measure, validate_trace, playback_gates
from studio_observer import Observer, screenshot

BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parents[2]
HOST = ROOT.parents[1]
EVIDENCE = HOST / "tmp/opt-w15-evidence"
STUDIO = EVIDENCE / "studio"
SCENE = EVIDENCE / "scene"
W10 = ROOT / "native/tb_playback/bench"
now = time.perf_counter


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1, default=str), encoding="utf8")


def environment(out, recorder):
    manifest = json.loads((SCENE/"manifest.json").read_text(encoding="utf8"))
    for file, expected in {**manifest["sha256"], **{k+".mp4": v for k,v in manifest["assets"].items()}}.items():
        if digest(SCENE/file) != expected:
            raise RuntimeError(f"Frozen scene changed: {file}")
    if sys.platform != "win32" or sys.version_info[:2] != (3, 10):
        raise RuntimeError("Use the Windows Studio CPython 3.10 environment")
    base = Path(sys.base_prefix)
    site = Path(sys.prefix) / "Lib/site-packages"
    if not (site / "PySide6").is_dir():
        raise RuntimeError("Studio packages missing")
    probe = out / "host/StudioProbe.exe"
    probe.parent.mkdir()
    subprocess.run(["rustc", "--edition", "2024", W10/"studio_host.rs", "-L",
                    "native="+str(base/"libs"), "-o", probe],
                   check=True, timeout=75, creationflags=subprocess.CREATE_NO_WINDOW)
    (probe.parent/"pyvenv.cfg").write_text(
        f"home = {base}\ninclude-system-site-packages = false\n", encoding="utf8")
    sites = [site, site/"win32", site/"win32/lib", site/"pythonwin", site/"pywin32_system32"]
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("TWOBYTE", "2BYTEASR_", "TUBAI_", "W10_", "W15_"))}
    env.update(PYTHONPATH=os.pathsep.join(map(str, sites)), PYTHONNOUSERSITE="1", PYTHONUTF8="1",
               PYTHONUNBUFFERED="1", QT_QPA_PLATFORM="windows",
               PATH=os.pathsep.join(map(str, [base, sites[-1], HOST/"tools/ffmpeg/bin",
                                              HOST/"tools/mpv", env["PATH"]])),
               LOCALAPPDATA=str(out/"local"), APPDATA=str(out/"roaming"),
               TWOBYTEASR_TEST_ROOT=str(out/"isolated"), TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
               TWOBYTEASR_MPV=str(HOST/"tools/mpv/mpv.exe"), TWOBYTEASR_MEDIA_RUNTIME="1",
               TWOBYTEASR_NATIVE_TIMELINE="1", **{"2BYTEASR_USER_DATA_ROOT": str(out/"local")})
    release = ROOT/"native/tb_media_runtime/target/release"
    canvas = ROOT/"native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd"
    binaries = [probe, recorder, release/"tb_media_runtime.dll", release/"tb_hevc_worker.exe", canvas]
    # A separate copy of each unchanged V3 worker, never an installed or
    # packaged application. Check source equality before selecting it.
    v3 = ROOT.parent/"wt-opt-v3"
    for name, crate, file in (
        ("TWOBYTE_DOCUMENT_EXE", "rust-document", "twobyte-document.exe"),
        ("TWOBYTE_RENDER_WORKER", "rust-render", "twobyte-render-worker.exe"),
        ("TWOBYTE_TIMELINE_DLL", "rust-timeline", "twobyte_timeline.dll"),
    ):
        source = ROOT/crate/"target/release"/file
        if not source.is_file():
            source = v3/crate/"target/release"/file
            if not source.is_file():
                continue
            base_id = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=v3, timeout=6).decode().strip()
            subprocess.run(["git", "diff", "--quiet", base_id, "--", crate], cwd=ROOT, check=True, timeout=6)
            subprocess.run(["git", "diff", "--quiet", "HEAD", "--", crate], cwd=v3, check=True, timeout=6)
        dest = probe.parent/file
        shutil.copyfile(source, dest)
        binaries.append(dest)
        env[name] = str(dest)
    sources = [ROOT/"twobyteasr"/f for f in (
        "playback/native_controller.py", "playback/native_canvas.py", "playback/native_media_runtime.py",
        "studio/native_timeline_widget.py", "rendering/caption_fx_compiler.py")]
    binaries.extend((ROOT/"native/twobyte_engine/artifacts").glob("twobyte_gpu*.pyd"))
    dump(out/"identity.json", dict(
        head=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=6).decode().strip(),
        sha256={str(p): digest(p) for p in [*binaries, *sources, Path(__file__), BENCH/"studio_metrics.py", BENCH/"studio_observer.py", BENCH/"studio_edit.py"]},
        settings={k: v for k, v in env.items() if k.startswith(("TWOBYTE", "2BYTEASR_"))}))
    return probe, env


class Loopback:
    def __init__(self, out, exe):
        self.p = subprocess.Popen([exe, str(os.getpid()), "50000", out/"loopback"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        ready = threading.Event()

        def wait():
            if self.p.stdout.readline().strip() == b"READY":
                ready.set()

        watcher = threading.Thread(target=wait, daemon=True)
        watcher.start()
        if not ready.wait(7):
            self.p.kill()
            self.p.wait(timeout=3)
            raise RuntimeError("Process-only loopback could not start")
        watcher.join(timeout=1)

    def close(self):
        try:
            _, error = self.p.communicate(b"stop\n", timeout=8)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(timeout=3)
            raise
        if self.p.returncode:
            raise RuntimeError(error.decode("utf8", "replace"))


def window_status(page):
    timeline = page.timeline
    canvas = getattr(timeline, "canvas", None)
    surface = getattr(timeline, "surface", None)
    controller = page.video.controller
    legacy = getattr(page, "_caption_scene", None)
    overlays = controller.applied_visual_state()["overlays"]
    return dict(legacy_text=bool(legacy and legacy.active),
                caption_slots=[i for i in overlays if controller.caption_slot(i)],
                overlay_ids=list(overlays), qpc=now(), state=controller.state, backend=controller.backend,
                session=getattr(controller.engine, "session_id", None),
                runtime_failure=controller.runtime_failure,
                caption_uploads=controller.caption_uploads, owns_captions=controller.owns_captions,
                playhead=timeline.playhead_ms, timeline_class=type(timeline).__name__,
                timeline=None if canvas is None else canvas.presentation_state(),
                paint=getattr(timeline, "_playhead_paint", None),
                native_active=getattr(timeline, "native_active", False),
                native_frames=getattr(timeline, "native_frames", 0),
                native_failure=getattr(timeline, "native_failure", ""),
                timeline_adapter=surface.lease.adapter if surface else "",
                surface_visible=bool(surface and surface.isVisible() and surface.lease.hwnd))


def audit(out, seconds, recorder, visible, no_probe, edit_check):
    sys.path[:0] = [str(ROOT), str(W10)]
    import pywin32_bootstrap  # noqa: F401
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(out/"qsettings"))
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector

    app = QApplication.instance() or QApplication([])
    collector = install_gui_thread_collector(app)
    errors, samples, signals, traces, pixels, shots = [], [], [], [], [], []
    report = dict(seconds=seconds, visible_desktop=visible, screen_probe=visible and not no_probe,
                  occlusions=0, full_run=seconds == 10, application=app.platformName(),
                  errors=errors, qt_play=[], qt_errors=[], trace_overflow=0)

    def fail(kind, exc, tb):
        errors.append(str(exc))
        traceback.print_exception(kind, exc, tb)

    sys.excepthook = fail
    page = rec = observer = None

    def pump(timeout, ready=None):
        stop = now()+timeout
        while now() < stop:
            app.processEvents()
            if ready and ready():
                return True
            time.sleep(.001)
        return False

    def drain():
        lost, batch = session.drain_traces()
        when = now()
        report["trace_overflow"] += lost
        for trace in batch:
            traces.append(dict(trace, qpc=when))

    def capture(name):
        t = now()
        if visible:
            image = screenshot(hwnd, os.getpid())
            if image is None:
                report["occlusions"] += 1
                return False
        else:
            image = page.screen().grabWindow(int(page.winId())).toImage()
        shots.append((name, image))
        report.setdefault("captures", []).append(dict(file=name, at=t, cost_ms=(now()-t)*1000,
                                                       width=image.width(), height=image.height()))
        return True

    ctypes.windll.winmm.timeBeginPeriod(1)
    try:
        manifest = json.loads((SCENE/"manifest.json").read_text(encoding="utf8"))
        fixture = out/"scene.2byteproj"
        shutil.copyfile(SCENE/"project.json", fixture)
        report["project_hash"] = digest(fixture)
        if manifest["sha256"]["project.json"] != report["project_hash"]:
            raise RuntimeError("Frozen project mismatch")
        page = SubtitleStudioPage()
        video = page.video
        report["waveform_errors"] = []
        page.waveform_failed_signal.connect(
            lambda gen, key, reason: report["waveform_errors"].append([gen, key, reason]))
        video.error.connect(lambda *args: report["qt_errors"].append([now(), *args]))
        video.playback_state_changed.connect(lambda paused: report["qt_play"].append([now(), paused]))
        video.position_changed.connect(lambda pos: signals.append(dict(qpc=now(), position=pos)))
        page.setWindowFlag(Qt.WindowStaysOnTopHint)
        area = page.screen().availableGeometry()
        page.resize(min(1440,area.width()-80), min(940,area.height()-100))
        page.move(area.center()-page.rect().center())
        page.show()
        import win32gui
        hwnd = int(page.winId())
        # The isolated-desktop launcher initially requests SW_HIDE. Explicitly
        # show only this owned Studio window before checking exposure.
        win32gui.ShowWindow(hwnd, 1)
        page.activateWindow()
        if not QTest.qWaitForWindowExposed(page, 5000):
            capture("not-exposed.png")
            raise RuntimeError(f"Studio window not exposed {page.isVisible()} {win32gui.IsWindowVisible(hwnd)} {win32gui.GetWindowRect(hwnd)}")
        pump(.25)
        started = now()
        page.open_project(str(fixture), skip_dirty_guard=True)
        if not pump(40, lambda: page.project is not None and video.controller
                    and video._startup_state == "READY" and not page._readiness.active):
            raise RuntimeError(f"Studio open failed {video._startup_state}: "
                               f"{page.save_state.text()} {video.toolTip()}")
        report["open_ms"] = (now()-started)*1000
        pump(.5)
        ctl = video.controller
        if getattr(ctl, "backend", "") != "tb_media_runtime":
            raise RuntimeError(f"W15 not active: {type(ctl)} {getattr(ctl, 'runtime_failure', None)}")
        session = ctl.engine
        report["first"] = window_status(page)
        report["transitions"] = page.project.studio_state.get("clip_transitions")
        report["video_size"] = ctl.size
        report["project_size"] = [page.project.media.width, page.project.media.height]
        report["project_fps"] = video._fps
        print("open", report["first"], flush=True)
        capture("open.png")
        if report["screen_probe"]:
            observer = Observer(out, hwnd, int(video.winId()))
        rec = Loopback(out, recorder)
        pump(.2)
        dump(out/"startup-traces.json", session.drain_traces())
        signals.clear()
        report["play_qpc"] = now()
        page.play_button.click()
        stop = now()+seconds+12
        last_sample = last_drain = 0
        shot = False
        while now() < stop:
            app.processEvents()
            t = now()
            if t-last_drain >= .003:
                drain()
                last_drain = t
            if t-last_sample >= .008:
                samples.append(window_status(page))
                last_sample = t
            s = ctl.state
            if ctl.backend != "tb_media_runtime" or s.get("error"):
                errors.append(ctl.runtime_failure or s.get("error") or "runtime fallback")
                break
            if not no_probe and not shot and s["position_ms"] >= min(5000, seconds*500):
                if observer:
                    observer.shot()
                    shot = True
                elif not visible and not no_probe:
                    shot = capture("playing.png")
            if (s["eof"] and not s["playing"]) or (seconds < 10 and s["position_ms"] >= seconds*1000):
                break
            time.sleep(.001)
        else:
            errors.append("playback did not complete within the time bound")
        report["end_qpc"] = now()
        report["last"] = window_status(page)
        drain()
        signal_copy = signals.copy()
        if ctl.backend != "tb_media_runtime":
            # Observe the real handoff separately, without crediting
            # compatibility playback to native throughput or stopping it
            # before there is a chance to recover a picture.
            pump(1.2)
            report["compatibility_after_fault"] = window_status(page)
        if not video._paused:
            video.set_paused(True)
        pump(.25)
        # Keep late renders separate. Neither the EOF grace nor pause can
        # retroactively turn a missed frame into timed playback throughput.
        report["after_stop"] = window_status(page)
        dump(out/"after-stop-traces.json", session.drain_traces())
        rec.close()
        rec = None
        if observer:
            observation = observer.close()
            observer = None
            report['observer'] = {k:v for k,v in observation.items() if k != 'samples'}
            report['occlusions'] += observation['occlusions']
            pixels.extend((end, code) for start,end,code in observation['samples'])
        report["summary"] = measure(report, traces, samples, signal_copy, pixels)
        checks = validate_trace(SCENE, traces)
        dump(out/"trace-validation.json", checks)
        report["summary"]["source_levels"] = checks["levels"]
        report["summary"]["trace_mismatches"] = len(checks["mismatches"])
        waits = [r["state"]["pending_decode"] for r in samples if r["state"].get("pending_decode")]
        report["summary"]["pending_observations"] = len(waits)
        report["summary"]["longest_wait"] = max(waits, key=lambda d:d.get("wait_us",0),default=None)
        report["waveform_state"] = page.timeline.waveform_state
        report["waveforms"] = {str(k):getattr(v, "published_stage", None)
                               for k,v in getattr(page.timeline, "waveform_caches", {}).items()}
        dump(out/"positions.json", signal_copy)
        audio = loopback(out)
        dump(out/"tones.json", audio)
        m = report["summary"]
        print("summary", m, flush=True)
        gates = dict(
            frame_contents=bool(checks["frames"]) and not checks["mismatches"],
            visible_pixels=not report["screen_probe"] or (
                report["observer"]["playing_image"] and m["desktop_probe"]["visible_code_changes"] > 1
                and not m["desktop_probe"]["out_of_source"] and not report["occlusions"]),
            retained_caption_ownership=report["first"]["owns_captions"] and report["last"]["owns_captions"],
            no_legacy_caption_upload=not report["last"]["caption_uploads"],
            exclusive_text=not any(x["legacy_text"] or x["caption_slots"]
                                   for x in [report["first"], *samples, report["last"]]),
            native_window=bool(m["distinct_epoch_frames"]) and report["last"]["state"]["presented_window"],
            timeline=bool(m["timeline_presents"] and m["timeline_active"] and m["timeline_follow_samples"]
                          and any(r["surface_visible"] for r in samples) and not m["timeline_mismatches"]
                          and not report["last"]["native_failure"]),
            dual_tone=all(x["positive_windows"] for x in audio["tones"].values()),
            wasapi=bool(m["audio_clock_samples"]) and any(
                r["state"]["audio"]["backend"].startswith("WASAPI") for r in samples),
            native_frames=not m["cpu_frame_uploads"] and not report["trace_overflow"]
                          and not report["last"]["state"]["cpu_uploads"],
            signals=bool(report["qt_play"] and signal_copy and not report["qt_errors"]),
            caption_presented=m["captions_drawn"] > 0,
            original_project=bool(report["transitions"] and report["project_size"] == [3840, 2160]
                                  and tuple(video._fps) == (60, 1) and s["duration_ms"] == 10000),
            transition_and_gap=seconds < 10 or all(m["layer_counts"].get(k) for k in [0, 2, 3]))
        gates.update(playback_gates(report))
        report["gates"] = gates
        if not report["screen_probe"]:
            gates.pop("visible_pixels")
        errors.extend(key for key, ok in gates.items() if not ok)
        if edit_check:
            if ctl.backend != "tb_media_runtime":
                raise RuntimeError("Edit check cannot use a fallback transport")
            from studio_edit import verify
            report["edit_check"] = verify(page, out, pump, capture, window_status)
            if digest(SCENE/"project.json") != report["project_hash"]:
                raise RuntimeError("Frozen input changed")
    except Exception:
        fail(*sys.exc_info())
    finally:
        for name, img in shots:
            if not img.save(str(out/name)):
                errors.append(f"could not save {name}")
        for name, rows in [("traces", traces), ("samples", samples), ("barcodes", pixels)]:
            dump(out/f"{name}.json", rows)
        dump(out/"result.json", report)
        for obj in (rec, observer):
            if obj:
                try:
                    obj.close()
                except Exception:
                    fail(*sys.exc_info())
        if page:
            try:
                page.close_page()
                page.close()
                page.deleteLater()
                pump(.35)
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                pump(.7)
            except Exception:
                fail(*sys.exc_info())
        if collector is not None:
            collector.stop()
        ctypes.windll.winmm.timeEndPeriod(1)
        dump(out/"result.json", report)
        print("errors", errors, flush=True)
    return int(bool(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--seconds", type=float, default=10.)
    parser.add_argument("--recorder", type=Path, default=HOST/"tmp/opt-w15-build/debug/examples/process_loopback.exe")
    parser.add_argument("--visible", action="store_true", help="Allow the owned Studio window on the current desktop")
    parser.add_argument("--no-probe", action="store_true", help="Omit all timed screen reads; keep trace and WASAPI checks")
    parser.add_argument("--edit-check", action="store_true", help="Check edit, re-presentation and undo after timing")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not re.fullmatch(r"[\w-]{1,54}", args.tag) or not 1 <= args.seconds <= 10:
        parser.error("Choose a new tag and 1 to 10 seconds")
    out = STUDIO / args.tag
    recorder = args.recorder.resolve()
    if args.child:
        if os.environ.get("TWOBYTEASR_TEST_ROOT") != str(out/"isolated"):
            parser.error("Missing private profile")
        return audit(out, args.seconds, recorder, args.visible, args.no_probe, args.edit_check)
    out.mkdir(parents=True, exist_ok=False)
    probe, env = environment(out, recorder)
    sys.path.insert(0, str(ROOT))
    from scripts.isolated_windows_desktop import run_on_desktop
    command = [probe, "-X", "utf8", Path(__file__).resolve(), args.tag, "--seconds", str(args.seconds),
               "--recorder", recorder, "--child"]
    began = now()
    if args.no_probe:
        command.append("--no-probe")
    if args.edit_check:
        command.append("--edit-check")
    observed, remaining = {}, []
    if args.visible:
        import psutil
        command.append("--visible")
        desk = out/"desktop"
        desk.mkdir()
        with (desk/"stdout.log").open("wb") as stdout, (desk/"stderr.log").open("wb") as stderr:
            child = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=stdout,
                                     stderr=stderr, creationflags=subprocess.CREATE_NO_WINDOW)
            dump(desk/"desktop.json", dict(desktop="current", pid=child.pid, switched=False))
            owner = psutil.Process(child.pid)
            while child.poll() is None and now() - began < 135:
                try:
                    for p in owner.children(recursive=True):
                        observed[p.pid] = p.create_time()
                except psutil.NoSuchProcess:
                    pass
                time.sleep(.25)
            rc = child.poll()
            if rc is None:
                subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=12)
                child.wait(timeout=5)
                rc = 124
            # Never signal an unrelated process after PID reuse.
            for pid, created in observed.items():
                try:
                    p = psutil.Process(pid)
                    if abs(p.create_time()-created) < .001:
                        try:
                            p.wait(timeout=.7)
                        except psutil.TimeoutExpired:
                            remaining.append(pid)
                            p.kill()
                            p.wait(timeout=3)
                except psutil.NoSuchProcess:
                    pass
            if remaining:
                rc = rc or 1
    else:
        rc = run_on_desktop(command, cwd=ROOT, env=env, output=out/"desktop", timeout=135)
    dump(out/"exit.json", dict(status=rc, wall_s=now()-began, observed_children=observed,
                              needed_forced_cleanup=remaining))
    print((out/"desktop/stdout.log").read_text(encoding="utf8", errors="replace")[-1000:])
    print((out/"desktop/stderr.log").read_text(encoding="utf8", errors="replace")[-1000:])
    print("status", rc, "folder", out)
    return int(bool(rc))


if __name__ == "__main__":
    raise SystemExit(main())
