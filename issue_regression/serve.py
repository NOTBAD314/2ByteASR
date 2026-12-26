"""A model service on this computer that gives the answers written in a ``.replies.json`` file.

It speaks the OpenAI chat format, so the desktop app can be pointed at it to replay a
translation defect in the real window: no network, no key, the same answer every time.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .checks import FixedReplies


def make_server(replies, *, model='fixed-replies', port=0, log=lambda _text: None):
    provider = FixedReplies(replies, model)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_arguments):
            pass

        def do_GET(self):
            if self.path.rstrip('/').endswith('/models'):
                return self._send(200, {'object': 'list', 'data': [{'id': model, 'object': 'model'}]})
            return self._send(404, {'error': {'message': 'unknown address'}})

        def do_POST(self):
            try:
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                messages = body['messages']
                text = messages[-1]['content']
                if isinstance(text, list):                      # content parts
                    text = ''.join(part.get('text', '') for part in text)
                messages = [{'role': 'user', 'content': text}]
                structured = text.lstrip().startswith('{') and '"lines"' in text
                answer = (json.dumps(provider.structured_complete(messages, None), ensure_ascii=False) if structured
                          else provider.complete(messages) or 'ok')          # a connection test asks anything
            except (KeyError, ValueError, TypeError, IndexError) as exc:
                return self._send(400, {'error': {'message': f'unreadable request: {type(exc).__name__}'}})
            log(f'{len(provider.requests)}: {answer[:120]}')
            if body.get('stream'):
                return self._stream(answer)
            return self._send(200, {'id': 'fixed', 'object': 'chat.completion', 'model': model, 'usage': {}, 'choices': [
                {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': answer}}]})

        def _send(self, status, value):
            raw = json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _stream(self, answer):
            rows = [{'index': 0, 'delta': {'role': 'assistant', 'content': answer}, 'finish_reason': None},
                    {'index': 0, 'delta': {}, 'finish_reason': 'stop'}]
            raw = ''.join('data: ' + json.dumps({'id': 'fixed', 'object': 'chat.completion.chunk', 'model': model, 'choices': [row]},
                                                ensure_ascii=False) + '\n\n' for row in rows) + 'data: [DONE]\n\n'
            raw = raw.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    # Loopback only: these answers are for the app on this computer.
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.provider = provider
    return server
