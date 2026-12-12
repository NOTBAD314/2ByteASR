"""Real-window check: the 「裁剪」 card rebuilt to draft B1 (2026-12-09).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=crop-card`` (isolated data, started by
``scripts/verify_crop_card_headed.py``). The project holds one letterboxed video. The card is shown
untouched, with 去黑边并铺满画布 on, and after the top and left edges of the frame diagram were
dragged, in a dark theme (plum, the draft's colours) and a light one (warm), at the tool panel's
normal and narrowest width. The stored values, the live preview while dragging, the picture after
the drag and one undo step per drag are checked.

The pointer is not moved: the switch and the edges get mouse events sent to their widgets. The
preview is what mpv shows (``screenshot-to-file``), so composed overlays are in it.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QImage, QMouseEvent
    from PySide6.QtWidgets import QApplication, QScrollArea
    import numpy as np
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                  shots={})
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

    def mouse(widget, kind, point, held):
        button = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        point = QPointF(point)
        app.sendEvent(widget, QMouseEvent(kind, point, QPointF(widget.mapToGlobal(point)), button, held,
                                          Qt.KeyboardModifier.NoModifier))

    def clip():
        return page._selected_video_clip()[1]

    def crop():
        return dict((clip().effects or {}).get('crop') or {})

    def card_shot(name):
        settle(300)
        cards = page.layer_cards
        cards.crop_card.grab().save(str(output / f'{name}.png'))
        result['shots'][name] = dict(card=[cards.crop_card.width(), cards.crop_card.height()],
                                     panel=page.context_panel.width(), frame=[cards.crop_frame.width(), cards.crop_frame.height()])

    def preview(name):
        settle(900)
        path = output / f'{name}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        settle(300, until=path.is_file)
        return path

    def picture(path):
        image = QImage(str(path))
        if image.isNull():
            return None
        image = image.convertToFormat(QImage.Format.Format_RGB888).scaled(192, 108)
        data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        return data[:, :image.width() * 3].astype(np.float32)

    def difference(first, second):
        a, b = picture(first), picture(second)
        return None if a is None or b is None else round(float(np.abs(a - b).mean()), 2)

    def panel_width(width):
        splitter = page.upper_splitter
        sizes = splitter.sizes()
        index = splitter.indexOf(page.context_panel)
        spare = sum(sizes) - width
        others = [i for i in range(len(sizes)) if i != index]
        share = [sizes[i] for i in others]
        total = max(1, sum(share))
        sizes = [0] * len(sizes)
        for i, value in zip(others, share):
            sizes[i] = round(spare * value / total)
        sizes[index] = width
        splitter.setSizes(sizes)
        settle(500)
        reveal()
        return page.context_panel.width()

    def reveal():
        card = page.layer_cards.crop_card
        area = card.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None and area.widget() is not None:
            area.verticalScrollBar().setValue(max(0, card.mapTo(area.widget(), QPoint(0, 0)).y() - 6))
        settle(300)

    def both_widths(prefix):
        for label, width in (('normal', spec['normal_width']), ('narrow', spec['narrow_width'])):
            shown = panel_width(width)
            card_shot(f'{prefix}-{label}')
            frame = page.layer_cards.crop_frame
            spins = [frame.spins[name] for name in ('top', 'bottom', 'left', 'right')]
            inside = all(frame.rect().contains(spin.geometry()) for spin in spins)
            overlap = any(spins[i].geometry().intersects(spins[j].geometry()) for i in range(4) for j in range(i + 1, 4))
            box = frame.frame_rect()
            clear = all(not spin.geometry().intersects(box.toRect().adjusted(-6, -6, 6, 6)) for spin in spins)
            note(f'{prefix} at {label} width: number boxes whole, apart and clear of the frame edges',
                 inside and not overlap and clear, panel=shown, frame=[frame.width(), frame.height()],
                 picture=[box.width(), box.height()])
        panel_width(spec['normal_width'])

    def drag(edge, dx, dy, *, offset=(0, 0), during=None):
        frame = page.layer_cards.crop_frame
        begin = frame.edge_point(edge) + QPointF(*offset)
        mouse(frame, QMouseEvent.Type.MouseButtonPress, begin, Qt.MouseButton.LeftButton)
        grabbed = frame.dragging is not None and frame.dragging[0] == edge
        for part in (.25, .5, .75, 1.):
            mouse(frame, QMouseEvent.Type.MouseMove, begin + QPointF(dx * part, dy * part), Qt.MouseButton.LeftButton)
            settle(60)
        seen = during() if during is not None else None
        mouse(frame, QMouseEvent.Type.MouseButtonRelease, begin + QPointF(dx, dy), Qt.MouseButton.NoButton)
        settle(400)
        return grabbed, seen

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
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
            cards.crop_card.set_expanded(True)
            settle(800)
            reveal()
            # Give the timeline's filmstrip a moment: the frame shows its picture when there is one.
            settle(6000, until=lambda: cards.crop_frame.picture is not None)
            window.grab().save(str(output / '00-window.png'))
            frame = cards.crop_frame
            note('the frame shows the layer\'s own picture (from the timeline filmstrip), not the placeholder',
                 frame.picture is not None, source=list(frame.source_size or ()))
            note('each edge can be taken in a band at least 14 px wide', all(
                frame.edge_at(frame.edge_point(name) + QPointF(dx, dy)) == name
                for name, (dx, dy) in dict(top=(0, -7), bottom=(0, 7), left=(-7, 0), right=(7, 0)).items()) and all(
                frame.edge_at(frame.edge_point(name) + QPointF(dx, dy)) == name
                for name, (dx, dy) in dict(top=(0, 7), bottom=(0, -7), left=(7, 0), right=(-7, 0)).items()))
            both_widths('01-dark-untouched')

            # 去黑边并铺满画布: clicked like a user would (mouse events on the row).
            steps = page.undo_stack.count()
            row = cards.fill
            centre = QPointF(row.width() / 2, row.height() / 2)
            mouse(row, QMouseEvent.Type.MouseButtonPress, centre, Qt.MouseButton.LeftButton)
            mouse(row, QMouseEvent.Type.MouseButtonRelease, centre, Qt.MouseButton.NoButton)
            settle(20000, until=lambda: bool(crop()))
            value = crop()
            bars = spec['bars_percent']
            note('去黑边 finds the bars and fills the canvas (one undo step)',
                 value.get('zoom_to_fill') is True and abs(value.get('top', 0) - bars) < 1.2
                 and abs(value.get('bottom', 0) - bars) < 1.2 and value.get('left') == value.get('right') == 0
                 and page.undo_stack.count() == steps + 1 and row.isChecked(), crop=value,
                 summary=cards.crop_card.summary.text(), said=page.save_state.text())
            both_widths('02-dark-fill')
            before = preview('preview-1-fill')

            # The top edge, dragged down by a tenth of the frame: live preview, then one undo step.
            steps, start = page.undo_stack.count(), crop()
            box = frame.frame_rect()

            def during():
                path = preview('preview-2-during-top-drag')
                live = (page._video_effects_preview_overrides.get(clip().id) or {}).get('crop') or {}
                return dict(path=path, live_top=live.get('top'), stored_top=crop().get('top'),
                            steps=page.undo_stack.count())

            grabbed, seen = drag('top', 0, box.height() * .1, during=during)
            value = crop()
            note('dragging the top edge previews on the canvas before it is let go',
                 grabbed and seen['live_top'] is not None and seen['live_top'] > start['top'] + 5
                 and seen['stored_top'] == start['top'] and seen['steps'] == steps,
                 live_top=seen['live_top'], stored_top=seen['stored_top'],
                 preview_changed_by=difference(before, seen['path']))
            # The number boxes hold one decimal (as before B1): writing the crop again stores the
            # detected 12.96 % of the other edges as the 13.0 % the boxes show.
            note('letting go of the top edge writes it as one undo step',
                 page.undo_stack.count() == steps + 1 and abs(value['top'] - (round(start['top'], 1) + 10)) < .15
                 and value['bottom'] == round(start['bottom'], 1) and value['zoom_to_fill'] is True,
                 crop=value, before=start)
            # The left edge, taken 6 px outside its line (the grab band), dragged right by a tenth.
            steps = page.undo_stack.count()
            grabbed, _ = drag('left', box.width() * .1, 0, offset=(-6, 0))
            value = crop()
            note('the left edge, taken 6 px off its line, drags and is one undo step',
                 grabbed and page.undo_stack.count() == steps + 1 and abs(value['left'] - 10) < .25, crop=value)
            after = preview('preview-3-after-drags')
            changed = difference(before, after)
            note('the preview picture changed after the drags', changed is not None and changed > 2., mean_level_change=changed)
            both_widths('03-dark-dragged')
            window.grab().save(str(output / '03-window-dragged.png'))

            # One undo takes back only the left drag.
            page.undo_stack.undo()
            settle(500)
            value = crop()
            note('one undo takes back only the last drag', value.get('left') == 0 and abs(value['top'] - (start['top'] + 10)) < .25
                 and frame.spins['left'].value() == 0, crop=value)
            page.undo_stack.redo()
            settle(500)
            note('redo puts it back', abs(crop().get('left', 0) - 10) < .25)

            # The same three states in a light theme (undo / redo walk back through them).
            apply_theme('warm', app)
            settle(1500)
            for _ in range(3):
                page.undo_stack.undo()
            settle(600)
            note('three undos leave the clip uncropped', not crop() and not cards.fill.isChecked())
            both_widths('04-light-untouched')
            page.undo_stack.redo()
            settle(600)
            both_widths('05-light-fill')
            page.undo_stack.redo()
            page.undo_stack.redo()
            settle(600)
            both_widths('06-light-dragged')
            note('back in the dragged state after redo', abs(crop().get('left', 0) - 10) < .25 and crop().get('zoom_to_fill') is True,
                 crop=crop())
            window.grab().save(str(output / '06-window-light.png'))
            # Feather shows as a dashed line inside what stays, on the cut edges only.
            steps = page.undo_stack.count()
            cards.crop_spins['feather'].setValue(6)
            cards.crop_spins['feather'].editingFinished.emit()
            settle(400)
            note('typing 羽化 writes it as one undo step', crop().get('feather') == 6 and page.undo_stack.count() == steps + 1,
                 crop=crop())
            card_shot('07-light-feather-normal')
            apply_theme('plum', app)
            settle(800)
            card_shot('07-dark-feather-normal')
            cards.crop_reset.click()
            settle(400)
            note('重置 removes the crop', not crop() and not cards.crop_reset.isEnabled())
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
