"""「改了什么」 in the 「AI 剪辑」 window (2026-12-22): every edit of the AI's, one under the other.

A row says when, what and why, and has 「撤掉」. A click goes there: the playhead moves and the clip is selected. The rows
come from the project's own table (``edit_ledger``) and are read again after every step on the undo stack, once per turn
of the event loop and only while somebody can see them.

「撤掉」 on something the person changed since does not touch the timeline: the button becomes 「连我改的一起撤」 with what
they changed beside it, and goes back by itself. What was taken back stays in the list in grey.

A table of two columns that paints itself: the edit, and its button, so that a screen reader finds both by name.
"""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QKeySequence, QPainter, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QAbstractItemView, QFrame, QHeaderView, QStyledItemDelegate, QTableView

from ..design.app_events import listen, unlisten
from ..design.page_paint import draw_glyph
from ..i18n import tr
from ..timeline import ai_review as ar
from ..timeline import edit_ledger as el
from ..timeline.edit_ledger_commands import NEWER, withdraw_command
from ..timeline.studio_selection import ClipSelection, expand_linked_selection
from ..timeline.studio_transitions import transition_records
from .ai_cut_ui import ShotBoard, _elide, _font, _look, refresh_page
from .shape_card_widgets import _hover
from .studio_transition_ui import show_properties

ROW, EDGE, WHEN, BUTTON = 70, 14, 66, 28          # a row's height, its margins, the time's width, the button's height
NARROW, TALL = 560, 88                            # a list narrower than this has room for the reason only in two lines
ROLE = Qt.ItemDataRole.UserRole


def moment(ms) -> str:
    """``1:22.4``, from an hour on ``1:01:22.4``."""
    tenths = round(max(0, ms) / 100)
    minutes, rest = tenths // 600, f'{tenths % 600 // 10:02}.{tenths % 10}'
    return f'{minutes // 60}:{minutes % 60:02}:{rest}' if minutes >= 60 else f'{minutes}:{rest}'


def listed(project, film=None) -> list:
    """``edit_ledger.rows``, each text on one line. ``film``: the project's ``capture`` when the caller has it."""
    return [dict(row, what=' '.join(row['what'].split()), why=' '.join(row['why'].split())) for row in el.rows(project, state=film)]


def in_two(font, text, width) -> list:
    """``text`` over one or two lines of ``width``; the second takes all that is left."""
    layout, option = QTextLayout(text, font), QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.beginLayout()
    line = layout.createLine()
    if line.isValid():
        line.setLineWidth(max(1, width))
    ends = line.textLength() if line.isValid() else 0
    layout.endLayout()
    return [part for part in (text[:ends].rstrip(), text[ends:].strip()) if part]


def _deleted(row) -> bool:
    return el.WORDS['gone'] in row['hand'].split('、')


def mark(row) -> str:
    """What the person did to it since, as it stands beside the edit."""
    if not row['hand'] or row['gone']:
        return ''
    if _deleted(row):
        return tr('你删掉了一部分')
    return tr('你改过：{what}', what='、'.join(tr(word) for word in row['hand'].split('、')))


def instead(row) -> str:
    """What stands in the button's place when the row has none; '' when it has one."""
    if row['gone']:
        return tr('你删掉了')
    if row['off']:
        return tr('AI 后来删掉了')
    return {'withdrawn': tr('已撤掉'), 'fixed': tr('只能用 Ctrl+Z 退回'), 'old': tr('太久以前，只能手动改')}.get(row['state'], '')


def withdrawal(project, row, force=False) -> tuple:
    """``(command, why not, whether only the person's own later changes are in the way)`` of taking ``row`` back;
    ``force`` takes those too."""
    try:
        command, result = withdraw_command(project, [row['id']], force=force)
        reason = '' if command is not None else str(result['kept'][0][1])
    except ValueError as error:
        command, reason = None, str(error)
    # Asks only when the person's own changes are in the way (``edit_ledger.told``); else it is a reason to read.
    return command, tr(reason) if reason else '', not force and reason.startswith('你后来')


