"""首页的三张模型卡：主力转写、字幕时间轴、文字复核（2026-12-20 重画）。

User (design rounds 4 - 9): the cards go from the accent to pale, lie flat and rise a little under the
pointer; the model's name carries the card; the review card has the same small switch as the glossary.

- The whole card opens the model list (mouse, Enter, Space): ``role_requested``.
- A model that is missing or an API that is not set up: the one action that fixes it stands where the
  state was (``recovery_requested``).
- The three names share one size, so they read as one row.

The cards place their parts by hand from the size they are given. The profiles of the old cards changed
their own size while Qt was laying the window out; two of them pushed each other until the stack ran out
(2026-10-22, 0xC00000FD). Nothing here asks for another size while it is being placed.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal, Slot
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QWidget

from twobyteasr.i18n import current_language, translate

from ..design.home_colours import Face, home_colours, mix
from ..design.themed_icons import install_themed_icon
from ..design.ui_motion import reduced_motion
from ..i18n import bind_text, tr
from .home_paint import (CARD_RADIUS, InkLabel, LinkButton, MiniSwitch, ThickButton, body_font, columns, draw_glyph,
                         fitted_size, paint_focus)
from .ui_zoom import effective_factor, logical, px

_ROLE_LABELS = {"primary": "主力转写", "timeline": "字幕时间轴", "review": "文字复核"}
_ROLE_DESCRIPTIONS = {
    "primary": "把语音转成文字，作为字幕初稿",
    "timeline": "断句、时间轴与字幕节奏校准",
    "review": "错词复核、专名与上下文纠正",
}
_ROLE_ICONS = {"primary": "fa5s.wave-square", "timeline": "fa5s.clock", "review": "fa5s.check-circle"}

CARD_HEIGHT = 152           # 100% px, as drawn
LANGUAGES_FROM = 132        # a lower card has no line of languages
LIFT = 3                    # how far a card rises under the pointer
NAME_PX, LEAST_NAME_PX = 22, 15


def card_colours(role: str, home=None) -> tuple[str, str]:
    """(ground, ink) of a role's card."""
    home = home or home_colours()
    return {"primary": home.first, "timeline": home.second}.get(role, home.third)


def model_tile_pixmap(model, size: int, ratio: float = 1.0):
    from ..local_models.model_icons import model_tile_pixmap as tile
    return tile(model, size, ratio)


