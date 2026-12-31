"""Read-only measurements of the audible project. Only summaries survive a scan."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np

from ..exports.audio_export import compile_audio_mix
from ..media.vocal_studio_bridge import digest, media_tool
from ..playback.audio_ducking import window_power
from ..projects.speaker_names import transcript_speaker_names
from ..timeline.audio_keyframes import GainCurve, track_curve
from ..timeline.studio_edit_sequence import projected_cues
from ..timeline.studio_track_gain import audio_track_locked
from .live_audio_meter import K_FILTER, RATE, decibels, freeze_mix, loudness

HOP = 20
FRAMES = RATE * HOP // 1000
CHUNK_MS = 12000
CONTEXT_MS = 160  # warm the K-weighting stages and interpolate on both sides of the join


@dataclass(frozen=True)
class Snapshot:
    identity: str
    duration: int
    layers: tuple[dict, ...]
    files: dict
    labels: dict[str, str]
    protected: dict[str, str]
    speech: tuple[tuple[int, int, str], ...]
    cuts: tuple[tuple[str, int], ...]


def _files(paths):
    identities = {}
    for name in sorted(set(paths)):
        path = Path(name).resolve()
        stat = path.stat()
        identities[name] = str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino
    return identities


def _cuts(layers):
    """Ignore artificial partitions when another lane enters, and existing transitions."""
    ends, starts = defaultdict(list), defaultdict(list)
    for row in layers:
        lane = row['audio_track_id']
        starts[lane, row['timeline_in_ms']].append(row)
        ends[lane, row['timeline_out_ms']].append(row)
    for lane, t in sorted(starts.keys() & ends.keys()):
        pair = ends[lane, t] + starts[lane, t]
        if len(pair) != 2 or pair[0]['audio_clip_id'] == pair[1]['audio_clip_id']:
            continue
        if any(e['role'] != 'track_gain' and e['start_ms'] <= t <= e['end_ms']
               for row in pair for e in row['audio_envelopes']):
            continue
        yield lane, int(t)
    # A dialogue edit can switch from one microphone or video lane to another.
    # Tracks continuing through that time are not part of this cross-lane cut.
    leaving, entering = defaultdict(set), defaultdict(set)
    for index, opposite, edges in ((ends, starts, leaving), (starts, ends, entering)):
        for lane, t in index.keys() - opposite.keys():
            rows = index[lane, t]
            if not any(e['role'] != 'track_gain' and e['start_ms'] <= t <= e['end_ms']
                       for row in rows for e in row['audio_envelopes']):
                edges[t].add(lane)
    for t in sorted(leaving.keys() & entering.keys()):
        for lane in sorted(leaving[t] | entering[t]):
            yield lane, int(t)


def freeze(project):
    try:
        duration, rows = freeze_mix(project)
    except ValueError:
        missing = {asset.asset_id for asset in project.media_pool if asset.offline}
        if any(clip.asset_id in missing and clip.enabled
               for track in (*project.video_tracks, *project.audio_tracks)
               if track.enabled and not track.muted for clip in track.clips):
            raise ValueError('存在失联素材，请重新链接后再检查') from None
        raise
    lanes = {r['audio_track_id'] for r in rows}
    names = transcript_speaker_names(project)
    speech = tuple(sorted((int(c.start_ms), int(c.end_ms), names.get(c.speaker_id, c.speaker_id))
                          for c in projected_cues(project) if c.speaker_id and c.end_ms > c.start_ms))
    labels = {t.id: t.name or t.id for t in project.audio_tracks if t.id in lanes}
    protected = {}
    for lane in sorted(lanes):
        if lane not in labels:
            labels[lane] = lane
            protected[lane] = '没有独立音轨'
        elif audio_track_locked(project, lane):
            protected[lane] = '已锁定'
        elif track_curve(project, lane, 'duck').points:
            protected[lane] = '已有自动包络'
    files = _files(row['source_path'] for row in rows)
    stamp = digest((id(project), project.project_id, duration, rows, files, labels, protected, speech))
    return Snapshot(stamp, round(duration * 1000), tuple(rows), files, labels, protected, speech, tuple(sorted(_cuts(rows))))


@dataclass(frozen=True)
class Features:
    power: np.ndarray
    left: np.ndarray
    right: np.ndarray
    mono: np.ndarray
    peak: np.ndarray
    rail: np.ndarray
    step: np.ndarray
    tp: np.ndarray | None = None
    weighted: np.ndarray | None = None
    impulse: np.ndarray | None = None

    def section(self, cut):
        return Features(*(v[cut] if v is not None else None for v in vars(self).values()))


@dataclass(frozen=True)
class Measurement:
    snapshot: Snapshot
    mix: Features
    tracks: dict[str, Features]
    integrated: float | None
    true_peak: float | None
    keys: dict[int, str]
    updated: tuple[tuple[int, int], ...]


def _filter(pcm, filters, multiple=1):
    """Meter already-rendered float samples using the shipped libavfilter, no player."""
    import av
    graph = av.filter.Graph()
    graph.threads = 1
    clock = Fraction(1, RATE)
    source = graph.add_abuffer(sample_rate=RATE, format='flt', layout='stereo', time_base=clock)
    chain = [graph.add(*text.split('=', 1)) for text in filters.split(',')]
    graph.link_nodes(source, *chain, graph.add('aformat', 'sample_fmts=flt'), graph.add('abuffersink'))
    graph.configure()
    frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm, dtype='<f4').reshape(1, -1),
                                       format='flt', layout='stereo')
    frame.pts, frame.sample_rate, frame.time_base = 0, RATE, clock
    graph.push(frame)
    graph.push(None)
    parts = []
    while True:
        try:
            parts.append(graph.pull().to_ndarray().reshape(-1, 2))
        except av.error.EOFError:
            break
    result = np.concatenate(parts)
    if len(result) != multiple * len(pcm) or not np.isfinite(result).all():
        raise ValueError('音量测量返回的样本不完整')
    return result


def summarize(pcm, start, stop, *, bus=False):
    if (pcm.ndim != 2 or pcm.shape[1] != 2 or pcm.dtype.kind != 'f'
            or not 0 <= start < stop <= len(pcm) or not np.isfinite(pcm).all()):
        raise ValueError('需要完整、有限的双声道浮点样本')
    data = pcm[start:stop]
    offsets = np.arange(0, len(data), FRAMES)
    high = np.abs(data)
    peak = np.maximum.reduceat(high.max(axis=1), offsets)
    # A single near-full sample is a peak, not proof of a clipped waveform.
    padded = np.pad(pcm[max(0, start-2):stop], ((max(0, 2-start), 0), (0, 0)))
    saturated = np.abs(padded) >= .9999
    plateau = saturated[:-2] & saturated[1:-1] & saturated[2:]
    rail = np.logical_or.reduceat(plateau.any(axis=1), offsets) | (peak > 1.)
    differences = padded[2:] - padded[1:-1]
    if start == 0:
        differences[0] = 0.  # There is no measured sample before the file begins.
    step = np.maximum.reduceat(np.abs(differences).max(axis=1), offsets)
    tp = weighted = impulse = None
    if bus:
        # A click on top of a loud bed has a low amplitude crest factor. Its
        # derivative still stands out against the other slopes in the window.
        impulse = (step > .55) & (step*step > 100*window_power(differences, FRAMES))
        filtered = _filter(pcm, K_FILTER)[start:stop]
        weighted = 2 * window_power(filtered, FRAMES)
        # Four times the delivery rate, with the original sample peaks as lower bounds.
        up = _filter(pcm, 'aresample=192000', 4)[start*4:stop*4]
        tp = np.maximum(peak, np.maximum.reduceat(np.abs(up).max(axis=1), offsets*4))
    left, right = (window_power(channel, FRAMES) for channel in data.T)
    return Features((left+right)*.5, left, right, window_power(data.mean(axis=1), FRAMES),
                    peak, rail, step, tp, weighted, impulse)


def integrated(weighted):
    """400 ms windows, 100 ms hop. Re-gate all cached energies after any edit."""
    if len(weighted) < 20:
        return None
    groups = np.lib.stride_tricks.sliding_window_view(weighted, 20)[::5]
    energy = np.mean(groups, axis=1, dtype=np.float64)
    above = energy[energy >= 10**((-70+.691)/10)]
    if not len(above):
        return None
    return loudness(float(above[above >= above.mean() * .1].mean()))


def render(layers, start, end, work, control, name, *, audition=False):
    """Use the real mix compiler, including master, gain envelopes, edits and clock offsets."""
    control.check()
    ffmpeg = media_tool('ffmpeg')
    from ..exports.command_budget import fitted_command, graph_in_file
    from ..exports.audio_delivery import run_audio_process
    target = work / (name + ('.wav' if audition else '.f32'))
    job = SimpleNamespace(start_seconds=start/1000, duration_seconds=(end-start)/1000,
                          output_path=str(target), settings=SimpleNamespace(audio_channels=2))
    mix = dict(sample_rate=RATE, channels=2, audio_only=True, audio_verified=True)

    def build(rows):
        inputs, filters, label = compile_audio_mix(ffmpeg, job, rows, input_offset=0, **mix)
        if not label:
            label = '[silence]'
            filters = [f'anullsrc=r={RATE}:cl=stereo,atrim=duration={job.duration_seconds:.6f}{label}']
        encoding = ['-c:a', 'pcm_s24le', '-rf64', 'auto'] if audition else ['-f', 'f32le']
        return [ffmpeg, '-nostdin', '-v', 'error', '-xerror', *inputs, '-filter_complex_threads', '1',
                '-filter_complex', ';'.join(filters), '-map', label, '-ar', str(RATE), '-ac', '2',
                *encoding, '-progress', 'pipe:1', str(target)]

    # This is a single FFmpeg render, not a stem model process tree. On
    # cancellation use the audio exporter's owned handle and wait for its
    # termination before the temporary directory can be released.
    with fitted_command(ffmpeg, job, build, layers, cancelled=control.check, **mix) as command:
        run_audio_process(graph_in_file(command, work), cancelled=control.check, duration=job.duration_seconds)
    expected = (end-start) * (RATE//1000)
    if audition:
        from ..media.vocal_studio_bridge import pcm_geometry
        if pcm_geometry(target) != (RATE, 2, 24, expected):
            raise ValueError('试听长度与工程不一致')
        return target
    if target.stat().st_size != expected * 8:
        raise ValueError('轨道长度与工程不一致，未使用不完整的分析')
    return np.fromfile(target, '<f4').reshape(-1, 2)


def _chunks(snapshot):
    """Index intersecting rows once. Keep only the automation influencing each block."""
    buckets = defaultdict(list)
    curves = {}
    for layer in snapshot.layers:
        lo, hi = layer['timeline_in_ms'], layer['timeline_out_ms']
        first = max(0, (lo-CONTEXT_MS)//CHUNK_MS)
        for i in range(first, (hi+CONTEXT_MS-1)//CHUNK_MS+1):
            buckets[i].append(layer)
    for i, start in enumerate(range(0, snapshot.duration, CHUNK_MS)):
        end = min(snapshot.duration, start+CHUNK_MS)
        a, b = max(0, start-CONTEXT_MS), min(snapshot.duration, end+CONTEXT_MS)
        local = []
        for row in buckets[i]:
            envelopes = []
            for env in row['audio_envelopes']:
                if env['role'] != 'track_gain':
                    envelopes.append(env)
                    continue
                key = id(env)
                if key not in curves:
                    curves[key] = GainCurve.from_rows(env['points'])
                window = curves[key].window(a, b)
                if any(point.db for point in window.points):
                    envelopes.append(dict(role='track_gain', points=window.rows()))
            # The routing graph also splits a continuous voice where a distant bed
            # enters/exits. Hash only the time mapping that reaches this window.
            lo, hi = max(a, row['timeline_in_ms']), min(b, row['timeline_out_ms'])
            rate = row['playback_rate']
            offset = row['source_in_ms'] + (lo-row['timeline_in_ms'])*rate
            local.append(dict(row, timeline_in_ms=lo, timeline_out_ms=hi,
                              source_in_ms=float(offset), source_out_ms=float(offset + (hi-lo)*rate),
                              audio_envelopes=envelopes))
        sources = {r['source_path']: snapshot.files[r['source_path']] for r in buckets[i]}
        yield start, end, a, b, buckets[i], digest((start, end, a, b, local, sources))


def _empty(count, bus=False):
    def zeros():
        return np.zeros(count, dtype=np.float32)
    return Features(zeros(), zeros(), zeros(), zeros(), zeros(), np.zeros(count, dtype=bool),
                    zeros(), zeros() if bus else None, zeros() if bus else None,
                    np.zeros(count, dtype=bool) if bus else None)


def _store(target, index, part):
    for name, values in vars(part).items():
        if values is not None and getattr(target, name) is not None:
            getattr(target, name)[index] = values


def measure(snapshot, control, root, previous=None):
    """A cancelled/failed scan cannot replace any part of the previous good result."""
    control.check()
    if _files(snapshot.files) != snapshot.files:
        raise ValueError('素材已更改，请重新检查')
    if (previous is not None and previous.snapshot.identity == snapshot.identity
            and tuple(previous.keys) == tuple(range(0, snapshot.duration, CHUNK_MS))):
        return replace(previous, snapshot=snapshot, updated=())
    root = Path(root)
    root.mkdir(exist_ok=True, parents=True)
    count = (snapshot.duration + HOP-1)//HOP
    mix = _empty(count, bus=True)
    tracks = {lane: _empty(count) for lane in snapshot.labels}
    updated, keys = [], {}
    for start, end, a, b, rows, signature in _chunks(snapshot):
        control.check()
        lanes = defaultdict(list)
        for row in rows:
            lanes[row['audio_track_id']].append(row)
        keys[start] = signature
        cut = slice(start//HOP, (end+HOP-1)//HOP)
        reuse = previous is not None and previous.keys.get(start) == signature
        action = '沿用' if reuse else '检查'
        control.progress(int(99*start/snapshot.duration), f'{action} {start/1000:g}–{end/1000:g} 秒')
        if reuse:
            _store(mix, cut, previous.mix.section(cut))
            for lane in lanes:
                _store(tracks[lane], cut, previous.tracks[lane].section(cut))
            continue
        updated.append((start, end))
        if not lanes:
            continue
        first, stop = (start-a)*(RATE//1000), (end-a)*(RATE//1000)
        with TemporaryDirectory(prefix='mix-', dir=root) as temp:
            # FFmpeg negotiates the layout across *all* inputs. A mono lead and
            # a stereo bed need not sum like two independently rendered stems.
            total = render(rows, a, b, Path(temp), control, 'bus')
            _store(mix, cut, summarize(total, first, stop, bus=True))
            for k, (lane, layers) in enumerate(lanes.items()):
                control.check()
                if len(lanes) == 1:
                    _store(tracks[lane], cut, mix.section(cut))
                else:
                    pcm = render(layers, a, b, Path(temp), control, f'lane{k}')
                    _store(tracks[lane], cut, summarize(pcm, first, stop))
                    del pcm
        del total
    control.check()
    if _files(snapshot.files) != snapshot.files:
        raise ValueError('分析时素材已更改，请重新检查')
    peak = float(mix.tp.max())
    return Measurement(snapshot, mix, tracks, integrated(mix.weighted[:snapshot.duration//HOP]),
                       decibels(peak) if peak else None, keys, tuple(updated))
