"""Recognition progress page widgets (2026-10-07 visual system).

Only presentation lives here: state comes from the MainWindow's existing
pipeline-event handling. Every state shown must be backed by a real event;
nothing here animates fake progress or invents remaining time.
"""
from __future__ import annotations

import html

import qtawesome as qta
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QSizePolicy,
                               QVBoxLayout, QWidget)

from .i18n import bind_text, translate
from .typography import MONO_FONT_STACK, TITLE_FONT_STACK, UI_FONT_STACK


def _theme():
    from .theme_manager import theme_key
    from .ui_theme import theme_definition

    return theme_definition(theme_key())


# --------------------------------------------------------------------------
# Phase cards
# --------------------------------------------------------------------------

PHASE_STATE_LABELS = {
    "pending": "等待",
    "active": "进行中",
    "done": "已完成",
    "degraded": "完成 · 有回退",
    "failed": "需处理",
}


def phase_state_colors(theme, state: str) -> dict[str, str]:
    """Explicit per-state roles; never only a near-identical background."""
    if state == "active":
        return dict(fill=theme.accent_tint, border=theme.accent, badge=theme.accent,
                    glyph=theme.text_on_accent, label=theme.accent_text)
    if state == "done":
        return dict(fill="transparent", border=theme.border, badge=theme.success,
                    glyph=theme.app_background, label=theme.success)
    if state == "degraded":
        return dict(fill=theme.warning_soft, border=theme.warning, badge=theme.warning,
                    glyph=theme.app_background, label=theme.warning)
    if state == "failed":
        return dict(fill=theme.danger_soft, border=theme.danger, badge=theme.danger,
                    glyph=theme.app_background, label=theme.danger)
    return dict(fill="transparent", border=theme.border, badge="transparent",
                glyph=theme.text_muted, label=theme.text_muted)


class ProgressPhaseCard(QFrame):
    """One of the four recognition phases with an explicit state marker.

    States: pending / active / done / degraded (finished, but an AI step fell
    back to its local source) / failed. Each state differs by glyph, label
    text and colour role, not only by fill.
    """

    def __init__(self, icon_name: str, title: str, subtitle: str, accent: str, *, number: int = 0):
        super().__init__()
        self.setObjectName("phaseCard")
        self.icon_name = icon_name
        self.accent = accent
        self.number = number
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(52, 10, 14, 10)
        layout.setSpacing(0)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("phaseTitle")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("phaseSubtitle")
        self.subtitle_label.hide()
        self.state_label = QLabel("等待")
        self.state_label.setObjectName("phaseState")
        # Long translated qualifiers must not widen the four-column stepper.
        self.state_label.setMinimumWidth(0)
        self.state_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title_label.setMinimumWidth(0)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.detail = ""
        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.state_label)
        layout.addLayout(text_layout, 1)
        # Back-compat handle: callers/tests treat the badge as an icon label.
        self.icon_label = self
        self._state = ""
        self._pulse_light = False
        self._pulse = QTimer(self)
        self._pulse.setInterval(900)
        self._pulse.setTimerType(Qt.TimerType.CoarseTimer)
        self._pulse.timeout.connect(self._toggle_active_pulse)
        self.set_state("pending")

    def _state_palette(self, state: str):
        theme = _theme()
        colors = phase_state_colors(theme, state)
        return colors["fill"], colors["border"], colors["label"], PHASE_STATE_LABELS.get(state, "等待")

    def _repaint_state(self) -> None:
        theme = _theme()
        colors = phase_state_colors(theme, self._state)
        self.title_label.setStyleSheet(
            f"color: {theme.text if self._state != 'pending' else theme.text_secondary};"
            f" font-family: {UI_FONT_STACK}; font-size: 14px; font-weight: 600; background: transparent;")
        self.state_label.setStyleSheet(
            f"color: {colors['label']}; font-family: {UI_FONT_STACK}; font-size: 12px; font-weight: 500;"
            " background: transparent;")
        self.update()

    def refresh_theme_palette(self) -> None:
        self._repaint_state()

    def _toggle_active_pulse(self):
        if self._state != "active":
            return
        self._pulse_light = not self._pulse_light
        self.update()

    def set_detail(self, text: str) -> None:
        """Short factual qualifier shown after the state (e.g. fallback count)."""
        self.detail = str(text or "")
        self._apply_label()

    def _apply_label(self):
        label = PHASE_STATE_LABELS.get(self._state, "等待")
        if self.detail and self._state in {"degraded", "failed"}:
            bind_text(self.state_label, "{state} · {detail}", state=translate(label), detail=self.detail)
        else:
            bind_text(self.state_label, label)
        self._state_full = self.state_label.text()
        self.setToolTip(self._state_full)
        self._elide_state()

    def _elide_state(self):
        full = getattr(self, "_state_full", self.state_label.text())
        width = self.state_label.width()
        if width > 20:
            self.state_label.setText(self.state_label.fontMetrics().elidedText(full, Qt.TextElideMode.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide_state()

    def set_state(self, state: str):
        if state == self._state:
            return
        self._state = state
        self._apply_label()
        self._repaint_state()
        if state == "active":
            self._pulse_light = False
            self._pulse.start()
        else:
            self._pulse.stop()

    def paintEvent(self, event):
        theme = _theme()
        colors = phase_state_colors(theme, self._state)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if colors["fill"] != "transparent":
            painter.setBrush(QColor(colors["fill"]))
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor(colors["border"]), 1)
        if self._state == "pending":
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawRoundedRect(rect, 10, 10)
        # State badge: 26px circle with glyph.
        badge = QRectF(14, (self.height() - 26) / 2, 26, 26)
        if self._state == "pending":
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.border_strong), 1.5))
            painter.drawEllipse(badge)
            font = QFont(self.font())
            font.setPixelSize(12)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(self.number or ""))
        elif self._state == "active":
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.accent_text), 2))
            painter.drawEllipse(badge.adjusted(1, 1, -1, -1))
            dot = QColor(theme.accent_text)
            dot.setAlphaF(1.0 if not self._pulse_light else 0.55)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot)
            painter.drawEllipse(badge.center(), 5, 5)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["badge"]))
            painter.drawEllipse(badge)
            glyph = "fa5s.check" if self._state == "done" else "fa5s.exclamation"
            qta.icon(glyph, color=colors["glyph"]).paint(painter, badge.adjusted(7, 7, -7, -7).toRect())
        painter.end()


