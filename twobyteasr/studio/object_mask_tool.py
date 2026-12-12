"""The object mask tool of the timeline toolbar (2026-12-06, user).

Chosen (its button or P), mask editing turns on and a drag on the paused picture selects at
once, under a cross cursor. A lone Alt press switches the shape — AI 框选 → 矩形 → 椭圆 → 钢笔 —
as Premiere's mask tools do; Alt+click on the button does the same. The timeline itself keeps
the selection tool's behaviour while this tool is chosen.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication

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
        from ..design.themed_icons import themed_icon
        button.setIcon(themed_icon(SHAPE_ICONS[shape], 'secondary'))
    except Exception:  # noqa: BLE001 - an icon that cannot load keeps the old one
        pass
    from .shortcut_registry import tooltip_key
    key = tooltip_key('object_mask_tool') or 'P'
    button.setToolTip(f'对象蒙版工具（{key}）· 现在：{SHAPE_NAMES[shape]} · 在画面上直接拖 · Alt 换形状')


class AltTap(QObject):
    """Application filter while the tool is on: Alt pressed and released alone switches the shape."""

    def __init__(self, controller):
        super().__init__(controller)
        self.controller = controller
        self.armed = False

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Alt:
                if not event.isAutoRepeat():
                    self.armed = True
            else:
                self.armed = False
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
            self.armed = False                       # Alt+click / Alt+wheel are not a tap
        elif kind == QEvent.Type.KeyRelease and event.key() == Qt.Key.Key_Alt and not event.isAutoRepeat():
            if self.armed and self._ours():
                self.armed = False
                self.controller.cycle_shape()
                return True
            self.armed = False
        return False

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
        listen_types(tap, 'KeyPress', 'KeyRelease', 'MouseButtonPress', 'Wheel')
    elif not on and tap is not None:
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
