"""Keep translation records and their sentence groups through structural edits."""
from copy import deepcopy
from types import SimpleNamespace
from ..subtitle_rules import subtitle_translation as translation
from ..caption_style.text_marks import layer_marks
from ..projects.studio_runtime_state import _json_snapshot


class RemovedTranslations:
    """Reversible deletion from an existing legacy cue-ID translation view."""
    fields = (translation.RENDER_KEY,)

    def __init__(self, view, removed_ids):
        self.entries = {key: deepcopy(view[key]) for key in removed_ids if key in view}

    def apply(self, project, forward, *, replace_containers=False):
        view = project.generation_metadata.get(translation.RENDER_KEY)
        if view is None or not self.entries:
            return
        if replace_containers:
            view = project.generation_metadata[translation.RENDER_KEY] = dict(view)
        for key, value in self.entries.items():
            if forward:
                view.pop(key, None)
            else:
                view[key] = deepcopy(value)


def _divided(sources, text, target):
    """``text`` shared out between the pieces of one caption, or None when it cannot be."""
    from ..subtitle_rules.translation_split import split_translation_text
    pieces = []
    for index in range(1, len(sources)):
        halves = split_translation_text(sources[index-1], ''.join(sources[index:]), text, target)
        if halves is None:
            return None
        pieces.append(halves[0])
        text = halves[1]
    return [*pieces, text]


def stored_translations(project, cues):
    """Copies of the records of ``cues`` (text only in an old project counts); no key without one."""
    held = SimpleNamespace(generation_metadata=project.generation_metadata, cues=cues)
    return {key: record for key, record in TranslationSplice(held, cues, []).before.items() if record}


