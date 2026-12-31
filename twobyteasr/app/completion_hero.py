"""The top of the completion page: the film with its name and numbers, 兔白 beside it.

2026-12-24 (user: the title under 「部分完成」 is ugly — the default font, too small —
and the picture is so empty; 「交给兔白」 is hard to use). The film's own name is the
headline now, in the title face, without the recorder's date stamp and 「- 复制」; a
frame of the film stands beside it; the outcome is one line above it. 兔白 has a card
of her own over the last column of the four action cards.
"""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QImage, QPainter, QPainterPath, QTextLayout, QTextOption
from PySide6.QtWidgets import QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..design.theme_manager import theme_key
from ..design.typography import TITLE_FONT_FAMILIES, weighted_font
from ..design.ui_theme import theme_definition
from ..i18n import bind_text, tr
from .completion_widgets import (COMPLETION_RADIUS_CARD, COMPLETION_RADIUS_SMALL, COMPLETION_SECONDARY_HORIZONTAL_GAP,
                                 CompletionDiagnosisHint, CompletionTaskSelector, CompletionTitle)
from .ui_zoom import px as _zpx

SIDE_BY_SIDE = 1180          # from this width 兔白 stands over the last of the four columns
STILL_WIDTH, STILL_HEIGHT = 232, 132

_STAMP = re.compile(r'(?<!\d)(20\d\d)[-_./年 ]?(0[1-9]|1[0-2])[-_./月 ]?(0[1-9]|[12]\d|3[01])日?'
                    r'(?:[ T_\-]{1,3}([01]\d|2[0-3])[-_:.时]?([0-5]\d)(?:[-_:.分]?([0-5]\d))?(?:[-_.]\d{3})?秒?)?(?!\d)')
_COPY = re.compile(r'(?:\s*[-_]?\s*(?:复制|副本|複製|複本|コピー|[Cc]opy)(?:\s*[(（]\d+[)）])?|\s*[(（]\d+[)）])\s*$')
_EDGE = ' \t-_—–·.,，'


def film_title(filename):
    """(name to show, [small facts]) of a media file name.

    Recorders write 「2026-12-14 16-56-06 名字」 or 「录制-主播-日期-时间-标题」; the date, the
    streamer and the format become facts. A name with nothing else in it stays as it is."""
    path = Path(str(filename or ''))
    kind = path.suffix.lstrip('.').upper()
    stem = path.stem if kind and len(kind) <= 5 and kind.isalnum() else path.name
    text, copied = stem, False
    while _COPY.search(text) and _COPY.sub('', text).strip(_EDGE):
        text, copied = _COPY.sub('', text), True
    facts, stamp = [], _STAMP.search(text)
    if stamp:
        before, after = text[:stamp.start()].strip(_EDGE), text[stamp.end():].strip(_EDGE)
        year, month, day, hour, minute, _second = stamp.groups()
        when = f'{year}-{month}-{day}' + (f' {hour}:{minute}' if hour and minute else '')
        who = re.sub(r'^(?:录制|錄製|录播|[Rr]ecord(?:ing)?)[\s\-_]*', '', before).strip(_EDGE)
        name = after if re.search(r'[^\W\d_]', after) else ''
        if name or who:
            text = name or who
            if name and who:
                facts.append(who)
            facts.append(when)
    if stem == text:
        text = stem.strip() or stem
    if kind and stem != path.name:
        facts.append(kind)
    if copied:
        facts.append(tr('副本'))
    return text.strip() or stem, facts


def _title_font(base, size):
    font = QFont(base)
    font.setFamilies(list(TITLE_FONT_FAMILIES))
    font.setPixelSize(_zpx(size))
    weighted_font(font, QFont.Weight.ExtraBold)
    return font


