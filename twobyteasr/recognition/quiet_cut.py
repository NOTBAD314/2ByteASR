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
