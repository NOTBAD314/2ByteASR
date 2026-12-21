"""The frames of the home page and how they share the window (2026-12-20).

Approved drawing (design round 9): the header, one material bar, the project card at the left, four frames at
the right (推荐搭配 with the three model cards, AI 智能断句, 内容与术语, 字幕语言与输出) and the bar with the
start button. The row 本批字幕 over them is gone (user, 2026-12-21); its 高级设置 stands beside 搭配本. Every frame lies flat; every row of the four frames stands on the same vertical lines.

``MainWindow`` builds its controls and keeps the facts; the frames here only place and paint them.
``fit_home`` gives each frame its height, once per window size.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..design.home_colours import home_colours, mix
from ..design.main_ui_popup import FramelessPopupCombo
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text
from . import ui_zoom
from .home_paint import InkLabel, PlateFrame, body_font, brighter, draw_glyph, paint_focus
from .home_rhythm import DRAWN, rhythm_for
from .ui_zoom import px

SIDE, COLUMN_GAP = 24, 20       # the page's outer margin; between the two columns
TOP, BOTTOM, BAR_GAP, BAR = 14, 12, 12, 70


class HeaderBar(QFrame):
    """The strip at the top: one colour, no line under it."""

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(home_colours().header))
        painter.end()


class HeaderLanguage(FramelessPopupCombo):
    """The interface language: a pill like the places beside it, with a round chevron."""

    HEIGHT, DEPTH = 38, 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("headerLanguage")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        widest = max([QFontMetricsF(body_font(15)).horizontalAdvance(self.itemText(row)) for row in range(self.count())] or [0])
        return QSize(min(self.maximumWidth(), px(16 + 12 + 24 + 12) + round(widest)), px(self.HEIGHT + self.DEPTH))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(60), self.sizeHint().height())

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look = home_colours().nav
        face = brighter(look.face) if self.underMouse() else look.face
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect, radius = QRectF(0, 0, self.width(), self.height() - px(self.DEPTH)), px(14)
        painter.setBrush(QColor(look.side))
        painter.drawRoundedRect(rect.translated(0, px(self.DEPTH)), radius, radius)
        painter.setBrush(QColor(face))
        painter.drawRoundedRect(rect, radius, radius)
        ring = QRectF(rect.right() - px(12 + 24), rect.center().y() - px(12), px(24), px(24))
        painter.setBrush(QColor(mix(look.face, look.icon, 0.16)))
        painter.drawEllipse(ring)
        draw_glyph(painter, "fa5s.chevron-down", look.icon, ring.center(), px(11))
        font = body_font(15)
        painter.setFont(font)
        painter.setPen(QColor(look.ink))
        room = ring.left() - px(8) - px(16)
        painter.drawText(QRectF(px(16), 0, room, rect.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(self.currentText(), Qt.TextElideMode.ElideRight, room))
        if self.hasFocus():
            paint_focus(painter, rect, look.ink, radius)
        painter.end()


class GlyphMark(QLabel):
    """One icon in an ink of the page."""

    def __init__(self, name: str, size: float, ink, parent=None):
        super().__init__(parent)
        self.name, self.glyph_size, self._ink = name, size, ink
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_glyph(self, name: str) -> None:
        self.name = name
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(self.glyph_size) + 4, px(self.glyph_size) + 4)

    minimumSizeHint = sizeHint

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        draw_glyph(painter, self.name, self._ink(home_colours()), QRectF(self.rect()).center(), px(self.glyph_size))
        painter.end()


class CrossButton(QAbstractButton):
    """A bare × on a frame."""

    def __init__(self, parent=None, *, ink=None):
        super().__init__(parent)
        self._ink = ink or (lambda home: home.theme_ink)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("uiZoomOwnSize", True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(34), px(34))

    minimumSizeHint = sizeHint

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self._ink(home_colours())
        if self.underMouse() or self.hasFocus():
            ground = QColor(ink)
            ground.setAlphaF(0.16)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ground)
            painter.drawEllipse(QRectF(self.rect()).adjusted(2, 2, -2, -2))
        draw_glyph(painter, "fa5s.times", ink, QRectF(self.rect()).center(), px(13))
        painter.end()


class StatusLine(InkLabel):
    """What stands ready or is missing, at the left of the bottom bar. ``objectName`` statusWarn = missing."""

    MARKS = ("✔ ", "⚠ ")

    def __init__(self, parent=None):
        super().__init__("", 14.5, heavy=True, parent=parent)
        self.setObjectName("statusGood")

    def words(self) -> str:
        text = self.text()
        return next((text[len(mark):] for mark in self.MARKS if text.startswith(mark)), text)

    def text_width(self) -> int:
        return px(17 + 8) + round(QFontMetricsF(self.text_font()).horizontalAdvance(self.words())) + 2

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(17), self.sizeHint().height())      # the mark alone, in front of what is missing

    def shown(self) -> str:
        return "" if self.is_elided() else self.words()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, words = home_colours(), self.words()
        if not words:
            return
        warns = self.objectName() == "statusWarn"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = px(16)
        mark = QRectF(0, (self.height() - side) / 2, side, side)
        draw_glyph(painter, "fa5s.exclamation-circle" if warns else "fa5s.check-circle", home.calm.link, mark.center(), side)
        font = self.text_font()
        painter.setFont(font)
        painter.setPen(QColor(home.ink))
        rect = QRectF(side + px(8), 0, self.width() - side - px(8), self.height())
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.shown())
        painter.end()


class ActionBar(PlateFrame):
    """The bottom bar. What is missing says its whole state when there is room, else only what it is."""

    def __init__(self, parent=None):
        super().__init__("calm", parent)
        self.setObjectName("actionBar")
        self.chips: list = []       # buttons with ``whole`` and ``brief`` words
        self.others: list = []      # what else stands in the bar

    def fit_chips(self) -> None:
        room = self.width() - px(28 + 14 + 10 + 12 + 12) - sum(part.sizeHint().width() for part in self.others)
        for chip in self.chips:
            chip.setText(chip.whole)
        if sum(chip.sizeHint().width() + px(8) for chip in self.chips) > room:
            for chip in self.chips:
                chip.setText(chip.brief)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.fit_chips()


class PlanPanel(PlateFrame):
    """推荐搭配: one row of pairings over the three model cards."""

    zoomed = Signal()       # the interface zoom changed: the page needs its heights again

    def __init__(self, strip: QWidget, cards: QWidget, parent=None):
        super().__init__("work", parent)
        self.setObjectName("homePlanBlock")
        self.setProperty("uiZoomOwnSize", True)
        self.strip, self.cards = strip, cards
        strip.setParent(self)
        cards.setParent(self)
        self.strip_height = DRAWN.strip

    def set_rows(self, strip: float, card: float, pad: float) -> None:
        self.strip_height = strip
        self.cards.set_card_height(card, pad)
        self._arrange()

    def rows_height(self) -> int:
        return px(self.strip_height) + px(self.cards.card_height) + px(self.cards.pad)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(700), self.rows_height())

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()
        self.updateGeometry()
        self.zoomed.emit()

    def _arrange(self) -> None:
        strip = px(self.strip_height)
        self.strip.setGeometry(px(12), 0, max(0, self.width() - px(24)), strip)
        # The cards hold their own margins. A card under the pointer rises: the widget begins that much
        # higher, or its own edge cuts the round corners off (user, 2026-12-21).
        rise = self.cards.rise_room()
        self.cards.setGeometry(0, strip - rise, self.width(), max(0, self.height() - strip + rise))


def material_row(window) -> None:
    """Fill the drop zone: an icon, what is in it, and the ways to add material."""
    from .home_paint import ThickButton
    frame = window.media_frame
    row = window.media_row_layout = QHBoxLayout(frame)
    ui_zoom.set_layout(row, (28, 0, 12, 0), 12)

    def ink(home) -> str:
        return home.theme_ink
    window.media_type_icon = GlyphMark("fa5s.file-import", 27, ink, frame)
    row.addWidget(window.media_type_icon)
    row.addSpacing(px(4))
    words = QVBoxLayout()
    words.setContentsMargins(0, 0, 0, 0)
    words.setSpacing(0)
    words.addStretch(1)
    names = QHBoxLayout()
    names.setSpacing(px(10))
    window.media_name = InkLabel("", 17.5, ink, heavy=True, elide=Qt.TextElideMode.ElideMiddle)
    window.media_name.setObjectName("mediaName")
    window.media_drop_hint = InkLabel("", 13.5, ink)
    window.media_drop_hint.setObjectName("dropHint")
    window.media_drop_hint.parts = "、"
    window.media_origin_label = InkLabel("", 12.5, ink)
    bind_text(window.media_origin_label, "来自兔白字幕工程")
    window.media_origin_label.hide()
    names.addWidget(window.media_name)
    names.addWidget(window.media_origin_label)
    names.addStretch(1)
    words.addLayout(names)
    words.addWidget(window.media_drop_hint)
    words.addStretch(1)
    row.addLayout(words, 1)
    for label in (window.media_type_icon, window.media_name, window.media_drop_hint, window.media_origin_label):
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def button(text: str, role: str, icon: str, slot) -> ThickButton:
        main = role == "main"
        made = ThickButton(text, role=role, height=44 if main else 46, depth=5 if main else 3, width=162, size=16,
                           ground="theme")
        made.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        bind_text(made, text)
        install_themed_icon(made, icon)
        made.clicked.connect(slot)
        row.addWidget(made, 0, Qt.AlignmentFlag.AlignVCenter)
        return made

    def open_link_download() -> None:
        from .link_download_controller import show_link_download
        show_link_download(window)
    window.choose_media_button = button("选择素材", "main", "fa5s.folder-open", window._choose_media)
    # 2026-11-20 (user): a dropped video goes straight into 字幕工作台, without 新建工程 and dropping it again.
    window.media_studio_button = button("字幕工作台", "enter", "fa5s.film", window._open_media_in_studio)
    bind_text(window.media_studio_button, "用这个素材新建工程，直接在字幕工作台里编辑", property="toolTip")
    window.media_studio_button.hide()
    window.link_download_button = button("链接下载", "link", "fa5s.link", open_link_download)
    window.clear_single_media_button = CrossButton()
    bind_text(window.clear_single_media_button, "移除素材", property="toolTip")
    bind_text(window.clear_single_media_button, "移除素材", property="accessibleName")
    window.clear_single_media_button.clicked.connect(window._clear_media_paths)
    window.clear_single_media_button.hide()
    row.addWidget(window.clear_single_media_button, 0, Qt.AlignmentFlag.AlignVCenter)


def show_material_state(window, ready: bool) -> None:
    """Empty: 选择素材 is the one bright button. Loaded: starting is, so this one steps back."""
    window.media_type_icon.set_glyph("fa5s.check-circle" if ready else "fa5s.file-import")
    button = window.choose_media_button
    button.role, button.side_height = ("link", 3) if ready else ("main", 5)
    _fit_material_buttons(window)


def _fit_material_buttons(window) -> None:
    """49 px with their side, and never closer than 6 px to the edge of a low drop zone."""
    home = window.__dict__.get("_home_rhythm")
    whole = min(49.0, home[0].drop - 12) if home else 49.0
    grow = home[1] if home else 1.0
    for button in (window.choose_media_button, window.media_studio_button, window.link_download_button):
        button.face_height = whole * grow - button.side_height
        button.text_size, button.least_width = 16 * grow, 162 * grow
        button.updateGeometry()
        button.update()


def _grow_words(window, grow: float) -> None:
    """The words outside the cards at ``grow`` times the size they were drawn at."""
    card = window.studio_entry_card
    strip, content = window.plan_controls, window.content_profile_card
    for part, size in ((window.media_name, 17.5), (window.media_drop_hint, 13.5), (window.media_origin_label, 12.5),
                       (strip.title, 19), (strip.mine_label, 14), (strip.own_label, 14), (strip.save, 14.5),
                       (content.title, 19), (content.receipt, 13.5), (window.terms, 14.5),
                       (window.term_search, 14.5), (window.add_glossary_button, 14.5)):
        part.text_size = size * grow
        part.updateGeometry()
        part.update()
    window.media_type_icon.glyph_size = 27 * grow
    window.media_type_icon.updateGeometry()
    strip.grow = card.grow = window.home_frames[3].grow = grow


def fit_home(window, *, settled: bool = False) -> None:
    """Give every frame its height for the window's height.

    During a resize the page has its old size still, so its height comes from the window's; ``settled``
    reads the real viewport afterwards (a page that grew another row needs no second rule).
    """
    page = getattr(window, "settings_page_widget", None)
    if page is None or "home_frames" not in window.__dict__:
        return
    if settled and window.settings_scroll.isVisible():
        height = window.settings_scroll.viewport().height()
    else:
        height = window.height() - window.app_header.height() - px(TOP) - px(BAR_GAP) - px(BAR) - px(BOTTOM)
    gap = DRAWN.gap
    for part in (window.active_recognition_entry, window.next_step_card, window.media_input_list):
        if not part.isHidden():
            height -= part.sizeHint().height() + px(gap)
    rhythm = rhythm_for(ui_zoom.logical(height))
    # A tall and narrow window has no room for larger words.
    grow = min(rhythm.words, max(1.0, ui_zoom.logical(window.width()) / 1640))
    key = (rhythm, grow, ui_zoom.zoom_percent())
    if key == window.__dict__.get("_home_rhythm"):
        if settled:
            _measure_page(window)
        return
    window._home_rhythm = key
    _fit_material_buttons(window)
    _grow_words(window, grow)
    window.studio_entry_card.HEAD = rhythm.studio
    window.studio_entry_card.schedule_recent_fit()
    plan, assistant, content, language = window.home_frames
    plan.set_rows(rhythm.strip, rhythm.card, rhythm.pad)
    assistant.set_block(rhythm.ai)
    content.set_rows(rhythm.head, rhythm.tile, rhythm.pad)
    language.set_rows(rhythm.row, rhythm.row_gap, rhythm.row_pad)
    frames = ((window.media_frame, rhythm.drop), (window.home_process_card, rhythm.ai), (content, rhythm.content),
              (language, rhythm.language))
    for frame, tall in frames:
        frame.setFixedHeight(px(tall))
    ui_zoom.set_layout(window.settings_right_column, spacing=round(rhythm.gap))
    ui_zoom.set_layout(window.home_stack, spacing=round(rhythm.gap))
    # Whole pixels add up to a little more or less than the page: the model cards take the difference,
    # or the last frame ends a pixel lower than the project card and a scroll bar appears.
    rest = height - sum(px(tall) for _frame, tall in frames) - 4 * window.home_stack.spacing()
    plan.setFixedHeight(rest if abs(rest - px(rhythm.plan)) <= 8 else px(rhythm.plan))
    window._schedule_home_fit()


def _measure_page(window) -> None:
    """The scroll area measures its page while the frames inside still ask for their last heights, and is not
    told when they settle: after a big window was made smaller the page stayed 290 px too tall."""
    page, view = window.settings_page_widget, window.settings_scroll.viewport()
    if page.layout() is None or not window.settings_scroll.isVisible():
        return
    part = window.home_settings_card
    while part is not None:         # from the inside out: a layout does not settle the ones inside its widgets
        if part.layout() is not None:
            part.layout().activate()
        part = part.parentWidget() if part is not page else None
    wanted = max(view.height(), page.minimumSizeHint().height())
    if page.height() != wanted:
        page.resize(view.width(), wanted)


__all__ = ["ActionBar", "BAR", "BAR_GAP", "BOTTOM", "COLUMN_GAP", "CrossButton", "GlyphMark", "HeaderBar", "HeaderLanguage", "PlanPanel",
           "SIDE", "StatusLine", "TOP", "fit_home", "material_row", "show_material_state"]
