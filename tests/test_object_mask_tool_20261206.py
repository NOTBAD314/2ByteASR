"""2026-12-06 (user): the object mask tool of the timeline toolbar, the 蒙版 page withdrawn into
视频, and two panel details (the grading values ignore the wheel; the effects list has no
"nothing here yet" line and scrolls with the page)."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, studio_masks  # noqa: F401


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
