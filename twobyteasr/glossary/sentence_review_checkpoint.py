"""Hashed, per-document retry scopes. Text and suggestions stay in their existing stores."""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
import os
import sqlite3
import time
from uuid import uuid4

from ..providers import ai_journal
from ..runtime_paths import get_runtime_paths
from ..storage.sqlite_paths import read_only_uri


def path():
    return get_runtime_paths().cache_root / "sentence-review-v1.sqlite3"


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def _scope(project, project_path):
    if not project_path or not getattr(project, "project_id", ""):
        return None
    media = getattr(project, "media", None)
    return _digest([project.project_id, os.path.normcase(os.path.abspath(project_path)),
                    str(getattr(media, "path", "")), getattr(media, "duration_ms", 0)])


def restore(project, project_path, lines):
    """Read-only, never dispatch work. A crash in flight requires manual verification."""
    scope = _scope(project, project_path)
    retry, uncertain = set(), set()
    if not scope:
        return retry, uncertain
    try:
        db = path()
        if not db.is_file():
            return retry, uncertain
        with closing(sqlite3.connect(read_only_uri(db), uri=True, timeout=.02)) as conn:
            waiting = {token: (state, program) for token, state, program in conn.execute(
                "SELECT question, state, program FROM pending WHERE scope=?", (scope,))}
    except (OSError, sqlite3.Error):
        return retry, uncertain
    if not waiting:
        return retry, uncertain
    # The page's previous rows can outlive a trim, a speaker change or a
    # manual edit. A matching digest of that stale view is not sufficient.
    current = {c.id: (c.speaker_id or "", c.start_ms, c.end_ms, c.text) for c in project.cues}
    running = {}
    for line in lines:
        if current.get(line[0]) != tuple(line[1:]):
            continue
        item = waiting.get(_digest(line))
        if not item:
            continue
        state, program = item
        if state == "queued":
            if program not in running:
                running[program] = ai_journal.alive(program)
            if running[program]:
                continue
            state = "retry"
        (retry if state == "retry" else uncertain).add(line[0])
    return retry, uncertain


class SentenceRun:
    """Write-ahead scope for one worker. Newer workers supersede only the rows they claim."""

    def __init__(self, project, project_path, lines):
        self.scope = _scope(project, project_path)
        self.run = uuid4().hex
        self.positions = {row[0]: i for i, row in enumerate(lines)}
        self.position = self.first = 0
        self.error = False
        self.blocked = set()
        self.lines = lines
        self.unsettled = set(self.positions)
        if not self.scope or not lines:
            self.scope = None
            return
        try:
            db = path()
            db.parent.mkdir(parents=True, exist_ok=True)
            self.db = db
            with closing(sqlite3.connect(db, timeout=.4)) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("""CREATE TABLE IF NOT EXISTS pending (
                    scope TEXT, cue TEXT, question TEXT, request TEXT, position INTEGER,
                    program TEXT, state TEXT, created INTEGER, PRIMARY KEY(scope,cue,question))""")
                conn.execute("""CREATE INDEX IF NOT EXISTS review_progress
                                ON pending(scope,request,state,position)""")
                now = int(time.time())
                conn.execute("DELETE FROM pending WHERE state='retry' AND created < ?",
                             (now - 86400 * ai_journal.KEEP_DAYS,))
                current = {q: (state, program) for q, state, program in conn.execute(
                    "SELECT question,state,program FROM pending WHERE scope=?", (self.scope,))}
                self.lines = []
                claims = []
                running = {}
                for row in lines:
                    identity = _digest(row)
                    state, program = current.get(identity, ('retry', ''))
                    if state == "queued":
                        if program not in running:
                            running[program] = ai_journal.alive(program)
                        if not running[program]:
                            state = "retry"  # crashed before declaring a send
                    if state != "retry":
                        self.blocked.add(row[0])
                        continue
                    claims.append((self.scope, _digest(row[0]), identity, self.run,
                                   len(self.lines), ai_journal._program, "queued", now))
                    self.lines.append(row)
                self.unsettled.difference_update(self.blocked)
                self.questions = [claim[2] for claim in claims]
                conn.executemany("INSERT OR REPLACE INTO pending VALUES (?,?,?,?,?,?,?,?)", claims)
        except (OSError, sqlite3.Error):
            self.error = True

    def _update(self, operation):
        if self.scope is None or self.error:
            return
        try:
            with closing(sqlite3.connect(self.db, timeout=.4)) as conn, conn:
                operation(conn)
        except (OSError, sqlite3.Error):
            self.error = True

    def start(self, stop):
        def begin(conn):
            conn.execute("BEGIN IMMEDIATE")
            # A smaller stop follows an explicit local context rejection.
            if stop < self.position:
                conn.execute("""UPDATE pending SET state='queued' WHERE scope=? AND request=?
                                AND state='sent' AND position>=?""", (self.scope, self.run, stop))
            conn.execute("""UPDATE pending SET state='sent' WHERE scope=? AND request=?
                            AND state='queued' AND position<?""", (self.scope, self.run, stop))
            claimed = {r[0] for r in conn.execute(
                "SELECT question FROM pending WHERE scope=? AND request=? AND state='sent' AND position<?",
                (self.scope, self.run, stop))}
            expected = {self.questions[i] for i in range(self.first, min(stop, len(self.lines)))
                        if self.lines[i][0] in self.unsettled}
            if not expected or claimed != expected:
                raise sqlite3.IntegrityError("Sentence review lease no longer owns this batch")
        self._update(begin)
        self.position = stop

    def settle(self, report):
        def save(conn):
            def keys(ids):
                return ((self.scope, self.run, _digest(key)) for key in ids if key in self.positions)
            conn.executemany("DELETE FROM pending WHERE scope=? AND request=? AND cue=? AND state='sent'",
                             keys(report.completed))
            for state, ids in (("retry", report.retryable), ("unknown", report.uncertain)):
                conn.executemany("UPDATE pending SET state=? WHERE scope=? AND request=? AND cue=?",
                                 ((state, *key) for key in keys(ids)))
        self._update(save)
        self.unsettled.difference_update(report.completed, report.uncertain, report.retryable)
        while self.first < len(self.lines) and self.lines[self.first][0] not in self.unsettled:
            self.first += 1

    def finish(self):
        self._update(lambda conn: conn.execute(
            """UPDATE pending SET state=CASE state WHEN 'queued' THEN 'retry' ELSE 'unknown' END
               WHERE scope=? AND request=? AND state IN ('sent','queued')""", (self.scope, self.run)))
