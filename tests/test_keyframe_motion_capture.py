"""Real-window screenshots of the keyframe motion tools (2026-12-04).

Skipped unless ``KEYFRAME_MOTION_CAPTURE_DIR`` is set; run headed, e.g.

    set QT_QPA_PLATFORM=windows
    set KEYFRAME_MOTION_CAPTURE_DIR=Z:\\2ByteASR\\tmp\\keyframe-motion-20261204\\shots
    run-tests.bat tests\\test_keyframe_motion_capture.py

Each picture is also checked for clipped text (labels / buttons narrower than their text)
and for overlapping sibling controls in the 关键帧 section and the 变换 card.
"""
import os
from pathlib import Path

import pytest

from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui  # noqa: F401  (fixtures)

CAPTURE = os.getenv('KEYFRAME_MOTION_CAPTURE_DIR')
pytestmark = pytest.mark.skipif(not CAPTURE, reason='set KEYFRAME_MOTION_CAPTURE_DIR to capture')


def _clipped_texts(root):
    """Visible labels / buttons whose text does not fit (elided text is drawn on purpose elsewhere)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractButton, QLabel, QToolButton
    problems = []
    for widget in root.findChildren(QLabel) + root.findChildren(QAbstractButton):
        if not widget.isVisible() or not widget.text() or (isinstance(widget, QLabel) and widget.wordWrap()):
            continue
        need = widget.fontMetrics().horizontalAdvance(widget.text().replace('&', ''))
        room = widget.contentsRect().width()
        if isinstance(widget, QAbstractButton):
            under = isinstance(widget, QToolButton) and widget.toolButtonStyle() == Qt.ToolButtonTextUnderIcon
            room -= 8 + (widget.iconSize().width() + 4 if not widget.icon().isNull() and not under else 0)
        if need > room + 1:
            problems.append(f'{type(widget).__name__} "{widget.text()}" needs {need}px, has {room}px')
    return problems


def _overlaps(root):
    """Pairs of visible sibling controls whose rectangles overlap."""
    from PySide6.QtWidgets import QAbstractButton, QAbstractSlider, QAbstractSpinBox, QLabel, QLineEdit, QWidget
    kinds = (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QLabel, QLineEdit)
    problems = []
    for parent in [root] + root.findChildren(QWidget):
        children = [child for child in parent.children() if isinstance(child, kinds) and child.isVisible()]
        for index, first in enumerate(children):
            for second in children[index + 1:]:
                overlap = first.geometry().intersected(second.geometry())
                if overlap.width() > 1 and overlap.height() > 1:
                    problems.append(f'{first.objectName() or type(first).__name__} overlaps '
                                    f'{second.objectName() or type(second).__name__}')
    return problems


def _shoot(page, name, on_screen_only=False):
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtTest import QTest
    out = Path(CAPTURE)
    out.mkdir(parents=True, exist_ok=True)
    page.repaint()
    QTest.qWait(160)
    window = page.screen().grabWindow(int(page.window().winId()))
    if on_screen_only:
        # The test window is wider than the screen; what is off the screen comes back black.
        origin = page.window().mapToGlobal(QPoint(0, 0))
        seen = page.screen().geometry().intersected(QRect(origin, page.window().size())).translated(-origin)
        ratio = window.devicePixelRatio()
        window = window.copy(QRect(seen.topLeft() * ratio, seen.size() * ratio))
    assert window.save(str(out / f'{name}-window.png'))
    return out


def _scroll_to(widget, above=150):
    """Scroll the side panel until ``widget`` is in view, with ``above`` px of what is over it."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QScrollArea
    from PySide6.QtTest import QTest
    area = widget.parentWidget()
    while area is not None and not isinstance(area, QScrollArea):
        area = area.parentWidget()
    if area is not None and area.widget() is not None:
        area.verticalScrollBar().setValue(widget.mapTo(area.widget(), QPoint(0, 0)).y() - above)
        QTest.qWait(120)


def _show_right_side(page):
    """Slide the (wider than the screen) window left until the side panel is on the screen."""
    from PySide6.QtTest import QTest
    window = page.window()
    screen = page.screen().availableGeometry()
    window.move(screen.right() + 1 - window.frameGeometry().width(), screen.top())
    window.raise_()
    QTest.qWait(300)


