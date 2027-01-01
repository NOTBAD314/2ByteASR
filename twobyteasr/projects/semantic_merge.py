"""Three-way edits on Studio identities. The caller owns the final commit.

Only authored fields participate. The local document keeps its identity, paths,
evidence, credentials, undo graph and output destinations. Translation text,
its manual-clear state and its provenance travel as one decision.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Any, Mapping

from .studio_project import StudioCue, SubtitleProject, span_fits_speed
from ..subtitle_rules import subtitle_translation as translation

_FIELDS = ('cues', 'speakers', 'styles', 'style_recipes', 'effects', 'video_tracks',
           'audio_tracks', 'av_track_groups', 'edit_sequence')
_STATE = ('speaker_roles', 'primary_video_track_id', 'subtitle_track_locks', 'locked_speakers',
          'locked_cue_ids', 'subtitle_track_order', 'subtitle_track_settings', 'subtitle_track_metadata',
          'audio_track_gain_db', 'audio_keyframes', 'audio_master_track_id', 'chapter_bar',
          'caption_timeline', 'caption_ripple_disabled_speakers', 'generated_edit_caption_stash',
          'manual_caption_text', 'term_word_overrides', 'cue_statuses')
_TABLES = {'cues', 'speakers', 'styles', 'video_tracks', 'audio_tracks', 'av_track_groups',
           'clips', 'segments', 'markers', 'chapters', 'source_archive', 'clip_candidates'}
_SETS = {'locked_cue_ids', 'locked_speakers', 'subtitle_track_locks', 'caption_ripple_disabled_speakers'}
_TRANSLATION = '@translation'
_ABSENT = object()


def _hash(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(',', ':')).encode('utf8')).hexdigest()


def payload(project: SubtitleProject | Mapping) -> dict:
    """Freeze at a document boundary, without running validation on the live object."""
    if isinstance(project, Mapping):
        return deepcopy(dict(project))
    from .project_snapshot import document_snapshot
    return document_snapshot(project).to_dict()


def editable(data: Mapping) -> dict:
    """The subset understood by this merger, also used to seal a lightweight base."""
    result = {field: data[field] for field in _FIELDS}
    state, meta = data['studio_state'], data['generation_metadata']
    result['studio_state'] = {k: state[k] for k in _STATE if k in state}
    result['render_settings'] = {k: data['render_settings'][k] for k in ('_cue_domain',)
                                 if k in data['render_settings']}
    result['generation_metadata'] = {k: meta[k] for k in ('translations', 'translation_records',
                                                         'subtitle_imports') if k in meta}
    return deepcopy(result)


def revision_digest(project) -> str:
    return _revision(project if isinstance(project, Mapping) else payload(project))


def _revision(data):
    bindings = [(item['asset_id'], item['canonical_source'], item.get('fingerprint'))
                for item in data['media_pool']]
    return _hash((editable(data), data['media']['path'], data['media'].get('fingerprint'), bindings))


def _document(data, base_ids, cleared_views):
    """Join dependent maps by cue ID before testing a delete against an edit."""
    result = editable(data)
    meta, state = result['generation_metadata'], result['studio_state']
    records = meta.pop('translation_records', {}) or {}
    visible = meta.pop('translations', {}) or {}
    rows = records.get('records', {})
    if rows or visible:
        result['translation_target'] = records.get('target', translation.DEFAULT_TARGET)
    timeline = state.get('caption_timeline') or {}
    instances = timeline.get('instances', {})
    manuals = state.get('manual_caption_text', {})
    origins = {c['id']: (instances.get(c['id']) or {}).get('source_cue_id', c['id']) for c in result['cues']}
    counts = Counter(origins.values())
    for cue in result['cues']:
        key = cue['id']
        # Opening an older cut in Studio can create cue#segment instances.
        # Use a unique source receipt for the join, keep the physical ID for
        # the writer, and never guess between repeated appearances.
        origin = origins[key]
        alias = origin != key and key not in base_ids and origin in base_ids
        if alias and counts[origin] == 1:
            cue['id'], cue['@instance'] = origin, key
        if key in rows or key in visible:
            item = {}
            record = rows.get(key, {})
            if cue['id'] in cleared_views:
                stale, clear = cleared_views[cue['id']]
                # Legacy reconciliation can adopt the old render dictionary
                # while somebody edits an entirely different translation.
                if (record.get('text') == stale and record.get('previous') == clear.get('previous')
                        and record.get('source_context_basis') != 'manual_edit_revision'):
                    record = clear
            if key in rows:
                item['record'] = record
            if key in visible and not record.get('cleared'):
                item['view'] = visible[key]
            cue[_TRANSLATION] = item
        if key in instances:
            cue['@source'] = instances.pop(key)
        manual_id = key if key in manuals else cue['id']
        if manual_id in manuals and (manual_id == key or counts[origin] == 1):
            # The editor mirrors a manual correction. Do not ask twice about its text.
            text = manuals.pop(manual_id)
            cue['@manual'] = True if text == cue['text'] else text
        alignment = cue.get('appearance_override', {}).get('text_alignment')
        if alignment and alignment.get('status') == 'needs_alignment':
            alignment.pop('text', None)
    if not manuals:
        state.pop('manual_caption_text', None)
    for kind in ('video', 'audio'):
        clips = result[kind + '_clips'] = {}
        for lane in result[kind + '_tracks']:
            for clip in lane.pop('clips'):
                if clip['id'] in clips:
                    raise ValueError('片段编号重复')
                clips[clip['id']] = dict(clip, **{'@track': lane['id']})
    return result


def _clock(doc):
    return tuple((s['source_path'], s['source_in_ms'], s['source_out_ms'], s['timeline_in_ms'],
                  s['timeline_out_ms']) for s in doc['edit_sequence'].get('segments', ()))


def _new_position(cue, target, primary):
    """Only place a newly authored source interval when exactly one shot contains it."""
    start, end = cue['start_ms'], cue['end_ms']
    candidates = [s for s in target['edit_sequence'].get('segments', ())
                  if s['source_path'] == primary and s['source_in_ms'] <= start < end <= s['source_out_ms']]
    if len(candidates) != 1:
        raise ValueError(f"新增字幕 {cue['id']} 跨剪口、已剪去或重复出现，请在时间轴副本核对")
    shot = candidates[0]
    ratio = ((shot['timeline_out_ms'] - shot['timeline_in_ms']) /
             (shot['source_out_ms'] - shot['source_in_ms']))
    cue['start_ms'], cue['end_ms'] = (round(shot['timeline_in_ms'] + (ms - shot['source_in_ms']) * ratio)
                                     for ms in (start, end))
    cue['@source'] = dict(source_cue_id=cue['id'], source_start_ms=start, source_end_ms=end,
                          source_path=primary, evidence_refs=deepcopy(cue.get('evidence_refs', ())),
                          text=cue['text'], words=[], word_alignment='missing_word_timestamps')


def _project_intervals(side, target, primary):
    """Compute each side's own times through the cut, never borrow edited instance times."""
    from .studio_project import StudioMedia
    from ..timeline.studio_edit_sequence import projected_cues
    sequence = target['edit_sequence']
    rows = []
    for row in side['cues']:
        a, b = row['start_ms'], row['end_ms']
        if side['render_settings'].get('_cue_domain') == 'timeline':
            segments = [s for s in side['edit_sequence'].get('segments', ())
                        if s['timeline_in_ms'] <= a < b <= s['timeline_out_ms'] and s['source_path'] == primary]
            if len(segments) != 1:
                raise ValueError('同事的计时跨越剪口，请在独立副本核对')
            segment = segments[0]
            ratio = ((segment['source_out_ms'] - segment['source_in_ms']) /
                     (segment['timeline_out_ms'] - segment['timeline_in_ms']))
            a, b = (round(segment['source_in_ms'] + (ms - segment['timeline_in_ms']) * ratio) for ms in (a, b))
        rows.append(StudioCue(row['id'], a, b, row['text']))
    view = SubtitleProject(StudioMedia(primary, duration_ms=sequence.get('source_duration_ms', 0)),
                           edit_sequence=deepcopy(sequence), cues=rows)
    return {cue.id: (cue.start_ms, cue.end_ms) for cue in projected_cues(view)}


