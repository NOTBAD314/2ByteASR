"""Start the puppet engine of the downloaded core pack and talk to it (protocol 4, ``puppet/README.md``).

The engine is ``<the app's Node> --preserve-symlinks --preserve-symlinks-main <install folder>/engine/index.ts``
from ``puppet-core-pack`` (the flags keep Node from resolving the real path of a model folder on a network share): one
JSON object per line on its stdin, one reply per line on its stdout, and after the reply to a
``render`` exactly ``bytes`` raw bytes of frame; its stderr goes to a temporary file that is quoted
when the engine dies. ``start`` refuses before any process exists when the pack is not installed, is
out of date, its entry file is not the registered one, or the app's Node is missing; it then says
hello and refuses an engine that speaks another protocol.

``call`` is for ops whose reply is a line only and refuses ``render``; ``call_frame`` reads the reply
and the frame after it, so no frame byte is ever left to be taken for the next reply (a plain call
whose reply announces ``bytes`` ends the engine as a protocol error). One reader thread per engine,
``puppet-engine-reader-<pid>``, moves stdout into a buffer as it arrives; the calling thread waits on
it against the call's deadline without polling. Once the reply has said how many bytes its frame has,
the caller gives the reader a buffer of exactly that size: the reader reads the rest of the frame
straight into it, however many pieces the pipe hands over, and wakes the caller once it is whole. A
request up to the pipe's buffer (4096 bytes on
Windows, 512 elsewhere) is written directly: every earlier request has been answered, so the engine
has read it and the pipe is empty. A larger one is written by a short-lived thread,
``puppet-engine-writer-<pid>``, within the same deadline, so an engine that stops reading its input
cannot hold the caller. Every way out of a started engine ends its process and joins both threads:
a timeout, a reply that cannot be read, an engine that has exited, and ``close``, which closes stdin,
gives the engine two seconds to leave and then ends it. On Windows the process also sits in a job
object that ends it if this program dies first.

No Qt, and nothing runs until ``start`` is called. Call it off the GUI thread.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from ..i18n import tr
from ..local_models import optional_components
from ..runtime_paths import detect_install_root

CORE = 'puppet-core-pack'
PROTOCOL = 4

_CLOSE_GRACE = 2.0
_EXIT_WAIT = 1.0       # an engine whose stdout ended is given this long to report its exit code
_JOIN_WAIT = 5.0       # a reader or writer thread of an ended engine is given this long to finish
_CHUNK = 1 << 16       # one read from stdout into the buffer (a frame is read into its own buffer)
_LINE_LIMIT = 64 << 20  # this much without a line end is not a reply
_FRAME_LIMIT = 256 << 20  # the most bytes a frame may announce (8K UHD BGRA is about 127 MiB)
_BUFFER_LIMIT = _LINE_LIMIT + _FRAME_LIMIT + _CHUNK  # the reader waits while this much is unread
_DIRECT_WRITE = 4096 if os.name == 'nt' else 512  # fits an empty pipe: written without a thread
_FRAME_OPS = frozenset({'render', 'videoUV'})
_STDERR_TAIL = 2000


class EngineUnavailable(RuntimeError):
    """Why the engine cannot be used, by ``code``; for 'remote' also the engine's own code and message, and in
    ``remote_detail`` the error's other fields (``need_poses`` names ``from``), empty when it has none."""

    CODES = frozenset({'not_installed', 'outdated', 'entry_tampered', 'node_missing', 'start_failed',
                       'protocol_mismatch', 'timeout', 'crashed', 'remote'})

    def __init__(self, code: str, message: str, *, remote_code: str = '', remote_message: str = '',
                 remote_detail: dict | None = None):
        if code not in self.CODES:
            raise ValueError(f'unknown EngineUnavailable code: {code!r}')
        super().__init__(message)
        self.code = code
        self.remote_code = remote_code
        self.remote_message = remote_message
        self.remote_detail = dict(remote_detail or {})


