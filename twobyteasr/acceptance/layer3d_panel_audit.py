"""Real-window pictures of the workbench with a 3D layer selected.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=layer3d-panel`` (isolated data, started by
``scripts/verify_layer3d_preview_headed.py --panel``). Opens the generated project, selects each
clip named in ``cases.json`` and saves the whole window, the tool panel and what the player shows.
The window grab does not hold the player's own picture (mpv draws into a native window), so that
is saved beside it with where it belongs in the window.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtWidgets import QApplication
    from ..studio.tool_panel_pages import show_tool_panel
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(shots=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)))

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def run_all():
        page = None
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
            tracks = {clip.id: track.id for track in page.project.video_tracks for clip in track.clips}
            for case in spec['cases']:
                name = case['name']
                page._seek(int(case['ms']) / 1000)
                settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
                settle(600)
                if case.get('clip') in tracks:
                    page.timeline.video_clip_selected.emit(tracks[case['clip']], case['clip'])
                if case.get('camera'):              # a new camera from the timeline's "+" menu, moved as told
                    from ..studio import space_ui
                    from ..timeline import space_commands
                    made = space_ui.new_camera(page, **(case['camera'].get('lens') or {}))
                    if case['camera'].get('stance'):
                        space_ui.push(page, lambda: space_commands.edit_layer(page.project, made, case['camera']['stance']))
                    result.setdefault('cameras', []).append(made)
                if case.get('views'):
                    page.space_views.set_count(int(case['views']))
                show_tool_panel(page, case.get('panel', 'video'))
                settle(1500)
                pulled = None
                if case.get('pull'):                # drag a part of the 3D handle with Qt mouse events (no real mouse)
                    from PySide6.QtCore import QEvent, QPointF, Qt
                    from PySide6.QtGui import QMouseEvent
                    from PySide6.QtWidgets import QApplication as Application
                    from ..playback import space_gizmo
                    from ..timeline import layer3d, space_commands
                    scene, (kind, axis, far) = page.video_compositor, case['pull']
                    handle = scene._space_handle
                    pulled = dict(handle=handle is not None)
                    if handle is not None:
                        (dx, dy), _scale = handle.arrow(axis) if kind == 'move' else ((1., 0.), 1.)
                        start = handle.tip(axis, 60.) if kind == 'move' else QPointF(
                            handle.centre[0], handle.centre[1]-space_gizmo.RING*space_gizmo.FLAT)

                        def send(what, point, button, held):
                            Application.sendEvent(scene, QMouseEvent(what, point, scene.mapToGlobal(point), button, held,
                                                                     Qt.KeyboardModifier.NoModifier))
                        send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
                        for step in range(1, 9):
                            send(QEvent.Type.MouseMove, QPointF(start.x()+dx*far*step/8, start.y()+dy*far*step/8),
                                 Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
                            settle(60)
                        end = QPointF(start.x()+dx*far, start.y()+dy*far)
                        if case.get('hold'):        # the picture while the handle is still held
                            settle(500)
                            page.video.controller.screenshot_to_file(str(output / f'{name}-held.png'), mode='window', fast=True)
                            settle(300)
                        send(QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
                        settle(900)
                        clip = space_commands.place(page.project, page.timeline.selected_video_clip_id)[1]
                        pulled.update(stored=layer3d.cleaned(clip.effects.get(layer3d.KEY)), undo=page.undo_stack.undoText(),
                                      position=[clip.transform.position_x, clip.transform.position_y])
                typed = None
                if case.get('rows'):                # the 变换 card's 3D rows: a number changed, or the 3D switch clicked
                    from ..timeline import layer3d, space_commands
                    rows = page.space_rows
                    for box_name, value in (case['rows'].get('numbers') or {}).items():
                        getattr(rows, box_name).setValue(float(value))
                    if case['rows'].get('numbers'):
                        settle(600)                 # shown before it is written
                        page.video.controller.screenshot_to_file(str(output / f'{name}-held.png'), mode='window', fast=True)
                        settle(300)
                        held = page.undo_stack.count()
                        for box_name in case['rows']['numbers']:
                            getattr(rows, box_name).editingFinished.emit()
                        settle(900)
                    if case['rows'].get('switch'):
                        held = page.undo_stack.count()
                        rows.switch.click()
                        settle(900)
                    clip = space_commands.place(page.project, page.timeline.selected_video_clip_id)[1]
                    typed = dict(stored=layer3d.cleaned(clip.effects.get(layer3d.KEY)), undo=page.undo_stack.undoText(),
                                 steps=page.undo_stack.count()-held, checked=rows.switch.isChecked(),
                                 shown=[row for row in rows.keys if not page.video_motion_list.rows[row].isHidden()])
                played = None
                if case.get('play'):                # play for that many seconds; how long the frames took to compose
                    import time as clock
                    from ..playback.gpu_engine import status as gpu_status
                    page.video._video_upload_samples.clear()
                    page._toggle_playback()
                    going = settle(8000, until=lambda: not page.video._paused)
                    settle(1200)                    # the first second belongs to starting up
                    if case.get('shrink'):          # as if frames had been late: draw at a half (1) or a quarter (2)
                        settle(3000, until=lambda: page.video_compositor._async_compositor is not None)
                        page.video_compositor._async_compositor.pace.step = int(case['shrink'])
                        settle(400)
                    began = clock.perf_counter()
                    for number in range(2):
                        settle(int(case['play']*500))
                        page.video.controller.screenshot_to_file(str(output / f'{name}-playing{number}.png'), mode='window', fast=True)
                    ended = clock.perf_counter()
                    if not page.video._paused:
                        page._toggle_playback()
                    settle(900)
                    rows = [row for row in list(page.video._video_upload_samples.copy())
                            if began <= (row.get('applied_at') or 0) <= ended and row.get('accepted')]
                    took = sorted(float(row['composition_ms']) for row in rows if row.get('composition_ms') is not None)
                    played = dict(started=bool(going), frames=len(rows), per_second=round(len(rows)/max(.001, ended-began), 1),
                                  compose_mean_ms=round(sum(took)/len(took), 2) if took else None,
                                  compose_p95_ms=round(took[max(0, int(len(took)*.95)-1)], 2) if took else None,
                                  compose_worst_ms=round(took[-1], 2) if took else None,
                                  scales=sorted({round(float(row['space_scale']), 2) for row in rows if row.get('space_scale')}),
                                  rasters=sorted({(row['raster']['width'], row['raster']['height']) for row in rows if row.get('raster')}),
                                  in_space=sum(1 for row in rows if row.get('space_scale')),
                                  engine=dict(page.video_compositor._async_compositor.space.last)
                                  if page.video_compositor._async_compositor is not None else None,
                                  adapter=(gpu_status().get('adapter') or {}).get('name'))
                timed = None
                if case.get('perf'):                # timed drags, number steps and playback (layer3d_perf_probe)
                    from .layer3d_perf_probe import measure
                    timed = measure(page, case, settle, output)
                if case.get('views', 1) > 1:
                    page.space_views.refresh()
                    settle(400)
                window.grab().save(str(output / f'{name}-window.png'))
                page.context_panel.grab().save(str(output / f'{name}-panel.png'))
                page.video.controller.screenshot_to_file(str(output / f'{name}-player.png'), mode='window', fast=True)
                settle(400)
                corner = page.video.mapTo(window, QPoint(0, 0))
                result['shots'].append(dict(name=name, player=[corner.x(), corner.y(), page.video.width(), page.video.height()],
                                            panel=[page.context_panel.mapTo(window, QPoint(0, 0)).x(),
                                                   page.context_panel.mapTo(window, QPoint(0, 0)).y(),
                                                   page.context_panel.width(), page.context_panel.height()],
                                            views=int(page.space_views.count), pulled=pulled, typed=typed, played=played,
                                            perf=timed,
                                            canvas=[*page.video_compositor.geometry().getRect(), page.video.devicePixelRatioF()],
                                            handle=page.video_compositor._space_handle is not None,
                                            scene=page.space_views.scene_now() is not None,
                                            timeline=[page.timeline.mapTo(window, QPoint(0, 0)).x(),
                                                      page.timeline.mapTo(window, QPoint(0, 0)).y(),
                                                      page.timeline.width(), page.timeline.height()]))
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['shots']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    QTimer.singleShot(3000, run_all)
