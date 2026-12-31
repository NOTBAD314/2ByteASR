"""Single-owner Rust document transport. Only query results enter the GUI process."""
import json
import os
from pathlib import Path
import subprocess
import threading
import queue
import tempfile
from time import perf_counter

from ..projects.worker_errors import WorkerBusy, WorkerLost


def _transport(proc, requests, replies):
    """Own both blocking pipe endpoints off the Qt thread. One request at a time."""
    try:
        while (request := requests.get()) is not None:
            number, raw = request
            proc.stdin.write(raw + b"\n")
            proc.stdin.flush()
            while True:
                line = proc.stdout.readline()
                if not line:
                    raise EOFError
                started=perf_counter()
                parsed=json.loads(line)
                asked=parsed.get('ask') if isinstance(parsed,dict) else None
                if asked==number or asked is None and parsed.get('ok') is False:    # not even readable as a question
                    break
                if type(asked) is not int or asked>number:
                    raise ValueError(f'the answer to question {number} says it belongs to {asked}')
                # An earlier answer said twice. Taking it for this one would shift every later answer by one.
            replies.put((number,parsed,len(line),(perf_counter()-started)*1e3))
    except (OSError, EOFError, ValueError) as exc:
        replies.put(exc)


def executable():
    custom = os.environ.get('TWOBYTE_DOCUMENT_EXE')
    if custom:
        path = Path(custom)
        if not path.is_absolute():
            raise ValueError('TWOBYTE_DOCUMENT_EXE must point to an absolute executable path')
        return path
    tree = Path(__file__).resolve().parents[2]
    built = tree/'rust-document/target/release/twobyte-document.exe'
    if built.is_file() or tree.parent.name != 'sources':
        return built
    return tree.parents[1]/'artifacts/rust-document-stage4/twobyte-document.exe'


def native_file(path):
    if not path or Path(path).suffix.lower() != '.2byteproj':
        return False
    try:
        with open(path, 'rb') as stream:
            return stream.read(8) == b'2BYTED01'
    except OSError:
        return False


def launch_native_copy(path):
    """Route only native projects from the source build, before creating a Python session."""
    import sys
    if getattr(sys, 'frozen', False) or not native_file(path):
        return False
    from PySide6.QtCore import QProcess
    worker = executable()
    if not worker.is_file():
        raise FileNotFoundError(f'缺少 Rust 工程核心 {worker}')
    launcher = Path(__file__).resolve().parents[2]/'quick_start.py'
    ok, _ = QProcess.startDetached(sys.executable, ['-X','utf8',str(launcher),
                                                    '--rust-document', str(Path(path).absolute())])
    if not ok:
        raise OSError('无法启动 Rust 工程窗口')
    return True


