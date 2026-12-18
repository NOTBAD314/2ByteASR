"""Real-window check: the 变换 card in draft A3's layout (2026-12-09).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=transform-card`` (isolated data, started by
``scripts/verify_transform_card_headed.py``). It opens a project whose picture layer has position,
scale and opacity keys, shows the 视频 tool page and then:

* pictures of the card at the tool panel's opening width and at its narrowest, in a dark and a
  light theme, with the left column, lane shares, clipped text and overlaps measured;
* 锚点: a number typed into the row and a drag on the other number, each one undo step, the
  stored value as the grid wrote it (0–1) and the picture held still;
* a ‹ ◆ › button still adds a key (one undo step), a diamond on a lane still opens the easing editor.

The pointer is not moved: clicks, keys and drags are events sent to the widgets.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QApplication, QLabel, QWidget
    from ..studio.video_motion_list import text_offset
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)))
    page = None

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.003)
        return until() if until is not None else True

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def live():
        return page.project.video_tracks[0].clips[0]

    def clipped(card):
        """Labels, buttons and numbers whose text does not fit where it is drawn."""
        problems = []
        for widget in card.findChildren(QLabel) + card.findChildren(QAbstractButton):
            if not widget.isVisible() or not widget.text() or (isinstance(widget, QLabel) and widget.wordWrap()) or (
                    type(widget).__name__ == 'ElidedLabel'):        # the summary shortens itself with …
                continue
            need = widget.fontMetrics().horizontalAdvance(widget.text().replace('&', ''))
            glyph = isinstance(widget, QAbstractButton) and widget.width() <= 22   # ‹ ◆ ›: a centred glyph
            room = widget.contentsRect().width() - (8 if isinstance(widget, QAbstractButton) and not glyph else 0)
            if need > room + 1:
                problems.append(f'{type(widget).__name__} "{widget.text()}" needs {need}px, has {room}px')
        for spin in (spin for row in page.video_motion_list.order for spin in row.box.numbers):
            if not spin.isVisible():
                continue
            line = spin.lineEdit()
            need = line.fontMetrics().horizontalAdvance(line.text())
            room = spin.width() - text_offset(spin) - 1
            if need > room:
                problems.append(f'number {spin.objectName()} "{line.text()}" needs {need}px, has {room:.0f}px')
        return problems

    def overlaps(card):
        kinds = (QAbstractButton, QAbstractSpinBox, QLabel)
        problems = []
        for parent in [card] + card.findChildren(QWidget):
            children = [child for child in parent.children() if isinstance(child, kinds) and child.isVisible()]
            for index, first in enumerate(children):
                for second in children[index + 1:]:
                    overlap = first.geometry().intersected(second.geometry())
                    if overlap.width() > 1 and overlap.height() > 1:
                        problems.append(f'{first.objectName() or type(first).__name__} overlaps '
                                        f'{second.objectName() or type(second).__name__}')
        return problems

    def measure(name):
        """Picture of the card plus its numbers: widths, shares, clipped text, overlaps."""
        card, listing = page.video_motion_card, page.video_motion_list
        area = card.parentWidget()
        while area is not None and not hasattr(area, 'ensureWidgetVisible'):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(card, 0, 0)
        settle(400)
        card.grab().save(str(output / f'{name}.png'))
        rows = [row for row in listing.order if row.isVisible()]
        facts = dict(panel=page.context_panel.width(), card=card.width(), list=listing.width(),
                     left=max(row.head.width() for row in rows), lane=min(row.track.width() for row in rows),
                     clipped=clipped(card), overlaps=overlaps(card),
                     numbers={spin.objectName(): [spin.text(), spin.x(), spin.width()]
                              for row in rows for spin in row.box.numbers})
        facts['lane_share'] = round(facts['lane'] / max(1, facts['card']), 3)
        result['metrics'][name] = facts
        return facts

    def set_panel(width):
        splitter = page.upper_splitter
        index = splitter.indexOf(page.context_panel)
        sizes = splitter.sizes()
        spare = sizes[index] - width
        sizes[index] = width
        sizes[max(0, index - 1)] += spare
        splitter.setSizes(sizes)
        settle(600)

    def corners(clip, ms):
        from ..playback.video_compositor import layer_geometry
        from ..studio.anchor_compensation import source_size
        from ..studio.video_keyframe_editor import sampled_transform
        media = page.project.media
        transform = sampled_transform(vars(clip.transform), clip.effects, ms)
        local, matrix = layer_geometry(media.width, media.height, {'transform': transform, 'effects': clip.effects},
                                       *source_size(page, clip))
        return [matrix.map(point) for point in (local.topLeft(), local.bottomRight())]

    def moved(before, clip):
        """How far the picture's corners went, in canvas pixels, at each sampled time."""
        return {ms: round(max(math.hypot(a.x() - b.x(), a.y() - b.y()) for a, b in zip(points, corners(clip, ms))), 3)
                for ms, points in before.items()}

    def still(before, clip):
        """Still at the 位置 keys (``apply_anchor`` moves those keys; between keys the picture may
        drift when 缩放 eases differently, as it did with the grid)."""
        return max(value for ms, value in moved(before, clip).items() if ms in spec['key_ms'])

    def mouse(widget, kind, point, buttons):
        event = QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(point)), Qt.MouseButton.LeftButton,
                            buttons, Qt.KeyboardModifier.NoModifier)
        app.sendEvent(widget, event)

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
            from ..studio.tool_panel_pages import show_tool_panel
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            apply_theme('plum', app)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)
            settle(2000)
            page._seek(spec['playhead_ms'] / 1000)
            settle(1500)
            track = page.project.video_tracks[0]
            track.locked = False
            page._video_clip_selected(track.id, track.clips[0].id)
            show_tool_panel(page, 'video')
            listing = page.video_motion_list
            settle(8000, until=lambda: listing.isVisible() and listing.rows['opacity'].track.width() > 40)
            settle(800)
            check('rows top to bottom: 位置, 缩放, 锚点, 旋转, 不透明度',
                  [row.name for row in listing.order if row.isVisible()] == ['position', 'scale', 'anchor', 'rotation', 'opacity'],
                  [row.name for row in listing.order if row.isVisible()])
            check('no 3×3 anchor grid on the card', getattr(page, 'video_anchor_grid', None) is None and not [
                w for w in page.video_motion_card.findChildren(QWidget) if w.objectName() == 'videoAnchorGrid'])
            window.grab().save(str(output / 'window-dark.png'))
            normal = page.context_panel.width()
            least = page.context_panel.minimumWidth()
            for theme, label in (('plum', 'dark'), ('warm', 'light')):
                apply_theme(theme, app)
                settle(900)
                set_panel(normal)
                wide = measure(f'{label}-normal')
                set_panel(least)
                narrow = measure(f'{label}-narrow')
                check(f'{label}: left column ≤ 60% of the list and the lanes take the rest of it at both widths',
                      all(f['left'] <= .6 * f['list'] and f['lane'] >= f['list'] - f['left'] - 10 for f in (wide, narrow)),
                      dict(normal=[wide['card'], wide['left'], wide['lane'], wide['lane_share']],
                           narrow=[narrow['card'], narrow['left'], narrow['lane'], narrow['lane_share']]))
                check(f'{label}: no text cut and nothing overlapping', not (wide['clipped'] or wide['overlaps']
                      or narrow['clipped'] or narrow['overlaps']),
                      wide['clipped'] + wide['overlaps'] + narrow['clipped'] + narrow['overlaps'])
            apply_theme('plum', app)
            settle(900)
            set_panel(normal)
            settle(400)

            # 锚点 typed into the row: one step, the stored 0–1 value, the picture held still.
            clip = live()
            stamp = int(spec['playhead_ms'])
            before = {ms: corners(clip, ms) for ms in (stamp, *spec['key_ms'])}
            steps = page.undo_stack.index()
            box = page.video_anchor_x
            box.setFocus()
            box.lineEdit().selectAll()
            QTest.keyClicks(box.lineEdit(), '25')
            QTest.keyClick(box.lineEdit(), Qt.Key.Key_Return)
            settle(500)
            clip = live()
            check('锚点 X typed 25 → anchor_x 0.25 (anchor_y kept), one undo step, picture still',
                  (clip.transform.anchor_x, clip.transform.anchor_y) == (.25, .5)
                  and page.undo_stack.index() == steps + 1 and still(before, clip) < .01,
                  dict(anchor=[clip.transform.anchor_x, clip.transform.anchor_y], steps=page.undo_stack.index() - steps,
                       moved_px=moved(before, clip), text=box.text()))
            # 锚点 Y dragged 40 px to the right (4 px a step): 50 → 60.
            line = page.video_anchor_y.lineEdit()
            point = QPoint(6, line.height() // 2)
            steps = page.undo_stack.index()
            mouse(line, QEvent.Type.MouseButtonPress, point, Qt.MouseButton.LeftButton)
            for dx in (6, 14, 25, 40):
                mouse(line, QEvent.Type.MouseMove, point + QPoint(dx, 0), Qt.MouseButton.LeftButton)
                settle(30)
            mouse(line, QEvent.Type.MouseButtonRelease, point + QPoint(40, 0), Qt.MouseButton.NoButton)
            settle(500)
            clip = live()
            check('锚点 Y dragged → anchor_y 0.60, one undo step, picture still',
                  abs(clip.transform.anchor_y - .6) < 1e-6 and page.undo_stack.index() == steps + 1
                  and still(before, clip) < .01,
                  dict(anchor=[clip.transform.anchor_x, clip.transform.anchor_y], steps=page.undo_stack.index() - steps,
                       moved_px=moved(before, clip), text=page.video_anchor_y.text()))
            page.video_motion_card.grab().save(str(output / 'dark-anchor-edited.png'))
            page.undo_stack.undo()
            page.undo_stack.undo()
            settle(400)
            check('two undos bring the anchor back to 50 50', (live().transform.anchor_x, live().transform.anchor_y)
                  == (.5, .5) and page.video_anchor_x.text() == '50' == page.video_anchor_y.text(),
                  [page.video_anchor_x.text(), page.video_anchor_y.text()])

            # Long values (旋转 -170.5°, kept as 189.5°; 锚点 37.42): smaller, not cut, at the narrowest width too.
            def type_into(box, text):
                box.setFocus()
                box.lineEdit().selectAll()
                QTest.keyClicks(box.lineEdit(), text)
                QTest.keyClick(box.lineEdit(), Qt.Key.Key_Return)
                settle(400)
            steps = page.undo_stack.index()
            page.video_rotation.setValue(-170.5)            # (a '-' sent by QTest did not reach the box)
            page.video_rotation.editingFinished.emit()
            settle(400)
            type_into(page.video_anchor_x, '37.42')
            long_values = [measure('dark-long-values')]
            set_panel(least)
            long_values.append(measure('dark-long-values-narrow'))
            set_panel(normal)
            check('long values (-170.5°, 37.42) fit at both widths', not any(
                f['clipped'] or f['overlaps'] for f in long_values) and abs((live().transform.rotation + 170.5) % 360) < 1e-6
                and abs(live().transform.anchor_x - .3742) < 1e-9, dict(
                    texts=[page.video_rotation.text(), page.video_anchor_x.text()],
                    px=[page.video_rotation.lineEdit().font().pixelSize(), page.video_anchor_x.lineEdit().font().pixelSize()],
                    problems=[f['clipped'] + f['overlaps'] for f in long_values]))
            while page.undo_stack.index() > steps:
                page.undo_stack.undo()
            settle(400)

            # ‹ ◆ ›: the 旋转 diamond adds a key at the playhead.
            rotation = listing.rows['rotation']
            steps = page.undo_stack.index()
            QTest.mouseClick(rotation.keys.diamond, Qt.MouseButton.LeftButton)
            settle(400)
            keyed = ((live().effects or {}).get('video_keyframes') or {}).get('rotation') or []
            listing.refresh(force=True)
            settle(200)
            check('the 旋转 ◆ adds a key at the playhead (one undo step) and its lane shows it',
                  [p[0] for p in keyed] == [stamp] and page.undo_stack.index() == steps + 1
                  and rotation.track.times() == [stamp], dict(keys=keyed, lane=rotation.track.times()))
            page.video_motion_card.grab().save(str(output / 'dark-rotation-keyed.png'))
            page.undo_stack.undo()
            settle(300)
            # A diamond on the 位置 lane opens the easing editor for that segment.
            track = listing.rows['position'].track
            first = spec['key_ms'][0]
            x = round(track.x_of(first))
            heights = track.value_line()
            y = round(track.y_of(track.value_at(first), heights[1], heights[2])) if heights else track.height() // 2
            mouse(track, QEvent.Type.MouseButtonPress, QPoint(x, y), Qt.MouseButton.LeftButton)
            mouse(track, QEvent.Type.MouseButtonRelease, QPoint(x, y), Qt.MouseButton.NoButton)
            settle(600)
            ease = page.video_ease_editor
            check('a diamond on the 位置 lane opens the easing editor', ease.isVisible() and ease.curve.isVisible(),
                  dict(title=ease.title.text(), segment=ease.segment_label.text()))
            page.video_motion_card.grab().save(str(output / 'dark-ease-open.png'))
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and not result['errors'] and all(c['passed'] for c in result['checks'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
