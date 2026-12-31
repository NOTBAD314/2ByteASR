"""A structural translation splice pinned to its two immutable geometry roots."""
from dataclasses import dataclass, replace
from functools import cached_property
import marshal
from types import SimpleNamespace, MappingProxyType


@dataclass(frozen=True, eq=False)
class TranslationChange:
    before: object
    geometry: object
    added_ids: tuple
    stamp: str
    cuts: tuple

    def __init__(self, before, geometry, added_ids, cuts=(), *, stamp=None):
        from ..subtitle_rules.subtitle_translation import _now
        object.__setattr__(self, 'stamp', stamp or _now())
        object.__setattr__(self, 'before', before)
        object.__setattr__(self, 'geometry', geometry)
        object.__setattr__(self, 'added_ids', tuple(added_ids))
        object.__setattr__(self,'cuts',cuts)

    def _removed(self):
        seen=set()
        for rows,a,b,locked in self.cuts:
            for item in rows.query_range(a,b):
                if item.speaker_id in locked or item.id in seen:continue
                if len(self.cuts)==1 and rows is self.before.tree and a<=item.start_ms and item.end_ms<=b:
                    seen.add(item.id)
                    yield item
                    continue
                if self.geometry.get_by_id(item.id) is None:
                    row=self.before.tree.get_by_id(item.id)
                    if row is not None:
                        seen.add(row.id)
                        yield row

    @cached_property
    def removed(self):
        order=self.before.tree.original_ranks
        return tuple(sorted(self._removed(),key=(lambda r:order[r.id]) if order is not None
                            else (lambda r:(r.start_ms,r.end_ms,r.id))))

    @cached_property
    def creates_records(self):
        return bool(self.added_ids and self.before.translation_record_header() is None and
                    (any(self.before.translation_at(k) for k in self.added_ids) or
                     any(self.before.translation_at(row.id) for row in self._removed())))

    def _legacy_merge(self):
        """A legacy string bank has no prior record history or estimated groups.

        Project only the one new child's payload. Migrating a bank of unrelated
        records here would block the first paint on the full document.
        """
        from .caption_revision import editable
        from ..projects.studio_revisions import RenderCueDTO, thaw_json
        from ..subtitle_rules import subtitle_translation as tr
        if len(self.added_ids)!=1 or self.before.translation_record_header() is not None or len(self.removed)<2:
            return None
        source=[(r,str(v)) for r in self.removed if (v:=self.before.translation_at(r.id)) and str(v).strip()]
        if not source:return None
        texts,marks=[],[]
        offset=0
        for parent,text in sorted(source,key=lambda item:(item[0].start_ms,item[0].id)):
            if texts:offset+=1
            override=thaw_json(parent.appearance_override)
            for m in (override.get('translation',{}) or {}).get('text_marks',()):
                marks.append(dict(m,start=m['start']+offset,end=m['end']+offset))
            texts.append(text)
            offset+=len(text)
        cue=editable(self.geometry.get_by_id(self.added_ids[0]))
        parent,text=source[0]
        record=tr._record(text,parent.text,origin=tr.ORIGIN_MANUAL,legacy=True,updated_at=self.stamp)
        record.update(text='\n'.join(texts),structural_parents=[p.id for p,_ in source])
        cue.appearance_override.pop('translation_group',None)
        cue.appearance_override.setdefault('translation',{})['text_marks']=marks
        return {cue.id:record['text']},{cue.id:record},{cue.id:RenderCueDTO.capture(cue)}

    @cached_property
    def narrow(self):
        """Only the participating parents/children can contribute new marks or text."""
        from .caption_revision import editable
        from .caption_translation_splice import TranslationSplice
        from ..projects.studio_revisions import RenderCueDTO
        merged=None if self.cuts else self._legacy_merge()
        if merged is not None:return merged
        removed=[editable(row) for row in self.removed]
        added=[editable(self.geometry.get_by_id(k)) for k in self.added_ids]
        ids=[row.id for row in removed+added]
        meta={'translations':{k:v for k in ids if (v:=self.before.translation_at(k)) is not None}}
        header=self.before.translation_record_header()
        if header is not None:
            meta['translation_records']=dict(header,records={k:v for k in ids
                if (v:=self.before.translation_at(k,record=True)) is not None})
        mini=SimpleNamespace(generation_metadata=meta,cues=removed)
        splice=TranslationSplice(mini,removed,added,stamp=self.stamp,derive=not self.cuts)
        splice.apply(mini,True)
        return (meta['translations'],meta.get('translation_records',{}).get('records',{}),
                {row.id:RenderCueDTO.capture(row) for row in added})

    @cached_property
    def result(self):
        from .caption_revision import editable
        from .caption_translation_splice import TranslationSplice
        from ..projects.studio_revisions import RenderCueDTO
        metadata = self.before.field('generation_metadata', inline_only=True)
        removed_ids = [row.id for row in self.removed]
        if not self.added_ids and 'translation_records' not in metadata and isinstance(metadata.get('translations'), dict):
            for key in removed_ids:
                metadata['translations'].pop(key, None)
            added = []
        else:
            mini = SimpleNamespace(generation_metadata=metadata, cues=self.before.tree)
            removed = [editable(self.before.tree.get_by_id(key)) for key in removed_ids]
            added = [editable(self.geometry.get_by_id(key)) for key in self.added_ids]
            splice = TranslationSplice(mini, removed, added, stamp=self.stamp, derive=not self.cuts)
            splice.apply(mini, True)
        return marshal.dumps(metadata, 2), MappingProxyType({row.id:RenderCueDTO.capture(row) for row in added})


@dataclass(frozen=True, slots=True, eq=False)
class TranslatedCue:
    row: object
    change: TranslationChange

    def __getattr__(self, key):
        if key == 'appearance_override':
            return self.change.narrow[2][self.row.id].appearance_override
        return getattr(self.row, key)

    def __reduce__(self):
        return replace, (replace(self.row, appearance_override=self.appearance_override),)

    def to_dict(self):
        from ..projects.studio_revisions import thaw_json
        return dict(self.row.to_dict(), appearance_override=thaw_json(self.appearance_override))

    def with_interval(self, start, end):
        return replace(self, row=self.row.with_interval(start, end))
