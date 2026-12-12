"""Studio's visual evidence viewer. Analysis, cloud consent and adoption are separate actions."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from threading import Event
from time import monotonic
from uuid import uuid4

from PySide6.QtCore import QEvent, QItemSelectionModel, QObject, QRect, QRunnable, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QFont, QIcon, QImageReader, QPainter, QPen, QPixmap, QPixmapCache
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressBar, QPushButton, QSizePolicy,
    QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QTabBar, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from ..design.studio_theme import apply_secondary_surface_theme
from ..providers import nex_multimodal as nex
from ..providers.nex_multimodal import clock
from ..recognition import visual_context as vc
from ..recognition.visual_ocr import ScanCancelled, normalized


def adopt_selected(page, project, rows):
    """Do not let one projected instance silently change another, or overwrite a human edit."""
    from ..studio.studio_reasr import protected_reasr_ids
    from ..subtitle_rules.machine_text_policy import machine_text_allowed
    from ..timeline.studio_commands import MutationOrigin
    from ..timeline.studio_edit_sequence import projected_cues, source_cue_id_of

    if not rows or page.project is not project:
        return 0
    projected = projected_cues(project)
    current = {cue.id: cue for cue in projected}
    originals = {cue.id: cue for cue in project.cues}
    timeline = project.render_settings.get('_cue_domain') == 'timeline'

    def owner(cue_id):
        return cue_id if timeline and cue_id in originals else source_cue_id_of(cue_id)

    multiplicity = Counter(owner(cue.id) for cue in projected)
    locked = protected_reasr_ids(project, projected, page.timeline.locked_speakers)
    locked |= protected_reasr_ids(project, originals.values(), page.timeline.locked_speakers)
    variants = defaultdict(set)
    for row in rows:
        variants[row.cue.id].add(row.replacement)
    safe = {}
    for row in rows:
        cue = current.get(row.cue.id)
        key = owner(row.cue.id)
        source = originals.get(key)
        if (not cue or not source or len(variants[cue.id]) != 1 or multiplicity[key] != 1 or key in locked
                or cue.id in locked or cue.text != row.original or source.text != row.original
                or (cue.start_ms, cue.end_ms) != (row.cue.start_ms, row.cue.end_ms)
                or not Path(row.thumbnail_path).is_file() or not machine_text_allowed(cue.text, row.replacement)):
            continue
        safe[cue.id] = row.replacement
    if not safe:
        return 0
    changed = 0
    page.undo_stack.beginMacro('采用画面证据修正字幕')
    try:
        for cue_id, replacement in safe.items():
            changed += bool(page.cue_controller.set_text(cue_id, replacement, command_text='采用画面证据修正字幕',
                                                         origin=MutationOrigin.MODEL_ADOPTION))
    finally:
        page.undo_stack.endMacro()
    return changed


def confirm_terms(parent, project, terms):
    import subtitle_core as legacy
    from ..glossary.quick_term_capture import QuickTermCandidate
    from ..glossary.quick_term_dialog import QuickTermCaptureDialog

    libraries = legacy.glossary_catalog()
    if not libraries:
        return '请先创建一个术语库。'
    preferred = set(project.glossary_ids or ())
    libraries = sorted(libraries, key=lambda item: item['id'] not in preferred)
    names = [f"{item['name']}  ·  {item['id']}" for item in libraries]
    selected = 0
    if len(names) > 1:
        name, ok = QInputDialog.getItem(parent, '将候选送入哪个词库？', '目标词库', names, 0, False)
        if not ok:
            return '未写入词库。'
        selected = names.index(name)
    library = libraries[selected]
    dialog = QuickTermCaptureDialog(library_name=library['name'], library_id=library['id'], legacy=legacy, parent=parent)
    rows = [QuickTermCandidate(item.term, item.term, origin='nex_visual' if getattr(item, 'hits', ()) and
                        all(hit.source == 'Nex-N2.6' for hit in item.hits) else 'visual_ocr',
                        note=f'画面证据 {clock(item.frame.time_ms)}')
            for item in terms]
    dialog.panel.set_candidates(rows, '这些是画面候选；只有点下写入才会收入词库，不会改动字幕。')
    receipts = []
    dialog.panel.committed.connect(receipts.append)
    dialog.exec()
    dialog.deleteLater()
    if not receipts:
        return '没有写入词库。'
    return f"《{library['name']}》新增 {sum(r['added'] for r in receipts)} 条；跳过 {sum(r['skipped'] for r in receipts)} 条。"


class _JobSignals(QObject):
    progress = Signal(object, str)
    done = Signal(object, object, str)
    authorize = Signal(object, object, object)


class _Job(QRunnable):
    def __init__(self, task, signals, stop):
        super().__init__()
        self.task, self.signals, self.stop = task, signals, stop

    def run(self):
        last = 0.

        def progress(text):
            nonlocal last
            now = monotonic()
            if now-last >= .20 and not self.stop.is_set():
                self.signals.progress.emit(self.stop, text)
                last = now

        value, error = None, ''
        try:
            if not self.stop.is_set():
                value = self.task(self.stop, progress)
        except ScanCancelled:
            self.stop.set()
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        self.signals.done.emit(self.stop, value, error)


@dataclass(frozen=True)
class _Scope:
    start: int
    end: int
    spans: tuple
    files: tuple

    @classmethod
    def read(cls, project, start, end):
        spans = vc.region(vc.picture_spans(project), start, end)
        return cls(start, end, spans, vc.media_stamp(spans))


def _plain(text=''):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class _EvidencePreview(QLabel):
    """The chosen frame, 16:9 across the panel's width (2026-12-08); ``cap`` keeps a very wide
    panel from pushing the text and the buttons out of the window."""

    def __init__(self):
        super().__init__()
        self._original = QPixmap()
        self.cap = 10_000
        self.setTextFormat(Qt.TextFormat.PlainText)
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(120, min(self.cap, round(width * 9 / 16)))

    def clear(self):
        self._original = QPixmap()
        super().clear()

    def show_picture(self, picture):
        self._original = picture
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        bounds = self.contentsRect().size()
        if self._original.isNull() or bounds.isEmpty():
            return
        ratio = self.devicePixelRatioF()
        scaled = self._original.scaled(bounds * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(ratio)
        self.setPixmap(scaled)


SOURCE_LABELS = {'local_ocr': '本地 OCR', 'nex-n2.6': 'Nex-N2.6'}


def changed_spans(before, after):
    """Character positions that differ: (in ``before``, in ``after``)."""
    from difflib import SequenceMatcher
    old, new = set(), set()
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag != 'equal':
            old.update(range(i1, i2))
            new.update(range(j1, j2))
    return old, new


class _EvidenceRows(QStyledItemDelegate):
    """2026-12-03 (design A): a result row is a card: the selection box, the frame
    thumbnail, time · source · 置信度, then the cue text with the changed characters
    struck out and the suggestion with them highlighted. Plain text stays the item text."""

    THUMB = QSize(128, 72)
    BOX = 16

    def __init__(self, tab, parent=None):
        super().__init__(parent)
        self.tab = tab

    def sizeHint(self, option, index):
        if index.data(Qt.ItemDataRole.UserRole) is None:
            return super().sizeHint(option, index)
        return QSize(max(200, option.rect.width()), 88)

    def box_rect(self, rect):
        return QRect(rect.left() + 12, rect.center().y() - self.BOX // 2, self.BOX, self.BOX)

    @classmethod
    def thumbnail(cls, path):
        key = f'evidence:{cls.THUMB.width()}:{path}'
        picture = QPixmapCache.find(key)
        if picture is None or picture.isNull():
            reader = QImageReader(str(path))
            size = reader.size()
            if not size.isValid():
                return None
            reader.setScaledSize(size.scaled(cls.THUMB, Qt.AspectRatioMode.KeepAspectRatioByExpanding))
            picture = QPixmap.fromImage(reader.read())
            QPixmapCache.insert(key, picture)
        return picture

    def paint(self, painter, option, index):
        row = index.data(Qt.ItemDataRole.UserRole)
        if row is None:
            return super().paint(painter, option, index)
        from ..design.studio_theme import _active_theme
        t = _active_theme(None)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = option.rect.adjusted(2, 2, -2, -2)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or hovered:
            painter.setPen(QPen(QColor(t.accent), 1) if selected else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent_soft if selected else t.selected))
            painter.drawRoundedRect(rect, 8, 8)
        box = self.box_rect(rect)
        painter.setPen(QPen(QColor(t.accent if selected else t.border_strong), 1.5))
        painter.setBrush(QColor(t.accent) if selected else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 4, 4)
        if selected:
            painter.setPen(QPen(QColor('#ffffff'), 2))
            from PySide6.QtCore import QPoint
            from PySide6.QtGui import QPolygon
            painter.drawPolyline(QPolygon([box.topLeft() + QPoint(4, 8), box.topLeft() + QPoint(7, 11),
                                           box.topLeft() + QPoint(12, 5)]))
        frame = row if self.tab == 0 else row.frame
        thumb = QRect(box.right() + 12, rect.center().y() - self.THUMB.height() // 2, self.THUMB.width(), self.THUMB.height())
        picture = self.thumbnail(frame.thumbnail)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.media))
        painter.drawRoundedRect(thumb, 5, 5)
        if picture is not None:
            source = QRect(0, 0, thumb.width(), thumb.height())
            source.moveCenter(picture.rect().center())
            painter.drawPixmap(thumb, picture, source)
        left = thumb.right() + 12
        width = max(10, rect.right() - 8 - left)
        font = painter.font()
        small = _smaller(font)
        painter.setFont(small)
        metrics = painter.fontMetrics()
        x, top = left, rect.top() + 14
        painter.setPen(QColor(t.text_muted))
        stamp = clock(frame.time_ms)
        painter.drawText(QRect(x, top, metrics.horizontalAdvance(stamp) + 2, 18), Qt.AlignmentFlag.AlignVCenter, stamp)
        x += metrics.horizontalAdvance(stamp) + 10
        if self.tab == 1:
            label = SOURCE_LABELS.get(row.source, row.source)
            chip = QRect(x, top + 1, metrics.horizontalAdvance(label) + 22, 16)
            local = row.source == 'local_ocr'
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.surface_elevated if local else t.selected))
            painter.drawRoundedRect(chip, 8, 8)
            painter.setBrush(QColor(t.text_secondary if local else t.success))
            painter.drawEllipse(chip.left() + 7, chip.center().y() - 2, 5, 5)
            painter.setPen(QColor(t.text_secondary if local else t.success))
            painter.drawText(chip.adjusted(15, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, label)
            x = chip.right() + 10
            painter.setPen(QColor(t.text_muted))
            painter.drawText(QRect(x, top, width, 18), Qt.AlignmentFlag.AlignVCenter, f'置信度 {row.confidence:.0%}')
        painter.setClipRect(QRect(left, rect.top(), width, rect.height()))
        if self.tab == 1:
            old, new = changed_spans(row.original, row.replacement)
            self._runs(painter, left, top + 20, row.original, old, small, QColor(t.text_muted), QColor(t.danger), strike=True)
            strong = QFont(font); strong.setBold(True)
            self._runs(painter, left, top + 41, row.replacement, new, strong, QColor(t.text), QColor(t.accent), mark=QColor(t.accent_soft))
        else:
            painter.setFont(font)
            painter.setPen(QColor(t.text))
            text = (frame.text or '（未识别到文字）').replace('\n', '  ')
            metrics = painter.fontMetrics()
            for number, line in enumerate(self.whole_lines(metrics, text, width)):
                painter.drawText(QRect(left, top + 20 + number * metrics.lineSpacing(), width, metrics.height()),
                                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
        painter.restore()

    @staticmethod
    def whole_lines(metrics, text, width, count=2):
        """At most ``count`` whole lines; the last one ends with … when text is left over.
        (A wrapped rect cut a third line in half on long real OCR text, 2026-12-03.)"""
        lines, rest = [], text.strip()
        while rest and len(lines) < count:
            if len(lines) == count - 1 or metrics.horizontalAdvance(rest) <= width:
                lines.append(metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width))
                break
            low, high = 1, len(rest)
            while low < high:
                middle = (low + high + 1) // 2
                if metrics.horizontalAdvance(rest[:middle]) <= width:
                    low = middle
                else:
                    high = middle - 1
            lines.append(rest[:low])
            rest = rest[low:].lstrip()
        return lines

    @staticmethod
    def _runs(painter, x, top, text, changed, font, color, accent, *, strike=False, mark=None):
        painter.setFont(font)
        metrics = painter.fontMetrics()
        height = metrics.height() + 2
        position = 0
        while position < len(text):
            flag = position in changed
            end = position
            while end < len(text) and (end in changed) == flag:
                end += 1
            piece = text[position:end]
            advance = metrics.horizontalAdvance(piece)
            area = QRect(x, top, advance, height)
            if flag and mark is not None:
                painter.fillRect(area.adjusted(-1, 1, 1, -1), mark)
            run = painter.font()
            run.setStrikeOut(flag and strike)
            painter.setFont(run)
            painter.setPen(accent if flag else color)
            painter.drawText(area, Qt.AlignmentFlag.AlignVCenter, piece)
            painter.setFont(font)
            x += advance
            position = end

    def editorEvent(self, event, model, option, index):
        if (event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
                and index.data(Qt.ItemDataRole.UserRole) is not None
                and self.box_rect(option.rect.adjusted(2, 2, -2, -2)).adjusted(-6, -6, 6, 6).contains(event.position().toPoint())):
            if event.type() == QEvent.Type.MouseButtonRelease:
                view = self.parent()
                view.selectionModel().select(index, QItemSelectionModel.SelectionFlag.Toggle)
            return True
        return super().editorEvent(event, model, option, index)


class _EvidenceCards(_EvidenceRows):
    """2026-12-08 (user, on draft A): picture text as columns of cards — two at the window's own
    size — so more frames are in view. Each card is the frame with its time on it and the text
    on one line under it; nothing wraps beside a thumbnail any more, the whole text is in the
    panel on the right and in the tooltip."""

    THUMB = QSize(384, 216)
    PAD = 6
    TEXT = 24

    def usable(self):
        """The width the list wraps at. Qt lays wrapped items out as if the scroll bar were always
        there (so it cannot blink); measuring the viewport instead gave cards a few pixels too
        wide whenever the bar was hidden, and every card then took a row of its own."""
        view = self.parent()
        width = view.maximumViewportSize().width()
        bar = view.verticalScrollBar()
        if (view.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
                and not view.style().pixelMetric(QStyle.PixelMetric.PM_ScrollView_ScrollBarOverlap, None, bar)):
            width -= view.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, bar)
        return width

    def columns(self):
        return max(2, self.usable() // 300)

    def card_width(self):
        return max(150, (self.usable() - 1) // self.columns())    # Qt wraps at >=, so one pixel short

    def thumb_rect(self, rect):
        width = rect.width() - 2 * self.PAD
        return QRect(rect.left() + self.PAD, rect.top() + self.PAD, width, round(width * 9 / 16))

    def sizeHint(self, option, index):
        width = self.card_width()
        if index.data(Qt.ItemDataRole.UserRole) is None:
            return QSize(width * self.columns(), 30)
        return QSize(width, 4 + 3 * self.PAD + round((width - 4 - 2 * self.PAD) * 9 / 16) + self.TEXT)

    def box_rect(self, rect):
        return QRect(rect.left() + self.PAD + 8, rect.top() + self.PAD + 8, self.BOX, self.BOX)

    def paint(self, painter, option, index):
        frame = index.data(Qt.ItemDataRole.UserRole)
        if frame is None:
            return QStyledItemDelegate.paint(self, painter, option, index)
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QPainterPath, QPolygon
        from ..design.studio_theme import _active_theme
        t = _active_theme(None)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = option.rect.adjusted(2, 2, -2, -2)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if selected or hovered:
            painter.setPen(QPen(QColor(t.accent), 1) if selected else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent_soft if selected else t.selected))
            painter.drawRoundedRect(rect, 10, 10)
        thumb = self.thumb_rect(rect)
        shape = QPainterPath()
        shape.addRoundedRect(thumb, 7, 7)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.media))
        painter.drawPath(shape)
        picture = self.thumbnail(frame.thumbnail)
        if picture is not None:
            source = QRect(0, 0, picture.width(), round(picture.width() * thumb.height() / max(1, thumb.width())))
            if source.height() > picture.height():
                source = QRect(0, 0, round(picture.height() * thumb.width() / max(1, thumb.height())), picture.height())
            source.moveCenter(picture.rect().center())
            painter.setClipPath(shape)
            painter.drawPixmap(thumb, picture, source)
            painter.setClipping(False)
        box = self.box_rect(rect)
        painter.setPen(QPen(QColor(t.accent if selected else '#ffffff'), 1.5))
        painter.setBrush(QColor(t.accent) if selected else QColor(0, 0, 0, 110))
        painter.drawRoundedRect(box, 4, 4)
        if selected:
            painter.setPen(QPen(QColor('#ffffff'), 2))
            painter.drawPolyline(QPolygon([box.topLeft() + QPoint(4, 8), box.topLeft() + QPoint(7, 11),
                                           box.topLeft() + QPoint(12, 5)]))
        font = painter.font()
        small = _smaller(font)
        painter.setFont(small)
        metrics = painter.fontMetrics()
        stamp = _brief(frame.time_ms)
        chip = QRect(0, 0, metrics.horizontalAdvance(stamp) + 12, metrics.height() + 4)
        chip.moveBottomRight(thumb.bottomRight() - QPoint(6, 6))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 150))
        painter.drawRoundedRect(chip, 6, 6)
        painter.setPen(QColor('#ffffff'))
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, stamp)
        painter.setFont(font)
        painter.setPen(QColor(t.text if frame.text else t.text_muted))
        line = QRect(thumb.left() + 2, thumb.bottom() + self.PAD, thumb.width() - 4, self.TEXT)
        text = (frame.text or '（未识别到文字）').replace('\n', '  ')
        painter.drawText(line, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, line.width()))
        painter.restore()


def _smaller(font):
    """One step smaller. The app sets its font in pixels, where the point size reads -1: taking
    one off that made the suggestion rows 7 pt, far smaller than everything around them."""
    small = QFont(font)
    if font.pixelSize() > 0:
        small.setPixelSize(max(10, font.pixelSize() - 1))
    else:
        small.setPointSizeF(max(7., font.pointSizeF() - 1))
    return small


def _brief(ms):
    """A time for a narrow button: 00:52.6, or 1:02:03 from one hour on."""
    seconds = max(0, ms) / 1000
    if seconds >= 3600:
        return f'{int(seconds // 3600)}:{int(seconds % 3600 // 60):02d}:{int(seconds % 60):02d}'
    return f'{int(seconds // 60):02d}:{seconds % 60:04.1f}'


def _seconds(minimum, maximum, value):
    control = QDoubleSpinBox()
    control.setDecimals(3)
    control.setRange(minimum, maximum)
    control.setSingleStep(.5)
    control.setSuffix(' 秒')
    control.setValue(value)
    return control


def _evidence_qss(theme):
    from ..design.ui_theme import blend_hex
    t = theme
    button, hover = t.input_surface, t.accent_soft
    press = blend_hex(t.accent, t.text, .14)
    return f"""
