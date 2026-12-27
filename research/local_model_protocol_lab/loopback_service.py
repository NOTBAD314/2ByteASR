"""Offline stand-in for LM Studio, Ollama, vLLM and Qwen3.5 behind an OpenAI-compatible URL.

Standard library only and bound to 127.0.0.1, so it runs with any Python 3.10+ on Windows:

    python loopback_service.py --list
    python loopback_service.py --scenario lmstudio_plain_text_refusal --port 18080

Point a custom provider at the printed address. Every POST is numbered and kept in
``LoopbackService.calls``: which model and which subtitle ids it asked for, the response format,
and whether the caller hung up before the answer. No real model is behind any scenario, and the
service shapes are written from protocol knowledge; what a given release really sends is still to
be confirmed on a real machine (see REPORT.md).
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

JSON_TYPE = 'application/json'
SSE_TYPE = 'text/event-stream'


@dataclass
class Call:
    """One POST as the service saw it."""
    index: int
    path: str
    body: dict
    kind: str                       # refine | polish | group | other
    ids: tuple = ()                 # subtitle ids the request asks about
    started: float = 0.0
    finished: float | None = None
    status: int | None = None
    hung_up: bool = False           # the caller closed the connection before the whole reply was out
    said: str = ''                  # the start of what was sent back, for a failure record
    complete: bool = False          # the reply held the whole correct answer and said it was finished

    @property
    def model(self) -> str:
        return str(self.body.get('model') or '')

    @property
    def stream(self) -> bool:
        return bool(self.body.get('stream'))

    @property
    def response_format(self) -> str:
        return str((self.body.get('response_format') or {}).get('type') or '')


@dataclass
class Reply:
    """``parts`` are raw writes; a number between them is a pause in seconds."""
    parts: list = field(default_factory=list)
    status: int = 200
    content_type: str = JSON_TYPE
    headers: dict = field(default_factory=dict)
    length: bool = True             # send Content-Length; False ends the body by closing the socket
    reset: bool = False             # drop the connection instead of answering


# ---- reading the application's request -------------------------------------------------------

def _user_payload(body: dict) -> dict:
    for message in reversed(body.get('messages') or []):
        text = message.get('content')
        if message.get('role') != 'user' or not isinstance(text, str):
            continue
        start = text.find('{')
        if start >= 0:
            try:
                value, _ = json.JSONDecoder().raw_decode(text[start:])
            except ValueError:
                continue
            if isinstance(value, dict) and ('cues' in value or 'allowed_boundaries' in value):
                return value
    return {}


def classify(body: dict) -> tuple[str, tuple]:
    payload = _user_payload(body)
    if 'allowed_boundaries' in payload:                         # line breaking during recognition
        return 'group', tuple(row['id'] for row in payload.get('segments') or [])
    rows = payload.get('cues') or []
    if rows and all(isinstance(row, dict) and 'cue_id' in row for row in rows):
        return 'refine', tuple(row['cue_id'] for row in rows)
    if rows and all(isinstance(row, dict) and 'id' in row for row in rows):
        return 'polish', tuple(row['id'] for row in rows)
    return 'other', ()


def correct_answer(call: Call, ids=None) -> dict:
    """What a well-behaved model would return for this request."""
    ids = call.ids if ids is None else tuple(ids)
    if call.kind == 'refine':
        return {'results': [{'cue_id': cue_id, 'action': 'keep'} for cue_id in ids]}
    if call.kind == 'polish':
        rows = {row['id']: row for row in _user_payload(call.body)['cues']}
        cues = []
        for cue_id in ids:
            text = str(rows.get(cue_id, {}).get('primary_text', ''))
            # The synthetic captions carry one planted misspelling, so adopting an answer is visible.
            edits = [dict(zip(('from', 'to', 'start', 'end', 'type', 'basis', 'evidence'),
                              ('在接在厉', '再接再厉', at, at + 4, 'asr_correction', 'context', '成语')))
                     for at in [text.find('在接在厉')] if at >= 0]
            cues.append({'id': cue_id, 'edits': edits})
        return {'checked_ids': list(ids), 'suspect_results': [], 'new_suspects': [], 'cues': cues}
    if call.kind == 'group':
        return {'boundaries': _boundaries(_user_payload(call.body))}
    return {'ok': True}


def _boundaries(payload: dict, longest=13) -> list:
    """The last allowed cut within ``longest`` characters, segment by segment."""
    allowed, cuts, start = sorted(payload['allowed_boundaries']), [], 0
    for end in [row['content_end'] for row in payload['segments']]:
        while end - start > longest:
            start = max((cut for cut in allowed if start < cut <= start + longest), default=end)
            cuts.append(start)
        if start < end:
            cuts.append(end)
            start = end
    return cuts


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


# ---- building replies ------------------------------------------------------------------------

def completion(call: Call, content, *, finish='stop', model=None, drop_finish=False, **message) -> Reply:
    """An ordinary (not streamed) chat completion."""
    choice = {'index': 0, 'message': {'role': 'assistant', 'content': content, **message}, 'finish_reason': finish}
    if drop_finish:
        choice.pop('finish_reason')
    return Reply([dumps({'id': f'chatcmpl-{call.index}', 'object': 'chat.completion',
                         'model': model or call.model, 'choices': [choice],
                         'usage': {'prompt_tokens': 100, 'completion_tokens': 50, 'total_tokens': 150}}).encode()])


def events(call: Call, content, *, finish='stop', model=None, done=True, final_blank=True, reasoning='',
           reasoning_field='reasoning_content', cut=0, piece=24, pause=0.0) -> Reply:
    """A streamed completion; ``cut`` > 0 splits the bytes there, inside UTF-8 characters too."""
    def event(delta, finish_reason=None):
        return 'data: ' + dumps({'id': f'chatcmpl-{call.index}', 'object': 'chat.completion.chunk',
                                 'model': model or call.model,
                                 'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish_reason}]}) + '\n\n'
    lines = [event({'role': 'assistant', 'content': ''})]
    lines += [event({reasoning_field: reasoning[i:i + piece]}) for i in range(0, len(reasoning), piece)]
    content = content or ''
    lines += [event({'content': content[i:i + piece]}) for i in range(0, len(content), piece)]
    lines.append(event({}, finish))
    if done:
        lines.append('data: [DONE]\n\n')
    raw = ''.join(lines).encode()
    if not final_blank:
        raw = raw.rstrip(b'\n')
    parts: list = [raw[i:i + cut] for i in range(0, len(raw), cut)] if cut else [raw]
    if pause:
        parts = [item for part in parts for item in (part, pause)]
    return Reply(parts, content_type=SSE_TYPE, length=False)


def answer(call: Call, content, **options) -> Reply:
    """Streamed when the request asked for a stream, otherwise one JSON body."""
    call.complete = options.get('finish', 'stop') == 'stop' and dumps(correct_answer(call)) in (content or '')
    if call.stream:
        return events(call, content, **options)
    if 'reasoning' in options:
        options[options.pop('reasoning_field', 'reasoning_content')] = options.pop('reasoning')
    for name in ('done', 'final_blank', 'cut', 'piece', 'pause'):
        options.pop(name, None)
    return completion(call, content, **options)


def good(call: Call, **options) -> Reply:
    return answer(call, dumps(correct_answer(call)), **options)


def refusal(status: int, body, **headers) -> Reply:
    return Reply([dumps(body).encode()], status=status, headers={k.replace('_', '-'): v for k, v in headers.items()})


# ---- error shapes per service ----------------------------------------------------------------

LMSTUDIO_FORMAT = "'response_format.type' must be 'json_schema' or 'text'"


def lmstudio_error(message: str, status=400) -> Reply:
    return refusal(status, {'error': message})                                      # a plain string


def ollama_error(message: str, status=400, kind='invalid_request_error') -> Reply:
    return refusal(status, {'error': {'message': message, 'type': kind, 'param': None, 'code': None}})


def vllm_error(message: str, status=400, kind='BadRequestError') -> Reply:
    return refusal(status, {'object': 'error', 'message': message, 'type': kind,    # no "error" member
                            'param': None, 'code': status})


# ---- the service -----------------------------------------------------------------------------

class LoopbackService:
    """``respond(call, service)`` decides each reply; ``calls`` is the record of every POST."""

    def __init__(self, respond: Callable[[Call, 'LoopbackService'], Reply] | None = None, *, port=0, verbose=False):
        self.respond = respond or (lambda call, service: good(call))
        self.calls: list[Call] = []
        self.verbose = verbose
        self.stop = threading.Event()
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_GET(self):
                models = [{'id': name, 'object': 'model'} for name in ('qwen3.5-9b', 'local-model-b')]
                self.send(Reply([dumps({'object': 'list', 'data': models}).encode()]))

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                body = json.loads(raw or b'{}')
                kind, ids = classify(body)
                with outer._lock:
                    call = Call(len(outer.calls) + 1, self.path, body, kind, ids, time.monotonic())
                    outer.calls.append(call)
                reply = outer.respond(call, outer)
                call.status = None if reply.reset else reply.status
                call.said = b''.join(part for part in reply.parts if isinstance(part, bytes)).decode('utf-8', 'replace')[:1200]
                call.hung_up = not self.send(reply)
                call.finished = time.monotonic()
                if outer.verbose:
                    print(f'POST #{call.index} {call.kind} ids={list(call.ids)} model={call.model} '
                          f'stream={call.stream} response_format={call.response_format or "-"} '
                          f'-> {call.status}{" (caller left)" if call.hung_up else ""}', flush=True)

            def send(self, reply: Reply) -> bool:
                self.close_connection = True
                if reply.reset:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return True
                try:
                    self.send_response(reply.status)
                    self.send_header('Content-Type', reply.content_type)
                    self.send_header('Connection', 'close')
                    for name, value in reply.headers.items():
                        self.send_header(name, str(value))
                    if reply.length:
                        self.send_header('Content-Length', str(sum(len(p) for p in reply.parts if isinstance(p, bytes))))
                    self.end_headers()
                    for part in reply.parts:
                        if not isinstance(part, bytes):
                            self.wfile.flush()
                            if self.caller_left(float(part)):
                                return False
                            continue
                        self.wfile.write(part)
                        self.wfile.flush()
                    return True
                except OSError:
                    return False

            def caller_left(self, seconds: float) -> bool:
                """Pause, but notice at once when the caller closes its side or the service stops."""
                self.connection.settimeout(0.02)
                until = time.monotonic() + seconds
                try:
                    while time.monotonic() < until and not outer.stop.is_set():
                        try:
                            if self.connection.recv(1, socket.MSG_PEEK) == b'':
                                return True
                        except (TimeoutError, socket.timeout):
                            continue
                        except OSError:
                            return True
                    return False
                finally:
                    try:
                        self.connection.settimeout(None)
                    except OSError:
                        pass

        self.http = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.http.daemon_threads = True
        self.http.block_on_close = False
        self.base = f'http://127.0.0.1:{self.http.server_port}/v1'
        self._thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self.stop.set()
        self.http.shutdown()
        self.http.server_close()
        self._thread.join(2)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # -- questions a test asks of the record --

    @property
    def posts(self) -> int:
        return len(self.calls)

    def asked(self) -> list[tuple]:
        """The subtitle ids of each POST, in order."""
        return [call.ids for call in self.calls]

    def times_asked(self, cue_id) -> int:
        return sum(cue_id in call.ids for call in self.calls)

    def asked_after_complete(self) -> list:
        """Subtitle ids that were sent again although an earlier reply had answered them in full."""
        settled, again = set(), []
        for call in self.calls:
            again += [cue_id for cue_id in call.ids if cue_id in settled and cue_id not in again]
            if call.complete and not call.hung_up:
                settled.update(call.ids)
        return again


# ---- by hand ---------------------------------------------------------------------------------

def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):                     # a Windows console may not be UTF-8
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description='Offline OpenAI-compatible service that misbehaves on request.')
    parser.add_argument('--list', action='store_true', help='show the scenarios and stop')
    parser.add_argument('--scenario', default='healthy')
    parser.add_argument('--port', type=int, default=18080)
    options = parser.parse_args(argv)
    from scenarios import CATALOGUE
    if options.list:
        for name, (_, note) in CATALOGUE.items():
            print(f'{name:38} {note}')
        return 0
    if options.scenario not in CATALOGUE:
        parser.error(f'unknown scenario {options.scenario}; see --list')
    with LoopbackService(CATALOGUE[options.scenario][0], port=options.port, verbose=True) as service:
        print(f'{options.scenario}: {CATALOGUE[options.scenario][1]}')
        print(f'Address: {service.base}   (Ctrl+C stops it; loopback only)', flush=True)
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            print(f'{service.posts} POST received.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
