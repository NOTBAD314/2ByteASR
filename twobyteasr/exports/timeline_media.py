"""Bind frozen render graphs to the same per-source clock as Studio preview.

Only disposable worker graphs contain resolved paths. Persisted media and clip
coordinates remain canonical, instance-owned, half-open content milliseconds.
"""
from __future__ import annotations

import copy
from pathlib import Path

from .cut_frames import in_slices

TIME_CONTRACT = "timeline-content-v2"


def export_range_graph(graph, start_seconds=0, duration_seconds=None):
    """Drop hidden/out-of-range sources before any source preparation/indexing.

    Transition-expanded spans still participate; canonical clip coordinates and
    the full timeline duration remain unchanged for the existing time mapper.
    """
    from ..timeline.studio_transitions import transition_windows
    from fractions import Fraction
    from .effect_range import reduce_clip
    from ..projects.project_snapshot import copy_json_value
    graph = copy_json_value(graph)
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
        for clip in in_slices(track.get('clips', [])):      # before the beginning of a take is left out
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


def _resolved_identities(paths):
    """Keep JSON-safe receipts on disposable export graphs only."""
    from .parallel_video_export import SourceChanged
    result = {}
    for path in paths:
        try:
            stat = Path(path).stat()
        except FileNotFoundError:
            # Leave a missing input to its normal media diagnostic. Its
            # appearance during resolution is still a change of identity.
            result[path] = None
        except OSError as exc:
            raise SourceChanged('无法核对导出素材，已停止发布') from exc
        else:
            result[path] = [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
    return result


def _check_resolved_sources(original):
    if original and _resolved_identities(original) != original:
        from .parallel_video_export import SourceChanged
        raise SourceChanged('建立定位副本期间或之后素材已改变，已停止发布')


def resolve_video_graph(graph, ffmpeg, *, cancelled=None, cache=None, seekable=False):
    if graph.get('media_time_contract') == TIME_CONTRACT:
        _check_resolved_sources(graph.get('_resolved_source_identities'))
        return graph
    if cache is None:
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        cache = GLOBAL_INDEXED_MEDIA
    graph = copy.deepcopy(graph)
    active_assets = {c['asset_id'] for t in graph.get('video_tracks', []) if t.get('enabled', True)
                     for c in t.get('clips', []) if c.get('enabled', True)}
    def paths():
        used = {a.get(key) for a in graph.get('media_pool', ()) if a['asset_id'] in active_assets
                for key in ('canonical_source', 'original_source_path')}
        used.update(row.get(key) for row in graph.get('audio_mix') or ()
                    for key in ('source_path', 'original_source_path'))
        return {str(Path(p).absolute()) for p in used if p}
    # The native and advanced entry points already resolve before raster
    # preflight. Freeze originals here, before even the first audio proxy.
    original = _resolved_identities(paths())
    audio, receipts = resolve_audio_layers(graph.get('audio_mix', []), ffmpeg,
                                          cancelled=cancelled, cache=cache)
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
    _check_resolved_sources(original)
    graph['_resolved_source_identities'] = original | _resolved_identities(paths() - original.keys())
    return graph
