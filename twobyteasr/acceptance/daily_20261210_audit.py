"""Real-window check of the 2026-12-10 workbench batch on top of the daily of 12-10 00:19 (4dc4a15f).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261210`` (isolated data, offline, from
``scripts/verify_daily_20261210_headed.py``; source or frozen). The project is the 3D demo scene
(``layer3d_demo``: five cards fanned out in depth, a flat title, a camera on a turning null) with a
sixth 3D card, 方向卡, that turns with 方向 only and has 位置 keys.

The commits checked: 72af159d 61e7d24d 689bb31c ed37146c aec894b1 c95759a4 5d3aeefd c09fba42
27adbbd4 5b29e0ec c2addd1a. Pointer and keyboard are never used: drags and drops are Qt events
sent to the windows and widgets, buttons are clicked through ``click()``.

* imports: every ``twobyteasr`` module those commits changed or added imports in this program.
* engine: the 3D engine loads (from inside the package when frozen) and opens an adapter.
* D1: with V1's eye off the canvas runs on its own clock and still takes the playback pictures.
* E1: the colour scopes are 波形 and 直方图 only.
* C: 素材库 is a tool page right after 素材; both are picture grids without second-level tabs; the
  source monitor has no step buttons and I / O sit beside play.
* B: a 3D card shows 方向 without X / Y 旋转 and 旋转; × clears one value's keys and keeps the
  playhead's value; 恢复默认值; each one undo step; no sound line, no empty 对象蒙版 card.
* G: the parent card's chip shows the camera's parent.
* A: a picture file dropped on the seam between two lanes makes a track there, at the drop time, in
  one undo step.
* D2: the main dividers are guided; a drag moves a guide line and resizes only on release.
* F: a bilingual project writes a translation-only SRT / ASS, the line at the one-line position.
* E2: the Looks studio writes a look on 确定 and closes, one undo step.
"""
from __future__ import annotations

import importlib
import json
import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path

