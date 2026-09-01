"""Pingable single-instance ownership for the desktop application."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class SingleInstanceGuard(QObject):
    """Own a local endpoint and distinguish a live GUI from a stale endpoint."""

    PING = b"2byteasr-ping\n"
    PONG = b"2byteasr-pong\n"

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = str(name)
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._answer_pending_connections)
        self._owns_endpoint = False
        self._mutex_handle: int | None = None
        self._last_owner_responded = False

    @classmethod
    def application_name(cls, root: str | Path | None = None) -> str:
        installation = Path(root or Path(__file__).resolve().parents[1])
        try:
            identity = str(installation.resolve()).casefold()
        except (OSError, ValueError):
            identity = str(installation).casefold()
        suffix = hashlib.sha1(identity.encode("utf-8", "replace")).hexdigest()[:12]
        return f"2ByteASR-{suffix}"

    def acquire(self, *, connect_timeout_ms: int = 250) -> bool:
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
            self._last_owner_responded = True
            return False
        QLocalServer.removeServer(self.name)
        if self.server.listen(self.name):
            self._owns_endpoint = True
            return True
        self._release_windows_mutex()
        return False

    def release(self) -> None:
        if not self._owns_endpoint:
            return
        self._owns_endpoint = False
        self.server.close()
        QLocalServer.removeServer(self.name)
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
        socket.connectToServer(self.name)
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

    def _answer_pending_connections(self) -> None:
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if socket is None:
                continue
            socket.readyRead.connect(lambda current=socket: self._answer_socket(current))
            if socket.bytesAvailable():
                self._answer_socket(socket)

    def _answer_socket(self, socket: QLocalSocket) -> None:
        request = bytes(socket.readAll())
        if self.PING in request:
            socket.write(self.PONG)
            socket.flush()
        socket.disconnectFromServer()

    @property
    def owns_endpoint(self) -> bool:
        return self._owns_endpoint

    @property
    def last_owner_responded(self) -> bool:
        return self._last_owner_responded


__all__ = ["SingleInstanceGuard"]
