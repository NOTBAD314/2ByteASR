"""Ways of turning a plan into a file. One follows the model; the others are real-world habits.

``reference``    pictures chosen by the model from decoded sources, sound cut to the sample.
``filtergraph``  one ``trim``/``setpts``/``fps`` chain per clip joined with ``concat``, the usual
                 shape of an editor's export (written here, not taken from the product).
``seek``         one accurate input seek (``-ss``/``-t``) per clip, then the concat demuxer.
``copy``         stream copy at the requested points, which can only start on key pictures.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from . import identity, probe, sound
from .ff import HIDDEN, ffmpeg, tool
from .synth import Picture, Recipe, Sound, build, encode
from .timebase import mp4_time_base
from .timeline import GAP, SNAP, Plan, Source

FILLER = ('MMMMMMMMMMMMMMMM', 'MMMMMMMMMMM', 'MMMMMM', 'MM')      # caption texts told apart by width


@dataclass(frozen=True)
class Output:
    """How the export is encoded."""
    video: Picture = Picture(codec='libx264', gop=60, b_frames=2)
    audio: Sound | None = Sound('aac')
    container: str = 'mp4'


def video_of(output: Output, plan: Plan) -> Picture:
    return replace(output.video, rate=str(plan.fps), vfr='', start='0')


# ---------------------------------------------------------------- the reference renderer

def render_lists(plan: Plan, sources, rule: str = SNAP):
    """``pictures`` as (source key, frame) or None for black, and the mixed sound as samples."""
    shown = []
    for owner, frame in plan.pictures(sources, rule):
        shown.append(None if frame == GAP else (sources[plan.clips[owner].source].key, frame))
    return shown, mix(plan, sources)


def mix(plan: Plan, sources) -> np.ndarray:
    """The sound the plan describes, evaluated from the definition of each source's noise."""
    out = np.zeros(plan.sample_count())
    for low, high, clip, begin in plan.sound_segments():
        item = sources[clip.source]
        if clip.stream >= len(item.audio):
            continue
        track = item.audio[clip.stream]
        out[low:high] += clip.gain * clip_sound(item, clip.stream, track, begin, high - low, plan.sample_rate, clip.rate)
    return out


def clip_sound(source: Source, stream: int, track, begin: Fraction, count: int, rate: int, speed=Fraction(1)):
    identity_ = sound.stream_key(source.key, stream)
    length = Fraction(track.samples, track.rate)
    if speed == 1:
        return sound.programme(identity_, length, rate, begin - track.start, count)
    # Speed without pitch change has no single right waveform. The reference plays each 20 ms
    # from its exact source position, which is what a time stretcher approximates.
    out, block = np.zeros(count), rate // 50
    for at in range(0, count, block):
        size = min(block, count - at)
        out[at:at + size] = sound.programme(identity_, length, rate,
                                            begin - track.start + Fraction(at, rate) * speed, size)
    return out


def write_lists(path, plan: Plan, pictures, audio, output: Output, *, captions=None, times=None):
    """Encode explicit pictures and samples. ``captions``: caption index (or None) per frame."""
    video = video_of(output, plan)
    base = mp4_time_base(plan.fps)
    times = [Fraction(i) / plan.fps for i in range(len(pictures) + 1)] if times is None else times
    sounds = [] if output.audio is None or audio is None else [(replace(output.audio, rate=plan.sample_rate), audio)]

    def frames():
        for i, item in enumerate(pictures):
            data = identity.black() if item is None else identity.picture(*item)
            if captions and captions[i] is not None:
                data = _caption(data, captions[i])
            yield data
    return encode(path, frames(), times, video, sounds, output.container, base)


def _caption(data: bytes, index: int) -> bytes:
    """A caption drawn as a row of blocks: width names the cue, like ``FILLER``."""
    luma = np.frombuffer(data, np.uint8).copy()
    plane = luma[:identity.WIDTH * identity.HEIGHT].reshape(identity.HEIGHT, identity.WIDTH)
    letters = len(FILLER[index % len(FILLER)])
    left = (identity.WIDTH - letters * 16) // 2
    for i in range(letters):
        plane[156:170, left + i * 16:left + i * 16 + 12] = 235
    return luma.tobytes()


