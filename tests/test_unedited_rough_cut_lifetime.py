"""A background collection must not destroy a never-edited page's undo stack."""
import gc
import threading
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QCoreApplication, QEvent
from tests.test_rough_cut_guard import Page, project_of


def test_empty_standalone_stack_is_released_on_the_gui_thread():
    app = QApplication.instance() or QApplication([])
    destroyed = []

    def observe(*_):
        destroyed.append(threading.get_ident())

    def close_unedited():
        page = Page(project_of("demo-evening"))
        assert page.undo_stack.count() == 0 and page.undo_stack.parent() is None
        page.undo_stack.destroyed.connect(observe, Qt.DirectConnection)
        page.bar.close()
        page.bar.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    close_unedited()
    worker = threading.Thread(target=gc.collect, name="next-analysis")
    worker.start()
    worker.join(4)
    assert not worker.is_alive()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    assert destroyed == [threading.get_ident()]
