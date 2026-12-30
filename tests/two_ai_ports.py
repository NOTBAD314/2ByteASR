"""Two AI services on this machine that offer the same model under different ports.

Each keeps what it was sent, so a test can say which service received which caption, and how often.
Nothing here is a real model, and nothing leaves the machine.
"""
import json
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

MODEL = 'same-model'
# Each caption holds two phrases; a good answer divides it between them.
CAPTIONS = (('今天天气很好', '我们继续出发'), ('昨天下雨了呢', '大家待在家里'),
            ('钥匙挂在门后', '他忘记拿走了'), ('比赛快开始了', '大家都在等你'))


def _rows(request):
    """The captions a request asks about; [] for a connection test or a plain question."""
    for message in request.get('messages') or ():
        text = message.get('content')
        if message.get('role') == 'user' and isinstance(text, str) and '{' in text:
            try:
                return json.JSONDecoder().raw_decode(text[text.index('{'):])[0].get('cues') or []
            except ValueError:
                return []
    return []


def _divided(row):
    taken = ''
    for piece in row.get('boundary_candidates') or ():
        taken += piece['text']
        if piece['id'] and any(taken == first for first, _ in CAPTIONS):
            return {'cue_id': row['cue_id'], 'action': 'split', 'break_after': [piece['id']]}
    return {'cue_id': row.get('cue_id'), 'action': 'keep'}


class TwoPorts:
    """``answers`` holds what the next requests get: 'good', or 'half' (half a JSON document). When it is
    empty every answer is good. While ``gate`` is cleared, requests arrive but none is answered."""

    def __init__(self):
        self.posts, self.answers, self.models = [], deque(), {'A': [MODEL], 'B': [MODEL]}
        self.gate, self.lock = threading.Event(), threading.Lock()
        self.gate.set()
        self.servers = {port: ThreadingHTTPServer(('127.0.0.1', 0), self._handler(port)) for port in 'AB'}
        for server in self.servers.values():
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .05}, daemon=True).start()

    def _handler(self, port):
        ports = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.reply({'object': 'list', 'data': [{'id': name, 'object': 'model'} for name in ports.models[port]]})

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                rows = _rows(request)
                # After a division neighbours travel as one range; its captions are what the user knows.
                ids = tuple(str(key) for row in rows for key in (row.get('source_cue_ids') or [row.get('cue_id', row.get('id'))]))
                with ports.lock:
                    answer = ports.answers.popleft() if rows and ports.answers else 'good'
                    ports.posts.append(SimpleNamespace(port=port, model=request.get('model'), ids=ids))
                ports.gate.wait(20)
                content = json.dumps({'results': [_divided(row) for row in rows]} if rows else {'ok': True}, ensure_ascii=False)
                if answer == 'half':
                    content = content[:len(content) // 2]
                self.reply({'id': 'x', 'object': 'chat.completion', 'model': request.get('model'), 'choices': [
                    {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': content}}]})

            def reply(self, value):
                body = json.dumps(value, ensure_ascii=False).encode('utf-8')
                try:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:                                 # the app hung up, as it does after a cancel
                    pass
        return Handler

    def base(self, port):
        return f'http://127.0.0.1:{self.servers[port].server_address[1]}/v1'

    def sent(self, since=0):
        """[port, caption ids] of every request that held captions, from the ``since``-th on."""
        return [(post.port, post.ids) for post in self.posts if post.ids][since:]

    def close(self):
        self.gate.set()
        for server in self.servers.values():
            server.shutdown()
            server.server_close()


def role(base_url='', model=MODEL, service='custom'):
    """One role of the settings page as its form hands it over."""
    from twobyteasr.providers.llm_config import AI_SERVICE_SPECS
    spec = AI_SERVICE_SPECS[service]
    return dict(service=service, transport=spec['transport'], provider=spec['provider'], base_url=base_url, model=model, key='',
                key_state='unchanged', protocol='openai_compatible_chat', json_mode=True, structured_output=True, stream=False)
