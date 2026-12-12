"""Step ③ 位置与检查 of the 章节向导: where the bar sits, whether it covers a caption, every boundary looked
at once (2026-12-10).

User (2026-12-11), on 「逐章看一遍」: 「空間利用率有點太低了 可以讓時間和標題更大一些」 — bigger titles
and times (``ROW_HEIGHT``, ``TIME_BOX``) fill the row instead of a gap between them.

User (2026-12-10): the step's column — the old window's settings, about 25 controls, three screens —
was 「跟草稿差距有點大 太難看了且沒重點要重新設計一下」. Of three drafts (``tmp/wizard-step3-drafts``) the
user chose 「一版加二版红框」 (``step3-a.png`` with ``step3-b.png``'s red box); the first build of it was
「跟草稿的形象差距也太大了…需要貼合草稿」, so this follows the draft's sizes and parts:

- right, three raised cards in the order of the work: 位置 (a red notice with 「让开字幕」 on top when the
  bar covers a caption; bottom / top / own height; 「自动避开字幕」 with a short note of where the bar is;
  two sliders; 「✓ 不压字幕」 or 「压住 N 处字幕」 in the corner), 逐章看一遍 (``ChapterRows``: colour dot,
  number, title, start – end in small boxes, ▶ and ✓, the current chapter lit) and 外观 (one line; the
  look's own settings are step ②'s 「更多细调」, ``chapter_bar_tuning``);
- left, the picture as wide as the column (the measured captions framed in dashed green, the bar in
  amber with how far it is from them, the captions it covers boxed in red), the boundary buttons
  (previous / 3 s either side / next / all of them, ``BoundaryPlay``) and the whole film's chapters
  with ticks over the boundaries looked at, a time scale and one line of what was checked.

Every change is written at once, one undo step each.
"""
from __future__ import annotations

import html
import time

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from ..playback import chapter_bar_looks as looks
from ..playback import chapter_bar_placement as placement
from ..playback import chapter_progress_bar as bar
from .chapter_bar_tuning import compact_slider, set_glyph, wizard_button
from .chapter_bar_ui import MIN_CHAPTER_MS, POSITION_LABELS, TITLE_LABELS, format_ms, parse_ms
from .chapter_wizard import FramePreview

AROUND_MS = 3000            # 「播分界前后 3 秒」
FRAME_STEP_MS = 500         # a frame every half second while it plays (each one is an ffmpeg still)
TICK_MS = 40                # the bar and its playhead move this often
LOAD_WAIT_MS = 4000         # a span starts without its first frame after this long
TABLE_HOW = '时间点一下就能改（分:秒），相邻两章的分界一起动；圆点换颜色，右键清除。'
ROW_HEIGHT = 38
TIME_BOX = (76, 28)        # a start or an end
TIMES_WIDTH = 2 * TIME_BOX[0] + 20   # start – end in a row
DOT, NUMBER, PLAY, TICK = 20, 22, 30, 18
ROWS_SHOWN = 10             # more chapters than this scroll inside the card
POSITION_MARKS = dict(bottom='↓', top='↑', custom='✥')
PLAYHEAD_NAMES = dict(dot='发光圆点', line='竖线', capsule='胶囊', triangle='三角', text='文字', image='图片', none='不显示播放头')


def _repolish(widget, **properties):
    for name, value in properties.items():
        widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _label(name, text='', **values):
    label = QLabel()
    label.setObjectName(name)
    if text:
        bind_text(label, text, **values)
    return label