class LanguageLine(QWidget):
    """The model's languages as plain words; one it does not know is faint."""

    def __init__(self, ink, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)
        self._ink = ink
        self.text_size = 13.5
        self._support = None

    def set_support(self, support: dict | None) -> None:
        from ..local_models.model_languages import BADGE_LANGUAGES, LANGUAGE_NAMES, TIER_NAMES
        self._support = support
        tiers = (support or {}).get("tiers") or {}
        self.setToolTip("\n".join(f"{tr(LANGUAGE_NAMES[code])}：{tr(TIER_NAMES[tiers[code]])}"
                                  for code in BADGE_LANGUAGES if tiers.get(code) in TIER_NAMES))
        self.update()

    def words(self) -> list[tuple[str, bool]]:
        """(short name, known) in the fixed order, then how many more there are."""
        from ..local_models.model_languages import BADGE_LANGUAGES, TIER_COLORS, more_text, short_name
        if self._support is None:
            return []
        language, tiers = current_language(), self._support.get("tiers") or {}
        line = [(short_name(code, language), TIER_COLORS.get(tiers.get(code, "unknown")) != "no") for code in BADGE_LANGUAGES]
        more = self._support.get("more")        # a number, or words such as "50+"
        if not more:
            return line
        return [*line, (translate(more_text(more, short=True), language).format(count=more), True)]

    def apply_ui_zoom(self, _factor) -> None:
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ground, ink = self._ink()
        font = body_font(self.text_size)
        painter.setFont(font)
        metrics, left = QFontMetricsF(font), 0.0
        for word, known in self.words():
            width = metrics.horizontalAdvance(word)
            if left + width > self.width():
                break
            painter.setPen(QColor(ink if known else mix(ground, ink, 0.45)))
            painter.drawText(QRectF(left, 0, width + 2, self.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, word)
            left += width + px(9)
        painter.end()


class _FixButton(ThickButton):
    """安装模型 / 配置 API on a model card; only its icon where the words do not fit (the tooltip says the rest)."""

    def __init__(self, card):
        super().__init__("", card, height=26, depth=2, radius=9, size=13, pad=10)
        self.setObjectName("recognitionRecovery")
        self._card = card
        self.glyph = "fa5s.download"

    def _face(self, home) -> Face:
        ground, ink = card_colours(self._card.role, home)
        # The bright button on the pale card, a pale one on the others.
        face = home.main if self._card.role == "review" else Face(home.pale, home.pale_ink, mix(ground, ink, 0.35), home.pale_accent)
        if self.underMouse() and not self.isDown():
            return Face(mix(face.face, face.ink, 0.06), face.ink, face.side, face.icon)
        return face

    def _paint_words(self, painter, rect, face) -> None:
        if self._content_width(self.text()) + 2 * px(6) > rect.width():
            draw_glyph(painter, self.glyph, face.icon or face.ink, rect.center(), px(self.text_size + 1))
            return
        super()._paint_words(painter, rect, face)


class RecognitionRoleCard(QFrame):
    """One model card. ``clicked`` opens the model list for its role."""

    clicked = Signal(str)                   # role
    recovery_requested = Signal(str, str)   # role, action: install / api
    switched = Signal(str, bool)            # role, on (the review card's switch)
    restore_requested = Signal(str)         # role: back to the model of the set in use

    def __init__(self, role: str, parent=None):
        super().__init__(parent)
        self.role = role
        self._native_layout = '_native_style' in QGuiApplication.instance().__dict__
        self.setObjectName("recognitionRoleCard")
        self.setProperty("role", role)
        self.setProperty("uiZoomOwnSize", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bind_text(self, '{value0} 模型卡', property='accessibleName', value0=_ROLE_LABELS.get(role, role))
        bind_text(self, '点击更换模型', property='toolTip')
        self._model = self._model_line = self._note = None
        self._recovery_action = self.model_id = ""
        self._tone = "muted"
        self.lift = 0.0         # 0 lying flat, 1 risen
        self.off = self.is_changed = False      # off: the model it would run, faint

        def role_ink(_home) -> str:
            return card_colours(role)[1]

        def ink(_home) -> str:
            ground, colour = card_colours(role)
            return mix(ground, colour, 0.62) if self.off else colour
        self.role_label = InkLabel(_ROLE_LABELS.get(role, role), 15, role_ink, heavy=True, parent=self)
        self.role_label.setObjectName("recognitionRoleLabel")
        self.switch = None
        if role == "review":
            self.switch = MiniSwitch("", self, on_card=True)
            bind_text(self.switch, "文字复核", property="accessibleName")
            bind_text(self.switch, "再听一遍挑错词。10 分钟左右的素材适合开；显存只有 6 GB 时先别开", property="toolTip")
            self.switch.toggled.connect(lambda on: self.switched.emit(self.role, on))
        # Where it runs stays a fact of its own (the state line and its tooltip are made from it).
        self.kind_badge = QLabel("", self)
        self.kind_badge.setObjectName("recognitionKindBadge")
        self.kind_badge.hide()
        self.status_badge = InkLabel("", 13.5, ink, parent=self)
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.recovery = _FixButton(self)
        self.recovery.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.recovery.hide()
        self.recovery.clicked.connect(lambda: self.recovery_requested.emit(self.role, self._recovery_action))
        self.undo = LinkButton("", self, size=13.5, ink=role_ink)
        bind_text(self.undo, "还原")
        bind_text(self.undo, "换回这套搭配原来的模型", property="toolTip")
        install_themed_icon(self.undo, "fa5s.undo-alt")
        self.undo.hide()
        self.undo.clicked.connect(lambda: self.restore_requested.emit(self.role))
        self.icon_label = QLabel(self)
        self.icon_label.setObjectName("recognitionRoleIcon")
        self.icon_label.setProperty("uiZoomOwnSize", True)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.model_label = InkLabel("—", NAME_PX, ink, heavy=True, parent=self)
        self.model_label.setObjectName("recognitionModelName")
        self.model_sub_label = InkLabel("", 12.5, ink, parent=self)
        self.model_sub_label.setObjectName("recognitionModelSub")
        self.description_label = InkLabel(_ROLE_DESCRIPTIONS.get(role, ""), 14, ink, parent=self)
        self.description_label.setObjectName("recognitionModelDescription")
        self.description_label.parts = " · "
        self.language_row = LanguageLine(lambda: (card_colours(role)[0], ink(None)), self)
        for child in (self.icon_label, self.role_label, self.model_label, self.model_sub_label, self.description_label,
                      self.status_badge):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._rise = QVariantAnimation(self)
        self._rise.setDuration(160)
        self._rise.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._rise.valueChanged.connect(self._lifted)

    # ---- what it shows ----------------------------------------------------------
    def retranslate(self, language: str | None = None):
        language = language or current_language()
        role_text = translate(_ROLE_LABELS.get(self.role, self.role), language)
        self.role_label.setText(role_text)
        self.setAccessibleName(f"{role_text} " + ("model card" if language == "en" else "模型卡"))
        self._arrange()

    def refresh_theme_palette(self) -> None:
        self._paint_icon()
        self.update()

    def set_state(self, model_name: str, kind: str, status: str, tone: str, recovery: str = ""):
        """model_name 主值；kind=本地/在线；status=已就绪/需要下载/未配置/已关闭；
        tone=good/warn/muted；recovery=唯一恢复动作文案（空=无）。"""
        name, _sep, model_id = model_name.partition(" · ")
        self.model_label.setText(name.strip() or model_name)
        self.model_id = model_id.strip()
        self.model_sub_label.setText(self.model_id)
        self.model_label.setToolTip(model_name if self.model_id else "")
        self.kind_badge.setText(kind)
        self._tone = tone if tone in ("good", "warn") else "muted"
        online = kind and kind == translate("在线", current_language())
        self.status_badge.setText(f"{kind} · {status}" if online and status else status)
        self.status_badge.setToolTip(f"{kind} · {status}" if kind and status else "")
        self.status_badge.setObjectName({"good": "recognitionStatusGood", "warn": "recognitionStatusWarn"}
                                        .get(tone, "recognitionStatusMuted"))
        self._recovery_action = recovery
        self.recovery.setText(recovery)
        self.recovery.glyph = "fa5s.download" if recovery in ("安装模型", tr("安装模型")) else "fa5s.cog"
        self.recovery.setAccessibleName(recovery)
        self.recovery.setToolTip(" · ".join(filter(None, (recovery, status))) if recovery else "")
        self._show_state()
        self._fit()

    def _show_state(self) -> None:
        """One thing at the right of the head: what to fix, the way back, or the state."""
        fix = bool(self._recovery_action)
        self.recovery.setVisible(fix)
        self.undo.setVisible(self.is_changed and not fix)
        self.status_badge.setVisible(bool(self.status_badge.text()) and not fix and not self.is_changed)

    def set_changed(self, changed: bool) -> None:
        """Another model than in the set in use: 还原 stands where the state was."""
        if changed != self.is_changed:
            self.is_changed = changed
            self._show_state()
            self._arrange()

    def set_off(self, off: bool) -> None:
        if off != self.off:
            self.off = off
            self._paint_icon()
            for child in self.findChildren(QWidget):
                child.update()

    def set_model(self, model=None, line=None):
        """The catalog model this role runs (None: nothing chosen, or off) and its line."""
        from ..local_models.model_languages import language_support
        self._model = model
        self._model_line = line if model is not None else None
        self._paint_icon()
        self.language_row.set_support(language_support(model.key) if model is not None else None)
        self._show_description()

    def set_note(self, note=None):
        """A short reason in place of the description (None: the description).

        2026-10-18: the timeline card says when the chosen model is not used
        for the spoken language, so the card and the model picker agree.
        """
        self._note = note
        self._show_description()

    def set_switch(self, on: bool) -> None:
        """Show whether this role runs, without asking for a change."""
        if self.switch is not None and self.switch.isChecked() != bool(on):
            self.switch.blockSignals(True)
            self.switch.setChecked(bool(on))
            self.switch.blockSignals(False)

    def _show_description(self) -> None:
        bind_text(self.description_label, self._note or self._model_line or _ROLE_DESCRIPTIONS.get(self.role, ""))

    def _paint_icon(self) -> None:
        size = self.icon_label.width()
        if size < 8:
            return
        if self._model is not None:
            logo = model_tile_pixmap(self._model, size, self.devicePixelRatioF())
            if self.off:
                faint = QPixmap(logo.size())
                faint.setDevicePixelRatio(logo.devicePixelRatio())
                faint.fill(Qt.GlobalColor.transparent)
                painter = QPainter(faint)
                painter.setOpacity(0.5)
                painter.drawPixmap(0, 0, logo)
                painter.end()
                logo = faint
            self.icon_label.setPixmap(logo)
            return
        ground, ink = card_colours(self.role)
        from .home_paint import glyph
        self.icon_label.setPixmap(glyph(_ROLE_ICONS.get(self.role, "fa5s.circle"), mix(ground, ink, 0.75),
                                        size * 0.6, self.devicePixelRatioF()))

    # ---- places ------------------------------------------------------------------
    def scale(self) -> float:
        """How much the words and the logo grow on a roomy card (2026-11-10: they looked lost on a big one)."""
        return max(1.0, min(1.6, logical(self.height()) / CARD_HEIGHT, logical(self.width()) / 336))

    def name_room(self) -> int:
        scale = self.scale()
        return self.width() - 2 * px(16) - px(44 * scale) - px(12) - px(8 + 11 * scale)

    def _fit(self) -> None:
        """The names of the three cards are fitted together by the row; a card on its own fits itself."""
        row = self.parentWidget()
        if isinstance(row, RecognitionPlanWidget):
            row.fit_names()
        else:
            self.set_name_px(fitted_size(self.model_label.text(), NAME_PX * self.scale(), LEAST_NAME_PX, self.name_room()))

    def set_name_px(self, size: float) -> None:
        self.model_label.set_size(size)
        self._arrange()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self._native_layout:
            row = self.parentWidget()
            if isinstance(row, RecognitionPlanWidget) and row._placing:
                row._fit_pending = True
                return
        self._arrange()
        self._fit()

    def showEvent(self, event):  # noqa: N802 - Qt override
        self.refresh_theme_palette()
        super().showEvent(event)

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()
        self._fit()

    def _arrange(self) -> None:
        if self._native_layout:
            # Each sibling resize asks all three cards to fit their labels.
            # Skip unchanged placements within this pass, including the
            # LayoutRequest that setGeometry posts back to this same card.
            key = (self.width(), self.height(), effective_factor(), self.devicePixelRatioF(), current_language(),
                   self.role_label.text(), self.model_label.text(), self.model_label.text_size, self.model_id,
                   self.recovery.text(), self.undo.text(), self.recovery.isHidden(), self.undo.isHidden())
            if self.__dict__.get('_placed') == key:
                return
            self._placed = key
        scale, inset, low = self.scale(), px(16), logical(self.height()) < LANGUAGES_FROM
        width = self.width() - 2 * inset
        self.role_label.set_size(15 * min(scale, 1.4))
        self.status_badge.set_size(13.5 * min(scale, 1.4))
        self.description_label.set_size(14 * min(scale, 1.4))
        self.language_row.text_size = 13.5 * min(scale, 1.4)
        self.model_sub_label.set_size(12.5 * min(scale, 1.4))
        head, logo = px(24 * scale), px(44 * scale)
        line = px(21 * min(scale, 1.45))
        rows = head + logo + line + (0 if low else line)
        # The space between the rows; what is left over goes above and below them evenly.
        gap = max(px(2), min(px(14 * scale), (self.height() - rows - 2 * px(12)) / (2 if low else 3)))
        top = max(px(6), (self.height() - rows - gap * (2 if low else 3)) / 2)
        role_width = min(self.role_label.text_width(), width)
        self.role_label.setGeometry(inset, round(top), role_width, head)
        start = inset + role_width + px(10)
        if self.switch is not None:
            size = self.switch.sizeHint()
            self.switch.setGeometry(start - px(2), round(top + (head - size.height()) / 2), size.width(), size.height())
            start += size.width()
        right = self.width() - inset
        self.status_badge.setGeometry(start, round(top), max(0, right - start), head)
        fix = self.recovery.sizeHint()
        room = right - start - px(6)
        fix_width = fix.width() if fix.width() <= room + px(8) else px(34)
        fix_height = max(fix.height(), px(30)) if self._native_layout else fix.height()
        self.recovery.setGeometry(right - fix_width, round(top + (head - fix.height()) / 2), fix_width, fix_height)
        back = self.undo.sizeHint()
        back_width = min(back.width(), max(px(30), right - start))
        self.undo.setGeometry(right - back_width + px(3), round(top + (head - back.height()) / 2), back_width, back.height())
        top += head + gap
        changed = self.icon_label.width() != logo
        self.icon_label.setGeometry(inset, round(top), logo, logo)
        if changed:
            self._paint_icon()
        left = inset + logo + px(12)
        room = max(0, self.name_room())
        self.model_label.setGeometry(left, round(top), room, logo)
        # The service or version behind the name, when all of it fits (the name's tooltip has it anyway). Under
        # the name it pushed the name up, so the name jumped from set to set (user, 2026-12-21).
        behind = left + min(self.model_label.text_width(), room) + px(8) + px(11 * scale) + px(10)
        wanted = self.model_sub_label.text_width()
        self.model_sub_label.setGeometry(behind, round(top) + px(2), wanted, logo)
        self.model_sub_label.setVisible(bool(self.model_id) and behind + wanted <= self.width() - inset)
        top += logo + gap
        self.description_label.setGeometry(inset, round(top), width, line)
        self.language_row.setGeometry(inset, round(top + line + gap), width, line)
        self.language_row.setVisible(not low)
        self.update()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._arrange()
        return super().event(event)

    # ---- painting ------------------------------------------------------------------
    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        ground, ink = card_colours(self.role, home)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, radius = QRectF(self.rect()), px(CARD_RADIUS)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ground))
        painter.drawRoundedRect(rect, radius, radius)
        if self.role == "review" and home.third_line:
            painter.setPen(QPen(QColor(home.third_line), px(15) / 10))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.8, 0.8, -0.8, -0.8), radius, radius)
        # The chevron right behind the name: the card opens a list.
        name = self.model_label.geometry()
        side = px(11 * self.scale())
        x = name.left() + min(self.model_label.text_width(), name.width()) + px(8) + side / 2
        draw_glyph(painter, "fa5s.chevron-down", ink, QPointF(x, name.center().y() + 1), side)
        if self.hasFocus():
            paint_focus(painter, rect, ink, radius)
        painter.end()

    # ---- pointer and keyboard ----------------------------------------------------------
    def _lifted(self, value) -> None:
        self.lift = float(value)
        row = self.parentWidget()
        if isinstance(row, RecognitionPlanWidget):
            row.place_cards()

    def _raise_to(self, end: float) -> None:
        self._rise.stop()
        if reduced_motion() or not self.isVisible():
            self._lifted(0.0)
            return
        self._rise.setStartValue(self.lift)
        self._rise.setEndValue(end)
        self._rise.start()

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self._raise_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self._raise_to(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.role)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.clicked.emit(self.role)
            return
        super().keyPressEvent(event)


