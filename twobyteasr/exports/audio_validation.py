"""Presentation-time and sample checks against the job that ordered the audio."""
from __future__ import annotations

from fractions import Fraction
import math
import os
from pathlib import Path
import tempfile
import time


def _source_tracks(source, offset, rate):
    if not source or not Path(source).is_file():
        return None
    try:
        import av
        with av.open(str(source), timeout=10) as media:
            origin = (media.start_time or 0) / av.time_base
            rows = []
            for stream in media.streams.audio:
                start = float((stream.start_time or 0) * stream.time_base) - origin - offset
                stop = None
                if stream.duration:
                    stop = start + float(stream.duration * stream.time_base)
                elif stamp := stream.metadata.get('DURATION'):
                    # Matroska writes a presentation endpoint, including any lead-in.
                    hours, minutes, seconds = stamp.split(':')
                    stop = int(hours)*3600 + int(minutes)*60 + float(seconds) - origin - offset
                rows.append(dict(start_seconds=max(0., start), end_seconds=stop,
                                 sample_rate=rate or stream.codec_context.sample_rate))
            return tuple(rows)
    except (ImportError, OSError, ValueError, TypeError):
        return None


def output_tracks(job, graph):
    """Return one row per planned output stream, not one row per input to a mix."""
    context = job.export_context
    if context.get('expected_audio_tracks') is not None:
        return tuple(dict(track) for track in context['expected_audio_tracks'])
    codec = job.settings.audio_codec
    rate = int(getattr(job.settings, 'audio_sample_rate', 0) or 0)
    if codec == 'opus':
        rate = 48000  # Opus presentation clock
    mix = graph and graph.get('audio_mix')
    if mix and context.get('preserve_audio_streams'):
        sources, plans = {}, []
        for layer in mix:
            source = layer.get('source_path') or getattr(job, 'media_path', '')
            if source not in sources:
                sources[source] = _source_tracks(source, 0., rate)
            tracks = sources[source]
            index = int(layer.get('stream_index', 0))
            planned_rate = tracks[index]['sample_rate'] if tracks and 0 <= index < len(tracks) else rate
            plans.append(dict(start_seconds=0., sample_rate=planned_rate))
        return tuple(plans)
    raw = context.get('raw_video_input')
    if raw and not raw.get('audio'):
        return ()
    if not mix and not raw and getattr(job, 'edit_segments', ()):
        if _source_tracks(getattr(job, 'media_path', ''), 0., rate) == ():
            return ()
    if (mix or raw or getattr(job, 'edit_segments', ()) or getattr(job, 'composition_resolved', False)):
        # The mixer pads silence before, between and after clips through the end of the range.
        if codec == 'copy' and getattr(job.settings, 'container', '') == 'webm':
            rate = 48000
        return (dict(start_seconds=0., sample_rate=rate),)
    # Direct mapping keeps the original stream starts, shorter tails and track count.
    return _source_tracks(getattr(job, 'media_path', ''), float(getattr(job, 'start_seconds', 0.) or 0.),
                          0 if codec == 'copy' else rate)


