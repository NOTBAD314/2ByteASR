"""One caption changed: encode only the pictures it touches, and keep the rest of the last film.

A finished film is remembered with everything it was made from: the timeline, the recordings, the
settings, the FFmpeg and app build, the fonts, the route, and one digest for each caption event. The next
export of the same timeline may then copy every closed group of pictures that no changed caption touches,
and the sound, and encode the other groups from the recordings, on the route the film was made on.

Only constant-quality H.264 and HEVC films in MP4 or MOV can be continued. Whatever cannot be shown to
match ends in ``Unavailable``: the export is then rendered whole, as before, and the log says why.
``TWOBYTEASR_REUSE_LAST_FILM`` set to 0 or 1 overrides the choice of the page that starts the export.
"""
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from hashlib import sha256
from math import ceil, floor
from pathlib import Path
import json
import os
import re
import sys
import uuid

VERSION = 1
KEPT_FILMS = 16
MOST_EVENTS = 150_000           # a receipt of some 7 MB
MOST_WINDOWS = 200
WORTH_IT = Fraction(7, 10)      # above this share of the film one uninterrupted encode is as quick


class Unavailable(ValueError):
    """The film has to be rendered whole; the text says why."""


@dataclass(frozen=True)
class Event:
    key: str
    start: int                  # hundredths of a second in the project, as the script stores them
    end: int
    placed: bool                # has its own position: libass does not move it out of another's way


def switched_on(job):
    choice = os.environ.get('TWOBYTEASR_REUSE_LAST_FILM')
    return choice == '1' if choice in {'0', '1'} else bool(job.export_context.get('reuse_last_film'))


def _digest(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(',', ':'))
    return sha256(text.encode('utf8', 'surrogatepass')).hexdigest()


def _stamp(path):
    try:
        found = Path(path).stat()
    except OSError:
        return None
    return found.st_size, found.st_mtime_ns


def _named_files(value):
    """Files the timeline names anywhere: backgrounds, stickers, colour tables, masks."""
    names, waiting = set(), [value]
    while waiting:
        value = waiting.pop()
        if isinstance(value, dict):
            waiting.extend(value.values())
        elif isinstance(value, (list, tuple)):
            waiting.extend(value)
        elif isinstance(value, str) and len(value) < 1024 and ('/' in value or '\\' in value):
            names.add(value)
    return {name for name in names if '\0' not in name and os.path.isfile(name)}


def begin(job):
    """Keep what the timeline looked like before a route takes it apart."""
    if '_film_timeline' in job.export_context or not switched_on(job):
        return job
    try:
        graph = job.video_graph
        files = {a.get('canonical_source') for a in graph.get('media_pool') or ()}
        files |= {layer.get('source_path') for layer in graph.get('audio_mix') or ()} | _named_files(graph)
        timeline = dict(graph=_digest([graph, job.start_seconds, job.duration_seconds]), files=sorted(filter(None, files)))
    except Exception:           # an unusual timeline is exported as ever, only not remembered
        return job
    return replace(job, export_context=dict(job.export_context, _film_timeline=timeline))


# -- captions -----------------------------------------------------------------------------------------------------

_POSITION = re.compile(r'\{[^}]*\\(?:pos|move)\s*\(')
_STYLE_RESET = re.compile(r'\{[^}]*\\r[^\\})]')


def _hundredths(text):
    hours, minutes, seconds = text.strip().split(':')
    return round((int(hours)*3600 + int(minutes)*60 + Fraction(seconds))*100)


def read_captions(path):
    """(digest of all that is no event, events in the order they are painted)."""
    head, styles, rows, order = [], {}, [], None
    section = ''
    for line in Path(path).read_text('utf-8-sig').splitlines():
        if line.startswith(';') or not line.strip():
            continue
        if line.startswith('['):
            section = line.strip().lower()
        kind, _, value = line.partition(':')
        if section == '[events]' and kind == 'Dialogue':
            rows.append(value.lstrip())
            continue
        if section.startswith('[v4') and kind == 'Style':
            name, _, look = value.lstrip().partition(',')
            styles[name.strip()] = look
            continue
        if section == '[events]' and kind == 'Format':
            order = [name.strip().lower() for name in value.split(',')]
        head.append(line)
    if order != ['layer', 'start', 'end', 'style', 'name', 'marginl', 'marginr', 'marginv', 'effect', 'text']:
        raise Unavailable('the caption script has other columns than the app writes')
    if len(rows) > MOST_EVENTS:
        raise Unavailable('too many caption events to remember')
    every_style, events = _digest(styles), []
    for row in rows:
        layer, start, end, style, _, left, right, vertical, effect, text = row.split(',', 9)
        # A look is what the style says, not what it is called. ``\\r`` and an unknown name may reach any style.
        look = styles.get(style.strip())
        if look is None or _STYLE_RESET.search(text):
            look = [style, look, every_style]
        events.append(Event(_digest([layer, start, end, look, left, right, vertical, effect, text])[:20],
                            _hundredths(start), _hundredths(end), bool(_POSITION.search(text))))
    return _digest(head), events


