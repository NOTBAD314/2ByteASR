"""A zoom pass stays cheap on large pages (2026-12-07).

One 150% step on the model workshop page (1,171 widgets) took 300-365 ms.
57 ms were PySide attribute misses (``getattr(widget, "apply_ui_zoom",
None)`` and friends, ~5 us each on a Qt wrapper) and ~2,500 rewrites of
unchanged bookkeeping properties, each sent through the application's Python
event filters. Hooks must still be found wherever they are defined.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from twobyteasr.app import ui_zoom  # noqa: E402

APP = QApplication.instance() or QApplication([])


class _PropertyWrites(QObject):
    def __init__(self):
        super().__init__()
        self.count = 0

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.DynamicPropertyChange:
            name = bytes(event.propertyName()).decode()
            if name.startswith("_uiZoom"):
                self.count += 1
        return False


class _ClassHook(QLabel):
    def __init__(self):
        super().__init__("class hook")
        self.seen = []

    def apply_ui_zoom(self, factor):
        self.seen.append(factor)


def _tree(monkeypatch):
    monkeypatch.setitem(ui_zoom._state, "percent", 150)
    monkeypatch.setitem(ui_zoom._state, "touched", True)
    root = QWidget()
    layout = QVBoxLayout(root)
    layout.setContentsMargins(8, 8, 8, 8)
    for index in range(40):
        button = QPushButton(f"b{index}")
        button.setStyleSheet("QPushButton { padding: 4px 10px; font-size: 13px; }")
        button.setFixedHeight(28)
        layout.addWidget(button)
    return root


def test_a_repeated_pass_at_the_same_zoom_writes_no_bookkeeping(monkeypatch):
    root = _tree(monkeypatch)
    writes = _PropertyWrites()
    APP.installEventFilter(writes)
    try:
        ui_zoom.apply_to(root, 1.5)
        first = writes.count
        writes.count = 0
        ui_zoom.apply_to(root, 1.5)
        assert first > 0
        assert writes.count == 0
        button = root.findChildren(QPushButton)[0]
        assert button.height() == 42 and "padding: 6px 15px" in button.styleSheet()
        ui_zoom.apply_to(root, 1.0)
        assert button.maximumHeight() == 28 and "padding: 4px 10px" in button.styleSheet()
    finally:
        APP.removeEventFilter(writes)


def test_hooks_are_found_on_the_class_and_on_one_instance(monkeypatch):
    root = _tree(monkeypatch)
    by_class = _ClassHook()
    by_instance = QLabel("instance hook")
    seen = []
    by_instance.apply_ui_zoom = seen.append
    scoped = QWidget()
    scoped.ui_zoom_factor = lambda factor: 2.0
    inner = QLabel("scoped")
    inner.apply_ui_zoom = seen.append
    QVBoxLayout(scoped).addWidget(inner)
    for widget in (by_class, by_instance, scoped):
        root.layout().addWidget(widget)
    ui_zoom.apply_to(root, 1.5)
    assert by_class.seen == [1.5]
    assert sorted(seen) == [1.5, 2.0]
    assert ui_zoom.effective_factor(inner) == 2.0
    # A hook removed from one widget is not remembered for its class.
    del by_instance.apply_ui_zoom
    ui_zoom.apply_to(root, 1.0)
    assert sorted(seen) == [1.5, 2.0, 2.0]


def test_window_theme_sheets_are_left_to_the_theme_manager(monkeypatch):
    root = _tree(monkeypatch)
    sheet = "QWidget { padding: 4px; }"
    root.setStyleSheet(sheet)
    root._theme_root_sheet = sheet
    ui_zoom.apply_to(root, 1.5)
    assert root.styleSheet() == sheet
    del root._theme_root_sheet
    ui_zoom.apply_to(root, 1.5)
    assert root.styleSheet() == "QWidget { padding: 6px; }"
