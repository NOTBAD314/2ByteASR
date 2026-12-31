"""Plain captions while the picture stays in the NVIDIA card's memory. Experimental, switched off.

The usual route decodes every frame on the CPU, lets libass draw on it and
uploads it whole to the encoder. Here the card decodes and encodes; only the
rectangle the captions can reach is copied to system memory, drawn on by the
same libass filter over the same pixels, and copied back.

Do not switch it on for users (measured 2026-12-08, see
docs/exec-plans/active/2026-12-07-export-speed.md, item 3):
- in three of five measured runs, one frame of 1797 came out with pixels from a
  neighbouring frame (FFmpeg's CUDA filters start their copies without waiting
  for them, and the decoder may already be reusing the surface);
- it was not faster than the usual route on the machine it was measured on;
- the finished file loses the source's colour primaries and transfer tags.

Any doubt (animated captions that would need too many samples, a rectangle
covering most of the picture, an FFmpeg build without the CUDA filters, a
failed start) keeps or restores the usual route.
"""
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import os
import re
import time

from .export_acceleration import card_route_rests, note_card_failure

# Off: see the three findings above. A job's export_context['caption_strip'] or the environment
# switch turns it on for a measurement.
DEFAULT_ENABLED = False
SWITCH = 'TWOBYTEASR_CAPTION_STRIP'     # 0 / 1 overrides the default without a rebuild
MAX_SAMPLES = 1500                      # distinct caption pictures measured before the export starts
MAX_AREA = .5                           # of the frame; a larger rectangle saves too little
MARGIN = 4
_failed = {}
_BOX = re.compile(r'x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+)')


def enabled(job):
    choice = job.export_context.get('caption_strip')
    if choice is None:
        value = os.environ.get(SWITCH, '').strip().lower()
        choice = DEFAULT_ENABLED if not value else value in ('1', 'true', 'on', 'yes')
    return bool(choice)


@lru_cache(maxsize=8)
def _filters_present(binary, mtime_ns):
    from ..system.processes import run_hidden_subprocess
    import subprocess
    try:
        listing = run_hidden_subprocess([binary, '-hide_banner', '-filters'], purpose='caption strip filter check',
                                        capture_output=True, timeout=10).stdout.decode('utf8', 'replace')
    except (OSError, subprocess.SubprocessError):
        return False
    names = {row.split()[1] for row in listing.splitlines() if len(row.split()) > 2}
    return {'overlay_cuda', 'scale_cuda', 'hwupload_cuda', 'hwdownload'} <= names


def remember_failure(ffmpeg):
    note_card_failure(_failed, ffmpeg)


def even_rectangle(box, width, height):
    """Grow a pixel box by the margin to even edges inside the frame: (x, y, w, h)."""
    left, top, right, bottom = box
    x = max(0, left - MARGIN) & ~1
    y = max(0, top - MARGIN) & ~1
    right = min(width & ~1, (right + MARGIN + 2) & ~1)
    bottom = min(height & ~1, (bottom + MARGIN + 2) & ~1)
    # The GPU scaler that makes the empty strip needs a sensible minimum.
    if right - x < 64:
        x = max(0, min(x, (width & ~1) - 64))
        right = min(width & ~1, x + 64)
    if bottom - y < 32:
        y = max(0, min(y, (height & ~1) - 32))
        bottom = min(height & ~1, y + 32)
    return x, y, right - x, bottom - y


def any_of(terms):
    """The sum of these FFmpeg expressions. Its parser goes one level deeper with every ``+`` and gives up after a hundred
    ("Cannot allocate memory"), so a long list is halved into brackets."""
    if len(terms) <= 50:
        return '+'.join(terms)
    middle = len(terms) // 2
    return f'({any_of(terms[:middle])})+({any_of(terms[middle:])})'


