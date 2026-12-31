"""「章节进度条」: its card on the 视频 page, its controller and the chapter strip of the 章节向导.

2026-12-09 (user): chapters with titles over the picture, a bar that fills as the film plays, and a
playhead of the user's choosing (a shape, or a PNG / WebP / GIF). ``playback.chapter_progress_bar``
draws it for the preview and for every export. The setting lives in
``project.studio_state['chapter_bar']``; every change is one undo step, and what is being dragged
shows in the preview before it is committed.

2026-12-09 (user, second round): whole looks (now the wizard's step ②, ``chapter_wizard_look``),
pictures for the bar, segment shapes and fills, a glow, an outline, a plate colour, and a text /
emoji or 兔白 playhead beside the user's own picture.

2026-12-10: the hand settings live in the 章节向导 — the place, the check and each chapter's times and
colour in step ③ (``chapter_wizard_place``), the look's own settings in step ②'s 「更多细调」
(``chapter_bar_tuning``).
"""
from __future__ import annotations

from copy import deepcopy
import re
import uuid

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QUndoCommand
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from ..i18n import bind_text, tr
from ..playback import chapter_progress_bar as bar

POSITION_LABELS = (('底部', 'bottom'), ('顶部', 'top'), ('自定义', 'custom'))
PLATE_LABELS = (('半透明', 'tint'), ('玻璃', 'glass'), ('无底板', 'none'))
TITLE_LABELS = (('标题在条上方', 'above'), ('标题嵌在条内', 'inside'), ('只显示当前章节', 'current'), ('不显示标题', 'none'))
PLAYHEAD_LABELS = (('发光圆点', 'dot'), ('竖线', 'line'), ('胶囊', 'capsule'), ('三角箭头', 'triangle'),
                   ('图片', 'image'), ('文字或表情', 'text'), ('不显示', 'none'))
SHAPE_LABELS = (('圆角', 'round'), ('斜切', 'slant'), ('箭头', 'arrow'), ('串珠', 'beads'))
FILL_LABELS = (('实心', 'solid'), ('条纹', 'stripes'), ('描边', 'outline'))
FIT_LABELS = (('拉伸铺满', 'stretch'), ('平铺重复', 'tile'))
MIN_CHAPTER_MS = 200


def format_ms(ms) -> str:
    ms = max(0, int(ms))
    minutes, rest = divmod(ms, 60000)
    hours, minutes = divmod(minutes, 60)
    seconds = f'{rest / 1000:06.3f}'.rstrip('0').rstrip('.')
    if '.' not in seconds and len(seconds) < 2:
        seconds = seconds.zfill(2)
    elif '.' in seconds and seconds.index('.') < 2:
        seconds = seconds.zfill(len(seconds) + 2 - seconds.index('.'))
    return f'{hours}:{minutes:02d}:{seconds}' if hours else f'{minutes}:{seconds}'


def parse_ms(text) -> int | None:
    """``1:05``, ``1:05.25``, ``0:01:05``, ``65.25`` (seconds) → milliseconds; None for anything else."""
    text = str(text or '').strip().replace('：', ':')
    if not re.fullmatch(r'\d+(?::\d+){0,2}(?:\.\d+)?', text):
        return None
    parts = text.split(':')
    seconds = float(parts[-1])
    for index, part in enumerate(reversed(parts[:-1])):
        seconds += int(part) * 60 ** (index + 1)
    return int(round(seconds * 1000))


class ChapterBarCommand(QUndoCommand):
    def __init__(self, page, after, label='章节进度条'):
        super().__init__(tr(label))
        self.page, self.project = page, page.project
        self.had = bar.KEY in self.project.studio_state
        self.before = deepcopy(self.project.studio_state.get(bar.KEY))
        self.after = deepcopy(after)

    def _apply(self, value, present=True):
        from ..projects.studio_runtime_state import DirtyDomain
        from ..timeline.studio_commands import _commit_mutation

        def mutate():
            if present:
                self.project.studio_state[bar.KEY] = deepcopy(value)
            else:
                self.project.studio_state.pop(bar.KEY, None)

        _commit_mutation(self.project, action_id='chapter_bar',
                         dirty=DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.AUTOSAVE,
                         cue_ids=(), studio_state_keys=(bar.KEY,), changed=None,
                         snapshot_cues=False, mutate=mutate)
        controller = getattr(self.page, 'chapter_bar', None)
        if controller is not None and self.page.project is self.project:
            controller.stored_changed()

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before, present=self.had)


