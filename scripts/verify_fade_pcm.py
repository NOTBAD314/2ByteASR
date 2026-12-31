"""Diagnose the S6 eight-second mix under scripts/unified_sandbox.py.

Arguments are the existing film.mp4 and a NEW JSON path. Recreate only the
two approved trims via unified_sample.make. No playback device, video export
or saved audio. The original AAC gate and PCM diagnosis are separate results.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace

import numpy as np

from scripts import verify_unified_mix as mix


TOOLS = Path(__file__).resolve().parents[3] / 'tools/ffmpeg/bin'
FFMPEG = TOOLS / 'ffmpeg.exe'
# The S6 contract is independent of the filter graph and the legacy fit.
RATE, N, EDGE = 48_000, 384_000, 14_400
GAIN = 10 ** (-12 / 20)
# Absolute full-scale tolerance for a few float32 operations. No alignment,
# per-channel rescaling or gain compensation before sample comparison.
PCM_LIMIT = 4 * float(np.finfo(np.float32).eps)


def envelope():
    curve = np.ones((N, 1))
    angle = np.arange(EDGE) * (math.pi / (2 * EDGE))
    curve[:EDGE, 0] = np.sin(angle)
    curve[-EDGE:, 0] = np.cos(angle)
    return curve


def compare(actual, reference, boundaries):
    if actual.shape != reference.shape or not np.isfinite(actual).all():
        raise ValueError(f'Invalid PCM, got {actual.shape}, expected {reference.shape}')
    error = np.abs(actual - reference)
    peak = float(error.max())
    return dict(passed=peak <= PCM_LIMIT, frames=len(actual), peak_error=peak,
                per_channel_peak=error.max(axis=0).tolist(),
                seam_peak={str(i): float(error[max(0, i-1):i+1].max()) for i in boundaries})


def energy_identity(observed, expected, flat):
    """For E=observed-expected, D=expected-flat, the old ratio is ||E+D||²/||E||²."""
    e = observed - expected
    d = expected - flat
    ee, dd, ed = mix.dot(e, e), mix.dot(d, d), mix.dot(e, d)
    if min(ee, dd) <= 0:
        raise ValueError('No encoding residual or no audible difference between hypotheses')
    return dict(residual_energy=ee, fade_change_energy=dd, twice_cross_term=2*ed,
                flat_error_energy=ee + dd + 2*ed,
                improvement_db=10 * math.log10((ee + dd + 2*ed) / ee),
                required_extra_energy=ee * (10 ** (mix.LIMITS['fade_improvement_db']/10) - 1),
                measured_extra_energy=dd + 2*ed)


def run(command, data=None):
    return subprocess.run(command, input=data, capture_output=True, check=True, timeout=30).stdout


def packet_clock(path):
    info = json.loads(run([TOOLS / 'ffprobe.exe', '-v', 'error', '-select_streams', 'a:0',
                           '-read_intervals', '%+8.125', '-show_streams', '-show_packets',
                           '-of', 'json', path]))
    stream, = info['streams']
    packets = info['packets']
    first = packets[0]
    skip = sum(row.get('skip_samples', 0) for row in first.get('side_data_list', []))
    end = packets[-1]['pts'] + packets[-1]['duration']
    contiguous = all(a['pts'] + a['duration'] == b['pts'] for a, b in zip(packets, packets[1:]))
    passed = (stream['codec_name'] == 'aac' and stream['time_base'] == f'1/{RATE}'
              and int(stream['sample_rate']) == RATE and stream['channels'] == 2
              and stream['start_pts'] == first['pts'] + skip == 0
              and stream['duration_ts'] == end == N and contiguous)
    return dict(passed=passed, packets=len(packets), contiguous=contiguous, time_base=stream['time_base'],
                first_pts=first['pts'], skip_samples=skip, effective_start=first['pts']+skip, end=end)


def compare_aac(movie, pcm):
    # Remux both streams to ADTS with the same executable. Compare all bytes,
    # including encoder priming. A different encoder build must fail closed.
    base = [FFMPEG, '-nostdin', '-v', 'error']
    out = ['-f', 'adts', 'pipe:1']
    film = run([*base, '-i', movie, '-map', '0:a:0', '-vn', '-t', '8.125', '-c:a', 'copy', *out])
    control = run([*base, '-f', 'f32le', '-ar', str(RATE), '-ac', '2', '-i', 'pipe:0',
                   '-c:a', 'aac', '-b:a', '192k', *out], pcm.astype('<f4').tobytes())
    return dict(passed=bool(film) and film == control, bytes=len(film),
                film_sha256=hashlib.sha256(film).hexdigest(),
                control_sha256=hashlib.sha256(control).hexdigest())


def render(layers, *, preview_ms=None):
    from twobyteasr.exports.audio_export import compile_audio_mix
    from twobyteasr.playback.audio_graph import preview_audio_layers
    from twobyteasr.playback.audio_engine import build_audio_mix_command

    if preview_ms is None:
        job = SimpleNamespace(start_seconds=0., duration_seconds=8.)
        args, filters, label = compile_audio_mix(FFMPEG, job, layers, input_offset=0)
        command = [FFMPEG, '-nostdin', '-v', 'error', *args, '-filter_complex_threads', '1',
                   '-filter_complex', ';'.join(filters), '-map', label, '-vn', '-f', 'f32le', 'pipe:1']
    else:
        active = preview_audio_layers(dict(segments=layers), preview_ms)
        command = build_audio_mix_command(FFMPEG, active, pcm_format='f32le')
    pcm = np.frombuffer(run(command), '<f4').reshape(-1, 2)
    return pcm, command[command.index('-filter_complex') + 1]


def check_splices(layers, voice, bgm, curve):
    # Probe the compilers independently of the UI. Trim and move the source
    # under a project-time envelope, then cut inside both ramps. The voice
    # overlaps all three pieces. Check preview restarts on the isolated lane.
    original, bg = layers
    edges = (75, 150, 7850, 7925)
    pieces = [dict(bg, timeline_in_ms=start, timeline_out_ms=end,
                   source_in_ms=start-50, source_out_ms=end-50)
              for start, end in zip(edges, edges[1:])]
    boundaries = [ms * RATE // 1000 for ms in edges]
    first, last = boundaries[0], boundaries[-1]
    offset = RATE * 50 // 1000
    expected = np.zeros_like(bgm)
    expected[first:last] = bgm[first-offset:last-offset] * curve[first:last] * GAIN
    exported, _ = render([original, *pieces])
    preview = np.concatenate([render(pieces, preview_ms=ms)[0] for ms in edges[:-1]])
    return dict(overlap_export=compare(exported, voice + expected, boundaries),
                trimmed_bgm_preview=compare(preview, expected[first:last], [i-first for i in boundaries]))


def diagnose(movie, folder):
    from scripts.unified_sample import make
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.playback.audio_graph import capture_audio_graph

    project = load_project(make(folder), apply_annotations=False)
    layers = capture_audio_graph(project)['segments']
    paths = [movie, folder/'voice.mp4', folder/'bg.wav']
    if [Path(row['source_path']).resolve() for row in layers] != paths[1:]:
        raise ValueError('Expected the two local S6 trims in voice / BGM order')
    decoded = [mix.decode(path) for path in paths]
    if any(length != N for _, length in decoded):
        raise ValueError('S6 sample count changed')
    film, voice, bgm = (item[0] for item in decoded)
    curve = envelope()
    expected = voice + bgm * curve * GAIN
    flat = voice + bgm * GAIN
    legacy = mix.verify_decoded(decoded)
    proof = {}
    for name, span in [('fade_in', slice(0, EDGE)), ('fade_out', slice(-EDGE, None))]:
        row = energy_identity(film[span], expected[span], flat[span])
        row['matches_legacy'] = math.isclose(row['improvement_db'], legacy[name]['improvement_db'], abs_tol=1e-7)
        row['aac_gain_and_correlation_passed'] = mix.fade_track_passes(legacy[name]['equal_power']['bgm'])
        proof[name] = row

    exported, export_graph = render(layers)
    preview, preview_graph = render(layers, preview_ms=0)
    boundaries = (0, EDGE, N-EDGE, N)
    checks = dict(export_pcm=compare(exported, expected, boundaries),
                  preview_pcm=compare(preview, expected, boundaries),
                  preview_export=compare(preview, exported.astype(float), boundaries),
                  voice_clock=packet_clock(paths[1]), film_clock=packet_clock(movie),
                  aac_control=compare_aac(movie, exported),
                  **check_splices(layers, voice, bgm, curve))
    for name, data in [('export', exported), ('preview', preview)]:
        checks[name + '_legacy_thresholds'] = mix.verify_decoded([(data.astype(float), len(data)), *decoded[1:]])
    verified = (all(row['passed'] for row in checks.values())
                and all(row['matches_legacy'] and row['aac_gain_and_correlation_passed'] for row in proof.values())
                and all(delay == 0 for delay in legacy['delay_samples'].values())
                and all(ok for key, ok in legacy['checks'].items() if key not in proof))
    return dict(pcm_and_aac_control_passed=verified, original_movie_gate_passed=legacy['passed'],
                movie=movie.name, sample_rate=RATE, frames=N, pcm_limit=PCM_LIMIT, limits=mix.LIMITS,
                ffmpeg=run([FFMPEG, '-version']).decode('utf8', 'replace').splitlines()[0],
                export_graph=export_graph, preview_graph=preview_graph,
                legacy_movie=legacy, energy_identity=proof, checks=checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('movie', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if not args.movie.is_file() or args.output.suffix.lower() != '.json' or args.output.exists():
        parser.error('Provide an existing film and a new JSON report path')
    with tempfile.TemporaryDirectory(dir=os.environ['TWOBYTE_UNIFIED_HOME']) as temp:
        result = diagnose(args.movie.resolve(), Path(temp) / 'sample')
    with args.output.open('x', encoding='utf8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print('Original movie gate:', result['original_movie_gate_passed'])
    print('PCM and AAC control:', result['pcm_and_aac_control_passed'])
    return 0 if result['pcm_and_aac_control_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
