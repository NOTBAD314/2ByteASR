"""Headed Studio D/E fixtures. Timings end after two Qt turns, not presentation."""
import argparse
import gc
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter as now, time_ns

from verify_rust_studio_latency import summarize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('size', choices=('D', 'E'))
    parser.add_argument('--repeat', type=int, default=2, choices=range(1, 11))
    args = parser.parse_args()
    tree = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(tree))
    root = tree.parents[1]
    out = root/'tmp/rust3/g'/f'{args.size}-{time_ns()}'
    out.mkdir(parents=True)
    print(out, flush=True)
    os.environ.update(LOCALAPPDATA=str(out/'local'), APPDATA=str(out/'roaming'),
                      TEMP=str(out), TMP=str(out), **{'2BYTEASR_USER_DATA_ROOT': str(out/'data')})
    os.environ.setdefault('TWOBYTE_TIMELINE_DLL', str(root/'artifacts/rust-studio-stage2/twobyte_timeline.dll'))
    import psutil
    import PySide6.QtCore as core
    from PySide6.QtCore import QSettings, Qt, QPoint, QEvent
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow

    class IsolatedSettings(QSettings):
        def __init__(self, *args, **kwargs):
            if len(args) > 1 and isinstance(args[1], str):
                super().__init__(str(out/'prefs.ini'), QSettings.Format.IniFormat)
            else:
                super().__init__(*args, **kwargs)

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(out))
    core.QSettings = IsolatedSettings
    from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.timeline.studio_edit_sequence import sequence_of, VideoSegment, store_sequence
    from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence
    from twobyteasr.timeline.studio_selection import ClipSelection

    app = QApplication([])
    assert app.platformName() == 'windows'
    n, k = (2500, 1000) if args.size == 'D' else (10000, 5000)
    movie = out/'movie.mp4'
    subprocess.run([str(ffmpeg_tool()), '-loglevel', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=s=160x90:r=25:d=20', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-g', '25', str(movie)], check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    step = k*2000//n
    project = SubtitleProject(StudioMedia(str(movie), duration_ms=20000, width=160, height=90),
                              cues=[StudioCue(f'cue{i}', i*step, i*step+step*3//4, f'字幕 {i}')
                                    for i in range(n)])
    project.render_settings['_cue_domain'] = 'timeline'
    project.validate()
    project.media_pool[0].video_metadata.update(width=160, height=90, fps=25, vfr=False)
    seq = sequence_of(project)
    project.video_tracks[0].locked = seq.video_track_locked = False
    seq.segments = [VideoSegment(f'v{i}', str(movie), (i%10)*2000, (i%10+1)*2000,
                                 i*2000, (i+1)*2000) for i in range(k)]
    store_sequence(project, seq)
    sync_primary_video_track_from_sequence(project, seq)
    path = save_project(project, out/'dense.2byteproj')
    window = QMainWindow()
    page = SubtitleStudioPage()
    window.setCentralWidget(page)
    window.resize(1440, 925)
    t = page.timeline
    rows = []
    proc = psutil.Process()
    gc_ms = begin = 0
    paints = []
    deadline = now()+130
    report = dict(cues=n, clips=k, rows=rows, dll=os.environ['TWOBYTE_TIMELINE_DLL'])

    def collect(phase, info):
        nonlocal gc_ms, begin
        if phase == 'start':
            begin = now()
        else:
            gc_ms += (now()-begin)*1000

    class Observer(core.QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Paint:
                paints.append(now())
            return False

    observer = Observer()
    t.installEventFilter(observer)

    def measure(name, action, diff=0):
        if now() > deadline:
            raise TimeoutError(name)
        index = page.undo_stack.index()
        gc_before = gc_ms
        paints.clear()
        start = now()
        value = action()
        sent = now()
        app.processEvents()
        first = now()
        app.processEvents()
        end = now()
        assert page.undo_stack.index() == index+diff, (name, index, page.undo_stack.index())
        cmd = page.undo_stack.command(index if diff > 0 else index-1) if diff else None
        rows.append(dict(name=name, operation_id=f'{out.name}-{len(rows)}', dispatch=1000*(sent-start),
                         first_turn=1000*(first-start), elapsed=1000*(end-start), paints=len(paints),
                         gc_ms=gc_ms-gc_before, rss=proc.memory_info().rss,
                         native=bool(getattr(cmd, '_rust_edit', None))))
        return value

    def reset():
        t.set_tool_mode('selection')
        t._publish_clip_selection(ClipSelection())
        t.set_visible_window(0, 14000)
        t.setFocus()
        app.processEvents()

    def wheel(delta, mods):
        p = t.rect().center()
        app.sendEvent(t, QWheelEvent(p, t.mapToGlobal(p), QPoint(), QPoint(0, delta),
                                     Qt.NoButton, mods, Qt.NoScrollPhase, False))

    def point(ms):
        return QPoint(round(t._time_to_x(ms)), round(t._video_track_rect('V1').center().y()))

    def click(pt, mods=Qt.NoModifier):
        return lambda: QTest.mouseClick(t, Qt.LeftButton, mods, pt)

    def key(code, mods=Qt.NoModifier):
        return lambda: QTest.keyClick(t, code, mods)

    def geometry():
        return [(c.id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms)
                for c in page.project.video_tracks[0].clips]

    def checkpoint():
        valid = [row for row in rows if row.get("hover_valid", True)]
        report.update(summary=summarize(valid), peak=proc.memory_info().peak_wset,
                      unconfirmed_hover=len(rows)-len(valid))
        (out/'metrics.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        print({k: round(v['elapsed']['p95'], 3) for k, v in report['summary'].items()}, flush=True)

    gc.callbacks.append(collect)
    try:
        start = now()
        page.open_project(path)
        report['open_dispatch_ms'] = 1000*(now()-start)
        window.show()
        window.activateWindow()
        QTest.qWait(1100)
        assert page.project and t.isVisible() and window.windowHandle().isExposed()
        assert len(geometry()) == k and len(page._cue_lookup) == n, (len(geometry()), len(page._cue_lookup))
        page.video.set_paused(True)
        reset()
        report.update(native_caption=bool(getattr(t, '_native_caption', None)),
                      visible_cues=len(t.visible_cues()), player=page.video.controller is not None)
        window.grab().save(str(out/'studio.png'))
        for i in range(12):
            before = t.visible_start_ms
            measure('scroll', lambda: wheel(-120, Qt.NoModifier))
            assert t.visible_start_ms != before
            before = t.visible_duration_ms
            measure('zoom', lambda: wheel(120 if i%2 == 0 else -120, Qt.ControlModifier))
            assert t.visible_duration_ms != before
        checkpoint()
        for i in range(6):
            reset()
            ms = 1000+2000*(i%5)
            assert measure('hit', lambda: t._video_clip_at('V1', ms)).id == f'v{i%5}'
            measure('select', click(point(ms)))
            assert f'v{i%5}' in t.clip_selection().video_ids
            t.set_tool_mode('razor')
            measure('razor_hover', lambda: QTest.mouseMove(t, point(ms+400)))
            rows[-1]['hover_valid'] = bool(t._media_cut)
        checkpoint()
        for i in range(2, 6):
            reset()
            cue = page._cue_lookup[f'cue{i}']
            pt = QPoint(point(i*step+step//3).x(), round(t._track_layout()[0][cue.speaker_id].center().y()))
            assert t._cue_at(pt)[0].id == cue.id
            measure('subtitle_select', click(pt))
            assert page.selected_cue_id == cue.id, (cue.id, page.selected_cue_id)
            page.cue_text.setFocus()
            before = cue.text
            measure('text', lambda: QTest.keyClick(page.cue_text, Qt.Key_X), 1)
            assert page._cue_lookup[cue.id].text != before
            t.setFocus()
            measure('undo_text', key(Qt.Key_Z, Qt.ControlModifier), -1)
            assert page._cue_lookup[cue.id].text == before
        checkpoint()
        for _ in range(args.repeat):
            for name in ('split', 'Q', 'W', 'delete', 'ripple'):
                reset()
                before = geometry()
                if name == 'split':
                    t.set_tool_mode('razor')
                    measure(name, click(point(1000)), 1)
                    t.set_tool_mode('selection')
                elif name in ('delete', 'ripple'):
                    measure('select', click(point(3000)))
                    assert 'v1' in t.clip_selection().video_ids
                    measure(name, key(Qt.Key_Delete, Qt.ShiftModifier if name == 'ripple' else Qt.NoModifier), 1)
                else:
                    t.set_playhead(1000)
                    measure(name, key(Qt.Key_Q if name == 'Q' else Qt.Key_W), 1)
                after = geometry()
                assert before != after
                measure('undo', key(Qt.Key_Z, Qt.ControlModifier), -1)
                assert geometry() == before
                measure('redo', key(Qt.Key_Y, Qt.ControlModifier), 1)
                assert geometry() == after
                measure('undo', key(Qt.Key_Z, Qt.ControlModifier), -1)
                assert geometry() == before
                checkpoint()
        report['completed'] = True
    finally:
        gc.callbacks.remove(collect)
        checkpoint()
        page.close_page()
        window.close()
        window.deleteLater()
        QTest.qWait(120)


if __name__ == '__main__':
    main()