def _loose_runs(events):
    """Uninterrupted spans of captions without a position. libass stacks them by what it has shown before."""
    runs = []
    for start, end in sorted((e.start, e.end) for e in events if not e.placed and e.end > e.start):
        if runs and start < runs[-1][1]:
            runs[-1][1] = max(runs[-1][1], end)
        else:
            runs.append([start, end])
    return runs


def caption_changes(before, after):
    """(spans in which a picture may differ, spans no window may begin inside), in hundredths of a second."""
    same = Counter(e.key for e in before) & Counter(e.key for e in after)

    def parted(events):
        left, kept, changed = Counter(same), [], []
        for event in events:
            if left[event.key]:
                left[event.key] -= 1
                kept.append(event.key)
            else:
                changed.append(event)
        return kept, changed

    (kept_before, gone), (kept_after, come) = parted(before), parted(after)
    if kept_before != kept_after:
        raise Unavailable('unchanged captions are painted in another order')
    spans = [(e.start, e.end) for e in (*gone, *come) if e.end > e.start]
    runs = _loose_runs([*before, *after])
    begins = [run[0] for run in runs]
    spans += {tuple(runs[bisect_right(begins, e.start)-1]) for e in (*gone, *come) if not e.placed and e.end > e.start}
    return spans, runs


# -- which pictures -----------------------------------------------------------------------------------------------

def touched_frames(spans, start, rate, count):
    """Frames of [start, end) in each span, with one more on either side for libass's own rounding."""
    found = []
    for a, b in sorted(spans):
        first = max(0, floor((Fraction(a, 100)-start)*rate)-1)
        stop = min(count, ceil((Fraction(b, 100)-start)*rate)+1)
        if first >= stop:
            continue
        if found and first <= found[-1][1]:
            found[-1] = found[-1][0], max(found[-1][1], stop)
        else:
            found.append((first, stop))
    return found


def windows(edges, touched, runs):
    """Whole groups of pictures that hold a touched frame. None begins while loose captions are on screen."""
    found = []
    for first, stop in touched:
        a = bisect_right(edges, first)-1
        while a and (inside := next((lo for lo, hi in runs if lo < edges[a] < hi), None)) is not None:
            a = max(0, bisect_right(edges, inside)-1)
        first, stop = edges[a], edges[bisect_left(edges, stop)]
        while found and first <= found[-1][1]:
            before = found.pop()
            first, stop = min(first, before[0]), max(stop, before[1])
        found.append((first, stop))
    return found


# -- what a film was made from ------------------------------------------------------------------------------------

def _route(job):
    context = job.export_context
    native, effects = context.get('native_windows') or {}, context.get('effect_stream') or {}
    if not job.direct_video_graph or job.video_graph or job.edit_segments or job.composition_resolved:
        raise Unavailable('the pictures do not come from one FFmpeg graph')
    if any(context.get(name) for name in ('raw_video_input', 'cuda_effects_stream', 'transition_cuda', 'static_cpu',
                                          'static_cuda', 'static_ffmpeg', 'smart_gop_receipt')):
        raise Unavailable('this route cannot start in the middle of the film')
    if effects and not effects.get('sliceable'):
        raise Unavailable('the painted pictures come in one stream')
    if effects:
        try:
            _one_kind_of_picture(job)
        except Unavailable:
            raise Unavailable('painted pictures over recordings of another kind') from None

    def flags(spec):
        return [bool(spec.get(name)) for name in ('shader_gpu', 'geometry', 'mask', 'caption_guard', 'caption_layers',
                'caption_strip', 'caption_hwdecode', 'regular', 'underlay', 'matte')] + [spec.get('color'), spec.get('gpu_color')]
    parts = [[a, b, kind, local and flags(dict(local, caption_hwdecode=None))]
             for (a, b), (kind, _, local) in (native.get('windows') or {}).items()]
    return [bool(native), native and flags(native), parts, [effects.get(k) for k in ('spans', 'shield', 'width', 'height')],
            bool(context.get('damage_recovery')), context.get('decode_backend'), bool(context.get('_native_mask_mattes'))]