def go_to(page, row) -> None:
    """The playhead to the edit, and its clip or sound selected as a click on the timeline does; when nothing of it is on
    the timeline only the playhead moves."""
    project, timeline = page.project, page.timeline
    page._seek(row['start_ms'] / 1000)
    if any(record['id'] in row['transitions'] for record in transition_records(project)):
        timeline._publish_clip_selection(ClipSelection())
        show_properties(page, row['transitions'][0])
        return
    pieces = [piece for identity in row['clips'] for piece in el.family(project, identity)]
    if pieces:                      # a clip that was cut since: the piece at that moment
        track, clip = next((piece for piece in pieces if piece[1].timeline_in_ms <= row['start_ms'] < piece[1].timeline_out_ms),
                           pieces[0])
        timeline.selected_segment_ids = {clip.id}
        timeline.video_clip_selected.emit(track.id, clip.id)
        timeline.update()
        return
    for identity in row['clips']:
        track = next((track for track in project.audio_tracks if any(clip.id == identity for clip in track.clips)), None)
        if track is not None:
            timeline.selected_audio_track_id = track.id
            timeline._publish_clip_selection(expand_linked_selection(project, ClipSelection(audio_ids={identity})))
            return


class _Rows(QAbstractTableModel):
    """The rows as the view and a screen reader see them; the second column is the button."""

    def __init__(self, view):
        super().__init__(view)
        self.view, self.rows = view, []

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802, B008 - Qt override
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802, B008 - Qt override
        return 0 if parent.isValid() else 2

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == ROLE:
            return row
        if role == Qt.ItemDataRole.AccessibleTextRole:
            parts = ([moment(row['start_ms']), row['what'], row['why'], mark(row), self.view.shut(row)] if index.column() == 0 else
                     [instead(row) or f'{self.view.label(row)}：{row["what"]}', self.view.reason(row)])
            return '，'.join(str(part) for part in parts if part)
        if role == Qt.ItemDataRole.ToolTipRole:
            head = f'{row["shot"]}  {moment(row["start_ms"])}–{moment(row["end_ms"])}'.strip()
            return '\n'.join(str(part) for part in (head, row['what'], row['why'], mark(row), self.view.shut(row)) if part)
        return None


