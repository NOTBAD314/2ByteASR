"""Closing is not a request to destroy reusable bars."""
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid
from twobyteasr.studio.rough_cut_lifetime import collect_retired
from tests.test_rough_cut_guard import Page, project_of


def test_only_owner_requested_closed_panel_is_disposed():
    app = QApplication.instance() or QApplication([])
    closed, kept, other = [Page(project_of("demo-evening")) for _ in range(3)]
    closed.bar.close()
    closed.bar.deleteLater()
    kept.bar.close()
    other.bar.deleteLater()
    collect_retired()
    assert not isValid(closed.bar)
    assert isValid(kept.bar) and isValid(other.bar)
    kept.bar.show()
    assert kept.bar.isVisible()
    kept.bar.close()
    kept.bar.deleteLater()
    collect_retired()
    assert not isValid(kept.bar) and isValid(other.bar)
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(other.bar, QEvent.Type.DeferredDelete)
    assert not isValid(other.bar)
