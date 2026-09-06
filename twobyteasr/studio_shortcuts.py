"""Shortcut command metadata shared by Studio UI surfaces.

Also hosts the native media-key filter and the shortcut settings
dialog (moved out of studio_ui)."""

from __future__ import annotations

import ctypes
import os

from PySide6.QtCore import QAbstractNativeEventFilter, QKeyCombination, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QKeySequenceEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .studio_theme import apply_secondary_surface_theme, build_secondary_surface_qss


STUDIO_COMMANDS = {
    "play_pause": ("播放 / 暂停", "Space"),
    "selection_tool": ("选择工具", "V"),
    "razor_tool": ("剃刀工具（按住拖动选切分点）", "C"),
    "merge_tool": ("合并工具（点选字幕后拖动方向合并）", "B"),
    "merge_previous": ("波纹向前合并（与上一条合并）", "Shift+Q"),
    "merge_next": ("波纹向后合并（与下一条合并）", "Shift+W"),
    "trim_start": ("字幕开始对齐播放头", "Q"),
    "trim_end": ("字幕结束对齐播放头", "W"),
    "delete": ("删除当前字幕", "Delete"),
    "undo": ("撤销", "Ctrl+Z"),
    "redo": ("重做", "Ctrl+Y"),
    "redo_alt": ("重做（备用）", "Ctrl+Shift+Z"),
    "save": ("保存工程", "Ctrl+S"),
    "frame_left": ("上一帧", "Left"),
    "frame_right": ("下一帧", "Right"),
    "previous_cue": ("上一条字幕", "Up"),
    "next_cue": ("下一条字幕", "Down"),
    "reverse": ("反向播放", "J"),
    "pause": ("暂停", "K"),
    "forward": ("正向播放", "L"),
    "toggle_snap": ("切换时间轴吸附", "S"),
    "split": ("拆分当前字幕", "Ctrl+Shift+S"),
    "merge": ("与下一条合并", "Ctrl+Shift+M"),
    "confirm_review": ("确认当前审核", "Enter"),
    "confirm_next_review": ("确认并播放下一条审核", "Ctrl+Enter"),
    "toggle_review": ("进入 / 退出审核模式", "R"),
    "reasr_review": ("重新识别当前审核", "Shift+R"),
    "edit_review": ("手动编辑当前审核", "E"),
    "skip_review": ("跳过当前审核", "Ctrl+Down"),
    "exit_review": ("退出优先审核", "Esc"),
    "add_subtitle": ("添加字幕", "T"),
    "find_replace": ("批量替换字幕文字", "Ctrl+H"),
    "mark_in": ("设置入点", "I"),
    "mark_out": ("设置出点", "O"),
    "add_marker": ("添加时间轴标记", "Shift+M"),
    "add_io_candidate": ("将 I/O 加入剪辑候选", "Shift+I"),
}


class _StudioNativeKeyFilter(QAbstractNativeEventFilter):
    """Bridge Win32 key messages that never become Qt events on the mpv surface."""

    _SPECIAL_KEYS = {
        0x20: Qt.Key.Key_Space,
        0x25: Qt.Key.Key_Left,
        0x26: Qt.Key.Key_Up,
        0x27: Qt.Key.Key_Right,
        0x28: Qt.Key.Key_Down,
        0x2E: Qt.Key.Key_Delete,
        0x1B: Qt.Key.Key_Escape,
        0x0D: Qt.Key.Key_Return,
    }

    def __init__(self, page):
        super().__init__()
        self.page = page

    def nativeEventFilter(self, event_type, message):
        if os.name != "nt" or event_type not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", ctypes.c_void_p),
                ("message", ctypes.c_uint),
                ("wParam", ctypes.c_size_t),
                ("lParam", ctypes.c_ssize_t),
                ("time", ctypes.c_uint),
                ("pt_x", ctypes.c_long),
                ("pt_y", ctypes.c_long),
            ]

        try:
            msg = ctypes.cast(int(message), ctypes.POINTER(MSG)).contents
        except (TypeError, ValueError):
            return False, 0
        if msg.message not in (0x0100, 0x0104):
            return False, 0
        if msg.lParam & (1 << 30):
            return False, 0
        page = self.page
        # An open canvas editor owns all keyboard/IME input even during the
        # native-child focus transition where QApplication.focusWidget() is
        # temporarily None.
        if not page.isVisible() or getattr(page, "_canvas_editor", None) is not None or page._editing_has_focus():
            return False, 0
        root_hwnd = int(page.window().winId())
        message_hwnd = int(msg.hwnd or 0)
        user32 = ctypes.windll.user32
        if message_hwnd != root_hwnd and not user32.IsChild(root_hwnd, message_hwnd):
            return False, 0
        virtual_key = int(msg.wParam)
        if 0x41 <= virtual_key <= 0x5A:
            key = Qt.Key(virtual_key)
        else:
            key = self._SPECIAL_KEYS.get(virtual_key)
        if key is None:
            return False, 0
        modifiers = Qt.KeyboardModifier.NoModifier
        if user32.GetKeyState(0x11) & 0x8000:
            modifiers |= Qt.KeyboardModifier.ControlModifier
        if user32.GetKeyState(0x10) & 0x8000:
            modifiers |= Qt.KeyboardModifier.ShiftModifier
        sequence = QKeySequence(QKeyCombination(modifiers, key)).toString(
            QKeySequence.SequenceFormat.PortableText
        )
        return page._dispatch_shortcut_sequence(sequence), 0


