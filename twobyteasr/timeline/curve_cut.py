"""Keyframes ``[ms, value, curve]`` when time is cut out of the clock they are kept in."""


def cut_out(points, start, end, value_at, part):
    """``points`` once ``[start, end)`` is gone: every kept moment has the value it had.

    ``value_at(ms)`` reads the old curve. ``part(left, right, low, high)`` gives the keys for ``low..high``
    of the step ``left``-``right``; the first of them stands at ``low``. The seam gets keys of its own only
    where the two sides differ, or where a step is cut in two."""
    if not points or end <= start:
        return [list(point) for point in points]
    before = [list(point) for point in points if point[0] < start]
    after = [list(point) for point in points if point[0] >= end]
    last, added = start - 1, []
    if start > 0 and (not before or before[-1][0] < last):
        if before and len(before) < len(points):
            before[-1:] = part(points[len(before) - 1], points[len(before)], before[-1][0], last)
        before.append([last, value_at(last), 'linear'])
        added.append(last)
    if not after or after[0][0] > end:
        crossing = len(points) - len(after)
        after[:0] = (part(points[crossing - 1], points[crossing], end, after[0][0]) if after and crossing
                     else [[end, value_at(end), 'linear']])
        added.append(start)
    rows = before + [[ms - (end - start), value, curve] for ms, value, curve in after]
    for stamp in added:                                                    # needed only next to another value
        index = next(n for n, point in enumerate(rows) if point[0] == stamp)
        _, value, curve = rows[index]
        left, right = rows[index - 1] if index else None, rows[index + 1] if index + 1 < len(rows) else None
        held = left is not None and left[2] == curve == 'hold'
        if (left or right) and (not left or left[1] == value) and (not right or right[1] == value or held):
            del rows[index]
    return rows
