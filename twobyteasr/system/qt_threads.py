"""Workers that live on a ``QThread``."""


def delete_after(thread, worker):
    """Delete ``worker`` in the thread that calls this (the GUI's), once ``thread`` has ended.

    Not ``thread.finished.connect(worker.deleteLater)``. That deletes it in the ending thread, where ``~QObject`` holds a
    lock of Qt's connection table while PySide asks for the GIL; the GUI thread, holding the GIL in the middle of building
    widgets, waits for the same lock as soon as it connects a signal that falls behind it. Both stay there for ever.
    """
    import shiboken6
    from PySide6.QtCore import Qt

    def ended():
        thread.wait()                   # ``finished`` is sent a moment before the thread is gone; gives the GIL away
        if shiboken6.isValid(worker):
            shiboken6.delete(worker)
    thread.finished.connect(ended, Qt.ConnectionType.QueuedConnection)