class _RowPainter(QStyledItemDelegate):
    def paint(self, painter, option, index):
        view, row, c = self.parent(), index.data(ROLE), _look()
        whole = QRectF(0, option.rect.top(), view.viewport().width(), option.rect.height())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(option.rect)                    # both columns draw the same ground, each its own part
        self._ground(painter, whole.adjusted(0, 2, -8, -2), view, index.row(), c)
        # The text runs up to what stands at the right of this very row, also into the second column.
        self._edit(painter, QRectF(whole.left(), whole.top(), view.free(index.row()), whole.height()), view, row, c)
        if index.column() == 1:
            self._button(painter, view, index.row(), row, c)
        painter.restore()

    @staticmethod
    def _ground(painter, rect, view, number, c):
        if number == view.currentIndex().row():
            painter.setPen(QPen(QColor(c.bd2), 1) if view.hasFocus() else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c.raised))
            painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 11, 11)
        elif number == view.under[0]:
            _hover(painter, rect, 11, c)

    @staticmethod
    def _edit(painter, rect, view, row, c):
        past = row['gone'] or row['off'] or row['state'] == 'withdrawn'
        ink, quiet = QColor(c.mu if past else c.tx), QColor(c.mu if past else c.tx2)
        middle = Qt.AlignmentFlag.AlignVCenter
        painter.setPen(quiet)
        reason, right = view.reason(row), rect.right() - EDGE
        if reason:
            painter.setFont(_font(12))
            wide = min(QFontMetrics(painter.font()).horizontalAdvance(reason) + 2, rect.width() / 2)
            painter.drawText(QRectF(right - wide, rect.top(), wide, rect.height()), middle | Qt.AlignmentFlag.AlignRight,
                             _elide(painter, reason, wide))
            right -= wide + EDGE
        said = [row['why']] if row['why'] else []
        if said and view.narrow():
            said = in_two(_font(13), row['why'], right - rect.left() - EDGE - WHEN)
        left, top = rect.left() + EDGE, rect.center().y() - 11 - (13, 21)[len(said) - 1] * bool(said)
        painter.setFont(_font(13))
        painter.drawText(QRectF(left, top, WHEN, 22), middle, moment(row['start_ms']))
        if row['locked']:
            draw_glyph(painter, 'fa5s.lock', c.tx2, QPointF(left + 6, top + 35), 11)
            painter.setPen(quiet)
        left += WHEN
        changed, small = '' if reason else mark(row), _font(11, True)
        beside = min(QFontMetrics(small).horizontalAdvance(changed) + 26, (right - left) / 2) if changed else 0
        painter.setFont(_font(14, True))
        painter.setPen(ink)
        what = _elide(painter, row['what'], right - left - beside)
        painter.drawText(QRectF(left, top, right - left, 22), middle, what)
        if changed:
            after = left + QFontMetrics(painter.font()).horizontalAdvance(what) + 12
            words = QFontMetrics(small).elidedText(changed, Qt.TextElideMode.ElideRight, int(beside) - 26 + 2)
            ShotBoard._pill(painter, after, top + 1, words, small, QColor(c.selected), QColor(c.tx2))
        painter.setFont(_font(13))
        painter.setPen(quiet)
        for number, line in enumerate(said):
            painter.drawText(QRectF(left, top + 26 + 18 * number, right - left, 22), middle, _elide(painter, line, right - left))

    @staticmethod
    def _button(painter, view, number, row, c):
        rect, armed = view.button_rect(number), view.armed(row)
        painter.setFont(_font(12, rect is not None))
        if rect is None:
            painter.setPen(QColor(c.mu))
            painter.drawText(view.place(number), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, instead(row))
            return
        over = view.under == (number, True)
        painter.setPen(QPen(QColor((c.gh if over else c.g) if armed else c.bd2 if over else c.chip_edge), 1))
        painter.setBrush(QColor((c.gh if over else c.g) if armed else c.raised))
        painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 13, 13)
        painter.setPen(QColor(c.on_g if armed else c.tx))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, view.label(row))


