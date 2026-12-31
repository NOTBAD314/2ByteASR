"""How far before the asked time the player must begin to read, so that an exact seek is exact.

A transport stream has no index. The demuxer lands at some packet before the asked time, not at a key picture, and
drawing can only begin at the next one: 14 of 20 seeks showed a picture up to 1.3 s too late (2026-12-26). Beginning
one key distance earlier always meets a key picture in time. Files with an index keep the player's own margin.
"""
from __future__ import annotations

from functools import lru_cache
import os
import time

WITHOUT_INDEX = frozenset({'.ts', '.mts', '.m2ts', '.m2t', '.mpg', '.mpeg', '.vob'})
LEAST, MOST = 2.5, 12.


def option(path) -> dict:
    if os.path.splitext(path)[1].lower() not in WITHOUT_INDEX:
        return {}
    try:
        info = os.stat(path)
    except OSError:
        return {}
    return {'hr-seek-demuxer-offset': f'{_margin(str(path), info.st_size, info.st_mtime_ns):.2f}'}


@lru_cache(maxsize=32)
def _margin(path, size, modified) -> float:
    """The longest distance between two key pictures of the first 12 s, read without decoding for at most 0.3 s."""
    import av
    until, first, last, longest = time.monotonic() + .3, None, None, 0.
    try:
        with av.open(path) as source:
            for packet in source.demux(source.streams.video[0]):
                if packet.pts is None:
                    continue
                at = float(packet.pts * packet.time_base)
                first = at if first is None else first
                if packet.is_keyframe:
                    longest, last = max(longest, at - last if last is not None else 0.), at
                if at - first > MOST or time.monotonic() > until:
                    break
    except Exception:       # whatever it is, the player will say so itself
        return MOST
    return min(MOST, max(LEAST, longest + .5)) if longest else MOST