def test_capture_keyframe_section_and_transform_card(studio_masks):
    from PySide6.QtTest import QTest
    from twobyteasr.studio.tool_panel_pages import show_keyframe_section, show_tool_panel
    page, control = studio_masks
    phase = os.getenv('KEYFRAME_MOTION_PHASE', 'p1')
    track, clip = control.target[:2]
    clip.effects = dict(clip.effects, video_keyframes={
        'position_x': [[0, .3, 'bezier:0.34,1.56,0.64,1'], [400, .7, 'ease-in'], [800, .5, 'linear']],
        'position_y': [[0, .4, 'bezier:0.34,1.56,0.64,1'], [400, .6, 'ease-in'], [800, .5, 'linear']],
        'rotation': [[0, 0., 'hold'], [600, 45., 'linear']]})
    extra = os.getenv('KEYFRAME_MOTION_EFFECTS')
    if extra:
        import json
        clip.effects = dict(clip.effects, **json.loads(extra))
    page._video_clip_selected(track.id, clip.id)
    page.resize(1520, 980)
    show_tool_panel(page, 'video')
    await_gui(lambda: page.video_motion_card.isVisible(), seconds=6)
    page._seek(.4, cut_jump=True)
    page.timeline.set_playhead(400)
    QTest.qWait(250)
    out = _shoot(page, f'{phase}-transform')
    assert page.video_motion_card.grab().save(str(out / f'{phase}-transform-card.png'))
    problems = _clipped_texts(page.video_motion_card) + _overlaps(page.video_motion_card)
    panel = show_keyframe_section(page)
    await_gui(lambda: panel.isVisible() and panel.lane is not None, seconds=6)
    QTest.qWait(250)
    _shoot(page, f'{phase}-keyframes')
    assert page.video_keyframe_card.grab().save(str(out / f'{phase}-keyframe-card.png'))
    problems += _clipped_texts(page.video_keyframe_card) + _overlaps(page.video_keyframe_card)
    drawer = panel.open_presets()
    if drawer is not None:
        QTest.qWait(200)
        assert drawer.grab().save(str(out / f'{phase}-preset-drawer.png'))
        problems += _clipped_texts(drawer)
        drawer.close()
    hook = set((os.getenv('KEYFRAME_MOTION_EXTRA') or '').split(','))
    if 'physics' in hook:
        # 回弹 on 位置 (dashed preview in the graph) and a cross-property selection with its stretch bracket.
        index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == 'position_x')
        panel.selector.setCurrentIndex(index)
        await_gui(lambda: panel.modifier.isVisible() and panel.modifier.kind_buttons['elastic'].isEnabled(), seconds=4)
        panel.modifier.kind_buttons['elastic'].click()
        rotation = next(lane for lane in panel.rows if lane.field and lane.field.key == 'rotation')
        panel.box_select({(panel.lane.token, 0), (panel.lane.token, 400), (rotation.token, 0), (rotation.token, 600)})
        QTest.qWait(250)
        _shoot(page, f'{phase}-physics')
        assert page.video_keyframe_card.grab().save(str(out / f'{phase}-keyframe-card-physics.png'))
        problems += _clipped_texts(page.video_keyframe_card) + _overlaps(page.video_keyframe_card)
    if 'graph-expanded' in hook and hasattr(panel, 'expand_button'):
        # Back on the 位置 key at 0.4 s: both handles show; the graph opens to its tall size.
        index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == 'position_x')
        panel.selector.setCurrentIndex(index)
        panel.expand_button.click()
        QTest.qWait(250)
        _shoot(page, f'{phase}-graph-expanded')
        assert page.video_keyframe_card.grab().save(str(out / f'{phase}-keyframe-card-expanded.png'))
        problems += _clipped_texts(page.video_keyframe_card) + _overlaps(page.video_keyframe_card)
        panel.set_graph_mode('speed')
        QTest.qWait(200)
        assert panel.curve.grab().save(str(out / f'{phase}-speed-graph.png'))
        problems += _clipped_texts(page.video_keyframe_card) + _overlaps(page.video_keyframe_card)
        panel.set_graph_mode('value')
    facts = []
    if 'speed-drag' in hook:
        # 2026-12-04 polish: a speed-graph handle held mid-drag (nothing written yet), then released.
        from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == 'position_x')
        panel.selector.setCurrentIndex(index)
        if panel.curve.height() < 200:
            panel.expand_button.click()
        panel.set_graph_mode('speed')
        _show_right_side(page)
        QTest.qWait(250)
        plot = panel.curve
        _scroll_to(plot)
        plot.grab()
        spot = next(spot for segment, side, spot in plot.handle_spots if (segment, side) == (400, 'out'))
        curve = lambda: clip.effects['video_keyframes']['position_x'][1][2]
        _shoot(page, f'{phase}-speed-before', on_screen_only=True)
        assert plot.grab().save(str(out / f'{phase}-speed-graph-before.png'))
        undo, reused, composed, before = page.undo_stack.index(), panel.live.reused, panel.live.composed, curve()
        QTest.mousePress(plot, Qt.LeftButton, pos=spot.toPoint())
        target = QPoint(round(plot._x(400 + 400 * .8)), spot.toPoint().y() - 30)
        for step in range(1, 11):
            local = QPointF(spot + (QPointF(target) - spot) * step / 10)
            QApplication.sendEvent(plot, QMouseEvent(QEvent.MouseMove, local, plot.mapToGlobal(local), Qt.NoButton,
                                                     Qt.LeftButton, Qt.NoModifier))
            QTest.qWait(20)
        held = (page.undo_stack.index() - undo, curve(), panel.live.reused - reused, panel.live.composed - composed,
                plot.pending and plot.pending.get(400))
        # What one preview step costs here: new values onto the decoded frame, painted at once.
        import time
        pending, costs = dict(plot.pending), []
        for _ in range(30):
            started = time.perf_counter()
            panel.live.show(panel.curve_property(pending))
            page.video_compositor.repaint()
            costs.append((time.perf_counter() - started) * 1000)
        costs.sort()
        _shoot(page, f'{phase}-speed-drag-held', on_screen_only=True)
        assert plot.grab().save(str(out / f'{phase}-speed-graph-held.png'))
        QTest.mouseRelease(plot, Qt.LeftButton, pos=target)
        QTest.qWait(250)
        _shoot(page, f'{phase}-speed-drag-released', on_screen_only=True)
        assert page.video_keyframe_card.grab().save(str(out / f'{phase}-keyframe-card-speed-drag.png'))
        facts += [f'speed drag, 10 moves 20 ms apart: before {before}',
                  f'  while held: undo steps {held[0]}, project still {held[1]}, shown {held[4]}, '
                  f'frames redrawn from the decoded picture {held[2]}, compositions rebuilt {held[3]}',
                  f'  one preview step (values + repaint), 30 runs: median {costs[15]:.2f} ms, slowest {costs[-1]:.2f} ms',
                  f'  released: undo steps {page.undo_stack.index() - undo}, project now {curve()}']
        assert held[0] == 0 and held[1] == before and page.undo_stack.index() == undo + 1 and curve() != before
        problems += _clipped_texts(page.video_keyframe_card) + _overlaps(page.video_keyframe_card)
        panel.set_graph_mode('value')
        panel.expand_button.click()
    if 'narrow' in hook:
        # 2026-12-04 polish: the side panel dragged to its 360 px minimum.
        from PySide6.QtWidgets import QApplication
        index = next(i for i, lane in enumerate(panel.rows) if lane.field and lane.field.key == 'position_x')
        panel.selector.setCurrentIndex(index)
        _show_right_side(page)
        sizes = page.upper_splitter.sizes()
        page.upper_splitter.setSizes([sizes[0], sizes[1] + sizes[2] - 360, 360])
        await_gui(lambda: page.context_panel.width() <= 362 and panel.compact, seconds=4)
        if panel.modifier.kind_buttons['elastic'].isEnabled() and not panel.modifier.kind_buttons['elastic'].isChecked():
            panel.modifier.kind_buttons['elastic'].click()
        QTest.qWait(300)
        for name, prepare in (('narrow', lambda: _scroll_to(panel.ease_buttons[0], 60)),
                              ('narrow-lower', lambda: _scroll_to(panel.curve, 40)),
                              ('narrow-speed-expanded', lambda: (panel.set_graph_mode('speed'), panel.expand_button.click(),
                                                                 _scroll_to(panel.curve, 40)))):
            prepare()
            QTest.qWait(250)
            QApplication.processEvents()
            _shoot(page, f'{phase}-{name}', on_screen_only=True)
            assert page.video_keyframe_card.grab().save(str(out / f'{phase}-keyframe-card-{name}.png'))
            found = _clipped_texts(page.video_keyframe_card) + _overlaps(page.video_keyframe_card)
            facts.append(f'{name}: side panel {page.context_panel.width()} px, card {page.video_keyframe_card.width()} px, '
                         f'section {panel.width()} px, problems {found or "none"}')
            problems += found
        panel.expand_button.click()
        panel.set_graph_mode('value')
    if facts:
        (out / f'{phase}-facts.txt').write_text(chr(10).join(facts), encoding='utf-8')
    (out / f'{phase}-layout-check.txt').write_text('\n'.join(problems) or 'no clipped text, no overlaps', encoding='utf-8')
    assert not problems, problems
