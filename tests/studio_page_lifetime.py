"""Opt-in cleanup for legacy suites that own independent Studio windows per test."""
import pytest


@pytest.fixture(autouse=True)
def dispose_test_pages():
    # A failed assertion used to leave the old window's shortcut hooks and
    # workers alive throughout subsequent cases, including at Qt shutdown.
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from shiboken6 import isValid
    from twobyteasr.design.app_events import unlisten
    app = QApplication.instance()
    original = set(app.allWidgets()) if app is not None else set()
    yield
    app = QApplication.instance()
    if app is None:
        return
    for widget in tuple(app.allWidgets()):
        if isinstance(widget, SubtitleStudioPage) and isValid(widget) and widget not in original:
            widget.close_page()
            unlisten(widget)
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
