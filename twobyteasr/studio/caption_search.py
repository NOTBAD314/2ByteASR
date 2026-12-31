"""The Studio's side of the subtitle search engine: words that sound alike, were misheard, or are written another way.

The engine is a small program, ``subsearch`` (``native/subtitle_search``, built by ``scripts/build_subtitle_search.py``).
It runs as a process of its own and speaks the contract ``subtitle-search/1``
(``native/subtitle_search/docs/CONTRACT.md``), one JSON object per line each way. It is optional: without it
:func:`program` is None and the callers offer their ordinary search.

It only ever reads. What it holds is a copy of texts the caller froze, brought up to date before every search, so an
answer never describes another state of the project; nothing is written to disk. A replacement stays with the Studio.

Every method that talks to the program waits for it: call them from a worker thread. No Qt here.
"""
from __future__ import annotations

import atexit
import itertools
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import Future, TimeoutError as NotYet
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic
from uuid import uuid4

CONTRACT = "subtitle-search/1"
ENVIRONMENT_PROGRAM = "TWOBYTEASR_SUBTITLE_SEARCH"
NAME = "subsearch.exe" if sys.platform == "win32" else "subsearch"
# Rows per message: the conversion to JSON holds the interpreter, and with it the window, for the whole message.
CHUNK = 500
# The longest one answer may take. A million captions need well under a second.
PATIENCE_S = 20.0
# The most results the engine puts on one page.
PAGE = 10_000


class SearchFailed(RuntimeError):
    pass


class SearchEnded(SearchFailed):
    """The program is gone, or holds something else than it should: start over with a new one."""


class SearchCancelled(Exception):
    """Nobody waits for this answer any more."""


def program() -> Path | None:
    """The built program: named by the environment, inside the package, or built in this source tree."""
    named = "" if getattr(sys, "frozen", False) else os.environ.get(ENVIRONMENT_PROGRAM, "").strip()
    if named:
        return Path(named) if Path(named).is_file() else None
    bundle = getattr(sys, "_MEIPASS", None)
    folders = [Path(bundle) / "native"] if bundle else []
    folders.append(Path(__file__).resolve().parents[2] / "native" / "subtitle_search" / "artifacts")
    return next((path for folder in folders if (path := folder / NAME).is_file()), None)


class SubtitleSearch:
    """Client of ``subsearch serve``.

        with SubtitleSearch(program()) as search:
            search.update(op="reconcile", project={...}, rows=[...])
            answer = search.search({"find": {"kind": "text", "text": "迪莫", "match": "smart"}, "expect": [...]})

    Answers arrive in the order of the requests; ``send`` returns a Future.
    """

    def __init__(self, program, *arguments, **popen):
        popen.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
        # A windowed application has no valid standard error to hand on.
        popen.setdefault("stderr", subprocess.DEVNULL)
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
        try:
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
        except (ValueError, KeyError, OSError):
            pass  # Not an answer of this contract: nobody can wait for the rest.
        with self._lock:
            self._closed = True
            left = list(self._waiting.values())
            self._waiting.clear()
        for future in left:
            future.set_exception(SearchEnded("the search process ended"))

    def send(self, do, **fields) -> Future:
        future = Future()
        with self._lock:
            if self._closed:
                raise SearchEnded("the search process ended")
            future.request = next(self._ids)
            self._waiting[future.request] = future
            try:
                self._write({"id": future.request, "do": do, **fields})
            except OSError as error:
                self._waiting.pop(future.request, None)
                raise SearchEnded("the search process ended") from error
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
                try:
                    self._write({"do": "cancel", "target": future.request})
                except OSError:
                    pass  # It ended; the reader tells everybody who waits.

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
        """What to write, checked against ``current``: the plan's rows as the project has them now."""
        confirm = {"plan_id": plan["plan_id"], "surfaces": list(surfaces), "except": list(exclude), "partial": partial}
        return self.call("finish", plan=plan, confirm=confirm, current=current)

    def kill(self):
        """Ends it at once; everybody who waits gets SearchEnded."""
        self._process.kill()
        self.close()

    def close(self):
        """Ends the process; with ``--index`` it saves first."""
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