class TranslationSplice:
    """The translation side of replacing the captions ``before`` by ``after``.

    ``after`` was made out of ``before``: a split shares its translation out, a merge joins them.
    A cut in the film takes captions away and brings others that have nothing to do with them: it
    passes ``returning`` ({cue_id: record, or None for no translation}). These are used as they are,
    and every other caption has its own translation or none.
    """
    fields = (translation.RECORDS_KEY, translation.RENDER_KEY)

    def __init__(self, project, before, after, *, stamp=None, returning=None):
        self.ids = {cue.id for cue in before+after}
        metadata = project.generation_metadata
        stored = metadata.get(translation.RECORDS_KEY)
        if translation._valid_container(stored):
            # Reconciliation is pure. This command only consumes the touched
            # records, and an existing container retains every other record in
            # place. Migrate a narrow view rather than cloning the whole bank.
            narrow = dict(metadata)
            narrow[translation.RECORDS_KEY] = dict(stored, records={
                key:stored['records'][key] for key in self.ids if key in stored['records']})
            narrow[translation.RENDER_KEY] = {key:metadata.get(translation.RENDER_KEY,{}).get(key)
                                             for key in self.ids}
            container, _ = translation._migrated_container(narrow, before, stamp=stamp)
        else:
            # First migration needs the complete legacy bank as its template.
            from ..projects.document_read import caption_list
            container, _ = translation._migrated_container(metadata, caption_list(project), stamp=stamp)
        records = (container or {}).get('records', {})
        self.before_container_present = 'translation_records' in metadata
        self.before_view_present = 'translations' in metadata
        self.before = {key: deepcopy(records.get(key)) for key in self.ids}
        # A text typed into the view alone is in ``before``, but not in the stored record. Undo puts that one back.
        kept = stored['records'] if translation._valid_container(stored) else self.before
        self.stored = {key: deepcopy(kept.get(key)) for key in self.ids if kept.get(key) != self.before[key]}
        self.before_view = {key: metadata.get('translations', {}).get(key) for key in self.ids}
        self.after = deepcopy(self.before)
        self.after_view = deepcopy(self.before_view)
        surviving = {cue.id for cue in after}
        for key in self.ids - surviving:
            self.after[key] = None
        if self.before_container_present:
            # Only top-level metadata is used as a template when records
            # already exist; copying the entire history only to discard it
            # made even local edits pay for every translation in the project.
            self.template = {key:deepcopy(value) for key,value in (container or {'version':1}).items()
                             if key != 'records'}
            self.template['records'] = {}
        else:
            self.template = _json_snapshot(container or {'version': 1, 'records': {}})
        for key in self.ids:
            self.after_view[key] = None
        source = [(cue, self.before.get(cue.id)) for cue in before if self.before.get(cue.id)]
        if returning is not None:
            for cue in after:
                self.after_view[cue.id] = self.before_view.get(cue.id)
                if cue.id in returning:
                    self.after[cue.id] = deepcopy(returning[cue.id])
                    text = str((returning[cue.id] or {}).get('text') or '')
                    self.after_view[cue.id] = text if text.strip() else None
        elif len(before) == 1 and len(after) > 1 and source:
            parent, record = source[0]
            from ..caption_style.text_marks import remap_marks
            pieces = _divided([cue.text for cue in after], record['text'], record.get('target', translation.DEFAULT_TARGET))
            group = deepcopy(parent.appearance_override.get('translation_group') or
                {'id': parent.id, 'original_translation': record['text'], 'original_source': parent.text,
                 'original_marks': deepcopy(layer_marks(parent, 'translation'))})
            group['review'] = 'estimated_translation_split' if pieces else 'split_needs_translation_alignment'
            for index, cue in enumerate(after):
                cue.appearance_override['translation_group'] = deepcopy(group)
                linked = deepcopy(record)
                value = pieces[index] if pieces else record['text']
                linked.update(text=value, group_id=group['id'], split_estimate=True)
                linked['split_from'] = {'cue_id':parent.id, 'source_text':parent.text, 'translation':record['text']}
                cue.appearance_override.setdefault('translation', {})['text_marks'] = remap_marks(
                    record['text'], value, layer_marks(parent, 'translation'))
                self.after[cue.id] = linked
                self.after_view[cue.id] = value
        elif len(before) > 1 and len(after) == 1 and source:
            cue = after[0]
            texts, marks, groups, offset = [], [], set(), 0
            for parent, record in sorted(source, key=lambda item: (item[0].start_ms, item[0].id)):
                group = parent.appearance_override.get('translation_group', {}).get('id')
                groups.add(group or parent.id)
                value = str(record.get('text') or '')
                if texts: offset += 1
                marks.extend(dict(m, start=m['start']+offset, end=m['end']+offset)
                             for m in layer_marks(parent, 'translation'))
                texts.append(value); offset += len(value)
            value = '\n'.join(texts)
            parent_group = before[0].appearance_override.get('translation_group', {})
            if parent_group and all(record.get('group_id') == parent_group['id'] and record.get('split_estimate') for _,record in source) and all(item.appearance_override.get('translation_group', {}).get('id') == parent_group['id'] for item in before) and translation.normalize_source(cue.text) == translation.normalize_source(parent_group.get('original_source')):
                value = parent_group['original_translation']
                marks = deepcopy(parent_group.get('original_marks', []))
            record = deepcopy(source[0][1]); record['text'] = value
            record['structural_parents'] = [item.id for item, _ in source]
            cue.appearance_override.pop('translation_group', None)
            cue.appearance_override.setdefault('translation', {})['text_marks'] = marks
            self.after[cue.id], self.after_view[cue.id] = record, value
        else:
            for cue in after:
                self.after_view[cue.id] = self.before_view.get(cue.id)
        self.active = any(value is not None for value in (*self.before.values(), *self.after.values()))

    def follow(self, cues, state):
        """Move the estimated translation marks onto the texts the records hold.

        2026-10-24 caption-marks port: in the daily line a split or merge keeps its
        records through ``split_snapshot`` / ``merged_snapshot`` (statuses, history,
        merge-back); this class then only carries the marks. ``state`` is that
        snapshot's after side."""
        from ..caption_style.text_marks import remap_marks
        records = ((state or {}).get(translation.RECORDS_KEY) or {}).get('records', {})
        for cue in cues:
            layer = cue.appearance_override.get('translation')
            if cue.id not in self.ids or not isinstance(layer, dict) or not layer.get('text_marks'):
                continue
            estimated = self.after_view.get(cue.id)
            actual = str((records.get(cue.id) or {}).get('text') or '')
            if estimated is not None and estimated != actual:
                layer['text_marks'] = remap_marks(estimated, actual, layer['text_marks'])

    def apply(self, project, forward, *, replace_containers=False):
        if not self.active: return
        meta = project.generation_metadata
        if replace_containers:
            if 'translation_records' in meta:
                existing = meta['translation_records']
                meta['translation_records'] = dict(existing, records=dict(existing.get('records', {})))
            if 'translations' in meta:
                meta['translations'] = dict(meta['translations'])
        if 'translation_records' not in meta:
            meta['translation_records'] = _json_snapshot(self.template)
        records = meta['translation_records'].setdefault('records', {})
        view = meta.setdefault('translations', {})
        for key, value in (self.after if forward else {**self.before, **self.stored}).items():
            if value is None: records.pop(key, None)
            else: records[key] = deepcopy(value)
        for key, value in (self.after_view if forward else self.before_view).items():
            if value is None: view.pop(key, None)
            else: view[key] = value
        if not forward and not self.before_container_present:
            meta.pop('translation_records', None)
        if not forward and not self.before_view_present and not view:
            meta.pop('translations', None)  # undo restores the metadata exactly (2026-10-24 port)
