"""2026-12-06 (user): the object mask tool of the timeline toolbar, the 蒙版 page withdrawn into
视频, and two panel details (the grading values ignore the wheel; the effects list has no
"nothing here yet" line and scrolls with the page)."""
import os
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, on_canvas, studio_masks  # noqa: F401


def test_the_timeline_tool_turns_mask_drawing_on_and_alt_switches_the_shape(studio_masks):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from twobyteasr.studio.shortcut_registry import current_values
    page, control = studio_masks
    assert current_values()['object_mask_tool'] == 'P'
    button = page.object_mask_tool_button
    assert button.isCheckable() and button.isChecked()                  # the fixture turned editing on
    page._set_timeline_tool('selection')
    assert not page.object_mask_button.isChecked() and not button.isChecked() and page.selection_tool_button.isChecked()
    # The P key itself (the shortcut once only named the key in the tooltip and did nothing).
    page.timeline.setFocus()
    from PySide6.QtTest import QTest
    QTest.keyClick(page.timeline, Qt.Key_P)
    await_gui(lambda: page.object_mask_button.isChecked(), lambda: page._command_callbacks.keys())
    page._set_timeline_tool('selection')
    page._set_timeline_tool('object_mask')
    assert page.object_mask_button.isChecked() and button.isChecked()
    assert page.timeline.tool_mode == 'selection' and not page.selection_tool_button.isChecked()
    assert control.canvas.cursor().shape() == Qt.CrossCursor
    # The masks are listed in 视频 (the 蒙版 page is gone).
    assert page.context_drawer.currentIndex() == page.video_transform_tab_index and page.video_mask_card.is_expanded()
    await_gui(lambda: control.frame is not None)
    # A lone Alt tap: AI 框选 → 矩形 → 椭圆 → 钢笔 → AI 框选.
    tap = control._alt_tap
    tap._ours = lambda: True
    seen = []
    for _ in range(4):
        tap.eventFilter(control.canvas, QKeyEvent(QEvent.KeyPress, Qt.Key_Alt, Qt.AltModifier))
        tap.eventFilter(control.canvas, QKeyEvent(QEvent.KeyRelease, Qt.Key_Alt, Qt.NoModifier))
        seen.append(control.tool)
    assert seen == ['rect', 'ellipse', 'pen', 'box']
    assert '框选' in button.toolTip()
    tap.eventFilter(control.canvas, QKeyEvent(QEvent.KeyPress, Qt.Key_Alt, Qt.AltModifier))
    tap.eventFilter(control.canvas, QKeyEvent(QEvent.KeyPress, Qt.Key_Z, Qt.AltModifier))      # Alt+Z is not a tap
    tap.eventFilter(control.canvas, QKeyEvent(QEvent.KeyRelease, Qt.Key_Alt, Qt.NoModifier))
    assert control.tool == 'box'
    # Esc lets go of the chosen mask first, then leaves the tool.
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    assert control.current() is not None, control.panel.status.text()
    from PySide6.QtWidgets import QApplication

    def escape():                       # straight to the canvas (offscreen windows never take focus)
        QApplication.sendEvent(control.canvas, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    escape()
    assert control.selected is None and page.object_mask_button.isChecked()
    escape()
    assert not page.object_mask_button.isChecked() and not button.isChecked()
    assert control._alt_tap is None


def test_the_bubble_of_a_chosen_mask_has_room_for_every_button(studio_masks):
    """Real window, 2026-12-06: a second row once appeared inside the one-row height (both squeezed).
    2026-12-08 (draft C): the buttons of a chosen mask are a bubble of their own beside the object."""
    page, control = studio_masks
    control.set_tool('rect')
    drag(control, (24, 14), (70, 60))
    await_gui(lambda: control.selected is not None, lambda: control.panel.status.text())
    dock, size = control.canvas.dock, control.canvas.size()
    size = size.expandedTo(size.__class__(900, 600))
    dock.reflect(None, control.tool, False)
    assert dock.place(size) and dock.islands['bubble'].isHidden()
    dock.reflect(control.current(), control.tool, False)     # no event loop turn in between
    assert dock.place(size, control.object_rect())
    bubble = dock.islands['bubble'].geometry()
    assert not bubble.intersects(dock.islands['shapes'].geometry()) and not bubble.intersects(dock.islands['corner'].geometry())
    for key in ('track', 'use_mosaic', 'use_cutout', 'done'):
        button = dock.buttons[key]
        assert button.height() >= button.sizeHint().height() - 6 and button.width() >= button.sizeHint().width() - 6, key
    assert all(bubble.contains(dock.rect_of(key)) for key in ('track', 'use_mosaic', 'use_cutout', 'reselect'))
    dock.reflect(control.current(), control.tool, False)
    assert dock.place(size.__class__(527, 322), control.object_rect())
    assert not dock.islands['bubble'].isHidden() and not dock.buttons['static'].isHidden()
    assert not dock.islands['bubble'].geometry().intersects(dock.islands['hint'].geometry())


@pytest.fixture
def interface_font():
    """The interface font itself: offscreen has no fonts, and there every letter is as wide as a Chinese character."""
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.typography import application_font
    app = QApplication.instance() or QApplication([])                    # noqa: F841 (fonts need one)
    number = QFontDatabase.addApplicationFont(str(Path(__file__).resolve().parents[1]/'assets/fonts/SourceHanSansSC-Medium.otf'))
    assert number >= 0
    yield application_font()
    QFontDatabase.removeApplicationFont(number)


def test_no_word_on_the_bubble_is_cut_at_any_size_or_language(interface_font):
    """2026-12-23: once an object was tracked, 导出 PNG, 范围与边缘 and 抠出到新轨道 shared one line too short
    for them. The dock is drawn from 0.85 to 1.25 times the draft with the size of the picture."""
    from unittest.mock import MagicMock
    from PySide6.QtGui import QFontMetricsF
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.i18n import translate
    from twobyteasr.studio.object_mask_panel import CanvasDock
    app = QApplication.instance()
    canvas = QWidget()
    canvas.setFont(interface_font)
    dock = CanvasDock(canvas, MagicMock())
    assert QFontMetricsF(dock.buttons['png']._font()).horizontalAdvance('l') < 6            # letters, not empty boxes
    cut = []
    for scale in (.85, 1., 1.25):
        for language in ('zh-CN', 'en', 'ja'):
            dock.scale = scale
            dock._build()
            for button in dock.buttons.values():
                button.setText(translate(button.text(), language) if button.text() else '')
            for tracked in (False, True):
                dock._kinds = dict(adjustment=False, cutout=False, tracked=tracked)
                for key in ('bake', 'track_backward', 'track_forward'):          # another state of the panel
                    dock.buttons[key].setVisible(False)
                dock._show_folded(False)
                dock.islands['bubble'].setVisible(True)
                dock._put('bubble', 0, 0, dock._size('bubble'))
                assert dock.buttons['use_cutout'].isHidden() is not tracked
                for key in ('static', 'fixed', 'track', 'png', 'range', 'use_cutout'):
                    button = dock.buttons[key]
                    icon = button.p(button.icon_size) + button.p(button.gap) if button.icon_name else 0
                    # What the button paints; below that the words end in "…".
                    needs = 1 + 2*button.p(button.pad) + icon + QFontMetricsF(button._font()).horizontalAdvance(button.text())
                    if not button.isHidden() and button.width() < needs:
                        cut.append((scale, language, tracked, key, button.text(), button.width(), round(needs, 1)))
    canvas.deleteLater()
    app.processEvents()
    assert not cut, cut


def test_the_mask_page_is_withdrawn_into_the_video_page(studio_masks):
    from twobyteasr.studio.tool_panel_pages import load_tab_layout, show_tool_panel
    page, control = studio_masks
    order, hidden = load_tab_layout()
    assert page.mask_tab_index in hidden
    card = page.video_mask_card
    assert page.video_clip_controls.isAncestorOf(card) and card.isAncestorOf(control.panel)
    assert page.video_clip_controls.isAncestorOf(page.video_chroma_card)
    show_tool_panel(page, 'mask')
    assert page.context_drawer.currentIndex() == page.video_transform_tab_index and card.is_expanded()


def test_modifiers_hide_only_bubble_and_restore_after_release(studio_masks, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit
    page, c = studio_masks
    page.resize(2100, 1300)
    c.set_tool('rect')
    drag(c, (26, 23), (50, 54))
    canvas, tap = c.canvas, c._alt_tap
    dock = canvas.dock
    monkeypatch.setattr(tap, '_ours', lambda: True)
    canvas.setFocus()
    await_gui(lambda: not dock.islands['bubble'].isHidden() and canvas.dock_shown)
    bubble = dock.islands['bubble']
    original = bubble.geometry()
    old = (page.undo_stack.index(), c.seg_epoch, c.current(), id(c.frame))

    def press(key, mods=Qt.NoModifier, receiver=canvas, repeat=False):
        tap.eventFilter(receiver, QKeyEvent(QEvent.KeyPress, key, mods, '', repeat))

    def release(key):
        tap.eventFilter(canvas, QKeyEvent(QEvent.KeyRelease, key, Qt.NoModifier))

    press(Qt.Key_Alt, receiver=QLineEdit(canvas))
    release(Qt.Key_Alt)
    assert not canvas.modifier_down and c.tool == 'rect'
    press(Qt.Key_Shift)
    press(Qt.Key_Alt, Qt.ShiftModifier)
    release(Qt.Key_Shift)
    await_gui(bubble.isHidden)
    assert not dock.covers(original.center()) and not dock.islands['shapes'].isHidden()
    assert not dock.islands['hint'].isHidden()
    release(Qt.Key_Alt)
    press(Qt.Key_Alt)
    press(Qt.Key_Alt, repeat=True)
    release(Qt.Key_Alt)
    press(Qt.Key_Alt)
    tap.pressed -= 1
    release(Qt.Key_Alt)
    await_gui(lambda: not bubble.isHidden())
    assert c.tool == 'rect' and old == (page.undo_stack.index(), c.seg_epoch, c.current(), id(c.frame))

    start, finish = original.center(), original.center() + QPoint(30, 30)
    press(Qt.Key_Shift)  # No paint turn before mouse press.
    QTest.mousePress(canvas, Qt.LeftButton, Qt.ShiftModifier, start)
    release(Qt.Key_Shift)
    await_gui(bubble.isHidden)
    assert canvas.start and canvas.drag_op == 'add'
    from PySide6.QtGui import QMouseEvent
    event = QMouseEvent(QEvent.MouseButtonRelease, finish.toPointF(), finish.toPointF(),
                        Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
    tap.eventFilter(page.window().windowHandle(), event)
    assert canvas.start  # The native window sees the release before forwarding it to the widget.
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=finish)
    await_gui(lambda: not bubble.isHidden() and not bubble.geometry().contains(finish))
    assert page.undo_stack.index() == old[0]+1 and c.current().keys[0].shape.kind == 'bitmap'
    press(Qt.Key_Alt)
    QTest.mousePress(canvas, Qt.LeftButton, Qt.AltModifier, start)
    assert canvas.drag_op == 'subtract'
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=finish)
    release(Qt.Key_Alt)
    assert c.tool == 'rect' and page.undo_stack.index() == old[0]+2
    press(Qt.Key_Alt)
    QTest.mousePress(canvas, Qt.LeftButton, Qt.AltModifier, start)
    tap.eventFilter(page.window(), QEvent(QEvent.WindowDeactivate))
    release(Qt.Key_Alt)
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=finish)
    assert c.tool == 'rect' and not canvas.bubble_hidden() and page.undo_stack.index() == old[0]+2
    c.set_tool('pen')
    QTest.mouseClick(canvas, Qt.LeftButton, pos=start)
    await_gui(bubble.isHidden)
    QTest.keyClick(canvas, Qt.Key_Backspace)
    await_gui(lambda: not bubble.isHidden())
    press(Qt.Key_Shift)
    c.reset()
    assert not canvas.modifier_down and c._alt_tap is None


