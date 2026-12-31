"""What a finished film needs from a project, detached, and nothing else.

2026-12-23: every export (and every change of an option on the export page) copied the whole
project, its complete edit history included, up to five times over: 366 MB of history made an
18-minute film wait more than a minute at 0 %. A renderer draws captions, clips and styles as
they are now. How they came to be (undo steps, review notes, recognition evidence of captions
that are not in the film) stays with the project.

Left out by name, not kept by name: a setting this list does not know still reaches the film.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import fields

from ..projects.document_read import EDIT_JOURNAL_KEY, read_fields
from ..projects.recognition_evidence_store import FIELDS as EVIDENCE_FIELDS

TIMELINE = 'caption_timeline'
# Undo history, and what the editor remembers about checking the text.
STATE_LEFT_OUT = frozenset((EDIT_JOURNAL_KEY, 'cue_statuses', 'review_risks', 'review_confirmations',
                            'glossary_proofread_review'))
METADATA_LEFT_OUT = EVIDENCE_FIELDS | {'range_recognitions'}
PER_CAPTION_STATE = ('term_word_overrides', 'manual_caption_text')


def _some(rows, ids):
    if not hasattr(rows, 'get'):
        return rows
    missing = object()
    return {key: value for key in ids if (value := rows.get(key, missing)) is not missing}


def _state(project, ids):
    source = read_fields(project, 'studio_state')
    state = {key: source[key] for key in source
             if key not in STATE_LEFT_OUT and key != TIMELINE and key not in PER_CAPTION_STATE}
    for key in PER_CAPTION_STATE:
        if key in source:
            state[key] = _some(source[key], ids)
    timeline = source.get(TIMELINE)
    if isinstance(timeline, dict):
        # The archive is the transcript before any edit; no picture is drawn from it.
        state[TIMELINE] = {key: value for key, value in timeline.items() if key not in ('instances', 'source_archive')}
        state[TIMELINE]['instances'] = _some(timeline.get('instances') or {}, ids)
    return state


def _metadata(project, ids):
    source = read_fields(project, 'generation_metadata')
    metadata = {key: source[key] for key in source if key not in METADATA_LEFT_OUT}
    if 'translations' in metadata:
        metadata['translations'] = _some(metadata['translations'], ids)
    records = metadata.get('translation_records')
    if isinstance(records, dict) and 'records' in records:
        metadata['translation_records'] = dict(records, records=_some(records['records'], ids))
    imports = metadata.get('subtitle_imports')
    if isinstance(imports, dict) and isinstance(imports.get('cues'), dict):
        metadata['subtitle_imports'] = dict(imports, cues=_some(imports['cues'], ids))
    return metadata


def _evidence(project, cues, instances):
    """The word times of the film's own captions (word-by-word motion reads them)."""
    from .subtitle_snapshot import _receipt_evidence_refs
    if instances is None and any(not cue.evidence_refs for cue in cues):
        return dict(project.asr_evidence)       # an old project looks through all of it by time
    refs, visited = set(), set()
    for cue in cues:
        refs.update(ref for ref in cue.evidence_refs or () if isinstance(ref, str))
    for identity, row in (instances or {}).items():
        refs.add('cue-align:' + identity)
        _receipt_evidence_refs(row, refs, visited)
    return {key: project.asr_evidence[key] for key in refs if key in project.asr_evidence}


def _timed_cues(project, cues):
    """Use the ASS compiler's word-plan predicate, not presentation or layout flags."""
    from ..caption_style.word_animation import needs_word_plan
    return [cue for cue in cues if needs_word_plan(project.effects.get(cue.effect_id, {}))]


def _uses_evidence(project, cues):
    return bool(_timed_cues(project, cues))


def render_snapshot(project, *, cues, video_only=False):
    """A detached project holding ``cues`` and everything that draws, cuts or mixes the film.

    For the GUI thread at a committed boundary: its size follows the film, not the number of
    edits made to it. Workers own the result."""
    from ..projects.project_snapshot import copy_json_value
    from ..projects.save_ownership import access
    from ..projects.studio_project import SubtitleProject
    from ..timeline.studio_edit_sequence import persist_sequence, source_cue_id_of
    runtime = getattr(project, '_studio_state_runtime', None)
    if runtime is not None and runtime._active is not None:
        raise RuntimeError('不能在编辑事务提交前创建导出快照')
    persist_sequence(project)
    cues = list(cues)
    ids = sorted({cue.id for cue in cues} | {source_cue_id_of(cue.id) for cue in cues})
    with access(project):
        state = copy_json_value(_state(project, ids), field='studio_state')
        timed = _timed_cues(project, cues) if video_only else cues
        instances = (state.get(TIMELINE) or {}).get('instances')
        if video_only and instances is not None:
            word_ids = {key for cue in timed for key in (cue.id, source_cue_id_of(cue.id))}
            instances = _some(instances, word_ids)
        evidence = _evidence(project, timed, instances) if timed or not video_only else {}
        special = dict(
            cues=cues, studio_state=state, edit_history=[], original_outputs={}, report_path='',
            generation_metadata=copy_json_value(_metadata(project, ids), field='generation_metadata'),
            asr_evidence=copy_json_value(evidence, field='asr_evidence'))
        clone = object.__new__(SubtitleProject)
        for item in fields(project):
            if item.name in ('studio_state', 'generation_metadata', 'asr_evidence'):
                clone.__dict__[item.name] = special[item.name]
                continue
            value = special[item.name] if item.name in special else getattr(project, item.name)
            clone.__dict__[item.name] = (copy_json_value(value, field=item.name) if isinstance(value, dict)
                                         else deepcopy(value))
    return clone
