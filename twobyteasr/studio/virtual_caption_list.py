"""A one-column, on-demand reading model for Studio's caption list.

The table owns chronological ranks, search membership, selection, and document
notifications. Its text column and the reading delegate both use the list.
No copy of the document or per-row QObject lives here. Editing remains in
CueListInlineEditor and the existing document transaction handlers.
"""
from __future__ import annotations

from collections import OrderedDict
from math import ceil

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPersistentModelIndex, QPointF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPixmap, QTextLayout
from PySide6.QtWidgets import QStyleOptionViewItem

from ..i18n import tr
from ..projects.document_read import root_of
from ..design.tray_colours import tray_colours
from ..design.ui_theme import blend_hex
from .studio_helpers import _format_ms
from .studio_cue_table import (
    CueReadingDelegate,
    CueTableModel,
    _cue_review_level,
    _cue_status_label,
    _rough_cut_reason,
    _speaker_color,
    _speaker_name,
)

_TEXT = 3
_ROLE = Qt.ItemDataRole


class VirtualCaptionListModel(QAbstractListModel):
    """Expose a single card at the same rank as Studio's five-column table.

    Both models use the same TableRows pages for a published document. A
    layout change can move surviving IDs, so borrow only the table's persistent
    indexes that Qt actually needs, never an array of 100,000 identities.
    """

    ActiveCueRole = CueTableModel.ActiveCueRole
    OriginalTextRole = CueTableModel.OriginalTextRole
    TranslationTextRole = CueTableModel.TranslationTextRole
    NeedsRetranslateRole = CueTableModel.NeedsRetranslateRole
    SpeakerRole = int(_ROLE.UserRole) + 5
    SpeakerColorRole = int(_ROLE.UserRole) + 6
    StatusRole = int(_ROLE.UserRole) + 7

    def __init__(self, table: CueTableModel):
        super().__init__(table)
        self._moving = []
        table.modelAboutToBeReset.connect(self.beginResetModel)
        table.modelReset.connect(self.endResetModel)
        table.rowsAboutToBeInserted.connect(self.beginInsertRows)
        table.rowsInserted.connect(self.endInsertRows)
        table.rowsAboutToBeRemoved.connect(self.beginRemoveRows)
        table.rowsRemoved.connect(self.endRemoveRows)
        table.layoutAboutToBeChanged.connect(self._before_layout)
        table.layoutChanged.connect(self._after_layout)
        table.dataChanged.connect(self._changed)

    def _before_layout(self):
        self.layoutAboutToBeChanged.emit()
        table = self.parent()
        self._moving = [(index, QPersistentModelIndex(table.index(index.row(), _TEXT)))
                        for index in self.persistentIndexList()]

    def _after_layout(self):
        self.changePersistentIndexList([index for index, _ in self._moving],
                                       [self.index(moved.row()) for _, moved in self._moving])
        self._moving.clear()
        self.layoutChanged.emit()

    def _changed(self, first, last, roles):
        if first.isValid() and last.isValid():
            # A text change can also affect the status and retranslation badge.
            self.dataChanged.emit(self.index(first.row()), self.index(last.row()),
                                  roles if roles == [self.ActiveCueRole] else [])

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.parent().rowCount()

    def _valid(self, index):
        return (index.isValid() and index.model() is self and index.column() == 0
                and 0 <= index.row() < self.rowCount())

    def data(self, index, role=_ROLE.DisplayRole):
        if not self._valid(index):
            return None
        row = index.row()
        table = self.parent()
        if role == _ROLE.UserRole:
            return self.record_at(row).id
        if role == _ROLE.DisplayRole:
            return self.display_text(self.record_at(row))
        if role == self.OriginalTextRole:
            return self.original_text(self.record_at(row))
        if role == self.TranslationTextRole:
            return self.translation_text(self.record_at(row))
        if role == self.SpeakerRole:
            return _speaker_name(self.project, self.record_at(row).speaker_id)
        if role == self.SpeakerColorRole:
            return _speaker_color(self.project, self.record_at(row).speaker_id)
        if role == self.StatusRole:
            return _cue_status_label(self.project, self.record_at(row), self.paint_risks())
        # Use the original text cell's punctuation/IME and accessibility rules.
        return CueTableModel.data(table, table.index(row, _TEXT), role)

    def setData(self, index, value, role=_ROLE.EditRole):
        if role != _ROLE.EditRole or not self._valid(index):
            return False
        table = self.parent()
        return CueTableModel.setData(table, table.index(index.row(), _TEXT), value, role)

    # The existing delegate consumes records directly. Layout and hit-testing
    # see the same layer, speaker/status data, and per-paint theme/QC snapshot.
    @property
    def project(self):
        return self.parent().project

    @property
    def text_layer(self):
        return self.parent().text_layer

    @property
    def active_cue_ids(self):
        return self.parent().active_cue_ids

    @property
    def retranslating_cue_ids(self):
        return self.parent().retranslating_cue_ids

    def paint_theme(self):
        return self.parent().paint_theme()

    def paint_risks(self):
        return self.parent().paint_risks()

    def source_row(self, row):
        return self.parent().source_row(row)

    def record_at(self, row):
        return self.parent().record_at(row)

    def cue_at(self, row):
        return self.parent().cue_at(row)

    bilingual_cards = CueTableModel.bilingual_cards
    editing_translation = CueTableModel.editing_translation
    display_text = CueTableModel.display_text

    def _paint_value(self, cue, read):
        # The cache key and the production painter consume the same styled
        # text. Share the calculation only during one synchronous paintEvent.
        table = self.parent()
        cache = table._paint_cache
        if cache is None:
            return read(table, cue)
        key = (id(table.project), cue.id, id(cue), read)
        if key not in cache:
            cache[key] = read(table, cue)
        return cache[key]

    def original_text(self, cue, *, styled=True):
        return self._paint_value(cue, CueTableModel.original_text) if styled else str(cue.text or "")

    def translation_text(self, cue, *, styled=True):
        if not styled:
            return self.parent().translation_text(cue, styled=False)
        return self._paint_value(cue, CueTableModel.translation_text)

    def needs_retranslate(self, cue):
        return self._paint_value(cue, CueTableModel.needs_retranslate)


