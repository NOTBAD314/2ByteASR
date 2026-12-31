"""Frame-aligned preview chunks. The painter receives only the records hashed below."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
from PySide6.QtCore import qVersion

from ..timeline.studio_transitions import transition_windows


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


@lru_cache(maxsize=1)
def engine():
    import av
    from ..playback import gpu_engine
    root = Path(__file__).resolve().parents[1]
    digest = sha256(encoded([qVersion(), av.__version__, gpu_engine.backend_choice(), 'ffv1-bgra-v1']))
    for folder in ('playback', 'timeline', 'exports'):
        for file in sorted((root / folder).glob('*.py')):
            digest.update(file.name.encode())
            digest.update(file.read_bytes())
    native = gpu_engine.module()
    if native and Path(native.__file__).is_file():
        digest.update(Path(native.__file__).read_bytes())
    # Frozen programs may have no loose Python sources.
    import sys
    if getattr(sys, 'frozen', False):
        with open(sys.executable, 'rb') as stream:
            while block := stream.read(1024 * 1024):
                digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class Chunk:
    first: int
    frames: int
    key: str
    program: dict
    deps: tuple


def source_stamp(path):
    from ..system.cache_identity import file_revision
    # Also called on the GUI thread after installing the source watcher.
    return [file_revision(path, allow_scan=False)]


def chunks(graph, start_ms, end_ms, renderer=None):
    """Sweep clip and transition boundaries once. All frame clocks are rational."""
    from ..playback import color_grading_engine as color
    from ..playback.chapter_progress_bar import image_path
    from ..timeline import layer3d
    renderer = renderer or engine()
    fps = Fraction(str(graph['fps'])).limit_denominator(100100)
    frame = lambda ms: math.ceil(Fraction(str(ms)) * fps / 1000)
    low, high = frame(start_ms), frame(end_ms)
    if low >= high or fps <= 0:
        return
    pool = {a['asset_id']: a for a in graph['media_pool']}
    windows = transition_windows(graph, 'video')
    events, boundaries = defaultdict(list), {low, high}
    ordered = sorted(graph['video_tracks'], key=lambda t: (t.get('z_index', 0), t['id']))
    stamps = {}
    for ti, track in enumerate(ordered):
        if not track.get('enabled', True):
            continue
        for ci, clip in enumerate(track['clips']):
            if not clip.get('enabled', True):
                continue
            span = windows.get((track['id'], clip['id']), clip)
            a, b = max(low, frame(span['timeline_in_ms'])), min(high, frame(span['timeline_out_ms']))
            if a >= b:
                continue
            index = ti, ci
            entry = (track['id'], clip, span)
            events[a].append((index, entry))
            events[b].append((index, None))
            boundaries.update((a,b))
            for item in span.get('envelopes', ()):
                boundaries.update(frame(item[k]) for k in ('start_ms', 'end_ms') if a < frame(item[k]) < b)
            for camera in (clip.get('transform', {}).get(layer3d.CAMERA) or [()])[0]:
                boundaries.update(n for n in (frame(camera['clock'][0]), frame(camera['out'])) if a < n < b)
    active = {}
    edges = sorted(boundaries)
    for a, b in zip(edges, edges[1:]):
        for index, entry in events[a]:
            if entry is None:
                active.pop(index, None)
            else:
                active[index] = entry
        from itertools import chain
        for first in chain((a,),range((a//60+1)*60,b,60)):
            count=min(60-first%60,b-first)
            clock = Fraction(first*1000, fps)
            rows, assets, seams = [], {}, set()
            extra = {k: graph[k] for k in ('canvas_background','chapter_bar') if graph.get(k)}
            supported = bool(active)
            resources = {}
            def dependency(path):
                path=str(Path(path).resolve())
                if path not in stamps:
                    try:stamps[path]=source_stamp(path)
                    except OSError:stamps[path]=None
                resources[path]=stamps[path]
            if image := (extra.get('canvas_background') or {}).get('image'):
                dependency(image)
            for k in ('playhead_image','track_image','played_image','plate_image'):
                if image := image_path((extra.get('chapter_bar') or {}).get(k)):
                    dependency(image)
            # Complex time-dependent features keep the global clock; false misses are safe.
            absolute = bool(extra.get('chapter_bar')) or any(
                clip.get('transform', {}).get('follow') or clip.get('transform', {}).get('camera')
                or span.get('envelopes') or clip.get('effects', {}).get('fxStack')
                for _,clip,span in active.values())
            origin = 0 if absolute else math.floor(clock)
            for _, (tid, clip, span) in sorted(active.items()):
                fx = clip.get('effects') or {}
                for grade in (fx.get(color.GRADE),
                              (((fx.get(color.LOOKS) or {}).get('tools') or {}).get('grade') or {}).get('grade')):
                    if isinstance(grade,dict) and (lut:=grade.get('lut')) and lut.get('path'):
                        dependency(lut['path'])
                if (fx.get('puppet') or fx.get('contentLayer') or fx.get(color.NATIVE) or fx.get(color.SHADER)
                        or any(m.get('use') == 'foreground' or m.get('use') == 'cutout' and m.get('above_text')
                               for m in fx.get('object_masks', ()))):
                    supported = False
                asset = pool[clip['asset_id']]
                path = asset['canonical_source']
                if path not in stamps:
                    try:
                        stamps[path] = source_stamp(path)
                    except OSError:
                        stamps[path] = None
                if not stamps[path]:
                    supported = False
                assets[clip['asset_id']] = dict(asset, source_stamp=stamps[path])
                transform = dict(clip.get('transform') or {})
                if ride := transform.get(layer3d.CAMERA):
                    cameras = [cam for cam in ride[0] if cam['clock'][0] <= clock < cam['out']]
                    transform[layer3d.CAMERA] = [cameras, ride[1]]
                item = dict(span, track_id=tid, transform=transform)
                item.update(timeline_in_ms=span['timeline_in_ms']-origin, timeline_out_ms=span['timeline_out_ms']-origin)
                seams.update(e.get('transition_id') for e in span.get('envelopes', ()))
                rows.append([item, [clip['timeline_in_ms']-origin, clip['timeline_out_ms']-origin]])
            program = dict(width=graph['width'], height=graph['height'], fps=str(fps), rows=rows, assets=assets,
                           start=str((clock-origin)/1000), frames=count, resources=resources, **extra,
                           clip_transitions=[s for s in graph.get('clip_transitions', ()) if s.get('id') in seams])
            key = sha256(encoded([renderer, program])).hexdigest() if supported and all(resources.values()) else ''
            yield Chunk(first, count, key, program, tuple(dict.fromkeys([*(a['canonical_source'] for a in assets.values()),*resources])))


def pictures(program, cancelled):
    from .effect_frames import keyed_frames
    rows = program['rows']
    tracks = defaultdict(list)
    for clip, bounds in rows:
        tracks[clip['track_id']].append(dict(id=clip['id'], timeline_in_ms=bounds[0], timeline_out_ms=bounds[1]))
    graph = dict(program, fps=float(Fraction(program['fps'])), video_tracks=[dict(id=key, clips=clips) for key, clips in tracks.items()])
    plan = dict(program, clips=[r[0] for r in rows], indexes={}, strict_preview=True)
    from ..playback.color_grading_engine import paint_failures
    before=paint_failures()
    # Share only unedited source pixels at identical PTS in the same output frame.
    def stopped():return cancelled and cancelled()
    stopped.shared_source_picture=[]
    for image, _ in keyed_frames(plan, graph, False, stopped, range(program['frames'])):
        if paint_failures()!=before:
            raise ValueError('绘制器报告了降级画面')
        yield image
