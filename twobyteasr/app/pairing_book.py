"""搭配本: every pairing in one table, with what it is for and why (2026-12-20).

Recommended sets first, then the ones for a situation, then one's own. Every model can be changed right in
its cell; a recommended set is never overwritten, the change becomes a set of one's own. Under the table
stand the answers to what new users ask. One table, no boxes in boxes: only the set in use has a ground.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QFileDialog, QFrame, QInputDialog, QLineEdit, QMenu, QMessageBox, QScrollArea, QVBoxLayout,
                               QWidget)

from ..design.home_colours import home_colours, mix
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr
from ..recognition.recognition_plans import plan_options
from .home_pairing import ModelPopup, PressRow, paint_logo
from .home_paint import InkLabel, LinkButton, body_font, draw_glyph, fitted_size, name_font, paint_focus
from .pairing_desk import MINE, PLAN, set_of_profile
from .pairing_sets import ROLES, ModelSet, catalog_model, every_value, from_share, language_group, name_of, short_list, to_share
from .ui_zoom import px

COLUMNS = (0.0, 0.158, 0.342, 0.522, 0.664)      # left edges of 素材, the three models and 为什么这样配
HEADS = ("素材", "主力转写", "字幕时间轴", "文字复核", "为什么这样配")
QUESTIONS = (
    ("什么时候开文字复核？", "10 分钟左右的素材最划算。长素材也能开，只是在本机要跑很久，开不开由你。"),
    ("显存只有 6 GB？", "不开文字复核，主力转写换成云端的。"),
    ("用了云端，还要时间轴模型吗？", "建议要。云端给的时间可能只到词，不到字。"),
    ("背景音乐或游戏声很大？", "MOSS 和 MAI 2.5 通常分得清音乐和人声。"),
    ("人名总是听错？", "先建词库。MAI 2.5 和 Qwen Audio 4 还能直接读词库。"),
    ("想省钱，或想快？", "省钱用 Qwen-Audio 3.1，求快用 MAI 2.5。"),
)
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
WRAP = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap)


def _soft(home) -> str:
    return mix(home.card, home.ink, 0.72)


def needs_line(plan, host) -> str:
    """What a recommended set asks for, and whether this computer lacks it."""
    from ..recognition.recognition_choices import unavailable_on_host
    gpu = tr("Apple 芯片的 Mac") if host.system == "darwin" else tr("NVIDIA 显卡")
    if plan.needs == ("key",):
        return tr("要 API Key")
    if not plan.needs:
        return tr("全在本机")
    line = tr("要 {first} 和 {second}", first="API Key", second=gpu) if "key" in plan.needs else tr("要 {first}", first=gpu)
    lacks = any(unavailable_on_host(role, value, host) for role, value in (("primary", plan.primary), ("timeline", plan.timeline)))
    return f"{line} · {tr('这台电脑没有')}" if lacks else line


def two_lines(text: str, metrics: QFontMetricsF, width: float) -> list[str]:
    """``text`` broken once, at the last space that leaves a first line of at most ``width``."""
    first, words = "", text.split(" ")
    while words and metrics.horizontalAdvance(f"{first} {words[0]}".strip()) <= width:
        first = f"{first} {words.pop(0)}".strip()
    return [first, " ".join(words)] if first and words else [text]


class ModelCell(PressRow):
    """A model in the table: press it to change it."""

    def __init__(self, role: str, models: ModelSet, row):
        super().__init__(row)
        self.setObjectName("pairingCell")
        self.role, self.row, self.value = role, row, models.value(role)
        self.model = catalog_model(role, self.value, models.provider)
        self.setText(tr(name_of(role, self.value, models)))
        self.setToolTip(self.text())
        self.setAccessibleName(f"{row.name} {tr(HEADS[ROLES.index(role) + 1])} {self.text()}")

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, rect = home_colours(), QRectF(self.rect())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ground, ink = self.row.colours(home)
        if self.underMouse() or self.isDown():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mix(ground, ink, 0.16 if self.isDown() else 0.1)))
            painter.drawRoundedRect(rect, px(11), px(11))
        side = px(31)
        logo = QRectF(px(7), (rect.height() - side) / 2, side, side)
        paint_logo(painter, self.model, logo, ground, ink, off=self.value in ("off", "none"))
        left = logo.right() + px(10)
        room = rect.right() - left - px(24)
        font = name_font(fitted_size(self.text(), 15.5, 12.5, room))
        metrics = QFontMetricsF(font)
        text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, room + 1)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(left, 0, room + 3, rect.height()), LEFT, text)
        draw_glyph(painter, "fa5s.chevron-down", self.row.link(home),
                   QPointF(left + metrics.horizontalAdvance(text) + px(13), rect.center().y() + 1), px(10))
        if self.hasFocus():
            paint_focus(painter, rect, ink, px(11))
        painter.end()


class MoreButton(PressRow):
    """The ⋯ of one's own set."""

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, row = home_colours(), self.parentWidget()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ground, ink = row.colours(home)
        if self.underMouse() or self.hasFocus():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mix(ground, ink, 0.14)))
            painter.drawRoundedRect(QRectF(self.rect()), px(9), px(9))
        draw_glyph(painter, "fa5s.ellipsis-h", row.link(home), QRectF(self.rect()).center(), px(14))
        painter.end()


