"""Several output frames of one export painted side by side, handed over in their order (2026-12-11, motion M5).

Films are decoded in order by one thread. The rest of a frame (content layers, keying, masks, colour, effects,
composition) needs nothing of the frame before it, so whole frames go to a few painters: the kernels, NumPy and
OpenCV let go of the interpreter while they work, only ``QPainter`` does not. Every frame is painted by the same
code as with one painter, so its bytes are the same.

Only an export the user waits for asks for a crew (``plan['crew']``); caches and nests drawn while somebody edits
keep to one painter.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import os

#: More painters than this mostly wait for each other at ``QPainter``, and the window of the app with them.
MOST = 6
#: Layers of one frame drawn at a time where frames have to be painted one after another.
HANDS = 4
#: Pictures a frame being painted needs besides its layers: float copies in the effects, the result, the guard.
WORKING = 16
_MOST_BYTES = 3*1024**3


def painters(plan, layers):
    """How many frames to paint at a time. ``plan['crew']``: how many exports share this computer (0: no crew)."""
    sharing = int(plan.get('crew') or 0)
    if sharing < 1:
        return 1
    from ..system.memory_budget import memory_status
    frame = plan['width']*plan['height']*4*(layers+WORKING)
    room = min(_MOST_BYTES, memory_status()['available']//3)//sharing
    return max(1, min(MOST, (os.cpu_count() or 2)//2//sharing, room//frame))


def busiest(clips):
    """The most layers there are at one moment."""
    ends = sorted([(clip['timeline_in_ms'], 1) for clip in clips]+[(clip['timeline_out_ms'], -1) for clip in clips])
    most = now = 0
    for _at, step in ends:
        now += step
        most = max(most, now)
    return most


def ordered(indices, read, paint, count, over):
    """``paint(number, read(index))`` of every index, in order. ``read`` is called in order by one thread.

    One painter works on the caller's thread with one frame read ahead; ``count`` painters have a thread each, and
    one more frame than that is on its way. What goes wrong with a frame is raised in its turn. ``over`` is set when
    the frames still on their way are no longer wanted."""
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='effect-decode') as reader:
        if count < 2:
            waiting = deque()
            for number, index in enumerate(indices):
                waiting.append((number, reader.submit(read, index)))
                if len(waiting) > 1:
                    number, frame = waiting.popleft()
                    yield paint(number, frame.result())
            for number, frame in waiting:
                yield paint(number, frame.result())
            return
        crew = ThreadPoolExecutor(max_workers=count, thread_name_prefix='effect-paint')
        waiting = deque()

        def start(number, index):
            frame = read(index)
            return None if over.is_set() else crew.submit(paint, number, frame)
        try:
            for number, index in enumerate(indices):
                waiting.append(reader.submit(start, number, index))
                # The first frame on its own: what is loaded or set up at its first use is ready for the others.
                if number == 0 or len(waiting) > count:
                    yield waiting.popleft().result().result()
            while waiting:
                yield waiting.popleft().result().result()
        finally:
            over.set()
            reader.shutdown(cancel_futures=True)
            crew.shutdown(cancel_futures=True)