def caption_list(plan: Plan, rule: str = SNAP) -> list:
    out = [None] * plan.frame_count(rule)
    for cue in plan.cues:
        low, high = plan.cue_frames(cue, rule)
        out[low:high] = [cue.index] * (high - low)
    return out


def reference(plan: Plan, sources, path, output: Output = Output(), rule: str = SNAP):
    pictures, audio = render_lists(plan, sources, rule)
    return write_lists(path, plan, pictures, audio, output, captions=caption_list(plan, rule) if plan.cues else None)


# ---------------------------------------------------------------- engines made of FFmpeg's own cutting

def _seconds(value: Fraction) -> str:
    return f'{float(value):.9f}'


def _finish(plan: Plan, output: Output) -> list:
    from .synth import audio_options, muxer, video_options
    video = video_of(output, plan)
    out = ['-c:v', video.codec, *(['-pix_fmt', 'yuv420p'] if video.codec != 'prores_ks' else []), *video_options(video)]
    out += audio_options(0, replace(output.audio, rate=plan.sample_rate)) if output.audio else ['-an']
    return out + ['-map_metadata', '-1', *muxer(output.container, mp4_time_base(plan.fps))]


def _tempo(rate: Fraction) -> str:
    value, parts = float(rate), []
    while value > 2:
        parts.append('atempo=2')
        value /= 2
    while value < .5:
        parts.append('atempo=0.5')
        value /= .5
    return ','.join(parts + [f'atempo={value:.9f}']) if value != 1 or parts else 'anull'


def filtergraph(plan: Plan, sources, path, output: Output = Output(), *, rounding: str = 'up'):
    """``trim`` + ``fps`` per clip on one frame lattice, sound with ``atrim``; one encode."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    names = list(dict.fromkeys(c.source for c in plan.clips))
    inputs = [a for name in names for a in ('-i', sources[name].path)]
    chains, joined, count, now = [], '', 0, 0
    uses = {n: [c for c in plan.clips if c.source == n] for n in names}
    for i, name in enumerate(names):
        many = len(uses[name])
        chains.append(f'[{i}:v:0]split={many}' + ''.join(f'[v{i}_{k}]' for k in range(many)))
        if sources[name].audio and output.audio:
            chains.append(f'[{i}:a:0]asplit={many}' + ''.join(f'[a{i}_{k}]' for k in range(many)))
    seen = dict.fromkeys(names, 0)
    labels = []
    for clip in plan.clips:
        i, k = names.index(clip.source), seen[clip.source]
        seen[clip.source] += 1
        first, last = plan.clip_frames(clip, 'start')
        if first > now:
            chains.append(f'color=c=black:s={identity.WIDTH}x{identity.HEIGHT}:r={plan.fps},trim=end_frame={first - now},'
                          f'settb=1/({plan.fps}),setpts=N[gap{count}]')
            joined += f'[gap{count}]'
            count += 1
        if last > first:
            begin = clip.to_source(max(plan.frame_time(first), clip.tl_in))
            chains.append(f'[v{i}_{k}]tpad=stop_mode=clone:stop_duration=1,trim=start={_seconds(begin)},'
                          f'setpts=(PTS-{_seconds(begin)}/TB)/({clip.rate}),fps={plan.fps}:round={rounding}:start_time=0,'
                          f'trim=end_frame={last - first},settb=1/({plan.fps}),setpts=N[p{count}]')
            joined += f'[p{count}]'
            count += 1
            now = last
        else:
            chains.append(f'[v{i}_{k}]nullsink')
        if sources[clip.source].audio and output.audio:
            delay = round(float((clip.tl_in - plan.start) * plan.sample_rate))
            length = clip.tl_out - clip.tl_in
            chains.append(f'[a{i}_{k}]atrim=start={_seconds(clip.src_in)}:duration={_seconds(length * clip.rate)},'
                          f'asetpts=PTS-STARTPTS,{_tempo(clip.rate)},aresample={plan.sample_rate},asetpts=N/SR/TB,'
                          f'atrim=duration={_seconds(length)},adelay={delay}S:all=1[s{k}_{i}]')
            labels.append(f'[s{k}_{i}]')
    chains.append(f'{joined}concat=n={count}:v=1:a=0,settb=1/({plan.fps}),setpts=N[video]')
    maps = ['-map', '[video]']
    if labels:
        chains.append(''.join(labels) + (f'amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,'
                                         if len(labels) > 1 else '') +
                      f'apad,atrim=end_sample={plan.sample_count()}[sound]')
        maps += ['-map', '[sound]']
    with tempfile.TemporaryDirectory(dir=Path(path).parent) as folder:
        script = Path(folder) / 'graph.txt'
        script.write_text(';\n'.join(chains), 'utf8')
        ffmpeg(*inputs, '-filter_complex_script', script, *maps, *_finish(plan, output), path)
    return Path(path)


def seek(plan: Plan, sources, path, output: Output = Output()):
    """Every clip encoded alone after ``-ss``/``-t``, then joined without re-encoding."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        lines = []
        for i, clip in enumerate(plan.clips):
            part = Path(folder) / f'{i:05}.{path.suffix[1:]}'
            speed = [] if clip.rate == 1 else ['-vf', f'setpts=PTS/({clip.rate})', '-af', _tempo(clip.rate)]
            ffmpeg('-ss', _seconds(clip.src_in), '-t', _seconds(clip.src_out - clip.src_in), '-i', sources[clip.source].path,
                   *speed, '-r', str(plan.fps), *_finish(plan, output), part)
            lines.append(f"file '{part.name}'")
        listing = Path(folder) / 'list.txt'
        listing.write_text('\n'.join(lines), 'utf8')
        ffmpeg('-f', 'concat', '-safe', '0', '-i', listing, '-c', 'copy', path)
    return path


