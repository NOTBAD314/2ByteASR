"""Eligibility for the existing document writer's uniform suffix operation.

Only V1 and its linked sound may be cut. Secondary pairs must either stay
where they are or move intact. No new wire command, undo payload or second
writer is needed. Anything else keeps Studio's normal compatibility edit.
"""

from __future__ import annotations

from ..timeline.studio_edit_sequence import sequence_of
from ..timeline.studio_media_pool import primary_video_track_id


def _interval(clip):
    return (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms)


def intact_pairs(project, start, end):
    """Check every participant, before any request or live row mutation.

    For Ctrl+K start == end. An overlay crossing that point would need a
    second cut, which the single-target split command cannot represent.
    """
    from ..timeline.retime_audio import check_components

    try:
        check_components(project, multistream_only=True)
    except ValueError:
        return False
    video, audio, groups = project.video_tracks, project.audio_tracks, project.av_track_groups
    if (
        len(video) < 2
        or len(video) != len(audio)
        or len(groups) != len(video)
        or primary_video_track_id(project) != 'V1'
        or video[0].id != 'V1'
        or start < 0
        or end < start
        or project.studio_state.get('clip_transitions')
    ):
        return False
    sounds = {track.id: track for track in audio}
    links = {pair.video_track_id: pair for pair in groups}
    if (
        len(sounds) != len(audio)
        or len(links) != len(groups)
        or len({pair.id for pair in groups}) != len(groups)
        or {pair.audio_track_id for pair in groups} != sounds.keys()
        or {track.id for track in video} != links.keys()
    ):
        return False
    sequence = sequence_of(project)
    if sequence.video_track_locked or sequence.clip_candidates or len(sequence.segments) != len(video[0].clips):
        return False
    assets = {item.asset_id: item for item in project.media_pool}
    for track in video:
        pair = links[track.id]
        sound = sounds[pair.audio_track_id]
        if (
            not pair.linked
            or sound.linked_video_track_id != track.id
            or track.locked
            or sound.locked
            or track.kind != 'video'
            or sound.kind != 'audio'
            or sound.stream_ordinal >= 0
            or len(track.clips) != len(sound.clips)
        ):
            return False
        previous = 0
        for rank, (clip, wave) in enumerate(zip(track.clips, sound.clips)):
            a, b, src, stop = _interval(clip)
            asset = assets.get(clip.asset_id)
            if (
                a < previous
                or a >= b
                or src < 0
                or stop - src != b - a
                or clip.playback_rate != 1
                or not asset
                or stop > asset.duration_ms
                or wave.playback_rate != 1
                or wave.linked_video_clip_id != clip.id
                or wave.asset_id != clip.asset_id
                or wave.link_group_id != pair.id
                or _interval(wave) != (a, b, src, stop)
                or wave.effects
                or clip.effects.keys() - {'blendMode', 'chromaKey'}
            ):
                return False
            previous = b
            if track.id != 'V1':
                if a < end and b > start:
                    return False
            else:
                segment = sequence.segments[rank]
                if (
                    segment.id != clip.id
                    or _interval(segment) != (a, b, src, stop)
                    or segment.source_path != asset.canonical_source
                ):
                    return False
    return True


def verify_projection(project, patch):
    """Validate the live lanes again for checkout, including a reopened history.

    The writer can shift an intact suffix without spelling out all its IDs.
    A count alone can't prove that each picture still matches its sound.
    """
    shift = patch.get('translate')
    if shift:
        pivot, by = shift
        start, end = min(pivot, pivot + by), pivot
    elif patch['op'] == 'split':
        edges = {
            row[key]
            for identity, *pair in patch['rows']
            if identity.startswith('video:')
            for row in pair
            if row is not None
            for key in ('timeline_in_ms', 'timeline_out_ms')
        }
        if len(edges) != 3:
            raise ValueError('ambiguous linked split')
        start = end = sorted(edges)[1]
    else:
        # No suffix is present at the end of a film. Only the named
        # boundaries below change, and they must all belong to V1.
        start = end = 0
    if not intact_pairs(project, start, end):
        raise ValueError('the linked tracks changed before publication')
    primary = next(g for g in project.av_track_groups if g.video_track_id == 'V1')
    for side in (1, 2):
        pictures, sounds = {}, {}
        for change in patch['rows']:
            row = change[side]
            if row is None or change[0].startswith('cue:'):
                continue
            key = tuple(
                row[k]
                for k in (
                    'asset_id',
                    'source_in_ms',
                    'source_out_ms',
                    'timeline_in_ms',
                    'timeline_out_ms',
                    'playback_rate',
                )
            )
            if change[0].startswith('video:') and row['_track'] == 'V1':
                pictures[row['id']] = key
            elif (
                change[0].startswith('audio:')
                and row['_track'] == primary.audio_track_id
                and row['link_group_id'] == primary.id
                and row['linked_video_clip_id'] not in sounds
            ):
                sounds[row['linked_video_clip_id']] = key
            else:
                raise ValueError('unexpected secondary edit in linked receipt')
        if not pictures or pictures != sounds:
            raise ValueError('incomplete linked boundary in native receipt')


class MediaView:
    """A UI-only selection hint. Keep Alt-only selection and surviving clips
    independently of the cursor position, as the compatibility command does.
    """

    _keys = (
        'selected_video_track_id',
        'selected_video_clip_id',
        'selected_segment_id',
        'selected_segment_ids',
        'selected_audio_track_id',
        'selected_audio_clip_ids',
        '_unified_selection',
        '_alone_selection',
    )

    def __init__(self, timeline):
        from copy import deepcopy

        self.values = {k: deepcopy(getattr(timeline, k)) for k in self._keys if hasattr(timeline, k)}

    def restore(self, timeline, project):
        from copy import deepcopy

        timeline.selected_gap = None
        for name, value in self.values.items():
            setattr(timeline, name, deepcopy(value))
        timeline.drop_gone_clips(project)
        if hasattr(timeline, 'selection_count_changed'):
            timeline.selection_count_changed.emit(timeline.clip_selection().count)
        if hasattr(timeline, 'update'):
            timeline.update()
