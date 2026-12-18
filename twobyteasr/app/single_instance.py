"""Pingable single-instance ownership for the desktop application."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
import os
from pathlib import Path

from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket


def _local_endpoint(name: str) -> str:
    """AppContainer pipes must use LOCAL; ordinary desktop names stay stable."""
    from ..system.windows_ipc import in_app_container
    return 'LOCAL\\'+name if in_app_container() else name


class SingleInstanceGuard(QObject):
    """Own a local endpoint and distinguish a live GUI from a stale endpoint."""

    paths_received = Signal(list)
    browser_received = Signal(dict)
    MAX_MESSAGE = 1024 * 1024

    PING = b"2byteasr-ping\n"
    PONG = b"2byteasr-pong\n"

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = str(name)
        self.endpoint = _local_endpoint(self.name)
        self.server = QLocalServer(self)
        # The container's default DACL includes its restricted SID. Replacing it
        # with a desktop user-only DACL makes CreateNamedPipe fail (AccessDenied).
        if self.endpoint == self.name:
            self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._answer_pending_connections)
        self._owns_endpoint = False
        self._mutex_handle: int | None = None
        self._owner_confirmed = False
        self._last_owner_responded = False
        self._requests = []
        self._seen_requests = {}
        self._browser_receipts = {}
        self._buffers = {}
        self._receiver_ready = False
        self.browser_handler = None

    @classmethod
    def application_name(cls, root: str | Path | None = None) -> str:
        installation = Path(root or Path(__file__).resolve().parents[2])
        try:
            identity = str(installation.resolve()).casefold()
        except (OSError, ValueError):
            identity = str(installation).casefold()
        if os.environ.get('TWOBYTEASR_TEST_ROOT'):
            from ..test_isolation import isolation_root
            identity += '|profile:' + str(isolation_root()).casefold()
        # Verified isolated acceptance runs own an endpoint. They must never
        # forward a test project to another source or frozen GUI instance.
        if os.environ.get('TWOBYTEASR_ACCEPTANCE_DIR'):
            from ..acceptance.studio_acceptance_audit import audit_directory
            output = audit_directory()
            if output is not None:identity += '|acceptance:'+str(output).casefold()
        suffix = hashlib.sha1(identity.encode("utf-8", "replace")).hexdigest()[:12]
        return f"2ByteASR-{suffix}"

    @classmethod
    def wake_existing(cls, root):
        # Blocking QLocalSocket I/O works before QApplication construction.
        endpoint = _local_endpoint(cls.application_name(root))
        return cls._send_payload(endpoint, {"paths": []}, 200, None)

    def acquire(self, *, connect_timeout_ms: int = 250) -> bool:
        self._owner_confirmed = False
        role = str(os.environ.get("TWOBYTEASR_PROCESS_ROLE") or "main-gui")
        if role != "main-gui":
            return False
        if self._owns_endpoint:
            return True
        if os.name == "nt" and not self._acquire_windows_mutex():
            self._last_owner_responded = self._live_owner_responds(
                connect_timeout_ms
            )
            return False
        if os.name != "nt" and self._live_owner_responds(connect_timeout_ms):
            self._owner_confirmed = True
            self._last_owner_responded = True
            return False
        QLocalServer.removeServer(self.endpoint)
        if self.server.listen(self.endpoint):
            self._owns_endpoint = True
            return True
        self._release_windows_mutex()
        return False

    def route_launch(self, paths, browser_request=None):
        """Keep file/browser failures visible; an empty wake has nothing to lose."""
        if self.acquire():
            return "owner"
        activation_only = not paths and browser_request is None
        if browser_request is not None:
            accepted = self.forward_browser(browser_request, timeout_ms=30_000)
        else:
            accepted = self.forward(paths, timeout_ms=1_500 if activation_only else 30_000)
        if accepted:
            return "forwarded"
        # A crashed owner releases the mutex; an alive owner must remain alone.
        if self.acquire():
            return "owner"
        if activation_only and self._owner_confirmed:
            return "duplicate_activation"
        return "failed"

    def release(self) -> None:
        if not self._owns_endpoint:
            return
        self._owns_endpoint = False
        self.server.close()
        QLocalServer.removeServer(self.endpoint)
        self._release_windows_mutex()

    def _acquire_windows_mutex(self) -> bool:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.CreateMutexW(
            None, False, f"Local\\{self.name}-gui-owner"
        )
        if not handle:
            return False
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            self._owner_confirmed = True
            kernel32.CloseHandle(handle)
            return False
        self._mutex_handle = int(handle)
        return True

    def _release_windows_mutex(self) -> None:
        if self._mutex_handle is None or os.name != "nt":
            return
        import ctypes

        handle = self._mutex_handle
        self._mutex_handle = None
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        kernel32.CloseHandle(ctypes.c_void_p(handle))

    def _live_owner_responds(self, timeout_ms: int) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.endpoint)
        if not socket.waitForConnected(max(1, int(timeout_ms))):
            socket.abort()
            return False
        socket.write(self.PING)
        socket.flush()
        socket.waitForBytesWritten(max(1, int(timeout_ms)))
        if not socket.waitForReadyRead(max(1, int(timeout_ms))):
            socket.abort()
            return False
        response = bytes(socket.readAll())
        socket.disconnectFromServer()
        return self.PONG in response

    def enable_receiver(self):
        self._receiver_ready = True
        pending, self._requests = self._requests, []
        for deliver, payload in pending:
            deliver(payload)

    def _deliver_browser(self, request):
        if self.browser_handler is not None:
            return self.browser_handler(request)
        self.browser_received.emit(request)
        return True

    def forward(self, paths, *, timeout_ms=1500, request_id=None):
        return self._send_payload(self.endpoint, {"paths": list(paths)}, timeout_ms, request_id)

    def forward_browser(self, request, *, timeout_ms=1500, request_id=None):
        return self._send_payload(self.endpoint, {"browser": request}, timeout_ms, request_id)

    @staticmethod
    def _send_payload(endpoint, body, timeout_ms, request_id):
        request_id = request_id or uuid.uuid4().hex
        payload = json.dumps({"version": 1, "id": request_id, **body},
                             ensure_ascii=False).encode("utf-8") + b"\n"
        if len(payload) > SingleInstanceGuard.MAX_MESSAGE:
            return False
        socket = QLocalSocket()
        deadline = time.monotonic() + timeout_ms / 1000
        remaining = lambda: max(1, int((deadline - time.monotonic()) * 1000))
        socket.connectToServer(endpoint)
        if not socket.waitForConnected(remaining()):
            socket.abort()
            return False
        if os.name == "nt":
            socket.write(b"OWNER\n")
            socket.flush()
            if socket.bytesAvailable() or socket.waitForReadyRead(remaining()):
                try:
                    owner_pid = int(bytes(socket.readAll()).strip())
                    import ctypes
                    ctypes.windll.user32.AllowSetForegroundWindow(owner_pid)
                except (ValueError, OSError):
                    pass
        socket.write(payload)
        socket.flush()
        response = bytearray()
        while time.monotonic() < deadline:
            if socket.bytesAvailable() or socket.waitForReadyRead(remaining()):
                response.extend(bytes(socket.readAll()))
                if b"\n" in response:
                    break
            else:
                break
        socket.abort()
        try:
            reply = json.loads(response.split(b"\n", 1)[0])
            return reply.get("accepted") is True and reply.get("id") == request_id
        except (ValueError, TypeError):
            return False

    def _answer_pending_connections(self) -> None:
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if socket is None:
                continue
            self._buffers[socket] = bytearray()
            socket.disconnected.connect(lambda current=socket: self._forget_socket(current))
            socket.readyRead.connect(lambda current=socket: self._answer_socket(current))
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(socket.abort)
            timer.start(5000)
            if socket.bytesAvailable():
                self._answer_socket(socket)

    def _forget_socket(self, socket):
        self._buffers.pop(socket, None)
        socket.deleteLater()

    def _answer_socket(self, socket: QLocalSocket) -> None:
        request = self._buffers.setdefault(socket, bytearray())
        request.extend(bytes(socket.readAll()))
        if len(request) > self.MAX_MESSAGE:
            socket.abort()
            return
        if b"\n" not in request:
            return
        line = bytes(request).split(b"\n", 1)[0]
        if line == b"OWNER":
            request.clear()
            socket.write(str(os.getpid()).encode("ascii") + b"\n")
            socket.flush()
            return
        if line + b"\n" == self.PING:
            response = self.PONG
        else:
            try:
                payload = json.loads(line)
                request_id = payload["id"]
                if (payload.get("version") != 1 or not isinstance(request_id, str)
                    or not 1 <= len(request_id) <= 64):
                    raise ValueError("invalid request")
                browser_request = set(payload) == {"version", "id", "browser"}
                receipts = self._seen_requests
                if browser_request:
                    from .browser_link_protocol import NATIVE_LIMIT, REQUEST_MAX_AGE, validate
                    if len(line) > NATIVE_LIMIT + 2048:
                        raise ValueError("browser request too large")
                    body, deliver = validate(payload["browser"]), self._deliver_browser
                    if "request_id" in body:
                        if request_id != body["request_id"]:
                            raise ValueError("inconsistent browser request")
                        receipts = self._browser_receipts
                        now = time.time()
                        while receipts and next(iter(receipts.values())) < now:
                            receipts.pop(next(iter(receipts)))
                        if request_id not in receipts and len(receipts) >= 1024:
                            raise ValueError("browser receipt queue full")
                elif set(payload) == {"version", "id", "paths"}:
                    body, deliver = payload["paths"], self.paths_received.emit
                    if (not isinstance(body, list) or len(body) > 4096
                            or any(not isinstance(p, str) or "\0" in p for p in body)):
                        raise ValueError("invalid paths")
                else:
                    raise ValueError("invalid request fields")
                if request_id not in receipts:
                    if self._receiver_ready:
                        if deliver(body) is False:
                            raise ValueError("desktop queue full")
                    else:
                        limit = 32 if browser_request else 64
                        if len(self._requests) >= limit:
                            raise ValueError("startup queue full")
                        self._requests.append((deliver, body))
                    if receipts is self._browser_receipts:
                        # Receipt lifetimes follow admission order, even when
                        # browser clocks or transport delays differ.
                        receipts[request_id] = now + REQUEST_MAX_AGE + 5
                    else:
                        receipts[request_id] = True
                        if len(receipts) > 1024:
                            receipts.pop(next(iter(receipts)))
                response = json.dumps({"id": request_id, "accepted": True}).encode() + b"\n"
            except (ValueError, KeyError, TypeError, RecursionError):
                response = b'{"accepted":false}\n'
        socket.write(response)
        socket.flush()
        socket.disconnectFromServer()

    @property
    def owns_endpoint(self) -> bool:
        return self._owns_endpoint

    @property
    def last_owner_responded(self) -> bool:
        return self._last_owner_responded


__all__ = ["SingleInstanceGuard"]