def copy(plan: Plan, sources, path, output: Output = Output()):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        lines = []
        for i, clip in enumerate(plan.clips):
            part = Path(folder) / f'{i:05}{path.suffix}'
            ffmpeg('-ss', _seconds(clip.src_in), '-t', _seconds(clip.src_out - clip.src_in), '-i', sources[clip.source].path,
                   '-c', 'copy', '-avoid_negative_ts', 'make_zero', part)
            lines.append(f"file '{part.name}'")
        listing = Path(folder) / 'list.txt'
        listing.write_text('\n'.join(lines), 'utf8')
        ffmpeg('-f', 'concat', '-safe', '0', '-i', listing, '-c', 'copy', path)
    return path


ENGINES = {'reference': reference, 'filtergraph': filtergraph, 'seek': seek, 'copy': copy}


# ---------------------------------------------------------------- sources for a plan

@lru_cache(maxsize=512)
def _probed(path: str, stamp, key: int) -> Source:
    return probe.read(path, packets=False).source(key)


def prepare(recipes, folder) -> dict:
    """``{name: Source}`` from recipes, built and measured. The measured clock is the one cuts use.

    A stream whose priming the container does not announce keeps its programme later than its
    own start; the audio track is moved there, so a source time always means the same sound.
    """
    out = {}
    for name, recipe in recipes.items():
        path = build(recipe, folder)
        source = _probed(str(path), path.stat().st_mtime_ns, recipe.key)
        out[name] = align(source, recipe)
    return out


def align(source: Source, recipe: Recipe) -> Source:
    """Replace what the container claims about the sound by where the programme really is."""
    tracks = []
    for i, (track, item) in enumerate(zip(source.audio, recipe.audio)):
        offset, score = programme_offset(source.path, i, track, recipe)
        if score < .5:
            raise ValueError(f'{recipe.id}: 音軌 {i} 找不到標記（相關係數 {score:.2f}）')
        from .timebase import as_fraction, floor
        tracks.append(replace(track, start=track.start + Fraction(round(offset * 1000), 1000 * track.rate),
                              samples=floor(as_fraction(item.seconds) * item.rate), priming=0))
    return replace(source, audio=tuple(tracks))


def programme_offset(path, ordinal: int, track, recipe: Recipe):
    """Samples between the first decoded sample and programme sample 0, and how sure that is."""
    data = probe.samples(path, ordinal)
    item = recipe.audio[ordinal]
    reference_ = sound.programme(sound.stream_key(recipe.key, ordinal), item.seconds, track.rate)
    size = min(track.rate // 25, len(data) // 2, len(reference_) // 2)
    middle = min(len(data), len(reference_)) // 2 - size // 2
    place, score = sound.correlate(data[middle:middle + size], reference_)
    offset = middle - place
    return (0. if abs(offset) < .02 else offset), score
