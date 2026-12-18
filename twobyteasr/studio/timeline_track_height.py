"""Track height: the 轨道高度 button above the track names and the words the lane edges show.

2026-12-10 (user): "the sliders at the far right of the timeline are very strange; they do
resize the tracks, but someone new has no idea how to use them, and even knowing, it is hard
to see what they do." The grips in the scroll-bar column are gone. Heights are still one per
kind (every video lane, every audio lane, every subtitle row), kept in the project's view state
under ``timeline_track_heights`` as before. They are set two ways:

- drag a lane's lower edge in the track header, or the small up / down handle at the right end
  of that edge (timeline_geometry.py; since 2026-12-17 the edge is no handle in between, where
  its hint kept coming up during ordinary work): the resize cursor at once, and after a short
  rest the edge in the accent with the other edges of that kind faint and a label with the
  height; a double click restores the default;
- this button, next to "+" above the track names: 默认 / 小 / 中 / 大 for each kind, the current
  height, 全部恢复默认, and a line that teaches the edge drag.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

from ..i18n import join_text, tr
from ..i18n_widgets import bind_text

KINDS = ("video", "audio", "subtitle")
KIND_NAMES = {"video": "视频轨", "audio": "音频轨", "subtitle": "字幕轨"}
SIZES = ("small", "medium", "large")
SIZE_NAMES = {"default": "默认", "small": "小", "medium": "中等", "large": "大"}
# Inside TRACK_HEIGHT_BOUNDS. Defaults: video 58 px; audio 36-72 and subtitle rows 52-96
# follow the timeline's height (studio_timeline.py, timeline_geometry._auto_track_heights).
PRESETS = {
    "video": {"small": 40, "medium": 80, "large": 140},
    "audio": {"small": 28, "medium": 56, "large": 110},
    "subtitle": {"small": 44, "medium": 72, "large": 120},
}
DEFAULT_TIPS = {"video": "默认高度（58 px）", "audio": "默认：跟着时间轴的高度自动调整",
                "subtitle": "默认：跟着时间轴的高度自动调整"}
_EDGE_HEIGHTS = {"video": "视频轨高度 {height} px", "audio": "音频轨高度 {height} px",
                 "subtitle": "字幕轨高度 {height} px"}
_TOGETHER = {"video": "所有视频轨一起调整", "audio": "所有音频轨一起调整", "subtitle": "所有字幕轨一起调整"}


def edge_label(kind: str, height: int, *, dragging: bool = False):
    """What the label at a lane edge says: the height, then how to use the edge or, while
    dragging, that every track of the kind changes with it."""
    height_text = tr(_EDGE_HEIGHTS[kind], height=int(height))
    return join_text([height_text, tr(_TOGETHER[kind]) if dragging else tr("上下拖动调整，双击恢复默认")])


def chosen_size(timeline, kind: str) -> str:
    """'default' without an override, the preset matching the override, else ''."""
    override = timeline.track_heights().get(kind)
    if not override:
        return "default"
    return next((size for size, value in PRESETS[kind].items() if value == int(override)), "")


class EdgeDiagram(QWidget):
    """Two lanes and the edge between them with an up/down arrow: the gesture, drawn."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(54, 40)

    def paintEvent(self, _event):
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        lane = QColor(theme.text_muted)
        lane.setAlpha(80)
        painter.setBrush(lane)
        painter.drawRoundedRect(QRectF(2, 3, 34, 15), 3, 3)
        painter.drawRoundedRect(QRectF(2, 22, 34, 15), 3, 3)
        accent = QColor(theme.accent)
        painter.fillRect(QRectF(0, 19, 38, 2), accent)
        painter.setPen(QPen(accent, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x = 46.0
        painter.drawLine(QPointF(x, 6), QPointF(x, 34))
        for tip, direction in ((6.0, 1), (34.0, -1)):
            painter.drawLine(QPointF(x, tip), QPointF(x - 4, tip + 4 * direction))
            painter.drawLine(QPointF(x, tip), QPointF(x + 4, tip + 4 * direction))
        painter.end()


class TrackHeightPanel(QWidget):
    """The card the 轨道高度 button opens. Every click applies at once and the card stays open."""

    def __init__(self, timeline, parent=None):
        super().__init__(parent)
        self.timeline = timeline
        self.setObjectName("trackHeightPanel")
        self.setFixedWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        title = QLabel(self)
        title.setObjectName("trackHeightTitle")
        bind_text(title, "轨道高度")
        layout.addWidget(title)
        caption = QLabel(self)
        caption.setProperty("muted", True)
        caption.setWordWrap(True)
        bind_text(caption, "一次调整同一类的所有轨道")
        layout.addWidget(caption)
        self.size_buttons: dict[str, dict[str, QPushButton]] = {}
        self.value_labels: dict[str, QLabel] = {}
        for kind in KINDS:
            row = QHBoxLayout()
            row.setSpacing(10)
            name = QLabel(self)
            name.setMinimumWidth(52)
            bind_text(name, KIND_NAMES[kind])
            row.addWidget(name)
            box = QFrame(self)
            box.setObjectName("trackHeightSizes")
            segments = QHBoxLayout(box)
            segments.setContentsMargins(3, 3, 3, 3)
            segments.setSpacing(2)
            buttons = {}
            for size in ("default", *SIZES):
                button = QPushButton(box)
                bind_text(button, SIZE_NAMES[size])
                button.setCheckable(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                if size == "default":
                    bind_text(button, DEFAULT_TIPS[kind], property="toolTip")
                else:
                    button.setToolTip(f"{PRESETS[kind][size]} px")
                button.clicked.connect(lambda _checked=False, kind=kind, size=size: self.choose(kind, size))
                segments.addWidget(button, 1)
                buttons[size] = button
            row.addWidget(box, 1)
            value = QLabel(self)
            value.setProperty("muted", True)
            value.setMinimumWidth(46)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(value)
            layout.addLayout(row)
            self.size_buttons[kind] = buttons
            self.value_labels[kind] = value
        rule = QFrame(self)
        rule.setObjectName("trackHeightLine")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        teach = QHBoxLayout()
        teach.setSpacing(10)
        teach.addWidget(EdgeDiagram(self), 0, Qt.AlignmentFlag.AlignTop)
        hint = QLabel(self)
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        bind_text(hint, "也可以直接拖：时间轴最右边每条轨道都有一个上下箭头把手，轨道名的下边缘也行；双击恢复默认。")
        teach.addWidget(hint, 1)
        layout.addLayout(teach)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.reset_button = QPushButton(self)
        self.reset_button.setObjectName("trackHeightReset")
        self.reset_button.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.reset_button, "全部恢复默认")
        self.reset_button.clicked.connect(self.reset_all)
        bottom.addWidget(self.reset_button)
        layout.addLayout(bottom)
        self.sync()

    def choose(self, kind: str, size: str) -> None:
        if size == "default":
            self.timeline._reset_track_height_kind(kind)
        else:
            self.timeline.set_track_height(kind, PRESETS[kind][size])
        self.sync()

    def reset_all(self) -> None:
        self.timeline._reset_track_height_kind("")
        self.sync()

    def sync(self, *_args) -> None:
        self._restyle()
        for kind in KINDS:
            chosen = chosen_size(self.timeline, kind)
            for size, button in self.size_buttons[kind].items():
                button.setChecked(size == chosen)
            self.value_labels[kind].setText(f"{self.timeline._track_resize_height(kind)} px")
        self.reset_button.setEnabled(bool(self.timeline.track_heights()))

    def _restyle(self) -> None:
        from ..design.studio_theme import _active_theme
        t = _active_theme(None)
        sheet = f"""
            QWidget#trackHeightPanel {{ background: transparent; }}
            QLabel {{ color: {t.text}; background: transparent; }}
            QLabel[muted="true"] {{ color: {t.text_muted}; font-size: 11px; }}
            QLabel#trackHeightTitle {{ font-weight: 700; font-size: 13px; }}
            QFrame#trackHeightSizes {{ background: {t.surface}; border-radius: 8px; }}
            QFrame#trackHeightSizes QPushButton {{ background: transparent; color: {t.text_secondary}; border: 0;
                border-radius: 6px; padding: 4px 0; min-height: 22px; }}
            QFrame#trackHeightSizes QPushButton:hover {{ background: {t.selected}; color: {t.text}; }}
            QFrame#trackHeightSizes QPushButton:checked {{ background: {t.accent}; color: #ffffff; font-weight: 700; }}
            QFrame#trackHeightLine {{ background: {t.border}; max-height: 1px; }}
            QPushButton#trackHeightReset {{ background: transparent; color: {t.text_secondary};
                border: 1px solid {t.border_strong}; border-radius: 6px; padding: 4px 12px; }}
            QPushButton#trackHeightReset:hover {{ background: {t.selected}; color: {t.text}; }}
            QPushButton#trackHeightReset:disabled {{ color: {t.disabled}; border-color: {t.border}; }}
        """
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)


class _CornerButton(QToolButton):
    """Sits in the corner without a layout: follows its words when the language changes."""

    def setText(self, text):
        super().setText(text)
        self.adjustSize()


def install_track_height_button(page) -> QToolButton:
    """The 轨道高度 button right of "+" in the corner above the track names."""
    from PySide6.QtWidgets import QWidgetAction
    from ..design.studio_theme import create_studio_menu
    from ..design.themed_icons import install_themed_icon
    from ..design.tool_menu import set_click_menu
    timeline = page.timeline
    button = _CornerButton(timeline)
    button.setObjectName("timelineTrackHeightButton")
    install_themed_icon(button, "fa5s.arrows-alt-v", "secondary")
    button.setIconSize(QSize(12, 12))
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    bind_text(button, "轨道高度")
    bind_text(button, "轨道高度：一次调整所有视频轨、音频轨或字幕轨；也可以拖时间轴最右边的上下箭头把手", property="toolTip")
    button.setAccessibleName(tr("轨道高度"))
    button.setFixedHeight(24)
    menu = create_studio_menu(button, theme_on_show=True)
    menu.setObjectName("trackHeightMenu")
    panel = TrackHeightPanel(timeline, menu)
    holder = QWidgetAction(menu)
    holder.setDefaultWidget(panel)
    menu.addAction(holder)
    set_click_menu(button, menu, panel.sync)
    add = getattr(page, "timeline_add_track_button", None)
    button.adjustSize()
    button.move((add.x() + add.width() + 6) if add is not None else 10, (timeline.RULER_HEIGHT - button.height()) // 2)
    button.show()
    page.track_height_button = button
    page.track_height_panel = panel
    return button