class VirtualCueTableModel(CueTableModel):
    """Keep selection ranges, Ctrl+F, undo and inline editing on one Qt index."""

    def __init__(self, project=None, parent=None):
        super().__init__(project, parent)
        self.captions = VirtualCaptionListModel(self)

    def data(self, index, role=_ROLE.DisplayRole):
        if index.column() == _TEXT and index.model() is self:
            return self.captions.data(self.captions.index(index.row()), role)
        return super().data(index, role)

    def setData(self, index, value, role=_ROLE.EditRole):
        if index.model() is not self or index.column() != _TEXT:
            return False
        return self.captions.setData(self.captions.index(index.row()), value, role)

    def _rebuild_rows(self):
        # Rust-published revisions already bind in O(1) via TableRows.
        # For an unfiltered mutable timeline, don't run the empty predicate
        # and allocate/sort 100k rank objects before showing the first page.
        project = self.project
        if (project is None or self.filter_status != "all" or self.scope_ids is not None
                or self.query.strip() or root_of(project) is not None
                or project.render_settings.get("_cue_domain") != "timeline"):
            return super()._rebuild_rows()
        from ..projects.unified_document import attached
        if attached(project) is not None:
            return super()._rebuild_rows()  # Document's tie-breakers differ.
        view = list(project.cues)
        lookup = {}
        previous = None
        for rank, cue in enumerate(view):
            if previous is not None and cue.start_ms < previous:
                return super()._rebuild_rows()
            previous = cue.start_ms
            lookup[cue.id] = rank
        self._filtered_root = self._review_membership = None
        self._view_cues, self._rows, self._cue_row_lookup = view, range(len(view)), lookup


