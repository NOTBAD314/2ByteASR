"""Return collected standalone controls to their original GUI event loop.

A finalizer can run inside Python import or in the analysis thread while
the GUI dispatches native events. It may enqueue a reference, but must
not enter Qt, import modules, or schedule a Qt timer from that thread.
"""
import gc
from collections import deque
from threading import get_ident
from weakref import ref

from PySide6.QtCore import QCoreApplication, QEvent, QThread
from shiboken6 import delete, isValid, ownedByPython


_pending = deque()
_closed = set()


def panel_closed(panel):
    # A close can precede DeferredDelete. Never extend a closed widget's life.
    _closed.add(ref(panel, _closed.discard))

_gui = None
_retired = False


def panel_destroyed(*_):
    global _retired
    _retired = True


def collect_retired():
    """After a Qt tree dies, clear its Python cycles before starting the next reader."""
    global _retired
    if get_ident() != _gui:
        return
    # Deliver only deletion already requested by this panel's owner. A
    # hidden/reusable panel without a posted delete stays fully operational.
    while _closed:
        panel = _closed.pop()()
        if panel is not None and isValid(panel):
            QCoreApplication.sendPostedEvents(panel, QEvent.Type.DeferredDelete)
        del panel
    if not _retired:
        return
    _retired = False
    gc.collect()
    _drain()



def install():
    global _gui
    app = QCoreApplication.instance()
    if app is None or QThread.currentThread() != app.thread():
        return
    if not getattr(app, '_rough_retirement', False):
        dispatcher = app.eventDispatcher()
        dispatcher.awake.connect(_drain)
        dispatcher.aboutToBlock.connect(_drain)
        app.aboutToQuit.connect(_drain)
        app._rough_retirement = True
    _gui = get_ident()


def retire(widget):
    if get_ident() != _gui:
        _pending.append(widget)
    elif isValid(widget) and ownedByPython(widget):
        delete(widget)


def _drain():
    if get_ident() != _gui:
        return
    while _pending:
        retire(_pending.popleft())
