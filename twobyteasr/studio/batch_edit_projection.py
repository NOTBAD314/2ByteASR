"""A single checked field proposal for a published bilingual manuscript.

Keep the normal editor's record builder (including source context, previous
versions and manual provenance), but never give it the live caption list or
replace translation records belonging to unchecked rows.
"""
from __future__ import annotations

from collections import ChainMap, deque
from weakref import ref

from ..projects.document_read import EvidenceReadView, read_fields, read_selected
from ..projects.studio_runtime_state import DirtyDomain
from ..projects.unified_document import attached
from ..subtitle_rules import subtitle_translation as st
from ..timeline.managed_caption_fields import managed_root, reviewed_inputs
from ..timeline.studio_commands import BatchReplaceTextCommand, MutationOrigin, _field_domains
from .batch_edit_source import STALE


def _contexts(project, tree, keys, translations, is_source):
    """The exact context window for each selected translation, in timeline order.

    at_rank performs a timeline search on multiple lanes. A long batch needs
    only one ordered walk, not six rank searches per translated sentence.
    """
    if len(translations) <= 12 or len(tree.lanes) == 1:
        for key in translations:
            keys.update(r.id for r in st._lines_around(tree, key, is_source))
        return read_selected(project, keys)
    from ..timeline.caption_revision import editable
    previous, following = deque(maxlen=st.CONTEXT_CUES), 0
    selected = {}
    for row in tree:
        if row.id in keys:
            selected[row.id] = row
        if not is_source(row):
            continue
        if row.id in translations:
            selected.update((r.id, r) for r in previous)
            following = st.CONTEXT_CUES
        elif following:
            selected[row.id] = row
            following -= 1
        previous.append(row)
    return [editable(row) for row in selected.values()]


def prepare_command(page, preview, plain, translations, options):
    """Leave edits needing timing handoffs or legacy normalization with the full planner."""
    from .history_drawer_ui import HistoryStack

    project = preview.source.project
    stack = page.session.undo_stack
    if not translations or not isinstance(stack, HistoryStack) or not attached(project):
        return None
    root = managed_root(project)
    if (not root or root is not preview.source.root or root.tree.original_ranks is not None
            or reviewed_inputs(project) or getattr(stack, '_rust_listen', None) or stack.step is not None):
        return None
    meta = read_fields(project, 'generation_metadata')
    bank = meta.get(st.RECORDS_KEY) or {}
    view = meta.get(st.RENDER_KEY) or {}
    if not bank or st.RENDER_KEY not in meta:
        return None
    keys = plain.keys() | translations.keys()
    for key in keys:
        row = root.tree.get_by_id(key)
        if row is None:
            raise ValueError(STALE)
        if any(r.id != key for r in root.tree.query_range(max(0, row.start_ms - 200), row.end_ms + 200)):
            return None
    # For a named source language this is the very same neighbourhood used by
    # translation_context_source. The union retains all neighbours of every
    # selected row. Without a named language, detection needs the whole text.
    draft = EvidenceReadView(project)
    language = st.named_language(draft)
    if language and not st._has_term_configuration(meta) and len(keys) * 10 < len(root.tree):
        draft.cues = _contexts(project, root.tree, keys, translations, st._is_source(draft, language))
    else:
        draft.cues = list(draft.cues)
    if any(c.transform.get('display_handoff') or c.appearance_override.get('display_handoff')
           for c in draft.cues if c.id in keys):
        return None
    partial = {st.RECORDS_KEY: dict(bank, records={key: bank['records'][key] for key in translations}),
               st.RENDER_KEY: {key: view[key] for key in translations if key in view}}
    draft.generation_metadata = ChainMap(partial, meta)
    return BilingualPlan(project, root, draft, plain, translations, page._changed, options)


