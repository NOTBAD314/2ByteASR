"""Review markers aligned with the timeline's current visible interval."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..i18n_widgets import bind_text


class TimelineOverview(QWidget):
    HEIGHT = 18
    REFRESH_MS = 250

    def __init__(self, page, timeline, parent=None):
        super().__init__(parent)
        self.page = page
        self.timeline = timeline
        self.setObjectName("timelineOverview")
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self, '当前时间段的复核标记，黄色为建议确认，红色为需要检查。随时间轴缩放和滚动，点击或拖动定位此段内的位置', property='toolTip')
        self._markers: QPixmap | None = None
        self._dense_rows = None
        self._columns = None
        self._marker_key = None
        self._painted_state = None
        self._dragging = False
        self._drag_window = None
        timeline.view_changed.connect(self.update)
        self._timer = QTimer(self)
        self._timer.setInterval(self.REFRESH_MS)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        self._dense_rows = self._columns = None
        super().hideEvent(event)

    # ---------------------------------------------------------------- geometry
    def _track(self) -> QRectF:
        left = float(self.timeline.TRACK_HEADER_WIDTH)
        right = float(self.width() - self.timeline.vertical_scrollbar.width())
        return QRectF(left, 3.0, max(1.0, right - left), self.height() - 6.0)

    def _x(self, ms: float) -> float:
        return self.timeline._time_to_x(ms)

    def _ms(self, x: float) -> int:
        track = self._track()
        start, duration = self._drag_window or (
            self.timeline.visible_start_ms, self.timeline.visible_duration_ms)
        fraction = max(0.0, min(1.0, (x - track.left()) / track.width()))
        return round(start + fraction * duration)

    # ---------------------------------------------------------------- markers
    def _cues(self):
        project = getattr(self.page, "project", None)
        if project is None:
            return None, ()
        # Only ID and times are painted. Do not convert thousands of frozen
        # rows to editable cues on a zoom. Live timing drafts still win.
        t = self.timeline
        tree = getattr(t, '_caption_tree', None)
        if tree is not None and not t._timing_preview:
            return project, tree.query_range(int(t.visible_start_ms),
                                             int(t.visible_start_ms + t.visible_duration_ms))
        return project, self.timeline.visible_cues()

    def _dense_patch(self, key, tree, risks, width, span):
        """Project a window of immutable rows and find the changed pixel columns.

        During follow most edges move by less than a pixel. Keep both ends
        of every changed block, including rows entering/leaving the view.
        Repaint all overlapping marks in their original order within that
        clip, so transparency and warning priority stay identical.
        """
        import numpy as np
        t = self.timeline
        start, duration = t.visible_start_ms, t.visible_duration_ms
        stop = start + duration
        cached = self._dense_rows
        if (cached is None or cached[0] != key or cached[1] > start or cached[2] < stop
                or self._markers is None):
            margin = duration // 8
            low, high = start - margin, stop + margin
            def records():
                for cue in tree.query_range(low, high):
                    row = risks.get(cue.id)
                    level = str(row.get("level", "confident")) if isinstance(row, dict) else "confident"
                    yield cue.start_ms, cue.end_ms, (0 if level == "confident" else 2 if level == "high" else 1)
            rows = np.fromiter(records(), dtype=[('start', 'i8'), ('end', 'i8'), ('level', 'i1')])
            self._dense_rows = key, low, high, rows
            self._columns = None
        else:
            rows = cached[3]
        header = t.TRACK_HEADER_WIDTH
        def project(times):
            return (header + (times - start) * float(span) / duration - header).astype(np.int64)
        active = (rows['end'] > start) & (rows['start'] < stop)
        x0 = np.where(active, project(rows['start']).clip(0, width), 0)
        x1 = np.minimum(width, np.maximum(x0 + 1, project(rows['end'])))
        x1 = np.where(active, np.maximum(x0 + np.where(rows['level'], 2, 1), x1), 0).clip(0, width)
        old = self._columns
        self._columns = x0, x1
        def blocks(mask):
            return zip(x0[mask].tolist(), x1[mask].tolist(), rows['level'][mask].tolist())
        if old is None or self._markers is None or self._markers.width() != width:
            return None, blocks(active)
        changed = (old[0] != x0) | (old[1] != x1)
        if not changed.any():
            return QRegion(), ()
        edges = np.zeros(width + 1, dtype=np.int32)
        for left, right in (old, (x0, x1)):
            np.add.at(edges, left[changed], 1)
            np.add.at(edges, right[changed], -1)
        dirty = np.cumsum(edges) > 0
        if dirty.sum() > width // 3:
            return None, blocks(active)
        region = QRegion()
        for a, b in np.flatnonzero(np.diff(dirty, prepend=False)).reshape(-1, 2).tolist():
            region |= QRegion(a, 0, b - a, self.height())
        prefix = np.concatenate(([0], np.cumsum(dirty[:-1], dtype=np.int32)))
        hit = prefix[x1] != prefix[x0]
        return region, blocks(hit)

    def _build_markers(self, project, cues, key) -> None:
        from ..design.studio_theme import studio_status_colors
        from ..design.timeline_theme import timeline_palette
        from ..subtitle_rules.studio_review import cached_review_risks
        from .studio_cue_table import _cue_review_level
        track = self._track()
        palette = timeline_palette()
        colors = studio_status_colors()
        plain = QColor(palette.header_name)
        plain.setAlpha(70)
        warn = QColor(colors["pending"][1])
        issue = QColor(colors["issue"][1])
        risks = cached_review_risks(project, refresh=False)
        width, height = max(1, int(track.width())), max(1, int(track.height()))
        # Same transform and rounding as TimelineGeometryMixin._time_to_x,
        # reading widget geometry once for this frame.
        t = self.timeline
        header, left = t.TRACK_HEADER_WIDTH, track.left()
        span = max(1, t._content_right() - header)
        start, duration = t.visible_start_ms, max(1, t.visible_duration_ms)
        timeline_ids = project.render_settings.get('_cue_domain') == 'timeline'
        tree = getattr(t, '_caption_tree', None)

        def standard_blocks():
            for cue in cues:
                x0 = max(0, int(header + (cue.start_ms - start) * span / duration - left))
                x1 = min(width, max(x0 + 1, int(header + (cue.end_ms - start) * span / duration - left)))
                level = _cue_review_level(project, cue, risks) if risks else "confident"
                yield x0, x1, (0 if level == "confident" else 2 if level == "high" else 1)

        if (timeline_ids and tree is not None and not t._timing_preview and isinstance(risks, dict)
                and len(tree) >= 1200 and duration >= 600_000 and width == span):
            stamp = key[:2], plain.rgba(), warn.rgba(), issue.rgba()
            region, segments = self._dense_patch(stamp, tree, risks, width, span)
        else:
            self._dense_rows = self._columns = None
            region, segments = None, standard_blocks()
        if region is None:
            pixmap = QPixmap(width, height)
            pixmap.fill(Qt.GlobalColor.transparent)
        elif region.isEmpty():
            self._marker_key = key
            return
        else:
            pixmap = self._markers
        with QPainter(pixmap) as painter:
            if region is not None:
                painter.setClipRegion(region)
                painter.setCompositionMode(QPainter.CompositionMode_Source)
                painter.fillRect(pixmap.rect(), Qt.transparent)
                painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            flagged = []
            for x0, x1, code in segments:
                if code:
                    flagged.append((x0, x1, issue if code == 2 else warn))
                else:
                    painter.fillRect(x0, height // 3, x1 - x0, height // 3, plain)
            for x0, x1, color in flagged:
                painter.fillRect(x0, 0, max(2, x1 - x0), height, color)
        self._markers = pixmap
        self._marker_key = key

    def _key(self, project, cues=()):
        # Data revisions are independent of transport. Never enumerate cues or
        # rebuild the derived review view for a cursor-only paint/poll.
        session = getattr(self.page, 'session', None)
        revision = (getattr(session, 'generation', 0), id(getattr(project, '_qc_result', None)),
                    id(getattr(project, '_current_issue_view', None)),
                    id(getattr(self.timeline, '_caption_tree', None)),
                    id(project.studio_state.get('current_issue_decisions')),
                    id(getattr(project, '_review_risks_cache', None)))
        return (id(project), revision, self.timeline.visible_start_ms,
                self.timeline.visible_duration_ms, self._track().width())

    def _tick(self) -> None:
        if not self.isVisible():
            return
        project = getattr(self.page, 'project', None)
        if project is not None and self._key(project) != self._marker_key:
            self.update()
            return
        t = self.timeline
        state = (t.playhead_ms, t.visible_start_ms, t.visible_duration_ms)
        if state != self._painted_state:
            self.update()

    # ---------------------------------------------------------------- paint
    def paintEvent(self, _event) -> None:
        from ..design.timeline_theme import timeline_palette
        palette = timeline_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        track = self._track()
        ground = QColor(palette.header)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ground)
        painter.drawRoundedRect(track, 3, 3)
        project = getattr(self.page, 'project', None)
        if project is not None:
            key = self._key(project)
            if self._markers is None or key != self._marker_key:
                _, cues = self._cues()
                self._build_markers(project, cues, key)
            painter.drawPixmap(track.topLeft(), self._markers)
            t = self.timeline
            accent = QColor(palette.playhead)
            painter.setPen(QPen(accent, 1.2))
            x = self._x(t.playhead_ms)
            if track.left() <= x <= track.right():
                painter.drawLine(int(x), 0, int(x), self.height())
            self._painted_state = (t.playhead_ms, t.visible_start_ms, t.visible_duration_ms)
        painter.end()

    # ---------------------------------------------------------------- input
    def _jump(self, x: float) -> None:
        t = self.timeline
        center = self._ms(x)
        duration = self._drag_window[1] if self._drag_window else t.visible_duration_ms
        t.set_visible_window(center - duration // 2, duration)
        self.update()

    def mousePressEvent(self, event) -> None:
        if (event.button() == Qt.MouseButton.LeftButton and self.page.project is not None
                and self._track().contains(event.position())):
            self._dragging = True
            self._drag_window = (self.timeline.visible_start_ms, self.timeline.visible_duration_ms)
            self._jump(event.position().x())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self._jump(event.position().x())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._dragging = False
        self._drag_window = None
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._markers = None
