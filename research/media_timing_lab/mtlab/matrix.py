"""Real encodes of every pair of settings, compared with what the model says the file must contain."""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from functools import partial
from itertools import combinations
from pathlib import Path
import random

import numpy as np

from . import pool, probe
from .engines import programme_offset
from .ff import ToolError
from .synth import COLOURS, Picture, Recipe, Sound, build
from .timebase import MS, RATES, as_fraction
from .video import VFR_PATTERNS, coded_order, decode_times, reorder_depth

FACTORS = {
    'rate': [*RATES, *(f'vfr:{p}' for p in VFR_PATTERNS)],
    'codec': ['libx264', 'libx265', 'mpeg4', 'mpeg2video', 'libvpx-vp9', 'libsvtav1', 'ffv1', 'prores_ks'],
    'coding': ['g1', 'g12b0', 'g12b2', 'g48b2', 'g48b3p', 'g250b3p', 'g24b2open'],
    'container': ['mp4', 'fmp4', 'mov', 'matroska', 'webm', 'mpegts', 'flv', 'avi'],
    'audio': ['aac/44100', 'aac/48000', 'aac/96000', 'pcm_s16le/44100', 'pcm_s16le/48000', 'pcm_s16le/96000',
              'opus/48000', 'mp3/44100', 'none'],
    'start': ['together', 'audio-late', 'audio-early', 'both-1.4s', 'audio-early-3ms'],
    'tail': ['equal', 'audio-long', 'video-long', 'audio-few-ms'],
    'colour': ['none', *COLOURS],
    'tracks': ['1', '2'],
}
CODING = {'g1': (1, 0, False, False), 'g12b0': (12, 0, False, False), 'g12b2': (12, 2, False, False),
          'g48b2': (48, 2, False, False), 'g48b3p': (48, 3, True, False), 'g250b3p': (250, 3, True, False),
          'g24b2open': (24, 2, False, True)}
INTRA = {'ffv1', 'prores_ks'}
SOFTWARE = {'h264': 'libx264', 'hevc': 'libx265', 'av1': 'libsvtav1'}      # what a hardware encoder stands in for
NO_ORDER = {'libvpx-vp9', 'libsvtav1', 'libx265', 'ffv1', 'prores_ks'}   # B structure not fixed by the options used here
VIDEO_IN = {
    'mp4': {'libx264', 'libx265', 'mpeg4', 'libsvtav1', 'libvpx-vp9'}, 'fmp4': {'libx264', 'libx265', 'libsvtav1'},
    'mov': {'libx264', 'libx265', 'mpeg4', 'prores_ks'}, 'matroska': set(FACTORS['codec']),
    'webm': {'libvpx-vp9', 'libsvtav1'}, 'mpegts': {'libx264', 'libx265', 'mpeg2video'}, 'flv': {'libx264'},
    'avi': {'mpeg4', 'ffv1'}}
AUDIO_IN = {'mp4': {'aac', 'opus', 'mp3'}, 'fmp4': {'aac', 'opus'}, 'mov': {'aac', 'pcm_s16le'},
            'matroska': {'aac', 'pcm_s16le', 'opus', 'mp3'}, 'webm': {'opus'}, 'mpegts': {'aac', 'opus', 'mp3'},
            'flv': {'aac', 'mp3'}, 'avi': {'pcm_s16le', 'mp3'}}


def allowed(row: dict) -> bool:
    """Combinations the formats themselves rule out. Partial rows are judged on what they have."""
    get = row.get
    codec, box, audio = get('codec'), get('container'), get('audio')
    variable = (get('rate') or '').startswith('vfr')
    if codec and box and codec not in VIDEO_IN[box]:
        return False
    if audio and audio != 'none' and box and audio.split('/')[0] not in AUDIO_IN[box]:
        return False
    if codec == 'mpeg2video' and (variable or get('rate') == '120'):
        return False                                    # the format has no such rate
    if codec in INTRA and get('coding') not in (None, 'g1'):
        return False
    if get('coding') == 'g24b2open' and codec not in (None, 'libx264', 'libx265'):
        return False
    if get('coding') in ('g48b3p', 'g250b3p') and codec in ('mpeg4', 'mpeg2video'):
        return False                                    # no B pictures as references
    if box == 'avi' and (variable or get('start') not in (None, 'together') or get('coding') not in (None, 'g1', 'g12b0')):
        return False                                    # AVI stores no timestamps
    if box == 'flv' and get('tracks') == '2':
        return False
    if audio == 'none' and (get('tracks') == '2' or get('tail') not in (None, 'equal') or
                            get('start') not in (None, 'together', 'both-1.4s')):
        return False
    if get('colour') == 'pq' and codec in ('mpeg4', 'mpeg2video', 'prores_ks'):
        return False
    return True