class FilmHeadline(QLabel):
    """The film's name, large, on at most two lines; the full file name is its tooltip."""

    SIZES = (34, 28, 24)
    LINES = 2

    def __init__(self, parent=None):
        super().__init__('', parent)
        self.setObjectName('resultSummaryFile')
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.facts = []
        self._full_name = ''
        self._shape = None

    def set_full_name(self, name):
        self._full_name = str(name or '')
        shown, self.facts = film_title(self._full_name)
        self.setToolTip(self._full_name)
        self.setAccessibleName(self._full_name)
        self.setText(shown)

    def setText(self, text):  # noqa: N802 - Qt override
        self._shape = None
        super().setText(text)
        self.updateGeometry()

    def clear(self):
        self._full_name, self.facts = '', []
        self.setToolTip('')
        self.setText('')

    def _lines(self, font, width):
        layout = QTextLayout(self.text(), font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        rows = []
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1, width))
            rows.append((line.textStart(), line.textLength()))
        layout.endLayout()
        return rows

    def shape_for(self, width):
        """(font, [lines], line height): the largest size whose name fits on two lines."""
        key = (width, self.text(), _zpx(100))
        if self._shape is None or self._shape[0] != key:
            for size in self.SIZES:
                font = _title_font(self.font(), size)
                rows = self._lines(font, width)
                if len(rows) <= self.LINES:
                    break
            text, lines = self.text(), []
            for index, (start, length) in enumerate(rows[:self.LINES]):
                last = index == self.LINES - 1 and len(rows) > self.LINES
                lines.append(QFontMetrics(font).elidedText(text[start:], Qt.TextElideMode.ElideRight, width) if last
                             else text[start:start + length].strip())
            self._shape = key, (font, lines, round(QFontMetricsF(font).height() * 1.04))
        return self._shape[1]

    def fits_large(self, width):
        """Whether the whole name goes on two lines without the smallest size."""
        return len(self._lines(_title_font(self.font(), self.SIZES[1]), width)) <= self.LINES

    def hasHeightForWidth(self):  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width):  # noqa: N802 - Qt override
        _font, lines, step = self.shape_for(max(1, width))
        return step * max(1, len(lines)) + 2

    def sizeHint(self):  # noqa: N802 - Qt override
        width = QFontMetrics(_title_font(self.font(), self.SIZES[0])).horizontalAdvance(self.text()) + 4
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return QSize(0, self.shape_for(1 << 15)[2] + 2)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        font, lines, step = self.shape_for(max(1, self.width()))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setFont(font)
        painter.setPen(QColor(theme_definition(theme_key()).text))
        ascent = QFontMetricsF(font).ascent()
        top = (self.height() - step * len(lines)) / 2
        for index, line in enumerate(lines):
            painter.drawText(QPointF(0, top + step * index + ascent), line)
        painter.end()


class FilmStill(QWidget):
    """A frame of the film. Hidden for sound recordings and until the frame is there."""

    loaded = Signal(str, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('resultFilmStill')
        self.setFixedSize(STILL_WIDTH, STILL_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.image = QImage()
        self._path = ''
        self.room = True          # the page is wide enough for it
        self.loaded.connect(self._show)
        self.hide()

    def set_project(self, path, project):
        """The still of this project: the cover recognition saved, else one frame taken now."""
        path = str(path or '') if project is not None else ''
        if path == self._path:
            return
        self._path, self.image = path, QImage()
        self._apply()
        if not path:
            return
        from types import SimpleNamespace
        from ..projects.project_cover import COVER_QUEUE, media_has_no_picture, write_project_cover
        if media_has_no_picture(project, Path(project.media.path)):
            return
        source = SimpleNamespace(media=project.media, media_pool=list(project.media_pool or ()))
        signal = self.loaded

        def done(_key, _cover):
            from .recent_project_checks import read_project_cover
            try:
                signal.emit(path, read_project_cover(path)[1])
            except RuntimeError:
                pass                     # the window was closed
        COVER_QUEUE.submit('completion:' + path, lambda: str(write_project_cover(path, source) or ''), done)

    @Slot(str, QImage)
    def _show(self, path, image):
        if path == self._path:
            self.image = image
            self._apply()

    def set_room(self, room):
        self.room = bool(room)
        self._apply()

    def _apply(self):
        self.setVisible(self.room and not self.image.isNull())
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if self.image.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()), 14, 14)
        painter.setClipPath(shape)
        factor = max(self.width() / self.image.width(), self.height() / self.image.height())
        w, h = self.image.width() * factor, self.image.height() * factor
        painter.drawImage(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), self.image)
        painter.end()


