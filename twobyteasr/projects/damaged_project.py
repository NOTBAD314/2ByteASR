"""A project file that cannot be opened: which other save of it still can, and putting that one back.

2026-12-12: the previous save and a newer autosave were both readable beside a truncated project,
and the app only showed one English sentence. Looking is automatic; which file is used is the
user's click. The damaged file is never deleted or written over, only renamed.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import tempfile

from ..storage import kept_copy
from ..storage.atomic_files import replace_atomic

AUTOSAVE, PREVIOUS, BEFORE_REPAIR = '自动保存', '上一次保存', '兔白处理之前'
WHOLE_PART = '这个文件里还完整的部分'
WITHOUT_RECORD = 'without_record'


@dataclass(frozen=True)
class Readable:
    path: Path
    kind: str
    project: object
    source_signature: tuple = ()
    damaged_signature: tuple = ()

    @property
    def cue_count(self):
        return len(self.project.cues)


def state(path) -> str:
    """'missing', 'busy' (another program or a lost network drive), 'newer' (from a later version) or 'damaged'."""
    path = Path(path)
    try:
        raw = path.read_bytes()
        return 'newer' if _from_later(raw) else 'damaged'
    except FileNotFoundError:
        return 'missing' if path.parent.is_dir() else 'busy'
    except OSError:
        return 'busy'


def _from_later(raw) -> bool:
    from ..storage.studio_checkpoint import FAMILY, NewerProject, decode
    from .studio_project import PROJECT_SCHEMA_VERSION
    try:
        payload = decode(raw) if raw.startswith(FAMILY) else json.loads(raw)
        version = payload.get('schema_version')
        from .project_compatibility import check_disk_fields
        check_disk_fields(payload)
    except NewerProject:
        return True
    except (ValueError, RecursionError, AttributeError):
        return False
    return type(version) is int and version > PROJECT_SCHEMA_VERSION


def _whole_part(path):
    """The project as of the last save that is whole in the damaged file itself."""
    from ..storage.studio_checkpoint import complete_part
    from .studio_project import load_project
    raw = path.read_bytes()
    part = complete_part(raw)
    if part is None or len(part) == len(raw):
        return None
    with tempfile.TemporaryDirectory(prefix='.restore-', dir=path.parent, ignore_cleanup_errors=True) as folder:
        whole = Path(folder) / path.name
        whole.write_bytes(part)
        return load_project(whole)


def _project_id(path) -> str:
    """The id still legible in the damaged file, or ''."""
    try:
        found = re.search(rb'"project_id"\s*:\s*"([^"\\]{4,80})"', Path(path).read_bytes())
    except OSError:
        return ''
    return found.group(1).decode('utf-8', 'replace') if found else ''


def _others(path, project_id):
    from .recognition_evidence_store import _saved_copies
    from .studio_project import autosave_effective_mtime_ns, recovery_points
    rows = []
    for candidate in recovery_points('', path):
        rows.append((candidate, AUTOSAVE))
    for candidate in _saved_copies(path, project_id):
        rows.append((candidate, BEFORE_REPAIR if candidate.name.startswith('before') else PREVIOUS))
    stamped = []
    for candidate, kind in rows:
        try:
            stamped.append((autosave_effective_mtime_ns(candidate), str(candidate), candidate, kind))
        except OSError:
            continue
    return [(candidate, kind) for _at, _name, candidate, kind in sorted(stamped, reverse=True)]


def _rank(project, candidate, kind):
    """Backup rotation can be the most recent write without being the newest edit."""
    from datetime import datetime
    from .document_read import read_value
    from .save_ownership import access
    from .studio_revisions import EDIT_JOURNAL_KEY
    from .studio_project import autosave_effective_mtime_ns

    with access(project):
        journal = read_value(project, 'studio_state', EDIT_JOURNAL_KEY) or {}
        head = journal.get('head', 'root')
        nodes = frozenset(journal.get('nodes', {}))
    stamp = (vars(project).get('_recovery_note') or {}).get('saved_at') or project.updated_at
    modified = autosave_effective_mtime_ns(candidate)
    try:
        when = datetime.fromisoformat(stamp).timestamp()
    except (ValueError, TypeError, OSError, OverflowError):
        when = modified / 1e9
    return head, nodes, (when, kind != WHOLE_PART, modified)


def _later(new, current):
    head, nodes, stamp = new
    other, known, previous = current
    if head != other:
        if head in known and other not in nodes and nodes < known:
            return False
        if other in nodes and head not in known and known < nodes:
            return True
    return stamp > previous


def newest_readable(path, usable=None) -> Readable | None:
    """Check the owner even when the main file is unreadable."""
    from .studio_project import load_project, load_recovery_point
    from .project_recovery_inspection import signature

    path = Path(path).resolve()
    initial = signature(path)
    project_id = _project_id(path)
    best = rank = None
    for candidate, kind in [*_others(path, project_id), (path, WHOLE_PART)]:
        try:
            files = signature(candidate)
            if kind == WHOLE_PART:
                project = _whole_part(path)
            elif kind == AUTOSAVE:
                project = load_recovery_point(candidate, path)
            else:
                project = load_project(candidate)
            if project is None or (project_id and str(project.project_id) != project_id):
                continue
            # A complete subtitle index does not guarantee readable evidence.
            project.asr_evidence, dict(project.generation_metadata)
            if files != signature(candidate) or (usable is not None and not usable(project)):
                continue
            key = _rank(project, candidate, kind)
            if best is None or _later(key, rank):
                best = Readable(candidate, kind, project, files, initial)
                rank = key
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    if best and initial == signature(path) and best.source_signature == signature(best.path):
        return best
    return None


def without_record(path) -> Readable | None:
    """The project itself without the recognition attachments that are lost; None when that is not what is wrong.

    Only for a click of the user: a project never opens without its records by itself.
    """
    from .recognition_evidence_store import KEY, bind, leave_out, unreadable
    from .project_recovery_inspection import signature
    from .studio_project import SubtitleProject
    path = Path(path).resolve()
    try:
        observed = signature(path)
        payload = json.loads(path.read_bytes())
        lost = unreadable(path, payload['project_id'], payload[KEY]['fields'])
        if not lost:
            return None
        payload = leave_out(payload, lost)
        manifest = payload.pop(KEY, None)
        project = SubtitleProject.from_dict(payload, owned=True)
        if manifest:
            bind(project, manifest, path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    if observed == signature(path):
        return Readable(path, WITHOUT_RECORD, project, observed, observed)
    return None


def has_word_times(project) -> bool:
    """Whether the captions hold word times themselves; before Studio opened a project only the record had them."""
    held = (project.studio_state.get('caption_timeline') or {}).get('instances') or {}
    return any(held.get(cue.id, {}).get('words') for cue in project.cues)


def put_back(path, found: Readable) -> Path | None:
    """Replace only after confirmation of these exact inputs."""
    from .recognition_evidence_store import publish_staged
    from .studio_project import load_project, save_project
    from .project_recovery_inspection import signature
    path = Path(path).resolve()

    def verify_inputs():
        if ((found.damaged_signature and signature(path) != found.damaged_signature)
                or (found.source_signature and signature(found.path) != found.source_signature)):
            raise ValueError('恢复来源或工程已变动，请重新打开。')

    verify_inputs()
    with tempfile.TemporaryDirectory(prefix='.restore-', dir=path.parent, ignore_cleanup_errors=True) as folder:
        staged = Path(folder) / path.name
        # Attachments are looked for beside the project, so the copy is written from what was read.
        save_project(found.project, staged)
        if len(load_project(staged).cues) != found.cue_count:
            raise ValueError('恢复的那一份核对没有通过，没有改动原文件')
        verify_inputs()
        publish_staged(folder, path)
        try:
            damaged = path.read_bytes()
        except FileNotFoundError:
            damaged = None
        aside = kept_copy.set_aside(path, damaged) if damaged is not None else None
        # Not an ordinary save: that one would move the damaged file onto the good previous save.
        verify_inputs()
        replace_atomic(staged, path)
    return aside
