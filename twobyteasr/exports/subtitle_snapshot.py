"""One data-only, committed document version for a subtitle export task."""
from __future__ import annotations

import marshal
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass

from ..storage.half_characters import whole


def _record(value):
    # Declared document fields only. Never traverse __dict__, runtime owners,
    # callbacks, or __deepcopy__ supplied by a GUI object.
    result = {}
    for field in fields(value):
        item = getattr(value, field.name)
        if is_dataclass(item):
            item = _record(item)
        elif isinstance(item, list):
            item = [_record(row) if is_dataclass(row) else row for row in item]
        result[field.name] = item
    return result


def _plain(value, path='document'):
    """``value`` as the project's JSON save writes it, for marshal.

    marshal takes only the exact built-in types. A subclass of one (tr()'s TranslatedText, a str
    or int enum, OrderedDict, a lazily decoded dict) saves fine, yet failed every export with
    "unmarshallable object" (2026-12-13). Those become the plain type through the base class's
    own methods; anything else is not document data and is named in the error."""
    kind = type(value)
    if value is None or kind in (str, int, float, bool, bytes, complex):
        return value
    if isinstance(value, dict):
        return {_plain(key, path): _plain(item, f'{path}.{key}') for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_plain(item, f'{path}[{index}]') for index, item in enumerate(value)]
        return items if isinstance(value, list) else (tuple(items) if isinstance(value, tuple) else
                                                      (set(items) if isinstance(value, set) else frozenset(items)))
    for base, plain in ((str, str.__str__), (int, int.__index__), (float, float.__float__)):
        if isinstance(value, base):
            return plain(value)
    try:
        marshal.dumps(value, 4)         # what the first attempt accepted (buffers) stays as it was
    except ValueError:
        raise TypeError(f'字幕导出快照里有不是数据的值：{path}（{kind.__module__}.{kind.__qualname__}）') from None
    return value


def _receipt_evidence_refs(value, refs, visited):
    if type(value) not in (dict, list, tuple) or id(value) in visited:
        return
    visited.add(id(value))
    if type(value) is dict:
        for key, item in value.items():
            if key in {'evidence_ref', 'source_ref'} and isinstance(item, str):
                refs.add(item)
            elif key == 'evidence_refs' and isinstance(item, (list, tuple)):
                refs.update(ref for ref in item if isinstance(ref, str))
            else:
                _receipt_evidence_refs(item, refs, visited)
    else:
        for item in value:
            _receipt_evidence_refs(item, refs, visited)


