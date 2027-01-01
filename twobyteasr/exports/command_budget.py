"""Keep every FFmpeg launch of an export below the system's command-line limit.

Windows refuses a process whose whole command line is longer than 32767
characters (WinError 206). FFmpeg reads a filter graph from a file, but every
``-i`` stays on the command line, so a film cut into hundreds of clips outgrows
it. What fits is never touched. What does not fit is made shorter in this order:
the filter graph goes into a file, the sound layers are summed in groups into
float PCM files (``audio_batches``), and the picture is encoded in ranges
(``parallel_video_export``) that each open only their own clips.
"""
from contextlib import contextmanager
from dataclasses import replace
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from ..system.processes import CommandLineTooLong, command_line_length, command_line_limit, run_hidden_subprocess
from .export_scratch import scratch_folder

# The real launch adds the partial output's name, the preview socket and the
# encoder options to the command that is measured here.
HEADROOM = 2000
# One range of a split export. Half the limit leaves room for a long subtitle path.
RANGE_COST = 16000
VIDEO_INPUT_COST = 100    # -threads, -hwaccel, -ss, -t, -i and quotes around one path
AUDIO_INPUT_COST = 60


def too_long(command, *, headroom=0):
    return command_line_length(command) > command_line_limit() - headroom


def graph_in_file(command, folder, name='graph'):
    """``-filter_complex text`` read from a file in ``folder``; the graph is the same text."""
    command = list(command)
    if '-filter_complex' in command:
        at = command.index('-filter_complex')
        script = Path(folder) / f'{name}.ffgraph'
        script.write_text(command[at + 1], encoding='utf-8', newline='\n')
        command[at:at + 2] = ['-/filter_complex', str(script)]
    return command


@contextmanager
def fitted_command(ffmpeg, job, build, layers, *, cancelled=None, progress=None, **mix):
    """Yield ``build(layers)``, shortened only when the system could not start it."""
    from .tempo_delivery import prepared_mix
    with prepared_mix(ffmpeg, job, layers, cancelled, progress) as prepared:
        yield from _fitted_command(ffmpeg, job, build, prepared, cancelled, progress, mix)


def _fitted_command(ffmpeg, job, build, layers, cancelled, progress, mix):
    command = build(layers)
    if not too_long(command, headroom=HEADROOM):
        yield command
        return
    from .audio_batches import GROUP_LAYERS, grouped_layers
    parent = Path(job.output_path).resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    with scratch_folder('.export-audio-', parent) as folder:
        short = graph_in_file(command, folder)
        # Moving only the graph out of line leaves hundreds of independent
        # demuxers and long silence delays in S6. Bound actual simultaneous inputs.
        if layers and (too_long(short, headroom=HEADROOM) or short.count('-i') > GROUP_LAYERS):
            layers = grouped_layers(ffmpeg, job, layers, folder, cancelled=cancelled, progress=progress, **mix)
            short = graph_in_file(build(layers), folder)
        yield short


def _used_clips(job):
    """(first, last, cost, is_layer) of every picture input, on the output frame grid.

    None when the graph is not one FFmpeg can compose directly.
    """
    from .cut_frames import clip_frames, frame_count
    from .export_filtergraph import direct_video_layout
    graph = job.direct_video_graph
    layout = direct_video_layout(graph)
    if layout is None:
        return None
    rate = Fraction(str(job.settings.fps or graph.get('fps') or 30)).limit_denominator(100100)
    origin = Fraction(str(job.start_seconds or 0))
    count = frame_count(job.duration_seconds, rate)
    paths = {a['asset_id']: str(a['canonical_source']) for a in graph['media_pool']}
    rows, cursor = [], 0
    for is_layer, clips in ((False, layout['base']), (True, layout['layers'])):
        for clip in clips:
            first, last = clip_frames(clip, origin, rate, count, None if is_layer else cursor)
            if last > first:
                rows.append((first, last, command_line_length([paths[clip['asset_id']]]) + VIDEO_INPUT_COST, is_layer))
                if not is_layer:
                    cursor = last
    return rows


def overflows(ffmpeg, job):
    """Whether one FFmpeg process cannot be given this direct graph.

    The estimate answers for ordinary projects without building anything. Only
    a project near the limit builds its real command once more to measure it.
    """
    graph = job.direct_video_graph
    if not graph:
        return False
    first_ms = float(job.start_seconds or 0) * 1000
    last_ms = first_ms + float(job.duration_seconds) * 1000
    active = [layer for layer in graph.get('audio_mix') or ()
              if layer['timeline_out_ms'] > first_ms and layer['timeline_in_ms'] < last_ms]
    sound = 0 if job.settings.audio_codec == 'none' else sum(
        command_line_length([layer['source_path']]) + AUDIO_INPUT_COST for layer in active)
    rows = _used_clips(job)
    if rows is None:
        return False      # not a command yet: it is measured when its effects have been drawn
    from .export_filtergraph import INLINE_GRAPH_LIMIT
    longest = sum(row[2] for row in rows) + sound + INLINE_GRAPH_LIMIT + 4000
    if longest <= command_line_limit():
        return False
    from .studio_render import build_render_command
    command = build_render_command(ffmpeg, job)
    if '-/filter_complex' in command:
        Path(command[command.index('-/filter_complex') + 1]).unlink(missing_ok=True)
    return too_long(command, headroom=HEADROOM)


