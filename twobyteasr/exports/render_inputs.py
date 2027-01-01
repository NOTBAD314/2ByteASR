"""Files consumed by one frozen render range, including its original and derived media."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import os
from pathlib import Path


@dataclass(frozen=True)
class RenderInputs:
    picture: frozenset[str]
    audio: frozenset[str]
    tracks: list
    layers: list
    asset_ids: set

    def video_key(self, graph, *, handles=None):
        """Changes elsewhere in the pool or in the audio mix cannot change this picture."""
        video = {k: v for k, v in graph.items() if k not in ('audio_mix', 'audio_tracks')}
        video['video_tracks'] = self.tracks
        ids = self.asset_ids | handles.asset_ids if handles else self.asset_ids
        media = self.picture | handles.picture if handles else self.picture
        video['media_pool'] = [a for a in graph['media_pool'] if a.get('asset_id') in ids]
        names = {os.path.normcase(n) for n in media}
        for key in ('media_timebases', '_resolved_source_identities'):
            if key in video:
                video[key] = {k: v for k, v in video[key].items()
                              if os.path.normcase(os.path.abspath(k)) in names}
        return video


def render_inputs(graph, job):
    """Use the compositing windows, not just raw clip ends, at a transition."""
    from ..media.media_availability import picture_sources
    from ..timeline.studio_transitions import transition_windows

    start = Fraction(str(job.start_seconds or 0)) * 1000
    end = start + Fraction(str(job.duration_seconds)) * 1000 if job.duration_seconds else float('inf')
    windows = transition_windows(graph, 'video') if graph.get('clip_transitions') else {}

    def intersects(row):
        return row.get('timeline_in_ms', 0) < end and row.get('timeline_out_ms', float('inf')) > start

    def active(track, clip):
        key = clip.get('id')
        span = windows.get((track.get('id'), key), windows.get(key, clip))
        return clip.get('enabled', True) and intersects(span)

    ids, tracks = set(), []
    for lane in graph.get('video_tracks', ()):
        if lane.get('enabled', True):
            clips = [c for c in lane.get('clips', ()) if active(lane, c)]
            if clips:
                tracks.append(dict(lane, clips=clips))
                ids.update(c['asset_id'] for c in clips)
    # A legacy, unprojected job can have a pool but no track contract.
    # Absence of that proof never authorizes dropping any of its inputs.
    if 'video_tracks' not in graph:
        ids.update(a.get('asset_id') for a in graph.get('media_pool', ()))
    picture = {a.get(key) for a in graph.get('media_pool', ()) if a.get('asset_id') in ids
               for key in ('canonical_source', 'original_source_path')}
    # Includes LUTs, background and chapter images, and paint-layer attachments.
    picture.update(picture_sources(dict(graph, video_tracks=tracks)))
    layers, audio = [], set()
    if job.settings.audio_codec != 'none':
        if graph.get('audio_mix') is None:
            audio.add(job.media_path)
        layers = [row for row in graph.get('audio_mix') or () if intersects(row)]
        audio.update(row.get(key) for row in layers for key in ('source_path', 'original_source_path'))

    def paths(values):
        # Retain lexical names, so that a link retargeted during export is
        # opened afresh at validation. Never stat an unrelated pool entry.
        return frozenset(str(Path(p).absolute()) for p in values if p)

    return RenderInputs(paths(picture), paths(audio), tracks, layers, ids)