@dataclass(frozen=True)
class Texts:
    """What a search looks through: the entries of one view, by key, as they were when the search began.

    ``view`` names who asks ('find', 'palette'); each view has its own copy in the engine. Equal ``stamp``s promise equal
    entries, so nothing is compared again. An entry has what ``subtitle_text_targets.TextEntry`` has.
    """
    view: str
    project_id: str
    stamp: object
    entries: dict
    speakers: tuple = ()        # (id, name)
    events: tuple = ()          # sound events, as the contract writes them


@dataclass
class _Held:
    project_id: str
    epoch: str = field(default_factory=lambda: uuid4().hex)
    revision: int = 0
    stamp: object = None
    entries: dict = field(default_factory=dict)
    speakers: tuple = ()
    events: tuple = ()


def _row(entry):
    target, start = entry.target, max(0, int(entry.start_ms))
    return {"cue_id": target.cue_id, "text": entry.text, "start_ms": start, "end_ms": max(start, int(entry.end_ms)),
            "speaker_id": entry.speaker_id or "", "layer": target.layer, "storage": target.storage,
            "language": target.language or "", "track_id": target.track_id or ""}


def _never():
    return False


class CaptionSearch:
    """One search program, and what it knows. One question at a time; a program that ends is started again once."""

    def __init__(self, path=None):
        self._path = path
        self._turn = threading.Lock()
        self._client: SubtitleSearch | None = None
        self._held: dict[str, _Held] = {}
        self._terms: tuple = ()

    # ------------------------------------------------------------ questions
    def find(self, texts: Texts, find: dict, *, keys=None, limit=None, terms=(), cancelled=_never) -> dict:
        """Every result for one condition of the contract, or the first ``limit``, in the order of time.
        ``keys``: only in these texts."""
        def look(client):
            query = {"find": find, "scope": {"projects": [texts.view]}, "limit": limit or PAGE, "expect": [self._expect(texts)]}
            if keys is not None:
                query["scope"]["keys"] = list(keys)
            answer = self._answered(client, cancelled, "search", query=query)
            page = answer
            while limit is None and page.get("cursor"):
                page = self._answered(client, cancelled, "search", query={**query, "cursor": page["cursor"]})
                answer["results"] += page["results"]
            return answer
        return self._ask(texts, terms, cancelled, look)

    def ask(self, texts: Texts, question: str, *, at_ms=0, key=None, limit=50, terms=(), cancelled=_never) -> dict:
        """Reads a sentence and answers it: {'understood': …, 'answer': …}."""
        def look(client):
            moment = {"project_id": texts.view, "at_ms": max(0, int(at_ms)), "key": key, "scope": {"projects": [texts.view]}}
            reply = self._wait(client, cancelled, "ask", question=question, moment=moment, limit=limit)
            self._check(reply["answer"])
            return reply
        return self._ask(texts, terms, cancelled, look)

    def close(self):
        client, self._client = self._client, None
        self._held.clear()
        self._terms = ()
        if client is not None:
            client.kill()

    # ------------------------------------------------------------ the program
    def _ask(self, texts, terms, cancelled, look):
        with self._waited_turn(cancelled):
            for last in (False, True):
                try:
                    client = self._started()
                    self._bring(client, texts, cancelled)
                    self._teach(client, tuple(terms), cancelled)
                    return look(client)
                except SearchEnded:
                    self.close()
                    if last or cancelled():
                        raise

    @contextmanager
    def _waited_turn(self, cancelled):
        while not self._turn.acquire(timeout=0.05):
            if cancelled():
                raise SearchCancelled
        try:
            if cancelled():
                raise SearchCancelled
            yield
        finally:
            self._turn.release()

    def _started(self):
        if self._client is None:
            path = self._path or program()
            if path is None:
                raise SearchFailed("the search program is not installed")
            try:
                self._client = SubtitleSearch(path)
            except OSError as error:
                raise SearchFailed(f"the search program does not start: {error}") from error
        return self._client

    def _wait(self, client, cancelled, do, **fields):
        future, deadline, told = client.send(do, **fields), monotonic() + PATIENCE_S, False
        while True:
            try:
                return future.result(0.05)
            except NotYet:
                if not told and cancelled():
                    client.cancel(future)       # its short answer still comes, so the program can be used again
                    told = True
                if monotonic() > deadline:
                    self.close()
                    raise SearchFailed("the search program does not answer") from None

    def _answered(self, client, cancelled, do, **fields):
        return self._check(self._wait(client, cancelled, do, **fields))

    @staticmethod
    def _check(answer):
        if answer["status"] == "ok":
            return answer
        if answer["status"] == "cancelled":
            raise SearchCancelled
        if answer["status"] in ("stale", "cursor_expired"):
            raise SearchEnded(answer.get("error") or answer["status"])
        raise SearchFailed(answer.get("error") or answer["status"])

    # ------------------------------------------------------------ what it knows
    def _expect(self, texts):
        held = self._held[texts.view]
        return {"project_id": texts.view, "epoch": held.epoch, "revision": held.revision}

    def _bring(self, client, texts, cancelled):
        """The engine's copy of a view becomes ``texts``; only what differs is sent."""
        held = self._held.get(texts.view)
        if held is None or held.project_id != texts.project_id:
            held = self._held[texts.view] = _Held(texts.project_id)
            self._applied(self._wait(client, _never, "update", update={"op": "drop", "project_id": texts.view}))
            self._applied(self._wait(client, _never, "update", update={
                "op": "reconcile", "project": {"project_id": texts.view, "epoch": held.epoch, "revision": 0}, "rows": []}))
        if held.stamp is not None and held.stamp == texts.stamp:
            return
        held.stamp = None
        changes = [(key, None) for key in held.entries if key not in texts.entries]
        for key, entry in texts.entries.items():
            known = held.entries.get(key)
            if known is None or known is not entry and known != entry:
                changes.append((key, entry))
        for start in range(0, len(changes), CHUNK):
            if cancelled():
                raise SearchCancelled           # what was sent so far is known; the next search goes on from there
            part = changes[start:start + CHUNK]
            self._apply(client, texts.view, held, [
                {"op": "remove", "key": key} if entry is None else {"op": "put", "row": _row(entry)} for key, entry in part])
            for key, entry in part:
                if entry is None:
                    del held.entries[key]
                else:
                    held.entries[key] = entry
        if held.speakers != texts.speakers:
            self._apply(client, texts.view, held, [{"op": "speakers", "speakers": [
                {"id": identity, "name": name} for identity, name in texts.speakers]}])
            held.speakers = texts.speakers
        if held.events != texts.events:
            self._apply(client, texts.view, held, [{"op": "events", "events": list(texts.events)}])
            held.events = texts.events
        held.stamp = texts.stamp

    def _apply(self, client, view, held, changes):
        self._applied(self._wait(client, _never, "update", update={
            "op": "apply", "project_id": view, "epoch": held.epoch, "base_revision": held.revision,
            "revision": held.revision + 1, "changes": changes}))
        held.revision += 1

    @staticmethod
    def _applied(result):
        if result["outcome"] == "out_of_sync":
            raise SearchEnded("the search program holds another state")
        if result["outcome"] != "applied":
            raise SearchFailed(result.get("message") or result["outcome"])

    def _teach(self, client, terms, cancelled):
        """``terms``: (name, category, other names, misheard-or-other names) of the project's glossaries."""
        if terms != self._terms:
            self._wait(client, cancelled, "glossary", rows={"terms": [
                {"canonical": name, "category": category,
                 "aliases": [{"text": alias, "kind": "alias"} for alias in other] + list(plain)}
                for name, category, other, plain in terms]})
            self._terms = terms


def glossary_terms(glossary_ids) -> tuple:
    """The confirmed names of these glossaries that have other spellings or a category."""
    from ..glossary.terminology import snapshot_glossaries
    import subtitle_core as legacy
    return tuple((term.canonical, term.category, tuple(term.legal_aliases), tuple(term.aliases))
                 for library in snapshot_glossaries(legacy, glossary_ids).libraries for term in library.terms
                 if term.confirmed and (term.aliases or term.legal_aliases or term.category not in ("", "其他")))


_shared: CaptionSearch | None = None
_making = threading.Lock()


def shared() -> CaptionSearch:
    """The one of this application, started by its first search and ended with the application."""
    global _shared
    with _making:
        if _shared is None:
            _shared = CaptionSearch()
            atexit.register(_shared.close)
        return _shared