def pairwise(seed: int = 7):
    """Rows covering every allowed pair of settings, and the number of pairs."""
    rng, names = random.Random(seed), list(FACTORS)
    wanted = {((a, x), (b, y)) for a, b in combinations(names, 2) for x in FACTORS[a] for y in FACTORS[b]
              if allowed({a: x, b: y})}
    impossible, rows = set(), []
    total = len(wanted)
    while wanted:
        best, best_gain = None, 0
        seedpair = sorted(wanted, key=str)[rng.randrange(len(wanted))]
        for _ in range(40):
            row = _complete(rng, dict(seedpair), wanted)
            if row:
                gain = len(_pairs(row) & wanted)
                if gain > best_gain:
                    best, best_gain = row, gain
        if best is None:                                # allowed two by two, but not together with a third
            impossible.add(seedpair)
            wanted.discard(seedpair)
            continue
        rows.append(best)
        wanted -= _pairs(best)
    return rows, total - len(impossible), sorted(map(str, impossible))


def _pairs(row):
    return {((a, row[a]), (b, row[b])) for a, b in combinations(FACTORS, 2)}


def _complete(rng, row, wanted):
    names = [n for n in FACTORS if n not in row]
    rng.shuffle(names)
    for name in names:
        options = [v for v in FACTORS[name] if allowed({**row, name: v})]
        if not options:
            return None
        gain = lambda v: sum(1 for k, x in row.items() if (((k, x), (name, v)) in wanted or ((name, v), (k, x)) in wanted))
        top = max(map(gain, options))
        row[name] = rng.choice([v for v in options if gain(v) == top])
    return row if allowed(row) else None


def recipe(row: dict, number: int, seconds='1.2') -> Recipe:
    length = as_fraction(seconds)
    gop, b_frames, pyramid, open_gop = CODING[row['coding']]
    video_at, audio_at = {'together': ('0', '0'), 'audio-late': ('0', '0.107'), 'audio-early': ('0.049', '0'),
                          'both-1.4s': ('1.4', '1.4'), 'audio-early-3ms': ('0.003', '0')}[row['start']]
    sound_length = {'equal': length, 'audio-long': length + Fraction(3, 10), 'video-long': length - Fraction(3, 10),
                    'audio-few-ms': length + Fraction(4, 1000)}[row['tail']]
    rate, vfr = ('30', row['rate'][4:]) if row['rate'].startswith('vfr') else (str(RATES[row['rate']]), '')
    video = Picture(rate, vfr, number, seconds, video_at, row['codec'], gop, b_frames, pyramid, open_gop,
                    '' if row['colour'] == 'none' else row['colour'])
    audio = ()
    if row['audio'] != 'none':
        codec, sample_rate = row['audio'].split('/')
        audio = tuple(Sound(codec, int(sample_rate), str(sound_length), audio_at, 1 + i) for i in range(int(row['tracks'])))
    return Recipe(f'm{number:03d}', number % 200 + 20, row['container'], video, audio)


