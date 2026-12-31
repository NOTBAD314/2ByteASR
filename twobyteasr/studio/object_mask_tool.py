"""The object mask tool of the timeline toolbar (2026-12-06, user).

Chosen (its button or P), mask editing turns on and a drag on the paused picture selects at
once, under a cross cursor. A lone Alt press switches the shape — AI 框选 → 矩形 → 椭圆 → 钢笔 —
as Premiere's mask tools do; Alt+click on the button does the same. The timeline itself keeps
the selection tool's behaviour while this tool is chosen.
"""
from __future__ import annotations

from time import monotonic

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QAbstractSpinBox, QLineEdit, QPlainTextEdit, QTextEdit, QWidget

SHAPES = ('box', 'rect', 'ellipse', 'pen')
SHAPE_ICONS = dict(box='fa5s.vector-square', rect='fa5s.square', ellipse='fa5s.circle', pen='fa5s.pen-nib')
SHAPE_NAMES = dict(box='AI 框选', rect='矩形', ellipse='椭圆', pen='钢笔')


def _controller(page):
    return getattr(getattr(page, 'video', None), 'object_masks', None)


def next_shape(tool):
    current = tool if tool in SHAPES else 'box'
    return SHAPES[(SHAPES.index(current) + 1) % len(SHAPES)]


def set_mask_tool(page, on) -> bool:
    """Turn the tool on or off; True when it is on afterwards."""
    button = getattr(page, 'object_mask_button', None)
    if button is None:
        return False
    controller = _controller(page)
    if on:
        alt = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier)
        if alt and button.isChecked() and controller is not None:
            controller.cycle_shape()
        button.setChecked(True)
    elif button.isChecked() and (controller is None or not controller.tracking):
        button.setChecked(False)
    sync_buttons(page, button.isChecked())
    return button.isChecked()


def sync_buttons(page, editing):
    """The toolbar follows mask editing however it was turned on or off (button, Esc, 完成)."""
    tool = getattr(page, 'object_mask_tool_button', None)
    if tool is None:
        return
    tool.setChecked(bool(editing))
    if not editing:
        selection = getattr(page, 'selection_tool_button', None)
        timeline = getattr(page, 'timeline', None)
        if selection is not None and timeline is not None and getattr(timeline, 'tool_mode', '') == 'selection':
            selection.setChecked(True)


def reflect_shape(page, tool):
    """The toolbar button shows the shape a drag makes now."""
    button = getattr(page, 'object_mask_tool_button', None)
    if button is None:
        return
    shape = tool if tool in SHAPES else 'box'
    try:
        # 2026-12-23: remembered with the colour that reads on the button's fill. A plain setIcon after
        # ``sync_buttons`` put a dark shape on the wine fill, and the next theme change brought the first shape back.
        from ..design.themed_icons import install_themed_icon
        install_themed_icon(button, SHAPE_ICONS[shape], 'on_accent' if button.isChecked() else 'primary')
    except Exception:  # noqa: BLE001 - an icon that cannot load keeps the old one
        pass
    from .shortcut_registry import tooltip_key
    key = tooltip_key('object_mask_tool') or 'P'
    button.setToolTip(f'对象蒙版工具（{key}）· 现在：{SHAPE_NAMES[shape]} · 在画面上直接拖 · Alt 换形状')


DWELL_MS = 250


class ReachForTool(QObject):
    """The pointer resting on a mask tool button: SAM 2.1 is loaded now rather than after the first box. The
    button stands among the timeline's tools, so a pointer that only crosses it loads nothing (2026-12-23)."""

    def __init__(self, controller):
        super().__init__(controller)
        self.dwell = QTimer(self, singleShot=True, interval=DWELL_MS)
        self.dwell.timeout.connect(controller.reached_for_tool)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Enter:
            self.dwell.start()
        elif kind in (QEvent.Leave, QEvent.Hide):
            self.dwell.stop()
            self.parent().left_tool()
        return False


def watch_buttons(controller):
    page = controller.page
    reach = ReachForTool(controller)
    for name in ('object_mask_button', 'object_mask_tool_button'):
        button = getattr(page, name, None)
        if button is not None:
            button.installEventFilter(reach)
    return reach


