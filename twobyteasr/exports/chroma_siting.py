"""Where swscale reads the colour samples of a film: on the even column (H.264 and HEVC unless they say otherwise) or between two columns.

The processor route converts every picture with swscale, which honours what the film's header says. The kernel ``nv12_to_bgra`` has both
places. Which one a film needs is not read from a tag but asked of swscale: the film's first picture keeps its header and gets noise for its
content, swscale converts it, and the kernel's arithmetic for one of the places gives the same bytes.
"""
from functools import lru_cache

import numpy as np

ROWS = 64       # noise tells the places apart within a few pixels


def converted(luma, u, v, integers, left, rows):
    """``nv12_to_bgra`` of cuda_effect_kernels.cu for the first ``rows``, without alpha."""
    offset, gain, red, green_v, green_u, blue = integers
    height, width = u.shape
    x, row = np.arange(width * 2), np.arange(rows)
    odd = x & 1
    side = np.clip((x >> 1) + np.where(odd | left, 1, -1), 0, width - 1)
    mine = np.where(odd, 64, 128) if left else 96
    near = np.clip((row >> 1) + np.where(row & 1, 1, -1), 0, height - 1)

    def across(samples):
        return samples[:, x >> 1] * mine + samples[:, side] * (128 - mine)

    def between(plane):
        plane = plane.astype(np.int64)
        return (across(plane[row >> 1]) * 3072 + across(plane[near]) * 1024 - (128 << 19) + 512) >> 10
    u, v = between(u), between(v)
    base = (luma[:rows].astype(np.int64) * 512 - offset) * gain + (1 << 21)
    return (np.stack([base + u * blue, base + v * green_v + u * green_u, base + v * red], -1) >> 22).clip(0, 255).astype(np.uint8)


@lru_cache(maxsize=32)
def left_of_film(path, size, mtime):
    """1: on the even column, 0: between two columns, None: neither gives what swscale gives. The last two arguments name the file's state."""
    import av
    from ..playback.video_decode_worker import display_bgra, sdr_matrix
    from .cuda_effect_route import conversion_integers
    with av.open(path, timeout=4) as box:
        frame = next(box.decode(video=0))
    noise, planes = np.random.default_rng(3), []
    for plane in frame.planes:              # the decoder is gone, nobody else reads this picture
        pixels = np.frombuffer(plane, np.uint8).reshape(plane.height, plane.line_size)
        pixels[:] = noise.integers(16, 236, pixels.shape, np.uint8)
        planes.append(pixels[:, :plane.width])
    width, height, pixels = display_bgra(frame, 1., (frame.width, frame.height), copy=False)
    rows = min(ROWS, height)
    wanted = np.frombuffer(pixels, np.uint8).reshape(height, width, 4)[:rows, :, :3]
    integers = conversion_integers(sdr_matrix(frame.colorspace, frame.height), frame.color_range)
    return next((left for left in (1, 0) if np.array_equal(converted(*planes, integers, left, rows), wanted)), None)
