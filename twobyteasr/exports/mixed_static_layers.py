"""Use the normal libass clock and Qt stills as one bounded CUDA caption timeline."""
from fractions import Fraction
from pathlib import Path
import re

from .cut_frames import HALF, frame_count
from .native_frame_windows import NativeRouteUnavailable


def _straight(tile):
    # libass drawn onto transparent black produces premultiplied RGB. The
    # sparse PNG compositor and CUDA lane take straight RGBA. Round only once.
    import numpy as np
    from PIL import Image
    alpha = tile[:, :, 3:4].astype(np.uint16)
    pixels = tile.copy()
    rgb = tile[:, :, :3].astype(np.uint16)
    pixels[:, :, :3] = np.minimum(255, (rgb * 255 + alpha // 2) // np.maximum(alpha, 1))
    return Image.fromarray(pixels)


def _native_layers(frames, folder, rate, cancelled):
    # The tile loader interns exact bytes. Keep placements separate, even
    # when a repeated picture has moved. Runs are half-open OUTPUT frames.
    images = {}
    layers = []
    previous = None
    for i, item in enumerate(frames):
        if cancelled and cancelled():
            raise InterruptedError('已取消字幕准备')
        if item is None:
            previous = None
            continue
        (x, y), tile = item
        key = (x, y, id(tile))
        if previous == key:
            layers[-1].update(last_frame=i + 1, end=float((i + 1) / rate))
            continue
        previous = key
        if id(tile) not in images:
            path = folder / f'native-{len(images)}.png'
            with _straight(tile) as image:
                image.save(path, compress_level=1)
            images[id(tile)] = path
        h, w = tile.shape[:2]
        layers.append(dict(path=images[id(tile)], bounds=(x, y, x+w, y+h),
                           start=float(i/rate), end=float((i+1)/rate), first_frame=i, last_frame=i+1))
    return layers


def mixed_timeline(ffmpeg, ass, ass_filter, layers, folder, width, height, fps, start, duration, cancelled):
    from .gpu_caption_layers import MAX_STATES
    from .gpu_caption_tiles import samples, tiles
    from .static_caption_timeline import build_caption_timeline

    rate = Fraction(str(fps)).limit_denominator(100100)
    count = frame_count(duration, rate)
    clock = Fraction(str(start)) + HALF
    if count > 1_500_000 or width * height > 4096 * 2160:
        raise NativeRouteUnavailable('mixed caption timeline exceeds the preparation budget')
    if re.search(r'\\(?:t\(|fad[e]?\(|move\(|k[oft]?\d)|,(?:Banner|Scroll)\s*;',
                 Path(ass).read_text('utf-8-sig'), flags=re.I):
        raise NativeRouteUnavailable('timed ASS requires per-frame rendering')
    mapping = samples(ass, clock, rate, count)
    if len(set(mapping) - {None}) > MAX_STATES:
        raise NativeRouteUnavailable('too many distinct native caption pictures')
    # Limit decoded tiles before constructing the combined PNG schedule. In
    # particular never overwrite the advanced-only manifest used on fallback.
    frames = tiles(ffmpeg, ass, ass_filter, clock, rate, count, width, height, cancelled, mapping=mapping)
    folder = Path(folder) / 'mixed'
    folder.mkdir()
    ordinary = _native_layers(frames, folder, rate, cancelled)
    if not ordinary:
        raise NativeRouteUnavailable('no visible native caption raster')
    # The normal graph draws ASS on the source before compositing Qt images.
    return build_caption_timeline([*ordinary, *layers], folder, fps=fps, duration=duration,
                                  origin=round(start * 1000) / 1000, cancelled=cancelled)