class BookRow(QWidget):
    """One set. ``note_written(text)``: the user wrote their own line under 为什么这样配."""

    note_written = Signal(str)

    def __init__(self, kind: str, key: str, name: str, models: ModelSet, *, need: str = "", why: str = "",
                 in_use: bool = False, action: str = "", own: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("pairingRow")
        self.kind, self.key, self.name, self.models = kind, key, name, models
        self.need, self.why, self.in_use, self.own = need, why, in_use, own
        self.flash = 0.0
        self.setProperty("uiZoomOwnSize", True)
        self.setFixedHeight(px(61))
        self.cells = {role: ModelCell(role, models, self) for role in ROLES}
        self.action = LinkButton(action, self, size=15, ink=self.link)
        self.more = MoreButton(self) if own else None
        if self.more is not None:
            self.more.setToolTip(tr("重命名、写说明、复制或删除"))
            self.more.setAccessibleName(f"{name} {self.more.toolTip()}")
        self.note: QLineEdit | None = None
        self.setMouseTracking(own)
        self.action_width = self.action.sizeHint().width()      # the book gives every row the widest one

    def colours(self, home) -> tuple[str, str]:
        return (home.chosen.face, home.chosen.ink) if self.in_use else (home.card, home.ink)

    def link(self, home) -> str:
        return home.chosen.ink if self.in_use else home.accent_text

    def soft(self, home) -> str:
        return home.chosen_soft if self.in_use else _soft(home)

    def places(self) -> list[QRectF]:
        """Where the five columns stand."""
        left, width = px(18), self.width() - 2 * px(18)
        end = self.width() - px(40) - self.action_width - px(12)
        edges = [left + width * part for part in COLUMNS] + [end]
        return [QRectF(a, 0, max(10, b - a), self.height()) for a, b in zip(edges, edges[1:])]

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.arrange()

    def arrange(self) -> None:
        tall = px(45)
        for role, place in zip(ROLES, self.places()[1:4]):
            self.cells[role].setGeometry(round(place.left()) - px(7), (self.height() - tall) // 2,
                                         round(place.width()) - px(2), tall)
        right = self.width() - px(40)
        if self.more is not None:
            self.more.setGeometry(right + px(4), (self.height() - px(30)) // 2, px(30), px(30))
        size = self.action.sizeHint()
        self.action.setGeometry(right - size.width(), (self.height() - size.height()) // 2, size.width(), size.height())
        if self.note is not None:
            self.note.setGeometry(self._note_place())

    def _note_place(self):
        place = self.places()[4]
        return QRectF(place.left() - px(8), (self.height() - px(36)) / 2, place.width() + px(8), px(36)).toRect()

    def write_note(self) -> None:
        if self.note is None:
            self.note = QLineEdit(self)
            self.note.setObjectName("pairingNote")
            self.note.setMaxLength(200)
            self.note.setPlaceholderText(tr("写一句给自己看的说明"))
            self.note.editingFinished.connect(self._note_done)
            self.note.installEventFilter(self)
        self.note.setText(self.why)
        self.note.setGeometry(self._note_place())
        self.note.show()
        self.note.setFocus(Qt.FocusReason.OtherFocusReason)
        self.update()

    def _note_done(self) -> None:
        if self.note is None or self.note.isHidden():
            return
        text = self.note.text().strip()
        self.note.hide()
        if text != self.why:
            self.why = text
            self.note_written.emit(text)
        self.update()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.note and event.type() == event.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.note.setText(self.why)
            self.note.hide()
            self.update()
            return True
        return super().eventFilter(watched, event)

    def _on_note(self, point) -> bool:
        return self.own and self.places()[4].contains(QPointF(point))

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        self.setCursor(Qt.CursorShape.IBeamCursor if self._on_note(event.position()) else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if self._on_note(event.position()):
            self.write_note()
        super().mouseReleaseEvent(event)

    def event(self, event):
        if event.type() == event.Type.ToolTip:
            from PySide6.QtWidgets import QToolTip
            places, point = self.places(), QPointF(event.pos())
            text = "\n".join(filter(None, (self.name, self.need))) if places[0].contains(point) else \
                self.why if places[4].contains(point) else ""
            if text:
                QToolTip.showText(event.globalPos(), text, self)
                return True
        return super().event(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, rect = home_colours(), QRectF(self.rect())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ground, ink = self.colours(home)
        if self.in_use or self.flash:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ground if self.in_use else mix(home.card, home.accent_text, self.flash)))
            painter.drawRoundedRect(rect.adjusted(0, 0, 0, -1), px(13), px(13))
        else:
            painter.setPen(QPen(QColor(mix(home.card, home.ink, 0.16)), 1))
            painter.drawLine(QPointF(0, rect.bottom() - 0.5), QPointF(rect.right(), rect.bottom() - 0.5))
        places = self.places()
        place = places[0].adjusted(0, 0, -px(12), 0)
        size, soft = fitted_size(self.name, 16, 13, place.width()), QColor(self.soft(home))
        name, small = body_font(size, heavy=True), body_font(13.5)
        lines = [self.name]
        if QFontMetricsF(name).horizontalAdvance(self.name) > place.width() + 1 and " " in self.name:
            name, small = body_font(13.5, heavy=True), body_font(12.5)         # longer languages: the name on two lines
            lines = two_lines(self.name, QFontMetricsF(name), place.width())
        rows = [(line, name, QColor(ink)) for line in lines] + ([(self.need, small, soft)] if self.need else [])
        tight = px(3) if len(rows) > 2 else 0
        heights = [QFontMetricsF(font).height() - tight for _text, font, _colour in rows]
        top = (rect.height() - sum(heights)) / 2
        for (text, font, colour), tall in zip(rows, heights):
            painter.setFont(font)
            painter.setPen(colour)
            painter.drawText(QRectF(place.left(), top, place.width() + 2, tall), LEFT,
                             QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, place.width() + 1))
            top += tall
        if self.note is None or self.note.isHidden():
            self._paint_why(painter, places[4], soft)
        painter.end()

    def _paint_why(self, painter: QPainter, place: QRectF, soft: QColor) -> None:
        text = self.why or (tr("写一句给自己看的说明") if self.own else "")
        if not self.why:
            painter.setOpacity(0.8)
        font = body_font(14.5)
        if QFontMetricsF(font).horizontalAdvance(text) > place.width():
            font = body_font(13.5)
        metrics = QFontMetricsF(font)
        painter.setFont(font)
        painter.setPen(soft)
        if metrics.horizontalAdvance(text) <= place.width():
            painter.drawText(place.adjusted(0, 0, 2, 0), LEFT, text)
            return
        while text and metrics.boundingRect(QRectF(0, 0, place.width(), 1000), WRAP, text).height() > metrics.lineSpacing() * 2.6:
            text = text.rstrip("…")[:-2] + "…"                  # two lines are all there is room for
        tall = metrics.lineSpacing() * 2 + 2
        painter.drawText(QRectF(place.left(), (self.height() - tall) / 2, place.width(), tall + 2), WRAP, text)


class Questions(QWidget):
    """What new users ask, three beside each other."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("uiZoomOwnSize", True)

    def _blocks(self):
        left, gap, top = px(18), px(30), float(px(16))
        wide = (self.width() - 2 * left - 2 * gap) / 3
        heavy, plain = QFontMetricsF(body_font(15.5, heavy=True)), QFontMetricsF(body_font(14.5))
        blocks = []
        for start in range(0, len(QUESTIONS), 3):
            tallest = 0.0
            for column, (question, answer) in enumerate(QUESTIONS[start:start + 3]):
                box = QRectF(left + column * (wide + gap), top, wide, 1000)
                head = heavy.boundingRect(box, WRAP, tr(question)).height() + px(2)
                body = plain.boundingRect(box, WRAP, tr(answer)).height()
                blocks.append((question, answer, QRectF(box.left(), top, wide, head),
                               QRectF(box.left(), top + head, wide, body + 2)))
                tallest = max(tallest, head + body)
            top += tallest + px(16)
        return blocks, round(top)

    def height_at(self, width: int) -> int:
        self.resize(width, self.height())
        return self._blocks()[1]

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.setFixedHeight(self._blocks()[1])

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        for question, answer, head, body in self._blocks()[0]:
            for text, place, font, ink in ((question, head, body_font(15.5, heavy=True), home.ink),
                                           (answer, body, body_font(14.5), _soft(home))):
                painter.setFont(font)
                painter.setPen(QColor(ink))
                painter.drawText(place, WRAP, tr(text))
        painter.end()


class ColumnHeads(QWidget):
    def __init__(self, book):
        super().__init__(book)
        self.book = book
        self.setProperty("uiZoomOwnSize", True)
        self.setFixedHeight(px(30))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setPen(QColor(_soft(home_colours())))
        for text, place in zip(HEADS, self.book.rows[0].places()):
            painter.setFont(body_font(fitted_size(tr(text), 14, 11, place.width() - px(8))))
            painter.drawText(QRectF(place.left(), 0, place.width(), self.height()), LEFT, tr(text))
        painter.end()


class GroupHead(QWidget):
    """A group's name; with ``action`` a button at its right end."""

    def __init__(self, title: str, action: str = "", run=None, parent=None):
        super().__init__(parent)
        self.setFixedHeight(px(46))
        self.setProperty("uiZoomOwnSize", True)
        self.label = bind_text(InkLabel("", 15, _soft, heavy=True, parent=self), title)
        self.button = None
        if action:
            self.button = bind_text(LinkButton("", self, size=15, ink=lambda home: home.accent_text), action)
            install_themed_icon(self.button, "fa5s.plus")
            self.button.clicked.connect(run)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.label.setGeometry(px(18), px(13), self.label.text_width(), px(30))
        if self.button is not None:
            size = self.button.sizeHint()
            self.button.setGeometry(self.width() - px(40) - size.width(), px(13), size.width(), size.height())


class PairingBook(QWidget):
    """The table. ``desk`` (``PairingDesk``) knows what is in use and makes every change."""

    def __init__(self, desk, parent=None):
        super().__init__(parent)
        from .home_page import CrossButton
        self.setObjectName("pairingBook")
        self.setProperty("uiZoomOwnSize", True)
        self.desk, self.rows = desk, []
        self._popup: ModelPopup | None = None
        self._cell: ModelCell | None = None
        self._says = QTimer(self)
        self._says.setSingleShot(True)
        self._says.timeout.connect(lambda: self._say(""))
        self._fading = QTimer(self)
        self._fading.setInterval(60)
        self._fading.timeout.connect(self._fade)
        self.title = bind_text(InkLabel("", 23, heavy=True, parent=self), "搭配本")
        self.hint = InkLabel("", 14.5, _soft, parent=self)
        self.share = bind_text(LinkButton("", self, ink=lambda home: home.accent_text), "分享或导入")
        self.share.clicked.connect(self._share_menu)
        self.guide = None
        self.guide_link = bind_text(LinkButton("", self, ink=lambda home: home.accent_text), "工作流与试跑")
        self.guide_link.clicked.connect(self.toggle_guide)
        self.close_button = CrossButton(self, ink=lambda home: home.ink)
        bind_text(self.close_button, "关闭", property="toolTip")
        bind_text(self.close_button, "关闭", property="accessibleName")
        self.close_button.clicked.connect(self.close_book)
        self.heads = ColumnHeads(self)
        self.area = QScrollArea(self)
        self.area.setObjectName("pairingArea")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setStyleSheet("QScrollArea#pairingArea, QWidget#pairingSheet { background: transparent; border: 0; }")
        self.area.viewport().setAutoFillBackground(False)
        self._say("")
        self.reload()

    # ---- what stands in it ----------------------------------------------------------------
    def reload(self, show: str = "") -> None:
        """Read everything again. ``show``: the own set to bring into view."""
        desk, at = self.desk, self.area.verticalScrollBar().value()
        sheet = QWidget()
        sheet.setObjectName("pairingSheet")
        column = QVBoxLayout(sheet)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.rows = []
        in_use, changed = desk.base(), len(desk.changed())
        host, spoken = desk.host(), desk.spoken()
        for title, group in (("推荐搭配", "main"), ("看情况换", "situation")):
            column.addWidget(GroupHead(title))
            for plan in plan_options(group):
                used = in_use == (PLAN, plan.key)
                need = tr("改了 {count} 处", count=changed) if used and changed else needs_line(plan, host)
                action = "用这套" if not used else "换回这套" if changed else "正在用"
                self._add(column, BookRow(PLAN, plan.key, tr(plan.label), ModelSet.of_plan(plan, spoken, host), need=need,
                                          why=tr(plan.description), in_use=used, action=tr(action)))
        column.addWidget(GroupHead("我的搭配", "新建一套", self._new))
        profiles, now = desk.window.profile_store.list(), desk.models()
        for profile in profiles:
            used = in_use == (MINE, profile.id)
            self._add(column, BookRow(MINE, profile.id, profile.name, set_of_profile(profile, now), why=profile.note,
                                      in_use=used, action=tr("正在用" if used else "用这套"), own=True))
        if not profiles:
            empty = InkLabel("", 14.5, _soft)
            bind_text(empty, "还没有自己的搭配。换上面任何一格，就会存成一套放在这里。")
            empty.setIndent(px(18))
            empty.setFixedHeight(px(40))
            column.addWidget(empty)
        self.questions = Questions()
        column.addWidget(self.questions)
        column.addStretch(1)
        widest = max(row.action_width for row in self.rows)
        for row in self.rows:
            row.action_width = widest
        old = self.area.takeWidget()
        self.area.setWidget(sheet)
        if old is not None:
            old.deleteLater()
        self.heads.update()
        wanted = next((row for row in self.rows if show and row.key == show), None)
        QTimer.singleShot(0, self, lambda: self._settle(sheet, at, wanted))

    def _settle(self, sheet, at: int, wanted) -> None:
        if self.area.widget() is not sheet:
            return
        self.area.verticalScrollBar().setValue(at)
        if wanted is not None:
            self.area.ensureWidgetVisible(wanted, 0, px(40))
            wanted.flash = 0.34
            self._fading.start()

    def _fade(self) -> None:
        for row in self.rows:
            if row.flash:
                row.flash = max(0.0, row.flash - 0.015)
                row.update()
        if not any(row.flash for row in self.rows):
            self._fading.stop()

    def _add(self, column, row: BookRow) -> None:
        for cell in row.cells.values():
            cell.clicked.connect(lambda _checked=False, source=cell: self._open(source))
        row.action.clicked.connect(lambda _checked=False, source=row: self._use(source))
        if row.own:
            row.more.clicked.connect(lambda _checked=False, source=row: self._row_menu(source))
            row.note_written.connect(lambda text, source=row: self.desk.edit_mine(source.key, note=text))
        column.addWidget(row)
        self.rows.append(row)

    def row(self, key: str) -> BookRow | None:
        return next((row for row in self.rows if row.key == key), None)

    def _say(self, text: str) -> None:
        if text:
            self.hint.setText(text)
            self.hint.set_ink(lambda home: home.accent_text)
            self._says.start(7000)
        else:
            bind_text(self.hint, "每一格都能直接换。改推荐搭配时会另存到「我的搭配」，原来那份还在")
            self.hint.set_ink(_soft)

    # ---- pressing things --------------------------------------------------------------------
    def _open(self, cell: ModelCell, everything: bool = False) -> None:
        if self._popup is None:
            self._popup = ModelPopup(self.desk.window)
            self._popup.picked.connect(self._picked)
            self._popup.all_requested.connect(lambda _role: self._open(self._cell, True))
        self._cell, desk = cell, self.desk
        plan = next((plan for plan in plan_options() if cell.row.kind == PLAN and plan.key == cell.row.key), None)
        group = language_group("auto" if plan is not None else desk.spoken(), plan)
        values = every_value(cell.role, desk.host()) if everything else short_list(cell.role, group, cell.value)
        self._popup.open_at(cell, cell.role, values, cell.value, cell.value if plan is not None else "", cell.row.models,
                            desk.host(), width=max(cell.width(), px(330)), everything=not everything)

    def _picked(self, role: str, value: str) -> None:
        cell, desk = self._cell, self.desk
        if cell is None or value == cell.value:
            return
        row = cell.row
        if row.kind == MINE:
            profile = desk.window.profile_store.get(row.key)
            if profile is not None:
                desk.change_mine(profile, role, value)
            self.reload()
            return
        try:
            profile = desk.add_mine(tr("{name}（改）", name=row.name), row.models.with_role(role, value))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("没有存成"), str(exc))
            return
        if row.in_use:
            desk.use(MINE, profile.id)
        self._say(tr("已另存到「我的搭配」：{name}", name=profile.name))
        self.reload(show=profile.id)

    def _use(self, row: BookRow) -> None:
        if row.in_use and not (row.kind == PLAN and self.desk.changed()):
            return
        self.desk.use(row.kind, row.key)
        self.reload()

    def _new(self) -> None:
        self.desk.window._new_project_profile()
        profile = self.desk.window.current_project_profile
        self.reload(show=profile.id if profile is not None else "")

    def _row_menu(self, row: BookRow) -> None:
        menu = QMenu(self)
        for text, act in (("重命名", self._rename), ("写说明", BookRow.write_note), ("复制一套", self._copy),
                          ("删除", self._delete)):
            menu.addAction(tr(text)).triggered.connect(lambda _checked=False, run=act: run(row))
        menu.exec(row.more.mapToGlobal(row.more.rect().bottomLeft()))

    def _rename(self, row: BookRow) -> None:
        name, accepted = QInputDialog.getText(self, tr("重命名"), tr("给这套起个名字："), text=row.name)
        if accepted and name.strip() and name.strip() != row.name:
            try:
                self.desk.edit_mine(row.key, name=name.strip())
            except ValueError:
                QMessageBox.information(self, tr("重命名"), tr("已经有一套叫这个名字了。"))
            self.reload()

    def _copy(self, row: BookRow) -> None:
        source = self.desk.window.profile_store.get(row.key)
        if source is not None:
            self.reload(show=self.desk.add_mine(row.name, row.models, source.note, source).id)

    def _delete(self, row: BookRow) -> None:
        answer = QMessageBox.question(self, tr("删除这套搭配"), tr("删除“{value0}”？模型文件不会被删除。", value0=row.name))
        if answer == QMessageBox.StandardButton.Yes:
            self.desk.delete_mine(row.key)
            self.reload()

    # ---- files --------------------------------------------------------------------------------
    def _share_menu(self) -> None:
        menu = QMenu(self)
        out = menu.addAction(tr("把我的搭配存成文件…"))
        out.setEnabled(any(row.own for row in self.rows))
        out.triggered.connect(self._export)
        menu.addAction(tr("从文件导入…")).triggered.connect(self._import)
        menu.exec(self.share.mapToGlobal(self.share.rect().bottomLeft()))

    def _export(self) -> None:
        path, _kind = QFileDialog.getSaveFileName(self, tr("把我的搭配存成文件…"), f"{tr('我的搭配')}.json", "JSON (*.json)")
        if path:
            self.export_to(path)

    def export_to(self, path: str) -> None:
        own = [row for row in self.rows if row.own]
        # A set with a service the user filled in by hand means nothing on another computer.
        known = [row for row in own if "api" not in (cell.value for cell in row.cells.values())]
        try:
            Path(path).write_text(to_share((row.name, row.why, row.models) for row in known), encoding="utf-8", newline="\n")
        except OSError as exc:
            QMessageBox.warning(self, tr("没有存成"), str(exc))
            return
        others = len(own) - len(known)
        self._say(tr("存好了 {count} 套；用了自己填的云端服务的 {others} 套没有放进去", count=len(known), others=others)
                  if others else tr("存好了 {count} 套", count=len(known)))

    def _import(self) -> None:
        path, _kind = QFileDialog.getOpenFileName(self, tr("从文件导入…"), "", "JSON (*.json)")
        if path:
            self.import_from(path)

    def import_from(self, path: str) -> None:
        try:
            if Path(path).stat().st_size > 1_000_000:
                raise ValueError("too large")
            found = from_share(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            QMessageBox.information(self, tr("没有导入"), tr("这不是从搭配本存出来的文件。"))
            return
        added = [self.desk.add_mine(name, models, note).id for name, note, models in found]
        self._say(tr("导入了 {count} 套", count=len(added)))
        self.reload(show=added[0] if added else "")

    # ---- the window -----------------------------------------------------------------------------
    def toggle_guide(self):
        if self.guide is None:
            from .pairing_guide_panel import GuidePanel
            self.guide = GuidePanel(self)
            self.guide.hide()
        opening = self.guide.isHidden()
        if opening:
            self.guide.select(self.guide.plan.key)
        self.heads.setVisible(not opening)
        self.area.setVisible(not opening)
        self.guide.setGeometry(self.heads.geometry().united(self.area.geometry()))
        self.guide.setVisible(opening)
        bind_text(self.guide_link, "返回搭配表" if opening else "工作流与试跑")
        self._layout_book()

    def close_book(self) -> None:
        self.desk.window._modal_host._request_close()

    def wanted_size(self) -> tuple[int, int]:
        window = self.desk.window
        width = min(px(1290), window.width() - px(36))
        table = sum(widget.height() for widget in self.area.widget().findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                    if widget is not self.questions)
        tall = px(62) + self.heads.height() + table + self.questions.height_at(width - px(38)) + px(18)
        return width, min(tall, window.height() - px(44))

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._layout_book()

    def _layout_book(self):
        side, top, right = px(28), px(18), self.width() - px(40)
        self.close_button.setGeometry(right - px(26), top + px(2), px(34), px(34))
        right -= px(38)
        size = self.share.sizeHint()
        self.share.setGeometry(right - size.width(), top + (px(38) - size.height()) // 2, size.width(), size.height())
        size = self.guide_link.sizeHint()
        self.guide_link.setGeometry(self.share.x() - px(20) - size.width(), top + (px(38) - size.height()) // 2,
                                    size.width(), size.height())
        left = side + px(18)
        self.title.setGeometry(left, top, self.title.text_width(), px(38))
        left += self.title.text_width() + px(14)
        self.hint.setGeometry(left, top + px(1), max(0, self.guide_link.x() - left - px(16)), px(38))
        top += px(44)
        self.heads.setGeometry(side, top, self.width() - 2 * side, self.heads.height())
        top += self.heads.height()
        self.area.setGeometry(side, top, self.width() - 2 * side, self.height() - top - px(14))
        if self.guide is not None:
            self.guide.setGeometry(self.heads.geometry().united(self.area.geometry()))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(home.line), 1))
        painter.setBrush(QColor(home.card))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 27.5, 27.5)
        painter.end()

    def apply_ui_zoom(self, _factor) -> None:
        self.reload()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(*self.wanted_size())


__all__ = ["BookRow", "ModelCell", "PairingBook", "needs_line"]
