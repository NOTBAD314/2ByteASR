"""Exact, small text dependencies; recognition evidence is not a search input."""
from dataclasses import dataclass
from functools import cached_property
import hashlib
import marshal
from ..diagnostics.text_work import count, measured


@measured('text_fingerprint')
def text_key(project, *, mode='both', tracks=None, track_locks=True):
    """Also catches legacy writes that emit no revision; excludes view clocks.

    ``track_locks=False``: a search that takes locked captions too does not depend on them.

    Reading occurs only on the GUI thread. Values passed to a search are
    frozen TextEntry strings and numbers, never the project or Qt widgets.
    """
    from ..projects.document_read import published_root, read_cues, read_fields
    # 2026-12-08: reading project.cues and the stored translations borrowed the whole document:
    # opening Find on 10,000 captions blocked 4 s (8 s after a few ripples: every deferred history
    # step was written out) and every later edit and save of the session took the slow path.
    meta=read_fields(project,'generation_metadata') or {}
    root=published_root(project)
    if root is not None:
        cues=_root_digest(root,mode != 'original')
        translated=None if mode == 'original' else (meta.get('translation_terminology'),meta.get('translation_glossary'))
    else:
        cues=_caption_rows(read_cues(project),mode != 'original')
        translated=None
        if mode != 'original':
            container=meta.get('translation_records') or {}
            records=container.get('records') or {}
            translated=(container.get('target'), [(key,r.get('text'),r.get('target')) for key,r in records.items()],
                        meta.get('translations'),meta.get('translation_terminology'),meta.get('translation_glossary'))
    payload=(id(project),project.project_id,mode,tuple(sorted(tracks)) if tracks is not None else None,
        cues,translated,meta.get('language'),meta.get('subtitle_imports'),
        project.studio_state.get('locked_cue_ids'),project.studio_state.get('locked_speakers') if track_locks else None,
        project.studio_state.get('subtitle_track_locks') if track_locks else None,project.media.path,project.media.fingerprint,
        project.studio_state.get('punctuation'),project.studio_state.get('math_formulas'),
        [(a.asset_id,a.canonical_source,getattr(a,'fingerprint','')) for a in project.media_pool])
    count('text_dependency_scans')
    return hashlib.sha256(marshal.dumps(payload,4)).digest()


def _caption_rows(rows, translated):
    # The end-mark flag changes what Find sees under 添加标点 (subtitle_text_targets.displayed_entries).
    from ..subtitle_rules.punctuation_style import cue_end_mark
    return [(c.id,c.text,c.start_ms,c.end_ms,c.speaker_id,bool(getattr(c,'locked',False)),
             c.appearance_override.get('translation_group') if translated else None,
             cue_end_mark(c)) for c in rows]


def _root_digest(root, translated):
    """The captions (and their translations) of one caption root; a root never changes, so once per root."""
    known=vars(root).setdefault('_text_key_digests',{})
    if translated not in known:
        from ..timeline.caption_revision import TimelineRows
        parts=[_caption_rows(TimelineRows(root.tree),translated)]
        if translated:
            header=root.translation_record_header()
            parts.append(None if header is None else (header.get('target'),
                [(key,r.get('text'),r.get('target')) for key in root.translation_keys(record=True)
                 if (r:=root.translation_at(key,record=True)) is not None]))
            parts.append([(key,text) for key in root.translation_keys() if (text:=root.translation_at(key)) is not None])
        # Format 0 writes every value out; format 4 writes a repeated object as a reference, so equal
        # captions rebuilt by an undo would give another digest.
        known[translated]=hashlib.sha256(marshal.dumps(parts,0)).digest()
    return known[translated]


@dataclass(frozen=True)
class TextSnapshot:
    key: bytes
    entries: tuple
    mode: str
    tracks: tuple | None

    @cached_property
    def lookup(self):
        return {entry.key:entry for entry in self.entries}