class SummaryCard(QFrame):
    """Still, name and numbers in one card; the numbers move below the name when it gets narrow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('resultSummaryCard')
        self.setProperty('completionRadius', COMPLETION_RADIUS_CARD)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(20, 18, 22, 18)
        self.grid.setHorizontalSpacing(20)
        self.grid.setVerticalSpacing(14)
        self.grid.setColumnStretch(1, 1)
        self.still = self.copy = self.stats = self.name = None
        self._below = None

    def place(self, still, copy, stats, name):
        self.still, self.copy, self.stats, self.name = still, copy, stats, name
        self.grid.addWidget(still, 0, 0, Qt.AlignmentFlag.AlignVCenter)
        # No alignment here: an aligned item gets its size hint, one line, and a name of two was cut.
        copy.insertStretch(0, 1)
        copy.addStretch(1)
        self.grid.addLayout(copy, 0, 1)
        self._arrange()

    def _arrange(self):
        if self.stats is None:
            return
        width = self.width()
        below = width < 640
        margins, gap = self.grid.contentsMargins(), self.grid.horizontalSpacing()
        numbers = 0 if self.stats.isHidden() else self.stats.sizeHint().width() + gap
        words = width - margins.left() - margins.right() - numbers - STILL_WIDTH - gap
        # The picture gives way before the name has to be set small.
        self.still.set_room(not below and words >= 260 and self.name.fits_large(words))
        if below != self._below:
            self._below = below
            self.grid.removeWidget(self.stats)
            if below:
                self.grid.addWidget(self.stats, 1, 1, 1, 2, Qt.AlignmentFlag.AlignLeft)      # under the name
            else:
                self.grid.addWidget(self.stats, 0, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self.stats is not None:
            self._arrange()          # another film's name or numbers
        return result

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        # The page must be able to narrow it before resizeEvent moves the numbers.
        return QSize(0, super().minimumSizeHint().height())


class CompletionTop(QWidget):
    """The film's card and 兔白's: side by side on a wide page, one above the other on a narrow one."""

    def __init__(self, card, bunny, parent=None):
        super().__init__(parent)
        self.setProperty('uiZoomOwnSize', True)
        self.card, self.bunny = card, bunny
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(COMPLETION_SECONDARY_HORIZONTAL_GAP)
        self.box.addWidget(card, 1)
        self.box.addWidget(bunny)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._arrange()

    @property
    def beside(self):
        return self.box.direction() == QBoxLayout.Direction.LeftToRight

    def _arrange(self):
        gap = COMPLETION_SECONDARY_HORIZONTAL_GAP
        beside = self.width() >= SIDE_BY_SIDE
        self.box.setDirection(QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom)
        self.box.setSpacing(gap if beside else 12)
        self.bunny.set_upright(beside)
        if beside:
            # Exactly over the fourth action card.
            self.bunny.setFixedWidth((self.width() - 3 * gap) // 4)
        else:
            self.bunny.setMinimumWidth(0)
            self.bunny.setMaximumWidth(16777215)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return QSize(0, super().minimumSizeHint().height())


def _note(window, name, object_name='', *, selectable=False):
    label = QLabel('')
    label.setWordWrap(True)
    if object_name:
        label.setObjectName(object_name)
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    setattr(window, name, label)
    return label


def _stats(window):
    host = window.result_stats = QWidget()
    host.setObjectName('resultStats')
    row = QHBoxLayout(host)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    window.result_stat_values, window.result_stat_captions, window.result_stat_tiles = {}, {}, {}
    # 2026-11-12 (user, design A): each number is a small tile; the media
    # length joins them when the report records it.
    for key, caption in (('count', '条字幕'), ('elapsed', '用时'), ('audio', '音频时长')):
        tile = QFrame()
        tile.setObjectName('resultStatTile')
        block = QVBoxLayout(tile)
        block.setContentsMargins(20, 14, 20, 14)
        block.setSpacing(2)
        value = QLabel('—')
        value.setObjectName('resultStatValue')
        value.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        label = QLabel(caption)
        label.setObjectName('resultStatCaption')
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        block.addWidget(value)
        block.addWidget(label)
        row.addWidget(tile)
        window.result_stat_values[key] = value
        window.result_stat_captions[key] = label
        window.result_stat_tiles[key] = tile
    window.result_stat_tiles['audio'].hide()
    host.hide()
    return host


def build_top(window):
    """Build the top of the page; its parts are attributes of the window, as the page fills them."""
    from .completion_ai_repair_ui import RepairCard, RepairController
    card = window.result_summary_card = SummaryCard()
    copy = QVBoxLayout()
    copy.setSpacing(4)
    status = QHBoxLayout()
    status.setSpacing(10)
    window.result_icon = QLabel()
    window.result_icon.setFixedSize(28, 36)          # as tall as the word beside it
    window.result_icon.setStyleSheet('padding:0; margin:0; border:none; background:transparent;')
    window.result_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
    status.addWidget(window.result_icon, 0, Qt.AlignmentFlag.AlignTop)
    window.result_title = CompletionTitle('字幕已生成')
    window.result_title.qualifier_clicked.connect(
        lambda: window._completion_action('repolish', window._open_glossary_proofread))
    status.addWidget(window.result_title, 1)
    copy.addLayout(status)
    window.result_single_filename = FilmHeadline()
    copy.addWidget(window.result_single_filename)
    copy.addWidget(_note(window, 'result_film_facts', 'resultFilmFacts'))
    window.result_film_facts.hide()
    copy.addWidget(_note(window, 'result_summary', 'resultSummaryStats'))
    selector = window.result_task_selector = CompletionTaskSelector()
    selector.setProperty('completionRole', 'secondary')
    selector.setProperty('completionRadius', COMPLETION_RADIUS_SMALL)
    selector.setMinimumWidth(0)
    selector.setMinimumContentsLength(12)
    selector.setSizeAdjustPolicy(CompletionTaskSelector.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    selector.currentIndexChanged.connect(window._select_completion_task)
    copy.addWidget(selector)
    # The full sentence stays in result_summary (history/audits read it).
    copy.addWidget(_note(window, 'result_summary_meta', 'resultSummaryMeta'))
    window.result_summary_meta.hide()
    copy.addWidget(_note(window, 'result_review_summary'))
    window.result_review_summary.hide()
    # 2026-10-30 (user, design A): retry and review items left the summary
    # card for 「还可以做这些」 below; the card states the result only.
    copy.addWidget(_note(window, 'result_exception_summary', 'resultSummaryNote', selectable=True))
    window.result_exception_summary.hide()
    # 2026-10-23 (user): the likely cause of a failure or a poor result,
    # from the local check of the report; opens 排查原因.
    window.result_diagnosis_hint = CompletionDiagnosisHint()
    window.result_diagnosis_hint.clicked.connect(
        lambda: window._completion_action('diagnose', window._open_completion_diagnosis))
    copy.addWidget(window.result_diagnosis_hint)
    copy.addWidget(_note(window, 'result_task_summary'))
    window.result_film_still = FilmStill()
    card.place(window.result_film_still, copy, _stats(window), window.result_single_filename)
    window._ai_repair = RepairController(window)
    bunny = window.result_ai_repair_bubble = RepairCard(window._ai_repair)
    bunny.start_requested.connect(lambda: window._completion_action('ai_repair', window._start_ai_repair))
    bunny.open_requested.connect(lambda: window._completion_action('ai_repair', window._open_ai_repair))
    window.result_top = CompletionTop(card, bunny)
    return window.result_top


def show_film(window, item, project):
    """The name, its facts and the still of the selected task."""
    window.result_single_filename.set_full_name(Path(item.media_path).name)
    facts = window.result_single_filename.facts
    bind_text(window.result_film_facts, '')
    window.result_film_facts.setText('  ·  '.join(facts))
    window.result_film_facts.setVisible(bool(facts))
    window.result_film_still.set_project(getattr(item, 'project_path', ''), project)


def clear_film(window):
    window.result_single_filename.clear()
    window.result_film_facts.hide()
    window.result_film_still.set_project('', None)
