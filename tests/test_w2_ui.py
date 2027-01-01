"""W2 interaction costs, fresh children and visibility transitions."""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QStackedWidget, QWidget

from twobyteasr.app import ui_zoom
from twobyteasr.design import theme_manager


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_zoom_detects_equal_count_replacement_in_nested_container(app, monkeypatch):
    monkeypatch.setitem(ui_zoom._state, 'percent', 150)
    monkeypatch.setitem(ui_zoom._state, 'touched', True)
    root = QWidget()
    container = QWidget(root)
    old = QWidget(container)
    old.setFixedHeight(24)
    assert ui_zoom.apply_to_changed(root) > 0 and old.height() == 36
    assert ui_zoom.apply_to_changed(root) == 0
    old.setParent(None)
    new = QWidget(container)
    new.setFixedHeight(22)
    assert ui_zoom.apply_to_changed(root) > 0 and new.height() == 33
    assert ui_zoom.apply_to_changed(root) == 0
    root.deleteLater()
    old.deleteLater()


def test_hidden_page_skips_both_directions_and_applies_last_zoom_on_show(app, monkeypatch):
    monkeypatch.setitem(ui_zoom._state, 'percent', 120)
    monkeypatch.setitem(ui_zoom._state, 'touched', True)
    stack = QStackedWidget()
    stack.addWidget(QWidget())
    page = QWidget()
    stack.addWidget(page)
    child = QLabel('late', page)
    child.setFixedHeight(20)
    calls = []
    child.apply_ui_zoom = calls.append
    stack.show()
    app.processEvents()
    try:
        calls.clear()
        for percent in (150, 110, 130):
            monkeypatch.setitem(ui_zoom._state, 'percent', percent)
            ui_zoom.apply_to(stack, percent/100, defer_pages=True)
        assert calls == []
        stack.setCurrentWidget(page)
        app.processEvents()
        assert calls == [1.3] and child.height() == 26
    finally:
        stack.close()
        stack.deleteLater()


def test_registered_palette_and_hidden_latest_only(app, monkeypatch):
    class Target(QWidget):
        def refresh_theme_palette(self):
            calls.append((self, theme_manager.theme_key()))

    calls = []
    theme_manager.apply_theme('plum')
    stack = QStackedWidget()
    shown = Target()
    hidden = Target()
    stack.addWidget(shown)
    stack.addWidget(hidden)
    stack.show()
    app.processEvents()
    try:
        calls.clear()
        monkeypatch.setattr(app, 'allWidgets', lambda: pytest.fail('global theme traversal'))
        theme_manager.apply_theme('warm')
        theme_manager.apply_theme('grape')
        assert calls == [(shown, 'warm'), (shown, 'grape')]
        stack.setCurrentWidget(hidden)
        app.processEvents()
        assert calls[-1] == (hidden, 'grape')
        stack.setCurrentWidget(shown)
        stack.setCurrentWidget(hidden)
        assert calls.count((hidden, 'grape')) == 1
        stack.removeWidget(shown)
        shown.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        theme_manager.apply_theme('slate')
        assert calls[-1] == (hidden, 'slate')
    finally:
        stack.close()
        stack.deleteLater()


def test_header_breath_timer_stops_and_resumes(app, monkeypatch):
    from twobyteasr.app.ask_bunny_button import AskBunnyButton

    host = QWidget()
    button = AskBunnyButton('问问兔白', host)
    active = [True]
    monkeypatch.setattr(host, 'isActiveWindow', lambda: active[0])
    host.show()
    app.processEvents()
    try:
        assert button._breath.isActive()
        button._phase = .5
        active[0] = False
        QCoreApplication.sendEvent(button, QEvent(QEvent.WindowDeactivate))
        assert not button._breath.isActive() and button._phase == 0
        active[0] = True
        QCoreApplication.sendEvent(button, QEvent(QEvent.WindowActivate))
        assert button._breath.isActive()
        host.hide()
        assert not button._breath.isActive()
    finally:
        host.close()
        host.deleteLater()


def test_execution_poll_requires_visible_and_expanded(app):
    from twobyteasr.app.execution_process_view import ExecutionProcessView

    calls = []
    view = ExecutionProcessView(lambda: calls.append(1) or [dict(seq=len(calls), payload='ok')])
    try:
        view.toggle.setChecked(False)
        view.show()
        assert not view.timer.isActive()
        view.toggle.setChecked(True)
        assert view.timer.isActive() and calls
        view.hide()
        assert not view.timer.isActive()
        count = len(calls)
        QTest.qWait(280)
        assert len(calls) == count
        view.show()
        assert view.timer.isActive() and len(calls) > count
        view.toggle.setChecked(False)
        assert not view.timer.isActive()
    finally:
        view.close()
        view.deleteLater()


def test_task_panel_pauses_both_timers_and_catches_up(app):
    from twobyteasr.studio.studio_task_panel import SubtitleTaskPanel
    from twobyteasr.studio.studio_task_progress import SubtitleTask

    panel = SubtitleTaskPanel()
    task = SubtitleTask('AI 断句', ('a',))
    panel.add_task(task)
    try:
        assert not panel._timer.isActive()
        panel.show()
        assert panel._timer.isActive() and panel._spinner.isActive()
        panel.hide()
        assert not panel._timer.isActive() and not panel._spinner.isActive()
        task.finish()
        panel.show()
        assert panel._timer.isActive() and not panel._spinner.isActive()
        assert panel.cancel_button.text() == '已结束'
    finally:
        panel.close()
        panel.deleteLater()


def test_never_shown_target_catches_switch_before_its_first_polish(app):
    class Target(QWidget):
        def refresh_theme_palette(self):
            calls.append(theme_manager.theme_key())

    calls = []
    theme_manager.apply_theme('warm')
    target = Target()
    theme_manager.apply_theme('grape')
    assert not calls
    try:
        target.show()
        app.processEvents()
        assert calls == ['grape']
    finally:
        target.close()
        target.deleteLater()


def test_async_retheme_scales_sheet_after_inline_callback(app, monkeypatch):
    class Target(QWidget):
        def refresh_theme_palette(self):
            self.label.setStyleSheet('padding: 8px')

    monkeypatch.setitem(ui_zoom._state, 'percent', 150)
    monkeypatch.setitem(ui_zoom._state, 'touched', True)
    theme_manager.apply_theme('grape')
    target = Target()
    target.label = QLabel('replaced style', target)
    target.show()
    app.processEvents()
    try:
        theme_manager.request_theme('warm', app)
        for _ in range(100):
            QTest.qWait(3)
            if app._applied_theme_key == 'warm' and not app._theme_update_pending:
                break
        assert app._applied_theme_key == 'warm' and not app._theme_update_pending
        assert 'padding: 12px' in target.label.styleSheet()
    finally:
        target.close()
        target.deleteLater()
