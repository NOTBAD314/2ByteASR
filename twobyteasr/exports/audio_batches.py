"""Sum many sound layers in groups so that the final mix needs few inputs.

The export mix is a plain float sum (``amix`` with ``normalize=0``) of layers
that are delayed by whole samples. Summing a group first with the same filters
into 32-bit float PCM, and placing that file on the same sample, gives the same
sum. Gains, speeds, fades and cuts are applied once, inside the group.

A mix takes the channel layout of its first layer. Grouping changes which one is
first, so every layer here names the layout (``mix_layout``).
"""
import errno
import math
import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from pathlib import Path
from queue import Empty, SimpleQueue
import shutil
from threading import Event
from types import SimpleNamespace

from ..system.processes import command_line_length

GROUP_LAYERS = 48
GROUP_COST = 16000
TAIL_SECONDS = .2     # compile_audio_mix pads every layer by 0.1 s
SAMPLE_RATE = 48000


def _batch_workers(groups, folder, largest_pcm):
    """Limit simultaneous demuxers and the worst-case outstanding audio buffers."""
    if len(groups) < 2:
        return 1
    from .cuda_effect_route import _fixed_disk
    from ..system.memory_budget import memory_status
    volumes = {Path(folder).anchor}
    volumes.update(Path(row['source_path']).anchor for group in groups for row in group)
    if not all(_fixed_disk(Path(root)) for root in volumes):
        return 1
    memory = memory_status()
    free = min(memory['available'], memory.get('commit_available', memory['available']))
    # Each process holds up to 48 open streams, one float mix and a
    # filtergraph. Leave a GiB to the editor and room for other job stages.
    per_worker = 512*1024**2 + largest_pcm + max(map(len, groups))*8*1024**2
    return max(1, min(4, len(groups), (os.cpu_count() or 1)//4, (free-1024**3)//per_worker))


def _groups(layers):
    """Neighbours on the timeline together, so that a group file spans little silence."""
    result, cost = [], 0
    for layer in sorted(layers, key=lambda row: (row['timeline_in_ms'], row['timeline_out_ms'])):
        amount = command_line_length([layer['source_path']]) + 60
        if not result or len(result[-1]) >= GROUP_LAYERS or cost + amount > GROUP_COST:
            result.append([])
            cost = 0
        result[-1].append(layer)
        cost += amount
    return result


def mix_layout(ffmpeg, layers, settings, *, cancelled=None):
    """The layout of the widest sound that is heard. Mono stays mono: FFmpeg makes it 3 dB quieter in stereo."""
    from .audio_delivery import distinct_sounds, source_stream
    from .studio_render import media_has_audio
    widest = max((source_stream(ffmpeg, layer, cancelled=cancelled) for layer in distinct_sounds(layers)
                  if media_has_audio(ffmpeg, layer['source_path'], cancelled=cancelled)),
                 key=lambda s: int(s['channels']), default=None)
    count = settings.audio_channels or (int(widest['channels']) if widest else 2)
    return {1: 'mono', 2: 'stereo'}.get(count) or (widest or {}).get('channel_layout') or 'stereo'


def grouped_layers(ffmpeg, job, layers, folder, *, cancelled=None, progress=None, sample_rate=SAMPLE_RATE,
                   strict=True, **mix):
    """Render the audible layers of ``job`` into group files and return layers that place them.

    ``strict`` follows the caller: the raster route plays over damaged sound packets.
    """
    from .audio_export import compile_audio_mix
    from .command_budget import graph_in_file
    from .export_failure import ffmpeg_failure
    from .export_run_log import note_export
    from .studio_render import STAGE_PREPARE_PROJECT, export_progress
    from .timeline_media import TIME_CONTRACT
    from ..rendering.advanced_renderer import _run_streaming_process
    start, duration = float(job.start_seconds or 0), float(job.duration_seconds)
    end = start + duration
    audible = [layer for layer in layers
               if layer['timeline_out_ms'] / 1000 > start and layer['timeline_in_ms'] / 1000 < end]
    # Music and narration under the whole film stay single inputs. In a group
    # they would stretch its file over the whole film as well.
    lasting = [layer for layer in audible if min(end, layer['timeline_out_ms'] / 1000)
               - max(start, layer['timeline_in_ms'] / 1000) > max(60., duration / 4)][:8]
    layout = mix_layout(ffmpeg, audible, job.settings, cancelled=cancelled)
    kept = {id(layer) for layer in lasting}
    groups = _groups([layer for layer in audible if id(layer) not in kept])
    spans = []
    for group in groups:
        # Whole milliseconds are whole samples at every rate the mix uses except 44.1 kHz.
        unit = 10 if sample_rate % 1000 else 1
        begin = max(0, math.floor((min(row['timeline_in_ms'] for row in group) - start * 1000) / unit) * unit)
        stop = min(duration, max(row['timeline_out_ms'] for row in group) / 1000 - start + TAIL_SECONDS)
        spans.append((begin, stop - begin / 1000))
    channels = max(2, int(mix.get('channels') or 2), 8 if layout not in ('mono', 'stereo') else 2)
    bytes_per_second = sample_rate * 4 * channels
    needed = int(sum(length for _, length in spans) * bytes_per_second)
    if shutil.disk_usage(folder).free < needed + 512 * 1024 ** 2:
        from ..i18n import tr
        full = OSError(tr('临时磁盘空间不足，无法准备混音；原成片已保留，请释放空间后重试'))
        full.errno = errno.ENOSPC       # set afterwards: the message stays free of "[Errno 28]"
        raise full
    master = next((layer.get('project_gain_db', 0.) for layer in layers), 0.)
    workers = _batch_workers(groups, folder, int(max((length for _, length in spans), default=0)*bytes_per_second))
    note_export('audio_batches', dict(layers=len(audible), groups=len(groups), kept=len(lasting),
                                      bytes=needed, workers=workers))
    total = sum(length for _, length in spans) or 1.
    completed = [0.] * len(groups)
    results = [None] * len(groups)
    messages = SimpleQueue()
    stopped = Event()

    def stop():
        return stopped.is_set() or bool(cancelled and cancelled())

    def report(index, seconds, finished):
        completed[index] = max(completed[index], min(spans[index][1], seconds))
        if progress:
            progress(export_progress(STAGE_PREPARE_PROJECT, stage_label='混合音轨', message='正在分批混合音轨…',
                percent=100 * min(total, sum(completed)) / total, batch=min(len(groups), finished+1),
                batches=len(groups), batch_workers=workers))

    def encode(index):
        if stop():
            raise InterruptedError('render cancelled')
        number, group = index + 1, groups[index]
        begin, length = spans[index]
        part = SimpleNamespace(start_seconds=start + begin / 1000, duration_seconds=length, video_graph=None,
                               export_context=getattr(job, 'export_context', None))
        inputs, filters, label = compile_audio_mix(ffmpeg, part, [dict(row, project_gain_db=0., channel_layout=layout) for row in group],
                                                   input_offset=0, sample_rate=sample_rate, **mix)
        if label:
            target = Path(folder) / f'mix-{number:04}.w64'
            command = graph_in_file([str(ffmpeg), '-hide_banner', '-loglevel', 'level+info',
                *(['-xerror'] if strict else []), '-nostdin', '-y', *inputs, '-filter_complex_threads', '1', '-filter_complex', ';'.join(filters), '-map', label, '-vn',
                '-c:a', 'pcm_f32le', '-progress', 'pipe:1', '-nostats', str(target)], folder, f'mix-{number:04}')

            def line(text):
                key, _, value = text.strip().partition('=')
                if progress and key == 'out_time_us' and value.isdigit():
                    messages.put((index, int(value)/1e6))
            if stop():
                raise InterruptedError('render cancelled')
            code, log = _run_streaming_process(command, on_line=line, cancelled=stop, purpose='export audio batch')
            if stop():
                raise InterruptedError('render cancelled')
            if code:
                raise ffmpeg_failure(code, log, encoder='pcm_f32le')
            from .export_probes import session
            probes = session()
            if probes is not None:
                probes.remember_pcm(target)
            return dict(source_path=str(target), source_in_ms=0, source_out_ms=length * 1000,
                timeline_in_ms=start * 1000 + begin, timeline_out_ms=start * 1000 + begin + length * 1000,
                playback_rate=1., gain_db=0., stream_index=0, media_time_contract=TIME_CONTRACT)

    if groups:
        report(0, 0., 0)
        # Progress and errors have one owner. Finish in any order, but use
        # timeline order for the float sums, stream indices and master gain.
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='export-audio-batch') as pool:
            tasks = []
            try:
                for index in range(len(groups)):
                    if stop():
                        raise InterruptedError('render cancelled')
                    task = pool.submit(copy_context().run, encode, index)
                    task.add_done_callback(lambda _task, i=index: messages.put((i, None)))
                    tasks.append(task)
                finished = 0
                while finished < len(tasks):
                    if stop():
                        raise InterruptedError('render cancelled')
                    try:
                        index, seconds = messages.get(timeout=.1)
                    except Empty:
                        continue
                    if seconds is None:
                        results[index] = tasks[index].result()
                        finished += 1
                        seconds = spans[index][1]
                    report(index, seconds, finished)
            finally:
                stopped.set()
                for task in tasks:
                    task.cancel()
    rows = [*lasting, *(row for row in results if row is not None)]
    return [dict(row, project_gain_db=master, channel_layout=layout) for row in rows]