def _align_migrations(documents, primary):
    """Promote a source-clock ancestor into the timeline used by the actual edit.

    The same source cue can occur several times after a cut. Compare each
    occurrence with its own projected base and keep those exact instance IDs.
    Studio-generated clock offsets and word receipts are not independent edits.
    """
    base, ours, theirs = documents
    if base['render_settings'].get('_cue_domain') == 'timeline':
        return
    migrated = [d for d in (ours, theirs) if d['studio_state'].get('caption_timeline')]
    if not migrated:
        return
    original_clock = _clock(base)
    target = next((d for d in migrated if _clock(d) != original_clock), migrated[0])
    other = theirs if target is ours else ours
    chosen_clock = _clock(target)
    if _clock(other) not in (original_clock, chosen_clock):
        raise ValueError('双方使用不同的剪辑时钟，请先统一字幕时间域再比较')
    old = _rows(base['cues'])
    base_times = _project_intervals(base, target, primary)
    groups = {}
    retained = set()
    for row in target['cues']:
        origin = row.get('@source', {}).get('source_cue_id')
        if origin in old:
            groups.setdefault(origin, []).append(row)
        retained.add(row.get('@instance', row['id']))
    # A local deletion also removed its receipt. The ancestor's actual
    # projection is what can be restored, not the uncut source times.
    templates = {}
    for physical in base_times:
        origin = physical if physical in old else physical.rpartition('#')[0]
        if origin in old:
            templates.setdefault(origin, []).append(physical)
    for origin, identities in templates.items():
        for physical in identities:
            if physical in retained:
                continue
            source = old[origin]
            receipt = dict(source_cue_id=origin, source_start_ms=source['start_ms'],
                           source_end_ms=source['end_ms'], source_path=primary, text=source['text'],
                           evidence_refs=source.get('evidence_refs', []), words=[],
                           word_alignment='missing_word_timestamps')
            logical = origin if len(identities) == 1 else physical
            row = {'id': logical, '@source': receipt}
            if logical != physical:
                row['@instance'] = physical
            groups.setdefault(origin, []).append(row)
    for side in (base, other):
        calendar = side['studio_state'].get('caption_timeline')
        same_clock = bool(calendar and _clock(side) == chosen_clock)
        times = base_times if side is base else {} if same_clock else _project_intervals(side, target, primary)
        if calendar:
            # This is the retained source manuscript, before any individual
            # instances were edited. Don't merge generated archives as new cues.
            archive = target['studio_state']['caption_timeline'].get('source_archive')
            if archive is not None:
                calendar['source_archive'] = deepcopy(archive)
        result = []
        for row in side['cues']:
            key = row['id']
            if key not in groups:
                if key in old and key not in retained:
                    # Preserve delete-vs-edit for review, but do not insert
                    # a source-clock row over unrelated surviving footage.
                    row['@cut_out'] = True
                elif not same_clock and key not in old:
                    _new_position(row, target, primary)
                result.append(row)
                continue
            matches = groups[key]
            for instance in matches:
                next_row = deepcopy(row)
                if not same_clock:
                    physical = instance.get('@instance', instance['id'])
                    if physical not in times:
                        raise ValueError(f'字幕 {key} 在新剪辑中没有明确的位置，请在副本核对')
                    next_row['start_ms'], next_row['end_ms'] = times[physical]
                next_row['id'] = instance['id']
                if '@instance' in instance:
                    next_row['@instance'] = instance['@instance']
                if '@source' in instance:
                    next_row['@source'] = deepcopy(instance['@source'])
                result.append(next_row)
        side['cues'] = result


