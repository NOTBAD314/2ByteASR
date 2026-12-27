"""Client of `subsearch serve`: one process, one JSON object per line each way. Standard library only.

    with SubtitleSearch("subsearch") as search:
        search.update(op="reconcile", project={...}, rows=[...])
        answer = search.search({"find": {"kind": "text", "text": "迪莫", "match": "smart"}, "expect": [...]})

Answers arrive in the order of the requests. `send` returns a Future, so a window can go on drawing and cancel an old
question when the next letter is typed. docs/CONTRACT.md describes every field.
"""
from __future__ import annotations

import itertools
import json
import subprocess
import threading
from concurrent.futures import Future

CONTRACT = "subtitle-search/1"


class SearchFailed(RuntimeError):
    pass


class SubtitleSearch:
    def __init__(self, program, *arguments, **popen):
        self._process = subprocess.Popen([str(program), "serve", *map(str, arguments)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         encoding="utf-8", **popen)
        self._ids = itertools.count(1)
        self._waiting: dict[int, Future] = {}
        self._lock = threading.Lock()
        self._closed = False
        self._reader = threading.Thread(target=self._read, name="subtitle-search", daemon=True)
        self._reader.start()
        self.hello = self.call("hello")
        if self.hello["contract"] != CONTRACT:
            self.close()
            raise SearchFailed(f"the engine speaks {self.hello['contract']}, this client {CONTRACT}")

    def _read(self):
        for line in self._process.stdout:
            message = json.loads(line)
            with self._lock:
                future = self._waiting.pop(message["id"], None)
            if future is None:
                continue
            if "error" in message:
                future.set_exception(SearchFailed(message["error"]))
            else:
                future.set_result(message["ok"])
        with self._lock:
            self._closed = True
            left = list(self._waiting.values())
            self._waiting.clear()
        for future in left:
            future.set_exception(SearchFailed("the search process ended"))

    def send(self, do, **fields) -> Future:
        future = Future()
        with self._lock:
            if self._closed:
                raise SearchFailed("the search process ended")
            future.request = next(self._ids)
            self._waiting[future.request] = future
            try:
                self._write({"id": future.request, "do": do, **fields})
            except OSError as error:
                self._waiting.pop(future.request, None)
                raise SearchFailed("the search process ended") from error
        return future

    def _write(self, message):
        # Lone surrogates are not text: they become question marks here rather than an unreadable line there.
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace").decode("utf-8")
        self._process.stdin.write(line + "\n")
        self._process.stdin.flush()

    def cancel(self, future: Future):
        """The answer still arrives, with status "cancelled"."""
        with self._lock:
            if not self._closed and not future.done():
                self._write({"do": "cancel", "target": future.request})

    def call(self, do, timeout=60, **fields):
        return self.send(do, **fields).result(timeout)

    def update(self, **update):
        return self.call("update", update=update)

    def search(self, query):
        return self.call("search", query=query)

    def ask(self, question, **moment):
        return self.call("ask", question=question, moment=moment)

    def plan(self, find, replacement, expect, scope=None):
        return self.call("plan", ask={"find": find, "replacement": replacement, "expect": expect, **({"scope": scope} if scope else {})})

    def finish(self, plan, surfaces, current, *, exclude=(), partial=False):
        """What to write, checked against `current`: the plan's rows as the project has them now."""
        confirm = {"plan_id": plan["plan_id"], "surfaces": list(surfaces), "except": list(exclude), "partial": partial}
        return self.call("finish", plan=plan, confirm=confirm, current=current)

    def close(self):
        """Ends the process; with `--index` it saves first."""
        try:
            self._process.stdin.close()
        except OSError:
            pass  # It ended by itself, with a request still on the way.
        try:
            self._process.wait(60)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._reader.join(5)
        self._process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
