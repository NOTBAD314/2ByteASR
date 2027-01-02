"""A proofreading service on this computer that answers with prepared text.

It speaks the streaming chat protocol over a real loopback connection and cuts
the stream at any byte, also inside a character, as a network does. With
``hear`` it also takes recordings, as an OpenAI-compatible recognizer. Nothing
leaves the computer and no key is needed.
"""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Service:
    def __init__(self):
        self.requests, self.answers, self.piece = [], [], 11
        self.hear = None                    # recording (WAV bytes) -> verbose_json reply

    def answer(self, *answers):
        """The replies to the next requests; the last one also answers every later request."""
        self.requests.clear()
        self.answers[:] = answers

    def settings(self):
        from twobyteasr.providers import llm_config
        settings = {"models": {"ai_service": "custom"}, "switches": {"unified_glm_processing": False}}
        llm_config.update_active_profile(settings, base_url=f"http://127.0.0.1:{self.port}/v1", model="synthetic",
                                         protocol="openai_compatible_chat", stream=True, structured_output=False)
        return settings


@contextmanager
def running():
    service = Service()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path.endswith("/audio/transcriptions"):
                form = BytesParser().parsebytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
                data = json.dumps(service.hear(next(part.get_payload(decode=True) for part in form.get_payload() if part.get_filename())),
                                  ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)
                return
            body = json.loads(raw)
            service.requests.append(body)
            answer = service.answers[min(len(service.requests), len(service.answers)) - 1]
            answer = answer(body) if callable(answer) else answer
            text, finish = answer if isinstance(answer, tuple) else (answer, "stop")
            events = [dict(choices=[dict(delta=dict(content=text[i:i + 5]), finish_reason=None)]) for i in range(0, len(text), 5)]
            events += [dict(choices=[dict(delta={}, finish_reason=finish)]),
                       dict(choices=[], usage=dict(prompt_tokens=1, completion_tokens=1))]
            stream = "".join("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events) + "data: [DONE]\n\n"
            data = stream.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for start in range(0, len(data), service.piece):
                self.wfile.write(data[start:start + service.piece])
                self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    service.port = server.server_port
    try:
        yield service
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def edit(source, target, text, *, occurrence=0, **extra):
    """One correction at the place of ``source`` in ``text``, as the service is asked to write it."""
    start = -1
    for _ in range(occurrence + 1):
        start = text.index(source, start + 1)
    return {"from": source, "to": target, "type": "asr_correction", "evidence": "synthetic", "basis": "firered+context",
            "start": start, "end": start + len(source), **extra}


def reply(checked, cues):
    return json.dumps(dict(checked_ids=list(checked), cues=[dict(id=key, edits=edits) for key, edits in cues]), ensure_ascii=False)
