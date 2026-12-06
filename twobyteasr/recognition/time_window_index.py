"""Closed time-window queries, preserving the evidence producer's row order."""
from bisect import bisect_left, bisect_right
from itertools import accumulate
from math import isfinite, nextafter

from ..timeline.interval_end_index import IntervalEndIndex


class TimeWindowIndex:
    def __init__(self, rows):
        self.rows = rows
        bounds = [(float(row["start"]), float(row["end"]), i) for i, row in enumerate(rows)]
        self.finite = all(isfinite(a) and isfinite(b) for a, b, _ in bounds)
        bounds.sort(key=lambda item: item[0])
        self.starts = [a for a, _, _ in bounds]
        self.ends = [b for _, b, _ in bounds]
        self.order = [i for _, _, i in bounds]
        self.ordered = all(i == rank for rank, i in enumerate(self.order))
        self.max_ends = list(accumulate(self.ends, max))
        self.index = None

    def indices(self, low, high):
        # Unordered numbers need the caller's original accept/reject predicate.
        if not self.finite or not (isfinite(low) and isfinite(high)):
            return range(len(self.rows))
        hi = bisect_right(self.starts, high)
        lo = bisect_left(self.max_ends, low, 0, hi)
        if hi - lo <= 48:
            ranks = (i for i in range(lo, hi) if self.ends[i] >= low)
        else:
            if self.index is None:
                self.index = IntervalEndIndex(self.ends, numeric=float)
            ranks = self.index.before_with_end_after(hi, nextafter(low, -float("inf")))
        selected = [self.order[i] for i in ranks]
        if not self.ordered:
            selected.sort()
        return selected

    def candidates(self, low, high):
        return (self.rows[i] for i in self.indices(low, high))

    def contains_point(self, point):
        last = bisect_right(self.starts, point) - 1
        return last >= 0 and self.max_ends[last] >= point
