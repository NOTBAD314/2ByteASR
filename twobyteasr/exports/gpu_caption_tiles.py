"""Rasterize the authored ASS with libass. Only changing caption ROIs reach the GPU."""
from fractions import Fraction
from pathlib import Path
import io
import math
import re
import struct

import numpy as np
from PIL import Image

from .native_frame_windows import NativeRouteUnavailable


def samples(path, start, rate, count):
    from .foreground_ass import dialogue_intervals
    spans = dialogue_intervals(path)
    if spans is None:
        raise NativeRouteUnavailable('unrecognised ASS event clock')
    text = Path(path).read_text(encoding='utf-8-sig')
    events = []
    pictures = []
    fields = []
    for line in text.splitlines():
        kind,_,value = line.strip().partition(':')
        if kind.lower()=='format':
            fields=[key.strip().lower() for key in value.split(',')]
        elif kind.lower()=='dialogue' and 'text' in fields:
            row=value.split(',',len(fields)-1)
            events.append((row[fields.index('text')], row[fields.index('effect')].strip() if 'effect' in fields else ''))
            # Scoped to this script and raster size. Keep every visual field,
            # including layer, margins, explicit overrides and style name.
            pictures.append(tuple((k, v) for k, v in zip(fields, row) if k not in ('start', 'end')))
    if len(events)!=len(spans):
        raise NativeRouteUnavailable('ASS event layout requires libass streaming')
    timed = re.compile(r'\\(?:t\(|fad[e]?\(|move\(|[kK][fot]?\d)|,(?:Banner|Scroll)\s*;',re.I)
    changes = {}
    animated = set()
    for i,(lo,hi) in enumerate(spans):
        first = max(0, math.ceil((Fraction(lo,100)-start)*rate))
        last = min(count, math.ceil((Fraction(hi,100)-start)*rate))
        if last <= first:
            continue
        if events[i][1] or timed.search(events[i][0]):
            animated.add(i)
        changes.setdefault(first,[]).append((i,True))
        changes.setdefault(last,[]).append((i,False))
    seen, active, result = {}, set(), []
    for i in range(count):
        for key,on in changes.get(i,()):
            (active.add if on else active.discard)(key)
        signature = tuple(sorted(active))
        if len(signature) == 1 and r'\pos(' in events[signature[0]][0]:
            # Explicitly placed, static singletons cannot be moved by collisions.
            signature = ('placed', pictures[signature[0]])
        result.append(None if not active else i if animated & active else seen.setdefault(signature,i))
    return result


def tiles(ffmpeg, ass_path, ass_filter, start, rate, count, width, height, cancelled, *, mapping=None):
    from ..system.processes import popen_hidden_subprocess
    import subprocess
    import time
    if mapping is None:
        mapping = samples(ass_path,start,rate,count)
    unique = sorted({i for i in mapping if i is not None})
    images = {}
    if not unique:
        return [None] * len(mapping)
    from .gpu_caption_strip import any_of
    from itertools import groupby
    from tempfile import TemporaryDirectory, TemporaryFile
    from threading import Event, Thread
    from .native_frame_windows import _caption_clock
    # One libass instance for this window. A filter script keeps a sparse,
    # long selection off the Windows command line.
    lo = unique[0]
    ranges = []
    for _, group in groupby(enumerate(unique), key=lambda pair:pair[1]-pair[0]):
        run = [i-lo for _, i in group]
        ranges.append(f'between(n,{run[0]},{run[-1]})' if len(run)>1 else f'eq(n,{run[0]})')
    clock = _caption_clock(start+lo/rate,rate)
    graph = f"{clock},select='{any_of(ranges)}',{ass_filter}:alpha=1,setpts=N/({rate}*TB)"
    with TemporaryDirectory(prefix='caption-tiles-') as folder, TemporaryFile() as errors:
        script = Path(folder) / 'tiles.ffgraph'
        script.write_text(graph, encoding='utf-8')
        cmd = [str(ffmpeg),'-hide_banner','-v','error','-nostdin','-f','lavfi','-i',
               f'color=black@0:s={width}x{height}:r={rate},format=rgba','-/filter:v',str(script),
               '-frames:v',str(len(unique)),'-fps_mode','passthrough','-threads','1',
               '-c:v','png','-compression_level','1','-f','image2pipe','pipe:1']
        proc = popen_hidden_subprocess(cmd,stdout=subprocess.PIPE,stderr=errors,
                                      purpose='GPU caption coverage tiles')
        done = Event()
        failed = []
        last_progress = [time.monotonic()]

        def read_frames():
            allocated = 0
            tiles_by_pixels = {}
            previous_png = previous_index = None
            try:
                for i in unique:
                    png = bytearray(proc.stdout.read(8))
                    if png != b'\x89PNG\r\n\x1a\n':
                        raise NativeRouteUnavailable('missing subtitle raster')
                    while True:
                        header = proc.stdout.read(8)
                        if len(header) != 8:
                            raise NativeRouteUnavailable('incomplete subtitle raster')
                        size,kind = struct.unpack('>I4s',header)
                        if size + len(png) > width*height*8 + 1024*1024:
                            raise NativeRouteUnavailable('invalid subtitle raster extent')
                        data = proc.stdout.read(size+4)
                        if len(data) != size+4:
                            raise NativeRouteUnavailable('truncated subtitle raster')
                        png.extend(header)
                        png.extend(data)
                        if kind == b'IEND':
                            break
                    # A hold inside a timed event can repeat the entire raster.
                    # Compare only after reading and validating all PNG chunks.
                    if png == previous_png:
                        images[i] = images.get(previous_index)
                        last_progress[0] = time.monotonic()
                        continue
                    previous_png, previous_index = png, i
                    with Image.open(io.BytesIO(png)) as image:
                        rgba = image.convert('RGBA')
                        bounds = rgba.getchannel('A').getbbox()
                        if bounds:
                            # Motion can change placement without changing the glyphs.
                            # The atlas uses tile identity. Share only exact, immutable
                            # RGBA in this window, keeping each frame's own bounds.
                            crop = rgba.crop(bounds)
                            pixels = crop.tobytes()
                            key = crop.size, pixels
                            tile = tiles_by_pixels.get(key)
                            if tile is None:
                                allocated += len(pixels)
                                if allocated > 24*1024**2:
                                    raise NativeRouteUnavailable('animated caption tiles exceed the window budget')
                                tile = np.frombuffer(pixels, np.uint8).reshape(crop.height, crop.width, 4)
                                tiles_by_pixels[key] = tile
                            images[i] = (bounds[:2],tile)
                    last_progress[0] = time.monotonic()
            except Exception as exc:
                failed.append(exc)
            finally:
                done.set()

        reader = Thread(target=read_frames, name='libass-window-tiles', daemon=True)
        reader.start()
        try:
            while not done.wait(.08):
                if cancelled and cancelled():
                    raise InterruptedError('已取消字幕准备')
                if time.monotonic()-last_progress[0] > 45:
                    raise NativeRouteUnavailable('libass tile preparation timed out')
            if failed:
                raise failed[0]
            if proc.wait(timeout=5):
                errors.seek(0)
                raise NativeRouteUnavailable(errors.read()[-500:].decode(errors='replace'))
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
            reader.join(timeout=2)
            proc.stdout.close()
    return [images.get(index) for index in mapping]