class ChapterBar(QObject):
    """``page.chapter_bar``: the project's setting, the value under the hand, and the views showing it."""

    changed = Signal()
    film_edited = Signal(object)            # a cut took the chapters along: the setting now

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.dragging = None
        self._known = getattr(page, 'project', None), self.stored()        # what the views were last told
        # 章节向导 (2026-12-10): while it is open and knows where the captions are, a setting with
        # 「自动避开字幕」 on is moved off them before it is written (``chapter_bar_placement``).
        self.adjust = None

    # ---- values
    def stored(self) -> dict:
        project = getattr(self.page, 'project', None)
        return bar.of_project(project) if project is not None else bar.normalized(None)

    def current(self) -> dict:
        """What the preview shows now: the value being dragged, else the project's."""
        return self.dragging if self.dragging is not None else self.stored()

    def duration_ms(self) -> int:
        project = getattr(self.page, 'project', None)
        if project is None:
            return 0
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        try:
            return int(timeline_duration_ms(project))
        except Exception:  # noqa: BLE001 - an odd project only loses the default length
            return 0

    def playhead_ms(self) -> int:
        timeline = getattr(self.page, 'timeline', None)
        return int(getattr(timeline, 'playhead_ms', 0) or 0)

    # ---- edits
    def preview(self, value):
        if getattr(self.page, 'project', None) is None:
            return
        self.dragging = bar.normalized(value)
        self.changed.emit()
        self._repaint()

    def commit(self, value, label='章节进度条'):
        if getattr(self.page, 'project', None) is None:
            return
        after = bar.normalized(value)
        if self.adjust is not None and after['avoid_captions']:
            after = bar.normalized(self.adjust(after))
        if after == self.stored():
            if self.dragging is not None:
                self.stored_changed()
            return
        self.dragging = None
        self.page.undo_stack.push(ChapterBarCommand(self.page, after, label))     # redo() refreshes the views

    def stored_changed(self):
        self.dragging = None
        self._known = self.page.project, self.stored()
        self.changed.emit()
        self._repaint()

    def project_changed(self):
        """Another project is open: the views show its setting (the compositor asks by itself)."""
        self.dragging = None
        self._known = self.page.project, self.stored()
        self.changed.emit()

    def history_moved(self):
        """An edit was made, undone or redone. One that cut the film moved the chapters without telling the views."""
        project, before = self._known
        self._known = getattr(self.page, 'project', None), self.stored()
        if project is not None and project is self._known[0] and before != self._known[1]:
            self.film_edited.emit(self._known[1])
            if self.dragging is None:
                self.changed.emit()

    def _repaint(self):
        page = self.page
        timeline = getattr(page, 'timeline', None)
        if timeline is not None and hasattr(page, '_sync_video_compositor') and getattr(page, 'project', None) is not None:
            page._sync_video_compositor(int(timeline.playhead_ms))

    def update(self, label='章节进度条', **changes):
        self.commit(dict(self.current(), **changes), label)

    def set_chapters(self, chapters, label):
        self.update(label, chapters=bar.clean_chapters(chapters))

    # ---- chapters
    def default_chapters(self) -> list[dict]:
        """For a bar switched on without chapters: the timeline markers, else the main track's cuts, else one."""
        duration = self.duration_ms()
        project = self.page.project
        from ..timeline.studio_edit_sequence import sequence_of
        chapters = bar.from_markers(sequence_of(project).markers, duration)
        if not chapters:
            cuts = bar.main_track_cuts(project)
            chapters = bar.from_cuts(cuts, duration) if len(cuts) > 2 else []
        if not chapters and duration > 0:
            chapters = [dict(id=uuid.uuid4().hex[:12], start_ms=0, end_ms=duration, title=tr('第 1 章'))]
        return chapters

    def set_enabled(self, on):
        setting = self.current()
        changes = dict(enabled=bool(on))
        if on and not setting['chapters']:
            changes['chapters'] = self.default_chapters()
        self.update('打开章节进度条' if on else '关闭章节进度条', **changes)


