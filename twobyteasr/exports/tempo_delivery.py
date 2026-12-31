"""Keep bounded, unpitched export lanes on the same presentation clock as preview.

Only the dry PCM changes. Range placement, gain, automation, the final mix
and the codec are still compiled by the normal export route. Temporary
files belong to this one command, not to its project or saved queue entry.
"""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
from math import ceil, floor, isfinite
from pathlib import Path

from .export_scratch import scratch_folder


def _eligible(row):
    speed = float(row.get('playback_rate') or 1.)
    return (abs(speed - 1.) >= 1e-6 and .125 <= speed <= 8.
            and 'playbackPitchV1' not in row and 'playbackPitchV1' not in (row.get('effects') or {})
            and all(type(row.get(k)) is int for k in (
                'source_in_ms', 'source_out_ms', 'timeline_in_ms', 'timeline_out_ms'))
            and row.get('source_path') and not row.get('av_sync_map')
            and Path(row['source_path']).suffix.lower() not in ('.flv', '.ffconcat', '.edl'))


def _stage(row, target, cancel, report, begin, end):
    from ..playback.continuous_media import _SourcePcm, identity
    from ..playback.transport_tempo import TransportReader, TransportWindow
    from ..timeline.continuous_clock import ContinuousClock
    import av
    import numpy as np

    start, stop = row['source_in_ms'], row['source_out_ms']
    duration = row['timeline_out_ms'] - row['timeline_in_ms']
    speed = float(row['playback_rate'])
    if start < 0 or stop <= start or duration <= 0 or abs((stop-start)/speed-duration) > 1.:
        return None
    # Rendering a small range of a long recording must not stage the
    # whole source. Keep bounded context for phase and level estimation.
    origin = row['timeline_in_ms']
    left = max(origin, floor(begin) - 120)
    right = min(origin + duration, ceil(end) + 120) if isfinite(end) else origin + duration
    source_lo = start + (left - origin) * speed
    source_hi = min(stop, start + (right - origin) * speed)
    duration = right - left
    start, stop = floor(source_lo), ceil(source_hi)
    if source_hi <= source_lo or duration <= 0:
        return None
    src = Path(row['source_path'])
    cid = identity(src)
    # The reader consumes the original samples. Its own input clock is
    # linear, not an additional application of the clip's rate.
    clock = ContinuousClock(stop - start, 1, 1, 'linear')
    with ExitStack() as stack:
        dry = _SourcePcm(stack, src, int(row.get('stream_index', 0)), start, clock)
        if not dry.known_end:
            # A Matroska file can have a shorter soundtrack and a perfectly
            # valid silent tail. Keep the original demuxer and padding when
            # a stream duration cannot distinguish EOF from missing data.
            return None
        lo = round((source_lo - start) * dry.rate / 1000)
        hi = min(dry.clock.input_count, round((source_hi - start) * dry.rate / 1000))
        if lo:
            dry.read(lo * dry.width * 4)
        spec = TransportWindow(speed, dry.width, hi - lo, dry.width, dry.rate)
        reader = TransportReader(dry, spec, cancel)
        sink = stack.enter_context(av.open(str(target), 'w', format='wav', options={'rf64':'auto'}))
        stream = sink.add_stream('pcm_f32le', rate=dry.rate)
        stream.layout = 'mono' if dry.width == 1 else 'stereo'
        count, complete = round(spec.samples/speed), 0
        while complete < count:
            raw = reader.read(min(4096, count-complete)*dry.width*4)
            if cancel.is_set():
                raise InterruptedError('audio export cancelled')
            if not raw:
                raise ValueError('变速音轨在预期出点前结束')
            frame = av.AudioFrame.from_ndarray(np.frombuffer(raw, '<f4').reshape(1,-1),
                                              format='flt', layout=stream.layout.name)
            frame.sample_rate, frame.pts = dry.rate, complete
            for packet in stream.encode(frame):
                sink.mux(packet)
            complete += frame.samples
            report(complete / count)
        for packet in stream.encode():
            sink.mux(packet)
    if identity(src) != cid:
        raise ValueError('变速期间素材已经改变，请重新确认成片来源')
    from .timeline_media import TIME_CONTRACT
    return dict(row, source_path=str(target), original_source_path=row.get('original_source_path', str(src)),
                media_time_contract=TIME_CONTRACT, timeline_in_ms=left, timeline_out_ms=right,
                source_in_ms=0, source_out_ms=duration,
                stream_index=0, stream_start_ms=0., playback_rate=1.)


@contextmanager
def prepared_mix(ffmpeg, job, layers, cancelled=None, progress=None):
    """Prepare bounded dry inputs, keeping the original gain and placement clock."""
    if not layers or not any(_eligible(row) for row in layers):
        yield layers
        return
    from .audio_delivery import source_stream
    from .studio_render import export_progress, STAGE_PREPARE_PROJECT

    class Cancel:
        def is_set(self):
            return bool(cancelled and cancelled())

    begin = float(job.start_seconds or 0)*1000
    end = begin + (job.duration_seconds*1000 if job.duration_seconds else float('inf'))
    candidates = [i for i,row in enumerate(layers) if _eligible(row)
                  and row['timeline_in_ms'] < end and row['timeline_out_ms'] > begin]
    if not candidates:
        yield layers
        return
    parent = Path(job.output_path).resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    stop = Cancel()
    rows = list(layers)
    with scratch_folder('.export-audio-', parent) as folder:
        for number, i in enumerate(candidates):
            if stop.is_set():
                raise InterruptedError('audio export cancelled')
            row = rows[i]
            try:
                info = source_stream(ffmpeg, row, cancelled=cancelled)
            except ValueError:
                # Old projects may still have a default linked sound for
                # a silent movie. Only skip that one unprobed placeholder,
                # never an invalid selection on a file containing audio.
                if row.get('audio_unprobed') and not int(row.get('stream_index', 0)):
                    from .audio_delivery import probe_audio
                    if not probe_audio(ffmpeg, row['source_path'], cancelled=cancelled)['streams']:
                        continue
                raise
            if int(info['channels']) not in (1,2) or not 8000 <= int(info['sample_rate']) <= 192000:
                continue
            last = -1
            def report(fraction):
                nonlocal last
                p = int(100 * (number + fraction) / len(candidates))
                if progress and p != last:
                    progress(export_progress(STAGE_PREPARE_PROJECT, stage_label='变速音轨',
                                             message='正在处理变速音轨…', percent=p))
                last = p
            staged = _stage(rows[i], Path(folder)/f'tempo-{i}.wav', stop, report, begin, end)
            if staged is not None:
                rows[i] = staged
        # A skipped channel layout or unsupported clip can leave every
        # row untouched. Return the same object to avoid re-entering the
        # direct render with a graph that would never change.
        yield rows if any(a is not b for a, b in zip(layers, rows)) else layers