class VirtualCaptionDelegate(CueReadingDelegate):
    """Paint just the visible fixed-height cards, retaining at most 16 MiB.

    Reuse Studio's production painter and hit tests. Rough cut tags carry
    absolute viewport rects, so those rows always paint directly.
    Cache entries include visual state even for updates without a Qt signal
    (playback, theme, styling, mutable QC and speaker metadata).
    """

    CACHE_BYTES = 16 * 1024 * 1024
    MAX_CARDS = 64
    FRAME_BYTES = CACHE_BYTES // 4

    def __init__(self, parent):
        super().__init__(parent)
        self._cards = OrderedDict()
        self._frames = OrderedDict()
        self._frame_metrics = None
        self._bytes = 0
        captions = parent.model().captions
        for signal in (captions.modelReset, captions.layoutChanged,
                       captions.rowsInserted, captions.rowsRemoved):
            signal.connect(self._clear)
        parent.model().dataChanged.connect(self._invalidate)

    def _clear(self):
        self._cards.clear()
        self._frames.clear()
        self._frame_metrics = None
        self._bytes = 0
        self._rough_cut_rects.clear()
        self._hidden_retranslate_rows.clear()
        self._layout_cache.clear()

    def _invalidate(self, first, last, _roles):
        for row in tuple(self._cards):
            if first.row() <= row <= last.row():
                self._bytes -= self._cards.pop(row)[2]

        # A finished QC pass can signal only the hidden status column.
        # The visible reading card must display its new badge immediately.
        view = self.parent()
        if view.reading and not first.column() <= _TEXT <= last.column():
            viewport = view.viewport()
            top = max(0, view.rowViewportPosition(first.row()))
            bottom = min(viewport.height(), view.rowViewportPosition(last.row()) + view.rowHeight(last.row()))
            if bottom > top:
                viewport.update(0, top, viewport.width(), bottom - top)

    def _wrapped(self, text, font, width, max_lines=None):
        """Lay out at most the visible lines. Qt line offsets count UTF-16 units."""
        limit = self.LINES if max_lines is None else max(1, int(max_lines))
        key = (text, font.key(), width, limit)
        if key in self._layout_cache:
            return self._layout_cache[key]
        metrics = self._metrics(font)
        lines = []
        if metrics.horizontalAdvance(text) <= width:
            lines.append(text)
            text = ""
        elif limit > 1:
            layout = QTextLayout(text, font)
            layout.beginLayout()
            raw = text.encode("utf-16-le", "surrogatepass")
            start = 0
            for _ in range(limit - 1):
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(width)
                end = 2 * (line.textStart() + line.textLength())
                lines.append(raw[start:end].decode("utf-16-le", "surrogatepass"))
                start = end
            layout.endLayout()
            text = raw[start:].decode("utf-16-le", "surrogatepass")
        if text:
            lines.append(metrics.elidedText(text, Qt.TextElideMode.ElideRight, width))
        if len(key[0]) <= 2048:
            if len(self._layout_cache) >= 512:
                self._layout_cache.clear()
            self._layout_cache[key] = lines
        return lines

    def _retranslate_rect(self, option, model, row, *, level=None):
        """When the header fills up, put the action beside the text instead.

        The same geometry is used by the mouse handler, tooltip, and painter.
        Reserve that width when wrapping both lines and deciding which one
        was double clicked, including at six digits in a narrow list.
        """
        button = super()._retranslate_rect(option, model, row, level=level)
        stamp = _format_ms(model.record_at(row).start_ms)
        width = self._metrics(self._font(option.font, "mono")).horizontalAdvance(stamp)
        option.caption_action_width = 0
        if button.left() < option.rect.left() + self.PAD_X + width + 8 + 44 + 8:
            button.moveRight(option.rect.right() - self.PAD_X)
            button.moveTop(option.rect.top() + self.PAD_Y + self._meta_line_height(option) + 4)
            option.caption_action_width = ceil(button.width()) + 6
        return button

    def _text_rect(self, option, meta=None):
        rect = super()._text_rect(option, meta)
        rect.setRight(rect.right() - getattr(option, "caption_action_width", 0))
        return rect

    def _single_line_fonts(self, option, theme):
        # Precompute the two baselines at the same vertical centres as
        # CueReadingDelegate._bilingual_layout. Point draws avoid asking Qt to
        # repeatedly lay out a single line already known to fit.
        top = self.PAD_Y + self._meta_line_height(option) + 4
        fields = []
        for font, color in ((self.primary_font(option.font), theme.text),
                            (self.secondary_font(option.font), blend_hex(theme.text_secondary, theme.text_muted, .45))):
            metrics = QFontMetricsF(font)
            spacing = round(metrics.lineSpacing())
            baseline = top + (spacing - metrics.height()) / 2 + metrics.ascent()
            fields.append((font, metrics, QColor(color), QPointF(self.PAD_X, baseline)))
            top += spacing + self.BILINGUAL_GAP
        return fields

    def _single_lines(self, painter, text, width):
        original, translation, _ = text
        if not translation.strip() or not original.strip():
            return False
        lines = (" ".join(translation.split()), " ".join(original.split()))
        for line, (_, metrics, _, _) in zip(lines, self._lines):
            if metrics.horizontalAdvance(line) > width:
                return False
        for line, (font, _, color, position) in zip(lines, self._lines):
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(position, line)
        return True

    def _shared_frame(self, option, card, cue, surface, badge, text):
        """Copy only the reusable card background and badge pixels.

        Number and timestamp *widths* determine the available speaker and
        status space. Their actual digits and the sentences always come
        from this row. Do not share any buttons, review hints or playing dot.
        """
        w, h, dpr, font, state, theme, palette = surface
        signature = w, h, dpr, font, theme, palette
        if self._frame_metrics != signature:
            self._frames.clear()
            self._frame_metrics = signature
            self._lines = self._single_line_fonts(option, theme)
            self._mono = self._font(option.font, "mono")
            self._mono_metrics = QFontMetricsF(self._mono)
            self._line_h = self._meta_line_height(option)
            self._stamp_ink = QColor(tray_colours(theme).ink_soft)
            self._number_ink = QColor(theme.text_muted)
        mono, metrics = self._mono, self._mono_metrics
        stamp = _format_ms(cue.start_ms)
        number = str(card.model().source_row(card.row()) + 1)
        stamp_w = int(metrics.horizontalAdvance(stamp) + .5) + 2
        number_width = metrics.horizontalAdvance(number)
        number_w = int(number_width + .5) + 2
        cache_key = (state, stamp_w, number_w, badge)
        frame = self._frames.get(cache_key)
        if frame is None:
            while self._frames and (len(self._frames) >= 8 or (len(self._frames) + 1) * w * h * 4 > self.FRAME_BYTES):
                self._frames.popitem(last=False)
            frame = QPixmap(w, h)
            if frame.isNull():
                return frame
            frame.setDevicePixelRatio(dpr)
            frame.fill(Qt.GlobalColor.transparent)
            with QPainter(frame) as background:
                self._paint_card(background, option, card, frame_only=True)
            self._frames[cache_key] = frame
        else:
            self._frames.move_to_end(cache_key)
        result = frame.copy()
        if not result.isNull():
            with QPainter(result) as overlay:
                overlay.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                baseline = self.PAD_Y + (self._line_h - metrics.height()) / 2 + metrics.ascent()
                overlay.setFont(mono)
                overlay.setPen(self._stamp_ink)
                overlay.drawText(QPointF(self.PAD_X, baseline), stamp)
                width = option.rect.width() - 2 * self.PAD_X
                if card.model().bilingual_cards and self._single_lines(overlay, text, width):
                    overlay.setFont(mono)
                    overlay.setPen(self._number_ink)
                    overlay.drawText(QPointF(option.rect.right() - self.PAD_X - number_width, baseline), number)
                else:
                    self._paint_words(overlay, option, card.model(), cue, theme, palette, mono,
                                      self._line_h, number_w, number, False, "")
        return result

    def paint(self, painter, option, index):
        model = index.model().captions
        row = index.row()
        card = model.index(row)
        if not card.isValid():
            return
        cue = model.record_at(row)
        project = model.project
        risks = model.paint_risks()
        rect = option.rect
        device = painter.device()
        dpr = device.devicePixelRatioF()
        w, h = ceil(rect.width() * dpr), ceil(rect.height() * dpr)
        size = w * h * 4
        if len(self._rough_cut_rects) > 128 or len(self._hidden_retranslate_rows) > 128:
            # The base delegate stores hit boxes by row. A full scroll through
            # an all-marked rough cut must not retain every visited card.
            view = self.parent()
            top = max(0, view.rowAt(0))
            end = top + view.viewport().height() // max(1, rect.height()) + 2
            self._rough_cut_rects = {i: box for i, box in self._rough_cut_rects.items() if top <= i < end}
            self._hidden_retranslate_rows.intersection_update(range(top, end))
        if w <= 0 or h <= 0 or size > self.CACHE_BYTES - self.FRAME_BYTES or _rough_cut_reason(project, cue):
            super().paint(painter, option, card)
            return
        self._rough_cut_rects.pop(row, None)
        self._hidden_retranslate_rows.discard(row)
        theme, palette, _ = model.paint_theme()
        action = self._retranslate_label(model, cue) if self._show_retranslate_button(model, cue) else ""
        level = _cue_review_level(project, cue, risks)
        reason = self._review_reason(project, cue, risks) if level != "confident" else ""
        text = ((model.original_text(cue), model.translation_text(cue), tr("未翻译"))
                if model.bilingual_cards else model.display_text(cue))
        badge = (_speaker_name(project, cue.speaker_id), _speaker_color(project, cue.speaker_id, palette).rgba(),
                 _cue_status_label(project, cue, risks))
        playing = cue.id in model.active_cue_ids
        surface = (w, h, dpr, option.font.key(), option.state, theme, palette)
        key = (*surface, model.text_layer, cue.id, cue.start_ms, model.source_row(row),
               playing, text, badge, level, reason, action)
        entry = self._cards.get(row)
        if entry is not None and entry[0] == key:
            self._cards.move_to_end(row)
            painter.drawPixmap(rect.topLeft(), entry[1])
            return

        if entry is not None:
            self._bytes -= self._cards.pop(row)[2]
        while self._bytes + size > self.CACHE_BYTES - self.FRAME_BYTES or len(self._cards) >= self.MAX_CARDS:
            self._bytes -= self._cards.popitem(last=False)[1][2]
        local = QStyleOptionViewItem(option)
        local.rect = rect.translated(-rect.topLeft())
        if not playing and not action and level == "confident" and size <= self.FRAME_BYTES:
            pixmap = self._shared_frame(local, card, cue, surface, badge, text)
        else:
            pixmap = QPixmap(w, h)
            if not pixmap.isNull():
                pixmap.setDevicePixelRatio(dpr)
                pixmap.fill(Qt.GlobalColor.transparent)
                with QPainter(pixmap) as cache:
                    super().paint(cache, local, card)
        if pixmap.isNull():
            super().paint(painter, option, card)
            return
        self._cards[row] = key, pixmap, size
        self._bytes += size
        painter.drawPixmap(rect.topLeft(), pixmap)
