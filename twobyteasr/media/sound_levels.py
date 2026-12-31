"""How loud things are, read with one ruler: the loudest tenth of a second, K-weighted (2026-12-22).

Sound effects are levelled against the spoken lines, so both are read the same way: decoded with FFmpeg to
48 kHz stereo, weighted with the filter of the Studio's loudness strip (``playback.pcm_meter``), then the
loudest 0.1 s. A stereo 1 kHz tone at -20 dBFS reads -20.0.

What the lines sound like comes from the graph that preview and export play (``playback.audio_graph``): the
recording's clips, their volumes and the volume keyframes at the time of each caption. Game sound that is mixed
into the recording is part of the number.

``heard`` reads the project and is quick; everything else decodes and belongs in a worker. No Qt here.
"""
from __future__ import annotations

import math
import subprocess
import threading
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np

RATE = 48_000
HOP = 240                       # 5 ms: how finely the 0.1 s window moves
HOP_S = HOP / RATE
WINDOW = 20                     # hops in the 0.1 s of the ruler
MOMENT = 2                      # hops in the 10 ms that say when the loudest moment is
MOST_LINES = 40                 # lines measured for the median, spread evenly
LOUD_DB = 6.                    # a line this far above the median is a shout
SILENT_DB = -50.                # a line that never gets louder than this is not heard as speech
_HISTORY = 16_384               # samples the filter still remembers (its response is below 1e-30 by then)
_BLOCK = 262_144 - _HISTORY     # a whole number of hops, so each FFT is a power of two
_PREROLL_S = .2                 # decoded before a start in the middle of a file, for the filter and the decoder
_NEAR_MS = 5_000                # stretches closer than this are decoded in one go


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError('已取消测量声音')


def decibels(power) -> float:
    """K-weighted mean square (both channels added) as loudness in dB; silence is ``-inf``."""
    return -.691 + 10 * math.log10(power) if power > 1e-12 else -math.inf


