"""Right-edge vertical rail for per-kind timeline track heights.

2026-09-18 VIII：视频/音频/字幕三类轨高独立可调的常驻入口。分三段与实际
泳道纵向对齐（V=视频泳道联合体 / A=音频行联合体 / 字=字幕滚动视口），每段
一个抓手：拖动实时调高、双击恢复该类默认、右键菜单恢复全部。主题色全部取
TimelinePalette（随主题切换刷新），不引入硬编码色。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QMenu, QToolTip, QWidget

from .timeline_theme import TimelinePalette, mix

RAIL_WIDTH = 30

_KIND_LABELS = {"video": "V", "audio": "A", "subtitle": "字"}
_KIND_NAMES = {"video": "视频轨", "audio": "音频轨", "subtitle": "字幕轨"}


class TrackHeightRail(QWidget):
    """竖向轨高调节控件；段几何由宿主时间轴在每次布局同步时喂入。"""

    height_changed = Signal(str, int)
    reset_requested = Signal(str)  # kind；空串=全部

    def __init__(self, timeline: QWidget) -> None:
        super().__init__(timeline)
        self._timeline = timeline
        self._segments: list[dict] = []
        self._hover_kind = ""
        self._drag: dict | None = None
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)

    # ------------------------------------------------------------ geometry
    def sync_segments(self, segments: list[dict]) -> None:
        """segments: [{kind, top, bottom, height, default_height}]（父坐标）。"""
        changed = [(s["kind"], round(s["top"]), round(s["bottom"])) for s in segments]
        previous = [(s["kind"], round(s["top"]), round(s["bottom"])) for s in self._segments]
        self._segments = segments
        if changed != previous:
            self.update()

    def _kind_at(self, y: float) -> str:
        for segment in self._segments:
            if segment["top"] - 2 <= y <= segment["bottom"] + 2:
                return str(segment["kind"])
        return ""

    def _grip_rect(self, segment: dict) -> QRectF:
        height = self.height()
        center = max(14.0, min(height - 14.0, (segment["top"] + segment["bottom"]) / 2))
        return QRectF(5.0, center - 14.0, RAIL_WIDTH - 10.0, 28.0)

    # ---------------------------------------------------------------- paint
    def paintEvent(self, _event) -> None:
        palette = getattr(self._timeline, "_timeline_palette", None)
        palette = palette() if callable(palette) else None
        if not isinstance(palette, TimelinePalette):
            return
        painter = QPainter(self)
        accent = QColor(palette.playhead)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.fillRect(self.rect(), QColor(palette.header))
        painter.setPen(QPen(mix(QColor(palette.header), QColor(palette.header_name), 0.35), 1))
        painter.drawLine(0, 0, 0, self.height())
        for segment in self._segments:
            kind = str(segment["kind"])
            hovered = kind == self._hover_kind or (self._drag and kind == self._drag["kind"])
            grip = self._grip_rect(segment)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(mix(QColor(palette.header), accent, 0.45 if hovered else 0.18))
            painter.drawRoundedRect(grip, 4, 4)
            painter.setBrush(mix(QColor(palette.header), accent, 0.85 if hovered else 0.6))
            for offset in (-5, 0, 5):
                y = grip.center().y() + offset
                painter.drawRect(QRectF(grip.left() + 3, y - 0.5, grip.width() - 6, 1.5))
            painter.setPen(QColor(palette.header_name))
            label_font = painter.font()
            label_font.setPointSizeF(7.5)
            label_font.setBold(True)
            painter.setFont(label_font)
            painter.drawText(
                QRectF(0, grip.top() - 11, RAIL_WIDTH, 10),
                Qt.AlignmentFlag.AlignCenter,
                _KIND_LABELS.get(kind, "?"),
            )
        painter.end()

    # ------------------------------------------------------------ interaction
    def mousePressEvent(self, event: QMouseEvent) -> None:
        kind = self._kind_at(event.position().y())
        if event.button() == Qt.MouseButton.LeftButton and kind:
            for segment in self._segments:
                if segment["kind"] == kind:
                    self._drag = {
                        "kind": kind,
                        "start_y": event.globalPosition().y(),
                        "start_height": int(segment["height"]),
                    }
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag is not None:
            delta = self._drag["start_y"] - event.globalPosition().y()  # 上拖=调高
            self.height_changed.emit(self._drag["kind"], int(self._drag["start_height"] + delta))
            event.accept()
            return
        kind = self._kind_at(event.position().y())
        if kind != self._hover_kind:
            self._hover_kind = kind
            self.update()
        if kind:
            height = next(
                (int(s["height"]) for s in self._segments if s["kind"] == kind), 0
            )
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"{_KIND_NAMES.get(kind, kind)}高度 {height}px — 拖动调整，双击恢复默认",
            )
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag is not None:
            self._drag = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        kind = self._kind_at(event.position().y())
        if kind:
            self.reset_requested.emit(kind)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_kind = ""
        self.update()
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        kind = self._kind_at(event.position().y())
        if kind:
            menu.addAction(f"恢复{_KIND_NAMES.get(kind, kind)}默认高度", lambda: self.reset_requested.emit(kind))
        menu.addAction("全部轨道恢复默认高度", lambda: self.reset_requested.emit(""))
        menu.exec(event.globalPos())
