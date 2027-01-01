"""How many lanes an export opens. Every resource gives its own figure and the smallest one counts.

No figure falls from four lanes to one because a reading crossed a line: each step gives up one lane. What cannot be known in
advance (how many NVENC sessions the driver still grants) is left to ``parallel_video_export``, which gives up one lane and
starts again.

Measured 2027-01-01 on an RTX 5070 Ti (two encoders), NVENC p4, two decoding sessions per lane, every lane in a CUDA context of its
own, with 1 / 2 / 3 / 4 lanes:
1920x1080  0.7 / 1.2 / 1.7 / 2.2 GiB of card memory, 513 / 810 / 922 / 904 pictures a second,
2560x1440  1.2 / 1.9 / 2.4 / 3.2 GiB of card memory, 300 / 531 / 535 / 516 pictures a second,
3840x2160  1.9 / 2.9 / 4.9 / 6.1 GiB of card memory, 142 / 269 / 257 / 250 pictures a second.
All lanes in one context need a third less card memory and give 477 / 701 / 748 / 767 pictures a second at 1080p.
"""
import os
import time

MIB = 1 << 20
HD = 1920 * 1080
MOST = 4                    # a fifth lane finds both encoders of the largest cards busy
CARD_KEEP = 512 * MIB       # card memory left for the screen and other programs
CARD_BASE = 256 * MIB       # the first context and the kernels, once
CARD_LANE = 280 * MIB       # a lane in a context of its own at any size, and what its decoders and encoder keep per 1080p of picture
CARD_PICTURES = 320 * MIB
CARD_PROCESS = 256 * MIB    # what the driver and the kernels take once more in a second process
SHARED_LANE, SHARED_PICTURES = 100 * MIB, 300 * MIB     # the same for lanes that share one context
# Opening and closing one lane takes about 0.3 s. Another lane has to save more than that.
FRAMES = (600, 3600, 18000)  # 1080p pictures from which a second, third and fourth lane do
# The busiest of encoder and decoder, or the card as a whole, in percent: up to here for four, three and two lanes.
UNITS_BUSY = (50, 65, 85)
CARD_BUSY = (80, 90, 97)
READINGS, PAUSE = 3, .4     # a film that has just finished keeps the last reading high for a moment


def _steps(value, limits):
    return MOST - sum(value >= limit for limit in limits)


def _fit(pixels, pictures_bytes, free, lane, pictures):
    return (free - CARD_KEEP - CARD_BASE - pictures_bytes) // (lane + pictures * pixels // HD)


def card_lanes(pixels, pictures_bytes, free):
    """Lanes that fit the free card memory; below one, not even a single lane does. Two that share a context beat one alone."""
    return max(_fit(pixels, pictures_bytes, free, CARD_LANE, CARD_PICTURES),
               min(2, _fit(pixels, pictures_bytes, free, SHARED_LANE, SHARED_PICTURES)))


def own_contexts(lanes, pixels, pictures_bytes, free):
    """Whether so many lanes fit with a context each. A lane alone gains nothing from one."""
    return 1 < lanes <= _fit(pixels, pictures_bytes, free, CARD_LANE, CARD_PICTURES)


def second_process(lanes, pixels, pictures_bytes, free):
    """Whether the lanes, each in a context of its own, still fit when half of them live in another process (``lane_process``)."""
    return lanes <= _fit(pixels, pictures_bytes, free - CARD_PROCESS, CARD_LANE, CARD_PICTURES)


def load_lanes(device, requested=0):
    """Lanes beside what other programs already ask of the card. Someone's recording or game must not stutter."""
    lanes = _steps(max(device.get('encoder_percent', 0), device.get('decoder_percent', 0)), UNITS_BUSY)
    return lanes if requested else min(lanes, _steps(device.get('gpu_percent', 0), CARD_BUSY))


def film_lanes(frames, pixels):
    """Lanes this film is long enough for, and that its picture leaves something to do: two of 1440p or 4K fill the encoders."""
    work = frames * pixels / HD
    return min(max(2, round(MOST * HD / pixels)), 1 + sum(work >= limit for limit in FRAMES))


def settled(observe, requested=0):
    """A reading of the card that is not the tail of something that has just ended."""
    from . import export_acceleration
    device = observe()
    for _ in range(READINGS - 1):
        if device.get('unavailable') or load_lanes(device, requested) >= MOST:
            break
        time.sleep(PAUSE)
        export_acceleration.forget_observation()
        again = observe()
        if again.get('unavailable'):
            break
        if load_lanes(again, requested) >= load_lanes(device, requested):
            device = again
    return device


def limits(frames, pixels, pictures_bytes, requested, device, memory):
    """dict(card, memory, load, film, processor[, unread]), each how many lanes it allows. ``memory`` comes from ``export_memory.decide``."""
    found = dict(card=card_lanes(pixels, pictures_bytes, device.get('free_vram_bytes', 0)), memory=memory,
                 load=load_lanes(device, requested), film=requested or film_lanes(frames, pixels),
                 processor=requested or max(1, (os.cpu_count() or 2) // 2))
    if device.get('unavailable'):       # nobody could say, so nobody is blamed. One lane finds out, and costs little when it does not fit
        found.update(card=MOST, load=MOST, unread=1)
    return {name: min(MOST, int(value)) for name, value in found.items()}
