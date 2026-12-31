"""Narrow an immutable caption revision before the preview actor thaws any fields."""
from dataclasses import replace

from ..projects.studio_revisions import CaptionField, FrozenBlob, FrozenMap, freeze_json, thaw_json


def for_ids(revision,root,requested):
    from ..caption_style.bilingual_layout import COMPANION_SUFFIX
    ids=set(requested)
    ids.update(k[:-len(COMPANION_SUFFIX)] for k in requested if k.endswith(COMPANION_SUFFIX))
    tree=root.tree
    rows={k:r for k in ids if (r:=tree.get_by_id(k)) is not None}
    state=dict(revision.studio_state.items) if isinstance(revision.studio_state,FrozenMap) else {}
    if thaw_json(state.get('show_speaker_names')):
        # Name positioning depends on other text in the same time interval.
        for cue in tuple(rows.values()):
            rows.update((other.id,other) for other in tree.query_range(cue.start_ms,cue.end_ms))
    ordered=tuple(sorted(rows.values(),key=lambda r:(r.start_ms,r.end_ms,r.id)))
    receipts,overrides={},{}
    for key in rows:
        receipt,override=root.row_state(key)
        if receipt is not None:receipts[key]=receipt
        if override is not None:overrides[key]=override
    if 'caption_timeline' in state:
        state['caption_timeline']=freeze_json({'version':1,'instances':receipts})
    if 'term_word_overrides' in state:state['term_word_overrides']=freeze_json(overrides)
    for key in ('cue_statuses','review_risks','review_confirmations'):
        state.pop(key,None)
    metadata=revision.generation_metadata
    frozen=dict(metadata.items) if isinstance(metadata,FrozenMap) else {}
    translations=frozen.get('translations')
    base=getattr(root,'base',None) or root
    if (isinstance(metadata,CaptionField) or isinstance(translations,CaptionField) or
            isinstance(translations,FrozenBlob) and translations.data is base.metadata_blobs.get('translations')):
        from ..timeline.studio_edit_sequence import source_cue_id_of
        keys=rows.keys()|{source_cue_id_of(k) for k in rows}
        frozen['translations']=freeze_json({k:v for k in keys if (v:=root.translation_at(k)) is not None})
        if isinstance(metadata,CaptionField):
            from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET, container_target_value
            # A whole render_metadata field has no projected keys yet. Read
            # just its target and the requested rows, never thaw the bank.
            target = container_target_value(root.translation_record_header() or {})
            if target != DEFAULT_TARGET:
                frozen['_render_translation_target'] = target
            if 'speaker_names' in base.metadata_blobs:
                frozen['speaker_names']=FrozenBlob(base.metadata_blobs['speaker_names'])
        metadata=FrozenMap(tuple(sorted(frozen.items())))
    return replace(revision,cues=ordered,timeline_cues=None,
                   studio_state=FrozenMap(tuple(sorted(state.items()))),generation_metadata=metadata)
