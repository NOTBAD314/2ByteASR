"""What the pointer's last few seconds add up to, for 兔白's pointer games (2026-12-11).

User (2026-12-10): more ways for her to play with the pointer. ``PointerTrail`` keeps the samples her
pointer watch takes (``BunnyErrands._watch``, about 30 a second) and answers three questions: has it gone
round her (``circled``: she gets dizzy), is it wiggling to and fro like a cat toy (``wiggles``: she
pounces), is it creeping up to her face (``creeping``: she turns shy)? Plain numbers, no Qt.
"""
from __future__ import annotations

import math
from collections import deque


class PointerTrail:
    def __init__(self, keep_s: float = 4.5):
        self.keep_s = float(keep_s)
        self.samples: deque[tuple[float, float, float]] = deque()

    def add(self, x: float, y: float, t: float) -> None:
        self.samples.append((float(x), float(y), float(t)))
        while self.samples and t - self.samples[0][2] > self.keep_s:
            self.samples.popleft()

    def clear(self) -> None:
        self.samples.clear()

    def recent(self, seconds: float) -> list[tuple[float, float, float]]:
        if not self.samples:
            return []
        now = self.samples[-1][2]
        return [sample for sample in self.samples if now - sample[2] <= seconds]

    def circled(self, cx: float, cy: float, near: float, far: float, seconds: float) -> float:
        """How far round (cx, cy) the pointer has gone (radians, net: back and forth cancels out),
        counted back from now over ``seconds`` while it stayed between ``near`` and ``far`` px away."""
        total, previous = 0.0, None
        for x, y, _t in reversed(self.recent(seconds)):
            if not near <= math.hypot(x - cx, y - cy) <= far:
                break
            angle = math.atan2(y - cy, x - cx)
            if previous is not None:
                total += (angle - previous + math.pi) % (2 * math.pi) - math.pi
            previous = angle
        return abs(total)

    def wiggles(self, seconds: float, min_speed: float, min_swing: float) -> int:
        """How often the pointer turned back in the last ``seconds`` — along the axis it moves most —
        after a swing of at least ``min_swing`` px made at ``min_speed`` px/s or faster."""
        points = self.recent(seconds)
        if len(points) < 3:
            return 0
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        axis = 0 if max(xs) - min(xs) >= max(ys) - min(ys) else 1
        turns, sign = 0, 0
        anchor = leg = points[0]
        for point in points[1:]:
            step = point[axis] - anchor[axis]
            if abs(step) < min_swing * .25:
                continue                                    # jitter
            direction = 1 if step > 0 else -1
            if sign and direction != sign:
                length, took = abs(anchor[axis] - leg[axis]), anchor[2] - leg[2]
                if length >= min_swing and took > 0 and length / took >= min_speed:
                    turns += 1
                leg = anchor
            elif not sign:
                leg = anchor
            sign, anchor = direction, point
        return turns

    def creeping(self, cx: float, cy: float, seconds: float, closer: float, max_speed: float, within: float) -> bool:
        """The pointer crept toward (cx, cy) over the last ``seconds``: ``closer`` px nearer or more, ending
        within ``within`` px, never faster than ``max_speed`` px/s and never backing off much."""
        points = self.recent(seconds)
        if len(points) < 4 or points[-1][2] - points[0][2] < seconds * .8:
            return False
        distances = [math.hypot(x - cx, y - cy) for x, y, _t in points]
        if distances[-1] > within or distances[0] - distances[-1] < closer:
            return False
        nearest = distances[0]
        for (x0, y0, t0), (x1, y1, t1), distance in zip(points, points[1:], distances[1:]):
            if t1 > t0 and math.hypot(x1 - x0, y1 - y0) / (t1 - t0) > max_speed:
                return False
            if distance > nearest + closer * .3:
                return False                                # it went away again
            nearest = min(nearest, distance)
        return True


__all__ = ['PointerTrail']
