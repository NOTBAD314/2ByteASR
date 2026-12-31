"""Check saved data before a legacy reader can silently normalize a newer recording."""

from collections.abc import Mapping

from ..storage.studio_checkpoint import NewerProject


def _known_version(item, name, current=1):
    if name not in item:
        return
    version = item[name]
    if (type(version) is int and version == current) or version == str(current):
        return
    raise NewerProject


def _object(value, name):
    if not isinstance(value, Mapping):
        raise ValueError(f'工程中的 {name} 不是有效记录，没有改动文件。')
    return value


def _rows(data, name):
    rows = data.get(name, [])
    if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
        raise ValueError(f'工程中的 {name} 不是有效记录列表，没有改动文件。')
    return rows


def check_evidence(payload):
    """An external reference must not silently choose between two manuscripts."""
    from .recognition_evidence_store import FIELDS, KEY, encoded
    if KEY not in payload:
        return
    manifest = _object(payload[KEY], KEY)
    _known_version(manifest, 'version')
    if manifest.keys() - {'version', 'fields'} or manifest.get('version') != 1:
        raise NewerProject
    fields = _object(manifest.get('fields'), KEY)
    if fields.keys() - FIELDS - {'asr_evidence'}:
        raise NewerProject
    for name, ref in fields.items():
        hints = {'speaker_recovery': 'needs_confirmation', 'speech_coverage': 'legacy_gaps',
                 'segmentation_source_spans': 'legacy_spans'}
        allowed = {'file', 'sha256', 'bytes'}
        if name in hints:
            allowed.add(hints[name])
        if _object(ref, name).keys() - allowed:
            raise NewerProject
        owner = payload if name == 'asr_evidence' else _object(payload.get('generation_metadata', {}), name)
        if name not in owner or (name == 'asr_evidence' and owner[name] == {}):
            continue
        from hashlib import sha256
        content = encoded(owner[name])
        if len(content) != ref.get('bytes') or sha256(content).hexdigest() != ref.get('sha256'):
            raise ValueError(f'工程内的 {name} 与附件记录不一致。请保留工程和附件，核对后再打开。')


def _check_decisions(state, meta):
    history = state.get('editor_branch_journal_v1')
    if history and (not isinstance(history, Mapping) or not isinstance(history.get('nodes'), Mapping)):
        raise NewerProject
    container = meta.get('translation_records', {})
    if (container and 'records' not in container) or not isinstance(container.get('history', []), list):
        raise NewerProject
    records = _object(container.get('records', {}), 'translation_records.records')
    texts = meta.get('translations') or {}
    if not isinstance(texts, Mapping):
        raise NewerProject
    for key, record in records.items():
        if not isinstance(record, Mapping):
            raise NewerProject
        if (record.get('origin') == 'manual' and record.get('cleared') is True
                and (record.get('text') or texts.get(key))):
            raise ValueError('人工清空记录与保存的译文冲突。原文件没有改动，请先在原版本核对译文。')
        # Reconciliation copies a few fields into "previous". It cannot keep
        # two full records, including the model receipt or a review decision.
        visible = texts.get(key)
        if str(visible or '').strip() and visible != record.get('text'):
            raise ValueError('字幕的显示译文与保存记录不一致。请保留两份内容，在原版本核对后再升级。')


