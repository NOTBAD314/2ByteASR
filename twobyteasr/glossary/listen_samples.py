"""Confirmed listen-check samples in their own SQLite file beside 兔白记忆. No Qt, no project, no undo stack.

One sample is one place in one recording (media, audio stream, source range
within 0.15 s, the doubted text) however often it is recognised or decided
again. Every change of what a sample says is a new row state with the learning
version it was born in, so an earlier version can be restored. Decisions are
kept beside the samples: a taken-back decision puts the one before it back in
force. docs/architecture/listen-check-learning.md describes the tables.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

from .adaptive_intent import digest

SCHEMA = 3
FORMAT, FORMAT_VERSION = "2byteasr-listen-samples", 1
PLACE_SLACK_MS = 150
DECISIONS_KEPT = 16                 # per place, of those in force and of the others; the one in force is never dropped
SHADOW_KEPT = 20000
SUGGESTIONS_KEPT = 5000
FORGOTTEN_KEPT = 20000
AUDIO_CLIP_BYTES = 256 * 1024       # one clip: about 8 s of 16 kHz mono 16-bit sound
AUDIO_TOTAL_BYTES = 64 * 1024 * 1024
ORIGINS = ("user", "import", "synthetic")
JSON_FIELDS = ("others", "features", "glossary", "scope")
FIELDS = ("id", "dedupe", "place", "valid", "disabled", "origin", "decision_id", "decision", "intent", "polarity",
          "item", "kind", "position", "project", "cue", "media", "stream", "clock", "start_ms", "end_ms",
          "suspect", "sound", "before", "after", "original", "corrected", "source", "target",
          "model", "model_version", "policy", "others", "features", "speaker", "reliability", "streamer", "game",
          "language", "glossary", "scope", "confirmations", "created", "updated", "made_at", "reason_code")
_DEFAULTS = dict(valid=1, disabled=0, origin="user", polarity=0, stream=0, start_ms=-1, end_ms=-1, suspect="",
                 sound="", media="", confirmations=1)


class Newer(ValueError):
    """Written by a later program: left exactly as it is."""


class Damaged(ValueError):
    """The file is there and holds no store: cut to nothing, or never finished. It may have held protections."""


class Missing(FileNotFoundError):
    """A reader asked for a store nobody has written yet."""


def path_for_samples():
    from ..runtime_paths import user_data_root
    return Path(user_data_root()) / "adaptive-asr" / "listen-samples.sqlite3"


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def now():
    return int(time.time())


def place_of(media, stream, project):
    """Where a range is counted: one audio stream of one recording, or the project when the recording is unknown."""
    stream = int(stream or 0)
    return f"{media}:{stream}" if media else f"project:{project or ''}" + (f":{stream}" if stream else "")


def _v1(db):
    for sql in (
        "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE samples(
            row INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL, dedupe TEXT NOT NULL, place TEXT NOT NULL,
            born INTEGER NOT NULL, died INTEGER, valid INTEGER NOT NULL DEFAULT 1, disabled INTEGER NOT NULL DEFAULT 0,
            origin TEXT NOT NULL DEFAULT 'user', decision_id TEXT, decision TEXT NOT NULL, intent TEXT NOT NULL,
            polarity INTEGER NOT NULL DEFAULT 0, item TEXT, kind TEXT, position TEXT, project TEXT, cue TEXT,
            media TEXT NOT NULL DEFAULT '', stream INTEGER NOT NULL DEFAULT 0, clock TEXT,
            start_ms INTEGER NOT NULL DEFAULT -1, end_ms INTEGER NOT NULL DEFAULT -1,
            suspect TEXT NOT NULL DEFAULT '', sound TEXT NOT NULL DEFAULT '', before TEXT, after TEXT,
            original TEXT, corrected TEXT, source TEXT, target TEXT, model TEXT, model_version TEXT, policy TEXT,
            others TEXT, features TEXT, speaker TEXT, reliability REAL, streamer TEXT, game TEXT, language TEXT,
            glossary TEXT, scope TEXT, confirmations INTEGER NOT NULL DEFAULT 1, created INTEGER, updated INTEGER,
            made_at TEXT)""",
        "CREATE UNIQUE INDEX sample_live ON samples(dedupe) WHERE died IS NULL",
        "CREATE INDEX sample_place ON samples(place, suspect, start_ms) WHERE died IS NULL",
        "CREATE INDEX sample_sound ON samples(sound) WHERE died IS NULL",
        "CREATE INDEX sample_id ON samples(id)",
        "CREATE INDEX sample_span ON samples(born, died)",
        """CREATE TABLE decisions(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, dedupe TEXT NOT NULL, sample TEXT,
            item TEXT, project TEXT, decision TEXT, intent TEXT, made_by TEXT, made_at TEXT,
            learned INTEGER NOT NULL DEFAULT 0, reason TEXT, state TEXT NOT NULL DEFAULT 'active',
            version INTEGER NOT NULL, revoked_at INTEGER, payload TEXT, recorded INTEGER)""",
        "CREATE INDEX decision_place ON decisions(dedupe, seq)",
        """CREATE TABLE versions(version INTEGER PRIMARY KEY, created INTEGER NOT NULL, action TEXT NOT NULL,
            detail TEXT, undone INTEGER NOT NULL DEFAULT 0)""",
    ):
        db.execute(sql)
    db.execute("INSERT INTO meta VALUES('epoch',?)", (uuid.uuid4().hex,))
    db.execute("INSERT INTO meta VALUES('version','0')")
    db.execute("INSERT INTO meta VALUES('created',?)", (str(now()),))


def _v2(db):
    """Shadow predictions and the optional short sound clips."""
    for sql in (
        """CREATE TABLE shadow(
            id INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT NOT NULL, place TEXT, start_ms INTEGER, suspect TEXT,
            project TEXT, fit TEXT NOT NULL, version INTEGER, state TEXT, probability REAL, verdict TEXT, basis TEXT,
            created INTEGER, outcome TEXT, UNIQUE(item, fit))""",
        "CREATE INDEX shadow_place ON shadow(place, suspect, start_ms)",
        """CREATE TABLE audio(sample TEXT PRIMARY KEY, format TEXT NOT NULL, seconds REAL, bytes INTEGER NOT NULL,
            data BLOB NOT NULL, created INTEGER NOT NULL)""",
    ):
        db.execute(sql)