class RecognitionPlanWidget(QWidget):
    """The three cards in three equal columns, with the room their shadow and their rise need."""

    role_requested = Signal(str)            # a card was pressed: open the model list for its role
    recovery_requested = Signal(str, str)   # role, action
    switched = Signal(str, bool)
    restore_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("recognitionPlan")
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.card_height, self.pad = CARD_HEIGHT, 12
        self._other_names: tuple[str, ...] = ()
        self._name_fit = None
        self._placing = self._fit_pending = False
        QGuiApplication.instance().fontDatabaseChanged.connect(self._forget_name_fit)
        self.cards: dict[str, RecognitionRoleCard] = {}
        for role in ("primary", "timeline", "review"):
            card = self.cards[role] = RecognitionRoleCard(role, self)
            card.clicked.connect(self.role_requested.emit)
            card.recovery_requested.connect(self.recovery_requested.emit)
            card.switched.connect(self.switched.emit)
            card.restore_requested.connect(self.restore_requested.emit)

    def set_card_height(self, height: float, pad: float = 12) -> None:
        if (height, pad) != (self.card_height, self.pad):
            self.card_height, self.pad = height, pad
            self.updateGeometry()
            self.place_cards()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(900), self.rise_room() + px(self.card_height) + px(self.pad))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(420), px(96))

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.place_cards()
        self.fit_names()

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.place_cards()
        self.fit_names()

    @staticmethod
    def rise_room() -> int:
        """The room over the resting cards: a risen one stays inside the widget, whole."""
        return px(LIFT)

    def place_cards(self) -> None:
        room = self.rise_room()
        height = max(px(60), self.height() - room - px(self.pad))
        self._placing = True
        try:
            for card, (left, width) in zip(self.cards.values(), columns(self.width(), 3)):
                card.setGeometry(left, room - round(card.lift * room), width, height)
        finally:
            self._placing = False
        if self._fit_pending:
            self._fit_pending = False
            self.fit_names()
        self.update()

    def set_other_names(self, names) -> None:
        """The models of the other sets in the row: the names keep one size while the sets are tried out."""
        names = tuple(sorted(set(names)))
        if names != self._other_names:
            self._other_names = names
            self.fit_names()

    @Slot()
    def _forget_name_fit(self) -> None:
        self._name_fit = None
        for card in self.cards.values():
            card.__dict__.pop('_placed', None)

    def fit_names(self) -> None:
        cards = list(self.cards.values())
        room, scale = min(card.name_room() for card in cards), min(card.scale() for card in cards)
        names = (*self._other_names, *(card.model_label.text() for card in cards))
        key = (names, room, scale, effective_factor(), current_language(), self.devicePixelRatioF())
        if self._name_fit is None or self._name_fit[0] != key:
            size = NAME_PX * scale
            for name in dict.fromkeys(names):
                size = min(size, fitted_size(name, NAME_PX * scale, LEAST_NAME_PX, room))
                if size == LEAST_NAME_PX:
                    break
            self._name_fit = key, size
        # Keep just this row's last measurement. Status or recovery controls
        # may still need layout even when the model names have not changed.
        size = self._name_fit[1]
        for card in cards:
            card.set_name_px(size)

    def retranslate(self, language: str | None = None):
        for card in self.cards.values():
            card.retranslate(language)

    def refresh_theme_palette(self) -> None:
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        """Their shadows: soft and close while they lie flat, longer under a risen one."""
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        strength = 12 if home.light else 26
        for card in self.cards.values():
            place = QRectF(card.geometry())
            reach = px(3) + card.lift * px(7)
            for step in range(4):
                part = (step + 1) / 4
                painter.setBrush(QColor(0, 0, 0, strength))
                inset = px(3) + card.lift * px(3) * part
                painter.drawRoundedRect(place.adjusted(inset, 0, -inset, reach * part), px(CARD_RADIUS), px(CARD_RADIUS))
        painter.end()


__all__ = ["CARD_HEIGHT", "LanguageLine", "RecognitionPlanWidget", "RecognitionRoleCard", "card_colours", "model_tile_pixmap"]
