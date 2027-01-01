"""Workers that live on a ``QThread``."""
import atexit
import time


_stopping = set()


def _finish_stopping_threads():
    """Keep Qt alive while already detached workers finish their own shutdown.

    A standalone page may be the last thing in a process. Closing the page is
    bounded, but an audio subprocess can still be unwinding after that wait.
    The queued finished signal will not run again once the GUI loop is gone.
    """
    if not _stopping:
        return
    import shiboken6
    deadline = time.monotonic() + 10.
    for thread in tuple(_stopping):
        if shiboken6.isValid(thread):
            thread.wait(max(0, round((deadline - time.monotonic()) * 1000)))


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


def outlives(thread, owner):
    """Let ``thread``, a child of ``owner``, end in its own time when ``owner`` is deleted first.

    Qt ends the whole program when a QThread that still runs is deleted. Call it when the thread has been told to end: it
    goes back to its owner once it has, or away by itself when there is no owner any more.
    """
    import shiboken6
    from PySide6.QtCore import Qt

    if thread.isFinished():
        return
    thread.setParent(None)
    if not _stopping:
        # Register after PySide's own cleanup, so this runs first at exit.
        atexit.register(_finish_stopping_threads)
    _stopping.add(thread)

    def ended():
        if thread not in _stopping:
            return
        thread.wait()
        _stopping.discard(thread)
        if not _stopping:
            atexit.unregister(_finish_stopping_threads)
        if shiboken6.isValid(owner):
            thread.setParent(owner)
        else:
            thread.deleteLater()
    thread.finished.connect(ended, Qt.ConnectionType.QueuedConnection)
    if thread.isFinished():     # it could have ended while we were connecting
        ended()


def native_action(context, callback):
    """OLE cannot call out from an unreplied, synchronous SendMessage."""
    import sys
    if sys.platform == 'win32':
        import ctypes
        flags = ctypes.windll.user32.InSendMessageEx(None)
        if flags & 1 and not flags & 8:  # ISMEX_SEND, not ISMEX_REPLIED
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, context, callback)
            return
    callback()
