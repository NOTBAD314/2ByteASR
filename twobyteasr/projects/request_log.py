"""The list of requests to the native writer, kept for diagnosis (``rust-transactions.jsonl``).

It was written by the window's own thread: the file was opened anew at every edit, which took 0.4 s on a busy disk
(2026-12-26). Now one thread writes all of it, in order; what is still waiting when the program ends is written then.
The same thread does other small work on the disk nobody waits for (``run``): removing old caption files and making the
folder of the next save held the window for 0.3 s as well.
"""
import atexit
import queue
import sys
import threading
import traceback

_waiting = queue.SimpleQueue()
_lock = threading.Lock()
_writer = None


def write(path, line):
    global _writer
    if sys.is_finalizing():         # a project closed by the end of the program: no thread starts any more, and waiting for one never ends
        return _do([(path, line)])
    with _lock:
        if _writer is None or not _writer.is_alive():
            if _writer is None:
                atexit.register(flush)
            _writer = threading.Thread(target=_run, daemon=True, name='studio-request-log')
            _writer.start()
    _waiting.put((path, line))


def run(work):
    """Do this there. A disk that refuses is not reported: only for what can be left undone."""
    write(work, None)


def flush(seconds=2.):
    """Everything given so far is in the file, or the time is up."""
    if _writer is None:
        return True
    written = threading.Event()
    _waiting.put((written, ''))
    return written.wait(seconds)


def _run():
    while True:
        _do(_gathered())            # nothing of the last work is kept while waiting for the next


def _gathered():
    rows = [_waiting.get()]
    while len(rows) < 1000:
        try:
            rows.append(_waiting.get_nowait())
        except queue.Empty:
            break
    return rows


def _do(rows):
    files, asked = {}, []
    for path, line in rows:
        if isinstance(path, threading.Event):
            asked.append(path)
        else:
            files.setdefault(path, []).append(line)
    for path, lines in files.items():
        try:
            if None in lines:
                path()
                continue
            with path.open('a', encoding='utf8') as stream:
                stream.write(''.join(lines))
        except (OSError, RuntimeError):
            pass
        except Exception:           # out of memory while packing a picture: the next work is still done
            traceback.print_exc()
    for event in asked:
        event.set()