def _v3(db):
    """Shadow suggestions, offered terms, what the person had removed for good, and why a place was listed."""
    for sql in (
        "ALTER TABLE samples ADD COLUMN reason_code TEXT",
        "ALTER TABLE decisions ADD COLUMN off INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE suggestions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT NOT NULL, kind TEXT NOT NULL, place TEXT NOT NULL,
            start_ms INTEGER, suspect TEXT NOT NULL DEFAULT '', project TEXT, says TEXT NOT NULL, source TEXT, target TEXT,
            expected TEXT, cases INTEGER NOT NULL DEFAULT 0, basis TEXT, version INTEGER, created INTEGER,
            UNIQUE(item, kind))""",
        "CREATE INDEX suggestion_place ON suggestions(place, suspect, start_ms)",
        """CREATE TABLE offers(token TEXT PRIMARY KEY, sample TEXT NOT NULL, truth TEXT NOT NULL,
            offered INTEGER NOT NULL DEFAULT 0)""",
        "CREATE TABLE forgotten(seq INTEGER PRIMARY KEY AUTOINCREMENT, decision TEXT NOT NULL UNIQUE)",
        # An answer without a recording belongs to one audio track of the project, not to all of them.
        "UPDATE samples SET place=place||':'||stream WHERE media='' AND stream!=0 AND place='project:'||coalesce(project,'')",
        # What 「撤销最近一次学习」 took back used to look like an undo in the project, which a redo puts back.
        """UPDATE decisions SET state='withdrawn' WHERE state='revoked'
           AND revoked_at IN (SELECT version FROM versions WHERE action='undo')""",
    ):
        db.execute(sql)
    # The switch used to be looked up in the version list; now each answer carries it.
    for (key, payload) in db.execute("SELECT id,payload FROM decisions WHERE payload IS NOT NULL").fetchall():
        if json.loads(payload).get("disabled"):
            db.execute("UPDATE decisions SET off=1 WHERE id=?", (key,))
    for version, action, detail in db.execute("""SELECT version,action,detail FROM versions WHERE undone=0
                                                 AND action IN ('disable','enable') ORDER BY version""").fetchall():
        db.execute("""UPDATE decisions SET off=? WHERE version<? AND dedupe IN (SELECT dedupe FROM samples WHERE id=?)""",
                   (int(action == "disable"), version, json.loads(detail)["sample"]))
    for row in db.execute("""SELECT d.id,s.id,s.original,s.corrected FROM samples s JOIN decisions d ON d.dedupe=s.dedupe
                             WHERE s.died IS NULL AND s.intent='TERMINOLOGY' AND d.intent='TERMINOLOGY' AND d.learned=1
                             AND d.made_by='user' AND d.state='active'""").fetchall():
        db.execute("INSERT OR IGNORE INTO offers VALUES(?,?,?,1)", (offer_token(row[0]), row[1], digest(row[2], row[3])))


def offer_token(decision_id):
    """The name under which a term of this decision stands in the glossary's review list."""
    return "listen-" + str(decision_id)[:24]


_STEPS = (_v1, _v2, _v3)