@lru_cache(maxsize=1)
def _response():
    """The K-weighting filter on the frequencies of one block."""
    from ..playback.pcm_meter import k_weighting_coefficients
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(_HISTORY + _BLOCK))
    result = np.ones_like(z)
    for b, a in k_weighting_coefficients(RATE):
        result *= (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
    return result[:, None]


def _energies(path, start_s, length_s, *, ffmpeg, stream=0, cancelled=None, timeout=1800):
    """K-weighted mean square of every 5 ms of a stretch of ``path``. A stream that begins later than the file
    is silent until then, as on the timeline."""
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    _check(cancelled)
    lead = min(_PREROLL_S, start_s)
    command = [str(ffmpeg), '-v', 'error', '-nostdin', '-ss', f'{start_s - lead:.6f}']
    if length_s is not None:
        command += ['-t', f'{length_s + lead:.6f}']
    command += ['-i', str(path), '-map', f'0:a:{int(stream)}', '-vn', '-sn', '-dn',
                '-af', f'aresample={RATE}:async=1:first_pts=0', '-ac', '2', '-f', 'f32le', 'pipe:1']
    proc = popen_hidden_subprocess(command, purpose='measure loudness', stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    watchdog = threading.Timer(timeout, stop_process_tree, (proc,))
    watchdog.daemon = True
    watchdog.start()
    history, found = np.zeros((_HISTORY, 2)), []
    try:
        while True:
            data = proc.stdout.read(_BLOCK * 8)
            _check(cancelled)
            pcm = np.frombuffer(data[:len(data) // 8 * 8], dtype='<f4').reshape(-1, 2).astype(np.float64)
            if not len(pcm):
                break
            block = np.concatenate((history, pcm))
            history = block[-_HISTORY:]
            size = _HISTORY + _BLOCK
            weighted = np.fft.irfft(np.fft.rfft(block, size, axis=0) * _response(), size, axis=0)
            squares = (weighted[_HISTORY:_HISTORY + len(pcm)] ** 2).sum(axis=1)
            squares = np.pad(squares, (0, -len(squares) % HOP))
            found.append(squares.reshape(-1, HOP).mean(axis=1))
        failed = proc.wait(timeout=30)
    finally:
        watchdog.cancel()
        proc.stdout.close()
        if proc.poll() is None:
            stop_process_tree(proc)
    if failed and not found:
        raise ValueError(f'读不出这个文件的声音：{path}')
    energies = np.concatenate(found) if found else np.zeros(0)
    return energies[round(lead / HOP_S):]


def _sliding(energies, hops):
    """Mean of every run of ``hops`` hops; a shorter stretch counts as followed by silence."""
    if len(energies) < hops:
        energies = np.pad(energies, (0, hops - len(energies)))
    total = np.concatenate(([0.], np.cumsum(energies)))
    return np.maximum(0., (total[hops:] - total[:-hops]) / hops)


def _first_peak(values):
    """Where the largest value is; the first of equals, so that a steady tone has one answer."""
    return int(np.argmax(values >= values.max() * .999))


def _loudest_of(energies):
    windows = _sliding(energies, WINDOW)
    at = _first_peak(windows)
    moment = _first_peak(_sliding(energies[at:at + WINDOW], MOMENT))
    return decibels(windows[at]), (at + moment + MOMENT / 2) * HOP_S


def loudest(path, start_s=0., length_s=None, *, ffmpeg, cancelled=None) -> tuple:
    """``(dB, seconds)``: how loud the loudest 0.1 s of a file (or of a stretch of it) is, and the moment in the
    file when it is loudest (its loudest 10 ms). Silence is ``-inf``."""
    level, moment = _loudest_of(_energies(path, float(start_s), length_s, ffmpeg=ffmpeg, cancelled=cancelled))
    return level, float(start_s) + moment


def whole(path, start_s=0., length_s=None, *, ffmpeg, cancelled=None) -> float:
    """How loud a stretch is from end to end, for music: 0.4 s blocks, quiet passages left out (BS.1770 gates)."""
    blocks = _sliding(_energies(path, float(start_s), length_s, ffmpeg=ffmpeg, cancelled=cancelled), 80)[::20]
    for gate in (lambda _loud: -70., lambda loud: decibels(loud.mean()) - 10.):
        blocks = blocks[blocks > 10 ** ((gate(blocks) + .691) / 10)] if len(blocks) else blocks
    return decibels(blocks.mean()) if len(blocks) else -math.inf


# ---------------------------------------------------------------- the spoken lines

@dataclass(frozen=True)
class Part:
    """A stretch of a file that is heard during a line."""
    path: str
    stream: int
    source_in_ms: int
    source_out_ms: int
    start_ms: int
    end_ms: int
    rate: float
    gain_db: float
    curves: tuple               # rows of the lane's volume keyframes
    lane: str                   # the audio track it is on


@dataclass(frozen=True)
class Line:
    cue_id: str
    start_ms: int
    end_ms: int
    parts: tuple


def _clips_of_the_ai(project) -> set:
    """Ids of the clips the AI placed: a replay of the recording is a picture, not where the line is spoken."""
    from ..timeline import edit_ledger
    made = {str(row['id']) for row in edit_ledger.read(project)['objects'].values()}
    return made | {clip.id for clip_id in made for _track, clip in edit_ledger.family(project, clip_id)}


def _recording(project):
    """Where the recording plays, as segments of the audio graph: the recognised media, the main video track,
    and tracks of separated voices that stand in for them."""
    from ..playback.playback_plan import playback_plan
    from ..projects.studio_project import _primary_media_asset
    from ..timeline.studio_media_pool import primary_video_track_id
    asset, main = _primary_media_asset(project), primary_video_track_id(project)
    stems = {lane for row in project.studio_state.get('audio_stem_replacements', ()) for lane in row['lanes']}
    made = _clips_of_the_ai(project)
    return [row for row in playback_plan(project).audio_graph['segments']
            if row['clip_id'] not in made
            and (asset is not None and row['asset_id'] == asset.asset_id
                 or row['track_id'] == main or row['audio_track_id'] in stems)]


def _joined(parts):
    """Clips of other tracks cut the graph into pieces; pieces that run on are one stretch again."""
    result = []
    for part in sorted(parts, key=lambda item: (item.lane, item.path, item.start_ms)):
        last = result[-1] if result else None
        if last and (last.end_ms, last.source_out_ms) == (part.start_ms, part.source_in_ms) and replace(
                part, start_ms=last.start_ms, source_in_ms=last.source_in_ms, curves=last.curves) == replace(
                last, end_ms=part.end_ms, source_out_ms=part.source_out_ms):
            result[-1] = replace(last, end_ms=part.end_ms, source_out_ms=part.source_out_ms,
                                 curves=tuple(dict.fromkeys(last.curves + part.curves)))
        else:
            result.append(part)
    return tuple(result)


def heard(project) -> tuple:
    """The captions during which the recording is audible, with where to find each in the files. Reads the
    project and decodes nothing; the result holds no reference to the project."""
    segments = sorted(_recording(project), key=lambda row: row['timeline_in_ms'])
    lines, first = [], 0
    longest = max((row['timeline_out_ms'] - row['timeline_in_ms'] for row in segments), default=0)
    for cue in sorted(project.cues, key=lambda item: item.start_ms):
        parts = []
        while first < len(segments) and segments[first]['timeline_in_ms'] + longest <= cue.start_ms:
            first += 1
        for row in segments[first:]:
            if row['timeline_in_ms'] >= cue.end_ms:
                break
            start, end = max(cue.start_ms, row['timeline_in_ms']), min(cue.end_ms, row['timeline_out_ms'])
            if end <= start:
                continue
            rate = float(row['playback_rate'] or 1.)
            curves = tuple(tuple(map(tuple, item['points'])) for item in row['audio_envelopes']
                           if item['role'] == 'track_gain')
            source = row['source_in_ms'] + round((start - row['timeline_in_ms']) * rate)
            parts.append(Part(row['source_path'], int(row['stream_index']), source,
                              source + round((end - start) * rate), int(start), int(end), rate,
                              float(row['gain_db']), curves, row['audio_track_id']))
        if parts:
            lines.append(Line(str(cue.id), int(cue.start_ms), int(cue.end_ms), _joined(parts)))
    return tuple(lines)


def spread(lines, most=MOST_LINES) -> tuple:
    """At most ``most`` of the lines, evenly from the first to the last."""
    if len(lines) <= most:
        return tuple(lines)
    return tuple(lines[round(index)] for index in np.linspace(0, len(lines) - 1, most))


def _stretches(lines):
    """``{(path, stream): [[start ms, end ms], …]}`` in the files, near ones as one."""
    wanted = {}
    for line in lines:
        for part in line.parts:
            wanted.setdefault((part.path, part.stream), []).append((part.source_in_ms, part.source_out_ms))
    for key, spans in wanted.items():
        joined = []
        for start, end in sorted(spans):
            if joined and start <= joined[-1][1] + _NEAR_MS:
                joined[-1][1] = max(joined[-1][1], end)
            else:
                joined.append([start, end])
        wanted[key] = joined
    return wanted


def _played(line, decoded):
    """Energy of every 5 ms of the line as the timeline plays it: volumes and keyframes included."""
    from ..timeline.audio_keyframes import GainCurve
    hop_ms = HOP_S * 1000
    total = np.zeros(max(WINDOW, math.ceil((line.end_ms - line.start_ms) / hop_ms)))
    for part in line.parts:
        start, energies = next((start, energies) for start, end, energies in decoded[part.path, part.stream]
                               if start <= part.source_in_ms and part.source_out_ms <= end)
        first = round((part.start_ms - line.start_ms) / hop_ms)
        count = min(len(total) - first, max(1, round((part.end_ms - part.start_ms) / hop_ms)))
        at = np.round((part.source_in_ms - start) / hop_ms + np.arange(count) * part.rate).astype(int)
        values = np.where(at < len(energies), energies[np.minimum(at, len(energies) - 1)], 0.) if len(energies) else 0.
        gain = np.full(count, part.gain_db)
        for rows in part.curves:
            curve = GainCurve.from_rows(rows)
            gain += [curve.at(part.start_ms + index * hop_ms) for index in range(count)]
        total[first:first + count] += values * 10 ** (gain / 10)
    return total


def measure(lines, *, ffmpeg, cancelled=None, progress=None) -> dict:
    """``{cue id: dB}``: the loudest 0.1 s of each line as it is played now. Files are read once per stretch."""
    wanted, decoded = _stretches(lines), {}
    total, done = sum(len(spans) for spans in wanted.values()), 0
    for (path, stream), spans in wanted.items():
        for start, end in spans:
            energies = _energies(path, start / 1000, (end - start) / 1000, ffmpeg=ffmpeg, stream=stream,
                                 cancelled=cancelled)
            decoded.setdefault((path, stream), []).append((start, end, energies))
            done += 1
            if progress:
                progress(done, total)
    return {line.cue_id: decibels(_sliding(_played(line, decoded), WINDOW).max()) for line in lines}


def summary(levels) -> dict | None:
    """The median of measured lines and the shouts among them; ``None`` when no line is audible."""
    spoken = {cue_id: level for cue_id, level in levels.items() if level > SILENT_DB}
    if not spoken:
        return None
    median = float(np.median(list(spoken.values())))
    return {'level': round(median, 2), 'lines': len(spoken),
            'loud': [{'cue_id': cue_id, 'level': round(level, 2)} for cue_id, level in spoken.items()
                     if level > median + LOUD_DB]}


def speech(project, *, ffmpeg, cancelled=None) -> dict | None:
    """How loud the spoken lines are: ``level`` is the median of at most 40 lines spread over the timeline,
    ``lines`` how many were measured, ``loud`` those more than 6 dB above it. ``None`` without audible lines."""
    return summary(measure(spread(heard(project)), ffmpeg=ffmpeg, cancelled=cancelled))
