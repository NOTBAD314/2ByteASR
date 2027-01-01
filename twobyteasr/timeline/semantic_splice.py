"""Local media/caption edits on the published Studio document.

Prepare the existing media command against the selected rows, then splice its
actual before/after payload into the indexed caption root. No per-edit copy of
the rest of the document and no second undo stack.
"""
from __future__ import annotations

from bisect import bisect_right
from copy import deepcopy
import marshal
from types import MappingProxyType

from ..projects.document_read import published_root, read_fields, read_selected
from ..projects.studio_revisions import RenderCueDTO
from .caption_interval_tree import EditCost
from .caption_revision import CaptionRevision, available
from .managed_caption_fields import RowTranslations
from .studio_caption_timeline import KEY


def selected_draft(project, ids):
    """Use the ordinary full transaction when other captions can also be affected."""
    from .studio_clip_edit import media_view

    if not ids or len(ids) > 128 or published_root(project) is None:
        return None
    root = available(project)
    if (root is None or len(root.tree) <= len(ids) or root.tree.original_order is not None
            or root.may_have_parents()):
        return None
    draft = media_view(project)
    if draft is None:
        return None
    draft.cues = list(read_selected(project, ids))
    if len(draft.cues) != len(ids):
        return None
    del draft._captions_elsewhere
    draft.asr_evidence = root.evidence
    state = read_fields(project, 'studio_state')
    draft.studio_state[KEY] = {'version': 1, 'instances': {}}
    for key in ids:
        receipt, override = root.row_state(key)
        if receipt:
            draft.studio_state[KEY]['instances'][key] = receipt
        if override:
            draft.studio_state.setdefault('term_word_overrides', {})[key] = override
    # These two small banks are committed as project fields by ClipEditCommand.
    for name in ('manual_caption_text', 'glossary_proofread_review'):
        if name in state:
            draft.studio_state[name] = deepcopy(state[name])
    if 'cue_statuses' in state:
        statuses = state['cue_statuses']
        draft.studio_state['cue_statuses'] = {key: statuses[key] for key in ids if key in statuses}
    header = root.translation_record_header()
    if header is not None:
        draft.generation_metadata['translation_records'] = dict(header, records={
            key: row for key in ids if (row := root.translation_at(key, record=True)) is not None})
    draft.generation_metadata['translations'] = {
        key: row for key in ids if (row := root.translation_at(key)) is not None}
    return draft, root


def _payload(command, key, default=None):
    return marshal.loads(command.after_state[key]) if key in command.after_state else default


def _revision(root, command):
    """Insert, remove or move the owned rows, retaining absolute word and translation receipts."""
    from ..subtitle_rules.subtitle_translation import _now

    after = CaptionRevision()
    after.base, after.parent = getattr(root, 'base', None) or root, root
    after.light, after.evidence = root.light, root.evidence
    after.start = after.end = 0
    after.locked, after.cost = frozenset(root.tree.lanes), EditCost()
    tree = root.tree
    operations, intervals, boundaries = [], [], {}
    receipts = (marshal.loads(command.receipt_patch.after) if command.receipt_patch else
                _payload(command, KEY, {}).get('instances', {}))
    overrides = _payload(command, 'term_word_overrides', {})
    statuses = _payload(command, 'cue_statuses', {})
    for key in sorted(command.affected_cues):
        old = tree.get_by_id(key)
        if old is not None:
            intervals.append((old.start_ms, old.end_ms))
        row = (command.after_cue_rows or {}).get(key)
        if row is None and key in command.cue_shifts:
            start, end, delta = command.cue_shifts[key]
            from .caption_revision import editable
            row = editable(old).with_interval(start+delta, end+delta)
        if row is not None:
            intervals.append((row.start_ms, row.end_ms))
            prior, term = root.row_state(key) if old is not None else (None, None)
            boundaries[key] = marshal.dumps((receipts.get(key, prior), overrides.get(key, term)), 2)
            record = RenderCueDTO.capture(row)
        if old is None:
            if row is None or not len(tree):
                return None
            place = bisect_right(tree, (record.start_ms, record.end_ms, record.id),
                                 key=lambda r: (r.start_ms, r.end_ms, r.id))
            anchor = tree[min(place, len(tree) - 1)]
            children = (record, anchor) if place < len(tree) else (anchor, record)
            identity = anchor.id
        else:
            children = () if row is None else (record,)
            identity = key
        tree = tree.replace_row(identity, children, after.cost)
        operations.append((identity, [c.to_dict() for c in children]))
    after.tree = tree
    after.splice_operations = marshal.dumps(operations, 4)
    after.splice_ids = command.affected_cues
    after.wire_geometry = MappingProxyType({})
    after.statuses = MappingProxyType({k: v for k, v in statuses.items() if k in command.affected_cues})
    after.state_keys = root.state_keys | {KEY} | ({'cue_statuses'} if after.statuses else set())
    after.boundaries = MappingProxyType(boundaries)
    after.dirty_ranges = tuple(intervals)
    splice = command.caption_translations
    from .caption_translation_splice import RemovedTranslations
    if isinstance(splice, RemovedTranslations) and splice.entries:
        removed = dict.fromkeys(splice.entries)
        after.metadata_patch = RowTranslations(root, tree, marshal.dumps((removed, removed, None), 4), _now())
    elif getattr(splice, 'active', False):
        header = {k: v for k, v in splice.template.items() if k != 'records'}
        small = marshal.dumps((splice.after_view, splice.after, header), 4)
        after.metadata_patch = RowTranslations(root, tree, small, _now())
    return after.seal()


def local_command(project, ids, prepare):
    """Return None for a full-draft fallback. Do not mutate the operation's live inputs."""
    from .managed_handoffs import carries_further

    scope = selected_draft(project, ids)
    if scope is None:
        return None
    draft, root = scope
    command = prepare(draft)
    if not command.affected_cues:
        return None
    after = _revision(root, command)
    if after is None or carries_further(project, root, after, command.affected_cues):
        return None
    command.project = project
    command.caption_roots = root, after
    command.before_cues, command.after_cues = root.tree, after.tree
    command.root_ranges = after.dirty_ranges
    command.receipt_patch = command.caption_translations = None
    command.state_keys -= {KEY, 'term_word_overrides', 'cue_statuses'}
    command.media_revision = getattr(vars(project).get('_studio_state_runtime'), 'playback_revision', None)
    return command
