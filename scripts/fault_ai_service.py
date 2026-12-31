"""A text AI service on this computer that fails on purpose, OpenAI-compatible. No key, no cost, nothing leaves the machine.

Its default answer names the question it belongs to, so a test can tell an answer given to the wrong request. Every
arrival is on record per question (``ledger``): how often it came, how often it was answered, how much was sent.

``plan``: how the next requests are answered, in order; ``weather``: a function ``(question, turn) -> kind`` for the rest.
Kinds: ok, status:<code>[:<Retry-After seconds>], slow:<seconds>, silent (no answer before the client gives up), hang_up,
half (the line breaks in the middle of the answer), cut (finish_reason length), garbage, twice (two objects), half_emoji,
empty, wrong_id.

    python scripts/fault_ai_service.py --port 8765 --plan status:429 cut ok
"""
from __future__ import annotations

import argparse
import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def digest(messages) -> str:
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode('utf-8', 'surrogatepass')).hexdigest()[:16]


class FaultAIService:
    model = 'fault-answers'

    def __init__(self, *, port=0, answer=None, weather=None):
        self.answer = answer or (lambda messages, name: json.dumps(dict(question=name, said='你好 café 안녕 🙂')))
        self.weather = weather or (lambda _question, _turn: 'ok')
        self.plan, self.lock = [], threading.Lock()
        self.gate = threading.Event()       # cleared: every request waits here
        self.gate.set()
        self.ledger = {}                    # question: dict(came, answered, refused, broken, bytes_in, bytes_out, kinds, at)
        self.now, self.most = 0, 0          # requests inside at once
        self.probes = 0                     # the program's own question whether the service answers
        service = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *_args):
                pass

            def reply(self, code, data, wait=None):
                raw = json.dumps(data, ensure_ascii=True).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                if wait is not None:
                    self.send_header('Retry-After', wait)
                self.end_headers()
                self.wfile.write(raw)
                return len(raw)

            def do_GET(self):
                self.reply(200, dict(object='list', data=[dict(id=service.model, object='model')]))

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                try:
                    service._serve(self, json.loads(raw or b'{}'), len(raw))
                except OSError:
                    pass                    # the program hung up

        class Quiet(ThreadingHTTPServer):
            daemon_threads, request_queue_size = True, 128

            def handle_error(self, *_args):
                pass

        self.server = Quiet(('127.0.0.1', port), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/v1'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _serve(self, link, body, size):
        messages = body.get('messages') or []
        name = digest(messages)
        if '2ByteASR_OK' in json.dumps(messages):
            self.probes += 1
            link.reply(200, dict(id='probe', object='chat.completion', created=0, model=self.model, choices=[
                dict(index=0, message=dict(role='assistant', content='2ByteASR_OK'), finish_reason='stop')]))
            return
        with self.lock:
            row = self.ledger.setdefault(name, dict(came=0, answered=0, refused=0, broken=0, bytes_in=0, bytes_out=0, kinds=[], at=[]))
            row['came'] += 1
            row['bytes_in'] += size
            row['at'].append(time.monotonic())
            said = self.plan.pop(0) if self.plan else self.weather(name, row['came'])
            row['kinds'].append(said)
            self.now += 1
            self.most = max(self.most, self.now)
        kind, _, value = str(said).partition(':')
        try:
            self.gate.wait(120)
            if kind == 'slow':
                time.sleep(float(value or 1))
            if kind == 'silent':
                time.sleep(float(value or 20))
                link.close_connection = True
                return
            if kind == 'status':
                code, _, wait = value.partition(':')
                row['refused'] += 1
                link.reply(int(code or 503), dict(error=dict(message='refused on purpose', type='fault', code=code)), wait or None)
                return
            if kind == 'hang_up':
                row['broken'] += 1
                link.close_connection = True
                link.connection.close()
                return
            text, finish = self.answer(messages, name), 'stop'
            if kind == 'cut':
                text, finish = text[:max(1, len(text) // 2)], 'length'
            elif kind == 'garbage':
                text = '对不起，我不能处理这个请求。'
            elif kind == 'twice':
                text = text + '\n' + text
            elif kind == 'half_emoji':
                text = text.replace('🙂', '\ud83d').replace('\\ud83d\\ude42', '\\ud83d')
            elif kind == 'empty':
                text = ''
            elif kind == 'wrong_id':
                text = self.answer(messages, 'somebody-else')
            if body.get('stream') or kind == 'half':
                sent = self._stream(link, text, finish, broken=kind == 'half')
            else:
                sent = link.reply(200, dict(id=name, object='chat.completion', created=int(time.time()), model=self.model,
                                            choices=[dict(index=0, message=dict(role='assistant', content=text), finish_reason=finish)],
                                            usage=dict(prompt_tokens=size // 4, completion_tokens=len(text) // 2, total_tokens=size // 4 + len(text) // 2)))
            row['bytes_out'] += sent
            row['broken' if kind == 'half' else 'answered'] += 1
        finally:
            with self.lock:
                self.now -= 1

    def _stream(self, link, text, finish, broken):
        link.send_response(200)
        link.send_header('Content-Type', 'text/event-stream')
        link.send_header('Connection', 'close')
        link.end_headers()
        sent = 0
        pieces = [text[at:at + 24] for at in range(0, len(text), 24)]
        for piece in pieces[:len(pieces) // 2] if broken else pieces:
            sent += link.wfile.write(self._event(dict(content=piece), None))
        if not broken:
            sent += link.wfile.write(self._event({}, finish) + b'data: [DONE]\n\n')
        link.close_connection = True
        return sent

    def _event(self, delta, finish):
        return b'data: ' + json.dumps(dict(id='fault', object='chat.completion.chunk', created=0, model=self.model,
                                           choices=[dict(index=0, delta=delta, finish_reason=finish)])).encode() + b'\n\n'

    @property
    def came(self):
        return sum(row['came'] for row in self.ledger.values())

    @property
    def answered(self):
        return sum(row['answered'] for row in self.ledger.values())

    def settings(self, **more):
        """Runtime settings of the program with this service as its text AI."""
        models = {}
        for stage in ('polish', 'group'):
            models.update({f'{stage}_provider': 'custom', f'{stage}_base_url': self.url, f'{stage}_model': self.model,
                           f'{stage}_protocol': 'chat_completions', f'{stage}_stream': False})
        profile = dict(base_url=self.url, model=self.model, protocol='chat_completions', json_mode=True, structured_output=False, stream=False)
        return dict(models=dict(models, ai_service='custom', provider_profiles={'custom': profile}, **more))

    def environment(self, key='local-not-a-secret'):
        """The program insists on a key for a service it does not know; this one is no secret."""
        return {'API__custom__' + self.url.split('/')[2]: key}

    def close(self):
        self.gate.set()
        self.server.shutdown()
        self.server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--plan', nargs='*', default=[])
    options = parser.parse_args()
    service = FaultAIService(port=options.port)
    service.plan = list(options.plan)
    print(service.url, flush=True)
    try:
        while True:
            time.sleep(5)
            print(json.dumps(dict(came=service.came, answered=service.answered, questions=len(service.ledger))), flush=True)
    except KeyboardInterrupt:
        service.close()


if __name__ == '__main__':
    main()