class BoundaryPlay(QObject):
    """「播分界前后 3 秒」 in the wizard's picture: the frames every ``FRAME_STEP_MS`` are fetched in order on
    the wizard's worker while the bar and its playhead move every ``TICK_MS``. A span is
    ``(chapter index, boundary ms, from ms, to ms)``; several play one after another (「连播」).

    States: 'idle' → 'loading' (a span waits for its first frame, at most ``LOAD_WAIT_MS``) → 'playing'
    → 'loading' for the next span … → 'idle'. When the last span ends the picture stays on its boundary."""

    changed = Signal()          # the state or the span changed
    moved = Signal()            # the picture moved on
    looked = Signal(int)        # a span played to its end: its chapter's start was looked at

    def __init__(self, wizard):
        super().__init__(wizard)
        self.wizard = wizard
        self.state = 'idle'
        self.spans, self.at, self.frames, self.token = [], 0, {}, 0
        self._since = 0.
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        wizard._mail.clip.connect(self._arrived)

    def span(self):
        return self.spans[self.at] if self.state != 'idle' and self.at < len(self.spans) else None

    def start(self, spans):
        self.stop(refetch=False)
        spans = [span for span in spans if span[3] > span[2]]
        if not spans:
            return
        self.token += 1
        token = self.token
        times = [ms for _index, _boundary, start, end in spans for ms in range(start, end + 1, FRAME_STEP_MS)]
        if not self.wizard.fetch_clip(token, times, lambda: self.token == token):
            return                              # an edit was being committed: nothing starts
        self.spans, self.at, self.frames = spans, 0, {}
        self.wizard.playing = True
        self._enter('loading')
        self._timer.start()

    def stop(self, refetch=True):
        if self.state == 'idle':
            return
        self.token += 1                         # frames still on their way are dropped
        self._timer.stop()
        self.state, self.spans, self.frames = 'idle', [], {}
        self.wizard.playing = False
        if refetch:
            self.wizard.refetch()               # a proper still where it stopped
        self.changed.emit()

    def _enter(self, state):
        self.state, self._since = state, time.monotonic()
        _index, _boundary, start, _end = self.spans[self.at]
        self._show(start)
        self.changed.emit()

    def _arrived(self, token, ms, frame, layer):
        if token == self.token:
            self.frames[ms] = (frame, layer)

    def _show(self, ms):
        wizard = self.wizard
        wizard.time_ms = ms
        _index, _boundary, start, _end = self.spans[self.at]
        shown = max((at for at in self.frames if start <= at <= ms), default=None)
        if shown is not None:
            wizard.frame, wizard.captions = self.frames[shown]
            wizard.frame_loading = False
        self.moved.emit()

    def _tick(self):
        index, boundary, start, end = self.spans[self.at]
        waited = (time.monotonic() - self._since) * 1000
        if self.state == 'loading':
            if start not in self.frames and waited < LOAD_WAIT_MS:
                return
            self._enter('playing')
            return
        ms = start + int(waited)
        if ms < end:
            self._show(ms)
            return
        self.looked.emit(index)
        self.at += 1
        if self.at < len(self.spans):
            self._enter('loading')
            return
        self._timer.stop()
        self.state, self.spans, self.frames = 'idle', [], {}
        self.wizard.playing = False
        self.wizard.seek(boundary)              # the picture stays on the last boundary
        self.wizard.refetch()
        self.changed.emit()


class _Field(QLineEdit):
    """A title or a time in a chapter row: Enter finishes it (not the dialog's button) and shows it as
    written (「1:05.500」 → 「1:05.5」), Esc puts it back."""

    def __init__(self, name, row):
        super().__init__()
        self.setObjectName(name)
        self.row = row
        self.shown = ''

    def show_text(self, text):
        self.shown = text
        if not self.hasFocus():
            self.setText(text)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.editingFinished.emit()
            self.setText(self.shown)
            self.selectAll()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.setText(self.shown)
            self.clearFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.setText(self.shown)


class _Dot(QPushButton):
    """A chapter's colour: filled with its own colour, else a dashed circle (it follows the bar's colours).
    Painted here: a style sheet draws a dashed round border solid."""

    SIZE = DOT

    def __init__(self):
        super().__init__()
        self.setObjectName('chapter_bar_row_color')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        self.setStyleSheet(f'QPushButton {{background:transparent;border:none;padding:0;min-width:{self.SIZE}px;'
                           f'max-width:{self.SIZE}px;min-height:{self.SIZE}px;max-height:{self.SIZE}px}}')
        self.setProperty('hex', '')

    def set_colour(self, colour):
        if self.property('hex') != colour:
            self.setProperty('hex', colour)
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(1, 1, self.SIZE - 2, self.SIZE - 2)
        colour = self.property('hex')
        if colour:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colour))
            painter.drawEllipse(box)
        else:
            pen = QPen(QColor('#7d7666' if not self.underMouse() else '#a59d89'), 2)
            pen.setDashPattern([2, 1.6])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(box.adjusted(.5, .5, -.5, -.5))
        painter.end()


