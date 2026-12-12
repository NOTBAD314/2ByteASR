"""Real-window check: files dragged in from Explorer and clips dragged up and down (2026-12-10).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=timeline-drop-feedback`` (isolated data, started by
``scripts/verify_timeline_drop_feedback_headed.py``).

The pointer is not moved. A file drag is a drag-enter / drag-move / drop with file URLs sent to the
top-level window under the point, which is where Windows hands an Explorer drag to Qt; Qt then picks
the widget itself. Clips are moved with mouse events sent to the timeline. Each step writes a line to
``result.json`` and pictures of the window.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, Qt, QTimer, QUrl
    from PySide6.QtGui import (QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QGuiApplication,
                               QKeyEvent, QMouseEvent, QPainter)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    files = spec['files']
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)))
    page = None

    class Receivers(QObject):
        """Which widgets a drag event reached, in order (Qt passes an ignored one to the parent)."""
        def __init__(self):
            super().__init__()
            self.seen = []

        def eventFilter(self, watched, event):
            if event.type() in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
                name = type(watched).__name__ + (f'#{watched.objectName()}' if watched.objectName() else '')
                if not self.seen or self.seen[-1] != name:
                    self.seen.append(name)
            return False

    receivers = Receivers()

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

    def floating_hints():
        return [w for w in app.topLevelWidgets() if w.isVisible() and w.objectName() == 'canvasFileDropHint']

    def shot(name):
        settle(250)
        picture = window.grab()
        hints = floating_hints()
        if hints:
            # The canvas hint is its own see-through window over the picture: put it where it is.
            painter = QPainter(picture)
            for hint in hints:
                painter.drawPixmap(window.mapFromGlobal(hint.mapToGlobal(QPoint(0, 0))), hint.grab())
            painter.end()
        picture.save(str(output / f'{name}.png'))
        page.timeline.grab().save(str(output / f'{name}-timeline.png'))

    def tracks():
        project = page.project
        lanes = {g.video_track_id: g.audio_track_id for g in project.av_track_groups if g.linked}
        return [dict(id=t.id, audio=lanes.get(t.id, ''), clips=[[c.asset_id[-6:], c.timeline_in_ms, c.timeline_out_ms]
                                                                  for c in t.clips]) for t in project.video_tracks]

    def mime_of(*paths):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        return mime

    def row_y(track_id):
        return round(page.timeline._video_track_rects()[track_id].center().y())

    def timeline_point(ms, track_id):
        return QPoint(round(page.timeline._time_to_x(ms)), row_y(track_id))

    def deliver(target_widget, local, mime, *, drop=False, leave=False, wait=True):
        """Enter + move at ``local`` (a point of ``target_widget``), then drop or leave, through the window there."""
        point = target_widget.mapToGlobal(local)
        handle = QGuiApplication.topLevelAt(point) or window.windowHandle()
        inside = handle.mapFromGlobal(point)
        receivers.seen = []
        facts = dict(window=type(handle).__name__, window_is_main=handle is window.windowHandle())
        enter = QDragEnterEvent(inside, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier)
        QGuiApplication.sendEvent(handle, enter)
        move = QDragMoveEvent(inside, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                              Qt.KeyboardModifier.NoModifier)
        QGuiApplication.sendEvent(handle, move)
        facts.update(accepted=move.isAccepted(), action=int(move.dropAction().value), receivers=list(receivers.seen))
        settle(400)
        if drop:
            event = QDropEvent(QPointF(inside), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                               Qt.KeyboardModifier.NoModifier)
            QGuiApplication.sendEvent(handle, event)
            facts.update(dropped=event.isAccepted(), drop_receivers=list(receivers.seen))
        elif leave:
            QGuiApplication.sendEvent(handle, QDragLeaveEvent())
        if wait:
            settle(200)
        return facts

    def leave_all():
        for handle in {window.windowHandle(), *(w.windowHandle() for w in floating_hints())}:
            if handle is not None:
                QGuiApplication.sendEvent(handle, QDragLeaveEvent())
        settle(200)

    def preview_facts():
        timeline = page.timeline
        plan = getattr(timeline, '_file_drop_preview', None) or {}
        lane = plan.get('lane') if isinstance(plan, dict) else None
        return dict(preview_kind=getattr(lane, 'kind', ''), preview_index=getattr(lane, 'index', None),
                    preview_track=getattr(lane, 'track_id', ''), preview_label=str(plan.get('label', '')) if plan else '',
                    preview_message=str(plan.get('message', '')) if plan else '')

    def mouse(widget, kind, point, held):
        event = QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(point)), Qt.MouseButton.LeftButton, held,
                            Qt.KeyboardModifier.NoModifier)
        app.sendEvent(widget, event)

    def reset_view():
        # Undo and drops scroll the timeline; each clip drag starts from the same 0-40 s view.
        page.timeline.set_visible_window(0, 40_000)
        settle(300)

    def press_and_move(track_id, clip, to):
        timeline = page.timeline
        begin = timeline_point((clip.timeline_in_ms + clip.timeline_out_ms) // 2, track_id)
        view_before = (timeline.visible_start_ms, timeline.visible_duration_ms)
        mouse(timeline, QMouseEvent.Type.MouseButtonPress, begin, Qt.MouseButton.LeftButton)
        settle(150)
        view_pressed = (timeline.visible_start_ms, timeline.visible_duration_ms)
        for part in (.2, .5, .8, 1.):
            mouse(timeline, QMouseEvent.Type.MouseMove,
                  QPoint(round(begin.x() + (to.x() - begin.x()) * part), round(begin.y() + (to.y() - begin.y()) * part)),
                  Qt.MouseButton.LeftButton)
        settle(150)
        drag = dict(timeline._clip_drag or {})
        lane = drag.get('lane')
        return dict(new_track_index=drag.get('new_track_index'), target=str(drag.get('target_track_id') or ''),
                    invalid=str(drag.get('invalid') or ''), lane_kind=getattr(lane, 'kind', ''),
                    lane_where=getattr(lane, 'where', ''), preview_in=drag.get('preview_in'),
                    views=[view_before, view_pressed, (timeline.visible_start_ms, timeline.visible_duration_ms)])

    def release(to):
        mouse(page.timeline, QMouseEvent.Type.MouseButtonRelease, to, Qt.MouseButton.NoButton)
        settle(500)

    def clip_on(track_id, at):
        track = next(t for t in page.project.video_tracks if t.id == track_id)
        return next(c for c in track.clips if c.timeline_in_ms == at)

    def landed(path):
        name = Path(path).name
        ids = {a.asset_id for a in page.project.media_pool if Path(a.canonical_source).name == name}
        return [(t.id, c) for t in page.project.video_tracks for c in t.clips if c.asset_id in ids]

    def pool_count():
        return len(page.project.media_pool)

    def run_all():
        nonlocal page
        try:
            window.showNormal()
            window.resize(*spec.get('window', (1600, 1000)))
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
            app.installEventFilter(receivers)
            page.volume_slider.setValue(0)
            settle(3000)
            project, timeline = page.project, page.timeline
            page._seek(6.)
            settle(1500)
            timeline.set_visible_window(0, 40_000)
            timeline.snap_enabled = False
            settle(500)
            shot('00-opened')
            order = [t.id for t in project.video_tracks]
            note('opened with V1 (main), V2 and V3 pictures', order == ['V1', 'V2', 'V3'], tracks=tracks())

            # ---------------------------------------------------------- A1: files onto the timeline
            v2, v3 = 'V2', 'V3'
            facts = deliver(timeline, timeline_point(22_000, v2), mime_of(files['picture']), wait=True)
            facts.update(preview_facts())
            shot('10-file-over-v2')
            note('a file over a free spot of V2 is taken by the timeline and shows V2',
                 facts['accepted'] and facts.get('preview_kind') == 'track' and facts.get('preview_track') == v2,
                 **facts)
            leave_all()

            reset_view()
            lanes = timeline._video_track_rects()
            gap = QPoint(round(timeline._time_to_x(22_000)), round(lanes[v2].top()))     # between V3 (above) and V2
            facts = deliver(timeline, gap, mime_of(files['picture'], files['video']))
            facts.update(preview_facts())
            shot('11-files-over-gap-v3-v2')
            note('two files between V3 and V2 show a track put in between',
                 facts['accepted'] and facts.get('preview_kind') == 'new' and facts.get('preview_index') == 2, **facts)
            leave_all()

            above = QPoint(round(timeline._time_to_x(22_000)), round(lanes[v3].top() - lanes[v3].height() / 2))
            facts = deliver(timeline, above, mime_of(files['gif']))
            facts.update(preview_facts())
            shot('12-file-above-top')
            note('a file above the top lane shows a new top track',
                 facts['accepted'] and facts.get('preview_kind') == 'new' and facts.get('preview_index') == 3, **facts)
            leave_all()

            facts = deliver(timeline, timeline_point(22_000, v2), mime_of(files['text']))
            facts.update(preview_facts())
            shot('13-unsupported-file')
            note('a file that is not media says so and cannot be dropped',
                 (not facts['accepted'] or facts['action'] == 0) and '不支持' in facts.get('preview_message', ''), **facts)
            leave_all()

            # Drop two files into the gap: one undo step, both in the pool, one after the other on one new track.
            before_pool, before_count, before_undo = pool_count(), len(project.video_tracks), page.undo_stack.count()
            facts = deliver(timeline, gap, mime_of(files['picture'], files['video']), drop=True, wait=False)
            done = settle(20000, until=lambda: len(landed(files['video'])) == 1 and len(landed(files['picture'])) == 1)
            settle(600)
            shot('14-files-dropped-in-gap')
            pictures, videos = landed(files['picture']), landed(files['video'])
            order = [t.id for t in project.video_tracks]
            made = pictures[0][0] if pictures else ''
            same = bool(pictures and videos and pictures[0][0] == videos[0][0])
            sequential = bool(same and abs(pictures[0][1].timeline_in_ms - 22_000) <= 80
                              and videos[0][1].timeline_in_ms == pictures[0][1].timeline_out_ms)
            group = next((g for g in project.av_track_groups if g.video_track_id == made and g.linked), None)
            note('dropped files land in the pool and one after the other on a new track between V2 and V3',
                 done and pool_count() == before_pool + 2 and len(order) == before_count + 1 and made
                 and order.index(made) == 2 and sequential and group is not None,
                 **facts, order=order, tracks=tracks(), undo_steps=page.undo_stack.count() - before_undo,
                 said=page.save_state.text())
            page.undo_stack.undo()
            settle(600)
            note('one undo takes both files and the new track away',
                 [t.id for t in project.video_tracks] == ['V1', 'V2', 'V3'] and pool_count() == before_pool
                 and not landed(files['picture']), order=[t.id for t in project.video_tracks], pool=pool_count())

            # A drop on a free spot of V2 stays on V2.
            facts = deliver(timeline, timeline_point(24_000, v2), mime_of(files['picture']), drop=True, wait=False)
            done = settle(20000, until=lambda: bool(landed(files['picture'])))
            settle(400)
            hit = landed(files['picture'])
            note('a file dropped on a free spot of V2 lands there at the pointer',
                 done and hit and hit[0][0] == v2 and abs(hit[0][1].timeline_in_ms - 24_000) <= 80,
                 **facts, tracks=tracks())
            shot('15-file-dropped-on-v2')
            page.undo_stack.undo()
            settle(400)

            # ---------------------------------------------------------- A2: a file onto the picture
            scene = page.video_compositor
            fraction = (.75, .3)
            local = QPoint(round(scene.width() * fraction[0]), round(scene.height() * fraction[1]))
            evidence = native_evidence(page, scene.mapToGlobal(local))
            facts = deliver(scene, local, mime_of(files['picture']))
            facts.update(preview_facts(), hint_shown=bool(floating_hints()))
            shot('20-file-over-picture')
            note('a file over the picture is taken and a drop hint is shown',
                 facts['accepted'] and facts['hint_shown'] and facts.get('preview_kind') == 'new', **facts, **evidence)
            evidence_after = native_evidence(page, scene.mapToGlobal(local))
            note('the hint window does not take the drag from the picture (Windows hit test)',
                 evidence_after.get('under_point_is_canvas') or evidence_after.get('under_point_is_main'), **evidence_after)
            leave_all()
            count, playhead = len(project.video_tracks), int(timeline.playhead_ms)
            facts = deliver(scene, local, mime_of(files['picture']), drop=True, wait=False)
            done = settle(20000, until=lambda: bool(landed(files['picture'])))
            settle(800)
            hit = landed(files['picture'])
            order = [t.id for t in project.video_tracks]
            transform = vars(hit[0][1].transform) if hit else {}
            layers = [dict(clip=str(l.get('clip_id') or ''), source=Path(str(l.get('source_path') or '')).name,
                           transform={k: (l.get('transform') or {}).get(k) for k in ('position_x', 'position_y', 'scale_x')})
                      for l in getattr(scene, '_layers', [])]
            facts.update(compositor_layers=layers, compositor_visible=scene.isVisible(),
                         audio_rows=[g.audio_track_id for g in project.av_track_groups if hit and g.video_track_id == hit[0][0]])
            note('dropped on the picture: a new top track, at the playhead, centred where it was let go',
                 done and hit and hit[0][0] == order[-1] and len(order) == count + 1
                 and abs(hit[0][1].timeline_in_ms - playhead) <= 40
                 and abs(float(transform.get('position_x', 0)) - fraction[0]) < .02
                 and abs(float(transform.get('position_y', 0)) - fraction[1]) < .02,
                 **facts, order=order, playhead=playhead, landed=[[t, c.timeline_in_ms] for t, c in hit],
                 position=[transform.get('position_x'), transform.get('position_y')], said=page.save_state.text())
            shot('21-file-dropped-on-picture')
            settle(2500)
            shot('22-file-dropped-on-picture-later')
            page.undo_stack.undo()
            settle(500)

            # ---------------------------------------------------------- A3: clips up and down
            reset_view()
            lanes = timeline._video_track_rects()
            clip = clip_on(v2, 2_000)
            above = QPoint(round(timeline._time_to_x(4_500)), round(lanes[v3].top() - lanes[v3].height() / 2))
            state = press_and_move(v2, clip, above)
            shot('30-clip-above-top')
            release(above)
            order = [t.id for t in project.video_tracks]
            moved = next((t.id for t in project.video_tracks if any(c.id == clip.id for c in t.clips)), '')
            note('a clip dragged above the top lane shows a new top track and goes there',
                 state['lane_kind'] == 'new' and state['new_track_index'] == 3 and moved == order[-1] and len(order) == 4,
                 **state, order=order)
            page.undo_stack.undo()
            settle(400)

            reset_view()
            lanes = timeline._video_track_rects()
            clip = clip_on(v3, 12_000)
            between = QPoint(round(timeline._time_to_x(14_500)), round(lanes[v2].bottom()) + 1)  # V2 / V1 seam
            state = press_and_move(v3, clip, between)
            shot('31-clip-between-v2-v1')
            release(between)
            order = [t.id for t in project.video_tracks]
            moved = next((t.id for t in project.video_tracks if any(c.id == clip.id for c in t.clips)), '')
            note('a clip dragged to the seam between V2 and V1 shows a track put in between and goes there',
                 state['lane_kind'] == 'new' and state['new_track_index'] == 1 and moved and order.index(moved) == 1,
                 **state, order=order)
            page.undo_stack.undo()
            settle(400)

            reset_view()
            lanes = timeline._video_track_rects()
            clip = clip_on(v3, 12_000)
            down = QPoint(round(timeline._time_to_x(30_500)), row_y(v2))
            state = press_and_move(v3, clip, down)
            shot('32-clip-down-onto-v2')
            release(down)
            moved = next((t.id for t in project.video_tracks if any(c.id == clip.id for c in t.clips)), '')
            landed_at = next((c.timeline_in_ms for t in project.video_tracks for c in t.clips if c.id == clip.id), None)
            note('a clip dragged down onto a free spot of V2 shows V2 and goes there',
                 state['lane_kind'] == 'track' and state['target'] == v2 and moved == v2, **state, landed_at=landed_at)
            page.undo_stack.undo()
            settle(400)

            reset_view()
            lanes = timeline._video_track_rects()
            audio = timeline._audio_track_rects()
            clip = clip_on(v2, 2_000)
            bottom = max(r.bottom() for r in audio.values()) if audio else lanes['V1'].bottom()
            below = QPoint(round(timeline._time_to_x(4_500)), round(bottom) + 12)
            state = press_and_move(v2, clip, below)
            shot('33-clip-below-main')
            release(below)
            order = [t.id for t in project.video_tracks]
            note('below the main picture lane it says it cannot go there, and nothing changes',
                 bool(state['invalid']) and order == ['V1', 'V2', 'V3'], **state, order=order)

            reset_view()
            lanes = timeline._video_track_rects()
            clip = clip_on(v2, 2_000)
            above = QPoint(round(timeline._time_to_x(4_500)), round(lanes[v3].top() - lanes[v3].height() / 2))
            press_and_move(v2, clip, above)
            app.sendEvent(timeline, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
            settle(200)
            shot('34-clip-esc')
            release(above)
            note('Esc during the drag cancels it', [t.id for t in project.video_tracks] == ['V1', 'V2', 'V3']
                 and any(c.id == clip.id for c in project.video_tracks[1].clips))

            # ---------------------------------------------------------- A4: from 本工程素材 / source monitor / 本机素材库
            # The same mime data the pool grid, the source monitor and the library grid put on a drag
            # (media_pool_view.startDrag, StudioSourceMonitor.start_drag, asset_vault_grid -> drag_file).
            from ..studio.studio_source_monitor import source_mime
            from ..timeline.source_selection import SourceSelection

            def placement():
                overlay = getattr(getattr(page, 'source_timeline_drop', None), 'overlay', None)
                return dict(getattr(overlay, 'placement', None) or {})

            def drop_between(step, title, mime, wait_until):
                reset_view()
                rows = timeline._video_track_rects()
                seam = QPoint(round(timeline._time_to_x(22_000)), round(rows[v2].top()))      # V3 above, V2 below
                facts = deliver(timeline, seam, mime)
                facts.update(preview_facts(), placement=placement())
                shot(f'{step}-over-gap')
                note(f'{title}: between V3 and V2 shows a track put in between',
                     facts['accepted'] and facts.get('preview_kind') == 'new' and facts.get('preview_index') == 2
                     and bool(facts.get('preview_label')), **facts)
                # index(), not count(): a push after an undo drops the undone steps from the stack.
                before_undo, count = page.undo_stack.index(), len(project.video_tracks)
                facts = deliver(timeline, seam, mime, drop=True, wait=False)
                done = settle(20000, until=lambda: page.undo_stack.index() > before_undo and wait_until())
                settle(800)
                shot(f'{int(step) + 1}-dropped-in-gap')
                order = [t.id for t in project.video_tracks]
                made = [t.id for t in project.video_tracks][2] if len(order) == count + 1 else ''
                note(f'{title}: dropped there, one undo step, the new track is the third lane from the bottom',
                     done and made and made not in ('V1', 'V2', 'V3') and page.undo_stack.index() == before_undo + 1,
                     **facts, order=order, tracks=tracks(), said=page.save_state.text())
                page.undo_stack.undo()
                settle(600)
                note(f'{title}: one undo takes it away', [t.id for t in project.video_tracks] == ['V1', 'V2', 'V3'],
                     order=[t.id for t in project.video_tracks])

            picture = spec['picture']
            drop_between('40', 'a picture from 本工程素材',
                         source_mime(project, SourceSelection.capture(project, picture, 'auto')),
                         lambda: len([c for t in project.video_tracks for c in t.clips if c.asset_id == picture]) == 3)
            monitor = page.source_monitor
            main_asset = project.media_pool[0].asset_id
            monitor.open_asset(main_asset)
            settle(800)
            monitor.set_boundary('in_ms', 3000)
            monitor.set_boundary('out_ms', 6000)
            drop_between('42', 'marked 3 s of the main video from the source monitor',
                         source_mime(project, SourceSelection.capture(project, main_asset, 'auto')),
                         lambda: len(project.video_tracks) == 4)
            library = QMimeData()
            library.setData('application/x-2byteasr-vault-file', str(files['video']).encode('utf8'))
            pool_before = pool_count()
            drop_between('44', 'a clip from 本机素材库', library, lambda: bool(landed(files['video'])))
            note('the library clip left the pool as it was after undo', pool_count() == pool_before, pool=pool_count())

            # ---------------------------------------------------------- the view stays after an edit and its undo
            # With 播放头居中 on and the playhead at 6 s, a centred view starts at -14 s. An edit and its undo
            # moved a 0-40 s view there (and one the user scrolled to, once the 2 s gesture pause was over).
            toggle = page.selection_center_toggle
            was_centred = toggle.isChecked()
            toggle.setChecked(True)
            page._seek(6.)
            settle(800)
            from ..timeline.studio_clip_edit import clip_edit_command

            def edit_and_undo(name, start):
                views = [timeline.visible_start_ms]
                clip = clip_on(v3, 12_000)
                page.undo_stack.push(clip_edit_command(project, v3, 'move', clip_id=clip.id, start=start, page=page))
                settle(2600)
                views.append(timeline.visible_start_ms)
                page.undo_stack.undo()
                settle(2600)
                views.append(timeline.visible_start_ms)
                shot(name)
                return views

            timeline.set_visible_window(0, 40_000)
            settle(2600)
            views = edit_and_undo('50-view-at-0-after-edit-and-undo', 14_000)
            note('播放头居中, a 0-40 s view: an edit and its undo leave it at 0 (not -14 s)',
                 views == [0, 0, 0], views=views, playhead=int(timeline.playhead_ms))
            timeline.horizontal_scrollbar.setValue(10_000)
            settle(2600)
            views = edit_and_undo('51-scrolled-view-after-edit-and-undo', 15_000)
            note('播放头居中, a view the user scrolled to stays after an edit and its undo',
                 views == [10_000, 10_000, 10_000], views=views, playhead=int(timeline.playhead_ms))
            clicked = QPoint(round(timeline._time_to_x(30_000)), 12)
            mouse(timeline, QMouseEvent.Type.MouseButtonPress, clicked, Qt.MouseButton.LeftButton)
            mouse(timeline, QMouseEvent.Type.MouseButtonRelease, clicked, Qt.MouseButton.NoButton)
            settle(1500)
            note('播放头居中: a click on the ruler still moves the playhead there and centres it',
                 abs(int(timeline.playhead_ms) - 30_000) <= 200 and abs(timeline.visible_start_ms - (int(timeline.playhead_ms) - 20_000)) <= 200,
                 view=timeline.visible_start_ms, playhead=int(timeline.playhead_ms))
            shot('52-ruler-click-centres')
            toggle.setChecked(was_centred)
            settle(300)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        app.removeEventFilter(receivers)
        result['passed'] = bool(result['steps']) and not result['errors'] and all(s['ok'] for s in result['steps'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def native_evidence(page, global_point):
        """What Windows itself finds at the point: the window it would hand a drag to, and drop targets."""
        if sys.platform != 'win32':
            return {}
        import ctypes
        from ctypes import wintypes
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.WindowFromPoint.argtypes = [wintypes.POINT]
        user.WindowFromPoint.restype = wintypes.HWND
        user.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        user.GetPropW.restype = wintypes.HANDLE
        user.IsWindowEnabled.argtypes = [wintypes.HWND]
        user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user.GetAncestor.restype = wintypes.HWND
        ratio = page.devicePixelRatioF()
        under = int(user.WindowFromPoint(wintypes.POINT(round(global_point.x() * ratio), round(global_point.y() * ratio))) or 0)
        canvas = int(page.video.winId())
        main = int(window.winId())
        from ..studio.canvas_native_region import _child_window_api
        mpv = _child_window_api().find(canvas)

        def target(hwnd):
            return bool(hwnd and user.GetPropW(hwnd, 'OleDropTargetInterface'))
        return dict(under_point=under, under_point_is_canvas=under == canvas, under_point_is_main=under == main,
                    under_point_is_mpv=bool(mpv and under == mpv), mpv_window=mpv,
                    mpv_enabled=bool(mpv and user.IsWindowEnabled(mpv)), mpv_drop_target=target(mpv),
                    canvas_drop_target=target(canvas), main_drop_target=target(main),
                    under_root_is_main=int(user.GetAncestor(under, 2) or 0) == main if under else False)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
