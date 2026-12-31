"""The AI block of the home page (2026-12-20): who does the work, whether it is connected, the way in.

User (rounds 6 - 8): the block was too thin, 已连接 and the time of the last test did not show, and people
forget to press AI 设置. It is one thick row in the theme colour now, on the three lines of the model
cards above it: the service, its state and last test, the button. Under them four ticks say what it does.
Without a connected AI only what still runs locally keeps its tick, and the button is the bright one.

``HomeAiCard`` keeps the small surface of ``SettingTile`` (``clicked``, ``set_summary``, ``apply_density``,
``title_label``, ``summary_label``, ``icon_label``, ``chevron``) for the callers of ``setting_tiles["ai"]``.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QWidget

from ..design.home_colours import home_colours, mix
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text
from .home_paint import CARD_RADIUS, InkLabel, PlateMixin, ThickButton, columns, draw_glyph, fitted_size, paint_focus, FRAME_RADIUS
from .ui_zoom import logical, px

# feature_gate() answers plus the running test (ai_connection_record).
READY, OFF, NO_KEY, UNTESTED, FAILED, TESTING = "ready", "off", "no_key", "untested", "failed", "testing"

STATE_CHIP = {READY: "已连接", NO_KEY: "未连接", UNTESTED: "还没测试", FAILED: "测试没通过",
              OFF: "已关闭", TESTING: "正在测试…"}
# One short line beside the state; the whole sentence is its tooltip.
NEXT = {NO_KEY: "这批先用本地规则断句", UNTESTED: "测试一次就能用", FAILED: "检查 Key 和模型再试",
        OFF: "这批用本地规则断句", TESTING: "正在用存好的 Key 测试"}
SUMMARY = {
    NO_KEY: "这里配置用于断句的文字 AI，与上方转写服务分别设置。未配置时先用本地规则断句。",
    UNTESTED: "文字 AI 配置已保存，尚未测试连接。本次按已选择的断句开关执行；可先测试服务是否可用。",
    FAILED: "上次连接测试失败，配置已保留。打开设置查看原因、检查服务地址和模型后重试。",
    OFF: "AI 已关闭，这批用本地规则断句。打开后能按意思断句、校对错字和翻译字幕。",
    TESTING: "正在用已保存的服务和 Key 测试连接…",
}
FEATURES = (("group", "按意思断句"), ("polish", "字幕校对"), ("terms", "本地词库匹配"), ("translate", "翻译字幕"))


@dataclass(frozen=True)
class AiCardView:
    """What the block shows: the gate state and, once known, who does the work."""
    state: str
    service: str = ""
    model: str = ""
    tested_at: str = ""
    polish_on: bool = True
    group_on: bool = True
    configured: bool = False
    auxiliary_ready: bool = True

    @property
    def locked(self) -> bool:
        return self.state != READY


class _StatePill(InkLabel):
    """已连接 with a filled dot, anything else with a ring: the state never depends on colour alone."""

    def __init__(self, parent=None):
        super().__init__("", 15, self._tone, heavy=True, parent=parent)
        self.setObjectName("homeAiState")
        self.good = False
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

    def _tone(self, home) -> str:
        return home.ready if self.good else home.problem

    def text_width(self) -> int:
        return super().text_width() + px(12 + 10 + 8 + 14)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self.text_width(), px(34))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, tone = QRectF(self.rect()), QColor(self._tone(home))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(home.pale))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        dot = QRectF(px(12), rect.center().y() - px(5), px(10), px(10))
        if self.good:
            painter.setBrush(tone)
        else:
            width = px(22) / 10
            painter.setPen(QPen(tone, width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            dot = dot.adjusted(width / 2, width / 2, -width / 2, -width / 2)
        painter.drawEllipse(dot)
        font = self.text_font()
        painter.setFont(font)
        painter.setPen(tone)
        words = rect.adjusted(px(12 + 10 + 8), 0, -px(10), 0)
        painter.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, words.width()))
        painter.end()


class _Tick(InkLabel):
    """One thing the AI does: ticked when it will, a ring when it will not."""

    def __init__(self, parent=None):
        super().__init__("", 14.5, lambda home: home.theme_ink, heavy=True, parent=parent)
        self.setObjectName("homeAiFeature")
        self.on = True

    def set_on(self, on: bool) -> None:
        self.on = self.heavy = bool(on)
        self.setProperty("on", self.on)
        self.updateGeometry()
        self.update()

    def text_width(self) -> int:
        return super().text_width() + px(28)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = px(20)
        mark = QRectF(0, (self.height() - side) / 2, side, side)
        if self.on:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mix(home.theme, home.theme_ink, 0.22)))
            painter.drawEllipse(mark)
            draw_glyph(painter, "fa5s.check", home.theme_ink, mark.center(), px(10))
        else:
            painter.setPen(QPen(QColor(mix(home.theme, home.theme_ink, 0.6)), px(15) / 10))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(mark.adjusted(1, 1, -1, -1))
        font = self.text_font()
        painter.setFont(font)
        painter.setPen(QColor(home.theme_ink if self.on else mix(home.theme, home.theme_ink, 0.8)))
        words = QRectF(side + px(8), 0, self.width() - side - px(8), self.height())
        painter.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, words.width()))
        painter.end()


class _Mark(QLabel):
    """The icon square at the left."""

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(home.pale))
        painter.drawRoundedRect(QRectF(self.rect()), px(CARD_RADIUS), px(CARD_RADIUS))
        draw_glyph(painter, "fa5s.project-diagram", home.pale_accent, QRectF(self.rect()).center(), self.height() * 0.46)
        painter.end()


class HomeAiCard(PlateMixin, QFrame):
    """AI 智能断句: the service | its state | the button, and four ticks."""

    clicked = Signal(bool)
    toggled = Signal(bool)   # SettingTile surface; the block never toggles
    connect_requested = Signal()
    test_requested = Signal()
    settings_requested = Signal()
    help_requested = Signal()
    plate_kind = "theme"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("homeAiCard")
        self.setProperty("uiZoomOwnSize", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind_text(self, 'AI 智能断句', property='accessibleName')
        self._view = AiCardView(NO_KEY)
        self._compact = self._pressed = False
        self._detail = ""
        self.block = 106

        self.icon_label = _Mark(self)
        self.title_label = InkLabel("", 19, lambda home: home.theme_ink, heavy=True, parent=self)
        self.title_label.setObjectName("homeAiTitle")
        bind_text(self.title_label, 'AI 智能断句')
        self.service_label = InkLabel("", 14.5, lambda home: home.theme_ink, parent=self)
        self.service_label.setObjectName("homeAiService")
        self.state_chip = _StatePill(self)
        self.summary_label = InkLabel("", 15, lambda home: home.theme_ink, heavy=True, parent=self)
        self.summary_label.setObjectName("homeAiSummary")
        self.feature_row = QWidget(self)
        self.feature_row.setProperty("uiZoomOwnSize", True)
        self.features: dict[str, _Tick] = {}
        for key, words in FEATURES:
            tick = self.features[key] = _Tick(self.feature_row)
            bind_text(tick, words)

        def button(text: str, role: str, icon: str, signal) -> ThickButton:
            made = ThickButton(text, self, role=role, height=56, depth=5, size=18, ground="theme")
            bind_text(made, text)
            install_themed_icon(made, icon, "on_accent")
            made.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            made.clicked.connect(signal.emit)
            return made
        self.connect_button = button("连接 AI", "main", "fa5s.plug", self.connect_requested)
        self.test_button = button("测试连接", "main", "fa5s.plug", self.test_requested)
        bind_text(self.test_button, '用已保存的服务和 Key 测试一次；通过后才能用翻译和术语库校对', property='toolTip')
        self.settings_button = button("AI 设置", "ai", "fa5s.cog", self.settings_requested)
        # 2026-10-15: the picture explainer for people who never heard of a key.
        self.help_button = button("API Key 是什么？", "ai", "fa5s.question-circle", self.help_requested)

        bind_text(self.help_button, 'API Key 是什么？', property='toolTip')
        self.chevron = QLabel(self)      # SettingTile surface: there is none in this block
        self.chevron.hide()
        for child in (self.icon_label, self.title_label, self.service_label, self.state_chip, self.summary_label,
                      self.feature_row, *self.features.values()):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_view(self._view)

    # ---- SettingTile surface -------------------------------------------------
    def set_summary(self, text: str) -> None:
        """The saved/draft detail line from ``_refresh_ai_summary``: kept as the hover text."""
        self._detail = str(text or "")
        self.setToolTip(self._detail)

    def apply_density(self, _comfortable: bool) -> None:
        return None

    def isChecked(self) -> bool:
        return False

    def setChecked(self, _checked: bool) -> None:
        return None

    # ---- state ---------------------------------------------------------------
    @property
    def view(self) -> AiCardView:
        return self._view

    def set_compact(self, compact: bool) -> None:
        """A short window: one row, no ticks."""
        compact = bool(compact)
        if compact != self._compact:
            self._compact = compact
            self.feature_row.setVisible(not compact)
            self._arrange()

    def set_view(self, view: AiCardView) -> None:
        self._view = view
        ready = view.state == READY
        self.setProperty("aiLock", view.locked)
        self.state_chip.good = ready
        self.state_chip.setProperty("state", "ready" if ready else "warn" if view.state == FAILED else "lock")
        configured_off = view.state == OFF and view.configured
        bind_text(self.state_chip, "已配置 · 本次未启用" if configured_off else STATE_CHIP.get(view.state, "未连接"))
        if view.service and view.model:
            bind_text(self.service_label, '{service} · {model}', service=view.service, model=view.model)
        elif view.service or ready:
            bind_text(self.service_label, '{service} · 默认模型', service=view.service or "AI")
        elif view.state == NO_KEY:
            bind_text(self.service_label, '还没接上文字 AI')
        else:
            bind_text(self.service_label, '断句、校对和翻译都用它')
        self.summary_label.short = ""
        if not ready:
            bind_text(self.summary_label, NEXT.get(view.state, NEXT[NO_KEY]))
            bind_text(self.summary_label, "文字 AI 服务已保存，本次仍按本地规则断句。点击打开 AI，在设置中确认启用。"
                      if configured_off else SUMMARY.get(view.state, SUMMARY[NO_KEY]), property='toolTip')
        elif view.tested_at:
            bind_text(self.summary_label, '{time} 测试通过', time=view.tested_at)
            self.summary_label.short = '测试通过'          # where the time does not fit it is in the tooltip
        else:
            bind_text(self.summary_label, '测试通过')
        # Nothing but the local glossary runs while the AI does not.
        for key, on in (("group", ready and view.group_on), ("polish", ready and view.polish_on), ("terms", True),
                        ("translate", ready and view.auxiliary_ready)):
            self.features[key].set_on(on)
        self.feature_row.setVisible(not self._compact)
        self.connect_button.setVisible(view.state in (NO_KEY, OFF))
        bind_text(self.connect_button, '打开 AI' if view.state == OFF else '连接 AI')
        self.test_button.setVisible(view.state in (UNTESTED, FAILED, TESTING))
        self.test_button.setEnabled(view.state != TESTING)
        bind_text(self.test_button, {FAILED: '重新测试', TESTING: '正在测试…'}.get(view.state, '测试连接'))
        self.settings_button.setVisible(view.state in (READY, UNTESTED, FAILED, TESTING))
        self.help_button.setVisible(view.state == NO_KEY)
        self._arrange()
        self.update()

    def refresh_theme(self) -> None:
        ring = home_colours().ai_ring
        for button in (self.connect_button, self.test_button):
            button.ring = ring
        self.update()

    # ---- places ----------------------------------------------------------------
    def set_block(self, height: float) -> None:
        self.block = height
        self.set_compact(height < 84)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(700), px(self.block))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(420), px(56))

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def showEvent(self, event):  # noqa: N802 - Qt override
        self.refresh_theme()
        super().showEvent(event)

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()
        self.updateGeometry()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._arrange()
        return super().event(event)

    def _arrange(self) -> None:
        thirds, inset = columns(self.width(), 3), px(16)
        scale = max(1.0, min(1.3, logical(self.height()) / 106, logical(thirds[0][1]) / 336))
        small = self._compact
        side = px(40 if small else 46 * scale)
        gap, tick = px(10 * scale), px(22 * scale)
        tall = side if small else side + gap + tick
        top = (self.height() - tall) // 2
        left, width = thirds[0]
        self.icon_label.setGeometry(left + inset, top, side, side)
        self.title_label.set_size(fitted_size(self.title_label.text(), (17 if small else 19) * scale, 14,
                                              width - inset - side - px(12)))
        self.service_label.set_size((13 if small else 14.5) * scale)
        start, room = left + inset + side + px(12), width - inset - side - px(12)
        half = side // 2
        self.title_label.setGeometry(start, top, room, half + px(2))
        self.service_label.setGeometry(start, top + half + px(1), room, half)
        left, width = thirds[1]
        self.state_chip.set_size(15 * min(scale, 1.2))
        pill = min(self.state_chip.sizeHint().width(), width - inset)
        high = px(30 if small else 34 * scale)
        self.state_chip.setGeometry(left + inset, top + (side - high) // 2, pill, high)
        rest = left + inset + pill + px(11)
        room = max(0, thirds[2][0] - px(6) - rest)
        self.summary_label.set_size(fitted_size(self.summary_label.text(), 15 * min(scale, 1.2), 12.5, room,
                                                heavy=self.summary_label.heavy))
        self.summary_label.setGeometry(rest, top, room, side)
        # The ticks stand on the cards' lines and half way between them.
        self.feature_row.setGeometry(0, top + side + gap, thirds[2][0], tick)
        halves = columns(self.width(), 6)
        for index, mark in enumerate(self.features.values()):
            x, w = halves[index]
            mark.set_size(fitted_size(mark.text(), 14.5 * min(scale, 1.2), 12, w - inset + px(6) - px(28)))
            mark.setGeometry(x + inset, 0, w - inset + px(6), tick)
        shown = [b for b in (self.connect_button, self.test_button, self.settings_button, self.help_button)
                 if not b.isHidden()]
        face = min(56 * min(scale, 1.2), logical(self.height()) - 22)
        self._place_actions(shown, thirds[2], halves[4:], face, scale)

    def _place_actions(self, shown, column, slots, face, scale):
        """Keep the column edges. A longer label can use its neighbour's spare space."""
        pair = len(shown) == 2
        stacked = False
        pad = 8 if pair else 18
        if pair:
            from math import ceil
            for button in shown:
                button.text_size = 12.5
            needed = [ceil(b._content_width(b.text())) + 2 * px(pad) + 1 for b in shown]
            (left, first), (right, second) = slots
            if sum(needed) <= first + second:
                shift = max(needed[0] - first, min(0, second - needed[1]))
                slots = [(left, first + shift), (right + shift, second - shift)]
            else:
                stacked = True
                slots = [column, column]
                pad = max(2, min(pad, int(logical(column[1] - max(needed) + 2 * px(pad)) / 2)))
        else:
            slots = [column]
        for index, (button, (x, w)) in enumerate(zip(shown, slots)):
            button.pad = pad
            button.text_size = fitted_size(button.text(), (15.5 if pair else 18) * min(scale, 1.2), 12.5,
                                           w - 2 * px(pad) - px(28))
            if stacked:
                gap = min(px(5), max(0, self.height() - 2 * px(28)))
                high = (self.height() - gap - 2 * min(px(7), self.height() // 15)) // 2
                top = (self.height() - 2 * high - gap) // 2 + index * (high + gap)
            else:
                high = px(face) + px(button.side_height)
                top = (self.height() - high) // 2 + px(1)
            button.setGeometry(x, top, w, high)

    # ---- painting, whole-block click and keyboard --------------------------------
    def paintEvent(self, event):  # noqa: N802 - Qt override
        super().paintEvent(event)
        if self.hasFocus():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint_focus(painter, QRectF(self.rect()), home_colours().theme_ink, px(FRAME_RADIUS))
            painter.end()

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if self._pressed and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(False)
        self._pressed = False
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.hasFocus():
            self.clicked.emit(False)
            return
        super().keyPressEvent(event)


__all__ = ["AiCardView", "FAILED", "HomeAiCard", "NO_KEY", "OFF", "READY", "STATE_CHIP", "SUMMARY", "TESTING", "UNTESTED"]
