"""Check an 8 s Studio mix against its two local, already trimmed sources.

Usage: verify_unified_mix.py movie.mp4 voice.mp4 bg.wav output.json

The first audio stream of each file is decoded in memory. Only scalar
measurements are written. No reference mix, extracted stem or PCM file is made.
Positive delay means the audio in the movie arrives after its source.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess

import numpy as np
from scipy.signal import correlate


RATE = 48_000
N = 8 * RATE
FADE = 300 * RATE // 1000
SEARCH = RATE // 4
BODY = slice(FADE + SEARCH, N - FADE - SEARCH)
TARGET = np.array([1., 10 ** (-12 / 20)])
LIMITS = dict(delay_ms=10., relative_delay_ms=5., gain_error_db=1.,
              partial_correlation=.80, mix_correlation=.97, fade_gain_error_db=2.,
              fade_partial_correlation=.60, fade_improvement_db=3.)


def decode(path):
    # Preserve leading silence on the container clock, and bound even an
    # accidental long input. AAC padding at the tail is not a project edit.
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
           '-map', '0:a:0', '-vn', '-t', '8.125', '-af', f'aresample={RATE}:first_pts=0',
           '-ac', '2', '-ar', str(RATE), '-f', 'f32le', 'pipe:1']
    result = subprocess.run(cmd, capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError(f"{path.name}: {result.stderr.decode('utf8', 'replace')[-500:]}")
    pcm = np.frombuffer(result.stdout, '<f4').reshape(-1, 2)
    if not np.isfinite(pcm).all() or abs(len(pcm) - N) > RATE * .06:
        raise ValueError(f'{path.name}: expected 8 s of finite audio, got {len(pcm)} frames')
    return pcm[:N].astype(np.float64), len(pcm)


def dot(a, b):
    return float(np.einsum('ij,ij->', a, b))


def db(amplitude):
    return 20 * math.log10(max(abs(amplitude), 1e-12))


def lag_scores(ref, observed):
    # Area of overlap is fixed for all hypotheses. Reverse to report movie
    # delay rather than the corresponding position within the source.
    search = ref[BODY.start - SEARCH:BODY.stop + SEARCH]
    return sum(correlate(x, y, mode='valid', method='fft')
               for x, y in zip(search.T, observed.T))[::-1]


def shifted(ref, section, delay):
    return ref[section.start - delay:section.stop - delay]


def find_delays(movie, refs):
    y = movie[BODY]
    scores = [lag_scores(x, y) for x in refs]
    delays = [int(s.argmax()) - SEARCH for s in scores]
    # Refit the weaker source after accounting for the stronger one. Project
    # in correlation space so no audio signal needs to be reconstructed.
    for _ in range(2):
        for i in (1, 0):
            other = shifted(refs[1-i], BODY, delays[1-i])
            power = dot(other, other)
            if power < 1e-10:
                raise ValueError('silent reference in the delay measurement window')
            adjusted = scores[i] - lag_scores(refs[i], other) * (dot(y, other) / power)
            delays[i] = int(adjusted.argmax()) - SEARCH
    return delays


def measure(y, a, b, envelope=1.):
    """Two-source least squares and partial correlations, using inner products."""
    aa, ay, yy = dot(a, a), dot(a, y), dot(y, y)
    bb = float(np.sum((b*b) * (envelope*envelope)))
    ab, by = float(np.sum(a*b*envelope)), float(np.sum(y*b*envelope))
    if min(bb, yy) < len(y) * 1e-12:
        return dict(measurable=False, reason='silent BGM or movie')
    if aa < len(y) * 1e-12:
        # A pause in the voice is normal during the fades.
        aa, ay, ab = 1., 0., 0.
        voice_present = False
    else:
        voice_present = True
    gram = np.array([[aa, ab], [ab, bb]])
    cross = np.array([ay, by])
    if ab*ab >= .99 * aa*bb:
        return dict(measurable=False, reason='sources too similar')
    gains = np.linalg.solve(gram, cross)
    target = TARGET if voice_present else np.array([0., TARGET[1]])
    expected_power = float(target @ gram @ target)
    expected_cross = float(target @ cross)
    residual = max(yy + expected_power - 2*expected_cross, 1e-20)

    def track(i):
        j = 1 - i
        unique = gram[i, i] - ab*ab / gram[j, j]
        remaining = yy - cross[j]**2 / gram[j, j]
        overlap = cross[i] - ab * cross[j] / gram[j, j]
        partial = float(np.clip(overlap / math.sqrt(max(unique * remaining, 1e-30)), -1., 1.))
        return dict(gain=float(gains[i]), gain_db=db(gains[i]), partial_correlation=partial)

    return dict(measurable=True, voice=track(0) if voice_present else None, bgm=track(1),
                mix_correlation=expected_cross / math.sqrt(yy * expected_power),
                expected_error_power=residual, snr_db=10 * math.log10(expected_power / residual))


def fade_track_passes(music):
    return (abs(music['gain_db'] + 12) <= LIMITS['fade_gain_error_db']
            and music['partial_correlation'] >= LIMITS['fade_partial_correlation'])


def fade_report(movie, refs, delays, incoming):
    first = max(0, *delays)
    last = min(len(movie), *(len(x) + d for x, d in zip(refs, delays)))
    start, stop = (first, FADE) if incoming else (N-FADE, last)
    section = slice(start, stop)
    a, b = [shifted(x, section, d) for x, d in zip(refs, delays)]
    y = movie[section]
    if len(y) < FADE * .80:
        return dict(passed=False, reason='insufficient overlap at fade')
    # Equal-power in/out as used by studio_transitions.transition_volume_expression.
    position = np.arange(start, stop)[:, None] - delays[1]
    u = np.clip((position if incoming else N-position) / FADE, 0., 1.)
    curve = np.sin(np.pi * .5 * u)
    faded = measure(y, a, b, curve)
    flat = measure(y, a, b)
    if not faded['measurable'] or not flat['measurable']:
        return dict(passed=False, reason='fade not measurable', faded=faded, flat=flat)
    improvement = 10 * math.log10(flat['expected_error_power'] / faded['expected_error_power'])
    windows = []
    for left in range(0 if incoming else N-FADE, FADE if incoming else N, FADE//3):
        span = slice(max(0, left-start), max(0, left+FADE//3-start))
        raw = measure(y[span], a[span], b[span])
        expected = measure(y[span], a[span], b[span], curve[span])
        windows.append(dict(start_ms=left*1000/RATE, frames=len(y[span]),
                            apparent_bgm_db=raw['bgm']['gain_db'] if raw['measurable'] else None,
                            compensated_bgm_db=expected['bgm']['gain_db'] if expected['measurable'] else None))
    music = faded['bgm']
    passed = fade_track_passes(music) and improvement >= LIMITS['fade_improvement_db']
    return dict(passed=passed, equal_power=faded, flat_error_power=flat['expected_error_power'],
                improvement_db=improvement, windows=windows)


def verify(paths):
    return verify_decoded([decode(path) for path in paths])


def verify_decoded(decoded):
    """Run the same thresholds on a movie or on uncompressed Studio output."""
    movie, *refs = [item[0] for item in decoded]
    delays = find_delays(movie, refs)
    body = measure(movie[BODY], *(shifted(x, BODY, d) for x, d in zip(refs, delays)))
    delay_ms = [d * 1000 / RATE for d in delays]
    fade_in = fade_report(movie, refs, delays, True)
    fade_out = fade_report(movie, refs, delays, False)
    checks = dict(delay=max(map(abs, delay_ms)) <= LIMITS['delay_ms'],
                  relative_delay=abs(delay_ms[0] - delay_ms[1]) <= LIMITS['relative_delay_ms'],
                  fade_in=fade_in['passed'], fade_out=fade_out['passed'],
                  mix=body.get('mix_correlation', 0.) >= LIMITS['mix_correlation'])
    for key, target in (('voice', 0.), ('bgm', -12.)):
        row = body.get(key) or {}
        checks[key + '_gain'] = abs(row.get('gain_db', -240.) - target) <= LIMITS['gain_error_db']
        checks[key + '_correlation'] = row.get('partial_correlation', 0.) >= LIMITS['partial_correlation']
    return dict(passed=all(checks.values()), checks=checks, body=body,
                decoded_frames=dict(zip(('movie', 'voice', 'bgm'), [item[1] for item in decoded])),
                delay_samples=dict(zip(('voice', 'bgm'), delays)), delay_ms=dict(zip(('voice', 'bgm'), delay_ms)),
                fade_in=fade_in, fade_out=fade_out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('movie', 'voice', 'bgm', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    paths = [p.resolve() for p in (args.movie, args.voice, args.bgm)]
    if args.output.suffix.lower() != '.json' or args.output.resolve() in paths or args.output.exists():
        parser.error('choose a new JSON report path distinct from the three inputs')
    report = dict(files=[p.name for p in paths], sample_rate=RATE, channels=2, limits=LIMITS,
                  expected=dict(seconds=8, voice_db=0, bgm_db=-12, bgm_equal_power_fade_ms=300),
                  body_ms=[BODY.start * 1000/RATE, BODY.stop * 1000/RATE], search_ms=250)
    try:
        report.update(verify(paths))
    except (OSError, subprocess.TimeoutExpired, ValueError, np.linalg.LinAlgError) as exc:
        report.update(passed=False, error=str(exc))
    text = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
    with args.output.open('x', encoding='utf8') as stream:
        stream.write(text + '\n')
    print(text)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