def measure(recipe_: Recipe, path) -> dict:
    """Everything the model predicts about a file, and what the file says."""
    media = probe.read(path)
    expected, pictures = recipe_.expected(path), media.pictures
    track, real = expected.video, media.source(recipe_.key).video
    order = np.argsort(pictures.pts, kind='stable')
    seen = pictures.frames[order].tolist()
    out = dict(frames=len(pictures), expected_frames=len(track), identities=seen == list(range(len(track))),
               in_order=pictures.pts == sorted(pictures.pts), margin=round(float(pictures.margin.min()), 2),
               time_base=str(pictures.time_base), origin_ms=_ms(media.origin), notes=media.notes)
    out['identities'] = out['identities'] and bool((pictures.keys == recipe_.key).all())
    tick = pictures.time_base
    if len(real) == len(track):
        # Pictures against pictures: pure container rounding.
        steps = [(real.edge(i) - real.edge(0)) - (track.edge(i) - track.edge(0)) for i in range(len(track))]
        exact = recipe_.times()
        rounding = [(real.edge(i) - real.edge(0)) - (exact[i] - exact[0]) for i in range(len(track))]
        out |= dict(pts_against_model_ms=_ms(max(steps, key=abs)), pts_against_exact_ms=_ms(max(rounding, key=abs)))
        out['pts_ok'] = max(map(abs, steps)) <= tick
    else:
        out['pts_ok'] = False
    # Sound against pictures: where the programme really is, found in the decoded samples.
    sync, sounds = [], []
    for i, item in enumerate(recipe_.audio):
        heard = probe.audio_track(media, media.stream('audio', i))
        offset, score = programme_offset(path, i, heard, recipe_)
        begins = heard.start + Fraction(round(offset * 1000), 1000 * heard.rate)
        want = expected.audio[i].start - track.edge(0)
        error = (begins - real.edge(0)) - want
        sync.append(error)
        sounds.append(dict(samples_before=round(offset, 2), samples_after=round(heard.samples - offset - expected.audio[i].samples, 1),
                           start_ms=_ms(heard.start), signalled_priming=heard.priming, sync_ms=_ms(error), score=round(score, 3)))
    out['sounds'] = sounds
    out['sync_ms'] = _ms(max(sync, key=abs)) if sync else None
    # An edit list that delays a stream is written in the movie clock, 1/1000 s by default.
    movie = [MS] if recipe_.container in ('mp4', 'mov', 'fmp4') else []
    stamp = max([tick] + movie + [as_fraction(media.stream('audio', i)['time_base']) for i in range(len(recipe_.audio))])
    out['sync_ok'] = all(abs(e) <= stamp for e in sync)
    out |= _coding(recipe_, media, track)
    if recipe_.video.colour:
        found = media.stream('video')
        want = COLOURS[recipe_.video.colour]
        got = tuple(found.get(k) for k in ('color_primaries', 'color_transfer', 'color_space', 'color_range'))
        out['colour_tag'] = 'kept' if got == want else '/'.join(map(str, got))
    return out


def _coding(recipe_, media, track):
    """Decoding order and DTS from the container, against the closed-GOP model."""
    rows = media.packets.get(media.stream('video')['index'], [])
    stamps = [(p, d) for p, d, *_ in rows if p is not None]
    if not stamps:
        return dict(order_ok=None)
    pts, dts = [p for p, _ in stamps], [d for _, d in stamps if d is not None]
    out = dict(packets=len(rows), dts_rises=all(a < b for a, b in zip(dts, dts[1:])),
               dts_before_pts=all(d is None or d <= p for p, d in stamps),
               first_dts_ms=_ms((dts[0] - min(pts)) * media.pictures.time_base) if dts else None)
    rank = {p: i for i, p in enumerate(sorted(set(pts)))}
    real = [rank[p] for p in pts]
    out['reorder'] = max(i - r for i, r in enumerate(real))
    video = recipe_.video
    if video.codec not in NO_ORDER and '_' not in video.codec and not video.open_gop:
        order = coded_order(len(track), video.gop, video.b_frames, pyramid=video.pyramid,
                            ends_on_anchor=video.codec in ('mpeg4', 'mpeg2video'))
        out['order_ok'] = real == [i for i, _ in order]
        depth = reorder_depth(order)
        if out['order_ok'] and len(dts) == len(track):
            sorted_track = media.source().video
            want = decode_times(sorted_track, order, out_depth := max(depth, int(media.stream('video').get('has_b_frames') or 0)))
            out['dts_ok'] = max(abs(a - b) for a, b in zip(dts, want)) <= max(1, 0 if media.pictures.time_base != Fraction(1, 1000) else 1)
            out['dts_depth'] = out_depth
    return out


def _ms(value) -> float:
    return round(float(value) * 1000, 4)