CHANGED = (
    'acceptance.source_monitor_audit', 'acceptance.studio_acceptance_audit', 'acceptance.studio_splitter_audit',
    'acceptance.timeline_drop_feedback_audit', 'caption_style.bilingual_layout', 'exports.studio_export_ui',
    'exports.studio_subtitle_export', 'exports.subtitle_export_task', 'playback.color_grading_engine',
    'playback.video_compositor', 'studio.asset_vault_grid', 'studio.asset_vault_ui', 'studio.canvas_native_region',
    'studio.canvas_overlays', 'studio.color_grading_ui', 'studio.local_asset_vault', 'studio.looks_studio_dialog',
    'studio.media_pool_view', 'studio.object_mask_ui', 'studio.parenting_ui', 'studio.source_timeline_drop',
    'studio.space_rows', 'studio.splitter_drag', 'studio.studio_context_tabs', 'studio.studio_media_drop',
    'studio.studio_media_pool_ui', 'studio.studio_source_monitor', 'studio.studio_video_flow',
    'studio.studio_widgets', 'studio.studio_workspace', 'studio.timeline_file_drop', 'studio.timeline_lane_target',
    'studio.timeline_media_lanes', 'studio.tool_panel_pages', 'studio.tool_tab_bar', 'studio.video_motion_list',
    'studio.video_property_keys', 'timeline.layer_placement', 'timeline.studio_clip_edit',
)
FACING_CARD = '方向卡'          # the fixture's sixth card: 3D, 方向 30° about Y, 位置 X keyed .30 -> .70 over 12 s


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, QRect, Qt, QTimer, QUrl
    from PySide6.QtGui import (QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QGuiApplication,
                               QImage, QMouseEvent, QPainter)
    from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QListView, QScrollArea, QTabBar, QTabWidget
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    hook = sys.excepthook
    began_all = time.monotonic()

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def shot(name, widget=None, overlays=()):
        """A picture of the window (and of ``widget`` alone); ``overlays`` are own top-level windows
        (a guide line) painted where they stand."""
        settle(250)
        picture = window.grab()
        if overlays:
            painter = QPainter(picture)
            for overlay in overlays:
                painter.drawPixmap(window.mapFromGlobal(overlay.mapToGlobal(QPoint(0, 0))), overlay.grab())
            painter.end()
        picture.save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')
        if widget is not None:
            widget.grab().save(str(output / f'{name}-detail.png'))
            result['shots'].append(f'{name}-detail.png')

    def find(page, name):
        return next(((track, clip) for track in page.project.video_tracks for clip in track.clips
                     if track.name == name), (None, None))

    def live(page, clip_id):
        return next((clip for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id), None)

    def select(page, track, clip):
        page.timeline.selected_segment_ids = {clip.id}
        page.timeline.video_clip_selected.emit(track.id, clip.id)
        settle(400)

    def seek(page, ms):
        page.video.set_paused(True)
        page._seek(ms / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        if abs(int(page.timeline.playhead_ms) - ms) > 40:
            page.timeline.set_playhead(ms)
        settle(300)

    def reveal(widget):
        area = widget.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(widget, 0, 12)
        settle(300)

    def panel_widget(page):
        return getattr(page, 'context_panel', None) or page.context_drawer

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

    # ------------------------------------------------------------------ 1 imports
    def imports(_page):
        failed = {}
        began = time.monotonic()
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        result['metrics']['imports_s'] = round(time.monotonic() - began, 2)
        check(f'imports: 这批提交改动/新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    # ------------------------------------------------------------------ 2 engine
    def engine(_page):
        from ..playback import gpu_engine
        done = threading.Event()
        threading.Thread(target=lambda: (gpu_engine.shared(), done.set()), name='acceptance-engine', daemon=True).start()
        settle(30000, until=done.is_set)
        status = gpu_engine.status()
        result['metrics']['engine'] = status
        module = str(status.get('module') or '')
        inside = True
        if result['frozen']:
            bundle = str(getattr(sys, '_MEIPASS', '') or '')
            inside = bool(bundle) and Path(module).resolve().is_relative_to(Path(bundle).resolve())
        check('engine: 3D 内核能载入（冻结时从包内）并打开图形适配器',
              status.get('loaded') and status.get('engine') and inside and status.get('adapter'),
              dict(module=module, adapter=status.get('adapter'), error=status.get('error')))

    # ------------------------------------------------------------------ 3 D1: V1 hidden, the layers still play
    def d1_hidden_v1_playback(page):
        from ..playback.video_composition_worker import VideoCompositionWorker
        canvas, stack = page.video, page.undo_stack
        v1 = page.project.video_tracks[0]
        if hasattr(page, 'volume_slider'):
            page.volume_slider.setValue(0)

        def holds():
            return dict(clock_only=bool(getattr(canvas, '_clock_only', False)),
                        attached=bool(getattr(canvas, '_media_attached', False)),
                        media=Path(str(getattr(canvas, '_media_path', '') or '')).name[:40],
                        preview=str(getattr(page, '_active_video_preview_key', '') or '')[:40])
        clock = lambda: float(canvas._playback_clock.presentation_position_ms())  # noqa: E731

        def decoder_facts(runtime):
            pipe = getattr(runtime, '_pipe', None)
            if pipe is None:
                return None
            snap = pipe.snapshot()
            return dict({key: snap.get(key) for key in ('state', 'error', 'starts', 'decoded', 'failures', 'pid',
                                                         'epoch', 'thread_alive', 'heartbeat_age_ms', 'eof')},
                        source=Path(str(snap.get('source_path') or '')).name[-30:],
                        stderr=[line[-160:] for line in (snap.get('stderr') or [])[-4:]],
                        requests=[dict(ms=r.get('source_ms'), gen=r.get('generation'), epoch=r.get('epoch'),
                                       paused=r.get('paused'), restart=r.get('restart'))
                                  for r in (snap.get('recent_requests') or [])[-4:]])

        def layer_facts():
            """Per layer of the compositor: is it one picture, has its decoder delivered a frame."""
            scene = getattr(page, 'video_compositor', None)
            facts = []
            for layer in list(getattr(scene, '_layers', None) or ()):
                runtime = (getattr(scene, '_players', None) or {}).get(str(layer.get('clip_id')))
                last = getattr(runtime, 'last_frame', None)
                facts.append(dict(clip=str(layer.get('clip_id'))[-6:], one_frame=bool(layer.get('one_frame')),
                                  source=Path(str(layer.get('source_path') or '')).name[:24],
                                  pipe=bool(getattr(runtime, '_pipe', None)), last_frame=last is not None,
                                  same_path=bool(last is not None and last.path == getattr(runtime, '_pending_path', None)),
                                  pending=str(getattr(runtime, '_pending_path', ''))[-60:],
                                  frame_path=str(getattr(last, 'path', ''))[-60:],
                                  state=str(getattr(runtime, 'state', '')), generation=getattr(runtime, 'generation', None),
                                  frame_generation=getattr(last, 'generation', None),
                                  epoch=getattr(runtime, '_epoch', None), frame_epoch=getattr(last, 'epoch', None),
                                  decoder=decoder_facts(runtime)))
            return facts

        def paused_facts():
            from ..playback import space_composer
            drawn = []
            finish = space_composer.Frame.finish

            def finished(self, target):
                report = finish(self, target)
                drawn.append(self._composer.name)
                return report
            space_composer.Frame.finish = finished
            try:
                settle(1500)                                  # the pictures' first frames arrive
            finally:
                space_composer.Frame.finish = finish
            return dict(holds(), composer_frames={name: drawn.count(name) for name in set(drawn)}, layers=layer_facts())

        def play(seconds, picture=None):
            """Play from the playhead for ``seconds``; what the compositor published meanwhile."""
            seen, frame = [], []
            original = VideoCompositionWorker._submit

            def submit(self, image, rect, context):
                accepted = original(self, image, rect, context)
                if (accepted and picture and getattr(canvas, '_clock_only', False)
                        and (not frame or len(seen) % 20 == 0)):        # a copy now and then
                    frame[:] = [image.copy()]
                seen.append((time.perf_counter(), context.get('project_ms'), bool(accepted),
                             bool(getattr(canvas, '_clock_only', False))))
                return accepted
            VideoCompositionWorker._submit = submit
            # Also listened to (nothing changed): the frames the 3D composer drew, by composer, and
            # the overlays the GUI thread handed to the canvas.
            from ..playback import space_composer
            drawn, handed = [], []
            finish = space_composer.Frame.finish

            def finished(self, target):
                report = finish(self, target)
                drawn.append((time.perf_counter(), self._composer.name, self._project_ms))
                return report
            space_composer.Frame.finish = finished
            publish = canvas.publish_compositor_overlay

            def published(overlay_id, *args, **kwargs):
                accepted = publish(overlay_id, *args, **kwargs)
                handed.append((time.perf_counter(), int(overlay_id), bool(accepted),
                               (kwargs.get('context') or {}).get('project_ms')))
                return accepted
            canvas.publish_compositor_overlay = published
            scene = getattr(page, 'video_compositor', None)
            try:
                before_ms = clock()
                page._toggle_playback()
                started = settle(8000, until=lambda: not canvas._paused and clock() > before_ms + 100)
                began = time.perf_counter()
                settle(round(seconds * 1000))
                ended = time.perf_counter()
                state = holds()
                state.update(async_video=bool(getattr(scene, '_async_video_active', False)),
                             composes_base=bool(getattr(scene, '_composes_base', False)),
                             scene_layers=len(getattr(scene, '_layers', None) or ()),
                             scene_visible=bool(scene.isVisible()) if scene is not None else None)
                worker = getattr(scene, '_async_compositor', None)
                if worker is not None:
                    state.update(worker=dict(alive=worker.thread.is_alive(), submitted=worker.submitted_count,
                                             rendered=worker.rendered_count, frames=len(worker.frames or {}),
                                             layers=len((worker.state or {}).get('layers') or ())))
                state.update(layers=layer_facts())
                after_ms = clock()
                if not canvas._paused:
                    page._toggle_playback()
                settle(800)
            finally:
                VideoCompositionWorker._submit = original
                space_composer.Frame.finish = finish
                del canvas.publish_compositor_overlay
            if picture and frame:          # what the canvas took (a grab of the window cannot see mpv's surface)
                frame[0].save(str(output / f'{picture}.png'))
                result['shots'].append(f'{picture}.png')
            window_drawn = [row for row in drawn if began <= row[0] <= ended]
            window_handed = [row for row in handed if began <= row[0] <= ended]
            state.update(composer_frames={name: sum(1 for row in window_drawn if row[1] == name)
                                          for name in {row[1] for row in window_drawn}},
                         composer_distinct_ms=len({row[2] for row in window_drawn if row[2] is not None}),
                         overlays_handed=len(window_handed), overlays_accepted=sum(1 for row in window_handed if row[2]),
                         overlay_ids=sorted({row[1] for row in window_handed}))
            rows = [row for row in seen if began <= row[0] <= ended]
            taken = [row for row in rows if row[2] and row[3]]
            moments = sorted({row[1] for row in rows if row[2] and row[1] is not None})
            return dict(started=started, playing=state, played_ms=round(after_ms - before_ms), published=len(rows),
                        accepted=sum(1 for row in rows if row[2]), accepted_clock_only=len(taken),
                        distinct_project_ms=len(moments), sample_ms=moments[::max(1, len(moments) // 6)])
        index = stack.index()
        page._video_track_action(v1.id, 'enabled')
        settle(1200)
        hidden = not page.project.video_tracks[0].enabled
        # After the film (12-16 s) only PNG pictures: the canvas runs on its own clock. Over the film
        # (0-12 s) the lowest shown layer is a generated card the player opens, so the canvas keeps a
        # file there. Then after the film once more: the same playback worker, its layers changed.
        seek(page, 12500)
        after_film = dict(paused=paused_facts(), **play(2.0, 'd1-clock-only-frame'))
        seek(page, 1200)
        over_film = dict(paused=holds(), **play(1.2))
        seek(page, 12500)
        again = dict(paused=paused_facts(), **play(2.0))
        detail = dict(v1_hidden=hidden, after_film=after_film, over_film=over_film, after_film_again=again)
        result['metrics']['d1'] = detail
        check('D1: V1 眼睛关掉、画布只跑时钟（_clock_only，下面只有图片）时播放约 2 秒，3D 父子图片的新画面被画布收下',
              hidden and after_film['started'] and after_film['playing']['clock_only']
              and after_film['accepted_clock_only'] > 0 and after_film['distinct_project_ms'] >= 3, after_film)
        check('D1: V1 眼睛关掉、下面还有生成的卡片时播放，画面也被画布收下（画布留着那张卡片的文件）',
              hidden and over_film['started'] and over_film['accepted'] > 0 and over_film['distinct_project_ms'] >= 3,
              over_film)
        check('D1: 播过卡片段后再回到只有图片的段落播放，画布仍收下新的 3D 画面',
              hidden and again['started'] and again['playing']['clock_only']
              and again['accepted_clock_only'] > 0 and again['distinct_project_ms'] >= 3, again)
        if stack.index() == index + 1:
            stack.undo()
        settle(1200)
        check('D1: 撤销后 V1 重新显示', page.project.video_tracks[0].enabled and stack.index() == index,
              dict(enabled=page.project.video_tracks[0].enabled, undo_index=stack.index(), before=index))

    # ------------------------------------------------------------------ 4 E1: scopes
    def e1_scopes(page):
        from ..studio.tool_panel_pages import show_tool_panel
        panel = show_tool_panel(page, 'color')
        settle(800)
        buttons = getattr(panel, 'scope_buttons', {}) or {}
        labels = [button.text() for button in buttons.values()]
        vector = [b.text() for b in panel.findChildren(QAbstractButton) if b.text() == '矢量']
        count = panel.scope_stack.count() if hasattr(panel, 'scope_stack') else None
        if hasattr(panel, 'scope_stack'):
            reveal(panel.scope_stack)
        shot('e1-color-scopes', panel_widget(page))
        check('E1: 调色示波器只有「波形」「直方图」，没有「矢量」',
              labels == ['波形', '直方图'] and count == 2 and not vector and not hasattr(panel, 'vector'),
              dict(labels=labels, stack=count, vector_buttons=vector, has_vector=hasattr(panel, 'vector')))

    # ------------------------------------------------------------------ 5 C: 素材库 page, grids, source transport
    def c_library(page):
        from ..studio import studio_source_monitor
        from ..studio.media_pool_view import CARD_MIN
        from ..studio.tool_panel_pages import page_index, show_tool_panel
        media, library = page_index('media'), page_index('library')
        tools = page.context_tools
        order = list(tools.visible_order())
        label = tools.buttons[library].text()
        names = [page.context_drawer.tabText(i) for i in order]
        check('C: 工具面板有「素材库」一级页签，顺序紧跟「素材」',
              label == '素材库' and media in order and library in order and order.index(library) == order.index(media) + 1,
              dict(order=names, label=label))
        show_tool_panel(page, 'media')
        settle(800)
        pool = page.media_pool_panel
        assets = pool.assets
        media_grid = dict(icon_mode=assets.viewMode() == QListView.ViewMode.IconMode, thumbnails=bool(assets.thumbnail_mode),
                          grid=list(assets.gridSize().toTuple()), rows=assets.model().rowCount())
        shot('c-tool-media', panel_widget(page))
        panel = show_tool_panel(page, 'library')
        settle(800)
        root = output / 'library'
        (root / '图片').mkdir(parents=True, exist_ok=True)
        for name, colour in (('蓝色背景.png', '#3fa7ff'), ('黄色贴纸.png', '#ffcc00'), ('绿色.png', '#3fae7a')):
            picture = QImage(320, 180, QImage.Format.Format_ARGB32)
            picture.fill(QColor(colour))
            picture.save(str(root / '图片' / name))
        panel.vault.mount(root)
        panel.refresh()
        settle(400)
        grid = panel.grid
        model = grid.model()
        settle(5000, until=lambda: all(panel.pictures.get(row)[0] is not None for row in model.rows)
               if hasattr(panel, 'pictures') else True)
        library_grid = dict(icon_mode=grid.viewMode() == QListView.ViewMode.IconMode, grid=list(grid.gridSize().toTuple()),
                            rows=model.rowCount(),
                            card=list(grid.visualRect(model.index(0, 0)).size().toTuple()) if model.rowCount() else None)
        shot('c-tool-library', panel_widget(page))
        check('C: 素材页与素材库页都是网格视图（大缩略图，卡片不窄于 128 px）',
              media_grid['icon_mode'] and media_grid['thumbnails'] and media_grid['grid'][0] >= CARD_MIN
              and library_grid['icon_mode'] and library_grid['grid'][0] >= CARD_MIN and library_grid['rows'] == 3,
              dict(media=media_grid, library=library_grid))
        bars = sorted({bar.tabText(i) for bar in page.findChildren(QTabBar) for i in range(bar.count())})
        second = [text for text in bars if text in ('本工程素材', '本机素材库')]
        check('C: 素材库页没有「本工程素材 / 本机素材库」二级页签',
              not second and not panel.findChildren(QTabWidget) and not pool.findChildren(QTabWidget)
              and not hasattr(pool, 'vault_tabs'),
              dict(second_level=second, library_tabs=len(panel.findChildren(QTabWidget)),
                   media_tabs=len(pool.findChildren(QTabWidget)), vault_tabs=hasattr(pool, 'vault_tabs')))
        # The source monitor's transport.
        backdrop = next((a for a in page.project.media_pool if Path(a.canonical_source).name == 'backdrop.mp4'), None)
        monitor = page.source_monitor
        if backdrop is None:
            check('C: 源素材监视器没有前一帧 / 后一帧，I、O 紧贴播放键', False, 'no backdrop asset in the media pool')
            return
        studio_source_monitor.open_source_monitor(page, backdrop.asset_id)
        settle(3000, until=lambda: monitor.asset is not None)
        settle(800)

        def box(widget):
            corner = widget.mapTo(monitor, QPoint(0, 0))
            return QRect(corner, widget.size())
        play, point_in, point_out = monitor.play_button, monitor.point_buttons['in_ms'], monitor.point_buttons['out_ms']
        steps = [b.toolTip() for b in monitor.findChildren(QAbstractButton)
                 if b.toolTip().startswith(('后退 1 帧', '前进 1 帧', '上一帧', '下一帧'))]
        gap_in = box(play).left() - (box(point_in).left() + box(point_in).width())
        gap_out = box(point_out).left() - (box(play).left() + box(play).width())
        middle = abs(box(point_in).center().y() - box(play).center().y()), abs(box(point_out).center().y() - box(play).center().y())
        detail = dict(shown=page.source_tabs.currentWidget() is monitor, visible=[play.isVisible(), point_in.isVisible(), point_out.isVisible()],
                      transport_buttons=len(monitor.transport_buttons), step_buttons=steps, gap_in=gap_in, gap_out=gap_out,
                      centre_offsets=list(middle), play=box(play).getRect(), i=box(point_in).getRect(), o=box(point_out).getRect())
        bar = monitor.play_button.parentWidget()
        shot('c-source-transport', bar if bar is not None and bar is not monitor else monitor)
        check('C: 源素材监视器没有前一帧 / 后一帧按钮，I、O 紧贴播放键（间距 0–8 px、同一行）',
              detail['shown'] and all(detail['visible']) and monitor.transport_buttons == (play,) and not steps
              and 0 <= gap_in <= 8 and 0 <= gap_out <= 8 and max(middle) <= 4, detail)

    # ------------------------------------------------------------------ 6 B: transform card
    def b_transform(page):
        from ..studio.tool_panel_pages import show_tool_panel
        from ..timeline import layer3d, space_math
        stack = page.undo_stack
        track, card = find(page, FACING_CARD)
        if card is None:
            check('B: 选中 3D 卡片时「方向」可见，X/Y 旋转与旋转隐藏', False, f'no {FACING_CARD} layer')
            return
        seek(page, 3000)
        select(page, track, card)
        show_tool_panel(page, 'video')
        page._refresh_video_transform_panel()
        settle(600)
        listed = page.video_motion_list
        shown = [row.name for row in listed.order if not row.isHidden()]
        rows = page.space_rows
        check('B: 选中 3D 卡片（方向 30°、旋转为 0 且无关键帧）时「方向」行可见，「X 旋转」「Y 旋转」「旋转」行隐藏',
              rows.switch.isChecked() and 'orientation' in shown and 'position_z' in shown
              and not {'rotation_x', 'rotation_y', 'rotation'} & set(shown),
              dict(shown=shown, switch=rows.switch.isChecked()))
        reset = page.video_transform_reset
        position, opacity = listed.rows['position'].keys, listed.rows['opacity'].keys
        position.refresh(force=True)
        opacity.refresh(force=True)
        drops = dict(position=position.drop is not None and not position.drop.isHidden(),
                     opacity=opacity.drop is not None and not opacity.drop.isHidden())
        reveal(page.video_motion_card)
        shot('b-transform-3d', page.video_motion_card)
        check('B: 按钮文字是「恢复默认值」；有关键帧的「位置」旁有 ×，没关键帧的「不透明度」没有',
              reset.text() == '恢复默认值' and drops['position'] and not drops['opacity'],
              dict(reset=reset.text(), drops=drops, tip=position.drop.toolTip() if position.drop else None))
        # × on 位置: one undo step, the value at the playhead (3 s of 12: .30 + .40 / 4 = .40) stays.
        index = stack.index()
        if position.drop is not None:
            position.drop.click()
        settle(500)
        clip = live(page, card.id)
        motion = (clip.effects or {}).get('video_keyframes') or {}
        detail = dict(steps=stack.index() - index, text=stack.undoText(), position_x=round(clip.transform.position_x, 4),
                      keyed=sorted(motion), playhead=int(page.timeline.playhead_ms))
        check('B: 点「位置」旁的 × 清掉它的关键帧是一步撤销，播放头处的值（0.40）保留',
              stack.index() == index + 1 and stack.undoText() == '清除位置关键帧' and 'position_x' not in motion
              and abs(clip.transform.position_x - .40) < .005, detail)
        stack.undo()
        settle(400)
        back = ((live(page, card.id).effects or {}).get('video_keyframes') or {}).get('position_x')
        check('B: 撤销后「位置」关键帧回来', bool(back) and stack.index() == index, dict(points=back))
        # 恢复默认值: one undo step.
        index = stack.index()
        reset.click()
        settle(500)
        clip = live(page, card.id)
        space = layer3d.cleaned((clip.effects or {}).get(layer3d.KEY)) or {}
        values = {key: round(getattr(clip.transform, key), 4) for key in ('position_x', 'position_y', 'scale_x', 'scale_y',
                                                                        'rotation', 'opacity', 'anchor_x', 'anchor_y')}
        detail = dict(steps=stack.index() - index, text=stack.undoText(), values=values,
                      orientation=[round(v, 4) for v in space.get('orientation', [])],
                      keyed=sorted((clip.effects or {}).get('video_keyframes') or {}))
        check('B: 「恢复默认值」一步撤销：居中、100%、方向 0°、不透明度 100%，关键帧清掉',
              stack.index() == index + 1 and stack.undoText() == '恢复默认值'
              and values == dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1., anchor_x=.5, anchor_y=.5)
              and all(abs(a - b) < 1e-6 for a, b in zip(space.get('orientation', []), space_math.NO_TURN))
              and not (clip.effects or {}).get('video_keyframes'), detail)
        stack.undo()
        settle(400)
        clip = live(page, card.id)
        space = layer3d.cleaned((clip.effects or {}).get(layer3d.KEY)) or {}
        check('B: 撤销「恢复默认值」后方向与关键帧都回来',
              stack.index() == index and abs(space.get('orientation', [0, 0, 0, 1])[3] - 1) > 1e-3
              and bool(((clip.effects or {}).get('video_keyframes') or {}).get('position_x')),
              dict(orientation=space.get('orientation'), keyed=sorted((clip.effects or {}).get('video_keyframes') or {})))
        hint = [label.text() for label in page.findChildren(QLabel) if '声音开关' in label.text()]
        mask = getattr(page, 'video_mask_card', None)
        check('B: 视频页没有「声音开关、Solo 和音量…」那行字；没有蒙版、没开蒙版工具时「对象蒙版」卡隐藏',
              not hint and mask is not None and mask.isHidden(),
              dict(hint=hint, mask_card=None if mask is None else ('hidden' if mask.isHidden() else 'shown')))

    # ------------------------------------------------------------------ 7 G: parent chip
    def g_parent(page):
        from ..studio.parenting_ui import ParentChip
        from ..studio.tool_panel_pages import show_tool_panel
        track, camera = find(page, '摄像机')
        if camera is None:
            check('G: 有父级的层，父级卡显示芯片和父级名', False, 'no camera layer')
            return
        seek(page, 6000)
        select(page, track, camera)
        show_tool_panel(page, 'video')
        card = page.parent_card
        card.refresh()
        card.card.set_expanded(True)
        settle(500)
        chip = card.chip
        reveal(card.card)
        shot('g-parent-chip', card.card)
        detail = dict(is_chip=isinstance(chip, ParentChip), card_visible=card.card.isVisible(), chip_visible=chip.isVisible(),
                      text=chip.text(), state=chip.shown.state, clear_visible=chip.clear.isVisible(),
                      size=list(chip.size().toTuple()))
        check('G: 选中挂在空对象上的摄像机，父级卡显示芯片（可见、写着父级「支架」、带 × 解除）',
              detail['is_chip'] and detail['chip_visible'] and '支架' in detail['text'] and detail['state'] == 'clip'
              and detail['clear_visible'], detail)
        card.card.set_expanded(False)
        settle(200)

    # ------------------------------------------------------------------ 8 A: a file dropped on the timeline
    def a_drop(page):
        timeline, stack = page.timeline, page.undo_stack
        folder = output / 'drop'
        folder.mkdir(exist_ok=True)
        path = folder / '拖入的图片.png'
        picture = QImage(480, 270, QImage.Format.Format_ARGB32)
        picture.fill(QColor('#e0607e'))
        picture.save(str(path))
        seek(page, 1000)
        timeline.set_visible_window(0, 12_000)
        snap = getattr(timeline, 'snap_enabled', None)
        timeline.snap_enabled = False
        settle(500)
        tracks = page.project.video_tracks
        rects = timeline._video_track_rects()
        area = timeline.visibleRegion().boundingRect()      # the part of the timeline the window shows
        seam = None
        for number in range(1, len(tracks) - 1):        # between a picture lane and the one above it
            lower, upper = rects.get(tracks[number].id), rects.get(tracks[number + 1].id)
            if lower is None or upper is None:
                continue
            if area.top() + 4 < upper.top() and lower.bottom() < area.bottom() - 4:
                seam = number
                break
        if seam is None:
            check('A: 向时间线两条轨之间投放本地图片：新建一条轨、片段落在投放时间附近、一步撤销', False,
                  dict(reason='no two picture lanes in view', rects={k: v.getRect() for k, v in rects.items()},
                       area=area.getRect()))
            return
        drop_ms = 4000
        local = QPoint(round(timeline._time_to_x(drop_ms)), round(rects[tracks[seam].id].top()))
        lane = None
        try:
            from ..studio import timeline_lane_target
            found = timeline_lane_target.resolve(timeline, QPointF(local))
            lane = dict(kind=found.kind, index=found.index, where=found.where)
        except Exception as error:  # noqa: BLE001 - only a note
            lane = f'{type(error).__name__}: {error}'
        ids, pool, index = [t.id for t in tracks], len(page.project.media_pool), stack.index()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        options = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        receivers = Receivers()
        app.installEventFilter(receivers)
        # As Windows hands an Explorer drag to Qt (and ``timeline_drop_feedback_audit.deliver``): enter,
        # move and drop go to the top-level window under the point; Qt picks the widget.
        point = timeline.mapToGlobal(local)
        handle = QGuiApplication.topLevelAt(point) or window.windowHandle()
        inside = handle.mapFromGlobal(point)
        chain, widget = [], window.childAt(window.mapFromGlobal(point))
        while widget is not None and len(chain) < 12:
            chain.append(type(widget).__name__ + (f'#{widget.objectName()}' if widget.objectName() else ''))
            widget = widget.parentWidget()
        enter, move = QDragEnterEvent(inside, *options), QDragMoveEvent(inside, *options)
        QGuiApplication.sendEvent(handle, enter)
        QGuiApplication.sendEvent(handle, move)
        settle(300)
        preview = getattr(timeline, '_file_drop_preview', None) or {}
        if isinstance(preview, dict):
            shown = dict(label=str(preview.get('label', '')), message=str(preview.get('message', '')))
        else:
            shown = str(preview)[:120]
        shot('a-file-over-seam')
        drop = QDropEvent(QPointF(inside), *options)
        QGuiApplication.sendEvent(handle, drop)
        app.removeEventFilter(receivers)
        window_facts = dict(handle=type(handle).__name__, is_main=handle is window.windowHandle(),
                            window_point=window.mapFromGlobal(point).toTuple(), widget_chain=chain[:4], preview=shown)
        try:
            from ..studio import timeline_file_drop
            taken = timeline_file_drop.taken_here(page, mime)
            taken = None if taken is None else [[str(p) for p in part] for part in taken]
        except Exception as error:  # noqa: BLE001 - only a note
            taken = f'{type(error).__name__}: {error}'

        def landed():
            assets = {a.asset_id for a in page.project.media_pool if Path(a.canonical_source).name == path.name}
            return [(t.id, c) for t in page.project.video_tracks for c in t.clips if c.asset_id in assets]
        done = settle(15000 if drop.isAccepted() else 2000, until=lambda: bool(landed()))
        settle(800)
        hit = landed()
        order = [t.id for t in page.project.video_tracks]
        made = hit[0][0] if hit else ''
        detail = dict(accepted=move.isAccepted(), dropped=drop.isAccepted(), receivers=list(receivers.seen),
                      taken_here=taken, url=mime.urls()[0].toString(), window=window_facts,
                      lane=lane, expected_index=seam + 1,
                      new_tracks=[t for t in order if t not in ids], landed_track=made,
                      landed_index=order.index(made) if made in order else None,
                      clip_in=hit[0][1].timeline_in_ms if hit else None, drop_ms=drop_ms,
                      undo_steps=stack.index() - index, pool_added=len(page.project.media_pool) - pool)
        shot('a-file-dropped')
        check('A: 向时间线两条轨之间的缝投放本地图片：新建一条轨（就在那里）、片段落在投放时间 ±150 ms、一步撤销',
              done and len(hit) == 1 and made not in ids and len(order) == len(ids) + 1 and order.index(made) == seam + 1
              and abs(hit[0][1].timeline_in_ms - drop_ms) <= 150 and stack.index() == index + 1, detail)
        if stack.index() == index + 1:
            stack.undo()
        settle(600)
        check('A: 一步撤销撤掉新轨和片段', [t.id for t in page.project.video_tracks] == ids and not landed()
              and len(page.project.media_pool) == pool,
              dict(order=[t.id for t in page.project.video_tracks], pool=len(page.project.media_pool) - pool))
        if snap is not None:
            timeline.snap_enabled = snap

    # ------------------------------------------------------------------ 9 D2: guided dividers
    def d2_splitter(page):
        from ..studio import splitter_drag
        splitters = dict(workspace=page.workspace_splitter, upper=page.upper_splitter, center=page.center_splitter)
        guided = {name: bool(s.property('_drag_state_watched')) and bool(s.property('_drag_guide'))
                  for name, s in splitters.items()}
        check('D2: 工作台三条主分隔线都由 splitter_drag 接管（导引线模式）', all(guided.values()), guided)
        # A divider with room to move 60 px (the main one first): at this window size a panel can
        # already stand at its minimum. ``closestLegalPosition`` is what the guided drag asks too.
        choice = None
        for name in ('workspace', 'upper', 'center'):
            splitter = splitters[name]
            vertical = splitter.orientation() == Qt.Orientation.Vertical
            for number in range(1, splitter.count()):
                handle = splitter.handle(number)
                if not handle.isVisible():
                    continue
                at = handle.y() if vertical else handle.x()
                for delta in (60, -60):
                    try:
                        legal = int(splitter.closestLegalPosition(at + delta, number))
                    except (AttributeError, TypeError):
                        legal = at + delta
                    if abs(legal - at - delta) <= 2:
                        choice = name, splitter, number, handle, vertical, delta
                        break
                if choice:
                    break
            if choice:
                break
        if choice is None:
            check('D2: 合成拖动分隔线：拖动中导引线跟着走、尺寸不变，松手后尺寸才改', False,
                  dict(reason='no divider can move 60 px at this window size',
                       sizes={name: s.sizes() for name, s in splitters.items()}))
            return
        name, splitter, number, handle, vertical, delta = choice
        before, start_at = splitter.sizes(), (handle.y() if vertical else handle.x())
        across = (handle.width() if vertical else handle.height()) // 2

        def send(kind, along, *, button=Qt.MouseButton.NoButton, buttons=Qt.MouseButton.LeftButton):
            local = QPoint(across, along) if vertical else QPoint(along, across)
            app.sendEvent(handle, QMouseEvent(kind, QPointF(local), QPointF(handle.mapToGlobal(local)), button, buttons,
                                              Qt.KeyboardModifier.NoModifier))
            settle(30)
        steps = []
        guide = None
        send(QEvent.Type.MouseButtonPress, 2, button=Qt.MouseButton.LeftButton)
        for part in range(1, 7):
            send(QEvent.Type.MouseMove, 2 + round(delta * part / 6))
            guide = splitter_drag.drag_state()._guides.get(id(window))
            steps.append(dict(sizes=splitter.sizes(), guiding=splitter_drag.guiding(),
                              handle=handle.y() if vertical else handle.x(),
                              guide=guide.geometry().getRect() if guide is not None and guide.isVisible() else None))
        overlays = [guide] if guide is not None and guide.isVisible() else []
        shot('d2-splitter-guide', overlays=overlays)
        send(QEvent.Type.MouseButtonRelease, 2 + delta, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.NoButton)
        settle(400)
        after = splitter.sizes()
        moved = (handle.y() if vertical else handle.x()) - start_at
        detail = dict(splitter=name, handle=number, before=before, after=after, moved=moved, requested=delta,
                      guide_positions=len({s['guide'] for s in steps if s['guide']}),
                      sizes_changed_while_dragging=sum(1 for s in steps if s['sizes'] != before),
                      handle_moved_while_dragging=sum(1 for s in steps if s['handle'] != start_at),
                      guiding=[s['guiding'] for s in steps],
                      guide_after_release=guide is not None and guide.isVisible())
        check(f'D2: 合成拖动分隔线（{name}）：拖动中导引线跟着走、尺寸不变，松手后尺寸才改',
              all(detail['guiding']) and detail['guide_positions'] >= 3 and detail['sizes_changed_while_dragging'] == 0
              and detail['handle_moved_while_dragging'] == 0 and not detail['guide_after_release']
              and abs(moved - delta) <= 6, detail)
        splitter.setSizes(before)
        settle(400)

    # ------------------------------------------------------------------ 10 F: translation-only subtitles
    def f_single_language(_page):
        from ..caption_style.caption_layer_transform import resolved_values
        from ..caption_style.scoped_transform import transform_command
        from ..exports.studio_subtitle_export import export_language_layers, export_subtitle_artifacts
        from ..exports.subtitle_export_task import SubtitleExportTask
        from ..exports.subtitle_snapshot import SubtitleSnapshot
        from ..projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
        original = {'one': 'ALPHA', 'two': 'BRAVO', 'three': 'CHARLIE'}
        translated = {'one': '第一句', 'two': '第二句'}
        project = SubtitleProject(media=StudioMedia('source.mp4', duration_ms=9000, width=1920, height=1080),
                                  speakers=[StudioSpeaker('S01', 'First')],
                                  cues=[StudioCue(key, 1000 + 2000 * n, 2900 + 2000 * n, text, speaker_id='S01')
                                        for n, (key, text) in enumerate(original.items())],
                                  generation_metadata={'language': {'code': 'en'}, 'translations': dict(translated)},
                                  studio_state={'bilingual': {'mode': 'bilingual', 'order': 'translation_first',
                                                              'layout': 'ink_v1', 'gap_ratio': 0.13}})
        project.validate()
        folder = output / 'subtitles'

        def run(name, formats, layers):
            task = SubtitleExportTask(SubtitleSnapshot.capture(project), folder / name, 'demo', set(formats), tuple(layers),
                                      'combined', True, export_subtitle_artifacts, export_language_layers)
            task._run()
            if task.error is not None:
                raise RuntimeError(f'{name}: {task.error} {task.details}')
            return {artifact.path.name: artifact.path for artifact in task.artifacts}

        def rows(path):
            found = {}
            for line in path.read_text(encoding='utf-8').splitlines():
                if line.startswith('Dialogue:'):
                    body = line.split(',', 9)[9]
                    match = re.search(r'\\pos\(([-\d.]+),([-\d.]+)\)', body)
                    found[re.sub(r'\{[^}]*\}', '', body)] = (float(match[1]), float(match[2])) if match else None
            return found
        alone = run('translation', {'srt', 'ass'}, ('translation',))
        srt = alone.get('demo.zh.srt')
        text = srt.read_text(encoding='utf-8') if srt else ''
        check('F: 双语工程只导译文能写出 SRT 和 ASS（只有译文，没有原文和缺译的句子）',
              set(alone) == {'demo.zh.srt', 'demo.zh.ass'} and '第一句' in text and '第二句' in text
              and 'ALPHA' not in text and 'CHARLIE' not in text, dict(files=sorted(alone), srt=text[:200]))
        translation_y = (rows(alone['demo.zh.ass']).get('第一句') or (None, None))[1] if 'demo.zh.ass' in alone else None
        source_y = (rows(run('original', {'ass'}, ('original',))['demo.en.ass']).get('ALPHA') or (None, None))[1]
        paired_y = (rows(run('bilingual', {'ass'}, ('bilingual',))['demo.bilingual.ass']).get('第一句') or (None, None))[1]
        cue = project.cues[0]
        reference = resolved_values(project, cue, 'original')
        transform_command(project, [c.id for c in project.cues], 'linked',
                          {'position_x': reference['position_x'], 'position_y': reference['position_y'] - 100},
                          mode='delta', reference_id=cue.id).redo()
        moved_y = (rows(run('moved', {'ass'}, ('translation',))['demo.zh.ass']).get('第一句') or (None, None))[1]
        detail = dict(translation_alone_y=translation_y, original_alone_y=source_y, translation_in_pair_y=paired_y,
                      translation_alone_after_pair_moved_up_100=moved_y)
        numbers = all(isinstance(v, float) for v in (translation_y, source_y, paired_y, moved_y))
        check('F: ASS 里单独的译文行排在单行位置（与单独原文同高，不带双语的上下错开）；双语一起上移 100 后它也只移 100',
              numbers and abs(translation_y - source_y) <= 20 and translation_y - paired_y >= 25
              and abs((translation_y - moved_y) - 100) <= 1, detail)

    # ------------------------------------------------------------------ 11 E2: Looks studio
    def e2_looks(page):
        from ..playback import looks_engine as looks
        from ..studio import looks_studio_dialog
        stack = page.undo_stack
        track, card = find(page, '左')
        if card is None:
            check('E2: Looks 工作室点确定写入并关窗（一步撤销）', False, 'no card 左')
            return
        seek(page, 6000)
        select(page, track, card)
        began = time.monotonic()
        dialog = looks_studio_dialog.open_looks_studio(page)
        if dialog is None:
            check('E2: Looks 工作室点确定写入并关窗（一步撤销）', False, dict(said=page.save_state.text()))
            return
        ready = settle(20000, until=lambda: dialog.picture is not None)
        index = stack.index()
        dialog.choose('noir')
        settle(600)
        shot('e2-looks-studio', dialog)
        from shiboken6 import isValid
        finished = []
        dialog.finished.connect(lambda code: finished.append(code))
        dialog.ok_button.click()
        # The window deletes itself once closed: ask Qt whether it still exists before touching it.
        closed = settle(8000, until=lambda: bool(finished) and (not isValid(dialog) or not dialog.isVisible()))
        said = dialog.status.text() if isValid(dialog) else ''
        written = (live(page, card.id).effects or {}).get(looks.KEY) or {}
        detail = dict(picture=ready, closed=closed, finished=finished, deleted=not isValid(dialog), said=said,
                      steps=stack.index() - index, preset=written.get('preset'),
                      seconds=round(time.monotonic() - began, 1))
        check('E2: Looks 工作室选「noir」点确定：关窗、写入外观、一步撤销',
              ready and closed and written.get('preset') == 'noir' and stack.index() == index + 1, detail)
        if isValid(dialog) and dialog.isVisible():
            dialog.reject()                                         # left open: do not hold the rest up
            settle(300)
        if stack.index() == index + 1:
            stack.undo()
        settle(500)
        check('E2: 撤销后外观去掉', looks.KEY not in (live(page, card.id).effects or {}),
              dict(effects=sorted(live(page, card.id).effects or {})))

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            result['metrics']['opened_s'] = round(time.monotonic() - began_all, 1)
            check('工程在工作台里打开', opened)
            if opened:
                page = studio()
                settle(3000)
                for step in (imports, engine, d1_hidden_v1_playback, e1_scopes, c_library, b_transform, g_parent,
                             a_drop, d2_splitter, f_single_language, e2_looks):
                    step_began = time.monotonic()
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - step_began, 1)
                    save()
                shot('studio')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