class Coverage:
    """Accumulate actual decoded sample counts and the union of intervals, in samples."""
    def __init__(self, rate, time_base):
        self.rate = int(rate)
        # A millisecond MKV clock can survive a lossless remux into a
        # sample-based MP4. Compare to the accumulated clock, not to each
        # previous rounded timestamp, so the allowance never accumulates.
        self.tick = max(1, math.ceil(rate / 1000), math.ceil(Fraction(time_base) * rate))
        self.first = self.end = None
        self.count = self.covered = self.gap = 0

    def add(self, start, size):
        if size <= 0:
            raise RuntimeError('导出验证失败：音频帧没有有效采样')
        if self.first is None:
            self.first = self.end = start
        delta = start - self.end
        if abs(delta) <= self.tick:
            start = self.end
        else:
            self.gap = max(self.gap, abs(delta))
        self.count += size
        self.covered += max(0, start + size - max(start, self.end))
        self.end = max(self.end, start + size)

    def check(self, index, stream, plan, origin, duration, method):
        rate = self.rate
        prefix = f'导出验证失败：音轨 {index + 1} '
        if self.first is None:
            raise RuntimeError(prefix + '没有可解码的音频采样')
        if plan.get('sample_rate') and rate != int(plan['sample_rate']):
            raise RuntimeError(prefix + f'采样率 {rate} 与计划 {plan["sample_rate"]} 不符')
        begin = float(plan.get('start_seconds', 0.))
        end = min(duration, float(plan['end_seconds'])) if plan.get('end_seconds') is not None else duration
        if not (0 <= begin < end <= duration):
            raise RuntimeError(prefix + '计划范围无效')
        wanted = round(end * rate) - round(begin * rate)
        samples = int(plan.get('samples', wanted))
        # Encoders may prime and pad packets. Never let frame rate or film length
        # multiply the allowance. PCM has only the stream's timestamp rounding.
        padding = {'aac': 1024, 'mp3': 1152, 'opus': 960, 'ac3': 1536}.get(stream.get('codec_name'), 0)
        slack = max(self.tick * 2, padding * 2)
        first, last = self.first, self.end
        if stream.get('start_time') not in (None, 'N/A'):
            declared = round(float(stream['start_time']) * rate)
            if abs(declared - first) > slack:
                raise RuntimeError(prefix + '声明的开始时间与有效采样不符')
            first = max(first, declared)
            if stream.get('duration') not in (None, 'N/A'):
                stop = declared + round(float(stream['duration']) * rate)
                if abs(stop - last) > slack:
                    raise RuntimeError(prefix + '声明的结束时间与有效采样不符')
                last = min(last, stop)
        trimmed = first - self.first + self.end - last
        actual = self.count - trimmed
        # Millisecond containers round individual frame timestamps. Count those
        # sub-tick boundaries continuously, without excusing a real missing frame.
        start_s, end_s = first / rate - origin, last / rate - origin
        if abs(start_s - begin) * rate > slack or abs(end_s - end) * rate > slack:
            raise RuntimeError(prefix + f'有效范围 {start_s:.3f}–{end_s:.3f} 秒与计划 {begin:.3f}–{end:.3f} 秒不符')
        if abs(actual - samples) > slack or abs(actual - wanted) > slack:
            raise RuntimeError(prefix + f'有效采样数 {actual} 与计划 {samples} 不符')
        if self.gap > self.tick or self.covered - trimmed < wanted - slack:
            raise RuntimeError(prefix + '采样时间不连续或有效覆盖不足')
        return dict(stream_index=stream['index'], sample_rate=rate, start_seconds=start_s, end_seconds=end_s,
                    planned_start_seconds=begin, planned_end_seconds=end, samples=actual, expected_samples=samples,
                    covered_samples=min(last-first, actual), tolerance_samples=slack, method=method)


def _frames(ffmpeg, path, clocks, duration, cancelled):
    """Fallback for variable packet sizes and containers without complete sample tables."""
    from .export_validation import _check_cancelled
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    probe = Path(ffmpeg).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    command = [str(probe), '-v', 'error', '-select_streams', 'a', '-show_frames',
               '-show_entries', 'frame=stream_index,best_effort_timestamp_time,nb_samples',
               '-of', 'compact=p=0:nk=0', str(path)]
    # Stream rows from a private temporary file. Never accumulate a feature film in stdout.
    with tempfile.TemporaryFile() as frames, tempfile.TemporaryFile() as errors:
        child = popen_hidden_subprocess(command, purpose='validate audio samples', stdout=frames, stderr=errors)
        try:
            deadline = time.monotonic() + max(30., duration * 2)
            while child.poll() is None:
                _check_cancelled(cancelled)
                if time.monotonic() > deadline:
                    raise RuntimeError('导出验证失败：核对音轨采样超时')
                time.sleep(.02)
            if child.returncode or errors.tell():
                raise RuntimeError('导出验证失败：音频帧解码失败')
        finally:
            if child.poll() is None:
                stop_process_tree(child)
        frames.seek(0)
        for i, line in enumerate(frames):
            if i % 1024 == 0:
                _check_cancelled(cancelled)
            fields = dict(bit.split(b'=', 1) for bit in line.strip().split(b'|') if b'=' in bit)
            if b'stream_index' not in fields:
                continue
            clock = clocks.get(int(fields[b'stream_index']))
            if clock is not None:
                try:
                    clock.add(round(float(fields[b'best_effort_timestamp_time']) * clock.rate),
                              int(fields[b'nb_samples']))
                except (KeyError, ValueError, OverflowError) as exc:
                    raise RuntimeError('导出验证失败：音轨缺少有效时间戳或采样数') from exc


def check_tracks(ffmpeg, path, container, audio, duration, plans, indexed, cancelled):
    if plans is not None and len(plans) != len(audio):
        raise RuntimeError(f'导出验证失败：音轨数量 {len(audio)} 与计划 {len(plans)} 不符')
    origin = float(container.get('start_time') or 0) if container.get('start_time') != 'N/A' else 0.
    clocks = {}
    for stream in audio:
        key = stream['index']
        if key not in indexed:
            rate = int(stream.get('sample_rate') or 0)
            if rate <= 0:
                raise RuntimeError('导出验证失败：音轨缺少采样率')
            clocks[key] = Coverage(rate, stream['time_base'])
    if clocks:
        _frames(ffmpeg, path, clocks, duration, cancelled)
    clocks.update(indexed)
    return [clocks[s['index']].check(i, s, plans[i] if plans is not None else {}, origin, duration,
                                    'sample_table' if s['index'] in indexed else 'decoded_frames')
            for i, s in enumerate(audio)]