def _text(value):
    if value is _ABSENT:
        return None
    if value.get('record', {}).get('cleared'):
        return ''
    view = value.get('view', '')
    return view if view.strip() else value.get('record', {}).get('text', view)


def _meaning(value):
    if value is _ABSENT:
        return _ABSENT
    record = value.get('record', {})
    return (_text(value), record.get('target'), record.get('origin'), bool(record.get('cleared')),
            record.get('status'), value.get('view') or '')


def _rows(rows):
    items = {row['id']: row for row in rows}
    if len(items) != len(rows) or any(not isinstance(k, str) or not k for k in items):
        raise ValueError('无法按重复或空的对象编号合并')
    return items


_PLACEMENT = {'@track', 'asset_id', 'timeline_in_ms', 'timeline_out_ms', 'source_in_ms',
              'source_out_ms', 'playback_rate', 'linked_video_clip_id', 'link_group_id', 'stream_index'}
_KINDS = ('video', 'audio')


def _valid_cut(row):
    source = row['source_out_ms'] - row['source_in_ms']
    duration = row['timeline_out_ms'] - row['timeline_in_ms']
    return source > 0 and duration > 0 and span_fits_speed(duration, source, row['playback_rate'])


def _collision(old, ours, theirs):
    if old == ours or old == theirs or ours == theirs:
        return False
    if not old or not ours or not theirs:
        return True
    placement = {}
    for field in _PLACEMENT:
        b, o, t = old.get(field), ours.get(field), theirs.get(field)
        if b != o and b != t and o != t:
            return True
        placement[field] = t if b == o else o
    return not _valid_cut(placement)


