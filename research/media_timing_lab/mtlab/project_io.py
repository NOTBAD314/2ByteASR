"""Read a saved 兔白字幕 project into a plan. Reads the JSON only; the product is never imported."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import json

from .timebase import MS, as_fraction, as_rate
from .timeline import Clip, Cue, Plan


def read_project(path, fps=None, *, start=0, duration=None, sample_rate=48000):
    """``(plan, {asset id: media path})``. ``fps``: the export's frame rate; otherwise the media's own.

    A cut point in a saved project is a source point plus the difference of two rounded project
    times, so it can be a whole millisecond off: the plan's ``quantum`` is therefore 2 ms.
    """
    path = Path(path)
    data = json.loads(path.read_text('utf8'))
    media = {}
    for asset in data.get('media_pool', ()):
        file = Path(asset['canonical_source'])
        media[asset['asset_id']] = str(file if file.is_absolute() else path.parent / file)
    if fps is None:
        fps = next((a['video_metadata']['fps'] for a in data.get('media_pool', ())
                    if (a.get('video_metadata') or {}).get('fps')), None)
        if not fps:
            raise ValueError('專案沒有記錄幀率，請用 --fps 指定匯出幀率')
    clips = []
    for layer, track in enumerate(sorted(_heard(data.get('video_tracks', ()), sound=False), key=lambda t: t.get('z_index', 0))):
        clips += [_clip(c, layer) for c in track['clips'] if c.get('enabled', True)]
    sound = []
    for track in _heard(data.get('audio_tracks', ()), sound=True):
        sound += [_clip(c, 0) for c in track['clips'] if c.get('enabled', True)]
    cues = [Cue(c['start_ms'] * MS, c['end_ms'] * MS, i % 4, c.get('text', ''))
            for i, c in enumerate(sorted(data.get('cues', ()), key=lambda c: c['start_ms'])) if c['end_ms'] > c['start_ms']]
    end = max((c.tl_out for c in clips + sound), default=Fraction(0))
    start = as_fraction(start)
    return Plan(as_rate(fps), tuple(sorted(clips, key=lambda c: (c.layer, c.tl_in))),
                as_fraction(duration) if duration is not None else end - start, start,
                tuple(sorted(sound, key=lambda c: c.tl_in)), tuple(cues), sample_rate, 2 * MS, path.stem), media


def _heard(tracks, sound: bool) -> list:
    out = [t for t in tracks if t.get('enabled', True) and not (sound and t.get('muted'))]
    alone = [t for t in out if t.get('soloed')]
    return alone if sound and alone else out


def _clip(item, layer) -> Clip:
    rate = Fraction(str(item.get('playback_rate', 1.0)))
    return Clip(item['asset_id'], item['timeline_in_ms'] * MS, item['timeline_out_ms'] * MS, item['source_in_ms'] * MS,
                rate, item['source_out_ms'] * MS, layer, 10 ** (float(item.get('gain_db', 0)) / 20), int(item.get('stream_index', 0) or 0))