def _one(job, folder):
    number, row = job
    item = recipe(row, number)
    try:
        path = build(item, folder)
    except ToolError as error:
        if '_' in row['codec'] and any(word in error.text.lower() for word in ('not supported', 'unsupported', 'no capable')):
            return dict(number=number, **row, verdict='not_supported', reason=error.text.strip()[-200:])
        raise
    result = measure(item, path)
    size = path.stat().st_size
    path.unlink()
    path.with_suffix(path.suffix + '.json').unlink()
    return dict(number=number, **row, bytes=size, **result, verdict=judge(result))


def judge(result) -> str:
    """One word for a row; the reasons are in the measurements."""
    if result['frames'] != result['expected_frames'] or not result['identities']:
        return 'frames'
    if not result['pts_ok']:
        return 'timestamps'
    if not result['sync_ok']:
        return 'sync'
    if result.get('order_ok') is False or result.get('dts_rises') is False:
        return 'order'
    return 'ok'


def rows_with(encoder: str) -> list:
    """The high-risk rows of one encoder, plus its share of the pairwise rows."""
    twin = SOFTWARE.get(encoder.split('_')[0], encoder)
    out = [{**row, 'codec': twin} for row in high_risk() if row['coding'] != 'g24b2open']
    out += [row for row in pairwise(7)[0] if row['codec'] == twin and row['coding'] != 'g24b2open']
    seen, rows = set(), []
    for row in filter(allowed, out):
        key = tuple(row[name] for name in FACTORS)
        if key not in seen:
            seen.add(key)
            rows.append({**row, 'codec': encoder})
    return rows


def high_risk() -> list:
    """Triples that pairwise rows meet only by luck, each known to go wrong in real players."""
    plain = dict(codec='libx264', coding='g250b3p', container='mp4', audio='aac/48000', start='together',
                 tail='equal', colour='bt709', tracks='1')
    out = [{**plain, 'rate': rate} for rate in FACTORS['rate']]
    out += [{**plain, 'rate': rate, 'start': start, 'audio': audio} for rate in ('23.976', '59.94', 'vfr:jitter')
            for start in FACTORS['start'] for audio in ('aac/44100', 'opus/48000')]
    out += [{**plain, 'rate': '29.97', 'container': box, 'tail': tail, 'audio': audio}
            for box in ('mp4', 'mov', 'matroska', 'mpegts') for tail in FACTORS['tail']
            for audio in ('aac/44100', 'aac/96000')]
    out += [{**plain, 'rate': '60', 'codec': codec, 'coding': coding} for codec in ('libx264', 'libx265')
            for coding in FACTORS['coding']]
    return out


def rows_for(seeds=(7, 11)) -> list:
    rows = [row for seed in seeds for row in pairwise(seed)[0]] + high_risk()
    seen, out = set(), []
    for row in rows:
        key = tuple(row[name] for name in FACTORS)
        if key not in seen and allowed(row):
            seen.add(key)
            out.append(row)
    return out


def compact(rows) -> list:
    """What evidence needs of each row: the setting, the verdict and the measured offsets."""
    keep = ('number', *FACTORS, 'frames', 'packets', 'origin_ms', 'pts_against_exact_ms', 'sync_ms', 'reorder', 'first_dts_ms',
            'order_ok', 'dts_ok', 'colour_tag', 'verdict', 'reason', 'error')
    return [{k: row[k] for k in keep if row.get(k) is not None} | (
        {'priming': [round(float(s['samples_before'])) for s in row['sounds']],
         'padding': [round(float(s['samples_after'])) for s in row['sounds']]} if row.get('sounds') else {}) for row in rows]


def run(folder, seeds=(7, 11), limit: int | None = None, encoder: str | None = None):
    _, pairs, impossible = pairwise(seeds[0])
    rows = (rows_with(encoder) if encoder else rows_for(seeds))[:limit]
    Path(folder).mkdir(parents=True, exist_ok=True)
    results = pool.run(partial(_one, folder=str(folder)), list(enumerate(rows)))
    failed = [r for r in results if 'error' in r]
    summary = dict(encoder=encoder or '軟體編碼器', cases=len(rows), measured=len(results) - len(failed), **({} if encoder or limit else dict(pairs_covered=pairs, pairs_impossible=impossible)), errors=len(failed),
                   verdicts=dict(Counter(r.get('verdict', 'error') for r in results)))
    return summary, results
