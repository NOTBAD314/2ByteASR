"""One non-destructive clip edit using an already verified time-warped take."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

from .continuous_clock import ContinuousClock


@dataclass(frozen=True)
class Take:
    source: str
    source_stat: tuple
    clip_id: str
    asset_id: str
    source_in_ms: int
    clock: ContinuousClock
    reserved: frozenset[str]
    fingerprint: str

    def check_destination(self, path):
        from ..projects.studio_project import _normalized_media_source
        # Do not fill an offline reference belonging to a different clip.
        if any(_normalized_media_source(p) in self.reserved for p in (path, Path(path).resolve())):
            raise ValueError('这个文件名已由工程中的素材使用（可能离线），请选择其他位置')


@dataclass(frozen=True)
class Prepared:
    take: Take
    path: str
    stat: tuple
    fingerprint: str
    video: dict
    audio: dict
    result: dict


class NeedMedia(ValueError):
    """Preflight has validated the timing draft. The user may choose a new output."""
    def __init__(self, take):
        super().__init__('请选择连续变速素材的位置')
        self.take = take


def request(project, clip, curve):
    from ..playback.continuous_media import identity
    from .studio_media_pool import asset_by_id
    from .nested_sequences import nest_id
    from .studio_transitions import KEY as TRANSITIONS
    if not isinstance(curve, (list, tuple)) or len(curve) != 3:
        raise ValueError('请指定片内曲线的两个速度及插值方式')
    media = asset_by_id(project, clip.asset_id)
    fx = clip.effects or {}
    if (not media or media.offline or nest_id(fx) or any(fx.get(name) for name in (
            'video_keyframes', 'video_keyframe_modifiers', 'object_masks', 'masks', 'freezeFrame'))):
        raise ValueError('请先处理离线、嵌套、定格、跟踪或带动画的片段')
    if any(clip.id in (r.get('left_clip_id'), r.get('right_clip_id'))
           for r in project.studio_state.get(TRANSITIONS, ())):
        raise ValueError('请先移除片段两端的过渡')
    clock = ContinuousClock(clip.source_out_ms - clip.source_in_ms, *curve)
    path = str(Path(media.canonical_source).resolve(strict=True))
    from ..projects.studio_project import _normalized_media_source
    reserved = frozenset(_normalized_media_source(a.canonical_source) for a in project.media_pool)
    reserved |= {_normalized_media_source(project.media.path)}
    return Take(path, identity(path), clip.id, clip.asset_id, clip.source_in_ms, clock, reserved,
                str(media.fingerprint or ''))


def bind(working, clip, take, prepared):
    from ..playback.continuous_media import identity
    from .retime_clock import ORIGINS
    from .studio_media_pool import add_media_asset
    if (not isinstance(prepared, Prepared) or take != prepared.take or identity(take.source) != take.source_stat
            or identity(prepared.path) != prepared.stat or prepared.result['shape'] != take.clock.describe()
            or prepared.result['duration_ms'] != take.clock.duration):
        raise ValueError('原片、变速文件或片段范围已变化，未修改工程')
    take.check_destination(prepared.path)
    previous = next(a for a in working.media_pool if a.asset_id == take.asset_id)
    audio = copy.deepcopy(prepared.audio)
    owner = next(t.id for t in working.video_tracks if any(c is clip for c in t.clips))
    if owner in ((previous.audio_metadata or {}).get('stream_lanes_for') or ()):
        # Preserve the user's decision to delete an extra stream lane.
        audio['stream_lanes_for'] = [owner]
    from ..media.audio_streams import asset_streams
    streams = asset_streams(previous)
    count = len(prepared.result['audio'])
    known = (previous.audio_metadata or {}).get('has_audio')
    linked = [a for lane in working.audio_tracks for a in lane.clips if a.linked_video_clip_id == clip.id]
    if (known is not None and bool(known) != bool(count) or streams and len(streams) != count
            or any(not 0 <= a.stream_index < count for a in linked)
            or count > 1 and len(audio.get('streams') or ()) != count):
        raise ValueError('原片音轨数量已变化，未修改工程')
    working.media_pool = copy.deepcopy(working.media_pool)
    size = len(working.media_pool)
    stamp = dict(take.clock.describe(), source_asset_id=take.asset_id, source_in_ms=take.source_in_ms,
                 fingerprint=prepared.fingerprint,
                 frames=prepared.result['frames'], video_sha256=prepared.result['video'])
    item = add_media_asset(working, prepared.path, fingerprint=prepared.fingerprint,
                           duration_ms=take.clock.duration, materialize_audio=False,
                           video_metadata={**prepared.video, 'continuous_retime': stamp},
                           audio_metadata=audio)
    if len(working.media_pool) != size + 1 or Path(item.canonical_source).resolve() != Path(prepared.path).resolve():
        raise ValueError('素材池中存在不同路径的同一素材，请确认来源')
    clip.asset_id = item.asset_id
    clip.source_in_ms = 0
    clip.source_out_ms = take.clock.duration
    clip.playback_rate = 1.
    working.studio_state.get(ORIGINS, {}).pop(clip.id, None)


class ProjectedTranslations:
    """Own only new view keys created by the existing source-to-timeline migration."""
    fields = ('translations', 'translation_records')

    @staticmethod
    def _bank(meta, field):
        value = meta.get(field)
        if field == 'translation_records' and isinstance(value, dict):
            value = value.get('records')
        return value if isinstance(value, dict) else {}

    def __init__(self, project, working):
        self.added = {}
        for field in self.fields:
            old = self._bank(project.generation_metadata, field)
            after = self._bank(working.generation_metadata, field)
            self.added[field] = {key: copy.deepcopy(after[key]) for key in after.keys() - old.keys()}

    def apply(self, project, forward, *, replace_containers=False):
        meta = project.generation_metadata
        for field, rows in self.added.items():
            if not rows or field not in meta:
                continue
            target = dict(self._bank(meta, field))
            for key, value in rows.items():
                if forward:
                    target.setdefault(key, copy.deepcopy(value))
                elif target.get(key) == value:
                    target.pop(key, None)
            meta[field] = dict(meta[field], records=target) if field == 'translation_records' else target


def materialize_captions(project, working):
    from .studio_caption_timeline import ensure_independent_captions
    # The ordinary clip draft shares this bank. Migration can add translated
    # aliases, so isolate both mappings even on a cancelled preflight.
    working.generation_metadata = dict(project.generation_metadata)
    for field in ProjectedTranslations.fields:
        if field in working.generation_metadata:
            working.generation_metadata[field] = copy.deepcopy(working.generation_metadata[field])
    ensure_independent_captions(working)
    return ProjectedTranslations(project, working)


class AssetChange:
    """An append/remove, not a snapshot of unrelated asynchronous metadata."""
    def __init__(self, item, stat):
        self.item = copy.deepcopy(item)
        self.stat = stat

    def without(self, pool):
        return [a for a in pool if a.asset_id != self.item.asset_id]

    def apply(self, project, forward):
        from ..playback.continuous_media import identity
        pool = self.without(project.media_pool)
        if forward:
            item = copy.deepcopy(self.item)
            try:
                current = identity(item.canonical_source)
            except OSError:
                current = None
            if current != self.stat:
                item.offline = True
                item.relink_state = 'offline'
                item.proxy_identity = ''
            pool.append(item)
        project.media_pool = pool
