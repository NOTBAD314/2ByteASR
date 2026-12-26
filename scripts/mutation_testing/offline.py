"""離線代理：測試想連外部網路時一律拒絕，並記下它想連哪個主機。

結果取決於網路的測試不可重現，也可能把測試內容送出去。工作者的 HTTP(S) 代理指到這裡；
本機位址不經代理，測試自己開的伺服器照常使用。不看環境變數的連線（例如 Qt 的網路類別）不在此列。
"""
from __future__ import annotations

import socketserver
import threading
from urllib.parse import urlsplit

REPLY = b"HTTP/1.1 403 Offline test run\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


def host_of(request_line: bytes) -> str:
    """``CONNECT host:443 HTTP/1.1`` 或 ``GET http://host/... HTTP/1.1`` 的主機；只留主機，不留網址。"""
    parts = request_line.decode("latin-1").split()
    if len(parts) < 2:
        return ""
    target = parts[1] if parts[0].upper() != "CONNECT" else "//" + parts[1]
    return urlsplit(target).hostname or ""


class OfflineProxy:
    def __init__(self):
        self._asked, self._lock = [], threading.Lock()
        proxy = self

        class Handler(socketserver.StreamRequestHandler):
            timeout = 10

            def handle(self):
                try:
                    host = host_of(self.rfile.readline(8192))
                    while self.rfile.readline(8192).strip():
                        pass
                    if host:
                        with proxy._lock:
                            proxy._asked.append(host)
                    self.wfile.write(REPLY)
                except OSError:
                    pass

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass

        self._server = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def environment(self) -> dict:
        address = "http://127.0.0.1:%d" % self._server.server_address[1]
        names = {name: address for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")}
        names["NO_PROXY"] = "localhost,127.0.0.1,::1"
        return {**names, **{name.lower(): value for name, value in names.items()}}

    def take(self) -> dict:
        """{主機: 次數}，讀完歸零。"""
        with self._lock:
            asked, self._asked = self._asked, []
        return {host: asked.count(host) for host in sorted(set(asked))}

    def close(self):
        self._server.shutdown()
        self._server.server_close()