class RunningIndicator(QLabel):
    """Small status pill; readable without relying on motion."""

    def __init__(self, parent=None):
        super().__init__("运行中", parent)
        self._step = 0
        self._running = False
        self._apply_theme()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(320)
        self._timer.timeout.connect(self._tick)

    def _apply_theme(self) -> None:
        theme = _theme()
        if self._running:
            color, background, border = theme.accent_text, theme.accent_tint, theme.accent
        else:
            color, background, border = theme.text_secondary, theme.surface_elevated, theme.border_strong
        self.setStyleSheet(
            f"background:{background}; color:{color}; border:1px solid {border}; border-radius:11px;"
            f" padding:2px 10px; font-family:{UI_FONT_STACK}; font-size:12px; font-weight:500;")

    def refresh_theme_palette(self) -> None:
        self._apply_theme()

    def _tick(self):
        self._step = (self._step + 1) % 4
        bind_text(self, '运行中{value0}', value0=' ·' * self._step)

    def set_running(self, running: bool):
        running = bool(running)
        if running == self._running:
            return
        self._running = running
        self._apply_theme()
        if running:
            self._timer.start()
            self._tick()
        else:
            self._timer.stop()
            self._step = 0
            bind_text(self, '阶段衔接')


# --------------------------------------------------------------------------
# Task feed rows
# --------------------------------------------------------------------------

FEED_ICONS = {
    "准备": "fa5s.hourglass-start",
    "开始": "fa5s.play",
    "运行中": "fa5s.play",
    "完成": "fa5s.check",
    "已回退": "fa5s.exclamation-triangle",
    "失败": "fa5s.exclamation",
    "缓存": "fa5s.database",
    "并行": "fa5s.project-diagram",
    "批次": "fa5s.layer-group",
    "素材": "fa5s.file-video",
    "取消": "fa5s.stop",
    "自愈": "fa5s.shield-alt",
    "跳过": "fa5s.forward",
    "交付": "fa5s.save",
    "任务配置": "fa5s.sliders-h",
    "说话人区分": "fa5s.user-friends",
    "最终字幕": "fa5s.closed-captioning",
    "临时转写（待校对）": "fa5s.closed-captioning",
}

