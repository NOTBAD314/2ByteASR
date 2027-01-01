"""Short Studio edits. Only the Rust writer constructs the reversible field records.

These requests live for one submission. Older workers, an active preview, a
macro and commands with additional side effects keep the established path.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from uuid import uuid4

from .document_read import read_fields, read_records_only, read_cue_by_id
from .studio_runtime_state import DirtyDomain as D


@dataclass(frozen=True, slots=True)
class FieldIntent:
    body: dict


def _appearance(project, cmd, common_patch):
    from ..timeline.managed_caption_fields import managed_root
    from ..timeline.studio_commands import _field_domains

    if common_patch and (not cmd.changes or cmd.changes.keys() - {'style_id', 'effect_id', 'raw_ass_override'}
                         or not all(type(v) is str for v in cmd.changes.values())):
        return None
    root = managed_root(project)
    if root is None:
        from .document_read import root_of
        if root_of(project) is not None:
            # Borrowing just the metadata can retire the owner while its
            # read-only DTOs still exist. Never compare a FrozenMap to a dict.
            return None
    if root is not None and root.tree.original_ranks is not None:
        return None
    if not common_patch and tuple(cmd.after) != cmd.commit_ids:
        return None
    # Detached callers have no tree index. Read only ids, never copy the cue list.
    places = None if root is not None else {c.id: (i, c) for i, c in enumerate(read_records_only(project))
                                           if c.id in cmd.before}
    if common_patch:
        # StudioCue.validate normalizes ids on projection. Commit that same value.
        normalized = dict(cmd.changes)
        for field, default in (('style_id', 'default'), ('effect_id', 'none')):
            if field in normalized:
                normalized[field] = normalized[field].strip() or default
    rows = []
    for key, before in cmd.before.items():
        if root is None:
            rank, cue = places.get(key, (None, None))
        else:
            if root.tree.get_by_id(key) is None:
                return None  # a derived id can resolve to a source row in the ordinary command
            rank = root.tree.row_number(key)
            cue = read_cue_by_id(project, key)
        if rank is None or rank < 0:
            return None
        prior = before if common_patch else {'appearance_override': before}
        new = normalized if common_patch else {'appearance_override': cmd.after[key]}
        if any(getattr(cue, field) != value for field, value in prior.items()):
            raise ValueError('字幕已变化，请重新选择')
        rows.append(dict(id=key, rank=rank, before=prior, after=new))
    fields = cmd.changes if common_patch else ('appearance_override',)
    return FieldIntent(dict(kind='style' if common_patch else 'appearance', rows=rows)), _field_domains(fields)


def _translation(project, cmd):
    from ..subtitle_rules import subtitle_translation as tr
    from ..studio.caption_proposals import _has_handoff
    meta = read_fields(project, 'generation_metadata')
    bank = meta.get(tr.RECORDS_KEY)
    view = meta.get(tr.RENDER_KEY)
    if (bank is not None and (not tr._valid_container(bank) or bank.get('target') != cmd.target)
            or view is not None and not isinstance(view, dict)):
        return None
    cue = read_cue_by_id(project, cmd.cue_id)
    if vars(project).get('_handoffs_seen') or _has_handoff(project, [cue]):
        return None
    if (cue.text != cmd.new_record['source_text']
            or (view or {}).get(cmd.cue_id, '') != cmd.before
            or (bank or {}).get('records', {}).get(cmd.cue_id) != cmd.old_record):
        raise ValueError('字幕或译文已变化，请重新选择')
    return FieldIntent(dict(kind='translation', id=cmd.cue_id, before=cmd.before, before_record=cmd.old_record,
                            record=cmd.new_record, had_view=cmd.had_view, had_records=cmd.had_records)), (
        D.CUE_CONTENT | D.TIMELINE_PIXELS | D.NATIVE_SUBTITLE | D.QC | D.AUTOSAVE)


def _proofread(project, cmd):
    from ..glossary.proofread_rules import DECISIONS_KEY
    from ..glossary.proofread_retention import REVIEW_KEY
    state = read_fields(project, 'studio_state')
    review = state.get(REVIEW_KEY)
    if review is not None and (not isinstance(review, dict) or review.get('version') != 1
            or not isinstance(review.get('rows'), dict) or not review.get('round_id')):
        return None
    decisions = state.get(DECISIONS_KEY) or {}
    held = (review or {}).get('rows', {})
    rows = []
    for key, previous in cmd.review_before.items():
        old = (cmd.before or {}).get(key)
        if decisions.get(key) != old or held.get(key) != previous:
            raise ValueError('校对建议已变化，请刷新后重试')
        # Suggestions arrive on the editor side independently of Rust. Do not
        # resend or replace paid results. A dismissal only changes these flags.
        flags = {k: previous[k] for k in ('retained', 'dismissed') if previous and k in previous}
        rows.append(dict(id=key, before=old, after=cmd.after[key], flags=flags,
                         row_present=previous is not None, dismiss=cmd.review_after[key] != previous))
    if not rows:
        return None
    return FieldIntent(dict(kind='proofread', rows=rows, review_present=review is not None,
                            round_id=review['round_id'] if review else uuid4().hex)), D.AUTOSAVE


def _visibility_changes_timing(project):
    """An existing handoff can reclaim its original end when a speaker is hidden."""
    from .studio_revisions import FrozenMap
    if vars(project).get('_handoffs_seen'):
        return True
    for cue in read_records_only(project):
        transform = cue.transform
        if isinstance(transform, FrozenMap):
            if any(key == 'display_handoff' for key, _ in transform.items):
                return True
        elif not isinstance(transform, dict) or 'display_handoff' in transform:
            return True
    return False


def prepare(project, cmd):
    """Exact types only. Never turn a subclass with extra writes into a smaller edit."""
    from .unified_document import attached
    if not getattr(attached(project), 'field_intents', False) or getattr(project, '_caption_preview_active', False):
        return None
    kind = type(cmd)
    if kind.__module__ == 'twobyteasr.glossary.proofread_decisions':
        from ..glossary.proofread_decisions import (
            IgnoreProofreadGroupCommand, IgnoreProofreadRowCommand, IgnoreProofreadRowsCommand,
        )
        if kind in (IgnoreProofreadGroupCommand, IgnoreProofreadRowCommand, IgnoreProofreadRowsCommand):
            return _proofread(project, cmd)
    elif kind.__module__ == 'twobyteasr.studio.caption_editor':
        from ..studio.caption_editor import IssueDecisionsCommand
        if kind is IssueDecisionsCommand and cmd.after:
            rows = [dict(id=k, before=cmd.before[k], after=v) for k, v in cmd.after.items()]
            return FieldIntent(dict(kind='issues', rows=rows)), D.AUTOSAVE
    elif kind.__module__ in ('twobyteasr.timeline.studio_commands', 'twobyteasr.studio.subtitle_visibility'):
        from ..timeline.managed_caption_fields import reviewed_inputs
        from ..timeline.studio_commands import SetCueTranslationCommand, SetCuesAppearanceCommand, SetCuesFieldsCommand
        from ..studio.subtitle_visibility import VisibilityCommand
        if kind not in (SetCueTranslationCommand, SetCuesFieldsCommand, SetCuesAppearanceCommand, VisibilityCommand):
            return None
        if reviewed_inputs(project):
            return None  # the first edit to old confirmations also needs to capture the reviewed values
        if kind is VisibilityCommand:
            if not cmd.key or _visibility_changes_timing(project):
                return None
            return FieldIntent(dict(kind='visibility', id=cmd.key, before=cmd.before, after=cmd.after)), (
                D.PROJECT_METADATA | D.AUTOSAVE | D.CUE_STYLE | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.TIMELINE_PIXELS)
        if kind is SetCueTranslationCommand:
            return _translation(project, cmd)
        return _appearance(project, cmd, kind is SetCuesFieldsCommand)
    return None


def connect_notifications(cursor, cmd):
    """Preserve the small notifications usually emitted by redo(), including Undo."""
    if type(cmd).__module__ == 'twobyteasr.timeline.studio_commands':
        from ..timeline.studio_commands import SetCueTranslationCommand
        if type(cmd) is SetCueTranslationCommand:
            key = cmd.cue_id

            def note(project, undone):
                from ..subtitle_rules.subtitle_translation import mark_manual_intent
                from ..subtitle_rules.current_issues import invalidate
                mark_manual_intent(project, key)
                invalidate(project, (key,))
            cursor.caption_callback = note
    if type(cmd).__module__ == 'twobyteasr.studio.caption_editor':
        from ..studio.caption_editor import IssueDecisionsCommand
        if type(cmd) is IssueDecisionsCommand:
            from ..subtitle_rules.current_issues import invalidate
            # This command refreshes the review list even when a document
            # subscriber is already drawing the changed rows.
            show, changed = cursor.on_screen, cursor.changed

            def refresh(project, undone):
                invalidate(project)
                if show is not None:
                    show(undone)
                if changed is not None:
                    changed()

            cursor.caption_callback = refresh
            cursor.on_screen = cursor.changed = None


def visual_targets(project, keys, *, resolve_source=False):
    """Resolve only the selected caption rows, without lending the mutable list."""
    from .document_read import root_of
    from ..timeline.studio_edit_sequence import source_cue_id_of
    root = root_of(project)
    timeline = not resolve_source or project.render_settings.get('_cue_domain') == 'timeline'
    keys = tuple(keys)
    if root is not None:
        found = {}
        for key in keys:
            identity = key if not resolve_source or (timeline and root.tree.get_by_id(key) is not None) else source_cue_id_of(key)
            found[key] = read_cue_by_id(project, identity)
        return found
    names = {key: source_cue_id_of(key) if resolve_source else key for key in keys}
    selected = set(names) | set(names.values())
    rows = {row.id: row for row in read_records_only(project) if row.id in selected}
    return {key: rows[key if timeline and key in rows else names[key]] for key in keys}


def binary_only():
    return os.environ.get('TWOBYTEASR_NATIVE_BINARY_ONLY') == '1'


def export_compatible_json(source, destination):
    """Export one verified committed version to a new .2byteproj, never replace a file."""
    from .project_disk import write_lock
    from .unified_storage import save_compatible_copy
    with write_lock(Path(source)):
        return save_compatible_copy(source, destination)


def remember_blocks(session, cues):
    """Bound opt-in reuse to one immutable ticket. The on-disk format stays S01."""
    if len(cues.blocks) > 4096 or sum(len(block.source.data) for block in cues.blocks) > 16 << 20:
        session._ticket_blocks = {}
        return
    session._ticket_blocks = {b.source.digest: (b, size) for b, size in zip(cues.blocks, cues.sizes, strict=True)}
