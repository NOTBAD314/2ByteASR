"""Term cards of the term library page (2026-11-03, plan 2026-11-03-glossary-card-wall).

The page keeps its one table model (``_TermMappingsModel``: one row per
mapping or reference); this view only paints each row as a compact card, so
large libraries still create no per-row widget. Cards keep a fixed height and
wrap into as many columns as the width allows. 2026-12-21 (draft 甲「一个框」): a
card is the word and one quiet line, 「常听成 …」 or its category; between them
the name in the chosen language with its state. A reference word (dashed) and a
hidden one (faint) have a button.
"""
from __future__ import annotations

from functools import lru_cache
import math
import zlib
import os
from collections import Counter, OrderedDict
from html import escape

from PySide6.QtCore import QEvent, QItemSelectionModel, QMargins, QModelIndex, QPersistentModelIndex, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QApplication, QListView, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolTip

from ..design.interface_zoom import px
from ..design.home_colours import home_colours, mix
from ..design.plate_paint import plain_font, seen_through
from ..i18n import current_language, translate
from .glossary_words import category_name

# Hue and saturation per category; categories not listed get a stable hue
# from their name.  Neutral groups (其他, 术语 ...) stay grey.
CATEGORY_HUES = {
    "角色": (330, 0.62), "人物": (205, 0.62), "选手 ID": (220, 0.55), "技能": (265, 0.58),
    "物品": (38, 0.72), "装备": (28, 0.62), "材料": (48, 0.6), "周边": (15, 0.55),
    "地点": (170, 0.52), "Boss": (8, 0.68), "阵营": (140, 0.45), "事件": (120, 0.4),
    "活动": (120, 0.4), "方块": (90, 0.45), "模型": (250, 0.45), "机制": (190, 0.5),
    "玩家用语": (300, 0.45), "游戏术语": (280, 0.4), "货币": (50, 0.6),
    "其他": (0, 0.0), "术语": (0, 0.0), "常用搭配": (0, 0.0), "美术术语": (0, 0.0),
}


def _theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


def _mix(first: QColor, second: QColor, amount: float) -> QColor:
    return QColor(
        round(first.red() + (second.red() - first.red()) * amount),
        round(first.green() + (second.green() - first.green()) * amount),
        round(first.blue() + (second.blue() - first.blue()) * amount),
    )


def category_colors(category: str, theme=None) -> tuple[QColor, QColor, QColor]:
    """(pill fill, pill text, dot) of a category on the active theme."""
    theme = theme or _theme()
    hue, saturation = CATEGORY_HUES.get(str(category or ""), (None, 0.5))
    if hue is None:
        hue = zlib.crc32(str(category).encode("utf-8")) % 360
    base = QColor(theme.surface_elevated)
    dot = QColor.fromHslF(hue / 360.0, saturation, 0.6)
    fill = _mix(base, dot, 0.2 if theme.is_light else 0.24)
    if saturation == 0.0:
        return fill, QColor(theme.text_secondary), QColor(theme.text_muted)
    ink = QColor.fromHslF(hue / 360.0, saturation * 0.85, 0.32 if theme.is_light else 0.76)
    return fill, ink, dot


TRANSLATION_STATES = {"confirmed": "译名已确认", "pending": "译名待确认", "candidate": "AI 找到的，等你确认", "missing": "缺译名"}
STATUS_WORDS = {"confirmed": "已经记住", "reference": "自带的参考词", "hidden": "藏起来了", "candidate": "等你确认"}


def card_parts(row: dict | None) -> dict:
    """What a card shows for one model row (pure; also used by tests)."""
    row = row or {}
    status = str(row.get("status") or "reference")
    source = str(row.get("source") or "")
    target = str(row.get("target") or source)
    heard = [str(item) for item in (row.get("heard") or ()) if item and str(item) != target]
    if status in ("confirmed", "candidate") and heard:
        label, chips = "常听成", heard
    elif status == "confirmed" and "heard" not in row and source and source != target:
        label, chips = "常听成", [source]
    else:
        label, chips = "", []
    return {
        "word": target, "category": category_name(row.get("category")), "status": status,
        "label": label, "chips": chips, "note": row.get('language_note', ''),
        "action": {"reference": "记住", "hidden": "放回来"}.get(status, ""),
        "language_tag": row.get('language_tag', ''),
        "translation_code": str(row.get('translation_code') or ''),
        "translation": str(row.get('translation') or ''),
        "translation_state": str(row.get('translation_state') or ''),
    }


