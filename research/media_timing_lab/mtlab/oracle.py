"""The same answers by exhaustion, written apart from ``timeline`` and ``video`` on purpose.

Everything is turned into whole ticks of one common clock and searched linearly: no bisection,
no closed forms, no Fraction. Slow and plain, so that agreement with the fast model means
something.
"""
from __future__ import annotations

from math import lcm


def _common(plan, sources, extra=()):
    """One tick length (as ``ticks per second``) in which every time of the plan is an integer."""
    values = [plan.start, plan.duration, plan.quantum / 2, 1 / plan.fps, 1 / (2 * plan.fps)]
    for clip in plan.clips:
        values += [clip.tl_in, clip.tl_out, clip.src_in, clip.src_out, clip.src_in - clip.tl_in * clip.rate,
                   clip.rate / plan.fps, clip.rate / (2 * plan.fps), plan.start * clip.rate, clip.tl_in * clip.rate]
    for source in sources.values():
        if source.video:
            values += [source.video.time_base, source.video.origin]
            if source.video.rate:
                values += [1 / source.video.rate, source.video.time_base / 2]
    scale = 1
    for value in list(values) + list(extra):
        scale = lcm(scale, value.denominator)
    return scale


def pictures(plan, sources, rule):
    """``[(clip, frame)]`` for the whole export, found by trying every clip and every frame."""
    scale = _common(plan, sources)
    whole = lambda value: value.numerator * (scale // value.denominator)
    start, duration, step = whole(plan.start), whole(plan.duration), whole(1 / plan.fps)
    half_step, half_quantum = whole(1 / (2 * plan.fps)), whole(plan.quantum / 2)
    look = {'start': 0, 'trim': 0, 'snap': half_quantum, 'center': half_step}[rule]
    out, index, begun = [], 0, {}
    while True:
        moment = start + index * step
        if moment + look >= start + duration and index > 0:
            return out
        owner = -1
        best = None
        for i, clip in enumerate(plan.clips):
            if whole(clip.tl_in) <= moment + look < whole(clip.tl_out):
                # A clip is trimmed at its own first output frame, also while another one covers it.
                begun.setdefault(i, index)
                if best is None or clip.layer >= best:
                    owner, best = i, clip.layer
        frame = -1
        if owner >= 0 and sources[plan.clips[owner].source].video:
            clip, track = plan.clips[owner], sources[plan.clips[owner].source].video
            unit = whole(track.time_base)
            edges = [tick * unit - whole(track.origin) for tick in track.pts]
            origin, advance = whole(clip.src_in - clip.tl_in * clip.rate + plan.start * clip.rate), whole(clip.rate / plan.fps)
            position = origin + index * advance
            if rule == 'center':
                position += whole(clip.rate / (2 * plan.fps))
            final = track.end * unit - whole(track.origin)
            if rule == 'snap' and track.rate and unit * 1000 == scale:
                edges, final = _real(edges, final, whole(1 / track.rate), unit)
            if rule == 'snap':
                begin = whole(clip.tl_in * clip.rate)
                m = 0                                   # the project frame this clip's start was rounded from
                while m * step <= whole(clip.tl_in) + half_quantum:
                    if abs(m * step - whole(clip.tl_in)) <= half_quantum:
                        begin = m * advance
                    m += 1
                entry, ahead = whole(clip.src_in), half_quantum
                close = [edge for edge in edges + [final] if abs(edge - entry) <= half_quantum]
                if close:
                    entry, ahead = min(close, key=lambda edge: (abs(edge - whole(clip.src_in)), -edge)), 0
                position = entry + whole(plan.start * clip.rate) + index * advance - begin + ahead
            frame = _shown(edges, position)
            if rule == 'snap':
                first = _shown(edges, whole(clip.src_in) + half_quantum)
                last = first
                for k, edge in enumerate(edges):
                    if edge < whole(clip.src_out) - half_quantum and k > last:
                        last = k
                frame = max(first, min(last, frame))
            if rule == 'trim':
                entry = origin + begun[owner] * advance
                later = [k for k, edge in enumerate(edges) if edge >= entry]
                frame = max(frame, later[0] if later else len(edges) - 1)
        out.append((owner, frame))
        index += 1


def _real(edges, final, step, unit):
    """Undo the rounding to whole milliseconds: the even run nearest the stored start that explains every edge."""
    lowest, highest = None, None
    for k, edge in enumerate(edges):
        reach = edge - k * step
        lowest = reach - unit // 2 if lowest is None or reach - unit // 2 > lowest else lowest
        highest = reach + unit // 2 if highest is None or reach + unit // 2 < highest else highest
    if lowest > highest:
        return edges, final
    begin = edges[0]
    if begin < lowest:
        begin = lowest
    if begin > highest:
        begin = highest
    real = [begin + k * step for k in range(len(edges))]
    stop = begin + len(edges) * step
    return real, stop if abs(stop - final) <= unit else final


def _shown(edges, position):
    frame = 0
    for k, edge in enumerate(edges):
        if edge <= position:
            frame = k
    return frame
