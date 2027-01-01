"""The editorial hand-off rule around one managed edit.

A short overlap between two speakers gives way to the incoming caption
(``subtitle_rules/display_timing.py``). The rule looks at recognition evidence
and at neighbouring captions only, so a managed edit runs the same function over
the captions around it (``replan_editorial_handoffs`` says which) instead of
reading the whole document.
"""
from __future__ import annotations

from collections import ChainMap
from copy import copy

from .caption_revision import editable
from .studio_caption_timeline import KEY
from ..projects.document_read import FieldDirectory, ReadFields, read_fields
from ..projects.save_ownership import access

_NEAR = 200     # a caption gives way by at most this much


def _fields(project, name):
    """One of the project's fields for looking up single keys, without borrowing it.

    A ripple is prepared in read mode. There a field that nobody has opened yet would be
    written out into the project, and the next edit would no longer be a managed one."""
    held = vars(project)
    owner, root = held.get('_formal_owner'), held.get('_caption_revision')
    if name in held or root is None or name in getattr(owner, 'banks', ()):
        return read_fields(project, name)
    return ReadFields(FieldDirectory(root, name, owner))


def _giving_way(tree, key):
    """IDs of the captions that were shortened for this one; they end where it starts."""
    row = tree.get_by_id(key)
    return [] if row is None else [
        other.id for other in tree.query_range(max(0, row.start_ms - _NEAR), row.start_ms + _NEAR)
        if str(editable(other).transform.get('display_handoff', {}).get('successor_id', '')) == key]


def changes_near(project, root, keys, previous=(), before=None):
    """``{caption id: (end, transform)}`` the rule wants at ``root`` after ``keys`` were edited.

    ``previous`` holds rows as they were: what they moved or went away from is looked
    at again too. ``before`` is the revision the edit started from: a trimmed caption
    may have moved away from the one that gave way to it."""
    tree = root.tree
    edited = [row for key in keys if (row := tree.get_by_id(key)) is not None]
    spans = [(row.start_ms, row.end_ms) for row in (*edited, *previous)]
    if not spans:
        return {}
    for key in {row.id for row in edited}:
        for other in {*_giving_way(tree, key), *(_giving_way(before.tree, key) if before else ())}:
            if (row := tree.get_by_id(other)) is not None:
                spans.append((row.start_ms, row.end_ms))
    from ..subtitle_rules.display_timing import evidence_of, handoffs_seen, replan_editorial_handoffs

    def pick(spans):
        found = {row.id: row for low, high in spans for row in tree.query_range(low, high)}
        return [editable(row) for row in found.values()]

    def receipt_of(key):
        return root.row_state(key)[0]

    def view_of(rows):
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
                             _fields(project, 'studio_state'))
        for name in ('_caption_revision', '_studio_state_runtime'):
            vars(view).pop(name, None)
        view.studio_state, view.generation_metadata = state, {}
        view.asr_evidence = evidence_of(rows, receipts.get, root.evidence)
        return view

    changes = replan_editorial_handoffs(spans, pick, receipt_of, view_of, handoffs_seen(project))
    if changes and (_fields(project, 'generation_metadata').get('display_overlap_audit') or {}).get('status') == 'user_undone':
        return {}
    return changes


def carries_further(project, before, after, keys):
    """Whether the rule wants another end for any caption once ``keys`` go from ``before`` to ``after``.

    Only the full transaction writes those ends, so the short path asks this first and
    is not taken for an edit that the ordinary one would carry further."""
    return bool(changes_near(project, after, keys,
                             previous=[row for key in keys if (row := before.tree.get_by_id(key)) is not None]))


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
