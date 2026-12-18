"""The app's own look for every window that still had the Windows title bar (2026-12-18).

User: find the windows in the workbench that are still native Windows ones and redesign them. From three
drafts they chose the look of A (a rounded card, a heavy title, one pink button) with the way B works: the
window opens next to what was clicked, nothing is dimmed, and a click beside a small one closes it.

About 190 places open such a window (``QMessageBox``, ``QInputDialog``, plain ``QDialog``). They are dressed
here, when Qt is about to show them, so the places themselves stay as they are: their results, their
keyboard handling and the tests that replace ``QMessageBox.question`` do not change.

* ``QEvent.Polish`` comes before the window is on the screen: the frame goes, the title row comes in and
  the window grows by it. Windows that are frameless already have their own design and are left alone.
* After Show the window is placed beside the pressed control (``transitions.pressed_spot``), unless the
  code put it somewhere or it is too large for that.

``dialog.setProperty('nativeFrame', True)`` keeps a window as Windows draws it. ``attach(dialog, rect)``
says what it belongs to, ``dialog.click_away`` what a click beside it does.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import time

from PySide6.QtCore import (QAbstractNativeEventFilter, QCoreApplication, QEvent, QObject, QPoint, QRect, QSize, Qt,
                            QTimer)
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFontDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QWidget)

log = logging.getLogger(__name__)

HEADER = 56                 # logical px: the title row
SIDE = 12                   # more room around what the window shows
GAP = 8                     # between the window and what it belongs to
LEAN = 14                   # how far its corner is from the corner of that
LARGE = .66                 # of the screen: larger ones belong in the middle
SETTLED_S = .35             # the click that opened it must not close it
_UNLIMITED = 16777215
_MNEMONIC = re.compile(r'\s*\(&.\)')


def _theme():
    from .theme_manager import theme_key
    from .ui_theme import theme_definition
    return theme_definition(theme_key())


def _px(value, widget=None) -> int:
    from ..app.ui_zoom import px
    return px(value, widget)


def active() -> bool:
    """Windows only: the title bars of macOS are drawn by macOS and look right there."""
    choice = os.environ.get('TWOBYTEASR_DIALOG_DRESS', '')
    return choice == '1' or (choice != '0' and sys.platform == 'win32' and QGuiApplication.platformName() == 'windows')


def wanted(dialog) -> bool:
    if not isinstance(dialog, QDialog) or not dialog.isWindow():
        return False
    if dialog.windowFlags() & Qt.WindowType.FramelessWindowHint or dialog.property('nativeFrame'):
        return False
    if isinstance(dialog, (QFileDialog, QFontDialog, QColorDialog)):
        return False                                # Windows' own pickers
    if dialog.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
        return False
    return QWidget.layout(dialog) is not None              # without one its parts cannot make room for the title


def dressed(dialog) -> bool:
    return bool(dialog.property('dressed'))


# ------------------------------------------------------------------ the title row
class _Mark(QWidget):
    """The small round sign of a warning or an error."""

    def __init__(self, parent, danger: bool):
        super().__init__(parent)
        self.danger = danger
        self.setFixedSize(24, 24)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.danger if self.danger else theme.warning))
        painter.drawEllipse(self.rect())
        painter.setPen(QPen(QColor(theme.surface), max(2.0, self.width() / 10), Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        middle, unit = self.width() / 2, self.height() / 24
        painter.drawLine(QPoint(round(middle), round(6.5 * unit)), QPoint(round(middle), round(13 * unit)))
        painter.drawPoint(QPoint(round(middle), round(17.5 * unit)))
        painter.end()


class DialogHeader(QWidget):
    """Title and close button; the window is moved with it."""

    def __init__(self, dialog: QDialog, *, closable: bool, mark: str = ''):
        super().__init__(dialog)
        self.setObjectName('dressHeader')
        row = QHBoxLayout(self)
        row.setContentsMargins(22, 10, 13, 0)
        row.setSpacing(10)
        if mark:
            row.addWidget(_Mark(self, mark == 'danger'), 0, Qt.AlignmentFlag.AlignVCenter)
        self.title = QLabel(dialog.windowTitle(), self)
        self.title.setObjectName('dressTitle')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.title.setMinimumWidth(1)
        row.addWidget(self.title, 1)
        self.enlarge, self.enlarged_from = None, None
        if dialog.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint:
            row.addWidget(self._button('fa5s.minus', '最小化', lambda: self.window().showMinimized()))
        if dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint:
            self.enlarge = self._button('fa5s.square', '最大化', self._toggle)
            row.addWidget(self.enlarge)
        self.close_button = None
        if closable:
            self.close_button = self._button('fa5s.times', '关闭', self._close)
            row.addWidget(self.close_button)
        self.restyle()

    def _button(self, icon, name, action) -> QPushButton:
        from ..i18n import bind_text
        from .themed_icons import install_themed_icon
        button = QPushButton(self)
        button.setObjectName('dressButton')
        button.setFixedSize(30, 30)
        install_themed_icon(button, icon, 'window_control')
        button.setIconSize(QSize(11, 11))
        bind_text(button, name, property='toolTip')
        bind_text(button, name, property='accessibleName')
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoDefault(False)
        button.clicked.connect(action)
        return button

    def _close(self):
        self.window().close()

    def _toggle(self):
        """Fill the screen beside the taskbar, or go back. Not ``showMaximized``: Windows leaves a window whose
        frame was taken off at its own size (``rounded_window`` does it this way too)."""
        from .themed_icons import install_themed_icon
        window = self.window()
        back = self.enlarged_from
        self.enlarged_from = QWidget.geometry(window) if back is None else None
        window.setGeometry(back if back is not None else window.screen().availableGeometry())
        install_themed_icon(self.enlarge, 'fa5s.square' if back is not None else 'fa5s.compress-alt', 'window_control')

    def restyle(self):
        from .tokens import WEIGHT_SCALE
        theme = _theme()
        self.setStyleSheet(
            'QWidget#dressHeader {background:transparent;}'
            f'QLabel#dressTitle {{background:transparent; color:{theme.text}; font-size:19px;'
            f' font-weight:{WEIGHT_SCALE["heavy"]};}}'
            f'QPushButton#dressButton {{background:{theme.surface_elevated}; border:0; border-radius:15px; padding:0;'
            ' min-width:30px; max-width:30px; min-height:30px; max-height:30px;}'
            f'QPushButton#dressButton:hover {{background:{theme.selected};}}')

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        handle = self.window().windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle is not None and self.enlarged_from is None:
            handle.startSystemMove()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):  # noqa: N802 - Qt override
        if self.enlarge is not None and event.button() == Qt.MouseButton.LeftButton:
            self._toggle()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


# ------------------------------------------------------------------ what it shows
def button_sheet(theme) -> str:
    """The buttons of A: one pink, the others quiet, what is beside the question only text."""
    return (
        'QDialogButtonBox {button-layout:1;}'
        'QPushButton {min-height:34px; min-width:56px; padding:0 18px; border-radius:10px; border:2px solid transparent;'
        f' background:{theme.surface_elevated}; color:{theme.text}; font-size:14px; font-weight:700;}}'
        f'QPushButton:hover {{background:{theme.selected};}}'
        f'QPushButton:focus {{border-color:{theme.focus};}}'
        f'QPushButton:disabled {{color:{theme.disabled};}}'
        f'QPushButton[dress="primary"] {{background:{theme.accent}; color:{theme.text_on_accent};}}'
        f'QPushButton[dress="primary"]:hover {{background:{theme.accent_hover};}}'
        f'QPushButton[dress="primary"]:focus {{border-color:{theme.text};}}'
        f'QPushButton[dress="primary"]:disabled {{background:{theme.surface_elevated}; color:{theme.disabled};}}'
        f'QPushButton[dress="danger"] {{color:{theme.danger};}}'
        f'QPushButton[dress="text"] {{background:transparent; color:{theme.text_secondary}; padding:0 2px; min-width:0;}}'
        f'QPushButton[dress="text"]:hover {{color:{theme.text};}}')


def field_sheet(theme) -> str:
    return ('QLineEdit, QAbstractSpinBox, QComboBox {min-height:40px; border-radius:12px; padding:0 12px;'
            f' border:2px solid {theme.border_strong}; background:{theme.input_surface}; color:{theme.text};'
            ' font-size:16px; font-weight:600;}'
            f'QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus {{border-color:{theme.accent};}}')


_ROLES = QDialogButtonBox.ButtonRole


def primary_button(box: QDialogButtonBox):
    """What the window is there for: accepting it, or its only button."""
    buttons = box.buttons()
    for roles in ((_ROLES.AcceptRole, _ROLES.YesRole), (_ROLES.DestructiveRole,), (_ROLES.ApplyRole,)):
        found = [button for button in buttons if box.buttonRole(button) in roles]
        if found:
            return found[0]
    return buttons[0] if len(buttons) == 1 else None


def dress_buttons(box: QDialogButtonBox):
    chief = primary_button(box)
    for button in box.buttons():
        role = box.buttonRole(button)
        look = ('primary' if button is chief else 'danger' if role == _ROLES.DestructiveRole else
                'text' if role in (_ROLES.ActionRole, _ROLES.ResetRole, _ROLES.HelpRole) else '')
        if (button.property('dress') or '') != look:
            button.setProperty('dress', look)
        plain = _MNEMONIC.sub('', button.text())        # 「取消(&C)」
        if plain != button.text():
            button.setText(plain)
    box.setStyleSheet(button_sheet(_theme()))
    for button in box.buttons():                        # a ``min-width`` in a sheet lets a long text be cut
        button.ensurePolished()
        button.setMinimumWidth(button.sizeHint().width())


def escape_button(box: QMessageBox):
    """The button Escape presses, found as Qt finds it."""
    if box.escapeButton() is not None:
        return box.escapeButton()
    buttons = box.buttons()
    if len(buttons) == 1:
        return buttons[0]
    for role in (QMessageBox.ButtonRole.RejectRole, QMessageBox.ButtonRole.NoRole):
        found = [button for button in buttons if box.buttonRole(button) == role]
        if len(found) == 1:
            return found[0]
    return None


def _hide_twin(dialog):
    """A heading inside the window that repeats its title."""
    item, layout = None, dialog.layout()
    while layout is not None and layout.count():
        item = layout.itemAt(0)
        layout = item.layout() if item is not None else None
    label = item.widget() if item is not None else None
    if isinstance(label, QLabel) and dialog.windowTitle() and label.text().strip() == dialog.windowTitle().strip():
        label.hide()


class _Dress(QObject):
    """One dressed window. Keeps no reference to it (see ``popup_corners._RegionKeeper``): it works on the
    window its events name."""

    def __init__(self, dialog):
        super().__init__(dialog)
        mark = ''
        closable = bool(dialog.windowFlags() & Qt.WindowType.WindowCloseButtonHint)
        if isinstance(dialog, QMessageBox):
            mark = {QMessageBox.Icon.Warning: 'warning', QMessageBox.Icon.Critical: 'danger'}.get(dialog.icon(), '')
            closable = closable and (not dialog.buttons() or escape_button(dialog) is not None)
        self.header = DialogHeader(dialog, closable=closable, mark=mark)
        self.grips = []
        self.theme = ''
        self.shown_at = 0.0
        self.initial = None
        self.top = 0
        self.moved = False
        self.waiting = False
        self.held = None
        dialog.installEventFilter(self)

    # ---------------------------------------------- before the first show
    def wear(self, dialog):
        base = dialog.contentsMargins()
        side, top = _px(SIDE), _px(HEADER)
        self.top = base.top() + top
        dialog.setContentsMargins(base.left() + side, self.top, base.right() + side, base.bottom() + side)
        self._grow(dialog, 2 * side, top + side)
        _hide_twin(dialog)
        if isinstance(dialog, QMessageBox):
            icon = dialog.findChild(QLabel, 'qt_msgboxex_icon_label')
            if icon is not None:
                icon.hide()
            self._lay_out_message(dialog)
        for box in dialog.findChildren(QDialogButtonBox):
            if not box.property('ownLook'):
                dress_buttons(box)
                if isinstance(dialog, (QMessageBox, QInputDialog)):
                    box.setContentsMargins(0, _px(10), 0, 0)
        self._add_grips(dialog)
        self.place_header(dialog)

    @staticmethod
    def _lay_out_message(dialog):
        """The text starts under the title, and a short one does not make a narrow window."""
        text, grid = dialog.findChild(QLabel, 'qt_msgbox_label'), dialog.layout()
        at = grid.indexOf(text) if text is not None and isinstance(grid, QGridLayout) else -1
        if at < 0:
            return
        column = grid.getItemPosition(at)[1]
        grid.setColumnMinimumWidth(column, _px(340))
        grid.setColumnStretch(column, 1)
        grid.setHorizontalSpacing(0)                # between the sign that is hidden and the text
        for index in range(grid.count()):
            spacer = grid.itemAt(index).spacerItem()
            if spacer is not None and grid.getItemPosition(index)[1] < column:
                spacer.changeSize(0, 0)
        grid.invalidate()

    @staticmethod
    def _fit_message(dialog):
        """Qt sizes a message box from its parts as they were before their look was complete."""
        need = dialog.layout().totalMinimumSize()
        if dialog.layout().hasHeightForWidth():
            need.setHeight(max(need.height(), dialog.layout().totalHeightForWidth(max(need.width(), dialog.width()))))
        if need.width() > dialog.width() or need.height() > dialog.height():
            dialog.setFixedSize(need.expandedTo(dialog.size()))

    @staticmethod
    def _grow(dialog, wider, higher):
        low, high = dialog.minimumSize(), dialog.maximumSize()
        own = dialog.testAttribute(Qt.WidgetAttribute.WA_Resized)
        size = dialog.size()
        if high.width() < _UNLIMITED or high.height() < _UNLIMITED:
            dialog.setMaximumSize(high.width() + (wider if high.width() < _UNLIMITED else 0),
                                  high.height() + (higher if high.height() < _UNLIMITED else 0))
        if low.width() > 0 or low.height() > 0:
            dialog.setMinimumSize(low.width() + (wider if low.width() else 0),
                                  low.height() + (higher if low.height() else 0))
        if own:
            screen = dialog.screen()
            room = screen.availableGeometry().size() if screen is not None else QSize(_UNLIMITED, _UNLIMITED)
            dialog.resize(min(size.width() + wider, max(size.width(), room.width() - 16)),
                          min(size.height() + higher, max(size.height(), room.height() - 16)))

    def _add_grips(self, dialog):
        layout = dialog.layout()
        if (dialog.minimumSize() == dialog.maximumSize() or isinstance(dialog, (QMessageBox, QInputDialog))
                or layout.sizeConstraint() == layout.SizeConstraint.SetFixedSize):
            return
        from ..app.rounded_window import _Grip
        edge, cursor = Qt.Edge, Qt.CursorShape
        for edges, shape in ((edge.LeftEdge, cursor.SizeHorCursor), (edge.RightEdge, cursor.SizeHorCursor),
                             (edge.BottomEdge, cursor.SizeVerCursor), (edge.TopEdge, cursor.SizeVerCursor),
                             (edge.RightEdge | edge.BottomEdge, cursor.SizeFDiagCursor),
                             (edge.LeftEdge | edge.BottomEdge, cursor.SizeBDiagCursor)):
            self.grips.append(_Grip(dialog, edges, shape))

    def place_header(self, dialog):
        width, height = dialog.width(), dialog.height()
        self.header.setGeometry(0, 0, width, self.top)
        self.header.raise_()
        thin, corner = 5, 14
        places = (QRect(0, corner, thin, height - 2 * corner), QRect(width - thin, corner, thin, height - 2 * corner),
                  QRect(corner, height - thin, width - 2 * corner, thin), QRect(corner, 0, width - 2 * corner, 3),
                  QRect(width - corner, height - corner, corner, corner), QRect(0, height - corner, corner, corner))
        for grip, place_ in zip(self.grips, places):
            grip.setGeometry(place_)
            grip.raise_()

    # ---------------------------------------------- every show
    def refresh(self, dialog):
        theme = _theme()
        if self.theme != theme.key:
            if self.theme:
                self.header.restyle()
            self.theme = theme.key
            if isinstance(dialog, QInputDialog):
                for kind in (QLineEdit, QAbstractSpinBox, QComboBox):
                    for field in dialog.findChildren(kind, options=Qt.FindChildOption.FindDirectChildrenOnly):
                        field.setStyleSheet(field_sheet(theme))
                        field.setMinimumWidth(_px(350))
        for box in dialog.findChildren(QDialogButtonBox):
            if not box.property('ownLook'):
                dress_buttons(box)
        from .popup_corners import round_native_window
        dialog._native_rounding_applied = round_native_window(dialog, theme.border_strong)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if kind == QEvent.Type.Resize and isinstance(watched, QDialog):
            self.place_header(watched)
        elif kind == QEvent.Type.WindowTitleChange and isinstance(watched, QDialog):
            self.header.title.setText(watched.windowTitle())
        return False


_DRESSES: dict = {}         # window's C++ address -> its _Dress


def dress_of(dialog) -> _Dress | None:
    import shiboken6
    found = _DRESSES.get(shiboken6.getCppPointer(dialog)[0])
    return found if found is not None and shiboken6.isValid(found) else None


def dress(dialog) -> bool:
    """Take the Windows frame off ``dialog`` and put the app's own title row in. Before it is shown."""
    if dressed(dialog) or not wanted(dialog):
        return False
    import shiboken6
    bare = dialog.windowFlags() | Qt.WindowType.FramelessWindowHint
    key = shiboken6.getCppPointer(dialog)[0]
    worn = _DRESSES[key] = _Dress(dialog)           # reads the flags the window was made with
    dialog.destroyed.connect(lambda *_args, key=key: _DRESSES.pop(key, None))
    dialog.setProperty('dressed', True)
    # Not ``setWindowFlags``: that would make the window anew in the middle of being shown.
    dialog.overrideWindowFlags(bare)
    if dialog.testAttribute(Qt.WidgetAttribute.WA_WState_Created) and dialog.windowHandle() is not None:
        dialog.windowHandle().setFlags(bare)
    worn.wear(dialog)
    return True