def rectangle(ffmpeg, ass_path, ass_filter, start, rate, count, width, height):
    """The even rectangle that holds every caption pixel of these frames, or None.

    libass itself draws each distinct caption picture once on a transparent
    frame; FFmpeg reports where its alpha is non-zero. Raises
    NativeRouteUnavailable for a script this sampling does not understand.
    """
    from ..system.processes import run_hidden_subprocess
    from .gpu_caption_tiles import samples
    from .native_frame_windows import _caption_clock
    from itertools import groupby
    from tempfile import TemporaryDirectory
    import subprocess
    mapping = samples(ass_path, start, rate, count)
    unique = sorted({i for i in mapping if i is not None})
    if not unique or len(unique) > MAX_SAMPLES:
        return None
    lo = unique[0]
    ranges = []
    for _, group in groupby(enumerate(unique), key=lambda pair: pair[1] - pair[0]):
        run = [i - lo for _, i in group]
        ranges.append(f'between(n,{run[0]},{run[-1]})' if len(run) > 1 else f'eq(n,{run[0]})')
    # The source frames are tiny; only the selected ones are enlarged for libass.
    graph = (f"{_caption_clock(start + lo / rate, rate)},select='{any_of(ranges)}',"
             f"scale={width}:{height}:flags=neighbor,setsar=1,format=rgba,{ass_filter}:alpha=1,"
             "format=rgba,alphaextract,format=gray,bbox=min_val=1")
    with TemporaryDirectory(prefix='caption-strip-') as folder:
        script = Path(folder) / 'box.ffgraph'
        script.write_text(graph, encoding='utf-8')
        command = [str(ffmpeg), '-hide_banner', '-v', 'info', '-nostdin', '-f', 'lavfi', '-i',
                   f'color=black@0:s=16x16:r={rate},format=rgba', '-/filter:v', str(script),
                   '-frames:v', str(len(unique)), '-fps_mode', 'passthrough', '-threads', '1', '-f', 'null', '-']
        try:
            done = run_hidden_subprocess(command, purpose='caption strip rectangle', capture_output=True,
                                         timeout=20 + len(unique) * .1)
        except (OSError, subprocess.SubprocessError):
            return None
    if done.returncode:
        return None
    boxes = [tuple(map(int, found.groups())) for found in _BOX.finditer(done.stderr.decode('utf8', 'replace'))]
    if not boxes:
        return None
    left, right = min(b[0] for b in boxes), max(b[1] for b in boxes)
    top, bottom = min(b[2] for b in boxes), max(b[3] for b in boxes)
    x, y, w, h = even_rectangle((left, top, right, bottom), width, height)
    if w * h > MAX_AREA * width * height:
        return None
    return x, y, w, h


def planned(job, spec, ass_filter):
    """Decide once per export; the same rectangle serves every parallel part. Never raises."""
    from .export_run_log import note_export
    from .native_frame_windows import NativeRouteUnavailable
    binary = Path(spec['device_key'][0])
    reason = ''
    try:
        if not enabled(job):
            return None
        if card_route_rests(_failed, binary):
            reason = 'a recent start of this route failed'
        elif not _filters_present(str(binary), binary.stat().st_mtime_ns):
            reason = 'this FFmpeg build has no CUDA overlay filters'
        else:
            rate = Fraction(str(spec['fps'])).limit_denominator(100100)
            start = Fraction(str(job.start_seconds or 0))
            count = int(-(-Fraction(str(job.duration_seconds)) * rate // 1))
            began = time.perf_counter()
            box = rectangle(binary, job.ass_path, ass_filter, start, rate, count, spec['width'], spec['height'])
            if box:
                note_export('caption_strip', dict(rectangle=box, seconds=round(time.perf_counter() - began, 3)))
                return box
            reason = 'no usable caption rectangle (none shown, too many animated samples, or too large)'
    except NativeRouteUnavailable as error:
        reason = str(error)
    except (OSError, ValueError, ArithmeticError) as error:
        reason = f'{type(error).__name__}: {error}'
    note_export('caption_strip_skipped', dict(reason=reason))
    return None


def chain(index, box, width, height, frames, rate, clock, ass_filter):
    """Filter text for one window: returns (filters, output label)."""
    x, y, w, h = box
    tag = f'cs{index}'
    return [
        f'[{index}:v:0]trim=end_frame={frames},{clock},split=3[{tag}main][{tag}seed][{tag}full]',
        # A negative offset copies exactly this rectangle onto the strip-sized frame: a crop on the card.
        f'[{tag}seed]scale_cuda={w}:{h}:interp_algo=nearest[{tag}blank]',
        f'[{tag}blank][{tag}full]overlay_cuda=x={-x}:y={-y},hwdownload,format=nv12,'
        f'pad={width}:{height}:{x}:{y},{ass_filter},crop={w}:{h}:{x}:{y},hwupload_cuda[{tag}strip]',
        # overlay_cuda writes into a frame from its main input's pool. The decoder's and the GPU scaler's
        # pools are padded (1088 rows for 1080) and the encoder would take that height, so the picture is
        # first laid on a frame of the exact size: uploaded once, then repeated on the card. It carries
        # the frame rate too, which the result inherits.
        f'color=black:s={width}x{height}:r={rate},format=nv12,hwupload_cuda,loop=loop=-1:size=1:start=0,'
        f'trim=end_frame={frames},{clock}[{tag}canvas]',
        f'[{tag}canvas][{tag}main]overlay_cuda=x=0:y=0[{tag}base]',
    ], f'[{tag}base][{tag}strip]overlay_cuda=x={x}:y={y},setpts=PTS-STARTPTS'


INPUT = ['-init_hw_device', 'cuda=sourcegpu:0,primary_ctx=1', '-filter_hw_device', 'sourcegpu', '-hwaccel_device', 'sourcegpu',
         '-threads', '1', '-hwaccel', 'cuda', '-hwaccel_output_format', 'cuda']
