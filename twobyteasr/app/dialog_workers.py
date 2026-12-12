"""Keep Qt jobs alive independently of dismissible UI and late result callbacks."""
import atexit
import weakref

from PySide6.QtCore import QEvent, QThread, QTimer, Qt, Slot

_running = set()


class DialogWorker(QThread):
    def __init__(self, owner=None):
        super().__init__()
        self._owner = weakref.ref(owner) if owner is not None else lambda: None
        self._retired = False
        self._callbacks = []
        if owner is not None:
            owner.installEventFilter(self)
            owner.destroyed.connect(self.retire)
            if hasattr(owner, 'finished'):  # QDialog.accept/reject bypass the close event
                owner.finished.connect(self.retire)
        self.finished.connect(self._release, Qt.ConnectionType.QueuedConnection)

    def start(self, *args):
        _running.add(self)
        try:
            super().start(*args)
        except BaseException:
            _running.discard(self)
            raise

    def connect_ui(self, signal, slot):
        def deliver(*args):
            if not self._retired:
                slot(*args)
        self._callbacks.append((signal, deliver))
        signal.connect(deliver, Qt.ConnectionType.QueuedConnection)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Close and watched is self._owner():
            self.retire()
        return False

    @Slot()
    def retire(self):
        if self._retired:
            return
        self._retired = True
        if self.isRunning():
            self.requestInterruption()
            stop = getattr(self, 'stop', None)
            if hasattr(stop, 'set'):
                stop.set()
            cancel = getattr(self, 'cancel', None)
            if callable(cancel):
                cancel()
        self._disconnect_ui()

    def _disconnect_ui(self):
        for signal, callback in self._callbacks:
            signal.disconnect(callback)
        self._callbacks.clear()

    @Slot()
    def _release(self):
        # Qt emits finished just before native thread-local destructors run.
        if not self.wait(0):
            QTimer.singleShot(5, self._release)
            return
        self._disconnect_ui()
        _running.discard(self)


def retire_dialog_workers(owner):
    for worker in tuple(_running):
        if worker._owner() is owner:
            worker.retire()


@atexit.register
def _drain():
    # Event loop already stopped. Never wait inside a widget's close handler.
    for worker in tuple(_running):
        worker.retire()
    for worker in tuple(_running):
        worker.wait()