def _one_kind_of_picture(job):
    """Painted pictures are laid over the clips: in a graph that holds both, FFmpeg brings them to one format and one
    colour matrix. A window that shows only some of them is brought to another one, unless all are alike."""
    import av
    from .effect_stream import _input_color
    from .export_filtergraph import direct_video_layout
    graph = job.direct_video_graph
    layout = direct_video_layout(graph)
    if layout is None:
        raise Unavailable('the clips under the painted pictures are not known')
    pool = {a['asset_id']: a['canonical_source'] for a in graph.get('media_pool') or ()}
    kinds = set()
    for path in {pool[clip['asset_id']] for clip in (*layout['base'], *layout['layers'])}:
        stat = Path(path).stat()
        with av.open(path, timeout=4) as container:
            codec = container.streams.video[0].codec_context
            kinds.add((codec.format and codec.format.name, codec.color_range == 2, codec.colorspace == 2,
                       _input_color(path, stat.st_size, stat.st_mtime_ns)))
    if len(kinds) > 1 or any(kind[:2] != ('yuv420p', False) for kind in kinds):
        raise Unavailable('the recordings are of different kinds')


def _fonts(job):
    """Every font a caption can be drawn with: name, size and time of each file."""
    home = Path.home()
    if os.name == 'nt':
        folders = [Path(os.environ.get('WINDIR', r'C:\Windows'))/'Fonts',
                   Path(os.environ.get('LOCALAPPDATA') or home/'AppData/Local')/'Microsoft/Windows/Fonts']
    elif sys.platform == 'darwin':
        folders = [Path('/System/Library/Fonts'), Path('/Library/Fonts'), home/'Library/Fonts']
    else:
        folders = [Path('/usr/share/fonts'), Path('/usr/local/share/fonts'), home/'.local/share/fonts', home/'.fonts']
    folders.insert(0, Path(job.settings.font_directory or Path(__file__).resolve().parents[2]/'assets/fonts'))
    listed, waiting = [], [str(folder) for folder in folders]
    while waiting:
        folder = waiting.pop()
        try:
            with os.scandir(folder) as entries:     # on Windows this answers with size and time at once
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        waiting.append(entry.path)
                    else:
                        found = entry.stat()
                        listed.append((entry.path, found.st_size, found.st_mtime_ns))
        except OSError:
            listed.append((folder, None, None))
    return _digest(sorted(listed, key=lambda row: row[0]))


def film_key(ffmpeg, job, head):
    """Everything but the caption events. Two films with one key differ only where their captions do."""
    from ..diagnostics.build_identity import load_build_identity
    timeline, build = job.export_context['_film_timeline'], load_build_identity()
    return _digest([VERSION, timeline['graph'], [(path, _stamp(path)) for path in timeline['files']], asdict(job.settings),
                    str(job.start_seconds or 0), str(job.duration_seconds), _stamp(Path(ffmpeg).resolve()),
                    build.app_version, build.source_sha256, _fonts(job), _route(job), head])


def _supported(job):
    s = job.settings
    if s.output_kind != 'video' or s.container not in {'mp4', 'mov'} or s.codec not in {'h264', 'hevc'}:
        raise Unavailable('only H.264 and HEVC in MP4 or MOV can be continued')
    if s.quality_mode not in {'crf', 'cq'}:
        raise Unavailable('a bitrate target is shared out over the whole film')
    if not job.ass_path or not s.fps or not job.duration_seconds or s.encoder == 'auto':
        raise Unavailable('no captions, frame rate or length to compare')
    if '_film_timeline' not in job.export_context:
        raise Unavailable('the timeline of this export is not known')