class _Row(QFrame):
    """One chapter: colour dot, number, title, start – end, ▶, ✓ (the draft's ``crow``)."""

    def __init__(self, rows, index):
        super().__init__()
        self.setObjectName('cwRow')
        self.setFixedHeight(ROW_HEIGHT)
        line = QHBoxLayout(self)
        line.setContentsMargins(8, 0, 8, 0)
        line.setSpacing(8)
        self.dot = _Dot()
        bind_text(self.dot, '这一章的颜色：虚线圈是跟整条的颜色（点一下单独设，右键清除）', property='toolTip')
        self.dot.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.dot.clicked.connect(lambda _c=False: rows._pick_colour(index))
        self.dot.customContextMenuRequested.connect(lambda _p: rows._clear_colour(index))
        line.addWidget(self.dot)
        self.number = _label('cwRowNo')
        self.number.setFixedWidth(NUMBER)
        line.addWidget(self.number)
        self.title = _Field('cwRowTitle', index)
        self.title.editingFinished.connect(lambda: rows._edited(index, 'title', self.title))
        line.addWidget(self.title, 1)
        times = QWidget()
        times.setFixedWidth(TIMES_WIDTH)
        pair = QHBoxLayout(times)
        pair.setContentsMargins(0, 0, 0, 0)
        pair.setSpacing(3)
        self.start = _Field('cwTime', index)
        self.end = _Field('cwTime', index)
        for field, key in ((self.start, 'start_ms'), (self.end, 'end_ms')):
            field.setFixedSize(*TIME_BOX)
            field.setAlignment(Qt.AlignmentFlag.AlignCenter)
            field.editingFinished.connect(lambda key=key, field=field: rows._edited(index, key, field))
        pair.addWidget(self.start)
        dash = _label('cwMuted')
        dash.setText('–')
        dash.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pair.addWidget(dash, 1)
        pair.addWidget(self.end)
        line.addWidget(times)
        self.play = QToolButton()
        self.play.setObjectName('cwRowPlay')
        self.play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play.clicked.connect(lambda _c=False: rows.play.emit(index))
        bind_text(self.play, '播开头 3 秒' if index == 0 else '播这一章开头前后 3 秒', property='toolTip')
        line.addWidget(self.play)
        self.tick = _label('cwTick')
        self.tick.setFixedWidth(TICK)
        self.tick.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line.addWidget(self.tick)