def _group_dependent_cuts(documents):
    """A ripple and its AV/sequence mirrors must be decided together.

    Ordinary clip moves are just a change of parent ID. For delete-versus-edit
    or incompatible trims, keep the connected lanes' placement as one choice.
    Surviving clip transforms, effects and gains remain separate editable fields.
    """
    affected = {kind: set() for kind in _KINDS}
    for kind in _KINDS:
        rows = [doc[kind + '_clips'] for doc in documents]
        for uid in set().union(*rows):
            versions = [clips.get(uid) for clips in rows]
            if _collision(*versions):
                affected[kind].update(row['@track'] for row in versions if row)
    if not any(affected.values()):
        return
    while True:
        prior = sum(map(len, affected.values()))
        for doc in documents:
            for group in doc['av_track_groups']:
                if any(group[k + '_track_id'] in affected[k] for k in _KINDS):
                    for kind in _KINDS:
                        affected[kind].add(group[kind + '_track_id'])
        for kind in _KINDS:
            tables = [doc[kind + '_clips'] for doc in documents]
            involved = {key for clips in tables for key, row in clips.items() if row['@track'] in affected[kind]}
            affected[kind].update(row['@track'] for clips in tables for key, row in clips.items() if key in involved)
        if prior == sum(map(len, affected.values())):
            break
    common = {}
    for name in ('video_tracks', 'audio_tracks', 'video_clips', 'audio_clips'):
        common[name] = set.intersection(*(set(_rows(d[name]) if name.endswith('_tracks') else d[name])
                                          for d in documents))
    cuts = {key for d in documents for key, row in d['video_clips'].items()
            if row['@track'] in affected['video']}
    primary = any(s['id'] in cuts for d in documents for s in d['edit_sequence'].get('segments', ()))
    for doc in documents:
        group = doc['@cut'] = {}
        for kind in _KINDS:
            clips, tracks = kind + '_clips', kind + '_tracks'
            extra = [r for r in doc[tracks] if r['id'] in affected[kind] and r['id'] not in common[tracks]]
            if extra:
                group[tracks] = extra
                doc[tracks] = [r for r in doc[tracks] if r not in extra]
            for uid, row in list(doc[clips].items()):
                if row['@track'] in affected[kind]:
                    placement = (doc[clips].pop(uid) if uid not in common[clips]
                                 else {k: row.pop(k) for k in sorted(_PLACEMENT & row.keys())})
                    group.setdefault(clips, {})[uid] = placement
        links = [g for g in doc['av_track_groups'] if g['audio_track_id'] in affected['audio']]
        group['links'] = links
        doc['av_track_groups'] = [g for g in doc['av_track_groups'] if g not in links]
        if primary:
            seq = doc['edit_sequence']
            group['sequence'] = {key: seq.pop(key) for key in ('segments', 'segment_lineage',
                                 'empty_timeline', 'selected_segment_id') if key in seq}