class ChapterStrip(QWidget):
    """The chapters side by side over the whole film: drag a shared edge, double-click to jump there.
    Step ③ marks the boundaries looked at (``seen_edges``: chapter indexes whose start was seen) and the
    one its buttons are on (``current_edge``); there it is drawn as the draft's ruler (``ruler``):
    numbered segments in each chapter's colour, a dark line on every boundary, ✓ / ▶ / • over them."""

    dragged = Signal(object)        # chapters while an edge moves
    released = Signal(object)       # chapters when it is let go
    picked = Signal(int)
    jump = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('chapterStrip')
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.chapters, self.duration, self.head, self.selected = [], 0, 0, -1
        self.seen_edges, self.current_edge = set(), -1
        self.ruler = False
        self._edge = None

    def set_state(self, chapters, duration, head, selected):
        self.chapters = [dict(row) for row in chapters]
        self.duration, self.head, self.selected = int(duration), int(head), int(selected)
        self.update()

    def _span(self):
        end = max([self.duration] + [row['end_ms'] for row in self.chapters])
        return max(1, end)

    def _x(self, ms):
        return 6 + (self.width() - 12) * ms / self._span()

    def _ms(self, x):
        return int(round((x - 6) / max(1, self.width() - 12) * self._span()))

    def _edge_at(self, x):
        for index in range(len(self.chapters) - 1):
            left, right = self.chapters[index], self.chapters[index + 1]
            if left['end_ms'] == right['start_ms'] and abs(self._x(left['end_ms']) - x) <= 5:
                return index
        return None

    def paintEvent(self, event):
        if self.ruler:
            self._paint_ruler()
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        top, height = 6., self.height() - 12.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(127, 127, 127, 40))
        painter.drawRoundedRect(QRectF(6, top, self.width() - 12, height), 6, 6)
        font = QFont(self.font())
        font.setPixelSize(11)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        for index, row in enumerate(self.chapters):
            left, right = self._x(row['start_ms']) + 1, self._x(row['end_ms']) - 1
            rect = QRectF(left, top, max(2., right - left), height)
            colour = QColor(row.get('color') or ('#ff5c8a' if index % 2 == 0 else '#c94d78'))
            colour.setAlpha(220 if index == self.selected else 150)
            path = QPainterPath()
            path.addRoundedRect(rect, 5, 5)
            painter.fillPath(path, colour)
            if index == self.selected:
                painter.strokePath(path, QPen(palette.highlightedText().color(), 2))
            painter.setPen(QColor('#ffffff'))
            text = metrics.elidedText(row['title'] or f'{index + 1}', Qt.TextElideMode.ElideRight, rect.width() - 8)
            painter.drawText(rect.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            painter.setPen(Qt.PenStyle.NoPen)
        for index in range(1, len(self.chapters)):
            if index != self.current_edge and index not in self.seen_edges:
                continue
            x = self._x(self.chapters[index]['start_ms'])
            if index == self.current_edge:
                painter.setPen(QPen(QColor('#fff3cf'), 2))
                painter.drawLine(QPointF(x, top - 3), QPointF(x, top + height + 3))
            if index in self.seen_edges:
                mark = QRectF(x - 7, top - 5, 14, 14)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor('#8fd08a'))
                painter.drawEllipse(mark)
                painter.setPen(QColor('#1d2a1d'))
                painter.drawText(mark, Qt.AlignmentFlag.AlignCenter, '✓')
        x = self._x(min(self.head, self._span()))
        painter.setPen(QPen(QColor('#ffd166'), 2))
        painter.drawLine(QPointF(x, 2), QPointF(x, self.height() - 2))
        painter.end()

    def _paint_ruler(self):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, height = 18., 30.
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        painter.setPen(Qt.PenStyle.NoPen)
        for index, row in enumerate(self.chapters):
            left, right = self._x(row['start_ms']) + 1, self._x(row['end_ms']) - 1
            rect = QRectF(left, top, max(2., right - left), height)
            colour = QColor(row.get('color') or '#e86a8e')
            colour.setAlphaF(1. if index == self.selected else .78)
            path = QPainterPath()
            path.addRoundedRect(rect, 6, 6)
            painter.fillPath(path, colour)
            if index == self.selected:
                painter.strokePath(path, QPen(QColor('#fff3cf'), 2))
            if rect.width() > 14:
                text = metrics.elidedText(f"{index + 1} {row['title']}".strip(), Qt.TextElideMode.ElideRight,
                                          rect.width() - 12)
                painter.setPen(QColor('#2a1018'))
                painter.drawText(rect.adjusted(6, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                                 text)
                painter.setPen(Qt.PenStyle.NoPen)
        small = QFont(font)
        small.setPixelSize(11)
        painter.setFont(small)
        for index in range(1, len(self.chapters)):
            x = self._x(self.chapters[index]['start_ms'])
            current = index == self.current_edge
            painter.fillRect(QRectF(x - 1, top - 4, 2, height + 8), QColor('#fff3cf' if current else '#1d1a17'))
            seen = index in self.seen_edges
            mark = QRectF(x - 9, 0, 18, 15)
            if seen or current:
                painter.setPen(QColor('#a8d6a2' if seen else '#ffe2a0'))
                painter.drawText(mark, Qt.AlignmentFlag.AlignCenter, '✓' if seen else '▶')
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor('#7d7666'))
                painter.drawEllipse(QPointF(x, 7.5), 2, 2)
        x = self._x(min(self.head, self._span()))
        painter.fillRect(QRectF(x - 1, top - 8, 2, height + 16), QColor('#f08f78'))
        mono = QFont('JetBrains Mono')
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPixelSize(12)
        painter.setFont(mono)
        painter.setPen(QColor('#a59d89'))
        span = self._span()
        step = next((ms for ms in (10_000, 30_000, 60_000, 120_000, 300_000, 600_000, 900_000, 1_800_000, 3_600_000)
                     if span / ms <= 5), 7_200_000)
        line = QRectF(0, top + height + 4, 0, 16)
        marks = [(ms, format_ms(ms)) for ms in range(0, span, step) if span - ms > step * .45]
        for at, (ms, words) in enumerate(marks + [(span, format_ms(span // 1000 * 1000))]):
            x = self._x(ms)
            if at == 0:
                rect, align = QRectF(x, line.y(), 80, 16), Qt.AlignmentFlag.AlignLeft
            elif ms == span:
                rect, align = QRectF(x - 80, line.y(), 80, 16), Qt.AlignmentFlag.AlignRight
            else:
                rect, align = QRectF(x - 40, line.y(), 80, 16), Qt.AlignmentFlag.AlignHCenter
            painter.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter, words)
        painter.end()

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self._edge is not None:
            index = self._edge
            low = self.chapters[index]['start_ms'] + MIN_CHAPTER_MS
            high = self.chapters[index + 1]['end_ms'] - MIN_CHAPTER_MS
            ms = max(low, min(high, self._ms(x)))
            self.chapters[index]['end_ms'] = self.chapters[index + 1]['start_ms'] = ms
            self.update()
            self.dragged.emit([dict(row) for row in self.chapters])
            return
        self.setCursor(Qt.CursorShape.SplitHCursor if self._edge_at(x) is not None else Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        x = event.position().x()
        self._edge = self._edge_at(x)
        if self._edge is None:
            ms = self._ms(x)
            index = next((i for i, row in enumerate(self.chapters) if row['start_ms'] <= ms < row['end_ms']), -1)
            if index >= 0:
                self.picked.emit(index)

    def mouseReleaseEvent(self, event):
        if self._edge is not None:
            self._edge = None
            self.released.emit([dict(row) for row in self.chapters])

    def mouseDoubleClickEvent(self, event):
        ms = self._ms(event.position().x())
        index = next((i for i, row in enumerate(self.chapters) if row['start_ms'] <= ms < row['end_ms']), -1)
        if index >= 0:
            self.jump.emit(self.chapters[index]['start_ms'])


def chapter_bar(page) -> ChapterBar:
    controller = getattr(page, 'chapter_bar', None)
    if controller is None:
        controller = page.chapter_bar = ChapterBar(page)
    return controller


def build_chapter_bar_card(page, layout) -> None:
    """The 视频 page's entry: a switch, what the bar holds now and the button that opens the 章节向导.

    Open by default at the bottom of 视频, with the wizard and shortcut visible.
    """
    from ..design.soft_widgets import FoldCard
    from ..design.ui_widgets import SwitchControl
    controller = chapter_bar(page)
    switch = SwitchControl('')
    switch.setObjectName('chapter_bar_card_switch')
    bind_text(switch, '在画面上显示章节进度条', property='accessibleName')
    card = FoldCard('章节进度条', expanded=True, trailing=switch)
    card.setObjectName('chapterBarCard')
    card.setProperty('summaryWhenOpen', True)       # 「7 章 · 底部」 beside the title while open too
    card.set_expanded(True, notify=False)
    page.chapter_bar_card, page.chapter_bar_switch = card, switch
    hint = QLabel()
    hint.setObjectName('softMeta')
    hint.setWordWrap(True)
    card.body_layout.addWidget(hint)
    row = QHBoxLayout()
    row.setSpacing(8)
    edit = QPushButton()
    edit.setObjectName('chapter_bar_open_wizard')
    edit.setProperty('softRole', 'primary')
    edit.setCursor(Qt.CursorShape.PointingHandCursor)
    bind_text(edit, '打开章节向导')
    edit.clicked.connect(lambda: _open_wizard(page))
    page.chapter_bar_edit_button = edit
    row.addWidget(edit, 1)
    key = QLabel()
    key.setObjectName('softMeta')
    row.addWidget(key)
    card.body_layout.addLayout(row)
    filling = []

    def show_key(sequence):
        from .shortcut_registry import display
        key.setText(display(sequence) if sequence else '')
        key.setVisible(bool(sequence))
        edit.setToolTip(tr('分章、外观、位置三步（{key}）', key=display(sequence)) if sequence
                        else tr('分章、外观、位置三步'))

    from .shortcut_registry import keep_keys
    keep_keys({'chapter_wizard': show_key}, owner=card)

    def show():
        setting = controller.current()
        filling.append(True)
        try:
            switch.setChecked(setting['enabled'])
        finally:
            filling.pop()
        count = len(setting['chapters'])
        position = dict(POSITION_LABELS_REVERSED)[setting['position']]
        titles = [row['title'] for row in setting['chapters'] if row.get('title')]
        if setting['enabled']:
            card.set_summary('{count} 章 · {position}', count=count, position=tr(position))
            if titles:
                bind_text(hint, '{count} 章：{titles}', count=count,
                          titles=' · '.join(titles[:3]) + (' …' if len(titles) > 3 else ''))
            else:
                bind_text(hint, '画面上有 {count} 章的进度条，预览和成片一样。', count=count)
        else:
            card.set_summary('关')
            if count:
                bind_text(hint, '{count} 章，关着：画面上不显示。', count=count)
            else:
                bind_text(hint, '让 AI 读字幕分章，再挑外观和位置；画面上显示章节标题和播放进度。')

    switch.toggled.connect(lambda on: filling or controller.set_enabled(on))
    controller.changed.connect(show)
    # The page can be built before a project opens: the card reads the project again whenever it
    # comes into view and whenever the undo history moves (a project opening clears it).
    card.installEventFilter(_OnShow(card, show))
    stack = getattr(page, 'undo_stack', None)
    if stack is not None:
        getattr(stack, 'documentIndexChanged', stack.indexChanged).connect(lambda _index: (controller.history_moved(), show()))
    page._refresh_chapter_bar_card = show
    show()
    layout.addWidget(card)


class _OnShow(QObject):
    def __init__(self, parent, callback):
        super().__init__(parent)
        self.callback = callback

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Show:
            self.callback()
        return False


POSITION_LABELS_REVERSED = tuple((value, label) for label, value in POSITION_LABELS)


def _open_wizard(page):
    from .chapter_wizard import open_chapter_wizard
    open_chapter_wizard(page)
