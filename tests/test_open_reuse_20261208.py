"""2026-12-08: opening a project in a workbench that was already used.

User report: 「建立时间轴失败：Internal C++ object (PySide6.QtWidgets.QFrame)
already deleted.」 The canvas rulers remembered the frames of the export page
that had borrowed the picture; the page was deleted before the rulers looked
again, and every later open failed while binding the new project.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QFrame, QVBoxLayout, QWidget

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def _project(tmp_path, name):
    project = SubtitleProject(StudioMedia(str(tmp_path / name), name, 6000, 'fixture', 320, 180))
    project.validate()
    return project


def test_rulers_survive_a_deleted_borrower_of_the_picture(app, tmp_path):
    from twobyteasr.studio.canvas_rulers_guides import CanvasRulers
    window = QWidget(); home = QVBoxLayout(window)
    picture = QWidget(); home.addWidget(picture)
    window.resize(400, 300); window.show()
    rulers = CanvasRulers(picture); rulers.bind(_project(tmp_path, 'a.mp4')); app.processEvents()

    borrower = QFrame(window); inner = QFrame(borrower)
    QVBoxLayout(borrower).addWidget(inner); QVBoxLayout(inner).addWidget(picture)
    app.processEvents()
    assert borrower in rulers._owners and inner in rulers._owners

    # The export page hands the picture back and is deleted in the same turn;
    # Qt runs the deferred deletion before the rulers' queued re-sync.
    home.addWidget(picture)
    borrower.hide(); borrower.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    from shiboken6 import isValid
    assert not isValid(borrower)

    rulers._sync_geometry()                              # the queued re-sync
    rulers.bind(_project(tmp_path, 'b.mp4'))             # the next project open
    assert all(isValid(owner) for owner in rulers._owners)
    assert rulers._owners[0] is picture and window in rulers._owners
    window.close()


def test_open_failure_keeps_its_stack_for_the_log_and_the_copy_button(app, monkeypatch):
    """The gate used to keep only str(exc); the failing line could not be found afterwards."""
    from twobyteasr.studio import studio_loading, studio_readiness
    source = open(studio_readiness.__file__, encoding='utf-8').read()
    assert "self.fail(self._failed_stage(), str(exc), detail=detail)" in source
    assert "'STUDIO_OPEN_FAILED', project_path=self.path,\n" in source and 'traceback=detail' in source

    class Label:
        def text(self): return '建立时间轴失败\nInternal C++ object already deleted.'
    view = type('View', (), {'label': Label(), 'error_detail': ''})()
    report = studio_loading.StudioLoadingView.error_report if hasattr(studio_loading, 'StudioLoadingView') else None
    if report is None:
        report = next(getattr(cls, 'error_report') for cls in vars(studio_loading).values()
                      if isinstance(cls, type) and hasattr(cls, 'error_report'))
    assert report(view) == Label().text()
    view.error_detail = 'Traceback (most recent call last):\n  File "x.py", line 85, in _watch_ancestors\n'
    copied = report(view)
    assert copied.startswith(Label().text()) and 'line 85, in _watch_ancestors' in copied


def test_readiness_fail_records_the_stack(app):
    from twobyteasr.studio.studio_readiness import StudioReadiness
    traces, shown = [], []

    class Loading:
        def fail(self, stage, error, detail=''): shown.append((stage, error, detail))

    class Timer:
        def stop(self): pass

    class Video:
        def set_paused(self, _paused): pass

    class Timeline:
        def setUpdatesEnabled(self, _enabled): pass

    class Page:
        video = Video(); timeline = Timeline()
        def _studio_trace(self, name, **fields): traces.append((name, fields))

    gate = StudioReadiness.__new__(StudioReadiness)
    gate.__dict__.update(page=Page(), on_ready=None, generation=3, active=True, ready=False, timer=Timer(),
                         steps=None, profile={}, loading=Loading(), path='x.2byteproj', _recovery_dialog=None)
    try:
        raise RuntimeError('Internal C++ object (PySide6.QtWidgets.QFrame) already deleted.')
    except RuntimeError as exc:
        StudioReadiness.fail(gate, '建立时间轴', str(exc))     # no detail passed: taken from the active exception
    stage, error, detail = shown[0]
    assert stage == '建立时间轴' and 'already deleted' in error
    assert 'Traceback' in detail and 'test_readiness_fail_records_the_stack' in detail
    assert gate.profile['error']['traceback'] == detail and gate.last_error_detail == detail
    name, fields = traces[-1]
    assert name == 'STUDIO_OPEN_FAILED' and fields['traceback'] == detail