def _create(path):
    """A complete empty store appears at ``path`` in one move, or none does: a file there is never a half-made one."""
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.new")
    try:
        db = sqlite3.connect(temporary, isolation_level=None)
        try:
            db.execute("BEGIN")
            for step in _STEPS:
                step(db)
            db.execute(f"PRAGMA user_version={SCHEMA}")
            db.execute("COMMIT")
        finally:
            db.close()
        for suffix in ("-wal", "-shm"):         # of a store that was taken away: it would be replayed into this one
            if not path.exists():
                Path(str(path) + suffix).unlink(missing_ok=True)
        try:
            if os.name == "nt":
                os.rename(temporary, path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            pass                                # another process was first: its store is the one
    finally:
        temporary.unlink(missing_ok=True)


# The person's own answer about a place, in force now: by the place itself, or by the item it was given on.
_OWN = "s.died IS NULL AND s.valid=1 AND s.disabled=0 AND s.origin!='import'"
_HERE = (f"{_OWN} AND s.place=:place AND (s.suspect=:suspect AND :start_ms>=0 AND s.start_ms BETWEEN :start_ms-{PLACE_SLACK_MS} "
         f"AND :start_ms+{PLACE_SLACK_MS} OR s.item=:item)")
_ANSWER = f"""(SELECT CASE WHEN s.polarity>0 THEN 'extra' ELSE 'real' END FROM samples s WHERE {_OWN}
              AND s.intent IN ('ASR_INSERTION','ASR_CORRECT_KEEP') AND s.place=p.place AND s.suspect=p.suspect
              AND s.start_ms BETWEEN p.start_ms-{PLACE_SLACK_MS} AND p.start_ms+{PLACE_SLACK_MS} LIMIT 1)"""


class Store:
    """One connection to the samples file. listen_learning keeps one per process and lends it out."""

    def __init__(self, path=None, *, create=True, shared=False):
        """``shared``: the owner lends this connection to several threads, one at a time, under its own lock."""
        self.path = Path(path) if path is not None else path_for_samples()
        if not self.path.is_file():
            if not create:
                raise Missing(str(self.path))
            self.path.parent.mkdir(parents=True, exist_ok=True)      # before connecting: the test guard watches mkdir
            _create(self.path)
        elif not self.path.stat().st_size:
            raise Damaged("学习样本库的文件是空的，里面的样本已经丢失。")      # never opened: SQLite would make it a fresh store
        self.db = sqlite3.connect(self.path, timeout=.65, isolation_level=None, check_same_thread=not shared)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA secure_delete=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self._migrate()
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self, *, write=True):
        self.db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield self.db
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _migrate(self):
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA:
            raise Newer("学习样本库由较新的版本写入，未改动原内容。")
        if version == SCHEMA:
            return
        if not version:                             # _create leaves no such file behind
            raise Damaged("学习样本库的文件里没有样本库。")
        with self.transaction() as db:
            # Another process may have finished the same upgrade while this one waited for the lock.
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for step in _STEPS[version:]:
                step(db)
            db.execute(f"PRAGMA user_version={SCHEMA}")

    # ---- small values ---------------------------------------------------------------------------

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, dumps(value)))

    def version(self):
        return int(self.get("version", 0))

    def epoch(self):
        row = self.db.execute("SELECT value FROM meta WHERE key='epoch'").fetchone()
        return row[0] if row else ""

    def state(self):
        """(epoch, learning version, settings revision): what a cached reading depends on."""
        return self.epoch(), self.version(), int(self.get("settings_revision", 0))

    def _step(self, action, **detail):
        version = self.version() + 1
        self.set("version", version)
        self.db.execute("INSERT INTO versions(version,created,action,detail) VALUES(?,?,?,?)",
                        (version, now(), action, dumps(detail) if detail else None))
        return version

    def settings(self):
        return dict(self.get("settings", {}) or {})

    def save_settings(self, values):
        with self.transaction():
            self.set("settings", values)
            self.set("settings_revision", int(self.get("settings_revision", 0)) + 1)

    # ---- rows -----------------------------------------------------------------------------------

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        item = dict(row)
        for key in JSON_FIELDS:
            if item.get(key) is not None:
                item[key] = json.loads(item[key])
        return item

    def _insert(self, fields, born):
        values = dict(_DEFAULTS, **{k: fields.get(k) for k in FIELDS if fields.get(k) is not None})
        for key in JSON_FIELDS:
            if values.get(key) is not None:
                values[key] = dumps(values[key])
        names = [k for k in FIELDS if k in values]
        self.db.execute(f"INSERT INTO samples({','.join(names)},born) VALUES({','.join('?' for _ in names)},?)",
                        (*[values[k] for k in names], born))

    def _live(self, dedupe):
        return self.db.execute("SELECT * FROM samples WHERE dedupe=? AND died IS NULL", (dedupe,)).fetchone()

    def find(self, place, suspect, start_ms, end_ms, *, anchor=""):
        """The sample in force at this place, or None. Without a range the anchor (the item) names the place."""
        if start_ms is None or start_ms < 0:
            return self._live(digest("listen", place, suspect, "anchor", anchor))
        return self.db.execute(
            """SELECT * FROM samples WHERE died IS NULL AND place=? AND suspect=?
               AND start_ms BETWEEN ? AND ? AND end_ms BETWEEN ? AND ? ORDER BY abs(start_ms-?) LIMIT 1""",
            (place, suspect, start_ms - PLACE_SLACK_MS, start_ms + PLACE_SLACK_MS,
             end_ms - PLACE_SLACK_MS, end_ms + PLACE_SLACK_MS, start_ms)).fetchone()

    @staticmethod
    def _truth(fields):
        return (fields.get("decision"), fields.get("intent"), fields.get("corrected"), fields.get("target"))

    def _log(self, decision, dedupe, sample, version, *, learned, payload=None):
        self.db.execute(
            """INSERT INTO decisions(id,dedupe,sample,item,project,decision,intent,made_by,made_at,learned,reason,
               version,payload,recorded,off) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (decision["id"], dedupe, sample, decision.get("item"), decision.get("project"), decision.get("decision"),
             decision.get("intent"), decision.get("made_by"), decision.get("made_at"), int(learned),
             decision.get("reason"), version, dumps(payload) if payload is not None else None, now(),
             int(bool(payload and payload.get("disabled")))))
        # A place decided again and again keeps its newest decisions only: those in force and those taken
        # back are counted apart, so trying an answer and undoing it many times never drops the one that stands.
        for test in ("state='active'", "state!='active'"):
            self.db.execute(
                f"""DELETE FROM decisions WHERE dedupe=? AND {test} AND seq NOT IN
                   (SELECT seq FROM decisions WHERE dedupe=? AND {test} ORDER BY made_by IS 'import', seq DESC LIMIT ?)""",
                (dedupe, dedupe, DECISIONS_KEPT))

    def _forgotten(self, decision_id):
        """Whether the person deleted what this decision taught: a redo in the project does not teach it again."""
        return self.db.execute("SELECT 1 FROM forgotten WHERE decision=?", (decision_id,)).fetchone() is not None

    def _drop_decisions(self, rows):
        for row in rows:
            self.db.execute("DELETE FROM decisions WHERE id=?", (row["id"],))
            if row["made_by"] != "import":
                self.db.execute("INSERT OR IGNORE INTO forgotten(decision) VALUES(?)", (row["id"],))
        self.db.execute("DELETE FROM forgotten WHERE seq<=(SELECT max(seq) FROM forgotten)-?", (FORGOTTEN_KEPT,))

    def _outdate(self, live):
        """A measured answer stops counting or is about to say something else: the shadow model learned from it."""
        if live["valid"] and not live["disabled"] and live["features"] is not None:
            model = self.get("model")
            if model and not model.get("stale"):
                self.set("model", dict(model, stale=True))

    def _enforce(self, dedupe, version):
        """Make the place's sample say what its newest decision in force says."""
        live = self._live(dedupe)
        # An answer given on this machine stands above an imported one, whichever came later.
        top = self.db.execute("""SELECT * FROM decisions WHERE dedupe=? AND state='active'
                                 ORDER BY made_by IS 'import', seq DESC LIMIT 1""", (dedupe,)).fetchone()
        wanted = top["id"] if top else None
        if live is not None and live["decision_id"] == wanted and (top is None or bool(live["valid"]) == bool(top["learned"])):
            return live["id"]
        template = self._decode(live)
        if live is not None:
            self._outdate(live)
            self.db.execute("UPDATE samples SET died=? WHERE row=?", (version, live["row"]))
        if top is not None and top["learned"]:
            fields = json.loads(top["payload"])
            sample = template["id"] if template else (top["sample"] or uuid.uuid4().hex)
            # 「停用」 covered every answer the place had by then, so undo and redo never turn one on again.
            # An answer given later is a new one and counts.
            fields.update(id=sample, dedupe=dedupe, valid=1, disabled=top["off"],
                          decision_id=top["id"], updated=now())
            self._insert(fields, version)
            return fields["id"]
        if template is not None:
            template.update(valid=0, decision_id=wanted, updated=now())
            self._insert(template, version)
            return template["id"]
        return None

    def put(self, fields, decision):
        """Record a learning decision. Returns (sample id, "added" | "replaced" | "same" | "restored").

        (None, "taken_back"): the person took this very decision's learning back or deleted it; undo and
        redo in a project send it again and do not bring it back. ``fields``: the sample's columns (FIELDS)
        without id and dedupe. ``decision``: id, item, project, decision, intent, made_by, made_at.
        """
        with self.transaction():
            return self._put(fields, decision)

    def _put(self, fields, decision):
        db = self.db
        known = db.execute("SELECT * FROM decisions WHERE id=?", (decision["id"],)).fetchone()
        if self._forgotten(decision["id"]) or known is not None and known["state"] not in ("active", "revoked"):
            return None, "taken_back"
        if known is not None and known["learned"]:
            if known["state"] == "active":
                live = self._live(known["dedupe"])
                return (live["id"] if live else known["sample"]), "same"
            return self._restore(known), "restored"
        if known is not None:               # it taught nothing the first time (the feature was off): now it does
            db.execute("DELETE FROM decisions WHERE id=?", (known["id"],))
        place = fields["place"]
        live = self.find(place, fields.get("suspect", ""), fields.get("start_ms"), fields.get("end_ms"),
                         anchor=fields.get("item") or "")
        payload = {k: fields.get(k) for k in FIELDS if fields.get(k) is not None and k not in ("id", "dedupe")}
        if live is None:
            start = fields.get("start_ms")
            dedupe = (digest("listen", place, fields.get("suspect", ""), start, fields.get("end_ms"))
                      if start is not None and start >= 0 else
                      digest("listen", place, fields.get("suspect", ""), "anchor", fields.get("item") or ""))
            if self._live(dedupe) is not None:      # a range that drifted back onto an older anchor
                dedupe = digest("listen", dedupe, uuid.uuid4().hex)
            sample = uuid.uuid4().hex
            version = self._step("add", sample=sample)
            payload["created"] = payload["updated"] = now()
            self._log(decision, dedupe, sample, version, learned=True, payload=payload)
            self._insert(dict(payload, id=sample, dedupe=dedupe, decision_id=decision["id"]), version)
            return sample, "added"
        sample, dedupe = live["id"], live["dedupe"]
        payload["created"] = live["created"]
        payload["updated"] = now()
        if (live["valid"] and not live["disabled"] and live["origin"] == fields.get("origin", "user")
                and self._truth(self._decode(live)) == self._truth(fields)):
            # The same answer again (the recording was recognised or checked once more): one sample,
            # with the newest evidence. The learning version stays: nothing new was learned. The decision
            # belongs to the step that first gave this answer, so undo_learning takes them back together.
            payload["confirmations"] = int(live["confirmations"] or 1) + 1
            first = db.execute("SELECT version FROM decisions WHERE id=?", (live["decision_id"],)).fetchone()
            self._log(decision, dedupe, sample, first[0] if first else self.version(), learned=True, payload=payload)
            columns = [k for k in payload if k != "created"]
            values = [dumps(payload[k]) if k in JSON_FIELDS else payload[k] for k in columns]
            db.execute(f"UPDATE samples SET {','.join(k + '=?' for k in columns)},decision_id=? WHERE row=?",
                       (*values, decision["id"], live["row"]))
            return sample, "same"
        version = self._step("replace", sample=sample)
        self._log(decision, dedupe, sample, version, learned=True, payload=payload)
        self._enforce(dedupe, version)
        return sample, "replaced"

    def standing(self, place, suspect, start_ms, end_ms, answer, *, anchor=""):
        """The id of the sample at a place that already gives this answer, or None.

        ``answer``: decision, intent, corrected, target and polarity of the new decision. Two answers about
        the sound agree when they hear the same (said / not said); any other answer has to be the same writing.
        """
        live = self.find(place, suspect, start_ms, end_ms, anchor=anchor)
        if live is None or not live["valid"]:
            return None
        heard = answer.get("polarity") or 0
        same = live["polarity"] == heard if heard or live["polarity"] else self._truth(dict(live)) == self._truth(answer)
        return live["id"] if same else None

    def supersede(self, place, suspect, start_ms, end_ms, decision, *, anchor=""):
        """A decision that teaches nothing was made at a place: a sample there stops counting. True when one did."""
        with self.transaction() as db:
            known = db.execute("SELECT * FROM decisions WHERE id=?", (decision["id"],)).fetchone()
            if known is not None and known["state"] == "active":
                return True
            if known is not None and not known["learned"]:
                if known["state"] == "revoked":
                    self._restore(known)
                return True
            if known is not None:           # it was learned once and is made again while it may not be: only the "no" counts
                if known["state"] != "revoked":
                    return False
                db.execute("DELETE FROM decisions WHERE id=?", (known["id"],))
            live = self.find(place, suspect, start_ms, end_ms, anchor=anchor)
            if live is None or not live["valid"]:
                return False
            version = self._step("invalidate", sample=live["id"])
            self._log(decision, live["dedupe"], live["id"], version, learned=False)
            self._enforce(live["dedupe"], version)
            return True

    def revoke(self, decision_id):
        """Take a decision back (undo). The one before it is in force again. False when it is unknown."""
        with self.transaction() as db:
            row = db.execute("SELECT * FROM decisions WHERE id=? AND state='active'", (decision_id,)).fetchone()
            if row is None:
                return False
            version = self._step("revoke", decision=decision_id)
            db.execute("UPDATE decisions SET state='revoked',revoked_at=? WHERE id=?", (version, decision_id))
            self._enforce(row["dedupe"], version)
            return True

    def _restore(self, row):
        version = self._step("restore", decision=row["id"])
        self.db.execute("UPDATE decisions SET state='active',revoked_at=NULL WHERE id=?", (row["id"],))
        return self._enforce(row["dedupe"], version)

    def restore(self, decision_id):
        """Redo of a decision that was undone in the project. False when it is unknown, in force, or was
        taken back by 「撤销最近一次学习」, which a redo does not overrule."""
        with self.transaction() as db:
            row = db.execute("SELECT * FROM decisions WHERE id=? AND state='revoked'", (decision_id,)).fetchone()
            if row is None:
                return False
            self._restore(row)
            return True

    def disable(self, sample, disabled=True):
        with self.transaction() as db:
            live = db.execute("SELECT * FROM samples WHERE id=? AND died IS NULL", (sample,)).fetchone()
            if live is None or bool(live["disabled"]) == bool(disabled):
                return False
            version = self._step("disable" if disabled else "enable", sample=sample)
            self._outdate(live)
            db.execute("UPDATE samples SET died=? WHERE row=?", (version, live["row"]))
            self._insert(dict(self._decode(live), disabled=int(bool(disabled)), updated=now()), version)
            db.execute("UPDATE decisions SET off=? WHERE dedupe=?", (int(bool(disabled)), live["dedupe"]))
            return True

    def _erase(self, dedupe):
        """Remove one place for good, with everything that was kept about it."""
        rows = self.db.execute("SELECT DISTINCT id,place,suspect FROM samples WHERE dedupe=?", (dedupe,)).fetchall()
        self.db.execute("DELETE FROM samples WHERE dedupe=?", (dedupe,))
        self._drop_decisions(self.db.execute("SELECT id,made_by FROM decisions WHERE dedupe=?", (dedupe,)).fetchall())
        for row in rows:
            self.db.execute("DELETE FROM audio WHERE sample=?", (row["id"],))
            for table in ("shadow", "suggestions"):
                self.db.execute(f"DELETE FROM {table} WHERE place=? AND suspect=?", (row["place"], row["suspect"]))
            self._unsuggest(row["id"])

    def _unsuggest(self, sample):
        """A suggestion that quoted this sample goes with it."""
        self.db.execute("DELETE FROM suggestions WHERE instr(basis,?)>0", (dumps(sample),))

    def delete(self, sample):
        """Delete one sample for good. A rollback cannot bring it back."""
        with self.transaction() as db:
            row = db.execute("SELECT dedupe FROM samples WHERE id=? LIMIT 1", (sample,)).fetchone()
            if row is not None:
                self._erase(row["dedupe"])
                self._step("delete", sample=sample)
                self.set("model", None)
        if row is not None:
            self._empty_log()
        return row is not None

    def _empty_log(self):
        """Write the deletion into the file and empty the ``-wal`` file, which still holds the deleted text."""
        try:
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError:
            pass                                # another process is reading: the deletion stands, the next one empties it

    def clear(self, scope=None):
        """Delete everything, or what matches ``scope`` (streamer, game, model, model_version, project, media, language)."""
        count = self._clear(scope)
        self._empty_log()
        return count

    def _clear(self, scope):
        with self.transaction() as db:
            if not scope:
                count = db.execute("SELECT count(DISTINCT id) FROM samples").fetchone()[0]
                self._drop_decisions(db.execute("SELECT id,made_by FROM decisions ORDER BY seq").fetchall())
                for table in ("samples", "decisions", "shadow", "suggestions", "audio", "versions"):
                    db.execute(f"DELETE FROM {table}")
                db.execute("UPDATE meta SET value=? WHERE key='epoch'", (uuid.uuid4().hex,))
                version = self._step("clear", count=count)
                self.set("floor", version)
                self.set("model", None)
                self.set("baselines", [])
                return count
            names = [k for k in ("streamer", "game", "model", "model_version", "project", "media", "language") if scope.get(k)]
            if not names:
                return 0
            wanted = {k: str(scope[k]) for k in names}
            clause, values = " AND ".join(f"{k}=?" for k in names), list(wanted.values())
            places = [r[0] for r in db.execute(f"SELECT DISTINCT dedupe FROM samples WHERE {clause}", values)]
            count = 0
            version = self._step("clear", scope=wanted) if places else None
            for place in places:
                live = self._live(place)
                gone = live is None or all(str(live[k] or "") == v for k, v in wanted.items())
                # Another project (or model) may have answered the same place: its answer stays, or is in force again.
                mine = [r for r in db.execute("SELECT * FROM decisions WHERE dedupe=?", (place,))
                        if all(str((json.loads(r["payload"]) if r["payload"] else dict(r)).get(k) or "") == v
                               for k, v in wanted.items())]
                self._drop_decisions(mine)
                if db.execute("SELECT 1 FROM decisions WHERE dedupe=? AND learned=1 AND state!='rolled_back' LIMIT 1",
                              (place,)).fetchone() is None and gone:
                    self._erase(place)
                else:
                    sample = db.execute("SELECT id FROM samples WHERE dedupe=? LIMIT 1", (place,)).fetchone()[0]
                    db.execute(f"DELETE FROM samples WHERE dedupe=? AND {clause}", (place, *values))
                    if gone:
                        db.execute("DELETE FROM audio WHERE sample=?", (sample,))
                    self._unsuggest(sample)
                    self._enforce(place, version)
                count += gone
            if places:
                self.set("model", None)
            return count

    def rollback(self, version):
        """Return to the samples as they were at an earlier learning version. Deleted samples stay deleted.

        History is only added to: what was in force then is written again as the state of a new version, so a
        rollback can itself be rolled back. The decisions are made to agree with it.
        """
        with self.transaction() as db:
            current, floor = self.version(), int(self.get("floor", 0))
            version = int(version)
            if not floor <= version < current:
                raise ValueError("这个学习版本已经不存在。")
            then = {r["dedupe"]: r for r in db.execute(
                "SELECT * FROM samples WHERE born<=? AND (died IS NULL OR died>?)", (version, version)).fetchall()}
            live = {r["dedupe"]: r["row"] for r in db.execute("SELECT dedupe,row FROM samples WHERE died IS NULL").fetchall()}
            places = {r[0] for r in db.execute(
                "SELECT dedupe FROM decisions WHERE version>? OR revoked_at>?", (version, version)).fetchall()}
            places.update(d for d in {*then, *live} if d not in then or live.get(d) != then[d]["row"])
            step = self._step("rollback", to=version)
            db.execute("UPDATE versions SET undone=? WHERE version>? AND version<? AND undone=0", (step, version, step))
            db.execute("UPDATE versions SET undone=0 WHERE version<=? AND undone>?", (version, version))
            db.execute("UPDATE decisions SET state='rolled_back',revoked_at=coalesce(revoked_at,?) WHERE version>?", (step, version))
            db.execute("UPDATE decisions SET state='active',revoked_at=NULL WHERE version<=? AND revoked_at>?", (version, version))
            for place in sorted(places):
                self._return_to(place, then.get(place), live.get(place), step)
            self._sweep()
            self.set("baselines", [b for b in self.get("baselines", []) or [] if int(b.get("version", 0)) <= version])
            self.set("model", None)
            return step

    def _return_to(self, place, then, live, step):
        """Make one place say what its row ``then`` said (None: nothing), and its decisions agree with that row."""
        db = self.db
        if live != (then["row"] if then is not None else None):
            db.execute("UPDATE samples SET died=? WHERE row=?", (step, live))
            if then is not None:
                self._insert(self._decode(then), step)
        top = then["decision_id"] if then is not None else None
        if top and db.execute("SELECT 1 FROM decisions WHERE id=?", (top,)).fetchone() is None:
            if then["valid"]:               # trimmed since: the row itself says what was decided
                fields = {k: v for k, v in self._decode(then).items() if k in FIELDS and k not in ("id", "dedupe") and v is not None}
                self._log(dict(id=top, item=then["item"], project=then["project"], decision=then["decision"], intent=then["intent"],
                               made_by="import" if then["origin"] == "import" else "user", made_at=then["made_at"]),
                          place, then["id"], then["born"], learned=True, payload=fields)
            else:
                top = None
        if top:
            db.execute("UPDATE decisions SET state='active',revoked_at=NULL,off=? WHERE id=?", (then["disabled"], top))
        # Whatever would stand above it was undone at that time.
        for row in db.execute("SELECT id FROM decisions WHERE dedupe=? AND state='active' ORDER BY made_by IS 'import', seq DESC",
                              (place,)).fetchall():
            if row["id"] == top:
                break
            db.execute("UPDATE decisions SET state='revoked',revoked_at=? WHERE id=?", (step, row["id"]))

    def _sweep(self):
        """A kept clip never outlives its sample."""
        self.db.execute("DELETE FROM audio WHERE sample NOT IN (SELECT id FROM samples)")

    def newest_learning(self):
        """The learning version of the newest answer or import that is still in force, or None.

        What was undone in the project, answered otherwise since, or deleted is not in force.
        """
        return self.db.execute(
            """SELECT max(d.version) FROM samples s JOIN decisions d ON d.id=s.decision_id
               WHERE s.died IS NULL AND s.valid=1 AND d.learned=1 AND d.state='active'""").fetchone()[0]

    def undo_learning(self):
        """Take back the newest answer or import still in force, and nothing else. The new version, or None.

        When the place says exactly the same afterwards (one answer given twice and switched off both times),
        the answer below goes too: a step that is reported as undone has changed something.
        """
        with self.transaction() as db:
            version = None
            while (step := self.newest_learning()) is not None:
                version = version or self._step("undo", step=step)
                rows = db.execute("SELECT * FROM decisions WHERE version=? AND learned=1 AND state='active'", (step,)).fetchall()
                places = list(dict.fromkeys(row["dedupe"] for row in rows))
                before = [self._shown(place) for place in places]
                for row in rows:
                    self._take_back(row, version)
                for place in places:
                    self._enforce(place, version)
                if [self._shown(place) for place in places] != before:
                    break
            self._sweep()
            return version

    def _shown(self, dedupe):
        live = self._live(dedupe)
        return live and (self._truth(dict(live)), live["valid"], live["disabled"], live["origin"])

    def _take_back(self, row, version):
        if row["made_by"] != "import":
            self.db.execute("UPDATE decisions SET state='withdrawn',revoked_at=? WHERE id=?", (version, row["id"]))
            return
        # Somebody's file: nothing of it stays behind. An undone answer it had covered is listed again;
        # an answer still in force is put back by _enforce, which knows whether it was switched off since.
        self.db.execute("DELETE FROM samples WHERE dedupe=? AND decision_id=?", (row["dedupe"], row["id"]))
        self.db.execute("DELETE FROM decisions WHERE id=?", (row["id"],))
        if self._live(row["dedupe"]) is None:
            self.db.execute("UPDATE samples SET died=NULL WHERE row=(SELECT max(row) FROM samples WHERE dedupe=?) AND valid=0",
                            (row["dedupe"],))

    def baseline(self, streamer, model):
        """From now on the answers this streamer and model had so far count less (listen_learning.scope_weight)."""
        with self.transaction():
            version = self._step("recalibrate", streamer=streamer, model=model)
            lines = [b for b in self.get("baselines", []) or [] if (b.get("streamer"), b.get("model")) != (streamer, model)]
            self.set("baselines", lines + [dict(streamer=streamer, model=model, version=version)])
            self.set("model", None)
            return version

    def versions(self, limit=50):
        return [dict(r, detail=json.loads(r["detail"]) if r["detail"] else {}, undone=int(bool(r["undone"]))) for r in self.db.execute(
            "SELECT * FROM versions ORDER BY version DESC LIMIT ?", (int(limit),))]

    def samples(self, *, usable=True, limit=None, offset=0, where="", values=()):
        """Samples in force, newest first. ``usable``: only valid ones that the person has not switched off."""
        sql = "SELECT * FROM samples WHERE died IS NULL"
        if usable:
            sql += " AND valid=1 AND disabled=0"
        if where:
            sql += f" AND ({where})"
        sql += " ORDER BY updated DESC, row DESC"
        if limit is not None:
            sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
        return [self._decode(r) for r in self.db.execute(sql, tuple(values))]

    def sample(self, sample):
        return self._decode(self.db.execute("SELECT * FROM samples WHERE id=? AND died IS NULL", (sample,)).fetchone())

    def decision(self, decision_id):
        row = self.db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        return dict(row) if row else None

    def statistics(self, where="", values=()):
        clause = f" AND ({where})" if where else ""
        row = self.db.execute(f"""
            SELECT count(*) total,
                   sum(valid=1 AND disabled=0) usable,
                   sum(valid=1 AND disabled=0 AND intent='ASR_INSERTION') errors,
                   sum(valid=1 AND disabled=0 AND intent='ASR_CORRECT_KEEP') kept,
                   sum(valid=1 AND disabled=0 AND features IS NOT NULL AND origin!='import'
                       AND intent IN ('ASR_INSERTION','ASR_CORRECT_KEEP')) measured,
                   sum(valid=0) invalid, sum(disabled=1) disabled, sum(origin='synthetic') synthetic,
                   count(DISTINCT CASE WHEN valid=1 AND disabled=0 AND media!='' THEN media END) media,
                   max(updated) updated
            FROM samples WHERE died IS NULL{clause}""", tuple(values)).fetchone()
        result = {k: int(row[k] or 0) for k in row.keys()}
        result["by_intent"] = {r[0]: r[1] for r in self.db.execute(
            f"SELECT intent,count(*) FROM samples WHERE died IS NULL AND valid=1 AND disabled=0{clause} GROUP BY intent",
            tuple(values))}
        return result

    # ---- export and import ----------------------------------------------------------------------

    def export(self, path):
        """JSON lines: one header, then one sample in force per line (a switched-off one says so).

        No sound, no decision history, and nothing that was taken back.
        """
        rows = self.samples(usable=False, where="valid=1")
        target = Path(path)
        temporary = target.with_name(target.name + f".{uuid.uuid4().hex[:8]}.tmp")
        try:
            with open(temporary, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(dumps(dict(format=FORMAT, version=FORMAT_VERSION, schema=SCHEMA, exported=now(),
                                        count=len(rows), learning_version=self.version())) + "\n")
                for row in rows:
                    stream.write(dumps({k: row[k] for k in FIELDS if row.get(k) is not None and k != "decision_id"}) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink()
        return len(rows)

    def import_(self, path, accept):
        """Merge an exported file as one learning version. ``accept(row)`` returns the row to keep or None.

        A place where the person answered on this machine, or switched the sample off, keeps that
        (``kept_own``). An imported answer gives way to one that was given after its import.
        """
        added = replaced = skipped = kept_own = 0
        with open(path, encoding="utf-8-sig") as stream:
            header = json.loads(stream.readline() or "null")
            if not isinstance(header, dict) or header.get("format") != FORMAT:
                raise ValueError("这不是听校学习样本的导出文件。")
            if int(header.get("version", 0)) > FORMAT_VERSION:
                raise Newer("导出文件由较新的版本写出，无法导入。")
            lines = stream.readlines()
        with self.transaction():
            version = self._step("import", file=Path(path).name[:64])
            for line in lines:
                try:
                    row = accept(json.loads(line)) if line.strip() else None
                except (TypeError, ValueError, KeyError, RecursionError):
                    row = None
                if row is None:
                    skipped += bool(line.strip())
                    continue
                live = self.find(row["place"], row.get("suspect", ""), row.get("start_ms"), row.get("end_ms"),
                                 anchor=row.get("item") or "")
                if live is not None and self._own(live):
                    kept_own += 1
                    continue
                if live is not None and live["valid"] and int(live["updated"] or 0) >= int(row.get("updated") or 0):
                    skipped += 1
                    continue
                if live is not None and live["disabled"]:       # switched off here: a newer line does not switch it on
                    kept_own += 1
                    continue
                decision = dict(id="import:" + uuid.uuid4().hex, item=row.get("item"), project=row.get("project"),
                                decision=row.get("decision"), intent=row.get("intent"), made_by="import",
                                made_at=row.get("made_at"), reason="import")
                payload = {k: row[k] for k in FIELDS if row.get(k) is not None and k not in ("id", "dedupe", "decision_id")}
                if live is None:
                    start = row.get("start_ms", -1)
                    dedupe = (digest("listen", row["place"], row.get("suspect", ""), start, row.get("end_ms"))
                              if start is not None and start >= 0 else
                              digest("listen", row["place"], row.get("suspect", ""), "anchor", row.get("item") or ""))
                    if self._live(dedupe) is not None:
                        dedupe = digest("listen", dedupe, uuid.uuid4().hex)
                    sample = uuid.uuid4().hex
                    added += 1
                else:
                    dedupe, sample = live["dedupe"], live["id"]
                    replaced += 1
                self._log(decision, dedupe, sample, version, learned=True, payload=payload)
                self._enforce(dedupe, version)
        return dict(added=added, replaced=replaced, skipped=skipped, kept_own=kept_own, version=version)

    def _own(self, live):
        """Whether the person's own answer is in force at this place, also one that teaches nothing."""
        return bool(live["valid"] and live["origin"] == "user" or self.db.execute(
            "SELECT 1 FROM decisions WHERE dedupe=? AND state='active' AND made_by='user' LIMIT 1",
            (live["dedupe"],)).fetchone())

    # ---- shadow predictions ---------------------------------------------------------------------

    def log_shadow(self, rows):
        """Keep what the small model said about items, once per item and fit."""
        with self.transaction() as db:
            for row in rows:
                db.execute(
                    """INSERT OR IGNORE INTO shadow(item,place,start_ms,suspect,project,fit,version,state,probability,
                       verdict,basis,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (row["item"], row.get("place"), row.get("start_ms"), row.get("suspect"), row.get("project"),
                     row["fit"], row.get("version"), row.get("state"), row.get("probability"), row.get("verdict"),
                     dumps(row["basis"]) if row.get("basis") is not None else None, now()))
            db.execute("DELETE FROM shadow WHERE id<=(SELECT max(id) FROM shadow)-?", (SHADOW_KEPT,))

    def shadow(self, items=None, limit=200):
        """Predictions with the person's answer as it stands now (``outcome``: extra, real or None)."""
        sql = f"SELECT p.*,{_ANSWER} answer FROM shadow p"
        if items is None:
            rows = self.db.execute(f"{sql} ORDER BY p.id DESC LIMIT ?", (int(limit),))
        else:
            items = list(items)
            rows = self.db.execute(f"{sql} WHERE p.item IN ({','.join('?' for _ in items)}) ORDER BY p.id",
                                   items) if items else ()
        result = []
        for row in rows:
            row = dict(row, basis=json.loads(row["basis"]) if row["basis"] else None)
            result.append(dict(row, outcome=row.pop("answer")))
        return result

    def shadow_record(self):
        """How the newest prediction of each item compares with the person's answers that are in force now."""
        row = self.db.execute(f"""
            SELECT count(*) predicted, sum(answer IS NOT NULL) answered,
                   sum((answer='extra' AND probability>=.5) OR (answer='real' AND probability<.5)) agreed
            FROM (SELECT p.probability probability,{_ANSWER} answer FROM shadow p
                  WHERE p.id IN (SELECT max(id) FROM shadow WHERE state='ready' AND probability IS NOT NULL GROUP BY item))""").fetchone()
        return {k: int(row[k] or 0) for k in row.keys()}

    # ---- shadow suggestions ---------------------------------------------------------------------

    def _answers(self, places):
        """answered(item): whether the person's own answer about that place is in force. The rule of _HERE, read once."""
        known, given = {}, set()
        for place in places:
            for row in self.db.execute(f"SELECT s.suspect,s.start_ms,s.item FROM samples s WHERE {_OWN} AND s.place=?", (place,)):
                known.setdefault((place, row["suspect"]), []).append(row["start_ms"])
                given.add((place, row["item"]))

        def answered(item):
            start = item["start_ms"]
            return (item["place"], item["item"]) in given or start is not None and start >= 0 and any(
                abs(at - start) <= PLACE_SLACK_MS for at in known.get((item["place"], item["suspect"]), ()))
        return answered

    def log_suggestions(self, items, rows):
        """Keep what is suggested for ``items`` now. A place the person has answered keeps what was said before."""
        with self.transaction() as db:
            kept = {(row["item"], row["kind"]): row for row in rows}
            before = {(row["item"], row["kind"]): (row["place"], row["start_ms"], row["suspect"], row["says"], row["source"],
                                                   row["target"], row["expected"], row["cases"], row["basis"])
                      for row in db.execute("SELECT * FROM suggestions WHERE item IN (SELECT value FROM json_each(?))",
                                            (dumps([item["item"] for item in items]),))}
            answered = self._answers({item["place"] for item in items})
            for item in items:
                if answered(item):
                    continue
                for kind in ("similar", "correction"):
                    row = kept.get((item["item"], kind))
                    if row is None:
                        if (item["item"], kind) in before:
                            db.execute("DELETE FROM suggestions WHERE item=? AND kind=?", (item["item"], kind))
                        continue
                    if before.get((item["item"], kind)) == (item["place"], item["start_ms"], item["suspect"], row["says"], row.get("source"),
                                                            row.get("target"), row.get("expected"), row["cases"], dumps(row["basis"])):
                        continue                # the list was built again and says the same
                    db.execute("""INSERT INTO suggestions(item,kind,place,start_ms,suspect,project,says,source,target,expected,cases,
                                  basis,version,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                                  ON CONFLICT(item,kind) DO UPDATE SET place=excluded.place,start_ms=excluded.start_ms,
                                  suspect=excluded.suspect,says=excluded.says,source=excluded.source,target=excluded.target,
                                  expected=excluded.expected,cases=excluded.cases,basis=excluded.basis,version=excluded.version""",
                               (item["item"], kind, item["place"], item["start_ms"], item["suspect"], item.get("project"),
                                row["says"], row.get("source"), row.get("target"), row.get("expected"), row["cases"],
                                dumps(row["basis"]), self.version(), now()))
            db.execute("DELETE FROM suggestions WHERE id<=(SELECT max(id) FROM suggestions)-?", (SUGGESTIONS_KEPT,))

    def suggestions(self, limit=None):
        """Suggestions, newest first, each with the person's own answer in force now (``answer``: a sample row or None)."""
        names = ("id", "polarity", "intent", "corrected", "source", "target")
        columns = ",".join(f"s.{name} s_{name}" for name in names)
        condition = _HERE.replace(":place", "g.place").replace(":suspect", "g.suspect").replace(
            ":start_ms", "g.start_ms").replace(":item", "g.item")
        found = {}
        for row in self.db.execute(f"SELECT g.*,{columns} FROM suggestions g LEFT JOIN samples s ON {condition} "
                                   "ORDER BY g.id DESC, s.updated DESC"):
            if row["id"] not in found:
                entry = {k: row[k] for k in row.keys() if not k.startswith("s_")}
                entry["answer"] = {name: row["s_" + name] for name in names} if row["s_id"] else None
                found[row["id"]] = entry
                if limit is not None and len(found) >= limit:
                    break
        return list(found.values())

    # ---- terms offered to the glossary's review list ----------------------------------------------

    def offer(self, decision_id, sample, original, corrected):
        """Note that a confirmed term is to stand in the review list for as long as its sample counts."""
        self.db.execute("INSERT OR IGNORE INTO offers VALUES(?,?,?,0)",
                        (offer_token(decision_id), sample, digest(original, corrected)))

    def offers(self):
        """[(token, whether it stands in the list, the sample's row while it still says so or None)]"""
        result = []
        for row in self.db.execute("SELECT * FROM offers").fetchall():
            live = self.sample(row["sample"])
            # An imported row that says the same does not keep a term the person took back in the list.
            says = (live is not None and live["valid"] and not live["disabled"] and live["intent"] == "TERMINOLOGY"
                    and live["origin"] != "import"
                    and digest(live["original"], live["corrected"]) == row["truth"])
            result.append((row["token"], bool(row["offered"]), live if says else None))
        return result

    def offered(self, token, stands):
        """The review list now has this term, or has it no more; the note goes when nothing can bring it back."""
        self.db.execute("UPDATE offers SET offered=? WHERE token=?", (int(stands), token))
        self.db.execute("""DELETE FROM offers WHERE offered=0 AND sample NOT IN (SELECT id FROM samples)
                           AND NOT EXISTS (SELECT 1 FROM decisions d WHERE 'listen-'||substr(d.id,1,24)=token)""")

    # ---- optional short sound -------------------------------------------------------------------

    def put_audio(self, sample, data, *, format="pcm_s16le_16k_mono", seconds=None, require_consent=False, decision_id=None):
        """Keep one short clip for a sample. False when it is too long or the sample is gone."""
        if not data or len(data) > AUDIO_CLIP_BYTES:
            return False
        with self.transaction() as db:
            if require_consent:
                options = self.settings()
                if options.get("keep_audio") is not True or options.get("enabled", True) is not True:
                    return False
            if db.execute("""SELECT 1 FROM samples WHERE id=? AND died IS NULL AND valid=1 AND disabled=0
                             AND (? IS NULL OR decision_id=?)""", (sample, decision_id, decision_id)).fetchone() is None:
                return False
            db.execute("INSERT OR REPLACE INTO audio VALUES(?,?,?,?,?,?)",
                       (sample, format, seconds, len(data), sqlite3.Binary(data), now()))
            self._trim_audio()
            return True

    def _trim_audio(self, limit=AUDIO_TOTAL_BYTES):
        total = self.db.execute("SELECT coalesce(sum(bytes),0) FROM audio").fetchone()[0]
        for row in self.db.execute("SELECT sample,bytes FROM audio ORDER BY created, rowid").fetchall():
            if total <= limit:
                break
            self.db.execute("DELETE FROM audio WHERE sample=?", (row["sample"],))
            total -= row["bytes"]

    def audio(self, sample):
        row = self.db.execute("SELECT format,seconds,data FROM audio WHERE sample=?", (sample,)).fetchone()
        return dict(format=row["format"], seconds=row["seconds"], data=bytes(row["data"])) if row else None

    def audio_usage(self):
        row = self.db.execute("SELECT count(*),coalesce(sum(bytes),0) FROM audio").fetchone()
        return dict(clips=row[0], bytes=row[1])

    def purge_audio(self):
        """Delete every kept clip and hand the space back."""
        with self.transaction() as db:
            count = db.execute("DELETE FROM audio").rowcount
        if count:
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.db.execute("VACUUM")
        return count