def node_binary() -> Path | None:
    """The app's own Node, or None when it is absent or too small to be one.

    ``system/processes.renderer_node_command`` looks beside the renderer folder
    (``<install>/renderer/..``) and then in the install root; both are ``<install>/tools/node``,
    found here without loading anything of the renderer.
    """
    node = detect_install_root() / 'tools' / 'node' / ('node.exe' if os.name == 'nt' else 'node')
    try:
        return node if node.is_file() and node.stat().st_size >= 1024 else None
    except OSError:
        return None


def start(*, timeout: float = 10.0) -> Engine:
    """A running engine that has answered hello with protocol ``PROTOCOL`` within ``timeout`` seconds."""
    try:
        state = optional_components.status(CORE)
    except (ValueError, optional_components.ComponentError) as exc:
        raise EngineUnavailable('not_installed', tr('木偶动画核心包的登记读不出来：{reason}', reason=str(exc))) from exc
    if state in ('unavailable', 'missing', 'partial'):
        raise EngineUnavailable('not_installed', tr('木偶动画核心包还没有下载完成'))
    if state == 'outdated':
        raise EngineUnavailable('outdated', tr('木偶动画核心包有新版本，要先更新'))
    entry = optional_components.entry_path(CORE)
    if entry is None:
        raise EngineUnavailable('entry_tampered', tr('木偶动画核心包的文件和登记的不一样，请重新下载'))
    node = node_binary()
    if node is None:
        raise EngineUnavailable('node_missing', tr('程序自带的 Node 运行环境缺失或损坏，请修复安装后再试'))
    engine = Engine._launch(node, entry, optional_components.install_dir(CORE))
    try:
        info = engine.call('hello', timeout=timeout)
        found = info.get('protocol')
        if not isinstance(found, int) or isinstance(found, bool) or found != PROTOCOL:
            raise EngineUnavailable('protocol_mismatch', tr('引擎用的是第 {found} 版协议，这一版程序要第 {wanted} 版',
                                                            found=found, wanted=PROTOCOL))
    except BaseException:
        engine._end()
        raise
    engine._info = info
    return engine