def _restore_tracks(document):
    cut = document.pop('@cut', {})
    document['edit_sequence'].update(cut.get('sequence', {}))
    document['av_track_groups'].extend(cut.get('links', ()))
    for kind in _KINDS:
        clips, tracks = kind + '_clips', kind + '_tracks'
        if tracks in cut:
            document[tracks].extend(cut[tracks])
            document[tracks].sort(key=lambda row: row['z_index'])
        lanes = _rows(document[tracks])
        for lane in lanes.values():
            lane['clips'] = []
        for key, placement in cut.get(clips, {}).items():
            document[clips].setdefault(key, {}).update(placement)
        for clip in document[clips].values():
            owner = clip.pop('@track')
            if owner not in lanes or not _valid_cut(clip):
                raise ValueError('片段缺少所属轨道或剪口无效，请复核剪辑')
            lanes[owner]['clips'].append(clip)


def _restore(ours, document, additions, authored):
    from ..caption_style.text_marks import remapped_override
    from ..subtitle_rules.punctuation_style import punctuation_epoch

    _restore_tracks(document)
    data = deepcopy(ours)
    state, meta = data['studio_state'], data['generation_metadata']
    old_cues = _rows(data['cues'])
    before_ids = set(old_cues)
    for name in _FIELDS:
        data[name] = document[name]
    for name in _STATE:
        if name in document['studio_state']:
            state[name] = document['studio_state'][name]
        else:
            state.pop(name, None)
    if 'subtitle_imports' in document['generation_metadata']:
        meta['subtitle_imports'] = document['generation_metadata']['subtitle_imports']
    else:
        meta.pop('subtitle_imports', None)
    if '_cue_domain' in document['render_settings']:
        data['render_settings']['_cue_domain'] = document['render_settings']['_cue_domain']
    else:
        data['render_settings'].pop('_cue_domain', None)
    # Keep orphan records already set aside by Studio. Remove rows only for active IDs.
    container = meta.get('translation_records')
    target = document.get('translation_target', translation.DEFAULT_TARGET)
    if container is not None and 'translation_target' in document and (
            'target' in container or target != translation.DEFAULT_TARGET):
        container['target'] = target
    ids = before_ids | {cue.get('@instance', cue['id']) for cue in data['cues']}
    for table in (meta.get('translations'), (container or {}).get('records')):
        if table is not None:
            for key in ids:
                table.pop(key, None)
    for cue in data['cues']:
        owner = cue['id']
        if cue.pop('@cut_out', False):
            raise ValueError(f'字幕 {owner} 对应的原声已被剪去。请保留删除或先恢复相应片段。')
        key = cue['id'] = cue.pop('@instance', owner)
        override = cue['appearance_override']
        if owner in authored:
            old = old_cues.get(key) or old_cues.get(owner)
            if old is not None:
                prior = StudioCue(**old)
                prior.appearance_override = override
                override = cue['appearance_override'] = remapped_override(prior, cue['text'])
            override['manual_punctuation_epoch'] = punctuation_epoch(state)
            override['text_alignment'] = {'status': 'needs_alignment'}
            cue['@manual'] = True
        if (override.get('text_alignment') or {}).get('status') == 'needs_alignment':
            override['text_alignment']['text'] = cue['text']
        if '@source' in cue:
            state.setdefault('caption_timeline', {'version': 1}).setdefault('instances', {})[key] = cue.pop('@source')
        if '@manual' in cue:
            manual = cue.pop('@manual')
            state.setdefault('manual_caption_text', {})[key] = cue['text'] if manual is True else manual
        item = cue.pop(_TRANSLATION, {})
        if 'record' in item and item.get('view', '').strip() and item['record'].get('text') != item['view']:
            # An older editor could write only the render view. Treat that
            # as a user's translation, following _migrated_container.
            item['manual'] = item['view']
        if 'manual' in item:
            value = item['manual']
            old = item.get('record', {})
            item['record'] = translation._record(
                value, cue['text'], origin=translation.ORIGIN_MANUAL, target=old.get('target') or target,
                previous=translation._pushed_previous(old), cleared=True if not value else None)
            if value:
                item['view'] = value
        if 'record' in item:
            if container is None:
                container = meta['translation_records'] = translation._empty_container(target)
            container.setdefault('records', {})[key] = item['record']
        if 'view' in item:
            meta.setdefault('translations', {})[key] = item['view']
    used = {clip['asset_id'] for lane in data['video_tracks'] + data['audio_tracks'] for clip in lane['clips']}
    known = {asset['asset_id'] for asset in data['media_pool']}
    data['media_pool'].extend(deepcopy(asset) for asset in additions
                              if asset['asset_id'] in used - known)
    # Do not let legacy validation silently re-create a removed V1 or lose a link.
    if not data['video_tracks'] and ours['video_tracks']:
        data['edit_sequence']['empty_timeline'] = True
    for category, key in (('speakers', 'speaker_id'), ('styles', 'style_id')):
        removed = _rows(ours[category]).keys() - _rows(data[category]).keys()
        if any(cue[key] in removed for cue in data['cues']):
            raise ValueError('合并会移除仍被字幕引用的说话人或样式')
    merged = SubtitleProject.from_dict(data)
    for group in ('cues', 'speakers', 'styles', 'video_tracks', 'audio_tracks', 'av_track_groups'):
        if [r['id'] for r in data[group]] != [r.id for r in getattr(merged, group)]:
            raise ValueError(f'合并结果会改变对象归属，请复核 {group}')
    return merged