FEED_TONES = {
    "完成": "success", "素材": "success", "自愈": "success",
    "开始": "accent", "运行中": "accent",
    "失败": "danger", "取消": "danger",
    "已回退": "warning",
    "缓存": "info", "并行": "info", "批次": "info", "交付": "info", "任务配置": "info",
    "说话人区分": "info", "最终字幕": "info", "临时转写（待校对）": "info", "跳过": "muted",
}


def tone_color(theme, tone: str) -> str:
    return {
        "success": theme.success, "warning": theme.warning, "danger": theme.danger,
        "info": theme.info, "accent": theme.accent_text, "muted": theme.text_muted,
    }.get(tone, theme.text_secondary)


class TaskEventCard(QFrame):
    """Compact feed row. Stage rows update in place (start → finished) so the
    feed reads as one line per stage instead of repeated start/finish cards.
    Supplementary events render as quieter indented rows."""

    ICONS = FEED_ICONS

    def __init__(self, badge: str, message: str, color: str = "", parent=None, *, nested: bool = False):
        super().__init__(parent)
        self.setObjectName("taskEventRow")
        self._badge = str(badge)
        self._message = str(message)
        self._accent = str(color)
        self._nested = nested
        self._tone = FEED_TONES.get(self._badge, "muted")
        row = QHBoxLayout(self)
        row.setContentsMargins(26 if nested else 8, 4, 8, 4)
        row.setSpacing(10)
        self.icon = QLabel()
        self.icon.setObjectName("eventIcon")
        self.icon.setFixedSize(QSize(18, 18))
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        self.message_label = bind_text(QLabel(), message)
        self.message_label.setObjectName("eventMessage")
        self.message_label.setWordWrap(True)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.message_label, 1)
        self.badge_label = bind_text(QLabel(), badge)
        self.badge_label.setObjectName("eventBadge")
        row.addWidget(self.badge_label, 0, Qt.AlignmentFlag.AlignTop)
        self._apply_theme(_theme())

    def set_event(self, badge: str, message: str | None = None, *, template=None, **arguments):
        self._badge = str(badge)
        self._tone = FEED_TONES.get(self._badge, "muted")
        bind_text(self.badge_label, badge)
        if template is not None:
            bind_text(self.message_label, template, **arguments)
        elif message is not None:
            bind_text(self.message_label, message)
        self._apply_theme(_theme())

    def _apply_theme(self, theme) -> None:
        color = tone_color(theme, self._tone)
        # 2026-10-07: feed copy is primary reading text on this page (user: too small).
        size = 14 if self._nested else 15
        self.icon.setPixmap(qta.icon(self.ICONS.get(self._badge, "fa5s.circle"), color=color).pixmap(QSize(14, 14)))
        self.setStyleSheet(
            "QFrame#taskEventRow { background: transparent; border: 0; }"
            f"QLabel#eventBadge {{ color: {color}; font-family: {UI_FONT_STACK}; font-size: 13px; font-weight: 500; }}"
            f"QLabel#eventMessage {{ color: {theme.text if not self._nested else theme.text_secondary};"
            f" font-family: {UI_FONT_STACK}; font-size: {size}px; font-weight: 500; }}")

    def refresh_theme_palette(self) -> None:
        self._apply_theme(_theme())


class ResizeWatcher(QObject):
    """Calls ``callback`` after the watched widget's own resize settles."""

    def __init__(self, widget, callback):
        super().__init__(widget)
        self._callback = callback
        widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self._callback()
        return False


class FeedList(QListWidget):
    """Task feed whose word-wrapped rows are re-measured at the real width."""

    def add_row(self, card, limit: int = 80):
        item = QListWidgetItem()
        self.addItem(item)
        self.setItemWidget(item, card)
        self._fit(item, card)
        while self.count() > limit:
            removed = self.takeItem(0)
            del removed
        self.scrollToBottom()
        return item

    def _fit(self, item, card):
        width = max(160, self.viewport().width() - 4)
        layout = card.layout()
        height = layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else card.sizeHint().height()
        item.setSizeHint(QSize(0, max(26, height)))

    def refit(self, card):
        for index in range(self.count()):
            item = self.item(index)
            if self.itemWidget(item) is card:
                self._fit(item, card)
                return

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for index in range(self.count()):
            item = self.item(index)
            card = self.itemWidget(item)
            if card is not None:
                self._fit(item, card)


