"""The editorial hand-off rule around one managed edit.

A short overlap between two speakers gives way to the incoming caption
(``subtitle_rules/display_timing.py``). The rule looks at recognition evidence
and at neighbouring captions only, so a managed edit runs the same function over
the captions around it instead of reading the whole document.
"""
from __future__ import annotations

from collections import ChainMap
from copy import copy

from .caption_revision import editable
from .studio_caption_timeline import KEY
from ..projects.document_read import read_fields, read_value
from ..projects.save_ownership import access

_NEAR = 200     # reconcile_editorial_handoffs looks this far past the edited captions


def _window(tree, spans):
    """Captions the rule may read for these intervals, with the ones they hand over to."""
    low = min(a for a, _ in spans) - _NEAR
    high = max(b for _, b in spans) + _NEAR
    return tree.query_range(max(0, low), high)


def _giving_way(tree, key):
    """IDs of the captions that were shortened for this one; they end where it starts."""
    row = tree.get_by_id(key)
    return [] if row is None else [
        other.id for other in tree.query_range(max(0, row.start_ms - _NEAR), row.start_ms + _NEAR)
        if str(editable(other).transform.get('display_handoff', {}).get('successor_id', '')) == key]


def changes_near(project, root, keys, previous=(), before=None):
    """``{caption id: (end, transform)}`` the rule wants at ``root`` after ``keys`` were edited.

    ``before`` is the revision the edit started from: a trimmed caption may have
    moved away from the one that gave way to it."""
    tree = root.tree
    edited = [row for key in keys if (row := tree.get_by_id(key)) is not None]
    spans = [(row.start_ms, row.end_ms) for row in (*edited, *previous)]
    if not spans:
        return {}
    ids = {row.id for row in edited}
    for key in ids:
        for other in {*_giving_way(tree, key), *(_giving_way(before.tree, key) if before else ())}:
            if (row := tree.get_by_id(other)) is not None:
                spans.append((row.start_ms, row.end_ms))
    rows = [editable(row) for row in _window(tree, spans)]
    latest = -1
    for row in sorted(rows, key=lambda item: item.start_ms):
        if row.start_ms < latest or row.transform.get('display_handoff', {}).get('version') == 'editorial-handoff-v1':
            break
        latest = max(latest, row.end_ms)
    else:
        return {}
    if (read_value(project, 'generation_metadata', 'display_overlap_audit', {}) or {}).get('status') == 'user_undone':
        return {}
    receipts, overrides = {}, {}
    for row in rows:
        receipt, override = root.row_state(row.id)
        if receipt is not None:
            receipts[row.id] = receipt
        if override is not None:
            overrides[row.id] = override
    with access(project):
        view = copy(project)
        state = ChainMap({KEY: {'version': 1, 'instances': receipts}, 'term_word_overrides': overrides},
                         read_fields(project, 'studio_state'))
    for name in ('_caption_revision', '_studio_state_runtime'):
        vars(view).pop(name, None)
    view.cues, view.studio_state, view.generation_metadata = rows, state, {}
    view.asr_evidence = root.evidence
    from ..subtitle_rules.display_timing import reconcile_editorial_handoffs
    return reconcile_editorial_handoffs(view, ids, {row.id: editable(row) for row in previous}, apply=False)


def after_cut(project, before, root, locked):
    """Hand-offs a ripple changes: captions it trimmed, and tracks that stayed against ones that moved."""
    keys, step, first, tree = {}, root, None, root.tree
    while step is not before:
        keys.update(dict.fromkeys(step.boundaries))
        first = step.start if first is None else min(first, step.start)
        # A caption that gave way to a deleted one gets its own end back. It ends
        # where that one began, so it survives only at the cut or on a kept track.
        for row in step.parent.tree.query_range(max(0, step.start - _NEAR), step.end if locked else step.start + 1):
            giving = editable(row).transform.get('display_handoff')
            # Older recognition receipts store numeric IDs even though
            # the caption tree's keys are strings.
            if (giving and tree.get_by_id(row.id) is not None
                    and tree.get_by_id(str(giving.get('successor_id', ''))) is None):
                keys[row.id] = None
        step = step.parent
    for row in tree.query_range(first, float('inf')) if locked.intersection(tree.lanes) else ():
        if row.speaker_id not in locked:
            continue
        if editable(row).transform.get('display_handoff'):
            keys[row.id] = None
        for other in tree.query_range(row.start_ms, row.end_ms):
            shared = min(row.end_ms, other.end_ms) - max(row.start_ms, other.start_ms)
            if other.speaker_id not in locked and 0 < shared <= _NEAR:
                keys[min(row, other, key=lambda item: item.start_ms).id] = None
    return settled(project, root, keys, before)


def settled(project, root, keys, before=None):
    """``root`` with the hand-offs its edited captions call for; ``root`` itself when there are none."""
    changes = {}
    for key in keys:
        changes.update(changes_near(project, root, (key,), before=before))
    if not changes:
        return root
    from .managed_caption_fields import with_rows
    rows = []
    for key, (end, transform) in changes.items():
        cue = editable(root.tree.get_by_id(key))
        cue.end_ms, cue.transform = end, transform
        rows.append(cue)
    return with_rows(root, rows)
