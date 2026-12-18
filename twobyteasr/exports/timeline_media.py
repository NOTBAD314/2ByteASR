"""Bind frozen render graphs to the same per-source clock as Studio preview.

Only disposable worker graphs contain resolved paths. Persisted media and clip
coordinates remain canonical, instance-owned, half-open content milliseconds.
"""
from __future__ import annotations

import copy

TIME_CONTRACT = "timeline-content-v2"


def export_range_graph(graph, start_seconds=0, duration_seconds=None):
    """Drop hidden/out-of-range sources before any source preparation/indexing.

    Transition-expanded spans still participate; canonical clip coordinates and
    the full timeline duration remain unchanged for the existing time mapper.
    """
    from ..timeline.studio_transitions import transition_windows
    from fractions import Fraction
    from .effect_range import reduce_clip
    graph = copy.deepcopy(graph)
    start = Fraction(str(start_seconds or 0)) * 1000
    end = start + Fraction(str(duration_seconds))*1000 if duration_seconds else float('inf')
    windows = transition_windows(graph, 'video')
    # Use the same validated envelopes as the compositor, not stored start/end
    # values that can precede a clip trim. A nonintersecting seam must not force
    # an otherwise clean interval through the effects painter.
    spans = {
        (envelope['transition_id'], window['track_id'], envelope['start_ms'], envelope['end_ms'])
        for window in windows.values() for envelope in window.get('envelopes', ())
    }
    known = {(key, track) for key, track, _, _ in spans}
    active = {(key, track) for key, track, first, last in spans if first < end and last > start}
    if 'clip_transitions' in graph:
        original = graph['clip_transitions']
        graph['clip_transitions'] = [
            row for row in original
            if not isinstance(row, dict) or row.get('media') != 'video'
            or (row.get('id'), row.get('track_id')) not in known
            or (row.get('id'), row.get('track_id')) in active
        ]
        if len(graph['clip_transitions']) < len(original):
            graph['_out_of_range_video_transition'] = True
    tracks = []
    for track in graph.get('video_tracks', []):
        if not track.get('enabled', True):
            continue
        clips = []
        for clip in track.get('clips', []):
            span = windows.get((track['id'], clip['id']), windows.get(clip['id'], clip))
            if (clip.get('enabled', True) and span['timeline_in_ms'] < end
                    and span['timeline_out_ms'] > start and reduce_clip(clip, span, start, end)):
                clips.append(clip)
        track['clips'] = clips
        if clips:
            tracks.append(track)
    graph['video_tracks'] = tracks
    if graph.get('audio_mix') is not None:
        graph['audio_mix'] = [a for a in graph['audio_mix']
                              if a['timeline_in_ms'] < end and a['timeline_out_ms'] > start]
    return graph


def resolve_frame_graph(graph, milliseconds, ffmpeg, *, cache=None):
    """Resolve only the frozen instant's video, on the capture worker."""
    from ..timeline.studio_transitions import transition_windows
    graph = copy.deepcopy(graph)
    assets = {a['asset_id']: a for a in graph.get('media_pool', [])}
    # A seam overlaps both of its clips: keep each one active at this instant
    # by its transition window, so the still can draw the transition.
    windows = transition_windows(graph, 'video')
    tracks = []
    for track in graph.get('video_tracks', []):
        if not track.get('enabled', True):
            continue
        def span(c):
            window = windows.get((track['id'], c['id']), windows.get(c['id'], c))
            return window['timeline_in_ms'], window['timeline_out_ms']
        track['clips'] = [c for c in track.get('clips', [])
                          if c.get('enabled', True)
                          and span(c)[0] <= milliseconds < span(c)[1]
                          and assets[c['asset_id']].get('video_metadata', {}).get('has_video') is not False]
        if track['clips']:
            tracks.append(track)
    graph.update(video_tracks=tracks, audio_mix=[])
    return resolve_video_graph(graph, ffmpeg, cache=cache)


def resolve_audio_layers(layers, ffmpeg, *, cancelled=None, cache=None, waiting=None, note=None):
    """``waiting(source, seconds)``: another process still prepares that source;
    ``note(text)``: a long step on one source starts."""
    if cache is None:
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        cache = GLOBAL_INDEXED_MEDIA
    resolved, receipts = [], {}
    for original in layers:
        layer = copy.deepcopy(original)
        if layer.get('media_time_contract') == TIME_CONTRACT:
            resolved.append(layer)
            continue
        source = layer['source_path']
        if source not in receipts:
            extra = {} if waiting is None else {
                'waiting': lambda seconds, source=source: waiting(source, seconds)}
            if note is not None:
                extra['note'] = note
            receipts[source] = cache.prepare_timeline_source(source, ffmpeg=ffmpeg, cancelled=cancelled, **extra)
        layer.update(source_path=receipts[source]['path'], original_source_path=source,
                     media_time_contract=TIME_CONTRACT)
        resolved.append(layer)
    return resolved, receipts


def resolve_video_graph(graph, ffmpeg, *, cancelled=None, cache=None, seekable=False):
    if graph.get('media_time_contract') == TIME_CONTRACT:
        return graph
    if cache is None:
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        cache = GLOBAL_INDEXED_MEDIA
    graph = copy.deepcopy(graph)
    audio, receipts = resolve_audio_layers(graph.get('audio_mix', []), ffmpeg,
                                          cancelled=cancelled, cache=cache)
    active_assets = {c['asset_id'] for t in graph.get('video_tracks', []) if t.get('enabled', True)
                     for c in t.get('clips', []) if c.get('enabled', True)}
    for asset in graph.get('media_pool', []):
        if asset['asset_id'] not in active_assets:
            continue
        source = asset['canonical_source']
        if source not in receipts:
            receipts[source] = cache.prepare_timeline_source(source, ffmpeg=ffmpeg, cancelled=cancelled)
        asset.update(original_source_path=source, canonical_source=receipts[source]['path'])
    if seekable:
        # The FLV demuxer's keyframe index can seek past the requested picture.
        # A packet-copy container with a rebuilt index retains the content clock,
        # and allows bounded preroll instead of decoding the prefix per clip.
        from .export_run_log import note_export
        replacements = {}
        for asset in graph.get('media_pool', []):
            if asset['asset_id'] not in active_assets: continue
            path = asset['canonical_source']
            if not path.lower().endswith('.flv'): continue
            if path not in replacements:
                optimized = cache.wait_optimized(path, cancelled=cancelled)
                if cancelled and cancelled(): raise InterruptedError('render cancelled')
                if optimized == path:
                    raise RuntimeError('无法建立保留时间轴的快速定位副本：' + cache.errors.get(path, path))
                replacements[path] = optimized
                note_export('seekable_source', dict(source=path, path=optimized,
                    method='validated packet stream copy; bounded video preroll', reencoded=False))
            asset['canonical_source'] = replacements[path]
        for layer in audio:
            layer['source_path'] = replacements.get(layer['source_path'], layer['source_path'])
        for receipt in receipts.values():
            if receipt['path'] in replacements:
                receipt.update(path=replacements[receipt['path']], seekable_copy=True)
    graph.update(audio_mix=audio, media_time_contract=TIME_CONTRACT, media_timebases=receipts)
    return graph
