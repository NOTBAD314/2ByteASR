"""An open dependency sheet must follow the accepted Studio verdict, not a worker return."""
from types import SimpleNamespace
import time

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio.media_dependencies_ui import DependencyDialog


class Inspector(QObject):
    checked = Signal(object, object, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.count = 0

    def check(self):
        self.count += 1


@pytest.mark.parametrize('verdict', ['available', 'identity_changed'])
def test_open_sheet_follows_a_finished_probe_without_accepting_stale_answers(tmp_path, verdict):
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    path = tmp_path/'already-visible.mov'
    path.write_bytes(b'the other cut')
    source = str(path)
    page.project = project = SubtitleProject(StudioMedia(source, duration_ms=3000))
    project.validate()
    project._media_availability = {source: {'status': 'reconnect_pending', 'reason': '等待素材核对'}}
    page.project_path = str(tmp_path/'test.2byteproj')
    page.undo_stack = QUndoStack(page)
    page.media_pool_panel = SimpleNamespace(refresh=lambda: None)
    controller = page.media_availability = Inspector(page)
    dialog = DependencyDialog(page)
    dialog.show()

    def wait(condition):
        end = time.monotonic()+8
        while not condition() and time.monotonic() < end:
            app.processEvents()
            time.sleep(.004)
        assert condition(), dialog.note.text()

    try:
        wait(lambda: dialog.ready and not dialog.busy)
        assert controller.count == 1 and dialog.verifying
        assert not dialog.offline and '核对中' in dialog.note.text()
        assert not dialog.copy.isEnabled() and not dialog.resume_button.isEnabled()
        # Only the controller may install a result. A stale success alone
        # and a signal from another project must leave copy unavailable.
        controller.checked.emit(project, (), {source: {'status': 'available'}})
        app.processEvents()
        assert dialog.verifying and not dialog.copy.isEnabled()
        project._media_availability[source] = {'status': verdict, 'reason': '原素材不符'}
        controller.checked.emit(object(), (), {})
        app.processEvents()
        assert dialog.verifying and not dialog.copy.isEnabled()
        controller.checked.emit(project, (), {})
        wait(lambda: not dialog.verifying and not dialog.busy)
        assert dialog.copy.isEnabled() == (verdict == 'available')
        assert dialog.resume_button.isEnabled() == (verdict == 'available')
        assert bool(dialog.offline) == (verdict != 'available')
        if verdict != 'available':
            dialog.scope.setCurrentIndex(dialog.scope.findData('report'))
            wait(lambda: not dialog.busy)
            assert dialog.copy.isEnabled()
        assert not page.undo_stack.count()
    finally:
        dialog.close()
        page.close()
        page.deleteLater()
        app.processEvents()
