"""Real-window check: drags to and on the timeline (2026-12-09).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=timeline-drop`` (isolated data, started by
``scripts/verify_timeline_drop_headed.py``). Reported with the 12-09 daily: a card dragged from the
素材 pool should land under the pointer and show that it is being dragged; moving a picture or an
adjustment layer up or down onto a taken spot should make a track instead of saying "不能重叠"; a
track of pictures should not have an empty audio row; deleting an audio row should not delete the
pictures above it.

The pointer is not moved: a card drag is begun with mouse events sent to the pool, Qt's own drag
loop (which needs the real mouse) is replaced by drag events sent to the timeline, and clips are
moved with mouse events sent to the timeline. Each step writes one line to ``result.json`` and a
picture of the window.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QDrag, QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)))
    page = None

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def note(name, ok, **facts):
        result['steps'].append(dict(name=name, ok=bool(ok), **facts))

    def shot(name):
        settle(250)
        window.grab().save(str(output / f'{name}.png'))

    def tracks():
        project = page.project
        lanes = {g.video_track_id: g.audio_track_id for g in project.av_track_groups if g.linked}
        return [dict(id=t.id, audio=lanes.get(t.id, ''), clips=[[c.asset_id, c.timeline_in_ms] for c in t.clips])
                for t in project.video_tracks]

    def where(asset_id, at=None):
        return [(t.id, c) for t in page.project.video_tracks for c in t.clips
                if c.asset_id == asset_id and (at is None or abs(c.timeline_in_ms - at) <= 80)]

    def row_y(track_id):
        return round(page.timeline._video_track_rects()[track_id].center().y())

    def timeline_point(ms, track_id):
        return QPoint(round(page.timeline._time_to_x(ms)), row_y(track_id))

    def mouse(widget, kind, point, held):
        event = QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(point)), Qt.MouseButton.LeftButton, held,
                            Qt.KeyboardModifier.NoModifier)
        app.sendEvent(widget, event)

    def drag_card(asset_id, name, to):
        """Press on the card, move far enough for Qt to begin a drag, and drop it at ``to`` on the timeline."""
        view = page.media_pool_panel.assets
        model = view.model()
        index = next((model.index(row, 0) for row in range(model.rowCount())
                      if model.index(row, 0).data(Qt.ItemDataRole.UserRole) == asset_id), None)
        if index is None:
            raise RuntimeError(f'{name}: no card for it in the pool')
        view.scrollTo(index)
        settle(200)
        card = view.visualRect(index)
        press = QPoint(card.left() + 24, card.top() + 24)       # on the thumbnail, clear of the round "+"
        seen = {}

        def deliver(drag, *_actions):
            mime = drag.mimeData()
            seen['formats'] = list(mime.formats())
            picture = drag.pixmap()
            seen['ghost'] = [picture.width(), picture.height(), picture.devicePixelRatio()]
            if not picture.isNull():
                picture.save(str(output / f'{name}-ghost.png'))
            timeline = page.timeline
            for kind in (QDragEnterEvent, QDragMoveEvent):
                app.sendEvent(timeline, kind(to, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                             Qt.KeyboardModifier.NoModifier))
            shot(f'{name}-over')
            drop = QDropEvent(QPointF(to), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                              Qt.KeyboardModifier.NoModifier)
            app.sendEvent(timeline, drop)
            seen['accepted'] = drop.isAccepted()
            return Qt.DropAction.CopyAction

        original = QDrag.exec
        QDrag.exec = deliver
        try:
            port = view.viewport()
            mouse(port, QMouseEvent.Type.MouseButtonPress, press, Qt.MouseButton.LeftButton)
            for step in (6, 14, 30, 60):
                mouse(port, QMouseEvent.Type.MouseMove, press + QPoint(step, step // 2), Qt.MouseButton.LeftButton)
                if seen:
                    break
            seen['drag_enabled'] = view.dragEnabled()
            mouse(port, QMouseEvent.Type.MouseButtonRelease, press + QPoint(60, 30), Qt.MouseButton.NoButton)
        finally:
            QDrag.exec = original
        settle(400)
        return seen

    def move_clip(track_id, clip, to, name, undo=False):
        """Drag a clip on the timeline with mouse events; returns what was on screen just before release."""
        timeline = page.timeline
        begin = timeline_point((clip.timeline_in_ms + clip.timeline_out_ms) // 2, track_id)
        mouse(timeline, QMouseEvent.Type.MouseButtonPress, begin, Qt.MouseButton.LeftButton)
        for part in (.2, .5, .8, 1.):
            mouse(timeline, QMouseEvent.Type.MouseMove,
                  QPoint(round(begin.x() + (to.x() - begin.x()) * part), round(begin.y() + (to.y() - begin.y()) * part)),
                  Qt.MouseButton.LeftButton)
        state = dict(timeline._clip_drag or {})
        shot(f'{name}-over')
        mouse(timeline, QMouseEvent.Type.MouseButtonRelease, to, Qt.MouseButton.NoButton)
        settle(500)
        return dict(new_track_index=state.get('new_track_index'), blocked=str(state.get('blocked') or ''))

    def run_all():
        nonlocal page
        try:
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)
            settle(3000)
            project, timeline = page.project, page.timeline
            picture, layer, main = spec['picture'], spec['adjustment'], project.media_pool[0].asset_id
            page._seek(5.)
            settle(1500)
            timeline.set_visible_window(0, 40_000)
            settle(500)
            from ..studio.tool_panel_pages import show_tool_panel
            show_tool_panel(page, 'media')                                      # the 素材 tab of the tool panel
            page.media_pool_panel.refresh()
            settle(800, until=lambda: page.media_pool_panel.assets.isVisible())
            shot('00-opened')
            first = tracks()
            note('a picture track has no empty audio row', len(first) == 2 and first[1]['audio'] == '', tracks=first)

            # 1. A card from the pool lands under the pointer, not at the playhead (5 s).
            v2 = project.video_tracks[1].id
            seen = drag_card(layer, '01-adjustment', timeline_point(20_000, v2))
            landed = where(layer, 20_000)
            note('adjustment layer card: dragging begins and carries a picture',
                 bool(seen) and seen.get('ghost', [0])[0] > 0, **seen)
            note('adjustment layer card lands under the pointer', len(landed) == 1 and landed[0][0] == v2,
                 playhead_ms=int(timeline.playhead_ms), landed=[[t, c.timeline_in_ms] for t, c in where(layer)])
            shot('01-adjustment-dropped')

            # 2. Dropped on a taken spot: the next free track above, never refused.
            before = len(project.video_tracks)
            seen = drag_card(picture, '02-picture-on-taken', timeline_point(20_500, v2))
            landed = where(picture, 20_500)
            note('picture card on a taken spot goes to a track above',
                 len(landed) == 1 and landed[0][0] != v2 and seen.get('accepted'),
                 tracks_before=before, tracks=tracks())
            shot('02-picture-dropped')

            # 3. A file from 本机素材库 lands under the pointer too.
            from ..studio.asset_vault_ui import VAULT_MIME
            mime = QMimeData()
            mime.setData(VAULT_MIME, str(spec['picture_path']).encode('utf8'))
            to = timeline_point(30_000, v2)
            for kind in (QDragEnterEvent, QDragMoveEvent):
                app.sendEvent(timeline, kind(to, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                             Qt.KeyboardModifier.NoModifier))
            shot('03-library-over')
            line = getattr(getattr(page, 'vault_drop', None), 'line', None)
            lined = bool(line is not None and line.isVisible() and abs((line.at or 0) - 30_000) < 200)
            app.sendEvent(timeline, QDropEvent(QPointF(to), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                               Qt.KeyboardModifier.NoModifier))
            settle(20000, until=lambda: bool(where(picture, 30_000)))
            landed = where(picture, 30_000)
            note('library file lands under the pointer', len(landed) == 1 and landed[0][0] == v2 and lined,
                 line_shown=lined, said=page.media_pool_panel.status.text() if hasattr(page.media_pool_panel, 'status') else '',
                 landed=[[t, c.timeline_in_ms] for t, c in where(picture)])
            shot('03-library-dropped')

            # 4. Moving a clip down onto the taken main track makes a track between.
            track_id, clip = where(picture, 2_000)[0]
            count = len(project.video_tracks)
            main_track = project.video_tracks[0].id
            state = move_clip(track_id, clip, timeline_point(4_500, main_track) + QPoint(0, -6), '04-down-onto-main')
            now = where(picture, None)
            moved = next(((t, c) for t, c in now if c.id == clip.id), None)
            order = [t.id for t in project.video_tracks]
            note('moving down onto the main video makes a track between',
                 len(project.video_tracks) == count + 1 and moved is not None and order.index(moved[0]) == 1
                 and state['new_track_index'] == 1, **state, order=order, said=page.save_state.text())
            shot('04-down-dropped')
            page.undo_stack.undo()
            settle(400)
            note('one undo takes the new track away again', len(project.video_tracks) == count
                 and any(c.id == clip.id for c in project.video_tracks[1].clips), order=[t.id for t in project.video_tracks])

            # 5. Moving it above the top lane makes a new top track.
            track_id, clip = next((t, c) for t, c in where(picture) if c.id == clip.id)
            count = len(project.video_tracks)
            top = project.video_tracks[-1].id
            lane = timeline._video_track_rects()[top]
            above = QPoint(round(timeline._time_to_x(4_500)), round(lane.top() - lane.height() / 2))
            state = move_clip(track_id, clip, above, '05-above-the-top')
            order = [t.id for t in project.video_tracks]
            moved = next((t.id for t in project.video_tracks if any(c.id == clip.id for c in t.clips)), '')
            note('moving above the top lane makes a new top track',
                 len(order) == count + 1 and moved == order[-1], **state, order=order, said=page.save_state.text())
            shot('05-above-dropped')

            # 6. The audio row can be deleted alone.
            from ..timeline.source_selection import SourceInsertCommand, SourceSelection
            from ..timeline.studio_track_delete import delete_label, delete_track
            page.undo_stack.push(SourceInsertCommand(project, SourceSelection(main, 0, 4_000, 'av'), 34_000, 'new', 'new'))
            page._ensure_timeline_lane_space()
            settle(500)
            track_id, clip = where(main, 34_000)[0]
            lane_id = next(g.audio_track_id for g in project.av_track_groups if g.video_track_id == track_id)
            label = delete_label(project, 'audio', lane_id)
            shot('06-with-audio-row')
            delete_track(page, 'audio', lane_id)
            settle(500)
            kept = where(main, 34_000)
            note('deleting the audio row leaves its pictures',
                 len(kept) == 1 and not kept[0][1].audio_enabled
                 and all(t.id != lane_id for t in project.audio_tracks), label=label, tracks=tracks())
            shot('06-audio-row-deleted')
            page.undo_stack.undo()
            settle(400)
            note('undo brings the audio row back', any(t.id == lane_id for t in project.audio_tracks)
                 and where(main, 34_000)[0][1].audio_enabled)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['steps']) and not result['errors'] and all(s['ok'] for s in result['steps'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
