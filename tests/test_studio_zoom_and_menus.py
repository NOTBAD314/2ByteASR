from pathlib import Path
import os

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QIcon, QNativeGestureEvent, QPointingDevice, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLayout, QMenu

from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.design.rich_menu import add_rich
from twobyteasr.studio.timeline_zoom_slider import value_for
from twobyteasr.projects.studio_project import StudioCue


def save_window(widget, name):
    directory = os.environ.get('STUDIO_FEEDBACK_SCREENSHOTS')
    if directory:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        assert widget.grab().save(str(path / (name + '.png')))


def test_macbook_zoom_controls_and_native_events(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 65000, '缩放检查')])
    timeline, slider = page.timeline, page.timeline_zoom_slider
    try:
        # The fixture hosts the normally embedded Studio page as a top-level
        # window. Apply the same external allocation as the app's page stack.
        page.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        for width, height in ((1280, 800), (1440, 900)):
            page.setFixedSize(width, height)
            QTest.qWait(90)
            assert (page.width(), page.height()) == (width, height)
            controls = (page.timeline_zoom_out_button, slider, page.timeline_zoom_in_button, page.timeline_fit_button)
            bar = page._timeline_command_bar
            bounds = []
            for widget in controls:
                assert widget.isVisibleTo(page) and widget.visibleRegion().boundingRect().contains(widget.rect())
                top = widget.mapTo(bar, QPoint(0, 0))
                assert bar.rect().contains(top) and bar.rect().contains(widget.mapTo(bar, widget.rect().bottomRight()))
                assert page.childAt(widget.mapTo(page, widget.rect().center())) is widget
                bounds.append((top.x(), top.x() + widget.width()))
            assert all(a[1] <= b[0] for a, b in zip(bounds, bounds[1:]))
            save_window(bar, f'zoom-{width}')
        QTest.mouseClick(page.timeline_fit_button, Qt.LeftButton)
        fit = timeline.visible_duration_ms
        assert fit >= timeline._duration_ms()
        QTest.mouseClick(page.timeline_zoom_in_button, Qt.LeftButton)
        assert timeline.visible_duration_ms < fit
        QTest.mouseClick(page.timeline_zoom_out_button, Qt.LeftButton)
        assert abs(timeline.visible_duration_ms - fit) <= 1
        assert slider.value() == value_for(timeline.visible_duration_ms, timeline._duration_ms())
        timeline.setFocus()
        QTest.keyClick(timeline, Qt.Key_Equal)
        assert timeline.visible_duration_ms < fit
        QTest.keyClick(timeline, Qt.Key_Minus)
        assert abs(timeline.visible_duration_ms - fit) <= 1
        from PySide6.QtWidgets import QStyle, QStyleOptionSlider
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider).center()
        QTest.mousePress(slider, Qt.LeftButton, pos=handle)
        QTest.mouseMove(slider, QPoint(slider.width() - 7, handle.y()))
        QTest.mouseRelease(slider, Qt.LeftButton, pos=QPoint(slider.width() - 7, handle.y()))
        assert timeline.visible_duration_ms < fit // 2
        timeline.set_visible_window(15000, 16000)
        point = QPointF(timeline.TRACK_HEADER_WIDTH + 150, 60)
        before = timeline._x_to_time(point.x())
        native = QNativeGestureEvent(Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(),
                                     2, point, point, point, .25, QPointF())
        QApplication.sendEvent(timeline, native)
        assert native.isAccepted() and timeline.visible_duration_ms == 12800
        assert abs(timeline._x_to_time(point.x()) - before) <= 2
        assert slider.value() == value_for(12800, timeline._duration_ms())
        from twobyteasr.studio import studio_timeline, timeline_zoom_slider
        from types import SimpleNamespace
        monkeypatch.setattr(studio_timeline, 'sys', SimpleNamespace(platform='darwin'))
        monkeypatch.setattr(timeline_zoom_slider, 'sys', SimpleNamespace(platform='darwin'))
        assert timeline_zoom_slider.wheel_modifier_label() == '⌘'
        for modifier in (Qt.MetaModifier, Qt.ControlModifier):
            old = timeline.visible_duration_ms
            wheel = QWheelEvent(point, point, QPoint(0, 50), QPoint(), Qt.NoButton, modifier, Qt.ScrollUpdate, False)
            QApplication.sendEvent(timeline, wheel)
            assert wheel.isAccepted() and timeline.visible_duration_ms < old
            assert slider.value() == value_for(timeline.visible_duration_ms, timeline._duration_ms())
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_workspace_popup_click_release_hover_action_and_dismissal(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 15000, '菜单检查')])
    try:
        page.setFixedSize(1280, 800)
        QTest.qWait(100)
        for button in (page.workspace_more_button, page.cue_more_button, page.timeline_options_button,
                       page.cue_list_more_button, page.secondary_group_button, page.timeline_add_track_button,
                       page.punctuation_button, page.bilingual_toggle_button):
            menu = button.menu()
            QTest.mousePress(button, Qt.LeftButton)
            assert not menu.isVisible()
            QTest.mouseRelease(button, Qt.LeftButton)
            QTest.qWait(80)
            assert menu.isVisible() and menu.actions()
            QTest.keyClick(menu, Qt.Key_Escape)
            assert not menu.isVisible()
        # 2026-12-03 (user, 合并版 ③): 「AI 工具」 opens the left AI page instead of a long menu.
        assert page.cue_ai_button.menu() is None
        QTest.mouseClick(page.cue_ai_button, Qt.LeftButton)
        assert page.source_tabs.currentWidget() is page.ai_actions_page
        page.source_tabs.setCurrentIndex(0)
        button = page.cue_more_button
        menu = button.menu()
        QTest.mouseClick(button, Qt.LeftButton)
        action = next(action for action in menu.actions() if action.menu())
        child = action.menu()
        QTest.mouseMove(menu, menu.actionGeometry(action).center())
        QTest.qWait(350)
        assert menu.isVisible() and child.isVisible()
        save_window(menu, 'cue-menu')
        QTest.keyClick(child, Qt.Key_Escape)
        assert menu.isVisible()
        QTest.mouseClick(menu.windowHandle(), Qt.LeftButton, pos=menu.mapFromGlobal(button.mapToGlobal(button.rect().center())))
        assert not menu.isVisible()
        QTest.mouseClick(page.timeline_options_button, Qt.LeftButton)
        options = page.timeline_options_button.menu()
        target = next(a for a in options.actions() if a.text() == page.snap_toggle.accessibleName())
        was_checked = page.snap_toggle.isChecked()
        QTest.mouseClick(options, Qt.LeftButton, pos=options.actionGeometry(target).center())
        assert page.snap_toggle.isChecked() != was_checked and not options.isVisible()
        QTest.mouseClick(page.timeline_options_button, Qt.LeftButton)
        target = next(a for a in options.actions() if a.text() == page.snap_toggle.accessibleName())
        assert target.isChecked() == page.snap_toggle.isChecked()
        QTest.mouseClick(options.windowHandle(), Qt.LeftButton, pos=QPoint(-30, -10))
        assert not options.isVisible()
    finally:
        if QApplication.activePopupWidget():
            QApplication.activePopupWidget().close()
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_rich_action_ignores_release_without_press():
    app = QApplication.instance() or QApplication([])
    menu = QMenu()
    calls = []
    action = add_rich(menu, QIcon(), '打开', '执行该操作', lambda: calls.append(True))
    menu.popup(QPoint(40, 40))
    app.processEvents()
    row = action.createdWidgets()[0]
    QTest.mouseRelease(row, Qt.LeftButton)
    assert menu.isVisible() and not calls
    QTest.mouseClick(row, Qt.LeftButton)
    assert not menu.isVisible() and calls == [True]
