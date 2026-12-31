"""Best-effort diagnostic lines only. Never queue a project write or a live widget."""
import atexit
import queue
import threading

_lines = queue.Queue(maxsize=2048)
_start = threading.Lock()
_running = False
_lost = 0


def _write():
    while True:
        item = _lines.get()
        if isinstance(item, threading.Event):
            item.set()
            continue
        path, text = item
        try:
            with path.open('a', encoding='utf8') as stream:
                stream.write(text)
        except (OSError, UnicodeError):
            pass  # Same failure policy as the former synchronous diagnostics.


def drain(timeout):
    """Exit/test fence only. The editor never waits for diagnostic storage."""
    if not _running:
        return True
    done = threading.Event()
    try:
        _lines.put(done, timeout=timeout/2)
    except queue.Full:
        return False
    return done.wait(timeout/2)


def append(path, text):
    global _running, _lost
    with _start:
        if not _running:
            try:
                threading.Thread(target=_write, name='studio-receipts', daemon=True).start()
            except RuntimeError:
                return
            _running = True
            atexit.register(drain, 2)
        if _lost:
            text = '{"op":"diagnostic_overflow","dropped":%d}\n' % _lost + text
        try:
            _lines.put_nowait((path, text))
        except queue.Full:
            _lost += 1
        else:
            _lost = 0
