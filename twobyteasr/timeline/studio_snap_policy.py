"""Logical-pixel policy shared by media, caption and rigid-group dragging."""
from dataclasses import dataclass

SAME_LANE_PX = 8.0
CROSS_LANE_PX = 3.0
CROSS_LANE_RELEASE_PX = 4.5


@dataclass(frozen=True)
class SnapPoint:
    time: int
    label: str
    lane: tuple[str, str] | None = None  # None: playhead, marker or global shot
    cue_id: str = ''
    edge: str = ''

    @property
    def key(self):
        return self.time, self.label, self.lane, self.cue_id, self.edge

    def guide(self, moving_edge=None):
        return dict(time=self.time, label=self.label, cue_id=self.cue_id, edge=self.edge,
                    moving_edge=moving_edge, snap_key=self.key)


def rank(point, value, lane, threshold, *, held=None, moving_edge=None, release=1.5):
    cross = point.lane is not None and lane is not None and point.lane != lane
    stable = bool(held and held.get('snap_key') == point.key and held.get('moving_edge') == moving_edge)
    if cross:
        radius = threshold * (CROSS_LANE_RELEASE_PX if stable else CROSS_LANE_PX) / SAME_LANE_PX
    else:
        radius = threshold * (release if stable else 1)
    distance = abs(point.time - value)
    if distance <= radius:
        # A nearer cross-lane edge can never steal a valid own-lane/global
        # snap. Keep the exact weak edge until it is released within its tier.
        return cross, not stable, distance
