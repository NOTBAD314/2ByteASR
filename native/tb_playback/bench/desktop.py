"""Short, bounded Studio audit on a disposable Windows profile.

Run once for each input/transport. All runtime artefacts stay under the
provided evidence directory. Capture only the test process tree's sound.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import multiprocessing
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CRATE = Path(__file__).resolve().parents[1]
now = time.perf_counter


def graph(media, kind):
    name = {
        "cuts": "cuts-tagged",
        "gap": "h264",
        "trim": "h264",
        "keys": "h264",
        "layers": "h264",
        "lifecycle": "h264",
    }.get(kind, kind)
    movie = media / (name + ".mp4")
    width, height = {"hevc": (3840, 2160), "vfr": (1280, 720)}.get(kind, (1920, 1080))
    duration = {"cuts": 26000, "hevc": 6000, "vfr": 7000}.get(kind, 10000)
    ranges = [(0, duration, 0, duration)]
    if kind == "cuts":
        ranges = [(i, i + 1000, i, i + 1000) for i in range(0, duration, 1000)]
    elif kind == "trim":
        ranges = [(0, 5000, 5000, 10000)]
    elif kind == "gap":
        ranges = [
            (0, 1200, 0, 1200),
            (1200, 2200, 3500, 4500),
            (2800, 3800, 5500, 6500),
            (3800, 4800, 6800, 8800),
            (4800, 6000, 9000, 9600),
        ]
    video, sound, segments = [], [], []
    for i, (a, b, c, d) in enumerate(ranges):
        times = {"timeline_in_ms": a, "timeline_out_ms": b, "source_in_ms": c, "source_out_ms": d}
        rate = (d - c) / (b - a)
        video.append(dict(id=f"v{i}", asset_id="src", playback_rate=rate, **times))
        sound.append(
            dict(
                id=f"a{i}",
                asset_id="src",
                linked_video_clip_id=f"v{i}",
                link_group_id="av1",
                playback_rate=rate,
                **times,
            )
        )
        segments.append(dict(id=f"v{i}", source_path=str(movie), **times))
    tracks = [{"id": "A1", "name": "A1", "linked_video_track_id": "V1", "locked": False, "clips": sound}]
    state = {"primary_video_track_id": "V1"}
    if kind in ("gap", "keys", "layers"):
        extra = [
            dict(row, id=f"b{i}", linked_video_clip_id="", link_group_id="", stream_index=1)
            for i, row in enumerate(sound)
        ]
        tracks.append({"id": "A2", "name": "A2", "locked": False, "clips": extra})
        state.update(audio_master_mode="mix_all", audio_track_gain_db={"A2": -6.0})
    cues = (
        []
        if kind == "cuts"
        else [
            {"id": "test", "speaker_id": "S00", "start_ms": 0, "end_ms": 1150, "text": "窗内字幕测试"},
            {"id": "test2", "speaker_id": "S00", "start_ms": 3000, "end_ms": 3900, "text": "第二句"},
        ]
    )
    pictures = [{"id": "V1", "name": "V1", "locked": False, "clips": video}]
    effects = {}
    if kind == "layers":
        from twobyteasr.caption_style.effect_dsl import validate_effect

        effects["moving"] = validate_effect(
            {
                "motion_override": True,
                "entry": {"type": "char_wave"},
                "exit": {"type": "char_drop_out"},
                "loop": {"type": "loop_wave"},
            }
        )
        for i, cue in enumerate(cues):
            cue.update(
                effect_id="moving",
                start_ms=0,
                end_ms=5800,
                text=("工作台原生预览", "双轨 · 画中画 · 双层字幕")[i],
            )
        video[0]["effects"] = {
            "redactions": [
                {
                    "id": "privacy",
                    "kind": "solid",
                    "color": "#203040",
                    "start_ms": 0,
                    "end_ms": 5100,
                    "keyframes": [{"t": 0, "x": 0.11, "y": 0.34, "w": 0.22, "h": 0.18}],
                }
            ]
        }
        pictures.append(
            {
                "id": "V2",
                "name": "V2",
                "locked": False,
                "z_index": 1,
                "clips": [
                    {
                        "id": "pip",
                        "asset_id": "src",
                        "timeline_in_ms": 0,
                        "timeline_out_ms": 6000,
                        "source_in_ms": 3000,
                        "source_out_ms": 9000,
                        "audio_enabled": False,
                        "transform": {
                            "scale_x": 0.31,
                            "scale_y": 0.31,
                            "position_x": 0.80,
                            "position_y": 0.38,
                            "opacity": 1.0,
                        },
                    }
                ],
            }
        )
    return {
        "schema_version": 1,
        "effects": effects,
        "project_id": "w10-" + kind,
        "cues": cues,
        "media": {"path": str(movie), "width": width, "height": height, "duration_ms": duration},
        "media_pool": [
            {
                "asset_id": "src",
                "canonical_source": str(movie),
                "duration_ms": duration,
                "video_metadata": {
                    "has_video": True,
                    "width": width,
                    "height": height,
                    "fps": 60,
                    "vfr": kind == "vfr",
                },
                "audio_metadata": {"has_audio": True, "sample_rate": 48000, "channels": 2},
            }
        ],
        "render_settings": {"_cue_domain": "timeline", "fps": 60},
        "speakers": [{"id": "S00", "name": "测试"}],
        "studio_state": state,
        "edit_sequence": {
            "version": 1,
            "source_path": str(movie),
            "source_duration_ms": duration,
            "video_track_locked": False,
            "segments": segments,
        },
        "av_track_groups": [{"id": "av1", "video_track_id": "V1", "audio_track_id": "A1", "linked": True}],
        "video_tracks": pictures,
        "audio_tracks": tracks,
    }


def dump(path, value):
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False, default=str), encoding="utf-8")


def snapshot():
    """The complete process tree. Never write IPC endpoints or argv to disk."""
    import psutil
    import win32pdh as pdh

    top = psutil.Process()
    by_pid = {p.pid: p.name for p in multiprocessing.active_children()}
    processes = {}
    for p in [top, *top.children(recursive=True)]:
        try:
            cmd = p.cmdline()
            role = (
                "Studio"
                if p.pid == top.pid
                else by_pid.get(p.pid) or (cmd[cmd.index("-m") + 1] if "-m" in cmd else p.name())
            )
            processes[p.pid] = {
                "pid": p.pid,
                "ppid": p.ppid(),
                "created": p.create_time(),
                "role": role,
                "handles": p.num_handles(),
                "threads": p.num_threads(),
                "rss": p.memory_info().rss,
                "dedicated": 0,
                "shared": 0,
                "committed": 0,
            }
        except (psutil.Error, IndexError):
            pass
    query = pdh.OpenQuery()
    error = ""
    try:
        obj = "GPU Process Memory"
        _, items = pdh.EnumObjectItems(None, None, obj, pdh.PERF_DETAIL_WIZARD)
        counters = []
        for instance in set(items):
            parts = instance.split("_")
            if len(parts) < 3 or parts[0] != "pid" or int(parts[1]) not in processes:
                continue
            for counter, field in (
                ("Dedicated Usage", "dedicated"),
                ("Shared Usage", "shared"),
                ("Total Committed", "committed"),
            ):
                path = pdh.MakeCounterPath((None, obj, instance, None, -1, counter))
                counters.append((int(parts[1]), field, pdh.AddEnglishCounter(query, path)))
        if not counters:
            raise RuntimeError("no process GPU counters")
        pdh.CollectQueryData(query)
        for pid, field, c in counters:
            value = pdh.GetFormattedCounterValue(c, pdh.PDH_FMT_LARGE)[1]
            processes[pid][field] += value
    except (OSError, RuntimeError, ValueError, pdh.error) as exc:
        error = str(exc)
    finally:
        pdh.CloseQuery(query)
    from dxgi_usage import dxgi_usage

    try:
        controller = dxgi_usage()
    except OSError as exc:
        controller = {"unavailable": str(exc)}
    total = {
        k: sum(p[k] for p in processes.values())
        for k in ("handles", "threads", "rss", "dedicated", "shared", "committed")
    }
    return dict(
        processes=list(processes.values()),
        count=len(processes),
        gpu_counter_error=error,
        dxgi_host=controller,
        **total,
    )


class Capture:
    def __init__(self, widget):
        import win32gui

        from twobyteasr.acceptance.visible_playback_audit import ScreenPixels

        hwnd = int(widget.winId())
        x, y = win32gui.ClientToScreen(hwnd, (0, 0))
        _, _, w, h = win32gui.GetClientRect(hwnd)
        scale = min(w / 16, h / 9)
        self.centres = [round((w - 16 * scale) / 2 + (2 * i + 1) * 16 * scale / 24) for i in range(12)]
        self.rect = x, y, w, h
        self.screen = ScreenPixels(x, y + round((h - 9 * scale) / 2 + 9 * scale / 16) - 1, w, 3)
        self.widget = widget

    def frame(self):
        a = self.screen.grab()
        bars = a[1, self.centres, :3].mean(axis=1)
        if any(60 < l < 185 for l in bars):
            return -1
        return sum(int(b > 128) << i for i, b in enumerate(bars))

    def save(self, path):
        from PySide6.QtGui import QImage

        from twobyteasr.acceptance.visible_playback_audit import ScreenPixels

        x, y, w, h = self.rect
        c = ScreenPixels(x, y, w, h)
        try:
            pixels = c.grab()
            QImage(pixels.data, w, h, 4 * w, QImage.Format_RGB32).copy().save(str(path))
        finally:
            c.close()

    def close(self):
        self.screen.close()


class Loopback:
    def __init__(self, folder):
        self.prefix = folder / "loopback"
        cmd = [
            str(CRATE / "target/release/examples/process_loopback.exe"),
            str(os.getpid()),
            "150000",
            str(self.prefix),
        ]
        self.p = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        import threading

        ready = threading.Event()

        def listen():
            if self.p.stdout.readline().startswith(b"READY"):
                ready.set()

        t = threading.Thread(target=listen, daemon=True)
        t.start()
        if not ready.wait(6):
            self.p.kill()
            self.p.wait(3)
            raise RuntimeError("process audio loopback failed to open")
        t.join(1)

    def close(self):
        try:
            _, stderr = self.p.communicate(b"stop\n", timeout=6)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(3)
            raise
        if self.p.returncode:
            raise RuntimeError(stderr.decode("utf8", "replace"))


class Audit:
    def __init__(self, out, kind):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication

        from twobyteasr.studio.studio_ui import SubtitleStudioPage

        self.app = QApplication.instance() or QApplication([])
        import gc

        # Mirror app/ui.py when measuring the desktop app's collection policy.
        if os.environ.get("W10_APP_GC") == "1":
            from twobyteasr.playback.playback_gc_budget import (
                install_gui_thread_collector,
            )

            self.collector = install_gui_thread_collector(self.app)
        else:
            self.collector = None
        self.collections = []

        def observe(phase, info):
            if info.get("generation") == 2:
                self.collections.append((now(), phase))

        self.observe_gc = observe
        gc.callbacks.append(self.observe_gc)
        self.out = out
        self.kind = kind
        self.events = []
        self.report = {
            "kind": kind,
            "flag": os.environ["TWOBYTEASR_NATIVE_PLAYBACK"],
            "gui_collector": self.collector is not None,
            "full_gc": self.collections,
            "pid": os.getpid(),
            "errors": [],
            "resources": {},
            "events": self.events,
        }
        self.page = SubtitleStudioPage()
        self.video = self.page.video
        self.timeline = self.page.timeline
        self.page.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.page.resize(1320, 820)
        self.pixels = None
        self.rec = None

    def pump(self, seconds, pred=None):
        stop = now() + seconds
        while now() < stop:
            self.app.processEvents()
            if pred and pred():
                return True
            time.sleep(0.001)
        return False

    def key(self, key):
        from PySide6.QtTest import QTest

        self.timeline.setFocus()
        QTest.keyClick(self.timeline, key)

    def state(self):
        c = self.video.controller
        if hasattr(c, "engine") and c.engine:
            return c.engine.poll_state()
        a = self.page.audio_engine.telemetry_snapshot()
        o = c.observed_properties() if c else {}
        return {
            "position_ms": self.timeline.playhead_ms,
            "playing": not self.video._paused,
            "paused": o.get("pause"),
            "pts_ms": (o.get("time-pos") or 0) * 1000,
            "seeking": o.get("seeking"),
            "audio": {
                k: a.get(k)
                for k in (
                    "state",
                    "processed_us",
                    "sink_consumed_bytes",
                    "estimated_source_ms",
                    "underruns",
                    "drift_ms",
                )
            },
        }

    def record(self, tag, **extra):
        row = dict(
            tag=tag,
            qpc=now(),
            timeline_ms=self.timeline.playhead_ms,
            paused=self.video._paused,
            eof=self.video.at_eof,
            mode=self.page._playback_mode,
            code=self.pixels.frame(),
            state=self.state(),
            **extra,
        )
        self.events.append(row)
        print(
            tag,
            row["timeline_ms"],
            row["code"],
            row["paused"],
            row["state"].get("backend", "mpv"),
            row["state"].get("fallback_reason", ""),
            flush=True,
        )
        return row

    def open(self):
        page = self.page
        data = graph(self.out.parent / "media", "cuts" if self.kind == "pause" else self.kind)
        fixture = self.out / "fixture.2byteproj"
        dump(fixture, data)
        page.show()
        page.activateWindow()
        self.pump(0.2)
        self.report["resources"]["constructed"] = snapshot()
        t = now()
        page.open_project(str(fixture), skip_dirty_guard=True)
        ready = self.pump(
            35.0,
            lambda: (
                page.project is not None
                and self.video.controller
                and self.video._startup_state == "READY"
                and not page._readiness.active
            ),
        )
        self.report["open_ms"] = (now() - t) * 1000
        if not ready:
            raise RuntimeError(
                f"opening failed {self.video._startup_state} {page.save_state.text()} {self.video.toolTip()}"
            )
        if bool(getattr(self.video, "native_playback", False)) != (self.report["flag"] == "1"):
            raise RuntimeError("factory did not select requested transport")
        self.pump(0.6)
        self.pixels = Capture(self.video)
        self.report["rect"] = self.pixels.rect
        self.report["resources"]["open"] = snapshot()
        self.record("open")
        self.pixels.save(self.out / "first.png")
        from twobyteasr.playback.native_plan import project_edl

        dump(self.out / "plan.json", project_edl(page.project))

    def close(self):
        from PySide6.QtCore import QCoreApplication, QEvent

        if self.rec:
            self.rec.close()
            self.rec = None
        if self.pixels:
            self.pixels.close()
        start = now()
        self.page.close_page()
        self.report["close_dispatch_ms"] = (now() - start) * 1000
        self.page.close()
        self.page.deleteLater()
        self.pump(0.5)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.pump(1.0)
        self.report["resources"]["after_page"] = snapshot()
        import gc

        gc.callbacks.remove(self.observe_gc)
        if self.collector is not None:
            self.collector.stop()

    def flush(self):
        dump(self.out / "result.json", self.report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "kind", choices=["h264", "hevc", "vfr", "cuts", "gap", "keys", "trim", "layers", "lifecycle", "pause"]
    )
    parser.add_argument("flag", choices=["0", "1"])
    parser.add_argument("--count", type=int, default=50)
    args = parser.parse_args()
    out = args.directory.resolve()
    if "tmp" not in [x.lower() for x in out.parts] or out.parent.name != "opt-w10-evidence":
        parser.error("choose a fresh run under tmp/opt-w10-evidence")
    out.mkdir(exist_ok=False)
    sys.path.insert(0, str(ROOT))
    tools = out.parents[2] / "tools"
    os.environ.update(
        TWOBYTEASR_TEST_ROOT=str(out),
        TWOBYTEASR_NATIVE_PLAYBACK=args.flag,
        QT_QPA_PLATFORM="windows",
        LOCALAPPDATA=str(out / "local"),
        APPDATA=str(out / "roaming"),
        TWOBYTEASR_MPV=str(tools / "mpv" / "mpv.exe"),
        TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
        **{"2BYTEASR_USER_DATA_ROOT": str(out / "local")},
    )
    import pywin32_bootstrap  # noqa: F401 - register DLLs in the embedding host

    from twobyteasr.test_isolation import install

    install()
    from PySide6.QtCore import QSettings

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(out / "qsettings"))

    def exception(t, e, tb):
        with (out / "exceptions.txt").open("a", encoding="utf8") as log:
            traceback.print_exception(t, e, tb, file=log)
        errors.append(str(e))

    errors = []
    sys.excepthook = exception
    winmm = ctypes.windll.winmm
    winmm.timeBeginPeriod(1)
    audit = None
    try:
        audit = Audit(out, args.kind)
        audit.open()
        if args.kind == "cuts":
            from actions import cuts

            cuts(audit, min(args.count, 20))
        elif args.kind == "pause":
            from actions import immediate_q

            immediate_q(audit)
        elif args.kind == "lifecycle":
            from actions import lifecycle

            lifecycle(audit)
        elif args.kind == "layers":
            from actions import layers

            layers(audit)
        elif args.kind == "keys":
            from actions import keys

            keys(audit)
        elif args.kind in ("gap", "trim"):
            from actions import seams

            seams(audit)
        else:
            from actions import seeks

            seeks(audit, args.count)
    except Exception as e:  # noqa: BLE001 - record failed trials, exit nonzero
        errors.append(str(e))
        traceback.print_exc()
    finally:
        if audit:
            try:
                audit.close()
            except Exception as e:  # noqa: BLE001 - record failed trials, exit nonzero
                errors.append(str(e))
                traceback.print_exc()
            audit.report["errors"] = errors
            audit.flush()
        winmm.timeEndPeriod(1)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