class BilingualPlan(BatchReplaceTextCommand):
    """Only the Rust history stack may commit the projected fields."""

    def __init__(self, project, root, draft, values, translations, changed, options):
        super().__init__(draft, values, changed=changed, origin=MutationOrigin.SEARCH_REPLACE,
                         translation_values=translations, needle='多规则整理', **options)
        self.project = project
        self.root = root

    def redo(self):
        # A narrow translation snapshot must never run as a full-bank replacement.
        raise RuntimeError('双语整理需要当前工作台的版本检查，请重新预览。')

    undo = redo

    def prepare(self, project):
        from .caption_proposals import _put
        from .field_batches import _rows

        if project is not self.project or managed_root(project) is not self.root:
            raise ValueError(STALE)

        def fields(source, appearance):
            return {k: dict(appearance_override=v, **({'text': source[k]} if k in source else {}))
                    for k, v in appearance.items()}

        delta = _rows(self.root, fields(self.before, self.appearance_before),
                      fields(self.after, self.appearance_after), repaint=False)
        meta = read_fields(project, 'generation_metadata')
        path = ['generation_metadata', st.RECORDS_KEY]
        stored, render = meta[st.RECORDS_KEY], meta[st.RENDER_KEY]
        after = self.translation_after[st.RECORDS_KEY]
        _put(delta, stored, path, 'history', after['history'])
        for key, (value, language) in self.translation_values.items():
            old = stored['records'].get(key)
            if (not old or old != self.translation_before[st.RECORDS_KEY]['records'][key]
                    or render.get(key) != self.translation_before[st.RENDER_KEY].get(key)):
                raise ValueError(STALE)
            new = after['records'][key]
            if (new['text'] != value or new['target'] != language or new['origin'] != st.ORIGIN_MANUAL
                    or new['source_sha'] != st.source_sha(self.after.get(key, self.root.tree.get_by_id(key).text))):
                raise ValueError(STALE)
            # An indivisible record keeps the context and its owner together.
            delta.append([path + ['records', key], [old], [new]])
            _put(delta, render, ['generation_metadata', st.RENDER_KEY], key, value)
        dirty = _field_domains(('text',)) | DirtyDomain.PROJECT_METADATA | DirtyDomain.CUE_STYLE
        if not self.after:
            dirty &= ~DirtyDomain.QC
        return delta, dirty

    def on_screen(self):
        # Keep only the touched identities in the historical cursor.
        owner = ref(self.project)
        ids = tuple(self.translation_values)

        def notify(_undone):
            from ..subtitle_rules.current_issues import invalidate
            project = owner()
            if project is not None:
                for key in ids:
                    st.mark_manual_intent(project, key)
                invalidate(project, ids)

        return notify


def source_fields(root, command, manual):
    """Produce the same field deltas in one pass over a crowded set of targets.

    Fixed order only. If timing neighbours need editorial handoffs, leave
    the entire operation with the ordinary transaction planner.
    """
    from ..projects.edit_journal import changes
    from ..storage.atomic_files import whole_characters
    from .batch_edit_source import _plain

    if manual and not command.before.keys().isdisjoint(manual):
        return None
    records = []
    previous_end = edited_end = -200
    count = 0
    for rank, row in enumerate(root.tree):
        if row.start_ms < edited_end + 200:
            return None
        key = row.id
        if key in command.before:
            if row.start_ms < previous_end + 200 or not row.original_text:
                return None
            appearance = _plain(row.appearance_override)
            if 'display_handoff' in appearance or _plain(row.transform).get('display_handoff'):
                return None
            if row.text != command.before[key] or appearance != command.appearance_before[key]:
                raise ValueError(STALE)
            new = command.after[key]
            if not new.strip() or whole_characters(new) != new:
                raise ValueError(STALE)
            # The command has already remapped text marks. The writer checks
            # stored before-values and the projection validates the new cue.
            changes(appearance, command.appearance_after[key], ['cues', rank, 'appearance_override'], records)
            changes(row.text, new, ['cues', rank, 'text'], records)
            edited_end = row.end_ms
            count += 1
        previous_end = max(previous_end, row.end_ms)
    if count != len(command.after) or count != len(command.before):
        raise ValueError(STALE)
    return records, _field_domains(('text',)) | DirtyDomain.AUTOSAVE