@dataclass(frozen=True)
class Manual:
    """Distinguish literal text (even "ours" or "") from a choice."""
    text: str


@dataclass(frozen=True)
class MergeConflict:
    path: tuple[str, ...]
    base: Any
    ours: Any
    theirs: Any
    missing: tuple[str, ...]
    base_at: str
    ours_at: str
    theirs_at: str
    start_ms: int | None
    end_ms: int | None
    source_path: str

    @property
    def key(self):
        # JSON pointer escaping makes IDs containing dots or slashes unambiguous.
        return '/' + '/'.join(p.replace('~', '~0').replace('/', '~1') for p in self.path)

    @property
    def cue_id(self):
        return self.path[1] if self.path[0] == 'cues' and len(self.path) > 1 else None

    @property
    def field(self):
        return 'translation' if self.path[-1] == _TRANSLATION else self.path[-1]

    @property
    def accepts_text(self):
        return self.field in ('text', 'translation', 'name', 'title', 'note') and all(
            v is None or isinstance(v, str) for v in (self.base, self.ours, self.theirs))


def _insertions(order, rows, live):
    """Anchor added identities next to the nearest surviving predecessor in this branch."""
    wanted = set(live).difference(order)
    if not wanted:
        return order
    grouped = {None: []}
    anchor = None
    for key in rows:
        if key in wanted:
            grouped.setdefault(anchor, []).append(key)
        elif key in live:
            anchor = key
    result = grouped[None]
    for key in order:
        result.append(key)
        result.extend(grouped.get(key, ()))
    return result


