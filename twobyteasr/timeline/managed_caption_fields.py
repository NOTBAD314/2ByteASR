"""One caption's own fields or translation on a managed timeline.

An edit replaces that caption's row in the immutable tree and leaves every other
caption untouched. Undo installs the revision the edit started from.
"""
from __future__ import annotations

import marshal
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType

from .caption_interval_tree import EditCost
from .caption_revision import CaptionRevision, available, current, editable
from ..projects.studio_revisions import RenderCueDTO
from ..projects.studio_runtime_state import DirtyDomain, state_for


@dataclass(frozen=True, eq=False)
class RowTranslations:
    """Translation text and record of some captions, over the revision before."""
    before: CaptionRevision
    geometry: object
    small: bytes            # ({id: text or None}, {id: record or None}, container header or None)
    stamp: str

    @cached_property
    def _values(self):
        return marshal.loads(self.small)

    @property
    def changed_ids(self):
        return self._values[0].keys()

    @property
    def added_ids(self):
        return tuple(key for key, text in self._values[0].items() if text is not None)

    @cached_property
    def narrow(self):
        texts, records, _ = self._values
        return ({k: v for k, v in texts.items() if v is not None},
                {k: v for k, v in records.items() if v is not None}, {})

    @property
    def creates_records(self):
        """An old project has texts only: every other text becomes a record here too."""
        return self.before.translation_record_header() is None and self._values[2] is not None

    def record_header(self):
        header = self._values[2]
        return dict(header, history=list(header.get('history', ()))) if header is not None else None

    def apply(self, meta):
        """The saved form: these captions' entries in ``meta``, the document before this edit."""
        from ..subtitle_rules import subtitle_translation as tr
        texts, records, header = self._values
        if header is not None:
            stored = meta.get(tr.RECORDS_KEY)
            if not tr._valid_container(stored):
                stored, _ = tr._migrated_container(meta, self.before.tree, stamp=self.stamp)
            bank = stored['records'] if stored else {}
            for key, record in records.items():
                if record is None:
                    bank.pop(key, None)
                else:
                    bank[key] = record
            meta[tr.RECORDS_KEY] = dict(header, records=bank)
        view = meta.get(tr.RENDER_KEY) or {}
        for key, text in texts.items():
            if text is None:
                view.pop(key, None)
            else:
                view[key] = text
        if view or tr.RENDER_KEY in meta:
            meta[tr.RENDER_KEY] = view


def with_rows(root, cues, *, translations=None, stamp=''):
    """``root`` with these captions' rows replaced by ``cues`` (same IDs, same document order)."""
    after = CaptionRevision()
    after.parent, after.base = root.seal(), getattr(root, 'base', None) or root
    after.evidence, after.light, after.state_keys = root.evidence, root.light, root.state_keys
    after.start = after.end = 0
    after.locked = frozenset(root.tree.lanes)
    after.cost = EditCost()
    rows = [(cue.id, (RenderCueDTO.capture(cue),)) for cue in cues]
    tree = root.tree
    for key, children in rows:
        tree = tree.replace_row(key, children, after.cost)
    after.tree = tree
    after.same_captions = all(root.tree.get_by_id(key).speaker_id == children[0].speaker_id for key, children in rows)
    after.splice_operations = marshal.dumps([(key, [row.to_dict() for row in children]) for key, children in rows], 4)
    after.splice_ids = frozenset(key for key, _ in rows)
    after.wire_geometry = after.statuses = after.boundaries = MappingProxyType({})
    after.dirty_ranges = tuple((row.start_ms, row.end_ms) for key, _ in rows
                               for row in (root.tree.get_by_id(key), tree.get_by_id(key)))
    if translations is not None:
        after.metadata_patch = RowTranslations(root, tree, translations, stamp)
    return after


def managed_root(project):
    """The caption revision a field edit can start from, or None (use the ordinary transaction)."""
    attrs = vars(project)
    owner = attrs.get('_formal_owner')
    if (owner is None or owner.legacy or not owner.studio_bound or attrs.get('_caption_preview_active')
            or attrs.get('render_settings', {}).get('_cue_domain') != 'timeline' or current(project) is None):
        return None
    runtime = attrs.get('_studio_state_runtime')
    if runtime is not None and runtime._active is not None:
        return None
    return available(project)


