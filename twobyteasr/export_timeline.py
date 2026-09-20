"""Freeze the editor's timeline subtitle view at the export boundary."""
from copy import deepcopy
from pathlib import Path


def export_project_snapshot(project):
    from .studio_edit_sequence import projected_cues
    snapshot = deepcopy(project)
    hidden = project.hidden_speaker_ids()
    snapshot.cues = deepcopy([c for c in projected_cues(project, domain="timeline")
                             if c.speaker_id not in hidden])
    return snapshot


def write_export_ass(project, path, *, fps=None):
    from .ass_compiler import compile_ass
    snapshot = export_project_snapshot(project)
    Path(path).write_text(compile_ass(snapshot, frame_rate=fps), encoding="utf-8-sig")
    return snapshot
