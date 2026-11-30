"""Manual caption timing edits in Studio, appended to a journal (2026-10-22, MFA plan step 5).

The user asked to keep the time every step produced. Recognition writes its
own ledger (``recognition.timing_ledger``); after that, the steps are the
user's edits. This journal subscribes to the project's state deltas and
appends one line per caption whose display time changed: when, which edit
(the action id), before and after. Undo and redo are edits too and are
appended, never removed. The journal lives in the app's data folder (one file
per project path), not in the project, so undo still returns the project
exactly and nothing is written beside the user's files.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from .studio_runtime_state import DirtyDomain, state_for

FOLDER = "timing-journal"
_TIMING_WORK = DirtyDomain.CUE_TIMING | DirtyDomain.CUE_MODEL | DirtyDomain.TIMELINE_INDEX | DirtyDomain.SEQUENCE_STRUCTURE


def journal_path(project_path) -> Path:
    from ..runtime_paths import user_data_root
    source = str(Path(project_path).resolve()) if project_path else "unsaved"
    stem = Path(project_path).stem if project_path else "unsaved"
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in stem)[:40] or "project"
    return user_data_root() / FOLDER / f"{safe}-{hashlib.sha256(source.encode('utf-8')).hexdigest()[:10]}.jsonl"


class TimingJournal:
    def __init__(self, project, project_path=None):
        """``project_path``: the project file, or a callable returning it (None while unsaved)."""
        self.project = project
        self._path = project_path if callable(project_path) else (lambda: project_path)
        self._times = {cue.id: (int(cue.start_ms), int(cue.end_ms)) for cue in project.cues}
        self._pending: list[dict] = []

    def consume(self, delta) -> None:
        """A runtime-state subscriber: diff the affected captions' times, append what moved."""
        if delta.action_id == 'caption_editor_preview':
            return
        if not delta.affected_cue_ids:
            return
        dirty = getattr(delta, "dirty", _TIMING_WORK)
        if not dirty & _TIMING_WORK:
            if self._pending:
                self.flush()
            return
        wanted = set(delta.affected_cue_ids)
        if dirty & (DirtyDomain.CUE_MODEL | DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.TIMELINE_INDEX):
            current = {cue.id: cue for cue in self.project.cues}
            # An undone split can name only the restored caption.
            wanted |= self._times.keys() - current.keys()
        else:
            current = state_for(self.project).cue_by_id
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        for cue_id in sorted(wanted):
            cue = current.get(cue_id)
            after = (int(cue.start_ms), int(cue.end_ms)) if cue is not None else None
            before = self._times.get(cue_id)
            if before == after:
                continue
            self._pending.append({"t": stamp, "revision": int(delta.revision), "action": str(delta.action_id),
                                  "cue": cue_id, "before": before, "after": after,
                                  "text": str(cue.text)[:24] if cue is not None else ""})
            if after is None:
                self._times.pop(cue_id, None)
            else:
                self._times[cue_id] = after
        self.flush()

    def flush(self) -> str | None:
        """Append pending lines once the project has a path (kept in memory until then)."""
        path = self._path()
        if not self._pending or not path:
            return None
        target = journal_path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # One append for a whole committed delta keeps a long ripple's
            # thousands of records together. Tuples encode as JSON arrays.
            try:
                from orjson import dumps
            except ImportError:
                encode = json.JSONEncoder(ensure_ascii=False, separators=(',', ':')).encode
                def dumps(value):
                    return encode(value).encode('utf8')
            location = str(path)
            newline = os.linesep.encode('ascii')
            payload = bytearray()
            for row in self._pending:
                row['project'] = location
                try:
                    encoded = dumps(row)
                except (TypeError, UnicodeError):
                    encoded = json.dumps(row, ensure_ascii=True).encode('ascii')
                payload.extend(encoded)
                payload.extend(newline)
            with target.open('ab') as stream:
                stream.write(payload)
        except OSError:
            return None
        self._pending.clear()
        return str(target)
