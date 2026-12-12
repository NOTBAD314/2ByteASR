"""Keys that belong to a tool on the picture, not to the window's shortcuts (2026-12-10).

The 裁剪 card's shape editor and the 形状 tools (``scene.crop_editor`` / ``scene.shape_editor``) take
some keys while they are on: Delete, Enter, Esc, and for the shape tools V / P / M / L … to switch
tools. The compositor claims them through Qt's ``ShortcutOverride``, but on Windows the Studio page
runs its shortcuts from the native key message first (``studio_shortcuts`` native filter), before Qt
asks anyone: P turned the object mask tool on while 钢笔 was being picked (real-window audit,
2026-12-10). ``picture_editor_owns`` is asked there: while the picture has the keyboard and its
editor claims the key, the page leaves the key to Qt and the editor.

The page asks again when the key press itself comes. By then the editor has done its work and may no longer claim the
key: Ctrl+Z with the pen down took back the stroke and then one more step (2026-12-11). A key the picture has just
handled stays its own.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent
from PySide6.QtGui import QKeyEvent, QKeySequence


def picture_editor_owns(page, sequence: str) -> bool:
    """The picture has the focus and the editor at work on it claims ``sequence`` (portable text)."""
    scene = getattr(page, 'video_compositor', None)
    if scene is None or not scene.hasFocus():
        return False
    keys = QKeySequence(sequence)
    if keys.isEmpty():
        return False
    combination = keys[0]
    if getattr(scene, '_crop_key', None) == combination.key():
        return True             # this press was the editor's already; what it did may have changed what it claims
    editing = getattr(scene, '_crop_editing', None)
    editor = editing() if callable(editing) else None
    if editor is None:
        return False
    return bool(editor.claims_key(QKeyEvent(QEvent.Type.KeyPress, combination.key(), combination.keyboardModifiers())))