class ChapterRows(QWidget):
    """Each chapter on one line: its colour (click: change, right click: clear), number, title, start and
    end (a click edits; a shared edge moves for both neighbours; a refused edit says why), ▶ its start
    and ✓ once it was looked at; the chapter under the playhead is lit. Every edit is one undo step."""

    play = Signal(int)

    def __init__(self, page, controller, parent=None):
        super().__init__(parent)
        self.page, self.controller = page, controller
        self.seen: set[str] = set()
        self.current = -1
        self.rows: list[_Row] = []
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(8, 0, 8, 0)
        head.setSpacing(8)
        head.addSpacing(DOT + 8 + NUMBER)
        head.addWidget(_label('cwColHead', '标题'), 1)
        when = _label('cwColHead', '开始 – 结束')
        when.setFixedWidth(TIMES_WIDTH)
        when.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(when)
        head.addSpacing(PLAY + 8 + TICK)
        holder = QWidget()
        holder.setFixedHeight(22)
        holder.setLayout(head)
        column.addWidget(holder)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        self.area = QScrollArea()
        self.area.setObjectName('cwScroll')
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidget(self.body)
        column.addWidget(self.area)
        column.addSpacing(6)
        # Says how to edit until an edit is refused, then why (until the next edit).
        self.note = _label('cwMuted', TABLE_HOW)
        self.note.setWordWrap(True)
        column.addWidget(self.note)

    def refresh(self, chapters=None):
        setting = self.controller.current()
        chapters = setting['chapters'] if chapters is None else chapters
        while len(self.rows) < len(chapters):
            row = _Row(self, len(self.rows))
            self.body_layout.addWidget(row)
            self.rows.append(row)
        while len(self.rows) > len(chapters):
            self.rows.pop().deleteLater()
        for index, (row, chapter) in enumerate(zip(self.rows, chapters)):
            current = index == self.current
            row.dot.set_colour(chapter.get('color', ''))
            row.number.setText(str(index + 1))
            row.title.show_text(chapter['title'])
            row.start.show_text(format_ms(chapter['start_ms']))
            row.end.show_text(format_ms(chapter['end_ms']))
            row.play.setText('▶')
            row.tick.setText('✓' if chapter['id'] in self.seen else '')
            if bool(row.property('current')) != current:
                for widget in (row, row.title, row.play):
                    _repolish(widget, current=current)
        self.area.setFixedHeight(ROW_HEIGHT * max(1, min(len(chapters), ROWS_SHOWN)))
        self.area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if len(chapters) > ROWS_SHOWN
                                             else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    # what the tests and the real-window check reach
    def dot(self, row):
        return self.rows[row].dot

    def title(self, row):
        return self.rows[row].title

    def start(self, row):
        return self.rows[row].start

    def end(self, row):
        return self.rows[row].end

    def play_button(self, row):
        return self.rows[row].play

    def tick(self, row):
        return self.rows[row].tick

    def _chapters(self):
        return [dict(row) for row in self.controller.current()['chapters']]

    def _edited(self, row, key, field):
        chapters = self._chapters()
        if not 0 <= row < len(chapters) or field.text().strip() == field.shown:
            return
        bind_text(self.note, TABLE_HOW)
        if key == 'title':
            chapters[row]['title'] = field.text().strip()
            self.controller.set_chapters(chapters, '改章节标题')
            return
        value = parse_ms(field.text())
        if value is None:
            bind_text(self.note, '没改：时间写成 分:秒，例如 1:05 或 1:05.5。')
            field.setText(field.shown)
            return
        old = chapters[row][key]
        chapters[row][key] = value
        if key == 'start_ms' and row > 0 and chapters[row - 1]['end_ms'] == old:
            chapters[row - 1]['end_ms'] = value
        if key == 'end_ms' and row + 1 < len(chapters) and chapters[row + 1]['start_ms'] == old:
            chapters[row + 1]['start_ms'] = value
        if chapters[row]['end_ms'] - chapters[row]['start_ms'] < MIN_CHAPTER_MS:
            bind_text(self.note, '没改：结束要比开始晚。')
            field.setText(field.shown)
            return
        self.controller.set_chapters(chapters, '改章节时间')

    def _pick_colour(self, index):
        from ..caption_style.studio_fill_editors import pick_colour
        chapters = self._chapters()
        if not 0 <= index < len(chapters):
            return
        colour = pick_colour(self.page, QColor(chapters[index].get('color') or self.controller.current()['played']),
                             tr('这一章的颜色'), tr('章节进度条'))
        if colour is not None:
            chapters[index]['color'] = colour.name()
            self.controller.set_chapters(chapters, '改章节颜色')

    def _clear_colour(self, index):
        chapters = self._chapters()
        if 0 <= index < len(chapters) and chapters[index].pop('color', None):
            self.controller.set_chapters(chapters, '清除章节颜色')


def _card(number, title, note=''):
    """A numbered card of the column (the draft's ``rc``): (frame, its header row, its body)."""
    frame = QFrame()
    frame.setObjectName('cwRc')
    body = QVBoxLayout(frame)
    body.setContentsMargins(14, 12, 14, 12)
    body.setSpacing(10)
    head = QHBoxLayout()
    head.setSpacing(10)
    badge = _label('cwBadge')
    badge.setText(str(number))
    badge.setFixedSize(24, 24)
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    head.addWidget(badge)
    head.addWidget(_label('cwCardTitle', title))
    if note:
        head.addWidget(_label('cwMuted', note))
    head.addStretch(1)
    body.addLayout(head)
    return frame, head, body


def _rounded(image, radius=6):
    pixmap = QPixmap(image.size())
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(pixmap.rect()), radius, radius)
    painter.setClipPath(path)
    painter.drawImage(0, 0, image)
    painter.end()
    return pixmap


