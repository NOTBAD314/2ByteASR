"""Bounded headed Studio edit benchmark. Use an absolute TWOBYTE_TIMELINE_DLL to opt in.

Run in a fresh process for each configuration. With a paused 100-second fixture,
trim 80 ms from the third clip repeatedly. Exercise the same first two clips at
each depth, branching after undo. Timings cover QTest dispatch and two Qt event
turns. --frames separately reads a source-frame barcode from the visible desktop.
"""
from __future__ import annotations

import argparse
import cProfile
import gc
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


def stats(values):
    values = sorted(values)
    return dict(n=len(values), p50=values[math.ceil(.5 * len(values))-1],
                p95=values[math.ceil(.95 * len(values))-1],
                p99=values[math.ceil(.99 * len(values))-1], maximum=values[-1])


def summarize(rows):
    result = {}
    for name in sorted({row['name'] for row in rows}):
        samples = [row for row in rows if row['name'] == name]
        result[name] = {field: stats(row[field] for row in samples if field in row)
                        for field in ('dispatch', 'first_turn', 'elapsed', 'gc_ms', 'timeline_ms', 'state_ms',
                                      'ready_ms', 'last_timeline_ms', 'post_dispatch_ms', 'seek_post_ms',
                                      'deferred_ui_ms', 'correct_frame_ms', 'rss')
                        if any(field in row for row in samples)}
        result[name].update(native_commands=sum(row['native'] for row in samples),
                            without_paint=sum(not row['paints'] for row in samples))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--steps', type=int, choices=[0, 50, 100, 200, 300, 500], default=50)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--cues', type=int, default=50)
    parser.add_argument('--profile', action='store_true', help='Profile measured actions. Do not compare these timings.')
    parser.add_argument('--frames', action='store_true', help='Read a desktop or mpv video barcode after the timed turns')
    parser.add_argument('--heap', action='store_true', help='Inspect tracked types outside timed operations')
    parser.add_argument('--baseline', action='store_true', help='Stage 2 probes only')
    args = parser.parse_args()
    if args.baseline and (args.profile or args.frames):
        parser.error('Run --baseline separately')
    if not (1 <= args.repeat <= 50 and 1 <= args.cues <= 10000):
        parser.error('Choose 1–50 repeats and 1–10000 cues')
    target = args.output.resolve() / str(time.time_ns())
    target.mkdir(parents=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if args.frames:
        bundled = Path(__file__).resolve().parents[3]/'tools/mpv/mpv.exe'
        if bundled.is_file():
            os.environ.setdefault('TWOBYTEASR_MPV', str(bundled))
    os.environ.update(LOCALAPPDATA=str(target/'local'), APPDATA=str(target/'roaming'),
                      TEMP=str(target), TMP=str(target), **{'2BYTEASR_USER_DATA_ROOT': str(target/'data')})
    import psutil
    import PySide6.QtCore as core
    from PySide6.QtCore import QSettings, Qt, QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow

    class IsolatedSettings(QSettings):
        def __init__(self, *args, **kwargs):
            if len(args) > 1 and isinstance(args[1], str):
                super().__init__(str(target/'prefs.ini'), QSettings.Format.IniFormat)
            else:
                super().__init__(*args, **kwargs)

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(target))
    core.QSettings = IsolatedSettings
    from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_selection import ClipSelection
    from rust_trace_studio import DetailedApp, Trace, barcode, top20
    app = DetailedApp([]) if args.profile else QApplication([])
    trace = None if args.baseline else Trace(SubtitleStudioPage)
    if args.profile:
        app.trace = trace
    assert app.platformName() == 'windows'
    print('output', target, flush=True)
    source = target / 'movie.mp4'
    subprocess.run([str(ffmpeg_tool()), '-loglevel', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=s=320x180:r=25:d=100', '-f', 'lavfi', '-i', 'anullsrc=d=100:r=48000',
                    *(['-vf', barcode()] if args.frames else []),
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '25', '-c:a', 'aac', str(source)],
                   check=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    step = 40000 // args.cues
    project = SubtitleProject(StudioMedia(str(source), duration_ms=100000, width=320, height=180),
                              cues=[StudioCue(f'cue{i}', 60000+i*step, 60000+i*step+step//2, f'Line {i}')
                                    for i in range(args.cues)])
    project.validate()
    project.media_pool[0].video_metadata.update(width=320, height=180, fps=25, vfr=False)
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    for ms in (4000, 8000):
        clip_edit_command(project, 'V1', 'split', clip_id=project.video_tracks[0].clips[-1].id, time_ms=ms).redo()
    path = save_project(project, target/'latency.2byteproj')
    window = QMainWindow()
    if args.frames:
        window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    page = SubtitleStudioPage()
    window.setCentralWidget(page)
    window.resize(1440, 925)
    t = page.timeline
    if trace:
        trace.attach(page)
        if args.frames:
            trace.capture_dir = target
    rows = []
    profiles = {}
    proc = psutil.Process()
    gc_ms = 0
    gc_start = 0
    clock = time.perf_counter
    deadline = clock()+210

    def measure_gc(phase, info):
        nonlocal gc_ms, gc_start
        if phase == 'start':
            gc_start = clock()
        else:
            gc_ms += (clock()-gc_start)*1000
            if trace and trace.current is not None and gc_start >= trace.begin:
                trace.span('GC', gc_start, [info['generation'], info['collected']])

    def geometry():
        return tuple((c.id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms)
                     for track in (*page.project.video_tracks, *page.project.audio_tracks) for c in track.clips)

    def key(code, mods=Qt.NoModifier):
        return lambda: QTest.keyClick(t, code, mods)

    def measure(name, action, diff=0):
        if clock() > deadline:
            raise TimeoutError('Studio budget exceeded')
        index = page.undo_stack.index()
        gc_before = gc_ms
        paints.clear()
        bucket = name
        if args.profile and bucket not in profiles:
            profiles[bucket] = cProfile.Profile()
        profile = profiles.get(bucket)
        if profile:
            profile.enable()
        start = trace.start(f'{target.name}-{len(rows):05d}') if trace else clock()
        action()
        sent = clock()
        if trace:
            trace.post()
        app.processEvents()
        frame = clock()
        app.processEvents()
        end = clock()
        measured_gc = gc_ms-gc_before
        paint_count = len(paints)
        if trace and args.frames:
            trace.wait_frame()
        extra = trace.finish((sent, end)) if trace else {}
        if profile:
            profile.disable()
        assert page.undo_stack.index() == index + diff, (name, index, page.undo_stack.index(),
                                                         page.save_state.text(), t.clip_selection(), t.playhead_ms)
        command = page.undo_stack.command(index if diff > 0 else index-1) if diff else None
        rows.append(dict(depth=depth, name=name, index=index, native=bool(getattr(command, '_rust_edit', None)),
                         dispatch=round(1000*(sent-start), 3), first_turn=round(1000*(frame-start), 3),
                         elapsed=round(1000*(end-start), 3), paints=paint_count, gc_ms=round(measured_gc, 3),
                         rss=proc.memory_info().rss, **extra))

    def click(at):
        return lambda: QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, at)

    def point(ms):
        return QPoint(round(t._time_to_x(ms)), round(t._video_track_rect('V1').center().y()))

    def reset():
        t.set_tool_mode('selection')
        t._publish_clip_selection(ClipSelection())
        t.set_visible_window(0, 14000)
        t.setFocus()
        app.processEvents()

    def marquee():
        speaker = next(iter(t._track_layout()[0].values()))
        start = QPoint(point(500).x(), round(speaker.center().y()))
        end = point(6500)
        QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(t, end)
        QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, end)

    def probe():
        reset()
        measure('marquee', marquee)
        assert len(t.clip_selection().video_ids) == 2, t.clip_selection()
        for name in ('split', 'delete', 'ripple', 'Q', 'W'):
            reset()
            before = geometry()
            if name == 'split':
                t.set_tool_mode('razor')
                QTest.mouseMove(t, point(1000))
                app.processEvents()
                measure('razor_hover', lambda: QTest.mouseMove(t, point(2000)))
                measure(name, click(point(2000)), 1)
                t.set_tool_mode('selection')
            elif name in ('delete', 'ripple'):
                measure('select', click(point(6000)))
                assert page.project.video_tracks[0].clips[1].id in t.clip_selection().video_ids
                measure(name, key(Qt.Key_Delete, Qt.ShiftModifier if name == 'ripple' else Qt.NoModifier), 1)
            else:
                t.set_playhead(2000)
                measure(name, key(Qt.Key_Q if name == 'Q' else Qt.Key_W), 1)
            after = geometry()
            assert before != after, name
            measure('undo', key(Qt.Key_Z, Qt.ControlModifier), -1)
            assert geometry() == before, name
            measure('redo', key(Qt.Key_Y, Qt.ControlModifier), 1)
            assert geometry() == after, name
            measure('undo', key(Qt.Key_Z, Qt.ControlModifier), -1)
            assert geometry() == before, name

    paints = []

    class Observer(core.QObject):
        def eventFilter(self, obj, event):
            if event.type() == core.QEvent.Paint:
                paints.append(clock())
            return False

    observer = Observer()
    t.installEventFilter(observer)
    gc.callbacks.append(measure_gc)
    summary = {}
    checkpoints = []
    def heap():
        from collections import Counter
        by_type = Counter()
        sizes = []
        for generation in range(3):
            objects = gc.get_objects(generation)
            sizes.append(len(objects))
            by_type.update(type(obj).__name__ for obj in objects)
            del objects
        return dict(generations=sizes, types=by_type.most_common(30))

    initial_heap = None
    try:
        page.open_project(path)
        window.show()
        window.activateWindow()
        QTest.qWait(1100)
        assert page.project and t.isVisible() and window.windowHandle().isExposed()
        if args.frames:
            QTest.qWait(1800)
            assert page.video.controller is not None, 'Set TWOBYTEASR_MPV to the preview runtime'
        page.video.set_paused(True)
        if args.frames:
            # Synthetic fixture starts through the native player asynchronously.
            # Pin its transport as well so an advancing playback clock cannot
            # invalidate the source tick captured for this stationary probe.
            page.video.controller.set_paused(True)
            QTest.qWait(300)
            assert page.video.controller.get_property('pause'), "fixture still playing"
        window.grab().save(str(target/'before.png'))
        if args.heap:
            initial_heap = heap()
        depth = 0
        for checkpoint in (0, 50, 100, 200, 300, 500):
            if checkpoint > args.steps:
                break
            offset = len(rows)
            reset()
            while depth < checkpoint:
                t.set_playhead(8080)
                original = page.project.video_tracks[0].clips[-1].source_in_ms
                measure('Q_series', key(Qt.Key_Q), 1)
                assert page.project.video_tracks[0].clips[-1].source_in_ms > original
                depth += 1
            # At the undo limit another probe evicts the first committed trim.
            # Keep exactly 500 accumulated edits with no eviction or extra branch.
            limit = page.undo_stack.undoLimit()
            if not limit or page.undo_stack.index() < limit:
                for _ in range(args.repeat):
                    probe()
            memory = proc.memory_info()
            checkpoints.append(dict(depth=depth, index=page.undo_stack.index(), count=page.undo_stack.count(),
                                    gc_stats=gc.get_stats(), allocated_blocks=sys.getallocatedblocks(),
                                    rss=memory.rss, peak_bytes=memory.peak_wset, interval=summarize(rows[offset:])))
            summary = summarize(rows)
            print(depth, {k: v['elapsed'] for k, v in summary.items()}, flush=True)
            window.grab().save(str(target/f'probe-{depth}.png'))
    finally:
        gc.callbacks.remove(measure_gc)
        for name, profiler in profiles.items():
            profiler.dump_stats(str(target/f'{name}.prof'))
        (target/'metrics.json').write_text(json.dumps(dict(dll=os.getenv('TWOBYTE_TIMELINE_DLL'),
            cues=args.cues, profiled=args.profile, frames=args.frames, baseline=args.baseline,
            mpv=os.getenv('TWOBYTEASR_MPV'), player_loaded=page.video.controller is not None,
            frame_matches=sum('correct_frame_ms' in row for row in rows),
            top20={name: top20(p) for name, p in profiles.items()}, peak_bytes=proc.memory_info().peak_wset,
            heap_before=initial_heap, heap_after=heap() if args.heap else None,
            summary=summary, checkpoints=checkpoints, rows=rows), indent=2), encoding='utf8')
        page.close_page()
        window.close()
        window.deleteLater()
        QTest.qWait(120)


if __name__ == '__main__':
    main()