class Engine:
    """One running engine, used from one thread at a time; ``with start() as engine:`` closes it."""

    def __init__(self, process, errors):
        self._process = process                        # system.processes' instrumented Popen
        self._raw = getattr(process, '_process', process)
        self._errors = errors
        self._last_id = 0
        self._info: dict = {}
        self._ended = False
        self._closed = False
        self._last_words = ''
        self._timing = (0.0, 0.0)
        # Shared with the reader thread, under _ready: what has arrived and not been taken, the frame a
        # caller waits for and how much of it has arrived, and whether stdout has ended.
        self._ready = threading.Condition()
        self._buffer = bytearray()
        self._frame: memoryview | None = None
        self._filled = 0
        self._eof = False
        self._stopping = False
        self._writer: threading.Thread | None = None
        self._reader = threading.Thread(target=self._read_stdout, name=f'puppet-engine-reader-{self._raw.pid}',
                                        daemon=True)
        self._reader.start()

    @classmethod
    def _launch(cls, node: Path, entry: Path, folder: Path) -> Engine:
        from ..system.processes import popen_hidden_subprocess, sanitized_child_environment
        environment = sanitized_child_environment()
        for name in ('NODE_OPTIONS', 'NODE_PATH', 'ELECTRON_RUN_AS_NODE'):
            environment.pop(name, None)                # nothing from outside loads code into the engine
        errors = tempfile.TemporaryFile()
        # Node resolves the real path of the entry and of what it imports unless told not to; on a
        # network share that readlink can fail with EINVAL, so the paths are used as given.
        command = [str(node), '--preserve-symlinks', '--preserve-symlinks-main', str(entry)]
        try:
            process = popen_hidden_subprocess(
                command, purpose='puppet engine', own_process_tree=True, cwd=str(folder),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, bufsize=0, env=environment)
        except (OSError, ValueError) as exc:
            errors.close()
            raise EngineUnavailable('start_failed', tr('引擎进程没有启动：{reason}', reason=str(exc))) from exc
        return cls(process, errors)

    @property
    def info(self) -> dict:
        """What the engine said to hello: ``engine`` (its version), ``protocol``, ``formats``."""
        return dict(self._info)

    @property
    def pid(self) -> int:
        return self._raw.pid

    @property
    def last_timing(self) -> tuple[float, float]:
        """Seconds of the last answered call: request written to reply line read, then reply line to
        the frame's last byte (0 for a call without a frame)."""
        return self._timing

    def call(self, op: str, *, timeout: float = 5.0, **params) -> dict:
        """Send one request and wait up to ``timeout`` seconds for its reply's ``result``.

        Ops answered with a frame (``render``) are refused with ValueError before anything is sent:
        use ``call_frame``.
        """
        if op in _FRAME_OPS:
            raise ValueError(f'{op!r} is answered with a frame: use call_frame')
        result, _deadline, written = self._request(op, timeout, params)
        if 'bytes' in result:                          # a frame follows that nobody would read
            self._end()
            raise EngineUnavailable('protocol_mismatch', tr('引擎的回复不是这一版程序能读的格式'))
        self._timing = (time.perf_counter() - written, 0.0)
        return result

    def call_frame(self, op: str, *, timeout: float = 5.0, **params) -> tuple[dict, bytearray]:
        """Send one request whose reply is followed by a frame; within ``timeout`` seconds in all,
        return the reply's ``result`` and exactly the ``bytes`` it announces (0 to 256 MiB), in a
        bytearray of its own that nothing here writes to once it is returned. The reader thread may still
        hold a view of it until its next read begins, so resizing it at once can raise ``BufferError``;
        reading it and views of it (``engine_renderer`` hands out a read-only array over it) are safe.

        A reply without a sane ``bytes``, a frame cut short and a timeout part-way all end the engine.
        """
        result, deadline, written = self._request(op, timeout, params)
        size = result.get('bytes')
        if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= _FRAME_LIMIT:
            self._end()
            raise EngineUnavailable('protocol_mismatch', tr('引擎的回复不是这一版程序能读的格式'))
        replied = time.perf_counter()
        frame = self._read_exact(size, deadline, timeout)
        done = time.perf_counter()
        self._timing = (replied - written, done - replied)
        return result, frame

    def close(self) -> None:
        """Close stdin, give the engine two seconds to leave, then end it; harmless when already ended."""
        if self._ended:
            return
        self._closed = True
        try:
            self._raw.stdin.close()
        except OSError:
            pass
        try:
            self._process.wait(timeout=_CLOSE_GRACE)
        except subprocess.TimeoutExpired:
            pass
        self._end()

    def __enter__(self) -> Engine:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ---------------------------------------------------------------- one request

    def _request(self, op: str, timeout: float, params: dict) -> tuple[dict, float, float]:
        """Write the request and read its reply line: (result, the call's deadline, when it was written)."""
        if self._ended or self._process.poll() is not None:
            raise self._gone()
        self._last_id += 1
        request_id = self._last_id
        line = json.dumps({**params, 'id': request_id, 'op': op}, ensure_ascii=False, separators=(',', ':'),
                          allow_nan=False) + '\n'
        deadline = time.monotonic() + max(0.0, float(timeout))
        self._write(line.encode('utf-8'), deadline, timeout)
        written = time.perf_counter()
        while True:
            text = self._read_line(deadline, timeout)
            if text.strip():
                break
        try:
            reply = json.loads(text.decode('utf-8'))
        except ValueError:
            reply = None
        if not isinstance(reply, dict) or reply.get('id') != request_id or not isinstance(reply.get('ok'), bool):
            self._end()
            raise EngineUnavailable('protocol_mismatch', tr('引擎的回复不是这一版程序能读的格式'))
        if reply['ok']:
            result = reply.get('result')
            if not isinstance(result, dict):
                self._end()
                raise EngineUnavailable('protocol_mismatch', tr('引擎的回复不是这一版程序能读的格式'))
            return result, deadline, written
        error = reply.get('error') if isinstance(reply.get('error'), dict) else {}
        code, message = str(error.get('code') or ''), str(error.get('message') or '')
        detail = {key: value for key, value in error.items() if key not in ('code', 'message')}
        raise EngineUnavailable('remote', tr('引擎报告错误 {code}：{message}', code=code, message=message),
                                remote_code=code, remote_message=message, remote_detail=detail)

    def _timed_out(self, timeout: float) -> EngineUnavailable:
        self._end()
        return EngineUnavailable('timeout', tr('引擎 {seconds} 秒内没有回应', seconds=f'{float(timeout):g}'))

    # ---------------------------------------------------------------- writing

    def _write(self, data: bytes, deadline: float, timeout: float) -> None:
        if len(data) <= _DIRECT_WRITE:
            try:
                self._write_all(data)
            except (OSError, ValueError):
                raise self._gone() from None
            return
        failure: list[BaseException] = []

        def write() -> None:
            try:
                self._write_all(data)
            except (OSError, ValueError) as exc:     # the engine has gone, or _end closed the pipe
                failure.append(exc)
        self._writer = threading.Thread(target=write, name=f'puppet-engine-writer-{self._raw.pid}', daemon=True)
        self._writer.start()
        self._writer.join(max(0.0, deadline - time.monotonic()))
        if self._writer.is_alive():
            raise self._timed_out(timeout)             # _end ends the process, which ends the write
        self._writer = None
        if failure:
            raise self._gone()

    def _write_all(self, data: bytes) -> None:
        pending = memoryview(data)
        while pending:
            written = self._raw.stdin.write(pending)
            if not written:
                raise BrokenPipeError('the engine accepts no more input')
            pending = pending[written:]

    # ---------------------------------------------------------------- reading

    def _read_stdout(self) -> None:
        """The reader thread: stdout into the buffer until it ends (or the engine is ended); while a caller
        waits for a frame, straight into what is still missing of that frame's buffer (a read may hand over
        less than asked for: it reads again for the rest)."""
        stream = self._raw.stdout
        scratch = memoryview(bytearray(_CHUNK))
        try:
            while True:
                with self._ready:
                    while self._frame is None and len(self._buffer) >= _BUFFER_LIMIT and not self._stopping:
                        self._ready.wait()             # nobody is taking it: stop reading until they do
                    if self._stopping:
                        return
                    frame = self._frame
                    into = scratch if frame is None else frame[self._filled:]
                count = stream.readinto(into)
                del into
                if not count:
                    return
                with self._ready:
                    if frame is None:
                        self._arrived(scratch[:count])
                    elif frame is self._frame:         # not let go of by _end meanwhile
                        self._filled += count
                        if self._filled == len(frame):
                            self._frame = None         # whole: what comes next is the next reply
                            self._ready.notify_all()
        except (OSError, ValueError):
            return
        finally:
            with self._ready:
                self._eof = True
                self._ready.notify_all()

    def _arrived(self, data: memoryview) -> None:
        """Bytes read into the scratch buffer, with _ready held. A caller may have started waiting for a frame
        during that read (its buffer then holds everything that had arrived before): they go on there."""
        frame = self._frame
        if frame is not None:
            taken = min(len(data), len(frame) - self._filled)
            frame[self._filled:self._filled + taken] = data[:taken]
            self._filled += taken
            data = data[taken:]
            if self._filled == len(frame):
                self._frame = None
                self._ready.notify_all()
            if not data:
                return
        self._buffer += data
        self._ready.notify_all()

    def _read_line(self, deadline: float, timeout: float) -> bytes:
        searched = 0
        with self._ready:
            while True:
                end = self._buffer.find(b'\n', searched)
                if end >= 0:
                    line = bytes(self._buffer[:end])
                    del self._buffer[:end + 1]
                    self._ready.notify_all()
                    return line
                searched = len(self._buffer)
                if searched > _LINE_LIMIT:
                    outcome = 'too_long'
                    break
                if self._eof:
                    outcome = 'gone'
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    outcome = 'timeout'
                    break
                self._ready.wait(remaining)
        # _end joins the reader, which needs the lock: act on the outcome only after releasing it.
        if outcome == 'too_long':
            self._end()
            raise EngineUnavailable('protocol_mismatch', tr('引擎的回复不是这一版程序能读的格式'))
        if outcome == 'gone':
            raise self._gone()
        raise self._timed_out(timeout)

    def _read_exact(self, size: int, deadline: float, timeout: float) -> bytearray:
        """``size`` bytes: what has arrived already, then the rest read by the reader into the same buffer."""
        frame = bytearray(size)
        view = memoryview(frame)
        outcome = None
        with self._ready:
            have = min(len(self._buffer), size)
            if have:
                with memoryview(self._buffer) as arrived:
                    view[:have] = arrived[:have]
                del self._buffer[:have]
            if have == size:
                self._ready.notify_all()               # the reader may wait for room in the buffer
            else:
                # The buffer is empty now: the rest goes to the frame; the reader lets go of it once it is whole.
                self._frame, self._filled = view, have
                while self._filled < size:
                    if self._eof:
                        outcome = 'gone'
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        outcome = 'timeout'
                        break
                    self._ready.wait(remaining)
                if outcome is None:
                    self._frame = None
        # On the way out _end lets go of the frame once the reader, which may still be reading into it, ended.
        if outcome == 'gone':
            raise self._gone()
        if outcome == 'timeout':
            raise self._timed_out(timeout)
        return frame

    # ---------------------------------------------------------------- ending

    def _gone(self) -> EngineUnavailable:
        """The engine has exited (or was closed): end what is left and say so."""
        if self._closed:
            self._end()
            return EngineUnavailable('crashed', tr('引擎已经关闭'))
        if not self._ended:
            try:
                self._process.wait(timeout=_EXIT_WAIT)
            except subprocess.TimeoutExpired:
                pass
        code = self._process.poll()
        self._end()
        if self._last_words:
            return EngineUnavailable('crashed', tr('引擎进程已经退出（退出码 {code}）：{detail}',
                                                   code=code, detail=self._last_words[-500:]))
        return EngineUnavailable('crashed', tr('引擎进程已经退出（退出码 {code}）', code=code))

    def _end(self) -> None:
        """End the process (on Windows with its job), join the reader and writer, keep stderr's tail,
        release the pipes; idempotent."""
        if self._ended:
            return
        self._ended = True
        from ..system.processes import stop_process_tree
        job = getattr(self._raw, '_request_job', None)
        try:
            if job is not None:
                job.close(timeout=3)
            elif self._process.poll() is None:
                stop_process_tree(self._process)
        except (OSError, TimeoutError, subprocess.TimeoutExpired):
            if self._process.poll() is None:
                self._raw.kill()
        try:
            self._process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        # With the process gone a pending write fails and stdout ends, so both threads finish. A
        # stream is closed only once no thread can still be inside it.
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.join(_JOIN_WAIT)
        if writer is None or not writer.is_alive():
            try:
                self._raw.stdin.close()
            except OSError:
                pass
        with self._ready:
            self._stopping = True
            self._ready.notify_all()
        if self._reader is not threading.current_thread():
            self._reader.join(_JOIN_WAIT)
        if not self._reader.is_alive():
            try:
                self._raw.stdout.close()
            except OSError:
                pass
        with self._ready:
            self._buffer = bytearray()
            self._frame = None
        try:
            self._errors.seek(0, os.SEEK_END)
            self._errors.seek(max(0, self._errors.tell() - _STDERR_TAIL))
            self._last_words = self._errors.read().decode('utf-8', 'replace').strip()
        except (OSError, ValueError):
            self._last_words = ''
        finally:
            self._errors.close()
