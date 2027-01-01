"""Growing File / OBS folder ingestion. One poll commits at most one stable slice.

WAITING (header / tail / next part) -> RECORDING -> DRAINING -> COMPLETE.
A sharing violation goes to LOCKED and is polled again. A changed source,
invalid tail or unresolved recognition goes to BLOCKED. No audio cursor moves
until its recognition and markers are committed in the same transaction.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, dataclass
from enum import Enum
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Callable, Iterable
import uuid

import numpy as np

from ..projects.studio_project import PROJECT_SUFFIX, load_project, save_project
from ..storage.durable import locked
from .live_acoustics import quiet_cut
from .live_media import FORMATS, RATE, IncompleteRecording, complete_envelope, read_window, writer_closed
from .live_project import build_project, window_record
from .transcript_data import SpeechSegment


class Phase(str, Enum):
    WAITING = "waiting"
    RECORDING = "recording"
    LOCKED = "locked"
    DRAINING = "draining"
    PAUSED = "paused"
    BLOCKED = "blocked"
    COMPLETE = "complete"


@dataclass(frozen=True)
class LiveSettings:
    window_s: float = 12.
    holdback_s: float = .8
    silence_search_s: float = 1.8
    stable_s: float = 10.
    audio_index: int = 0
    series: str = ""

    def __post_init__(self):
        if (not .5 <= self.window_s <= 120 or not 0 <= self.holdback_s <= 15
                or not 0 <= self.silence_search_s < self.window_s
                or not .1 <= self.stable_s <= 3600
                or type(self.audio_index) is not int or self.audio_index < 0):
            raise ValueError("invalid live recording settings")


@dataclass(frozen=True)
class Progress:
    phase: Phase
    duration_ms: int
    chunks: int
    captions: int
    draft: Path | None
    project: Path | None
    reason: str = ""
    last_text: str = ""
    events: tuple[str, ...] = ()
    voice_warning: str = ""


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _identity(stat):
    return f"{stat.st_dev}/{stat.st_ino}"


def _stamp(stat):
    return (_identity(stat), stat.st_size, stat.st_mtime_ns)


def _anchor(path, start, length):
    with path.open("rb") as stream:
        stream.seek(start)
        data = stream.read(length)
    if len(data) != length:
        raise IncompleteRecording("short read")
    return hashlib.sha256(data).hexdigest()


def _unchanged(part, stat):
    if _identity(stat) != part["identity"] or stat.st_size < part["size"]:
        return False
    if part.get("sealed") and (stat.st_size != part["size"] or stat.st_mtime_ns != part["mtime"]):
        return False
    # Avoid the container header, which muxers are allowed to patch on close.
    for pos, length, digest in part.get("anchors", ()):
        if _anchor(Path(part["path"]), pos, length) != digest:
            return False
    return True


def _names(source: Path):
    if source.is_dir():
        files = [p for p in source.iterdir() if p.is_file() and p.suffix.lower() in FORMATS]
        return sorted(files, key=lambda p: [int(t) if t.isdigit() else t
                                             for t in re.split(r"(\d+)", p.name.casefold())])
    if source.suffix.lower() not in FORMATS:
        raise ValueError("choose an OBS recording or a segmented recording folder")
    return [source] if source.is_file() else []


def _save(db, state, record=None):
    with db:
        if record is not None:
            db.execute("INSERT INTO windows VALUES (?, ?)", (state["count"], _json(record)))
        db.execute("INSERT OR REPLACE INTO session VALUES (1, ?)", (_json(state),))


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def session_info(folder) -> dict:
    """A read-only, non-biometric resume card. The writer checks the binding again."""
    path = Path(folder).resolve() / "live.sqlite3"
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            raw, = db.execute("SELECT data FROM session WHERE id=1").fetchone()
        data = json.loads(raw)
        if (data["version"] != 1 or not isinstance(data["source"], str)
                or not isinstance(data["backend"], str) or type(data["complete"]) is not bool
                or any(type(data[k]) is not int or data[k] < 0 for k in ("duration_ms", "count", "captions"))):
            raise ValueError("invalid recording metadata")
        settings = asdict(LiveSettings(**data["settings"]))
        draft = path.parent / ("recording.draft" + PROJECT_SUFFIX)
        final = path.parent / ("recording" + PROJECT_SUFFIX)
        return dict(source=data["source"], backend=data["backend"], settings=settings,
                    draft=draft if draft.is_file() else None,
                    project=final if data["complete"] and final.is_file() else None,
                    complete=data["complete"], duration_ms=data["duration_ms"], count=data["count"],
                    captions=data["captions"], pending=bool(data["pending"]),
                    voice_warning=data.get("voice_warning", ""))
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        raise ValueError("invalid recording metadata") from error


class LiveIngest:
    """Persistent cursor per recording. Only the explicitly supplied local ASR is called."""

    def __init__(self, source, folder, transcribe: Callable[[np.ndarray, int], Iterable[SpeechSegment]],
                 *, settings=LiveSettings(), backend="local", vault=None, embedder=None,
                 closed=writer_closed, cancelled=lambda: False, voice_warning=""):
        self.source = Path(source).resolve()
        self.folder = Path(folder).resolve()
        self.settings = settings
        self.backend = backend
        self.transcribe = transcribe
        self.vault = vault
        self.voice_warning = str(voice_warning)
        self.embedder = embedder
        self.closed = closed
        self.cancelled = cancelled
        self.db_path = self.folder / "live.sqlite3"
        self.draft = self.folder / ("recording.draft" + PROJECT_SUFFIX)
        self.project = self.folder / ("recording" + PROJECT_SUFFIX)
        self._seen = {}
        self._short = None

    def _session(self, db):
        db.execute("CREATE TABLE IF NOT EXISTS session(id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS windows(id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        row = db.execute("SELECT data FROM session WHERE id=1").fetchone()
        binding = {"source": str(self.source), "backend": self.backend,
                   "settings": asdict(self.settings), "version": 1}
        if row:
            state = json.loads(row[0])
            if any(state[k] != v for k, v in binding.items()):
                raise ValueError("recording, model or settings changed")
            return state
        if self.project.exists() or self.draft.exists():
            raise FileExistsError("recording output already exists")
        state = dict(binding, project_id=uuid.uuid4().hex, draft_id=uuid.uuid4().hex, parts=[], count=0, captions=0,
                     duration_ms=0, pending=None, complete=False, draft_at=0)
        _save(db, state)
        return state

    def _status(self, state, phase, reason=""):
        return Progress(phase, state["duration_ms"], state["count"], state["captions"],
                        self.draft if self.draft.is_file() else None,
                        self.project if phase == Phase.COMPLETE else None, reason,
                        state.get("last_text", ""), tuple(state.get("events", ())),
                        state.get("voice_warning", ""))

    def _publish(self, db, state, final):
        path = self.project if final else self.draft
        previous = state.get("draft_sha") if not final else None
        intent = state.get("publishing") or {}
        current = _digest(path) if path.is_file() else None
        if (intent.get("final") is final and intent.get("count") == state["count"]
                and current is not None and current == intent.get("sha")):
            # The previous process ended after atomic publication, before
            # acknowledging the file in SQLite. Never repeat the recognition.
            digest = current
        else:
            if current is not None and current != previous:
                raise FileExistsError("edited output")
            rows = (json.loads(r[0]) for r in db.execute("SELECT data FROM windows ORDER BY id"))
            project = build_project(state, rows, final=final)
            stage = path.with_name(f".publish-{uuid.uuid4().hex}{PROJECT_SUFFIX}")
            try:
                save_project(project, stage, compact=True, owned=True)
                digest = _digest(stage)
                state["publishing"] = {"final": final, "count": state["count"], "sha": digest}
                _save(db, state)
                if not path.exists():
                    if os.name == "nt":
                        stage.rename(path)  # refuses a concurrent new destination
                    else:
                        os.link(stage, path)
                elif previous is not None and _digest(path) == previous:
                    from ..storage.atomic_files import replace_atomic
                    replace_atomic(stage, path)
                else:
                    raise FileExistsError("edited output")
            finally:
                stage.unlink(missing_ok=True)
        if final:
            check = load_project(path, apply_annotations=False)
            if (check.project_id != state["project_id"] or len(check.cues) != state["captions"]
                    or not check.generation_metadata["live_ingest"]["complete"]):
                raise ValueError("recording verification failed")
            state["complete"] = True
        else:
            state["draft_sha"] = digest
            state["draft_at"] = state["count"]
            state["snapshot_due"] = False
        state.pop("publishing", None)
        _save(db, state)

    def poll(self, *, now=None, finish=False, retry=False) -> Progress:
        """Call again immediately while draining. Retry an uncertain ASR call only on request."""
        from .nextgen_delivery import enabled
        if not enabled():
            return Progress(Phase.PAUSED, 0, 0, 0, None, None, "disabled")
        now = time.monotonic() if now is None else float(now)
        if not math.isfinite(now):
            raise ValueError("invalid clock")
        with locked(self.db_path), closing(sqlite3.connect(self.db_path)) as db:
            state = self._session(db)
            if self.voice_warning and not state.get("complete"):
                state["voice_warning"] = self.voice_warning
            try:
                if state["complete"]:
                    return self._status(state, Phase.COMPLETE if self.project.is_file() else Phase.BLOCKED,
                                        "" if self.project.is_file() else "project_missing")
                if self.cancelled():
                    return self._status(state, Phase.PAUSED)
                if state["pending"] and not retry:
                    return self._status(state, Phase.BLOCKED, "recognition_unconfirmed")
                if state.get("snapshot_due"):
                    self._publish(db, state, False)
                return self._advance(db, state, now, finish)
            except (PermissionError, BlockingIOError):
                return self._status(state, Phase.LOCKED, "busy")
            except FileExistsError:
                return self._status(state, Phase.BLOCKED, "edited_output")
            except FileNotFoundError:
                return self._status(state, Phase.BLOCKED, "source_missing")
            except InterruptedError:
                return self._status(state, Phase.PAUSED)

    def _advance(self, db, state, now, finish):
        files = _names(self.source)
        parts = state["parts"]
        if [str(p) for p in files[:len(parts)]] != [p["path"] for p in parts]:
            return self._status(state, Phase.BLOCKED, "source_changed")
        if not files:
            return self._status(state, Phase.WAITING, "no_file")
        idx = len(parts) - 1 if parts and not parts[-1]["sealed"] else len(parts)
        if idx == len(files):
            for p in parts:
                path = Path(p["path"])
                if not _unchanged(p, path.stat()) or not self.closed(path):
                    return self._status(state, Phase.BLOCKED, "source_changed")
            self._publish(db, state, True)
            return self._status(state, Phase.COMPLETE)
        path = files[idx]
        stat = path.stat()
        stamp = _stamp(stat)
        if self._seen.get(path, (None,))[0] != stamp:
            self._seen[path] = (stamp, now)
        if idx == len(parts):
            parts.append(dict(path=str(path), identity=_identity(stat), size=0, sealed=False,
                              offset_ms=state["duration_ms"], duration_ms=0, cursor=0, width=0, height=0))
        part = parts[idx]
        if not _unchanged(part, stat):
            return self._status(state, Phase.BLOCKED, "source_changed")
        quiet = now - self._seen[path][1] >= self.settings.stable_s
        closing_part = (finish or quiet or idx + 1 < len(files)) and self.closed(path)
        if not stat.st_size:
            return self._status(state, Phase.BLOCKED if closing_part else Phase.WAITING, "no_header")
        start = part["cursor"]
        token = (path, stamp, start)
        pending = state["pending"]
        if pending and (pending[:2] != [str(path), start] or not 0 < pending[2] <= 135 * RATE):
            return self._status(state, Phase.BLOCKED, "source_changed")
        if self._short == token and not closing_part and not pending:
            return self._status(state, Phase.WAITING, "tail")
        nominal = round(self.settings.window_s * RATE)
        guard = round(self.settings.holdback_s * RATE)
        try:
            data = read_window(path, stat.st_size, start, nominal + guard + 1,
                               audio_index=self.settings.audio_index, cancelled=self.cancelled)
        except IncompleteRecording:
            return self._status(state, Phase.BLOCKED if closing_part else Phase.WAITING, "incomplete")
        available = len(data.pcm)
        if pending and available < pending[2]:
            return self._status(state, Phase.BLOCKED if closing_part else Phase.WAITING, "incomplete")
        if not pending and available < nominal + guard and not closing_part:
            self._short = token
            return self._status(state, Phase.WAITING, "tail")
        if data.damaged_tail and closing_part and available <= nominal + guard:
            return self._status(state, Phase.BLOCKED, "incomplete")
        tail = closing_part and data.eof and (available == pending[2] if pending else available <= nominal + guard)
        if tail and (not start + available or
                     data.reported_ms > max(data.video_end_ms, (start + available) * 1000 / RATE) + 350):
            return self._status(state, Phase.BLOCKED, "incomplete")
        if tail and not complete_envelope(path, stat.st_size):
            return self._status(state, Phase.BLOCKED, "incomplete")
        if tail and _stamp(path.stat()) != stamp:
            return self._status(state, Phase.WAITING, "growing")
        if pending:
            # The prior request may have been the tail of a recording. A new
            # process has no quiet-time history. Rebuild exactly that request
            # and compare its PCM digest before calling ASR.
            stop = pending[2]
        else:
            stop = available if tail else quiet_cut(data.pcm, nominal, round(self.settings.silence_search_s * RATE))
        if available < stop or (not stop and not tail):
            return self._status(state, Phase.WAITING, "tail")
        if not part.get("anchors") and stat.st_size > 8192:
            part["anchors"] = [(4096, 2048, _anchor(path, 4096, 2048))]
        part.update(size=stat.st_size, mtime=stat.st_mtime_ns, width=data.width, height=data.height)
        record = None
        if stop:
            record = self._recognize(db, state, part, data.pcm[:stop])
            if record is None:
                return self._status(state, Phase.BLOCKED, "recognition_unconfirmed")
            if not _unchanged(part, path.stat()):
                return self._status(state, Phase.BLOCKED, "source_changed")
            part["cursor"] = start + stop
            state["count"] += 1
            state["captions"] += len(record["rows"])
            if record["rows"]:
                state["last_text"] = record["rows"][-1]["text"]
            state["last_db"] = record["curve"][-1]["dbfs"]
            state["events"] = sorted({e for point in record["curve"] for e in point["events"]})
        part["duration_ms"] = round(part["cursor"] * 1000 / RATE)
        if tail:
            part["duration_ms"] = max(part["duration_ms"], data.video_end_ms)
            part["sealed"] = True
        state.update(duration_ms=part["offset_ms"] + part["duration_ms"], pending=None)
        # The SQLite draft always contains all windows. Refresh the portable
        # view less often on long recordings. Materialize large ASR attachments
        # only once, on finalization.
        state["snapshot_due"] = tail or state["count"] <= 6 or state["count"] - state["draft_at"] >= 5
        _save(db, state, record)
        if state["snapshot_due"]:
            self._publish(db, state, False)
        return self._status(state, Phase.DRAINING if closing_part else Phase.RECORDING)

    def _recognize(self, db, state, part, pcm):
        ticket = [part["path"], part["cursor"], len(pcm), hashlib.sha256(pcm.tobytes()).hexdigest()]
        if state["pending"] and state["pending"] != ticket:
            return None
        state["pending"] = ticket
        _save(db, state)
        try:
            segments = list(self.transcribe(pcm, RATE)) if np.max(np.abs(pcm)) > .0001 else []
            matches = {}
            if self.vault and segments:
                try:
                    args = {"embedder": self.embedder} if self.embedder is not None else {}
                    matches = self.vault.identify(pcm, RATE, segments, series=self.settings.series, **args)
                except Exception as error:
                    # A completed transcript survives a missing or interrupted
                    # optional identity worker. Never repeat ASR for this.
                    state["voice_warning"] = type(error).__name__
            record = window_record(pcm, segments, matches, start_ms=state["duration_ms"],
                                   index=state["count"], previous_db=state.get("last_db"))
            _json(record)
            return record
        except InterruptedError:
            raise
        except Exception as error:
            # Unknown outcomes never trigger an automatic re-send on the next poll.
            state["failure_type"] = type(error).__name__
            _save(db, state)
            return None