class PlaceStep(QWidget):
    def __init__(self, wizard):
        super().__init__()
        from ..design.soft_widgets import SegmentedControl
        from ..design.ui_widgets import SwitchControl
        from .chapter_bar_ui import ChapterStrip
        self.wizard, self.controller = wizard, wizard.controller
        self._filling = False
        self._rows = []
        self.seen: set[str] = set()     # chapters (ids) whose start was looked at, while the wizard is open
        self.boundary = 1               # the buttons' boundary: the start of chapter ``boundary`` (0-based)
        self.player = BoundaryPlay(wizard)
        self.player.changed.connect(self.refresh)
        self.player.moved.connect(self._moved)
        self.player.looked.connect(self._looked)
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 16, 20, 16)
        row.setSpacing(20)

        left = QVBoxLayout()
        left.setSpacing(12)
        self.preview = FramePreview(wizard, 2, marks=True, fit_width=True)
        left.addWidget(self.preview)
        nav = QHBoxLayout()
        nav.setSpacing(8)
        self.prev_button = wizard_button('上一个分界', lambda: self.step_boundary(-1), icon='prev')
        self.play_button = wizard_button('播分界前后 3 秒', self.play_one, 'cwBtnPri', icon='play')
        self.next_button = wizard_button('下一个分界', lambda: self.step_boundary(1), icon='next', trailing=True)
        for button in (self.prev_button, self.play_button, self.next_button):
            nav.addWidget(button)
        nav.addSpacing(8)
        self.where = _label('cwWhere')
        self.where.setTextFormat(Qt.TextFormat.RichText)
        self.where.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        nav.addWidget(self.where, 1)
        self.all_button = wizard_button('连播所有分界', self.play_all, 'cwBtnGhost', icon='all')
        nav.addWidget(self.all_button)
        left.addLayout(nav)
        whole = QFrame()
        whole.setObjectName('cwRc')
        box = QVBoxLayout(whole)
        box.setContentsMargins(18, 10, 18, 12)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(_label('cwSecTitle', '全片'))
        head.addWidget(_label('cwMuted', '点一段跳过去，拖分界改时间；看过的打 ✓'))
        head.addStretch(1)
        self.span_label = _label('cwMono')
        head.addWidget(self.span_label)
        box.addLayout(head)
        self.strip = ChapterStrip()
        self.strip.ruler = True
        self.strip.setFixedHeight(70)
        self.strip.picked.connect(self._strip_picked)
        self.strip.jump.connect(self.wizard.seek)
        self.strip.dragged.connect(lambda rows: self.controller.preview(dict(self.controller.stored(), chapters=rows)))
        self.strip.released.connect(lambda rows: self.controller.set_chapters(rows, '拖动章节分界'))
        box.addWidget(self.strip)
        self.summary = _label('cwSummary')
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        box.addWidget(self.summary)
        left.addWidget(whole)
        left.addStretch(1)
        row.addLayout(left, 8)

        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 2, 0)
        column.setSpacing(12)

        card, head, body = _card(1, '位置')
        self.tag = _label('cwTag')
        head.addWidget(self.tag)
        self.off_row = QFrame()
        self.off_row.setObjectName('cwWarn')
        line = QHBoxLayout(self.off_row)
        line.setContentsMargins(12, 6, 6, 6)
        line.addWidget(_label('cwNote', '章节进度条关着：成片里不显示。'), 1)
        self.turn_on = wizard_button('打开', lambda: self.controller.set_enabled(True), 'cwSm')
        line.addWidget(self.turn_on)
        body.addWidget(self.off_row)
        self.alert = QFrame()
        self.alert.setObjectName('cwAlert')
        line = QVBoxLayout(self.alert)
        line.setContentsMargins(14, 10, 12, 12)
        line.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        mark = _label('cwAlertMark')
        mark.setText('⚠')
        top.addWidget(mark)
        self.alert_title = _label('cwAlertTitle')
        top.addWidget(self.alert_title, 1)
        self.make_room = wizard_button('↕ 让开字幕', self.make_room_clicked, 'cwBtnPri')
        top.addWidget(self.make_room)
        line.addLayout(top)
        self.result = _label('cwAlertText')
        self.result.setWordWrap(True)
        line.addWidget(self.result)
        body.addWidget(self.alert)
        self.position = QComboBox()
        self.position.setObjectName('chapter_wizard_position')
        for label, value in POSITION_LABELS:
            self.position.addItem(f'{POSITION_MARKS.get(value, "")} {tr(label)}'.strip(), value)
        self.position.activated.connect(lambda _i: self._filling or self.controller.update(
            '章节进度条位置', position=self.position.currentData()))
        body.addWidget(SegmentedControl(self.position))
        line = QHBoxLayout()
        line.setSpacing(10)
        self.avoid = SwitchControl(tr('自动避开字幕'))
        self.avoid.setObjectName('chapter_wizard_avoid')
        self.avoid.toggled.connect(self._avoid_toggled)
        line.addWidget(self.avoid)
        self.how = _label('cwMuted')
        self.how.setWordWrap(True)
        self.how.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line.addWidget(self.how, 1)
        body.addLayout(line)
        sliders = QVBoxLayout()
        sliders.setSpacing(4)
        self.edge_row = self._slider(sliders, '距画面边缘', 'edge', 0, 400, ' px')
        self.y_row = self._slider(sliders, '竖直位置', 'y', 0, 100, ' %')
        self.margin_row = self._slider(sliders, '左右边距', 'margin', 0, 600, ' px')
        body.addLayout(sliders)
        column.addWidget(card)

        card, head, body = _card(2, '逐章看一遍', '时间和颜色在这里改')
        body.setSpacing(6)
        self.rows_tag = _label('cwTag')
        _repolish(self.rows_tag, tone='info')
        head.addWidget(self.rows_tag)
        self.rows = ChapterRows(wizard.page, self.controller)
        self.rows.play.connect(self.play_chapter)
        body.addWidget(self.rows)
        column.addWidget(card)

        card, _head, body = _card(3, '外观', '在第 ② 步选的')
        line = QHBoxLayout()
        line.setSpacing(12)
        self.look_picture = QLabel()
        self.look_picture.setFixedSize(150, 48)
        line.addWidget(self.look_picture)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.look_name = _label('cwLookName')
        words.addWidget(self.look_name)
        self.look_summary = _label('cwMuted')
        words.addWidget(self.look_summary)
        line.addLayout(words, 1)
        line.addWidget(wizard_button('回第 ② 步改 ›', self._back_to_look, 'cwSm'))
        body.addLayout(line)
        column.addWidget(card)
        column.addStretch(1)

        area = QScrollArea()
        area.setObjectName('cwScroll')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(side)
        area.setMinimumWidth(460)
        row.addWidget(area, 5)

    def _slider(self, layout, title, key, low, high, suffix):
        row = compact_slider(title, key, low, high, suffix, 84, (78, 28),
                             moved=lambda value, field=key: self._filling or self.controller.preview(
                                 dict(self.controller.current(), **{field: value})),
                             done=lambda field=key: self._filling or self.controller.update(
                                 '章节进度条位置', **{field: self._value(field)}))
        row.setFixedHeight(34)
        layout.addWidget(row)
        self._rows.append(row)
        return row

    def _value(self, key):
        return next(row.spin.value() for row in self._rows if row.key == key)

    # ---- the boundaries
    def chapters(self):
        return self.wizard.shown(2)['chapters']

    def spans(self, indexes):
        chapters = self.chapters()
        if not chapters:
            return []
        end = max(self.controller.duration_ms(), chapters[-1]['end_ms'])
        spans = []
        for index in indexes:
            if not 0 <= index < len(chapters):
                continue
            moment = chapters[index]['start_ms']
            before = 0 if index == 0 else AROUND_MS
            spans.append((index, moment, max(0, moment - before), min(end, moment + AROUND_MS)))
        return spans

    def play_one(self):
        if self.player.state != 'idle':
            self.player.stop()
            return
        self.player.start(self.spans([self.boundary]))

    def play_all(self):
        if self.player.state != 'idle':
            self.player.stop()
            return
        self.player.start(self.spans(range(1, len(self.chapters()))))

    def play_chapter(self, index):
        if index >= 1:
            self.boundary = index
        self.player.start(self.spans([index]))

    def step_boundary(self, delta):
        chapters = self.chapters()
        if len(chapters) < 2:
            return
        self.boundary = max(1, min(len(chapters) - 1, self.boundary + delta))
        self.seen.add(chapters[self.boundary]['id'])
        self.wizard.seek(chapters[self.boundary]['start_ms'])

    def _strip_picked(self, index):
        chapters = self.chapters()
        if 0 <= index < len(chapters):
            if index >= 1:
                self.boundary = index
            self.wizard.seek(chapters[index]['start_ms'])

    def _looked(self, index):
        chapters = self.chapters()
        if 0 <= index < len(chapters):
            self.seen.add(chapters[index]['id'])

    def _moved(self):
        words = self._playing_words()
        self.preview.badge = words
        if words:
            self.where.setText(html.escape(words))
        self.strip.head = self.wizard.time_ms
        self.strip.update()
        self.preview.update()

    def _playing_words(self) -> str:
        span = self.player.span()
        if span is None:
            return ''
        index, _moment, start, end = span
        if self.player.state == 'loading':
            return tr('正在取画面…')
        name = tr('开头') if index == 0 else tr('分界 {a}→{b}', a=index, b=index + 1)
        return tr('▶ 正在播 {name}（{start} – {end}）', name=name, start=format_ms(start), end=format_ms(end))

    # ---- edits
    def _avoid_toggled(self, on):
        if self._filling:
            return
        self.controller.commit(dict(self.controller.stored(), avoid_captions=bool(on)),
                               '自动避开字幕' if on else '关闭自动避开字幕')

    def make_room_clicked(self):
        """「让开字幕」: 「自动避开字幕」 on, which moves the bar off the captions as it is written."""
        self.controller.commit(dict(self.controller.stored(), avoid_captions=True), '让开字幕')

    def _back_to_look(self):
        self.wizard.go(1)
        self.wizard.look.close_tuning()

    # ---- showing
    def entered(self):
        from .chapter_plan_ai import chapter_at
        chapters = self.chapters()
        current = chapter_at(chapters, self.wizard.time_ms) if chapters else -1
        self.boundary = max(1, current)

    def left(self):
        self.player.stop()

    def info(self) -> str:
        return tr('预览和导出的成片一样；这里的改动马上写进工程，每一步都能撤销。')

    def check(self, setting) -> tuple[str, str, str]:
        """(tone, a few words for the card's corner, the notice's sentence) of 「压没压字幕」."""
        wizard = self.wizard
        if not wizard.cues:
            return '', tr('没有字幕'), ''
        if wizard.caption_boxes is None:
            return '', tr('正在量字幕…'), ''
        if not setting['chapters']:
            return '', tr('还没有章节'), ''
        hits = placement.collisions(setting, wizard.caption_boxes, *wizard.film_size)
        if not hits:
            return 'good', tr('✓ 不压字幕'), ''
        short = tr('压住 {count} 处字幕', count=len(hits))
        if setting['avoid_captions']:
            return 'bad', short, tr('画面里红框那 {count} 句被条压住，附近找不到不压字幕的位置：把条调细一点，'
                                    '或者标题改成「只显示当前章节」。', count=len(hits))
        return 'bad', short, tr('画面里红框那 {count} 句被条压住。点「让开字幕」，条挪到最近不压字幕的地方。',
                                count=len(hits))

    def _how(self, setting, tone) -> str:
        """The short note beside 「自动避开字幕」: where the bar is from the captions."""
        wizard = self.wizard
        if not wizard.cues:
            return tr('这个工程没有字幕，不用避开')
        if wizard.caption_boxes is None:
            return tr('正在量字幕的位置…')
        gap = placement.clearance(setting, wizard.caption_boxes, *wizard.film_size)
        near = ''
        if gap is not None and gap[0] > 0:
            px = round(gap[0] * 1080 / max(1, wizard.film_size[1]))
            near = tr('条在字幕上方 {px} px', px=px) if gap[1] == 'above' else tr('条在字幕下方 {px} px', px=px)
        if not setting['avoid_captions']:
            return tr('关着：条照你摆的位置放') + ('；' + near if near and tone != 'bad' else '')
        if tone == 'bad':
            return tr('开着，但附近没有不压字幕的位置')
        return (near + '；' if near else '') + tr('字幕变长时跟着让开')

    def refresh(self):
        from .chapter_plan_ai import chapter_at
        from .chapter_wizard_look import QUICK_PLAYHEADS, look_name
        wizard = self.wizard
        setting = wizard.shown(2)
        chapters = setting['chapters']
        playing = self.player.state != 'idle'
        self._filling = True
        try:
            self.position.setCurrentIndex(max(0, self.position.findData(setting['position'])))
            self.avoid.setChecked(setting['avoid_captions'])
            for row in self._rows:
                if not row.spin.hasFocus():
                    row.spin.setValue(float(setting[row.key]))
                    row.sync()
        finally:
            self._filling = False
        self.avoid.setEnabled(bool(wizard.cues))
        custom = setting['position'] == 'custom'
        self.edge_row.setVisible(not custom)
        self.y_row.setVisible(custom)
        tone, short, words = self.check(setting)
        self.tag.setText(short)
        _repolish(self.tag, tone=tone or 'info')
        self.alert.setVisible(tone == 'bad')
        self.alert_title.setText(short.replace('压住', tr('压住了'), 1) if tone == 'bad' else '')
        self.result.setText(words)
        self.make_room.setVisible(tone == 'bad' and not setting['avoid_captions'])
        self.how.setText(self._how(setting, tone))
        self.off_row.setVisible(not setting['enabled'])

        count = len(chapters)
        ids = [row['id'] for row in chapters]
        looked = sum(1 for identity in ids[1:] if identity in self.seen)
        self.boundary = max(1, min(count - 1, self.boundary)) if count > 1 else 1
        self.rows.seen = self.seen
        self.rows.current = chapter_at(chapters, wizard.time_ms) if chapters else -1
        self.rows.refresh(chapters)
        self.rows_tag.setText(tr('{count} 章 · 分界看过 {seen} / {total}', count=count, seen=looked, total=count - 1)
                              if count > 1 else tr('{count} 章', count=count))
        for button in (self.prev_button, self.next_button):
            button.setEnabled(count > 1 and not playing)
        self.prev_button.setEnabled(self.prev_button.isEnabled() and self.boundary > 1)
        self.next_button.setEnabled(self.next_button.isEnabled() and self.boundary < count - 1)
        single = playing and len(self.player.spans) == 1
        bind_text(self.play_button, '停' if single else '播分界前后 3 秒')
        set_glyph(self.play_button, 'stop' if single else 'play')
        self.play_button.setEnabled(count > 1 and (single or not playing))
        every = playing and not single
        bind_text(self.all_button, '停' if every else '连播 {count} 个分界（{seconds} 秒）',
                  count=max(0, count - 1), seconds=max(0, count - 1) * 2 * AROUND_MS // 1000)
        set_glyph(self.all_button, 'stop' if every else 'all')
        self.all_button.setEnabled(count > 2 and (not playing or not single))
        if playing:
            self.where.setText(html.escape(self._playing_words()))
        elif count > 1:
            before = html.escape(chapters[self.boundary - 1]['title'] or str(self.boundary))
            after = html.escape(chapters[self.boundary]['title'] or str(self.boundary + 1))
            self.where.setText(tr('分界 {index} / {total}：{before} → <b>{after}</b>', index=self.boundary,
                                  total=count - 1, before=before, after=after))
        else:
            self.where.setText(tr('只有 1 章，没有分界。') if count else tr('还没有章节：先在第 ① 步分章。'))
        self.preview.badge = self._playing_words()
        self.preview.quiet = playing
        end = max(self.controller.duration_ms(), chapters[-1]['end_ms'] if chapters else 0)
        self.strip.seen_edges = {index for index in range(1, count) if ids[index] in self.seen}
        self.strip.current_edge = self.boundary if count > 1 else -1
        self.strip.set_state(chapters, end, wizard.time_ms, -1)
        self.span_label.setText(f'0:00 – {format_ms(end // 1000 * 1000)}')
        self.summary.setText(self._summary(count, looked, tone))

        values = looks.current_values(setting)
        self.look_picture.setPixmap(_rounded(looks.thumbnail(values, 150, 48)))
        self.look_name.setText(tr(look_name(setting, wizard.look.mine)))
        title = dict((value, label) for label, value in TITLE_LABELS).get(setting['title_mode'], '')
        kind = setting['playhead']
        if kind == 'image':
            kind = 'bunny' if setting['playhead_image'] in bar.BUILTIN_IMAGES else 'image'
        head = dict((value, label) for label, value in QUICK_PLAYHEADS).get(kind) or PLAYHEAD_NAMES.get(kind, '')
        self.look_summary.setText(tr('条高 {height} px · {title} · {head}', height=int(setting['height']),
                                     title=tr(title), head=tr(head).rstrip('…')))
        self.preview.update()

    def _summary(self, count, looked, tone) -> str:
        """The line under the whole film: how many boundaries were looked at, and the captions."""
        from .chapter_wizard import _theme
        theme = _theme()
        if count < 2:
            return ''
        seen = tr('{total} 个分界看过 {seen} 个', total=count - 1, seen=looked)
        if tone == 'bad':
            return f'<span style="color:{theme.danger}">⚠</span>&nbsp; ' + html.escape(seen + tr('；条压住了字幕。'))
        tail = tr('，都没压字幕。') if tone == 'good' else '。'
        return f'<span style="color:{theme.success}">✓</span>&nbsp; ' + html.escape(seen + tail)

    def closing(self):
        self.player.stop(refetch=False)