@contextmanager
def fitted_job(ffmpeg, job, *, cancelled=None, progress=None):
    """A job whose sound needs few inputs; ``_split_command`` when the picture must be cut into ranges."""
    from .export_run_log import note_export
    context = dict(job.export_context, _short_command=True)
    layers = job.direct_video_graph.get('audio_mix') or ()
    parent = Path(job.output_path).resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    with scratch_folder('.export-audio-', parent) as folder:
        short = replace(job, export_context=context)
        if layers and job.settings.audio_codec != 'none':
            from .audio_batches import grouped_layers
            graph = dict(job.direct_video_graph, audio_mix=grouped_layers(
                ffmpeg, job, layers, folder, cancelled=cancelled, progress=progress))
            short = replace(short, direct_video_graph=graph)
        context['_split_command'] = overflows(ffmpeg, short)
        if context['_split_command']:
            context['_split_color'] = joined_color(ffmpeg, short, folder)
        note_export('command_budget', dict(audio_layers=len(layers),
            audio_inputs=len(short.direct_video_graph.get('audio_mix') or ()), split_video=context['_split_command']))
        try:
            yield short
        finally:
            job.export_context.update((key, value) for key, value in context.items() if not key.startswith('_'))


@lru_cache(maxsize=256)
def _color_tags(path, size, mtime):
    import av
    with av.open(path, timeout=8) as container:
        codec = container.streams.video[0].codec_context
        return (int(codec.color_range), int(codec.colorspace), int(codec.color_primaries), int(codec.color_trc),
                bool(codec.format and codec.format.is_rgb))


def joined_color(ffmpeg, job, folder):
    """(range, matrix, primaries, transfer) of the one picture that differently tagged recordings make, or None.

    FFmpeg settles this for all inputs of a command together. The ranges of a
    split export open different inputs and would each settle it differently, so
    one frame of every kind is joined first and every range is told the answer.
    """
    from .export_filtergraph import direct_video_layout
    graph = job.direct_video_graph
    paths = {a['asset_id']: str(a['canonical_source']) for a in graph['media_pool']}
    start, kinds = float(job.start_seconds or 0)*1000, {}
    cursor, stop = start, start+float(job.duration_seconds)*1000
    for clip in direct_video_layout(graph)['base']:
        if clip['timeline_out_ms'] <= start or clip['timeline_in_ms'] >= stop:
            continue
        if clip['timeline_in_ms'] > cursor:
            kinds.setdefault('black')
        cursor = clip['timeline_out_ms']
        path = paths[clip['asset_id']]
        stat = Path(path).stat()
        kinds.setdefault(_color_tags(path, stat.st_size, stat.st_mtime_ns), path)
    if cursor < stop:
        kinds.setdefault('black')
    if len(kinds) < 2:
        return None
    inputs, filters, size = [], [], f'{job.settings.width or graph["width"]}:{job.settings.height or graph["height"]}'
    for number, (kind, path) in enumerate(kinds.items()):
        if kind == 'black':
            filters.append(f'color=c=black:s={size.replace(":", "x")}:r=25,trim=end_frame=1,setpts=N[p{number}]')
        else:
            filters.append(f'[{inputs.count("-i")}:v:0]scale={size},setsar=1,trim=end_frame=1,setpts=N[p{number}]')
            inputs += ['-t', '1', '-i', path]
    filters.append(''.join(f'[p{number}]' for number in range(len(kinds)))+f'concat=n={len(kinds)}:v=1:a=0[v]')
    sample = Path(folder)/'colour.mkv'
    command = [str(ffmpeg), '-v', 'error', '-nostdin', '-y', *inputs, '-filter_complex', ';'.join(filters), '-map', '[v]',
               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(sample)]
    run_hidden_subprocess(command, purpose='export colour sample', check=True, capture_output=True, timeout=60)
    stat = sample.stat()
    return _color_tags(str(sample), stat.st_size, stat.st_mtime_ns)[:4]


def split_ranges(job, parts, inputs=None, *, budget=RANGE_COST):
    """Cut frame ranges further until the clips of each fit one command.

    A boundary on a clip's own edge starts that clip exactly as one long encode
    does. Edges covered by no other clip are preferred.
    """
    rows = sorted(_used_clips(job) if inputs is None else inputs)
    edges = {}
    for first, last, _, _ in rows:
        edges[first] = edges[last] = 2
    # Base clips are already non-overlapping. Only an overlay can turn a
    # clean clip edge into a seam inside another input.
    if any(is_layer for _, _, _, is_layer in rows):
        for edge in edges:
            inside = [is_layer for first, last, _, is_layer in rows if first < edge < last]
            edges[edge] = 0 if any(inside) else 1 if inside else 2
    result = []
    for begin, stop in parts:
        while True:
            used = [row for row in rows if row[1] > begin and row[0] < stop]
            if sum(row[2] for row in used) <= budget:
                result.append((begin, stop))
                break
            cost, limit = 0, stop
            for first, _, amount, _ in used:
                if first > begin and cost + amount > budget:
                    limit = first
                    break
                cost += amount
            inner = [edge for edge in edges if begin < edge <= limit and edge < stop]
            if not inner:
                raise CommandLineTooLong()
            best = max(edges[edge] for edge in inner)
            cut = max(edge for edge in inner if edges[edge] == best)
            result.append((begin, cut))
            begin = cut
    return result