# ------------------------------------------------------------------ beside what was clicked
def attach(dialog, rect: QRect | None, side: str = ''):
    """``rect`` (on the desktop) is what the window belongs to; ``side``: where it would rather be."""
    dialog._dress_anchor = (QRect(rect), side) if rect is not None and not rect.isNull() else None


def spot_beside(size: QSize, anchor: QRect, within: QRect, side: str = '') -> QPoint | None:
    """Where a window of ``size`` stands next to ``anchor`` without covering it, or None."""
    width, height = size.width(), size.height()
    x = max(within.left(), min(anchor.left() - LEAN, within.right() - width + 1))
    y = max(within.top(), min(anchor.top() - LEAN, within.bottom() - height + 1))
    places = dict(below=QPoint(x, anchor.bottom() + 1 + GAP), above=QPoint(x, anchor.top() - GAP - height),
                  right=QPoint(anchor.right() + 1 + GAP, y), left=QPoint(anchor.left() - GAP - width, y))
    for name in dict.fromkeys((side or 'below', 'below', 'above', 'right', 'left')):
        if within.contains(QRect(places[name], size)):
            return places[name]
    return None


def place(dialog) -> bool:
    """Put a window that has just been shown beside the control that opened it."""
    from .transitions import pressed_spot
    given = getattr(dialog, '_dress_anchor', None)
    anchor, side = given if given is not None else (pressed_spot(), '')
    if anchor is None or anchor.isNull():
        return False
    screen = QGuiApplication.screenAt(anchor.center()) or dialog.screen()
    area = screen.availableGeometry().adjusted(8, 8, -8, -8)
    size = dialog.frameGeometry().size()
    if given is None and (size.width() > area.width() * LARGE or size.height() > area.height() * LARGE):
        return False
    parent = dialog.parentWidget()
    inside = QWidget.window(parent).frameGeometry().intersected(area).adjusted(6, 6, -6, -6) if parent is not None else area
    for within in (inside, area):
        at = spot_beside(size, anchor, within, side)
        if at is not None:
            dialog.move(at)
            return True
    return False


