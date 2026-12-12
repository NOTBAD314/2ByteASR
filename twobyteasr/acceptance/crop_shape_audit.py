"""Real-window check: the crop as an ellipse or a pen path, drawn on the picture (2026-12-10).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=crop-shapes`` (isolated data, started by
``scripts/verify_crop_shapes_headed.py``). The project holds one 1080p test video. In the 「裁剪」
card 椭圆 is picked and a circle is dragged on the picture with Shift held, the feather is raised,
反转 is switched on and off, then 钢笔 draws a five-point path (one point pulled into a curve), it is
closed on its first point, a point is dragged and one is made smooth by a double-click. Pictures of
the card, of what mpv shows while editing and after, and the stored values are kept; the headed
script exports the same frame with the same values and compares it with mpv's picture. Two drags
of the feathered circle (moved, resized) are timed frame by frame, and opening the editor must
hand the keyboard to the picture.

The pointer is not moved: mouse events are sent to the canvas widget, keys go through QTest (with
the shortcut-override step a real key press takes).
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QScrollArea
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                  shots={}, exports=[])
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

    def mouse(widget, kind, point, button=Qt.MouseButton.LeftButton, modifiers=Qt.KeyboardModifier.NoModifier):
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
        pressed = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button
        point = QPointF(point)
        app.sendEvent(widget, QMouseEvent(kind, point, QPointF(widget.mapToGlobal(point)), pressed, held, modifiers))

    def press_widget(widget):
        """A click on a button or a switch row, as the user's mouse gives it."""
        centre = QPointF(widget.width() / 2, widget.height() / 2)
        mouse(widget, QEvent.Type.MouseButtonPress, centre)
        mouse(widget, QEvent.Type.MouseButtonRelease, centre)
        settle(400)

    def clip():
        return page._selected_video_clip()[1]

    def crop():
        return dict((clip().effects or {}).get('crop') or {})

    def scene():
        return page.video_compositor

    def at(u, v):
        return page.layer_cards.editor._screen(scene().crop_space(), u, v)

    def canvas_drag(start, end, steps=6, **options):
        mouse(scene(), QEvent.Type.MouseButtonPress, start, **options)
        for step in range(1, steps + 1):
            mouse(scene(), QEvent.Type.MouseMove, start + (end - start) * (step / steps), **options)
            settle(40)
        mouse(scene(), QEvent.Type.MouseButtonRelease, end, **options)
        settle(300)

    def middle_of(value):
        return (value['left'] + 100 - value['right']) / 200, (value['top'] + 100 - value['bottom']) / 200

    def corner_of(value):
        return 1 - value['right'] / 100, 1 - value['bottom'] / 100

    def timed_drag(u, v, du, dv, count=30):
        """Each frame of a drag: from the mouse event to the end of the composition the player is given."""
        from ..playback import layer_crop
        target = scene()
        renders, sizes = [], []
        render, picture = target._render_composition, layer_crop.picture

        def counted():
            render()
            renders.append(time.perf_counter())

        def measured(image, layer):
            if (layer.get('effects') or {}).get('crop'):
                sizes.append((image.width(), image.height()))
            return picture(image, layer)

        def until_rendered(done, seconds):
            end = time.monotonic() + seconds
            while len(renders) == done and time.monotonic() < end:
                app.processEvents()
            return (renders[-1] - begin) * 1000 if len(renders) > done else None
        target._render_composition, layer_crop.picture = counted, measured
        try:
            mouse(target, QEvent.Type.MouseButtonPress, at(u, v))
            frames = []
            for index in range(1, count + 1):
                done, begin = len(renders), time.perf_counter()
                mouse(target, QEvent.Type.MouseMove, at(u + du * index, v + dv * index))
                frames.append(until_rendered(done, .5))
            done, begin = len(renders), time.perf_counter()
            mouse(target, QEvent.Type.MouseButtonRelease, at(u + du * count, v + dv * count))
            released = until_rendered(done, 1.5)
        finally:
            del target._render_composition
            layer_crop.picture = picture
        settle(300)
        shown = sorted(frame for frame in frames[2:] if frame is not None)
        middle = shown[len(shown) // 2] if shown else 1e9
        return dict(frames=len(frames), missed=sum(frame is None for frame in frames), median_ms=round(middle, 1),
                    p90_ms=round(shown[int(len(shown) * .9) - 1], 1) if shown else None,
                    worst_ms=round(shown[-1], 1) if shown else None, per_second=round(1000 / middle, 1),
                    after_release_ms=None if released is None else round(released, 1),
                    picture=list(sizes[-1]) if sizes else None)

    def canvas_click(point, **options):
        mouse(scene(), QEvent.Type.MouseButtonPress, point, **options)
        mouse(scene(), QEvent.Type.MouseButtonRelease, point, **options)
        settle(200)

    def card_shot(name):
        settle(300)
        cards = page.layer_cards
        cards.crop_card.grab().save(str(output / f'{name}.png'))
        result['shots'][name] = dict(card=[cards.crop_card.width(), cards.crop_card.height()],
                                     panel=page.context_panel.width())

    def preview(name):
        settle(900)
        path = output / f'{name}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        settle(300, until=path.is_file)
        result['shots'][name] = dict(canvas=[*scene().geometry().getRect(), page.video.devicePixelRatioF()])
        return path

    def for_export(name):
        """mpv's picture without the selection box, kept with the values the export gets."""
        track, item = page._selected_video_clip()
        scene().set_selected_clip('')
        settle(300)
        preview(f'{name}-preview')
        result['exports'].append(dict(name=name, crop=crop(), at_ms=int(page.timeline.playhead_ms),
                                      canvas=[*scene().geometry().getRect(), page.video.devicePixelRatioF()]))
        page._video_clip_selected(track.id, item.id)
        settle(400)

    def reveal():
        card = page.layer_cards.crop_card
        area = card.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None and area.widget() is not None:
            area.verticalScrollBar().setValue(max(0, card.mapTo(area.widget(), QPoint(0, 0)).y() - 6))
        settle(300)

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
            from ..playback import crop_shape, layer_crop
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
            apply_theme('plum', app)
            settle(2500)
            page._seek(spec['at_ms'] / 1000)
            settle(2000)
            track = page.project.video_tracks[0]
            track.locked = False
            page._video_clip_selected(track.id, track.clips[0].id)
            from ..studio.tool_panel_pages import show_tool_panel
            show_tool_panel(page, 'video')
            cards = page.layer_cards
            editor = cards.editor
            cards.crop_card.set_expanded(True)
            settle(800)
            reveal()
            settle(6000, until=lambda: cards.crop_frame.picture is not None)
            window.grab().save(str(output / '00-window.png'))
            card_shot('01-card-rect')
            preview('01-preview-uncropped')
            note('an uncropped clip: the card shows 矩形, no shape tools, the four numbers',
                 cards.shape() == 'rect' and not cards.smooth_button.isVisible() and cards.crop_frame.spins['left'].isVisible()
                 and cards.canvas_edit.isEnabled() and not editor.active,
                 hint=cards.crop_hint.text(), summary=cards.crop_card.summary.text())

            # ---- 椭圆, then a circle dragged on the picture with Shift held
            steps = page.undo_stack.count()
            press_widget(cards.shape_segments.buttons[1])
            marker = (page._video_effects_preview_overrides.get(clip().id) or {}).get(layer_crop.EDITING)
            note('椭圆: stored as one undo step, the editor is on the picture and the whole picture shows',
                 crop().get('shape') == 'ellipse' and editor.active and cards.canvas_edit.isChecked() and marker is True
                 and page.undo_stack.count() == steps + 1 and scene()._crop_editing() is editor,
                 crop=crop(), hint=cards.crop_hint.text())
            note('opening the editor gives the picture the keyboard (no click on it first)',
                 QApplication.focusWidget() is scene(), focus=type(QApplication.focusWidget()).__name__)
            preview('02-preview-ellipse-picked')
            steps = page.undo_stack.count()
            canvas_drag(at(.36, .2), at(.6, .88), modifiers=Qt.KeyboardModifier.ShiftModifier)
            value = crop()
            local, matrix = scene().crop_space()
            wide = (100 - value['left'] - value['right']) / 100 * local.width() * matrix.m11()
            high = (100 - value['top'] - value['bottom']) / 100 * local.height() * matrix.m22()
            note('a drag with Shift held draws a circle on the screen (one undo step)',
                 value.get('shape') == 'ellipse' and abs(wide - high) <= max(2., .02 * high)
                 and page.undo_stack.count() == steps + 1, crop=value, on_screen=[round(wide, 1), round(high, 1)])
            note('a press on the picture gives the canvas the keyboard', QApplication.focusWidget() is scene(),
                 focus=type(QApplication.focusWidget()).__name__)
            preview('03-preview-circle-editing')
            card_shot('03-card-ellipse')
            # Move it by dragging inside, then raise the feather.
            box = (value['left'] / 100, value['top'] / 100, 1 - value['right'] / 100, 1 - value['bottom'] / 100)
            middle = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            steps = page.undo_stack.count()
            canvas_drag(at(*middle), at(middle[0] + .04, middle[1] - .02))
            moved = crop()
            note('a drag inside the circle moves it (one undo step)',
                 abs(moved['left'] - value['left'] - 4) < .3 and abs(moved['top'] - value['top'] + 2) < .3
                 and page.undo_stack.count() == steps + 1, crop=moved)
            cards.crop_spins['feather'].setValue(35)
            cards.crop_spins['feather'].editingFinished.emit()
            settle(400)
            preview('04-preview-feather-editing')
            result['timing'] = dict(canvas=[scene().width(), scene().height(), page.video.devicePixelRatioF()],
                                    move=timed_drag(*middle_of(crop()), .003, .0015),
                                    resize=timed_drag(*corner_of(crop()), .003, .003))
            note('a drag of the feathered circle keeps 30 frames a second or more',
                 all(result['timing'][name]['median_ms'] <= 33.4 for name in ('move', 'resize')), **result['timing'])
            QTest.keyClick(scene(), Qt.Key.Key_Escape)
            settle(400)
            marker = (page._video_effects_preview_overrides.get(clip().id) or {}).get(layer_crop.EDITING)
            note('Esc on the picture leaves the editor; the picture is cropped again',
                 not editor.active and not cards.canvas_edit.isChecked() and marker is None, crop=crop())
            for_export('05-ellipse-feather')
            card_shot('05-card-ellipse-feather')
            # 在画面上调整 from the card: the keys go to the picture at once (sent where the window sends them).
            press_widget(cards.canvas_edit)
            focused = QApplication.focusWidget()
            opened_on_picture = editor.active and focused is scene()
            QTest.keyClick(focused or window, Qt.Key.Key_Escape)
            settle(300)
            note('在画面上调整 hands the keyboard to the picture: Esc ends it without a click first',
                 opened_on_picture and not editor.active, focus=type(focused).__name__)

            # ---- 反转: keep what is outside the circle
            steps = page.undo_stack.count()
            press_widget(cards.invert)
            note('反转 keeps the outside (one undo step)', crop().get('invert') is True and page.undo_stack.count() == steps + 1,
                 crop=crop(), summary=cards.crop_card.summary.text())
            for_export('06-ellipse-inverted')
            card_shot('06-card-ellipse-inverted')
            press_widget(cards.invert)
            note('反转 off again', 'invert' not in crop())

            # ---- 钢笔: a new path, drawn point by point, closed on its first point
            press_widget(cards.shape_segments.buttons[2])
            note('钢笔 from an ellipse starts from the same curve as a path',
                 crop().get('shape') == 'pen' and len(crop().get('path', ())) == 4 and editor.active,
                 hint=cards.crop_hint.text())
            steps = page.undo_stack.count()
            press_widget(cards.redraw_button)
            note('重画 empties the path and waits for points (nothing is cut meanwhile)',
                 'shape' not in crop() and cards.shape() == 'pen' and editor.active and not cards.path
                 and page.undo_stack.count() == steps + 1, crop=crop())
            points = [(.5, .12), (.8, .4), (.68, .86), (.3, .8), (.18, .38)]
            steps = page.undo_stack.count()
            canvas_click(at(*points[0]))
            canvas_drag(at(*points[1]), at(.86, .52))                 # pulled out into a curve
            canvas_click(at(*points[2]))
            canvas_click(at(*points[3]))
            mouse(scene(), QEvent.Type.MouseMove, at(.25, .55), button=Qt.MouseButton.NoButton)
            settle(200)
            note('four points drawn, nothing stored yet', len(editor.draft) == 4 and 'shape' not in crop(),
                 draft=[list(knot[:2]) for knot in editor.draft])
            preview('07-preview-pen-drawing')
            canvas_click(at(*points[4]))
            canvas_click(at(*points[0]))
            value = crop()
            path = value.get('path') or []
            note('a click on the first point closes the path: one undo step, the pulled point is smooth',
                 value.get('shape') == 'pen' and len(path) == 5 and page.undo_stack.count() == steps + 1
                 and not crop_shape.is_corner(path[1]) and crop_shape.is_corner(path[0]), crop=value)
            preview('08-preview-pen-closed-editing')
            steps = page.undo_stack.count()
            canvas_drag(at(*points[2]), at(.74, .9))
            value = crop()
            note('dragging a point moves it (one undo step)',
                 abs(value['path'][2][0] - .74) < .01 and abs(value['path'][2][1] - .9) < .01
                 and page.undo_stack.count() == steps + 1, point=value['path'][2])
            corner = at(*points[3])
            canvas_click(corner)
            mouse(scene(), QEvent.Type.MouseButtonDblClick, corner)
            mouse(scene(), QEvent.Type.MouseButtonRelease, corner)
            settle(300)
            note('a double-click makes a corner smooth', not crop_shape.is_corner(crop()['path'][3]), point=crop()['path'][3])
            cards.crop_spins['feather'].setValue(20)
            cards.crop_spins['feather'].editingFinished.emit()
            settle(400)
            preview('09-preview-pen-edited')
            card_shot('09-card-pen')
            note('a path hides the four numbers in the card and shows 全部平滑 / 重画',
                 not cards.crop_frame.spins['left'].isVisible() and cards.smooth_button.isVisible()
                 and cards.redraw_button.isVisible(), hint=cards.crop_hint.text(), summary=cards.crop_card.summary.text())
            QTest.keyClick(scene(), Qt.Key.Key_Escape)
            settle(400)
            for_export('10-pen-feather')
            window.grab().save(str(output / '10-window-pen.png'))

            # ---- a light theme, then back to 矩形 and 重置
            apply_theme('warm', app)
            settle(1200)
            card_shot('11-light-card-pen')
            press_widget(cards.shape_segments.buttons[1])
            QTest.keyClick(scene(), Qt.Key.Key_Escape)
            settle(300)
            card_shot('12-light-card-ellipse')
            page.undo_stack.undo()
            settle(500)
            note('one undo brings the path back', crop().get('shape') == 'pen' and len(crop().get('path', ())) == 5,
                 crop=crop())
            press_widget(cards.shape_segments.buttons[0])
            value = crop()
            note('矩形 keeps the path\'s box as the four edges', 'shape' not in value and value['left'] > 10
                 and cards.crop_frame.spins['left'].isVisible(), crop=value)
            card_shot('13-light-card-rect-from-path')
            apply_theme('plum', app)
            settle(800)
            cards.crop_reset.click()
            settle(400)
            note('重置 removes the crop', not crop())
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
