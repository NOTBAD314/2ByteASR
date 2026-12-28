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

AUTOSAVE, PREVIOUS, BEFORE_REPAIR = '自动保存', '上一次保存', '兔白处理之前'
WITHOUT_RECORD = 'without_record'


@dataclass(frozen=True)
class Readable:
    path: Path
    kind: str
    project: object

    @property
    def cue_count(self):
        return len(self.project.cues)


def state(path) -> str:
    """'missing', 'busy' (another program or a lost network drive) or 'damaged'."""
    path = Path(path)
    try:
        with path.open('rb') as stream:
            while stream.read(1 << 20):
                pass
        return 'damaged'
    except FileNotFoundError:
        return 'missing' if path.parent.is_dir() else 'busy'
    except OSError:
        return 'busy'


def _project_id(path) -> str:
    """The id still legible in the damaged file, or ''."""
    try:
        found = re.search(rb'"project_id"\s*:\s*"([^"\\]{4,80})"', Path(path).read_bytes())
    except OSError:
        return ''
    return found.group(1).decode('utf-8', 'replace') if found else ''


def _others(path, project_id):
    from .recognition_evidence_store import _saved_copies
    from .studio_project import PROJECT_SUFFIX, _autosave_path_for_identity, autosave_effective_mtime_ns
    rows = []
    autosave = _autosave_path_for_identity('', path)
    for candidate in {autosave, *autosave.parent.glob(f'{autosave.stem}.*{PROJECT_SUFFIX}')}:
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


def newest_readable(path) -> Readable | None:
    """The latest other save of this project that really opens, or None."""
    from .studio_project import load_project
    path = Path(path).resolve()
    project_id = _project_id(path)
    for candidate, kind in _others(path, project_id):
        try:
            project = load_project(candidate)
            project.asr_evidence, dict(project.generation_metadata)     # its attachments may be the damaged ones
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
        if project_id and str(project.project_id) != project_id:
            continue                                    # another project was saved under this name
        return Readable(candidate, kind, project)
    return None


def without_record(path) -> Readable | None:
    """The project itself without the recognition attachments that are lost; None when that is not what is wrong.

    Only for a click of the user: a project never opens without its records by itself.
    """
    from .recognition_evidence_store import KEY, bind, leave_out, unreadable
    from .studio_project import SubtitleProject
    path = Path(path).resolve()
    try:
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
    return Readable(path, WITHOUT_RECORD, project)


def has_word_times(project) -> bool:
    """Whether the captions hold word times themselves; before Studio opened a project only the record had them."""
    held = (project.studio_state.get('caption_timeline') or {}).get('instances') or {}
    return any(held.get(cue.id, {}).get('words') for cue in project.cues)


def put_back(path, found: Readable) -> Path | None:
    """Make ``found`` the project file. Returns where the damaged one went (None when there was none)."""
    from .recognition_evidence_store import publish_staged
    from .studio_project import load_project, save_project
    path = Path(path).resolve()
    with tempfile.TemporaryDirectory(prefix='.restore-', dir=path.parent, ignore_cleanup_errors=True) as folder:
        staged = Path(folder) / path.name
        # Attachments are looked for beside the project, so the copy is written from what was read.
        save_project(found.project, staged)
        if len(load_project(staged).cues) != found.cue_count:
            raise ValueError('恢复的那一份核对没有通过，没有改动原文件')
        publish_staged(folder, path)
        try:
            damaged = path.read_bytes()
        except FileNotFoundError:
            damaged = None
        aside = kept_copy.set_aside(path, damaged) if damaged is not None else None
        # Not an ordinary save: that one would move the damaged file onto the good previous save.
        os.replace(staged, path)
    return aside