def _table(path):
    """Digest of the sample tables: every size, time and keyframe of the film, without reading its pictures."""
    from .mp4_frame_clock import _boxes
    size = Path(path).stat().st_size
    with open(path, 'rb') as film:
        for kind, first, last in _boxes(film, 0, size):
            if kind == b'moov':
                film.seek(first)
                return sha256(film.read(last-first)).hexdigest()
    raise Unavailable('the film has no sample table')


def _shelf():
    from ..projects.studio_project import studio_data_root
    return studio_data_root()/'cache/finished-films'


def prepare(ffmpeg, job):
    """Before the encode: under which key this film will be remembered."""
    if not switched_on(job):
        return job
    try:
        _supported(job)
        head, _ = read_captions(job.ass_path)
        key = film_key(ffmpeg, job, head)
    except Exception as reason:     # whatever cannot be compared is exported as ever
        from .export_run_log import note_export
        note_export('film_reuse_fallback', dict(reason=str(reason)[:400]))
        key = ''
    return replace(job, export_context=dict(job.export_context, _film_key=key))


def remember(output, ffmpeg, job):
    """After publication. A film whose inputs moved while it was made is not remembered; no failure reaches the export."""
    key = job.export_context.get('_film_key')
    if not key:
        return
    try:
        from ..storage.atomic_files import write_text_atomic
        head, events = read_captions(job.ass_path)
        if film_key(ffmpeg, job, head) != key:
            return
        output = Path(output).resolve()
        receipt = dict(version=VERSION, film=str(output), stamp=_stamp(output), table=_table(output),
                       events=[[e.key, e.start, e.end, int(e.placed)] for e in events])
        shelf = _shelf()
        write_text_atomic(shelf/f'{key[:24]}-{uuid.uuid4().hex[:8]}.json', json.dumps(receipt, separators=(',', ':')))
        for old in sorted(shelf.glob('*.json'), key=lambda p: p.stat().st_mtime_ns)[:-KEPT_FILMS]:
            old.unlink(missing_ok=True)
    except Exception as error:      # derived data: the export has already succeeded
        from .export_run_log import note_export
        note_export('film_not_remembered', dict(reason=str(error)[:400]))