class ShortcutSettingsDialog(QDialog):
    def __init__(self, shortcuts: dict[str, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Studio 快捷键")
        self.resize(620, 620)
        apply_secondary_surface_theme(self)
        # 2026-09-02：表格样式跟随主题 token（此前硬编码浅色，深色主题下刺眼）。
        from .ui_theme import theme_definition
        from .theme_manager import theme_key

        theme = theme_definition(theme_key())
        self.setStyleSheet(
            build_secondary_surface_qss(theme)
            + "QTableWidget { background: " + theme.surface + "; border: 1px solid " + theme.border + "; gridline-color: " + theme.border + "; }"
            + "QHeaderView::section { background: " + theme.selected + "; color: " + theme.text + "; border-bottom: 1px solid " + theme.border_strong + "; }"
            + "QTableWidget::item { padding: 4px 8px; }"
            + "QKeySequenceEdit { min-height: 30px; padding: 2px 6px; }"
        )
        self._editors: dict[str, QKeySequenceEdit] = {}
        layout = QVBoxLayout(self)
        search = QLineEdit()
        search.setPlaceholderText("搜索命令")
        layout.addWidget(search)
        self.table = QTableWidget(len(STUDIO_COMMANDS), 2)
        self.table.setHorizontalHeaderLabels(["命令", "当前快捷键"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        # 2026-09-03 修复：此行原写在 self.table 创建之前，AttributeError 使
        # 快捷键设置窗口一打开即崩溃（用户实测"点开不了"）。
        self.table.verticalHeader().setDefaultSectionSize(40)
        for row, (command_id, (label, default)) in enumerate(STUDIO_COMMANDS.items()):
            item = QTableWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, command_id)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 0, item)
            editor = QKeySequenceEdit(QKeySequence(shortcuts.get(command_id, default)))
            editor.keySequenceChanged.connect(self._validate_conflicts)
            self.table.setCellWidget(row, 1, editor)
            self._editors[command_id] = editor
        layout.addWidget(self.table, 1)
        self.conflict_label = QLabel("")
        self.conflict_label.setObjectName("studioSaveState")
        layout.addWidget(self.conflict_label)
        actions = QHBoxLayout()
        reset = QPushButton("恢复默认")
        reset.clicked.connect(self._restore_defaults)
        actions.addWidget(reset)
        actions.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        actions.addWidget(buttons)
        layout.addLayout(actions)
        self._save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        search.textChanged.connect(self._filter)
        self._validate_conflicts()

    def _filter(self, query: str) -> None:
        query = query.strip().casefold()
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(row, query not in self.table.item(row, 0).text().casefold())

    def _restore_defaults(self) -> None:
        for command_id, (_label, default) in STUDIO_COMMANDS.items():
            self._editors[command_id].setKeySequence(QKeySequence(default))

    def _validate_conflicts(self) -> None:
        owners: dict[str, list[str]] = {}
        for command_id, editor in self._editors.items():
            value = editor.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            if value:
                owners.setdefault(value.casefold(), []).append(command_id)
        conflicts = [key for key, commands in owners.items() if len(commands) > 1]
        self.conflict_label.setText(
            "快捷键冲突：" + "、".join(conflicts) if conflicts else "未发现快捷键冲突"
        )
        self._save_button.setEnabled(not conflicts)

    def values(self) -> dict[str, str]:
        return {
            command_id: editor.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            for command_id, editor in self._editors.items()
        }
