"""Process entry for a single private, backpressured preview connection."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import socket
import sys

from .cut_preview import CutRun, PrimaryCutPreview
from .rolling_preview import stream_primary_preview


def main():
    request = json.loads(sys.stdin.readline())
    runs = tuple(CutRun(**row) for row in request['runs'])
    if not runs or any(not Path(run.path).is_absolute() or not Path(run.path).is_file() for run in runs):
        raise ValueError('preview sources must be local project files')
    preview = PrimaryCutPreview(request['track_id'], runs, int(request['duration_ms']))
    token = '/'+secrets.token_hex(24)
    outcome = None

    class Connection(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(30)
            self.request.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 64*1024)
            super().setup()

        def log_message(self, *_args):
            pass

        def do_GET(self):
            nonlocal outcome
            if self.path != token:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'video/x-nut')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                statistics = stream_primary_preview(preview, self.wfile,
                    start_ms=int(request.get('start_ms', 0)), width=int(request.get('width', 640)),
                    height=int(request.get('height', 360)), fps=int(request.get('fps', 60)),
                    prepared_audio=request.get('prepared_audio', ()))
                outcome = {'status': 'completed', **statistics}
            except (BrokenPipeError, ConnectionResetError):
                outcome = {'status': 'consumer_closed'}
            except Exception as error:
                outcome = {'status': 'failed', 'reason': f'{type(error).__name__}: {error}'}

    import time
    with HTTPServer(('127.0.0.1', 0), Connection) as server:
        server.timeout = 1
        print(json.dumps({'status':'listening', 'url':f'http://127.0.0.1:{server.server_port}{token}'}), flush=True)
        deadline = time.monotonic() + 20
        while outcome is None and time.monotonic() < deadline:
            server.handle_request()
    outcome = outcome or {'status':'failed', 'reason':'preview player did not connect'}
    print(json.dumps(outcome), flush=True)
    return int(outcome['status']=='failed')


if __name__=='__main__':
    raise SystemExit(main())