@lru_cache(maxsize=64)
def _face(size: int, heavy: bool, _app_font: str):
    """(font, metrics) at ``size`` real px; a new interface font makes new ones."""
    font = plain_font(size, heavy=heavy)
    return font, QFontMetrics(font)


@lru_cache(maxsize=4096)
def _line(size: int, heavy: bool, app_font: str, text: str, width: int) -> str:
    return _face(size, heavy, app_font)[1].elidedText(text, Qt.TextElideMode.ElideRight, width)


@lru_cache(maxsize=2048)
def _heard_line(size: int, app_font: str, chips: tuple[str, ...], width: int) -> str:
    """As many spellings as fit, and how many more there are."""
    metrics = _face(size, False, app_font)[1]
    for count in range(len(chips), 0, -1):
        text = "、".join(chips[:count]) + (f" +{len(chips) - count}" if count < len(chips) else "")
        if metrics.horizontalAdvance(text) <= width:
            return text
    return metrics.elidedText("、".join(chips), Qt.TextElideMode.ElideRight, width)


@lru_cache(maxsize=256)
def _advance(size: int, heavy: bool, app_font: str, text: str) -> int:
    """How wide a caption that every card repeats is."""
    return _face(size, heavy, app_font)[1].horizontalAdvance(text)


@lru_cache(maxsize=64)
def _lines(_zoom: int, width: int, height: int, two: bool) -> tuple[tuple[int, int, int, int], ...]:
    """Where the three lines of a card of this size stand, from its corner. Cards share a size: a jump to
    fifty new ones measures once."""
    word, line, side = px(TermCardDelegate.WORD_HEIGHT), px(TermCardDelegate.LINE_HEIGHT), px(TermCardDelegate.PAD_X)
    pad = max(3, min(px(10), (height - word - (2 if two else 1) * line) // 2))
    wide, last = width - 2 * side, height - pad - line
    room = max(1, last - pad - word)
    middle = min(line, room) if two else room
    return ((side, pad, wide, word), (side, pad + word + (room - middle) // 2, wide, middle), (side, last, wide, line))


class TermCardDelegate(QStyledItemDelegate):
    CARD_HEIGHT, TRANSLATION_HEIGHT = 62, 84        # word and a line; with the name in another language between
    WORD_HEIGHT, LINE_HEIGHT, PAD_X, RADIUS = 23, 20, 14, 15
    WORD_SIZES, LINE_SIZE, NAME_SIZE = (17, 16, 15, 14), 14, 14

    def __init__(self, view):
        super().__init__(view)
        self.card_size = QSize(180, self.CARD_HEIGHT)
        self._tiles = OrderedDict()
        self._plates = OrderedDict()
        self._tile_bytes = 0
        self._tile_budget = 32 * 1024 * 1024

    def sizeHint(self, _option, _index):  # noqa: N802 - Qt API
        return QSize(self.card_size)

    @staticmethod
    def _row(index: QModelIndex):
        getter = getattr(index.model(), "data_for_row", None)
        return getter(index.row()) if callable(getter) else None

    # -- where things stand
    @classmethod
    def content_rects(cls, rect: QRect, parts: dict) -> tuple[QRect, QRect, QRect]:
        """(word, name in the shown language, quiet line), one line each, always inside ``rect``."""
        x, y = rect.x(), rect.y()
        return tuple(QRect(x + a, y + b, w, h) for a, b, w, h in
                     _lines(px(100), rect.width(), rect.height(), bool(parts.get("translation_code"))))

    def button_rect(self, rect: QRect, index: QModelIndex) -> QRect | None:
        """「记住」 / 「放回来」 of a card that waits, for painting and for the pointer."""
        return self._button(rect, card_parts(self._row(index)))

    @classmethod
    def _button(cls, rect: QRect, parts: dict) -> QRect | None:
        if not parts["action"]:
            return None
        metrics = _face(px(cls.LINE_SIZE), True, QApplication.font().key())[1]
        width, height = metrics.horizontalAdvance(translate(parts["action"])) + px(22), px(32)
        return QRect(rect.right() - px(10) - width + 1, rect.center().y() - height // 2 + 1, width, height)

    def word_size(self, word: str, width: int, app_font: str = "") -> int:
        """The largest of WORD_SIZES at which the whole word fits; it is cut only below the smallest."""
        app_font = app_font or QApplication.font().key()
        for size in self.WORD_SIZES:
            if _face(px(size), True, app_font)[1].horizontalAdvance(word) <= width:
                return size
        return size

    def helpEvent(self, event, view, option, index):  # noqa: N802 - Qt API
        if event.type() != QEvent.Type.ToolTip or not index.isValid():
            return super().helpEvent(event, view, option, index)
        row = self._row(index) or {}
        parts = card_parts(row)
        lines = [parts["word"], f'{translate(parts["category"])} · {translate(STATUS_WORDS.get(parts["status"], ""))}']
        if parts["translation_code"]:
            state = translate(TRANSLATION_STATES.get(parts["translation_state"], ""))
            lines.append(f'{parts["translation_code"]}：{parts["translation"] or "—"}（{state}）')
        if parts["chips"]:
            lines.append(f'{translate("常听成")}：' + "、".join(parts["chips"]))
        if row.get("tooltip") and not parts["chips"]:
            lines.append(str(row["tooltip"]))
        QToolTip.showText(event.globalPos(), "<qt>" + "<br>".join(escape(line) for line in lines) + "</qt>", view)
        return True

    # -- painting
    def paint(self, painter: QPainter, option, index):  # noqa: D401 - Qt API
        rect = option.rect
        frame = getattr(self, "_frame", None) or (home_colours(), current_language(), QApplication.font().key(),
                                                  px(100), painter.device().devicePixelRatioF())
        home, ratio = frame[0], frame[4]
        row = self._row(index) or {}
        # Keep the row alive in the cache entry so its identity cannot be
        # recycled. The model publishes a new row object on edit/reset.
        key = (id(row), id(home), *frame[1:], rect.width(), rect.height())
        entry = self._tiles.get(key)
        if entry is None:
            parts = card_parts(row)
            width, height = math.ceil(rect.width() * ratio), math.ceil(rect.height() * ratio)
            cost = width * height * 4
            if width <= 0 or height <= 0 or cost > self._tile_budget // 4:
                self.paint_card(painter, parts, home, rect, frame[2])
                return
            tile = QPixmap(width, height)
            tile.setDevicePixelRatio(ratio)
            tile.fill(Qt.GlobalColor.transparent)
            tile_painter = QPainter(tile)
            try:
                self.paint_card(tile_painter, parts, home, QRect(0, 0, rect.width(), rect.height()), frame[2])
            finally:
                tile_painter.end()
            self._tiles[key] = tile, cost, row, home
            self._tile_bytes += cost
            while self._tile_bytes > self._tile_budget:
                self._tile_bytes -= self._tiles.popitem(last=False)[1][1]
        else:
            tile = entry[0]
            self._tiles.move_to_end(key)
        painter.drawPixmap(rect.topLeft(), tile)
        self.paint_state(painter, rect, option.state, home)

    @classmethod
    def paint_state(cls, painter, rect, state, home) -> None:
        """A ring round a chosen card, a fine line round the one under the pointer."""
        selected = bool(state & QStyle.StateFlag.State_Selected)
        if not selected and not state & QStyle.StateFlag.State_MouseOver:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(home.calm.link if selected else home.calm.soft), 2 if selected else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), px(cls.RADIUS) - 1, px(cls.RADIUS) - 1)
        painter.restore()

    def _plate(self, painter, home, size: QSize, dashed: bool) -> QPixmap:
        """The empty card, shared by every card of a size: long jumps then only write words."""
        ratio = painter.device().devicePixelRatioF()
        key = id(home), size.width(), size.height(), ratio, dashed, px(self.RADIUS)
        entry = self._plates.get(key)
        if entry is not None:
            return entry[0]
        plate = QPixmap(math.ceil(size.width() * ratio), math.ceil(size.height() * ratio))
        plate.setDevicePixelRatio(ratio)
        plate.fill(Qt.GlobalColor.transparent)
        ground = QPainter(plate)
        ground.setRenderHint(QPainter.RenderHint.Antialiasing)
        area, radius = QRectF(0, 0, size.width(), size.height()), px(self.RADIUS)
        if dashed:
            pen = QPen(QColor(home.calm.soft), 1.3, Qt.PenStyle.DashLine)
            pen.setDashPattern([4, 3])
            ground.setPen(pen)
            ground.setBrush(Qt.BrushStyle.NoBrush)
            area.adjust(1, 1, -1, -1)
        else:
            ground.setPen(Qt.PenStyle.NoPen)
            ground.setBrush(QColor(home.calm.cell))
        ground.drawRoundedRect(area, radius, radius)
        ground.end()
        self._plates[key] = plate, home
        if len(self._plates) > 12:
            self._plates.popitem(last=False)
        return plate

    def paint_card(self, painter, parts: dict, home, rect: QRect, app_font: str = "") -> None:
        app_font = app_font or QApplication.font().key()
        waits = parts["status"] in ("reference", "hidden")
        painter.drawPixmap(rect.topLeft(), self._plate(painter, home, rect.size(), waits))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, middle, bottom = self.content_rects(rect, parts)
        button = self._button(rect, parts)
        if button is not None:
            for line in (top, middle, bottom):
                line.setRight(button.left() - px(8))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.calm.cell))
            painter.drawRoundedRect(QRectF(button), px(11), px(11))
            painter.setFont(_face(px(self.LINE_SIZE), True, app_font)[0])
            painter.setPen(QColor(home.calm.link))
            painter.drawText(button, int(Qt.AlignmentFlag.AlignCenter), translate(parts["action"]))
        if parts["status"] == "candidate":          # its own spelling is not confirmed yet
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.calm.link))
            painter.drawEllipse(QPointF(top.x() + px(3), top.center().y() + 1), px(3), px(3))
            top.setLeft(top.x() + px(12))
        size = self.word_size(parts["word"], top.width(), app_font)
        self._write(painter, top, size, True, home.calm.soft if parts["status"] == "hidden" else home.ink, parts["word"], app_font)
        if parts["translation_code"]:
            self._write_name(painter, middle, parts, home, app_font)
        self._write_detail(painter, bottom, parts, home, app_font)

    def _write(self, painter, line: QRect, size: int, heavy: bool, ink: str, text: str, app_font: str) -> str:
        """One line of words; returns what fitted."""
        size = px(size)
        font, metrics = _face(size, heavy, app_font)
        shown = _line(size, heavy, app_font, text, max(0, line.width()))
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(line.x(), line.y() + (line.height() - metrics.height()) // 2 + metrics.ascent(), shown)
        return shown

    def _write_detail(self, painter, line: QRect, parts: dict, home, app_font: str) -> None:
        text = str(parts["note"] or "") if not parts["translation_code"] else ""
        text = text or translate(parts["category"])
        if parts["label"]:
            label, size = translate(parts["label"]) + " ", px(self.LINE_SIZE)
            text = label + _heard_line(size, app_font, tuple(parts["chips"]), max(0, line.width() - _advance(size, False, app_font, label)))
        self._write(painter, line, self.LINE_SIZE, False, home.calm.soft, text, app_font)

    def _write_name(self, painter, line: QRect, parts: dict, home, app_font: str) -> None:
        """The name in the shown language: confirmed with a tick, waiting with a word, missing in a quiet ink."""
        state = parts["translation_state"]
        if state == "missing" or not parts["translation"]:
            self._write(painter, line, self.NAME_SIZE, False, mix(home.calm.soft, home.calm.cell, 0.3),
                        translate("还没有译名"), app_font)
            return
        mark = {"pending": "待确认", "candidate": "AI"}.get(state, "")
        width = (_face(px(12), True, app_font)[1].horizontalAdvance(translate(mark)) + px(12) if mark
                 else px(14) if state == "confirmed" else 0)
        room = QRect(line.x(), line.y(), max(0, line.width() - width - px(6)), line.height())
        shown = self._write(painter, room, self.NAME_SIZE, False, home.ink, parts["translation"], app_font)
        x = line.x() + _face(px(self.NAME_SIZE), False, app_font)[1].horizontalAdvance(shown) + px(6)
        middle = line.center().y() + 1
        if mark:
            pill = QRect(x, middle - px(9), width, px(18))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.chosen.face))
            painter.drawRoundedRect(QRectF(pill), px(7), px(7))
            painter.setFont(_face(px(12), True, app_font)[0])
            painter.setPen(QColor(home.chosen.ink))
            painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), translate(mark))
        elif state == "confirmed":
            painter.setPen(QPen(QColor(home.calm.link), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            centre = QPointF(x + px(5), middle)
            painter.drawPolyline([centre + QPointF(-px(4), 0), centre + QPointF(-px(1), px(3)), centre + QPointF(px(4), -px(3))])


class TermCardView(QListView):
    """Wrapping grid of term cards over the page's table model."""

    action_requested = Signal(QModelIndex)  # the painted 收下 / 恢复 button
    # A plain click (or Enter) on a confirmed card: edit it.  The press does not
    # select, so the selection bar never flashes and nothing moves under the pointer.
    edit_requested = Signal(QModelIndex)
    GAP = 10
    COLUMNS = 8  # at most; fewer when the width does not allow MIN_CARD_WIDTH
    MIN_CARD_WIDTH = 172

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("termCardView")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        # Every card uses the same grid cell. Let Qt lay out only a bounded
        # batch when a large model becomes visible, rather than all rows in
        # setVisible() on the GUI thread.
        self.setUniformItemSizes(True)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setBatchSize(512)
        self.setMovement(QListView.Movement.Static)
        self.setDragEnabled(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.setSelectionRectVisible(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.verticalScrollBar().setProperty("scrollPaintMarginMs", 3)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._own_ground()
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.card_delegate = TermCardDelegate(self)
        self.setItemDelegate(self.card_delegate)
        self._pressed_action: QPersistentModelIndex | None = None
        self._pressed_edit: QPersistentModelIndex | None = None
        self._overlay = None
        self._columns = 0
        self._translation_line = False
        self._layout_running = False
        self._diagnostics = Counter() if os.environ.get('TWOBYTEASR_GLOSSARY_DIAGNOSTICS') == '1' else None
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.timeout.connect(self._relayout)
        self._position_pending = None
        self._restoring_position = False
        self._position_timer = QTimer(self)
        self._position_timer.setSingleShot(True)
        self._position_timer.timeout.connect(self._restore_position)
        self.verticalScrollBar().rangeChanged.connect(self._position_range_changed)
        self.verticalScrollBar().sliderPressed.connect(self.cancel_position_restore)
        self.verticalScrollBar().actionTriggered.connect(self.cancel_position_restore)
        self.request_layout('initial')

    @staticmethod
    def _position_key(row):
        return row.get('concept_id') or (row.get('target'), row.get('source'), row.get('status'))

    def capture_position(self):
        model = self.model()
        if model is None or not model.rowCount():
            return None
        scroll = self.verticalScrollBar().value()
        current = self.currentIndex()
        anchors = []
        first = max(0, scroll // max(1, self.gridSize().height()) * max(1, self._columns) - self._columns)
        candidates = ([current.row()] if current.isValid() else []) + list(
            range(first, min(model.rowCount(), first + max(1, self._columns) * 3)))
        for row in dict.fromkeys(candidates):
            rect = self.visualRect(model.index(row, 0))
            if rect.isValid() and rect.bottom() >= 0 and rect.top() < self.viewport().height():
                anchors.append((self._position_key(model.data_for_row(row)), rect.top()))
        return dict(scroll=scroll, anchors=anchors, current=(
            self._position_key(model.data_for_row(current.row())) if current.isValid() else None))

    def retain_position(self, position):
        if position is not None:
            self._position_pending = position
            self._position_timer.start(0)

    def cancel_position_restore(self, *_args):
        self._position_pending = None
        self._position_timer.stop()

    def _position_range_changed(self, *_args):
        # Icon-mode batches may finish after the first model-reset callback.
        if self._position_pending and not self._restoring_position:
            self._position_timer.start(0)

    def _restore_position(self):
        position, model = self._position_pending, self.model()
        if not position or model is None or not model.rowCount():
            return
        keys = {position["current"], *(k for k, _ in position["anchors"])}
        indexes = (model.positions(keys) if hasattr(model, "positions") else
                   {self._position_key(model.data_for_row(i)): i for i in range(model.rowCount())})
        self._restoring_position = True
        try:
            current = indexes.get(position['current'])
            if current is not None:
                # setCurrentIndex() on the view can scroll the current card
                # into view after an earlier scrollbar restoration.
                self.selectionModel().setCurrentIndex(model.index(current, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
            for key, top in position['anchors']:
                if key in indexes:
                    index = model.index(indexes[key], 0)
                    self.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtTop)
                    bar = self.verticalScrollBar()
                    rect = self.visualRect(index)
                    # Opening the names drawer can also make the card area
                    # shorter. Keep the edited card visible at that edge.
                    top = min(top, max(0, self.viewport().height() - rect.height()))
                    bar.setValue(bar.value() + rect.top() - top)
                    break
            else:
                self.verticalScrollBar().setValue(position['scroll'])
        finally:
            self._restoring_position = False

    # 2026-11-18: app-wide smooth scrolling may take this view's wheel (design.smooth_scroll);
    # it only has to stop the pending position restore first, as the plain wheel does.
    smooth_wheel = True

    def on_smooth_wheel(self):
        self.cancel_position_restore()

    def wheelEvent(self, event):  # noqa: N802 - Qt API
        self.cancel_position_restore()
        super().wheelEvent(event)

    def set_overlay(self, widget):
        """Float ``widget`` (the selection bar) over the bottom of the cards."""
        self._overlay = widget
        widget.setParent(self)
        self.place_overlay()

    def place_overlay(self):
        widget = self._overlay
        if widget is None:
            return
        size = widget.sizeHint()
        width = min(max(size.width(), 320), max(200, self.width() - 24))
        widget.setGeometry((self.width() - width) // 2, self.height() - size.height() - 12, width, size.height())
        widget.raise_()

    @staticmethod
    def _editable(index: QModelIndex) -> bool:
        getter = getattr(index.model(), "data_for_row", None)
        row = getter(index.row()) if callable(getter) else None
        return bool(row and (row.get('concept_id') or row.get("status") == "confirmed") and row.get("raw"))

    def columns(self) -> int:
        return self._columns

    def set_translation_line(self, shown: bool):
        """Cards get a third line when a display language is chosen."""
        if bool(shown) != self._translation_line:
            self._translation_line = bool(shown)
            self.request_layout('translation')

    def request_layout(self, source='resize'):
        if self._diagnostics is not None:
            self._diagnostics['request:' + source] += 1
        if not self._layout_timer.isActive():
            self._layout_timer.start(0)

    def layout_diagnostics(self):
        bar = self.verticalScrollBar()
        model = self.model()
        actual_columns = 0
        if model is not None and model.rowCount():
            top = self.visualRect(model.index(0, 0)).top()
            actual_columns = sum(self.visualRect(model.index(row, 0)).top() == top
                                 for row in range(min(self.COLUMNS + 1, model.rowCount())))
        return dict(counts=dict(self._diagnostics or {}), viewport=self.viewport().size().toTuple(),
                    columns=self._columns, actual_columns=actual_columns, grid=self.gridSize().toTuple(),
                    content_height=bar.maximum() + bar.pageStep(),
                    scrollbar_visible=bar.isVisible(), scrollbar_range=bar.maximum())

    def _relayout(self):
        if self._layout_running:
            self.request_layout('reentrant')
            return
        if self._diagnostics is not None:
            self._diagnostics['runs'] += 1
        # Reserve the same vertical gutter with and without a scrollbar. Using
        # the current viewport width feeds QListView's intermediate scrollbar
        # geometry back into the grid and can keep it resizing indefinitely.
        gap = px(self.GAP)
        height = px(TermCardDelegate.TRANSLATION_HEIGHT if self._translation_line else TermCardDelegate.CARD_HEIGHT)
        # Qt centres a card in its cell: the first one starts at the view's own edge. Below, the wall ends
        # with a whole row (2026-12-20, user: a card cut by a frame looks like a pot lid).
        room = self.contentsRect().height()
        margins = QMargins(-(gap // 2), 0, 0, room % (height + gap) if room >= height + gap else 0)
        if margins != self.viewportMargins():
            self.setViewportMargins(margins)
        gutter = self.verticalScrollBar().sizeHint().width()
        width = max(1, self.contentsRect().width() - margins.left() - margins.right() - gutter - 1)
        columns = max(1, min(self.COLUMNS, width // (px(self.MIN_CARD_WIDTH) + gap)))
        cell = QSize(width // columns, height + gap)
        card = QSize(max(1, cell.width() - gap), height)
        self._columns = columns
        if card == self.card_delegate.card_size and cell == self.gridSize():
            return
        position = self._position_pending or self.capture_position()
        self._layout_running = True
        try:
            self.card_delegate.card_size = card
            self.setGridSize(cell)
            self.doItemsLayout()
            if self._diagnostics is not None:
                self._diagnostics['executed'] += 1
        finally:
            self._layout_running = False
        self.retain_position(position)

    def scrollContentsBy(self, dx, dy):
        if abs(dy) >= self.viewport().height():
            self.card_delegate._jump = True
        super().scrollContentsBy(dx, dy)

    def _paint_jump(self, event):
        # The item layout already owns geometry and hit testing. At full-screen
        # jumps avoid asking the style engine for per-index backgrounds/roles:
        # the delegate paints the entire card, selection and hover itself.
        model = self.model()
        if not hasattr(model, "data_for_row") or not model.rowCount() or not self._columns:
            return False
        cell_height = self.gridSize().height()
        origin = self.visualRect(model.index(0, 0))
        if cell_height < 1 or not origin.isValid():
            return False
        if self.layoutDirection() != Qt.LeftToRight:
            return False
        cell_width = self.gridSize().width()
        if model.rowCount() > self._columns:
            # A pending Qt layout may still be using the old column count.
            next_band = self.visualRect(model.index(self._columns, 0))
            if next_band.topLeft() != origin.topLeft() + QPoint(0, cell_height):
                return False
        first = max(0, (event.rect().top()-origin.y())//cell_height)
        last = max(first, (event.rect().bottom()-origin.y())//cell_height)
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        selection = self.selectionModel()
        viewport = self.viewport()
        from PySide6.QtGui import QCursor
        hover = self.indexAt(viewport.mapFromGlobal(QCursor.pos()))
        painter = QPainter(viewport)
        try:
            has_selection = selection.hasSelection()
            hover_row = hover.row()
            delegate = self.card_delegate
            home = delegate._frame[0]
            rect = QRect(origin)
            left, top = origin.x(), origin.y()
            for row in range(first*self._columns, min(model.rowCount(), (last+1)*self._columns)):
                band, column = divmod(row, self._columns)
                rect.moveTo(left + column * cell_width, top + band * cell_height)
                parts = card_parts(model.data_for_row(row))
                delegate.paint_card(painter, parts, home, rect)
                if has_selection and selection.isSelected(model.index(row, 0)):
                    delegate.paint_state(painter, rect, QStyle.StateFlag.State_Selected, home)
                elif row == hover_row:
                    delegate.paint_state(painter, rect, QStyle.StateFlag.State_MouseOver, home)
        finally:
            painter.end()
        return True

    def paintEvent(self, event):
        delegate = self.card_delegate
        viewport = self.viewport()
        ratio = viewport.devicePixelRatioF()
        delegate._tile_budget = int(max(32 << 20, min(128 << 20,
                                    16 * viewport.width() * viewport.height() * ratio * ratio)))
        delegate._frame = (home_colours(), current_language(), QApplication.font().key(), px(100), ratio)
        if viewport.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent):
            # The card wall owns every viewport pixel. This lets the backing
            # store scroll its existing pixels without repainting the parent page.
            background = QPainter(viewport)
            background.fillRect(event.rect(), QColor(delegate._frame[0].calm.ground))
            background.end()
        try:
            if not (getattr(delegate, "_jump", False) and self._paint_jump(event)):
                super().paintEvent(event)
        finally:
            delegate._frame = None
            delegate._jump = False

    def _own_ground(self) -> None:
        """Opaque, for fast scrolling, unless the user's own picture shines through the page's card."""
        home = home_colours()
        solid = seen_through(home.calm.ground, home.ink).alpha() == 255
        self.viewport().setAutoFillBackground(solid)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, solid)

    def changeEvent(self, event):  # noqa: N802 - Qt API
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and hasattr(self, "card_delegate"):
            self._own_ground()

    def dataChanged(self, top_left, bottom_right, roles=()):
        # Also support third-party models which edit and signal a row in place.
        if hasattr(self, "card_delegate"):
            delegate = self.card_delegate
            if bottom_right.row() - top_left.row() < 32:
                changed = {id(delegate._row(top_left.sibling(row, 0))) for row in range(top_left.row(), bottom_right.row()+1)}
                for key in tuple(delegate._tiles):
                    if key[0] in changed:
                        delegate._tile_bytes -= delegate._tiles.pop(key)[1]
            else:
                delegate._tiles.clear()
                delegate._tile_bytes = 0
        super().dataChanged(top_left, bottom_right, roles)

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        position = self._position_pending or self.capture_position()
        super().resizeEvent(event)
        # QListView's icon layout can still be reserving the previous scrollbar
        # inside resizeEvent. Reflow once its viewport geometry has settled.
        self.request_layout('resize')
        self.retain_position(position)
        self.place_overlay()

    def card_rect(self, index: QModelIndex) -> QRect:
        """Card geometry in viewport coordinates (the visual rect of the item)."""
        return self.visualRect(index)

    def _action_at(self, pos) -> QModelIndex:
        index = self.indexAt(pos)
        if not index.isValid():
            return QModelIndex()
        button = self.card_delegate.button_rect(self.visualRect(index), index)
        return index if button is not None and button.contains(pos) else QModelIndex()

    def mousePressEvent(self, event):  # noqa: N802 - Qt API
        self.cancel_position_restore()
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._action_at(event.position().toPoint())
            if index.isValid():
                self._pressed_action = QPersistentModelIndex(index)
                event.accept()
                return
            modifiers = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
                                             | Qt.KeyboardModifier.MetaModifier)
            index = self.indexAt(event.position().toPoint())
            if not modifiers and index.isValid() and self._editable(index):
                self._pressed_edit = QPersistentModelIndex(index)
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                event.accept()
                return
        self._pressed_action = None
        self._pressed_edit = None
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt API
        self.cancel_position_restore()
        index = self.currentIndex()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and index.isValid() and self._editable(index):
            self.edit_requested.emit(index)
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt API
        if self._pressed_edit is not None:
            pressed = QModelIndex(self._pressed_edit)
            self._pressed_edit = None
            index = self.indexAt(event.position().toPoint())
            if pressed.isValid() and index.isValid() and index.row() == pressed.row():
                self.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
                self.edit_requested.emit(index)
            event.accept()
            return
        if self._pressed_action is not None:
            pressed = QModelIndex(self._pressed_action)
            self._pressed_action = None
            index = self._action_at(event.position().toPoint())
            if pressed.isValid() and index.isValid() and index.row() == pressed.row():
                self.action_requested.emit(index)
            event.accept()
            return
        super().mouseReleaseEvent(event)
