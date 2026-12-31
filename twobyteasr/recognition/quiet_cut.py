"""Choose a shared cut from observed low-energy PCM immediately before a chunk limit."""
def quiet_offset(samples, rate):
    """Sample offset into a short lookback. Use the limit if no distinct pause was observed."""
    import numpy as np
    length = len(samples)
    stride = max(1, round(rate * .02))
    start = length % stride
    if length - start < stride * 4:
        return length
    frames = np.asarray(samples[start:], dtype=np.float32).reshape(-1, stride)
    energy = np.mean(frames * frames, axis=1)
    peak = float(np.max(energy))
    if not peak:
        return length
    quiet = energy <= peak * .04
    spans = []
    begin = None
    for i, low in enumerate([*quiet, False]):
        if low and begin is None:
            begin = i
        elif not low and begin is not None:
            if i - begin >= 3:
                spans.append((i-begin, i, begin))
            begin = None
    if not spans:
        return length
    _, end, begin = max(spans)
    return start + (begin + end) * stride // 2


def internal_pause_cuts(audio, rate, start, end, *, check, edge_seconds=1.):
    """Split at sustained interior silence without trimming a single sample.

    Short breaths stay in context. Leading/trailing quiet is padding, never
    a separate ASR job. The absolute ceiling protects quiet speakers when
    another part of the same clip is very loud.
    """
    import numpy as np
    from .vad import bounded_rms

    left, right = round(start * rate), round(end * rate)
    if right - left <= rate:
        return []
    frame = max(1, round(rate * .02))
    rms = bounded_rms(audio[left:right], frame, frame, check=check)
    peak = float(np.max(rms))
    if not np.isfinite(peak) or peak <= 2e-5:
        return []
    quiet = rms <= max(1.5e-5, min(.002, peak * .01))
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    spans = []
    for a, b in zip(edges[::2].tolist(), edges[1::2].tolist()):
        minimum = edge_seconds if a == 0 or b == len(rms) else 1.
        if (b - a) * frame < minimum * rate or (a == 0 and b == len(rms)):
            continue
        # A decoder receives both halves of a pause, once apiece. The
        # sentence clock stops near the quiet edges, not at the midpoint.
        seam = start if not a else end if b == len(rms) else (left + (a + b) * frame // 2) / rate
        spans.append((seam, (left + a * frame) / rate, (left + b * frame) / rate))
    return spans
