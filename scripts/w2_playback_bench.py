"""Synthetic playback A/B. Run from the tree under test with a fresh --output JSON in tmp.

--headed adds a private Windows desktop, Studio, the Document worker and mpv.
The observation benchmark uses decoded PTS, not predictions of decoder speed.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from types import SimpleNamespace

TREE = Path.cwd().resolve()
sys.path[:0] = [str(TREE), str(TREE / "scripts")]


def synthesize(folder, ffmpeg):
    """Share the encoded files between the two trees, including their exact timestamps."""
    folder.mkdir(exist_ok=True)
    paths = []
    bands = ["drawbox=0:140:640:80:black:fill"]
    for i in (0, *range(2, 14), 15):
        test = "" if i in (0, 15) else f":enable='bitand(n,{1 << (i-2)})'"
        bands.append(f"drawbox={40*i}:140:40:80:white:fill{test}")
    for name, fps, select in [("barcode", 25, ["-vf", ",".join(bands)]), ("irregular", 60,
                              ["-vf", "select='mod(n,3)*mod(n,5)'", "-fps_mode", "vfr"])]:
        path = folder / f"{name}.mp4"
        if not path.exists():
            part = folder / f"{name}.part.mp4"
            subprocess.run([str(ffmpeg), "-nostdin", "-y", "-loglevel", "error",
                            "-f", "lavfi", "-i", f"testsrc2=s=640x360:r={fps}:d=8",
                            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=8", *select,
                            "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast",
                            "-g", str(fps), "-c:a", "aac", str(part)], check=True, timeout=30)
            part.replace(path)
        paths.append(path)
    return paths


def stats(rows):
    ordered = sorted(rows)
    return dict(n=len(rows), p50=ordered[math.ceil(len(rows) * .5) - 1],
                p95=ordered[math.ceil(len(rows) * .95) - 1], maximum=ordered[-1], samples=rows)


def hot_path(paths):
    import av
    from PySide6.QtCore import QObject
    from twobyteasr.playback.playback_clock import PlaybackClock
    from twobyteasr.playback.playback_plan import playback_plan
    from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, StudioCue, SubtitleProject
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin

    class Page(StudioPlaybackFlowMixin, StudioVideoFlowMixin, QObject):
        def _multitrack_preview_target(self, at):
            return None  # a gap with no following picture within one frame

    class Pool(list):
        scans = 0

        def __iter__(self):
            self.scans += 1
            return super().__iter__()

    primary, uneven = map(str, paths)
    with av.open(uneven) as movie:
        pts = [float(frame.pts * frame.time_base * 1000) for frame in movie.decode(video=0)][:120]
    assert len({round(b - a, 2) for a, b in zip(pts, pts[1:])}) >= 2
    p = SubtitleProject(media=StudioMedia(path=primary, duration_ms=8000, width=640, height=360),
                        cues=[StudioCue("a", 0, 6500, "first"), StudioCue("b", 6500, 7500, "second")])
    p.validate()
    p.render_settings["fps"] = 30
    p.media_pool[0].video_metadata.update(fps=25, vfr=False)
    p.media_pool = Pool([MediaAsset(f"m{i}", f"unused{i}.mp4") for i in range(10_000)] +
                        [*p.media_pool, MediaAsset("uneven", uneven, duration_ms=8000,
                                                video_metadata=dict(fps=60, vfr=True))])
    page = Page()
    page.project = p
    page.timeline = SimpleNamespace(playhead_ms=0)
    page.session = SimpleNamespace(runtime=state_for(p))
    page._active_video_preview_source_path = uneven
    clock = PlaybackClock(now=0.)
    page.video = SimpleNamespace(_paused=False, _playback_rate=1., _media_has_video=True,
                                 _media_path=uneven, _playback_clock=clock, _observe_cached_video_clock=lambda: None)
    playback_plan(p)
    costs, errors = [], []
    for i, at in enumerate(pts):
        now = at / 1000
        _, accepted, reason = clock.observe(at, source_generation=0, actor_sequence=i+1, now=now,
                                             observed_monotonic_ts=now, playback_rate=1., paused=False,
                                             seeking=False, decoder_owned=True)
        assert accepted, reason
        clock.sample_presentation(now=now + .009)
        page.timeline.playhead_ms = round(at + 9)
        if not i:
            p.media_pool.scans = 0
        start = perf_counter()
        sample = page._caption_sample_ms()
        page._arm_caption_boundary(at)
        page._caption_observation_ready(dict(source_generation=0, actor_sequence=i+1))
        page._subframe_seam_target(at)
        costs.append(round((perf_counter()-start)*1000, 5))
        errors.append(abs(float(sample) - at))
    return dict(tick_ms=stats(costs), media_pool_scans=p.media_pool.scans, frames=len(pts), pts_ms=pts,
                pts_error_ms=stats(errors), mismatches=sum(d > .001 for d in errors))


def project(paths, home):
    from verify_document_matched import fixture
    src, uneven = paths
    data = fixture(src, 16, 4)
    data["media"].update(duration_ms=8000, width=640, height=360)
    data["edit_sequence"]["source_duration_ms"] = 8000
    asset = data["media_pool"][0]
    asset.update(duration_ms=8000)
    asset["video_metadata"].update(width=640, height=360)
    data["media_pool"].append(dict(asset, asset_id="irreg", canonical_source=str(uneven),
                                   video_metadata=dict(width=640, height=360, fps=60, vfr=True)))
    for i, (start, end) in enumerate(((0, 2200), (2200, 2800), (2800, 5000), (5000, 8000))):
        for track in ("video_tracks", "audio_tracks", "edit_sequence"):
            clip = (data[track]["segments"] if track == "edit_sequence" else data[track][0]["clips"])[i]
            clip.update(timeline_in_ms=start, source_in_ms=start, timeline_out_ms=end, source_out_ms=end)
            if i == 3:
                if track == "edit_sequence":
                    clip.update(source_path=str(uneven))
                else:
                    clip.update(asset_id="irreg")
    for i, cue in enumerate(data["cues"]):
        cue.update(start_ms=500*i, end_ms=500*(i+1), text=f"第 {i+1} 张字幕卡")
    path = home / "playback.2byteproj"
    path.write_text(json.dumps(data), "utf-8")
    return path

def window_trial(paths, home):
    from PySide6.QtCore import QTimer, QEventLoop, QPoint
    from verify_document_matched import decode
    from PySide6.QtWidgets import QMainWindow
    from twobyteasr.projects.unified_document import attached, release
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_track_delete import delete_clips

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def wait(test, limit=5):
        deadline = perf_counter() + limit
        while not test():
            if perf_counter() > deadline:
                raise TimeoutError(str((test, result["errors"], page.save_state.text())))
            pump(5)

    window, page = QMainWindow(), SubtitleStudioPage()
    window.setCentralWidget(page)
    video, timeline = page.video, page.timeline
    worker = Path(os.environ["TWOBYTE_DOCUMENT_EXE"])
    result = dict(errors=[], worker_sha256=hashlib.sha256(worker.read_bytes()).hexdigest())
    video.error.connect(lambda text: result["errors"].append(str(text)))

    def desktop_frame():
        width = min(video.width(), round(video.height()*16/9))
        origin = video.mapToGlobal(QPoint((video.width()-width)//2, video.height()//2))
        screen = video.screen()
        origin -= screen.geometry().topLeft()
        strip = screen.grabWindow(0, origin.x(), origin.y(), width, 2).toImage()
        return decode(strip), strip.pixelColor(strip.width()//2, 0).green() if not strip.isNull() else None

    def play(until):
        initial_ms = int(timeline.playhead_ms)
        first_pts = first_visible = None
        before = video.controller.observed_properties()
        start_pts = (before.get("video-frame-info") or {}).get("pts")
        counters = ("frame-drop-count", "decoder-frame-drop-count", "vo-delayed-frame-count")
        scene = getattr(page, "_caption_scene", None)
        warmed = len(scene.frames) if scene is not None else None
        desktop = []
        start = perf_counter()
        rows, tick = [], []
        last = start
        page._toggle_playback()
        while timeline.playhead_ms < until:
            pump(5)
            now = perf_counter()
            if now-start > 12:
                raise TimeoutError(str((rows[-3:], result["errors"], page.save_state.text())))
            tick.append(round(1000*(now-last), 2))
            last = now
            at = int(timeline.playhead_ms)
            props = video.controller.observed_properties()
            pts = (props.get("video-frame-info") or {}).get("pts")
            if first_pts is None and pts is not None and pts > (start_pts or 0):
                first_pts = [round((now-start)*1000, 2), pts]
            if (first_visible is None and now-start < 2) or 2080 <= at <= 3000:
                frame, level = desktop_frame()
                desktop.append([round((perf_counter()-start)*1000, 2), at, frame, level])
                if first_visible is None and frame is not None and frame > initial_ms//40:
                    first_visible = desktop[-1]
            if not rows or rows[-1][1] != at:
                telemetry = page.audio_engine._telemetry
                rows.append([round(1000*(now-start), 2), at,
                             props.get("time-pos"), page._playback_mode, telemetry.get("drift_ms"),
                             telemetry.get("underruns"), pts, float(page._caption_sample_ms())])
        page._toggle_playback()
        wait(lambda: video._paused)
        return dict(first_advance_ms=next(r[0] for r in rows if r[1] > initial_ms),
                    first_changed_frame_pts=first_pts, first_changed_desktop=first_visible,
                    desktop=desktop, desktop_columns=["elapsed_ms", "project_ms", "frame", "green"],
                    prepared_captions=warmed, counters={k: [before.get(k), props.get(k)] for k in counters},
                    event_loop_ms=stats(tick), samples=rows,
                    columns=["elapsed_ms", "project_ms", "mpv_s", "mode", "audio_drift_ms", "underruns", "frame_pts_s", "caption_ms"])

    try:
        page.open_project(project(paths, home))
        window.resize(1440, 900)
        window.show()
        wait(lambda: page.project and attached(page.project) and video.controller and video.controller.running
             and getattr(getattr(page, "_readiness", None), "ready", True) and page.isVisible(), 45)
        result["first"] = play(1200)
        page._seek(.25)
        wait(lambda: not video._playback_clock.exact_seek_pending and timeline.playhead_ms < 500)
        pump(200)
        assert window.grab().save(str(home/"first.png"))
        start = perf_counter()
        delete_clips(page, "V1", ["v1"])
        cut = page._cut_preview

        def bound():
            return cut.bound is not None and cut.current() and any(not r.path for r in cut.bound[1].runs)

        assert [c.id for c in page.project.video_tracks[0].clips] == ["v0", "v2", "v3"]
        result["delete_dispatch_ms"] = (perf_counter()-start)*1000
        wait(bound)
        result["delete_to_gap_list_bound_ms"] = (perf_counter()-start)*1000
        wait(lambda: not video._playback_clock.exact_seek_pending and video._paused)
        result["gap"] = play(5900)
        rows = result["gap"]["samples"]
        before = max(r[0] for r in rows if r[1] < 2200)
        after = min(r[0] for r in rows if r[1] >= 2800)
        result["gap_crossing_ms"] = after-before
        result["gap_max_tick_ms"] = max(b[0]-a[0] for a,b in zip(rows, rows[1:]) if 2050 <= a[1] <= 2900)
        assert window.grab().save(str(home/"after-gap.png"))
        return result
    finally:
        window.hide()
        if page.project:
            current = page.project
            page.close_page()
            release(current)
        pump(300)


def run(args, home, paths):
    if args.headed:
        from unified_sandbox import install
        home = install(os.environ["TWOBYTE_UNIFIED_HOME"])
        args.output = home / "result.json"
    from twobyteasr import test_isolation
    test_isolation.install_pytest_network_guard()
    test_isolation.require_isolated_paths("w2-playback")
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    result = dict(tree=str(TREE), platform=app.platformName(),
                  media_sha256=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths],
                  hot=hot_path(paths))
    args.output.write_text(json.dumps(result), "utf-8")
    if args.headed:
        result["window"] = window_trial(paths, home)
        args.output.write_text(json.dumps(result), "utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output = args.output.resolve()
    home = args.output.with_suffix("")
    if args.output.suffix != ".json" or "tmp" not in home.parts or args.output.exists():
        parser.error("use a fresh JSON output below tmp")
    if not args.inside:
        home.mkdir(parents=True)
        if args.headed:
            from unified_sandbox import BASE
            home = BASE / "opt-w2-clock" / home.name
            home.mkdir(parents=True)
        for key in ("LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "2BYTEASR_USER_DATA_ROOT"):
            folder = home / key.lower()
            folder.mkdir()
            os.environ[key] = str(folder)
        os.environ.update(TWOBYTEASR_TEST_ROOT=str(home), TWOBYTE_UNIFIED_HOME=str(home),
                          TWOBYTE_UNIFIED_STUDIO="1", TUBAI_JOURNAL_MODE="native",
                          QT_QPA_PLATFORM="windows" if args.headed else "offscreen",
                          PYTHONPATH=str(TREE), TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
                          HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    paths = synthesize(args.output.parent / "media", os.environ.get("TWOBYTEASR_FFMPEG", "ffmpeg"))
    if args.headed and not args.inside:
        from isolated_windows_desktop import run_on_desktop
        command = [sys.executable, "-B", "-X", "utf8", Path(__file__).resolve(),
                   "--output", args.output, "--headed", "--inside"]
        code = run_on_desktop(command, cwd=TREE, env=os.environ.copy(), output=home/"logs", timeout=100)
        if (home / "result.json").is_file():
            args.output.write_bytes((home / "result.json").read_bytes())
        if code:
            print((home/"logs/stderr.log").read_text("utf-8", "replace")[-2400:])
        raise SystemExit(code)
    run(args, home, paths)


if __name__ == "__main__":
    main()