def _retained_nest_parents(payload, rows):
    """A v1 nest attachment alone is not a word-time receipt.

    Permit only the lossless pre-projection case that the nested editor can
    carry across. The old and new caption clocks must be identical and the
    attachment must identify one existing nested clip, without normalization.
    """
    from ..timeline import nested_sequences as nests, parenting
    from ..timeline.studio_edit_sequence import source_cue_id_of

    if not hasattr(nests, 'host_id'):
        return False
    seq = _object(payload.get('edit_sequence', {}), 'edit_sequence')
    segments = _rows(seq, 'segments')
    media = _object(payload.get('media', {}), 'media')
    duration = media.get('duration_ms')
    if len(segments) != 1 or type(duration) is not int or duration <= 0:
        return False
    part = segments[0]
    if (seq.get('source_duration_ms') != duration or seq.get('empty_timeline')
            or part.get('source_path') != media.get('path') or seq.get('source_path') != media.get('path')
            or part.get('source_in_ms') != 0 or part.get('timeline_in_ms') != 0
            or part.get('source_out_ms') != duration or part.get('timeline_out_ms') != duration):
        return False
    cues = _rows(payload, 'cues')
    known = {cue.get('id'): cue for cue in cues}
    if len(known) != len(cues):
        return False
    records = _object(payload['studio_state'].get(nests.KEY, {}), nests.KEY)
    pictures = {a.get('asset_id'): _object(a.get('video_metadata', {}), 'video_metadata').get(nests.CLIP_KEY)
                for a in _rows(payload, 'media_pool')}
    hosts, seen = set(), set()
    for track in _rows(payload, 'video_tracks'):
        for clip in _rows(track, 'clips'):
            clip_id = clip.get('id')
            if not clip_id or clip_id in seen:
                return False
            seen.add(clip_id)
            sid = pictures.get(clip.get('asset_id'))
            if not sid or sid not in records:
                continue
            nest = _object(records[sid], 'nestedSequence')
            explicit = nests.nest_id(_object(clip.get('effects', {}), 'effects'))
            if (nest.get('version') == nests.VERSION and nest.get('id') == sid and nest.get('video_tracks')
                    and (not explicit or explicit == sid)):
                hosts.add(clip_id)
    for key, row in rows.items():
        if 'parentRef' not in row:
            continue
        raw = row['parentRef']
        ref = parenting.ref_of(raw)
        cue = known.get(key)
        if (not cue or source_cue_id_of(key) != key or not ref or ref != raw or ref['kind'] != 'clip'
                or ref['clip_id'] not in hosts or type(cue.get('start_ms')) is not int
                or type(cue.get('end_ms')) is not int or not 0 <= cue['start_ms'] < cue['end_ms'] <= duration):
            return False
    return True


def _check_caption_domain(settings, state, payload):
    domain = settings.get('_cue_domain')
    if domain == 'timeline':
        return
    if domain not in (None, '', 'source', 'legacy'):
        raise NewerProject
    # Older, source-based captions may already have source spans. The normal
    # migration carries those over but regenerates the other instance fields.
    timeline = state.get('caption_timeline', {})
    rows = _object(timeline.get('instances', {}), 'caption_timeline.instances')
    if (timeline.keys() - {'version', 'instances'}
            or any(not isinstance(row, Mapping) or row.keys() - {'source_spans', 'parentRef'} for row in rows.values())
            or (any('parentRef' in row for row in rows.values()) and not _retained_nest_parents(payload, rows))):
        raise ValueError('工程已有逐字时间或字幕记录，但无法确认时间坐标。请保留原工程，核对旧版后再升级。')


def _check_aliases(row, aliases):
    for prior in aliases:
        if prior not in row:
            continue
        current = prior + '_ms'
        if current in row and str(row[prior]) != str(row[current]):
            raise ValueError(f'剪辑的 {prior} 和 {current} 不一致。请核对原工程时间，文件没有改动。')


def _check_candidate_ranges(row):
    # Older writers store the same boundary both flat and as a range.
    for name, prefix in (('recommended_range', 'source'), ('signal_range', 'signal'),
                         ('context_range', 'context')):
        if row.get(name) is None:
            continue
        span = _object(row[name], name)
        if span.keys() - {'start_ms', 'end_ms'}:
            raise NewerProject
        for bound, side in (('start_ms', 'in'), ('end_ms', 'out')):
            if bound not in span:
                continue
            field = f'{prefix}_{side}'
            for key in (field + '_ms', field):
                if key in row and str(row[key]) != str(span[bound]):
                    raise ValueError(f'剪辑候选中的 {name} 和 {key} 不一致，请先核对原工程。')


def _require_retained(value, projected):
    """Allow added defaults, never a missing setting or a collapsed keyframe."""
    if value is projected:
        return
    if isinstance(value, Mapping):
        if not isinstance(projected, Mapping) or value.keys() - projected.keys():
            raise NewerProject
        for key, child in value.items():
            _require_retained(child, projected[key])
    elif isinstance(value, list):
        if not isinstance(projected, list) or len(projected) < len(value):
            raise NewerProject
        for child, current in zip(value, projected):
            _require_retained(child, current)
    elif type(value) in (int, float) and type(projected) in (int, float):
        # Re-normalizing a unit quaternion can change its last digits.
        from math import isclose
        if value != projected and not (type(value) is float and isclose(
                value, projected, rel_tol=1e-12, abs_tol=1e-15)):
            raise ValueError('片段效果中的数值不能原样保留，未继续转换。')
    elif type(value) is not type(projected) or value != projected:
        raise NewerProject