class _Comparison:
    def __init__(self, plan, choices):
        self.plan, self.choices = plan, choices
        self.conflicts = []
        self.used = set()
        self.authored = set()

    def _conflict(self, path, base, ours, theirs):
        values = base, ours, theirs
        trans = path[-1] == _TRANSLATION
        dates = list(self.plan._times)
        if trans:
            for i, item in enumerate(values):
                if item is not _ABSENT:
                    dates[i] = item.get('record', {}).get('updated_at') or dates[i]
        missing = tuple(k for k, v in zip(('base', 'ours', 'theirs'), values) if v is _ABSENT)
        display = [_text(v) if trans else None if v is _ABSENT else deepcopy(v) for v in values]
        conflict = MergeConflict(path, *display, missing, *dates, *self.plan._listen(path))
        self.conflicts.append(conflict)
        if self.choices is None:
            return ours  # provisional only, never exposed as a merged document
        if conflict.key not in self.choices:
            raise ValueError(f'还有分歧未裁决 {conflict.key}')
        self.used.add(conflict.key)
        value = self.choices[conflict.key]
        if value == 'ours':
            return ours
        if value == 'theirs':
            return theirs
        if value == 'base':
            return base
        if isinstance(value, Manual) and conflict.accepts_text and isinstance(value.text, str):
            if trans:
                record = next((v['record'] for v in (ours, theirs, base)
                               if v is not _ABSENT and 'record' in v), {})
                return {'manual': value.text, 'record': record}
            if conflict.cue_id and conflict.field == 'text':
                self.authored.add(conflict.cue_id)
            return value.text
        raise ValueError(f'无效的裁决 {conflict.key}')

    def _table(self, path, base, ours, theirs):
        b, o, t = map(_rows, (base, ours, theirs))
        rows = self._mapping(path, b, o, t)
        common = b.keys() & o.keys() & t.keys()
        seq = [[key for key in table if key in common] for table in (b, o, t)]
        if seq[1] == seq[2] or seq[0] == seq[2]:
            order = seq[1]
        elif seq[1] == seq[0]:
            order = seq[2]
        else:
            order = self._conflict(path + ('@order',), *seq)
        for table in (o, t, b):
            order = _insertions(order, table, rows.keys())
        return [rows[key] for key in order]

    def _mapping(self, path, b, o, t):
        result = {}
        if len(path) == 2 and path[0] == 'cues':
            # Independent edge trims may cross. Present the two valid intervals
            # together instead of returning an uncommittable zero-conflict plan.
            times = ('start_ms', 'end_ms')
            intervals = [tuple(side[k] for k in times) for side in (b, o, t)]
            if (all(x == y or x == z or y == z for x, y, z in zip(*intervals))
                    and len(set(intervals)) == 3):
                start, end = (z if x == y else y for x, y, z in zip(*intervals))
                if start >= end:
                    choice = self._conflict(path + ('@interval',), *intervals)
                    result.update(zip(times, choice))
        for key in dict.fromkeys((*b, *o, *t)):
            if key in result:
                continue
            value = self.merge(path + (key,), *(side.get(key, _ABSENT) for side in (b, o, t)))
            if value is not _ABSENT:
                result[key] = value
        return result

    def merge(self, path, b, o, t):
        if path and path[-1] == _TRANSLATION:
            if _meaning(o) == _meaning(t) or _meaning(b) == _meaning(t):
                return o
            if _meaning(o) == _meaning(b):
                return t
            return self._conflict(path, b, o, t)
        if o == t or b == t:
            return o
        if o == b:
            return t
        if path == ('@cut',):
            return self._conflict(path, b, o, t)
        if path and path[-1] == 'appearance_generation' and all(type(v) is int for v in (b, o, t)):
            return max(o, t) + 1
        if isinstance(o, dict) and isinstance(t, dict) and (isinstance(b, dict) or b is _ABSENT):
            if b is _ABSENT and 'id' in o and 'id' in t:
                return self._conflict(path, b, o, t)
            return self._mapping(path, {} if b is _ABSENT else b, o, t)
        if path and isinstance(o, list) and isinstance(t, list) and (isinstance(b, list) or b is _ABSENT):
            base = [] if b is _ABSENT else b
            if path[-1] in _TABLES and all(isinstance(row, dict) and 'id' in row
                                           for rows in (base, o, t) for row in rows):
                return self._table(path, base, o, t)
            if path[-1] in _SETS:
                return [key for key in dict.fromkeys((*o, *t)) if key not in base or key in o and key in t]
        return self._conflict(path, b, o, t)