class AltTap(QObject):
    """Application filter while the tool is on: Alt pressed and released alone switches the shape."""

    def __init__(self, controller):
        super().__init__(controller)
        self.controller = controller
        self.keys = set()
        self.pressed = None

    def reset(self):
        self.pressed = None
        self.keys.clear()
        canvas = self.controller.canvas
        if canvas:
            canvas.cancel_pointer()
            canvas.cancel_edge()
            canvas.hide_for_modifiers(False)

    def eventFilter(self, watched, event):
        kind = event.type()
        canvas = self.controller.canvas
        if kind in (QEvent.ApplicationDeactivate, QEvent.WindowDeactivate):
            # Every widget of a window is told that it was deactivated; only the page's own window counts.
            if kind == QEvent.ApplicationDeactivate or watched is self.controller.page.window():
                self.reset()
            return False
        if kind == QEvent.MouseButtonRelease:
            # A native release reaches QWindow first, before the canvas receives it.
            if canvas and isinstance(watched, QWidget) and watched is not canvas and event.button() == Qt.LeftButton:
                canvas.cancel_pointer()
            return False
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.Wheel):
            self.pressed = None
            return False
        if kind not in (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease):
            return False                        # nothing else has a key to ask for
        key = event.key()
        if key == Qt.Key_Escape and canvas and canvas.edge_source:
            if kind == QEvent.KeyPress:
                canvas.cancel_edge()
            event.accept()
            return True
        if key not in (Qt.Key_Alt, Qt.Key_Shift):
            if kind != QEvent.KeyRelease:
                self.pressed = None
            return False
        ours = (canvas is not None and self._ours() and canvas.isVisible()
                and not isinstance(watched, (QAbstractSpinBox, QLineEdit, QTextEdit, QPlainTextEdit))
                and not isinstance(QApplication.focusWidget(), (QAbstractSpinBox, QLineEdit, QTextEdit, QPlainTextEdit)))
        if kind == QEvent.ShortcutOverride:
            if ours and key == Qt.Key_Alt:
                event.accept()  # Windows menu accelerators must not claim a bare Alt.
                return True
            return False
        if event.isAutoRepeat():
            self.pressed = None
            return ours and key == Qt.Key_Alt
        if kind == QEvent.KeyPress and ours:
            solo = (key == Qt.Key_Alt and not self.keys and not (event.modifiers() & ~Qt.AltModifier)
                    and not QApplication.mouseButtons() and canvas.start is None and not canvas.knots)
            self.pressed = monotonic() if solo else None
            self.keys.add(key)
        elif kind == QEvent.KeyRelease and key in self.keys:
            self.keys.discard(key)
            pressed, self.pressed = self.pressed, None
            if ours and key == Qt.Key_Alt and pressed is not None and monotonic() - pressed <= .35:
                self.controller.cycle_shape()
        else:
            return False
        if canvas:
            canvas.hide_for_modifiers(bool(self.keys))
        return ours and key == Qt.Key_Alt

    def _ours(self):
        controller = self.controller
        window = QApplication.activeWindow()
        return bool(controller.opened and window is not None and window is controller.page.window())


def install(controller, on):
    app = QApplication.instance()
    tap = getattr(controller, '_alt_tap', None)
    if on and tap is None and app is not None:
        controller._alt_tap = tap = AltTap(controller)
        from ..design.app_events import listen_types
        listen_types(tap, 'ShortcutOverride', 'KeyPress', 'KeyRelease', 'MouseButtonPress',
                     'MouseButtonDblClick', 'MouseButtonRelease', 'Wheel', 'ApplicationDeactivate', 'WindowDeactivate')
    elif not on and tap is not None:
        tap.reset()
        if app is not None:
            from ..design.app_events import unlisten
            unlisten(tap)
        controller._alt_tap = None
        tap.deleteLater()


def select_target(page):
    """Select the clip being masked on the timeline, so 视频 shows that clip's cards (its masks among
    them) and not a caption that happened to be selected — as drawing a mask does in Premiere."""
    controller, timeline = _controller(page), getattr(page, 'timeline', None)
    if controller is None or timeline is None or getattr(page, 'project', None) is None:
        return
    if controller.target is None:
        controller.refresh()
    if controller.target is None:
        return
    track, clip, _asset = controller.target
    if getattr(timeline, 'selected_video_clip_id', '') == clip.id:
        return
    timeline.selected_video_clip_id = clip.id
    timeline.selected_video_track_id = track.id
    timeline.video_clip_selected.emit(track.id, clip.id)
    timeline.update()