def _check_clip_effects(fx):
    from ..playback.blend_modes import known
    mode = fx.get('blendMode')
    if mode and known(mode) != mode:
        raise NewerProject
    if 'chromaKey' in fx:
        key = _object(fx['chromaKey'], 'chromaKey')
        if key.keys() - {'enabled', 'color', 'similarity', 'smoothness', 'spillSuppression'}:
            raise NewerProject
    # Compare the nested records the normalizer rebuilds. Never execute a
    # plugin to decide whether its private dictionary can be preserved.
    closed = {k: fx[k] for k in ('redactions', 'layer3d', 'camera3d') if fx.get(k)}
    if closed:
        from .studio_project import normalize_clip_effects
        _require_retained(closed, normalize_clip_effects(closed))


def check_disk_fields(payload):
    """Keep open dictionaries opaque. Reject unsupported closed records before projection."""
    from ..timeline.studio_edit_sequence import (
        EDIT_SEQUENCE_VERSION, EditSequence, HighlightCandidate, TimelineMarker, VideoSegment,
    )
    _object(payload, 'project')
    _known_version(payload, 'schema_version')
    for name in ('asr_evidence', 'style_recipes', 'render_settings', 'effects', 'original_outputs'):
        if payload.get(name) is not None and not isinstance(payload[name], Mapping):
            raise NewerProject
    if any(not isinstance(path, str) for path in (payload.get('original_outputs') or {}).values()):
        raise NewerProject
    state = _object(payload.get('studio_state', {}), 'studio_state')
    meta = _object(payload.get('generation_metadata', {}), 'generation_metadata')
    for group, name in ((state, 'caption_timeline'), (meta, 'translation_records')):
        if name in group:
            _known_version(_object(group[name], name), 'version')
    check_evidence(payload)
    _check_caption_domain(payload.get('render_settings') or {}, state, payload)
    _check_decisions(state, meta)
    seq = _object(payload.get('edit_sequence', {}), 'edit_sequence')
    _known_version(seq, 'version', EDIT_SEQUENCE_VERSION)
    if seq.keys() - EditSequence.__dataclass_fields__.keys():
        raise NewerProject
    ranges = {'signal_range', 'context_range', 'recommended_range'}
    records = (
        ('segments', VideoSegment, {'source_in', 'source_out', 'timeline_in', 'timeline_out'}),
        ('markers', TimelineMarker, {'time'}),
        ('clip_candidates', HighlightCandidate, ranges | {'source_in', 'source_out'}),
    )
    for name, cls, aliases in records:
        for row in _rows(seq, name):
            if row.keys() - cls.__dataclass_fields__.keys() - aliases:
                raise NewerProject
            _check_aliases(row, aliases - ranges)
            if name == 'clip_candidates':
                _check_candidate_ranges(row)
    from .studio_project import StudioSpeaker
    for speaker in _rows(payload, 'speakers'):
        if speaker.keys() - StudioSpeaker.__dataclass_fields__.keys():
            raise NewerProject
    for name in ('media_pool', 'av_track_groups', 'edit_history'):
        _rows(payload, name)
    for row in _rows(payload, 'audio_tracks'):
        _rows(row, 'clips')
    for row in _rows(payload, 'video_tracks'):
        for clip in _rows(row, 'clips'):
            fx = _object(clip.get('effects', {}), 'effects')
            _check_clip_effects(fx)


def verify_audio_survived(payload, project):
    """A stale link must not turn a persisted clip into an implicit deletion."""
    tracks = {track.id: track for track in project.audio_tracks}
    for row in payload.get('audio_tracks', ()):
        clips = row.get('clips', ())
        if not clips:
            continue
        target = tracks.get(row.get('id'))
        live = {clip.id for clip in target.clips} if target else set()
        if any(clip.get('id') not in live for clip in clips):
            raise ValueError('工程的音轨链接不完整，继续会丢失片段。请先恢复完整副本，原文件没有改动。')
