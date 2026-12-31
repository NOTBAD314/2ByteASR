"""Runtime text addresses over existing cue IDs, import tracks and translation records.

No row-number pairing and no new persisted project format. A generated translation
has the same owner cue as its source, but a distinct address and review key.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
import copy
import json
from ..diagnostics.text_work import measured, count


@dataclass(frozen=True)
class TextTarget:
    cue_id: str
    layer: str
    language: str
    track_id: str
    storage: str = "cue"

    @cached_property
    def key(self):
        if self.storage == "cue":
            return self.cue_id
        return "translation:" + json.dumps([self.cue_id, self.language, self.track_id], ensure_ascii=False, separators=(",", ":"))

    def to_dict(self):
        return {
            "cue_id": self.cue_id,
            "layer": self.layer,
            "language": self.language,
            "track_id": self.track_id,
            "storage": self.storage,
        }


@dataclass(frozen=True)
class TextEntry:
    target: TextTarget
    text: str
    start_ms: int
    end_ms: int
    speaker_id: str
    source_text: str = ""
    source_cue_id: str = ""
    source_language: str = ""

    @property
    def key(self):
        return self.target.key


@dataclass(frozen=True)
class DisplayedTextEntry(TextEntry):
    """An original caption as 添加标点 shows it (2026-12-13, user): Find matches the
    automatic 、。 on the picture; ``stored`` and ``end_mark`` turn a replacement back
    into the manuscript (:func:`stored_values`)."""
    stored: str = ""
    end_mark: bool = True


def displayed_entries(project, entries):
    """Under 添加标点, original captions as the picture shows them; other entries unchanged."""
    from ..subtitle_rules.punctuation_style import add_mode_display, add_mode_editing, cue_end_mark, display_options
    entries = tuple(entries)
    if not add_mode_editing(project):
        return entries
    from ..projects.document_read import read_cues
    wanted = {e.target.cue_id for e in entries if e.target.storage == 'cue' and e.target.layer == 'original'}
    flags = {cue.id: cue_end_mark(cue) for cue in read_cues(project) if cue.id in wanted}
    options = display_options(project)
    # 10,000 captions take ~0.2 s to style; a search after one edit restyles only that caption.
    key = (options['language'], options['protected_terms'], options['math'])
    cache = vars(project).get('_add_mode_display_cache')
    if cache is None or cache[0] != key or len(cache[1]) > 100_000:
        cache = vars(project)['_add_mode_display_cache'] = (key, {})
    known = cache[1]
    shown = []
    for entry in entries:
        mark = flags.get(entry.target.cue_id) if entry.target.storage == 'cue' and entry.target.layer == 'original' else None
        if mark is not None:
            text = known.get((entry.text, mark))
            if text is None:
                text = known[entry.text, mark] = add_mode_display(entry.text, end_mark=mark, **options)
            entry = DisplayedTextEntry(entry.target, text, entry.start_ms, entry.end_ms, entry.speaker_id,
                                       entry.source_text, entry.source_cue_id, entry.source_language, entry.text, mark)
        shown.append(entry)
    return tuple(shown)


def stored_values(project, values, entries):
    """(values, entries, end_marks) for :func:`text_edit_submission.submit_text_changes`.

    Values typed against :class:`DisplayedTextEntry` texts become manuscript values;
    ``end_marks`` holds the captions whose automatic final mark a replacement turned
    off (or back on)."""
    from ..subtitle_rules.punctuation_style import display_options, stored_from_display
    values, plain, marks, options = dict(values), dict(entries), {}, None
    for key, entry in entries.items():
        if not isinstance(entry, DisplayedTextEntry):
            continue
        plain[key] = TextEntry(entry.target, entry.stored, entry.start_ms, entry.end_ms, entry.speaker_id,
                               entry.source_text, entry.source_cue_id, entry.source_language)
        if key not in values:
            continue
        options = options or display_options(project)
        values[key], mark = stored_from_display(entry.stored, values[key], end_mark=entry.end_mark, **options)
        if mark != entry.end_mark:
            marks[entry.target.cue_id] = mark
    return values, plain, marks


def discover_text_targets(project):
    """Track picker metadata without building text views or statuses."""
    from ..design.gui_slices import finish

    return finish(discover_text_target_steps(project))


def discover_text_target_steps(project):
    from ..design.gui_slices import GuiSlice

    if project is None:return []
    from ..subtitle_rules.language_rules import project_language
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, _valid_container, container_target
    from ..projects.document_read import read_cues, read_fields
    language=project_language(project)
    # Read, never borrowed (2026-12-08): see text_search_snapshot.text_key.
    meta=read_fields(project,'generation_metadata') or {}
    tracks=(meta.get('subtitle_imports') or {}).get('tracks',{})
    container=meta.get(RECORDS_KEY)
    records=container['records'] if _valid_container(container) else {}
    legacy=meta.get('translations') or {}
    found={}
    budget = GuiSlice()
    for index, cue in enumerate(read_cues(project), 1):
        info=tracks.get(cue.speaker_id,{})
        lang=str(info.get('language') or (language if not info else '') or '')
        if cue.text.strip() and (info.get('role') in {'translation','independent'}):
            ref=TextTarget(cue.id,'translation',lang,cue.speaker_id)
            found.setdefault(ref.track_id,ref)
        record=records.get(cue.id) or {}
        if str(legacy.get(cue.id) or record.get('text') or cue.appearance_override.get('translation_group',{}).get('text') or '').strip():
            target=str(record.get('target') or container_target(project))
            ref=TextTarget(cue.id,'translation',target,'translation-records:'+target,'translation')
            found.setdefault(ref.track_id,ref)
        if index % 128 == 0:
            yield from budget.checkpoint()
    return list(found.values())


@measured('text_entries')
def text_entries(project, *, mode="both", tracks=None, cue_ids=None, include_empty=False):
    return list(iter_text_entries(project, mode=mode, tracks=tracks, cue_ids=cue_ids, include_empty=include_empty))


def iter_text_entries(project, *, mode="both", tracks=None, cue_ids=None, include_empty=False):
    """Enumerate stored text once. Hidden/collapsed presentation is irrelevant."""
    if project is None:
        return
    from ..subtitle_rules.language_rules import project_language
    from ..subtitle_rules.subtitle_translation import translation_view
    from ..projects.document_read import read_cues, read_fields
    language = project_language(project)
    imported = ((read_fields(project, 'generation_metadata') or {}).get("subtitle_imports") or {})
    track_info = imported.get("tracks", {})
    cue_info = imported.get("cues", {})
    wanted = None if cue_ids is None else set(cue_ids)
    rows = read_cues(project)
    # For an original-only operation on independent manuscript rows, no other
    # text or translation group is needed. Keep document order, even on imports.
    if mode == "original" and not track_info and hasattr(rows, 'tree'):
        rows = [c for c in rows.tree if wanted is None or c.id in wanted]
    elif rows is not getattr(project, '__dict__', {}).get('cues'):
        rows = list(rows)               # detached rows: built once for the passes below
    selected = rows if wanted is None else [c for c in rows if c.id in wanted]
    needs_references = any(track_info.get(c.speaker_id,{}).get('role') in {'translation','independent'} for c in selected)
    cues = {cue.id: cue for cue in (rows if needs_references else selected)}
    external_sources = {}
    for cue in (rows if needs_references else ()):
        record = cue_info.get(cue.id, {})
        if record.get('role') == 'original' and record.get('export_id') and record.get('source_cue'):
            external_sources.setdefault((record['export_id'], record['source_cue']), []).append(cue)
    translated = translation_view(project, include_status=False, cue_ids=cue_ids) if mode != "original" else {}
    group_sources = {}
    group_ids=set() if mode == "original" else {str(group['id']) for c in selected if (group:=c.appearance_override.get('translation_group',{})).get('id') and group.get('text')}
    for cue in (sorted(rows, key=lambda c: (c.start_ms, c.end_ms, c.id)) if mode != 'original' and group_ids else ()):
        group = cue.appearance_override.get('translation_group', {})
        if str(group.get('id')) in group_ids:
            group_sources.setdefault(str(group['id']), []).append(cue.text)
    tracks = None if tracks is None else set(tracks)
    count('text_entry_scans')
    count('text_projection_full_scans', wanted is None)
    count('text_cues_scanned', len(selected))
    for cue in selected:
        info = track_info.get(cue.speaker_id, {})
        # An unlabeled independent import must not inherit the source language.
        lang = str(info.get("language") or (language if not info else "") or "")
        role = info.get("role", "")
        # Independent foreign-language imports have their own UUIDs and clock;
        # classifying their text never invents a source association.
        is_translation = role == "translation" or (role == "independent" and bool(info.get("language"))
                                                   and bool(language) and lang.split("-")[0] != language.split("-")[0])
        # A plain import need not declare its source relationship. Explicitly
        # choosing that independent track as translation is sufficient; this
        # is an operation scope, never a persisted role or inferred pairing.
        if role == 'independent' and tracks is not None and cue.speaker_id in tracks and mode != 'original':
            is_translation = True
        layer = "translation" if is_translation else "original"
        ref = TextTarget(cue.id, layer, lang, cue.speaker_id)
        source_id = ""
        source_text = ""
        reference_language = ""
        if is_translation:
            association = cue_info.get(cue.id, {}).get("association") or {}
            source_id = str(association.get("cue_id") or "")
            # An external export ID is not a local cue ID. Only an explicit,
            # unique local ID can supply context; timing/order are never used.
            candidates = external_sources.get((association.get('export_id'), source_id), [])
            source = candidates[0] if len(candidates) == 1 else (
                cues.get(source_id) if association.get('project_id') == project.project_id else None)
            if source is not None and source.id != cue.id:
                source_text = source.text
                source_id = source.id
                reference_language = str(track_info.get(source.speaker_id, {}).get('language') or language)
            else:
                source_id = ""
        if (mode == "both" or mode == layer) and (layer == "original" or tracks is None or ref.track_id in tracks):
            if include_empty or cue.text.strip():
                yield TextEntry(ref, cue.text, cue.start_ms, cue.end_ms, cue.speaker_id, source_text, source_id, reference_language)
        if mode == "original":
            continue
        record = translated.get(cue.id, {})
        group = cue.appearance_override.get('translation_group', {})
        displayed = str(group.get('text') or record.get('text') or '')
        reference = '\n'.join(group_sources.get(str(group.get('id')), ())) if group.get('text') else cue.text
        target = str(record.get("target") or "")
        ref = TextTarget(cue.id, "translation", target, "translation-records:" + target, "translation")
        if (tracks is None or ref.track_id in tracks) and (include_empty or displayed.strip()):
            yield TextEntry(ref, displayed, cue.start_ms, cue.end_ms,
                            cue.speaker_id, reference or cue.text, cue.id, lang)


def entry_lookup(project, *, targets=(), **kwargs):
    targets = [target for target in targets if target is not None]
    if targets:
        kwargs.setdefault('cue_ids', {target.cue_id for target in targets})
        kwargs.setdefault('mode', 'both' if len({t.layer for t in targets}) > 1 else targets[0].layer)
        if kwargs['mode'] == 'translation':kwargs.setdefault('tracks', {t.track_id for t in targets})
    result = {entry.key: entry for entry in text_entries(project, **kwargs)}
    independent = {target.track_id for target in targets if target.layer == 'translation' and target.storage == 'cue'}
    wanted = {target.key for target in targets}
    if independent:
        result.update({entry.key: entry for entry in text_entries(project, mode='both', tracks=independent, cue_ids={t.cue_id for t in targets})
                       if entry.key in wanted})
    return result


def target_label(target):
    from ..i18n import tr
    from ..projects.subtitle_import import language_label
    return tr("{layer} · {language}", layer=tr("译文") if target.layer == "translation" else tr("原文"),
              language=language_label(target.language))


def track_label(project, target):
    from ..i18n import tr
    if target.storage == 'translation':
        return tr('生成译文')
    return next((speaker.name for speaker in project.speakers if speaker.id == target.track_id), tr('未命名轨道'))


def scope_entries(page, scope, *, mode="original", tracks=None, entries=None):
    """Combine a text layer selection with the Studio's semantic cue scope."""
    from .studio_text_tools import scope_cue_ids, SCOPE_ALL, SCOPE_TRACK
    project = page.session.project
    entries = text_entries(project, mode=mode, tracks=tracks) if entries is None else entries
    if scope == SCOPE_ALL:
        return entries
    timeline = getattr(page, "timeline", None)
    current = str(getattr(page.session, "selected_cue_id", "") or "")
    from ..timeline.studio_edit_sequence import source_cue_id_of
    from ..projects.document_read import read_records_only
    ids = {c.id for c in read_records_only(project)}
    current = current if current in ids else source_cue_id_of(current)
    if scope == 'selected' and getattr(timeline, 'active_subtitle_layer', '') == 'translation':
        selected = set(getattr(timeline, 'translation_selected_ids', ()))
        wanted = {value if value in ids else source_cue_id_of(value) for value in selected}
        return [entry for entry in entries if entry.target.cue_id in wanted]
    if scope == SCOPE_TRACK and getattr(timeline, "active_subtitle_layer", "") == "translation":
        # The generated translation lane belongs to the selected language;
        # it does not inherit style IDs from the source track.
        return [e for e in entries if e.target.storage == "translation"]
    wanted = set(scope_cue_ids(page, scope))
    return [entry for entry in entries if entry.target.cue_id in wanted]