class ElidedRowsLabel(QWidget):
    """Live model evidence rows: each line elided to width, full text on hover."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("liveEvidence")
        self._rows: list[str] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_rows(self, rows):
        rows = [str(row) for row in rows if str(row).strip()]
        if rows == self._rows:
            return
        self._rows = rows
        self.setToolTip("\n".join(rows))
        self.setAccessibleDescription("\n".join(rows))
        self.updateGeometry()
        self.update()

    def rows(self):
        return list(self._rows)

    def setText(self, text):  # bind_text / legacy QLabel callers
        self.set_rows(str(text or "").splitlines())

    def text(self):
        return "\n".join(self._rows)

    def _font(self):
        font = QFont(self.font())
        font.setPixelSize(13)
        return font

    def sizeHint(self):
        metrics = QFontMetrics(self._font())
        return QSize(300, max(0, len(self._rows)) * (metrics.height() + 4))

    def minimumSizeHint(self):
        return QSize(0, self.sizeHint().height())

    def paintEvent(self, event):
        theme = _theme()
        painter = QPainter(self)
        font = self._font()
        painter.setFont(font)
        metrics = QFontMetrics(font)
        y = 0
        for row in self._rows:
            label, _, rest = row.partition(" · ")
            x = 0
            painter.setPen(QColor(theme.text_secondary))
            if rest:
                head = label + "  "
                painter.drawText(x, y + metrics.ascent() + 2, head)
                x += metrics.horizontalAdvance(head)
                painter.setPen(QColor(theme.text_muted))
                painter.drawText(x, y + metrics.ascent() + 2,
                                 metrics.elidedText(rest, Qt.TextElideMode.ElideRight, max(0, self.width() - x)))
            else:
                painter.drawText(0, y + metrics.ascent() + 2,
                                 metrics.elidedText(row, Qt.TextElideMode.ElideRight, self.width()))
            y += metrics.height() + 4
        painter.end()


def resource_fields(resource: str) -> list[tuple[str, str]]:
    """Split a stage resource string into labelled facts for display only.

    ``grok_oauth/grok-4.7 · grok_cli+说话人插话保护`` → 服务 / 模型 / 运行方式.
    Unknown shapes are shown verbatim as one row; nothing is inferred.
    """
    text = str(resource or "").strip()
    if not text:
        return []
    parts = [part.strip() for part in text.replace("·", " · ").split(" · ") if part.strip()]
    fields: list[tuple[str, str]] = []
    first = parts[0]
    if "/" in first and " " not in first and not first.startswith(("http", "C:", "D:")):
        provider, _, model = first.partition("/")
        fields.append(("服务", provider))
        fields.append(("模型", model))
        parts = parts[1:]
    for part in parts:
        device = part.upper().replace("（", "(").split("(")[0].strip()
        fields.append(("运行设备" if device in {"GPU", "CPU", "CPU/GPU"} else "运行方式", part))
    return fields


# --------------------------------------------------------------------------
# Run log styling (shared by the live log and the completion log)
# --------------------------------------------------------------------------

FATAL_MARKERS = ("traceback", "[文件失败]", "[阶段失败]", "已停止写入", "fatal error", "致命")
RECOVERABLE_MARKERS = ("[警告]", "warning", "最终回退", "连续失败", "403", "forbidden", "回退")


def log_line_tone(line: str, level: str = "stdout") -> str:
    compact = str(line or "")
    lowered = compact.lower()
    stripped = compact.lstrip()
    if any(marker in lowered for marker in FATAL_MARKERS):
        return "error"
    if any(marker in lowered for marker in RECOVERABLE_MARKERS):
        return "warning"
    if level == "stderr":
        return "stderr"
    if stripped.startswith("[阶段完成]"):
        return "success"
    if stripped.startswith("[阶段") or stripped.startswith("===="):
        return "stage"
    if "缓存命中" in compact or "缓存写入" in compact or "缓存跳过" in compact:
        return "cache"
    if "完成" in compact or "成功" in compact:
        return "success"
    return "plain"


def log_line_html(line: str, level: str = "stdout", theme=None) -> str:
    """Theme-derived log row. Background washes only for warnings/errors and
    stage headers; ordinary output stays plain for readability."""
    theme = theme or _theme()
    tone = log_line_tone(line, level)
    from .ui_theme import blend_hex

    base = theme.log_background
    # Every row names its background explicitly: QTextEdit blocks inherit the
    # previous block's background when a row says "transparent".
    color, background, weight = {
        "error": (theme.danger, blend_hex(base, theme.danger, 0.16), 500),
        "warning": (theme.warning, blend_hex(base, theme.warning, 0.13), 500),
        "stderr": (theme.text_muted, base, 500),
        "success": (theme.success, base, 500),
        "stage": (theme.log_text, blend_hex(base, theme.accent, 0.16), 500),
        "cache": (theme.info, base, 500),
    }.get(tone, (blend_hex(theme.log_text, theme.text_muted, 0.35), base, 500))
    safe = html.escape(str(line).rstrip()).replace(" ", "&nbsp;")
    # Highlights are character-level spans: a block-level background would be
    # inherited by every later QTextEdit.append() block.
    if background != base:
        safe = f'<span style="background-color:{background};">{safe}&nbsp;</span>'
    return (f'<div style="color:{color}; margin:0; font-weight:{weight}; white-space:pre;">{safe}</div>')


def log_surface_qss(theme) -> str:
    return (f"QTextEdit#consoleLog, QTextEdit#resultConsole {{ background: {theme.log_background}; "
            f"color: {theme.log_text}; border: 1px solid {theme.border}; border-radius: 8px; padding: 8px 4px; "
            f"font-family: {MONO_FONT_STACK}; font-size: 13px; "
            f"selection-background-color: {theme.selected}; selection-color: {theme.text}; }}")


def progress_page_qss(theme) -> str:
    """Page-scoped surfaces for the progress page (token-derived)."""
    from .ui_theme import blend_hex
    return f"""