def test_the_grading_values_ignore_the_wheel():
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QSlider, QWidget
    from types import SimpleNamespace
    app = QApplication.instance() or QApplication([])
    from twobyteasr.studio.color_grading_ui import GradingPanel
    holder = QWidget()
    page = SimpleNamespace(_color_panel=None)
    panel = GradingPanel(page, holder)
    panel.resize(420, 500)
    holder.show()
    app.processEvents()
    slider = next(w for w in panel.findChildren(QSlider) if w.maximum() > w.minimum())
    spin = next(iter(panel.findChildren(QDoubleSpinBox)))
    before = slider.value(), spin.value()
    for widget in (slider, spin):
        event = QWheelEvent(QPointF(5, 5), QPointF(widget.mapToGlobal(QPoint(5, 5))), QPoint(), QPoint(0, -120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)
    assert (slider.value(), spin.value()) == before
    holder.close()


def test_drag_layer_keeps_edits_local_and_cancels(studio_masks, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.studio.object_mask_ui import MaskGestureLayer

    page, c = studio_masks
    canvas = c.canvas
    canvas.gesture = MaskGestureLayer(canvas)
    assert canvas.gesture.windowFlags() & Qt.WindowTransparentForInput
    assert canvas.gesture.testAttribute(Qt.WA_TransparentForMouseEvents)
    before = page.undo_stack.index()
    start, finish = on_canvas(c, 20, 20), on_canvas(c, 59, 51)
    c.set_tool('rect')
    QTest.mousePress(canvas, Qt.LeftButton, pos=start)
    assert canvas.separate_gesture()
    with monkeypatch.context() as patch:
        def unexpected(*_args, **_kwargs):
            raise AssertionError('drag requested the full guide or committed an edit')
        for method in ('defer_paint', 'paint_layers', 'reflect', '_write'):
            patch.setattr(c, method, unexpected)
        for x in range(10):
            QTest.mouseMove(canvas, finish + QPoint(x, 0))
        assert canvas.end == canvas.normalized((finish + QPoint(9, 0)).toPointF())
        assert page.undo_stack.index() == before
    QTest.keyClick(canvas, Qt.Key_Escape)
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=finish)
    assert c.opened and not canvas.separate_gesture() and page.undo_stack.index() == before
    c.set_tool('ellipse')
    QTest.mousePress(canvas, Qt.LeftButton, pos=start)
    QTest.mouseMove(canvas, QPoint(-8, -5))
    assert canvas.end == (0., 0.)
    c._alt_tap.eventFilter(page.window(), QEvent(QEvent.WindowDeactivate))
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=finish)
    assert not canvas.separate_gesture() and page.undo_stack.index() == before
    drag(c, (20, 20), (59, 51))
    assert c.current().keys[0].shape.kind == 'ellipse'
    assert page.undo_stack.index() == before + 1 and not canvas.separate_gesture()
    c.set_tool('pen')
    for point in (start, finish, on_canvas(c, 22, 53)):
        QTest.mouseClick(canvas, Qt.LeftButton, pos=point)
        assert canvas.separate_gesture()
    QTest.keyClick(canvas, Qt.Key_Return)
    assert not canvas.separate_gesture() and c.current().keys[0].shape.kind == 'pen'
    assert page.undo_stack.index() == before + 2

    slider = c.panel.sliders['expand']
    slider.setSliderDown(True)
    for value in range(1, 6):
        slider.setValue(value)
        assert canvas.edge_preview and canvas.bubble_hidden()
    assert page.undo_stack.index() == before + 2
    QTest.keyClick(slider, Qt.Key_Escape)
    assert canvas.edge_preview is None and not slider.isSliderDown()
    assert page.undo_stack.index() == before + 2 and slider.value() == c.current().expand
    slider.setSliderDown(True)
    slider.setValue(4)
    slider.setSliderDown(False)
    assert page.undo_stack.index() == before + 3 and c.current().expand == 4
    assert not canvas.separate_gesture() and not canvas.bubble_hidden()
