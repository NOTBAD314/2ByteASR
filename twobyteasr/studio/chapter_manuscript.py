"""The 「分章稿」 of the 章节向导: the film's captions as one manuscript, the chapters as its headings
(2026-12-10, user chose draft 2).

A click between two sentences starts a chapter at the second one (a boundary always falls on a
sentence start); a click on the line above a heading takes that chapter away again. The heading's
title is typed in place; beside it are the chapter's start, its length, an 「AI 起的标题」 mark and
「并入上一章 / 并入下一章」. A long chapter shows its first sentences and its last one with
「另外 N 句 · 展开」 between. Clicking a sentence asks for the playhead to go there.

Only the rows in view are painted (a long stream has thousands of captions); the view owns no
data: ``set_data`` hands it the captions and the chapters, the signals say what the user asked for.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QLineEdit

from ..i18n import tr
from .chapter_plan_ai import clock

LINE = 28                   # px of a sentence row
HEADER = 50                 # px of a heading row (summary adds SUMMARY)
SUMMARY = 20
MORE = 28
INTRO = 64
GAP = 7                     # px above a row where a click means 「between the two sentences」
FOLD_OVER = 8               # a chapter with more sentences shows FOLD_HEAD + 「另外 N 句」 + FOLD_TAIL
FOLD_HEAD, FOLD_TAIL = 3, 1
PAD = 8
TIME_X, TEXT_X = 34, 124
COLOURS = ('#ff5c8a', '#c94d78')     # the chapters' stripe without a colour of their own (as the 全片 strip)


def chapter_colour(chapter, index) -> str:
    return chapter.get('color') or COLOURS[index % 2]


def stamp(ms) -> str:
    ms = max(0, int(ms))
    minutes, rest = divmod(ms, 60000)
    hours, minutes = divmod(minutes, 60)
    text = f'{minutes:02d}:{rest / 1000:04.1f}'
    return f'{hours}:{text}' if hours else text


@dataclass
class Row:
    kind: str               # header / line / more / intro / empty
    top: int
    height: int
    chapter: int            # -1: not chaptered yet
    cue: int = -1           # index into ``cues``
    hidden: int = 0         # for 'more'
    gap: str = ''           # '' / 'split' (a click above starts a chapter) / 'unsplit' (above a heading)


class ManuscriptView(QAbstractScrollArea):
    split = Signal(int)                 # ms: a chapter starts at this sentence
    unsplit = Signal(int)               # chapter index whose start goes (it joins the one before)
    join = Signal(int, int)             # chapter index, the neighbour it joins
    retitled = Signal(int, str)
    seek = Signal(int)                  # ms

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('chapterManuscript')
        self.viewport().setMouseTracking(True)
        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.verticalScrollBar().setSingleStep(LINE)
        self.cues, self.chapters, self.rows, self.tops = [], [], [], []
        self.groups: list[list[int]] = []       # ``members()``, kept by ``_layout``
        self.current, self.playing_cue = -1, -1
        self.expanded: set[str] = set()
        self.ai_titles: set[str] = set()
        self.hover = None               # ('gap', row) / ('action', chapter, name) / ('title', chapter) / ('row', row)
        self.editing = -1
        self.editor = QLineEdit(self.viewport())
        self.editor.setObjectName('chapterTitleEditor')
        self.editor.setMaxLength(40)
        self.editor.hide()
        self.editor.editingFinished.connect(self._finish_edit)
        self.editor.installEventFilter(self)
        self.title_font = QFont(self.font())
        self.title_font.setPixelSize(18)
        self.title_font.setWeight(QFont.Weight.Bold)
        self.small = QFont(self.font())
        self.small.setPixelSize(12)
        self.text_font = QFont(self.font())
        self.text_font.setPixelSize(14)
        self.mono = QFont()
        from ..design.typography import MONO_FONT_FAMILIES
        self.mono.setFamilies(list(MONO_FONT_FAMILIES))
        self.mono.setPixelSize(12)
        self.apply_theme()

    # ---- data
    def apply_theme(self):
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
        self.theme = theme
        self.editor.setStyleSheet(
            f'QLineEdit#chapterTitleEditor {{ background: {theme.surface}; color: {theme.text};'
            f' border: 0; border-bottom: 2px solid {theme.accent}; border-radius: 0; padding: 0 2px; font-size: 18px;'
            ' font-weight: 700; }')
        self.viewport().update()

    def set_data(self, cues, chapters, *, playhead_ms=0, ai_titles=()):
        self.cues = list(cues)
        self.chapters = [dict(row) for row in chapters]
        self.ai_titles = set(ai_titles)
        from .chapter_plan_ai import chapter_at
        self.current = chapter_at(self.chapters, playhead_ms) if self.chapters else -1
        starts = [cue.start_ms for cue in self.cues]
        found = bisect_right(starts, playhead_ms) - 1
        self.playing_cue = found if found >= 0 and playhead_ms < self.cues[found].end_ms else -1
        if 0 <= self.current < len(self.chapters):
            self.expanded.add(self.chapters[self.current]['id'])
        if self.editing >= len(self.chapters):
            self._cancel_edit()
        self._layout()

    def members(self) -> list[list[int]]:
        """Indexes of the captions of every chapter (before the first: the first; after the last: the last)."""
        groups = [[] for _ in self.chapters]
        if not groups:
            return groups
        starts = [row['start_ms'] for row in self.chapters]
        for index, cue in enumerate(self.cues):
            groups[max(0, bisect_right(starts, cue.start_ms) - 1)].append(index)
        return groups

    def _layout(self):
        rows, y = [], PAD
        self.groups = self.members()
        if not self.chapters:
            rows.append(Row('intro', y, INTRO, -1))
            y += INTRO
            if not self.cues:
                rows.append(Row('empty', y, 44, -1))
                y += 44
            for index in range(len(self.cues)):
                rows.append(Row('line', y, LINE, -1, index, gap='split' if index else ''))
                y += LINE
        else:
            for chapter, group in enumerate(self.groups):
                row = self.chapters[chapter]
                height = HEADER + (SUMMARY if row.get('summary') else 0)
                rows.append(Row('header', y, height, chapter, gap='unsplit' if chapter else ''))
                y += height
                shown = group
                if len(group) > FOLD_OVER and row['id'] not in self.expanded:
                    shown = group[:FOLD_HEAD] + [None] + group[-FOLD_TAIL:]
                first = True
                for item in shown:
                    if item is None:
                        rows.append(Row('more', y, MORE, chapter, hidden=len(group) - FOLD_HEAD - FOLD_TAIL))
                        y += MORE
                        continue
                    rows.append(Row('line', y, LINE, chapter, item, gap='' if first else 'split'))
                    first = False
                    y += LINE
                if not group:
                    rows.append(Row('empty', y, LINE, chapter))
                    y += LINE
                y += 6
        self.rows = rows
        self.tops = [row.top for row in rows]
        self.content_height = y + PAD
        bar = self.verticalScrollBar()
        bar.setPageStep(max(1, self.viewport().height()))
        bar.setRange(0, max(0, self.content_height - self.viewport().height()))
        self._place_editor()
        self.viewport().update()

    def header_row(self, chapter) -> Row | None:
        return next((row for row in self.rows if row.kind == 'header' and row.chapter == chapter), None)

    def scroll_to_chapter(self, chapter):
        row = self.header_row(chapter)
        if row is not None:
            self.verticalScrollBar().setValue(max(0, row.top - PAD))

    # ---- geometry of a heading
    def _button_text(self, name, chapter) -> str:
        if name == 'fold':
            return tr('收起') if chapter['id'] in self.expanded else tr('展开')
        return tr('↓ 并入下一章') if name == 'next' else tr('↑ 并入上一章')

    def _header_parts(self, row: Row, offset: int) -> dict:
        """Rects (viewport coordinates) of a heading's title, chips and buttons."""
        chapter = self.chapters[row.chapter]
        top = row.top - offset
        parts = {}
        x = 16 + 5 + 10
        metrics = QFontMetrics(self.small)
        label = tr('第 {n} 章', n=row.chapter + 1)
        parts['number'] = QRect(x, top + 6, metrics.horizontalAdvance(label) + 4, 30)
        x = parts['number'].right() + 8
        right = self.viewport().width() - 12
        buttons = []
        if len(self.groups[row.chapter]) > FOLD_OVER:
            buttons.append('fold')
        if row.chapter < len(self.chapters) - 1:
            buttons.append('next')
        if row.chapter > 0:
            buttons.append('previous')
        for name in buttons:
            width = metrics.horizontalAdvance(self._button_text(name, chapter)) + 20
            parts[name] = QRect(right - width, top + 9, width, 26)
            right -= width + 6
        title_metrics = QFontMetrics(self.title_font)
        title = chapter.get('title') or tr('（没有标题）')
        time_text = stamp(chapter['start_ms'])
        mono = QFontMetrics(self.mono)
        tail = mono.horizontalAdvance(time_text) + 16 + mono.horizontalAdvance(clock(1000 * 3600)) + 18
        ai = chapter['id'] in self.ai_titles
        if ai:
            tail += metrics.horizontalAdvance(tr('AI 起的标题')) + 26
        width = max(60, min(title_metrics.horizontalAdvance(title) + 8, right - x - tail))
        parts['title'] = QRect(x, top + 6, width, 30)
        x = parts['title'].right() + 10
        parts['time'] = QRect(x, top + 12, mono.horizontalAdvance(time_text) + 16, 20)
        x = parts['time'].right() + 8
        parts['length'] = QRect(x, top + 12, mono.horizontalAdvance(clock(chapter['end_ms'] - chapter['start_ms'])) + 4, 20)
        x = parts['length'].right() + 8
        if ai:
            parts['ai'] = QRect(x, top + 12, metrics.horizontalAdvance(tr('AI 起的标题')) + 18, 20)
        if chapter.get('summary'):
            parts['summary'] = QRect(16 + 15, top + HEADER - 8, self.viewport().width() - 60, SUMMARY)
        return parts

    # ---- hit testing
    def _row_at(self, y) -> Row | None:
        index = bisect_right(self.tops, y) - 1
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def _hit(self, position: QPointF):
        offset = self.verticalScrollBar().value()
        y = position.y() + offset
        index = bisect_right(self.tops, y + GAP) - 1
        if 0 <= index < len(self.rows):
            below = self.rows[index]
            if below.gap and abs(y - below.top) <= GAP:
                return ('gap', below)
        row = self._row_at(y)
        if row is None or y > row.top + row.height:
            return None
        if row.kind == 'header':
            parts = self._header_parts(row, offset)
            point = position.toPoint()
            for name in ('fold', 'next', 'previous'):
                if name in parts and parts[name].contains(point):
                    return ('action', row.chapter, name)
            if parts['title'].adjusted(-4, -2, 4, 2).contains(point):
                return ('title', row.chapter)
            return ('header', row)
        return ('row', row)

    # ---- events
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout()

    def scrollContentsBy(self, dx, dy):
        self._place_editor()
        self.viewport().update()

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self.hover = None
            self.viewport().update()
        return super().viewportEvent(event)

    def mouseMoveEvent(self, event):
        hit = self._hit(event.position())
        if hit != self.hover:
            self.hover = hit
            kind = hit[0] if hit else ''
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if kind in ('gap', 'action', 'row', 'header')
                                      else Qt.CursorShape.IBeamCursor if kind == 'title' else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        hit = self._hit(event.position())
        if hit is None:
            return
        kind = hit[0]
        if kind == 'gap':
            row = hit[1]
            if row.gap == 'unsplit':
                self.unsplit.emit(row.chapter)
            elif row.kind == 'line':
                self.split.emit(int(self.cues[row.cue].start_ms))
            return
        if kind == 'action':
            _kind, chapter, name = hit
            if name == 'fold':
                identity = self.chapters[chapter]['id']
                self.expanded.symmetric_difference_update({identity})
                self._layout()
            elif name == 'previous':
                self.join.emit(chapter, chapter - 1)
            else:
                self.join.emit(chapter, chapter + 1)
            return
        if kind == 'title':
            self.edit_title(hit[1])
            return
        if kind == 'header':
            self.seek.emit(int(self.chapters[hit[1].chapter]['start_ms']))
            return
        row = hit[1]
        if row.kind == 'more':
            self.expanded.add(self.chapters[row.chapter]['id'])
            self._layout()
        elif row.kind == 'line':
            self.seek.emit(int(self.cues[row.cue].start_ms))

    def wheelEvent(self, event):
        super().wheelEvent(event)
        self.hover = self._hit(event.position())

    # ---- the title editor
    def edit_title(self, chapter):
        if not 0 <= chapter < len(self.chapters):
            return
        self.editing = chapter
        self.editor.setText(self.chapters[chapter].get('title') or '')
        self._place_editor()
        self.editor.show()
        self.editor.setFocus(Qt.FocusReason.MouseFocusReason)
        self.editor.selectAll()

    def _place_editor(self):
        if self.editing < 0:
            return
        row = self.header_row(self.editing)
        if row is None:
            self._cancel_edit()
            return
        parts = self._header_parts(row, self.verticalScrollBar().value())
        rect = parts['title']
        width = max(rect.width(), 220)
        self.editor.setGeometry(rect.x() - 2, rect.y(), min(width, self.viewport().width() - rect.x() - 12), rect.height())

    def _finish_edit(self):
        chapter, self.editing = self.editing, -1
        if not self.editor.isVisible():
            return
        self.editor.hide()
        if 0 <= chapter < len(self.chapters):
            text = ' '.join(self.editor.text().split())
            if text != (self.chapters[chapter].get('title') or ''):
                self.retitled.emit(chapter, text)
        self.viewport().update()

    def _cancel_edit(self):
        self.editing = -1
        self.editor.hide()

    def eventFilter(self, watched, event):
        # The scroll area filters its viewport's events before ``editor`` exists.
        if watched is getattr(self, 'editor', None) and event.type() == QEvent.Type.KeyPress \
                and event.key() == Qt.Key.Key_Escape:
            self._cancel_edit()
            return True
        return super().eventFilter(watched, event)

    # ---- painting
    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = self.theme
        offset = self.verticalScrollBar().value()
        height = self.viewport().height()
        first = max(0, bisect_right(self.tops, offset) - 1)
        for index in range(first, len(self.rows)):
            row = self.rows[index]
            if row.top - offset > height:
                break
            top = row.top - offset
            if row.kind == 'header':
                self._paint_header(painter, row, offset)
            elif row.kind == 'line':
                self._paint_line(painter, row, top)
            elif row.kind == 'more':
                painter.setFont(self.small)
                painter.setPen(QColor(theme.text_muted))
                text = tr('…… 另外 {count} 句', count=row.hidden)
                painter.drawText(QRect(TEXT_X, top, 400, row.height), Qt.AlignmentFlag.AlignVCenter, text)
                width = QFontMetrics(self.small).horizontalAdvance(text)
                painter.setPen(QColor(theme.accent))
                painter.drawText(QRect(TEXT_X + width + 8, top, 120, row.height), Qt.AlignmentFlag.AlignVCenter,
                                 tr('· 展开'))
            elif row.kind == 'intro':
                self._paint_intro(painter, top)
            elif row.kind == 'empty':
                painter.setFont(self.small)
                painter.setPen(QColor(theme.text_muted))
                text = tr('这一章没有字幕') if row.chapter >= 0 else tr('这个工程没有字幕。')
                painter.drawText(QRect(TEXT_X, top, self.viewport().width() - TEXT_X, row.height),
                                 Qt.AlignmentFlag.AlignVCenter, text)
        if self.hover and self.hover[0] == 'gap':
            self._paint_gap(painter, self.hover[1], offset)
        painter.end()

    def _paint_intro(self, painter, top):
        theme = self.theme
        rect = QRectF(12, top + 4, self.viewport().width() - 24, INTRO - 10)
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)
        painter.fillPath(path, QColor(theme.surface))
        painter.setFont(self.text_font)
        painter.setPen(QColor(theme.text))
        text = (tr('还没有分章。在两句话之间点一下就分出一章，或者用上面的「AI 分章」。') if self.cues
                else tr('还没有分章，这个工程也没有字幕：用上面的时间轴标记、主轨切点或均分来分章。'))
        painter.drawText(rect.adjusted(14, 0, -14, 0), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, text)

    def _paint_header(self, painter, row: Row, offset):
        theme = self.theme
        chapter = self.chapters[row.chapter]
        top = row.top - offset
        box = QRectF(8, top + 2, self.viewport().width() - 16, row.height - 4)
        colour = QColor(chapter_colour(chapter, row.chapter))
        if row.chapter == self.current:
            wash = QColor(colour)
            wash.setAlpha(40)
            path = QPainterPath()
            path.addRoundedRect(box, 10, 10)
            painter.fillPath(path, wash)
        elif self.hover and self.hover[0] in ('header', 'title', 'action') and (
                self.hover[1] is row if self.hover[0] == 'header' else self.hover[1] == row.chapter):
            path = QPainterPath()
            path.addRoundedRect(box, 10, 10)
            hovered = QColor(theme.text)
            hovered.setAlpha(14)
            painter.fillPath(path, hovered)
        stripe = QPainterPath()
        stripe.addRoundedRect(QRectF(16, top + 8, 5, row.height - 16), 2.5, 2.5)
        painter.fillPath(stripe, colour)
        parts = self._header_parts(row, offset)
        painter.setFont(self.small)
        painter.setPen(QColor(theme.text_muted))
        painter.drawText(parts['number'], Qt.AlignmentFlag.AlignVCenter, tr('第 {n} 章', n=row.chapter + 1))
        if self.editing != row.chapter:
            painter.setFont(self.title_font)
            painter.setPen(QColor(theme.text if chapter.get('title') else theme.text_muted))
            title = chapter.get('title') or tr('（没有标题）')
            shown = QFontMetrics(self.title_font).elidedText(title, Qt.TextElideMode.ElideRight, parts['title'].width())
            painter.drawText(parts['title'], Qt.AlignmentFlag.AlignVCenter, shown)
            if self.hover and self.hover[0] == 'title' and self.hover[1] == row.chapter:
                painter.setPen(QPen(QColor(theme.accent), 1.5, Qt.PenStyle.DashLine))
                painter.drawLine(parts['title'].bottomLeft() + QPointF(0, -3).toPoint(),
                                 parts['title'].bottomRight() + QPointF(0, -3).toPoint())
        chip = QPainterPath()
        chip.addRoundedRect(QRectF(parts['time']), 6, 6)
        painter.fillPath(chip, QColor(theme.surface_elevated))
        painter.setFont(self.mono)
        painter.setPen(QColor(theme.text_secondary))
        painter.drawText(parts['time'], Qt.AlignmentFlag.AlignCenter, stamp(chapter['start_ms']))
        painter.setPen(QColor(theme.text_muted))
        painter.drawText(parts['length'], Qt.AlignmentFlag.AlignVCenter, clock(chapter['end_ms'] - chapter['start_ms']))
        if 'ai' in parts:
            ai = QPainterPath()
            ai.addRoundedRect(QRectF(parts['ai']), 10, 10)
            purple = QColor('#8a6cff')
            purple.setAlpha(60)
            painter.fillPath(ai, purple)
            painter.setFont(self.small)
            painter.setPen(QColor(theme.text))
            painter.drawText(parts['ai'], Qt.AlignmentFlag.AlignCenter, tr('AI 起的标题'))
        if 'summary' in parts:
            painter.setFont(self.small)
            painter.setPen(QColor(theme.text_secondary))
            painter.drawText(parts['summary'], Qt.AlignmentFlag.AlignVCenter,
                             QFontMetrics(self.small).elidedText(chapter['summary'], Qt.TextElideMode.ElideRight,
                                                                 parts['summary'].width()))
        painter.setFont(self.small)
        for name in ('fold', 'next', 'previous'):
            if name not in parts:
                continue
            rect = parts[name]
            hovered = self.hover == ('action', row.chapter, name)
            button = QPainterPath()
            button.addRoundedRect(QRectF(rect), 7, 7)
            painter.fillPath(button, QColor(theme.selected if hovered else theme.surface))
            painter.setPen(QPen(QColor(theme.border), 1))
            painter.drawPath(button)
            painter.setPen(QColor(theme.text if hovered else theme.text_secondary))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._button_text(name, chapter))

    def _paint_line(self, painter, row: Row, top):
        theme = self.theme
        cue = self.cues[row.cue]
        hovered = self.hover is not None and self.hover[0] == 'row' and self.hover[1] is row
        if hovered or row.cue == self.playing_cue:
            path = QPainterPath()
            path.addRoundedRect(QRectF(TIME_X - 8, top + 1, self.viewport().width() - TIME_X - 4, row.height - 2), 6, 6)
            wash = QColor(theme.accent if row.cue == self.playing_cue else theme.text)
            wash.setAlpha(26 if row.cue == self.playing_cue else 12)
            painter.fillPath(path, wash)
        painter.setFont(self.mono)
        painter.setPen(QColor(theme.text_muted))
        painter.drawText(QRect(TIME_X, top, TEXT_X - TIME_X - 6, row.height), Qt.AlignmentFlag.AlignVCenter,
                         stamp(cue.start_ms))
        painter.setFont(self.text_font)
        painter.setPen(QColor(theme.text))
        width = self.viewport().width() - TEXT_X - 14
        text = ' '.join(str(cue.text or '').split())
        painter.drawText(QRect(TEXT_X, top, width, row.height), Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(self.text_font).elidedText(text, Qt.TextElideMode.ElideRight, width))

    def _paint_gap(self, painter, row: Row, offset):
        theme = self.theme
        y = row.top - offset
        undo = row.gap == 'unsplit'
        colour = QColor(theme.danger if undo else theme.accent)
        painter.setPen(QPen(colour, 2, Qt.PenStyle.DashLine))
        painter.drawLine(TIME_X - 8, y, self.viewport().width() - 14, y)
        text = tr('✕ 取消这里的分章') if undo else tr('✂ 从这里分章')
        metrics = QFontMetrics(self.small)
        pill = QRectF(TEXT_X + 20, y - 10, metrics.horizontalAdvance(text) + 22, 20)
        path = QPainterPath()
        path.addRoundedRect(pill, 10, 10)
        painter.fillPath(path, colour)
        painter.setFont(self.small)
        painter.setPen(QColor(theme.text_on_accent if not undo else '#ffffff'))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
