"""Contiguous 16 kHz request ranges with cuts centred in quiet windows."""
import math

SAMPLE_RATE = 16000
SEAM_FRAME = 3200
SEAM_SMOOTH_FRAMES = 5


def quietest_cut(audio, lo, hi, target):
    """Middle of the lowest-energy full second, preferring ties near the target."""
    import numpy as np

    lo += (target - lo - SEAM_FRAME * SEAM_SMOOTH_FRAMES // 2) % SEAM_FRAME
    frames = (hi - lo) // SEAM_FRAME
    if frames < SEAM_SMOOTH_FRAMES:
        return target
    window = np.asarray(audio[lo:lo + frames * SEAM_FRAME], dtype=np.float64)
    energy = np.mean(window.reshape(frames, SEAM_FRAME) ** 2, axis=1)
    smooth = np.convolve(energy, np.ones(SEAM_SMOOTH_FRAMES), mode='valid')
    centers = lo + np.arange(len(smooth)) * SEAM_FRAME + SEAM_FRAME * SEAM_SMOOTH_FRAMES // 2
    quiet = centers[smooth == smooth.min()]
    if not len(quiet):
        return target
    return int(quiet[np.argmin(np.abs(quiet - target))])


def plan_ranges(audio, *, single_seconds, max_seconds, search_seconds, hard_max_seconds=None):
    samples = len(audio)
    if samples <= single_seconds * SAMPLE_RATE:
        return [(0, samples)]
    longest = int(max_seconds * SAMPLE_RATE)
    hard_max = int(hard_max_seconds * SAMPLE_RATE) if hard_max_seconds else None
    # A fraction past the nominal target does not create an extra request
    # when all parts still fit the channel's actual ceiling.
    count = (max(math.ceil(samples / hard_max), round(samples / longest)) if hard_max
             else math.ceil(samples / longest))
    part = samples / count
    search = int(min(search_seconds * SAMPLE_RATE, part / 4))
    edges = [0]
    for k in range(1, count):
        target = round(k * part)
        lo = max(edges[-1] + SAMPLE_RATE, target - search)
        hi = min(samples - SAMPLE_RATE, target + search, int(edges[-1] + part + search))
        if hard_max:
            lo = max(lo, samples - (count - k) * hard_max)
            hi = min(hi, edges[-1] + hard_max)
            target = max(lo, min(hi, target))
        # Include the full seam window when a feasible cut is near an edge.
        cut = quietest_cut(audio, lo, hi, target)
        edges.append(cut)
    edges.append(samples)
    return list(zip(edges, edges[1:]))