# ------------------------------------------------------------------ a click beside it
def _value(dialog: QInputDialog):
    mode = dialog.inputMode()
    if mode == QInputDialog.InputMode.IntInput:
        return dialog.intValue()
    return dialog.doubleValue() if mode == QInputDialog.InputMode.DoubleInput else dialog.textValue()


def dismiss(dialog) -> bool:
    """A click beside ``dialog``: close it where that loses nothing. False: it stays."""
    worn = dress_of(dialog) if isinstance(dialog, QDialog) and dressed(dialog) else None
    if worn is None or not dialog.isVisible() or time.perf_counter() - worn.shown_at < SETTLED_S:
        return False
    away = getattr(dialog, 'click_away', None)
    if callable(away):
        away()
        return True
    if isinstance(dialog, QMessageBox):
        button = escape_button(dialog)
        if dialog.icon() == QMessageBox.Icon.Critical or button is None:
            return False                            # an error is read before it goes
        button.click()
        return True
    if isinstance(dialog, QInputDialog) and _value(dialog) == worn.initial:
        dialog.reject()
        return True
    return False


class _ClicksBeside(QAbstractNativeEventFilter):
    """Windows tells a window that is blocked by a modal one about a click in one message only
    (WM_SETCURSOR with HTERROR). Installed while a dressed window is open."""

    SETCURSOR, ERROR, DOWNS = 0x20, 0xFFFE, (0x201, 0x204, 0x207)

    def __init__(self):
        super().__init__()
        self.on = False

    def follow(self, wanted_now: bool):
        app = QApplication.instance()
        if wanted_now == self.on or app is None:
            return
        self.on = wanted_now
        if wanted_now:
            app.installNativeEventFilter(self)
        else:
            app.removeNativeEventFilter(self)

    def nativeEventFilter(self, _kind, message):  # noqa: N802 - Qt override
        from ctypes.wintypes import MSG
        msg = MSG.from_address(int(message))
        if msg.message != self.SETCURSOR:
            return False, 0
        value = msg.lParam & 0xFFFFFFFF
        if value & 0xFFFF != self.ERROR or value >> 16 not in self.DOWNS:
            return False, 0
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QDialog) and dressed(dialog):
            QTimer.singleShot(0, dialog, lambda: dismiss(dialog))
        return False, 0