QFrame#evidenceHeader QPushButton#windowControl, QFrame#evidenceHeader QPushButton#windowControlClose {{
    background: {button}; border: 1px solid {blend_hex(button, t.border, .6)}; border-radius: 15px; padding: 0; }}
QFrame#evidenceHeader QPushButton#windowControl:hover {{ background: {hover}; border-color: {t.accent}; }}
QFrame#evidenceHeader QPushButton#windowControlClose:hover {{ background: {t.danger_soft}; border-color: {t.danger}; }}
QFrame#evidenceHeader QPushButton#windowControl:pressed {{ background: {blend_hex(hover, t.accent, .25)}; }}
QFrame#evidenceHeader QPushButton#windowControlClose:pressed {{ background: {blend_hex(t.danger_soft, t.danger, .3)}; }}
QWidget#visualEvidenceRoot {{ background: {t.app_background}; color: {t.text}; }}
QFrame#evidenceHeader {{ background: {t.surface}; border: 0; border-bottom: 1px solid {t.border}; }}
QLabel#evidenceMark {{ background: {t.accent}; border-radius: 14px; }}
QFrame#evidenceToolbar {{ background: {t.surface}; border: 0; border-bottom: 1px solid {t.border}; }}
QToolButton#evidenceChip {{ background: {t.input_surface}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 12px; padding: 0 14px; min-height: 40px; }}
QToolButton#evidenceChip:hover {{ border-color: {t.accent}; }}
QToolButton#evidenceChip:disabled {{ color: {t.disabled}; }}
QToolButton#evidenceChip::menu-indicator, QToolButton#evidenceScanMore::menu-indicator,
QToolButton#evidenceNexMore::menu-indicator {{ image: none; width: 0; }}
QPushButton#evidenceScan {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 0;
    border-top-left-radius: 12px; border-bottom-left-radius: 12px; padding: 0 20px 0 16px; min-height: 42px;
    font-size: 15px; font-weight: 700; }}
