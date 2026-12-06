"""Follow a redaction box through a clip's source video (2026-11-30).

OpenCV's main wheel no longer ships CSRT/KCF (contrib only), so the tracker is
built from its core: pyramidal Lucas-Kanade flow on corner features inside the
box with a forward-backward check, a normalized template match when the flow
has too few trustworthy points, and an appearance check against the box the
user drew. It runs on frames scaled to at most 640 px wide.

When the content is lost (occluded, cut away, left the frame) tracking stops
at the last trustworthy position and reports why; the caller keeps the
keyframes up to there.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .redaction import simplify_keyframes

TRACK_WIDTH = 640
# Hard limits keep one request bounded even on a very long recording.
MAX_TRACK_SECONDS = 600.0
MAX_WALL_SECONDS = 300.0


@dataclass
class TrackResult:
    keyframes: list[dict] = field(default_factory=list)
    end_ms: int = 0
    status: str = "done"          # done | lost | cancelled | end | timeout | error
    message: str = ""
    frames: int = 0
    seconds: float = 0.0


def opencv_available() -> bool:
    try:
        import cv2  # noqa: F401
    except ImportError:
        return False
    return True


def _clamp_box(box, width, height):
    x, y, w, h = box
    w = max(4.0, min(float(width), w))
    h = max(4.0, min(float(height), h))
    return x, y, w, h


def _visible_fraction(box, width, height):
    x, y, w, h = box
    vx = max(0.0, min(x + w, width) - max(x, 0.0))
    vy = max(0.0, min(y + h, height) - max(y, 0.0))
    return (vx * vy) / max(1.0, w * h)


# Appearance is judged on the inner part of the box: a box drawn loosely
# around a face or name tag carries changing background in its margins, which
# used to decay the match until tracking gave up (2026-11-30 real-window run).
INSET = 0.15


def _inner(box):
    x, y, w, h = box
    return x + w * INSET, y + h * INSET, w * (1 - 2 * INSET), h * (1 - 2 * INSET)


class _Tracker:
    def __init__(self, cv2, np, gray, box):
        self.cv2, self.np = cv2, np
        self.box = box
        self.template = self._patch(gray, _inner(box))
        self.reference = self.template
        self.points = self._features(gray, _inner(box))
        self.initial_points = max(1, len(self.points) if self.points is not None else 0)
        self.since_refresh = 0
        self.weak = 0

    def _patch(self, gray, box):
        x, y, w, h = (int(round(v)) for v in box)
        height, width = gray.shape
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(width, x + w), min(height, y + h)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return None
        return gray[y0:y1, x0:x1].copy()

    def _features(self, gray, box):
        cv2, np = self.cv2, self.np
        mask = np.zeros_like(gray)
        x, y, w, h = (int(round(v)) for v in box)
        mask[max(0, y):max(0, y + h), max(0, x):max(0, x + w)] = 255
        points = cv2.goodFeaturesToTrack(gray, maxCorners=80, qualityLevel=0.01, minDistance=3, mask=mask)
        return points

    def _match(self, gray, template, box, reach=1.0):
        cv2 = self.cv2
        if template is None:
            return None, 0.0
        th, tw = template.shape
        x, y, w, h = box
        height, width = gray.shape
        x0 = int(max(0, x - w * reach))
        y0 = int(max(0, y - h * reach))
        x1 = int(min(width, x + w * (1 + reach)))
        y1 = int(min(height, y + h * (1 + reach)))
        if x1 - x0 <= tw or y1 - y0 <= th:
            return None, 0.0
        scores = cv2.matchTemplate(gray[y0:y1, x0:x1], template, cv2.TM_CCOEFF_NORMED)
        _, best, _, at = cv2.minMaxLoc(scores)
        return (x0 + at[0], y0 + at[1]), float(best)

    def _similarity(self, gray, box):
        cv2, np = self.cv2, self.np
        patch = self._patch(gray, _inner(box))
        if patch is None or self.reference is None:
            return 0.0
        if patch.shape != self.reference.shape:
            patch = cv2.resize(patch, (self.reference.shape[1], self.reference.shape[0]))
        a = patch.astype(np.float32) - patch.mean()
        b = self.reference.astype(np.float32) - self.reference.mean()
        denominator = float(np.sqrt((a * a).sum() * (b * b).sum()))
        if denominator < 1e-3:
            # Flat patches (a solid HUD box) correlate trivially.
            return 1.0 if abs(float(patch.mean()) - float(self.reference.mean())) < 12 else 0.0
        return float((a * b).sum() / denominator)

    def step(self, previous, gray):
        """Advance one frame; returns (box, confident)."""
        cv2, np = self.cv2, self.np
        height, width = gray.shape
        x, y, w, h = self.box
        moved = None
        flow_confident = False
        if self.points is not None and len(self.points) >= 4:
            lk = dict(winSize=(21, 21), maxLevel=3,
                      criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03))
            forward, status, _ = cv2.calcOpticalFlowPyrLK(previous, gray, self.points, None, **lk)
            backward, status_back, _ = cv2.calcOpticalFlowPyrLK(gray, previous, forward, None, **lk)
            error = np.linalg.norm((self.points - backward).reshape(-1, 2), axis=1)
            good = (status.reshape(-1) == 1) & (status_back.reshape(-1) == 1) & (error < 1.0)
            if good.sum() >= max(4, int(0.25 * self.initial_points)):
                old = self.points.reshape(-1, 2)[good]
                new = forward.reshape(-1, 2)[good]
                dx, dy = np.median(new - old, axis=0)
                # Size stays as drawn: a per-frame scale estimate random-walks
                # on noisy points (2026-11-30 synthetic runs); users resize by hand.
                scale = 1.0
                cx, cy = x + w / 2 + dx, y + h / 2 + dy
                w2, h2 = w * scale, h * scale
                moved = (cx - w2 / 2, cy - h2 / 2, w2, h2)
                self.points = new.reshape(-1, 1, 2).astype(np.float32)
                flow_confident = True
        dx_in, dy_in = w * INSET, h * INSET
        if moved is None:
            at, score = self._match(gray, self.template, _inner(self.box), reach=1.0)
            if at is None or score < 0.55:
                self.weak += 1
                return self.box, self.weak < 4
            moved = (float(at[0]) - dx_in, float(at[1]) - dy_in, w, h)
        else:
            # Flow drifts on content that changes inside the box; snap to the
            # best template match near the flow estimate when it is clear.
            at, score = self._match(gray, self.template, _inner(moved), reach=0.25)
            if at is not None and score >= 0.5:
                moved = (float(at[0]) - dx_in, float(at[1]) - dy_in, moved[2], moved[3])
        moved = _clamp_box(moved, width, height)
        similarity = self._similarity(gray, moved)
        # Lost: the object no longer looks like itself (even if flow still
        # follows something), or it looks doubtful and the flow failed too.
        doubtful = similarity < 0.25 or (similarity < 0.4 and not flow_confident)
        self.weak = self.weak + 1 if doubtful else 0
        if self.weak >= 6:
            return self.box, False
        self.box = moved
        self.since_refresh += 1
        if similarity > 0.6 and self.since_refresh % 5 == 0:
            patch = self._patch(gray, _inner(moved))
            if patch is not None and patch.shape == self.template.shape:
                self.template = self.reference = patch
        if self.points is None or len(self.points) < 0.5 * self.initial_points or self.since_refresh >= 15:
            refreshed = self._features(gray, _inner(moved))
            if refreshed is not None and len(refreshed) >= 4:
                self.points = refreshed
                self.initial_points = max(self.initial_points // 2, len(refreshed))
            self.since_refresh = 0
        return self.box, True


def _source_offset_seconds(container) -> float:
    start = container.start_time
    return float(start) / 1_000_000.0 if start not in (None, 0) else 0.0


def track_box(path: str, start_ms: int, rect, *, end_ms: int | None = None,
              cancelled: Callable[[], bool] | None = None,
              progress: Callable[[int, int], None] | None = None,
              max_wall_seconds: float = MAX_WALL_SECONDS) -> TrackResult:
    """Track the normalized ``rect`` from ``start_ms`` (source time) forward.

    Keyframes are in source milliseconds with normalized rectangles, ready for
    ``effects["redactions"]``; straight runs are already simplified away.
    """
    import av
    import cv2
    import numpy as np

    started = time.monotonic()
    limit_ms = int(start_ms + MAX_TRACK_SECONDS * 1000)
    end_ms = limit_ms if end_ms is None else min(int(end_ms), limit_ms)
    result = TrackResult(end_ms=int(start_ms))
    rx, ry, rw, rh = (float(v) for v in rect)
    frames: list[dict] = [dict(t=int(start_ms), x=rx, y=ry, w=rw, h=rh)]
    try:
        container = av.open(str(path))
    except Exception as error:  # noqa: BLE001 - reported to the user
        return TrackResult(frames, int(start_ms), "error", f"无法打开视频：{error}")
    try:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        offset = _source_offset_seconds(container)

        def frames_from(seconds):
            if seconds > 0.5:
                container.seek(int((seconds + offset) * 1_000_000), any_frame=False, backward=True)
            else:
                container.seek(0)
            for frame in container.decode(stream):
                if frame.time is None:
                    continue
                yield frame, (float(frame.time) - offset) * 1000.0

        decoded = frames_from(start_ms / 1000.0)
        first = None
        for frame, ms in decoded:
            if ms + 0.5 >= start_ms:
                first = (frame, ms)
                break
        if first is not None and first[1] > start_ms + 500:
            # A container index that seeks past the target: decode from the head.
            decoded = frames_from(0)
            first = next(((f, m) for f, m in decoded if m + 0.5 >= start_ms), None)
        if first is None:
            return TrackResult(frames, int(start_ms), "end", "这一帧之后没有画面可以跟踪")
        frame, ms = first
        source_w, source_h = frame.width, frame.height
        scale = min(1.0, TRACK_WIDTH / max(1, source_w))
        track_w = max(16, int(round(source_w * scale)) // 2 * 2)
        track_h = max(16, int(round(source_h * scale)) // 2 * 2)

        def gray_of(item):
            return item.to_ndarray(format="gray", width=track_w, height=track_h)

        previous = gray_of(frame)
        box = (rx * track_w, ry * track_h, rw * track_w, rh * track_h)
        tracker = _Tracker(cv2, np, previous, box)
        if tracker.template is None:
            return TrackResult(frames, int(start_ms), "error", "框太小或在画面外，无法跟踪")
        last_ms = ms
        for frame, ms in decoded:
            if cancelled is not None and cancelled():
                result.status, result.message = "cancelled", "已取消跟踪"
                break
            if ms > end_ms:
                result.status, result.message = "end", "已跟到片段结尾"
                break
            if time.monotonic() - started > max_wall_seconds:
                result.status, result.message = "timeout", "跟踪时间到上限，已停在当前位置"
                break
            gray = gray_of(frame)
            box, confident = tracker.step(previous, gray)
            previous = gray
            result.frames += 1
            if not confident:
                result.status, result.message = "lost", f"在 {ms / 1000:.2f} 秒跟丢了，已停在最后可信的位置"
                break
            if _visible_fraction(box, track_w, track_h) < 0.4:
                result.status, result.message = "lost", f"目标在 {ms / 1000:.2f} 秒离开画面"
                break
            x, y, w, h = box
            frames.append(dict(t=int(round(ms)), x=x / track_w, y=y / track_h, w=w / track_w, h=h / track_h))
            last_ms = ms
            if progress is not None and result.frames % 15 == 0:
                progress(int(ms - start_ms), int(end_ms - start_ms))
        else:
            result.status, result.message = "end", "已跟到视频结尾"
        result.end_ms = int(round(last_ms))
    except Exception as error:  # noqa: BLE001 - decoding errors end the track
        result.status, result.message = "error", f"跟踪中断：{error}"
    finally:
        container.close()
    # Merge equal timestamps (VFR rounding) and drop collinear runs.
    unique: dict[int, dict] = {}
    for item in frames:
        unique[item["t"]] = item
    result.keyframes = simplify_keyframes([unique[t] for t in sorted(unique)])
    result.seconds = time.monotonic() - started
    return result