# ------------------------------------------------------------------ the whole app
class DialogDress(QObject):
    _PLACE = QEvent.Type(QEvent.registerEventType())

    def __init__(self, app):
        super().__init__(app)
        self.setObjectName('dialogDress')
        self.clicks = _ClicksBeside()

    def on_event(self, watched, event) -> bool:
        if not isinstance(watched, QDialog):
            return False
        import shiboken6
        kind = event.type()
        if kind == QEvent.Type.Polish:
            if active():
                try:
                    dress(watched)
                except Exception:  # noqa: BLE001 - a window without its dress is still a window
                    log.exception('a window keeps its Windows frame')
            return False
        worn = dress_of(watched) if dressed(watched) else None
        if worn is None:
            return False
        if kind == QEvent.Type.Show and not event.spontaneous():
            worn.moved = watched.testAttribute(Qt.WidgetAttribute.WA_Moved)     # the code put it somewhere
            worn.waiting = True
            worn.shown_at = time.perf_counter()
            worn.initial = _value(watched) if isinstance(watched, QInputDialog) else None
            worn.refresh(watched)
            if not shiboken6.createdByPython(watched):
                # ``QMessageBox.question`` makes its window in C++: what the motion notes on the Python side
                # of it is gone by the time it closes, unless something holds on to it.
                worn.held = watched
            QTimer.singleShot(0, self, self._count)
            QCoreApplication.postEvent(self, QEvent(self._PLACE), Qt.EventPriority.HighEventPriority.value)
        elif kind == QEvent.Type.Hide:
            held, worn.held = worn.held, None
            QTimer.singleShot(0, self, lambda _held=held: self._count())    # after the motion has seen it
        return False

    def event(self, event):
        if event.type() != self._PLACE:
            return super().event(event)
        for dialog in QApplication.topLevelWidgets():
            if isinstance(dialog, QDialog) and dialog.isVisible() and dressed(dialog):
                self.settle(dialog)
        return True

    @staticmethod
    def settle(dialog):
        """Its place, once Qt has sized it (a message box does that while it is shown)."""
        worn = dress_of(dialog) if dressed(dialog) else None
        if worn is None or not worn.waiting:
            return
        worn.waiting = False
        if isinstance(dialog, QMessageBox):
            worn._fit_message(dialog)
        worn.place_header(dialog)
        if not worn.moved and worn.header.enlarged_from is None:
            place(dialog)
            dialog.setAttribute(Qt.WidgetAttribute.WA_Moved, False)             # placed anew the next time

    def _count(self):
        if sys.platform == 'win32' and QGuiApplication.platformName() == 'windows':
            self.clicks.follow(any(isinstance(dialog, QDialog) and dialog.isVisible() and dialog.isModal()
                                   and dressed(dialog) for dialog in QApplication.topLevelWidgets()))


def settle(dialog):
    """For the motion: the window is where it belongs before it flies."""
    installed = getattr(QApplication.instance(), '_dialog_dress', None)
    if installed is not None:
        installed.settle(dialog)


def install(app=None):
    app = app or QApplication.instance()
    if app is None or getattr(app, '_dialog_dress', None) is not None:
        return getattr(app, '_dialog_dress', None)
    from .app_events import listen
    dresser = app._dialog_dress = DialogDress(app)
    listen(dresser, (QEvent.Type.Polish, QEvent.Type.Show, QEvent.Type.Hide), dresser.on_event)
    return dresser


__all__ = ['DialogDress', 'attach', 'dismiss', 'dress', 'dressed', 'install', 'place', 'settle', 'spot_beside']