@dataclass(frozen=True)
class SubtitleSnapshot:
    project_id: str
    revision: int
    data: bytes
    cue_count: int = 0

    @classmethod
    def capture(cls, project):
        runtime = getattr(project, '_studio_state_runtime', None)
        if runtime is not None and runtime._active is not None:
            raise RuntimeError('不能在编辑事务提交前创建导出快照')
        from ..projects.save_ownership import access
        owner = vars(project).get('_formal_owner')
        if owner:owner.watched_change()
        revision = owner.pin(project) if owner and owner.studio_bound and not owner.legacy else None
        with access(project):
            return cls._capture_document(project, runtime, revision)

    @classmethod
    def _capture_document(cls, project, runtime, revision):
        from ..projects.document_read import EDIT_JOURNAL_KEY
        from ..timeline.studio_edit_sequence import sequence_of
        payload = {name: getattr(project, name) for name in (
            'project_id', 'schema_version', 'created_at', 'updated_at',
            'effects', 'style_recipes', 'asr_evidence', 'glossary_ids', 'render_settings')}
        payload['media'] = _record(project.media)
        from ..projects.studio_project import StudioCue
        if revision is not None:
            from ..projects.studio_revisions import FrozenMap, thaw_json
            payload['cues'] = [cue.to_dict() for cue in revision.cues]
            from ..projects.document_read import field_map
            settings = field_map(revision.studio_state)
            state = (thaw_json(settings) if not isinstance(settings, FrozenMap) else
                     {key: thaw_json(value) for key, value in settings.items if key != EDIT_JOURNAL_KEY})
            metadata = thaw_json(revision.generation_metadata)
        else:
            cue_fields = tuple(StudioCue.__dataclass_fields__)
            payload['cues'] = [{k:getattr(c,k) for k in cue_fields} if type(c) is StudioCue else _record(c)
                               for c in project.cues]
            metadata, state = project.generation_metadata, project.studio_state
        for name in ('speakers', 'styles', 'media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups'):
            payload[name] = [_record(item) for item in getattr(project, name)]
        # Export uses the current mapping, including an unpersisted edit.
        payload['edit_sequence'] = sequence_of(project).to_dict()
        # These document histories are unrelated to subtitle delivery. The
        # caption archive and active receipts remain in studio_state.
        payload['generation_metadata'] = {key: value for key, value in metadata.items()
                                          if key != 'range_recognitions'}
        payload['studio_state'] = {key: state[key] for key in state
                                   if key not in {'review_risks', 'review_confirmations', EDIT_JOURNAL_KEY,
                                                  'cue_statuses', 'glossary_proofread_review'}}
        refs = set()
        timeline = state.get('caption_timeline')
        instances = timeline.get('instances') if isinstance(timeline, dict) else None
        instances = instances if isinstance(instances, dict) else {}
        visited = set()
        for cue in payload['cues']:
            identity = cue['id']
            if isinstance(identity, str):
                refs.add('cue-align:' + identity)
                _receipt_evidence_refs(instances.get(identity), refs, visited)
            if isinstance(cue['evidence_refs'], (list, tuple)):
                refs.update(ref for ref in cue['evidence_refs'] if isinstance(ref, str))
        if isinstance(project.asr_evidence, Mapping):
            payload['asr_evidence'] = {key: value for key, value in project.asr_evidence.items() if key in refs}
        # marshal accepts data values and rejects Qt objects, locks and custom
        # instances without executing their copy/reduction hooks.
        try:
            data = marshal.dumps(payload, 4)
        except ValueError:
            data = marshal.dumps(_plain(payload), 4)
        return cls(project.project_id, int(getattr(runtime, 'revision', 0)), data, len(payload['cues']))

    def materialize(self):
        from ..projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
            SubtitleStyle, MediaAsset, VideoTrack, VideoClip, VideoTransform, AudioTrack, AudioClip, AVTrackGroup)
        # Half an emoji cannot be written to any subtitle file: every file leaves it out, the project keeps it.
        payload = whole(marshal.loads(self.data))
        for name, model in (('cues', StudioCue), ('speakers', StudioSpeaker), ('styles', SubtitleStyle)):
            payload[name] = [model(**row) for row in payload[name]]
        payload['media'] = StudioMedia(**payload['media'])
        payload['media_pool'] = [MediaAsset(**row) for row in payload['media_pool']]
        payload['av_track_groups'] = [AVTrackGroup(**row) for row in payload['av_track_groups']]
        for row in payload['video_tracks']:
            row['clips'] = [VideoClip(**dict(clip, transform=VideoTransform(**clip['transform']))) for clip in row['clips']]
        for row in payload['audio_tracks']:
            row['clips'] = [AudioClip(**clip) for clip in row['clips']]
        payload['video_tracks'] = [VideoTrack(**row) for row in payload['video_tracks']]
        payload['audio_tracks'] = [AudioTrack(**row) for row in payload['audio_tracks']]
        project = SubtitleProject(**payload)
        project._subtitle_export_owned = True
        return project


