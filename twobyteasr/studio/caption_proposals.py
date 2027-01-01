"""Caption edits prepared from immutable command inputs, published by the writer.

Only text edits which keep the same identities, order and geometry belong
here. Structural QC, editorial handoffs and combined commands have their
own planners. No Qt redo or observer runs while constructing a proposal.
"""
from copy import deepcopy

from ..projects.document_read import read_cues, read_fields, read_records_only, read_selected
from ..projects.edit_journal import changes
from ..projects.project_fields import formal
from ..projects.studio_project import borrowed_record
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from ..timeline.caption_locks import command_blocked
from ..timeline.managed_caption_fields import reviewed_inputs

_STATE, _META = 'studio_state', 'generation_metadata'
_RECORDS, _VIEW = 'translation_records', 'translations'
_DIRTY = (D.CUE_CONTENT | D.TIMELINE_PIXELS | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW
          | D.PROJECT_METADATA | D.QC | D.AUTOSAVE)
_MISSING = object()


def _require(ok):
    if not ok:
        raise ValueError('字幕或译文已变化，请重新选择')


def _put(delta, bank, path, key, value):
    """Distinguish an omitted field from an empty one, also on undo."""
    old = bank.get(key, _MISSING)
    if value is _MISSING:
        if old is not _MISSING:
            delta.append([path + [key], [old], []])
    elif old is _MISSING:
        delta.append([path + [key], [], [value]])
    else:
        changes(old, value, path + [key], delta)