class MergePlan:
    """Frozen inputs. Nothing, including a conflict-free partial result, edits the open project."""

    def __init__(self, base, ours, theirs):
        self._ours = ours
        self._times = tuple(p.get('updated_at', '') for p in (base, ours, theirs))
        base_ids = set(_rows(base['cues']))
        meta = base['generation_metadata']
        views = meta.get('translations') or {}
        cleared = {key: (views[key], row) for key, row in
                   (meta.get('translation_records') or {}).get('records', {}).items()
                   if row.get('cleared') and views.get(key)}
        self._documents = tuple(_document(p, base_ids, cleared) for p in (base, ours, theirs))
        _align_migrations(self._documents, ours['media']['path'])
        self._cues = tuple(_rows(doc['cues']) for doc in self._documents)
        self._sequences = tuple(p['edit_sequence'] for p in (base, ours, theirs))
        before, _, returned = self._cues
        self.changed_cues = tuple(key for key in dict.fromkeys((*before, *returned))
                                  if before.get(key) != returned.get(key))
        self.removed_cues = tuple(key for key in before if key not in returned)
        self.changed_translations = tuple(key for key in self.changed_cues
                                         if _meaning(before.get(key, {}).get(_TRANSLATION, _ABSENT))
                                         != _meaning(returned.get(key, {}).get(_TRANSLATION, _ABSENT)))
        self.removed_clips = tuple((kind, key) for kind in _KINDS
                                   for key in self._documents[0][kind + '_clips']
                                   if key not in self._documents[2][kind + '_clips'])
        _group_dependent_cuts(self._documents)
        self._additions = theirs.get('media_pool', [])
        self.project_id = ours['project_id']
        self.ours_digest = _revision(ours)
        comparison = _Comparison(self, None)
        comparison.merge((), *self._documents)
        self.conflicts = tuple(comparison.conflicts)

    def _listen(self, path):
        if path[0] != 'cues' or len(path) < 2:
            return None, None, ''
        slot = next((i for i, cues in enumerate(self._cues) if path[1] in cues), None)
        if slot is None:
            return None, None, ''
        row = self._cues[slot][path[1]]
        receipt = row.get('@source') or {}
        source = receipt.get('source_path') or self._ours['media']['path']
        start = receipt.get('source_start_ms', row['start_ms'])
        end = receipt.get('source_end_ms', row['end_ms'])
        if ('source_start_ms' not in receipt
                and self._documents[slot]['render_settings'].get('_cue_domain') == 'timeline'):
            sequence = self._sequences[slot]
            hits = [s for s in sequence.get('segments', ())
                    if s['timeline_in_ms'] <= start < end <= s['timeline_out_ms']]
            if len(hits) != 1:
                return None, None, ''
            cut = hits[0]
            source = cut['source_path'] or source
            ratio = ((cut['source_out_ms'] - cut['source_in_ms']) /
                     (cut['timeline_out_ms'] - cut['timeline_in_ms']))
            start, end = (round(cut['source_in_ms'] + (ms - cut['timeline_in_ms']) * ratio)
                          for ms in (start, end))
        local = {item['canonical_source'] for item in self._ours['media_pool']}
        if source not in local and source != self._ours['media']['path']:
            source = ''
        return start, end, source

    def resolve(self, choices: Mapping[str, str | Manual] | None = None, *, current=None) -> SubtitleProject:
        """Pass {conflict.key: 'ours' | 'theirs' | 'base' | Manual(...)} for every conflict."""
        comparison = _Comparison(self, choices or {})
        fields = comparison.merge((), *self._documents)
        if comparison.used != set(choices or {}):
            raise ValueError('裁决与当前合并不匹配')
        live = self._ours if current is None else payload(current)
        if current is not None:
            self.check_current(live)
        return _restore(live, deepcopy(fields), self._additions, comparison.authored)

    def check_current(self, project):
        data = payload(project)
        if data['project_id'] != self.project_id or _revision(data) != self.ours_digest:
            raise ValueError('当前工程已变化，请重新比较')


def three_way_merge(base, ours, theirs) -> MergePlan:
    """Base, ours and theirs are detached projects or their validated payloads."""
    return MergePlan(*(payload(p) for p in (base, ours, theirs)))