class ExportDisplayProjection:
    """Reuse detached display rows across scopes with identical input rows.

    Speaker-name layout inspects nearby speakers and must stay scope-local.
    Collision offsets are applied independently after this projection.
    """
    def __init__(self):
        self.inputs = {}
        self.shown = {}
        self.pool = self.pending = None
        from threading import Event
        self.stop = Event()

    def start(self, project, rows):
        if len(rows) >= 3200:
            from concurrent.futures import ThreadPoolExecutor
            from contextvars import copy_context
            from .ass_projection_batch import prepare_large_scope
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='subtitle-layout')
            self.pending = self.pool.submit(copy_context().run, prepare_large_scope, project, rows, self.stop)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.pool is not None:
            self.stop.set()
            self.pool.shutdown(wait=True, cancel_futures=True)

    def for_scope(self, project, source, speaker):
        from ..caption_style.bilingual_layout import project_display_cues
        from ..caption_style.speaker_names import enabled
        if enabled(project.studio_state):
            return project_display_cues(project, source)
        prior = self.inputs.get(speaker)
        if speaker and prior is not None and len(source) == len(prior) and all(a is b for a,b in zip(source, prior)):
            return self.shown.get(speaker, [])
        rows = self.pending.result() if not speaker and self.pending is not None else None
        if rows is None:
            rows = project_display_cues(project, source)
        if not speaker:
            for row in source:
                self.inputs.setdefault(row.speaker_id, []).append(row)
            for row in rows:
                self.shown.setdefault(row.speaker_id, []).append(row)
        return rows


def scope_translations(project):
    from ..subtitle_rules import subtitle_translation as tr
    from ..subtitle_rules.subtitle_translation import translation_view
    if not hasattr(project, '_export_raw_view'):
        return translation_view(project)
    cached = getattr(project, '_export_translation_info', None)
    if cached is None:
        meta = project.generation_metadata
        if tr.RECORDS_KEY not in meta and not tr._has_term_configuration(meta) and isinstance(meta.get(tr.RENDER_KEY), dict):
            cached = {}
            legacy = meta[tr.RENDER_KEY]
            for cue in project.cues:
                value = str(legacy.get(cue.id) or '')
                cached[cue.id] = (dict(text=value, status=tr.MANUAL, origin=tr.ORIGIN_MANUAL, target=tr.DEFAULT_TARGET)
                                  if value.strip() else dict(text='', status=tr.UNTRANSLATED, origin='', target=tr.DEFAULT_TARGET))
        else:
            cached = translation_view(project)
        project._export_translation_info = cached
    return cached


def owned_export_project(project):
    if not getattr(project, '_subtitle_export_owned', False):
        project = SubtitleSnapshot.capture(project).materialize()
    if not getattr(project, '_subtitle_export_prepared', False):
        from ..projects.subtitle_consistency import validate_export_view, ValidationResult
        from .export_consistency import SubtitleDataError
        from .export_consistency import require_consistent_view
        from ..timeline.studio_edit_sequence import projected_cues
        import copy
        from ..diagnostics.subtitle_export_work import stage
        canonical = project.cues
        visible = project.visible_cues()
        intrinsic = {'cue_id_invalid', 'cue_id_duplicate', 'sentence_time_invalid',
                     'cue_text_invalid', 'speaker_id_invalid', 'speaker_reference_missing'}
        with stage('validate_model'):
            errors = tuple(issue for issue in validate_export_view(project, visible).errors
                           if issue.code in intrinsic)
            if errors:
                raise SubtitleDataError(ValidationResult(errors=errors))
            selected = copy.copy(project)
            selected.cues = visible
            # Independent captions already use the export clock; preserve
            # pre-normalization evidence checks without rebuilding a view.
            raw_view = (visible if project.render_settings.get("_cue_domain") == "timeline"
                        else projected_cues(selected, domain="timeline"))
            require_consistent_view(project, raw_view)
            # Normalization may initialize legacy media tracks and mutate
            # style/name records. Do it once on the detached document before
            # sharing it between scopes. Hidden invalid captions stay outside
            # the selected export, just as on the existing export boundary.
            project.cues = visible
            try:
                project.validate(owned=True)
            finally:
                project.cues = canonical
        project._subtitle_export_prepared = True
    return project
