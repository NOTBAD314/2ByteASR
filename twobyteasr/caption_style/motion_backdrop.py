"""The 动效 page plays its cards and stage on the source video's current picture.

2026-12-04 (user): the caption-motion cards sat on a dark grey box and the 画面效果 / 过渡 cards on
a made-up sunset; better to see each motion on the video being edited. ``PlayheadStill`` decodes
the picture under the playhead (and one a few seconds later, the other side of a transition) on a
worker thread, never while playing, and tells its listeners when the pictures changed. One per
Studio page (``still_for``), shared by the caption stage, the caption cards and the effect shelf.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

MAX_SIDE = 480
ALTERNATE_AFTER_MS = 4000      # the "after the cut" picture of a transition card
REFRESH_MS = 1200              # while shown: a moved playhead brings a new picture


def _video_source(project, playhead_ms):
    """(path, source ms, alternate source ms) of the picture under the playhead, or None."""
    from ..timeline.clip_time_mapper import project_to_source
    assets = {asset.asset_id: asset for asset in getattr(project, 'media_pool', []) or []}
    tracks = list(getattr(project, 'video_tracks', []) or [])
    first = None
    for track in reversed(tracks):                       # the top track is what is seen
        if getattr(track, 'hidden', False):
            continue
        for clip in track.clips:
            if not getattr(clip, 'enabled', True):
                continue
            path = getattr(assets.get(clip.asset_id), 'canonical_source', '') or ''
            if not path:
                continue
            first = first or (clip, path)
            stamp = project_to_source(clip, int(playhead_ms))
            if stamp is not None:
                later = min(max(clip.source_in_ms, clip.source_out_ms - 1), stamp + ALTERNATE_AFTER_MS)
                if later - stamp < 1000:
                    later = max(clip.source_in_ms, stamp - ALTERNATE_AFTER_MS)
                return path, int(stamp), int(later)
    if first is not None:
        clip, path = first
        return path, int(clip.source_in_ms), int(min(clip.source_out_ms - 1, clip.source_in_ms + ALTERNATE_AFTER_MS))
    media = getattr(project, 'media', None)
    path = getattr(media, 'path', '') or ''
    duration = int(getattr(media, 'duration_ms', 0) or 0)
    if path and duration > 0:
        stamp = max(0, min(duration - 1, int(playhead_ms)))
        return path, stamp, (stamp + ALTERNATE_AFTER_MS) % duration
    return None


def _decode(path, stamp):
    lowered = str(path).lower()
    if lowered.endswith(('.png', '.jpg', '.jpeg', '.webp', '.bmp')):
        picture = QImage(str(path))
        return None if picture.isNull() else picture.scaled(
            MAX_SIDE, MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    from ..media.smart_object_mask import VideoFrames
    rgb = VideoFrames(path, max_side=MAX_SIDE).at(int(stamp)).rgb
    height, width = rgb.shape[:2]
    return QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888).copy()


class PlayheadStill(QObject):
    """The current picture (``image``) and a later one (``alternate``); ``changed`` on news."""
    changed = Signal()
    _arrived = Signal(object, object, object)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.image = None
        self.alternate = None
        self.token = None              # (path, stamp bucket) of the pictures shown
        self._wanted = None
        self._decoding = False
        self._users = set()
        self._arrived.connect(self._land)
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)

    @property
    def generation(self):
        """Changes whenever the pictures do (cards key their rendered frames on it)."""
        return self.token

    def attach(self, user):
        """``user`` is on screen: keep the picture current while any user is."""
        self._users.add(id(user))
        if not self._timer.isActive():
            self._timer.start()
        self.refresh()

    def detach(self, user):
        self._users.discard(id(user))
        if not self._users:
            self._timer.stop()

    def refresh(self):
        page = self.page
        project = getattr(page, 'project', None)
        if project is None or self._decoding:
            return
        video = getattr(page, 'video', None)
        if video is not None and not getattr(video, '_paused', True):
            return                     # never decode beside the playing video
        timeline = getattr(page, 'timeline', None)
        playhead = int(getattr(timeline, 'playhead_ms', 0) or 0)
        try:
            found = _video_source(project, playhead)
        except Exception:  # noqa: BLE001 - an odd project keeps the last picture
            return
        if found is None:
            return
        path, stamp, later = found
        token = (path, stamp // 250)
        if token == self.token:
            return
        self._wanted = token
        self._decoding = True

        def read():
            image = alternate = None
            try:
                image = _decode(path, stamp)
                alternate = _decode(path, later)
            except Exception:  # noqa: BLE001 - an unreadable file leaves the old picture
                pass
            try:
                self._arrived.emit(token, image, alternate)
            except RuntimeError:
                pass
        threading.Thread(target=read, name='motion-backdrop', daemon=True).start()

    def _land(self, token, image, alternate):
        self._decoding = False
        if token != self._wanted or image is None:
            return
        self.token, self.image = token, image
        self.alternate = alternate if alternate is not None else image
        self.changed.emit()


def still_for(page):
    """The page's one ``PlayheadStill`` (None without a page)."""
    if page is None:
        return None
    still = getattr(page, '_motion_backdrop_still', None)
    if still is None:
        try:
            still = PlayheadStill(page)
        except TypeError:          # not a QObject (tests' stand-in pages)
            return None
        page._motion_backdrop_still = still
    return still


def fitted(image, width, height, *, shade=0.0):
    """``image`` cropped to fill width x height; ``shade`` darkens it (more at the bottom) so
    white captions stay readable on bright footage."""
    width, height = max(1, int(width)), max(1, int(height))
    result = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(QColor(0, 0, 0))
    if image is None or image.isNull():
        return result
    scaled = image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                          Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(result)
    painter.drawImage(0, 0, scaled, (scaled.width() - width) // 2, (scaled.height() - height) // 2, width, height)
    if shade > 0:
        gradient = QLinearGradient(0, 0, 0, height)
        gradient.setColorAt(0, QColor(0, 0, 0, round(255 * shade * .6)))
        gradient.setColorAt(1, QColor(0, 0, 0, round(255 * min(1.0, shade * 1.3))))
        painter.fillRect(QRectF(0, 0, width, height), gradient)
    painter.end()
    return result