def review_project(project, entries):
    """Small immutable review input; IDs are runtime addresses, never row numbers."""
    view = copy.copy(project)
    cues = {cue.id: cue for cue in project.cues}
    view._review_dialogue_cues = tuple(copy.copy(cue) for cue in project.cues)
    view.cues = []
    for entry in entries:
        cue = copy.copy(cues[entry.target.cue_id])
        cue.id, cue.text = entry.key, entry.text
        if entry.target.layer == "translation":
            cue.original_text, cue.evidence_refs = entry.text, []
        view.cues.append(cue)
    view._review_text_entries = {entry.key: entry for entry in entries}
    view.studio_state = dict(project.studio_state or {})
    view.generation_metadata = dict(project.generation_metadata or {})
    from ..projects.project_snapshot import copy_json_value
    detached=getattr(project,'_review_detached_fields',())
    for key in ('translation_records', 'translations', 'translation_glossary', 'translation_terminology', 'subtitle_imports'):
        if key in view.generation_metadata and key not in detached:
            view.generation_metadata[key] = copy_json_value(view.generation_metadata[key])
    return view


def bind_occurrence(hit, entry):
    return replace(hit, cue_id=entry.target.cue_id, target=entry.target, baseline=entry.text, context_snapshot=entry)


def navigate_target(page, target):
    """Select the real stored cue, then explicitly select its text layer."""
    entry = entry_lookup(page.session.project, targets=[target]).get(target.key)
    if entry is None or entry.target != target:
        return False
    if target.storage == 'translation':
        from ..subtitle_rules.subtitle_translation import container_target
        if target.language != container_target(page.session.project):
            return False
    page.select_cue(target.cue_id)
    timeline = getattr(page, "timeline", None)
    if timeline is None:
        return
    if target.storage == "translation":
        from ..subtitle_rules.subtitle_translation import container_target
        if target.language != container_target(page.session.project):
            return
        if not timeline.bilingual:
            timeline.set_bilingual(True)
        timeline.select_translation(target.cue_id)
    else:
        timeline.set_subtitle_layer("original")
    from .studio_translation_edit import sync_editor_layer
    sync_editor_layer(page)
    return True