QFrame#progressHero {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 12px; }}
QFrame#currentStageCard, QFrame#eventFeedCard, QFrame#consoleCard {{
    background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 12px; }}
/* The step that is running now is the page's focal point (brand wash). */
QFrame#currentStageCard {{ background: {blend_hex(theme.surface, theme.accent_text, 0.08)};
    border-color: {blend_hex(theme.surface, theme.accent_text, 0.45)}; }}
QLabel#progressTitle {{ color: {theme.text}; font-family: {TITLE_FONT_STACK}; font-size: 22px; font-weight: 800; background: transparent; }}
QLabel#progressContext {{ color: {theme.text_secondary}; font-size: 13px; font-weight: 500; background: transparent; }}
QLabel#progressPercent {{ color: {theme.accent_text}; font-family: {TITLE_FONT_STACK}; font-size: 30px; font-weight: 800;
    background: transparent; border: 0; padding: 0; }}
QLabel#progressElapsedCaption {{ color: {theme.text_muted}; font-size: 12px; font-weight: 500; background: transparent; }}
QLabel#progressElapsed {{ color: {theme.text}; font-family: {MONO_FONT_STACK}; font-size: 15px; font-weight: 600;
    background: transparent; border: 0; padding: 0; }}
QProgressBar#progressBar {{ background: {theme.panel}; border: 0; border-radius: 3px; min-height: 6px; max-height: 6px; }}
QProgressBar#progressBar::chunk {{ background: {theme.accent}; border-radius: 3px; }}
QLabel#stageEyebrow {{ color: {theme.accent_text}; font-size: 12px; font-weight: 600; background: transparent; }}
QLabel#stageLarge {{ color: {theme.text}; font-family: {UI_FONT_STACK}; font-size: 20px; font-weight: 600; background: transparent; }}
QLabel#stageFactKey {{ color: {theme.text_muted}; font-size: 13px; font-weight: 500; background: transparent; }}
QLabel#stageFactValue {{ color: {theme.text}; font-size: 14px; font-weight: 500; background: transparent; }}
QLabel#sectionCaption {{ color: {theme.text}; font-size: 15px; font-weight: 600; background: transparent; }}
QLabel#sectionNote {{ color: {theme.text_muted}; font-size: 12px; font-weight: 500; background: transparent; }}
QListWidget#eventFeed {{ background: transparent; border: 0; padding: 0; outline: 0; }}
QListWidget#eventFeed::item {{ border: 0; margin: 0; padding: 0; background: transparent; }}
QListWidget#eventFeed::item:hover, QListWidget#eventFeed::item:selected {{ background: transparent; }}
QFrame#progressFooterRule {{ background: {theme.border}; border: 0; min-height: 1px; max-height: 1px; }}
QSplitter#progressSplitter::handle {{ background: transparent; }}
QSplitter#progressSplitter::handle:hover {{ background: {theme.border}; }}
""" + log_surface_qss(theme)