def reviewed_inputs(project):
    """What old confirmations reviewed, written once before the first edit (``_commit_mutation`` does the same)."""
    from ..subtitle_rules.current_issues import legacy_review_inputs, LEGACY_INPUTS
    legacy = legacy_review_inputs(project)
    if not legacy or LEGACY_INPUTS in project.studio_state:
        return {}
    return {LEGACY_INPUTS: {key: list(value) for key, value in legacy.items()}}


def ensure_records(project, root):
    """Give an old text-only project its translation records (``subtitle_translation.migrate``)."""
    from ..subtitle_rules import subtitle_translation as tr
    if root.translation_record_header() is not None:
        return root
    prepared = getattr(getattr(root, 'base', None) or root, '_legacy_epochs', None)
    if prepared is not None and not root._translation_changes()[0]:
        count = len(prepared[0])
    else:
        count = sum(bool(str(root.translation_at(key) or '').strip()) for key in root.translation_keys())
    if not count:
        return root
    stamp, header = tr._now(), tr._empty_container()
    header.pop('records')
    header['history'] = [{'at': stamp, 'kind': 'migrate', 'records': count}]
    after = with_rows(root, [editable(next(iter(root.tree)))], translations=marshal.dumps(({}, {}, header), 4), stamp=stamp)
    after.install(project, previous=root)
    runtime = vars(project).get('_studio_state_runtime')
    if runtime is not None:
        runtime.reindex_cues(project)
    return after


HANDOFF_DOMAINS = (DirtyDomain.CUE_TIMING | DirtyDomain.TRANSFORM | DirtyDomain.QC | DirtyDomain.AUTOSAVE
                   | DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW)


def commit_fields(project, root, cue, kind, *, action_id, dirty, state=None, metadata_fields=(), translations=None, stamp=''):
    """Publish ``cue`` in place of its row. ``state`` holds the studio_state entries to write (None removes one).

    Typing goes on from the revision before the first key, so a caption adds one
    step to the history chain however long it is edited."""
    from .managed_handoffs import settled
    cue.validate()
    owner, base, touched = (cue.id, kind), root, {cue.id}
    while vars(base).get('row_owner') == owner:
        touched |= base.splice_ids
        base = base.parent
    after = with_rows(base, [cue], translations=translations, stamp=stamp)
    after.row_owner = owner
    if dirty & DirtyDomain.CUE_CONTENT:
        final = settled(project, after, (cue.id,))
        if final is not after:
            final.row_owner = owner
            touched |= final.splice_ids
            after = final
    after.seal()
    neighbours = [key for key in touched - {cue.id} if root.tree.get_by_id(key) != after.tree.get_by_id(key)]
    if neighbours or root.tree.get_by_id(cue.id).end_ms != after.tree.get_by_id(cue.id).end_ms:
        dirty |= HANDOFF_DOMAINS
    note = vars(project).get('_journal_handoff_capture')
    for key in neighbours if note is not None else ():
        row = after.tree.get_by_id(key)
        rank = root.tree.original_ranks[key] if root.tree.original_ranks is not None else root.tree.row_number(key)
        note(rank, editable(root.tree.get_by_id(key)), (row.end_ms, editable(row).transform))
    fields, _ = project.studio_state, project.generation_metadata       # both banks exist before the switch
    runtime = state_for(project)
    ids = frozenset((cue.id, *neighbours))
    with runtime.transaction(project, action_id=action_id, dirty=dirty, affected_cue_ids=ids, replace_cues=True,
                             affected_ranges=[(row.start_ms, row.end_ms) for key in ids
                                              for row in (root.tree.get_by_id(key), after.tree.get_by_id(key))],
                             studio_state_keys=tuple(state or ()), generation_metadata_keys=metadata_fields,
                             caption_switch=(root, after)) as transaction:
        transaction.local_caption_state, transaction.caption_ids = True, ids
        after.install(project, previous=root)
        for key, value in (state or {}).items():
            if value is None:
                fields.pop(key, None)
            else:
                fields[key] = value
    return runtime