class EditList(QTableView):
    """The rows of ``page``'s project. It writes nothing itself but 「撤掉」, as a step on the page's undo stack."""
    ASKS_MS = 6000                      # how long a button stands as 「连我改的一起撤」

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page, self.project = page, None
        self.under = (-1, False)        # the row under the pointer, and whether it is on its button
        self._pressed = None
        self._said = None               # (row id, why it was not taken back, whether pressing again takes all of it)
        self._stale = True
        self.setObjectName('aiCutEdits')
        self.setAccessibleName(tr('AI 改了什么'))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setModel(_Rows(self))
        self.setItemDelegate(_RowPainter(self))
        self.setShowGrid(False)
        self.setTabKeyNavigation(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.horizontalHeader().hide()
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self._tall = ROW                # a row's height: more where the reason takes two lines
        self.verticalHeader().setDefaultSectionSize(ROW)
        self.horizontalHeader().setMinimumSectionSize(1)
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(1, self._button_room())
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.timeout.connect(self._seen)
        self._asking = QTimer(self)
        self._asking.setSingleShot(True)
        self._asking.timeout.connect(self.hush)
        page.undo_stack.indexChanged.connect(self.changed)

    @staticmethod
    def _button_room() -> int:
        """The second column: room for the longest thing that can stand there."""
        heavy, plain = QFontMetrics(_font(12, True)), QFontMetrics(_font(12))
        buttons = [heavy.horizontalAdvance(text) + 28 for text in (tr('撤掉'), tr('连我改的一起撤'))]
        words = [plain.horizontalAdvance(text) for text in
                 (tr('已撤掉'), tr('你删掉了'), tr('AI 后来删掉了'), tr('只能用 Ctrl+Z 退回'), tr('太久以前，只能手动改'))]
        return max(buttons + words) + EDGE + 8

    def narrow(self) -> bool:
        return self.viewport().width() < NARROW

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        tall = TALL if self.narrow() else ROW
        if tall != self._tall:
            self._tall = tall
            self.verticalHeader().setDefaultSectionSize(tall)
        super().resizeEvent(event)

    # ---- the rows
    def changed(self, *_index):
        """The project moved on: read it again when this turn of the event loop is over, or when it is next seen."""
        self._stale = True
        if self.isVisible():
            self._soon.start(0)

    def _seen(self):
        if self._stale and self.isVisible():
            self.refresh()

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        self._seen()

    def refresh(self):
        """The rows as they are now. The one at the top stays at its height, the chosen and the asked one stay so."""
        self._stale = False
        same, self.project = self.page.project is self.project, self.page.project
        rows = listed(self.project) if self.project is not None else []
        locks = ar.locked(self.project, rows) if rows else ()
        rows = [dict(row, locked=row['id'] in locks) for row in rows]
        old = self.model().rows
        if rows == old:
            return
        chosen, bar = self.current(), self.verticalScrollBar()
        first, top = max(0, self.rowAt(0)), bar.value() if same else 0
        self._pressed = None                                # a button held down may be another row's now
        self.model().show(rows)
        self.doItemsLayout()                                # the scroll bar's range
        places = {row['id']: number for number, row in enumerate(rows)}
        if same and chosen is not None and chosen['id'] in places:
            self.setCurrentIndex(self.model().index(places[chosen['id']], 0))
        if top:                                             # at the very top a new first row is meant to be seen
            top += next(((places[row['id']] - number) * self._tall for number, row in enumerate(old[first:], first)
                         if row['id'] in places), 0)
        bar.setValue(top)
        if self._said and not (same and self._said[0] in places and self._still_said(rows[places[self._said[0]]])):
            self.hush()
        self.viewport().update()

    def _still_said(self, row) -> bool:
        """What stands beside its button still holds for the row as it is now."""
        return not instead(row) and (bool(row['hand']) or not self._said[2])

    def current(self):
        """The chosen row, or None."""
        return self.currentIndex().data(ROLE)

    def empty(self) -> str:
        if self.page.project is not None and el.newer(self.page.project):
            return tr(NEWER)
        return tr('AI 在时间轴上改了什么，会一条一条列在这里。')

    # ---- the button
    def label(self, row) -> str:
        return tr('连我改的一起撤') if self.armed(row) else tr('撤掉')

    def armed(self, row) -> bool:
        """The button of this row is asking whether the person's own changes may go too."""
        return self._said is not None and self._said[0] == row['id'] and self._said[2]

    def reason(self, row) -> str:
        """Why it was not taken back, beside the button for as long as it stands there."""
        return self._said[1] if self._said is not None and self._said[0] == row['id'] else ''

    @staticmethod
    def shut(row) -> str:
        return tr('锁住了，AI 不会改这里') if row['locked'] else ''

    def free(self, number) -> float:
        """How far the text of a row may run: up to its own button, or the words in its stead."""
        rect = self.button_rect(number)
        if rect is not None:
            return rect.left()
        return self.place(number).right() - QFontMetrics(_font(12)).horizontalAdvance(instead(self.model().rows[number]))

    def place(self, number) -> QRectF:
        """Where a row's button, or the words in its stead, stand."""
        rect = QRectF(self.visualRect(self.model().index(number, 1)))
        return rect.adjusted(0, 0, -EDGE - 8, 0)

    def button_rect(self, number):
        """The button in the viewport; None when the row has none."""
        row, place = self.model().rows[number], self.place(number)
        if instead(row):
            return None
        wide = QFontMetrics(_font(12, True)).horizontalAdvance(self.label(row)) + 28
        return QRectF(place.right() - wide, place.center().y() - BUTTON / 2, wide, BUTTON)

    def _hit(self, position):
        """(row, whether on its button) at a place in the viewport; (-1, False) beside the rows."""
        number = self.rowAt(int(position.y()))
        rect = self.button_rect(number) if number >= 0 else None
        return number, rect is not None and rect.adjusted(-4, -6, 4, 6).contains(position)

    def _another_project(self) -> bool:
        """Another one was opened behind the window, and its edits have the same numbers: read them, do nothing yet."""
        if self.page.project is self.project:
            return False
        self.refresh()
        return True

    def open(self, row) -> None:
        if not self._another_project():
            go_to(self.page, row)

    def take_back(self, row) -> None:
        """「撤掉」; when it already asked, 「连我改的一起撤」."""
        if instead(row) or self._another_project():
            return
        command, reason, theirs = withdrawal(self.page.project, row, self.armed(row))
        if command is None:
            self._say(row, reason, theirs)
            return
        self.hush()
        self.page.undo_stack.push(command)
        refresh_page(self.page)

    def _say(self, row, reason, theirs):
        self._said = (row['id'], reason, theirs)
        self._asking.start(self.ASKS_MS)
        listen(self, (QEvent.Type.MouseButtonPress,), self._pressed_somewhere)
        self._repaint(row['id'])

    def hush(self):
        """Every button is 「撤掉」 again."""
        if self._said is None:
            return
        identity, self._said = self._said[0], None
        self._asking.stop()
        unlisten(self)
        self._repaint(identity)

    def _repaint(self, identity):
        """A row's words changed without the project: paint it, and tell a screen reader."""
        number = next((n for n, row in enumerate(self.model().rows) if row['id'] == identity), -1)
        if number >= 0:
            self.model().dataChanged.emit(self.model().index(number, 0), self.model().index(number, 1))

    def _pressed_somewhere(self, _watched, event) -> bool:
        """A press anywhere in the program but on the button that asks takes the question away."""
        at = self.viewport().mapFromGlobal(event.globalPosition())
        number, button = self._hit(at) if self.viewport().rect().contains(at.toPoint()) else (-1, False)
        if not (button and self.model().rows[number]['id'] == self._said[0]):
            self.hush()
        return False

    # ---- mouse and keys
    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        self._pressed = self._hit(event.position()) if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        super().mouseReleaseEvent(event)
        pressed, self._pressed = self._pressed, None
        if pressed is None or pressed[0] < 0 or pressed != self._hit(event.position()):
            return
        row = self.model().rows[pressed[0]]
        if pressed[1]:
            self.take_back(row)
        else:
            self.open(row)

    def mouseDoubleClickEvent(self, event):  # noqa: N802 - Qt override
        event.accept()                  # the second half of a double click must not answer what the first one asked

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        super().mouseMoveEvent(event)
        self._point_at(self._hit(event.position()))

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        super().leaveEvent(event)
        self._point_at((-1, False))

    def _point_at(self, under):
        if under != self.under:
            self.under = under
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if under[0] >= 0 else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def scrollContentsBy(self, dx, dy):  # noqa: N802 - Qt override
        super().scrollContentsBy(dx, dy)
        if self.viewport().underMouse():                    # another row came under a pointer that did not move
            self._point_at(self._hit(QPointF(self.viewport().mapFromGlobal(QCursor.pos()))))

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        key, row = event.key(), self.current()
        if key == Qt.Key.Key_Delete and row is not None:
            if not event.isAutoRepeat():                    # a key held down must not answer its own question
                self.take_back(row)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and row is not None:
            self.hush()
            self.open(row)
        elif event.matches(QKeySequence.StandardKey.Undo):  # the rows speak of Ctrl+Z, and the page is behind this window
            self.page._undo_interactive()
        elif key not in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            super().keyPressEvent(event)

    def hideEvent(self, event):  # noqa: N802 - Qt override
        self.hush()
        super().hideEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        super().paintEvent(event)
        if not self.model().rows:
            painter = QPainter(self.viewport())
            painter.setPen(QColor(_look().tx2))
            painter.setFont(_font(14))
            painter.drawText(QRectF(self.viewport().rect()).adjusted(30, 30, -30, -30),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.empty())
