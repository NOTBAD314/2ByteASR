"""Opt-in walk through one workbench session: edit, AI selection, cut-out, mask, picture bar, save, reopen, export.

Called by ``rc_studio`` on its disposable copy (case ``round-two``). ``round-two.json`` in the output folder names the
installed SAM 2.1 runtime and weights, because an isolated profile has none, and the box to draw (0..1).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .studio_acceptance_audit import require


def exercise(window, p, out, app, wait, pump, log, step, shot):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QInputMethodEvent, QWheelEvent
    from PySide6.QtTest import QTest
    from ..exports.studio_render_queue import get_render_queue
    from ..media import sam2_engine as engine
    from ..projects.document_read import read_cue_by_id, read_records_only
    from ..projects.project_range import set_range
    from ..studio import studio_cut_flow as flow
    from ..studio.clip_length_menu import set_span
    from ..timeline.still_length import default_still_ms

    now = time.perf_counter
    task = json.loads((out/'round-two.json').read_text('utf8'))
    wanted = task.get('parts')

    def part(name):
        return not wanted or name in wanted

    engine.runtime_python = lambda: task['runtime']
    engine.model_path = lambda: Path(task['model'])
    path = out/'case.2byteproj'
    tool = p.video.object_masks
    stack, tl = p.undo_stack, p.timeline
    keys = [c.id for c in read_records_only(p.project)]
    require(len(keys) > 20, 'captions')

    def cue(i):
        return read_cue_by_id(p.project, keys[i])

    def count():
        return len(read_records_only(p.project))

    def back(index):
        while stack.index() > index:
            stack.undo()
        pump()

    began = now()
    tool._model_checked = (0, False)
    log('model', status=engine.status(), choice=str(tool.warm_policy), state=tool.engine_label())

    if part('play'):
        with step('play'):
            p._seek(1.)
            pump(.3)
            first = tl.playhead_ms
            QTest.mouseClick(p.play_button, Qt.LeftButton)
            wait(lambda: not p.video._paused and tl.playhead_ms > first+900)
            QTest.mouseClick(p.play_button, Qt.LeftButton)
            wait(lambda: p.video._paused)
    if part('text'):
        with step('text'):
            from ..studio.cue_list_inline_edit import begin_list_inline_edit
            p.select_cue(keys[1])
            pump()
            begin_list_inline_edit(p, keys[1], 'original')
            field = p._list_inline_editor.fields['original']
            QTest.keyClick(field, Qt.Key_End, Qt.ControlModifier)
            event = QInputMethodEvent()
            event.setCommitString('测试')
            app.sendEvent(field, event)
            QTest.keyClick(field, Qt.Key_Return)
            pump()
            require(cue(1).text.endswith('测试'))
    kept = stack.index()
    if part('split-delete-undo-redo'):
        with step('split-delete-undo-redo'):
            before = count()
            for i in range(2, 9):
                c = cue(i)
                p.select_cue(c.id)
                p._split_at(c.id, (c.start_ms+c.end_ms)//2)
                if count() >= before+2:
                    break
            require(count() == before+2, f'{before} -> {count()}')
            p.select_cue(keys[10])
            p._delete_current()
            require(count() == before+1)
            stack.undo()
            require(count() == before+2)
            stack.redo()
            require(count() == before+1)
            back(kept)
            require(count() == before)
    if part('zoom'):
        with step('zoom'):
            span = tl.visible_duration_ms
            point = QPointF((tl._content_right()+tl.TRACK_HEADER_WIDTH)//2, tl.RULER_HEIGHT//2)
            worst = 0
            for _ in range(14):
                at = now()
                app.sendEvent(tl, QWheelEvent(point, tl.mapToGlobal(point), QPoint(), QPoint(0, 60), Qt.NoButton, Qt.ControlModifier, Qt.ScrollUpdate, False))
                app.processEvents()
                worst = max(worst, now()-at)
                pump(.03)
            log('zoomed', before=span, after=tl.visible_duration_ms, worst_ms=round(worst*1000, 1))
            require(span != tl.visible_duration_ms)
    if part('all-style'):
        with step('all-style'):
            from ..caption_style.scoped_style import effective_layer_style
            p._show_context_panel()
            p.context_drawer.setCurrentIndex(1)
            pump(.3)
            p.style_scope.setCurrentIndex(p.style_scope.findData('all'))
            pump()
            family = 'Microsoft YaHei' if p.style_font.currentText() != 'Microsoft YaHei' else 'SimHei'
            at = now()
            p.style_font.commit_family(family)
            p.style_controller.flush_pending_application()
            wait(lambda: stack.index() > kept)
            log('style', ms=round((now()-at)*1000))
            require(effective_layer_style(p.project, cue(len(keys)-1)).font_family == family)
            back(kept)
    if part('rough-cut'):
        with step('rough-cut'):
            p._open_clip_assistant()
            p.highlight_panel.set_tool('rough')
            wait(lambda: flow.panel_of(p).isVisible())
            pump(.4)
            shot('rough-cut')
    if part('picture-bar'):
        with step('picture-bar'):
            bar = p.picture_bar_layout if hasattr(p, 'picture_bar_layout') else None
            if bar is None:
                from ..studio.picture_bar_layout import PictureBarLayout
                bar = p.findChild(PictureBarLayout)
            from ..studio.picture_bar_layout import FULL, HIDDEN, INLINE, saved_layout
            old = saved_layout()
            try:
                for layout in (INLINE, HIDDEN, FULL):
                    bar.choose(layout)
                    pump(.25)
                    require(saved_layout() == layout and bar.foot.isVisible() == (layout == FULL), layout)
                    if layout == INLINE:
                        shot('bar-inline')
            finally:
                bar.choose(old)

    # ---- the AI selection, on the model this computer has
    def at(x, y):
        local, m = tool.mapping()
        return m.map(QPointF(local.x()+x*local.width(), local.y()+y*local.height())).toPoint()

    def area():
        m = tool.current()
        return int((m.alpha(tool.frame.ms, tool.frame.rgb.shape[1::-1], styled=False) > 127).sum()) if m and tool.frame else 0

    def film(name):
        """The picture the player itself shows: a window copy on a private desktop does not hold it."""
        target = out/f'film-{name}.png'
        p.video.controller.screenshot_to_file(str(target), mode='window', fast=True)
        wait(target.exists, 5)
        pump(.2)

    def go(ms):
        p.video.set_paused(True)
        p._seek(ms/1000)
        tl.set_playhead(ms)
        tool.refresh()
        wait(lambda: tool.frame is not None and abs(tool.frame.ms-ms) < 120 and tool.paused, 12)
        pump(.25)

    def drag(a, b):
        canvas = tool.canvas
        corners = [((a[0], a[1]), (b[0], b[1])), ((a[0], b[1]), (b[0], a[1])), ((b[0], b[1]), (a[0], a[1])), ((b[0], a[1]), (a[0], b[1]))]
        a, b = next((pair for pair in corners if canvas.dock.island_at(at(*pair[0])) is None), corners[0])     # not on the toolbar
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, at(*a))
        QTest.mouseMove(canvas, at((a[0]+b[0])/2, (a[1]+b[1])/2))
        QTest.mouseMove(canvas, at(*b))
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, at(*b))

    def picked(label, act, limit=60):
        old, started = tool.current(), now()
        act()
        wait(lambda: tool.seg_job is None and tool.seg_queue is None and tool.current() is not None and tool.current() != old, limit)
        log(label, ms=round((now()-started)*1000), pixels=area(), state=tool.engine_label())
        require(area() > 200, label)
        pump(.2)

    if part('preheat'):
        with step('preheat'):
            started = now()
            try:
                wait(lambda: tool.engine_loaded(), task.get('own_wait_s', 14))
            except TimeoutError:
                log('waits', state=tool.engine_label(), reason=str(tool.preheat.reason), detail=str(tool.preheat.detail))
                tool.set_warm_policy('enter')           # 优先速度, as the user may pick it; not saved
                wait(lambda: tool.engine_loaded(), 45)
            log('model-startup', **{k: round(v) for k, v in (getattr(engine.shared(), 'startup_ms', None) or {}).items()})
            log('model-ready', after_open_s=round(now()-began, 1), waited_s=round(now()-started, 1), state=tool.engine_label())
    first_ms, other_ms = task['first_ms'], task['other_ms']
    x0, y0, x1, y1 = task['box']
    p.object_mask_button.setChecked(True)
    if part('ai-box'):
        with step('ai-box'):
            go(first_ms)
            tool.set_tool('box')
            pump(.2)
            picked('first-box', lambda: drag((x0, y0), (x1, y1)))
            shot('ai-box')
            spot = at(x0+(x1-x0)*.12, y0+(y1-y0)*.12)
            picked('add', lambda: QTest.mouseClick(tool.canvas, Qt.LeftButton, Qt.NoModifier, spot))
            picked('subtract', lambda: QTest.mouseClick(tool.canvas, Qt.RightButton, Qt.NoModifier, spot))
            mask_id = tool.current().id
    if part('cut-out'):
        with step('cut-out'):
            clips = {c.id for lane in p.project.video_tracks for c in lane.clips}
            started = now()
            tool.extract()
            clicked = now()
            wait(lambda: any(c.id not in clips for lane in p.project.video_tracks for c in lane.clips), 12)
            log('cut-out-on-new-track', click_ms=round((clicked-started)*1000), ms=round((now()-started)*1000))
            track, still = next((lane, c) for lane in p.project.video_tracks for c in lane.clips if c.id not in clips)
            length = still.timeline_out_ms-still.timeline_in_ms
            require(abs(length-default_still_ms()) <= 40, f'{length} ms')
            track_id, clip_id, start, end = track.id, still.id, still.timeline_in_ms, still.timeline_out_ms
            pump(.4)
            shot('cut-out')
            film('cut-out')
            require(set_span(p, track_id, clip_id, start, end+2000), 'longer')
            require(set_span(p, track_id, clip_id, max(0, start-500), end+2000), 'earlier')
            log('still-length', before=length, after=end+2000-max(0, start-500))
            pump(.3)
    if part('mask-applied'):
        with step('mask-applied'):
            main = next(c for lane in p.project.video_tracks for c in lane.clips if c.id in clips)
            lane_id = next(lane.id for lane in p.project.video_tracks if any(c.id == main.id for c in lane.clips))
            p._video_clip_selected(lane_id, main.id)
            go(other_ms)
            tool.new_mask()
            tool.set_tool('box')
            pump(.2)
            other = task.get('other_box') or task['box']
            picked('box-on-another-frame', lambda: drag(other[:2], other[2:]))
            go(first_ms)
            go(other_ms)
            tool.apply_fixed()
            wait(lambda: tool.current() is not None and tool.current().use == 'cutout', 6)
            pump(.4)
            shot('mask-applied')
            film('mask-applied')
            p.object_mask_button.setChecked(False)
            head = tl.playhead_ms
            p.video.set_paused(False)
            wait(lambda: tl.playhead_ms > head+900)
            p.video.set_paused(True)
            pump(.3)
    if part('tracking'):
        with step('tracking'):
            main = next(c for lane in p.project.video_tracks for c in lane.clips if c.id in clips)
            lane_id = next(lane.id for lane in p.project.video_tracks if any(c.id == main.id for c in lane.clips))
            p._video_clip_selected(lane_id, main.id)
            p.object_mask_button.setChecked(True)
            go(first_ms)
            tool.new_mask()
            tool.set_tool('box')
            pump(.2)
            picked('box-to-track', lambda: drag((x0, y0), (x1, y1)))
            tracked, length_ms = tool.current().id, task.get('track_ms', 2500)
            tool.set_range('start_ms', first_ms)
            tool.set_range('end_ms', first_ms+length_ms)
            started = now()
            tool.track('forward')
            wait(lambda: tool.tracking is None or tool._track_count > 4 or (tool.track_span and tool.track_span[1] > first_ms+300), 20)
            tool.stop_here()
            wait(lambda: tool.tracking is None and tool.job is None if hasattr(tool, 'job') else tool.tracking is None, 12)
            pump(.4)
            part_way = tool.current().keys
            log('track-cancelled', ms=round((now()-started)*1000), keys=len(part_way), last_ms=part_way[-1].ms-first_ms)
            require(1 < len(part_way) and part_way[-1].ms < first_ms+length_ms-150, 'nothing kept, or it ran to the end')
            started = now()
            tool.track('forward')
            wait(lambda: tool.tracking is None, 40)
            pump(.4)
            whole = tool.current().keys
            log('tracked', ms=round((now()-started)*1000), keys=len(whole), last_ms=whole[-1].ms-first_ms)
            require(len(whole) > len(part_way) and whole[-1].ms >= first_ms+length_ms-150, 'did not reach the end')
            size = tool.frame.rgb.shape[1::-1]
            areas = [int((tool.current().alpha(k.ms, size, styled=False) > 127).sum()) for k in whole[::max(1, len(whole)//5)]]
            log('contours', pixels=areas)
            require(min(areas) > 200, 'an empty contour')
            shot('tracked')
            known = {c.id for lane in p.project.video_tracks for c in lane.clips}
            tool.extract()
            wait(lambda: any(c.id not in known for lane in p.project.video_tracks for c in lane.clips), 12)
            layer_track, layer = next((lane.id, c.id) for lane in p.project.video_tracks for c in lane.clips if c.id not in known)
            p.object_mask_button.setChecked(False)
            go_to = first_ms+200
            p._seek(go_to/1000)
            tl.set_playhead(go_to)
            pump(.3)
            before_ms = tl.playhead_ms
            p.video.set_paused(False)
            wait(lambda: tl.playhead_ms > before_ms+1200)
            p.video.set_paused(True)
            pump(.3)
            shot('tracked-layer')
            film('tracked-layer')
            p.cue_controller.set_text(keys[3], cue(3).text+'。')
            index = stack.index()
            from ..timeline.studio_track_delete import delete_clips
            delete_clips(p, layer_track, {layer})
            require(not any(c.id == layer for lane in p.project.video_tracks for c in lane.clips), 'still there')
            stack.undo()
            require(stack.index() == index and any(c.id == layer for lane in p.project.video_tracks for c in lane.clips), 'not back')
            log('tracked-layer', mask=tracked)
    if part('release-and-load'):
        with step('release-and-load'):
            tool.release_engine()
            wait(lambda: not engine.loaded(), 10)
            log('released', state=tool.engine_label())
            started = now()
            load = getattr(tool, 'load_engine', None) or tool.warm_engine
            load()
            wait(lambda: engine.loaded(), 60)
            log('loaded-again', s=round(now()-started, 1), state=tool.engine_label())

    def state():
        return dict(cues=[(c.id, c.start_ms, c.end_ms, c.text) for c in read_records_only(p.project)],
                    clips=[[(c.id, c.timeline_in_ms, c.timeline_out_ms, sorted(c.effects)) for c in lane.clips] for lane in p.project.video_tracks])
    if part('save-reopen'):
        with step('save-reopen'):
            saved = []
            p.save(on_finished=lambda target, error: saved.append((target, error)))
            wait(lambda: bool(saved), 25)
            require(saved[0][0] and not saved[0][1], str(saved[0][1]))
            expected = state()
            flag = []
            p.open_project(path, on_ready=lambda: flag.append(True))
            wait(lambda: flag and p.cue_model.rowCount() and p.video.controller, 35)
            pump(.5)
            got = state()
            require(json.loads(json.dumps(got)) == json.loads(json.dumps(expected)), 'reopened differently')
            require(any(c[0] == clip_id for lane in got['clips'] for c in lane), 'the still is gone')
            shot('reopened')
            film('reopened')
            log('reopened', cues=len(got['cues']), tracks=len(got['clips']), mask=mask_id)
    if part('export'):
        with step('export'):
            set_range(p.project, first_ms, first_ms+3000, p.undo_stack)
            p._open_render_dialog()
            pump(.45)
            w = p.export_workspace
            w.directory.setText(str(out))
            w.filename.setText('round-two')
            w.burn_captions.setChecked(True)
            shot('export')
            queue = get_render_queue(w.ffmpeg, start=False)
            w._export_in_background()
            started = now()
            wait(lambda: queue.summaries() and queue.summaries()[0]['status'] in ('Completed', 'Failed', 'Cancelled'), 60)
            row = queue.summaries()[0]
            log('exported', status=row['status'], s=round(now()-started, 1), error=str(row.get('error'))[:200],
                bytes=Path(row['output_path']).stat().st_size if Path(row['output_path']).is_file() else 0)
            require(row['status'] == 'Completed')
    engine.shutdown()