class DocumentClient:
    def __init__(self, path, exe=None):
        self.path = Path(path).resolve(strict=True)
        self._thread = threading.get_ident()
        self.revision = 0
        self.query_epoch = 0
        self._pending = None
        self.errors = tempfile.TemporaryFile()
        try:
            self.proc = subprocess.Popen([str(exe or executable()), str(self.path)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except BaseException:
            self.errors.close()
            raise
        self._requests, self._replies = queue.SimpleQueue(), queue.SimpleQueue()
        self._io = threading.Thread(target=_transport, args=(self.proc,self._requests,self._replies),
                                    daemon=True, name="RustDocumentIO")
        self._io.start()
        self._failed = False
        self._number = self._owed = 0
        try:
            self.info = self.request("info")
            self.saved_revision = self.revision
        except BaseException:
            self.close()
            raise

    def adopt(self):
        """The calling thread owns the document from here on: the one that opened it is done with it."""
        self._thread = threading.get_ident()

    @property
    def lost(self):
        return self._failed or self.proc.stdin.closed or self.proc.poll() is not None

    def _reply(self, seconds):
        """The next answer within ``seconds`` of running time: a machine that slept meanwhile did not use them up."""
        while True:
            step = min(seconds, .5)
            try:
                return self._replies.get(timeout=step)
            except queue.Empty:
                seconds -= step
                if seconds <= 0:
                    raise

    def _still_answering(self):
        """Whether an earlier question is unanswered yet. The worker answers in order."""
        while self._owed:
            try:
                response = self._replies.get_nowait()
            except queue.Empty:
                return True
            if isinstance(response, BaseException):
                self._lose(response)
            if response[0] == self._owed:
                self._owed = 0
        return False

    def _lose(self, reason):
        self._failed = True
        self.errors.seek(max(0, self.errors.seek(0,2)-4096))
        raise WorkerLost(self.errors.read().decode('utf8','replace')[-2000:]
                         or 'Document process closed') from reason

    def request(self, op, *, within=None, **fields):
        """``within`` is for a question the caller can do without: it leaves the worker to finish and raises
        ``WorkerBusy``. Without an answer to anything else nobody knows what was done, and the worker is lost."""
        started=perf_counter()
        if threading.get_ident() != self._thread:
            raise RuntimeError('Document handle used outside its owner thread')
        if self.proc.stdin.closed or self.proc.stdout.closed or self._failed:
            raise WorkerLost('Document is closed')
        if within is not None and self._still_answering():
            raise WorkerBusy('Document is busy')
        self._number += 1
        number = self._number
        data = {"op": op, "ask": number, "revision": self.revision, **fields}
        if op in ('studio_edit','apply_listen_decision'):
            import orjson
            from ..projects.unified_document import encode_writer
            raw = encode_writer(data, orjson.OPT_NON_STR_KEYS)
            # orjson replaces nonfinite floats with null. Reject ambiguous input.
            if b'null' in raw:
                import math
                def check(v):
                    if isinstance(v,float) and not math.isfinite(v):
                        raise ValueError("nonfinite Studio input")
                    if isinstance(v,dict):
                        for item in v.values(): check(item)
                    elif isinstance(v,(list,tuple)):
                        for item in v: check(item)
                check(data)
        else:
            raw = json.dumps(data, ensure_ascii=False, allow_nan=False, default=str).encode()
        encoded=perf_counter()
        self._requests.put((number, raw))
        limit = (within if within is not None else 450 if op=='audit_legacy_nodes' else
                 180 if op in ('audit_legacy','checkout_copy','studio_restore') else
                 60 if op in ('info','legacy','render','save','imported_history') else 10)
        while True:
            try:
                response = self._reply(limit)
            except queue.Empty as exc:
                if within is not None:
                    self._owed = number
                    raise WorkerBusy('Document is busy') from exc
                self._failed = True
                raise WorkerLost('文件核心响应超时，操作结果未确认。请重新打开最后保存的副本。') from exc
            if isinstance(response, BaseException):
                self._lose(response)
            if response[0] == number:
                break                       # an earlier one answers a question nobody waits for any more
        self._owed = 0
        _,response,size,decode=response
        self.transport_stats=dict(request_bytes=len(raw)+1,response_bytes=size,
                                  encode_ms=round((encoded-started)*1000,3),decode_ms=round(decode,3),
                                  roundtrip_ms=round((perf_counter()-started)*1e3,3))
        if not response['ok']:
            raise RuntimeError(response['error'])
        self.revision = response['revision']
        if op in ('studio_bind', 'studio_restore'):
            self.query_epoch += 1
            self._accepted_order = None
        return response['result']

    def _change(self, op, **fields):
        result = self.request(op, **fields)
        if result.get('track_change'):
            self.info = self.request('info')
        else:
            for kind, delta in result.get('count_delta', {}).items():
                self.info['counts'][kind] += delta
            for key in ('can_undo','can_redo','branches'):
                self.info[key] = result[key]
            if 'duration_ms' in result:
                self.info['duration_ms'] = result['duration_ms']
        return result

    def edit(self, **command):
        return self._change('edit', command=command)

    def undo(self):
        return self._change('undo')

    def redo(self, branch=None):
        return self._change('redo', branch=branch)

    def _saved(self, path, result):
        if result.get("checkpoint"):
            return result
        self.path = path
        self.info['native'] = True
        self.saved_revision = result['saved_revision']
        return result

    def save(self, path=None):
        dest = Path(path).absolute() if path else self.path
        return self._saved(dest, self.request('save', path=dest))

    def start_save(self, path=None):
        dest = Path(path).absolute() if path else self.path
        self.request('start_save', path=dest)
        self._pending = dest

    def start_checkpoint(self, path):
        dest = Path(path).absolute()
        self.request('start_save', path=dest, checkpoint=True)
        self._pending = dest

    def start_branch_copy(self, path):
        dest = Path(path).absolute()
        self.request('start_save', path=dest, fork=True)
        self._pending = dest

    def poll_save(self):
        if self._pending is None:
            raise RuntimeError('No pending save')
        try:
            result = self.request('poll_save')
        except Exception:
            self._pending = None
            raise
        if result is not None:
            path, self._pending = self._pending, None
            return self._saved(path, result)
        return None

    def abandon(self):
        """Give up on our own process: it is gone, or does not answer."""
        self._failed = True
        if self.proc.poll() is None:
            self.proc.kill()
        self.close()

    def close(self):
        self._requests.put(None)
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=30)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait(timeout=5)
        self._io.join(timeout=2)
        for stream in (self.proc.stdin, self.proc.stdout, self.errors):
            if not stream.closed:
                try:
                    stream.close()
                except OSError:
                    if self.proc.poll() is None:
                        raise

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def main(args):
    from ..app.settings_profile import configure_gui_settings_profile
    configure_gui_settings_profile()
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from .document_window import DocumentWindow
    app = QApplication.instance() or QApplication([])
    path = args[0] if args else QFileDialog.getOpenFileName(None, "打开工程副本", "", "Studio (*.2byteproj)")[0]
    if not path:
        return 0
    try:
        with DocumentClient(path) as client:
            window = DocumentWindow(client)
            window.show()
            return app.exec()
    except (OSError, RuntimeError) as exc:
        QMessageBox.critical(None, '无法打开工程', str(exc))
        return 1