QToolButton#evidenceScanMore {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 0;
    border-left: 1px solid {blend_hex(t.accent, t.text_on_accent, .4)};
    border-top-right-radius: 12px; border-bottom-right-radius: 12px; min-height: 42px; min-width: 30px; }}
QPushButton#evidenceScan:hover, QToolButton#evidenceScanMore:hover {{ background: {press}; }}
QPushButton#evidenceScan:disabled, QToolButton#evidenceScanMore:disabled {{ background: {t.accent_soft}; color: {t.disabled}; }}
QPushButton#evidenceNex {{ background: transparent; color: {t.accent}; border: 1px solid {t.accent}; border-right: 0;
    border-radius: 0; border-top-left-radius: 12px; border-bottom-left-radius: 12px; padding: 0 14px;
    min-height: 40px; font-size: 14px; font-weight: 700; }}
QToolButton#evidenceNexMore {{ background: transparent; color: {t.accent}; border: 1px solid {t.accent}; border-radius: 0;
    border-top-right-radius: 12px; border-bottom-right-radius: 12px; min-height: 40px; min-width: 28px; }}
QPushButton#evidenceNex:hover, QToolButton#evidenceNexMore:hover {{ background: {t.accent_soft}; }}
QPushButton#evidenceNex:disabled, QToolButton#evidenceNexMore:disabled {{ border-color: {t.border}; color: {t.disabled}; }}
QFrame#evidenceRun {{ background: {t.input_surface}; border: 1px solid {t.accent}; border-radius: 12px; min-height: 40px; }}
QLineEdit#evidenceSearch {{ min-height: 38px; border-radius: 12px; padding: 0 12px; }}
QPushButton#evidenceAct {{ background: {t.surface_elevated}; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 12px; padding: 0 10px; min-height: 46px; font-size: 14px; font-weight: 700; }}
QPushButton#evidenceAct:hover {{ border-color: {t.accent}; background: {t.accent_soft}; }}
QPushButton#evidenceAct:disabled {{ background: transparent; color: {t.disabled}; border-color: {t.border}; }}
QPushButton#evidenceAct[primary="true"] {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; }}
QPushButton#evidenceAct[primary="true"]:hover {{ background: {press}; }}
QPushButton#evidenceAct[primary="true"]:disabled {{ background: {t.accent_soft}; color: {t.disabled}; }}
QLabel#evidenceText {{ font-size: 20px; color: {t.text}; }}
QFrame#evidencePanel {{ background: {t.panel}; border-left: 1px solid {t.border}; }}
QFrame#evidenceStatus {{ background: {t.panel}; border-top: 1px solid {t.border}; }}
QLabel#evidenceTitle {{ font-size: 17px; font-weight: 700; color: {t.text}; }}
QLabel#evidenceCaption {{ font-weight: 700; color: {t.text}; }}
QLabel#evidenceHint {{ color: {t.text_muted}; font-size: 12px; }}
QLabel#evidenceKey {{ border-radius: 11px; padding: 3px 10px; color: {t.warning}; background: {t.warning_soft}; }}
QLabel#evidenceKey[ready="true"] {{ color: {t.success}; background: {t.selected}; }}
QFrame#evidenceCard {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 10px; }}
QLabel#evidenceImage {{ background: {t.media}; color: {t.text_secondary}; border-radius: 8px; }}
QTabBar#evidenceTabs::tab {{ background: transparent; border: 0; color: {t.text_muted}; padding: 8px 10px; margin-right: 2px; }}
QTabBar#evidenceTabs::tab:selected {{ color: {t.text}; font-weight: 700; border-bottom: 2px solid {t.accent}; }}
QTabBar#evidenceTabs::tab:hover:!selected {{ color: {t.text}; }}
QProgressBar#evidenceConfidence {{ background: {t.surface}; border: 0; border-radius: 3px; }}
QProgressBar#evidenceConfidence::chunk {{ background: {t.success}; border-radius: 3px; }}
"""


def _settings():
    from ..providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
    return GLOBAL_PROVIDER_REGISTRY.settings()


def nex_readiness(settings=None):
    from ..providers.ai_providers import nex_visual_base
    from ..providers.llm_config import read_asr_api_key
    try:
        base = nex_visual_base(_settings() if settings is None else settings)
        key, _ = read_asr_api_key('mosi_moss_pro', base)
    except (OSError, RuntimeError, ValueError):
        return False, '无法读取 MOSS 配置，请检查端点和密钥'
    return (True, '已就绪：复用 MOSS Key（未联网验证）') if key else (False, '未配置 MOSS Key，本地 OCR 仍可用')


def open_moss_setup(widget):
    from ..app.api_key_explainer import _setup_host
    guide = getattr(_setup_host(widget), '_open_api_setup_guide', None)
    if guide is None:
        QMessageBox.information(widget, 'MOSS API Key', '请在主程序的「申请与设置 API」中打开 MOSS（MOSI）配置。')
    else:
        guide('mosi_moss_pro', 'asr')


_TERM_PROMPT = ('。另返回 terms 数组：每个清晰可读的专名按证据帧给出 '
                '{"term":"专名","frame":"F01","evidence":"逐字可见原文","confidence":0.9}。'
                '不要猜测；没有则返回空数组。')


def _sheet(scope):
    return nex.prepare_request(scope.prompt()+_TERM_PROMPT, frames=[nex.FrameImage(frame.time_ms, frame.thumbnail)
                               for frame in scope.frames], max_tokens=2048)


def _short_request(scope, request):
    data = json.loads(request.body)
    for message in data.get('messages', ()):
        content = message.get('content')
        for part in content if isinstance(content, list) else ():
            if part.get('type') == 'text':
                part['text'] += _TERM_PROMPT
                body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf8')
                if len(body) > nex.MAX_BODY_BYTES:
                    return _sheet(scope)
                return nex.PreparedRequest(body, request.mode, request.frame_times)
    return request


def prepare_analysis(scope, cues, cache, video, step, stop, progress):
    from ..recognition import visual_ocr as ocr
    if scope.end-scope.start <= nex.MAX_CLIP_MS and (not video or (len(scope.spans) == 1 and
            scope.spans[0].source_out-scope.spans[0].source_in <= nex.MAX_CLIP_MS)):
        anchors, request = vc.prepare_cloud(scope.spans, cues, cache, video, stop)
        return anchors, _short_request(anchors, request)

    ordered = sorted((cue for cue in cues if 0 < len(cue.text) <= 500), key=lambda cue: cue.start_ms)
    batch, frames, included = nex.SheetBatch(cache), [], {}
    cursor, active = 0, []
    try:
        for span in scope.spans:
            if stop.is_set():
                raise ScanCancelled()
            source_step = min(30_000, max(250, round(step*(span.source_out-span.source_in)/(span.end-span.start))))
            result = ocr.scan_video(span.path, span.source_in, span.source_out, cache=cache, step_ms=source_step,
                backend=vc._PicturesOnly(), cancel=stop, progress=lambda stamp, count, kept:
                progress(f'本地抽样 {clock(span.timeline_time(stamp))} · 采样 {count} 帧，去重后 {kept} 帧；尚未联网。'))
            projected = vc.projected_frames(result, span)
            for offset in range(0, len(projected), 6):
                group = projected[offset:offset+6]
                active = [cue for cue in active if cue.end_ms > group[0].time_ms]
                while cursor < len(ordered) and ordered[cursor].start_ms <= group[-1].last_ms:
                    cue = ordered[cursor]
                    if cue.end_ms > group[0].time_ms:
                        active.append(cue)
                    cursor += 1
                matched = [cue for cue in active if any(vc.aligned(frame, cue, 0) for frame in group)]
                frames.extend(group)
                included.update((cue.id, cue) for cue in matched)
                for start in range(0, max(1, len(matched)), 24):
                    if stop.is_set():
                        raise ScanCancelled()
                    anchors = vc.CloudScope(group, tuple(matched[start:start+24]))
                    batch.add(anchors, _sheet(anchors))
                    progress(f'本地准备第 {len(batch.entries)} 张拼图 · {clock(group[-1].time_ms)}；尚未联网。')
        if not frames:
            raise ValueError('区间内没有可验证的关键帧；未发送。')
        return vc.CloudScope(tuple(frames), tuple(included.values())), batch
    except BaseException:
        batch.close()
        raise


@dataclass(frozen=True)
class TermHit:
    term: str
    frame: vc.EvidenceFrame
    source: str
    text: str
    confidence: float | None


@dataclass(frozen=True)
class TermCard:
    term: str
    hits: tuple
    observations: int

    @property
    def frame(self):
        return self.hits[0].frame


def local_term_hits(index):
    eligible = {candidate.term for candidate in vc.term_candidates(index)}
    return tuple(TermHit(name, frame, '本地 OCR', line.text, line.confidence)
                 for frame in index.frames for line in frame.lines for name, _ in vc._names(line.text) if name in eligible)


def evidence_cards(*sources):
    grouped = defaultdict(dict)
    for hits in sources:
        for hit in hits:
            key = (hit.frame.span.clip_id, hit.frame.time_ms, hit.source)
            known = grouped[normalized(hit.term)].get(key)
            if known is None or (hit.confidence is not None and (known.confidence is None or hit.confidence > known.confidence)):
                grouped[normalized(hit.term)][key] = hit
    cards = []
    for unique in grouped.values():
        hits = tuple(sorted(unique.values(), key=lambda hit: (hit.frame.time_ms, hit.source)))
        count = len({(hit.frame.span.path, hit.frame.span.source_time(hit.frame.time_ms)) for hit in hits})
        cards.append(TermCard(hits[0].term, hits, count))
    return tuple(sorted(cards, key=lambda card: (-card.observations, card.frame.time_ms, card.term)))


def _model_evidence(reply, anchors):
    data = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', reply.strip(), flags=re.I))
    if isinstance(data, dict) and isinstance(data.get('terms'), list):
        data.setdefault('scenes', [])
    suggestions, hints = vc.cloud_results(json.dumps(data, ensure_ascii=False), anchors)
    frames = {f'F{index:02}': frame for index, frame in enumerate(anchors.frames, 1)}
    hits = []
    rows = data.get('terms')
    for row in rows[:50] if isinstance(rows, list) else ():
        if not isinstance(row, dict):
            continue
        name, evidence = row.get('term'), row.get('evidence')
        frame, score = frames.get(str(row.get('frame'))), row.get('confidence')
        if not (frame and isinstance(name, str) and isinstance(evidence, str) and 0 < len(evidence) <= 240 and
                any(term == name for term, _ in vc._names(name)) and normalized(name) in normalized(evidence)):
            continue
        if score is not None and (type(score) not in (int, float) or not 0 <= score <= 1):
            continue
        hits.append(TermHit(name, frame, 'Nex-N2.6', evidence, score))
    return suggestions, hints, hits


def send_analysis(client, anchors, request, stop, progress, authorize=None):
    batch = isinstance(request, nex.SheetBatch)
    entries = request.entries if batch else ((anchors, request),)
    suggestions, hints, hits = {}, {}, []
    completed, note = 0, ''
    try:
        for index, (part, source) in enumerate(entries, 1):
            if stop.is_set():
                raise ScanCancelled()
            if authorize is not None:
                authorize(part)
            progress(f'正在发送 Nex 第 {index}/{len(entries)} 批…')
            prepared = source.load() if batch else source
            if stop.is_set():
                raise ScanCancelled()
            proposals, scenes, names = _model_evidence(client.complete(prepared), part)
            if stop.is_set():
                raise ScanCancelled()
            suggestions.update(((row.cue.id, row.replacement, row.frame.time_ms), row) for row in proposals)
            hints.update(((row.kind, row.summary, row.frame.time_ms), row) for row in scenes)
            hits.extend(names)
            completed += 1
    except (RuntimeError, ValueError, KeyError, OSError) as exc:
        if not completed:
            raise
        note = f'第 {completed+1} 批失败：{exc}；后续未发送，不自动重试。'
    finally:
        if batch:
            request.close()
    return tuple(suggestions.values()), tuple(hints.values()), tuple(hits), f'{completed}/{len(entries)} 批取得结果。{note}'


_RADIUS = 22     # the candy windows' corner
_ENGINES = 2     # the engine list a remembered scan was chosen from (2: RapidOCR PP-OCRv6 / Windows OCR)


class VisualContextDialog(QDialog):
    def __init__(self, page, *, cache=None):
        super().__init__(page)
        from ..recognition.range_recognition import requested_range
        from ..runtime_paths import get_runtime_paths
        from ..timeline.studio_edit_sequence import timeline_duration_ms

        self.page, self.project = page, page.project
        self.cache = Path(cache) if cache is not None else get_runtime_paths().cache_root / 'visual-ocr-v1'
        identity = str(page.project_path or self.project.media.path)
        self.bookmark = self.cache / 'projects' / (hashlib.sha256(identity.encode()).hexdigest()+'.json')
        self.stop = self.job_scope = self.evidence_scope = None
        self.job_kind = ''
        self._fetching = False
        self.index = vc.FrameIndex()
        self.local, self.cloud, self.terms, self.hints = (), (), (), ()
        self.ocr_hits, self.nex_hits = (), ()
        self.setWindowTitle('视觉 OCR 与画面理解')
        self.setObjectName('visualEvidenceDialog')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # 2026-12-08 (user): no Windows title bar; our own round frame, the one the Studio's candy
        # windows wear (``app/candy_chrome``: round badge, round window buttons, radius 22). The
        # title row that was already here is the title bar. The size is the content's; the
        # shadow around it is extra.
        from ..app.rounded_window import SHADOW, RoundedWindow, WindowButtons
        self.setMinimumSize(900 + 2*SHADOW, 560 + 2*SHADOW)
        self.resize(1100 + 2*SHADOW, 720 + 2*SHADOW)
        # 2026-12-03 (user, design A): settings on the left in four folding
        # parts, results in the middle, the evidence and its actions on the
        # right. Every control below keeps its name and behaviour.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.root = QWidget(self)
        self.root.setObjectName('visualEvidenceRoot')
        self.root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(self.root)
        layout = QVBoxLayout(self.root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = header = QFrame()
        header.setObjectName('evidenceHeader')
        head = QHBoxLayout(header)
        head.setContentsMargins(16, 10, 12, 10)
        head.setSpacing(10)
        from ..app.link_download_widgets import icon_label
        from ..app.ui_zoom import set_size
        mark = icon_label('fa5s.film', 13, 'on_accent', 'evidenceMark')
        set_size(mark, fixed_w=28, fixed_h=28)
        head.addWidget(mark)
        title = _plain('画面证据')
        title.setObjectName('evidenceTitle')
        title.setWordWrap(False)
        head.addWidget(title)
        head.addStretch(1)
        self.key_state = _plain()
        self.key_state.setObjectName('evidenceKey')
        self.key_state.setWordWrap(False)
        self.key_setup = QPushButton('配置 MOSS Key…')
        head.addWidget(self.key_state)
        head.addWidget(self.key_setup)
        head.addSpacing(4)
        self.window_buttons = WindowButtons(self)
        for button in (self.window_buttons.maximize_button, self.window_buttons.close_button):
            set_size(button, fixed_w=30, fixed_h=30)
        self.window_buttons.layout().setSpacing(6)
        head.addWidget(self.window_buttons)
        layout.addWidget(header)

        self.duration = max(1, timeline_duration_ms(self.project),
                            max((span.end for span in vc.picture_spans(self.project)), default=0))
        playhead = min(page.timeline.playhead_ms, max(0, self.duration-15000))
        start, end = requested_range(self.project) or (playhead, min(self.duration, playhead+15000))
        self.scope_box = QComboBox()
        self.scope_box.addItems(['局部区间', '整个时间轴'])
        self.start = _seconds(0, self.duration/1000, start/1000)
        self.end = _seconds(0, self.duration/1000, end/1000)
        self._local_bounds = self.start.value(), self.end.value()
        self.step = _seconds(.25, 30, 2)
        self.backend = QComboBox()
        # 2026-12-08 (user): RapidOCR 3.x with PP-OCRv6 is the default, not Windows OCR. Its key
        # stays 'auto'. It is not sent with the app: the first scan offers to download it
        # (_offer_rapidocr); when it cannot be loaded the scan says so and uses Windows OCR.
        for label, key in [('RapidOCR · PP-OCRv6', 'auto'), ('Windows OCR', 'winrt')]:
            self.backend.addItem(label, key)
        self.backend.setToolTip('RapidOCR（PP-OCRv6）中、英、日文都能读，第一次用时下载一次；'
                                'Windows OCR 不用下载，只读 Windows 已安装语言包的文字。')
        self.scan = QPushButton('扫描画面文字')
        self.scan.setObjectName('evidenceScan')
        self.scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.media = QComboBox()
        self.media.addItems(['关键帧拼图', '静音短片'])
        self.media.setToolTip('静音短片遇到长区间时自动改用关键帧拼图。')
        self.deep = QPushButton('Nex 深度看图…')
        self.deep.setObjectName('evidenceNex')
        self.deep.setCursor(Qt.CursorShape.PointingHandCursor)
        self.deep.setToolTip('用 Nex-N2.6 看图提建议：先在本机备图，确认后才发送，可能计费；只提建议，不自动改字幕。'
                             '超过 30 秒按采样间隔去重、自动分批。')
        self.cancel = QPushButton('取消')

        # 2026-12-08 (user, draft A and their notes on it): the settings column is gone. It took
        # a third of the window for words read once. Range, interval, engine and the Nex picture
        # kind are one row of buttons that open only when wanted, what they said is in tooltips,
        # and the list and the frame share the whole width.
        from ..design.soft_widgets import SegmentedControl
        from ..design.themed_icons import install_themed_icon

        def row(label, *widgets):
            line = QHBoxLayout()
            line.setSpacing(8)
            name = _plain(label)
            name.setWordWrap(False)
            name.setFixedWidth(60)
            line.addWidget(name)
            for widget in widgets:
                line.addWidget(widget, 1)
            return line

        def chip(name, tip=''):
            button = QToolButton()
            button.setObjectName(name)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(tip)
            return button

        def popover(button, *parts):
            """Real controls in a menu that ``button`` opens."""
            menu = QMenu(button)
            panel = QWidget()
            panel.setMinimumWidth(250)
            form = QVBoxLayout(panel)
            form.setContentsMargins(12, 10, 12, 10)
            form.setSpacing(8)
            for part in parts:
                (form.addLayout if isinstance(part, QHBoxLayout) else form.addWidget)(part)
            holder = QWidgetAction(menu)
            holder.setDefaultWidget(panel)
            menu.addAction(holder)
            button.setMenu(menu)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            return menu

        self.toolbar = QFrame()
        self.toolbar.setObjectName('evidenceToolbar')
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(12, 10, 12, 10)
        bar.setSpacing(8)
        self.scope_chip = chip('evidenceChip', '扫描哪一段。默认取入点到出点；没有选区就从播放头起 15 秒。')
        popover(self.scope_chip, SegmentedControl(self.scope_box), row('开始', self.start), row('结束', self.end))
        self.step_chip = chip('evidenceChip', '每隔多久取一帧：0.25 – 30 秒，越短越细，也越慢。')
        popover(self.step_chip, row('采样间隔', self.step))
        # 2026-12-09 (user): 框选 ROI 与「跳过底部主字幕带」; the same area is used by the 花字 dialog.
        self.area_chip = chip('evidenceChip', '只读画面的一部分，或跳过底部已经压好的主字幕')
        self.area_label = _plain()
        self.area_open = QPushButton('框选区域与花字…')
        self.area_open.setToolTip('在播放头的画面上框选区域；试跑 1 分钟；生成带位置的花字轨')
        self.area_open.clicked.connect(self._open_onscreen)
        popover(self.area_chip, self.area_label, self.area_open)
        self.engine_chip = chip('evidenceScanMore')
        self.engine_chip.setText('▾')
        popover(self.engine_chip, row('引擎', SegmentedControl(self.backend)))
        self.nex_chip = chip('evidenceNexMore', 'Nex 看关键帧拼图还是静音短片；管理 MOSS Key')
        self.nex_chip.setText('▾')
        self.key_manage = QPushButton('管理 MOSS Key…')
        popover(self.nex_chip, SegmentedControl(self.media), self.key_manage)
        install_themed_icon(self.scan, 'fa5s.search', 'on_accent')
        self.run_card = QFrame()
        self.run_card.setObjectName('evidenceRun')
        run = QHBoxLayout(self.run_card)
        run.setContentsMargins(14, 0, 6, 0)
        run.setSpacing(10)
        self.run_label = _plain()
        self.run_label.setObjectName('evidenceCaption')
        self.run_label.setWordWrap(False)
        busy = QProgressBar()
        busy.setRange(0, 0)
        busy.setTextVisible(False)
        busy.setFixedSize(110, 6)
        for widget in (self.run_label, busy, self.cancel):
            run.addWidget(widget)
        self.query = QLineEdit()
        self.query.setObjectName('evidenceSearch')
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText('搜画面文字、专名、场景')
        self.query.setToolTip('输入画面文字、专名或场景摘要；双击结果跳到时间轴')
        bar.addWidget(self.scope_chip)
        bar.addWidget(self.step_chip)
        bar.addWidget(self.area_chip)
        for first, second in ((self.scan, self.engine_chip), (self.deep, self.nex_chip)):
            pair = QHBoxLayout()
            pair.setSpacing(0)
            pair.addWidget(first)
            pair.addWidget(second)
            bar.addLayout(pair)
            if first is self.scan:
                bar.addWidget(self.run_card)
        bar.addWidget(self.query, 1)
        layout.addWidget(self.toolbar)

        middle = QWidget()
        centre = QVBoxLayout(middle)
        centre.setContentsMargins(0, 0, 0, 0)
        centre.setSpacing(0)
        self.tabs = QTabBar()
        self.tabs.setObjectName('evidenceTabs')
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.pages = QStackedWidget()
        self.lists = []
        self._tab_names = ('画面文字', '字幕建议', '术语候选', '场景与高光')
        for name in self._tab_names:
            entries = QListWidget()
            entries.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            entries.setAlternatingRowColors(True)
            self.tabs.addTab(name)
            self.pages.addWidget(entries)
            self.lists.append(entries)
        for tab in (0, 1):
            self.lists[tab].setItemDelegate((_EvidenceCards if tab == 0 else _EvidenceRows)(tab, self.lists[tab]))
            self.lists[tab].setAlternatingRowColors(False)
            self.lists[tab].setMouseTracking(True)
            self.lists[tab].setSpacing(0 if tab == 0 else 1)
        cards = self.lists[0]
        cards.setFlow(QListView.Flow.LeftToRight)
        cards.setWrapping(True)
        cards.setResizeMode(QListView.ResizeMode.Adjust)
        cards.setMovement(QListView.Movement.Static)
        cards.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        cards.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.lists[2].setIconSize(QSize(96, 54))
        self.lists[2].setSpacing(2)
        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(8, 2, 14, 2)
        tab_row.setSpacing(10)
        self.select_all = QCheckBox('全选')
        self.select_all.clicked.connect(self._select_all)
        self.selected_count = _plain()
        self.selected_count.setObjectName('evidenceHint')
        self.selected_count.setWordWrap(False)
        self.selected_count.setToolTip('可多选；双击跳到时间轴')
        tab_row.addWidget(self.tabs)
        tab_row.addStretch(1)
        tab_row.addWidget(self.select_all)
        tab_row.addWidget(self.selected_count)
        centre.addLayout(tab_row)
        list_box = QVBoxLayout()
        list_box.setContentsMargins(8, 0, 8, 8)
        list_box.addWidget(self.pages)
        centre.addLayout(list_box, 1)

        self.preview_panel = preview = QFrame()
        preview.setObjectName('evidencePanel')
        preview.setMinimumWidth(320)
        details = QVBoxLayout(preview)
        details.setContentsMargins(12, 12, 12, 12)
        details.setSpacing(10)
        self.image = _EvidencePreview()
        self.image.setObjectName('evidenceImage')
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        details.addWidget(self.image)
        # The text takes what is left under the frame: a frame often carries several lines.
        self.detail_card = detail_card = QFrame()
        detail_card.setObjectName('evidenceCard')
        card = QVBoxLayout(detail_card)
        card.setContentsMargins(14, 12, 14, 12)
        card.setSpacing(8)
        self.detail = _plain()
        self.detail.setObjectName('evidenceText')
        self.detail.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        card.addWidget(self.detail, 1)
        self.occurrences = QComboBox()
        self.occurrences.setAccessibleName('选择时间戳与来源')
        self.occurrences.activated.connect(self._preview_occurrence)
        card.addWidget(self.occurrences)
        self.confidence_row = QWidget()
        confidence = QHBoxLayout(self.confidence_row)
        confidence.setContentsMargins(0, 0, 0, 0)
        confidence.setSpacing(8)
        confidence.addWidget(_plain('置信度'))
        self.confidence_bar = QProgressBar()
        self.confidence_bar.setObjectName('evidenceConfidence')
        self.confidence_bar.setRange(0, 100)
        self.confidence_bar.setTextVisible(False)
        self.confidence_bar.setFixedSize(72, 6)
        confidence.addWidget(self.confidence_bar)
        self.confidence_value = _plain()
        confidence.addWidget(self.confidence_value)
        self.detail_meta = _plain()
        self.detail_meta.setObjectName('evidenceHint')
        self.detail_meta.setWordWrap(False)
        foot = QHBoxLayout()
        foot.setSpacing(12)
        foot.addWidget(self.detail_meta, 1)
        foot.addWidget(self.confidence_row)
        card.addLayout(foot)
        details.addWidget(detail_card, 1)
        details.addStretch(0)
        self.adopt = QPushButton('采纳所选改字')
        self.adopt.setProperty('primary', True)
        self.adopt.setToolTip('把所选建议写进字幕，可撤销。自动跳过已锁定、冲突、重复或过期的字幕。在「字幕建议」页可用。')
        self.jump = QPushButton('跳到这一帧')
        self.jump.setToolTip('把工作台的播放头移到这一帧')
        self.capture = QPushButton('送入词库…')
        self.capture.setToolTip('把所选术语送去词库确认。在「术语候选」页可用。')
        acts = QHBoxLayout()
        acts.setSpacing(8)
        for button, icon, role in ((self.adopt, 'fa5s.check', 'on_accent'), (self.jump, 'fa5s.crosshairs', 'secondary'),
                                   (self.capture, 'fa5s.book', 'secondary')):
            button.setObjectName('evidenceAct')
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            install_themed_icon(button, icon, role)
            acts.addWidget(button, 1)
        details.addLayout(acts)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName('evidenceSplitter')
        splitter.addWidget(middle)
        splitter.addWidget(preview)
        splitter.setSizes([548, 552])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, 1)

        status_bar = QFrame()
        status_bar.setObjectName('evidenceStatus')
        status_row = QHBoxLayout(status_bar)
        status_row.setContentsMargins(14, 7, 14, 7)
        status_row.setSpacing(12)
        self.status = _plain('尚未扫描。选择区间后可本地扫字，也可以独立使用 Nex。')
        self.status.setToolTip('查看、搜索或选中候选都不会修改字幕')
        status_row.addWidget(self.status, 1)
        layout.addWidget(status_bar)
        for control in (self.scope_box, self.backend):
            control.currentIndexChanged.connect(self._update_chips)
        for control in (self.start, self.end, self.step):
            control.valueChanged.connect(self._update_chips)
        self.key_manage.clicked.connect(self._configure_key)
        for entries in self.lists:
            entries.itemSelectionChanged.connect(self._preview)
            entries.itemDoubleClicked.connect(self._jump)
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)
        self.tabs.currentChanged.connect(self._refresh)
        self.query.textChanged.connect(self._refresh)
        self.scope_box.currentIndexChanged.connect(self._scope_changed)
        self.scan.clicked.connect(self._scan)
        self.deep.clicked.connect(self._prepare)
        self.key_setup.clicked.connect(self._configure_key)
        self.cancel.clicked.connect(self._cancel)
        self.jump.clicked.connect(self._jump)
        self.adopt.clicked.connect(self._adopt)
        self.capture.clicked.connect(self._capture)
        self._signals = _JobSignals()
        self._signals.progress.connect(self._progress)
        self._signals.done.connect(self._done)
        self._signals.authorize.connect(self._authorize_batch)
        apply_secondary_surface_theme(self)
        # The title row moves the window and maximizes on a double click; the edges resize.
        self.chrome = RoundedWindow(self, self.root, title_areas=[header], buttons=self.window_buttons,
                                    radius=_RADIUS)
        for button in self.findChildren(QPushButton):   # Enter in the search box must not press one
            button.setAutoDefault(False)
            button.setDefault(False)
        self._controls()
        self._refresh()
        self._restore()

    def showEvent(self, event):
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
        if getattr(self, '_evidence_theme', None) != theme.key:
            self._evidence_theme = theme.key
            self.root.setStyleSheet(_evidence_qss(theme))
        super().showEvent(event)
        self._refresh_key()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cap = max(160, round(self.height() * .5))
        if cap != self.image.cap:
            self.image.cap = cap
            self.image.updateGeometry()

    def _update_chips(self, *_):
        start, end = self._bounds()
        self.scope_chip.setText(('整个时间轴' if self.scope_box.currentIndex() else
                                 f'局部  {_brief(start)} – {_brief(end)}') + '  ▾')
        self.step_chip.setText(f'每 {self.step.value():g} 秒  ▾')
        from .onscreen_text_ui import area_for, area_text
        region, skip = area_for(self.page)
        self.area_chip.setText(('整个画面' if region is None else '框选区域') + ('  · 跳过字幕带' if skip else '') + '  ▾')
        self.area_label.setText(area_text(region, skip))
        engine = self.backend.currentText()
        self.scan.setToolTip(f'在本机抽帧识字，不联网。引擎：{engine}')
        self.engine_chip.setToolTip(f'识字引擎：{engine}。RapidOCR（PP-OCRv6）中、英、日文都能读，第一次用时下载一次；'
                                    'Windows OCR 不用下载，只读 Windows 已安装语言包的文字。')

    def _open_onscreen(self):
        from .onscreen_text_ui import open_onscreen_text
        dialog = open_onscreen_text(self.page)
        if dialog is not None:
            dialog.finished.connect(self._update_chips)
            dialog.destroyed.connect(self._update_chips)

    def _select_all(self, checked):
        entries = self.lists[self.tabs.currentIndex()]
        if checked:
            entries.selectAll()
        else:
            entries.clearSelection()

    def _refresh_key(self):
        ready, text = nex_readiness()
        self.key_state.setText('Nex 已就绪' if ready else 'Nex 未配置 Key')
        self.key_state.setToolTip('Nex-N2.6  ·  '+text)
        self.key_setup.setVisible(not ready)   # once set it is managed from the Nex button's ▾
        if self.key_state.property('ready') != ready:
            self.key_state.setProperty('ready', ready)
            self.key_state.style().unpolish(self.key_state)
            self.key_state.style().polish(self.key_state)
        return ready

    def _configure_key(self):
        open_moss_setup(self)
        self._refresh_key()

    def _bounds(self):
        if self.scope_box.currentIndex():
            return 0, self.duration
        return round(self.start.value()*1000), round(self.end.value()*1000)

    def _scope_changed(self, whole):
        if whole:
            self._local_bounds = self.start.value(), self.end.value()
            start, end = 0, self.duration/1000
        else:
            start, end = self._local_bounds
        self.start.setValue(start)
        self.end.setValue(end)
        self._controls()

    def _selected_scope(self):
        if self.page.project is not self.project:
            raise ValueError('工程已切换，请从当前工程重新打开画面证据。')
        start, end = self._bounds()
        if start >= end:
            raise ValueError('结束时间必须晚于开始时间。')
        scope = _Scope.read(self.project, start, end)
        if not scope.spans:
            raise ValueError('区间没有可读取的视频画面（空隙、过渡或离线素材不作为证据）。')
        return scope

    def _valid(self, scope):
        return bool(scope and self.page.project is self.project and
                    scope == _Scope.read(self.project, scope.start, scope.end))

    def _controls(self):
        idle = self.stop is None
        for widget in (self.scope_box, self.step, self.backend, self.scan, self.media, self.deep,
                       self.scope_chip, self.step_chip, self.engine_chip, self.nex_chip):
            widget.setEnabled(idle)
        for widget in (self.scan, self.engine_chip):   # the running job takes the scan button's place
            widget.setVisible(idle)
        self._update_chips()
        for widget in (self.start, self.end):
            widget.setEnabled(idle and self.scope_box.currentIndex() == 0)
        self.cancel.setEnabled(not idle)
        self.run_card.setVisible(not idle)
        if not idle:
            fetching = self.job_kind == 'scan' and self._fetching
            self.run_label.setText('正在下载 RapidOCR，完成后接着扫描' if fetching else
                                   {'scan': '正在本地扫描画面文字', 'restore': '正在读取上次本地索引',
                                    'prepare': '正在本机准备 Nex 关键帧', 'send': '正在等候 Nex 返回'}.get(self.job_kind, '正在处理'))
            self.run_card.setToolTip('已发出的云请求不能撤回；取消会停止后续批次，返回值将丢弃。' if self.job_kind == 'send'
                                     else 'RapidOCR 只下载一次；取消后已下载的部分会保留，下次接着下。' if fetching
                                     else '取消不会写入字幕，也不会发布不完整的索引。')

    def _restore(self):
        try:
            spec = json.loads(self.bookmark.read_text(encoding='utf8'))
            start, end, step = spec['start'], spec['end'], spec['step']
            # Engines chosen before 2026-12-08 do not carry over: the default is RapidOCR now.
            backend = self.backend.findData(spec['backend'] if spec.get('engines') == _ENGINES else 'auto')
            if not (0 <= start < end <= self.duration and .25 <= step <= 30 and backend >= 0):
                return
            if spec['full'] and end == self.duration:
                self.scope_box.setCurrentIndex(1)
            else:
                self.start.setValue(start/1000)
                self.end.setValue(end/1000)
            self.backend.setCurrentIndex(backend)
            self.step.setValue(step)
            self._scan(cache_only=True)
        except (OSError, TypeError, ValueError, KeyError):
            return

    def _remember(self, scope):
        data = dict(start=scope.start, end=scope.end, full=bool(self.scope_box.currentIndex()),
                    step=self.step.value(), backend=self.backend.currentData(), engines=_ENGINES)
        partial = self.bookmark.with_suffix('.'+uuid4().hex+'.tmp')
        try:
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(data), encoding='utf8')
            partial.replace(self.bookmark)
        finally:
            partial.unlink(missing_ok=True)

    def _begin(self, kind, scope, task):
        self.job_kind, self.job_scope, self.stop = kind, scope, Event()
        self._controls()
        self._preview()
        QThreadPool.globalInstance().start(_Job(task, self._signals, self.stop))

    def _cancel(self):
        if self.stop is not None:
            self.stop.set()
            self.status.setText('正在取消；已发出的云请求不能撤回，返回值将丢弃。' if self.job_kind == 'send'
                                else '正在取消，不会写入字幕或发布不完整的索引。')

    def _offer_rapidocr(self):
        """RapidOCR is downloaded on first use (user, 2026-12-08), on the user's word.

        True: download it, then scan. False: scan with what the engine box now says. None: do nothing.
        """
        from ..recognition import visual_ocr_runtime as runtime
        if runtime.status() != 'missing':
            return False  # ready; or this build cannot download it and the scan uses Windows OCR
        from ..app.candy_message import CandyChoice, ask_candy
        size = runtime.size_text(runtime.download_bytes())
        answer = ask_candy(
            self, title='画面证据', heading='第一次用本地扫字，要先下载 RapidOCR 识别组件',
            detail=f'约 {size}，只下载一次，之后离线可用。不想下载可以先用 Windows 自带的 OCR，'
                   '它只读 Windows 已安装语言包的文字。',
            icon='fa5s.download', default='download',
            choices=[CandyChoice('download', '下载并扫描', f'约 {size}', 'save', 'fa5s.download'),
                     CandyChoice('winrt', '先用 Windows OCR', '这次不下载', 'back', 'fa5s.font')])
        if answer == 'download':
            return True
        if answer == 'winrt':
            self.backend.setCurrentIndex(self.backend.findData('winrt'))
            return False
        return None

    def _scan(self, checked=False, *, cache_only=False):
        if self.stop is not None:
            return
        try:
            scope = self._selected_scope()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        fetch = False
        if not cache_only and self.backend.currentData() == 'auto':
            fetch = self._offer_rapidocr()
            if fetch is None:
                return
        cues, cache = vc.snapshots(self.project), self.cache
        step, choice = round(self.step.value()*1000), self.backend.currentData()
        from .onscreen_text_ui import area_for
        region, skip = area_for(self.page)
        area = dict(region=region, skip_bottom=skip) if region is not None or skip else {}

        def scan(stop, progress):
            if fetch:
                from ..recognition import visual_ocr_runtime as runtime
                try:
                    runtime.install(lambda text, _fraction: progress(text), stop.is_set)
                except runtime.InstallCancelled:
                    raise ScanCancelled() from None
                progress('RapidOCR 已准备好，开始扫描')
            result = vc.scan_region(scope.spans, cache, step, choice, stop, progress, cache_only=cache_only, **area)
            if result is None or stop.is_set():
                return None
            index, note = result
            return index, vc.local_suggestions(index, cues), local_term_hits(index), note

        self._fetching = fetch
        self.status.setText('正在读取上次本地索引…' if cache_only else
                            '正在准备下载 RapidOCR 识别组件…' if fetch else '正在本地抽帧和识字…')
        self._begin('restore' if cache_only else 'scan', scope, scan)

    def _prepare(self):
        if self.stop is not None:
            return
        try:
            scope = self._selected_scope()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        cues, cache, video = vc.snapshots(self.project), self.cache, bool(self.media.currentIndex())
        if scope.end-scope.start > nex.MAX_CLIP_MS and not self._refresh_key():
            self.status.setText('未发送，也未开始整片抽帧。请先点击上方「配置 MOSS Key…」，或使用本地 OCR。')
            self.key_setup.setFocus()
            return
        step = round(self.step.value()*1000)
        self.status.setText('正在本机准备关键帧；长区间自动去重分批，尚未联网。')
        self._begin('prepare', scope, lambda stop, progress: prepare_analysis(scope, cues, cache, video, step, stop, progress))

    def _consent(self, scope, anchors, request, endpoint):
        if not self._refresh_key():
            self.status.setText('未发送；请点击上方「配置 MOSS Key…」，配置后重新分析。')
            self.key_setup.setFocus()
            return False
        box = QMessageBox(self)
        box.setWindowTitle('确认发送给 Nex-N2.6')
        box.setTextFormat(Qt.TextFormat.PlainText)
        mode = '静音视频' if request.mode == 'video' else '带时间戳的关键帧拼图'
        sizes = ([stored.size for _, stored in request.entries] if isinstance(request, nex.SheetBatch)
                 else [len(request.body)])
        files = '、'.join(dict.fromkeys(Path(span.path).name for span in scope.spans))
        box.setText(f'{clock(scope.start)} – {clock(scope.end)}  ·  {files}\n'
                    f'{mode}，{len(anchors.frames)} 个证据锚点，{len(anchors.cues)} 条原字幕，'
                    f'分 {len(sizes)} 个请求，共 {sum(sizes):,} 字节，最大单批 {max(sizes):,} 字节（上限 10 MiB）。\n'
                    f'目的地：{endpoint}/chat/completions\n'
                    '发送的是剪辑所用的原始画面，不含音轨、遮挡、裁切或特效。可能看见成片中已隐藏的内容。'
                    '此操作可能计费，每批只发送一次；取消会停止后续批次，不会自动改稿。')
        box.setDetailedText('\n'.join([f'画面 {clock(frame.time_ms)}' for frame in anchors.frames]+
                                      [f'{clock(cue.start_ms)}  {cue.text}' for cue in anchors.cues]))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Yes).setText(f'确认发送 {len(sizes)} 批')
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _dispatch(self, scope, anchors, request):
        from ..providers.ai_providers import nex_visual_base, nex_visual_client
        batch = isinstance(request, nex.SheetBatch)
        try:
            endpoint = nex_visual_base(_settings())
            self.status.setText('未发送；没有产生云端用量。')
            if not self._consent(scope, anchors, request, endpoint):
                if batch:
                    request.close()
                return
            settings = {'models': dict((_settings() or {}).get('models') or {})}
            if not self._same_inputs(scope, anchors, endpoint, settings):
                raise ValueError('工程、字幕或目的地已变化；未发送，请重新准备。')
        except (OSError, ValueError) as exc:
            if batch:
                request.close()
            self.status.setText(str(exc))
            return

        def send(stop, progress):
            def authorize(part):
                ack, errors = Event(), []
                self._signals.authorize.emit(stop, part, (ack, errors, endpoint))
                while not ack.wait(.05):
                    if stop.is_set():
                        raise ScanCancelled()
                if errors:
                    raise ValueError(errors[0])
            try:
                client = nex_visual_client(settings)
            except BaseException:
                if batch:
                    request.close()
                raise
            return send_analysis(client, anchors, request, stop, progress, authorize if batch else None)

        self.status.setText('正在等候 Nex 返回证据…')
        self._begin('send', scope, send)

    def _same_inputs(self, scope, anchors, endpoint, settings):
        from ..providers.ai_providers import nex_visual_base
        if not self._valid(scope) or nex_visual_base(settings) != endpoint:
            return False
        current = {cue.id: cue for cue in vc.snapshots(self.project)}
        return all(current.get(cue.id) == cue for cue in anchors.cues)

    @Slot(object, object, object)
    def _authorize_batch(self, token, anchors, reply):
        ack, errors, endpoint = reply
        try:
            if token is not self.stop or token.is_set() or not self._same_inputs(self.job_scope, anchors, endpoint, _settings()):
                errors.append('工程、字幕或目的地已变化；已停止发送。')
        except (OSError, ValueError, RuntimeError):
            errors.append('无法复核工程或目的地；已停止发送。')
        finally:
            ack.set()

    @Slot(object, str)
    def _progress(self, token, message):
        if token is self.stop and not token.is_set():
            self.status.setText(message)

    @Slot(object, object, str)
    def _done(self, token, value, error):
        staged = (value[1] if isinstance(value, tuple) and len(value) == 2 and
                  isinstance(value[1], nex.SheetBatch) else None)
        if token is not self.stop:
            if staged:
                staged.close()
            return
        kind, scope = self.job_kind, self.job_scope
        self.stop = None
        self._controls()
        self._preview()
        if token.is_set():
            if staged:
                staged.close()
            self.status.setText('已取消。原字幕未改动。')
            return
        if error:
            self.status.setText('未取得新结果：'+error)
            return
        if not self._valid(scope):
            if staged:
                staged.close()
            self.status.setText('工程、剪辑或源文件已变化，已丢弃过期结果。')
            return
        if kind == 'prepare':
            self._dispatch(scope, *value)
            return
        if value is None:
            self.status.setText('没有此区间的有效缓存。可以重新本地扫描。')
            return
        if scope != self.evidence_scope:
            self.index = vc.FrameIndex()
            self.local, self.terms, self.cloud, self.hints = (), (), (), ()
            self.ocr_hits, self.nex_hits = (), ()
        self.evidence_scope = scope
        if kind in ('scan', 'restore'):
            self.index, self.local, self.ocr_hits, note = value
            if kind == 'scan':
                try:
                    self._remember(scope)
                except OSError:
                    note += '；上次区间未能保存。'
            self.status.setText(note)
        else:
            self.cloud, self.hints, self.nex_hits, note = value
            self.tabs.setCurrentIndex(1 if self.cloud else 2 if self.nex_hits else 3)
            self.status.setText(f'Nex：{note} {len(self.cloud)} 条改字建议、{len(self.hints)} 条场景提示、'
                                f'{len({normalized(hit.term) for hit in self.nex_hits})} 个专名。未改动字幕。')
        self.terms = evidence_cards(self.ocr_hits, self.nex_hits)
        self._refresh()

    def _items(self, tab, query):
        if tab == 0:
            for frame in self.index.search(query):
                yield frame, frame.text or '（未识别到文字）'
        elif tab == 1:
            for row in (*self.local, *self.cloud):
                excerpt = f'{row.original} → {row.replacement}'
                if query in normalized(excerpt+' '+row.evidence_text):
                    yield row, excerpt
        elif tab == 2:
            for row in self.terms:
                if query in normalized(row.term):
                    sources = ' / '.join(dict.fromkeys(hit.source for hit in row.hits))
                    scores = [hit.confidence for hit in row.hits if hit.confidence is not None]
                    confidence = f'最高置信度 {max(scores):.0%}' if scores else '置信度未提供'
                    yield row, f'{row.term}   ·   {row.observations} 次（不同画面）\n{sources}  ·  {confidence}'
        else:
            for row in self.hints:
                if query in normalized(row.summary+row.kind):
                    yield row, f'{row.kind}  ·  {row.summary}'

    def _refresh(self, *_):
        counts = (len(self.index.frames), len(self.local)+len(self.cloud), len(self.terms), len(self.hints))
        for number, (name, count) in enumerate(zip(self._tab_names, counts)):
            self.tabs.setTabText(number, f'{name}  {count}' if count else name)
        tab = self.tabs.currentIndex()
        entries = self.lists[tab]
        entries.blockSignals(True)
        try:
            entries.clear()
            for number, (row, text) in enumerate(self._items(tab, normalized(self.query.text()))):
                if number == 300:
                    tail = QListWidgetItem('仅显示前 300 条匹配；请细化搜索。', entries)
                    tail.setFlags(Qt.ItemFlag.NoItemFlags)
                    break
                frame = row if tab == 0 else row.frame
                item = QListWidgetItem((f'{text}\n{clock(frame.time_ms)}' if tab == 2 else
                                        f'{clock(frame.time_ms)}   {text}'), entries)
                if tab == 2:
                    reader = QImageReader(frame.thumbnail)
                    size = reader.size()
                    if size.isValid():
                        reader.setScaledSize(size.scaled(96, 54, Qt.AspectRatioMode.KeepAspectRatio))
                        item.setIcon(QIcon(QPixmap.fromImage(reader.read())))
                if tab == 0:
                    item.setToolTip(text)
                item.setData(Qt.ItemDataRole.UserRole, row)
        finally:
            entries.blockSignals(False)
        self._preview()

    def _selection(self):
        entries = self.lists[self.tabs.currentIndex()]
        return [item.data(Qt.ItemDataRole.UserRole) for item in entries.selectedItems()]

    def _preview(self):
        tab, selected = self.tabs.currentIndex(), self._selection()
        self.jump.setEnabled(bool(selected))
        self.adopt.setEnabled(bool(selected) and tab == 1 and self.stop is None)
        self.capture.setEnabled(bool(selected) and tab == 2 and self.stop is None)
        self.image.clear()
        self.occurrences.clear()
        self.occurrences.setVisible(bool(selected) and tab == 2)
        entries = self.lists[tab]
        total = sum(1 for number in range(entries.count()) if entries.item(number).flags() & Qt.ItemFlag.ItemIsSelectable)
        self.selected_count.setText(f'已选 {len(selected)} / {total}' if total else '没有结果')
        self.select_all.setEnabled(bool(total))
        self.select_all.blockSignals(True)
        self.select_all.setChecked(bool(total) and len(selected) == total)
        self.select_all.blockSignals(False)
        self.detail_card.setVisible(bool(selected))
        if not selected:
            self.image.setText('选择一条结果，查看原始画面')
            self.detail.setText('')
            self.detail_meta.setText('')
            return
        row = selected[0]
        if tab == 2:
            for hit in row.hits:
                self.occurrences.addItem(f'{clock(hit.frame.time_ms)}  ·  {hit.source}')
        self._preview_occurrence(0)

    def _preview_occurrence(self, index):
        tab, selected = self.tabs.currentIndex(), self._selection()
        if not selected:
            return
        row = selected[0]
        hit = row.hits[index] if tab == 2 and 0 <= index < len(row.hits) else None
        frame = row if tab == 0 else row.frame
        if hit:
            frame = hit.frame
        picture = QPixmap(frame.thumbnail)
        if picture.isNull():
            self.image.clear()
            self.image.setText('缩略图已失效，请重新扫描')
        else:
            self.image.show_picture(picture)
        meta = f'{Path(frame.span.path).name}  ·  {clock(frame.time_ms)}'
        score = row.confidence if tab == 1 else hit.confidence if hit else None
        if tab == 1:
            text = f'原文：{row.original}\n建议：{row.replacement}\n画面：{row.evidence_text}'
            meta += '  ·  ' + SOURCE_LABELS.get(row.source, row.source)
        elif hit:
            text = hit.text
            meta += f'  ·  {hit.source}' + ('' if hit.confidence is not None else '  ·  置信度未提供')
        elif tab == 3:
            text = row.summary[:300]
        else:
            # One recognised line per row: a frame's HUD, caption and menu are separate things.
            text = '\n'.join(line.text for line in frame.lines)[:300] or '（未识别到文字）'
            scores = [line.confidence for line in frame.lines if line.confidence is not None]
            score = min(scores) if scores else None
        self.detail.setText(text)
        self.detail_meta.setText(meta)
        if score is not None:
            self.confidence_bar.setValue(round(score * 100))
            self.confidence_value.setText(f'{score:.0%}')

    def _evidence_current(self):
        if self._valid(self.evidence_scope):
            return True
        self.status.setText('证据已过期；请在当前工程重新扫描。')
        return False

    def _jump(self, *_):
        selected = self._selection()
        if selected and self._evidence_current():
            row = selected[0]
            tab = self.tabs.currentIndex()
            frame = (row if tab == 0 else row.hits[max(0, self.occurrences.currentIndex())].frame
                     if tab == 2 else row.frame)
            self.page._seek(frame.time_ms/1000)

    def _adopt(self):
        rows = self._selection()
        if self.tabs.currentIndex() != 1 or not rows or not self._evidence_current():
            return
        count = adopt_selected(self.page, self.project, rows)
        self.status.setText(f'已采纳 {count} 条，跳过 {len(rows)-count} 条（过期、锁定、冲突或重复）；可在工作台撤销。')

    def _capture(self):
        rows = self._selection()
        if self.tabs.currentIndex() == 2 and rows and self._evidence_current():
            self.status.setText(confirm_terms(self, self.project, rows))

    def done(self, result):
        if self.stop is not None:
            self.stop.set()
            self.stop = None
        if getattr(self.page, '_visual_context_panel', None) is self:
            self.page._visual_context_panel = None
        super().done(result)


def open_visual_panel(page, mode='ocr'):
    panel = getattr(page, '_visual_context_panel', None)
    if panel is not None and panel.project is not page.project:
        panel.close()
        panel = None
    if page.project is None:
        return None
    if panel is None:
        panel = page._visual_context_panel = VisualContextDialog(page)
    panel.tabs.setCurrentIndex(1 if mode == 'nex' else 0)
    panel.show()
    panel.raise_()
    panel.activateWindow()
    (panel.query if mode == 'search' else panel.deep if mode == 'nex' else panel.scan).setFocus()
    return panel
