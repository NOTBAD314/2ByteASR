"""A text AI service on this computer with fixed answers, OpenAI-compatible. No key, no cost, nothing leaves the machine.

It answers the caption translation request by the words of each caption, can be told to misbehave request by request,
and keeps what was asked, so a test can count what a run would have cost.

    python scripts/fixed_ai_service.py --port 8765 --table answers.json --plan hold:5 cut talk ok

``answers.json`` maps a caption's text to its translation. ``--plan`` says how the first requests are answered, in
order; the rest are answered well. Kinds: ok, hold[:seconds], cut[:lines], dead[:lines] (a stream that breaks off), talk, quotes, fenced, duplicate, twisted, shuffle,
shift, shift_heads, drop[:lines], extra, unknown, blank, status:<code>, hang_up, garbage.
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class FixedAIService:
    model = 'fixed-answers'

    def __init__(self, table=None, *, port=0, answer=None):
        self.table = dict(table or {})
        self.other = answer or (lambda text: f'译文〈{text}〉')
        self.plan = []                  # how the next requests are answered; empty: well
        self.requests = []              # dict(ids, lines, kind, answered)
        self.gate = threading.Event()   # cleared: every request waits here (an answer under way)
        self.gate.set()
        self.arrived = threading.Condition()
        service = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *_args):
                pass

            def reply(self, code, data):
                raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=True).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def stream(self, text, finish):
                """The same answer a few letters at a time; ``None`` as the ending: the line goes dead instead."""
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Connection', 'close')
                self.end_headers()
                for at in range(0, len(text), 40):
                    self.event(dict(content=text[at:at + 40]))
                if finish is not None:
                    self.event({}, finish)
                    self.wfile.write(b'data: [DONE]\n\n')
                self.close_connection = True

            def event(self, delta, finish=None):
                self.wfile.write(b'data: ' + json.dumps(dict(
                    id='fixed', object='chat.completion.chunk', created=0, model=service.model,
                    choices=[dict(index=0, delta=delta, finish_reason=finish)])).encode() + b'\n\n')

            def do_GET(self):
                self.reply(200, dict(object='list', data=[dict(id=service.model, object='model')]))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
                try:
                    code, text, finish = service.answer(body)
                    if code == 0:
                        self.close_connection = True
                        return self.connection.close()
                    if code != 200:
                        return self.reply(code, dict(error=dict(message=text, type='fixed', code=str(code))))
                    if body.get('stream'):
                        return self.stream(text, finish)
                    self.reply(200, dict(id='fixed', object='chat.completion', created=int(time.time()), model=service.model,
                                         choices=[dict(index=0, message=dict(role='assistant', content=text), finish_reason=finish)],
                                         usage=dict(prompt_tokens=10, completion_tokens=10, total_tokens=20)))
                except OSError:
                    pass                # the program hung up

        class Quiet(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *_args):
                pass

        self.server = Quiet(('127.0.0.1', port), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/v1'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # -- answers -----------------------------------------------------------
    def say(self, text):
        return self.table[text] if text in self.table else self.other(text)

    def answer(self, body):
        asked = None
        for message in body.get('messages', ()):
            content = message.get('content')
            if message.get('role') == 'user' and isinstance(content, str):
                try:
                    asked = json.loads(content)
                except ValueError:
                    asked = None
        if not isinstance(asked, dict) or 'output_ids' not in asked:
            return 200, 'OK', 'stop'
        lines, ids = {row['id']: row['text'] for row in asked['lines']}, list(asked['output_ids'])
        with self.arrived:
            kind, _, value = str(self.plan.pop(0) if self.plan else 'ok').partition(':')
            entry = dict(ids=ids, lines=[lines[key] for key in ids], kind=kind, answered=False)
            self.requests.append(entry)
            self.arrived.notify_all()
        self.gate.wait(120)
        if kind == 'hold':
            time.sleep(float(value or 3))
        entry['answered'] = True
        if kind == 'status':
            return int(value or 503), 'refused on purpose', ''
        if kind == 'hang_up':
            return 0, '', ''
        if kind == 'garbage':
            return 200, '对不起，我不能处理这个请求。', 'stop'
        return 200, *self.shaped(kind, value, ids, lines)

    def shaped(self, kind, value, ids, lines):
        said = [self.say(lines[key]) for key in ids]
        heads = [lines[key][:6] for key in ids]
        if kind in ('shift', 'shift_heads'):        # each caption gets what belongs to the next one
            said = said[1:] + said[:1]
            if kind == 'shift_heads':
                heads = heads[1:] + heads[:1]
        items = [dict(id=key, source_head=head, translation=text) for key, head, text in zip(ids, heads, said)]
        count = int(value or 1)
        if kind == 'duplicate':
            items.append(dict(items[0]))
        elif kind == 'twisted':                     # the same caption twice, with different words
            items.append(dict(items[0], translation=items[0]['translation'] + '（另一种）'))
        elif kind == 'shuffle':
            items.reverse()
        elif kind == 'drop':
            items = items[:-count]
        elif kind == 'extra':
            items = [dict(row, note='说明') for row in items]
        elif kind == 'unknown':
            items.append(dict(id='nobody', source_head='', translation='没有人问这句'))
        elif kind == 'blank':
            items[0]['translation'] = ''
        text = json.dumps(dict(items=items), ensure_ascii=True)
        if kind in ('cut', 'dead'):                 # stops in the middle of line ``count`` from the end
            text = text[:text.rfind('"id"', 0, len(text)) if count == 1 else
                        [found.start() for found in re.finditer('"id"', text)][-count]] + '"id": "'
            return text, 'length' if kind == 'cut' else None
        if kind == 'talk':
            text = '好的，以下是译文：\n' + text + '\n希望对你有帮助！'
        elif kind == 'quotes':                      # a quotation mark the model forgot to escape, in the middle line
            at = len(items) // 2
            text = json.dumps(dict(items=items[:at] + [dict(items[at], translation='他说QQ你好QQ')] + items[at + 1:])).replace('QQ', '"')
        elif kind == 'fenced':
            text = '```json\n' + text + '\n```'
        return text, 'stop'

    # -- what was asked ----------------------------------------------------
    @property
    def asked(self):
        """Caption ids per request, in order."""
        return [list(row['ids']) for row in self.requests]

    @property
    def paid(self):
        """How many captions were sent, counting every repetition."""
        return sum(len(row['ids']) for row in self.requests)

    def wait(self, count=1, seconds=20):
        with self.arrived:
            return self.arrived.wait_for(lambda: len(self.requests) >= count, seconds)

    # -- as the program's own text service ----------------------------------
    def configure(self, settings_path):
        """Makes this the text service in a settings file of a test folder."""
        path = Path(settings_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text('utf-8')) if path.is_file() else {}
        profile = dict(base_url=self.url, model=self.model, protocol='chat_completions', json_mode=True,
                       structured_output=False, stream=False)
        models = data.setdefault('models', {})
        models.update(ai_service='custom', provider_profiles={'custom': profile})
        for prefix in ('polish', 'group'):
            models.update({f'{prefix}_provider': 'custom', f'{prefix}_base_url': self.url, f'{prefix}_model': self.model,
                           f'{prefix}_protocol': 'chat_completions', f'{prefix}_stream': False})
        path.write_text(json.dumps(data, ensure_ascii=True, indent=1), 'utf-8', newline='\n')

    def environment(self):
        """The program insists on a key for a service it does not know; this one is no secret."""
        return {'API__custom__' + self.url.split('/')[2]: 'local-not-a-secret'}

    def close(self):
        self.gate.set()
        self.server.shutdown()
        self.server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--table')
    parser.add_argument('--plan', nargs='*', default=())
    options = parser.parse_args()
    service = FixedAIService(json.loads(Path(options.table).read_text('utf-8')) if options.table else None, port=options.port)
    service.plan = list(options.plan)
    print(f'{service.url}  model {service.model}')
    try:
        seen = 0
        while True:
            time.sleep(.5)
            for row in service.requests[seen:]:
                print(f"{row['kind']:<12} {len(row['ids'])} captions")
            seen = len(service.requests)
    except KeyboardInterrupt:
        service.close()


if __name__ == '__main__':
    main()
