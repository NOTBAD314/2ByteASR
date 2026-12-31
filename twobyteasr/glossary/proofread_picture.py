"""The film's picture over the sentence that is being listened to (2026-12-22).

Only while it sounds, close above the words, moving with the sound; there is no picture beside the text to
look back and forth at. Film without a picture shows nothing.
"""
from __future__ import annotations

import time
from bisect import bisect_right

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QWidget

from ..design.home_colours import home_colours
from ..design.interface_zoom import px

WIDE, FRAME, FPS, LONGEST_MS = 340, 6, 12, 20_000


class _Frames(QThread):
    """Small pictures of a stretch of the film, handed over one by one."""

    frame = Signal(object, int, QImage)

    def __init__(self, token, spans, start_ms, wide, parent=None):
        super().__init__(parent)
        self.token, self.spans, self.start_ms, self.wide = token, spans, start_ms, wide

    def run(self):
        for span in self.spans:
            if self.isInterruptionRequested():
                return
            try:
                self._read(span)
            except Exception:  # noqa: BLE001 - a film that cannot be read has no picture here, the sound goes on
                return

    def _read(self, span):
        import av
        with av.open(span.path) as container:
            stream = next((stream for stream in container.streams.video if not self._cover(stream)), None)
            if stream is None:
                return
            stream.thread_type = "AUTO"
            tick, first = float(stream.time_base), stream.start_time or 0
            container.seek(first + int(span.source_in / 1000 / tick), stream=stream, backward=True, any_frame=False)
            due = span.source_in
            for picture in container.decode(stream):
                if self.isInterruptionRequested():
                    return
                if picture.pts is None:
                    continue
                at = (picture.pts - first) * tick * 1000
                if at < due - 1:
                    continue
                if at > span.source_out:
                    return
                high = max(2, round(self.wide * picture.height / picture.width / 2) * 2)
                small = picture.reformat(width=self.wide, height=high, format="rgb24")
                plane = small.planes[0]
                image = QImage(bytes(plane), self.wide, high, plane.line_size, QImage.Format.Format_RGB888).copy()
                self.frame.emit(self.token, round(span.timeline_time(at) - self.start_ms), image)
                due = at + 1000 / FPS

    @staticmethod
    def _cover(stream):
        """The cover of a song is a video stream too."""
        try:
            from av.stream import Disposition
            return bool(stream.disposition & Disposition.attached_pic)
        except (ImportError, AttributeError):
            return False


class FloatingPicture(QWidget):
    def __init__(self, caption_list, page):
        super().__init__(caption_list)
        self.setProperty("uiZoomOwnSize", True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.list, self.page = caption_list, page
        self.frames, self.times = [], []
        self.token = None
        self.cue_id = ""
        self._passed, self._since = 0.0, None       # ms heard before the last pause, when it went on
        self._shown = -1
        self._away = False
        self._up = True
        self._threads = set()
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.hide()

    # ---- the player -----------------------------------------------------------------
    def follow_player(self, state, cue_id, plan):
        """``state`` as ``CuePlayer`` tells it."""
        if state == "loading":
            if plan is not None and self.token != plan.request_id:
                self._read(cue_id, plan)
        elif state == "playing":
            self._away = False
            if self._since is None:
                self._since = time.perf_counter()
            self.timer.start()
        elif state == "paused":
            self._passed, self._since = self._heard(), None
            self.timer.stop()
        else:
            self.stop()

    def put_away(self):
        """The user went on to something else: a picture that has stopped would only cover the words."""
        if self._since is None and self.token is not None:
            self._away = True
            self.hide()

    def _read(self, cue_id, plan):
        self.stop()
        project = self.page._live_project()[0]
        from ..recognition.visual_context import picture_spans, region
        start, end = plan.play_range_ms
        try:
            spans = region(picture_spans(project), start, min(end, start + LONGEST_MS))
        except Exception:  # noqa: BLE001 - see _Frames.run
            spans = ()
        self.token, self.cue_id = plan.request_id, cue_id
        if not spans:
            return
        wide = round(px(WIDE - 2 * FRAME) * self.devicePixelRatioF() / 2) * 2
        thread = _Frames(self.token, spans, start, wide, self)
        self._threads.add(thread)
        thread.frame.connect(self._came)
        thread.finished.connect(lambda: (self._threads.discard(thread), thread.deleteLater()))
        thread.start()     # not with a low priority: see FilmstripCache._work

    def _came(self, token, at, image):
        if token != self.token:
            return
        self.frames.append(image)
        self.times.append(at)
        if len(self.frames) == 1:
            self._shown = 0
            self.follow()

    def _heard(self):
        return self._passed + ((time.perf_counter() - self._since) * 1000 if self._since is not None else 0)

    def _tick(self):
        if self.times:
            index = max(0, bisect_right(self.times, self._heard()) - 1)
            if index != self._shown:
                self._shown = index
                self.update()

    def stop(self):
        for thread in self._threads:
            thread.requestInterruption()
        self.timer.stop()
        self.token, self.cue_id, self.frames, self.times = None, "", [], []
        self._passed, self._since, self._shown = 0.0, None, -1
        self._away = False
        self.hide()

    def shutdown(self):
        self.stop()
        for thread in list(self._threads):
            thread.wait(3000)

    # ---- place ------------------------------------------------------------------------
    def follow(self):
        """Close above its sentence; under it when there is no room above."""
        rect = self.list.rect_of(self.cue_id) if self.frames else None
        if rect is None or self._away or rect.bottom() < self.list.inset or rect.top() > self.list.height() - px(90):
            self.hide()
            return
        image = self.frames[0]
        wide = px(WIDE)
        high = round((wide - 2 * px(FRAME)) * image.height() / image.width()) + 2 * px(FRAME)
        tip = px(12)
        self._up = rect.top() - high - tip - px(4) >= self.list.inset + px(6)
        under = self.list.under_rect() if self.cue_id == self.list.current else None
        low = max(rect.bottom(), under.bottom() if under is not None else 0)
        x = max(px(14), min(rect.left(), self.list.width() - wide - px(30)))
        y = rect.top() - high - tip - px(4) if self._up else low + px(4)
        self.setGeometry(round(x), round(y), wide, high + tip)
        self._point = min(wide - px(40), max(px(40), rect.left() + min(rect.width() / 2, px(90)) - x))
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if not self.frames:
            return
        home, tip = home_colours(), px(12)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(0, 0 if self._up else tip, self.width(), self.height() - tip)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(home.chosen.face))
        edge, point = (frame.bottom() - 1, self.height()) if self._up else (frame.top() + 1, 0)
        painter.drawPolygon(QPolygonF([QPointF(self._point - px(12), edge), QPointF(self._point + px(12), edge),
                                       QPointF(self._point, point)]))
        painter.drawRoundedRect(frame, px(22), px(22))
        inside = frame.adjusted(px(FRAME), px(FRAME), -px(FRAME), -px(FRAME))
        path = QPainterPath()
        path.addRoundedRect(inside, px(16), px(16))
        painter.setClipPath(path)
        painter.drawImage(inside, self.frames[min(max(0, self._shown), len(self.frames) - 1)])
        painter.end()


__all__ = ['FloatingPicture']
