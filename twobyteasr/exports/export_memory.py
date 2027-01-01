"""How much of an export may run at once in the main memory that is free. TWOBYTEASR_EXPORT_MEMORY=0 goes back to the older rule.

Numbers in, a decision out. Nothing here reads the computer, so a full computer can be tested without filling one.

The older rule in ``static_caption_cuda.capacity`` keeps 1 GiB back and asks half a GiB for each lane: below 1.5 GiB free it leaves the card.
What it guards is right, what it does then is not: the processor's route takes MORE main memory than one lane on the card, and more with
every cut in the film, for four to eight times as long (research/render-night/README.md has the measurements). So the steps are:

1. ``lanes``   as many as asked for, while ``KEEP`` for each of them stays free for everything else on the computer;
2. ``fewer``   fewer lanes, down to one;
3. ``none``    not even one fits: the card is refused with ``memory``. The lanes live in the application's own process, so it is
   never filled to the last byte, although no other way takes less.

An export that runs out of main memory on the way starts again with one lane fewer (``parallel_video_export.session_exhausted``).
The processor's route, whatever led there, opens every cut of the film at once. When that would not fit it draws the film in batches of
``BATCH`` cuts, one after another, so its need no longer grows with the film (``open_at_once``).
What a lane needs of the card's own memory is a separate limit and stays with ``capacity``.
"""
import os

SWITCH = 'TWOBYTEASR_EXPORT_MEMORY'
MIB = 1 << 20
KEEP = 256 * MIB            # stays free for each lane: 1 GiB beside four, a quarter beside one
HD = 1920 * 1080
# Measured 2026-12-25: one lane at 1080p, with the caption painter and the sound mix; then the same at 4K. 2027-01-01: every further
# lane, which has a CUDA context of its own.
# With 740 MiB one lane at 1080p finished every time, with 690 every other time, with 640 never.
FIRST, MORE = 760 * MIB, 280 * MIB
FIRST_4K, MORE_4K = 1240 * MIB, 680 * MIB
PROCESS = 512 * MIB          # a second process with half of the lanes (``lane_process``): Python, PyAV, Qt and the card's driver
SLOW, SLOW_CUT = 800 * MIB, 28 * MIB            # the processor's route at 1080p, and every cut that is open; twice that at 4K
BATCH = 8
OUT_OF_MEMORY = ('cannot allocate memory', 'out of memory', 'memoryerror', '0x8007000e', 'not enough memory', 'bad allocation', 'winerror 1455',
                 "can't start new thread")          # Windows had no room for the stack


def enabled():
    return os.environ.get(SWITCH, '').strip() != '0'


def beyond_hd(pixels):
    """0 up to 1080p, 1 at 4K."""
    return max(0., (pixels - HD) / (3 * HD))


def lane_costs(pixels):
    """(first lane, every further one) in bytes, between and beyond the two measured sizes. Never below the smaller one."""
    part = beyond_hd(pixels)
    return round(FIRST + part * (FIRST_4K - FIRST)), round(MORE + part * (MORE_4K - MORE))


def decide(pixels, wanted, available, commit=None):
    """dict(step, lanes, need, room). ``commit`` is what Windows can still promise (memory and page file); the scarcer one counts."""
    wanted = max(1, int(wanted))
    room = max(0, int(available if commit is None else min(available, commit)))
    first, more = lane_costs(pixels)
    if room < KEEP + first:
        return dict(step='none', lanes=0, need=0, room=room)
    lanes = min(wanted, 1 + (room - KEEP - first) // (KEEP + more))
    return dict(step='lanes' if lanes == wanted else 'fewer', lanes=lanes, need=first + (lanes - 1) * more, room=room)


def second_process(lanes, pixels, available):
    """Whether ``lanes`` lanes and the modules and driver of another process fit, with the same room left for everything else."""
    return decide(pixels, lanes, available - PROCESS)['lanes'] >= lanes


def open_at_once(pixels, cuts, available):
    """How many cuts the processor's route may keep open: all of them, or ``BATCH``."""
    if cuts <= BATCH or available - KEEP >= (SLOW + cuts * SLOW_CUT) * (1 + beyond_hd(pixels)):
        return cuts
    return BATCH


def batches(firsts, count, size=BATCH):
    """Frame ranges that each hold ``size`` cuts, from the first frames of all cuts. Every range begins where a cut begins."""
    edges = [0, *(first for first in sorted(firsts)[size::size] if 0 < first < count), count]
    return list(zip(edges, edges[1:]))


def ran_out(error):
    """Whether an export failed because an allocation did, by its message."""
    text = f'{type(error).__name__}: {error}'.lower()
    return any(sign in text for sign in OUT_OF_MEMORY)
