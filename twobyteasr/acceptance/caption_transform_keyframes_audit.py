"""Real-window check: 250 captions move at once, and the keyframe card (2026-12-04).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=caption-transform-keyframes`` (isolated data,
from ``scripts/verify_caption_transform_keyframes_headed.py``; source or frozen). It opens a
copied sample project with 250 captions through the normal entry and then:

* changes the position and the scale of all 250 through the 位置与变换 card: no progress
  window, each change one undo step, every caption has the value, undo takes it back;
* writes the undo step: no whole-project copy, the edit journal is in the project but not in
  the picture's state, and no caption rebuild is caused by the journal;
* drags a curve handle of a video keyframe: the frame on screen is redrawn without writing
  the project, one undo step on release;
* narrows the side panel to its minimum: the keyframe card changes to its narrow layout and
  nothing sticks out of it.

Times are reported, not judged against a stopwatch (only a generous ceiling).
"""
from __future__ import annotations

import json
import os
import statistics
import time
import traceback
from pathlib import Path

COUNT = 250


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  executable=os.path.realpath(__import__('sys').executable),
                  frozen=bool(getattr(__import__('sys'), 'frozen', False)))
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(0.005)
        return until() if until is not None else True

    class ProgressWindows(QObject):
        def __init__(self):
            super().__init__()
            self.shown = []

        def eventFilter(self, watched, event):
            if event.type() == QEvent.Show and (isinstance(watched, QProgressDialog)
                                                or watched.objectName() == 'studioBulkTransformProgress'):
                self.shown.append(watched.objectName() or type(watched).__name__)
            return False

    def busy(page):
        panel = page.caption_transform_panel
        summary = getattr(panel, '_geometry_summary', None)
        return (getattr(page, '_bulk_transform_busy', False) or getattr(panel, '_deferred', None) is not None
                or getattr(panel, '_warming', None) is not None or (summary is not None and summary[1] == 'pending'))

    def captions(page):
        from ..caption_style.bulk_transform_preparation import BulkTransformCommand  # noqa: F401  (packaged)
        from ..projects.studio_revisions import EDIT_JOURNAL_KEY
        from ..studio import history_drawer_ui as history
        panel = page.caption_transform_panel
        project = page.project
        from ..projects.document_read import read_cues
        def lookup_state(tag):
            rows = read_cues(project)
            runtime = getattr(project, '_studio_state_runtime', None)
            owner = vars(project).get('_formal_owner')
            result['metrics'].setdefault('lookup', {})[tag] = dict(
                same=sum(page._cue_lookup.get(c.id) is c for c in rows), rows=len(rows),
                stale=sum(getattr(page._cue_lookup.get(c.id), 'transform', None) != c.transform for c in rows),
                view_is_rows=getattr(runtime, '_view_cues', None) is rows, legacy=getattr(owner, 'legacy', None),
                public_same=sum(a is b for a, b in zip(project.cues, rows)) if tag == 'end' else None)
        check('the project has 250 captions', len(read_cues(project)) == COUNT, len(read_cues(project)))
        lookup_state('opened')
        page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
        page.select_cue(read_cues(project)[0].id)
        settle(400)
        page.style_scope.setCurrentIndex(page.style_scope.findData('all'))
        check('the layouts were prepared in the background', settle(30000, until=lambda: not busy(page)))
        windows = ProgressWindows()
        app.installEventFilter(windows)
        copies = []
        original = history._capture
        history._capture = lambda target: (copies.append(1), original(target))[1]
        try:
            for step in range(2):                                   # caches warm
                panel.apply({'position_x': 880. + step})
                settle(20000, until=lambda: not busy(page))
            lookup_state('warmed')
            copies.clear()
            responses, commits, writes, steps = [], [], [], []
            edits = [{'position_x': 900. + step * 6} for step in range(6)] + [{'scale_x': 104. + step * 3}
                                                                              for step in range(4)]
            for number, change in enumerate(edits):
                undo = page.undo_stack.index()
                began = time.perf_counter()
                panel.apply(dict(change))
                responses.append((time.perf_counter() - began) * 1000)
                if number % 2:                                      # the write on its own
                    began_write = time.perf_counter()
                    panel.flush_commit()
                    writes.append((time.perf_counter() - began_write) * 1000)
                settle(30000, until=lambda: page.undo_stack.index() != undo)
                commits.append((time.perf_counter() - began) * 1000)
                steps.append(page.undo_stack.index() - undo)
                settle(20000, until=lambda: not busy(page))
            lookup_state('edited')
            check("the editor's own caption rows are the changed ones (none left behind)",
                  result['metrics']['lookup']['edited']['stale'] == 0, result['metrics']['lookup']['edited'])
            layer = lambda cue: (cue.transform.get('language_layers') or {}).get('original') or cue.transform  # noqa: E731
            values = [layer(cue) for cue in read_cues(project)]
            result['metrics']['captions'] = dict(
                response_ms=[round(v, 2) for v in responses], response_median_ms=round(statistics.median(responses), 2),
                committed_median_ms=round(statistics.median(commits), 1),
                write_ms=[round(v, 1) for v in writes], write_median_ms=round(statistics.median(writes), 1),
                progress_windows=list(windows.shown), whole_project_copies=len(copies))
            check('no progress window while 250 captions changed', not windows.shown, windows.shown)
            check('each change is one undo step', steps == [1] * len(edits), steps)
            check('all 250 captions have the new position and scale',
                  {round(v.get('position_x', 0.), 3) for v in values} == {930.}
                  and {round(v.get('scale_x', 0.), 3) for v in values} == {113.},
                  dict(position=sorted({round(v.get('position_x', 0.), 3) for v in values})[:4],
                       scale=sorted({round(v.get('scale_x', 0.), 3) for v in values})[:4]))
            check('a change answers within 50 ms (reported: the median)', statistics.median(responses) < 50,
                  result['metrics']['captions']['response_median_ms'])
            check('writing the undo step copies no whole project', not copies, len(copies))
            journal = history.journal(project)
            render = page._revision_store.render.studio_state
            pairs = getattr(render, 'items', ())
            keys = [key for key, _value in (pairs() if callable(pairs) else pairs)]
            check('the edit journal is in the project', EDIT_JOURNAL_KEY in project.studio_state
                  and len(journal.get('nodes', ())) >= len(edits), len(journal.get('nodes', ())))
            check("the edit journal is not in the picture's state", EDIT_JOURNAL_KEY not in keys,
                  dict(keys=len(keys), state=type(project.studio_state).__name__))
            cache = getattr(page, '_caption_playback_cache', None)
            rebuilt = [reason for reason in (getattr(cache, 'full_rebuilds', None) or []) if EDIT_JOURNAL_KEY in str(reason)]
            check('no caption rebuild is caused by the journal', not rebuilt, rebuilt[:3])
            window.grab().save(str(output / 'captions-moved.png'))
            before = page.undo_stack.index()
            page.undo_stack.undo()
            settle(20000, until=lambda: not busy(page))
            scales = {round(layer(cue).get('scale_x', 0.), 3) for cue in read_cues(project)}
            lookup_state('end')
            check('undo takes the last change back on every caption',
                  page.undo_stack.index() == before - 1 and scales == {110.}, sorted(scales)[:4])
        finally:
            history._capture = original
            app.removeEventFilter(windows)

    def move(plot, point):
        local = QPointF(point)
        app.sendEvent(plot, QMouseEvent(QEvent.MouseMove, local, plot.mapToGlobal(local), Qt.NoButton,
                                        Qt.LeftButton, Qt.NoModifier))

    def spots(plot):
        plot.grab()                                                 # paints, which lays out the handles
        return {(segment, side): spot for segment, side, spot in plot.handle_spots}

    def keyframes(page):
        from ..studio import keyframe_live_preview
        from ..studio.tool_panel_pages import show_tool_panel
        track = next((track for track in page.project.video_tracks if track.clips), None)
        check('the project has a video clip', track is not None)
        if track is None:
            return
        clip = track.clips[0]
        clip.effects = dict(clip.effects, video_keyframes={
            'position_x': [[0, .2, 'linear'], [400, .6, 'linear'], [800, .6, 'linear']],
            'position_y': [[0, .5, 'linear'], [400, .3, 'linear'], [800, .3, 'linear']]})
        page._video_clip_selected(track.id, clip.id)
        panel = show_tool_panel(page, 'keyframes')
        check('the keyframe section opens', settle(6000, until=lambda: panel.isVisible() and panel.lane is not None))
        panel.invalidate()
        index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == 'position_x')
        panel.selector.setCurrentIndex(index)
        settle(3000, until=lambda: panel.lane is not None and panel.lane.field.key == 'position_x')
        panel.seek(0)
        settle(3000, until=lambda: panel.ms == 0)
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        settle(1500)
        plot, live = panel.curve, panel.live
        handle = spots(plot).get((0, 'out'))
        check('the curve has a handle to drag', handle is not None, sorted(map(str, spots(plot)))[:6])
        if handle is not None:
            undo, before = page.undo_stack.index(), (live.reused, live.composed)
            QTest.mousePress(plot, Qt.LeftButton, pos=handle.toPoint())
            began = time.perf_counter()
            for step in range(1, 9):
                move(plot, handle.toPoint() + QPoint(step * 4, -step * 3))
                settle(2000, until=lambda: not live.timer.isActive())
            held = (time.perf_counter() - began) * 1000
            drawn = (live.reused - before[0], live.composed - before[1])
            window.grab().save(str(output / 'keyframe-drag-held.png'))
            check('nothing is written while the handle is held', page.undo_stack.index() == undo)
            check('each of the 8 moves redrew the frame on screen without decoding again', drawn == (8, 0), drawn)
            QTest.mouseRelease(plot, Qt.LeftButton, pos=handle.toPoint() + QPoint(32, -24))
            settle(600)
            check('releasing writes one undo step', page.undo_stack.index() == undo + 1,
                  page.undo_stack.index() - undo)
            check('no preview value is left behind', not page._video_effects_preview_overrides)
            result['metrics']['keyframe_drag'] = dict(frame_ms=keyframe_live_preview.FRAME_MS, redrawn=drawn[0],
                                                      composed=drawn[1], eight_moves_ms=round(held, 1))
        card = page.video_keyframe_card
        sizes = page.upper_splitter.sizes()
        page.upper_splitter.setSizes([sizes[0], sizes[1] + sizes[2] - 360, 360])
        narrow = settle(3000, until=lambda: page.context_panel.width() <= 362 and panel.compact)
        settle(300)
        outside = []
        for child in panel.findChildren(QWidget):
            if child.isVisible() and child.width() > 0:
                right = child.mapTo(card, child.rect().topRight()).x()
                if right > card.width():
                    outside.append(f'{child.objectName() or type(child).__name__} +{right - card.width()}')
        rows = sorted({button.mapTo(panel, button.rect().topLeft()).y() for button in panel.ease_buttons})
        result['metrics']['narrow_card'] = dict(side_panel=page.context_panel.width(), panel=panel.width(),
                                                compact=bool(panel.compact), easing_rows=len(rows), outside=outside)
        check('the side panel at 360 px: the keyframe card is in its narrow layout',
              narrow and panel.width() < panel.COMPACT_BELOW and len(rows) == 2, result['metrics']['narrow_card'])
        check('nothing sticks out of the narrow keyframe card', not outside, outside[:6])
        card.grab().save(str(output / 'keyframe-card-narrow.png'))
        window.grab().save(str(output / 'keyframe-narrow-window.png'))
        page.upper_splitter.setSizes(sizes)
        settle(400)

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the 250-caption project opens in the editor', opened)
            if opened:
                page = studio()
                settle(2500)
                captions(page)
                keyframes(page)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a copied project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