def _films(key):
    for path in sorted(_shelf().glob(f'{key[:24]}-*.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            receipt = json.loads(path.read_text('utf8'))
            if receipt['version'] == VERSION and tuple(receipt['stamp']) == _stamp(receipt['film']):
                yield Path(receipt['film']), tuple(receipt['stamp']), receipt['table'], [Event(k, a, b, bool(p)) for k, a, b, p in receipt['events']]
        except (OSError, ValueError, KeyError, TypeError):
            continue


def _edges(film, rate, count):
    """Frame numbers at which a group of pictures begins, and the end.

    In a film of closed groups every picture before a keyframe is also shown before it, so the number of a keyframe
    in the file is its number on screen. ``copy_run`` proves that for each group it copies.
    """
    import av
    from .smart_gop import _video
    with av.open(str(film), timeout=10) as mux:
        video, _, _ = _video(mux, rate)
        entries = video.index_entries
        keys = [i for i in range(len(entries)) if entries[i].is_keyframe]
        if len(entries) != count or video.frames != count or not keys or keys[0]:
            raise Unavailable('the last film has another number of pictures')
        return [*keys, count], len(mux.streams.audio), _tags(video.codec_context)


def _tags(codec):
    """``setparams`` for a black picture of this film. FFmpeg's own black says nothing about its colours."""
    said = dict(range=codec.color_range, colorspace=codec.colorspace, color_primaries=codec.color_primaries, color_trc=codec.color_trc)
    return ':'.join(f'{name}={int(value)}' for name, value in said.items() if value not in ((0,) if name == 'range' else (0, 2)))


# -- the export ---------------------------------------------------------------------------------------------------

def _split(spans, job):
    """Windows of the shader route must not cross the edges between its own runs."""
    native = job.export_context.get('native_windows') or {}
    if not native.get('shader_gpu') or native.get('windows'):
        return spans
    marks = sorted({edge for a, b, _ in native.get('runs') or () for edge in (a, b)})
    found = []
    for first, stop in spans:
        edges = [first, *(m for m in marks if first < m < stop), stop]
        found += [(c, min(c+8192, b)) for a, b in zip(edges, edges[1:]) for c in range(a, b, 8192)]
    return found


def inside(windows, first, last):
    """The part of a cut film's own plan that lies in [first, last)."""
    return {(max(a, first), min(b, last)): entry for (a, b), entry in windows.items() if a < last and b > first}


def plan(job):
    """(film, its stamp, spans for ``_render_segments``, touched frames, whether the film has sound, tags for its gaps)."""
    from .parallel_video_export import effect_partitions
    from .smart_gop import Run
    _supported(job)
    key = job.export_context.get('_film_key')
    if not key:
        raise Unavailable('the inputs of this export cannot be compared')
    _, events = read_captions(job.ass_path)
    rate = Fraction(str(job.settings.fps)).limit_denominator(100100)
    start = Fraction(str(job.start_seconds or 0))
    count = effect_partitions(job, rate, 1)[-1][1]
    # Without a mix in the timeline the sound of the recording itself is exported, if it has any.
    wanted = False if job.settings.audio_codec == 'none' else job.export_context.get('expected_output_audio')
    best, reasons = None, []
    for film, stamp, table, before in _films(key):
        try:
            spans, runs = caption_changes(before, events)
            touched = touched_frames(spans, start, rate, count)
            if not touched:
                best, reasons = None, ['the captions are the same: a film is made anew, never copied as a whole']
                break
            if best and sum(b-a for a, b in touched) >= best[0]:
                continue
            if _table(film) != table:
                raise Unavailable('the last film was changed')
            edges, sound, tags = _edges(film, rate, count)
            loose = [((Fraction(a, 100)-start)*rate-1, (Fraction(b, 100)-start)*rate+1) for a, b in runs]
            made = windows(edges, touched, loose)
            best = sum(b-a for a, b in touched), film, stamp, touched, made, sound, tags
        except (ValueError, OSError) as reason:
            reasons.append(str(reason))
    if not best:
        raise Unavailable(reasons[0] if reasons else 'no last film of this timeline with these settings')
    _, film, stamp, touched, made, sound, tags = best
    if sound > 1 or (wanted is not None and bool(sound) != bool(wanted)):
        raise Unavailable('the sound of the last film does not fit')
    if sum(b-a for a, b in made) > WORTH_IT*count:
        raise Unavailable('most of the film has to be encoded')
    made = _split(made, job)
    if len(made) > MOST_WINDOWS:
        raise Unavailable('the changes are spread over too many places')
    spans, at = [], 0
    for first, stop in made:
        if at < first:
            spans.append(Run(at, first, at))
        spans.append(Run(first, stop))
        at = stop
    if at < count:
        spans.append(Run(at, count, at))
    try:
        _one_kind_of_picture(job)
    except Unavailable:
        tags = ''               # what a window needs is then not known; begun in a gap it will not fit the film
    return film, stamp, spans, touched, bool(sound), tags


def attempt(ffmpeg, job, *, progress=None, cancelled=None, trace=None):
    """The finished film, or None: then the caller renders the whole film."""
    from .export_run_log import note_export
    from .parallel_video_export import SourceChanged, render_parallel_native, requested_segments
    if not switched_on(job):
        return None
    try:
        import av  # noqa: F401  (packets are read and joined with it)
        film, stamp, spans, touched, sound, black_tags = plan(job)
        rate = float(job.settings.fps)
        encoded = [s for s in spans if s.source is None]
        pictures = sum(s.stop-s.first for s in encoded)
        copied = spans[-1].stop-pictures
        report = dict(film=str(film), encoded_frames=pictures, copied_frames=copied, windows=len(encoded),
                      touched=touched[:50], sound='kept' if sound else 'none')
        note_export('film_reuse', report)
        if progress:
            progress({'notice': f'只有部分字幕改过：重新压制其中 {len(encoded)} 段（约 {pictures/rate:.0f} 秒），'
                                f'其余 {copied/rate:.0f} 秒沿用上一部成片。'})
        smart = dict(path=film, spans=spans, identity=stamp, touched=touched, sound=sound, last_film=True, black_tags=black_tags)
        lanes = min(len(encoded), requested_segments(job) or 2)
        context = dict(job.export_context, smart_gop=smart, parallel_decision=dict(
            segments=lanes, reason='only the groups of pictures a changed caption touches are encoded'))
        result = render_parallel_native(ffmpeg, replace(job, export_context=context, preview_callback=None),
                                        progress=progress, cancelled=cancelled, trace=trace)
        job.completion_metadata['last_film_reused'] = report
        return result
    except (InterruptedError, SourceChanged):
        raise
    except Exception as reason:
        if job.completion_metadata.get('published_monotonic') or (cancelled and cancelled()):
            raise
        note_export('film_reuse_fallback', dict(reason=str(reason)[:400]))
        return None


def require_same_film(smart):
    if _stamp(smart['path']) != smart['identity']:
        raise Unavailable('the last film changed while this one was made')


def kept_sound(ffmpeg, smart, folder):
    """The packets of the last film's sound, untouched: the mix is the same."""
    path = Path(folder)/'kept-audio.mp4'
    return dict(path=path, mode='kept', codec='copy', reason='same mix and settings as the last film',
                command=[str(ffmpeg), '-hide_banner', '-loglevel', 'level+info', '-xerror', '-y', '-i', str(smart['path']),
                         '-map', '0:a:0', '-vn', '-c:a', 'copy', '-progress', 'pipe:1', '-nostats', str(path)])


def _planes(frame):
    import numpy as np
    bits = frame.format.components[0].bits
    kind, scale, planes = np.dtype('<u2' if bits > 8 else 'u1'), np.float32(255/(2**bits-1)), []
    for plane in frame.planes[:3]:      # read as they lie in memory: PyAV has no array for most 10-bit pictures
        rows = np.frombuffer(plane, kind).reshape(plane.height, -1)[:, :plane.width]
        step = 2 if plane.width == frame.width else 1
        planes.append(rows[::step, ::step]*scale)       # new, small arrays: the frame itself is let go
    return planes


def _tones(plane, size=8):
    """Means of small blocks: what a colour is, without what the encoder did to its details."""
    height, width = (n//size for n in plane.shape)
    return plane[:height*size, :width*size].reshape(height, size, width, size).mean((1, 3))


def _pictures(path, first, count, rate):
    import av
    from .smart_gop import _video
    with av.open(str(path), timeout=10) as mux:
        video, _, step = _video(mux, rate)
        if first:
            mux.seek(first*step, stream=video, backward=True)
        found = {}
        for frame in mux.decode(video):
            number = frame.pts//step
            if number >= first:
                found[number-first] = _planes(frame)
            if len(found) == count or number > first+count:
                break
    return found


def check_windows(smart, files, rate, cancelled=None, most=8):
    """A new window must continue the old film: same picture at the same place, same colours.

    The first pictures of a window are normally those no changed caption touches, so both films show them. Catches a
    route that starts one picture early or late, or that reads or writes colours in another way than it did before.
    ``files``: {(first, last): encoded part}; the shader and cut routes may split one window into several parts.
    """
    from .export_validation import _check_cancelled
    checked = 0
    for span in smart['spans']:
        if span.source is not None or checked == most:
            continue
        path = next(path for (first, _), path in files.items() if first == span.first)
        free = min([span.stop, *(max(a, span.first) for a, b in smart['touched'] if b > span.first)])-span.first
        free = min(free, 3, *(last-first for first, last in files if first == span.first))
        if not free:
            continue
        _check_cancelled(cancelled)
        old, new = _pictures(smart['path'], span.first, free+1, rate), _pictures(path, 0, free, rate)
        if len(new) != free or any(i not in old for i in range(free)):
            raise Unavailable('the pictures of a window cannot be compared with the last film')

        def apart(shift):
            pairs = [(old[i+shift], new[i]) for i in range(free) if i+shift in old and 0 <= i+shift]
            return sum(float(abs(a[0]-b[0]).mean()) for a, b in pairs)/len(pairs) if pairs else None
        here = apart(0)
        for shift in (-1, 1):
            there = apart(shift)
            if there is not None and here > there*1.2+.3:
                raise Unavailable(f'a window is one picture off at {span.first}')
        # Two encodes of one picture lie below 1 at the usual qualities; a wrong matrix or range moves 5 to 15 of 255.
        for i in range(free):
            for a, b in zip(old[i], new[i]):
                if float(abs(_tones(a)-_tones(b)).mean()) > 2.5:
                    raise Unavailable(f'the colours of a window differ at {span.first+i}')
        checked += 1
    return checked