def _changed_records(cmd):
    before, after = ((side.get(_RECORDS) or {}).get('records', {}) for side in (cmd.before, cmd.after))
    return tuple(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def check_translation_scope(project,cmd):
    """Check declared writes before any legacy/macro fallback can run."""
    before,after=cmd.before,cmd.after
    targets={*cmd.cue_ids,*cmd.beside}
    old_view,new_view=before.get(_VIEW) or {},after.get(_VIEW) or {}
    old,new=((side.get(_RECORDS) or {}).get('records',{}) for side in (before,after))
    meta=read_fields(project,_META)
    for key in (_RECORDS,_VIEW):
        _require(deepcopy(meta.get(key))==before.get(key))
    for key in (old_view.keys()|new_view.keys())-targets:
        _require(old_view.get(key,_MISSING)==new_view.get(key,_MISSING))
    for key in (old.keys()|new.keys())-targets:
        if old.get(key)!=new.get(key):
            # Legacy text-only rows may gain equivalent provenance.
            _require(key not in old and key in old_view and key in new and
                     new[key].get('text')==old_view[key])


def on_published(cmd):
    """The cursor retains only the small external receipt, never the command."""
    if type(cmd).__module__ == 'twobyteasr.studio.studio_bilingual':
        from .studio_bilingual import ApplyTranslationSnapshotCommand, ManualTranslationCommand
        if type(cmd) is ManualTranslationCommand:
            ids, outcome = (cmd.cue_id,), None
        elif type(cmd) is ApplyTranslationSnapshotCommand:
            ids, outcome = _changed_records(cmd), cmd.outcome
        else:
            return None

        def notify(project, undone):
            from ..subtitle_rules.subtitle_translation import mark_manual_intent
            from ..subtitle_rules.current_issues import invalidate
            if outcome is not None:
                outcome.update(applied=not undone, error=None)
            for key in ids:
                mark_manual_intent(project, key)
            invalidate(project, ids)
        return notify
    if type(cmd).__name__ == 'AdoptReviewCandidateCommand':
        from ..timeline.studio_commands import AdoptReviewCandidateCommand
        if type(cmd) is AdoptReviewCandidateCommand and cmd._text_applied is not None:
            notify = cmd._text_applied
            old, new = cmd.before['text'], cmd.after['text']
            return lambda project, undone: notify(old if undone else new)
    return None


def describe_manual(cmd, cue, value, target):
    """Keep migration local even for a legacy project with only a render view."""
    from ..subtitle_rules import subtitle_translation as st
    meta = read_fields(cmd.project, _META)
    header, view = meta.get(_RECORDS), meta.get(_VIEW, {})
    cmd.had_container = st._valid_container(header)
    cmd.had_render, cmd.before_render = _VIEW in meta, view.get(cue.id)
    cmd.reconciled, cmd.migration = (), None
    cmd.target = st.container_target_value(header) if cmd.had_container else st.DEFAULT_TARGET
    if target is not None and st.normalize_target(target) != cmd.target:
        raise ValueError('译文语言已切换，请重新选择字幕后编辑')
    cmd.raw_record = deepcopy(header['records'].get(cue.id)) if cmd.had_container else None
    record = cmd.raw_record
    if not cmd.had_container:
        cmd.migration_view = deepcopy(view)
        cmd.migration, _ = st._migrated_container(meta, read_records_only(cmd.project))
        if cmd.migration:
            record = cmd.migration['records'].get(cue.id)
    elif str(cmd.before_render or '').strip() and (record or {}).get('text') != cmd.before_render:
        small = dict(header, records={cue.id: record}, history=[])
        migrated, _ = st._migrated_container({_RECORDS: small, _VIEW: {cue.id: cmd.before_render}}, [cue])
        cmd.reconciled = tuple(migrated['history'])
        record = migrated['records'][cue.id]
    cmd._describe(record, cue, value)


def _noted(project, records):
    """Freeze the same first-observed note that reopening would otherwise add.

    A whole-record inverse must match exactly after reopening. Never replace
    an actual provider context identity or attach today's context to stale text.
    """
    from ..projects.document_read import EvidenceReadView, root_of
    from ..subtitle_rules import subtitle_translation as st
    bare = [key for key, record in records.items() if record.get('text') and not record.get('source_context_identity')]
    if not bare:
        return records
    view = EvidenceReadView(project)
    view.cues = read_records_only(project)
    root = root_of(project)
    near = root is not None and len(bare) <= 16 and st.named_language(view)
    source = None if near else st.translation_context_source(view)
    for key in bare:
        record = records[key]
        if near:
            source = st.translation_context_source(view, (root.tree, key))
        cue = source.cue(key)
        if cue is not None and record.get('source_sha') == st.source_sha(cue.text):
            records[key] = dict(record, **st._context_note(source, key, 'first_observed_project_revision'))
    return records


def _manual(cmd, meta, cues, delta):
    from ..subtitle_rules import subtitle_translation as st
    key = cmd.cue_id
    stored = meta.get(_RECORDS)
    view = meta.get(_VIEW, {})
    _require(cmd.after['source_text'] == cues[key].text and view.get(key) == cmd.before_render
             and (_VIEW in meta) == cmd.had_render and st._valid_container(stored) == cmd.had_container)
    if cmd.had_container:
        _require(st.container_target_value(stored) == cmd.target and stored['records'].get(key) == cmd.raw_record)
    else:
        _require(cmd.migration_view == deepcopy(view))
        stored = cmd.migration or st._empty_container(cmd.target)
    history = list(stored.get('history', ()))
    history.extend(event for event in cmd.reconciled if event not in history)
    history.append(cmd.history)
    history = history[-st.MAX_HISTORY:]
    if cmd.had_container:
        _put(delta, stored, [_META, _RECORDS], 'history', history)
        record = _noted(cmd.project, {key: cmd.after})[key]
        _put(delta, stored['records'], [_META, _RECORDS, 'records'], key, record)
    else:
        records = dict(stored['records'])
        records[key] = cmd.after
        _put(delta, meta, [_META], _RECORDS, dict(stored, records=_noted(cmd.project, records), history=history))
    value = cmd.after['text']
    if cmd.had_render:
        _put(delta, view, [_META, _VIEW], key, value or _MISSING)
    else:
        # The first manual clear on a managed project creates a record only.
        if value or 'cues' in vars(cmd.project):
            _put(delta, meta, [_META], _VIEW, {key: value} if value else {})


def _batch(cmd, state, meta, cues, delta):
    from ..subtitle_rules import subtitle_translation as st
    records = (cmd.after.get(_RECORDS) or {}).get('records', {})
    changed = _changed_records(cmd)
    noted = _noted(cmd.project, {k: records[k] for k in changed if k in records})
    for key in (_RECORDS, _VIEW):
        # IndexedDictionary is a lazy dict; compare its materialized entries.
        old = deepcopy(meta.get(key))
        _require(old == cmd.before.get(key))
        new = cmd.after.get(key)
        if key == _RECORDS and new is not None:
            new = dict(new, records={**records, **noted})
        _put(delta, {key: old} if key in meta else {}, [_META], key, _MISSING if new is None else new)
    before = (cmd.before.get(_RECORDS) or {}).get('records', {})
    old_view, new_view = cmd.before.get(_VIEW) or {}, cmd.after.get(_VIEW) or {}
    if any(k not in cues and old_view.get(k) != new_view.get(k) for k in old_view.keys() | new_view.keys()):
        return False
    for key in changed:
        record = records.get(key) or {}
        if key in cmd.beside:
            continue                # its caption is away with an ignored speaker, where its text is looked up
        if key not in cues:
            # Only an explicit target can change a translation. Reconciliation
            # of other legacy rows stays with the original migration planner.
            return False
        if record.get('text') != (before.get(key) or {}).get('text') and record.get('source_sha'):
            _require(record['source_sha'] == st.source_sha(cues[key].text))
    for key, override in cmd.appearance_after.items():
        _require(cues[key].appearance_override == cmd.appearance_before[key])
        cues[key].appearance_override = deepcopy(override)
    if cmd.display_after is not None:
        for key, old, new in zip(('bilingual', 'bilingual_mode'), cmd.display_before, cmd.display_after):
            # Whether both layers show is the window's own setting: it may have
            # changed since the command was made, and that is no conflict.
            _require(not formal(_STATE, key) or state.get(key) == old)
            _put(delta, state, [_STATE], key, _MISSING if new is None else new)
    return True


def _adopt(cmd, state, cues, delta):
    from ..timeline.studio_commands import HUMAN_TEXT_ORIGINS
    if cmd.origin not in HUMAN_TEXT_ORIGINS or cmd.cue_id != cmd.source_cue_id:
        return False
    cue = cues[cmd.source_cue_id]
    _require(all(getattr(cue, k) == v for k, v in cmd.before.items()))
    for field, value in cmd.after.items():
        setattr(cue, field, deepcopy(value))
    if 'appearance_override' in cmd.after:
        cue.appearance_generation += 1
    _require(state.get('manual_caption_text', {}).get(cue.id) == cmd._manual_before)
    _put(delta, state, [_STATE], 'manual_caption_text', cmd._manual_texts(cmd.after))
    if cmd._resolve_review:
        for name, had, before, after in (
                ('cue_statuses', cmd._had_status, cmd._before_status, 'done'),
                ('review_confirmations', cmd._had_confirmation, cmd._before_confirmation, cmd._resolved_at)):
            bank = state.get(name, {})
            _require(isinstance(bank, dict) and (cue.id in bank) == had and bank.get(cue.id) == before)
            if name in state:
                _put(delta, bank, [_STATE, name], cue.id, after)
            else:
                _put(delta, state, [_STATE], name, {cue.id: after})
    return True


def _replace(cmd, state, meta, cues, delta):
    from ..timeline.studio_caption_timeline import KEY
    from ..timeline.studio_commands import ApplySafeFixesCommand
    if cmd._delta.full or cmd._translation_states is not None or cmd._selection_after is not None:
        return False
    for cue in cmd._delta.private_rows(cmd.before):
        _require(cue == cues[cue.id])
    for cue in cmd._delta.private_rows(cmd.after):
        old = cues[cue.id]
        if any(getattr(cue, k) != getattr(old, k) for k in cue.__dataclass_fields__
               if k not in ('text', 'original_text', 'appearance_override')):
            return False
        cues[cue.id] = deepcopy(cue)
    if type(cmd) is ApplySafeFixesCommand:
        before, after = cmd._word_state_before, cmd._word_state_after
    else:
        from .studio_chinese_script import _MISSING as absent
        before, after = cmd._words_before, cmd._words_after
        _require(meta.get('language', absent) == cmd._language_before)
        if cmd._language_after is not absent:
            _put(delta, meta, [_META], 'language', cmd._language_after)
        old_rows = {row.id: row for row in cmd._delta.private_rows(cmd.before)}
        for item in cmd.changes:
            if item.held:
                continue
            old = old_rows.get(item.cue_id)
            _require(old is not None and (old.text, old.original_text) == (item.before, item.original_before)
                     and cues[item.cue_id].text == item.after)
    for kind, path in [('instances', [_STATE, KEY, 'instances']), ('overrides', [_STATE, 'term_word_overrides'])]:
        bank = state.get(KEY, {}).get('instances', {}) if kind == 'instances' else state.get(path[1], {})
        for key, value in after[kind].items():
            _require(bank.get(key) == before[kind][key])
            _put(delta, bank, path, key, value)
    for key, value in getattr(cmd, '_noted', ({}, {}))[1].items():
        _require(state.get(key) == cmd._noted[0][key])
        _put(delta, state, [_STATE], key, value or _MISSING)
    splice = cmd._translations
    if not splice.active and getattr(cmd, '_records_after', None):
        records = meta[_RECORDS]['records']
        for key, value in cmd._records_after.items():
            _require(records.get(key) == cmd._records_before[key])
            _put(delta, records, [_META, _RECORDS, 'records'], key, value)
    if splice.active:
        # Same IDs on both sides. Reconciliation and script conversion may
        # update the same source record; emit exactly one final delta for it.
        stored = meta.get(_RECORDS)
        view = meta.get(_VIEW, {})
        _require((_RECORDS in meta) == splice.before_container_present and
                 (_VIEW in meta) == splice.before_view_present)
        _require(all(view.get(k) == v for k, v in splice.before_view.items()))
        if splice.before_view != splice.after_view:
            return False
        if stored is None:
            template = deepcopy(splice.template)
            _noted(cmd.project, template['records'])
            _put(delta, meta, [_META], _RECORDS, template)
        else:
            if not isinstance(stored.get('records'), dict):
                return False
            records = stored['records']
            for key, value in getattr(cmd, '_records_before', {}).items():
                _require(records.get(key) == value)
            for key, value in {**splice.after, **getattr(cmd, '_records_after', {})}.items():
                _put(delta, records, [_META, _RECORDS, 'records'], key, value if value is not None else _MISSING)
        if _VIEW not in meta:
            _put(delta, meta, [_META], _VIEW, {})
    return True


def _has_handoff(project, rows):
    """Do not publish a text-only receipt when the timing planner may run."""
    if not rows:
        return False
    if (read_fields(project, _META).get('display_overlap_audit') or {}).get('status') == 'user_undone':
        return False
    lo = min(c.start_ms for c in rows) - 200
    hi = max(c.end_ms for c in rows) + 200
    records = read_records_only(project)
    if hasattr(records, 'query_range'):
        from ..timeline.caption_revision import editable
        nearby = (editable(r) for r in records.query_range(max(0, lo), hi))
    else:
        nearby = (r for r in records if r.start_ms < hi and r.end_ms > lo)
    end = -1
    for cue in sorted(nearby, key=lambda c: c.start_ms):
        if cue.start_ms < end or cue.transform.get('display_handoff'):
            return True
        end = cue.end_ms
    return False


def prepare(project, cmd):
    """Return a detached reversible proposal, or defer the entire gesture."""
    if (type(cmd).__name__ not in {'ApplySafeFixesCommand', 'ConvertChineseScriptCommand',
                                   'ManualTranslationCommand', 'ApplyTranslationSnapshotCommand',
                                   'AdoptReviewCandidateCommand'}
            or getattr(project, '_caption_preview_active', False)):
        return None
    from .studio_bilingual import ApplyTranslationSnapshotCommand, ManualTranslationCommand
    from .studio_chinese_script import ConvertChineseScriptCommand
    from ..timeline.studio_commands import ApplySafeFixesCommand, AdoptReviewCandidateCommand
    kind = type(cmd)
    if kind not in (ApplySafeFixesCommand, ConvertChineseScriptCommand, ManualTranslationCommand,
                    ApplyTranslationSnapshotCommand, AdoptReviewCandidateCommand):
        return None
    _require(cmd.project is project and state_for(project).revision == cmd._caption_revision)
    if command_blocked(project, cmd):
        raise ValueError('字幕轨道已锁定，未修改。')
    if cmd.isObsolete():
        return [], D.NONE
    writes = cmd.caption_writes()
    ids = set(writes.original) | set(writes.translations)
    stored = getattr(cmd, '_stored_script', None)
    if stored and stored.translation and stored.ids:
        # A held record has no editable row. The full command commits both stores together.
        return None
    if stored:
        ids.difference_update(stored.ids - set(writes.original))
    state = read_fields(project, _STATE)
    meta = read_fields(project, _META)
    if (kind in (ApplySafeFixesCommand, ConvertChineseScriptCommand)
            and [row.id for row in cmd.before] != [row.id for row in cmd.after]):
        return None
    before = {row.id: row for row in read_selected(project, ids)}
    _require(before.keys() == ids)
    if _has_handoff(project, before.values()) or ids.intersection(state.get('intentional_empty_sources') or {}):
        return None
    cues = deepcopy(before)
    delta = []
    dirty = _DIRTY
    if kind is ManualTranslationCommand:
        if not hasattr(cmd, 'raw_record'):
            return None
        _manual(cmd, meta, cues, delta)
    elif kind is ApplyTranslationSnapshotCommand:
        if not _batch(cmd, state, meta, cues, delta):
            return None
        dirty |= D.CUE_STYLE
    elif kind is AdoptReviewCandidateCommand:
        if not _adopt(cmd, state, cues, delta):
            return None
        if not cmd._alignment_marker_only:
            dirty |= D.CUE_STYLE | D.TRANSFORM
    else:
        if not _replace(cmd, state, meta, cues, delta):
            return None
        dirty |= D.CUE_MODEL | D.CUE_TIMING | D.TIMELINE_INDEX
    if stored:
        for field, key, old, new in stored.links:
            owner = state if field == _STATE else meta
            _require(owner.get(key) == old)
            _put(delta, owner, [field], key, new)
    for name, value in reviewed_inputs(project).items():
        _put(delta, state, [_STATE], name, value)
    if cues != before:
        records = read_records_only(project)
        if hasattr(records, 'row_number'):
            rank = records.original_ranks.__getitem__ if records.original_ranks is not None else records.row_number
        else:
            rank = {cue.id: i for i, cue in enumerate(records) if cue.id in ids}.__getitem__
        for key, row in cues.items():
            row.validate()
            changes(borrowed_record(before[key]), borrowed_record(row), ['cues', rank(key)], delta)
    return deepcopy(delta), dirty


def _copy_entries(bank, key, paths):
    """Copy changed rows only in large ID-indexed caption banks.

    Published directories expose lazy mappings. Their copy() yields a plain
    schema dictionary. The rollback owner keeps the original bank intact.
    """
    nested = {_RECORDS: 'records', 'caption_timeline': 'instances'}
    if key in nested:
        child = nested[key]
        value = bank[key]
        if not isinstance(value, dict) or not isinstance(value.get(child), dict):
            return deepcopy(value)
        result = {k: deepcopy(v) for k, v in value.items() if k != child}
        entries = result[child] = value[child].copy()
        targets = {p[3] for p in paths if len(p) > 3 and p[2] == child}
    elif key in (_VIEW, 'term_word_overrides') and isinstance(bank[key], dict):
        entries = result = bank[key].copy()
        targets = {p[2] for p in paths if len(p) > 2}
    else:
        return deepcopy(bank[key])
    for identity in targets:
        if identity in entries:
            entries[identity] = deepcopy(entries[identity])
    return result


def project_caption(project, patches, dirty=None):
    """Replay mixed caption receipts with one transaction, never replan a handoff."""
    from .field_projection import _updates
    from .history_drawer_ui import _replay
    from ..projects.studio_project import StudioCue
    from ..subtitle_rules.current_issues import LEGACY_INPUTS
    ranks, names = set(), {_STATE: {}, _META: {}}
    allowed = {_STATE: {'cue_statuses', 'review_confirmations', 'manual_caption_text', LEGACY_INPUTS,
                        'caption_timeline', 'term_word_overrides', 'bilingual', 'bilingual_mode',
                        'set_aside_edits', 'generated_edit_caption_stash'},
               _META: {_RECORDS, _VIEW, 'language'}}
    for record, _ in _updates(patches):
        path = record[0]
        if len(path) >= 2 and path[0] in names and path[1] in allowed[path[0]]:
            names[path[0]].setdefault(path[1], []).append(path)
        elif len(path) >= 3 and path[0] == 'cues' and path[2] in (
                'text', 'original_text', 'appearance_override', 'appearance_generation'):
            ranks.add(path[1])
        else:
            return False
    special = names[_STATE].keys() & {'cue_statuses', 'review_confirmations', 'caption_timeline', 'term_word_overrides'}
    if not (special or names[_META].keys() & {_RECORDS, _VIEW} or (ranks and 'language' in names[_META])):
        return False
    data = {}
    for group, keys in names.items():
        bank = read_fields(project, group)
        data[group] = {key: _copy_entries(bank, key, paths) for key, paths in keys.items() if key in bank}
    rows = read_cues(project)
    if any(type(i) is not int or not 0 <= i < len(rows) for i in ranks):
        raise ValueError('字幕位置已变化')
    data['cues'] = {i: deepcopy(borrowed_record(rows[i])) for i in ranks}
    for record, reverse in _updates(patches):
        _replay(data, record, reverse)
    updated = {i: StudioCue(**row) for i, row in data['cues'].items()}
    for row in updated.values():
        row.validate()
    ids = {row.id for row in updated.values()}
    for record, _ in _updates(patches):
        path = record[0]
        if path[:2] == [_META, _VIEW] and len(path) > 2:
            ids.add(path[2])
        elif path in ([_META, _VIEW], [_META, _RECORDS]):
            for value in record[1] + record[2]:
                if isinstance(value, dict):
                    ids.update(value if path[1] == _VIEW else value.get('records', {}))
        elif path[:3] == [_META, _RECORDS, 'records'] and len(path) > 3:
            ids.add(path[3])
    with state_for(project).transaction(
            project, action_id='history_checkout', dirty=(dirty or D.CUE_STYLE) | _DIRTY,
            affected_cue_ids=ids, affected_ranges=[(r.start_ms, r.end_ms) for r in updated.values()],
            studio_state_keys=names[_STATE], replace_state_keys=names[_STATE],
            generation_metadata_keys=names[_META], replace_generation_keys=names[_META] if updated else (),
            snapshot_cues=False, replace_cues=bool(updated)):
        if updated:
            replacement = list(project.cues)
            for i, row in updated.items():
                replacement[i] = row
            project.cues = replacement
        for group, keys in names.items():
            live = getattr(project, group)
            for key in keys:
                if key in data[group]:
                    live[key] = data[group][key]
                else:
                    live.pop(key, None)
    return True
