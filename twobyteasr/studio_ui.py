"""Subtitle Studio page: video, current cue editor, and waveform timeline."""

from __future__ import annotations

import os
import copy
import ctypes
import hashlib
import json
import re
import subprocess
import tempfile
import threading
import uuid
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
from time import perf_counter
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import (
    QAbstractTableModel,
    QAbstractNativeEventFilter,
    QElapsedTimer,
    QEvent,
    QModelIndex,
    QPoint,
    QKeyCombination,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFontMetrics,
    QFontDatabase,
    QKeySequence,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QShortcut,
    QUndoStack,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QTabWidget,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .ass_compiler import compile_ass, compile_txt
from .glossary_learning import GlossaryLearningStore
from .teach_hints import TeachHintStore
from .studio_commands import (
    AssignSpeakerCommand,
    MergeSpeakerCommand,
    SetSpeakerCommand,
    SetCueFieldsCommand,
    SetCuePresentationCommand,
    SetCuesPresentationCommand,
    SetCueTranslationCommand,
    cue_by_id,
    delete_cues_command,
    merge_cues_command,
    split_cue_command,
)
from .studio_mpv import MpvController, MpvUnavailableError
from .studio_project import (
    PROJECT_SUFFIX,
    StudioCue,
    StudioMedia,
    SubtitleProject,
    load_project,
    recoverable_autosave,
    save_autosave,
    save_project,
    project_archive_path,
    studio_data_root,
    studio_settings_path,
)
from .studio_ai import StudioSuggestion, request_studio_suggestion
from .studio_render_ui import StudioRenderDialog
from .studio_theme import (
    SECONDARY_SURFACE_QSS,
    StudioComboBox,
    apply_secondary_surface_theme,
    create_studio_menu,
    studio_message_box,
)
from .studio_reasr import LocalReASRResult, run_local_reasr
from .studio_review import store_review_risks
from .studio_fonts import missing_project_fonts
from .effect_dsl import validate_effect
from .style_presets import BUILTIN_PRESETS, StylePresetStore
from .ui_theme import BORDER, GREEN, GREEN_SOFT, INK, MUTED, SURFACE
from .waveform_cache import WaveformCache, generate_waveform_cache


STUDIO_ACCENT = "#477f59"
STUDIO_ACCENT_SOFT = "#dfeadf"
STUDIO_BORDER = "#ddd8ce"
STUDIO_BORDER_SOFT = "#ebe6dd"
STUDIO_SURFACE = "#fffdf9"
STUDIO_MUTED = "#68736c"
STUDIO_WARNING = "#a96f2d"
STUDIO_ERROR = "#b45148"
STUDIO_RADIUS = 6
MIN_CUE_DURATION_MS = 50


def probe_media_identity(path: str | os.PathLike[str]) -> dict[str, object]:
    """Read the small metadata set used to guard source-media relinking."""
    source = Path(path).resolve()
    ffprobe = Path(__file__).resolve().parents[1] / "tools" / "ffmpeg" / "bin" / "ffprobe.exe"
    if not source.is_file():
        raise FileNotFoundError(source)
    if not ffprobe.is_file():
        raise FileNotFoundError(f"FFprobe 不存在: {ffprobe}")
    kwargs: dict[str, object] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    completed = subprocess.run(
        [
            str(ffprobe), "-v", "error", "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height,sample_rate,channels",
            "-of", "json", str(source),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
        **kwargs,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or "无法读取媒体元数据")
    payload = json.loads(completed.stdout)
    format_info = payload.get("format", {}) if isinstance(payload, dict) else {}
    streams = payload.get("streams", []) if isinstance(payload, dict) else []
    video = next((item for item in streams if item.get("codec_type") == "video"), {})
    audio = next((item for item in streams if item.get("codec_type") == "audio"), {})
    duration_ms = round(float(format_info.get("duration") or 0) * 1000)
    size = int(format_info.get("size") or source.stat().st_size)
    identity = {
        "duration_ms": duration_ms,
        "size": size,
        "video_codec": str(video.get("codec_name") or ""),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "audio_codec": str(audio.get("codec_name") or ""),
        "sample_rate": int(audio.get("sample_rate") or 0),
        "channels": int(audio.get("channels") or 0),
    }
    identity["fingerprint"] = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:20]
    return identity


def media_relink_warning(media: StudioMedia, candidate: dict[str, object]) -> str:
    problems: list[str] = []
    expected_duration = int(media.duration_ms or 0)
    actual_duration = int(candidate.get("duration_ms") or 0)
    tolerance = max(3_000, round(expected_duration * 0.02))
    if expected_duration and actual_duration and abs(expected_duration - actual_duration) > tolerance:
        problems.append(
            f"时长不一致：工程记录 {_format_ms(expected_duration)}，所选媒体 {_format_ms(actual_duration)}"
        )
    expected_fingerprint = str(media.fingerprint or "")
    actual_fingerprint = str(candidate.get("fingerprint") or "")
    if expected_fingerprint and actual_fingerprint and expected_fingerprint != actual_fingerprint:
        problems.append("基础媒体指纹不一致")
    return "\n".join(problems)

STUDIO_COMMANDS = {
    "play_pause": ("播放 / 暂停", "Space"),
    "selection_tool": ("选择工具", "V"),
    "razor_tool": ("剃刀工具", "C"),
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
    "split": ("拆分当前字幕", "Ctrl+Shift+S"),
    "merge": ("与下一条合并", "Ctrl+Shift+M"),
    "confirm_review": ("确认当前审核", "Enter"),
    "confirm_next_review": ("确认并播放下一条审核", "Ctrl+Enter"),
    "reasr_review": ("重新识别当前审核", "R"),
    "edit_review": ("手动编辑当前审核", "E"),
    "skip_review": ("跳过当前审核", "Ctrl+Down"),
}
STUDIO_MEDIA_SUFFIXES = {".mp4", ".mkv", ".mov", ".webm", ".flv", ".avi", ".wav", ".mp3", ".m4a", ".flac", ".aac"}


STUDIO_QSS = f"""
QWidget#subtitleStudio {{ background: #f7f5f0; color: {INK}; font-size: 13px; }}
QFrame#studioToolbar {{ background: {STUDIO_SURFACE}; border-bottom: 1px solid {STUDIO_BORDER}; }}
QLabel#studioFilename {{ font-size: 15px; font-weight: 700; }}
QLabel#studioSaveState {{ color: {STUDIO_MUTED}; font-size: 12px; }}
QToolButton#studioTool, QPushButton#studioButton {{
    background: transparent; border: 1px solid transparent; border-radius: {STUDIO_RADIUS}px;
    min-height: 34px; padding: 1px 9px; color: {INK}; font-weight: 600;
}}
QToolButton#studioTool:hover, QPushButton#studioButton:hover {{ background: #edf0ea; border-color: #d6dcd4; }}
QToolButton#studioTool:pressed, QPushButton#studioButton:pressed {{ background: #dfe5dd; }}
QToolButton#studioTool:disabled, QPushButton#studioButton:disabled {{ color: #aaa9a3; background: transparent; border-color: transparent; }}
QPushButton#studioPrimary {{
    background: {STUDIO_ACCENT}; color: white; border: 1px solid #3e714f; border-radius: {STUDIO_RADIUS}px;
    min-height: 34px; padding: 1px 14px; font-weight: 700;
}}
QPushButton#studioPrimary:hover {{ background: #3f764f; }}
QPushButton#studioPrimary:pressed {{ background: #356642; }}
QPushButton#studioPrimary:disabled {{ background: #aebbb0; border-color: #aebbb0; color: #f4f5f2; }}
QFrame#videoSurface {{ background: #151716; border: 0; }}
QFrame#playbackBar {{ background: #181b19; border-top: 1px solid #303430; color: white; }}
QFrame#playbackBar QToolButton {{ min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; padding: 0; }}
QFrame#cueEditor, QFrame#cueListPanel, QFrame#contextPanel {{ background: {STUDIO_SURFACE}; border: 0; }}
QLabel#sectionTitle {{ font-size: 14px; font-weight: 700; color: #252a27; }}
QLabel#fieldLabel {{ color: #6b736e; font-size: 12px; font-weight: 600; }}
QLabel#timelineTimecode {{ color: #39453e; font-family: Consolas; font-weight: 700; font-size: 13px; }}
QPlainTextEdit#cueText {{
    background: #fffefa; border: 1px solid #cbd2c9; border-radius: {STUDIO_RADIUS}px;
    padding: 9px; selection-background-color: {STUDIO_ACCENT}; font-size: 15px;
}}
QPlainTextEdit#cueText:focus {{ border: 1px solid #709a78; }}
QFrame#timelineHost {{ background: #f6f1e7; border-top: 1px solid #d3c9b9; }}
QTabWidget#contextDrawer::pane {{ border: 0; border-top: 1px solid #dedbd3; background: {STUDIO_SURFACE}; }}
QTabWidget#contextDrawer QTabBar::tab {{ min-height: 38px; padding: 1px 12px; min-width: 58px; color: #555d58; background: transparent; }}
QTabWidget#contextDrawer QTabBar::tab:hover {{ background: #f1f2ed; }}
QTabWidget#contextDrawer QTabBar::tab:selected {{ color: #2f7349; font-weight: 700; border-bottom: 2px solid #4f8a61; }}
QTableView#cueTable {{ background: {STUDIO_SURFACE}; alternate-background-color: #fcfaf6; border: 1px solid {STUDIO_BORDER_SOFT}; gridline-color: transparent; selection-background-color: #dceadb; selection-color: #172019; outline: 0; }}
QTableView#cueTable::item {{ padding: 6px 4px; border-bottom: 1px solid #f0ece5; }}
QTableView#cueTable::item:hover {{ background: #f2f4ef; }}
QTableView#cueTable::item:selected {{ background: #dceadb; color: #172019; }}
QHeaderView::section {{ background: #f6f3ed; color: #5f6861; border: 0; border-bottom: 1px solid #e0dbd1; padding: 8px 4px; font-weight: 600; }}
QPushButton#filterChip {{ background: #faf8f3; border: 1px solid #e0dbd1; border-radius: {STUDIO_RADIUS}px; min-height: 34px; padding: 1px 9px; color: #4b514d; }}
QPushButton#filterChip:hover {{ background: #f0f2ec; border-color: #d2d9d0; }}
QPushButton#filterChip:checked {{ background: {STUDIO_ACCENT_SOFT}; border-color: #b9cfbb; color: #27623e; font-weight: 700; }}
QLineEdit#cueSearch, QComboBox, QSpinBox, QDoubleSpinBox {{ background: #fffefa; color: {INK}; border: 1px solid #d5d1c8; border-radius: {STUDIO_RADIUS}px; min-height: 32px; padding: 0 8px; selection-background-color: {STUDIO_ACCENT}; }}
QLineEdit#cueSearch:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: #71987a; }}
QFrame#contextCard {{ background: #fcfaf6; border: 1px solid #e4dfd6; border-radius: {STUDIO_RADIUS}px; }}
QFrame#styleSection {{ background: transparent; border: 0; border-bottom: 1px solid #ebe6dd; }}
QToolButton#styleSectionHeader {{ background: transparent; border: 0; min-height: 30px; padding: 0; color: #303732; font-weight: 700; text-align: left; }}
QToolButton#styleSectionHeader:hover {{ color: #2f7349; }}
QLabel#styleSectionHint {{ color: #7b817b; font-size: 11px; padding: 0 0 2px 22px; }}
QLabel#styleFieldLabel {{ color: #68716a; font-size: 11px; font-weight: 600; }}
QFrame#stylePanelHeader {{ background: #f1f5ed; border: 1px solid #dbe6d8; border-radius: 7px; }}
QLabel#stylePanelHeaderTitle {{ color: #2f5f3b; font-size: 12px; font-weight: 800; }}
QLabel#stylePanelHeaderMeta {{ color: #6d756e; font-size: 11px; }}
QToolButton#styleAnchor {{ background: #fffefa; border: 1px solid #d8d2c8; border-radius: 4px; min-width: 30px; max-width: 30px; min-height: 25px; max-height: 25px; padding: 0; }}
QToolButton#styleAnchor:hover {{ background: #edf2eb; border-color: #b9c8b9; }}
QToolButton#styleAnchor:checked {{ background: #dfeadf; border-color: #76a080; color: #27623e; }}
QToolButton#styleEmphasis {{ background: #fffefa; border: 1px solid #d8d2c8; border-radius: 4px; min-width: 31px; max-width: 31px; min-height: 29px; max-height: 29px; padding: 0; font-weight: 700; }}
QToolButton#styleEmphasis:checked {{ background: #dfeadf; border-color: #76a080; color: #27623e; }}
QLabel#cardTitle {{ color: #343a36; font-size: 13px; font-weight: 700; }}
QLabel#cardMeta {{ color: {STUDIO_MUTED}; font-size: 12px; }}
QPlainTextEdit#contextText {{ background: transparent; border: 0; padding: 1px; selection-background-color: {STUDIO_ACCENT}; }}
QLabel#contextValue {{ color: #343a36; padding: 2px 0; }}
QFrame#panelDivider {{ background: #e3ded5; min-height: 1px; max-height: 1px; }}
QScrollArea#contextScroll, QScrollArea#contextScroll QWidget#qt_scrollarea_viewport {{ background: {STUDIO_SURFACE}; border: 0; }}
QWidget#contextViewport, QWidget#contextContent {{ background: {STUDIO_SURFACE}; }}
QSplitter::handle {{ background: #ddd8ce; }}
QSplitter::handle:hover {{ background: #9eb8a2; }}
QScrollBar#timelineHorizontalScroll:horizontal {{ background: #e4dac9; height: 16px; margin: 1px 0; }}
QScrollBar#timelineHorizontalScroll::handle:horizontal {{ background: #9d9a8f; min-width: 36px; border-radius: 4px; margin: 2px; }}
QScrollBar#timelineHorizontalScroll::handle:horizontal:hover {{ background: #777f77; }}
QScrollBar#timelineTrackScroll:vertical {{ background: #e4dac9; width: 14px; }}
QScrollBar#timelineTrackScroll::handle:vertical {{ background: #a6a094; min-height: 28px; border-radius: 4px; margin: 2px; }}
QScrollBar#timelineHorizontalScroll::add-line, QScrollBar#timelineHorizontalScroll::sub-line,
QScrollBar#timelineTrackScroll::add-line, QScrollBar#timelineTrackScroll::sub-line {{ width: 0; height: 0; }}
QToolTip {{ background: #fffdf8; color: {INK}; border: 1px solid #cfc5b7; border-radius: 4px; padding: 5px 7px; }}
QFrame#studioWindowControls {{ background: transparent; border: 0; }}
QToolButton#studioWindowControl {{ background: transparent; border: 0; border-radius: 4px; min-width: 28px; max-width: 28px; min-height: 26px; max-height: 26px; padding: 0; }}
QToolButton#studioWindowControl:hover {{ background: #e9eee7; }}
QToolButton#studioWindowControlClose:hover {{ background: #d96d62; }}
"""


def _icon(name: str, color: str = INK):
    return qta.icon(name, color=color)


def _format_ms(milliseconds: int) -> str:
    total = max(0, int(milliseconds))
    minutes, remainder = divmod(total, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


class _StudioNativeKeyFilter(QAbstractNativeEventFilter):
    """Bridge Win32 key messages that never become Qt events on the mpv surface."""

    _SPECIAL_KEYS = {
        0x20: Qt.Key.Key_Space,
        0x25: Qt.Key.Key_Left,
        0x26: Qt.Key.Key_Up,
        0x27: Qt.Key.Key_Right,
        0x28: Qt.Key.Key_Down,
        0x2E: Qt.Key.Key_Delete,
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
        if msg.message not in (0x0100, 0x0104) or (msg.lParam & (1 << 30)):
            return False, 0
        page = self.page
        if not page.isVisible() or page._editing_has_focus():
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


class LazyFontComboBox(StudioComboBox):
    """Load the system font database only when the Style font picker opens."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fonts_loaded = False
        self.addItem("Microsoft YaHei UI")

    def showPopup(self) -> None:
        if not self._fonts_loaded:
            current = self.currentText()
            families = QFontDatabase.families()
            self.clear()
            self.addItems(families)
            if current and self.findText(current) < 0:
                self.addItem(current)
            self.setCurrentText(current)
            self._fonts_loaded = True
        super().showPopup()


class ShortcutSettingsDialog(QDialog):
    def __init__(self, shortcuts: dict[str, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Studio 快捷键")
        self.resize(620, 620)
        apply_secondary_surface_theme(self)
        self.setStyleSheet(
            SECONDARY_SURFACE_QSS
            + "QTableWidget { background: #fffdf9; border: 1px solid #ddd8ce; gridline-color: #ebe6dd; }"
            + "QHeaderView::section { background: #eee8dc; color: #303632; border-bottom: 1px solid #d6ccbc; }"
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


_KNOWN_SPEAKER_COLORS = {
    "moss": "#5f9270",
    "玩家": "#6186b0",
    "player": "#6186b0",
    "莉莉丝": "#8d70a0",
    "lilith": "#8d70a0",
    "系统": "#858179",
    "system": "#858179",
    "s01": "#aa855d",
    "s02": "#9b7180",
    "s03": "#628c79",
}
_FALLBACK_SPEAKER_COLORS = ("#638d85", "#9a7f62", "#687f9c", "#7e8363", "#906c76")


def _speaker_name(project: SubtitleProject | None, speaker_id: str) -> str:
    if project:
        for speaker in project.speakers:
            if speaker.id == speaker_id:
                return speaker.name or speaker.id
    return speaker_id


def _speaker_color(project: SubtitleProject | None, speaker_id: str) -> QColor:
    name = _speaker_name(project, speaker_id)
    for candidate in (speaker_id, name):
        known = _KNOWN_SPEAKER_COLORS.get(candidate.strip().lower())
        if known:
            return QColor(known)
    if project:
        for speaker in project.speakers:
            if speaker.id == speaker_id and QColor.isValidColor(speaker.color):
                return QColor(speaker.color)
    stable = sum((index + 1) * ord(char) for index, char in enumerate(speaker_id))
    return QColor(_FALLBACK_SPEAKER_COLORS[stable % len(_FALLBACK_SPEAKER_COLORS)])


def _cue_status(project: SubtitleProject | None, cue: StudioCue) -> str:
    statuses = project.studio_state.get("cue_statuses", {}) if project else {}
    if isinstance(statuses, dict):
        value = str(statuses.get(cue.id, "") or "").strip().lower()
        if value in {"pending", "issue", "done"}:
            return value
    if not cue.text.strip() or cue.end_ms <= cue.start_ms:
        return "issue"
    return "done" if cue.text != cue.original_text else "pending"


def _cue_review_level(project: SubtitleProject | None, cue: StudioCue) -> str:
    risks = project.studio_state.get("review_risks", {}) if project else {}
    row = risks.get(cue.id, {}) if isinstance(risks, dict) else {}
    return str(row.get("level", "confident")) if isinstance(row, dict) else "confident"


def _cue_review_score(project: SubtitleProject | None, cue: StudioCue) -> int:
    risks = project.studio_state.get("review_risks", {}) if project else {}
    row = risks.get(cue.id, {}) if isinstance(risks, dict) else {}
    try:
        return int(row.get("score", 0)) if isinstance(row, dict) else 0
    except (TypeError, ValueError):
        return 0


def _cue_explicitly_confirmed(project: SubtitleProject | None, cue: StudioCue) -> bool:
    statuses = project.studio_state.get("cue_statuses", {}) if project else {}
    return isinstance(statuses, dict) and str(statuses.get(cue.id, "")).lower() == "done"


class CueTableModel(QAbstractTableModel):
    HEADERS = ("#", "开始时间", "说话人", "文本", "状态")

    def __init__(self, project: SubtitleProject | None = None, parent=None):
        super().__init__(parent)
        self.project = project
        self.filter_status = "all"
        self.query = ""
        self._rows: list[int] = []
        self._cue_row_lookup: dict[str, int] = {}
        self._rebuild_rows()

    def _rebuild_rows(self) -> None:
        self._rows = []
        self._cue_row_lookup = {}
        if not self.project:
            return
        needle = self.query.casefold().strip()
        for row, cue in enumerate(self.project.cues):
            status = _cue_status(self.project, cue)
            speaker = _speaker_name(self.project, cue.speaker_id)
            if self.filter_status == "priority":
                if _cue_explicitly_confirmed(self.project, cue) or _cue_review_level(self.project, cue) == "confident":
                    continue
            elif self.filter_status != "all" and status != self.filter_status:
                continue
            if needle and needle not in f"{cue.text} {cue.speaker_id} {speaker}".casefold():
                continue
            self._rows.append(row)
        if self.filter_status == "priority":
            self._rows.sort(
                key=lambda source_row: (
                    -_cue_review_score(self.project, self.project.cues[source_row]),
                    self.project.cues[source_row].start_ms,
                    self.project.cues[source_row].id,
                )
            )
        self._cue_row_lookup = {
            self.project.cues[source_row].id: row
            for row, source_row in enumerate(self._rows)
        }

    def set_filter(self, status: str) -> None:
        self.beginResetModel()
        self.filter_status = status if status in {"all", "priority", "pending", "issue", "done"} else "all"
        self._rebuild_rows()
        self.endResetModel()

    def set_query(self, query: str) -> None:
        self.beginResetModel()
        self.query = str(query or "")
        self._rebuild_rows()
        self.endResetModel()

    def source_row(self, row: int) -> int:
        return self._rows[row]

    def cue_at(self, row: int) -> StudioCue:
        return self.project.cues[self.source_row(row)]

    def row_for_cue_id(self, cue_id: str) -> int:
        return self._cue_row_lookup.get(str(cue_id), -1)

    def set_project(self, project: SubtitleProject | None) -> None:
        self.beginResetModel()
        self.project = project
        self._rebuild_rows()
        self.endResetModel()

    def refresh(self) -> None:
        self.beginResetModel()
        self._rebuild_rows()
        self.endResetModel()
        if self.rowCount():
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, 4))

    def refresh_cue(self, cue_id: str, columns: tuple[int, ...] | None = None) -> None:
        if self.filter_status != "all" or self.query.strip():
            self.refresh()
            return
        row = self.row_for_cue_id(cue_id)
        if row >= 0:
            changed_columns = columns if columns is not None else tuple(range(self.columnCount()))
            for column in changed_columns:
                if 0 <= column < self.columnCount():
                    self.dataChanged.emit(self.index(row, column), self.index(row, column))

    def rowCount(self, _parent=QModelIndex()) -> int:
        return len(self._rows)

    def columnCount(self, _parent=QModelIndex()) -> int:
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.HEADERS[section]
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not self.project:
            return None
        cue = self.cue_at(index.row())
        status = _cue_status(self.project, cue)
        if role == Qt.ItemDataRole.UserRole:
            return cue.id
        if role == Qt.ItemDataRole.DisplayRole:
            values = (
                self.source_row(index.row()) + 1,
                _format_ms(cue.start_ms),
                _speaker_name(self.project, cue.speaker_id),
                cue.text,
                {"pending": "待确认", "issue": "有问题", "done": "已完成"}[status],
            )
            if index.column() == 4 and self.filter_status == "priority":
                return {"high": "高风险", "suggested": "建议检查"}.get(
                    _cue_review_level(self.project, cue), "待确认"
                )
            return values[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            risks = self.project.studio_state.get("review_risks", {})
            row = risks.get(cue.id, {}) if isinstance(risks, dict) else {}
            reasons = row.get("reasons", []) if isinstance(row, dict) else []
            if reasons:
                return "；".join(str(reason) for reason in reasons)
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 2:
            return _speaker_color(self.project, cue.speaker_id).darker(120)
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 4:
            if self.filter_status == "priority":
                return QColor(
                    STUDIO_ERROR
                    if _cue_review_level(self.project, cue) == "high"
                    else STUDIO_WARNING
                )
            return QColor({"pending": "#9a6b2f", "issue": "#b24d43", "done": "#477f59"}[status])
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() in {0, 1, 4}:
            return int(Qt.AlignmentFlag.AlignCenter)
        return None


class CueBadgeDelegate(QStyledItemDelegate):
    """Paint low-noise speaker and status badges without adding cell widgets."""

    def paint(self, painter, option, index) -> None:
        if index.column() not in {2, 4}:
            super().paint(painter, option, index)
            return
        prepared = QStyleOptionViewItem(option)
        self.initStyleOption(prepared, index)
        text = prepared.text
        prepared.text = ""
        style = prepared.widget.style() if prepared.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, prepared, painter, prepared.widget)

        if index.column() == 2:
            cue = index.model().cue_at(index.row())
            color = _speaker_color(index.model().project, cue.speaker_id)
            fill = color.lighter(172)
            foreground = color.darker(145)
            width = min(option.rect.width() - 8, max(52, QFontMetrics(option.font).horizontalAdvance(text) + 22))
        else:
            cue = index.model().cue_at(index.row())
            if index.model().filter_status == "priority":
                high = _cue_review_level(index.model().project, cue) == "high"
                fill, foreground = (
                    (QColor("#f7dfdc"), QColor(STUDIO_ERROR))
                    if high
                    else (QColor("#f6ead8"), QColor(STUDIO_WARNING))
                )
            else:
                status = _cue_status(index.model().project, cue)
                palette = {
                    "pending": (QColor("#f6ead8"), QColor(STUDIO_WARNING)),
                    "issue": (QColor("#f7dfdc"), QColor(STUDIO_ERROR)),
                    "done": (QColor("#e2eee2"), QColor(STUDIO_ACCENT)),
                }
                fill, foreground = palette[status]
            width = min(option.rect.width() - 8, 58)
        badge = QRectF(
            option.rect.left() + (option.rect.width() - width) / 2,
            option.rect.top() + (option.rect.height() - 24) / 2,
            width,
            24,
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(badge, 5, 5)
        painter.setPen(foreground)
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class MpvCanvas(QFrame):
    position_changed = Signal(float)
    playback_state_changed = Signal(bool)
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("videoSurface")
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.controller: MpvController | None = None
        self._media_path = ""
        self._ass_path = ""
        self._subtitle_load_attempts = 0
        self._base_time = 0.0
        self._playback_rate = 1.0
        self._paused = True
        self._duration = 0.0
        self._eof_reached = False
        self._clock = QElapsedTimer()
        self._clock.start()
        self._tick_clock = QElapsedTimer()
        self._tick_clock.start()
        self._last_visual_tick_ns = 0
        self._update_intervals_ms: list[float] = []
        self._dropped_visual_frames = 0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._visual_tick)
        self._sync_timer = QTimer(self)
        self._sync_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._sync_timer.setInterval(150)
        self._sync_timer.timeout.connect(self._reconcile_position)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def load(self, media_path: str, ass_path: str = "") -> None:
        self._media_path = media_path
        self._ass_path = ass_path
        try:
            if self.controller is None:
                self.controller = MpvController()
                log_path = studio_data_root() / "logs" / "mpv.log"
                log_path.parent.mkdir(parents=True, exist_ok=True)
                self.controller.start(int(self.winId()), log_path=str(log_path))
            self.controller.load(media_path)
            self._set_interpolation_base(0.0, paused=False)
            if ass_path and Path(ass_path).is_file():
                self._subtitle_load_attempts = 0
                QTimer.singleShot(100, self._load_subtitle_when_ready)
            self._timer.start()
            self._sync_timer.start()
        except (MpvUnavailableError, RuntimeError, OSError) as exc:
            self.error.emit(str(exc))

    def reload_subtitle(self, ass_path: str) -> None:
        self._ass_path = ass_path
        if self.controller and self.controller.running:
            self._subtitle_load_attempts = 0
            self._load_subtitle_when_ready()

    def _load_subtitle_when_ready(self) -> None:
        if not self._ass_path or not Path(self._ass_path).is_file():
            return
        if not self.controller or not self.controller.running:
            return
        try:
            self.controller.set_subtitle_file(self._ass_path)
        except RuntimeError as exc:
            self._subtitle_load_attempts += 1
            if self._subtitle_load_attempts < 20:
                QTimer.singleShot(100, self._load_subtitle_when_ready)
            else:
                self.error.emit(str(exc))

    def _set_interpolation_base(
        self,
        seconds: float,
        *,
        paused: bool | None = None,
        rate: float | None = None,
    ) -> None:
        self._base_time = self._clamp_position(seconds)
        previous_paused = self._paused
        if paused is not None:
            self._paused = bool(paused)
        if rate is not None:
            self._playback_rate = min(8.0, max(0.1, float(rate)))
        self._clock.restart()
        self.position_changed.emit(self._base_time)
        if self._paused != previous_paused:
            self.playback_state_changed.emit(self._paused)

    def _clamp_position(self, seconds: float) -> float:
        value = max(0.0, float(seconds))
        return min(value, self._duration) if self._duration > 0.0 else value

    def visual_position(self) -> float:
        seconds = self._base_time
        if not self._paused and not self._eof_reached:
            seconds += self._clock.elapsed() / 1000.0 * self._playback_rate
        return self._clamp_position(seconds)

    @property
    def at_eof(self) -> bool:
        return self._eof_reached

    def _set_eof(self, reached: bool) -> None:
        reached = bool(reached)
        self._eof_reached = reached
        if reached:
            self._set_interpolation_base(self._duration or self._base_time, paused=True)

    def _visual_tick(self) -> None:
        now_ns = self._tick_clock.nsecsElapsed()
        if self._last_visual_tick_ns:
            interval = (now_ns - self._last_visual_tick_ns) / 1_000_000
            self._update_intervals_ms.append(interval)
            if len(self._update_intervals_ms) > 1200:
                del self._update_intervals_ms[:200]
            self._dropped_visual_frames += max(0, round(interval / 16.667) - 1)
        self._last_visual_tick_ns = now_ns
        if self._paused:
            return
        seconds = self.visual_position()
        if self._duration > 0.0 and seconds >= self._duration:
            self._set_eof(True)
            return
        self.position_changed.emit(seconds)

    def _reconcile_position(self) -> None:
        if not self.controller or not self.controller.running:
            self._timer.stop()
            self._sync_timer.stop()
            return
        try:
            duration = self.controller.get_property("duration")
            paused = bool(self.controller.get_property("pause", self._paused))
            speed = float(self.controller.get_property("speed", self._playback_rate) or self._playback_rate)
            eof_reached = bool(self.controller.get_property("eof-reached", False))
            idle_active = bool(self.controller.get_property("idle-active", False))
            # Read the clock last. At 8x, anchoring to a timestamp fetched
            # before the other IPC properties can itself introduce visible drift.
            value = self.controller.get_property("time-pos")
            if value is None:
                value = self.controller.get_property("playback-time")
            if duration is not None:
                self._duration = max(0.0, float(duration))
            actual = self._clamp_position(float(value or 0.0))
            at_end = self._duration > 0.0 and actual >= self._duration - 0.001
            if eof_reached or (at_end and (paused or idle_active)):
                self._set_eof(True)
                return
            self._eof_reached = False
            visual = self.visual_position()
            drift = actual - visual
            anchor = actual if abs(drift) >= 0.04 else visual + drift * 0.25
            self._set_interpolation_base(anchor, paused=paused, rate=speed)
            self._sync_timer.setInterval(50 if speed >= 4.0 else 75 if speed >= 2.0 else 150)
        except (RuntimeError, TypeError, ValueError):
            pass

    def seek(self, seconds: float, *, accurate: bool = True) -> None:
        if not self.controller:
            return
        target = self._clamp_position(seconds)
        self.controller.seek(target, accurate=accurate)
        self._eof_reached = False
        self._set_interpolation_base(target)

    def set_paused(self, paused: bool) -> None:
        if not self.controller:
            return
        current = self.visual_position()
        self.controller.set_paused(paused)
        if not paused:
            self._eof_reached = False
        self._set_interpolation_base(current, paused=paused)

    def set_speed(self, value: float) -> None:
        if not self.controller:
            return
        current = self.visual_position()
        try:
            actual_time = self.controller.get_property("time-pos", current)
            if actual_time is not None:
                current = self._clamp_position(float(actual_time))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass
        self.controller.set_speed(value)
        try:
            actual_rate = float(self.controller.get_property("speed", value) or value)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            actual_rate = float(value)
        self._sync_timer.setInterval(50 if actual_rate >= 4.0 else 75 if actual_rate >= 2.0 else 150)
        self._set_interpolation_base(current, rate=actual_rate)

    def playback_metrics(self) -> dict[str, float | int]:
        ordered = sorted(self._update_intervals_ms)
        p95 = ordered[min(len(ordered) - 1, round((len(ordered) - 1) * 0.95))] if ordered else 0.0
        average = sum(ordered) / len(ordered) if ordered else 0.0
        return {
            "samples": len(ordered),
            "average_interval_ms": round(average, 3),
            "p95_interval_ms": round(p95, 3),
            "dropped_frames": self._dropped_visual_frames,
        }

    def close_player(self) -> None:
        self._timer.stop()
        self._sync_timer.stop()
        if self.controller:
            self.controller.close()
            self.controller = None


class SubtitlePositionOverlay(QWidget):
    """Drag a subtitle proxy in video space without touching mpv rendering."""

    position_moved = Signal(int, int)
    position_committed = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.play_res_x = 1920
        self.play_res_y = 1080
        self.position_x = 960
        self.position_y = 960
        self.text = "当前字幕"
        self._dragging = False
        self.hide()

    def set_video_position(self, x: int, y: int, play_res_x: int, play_res_y: int) -> None:
        self.play_res_x = max(1, int(play_res_x))
        self.play_res_y = max(1, int(play_res_y))
        self.position_x = min(self.play_res_x, max(0, int(x)))
        self.position_y = min(self.play_res_y, max(0, int(y)))
        self.update()

    def set_text(self, value: str) -> None:
        self.text = str(value or "当前字幕")
        self.update()

    def _screen_point(self) -> QPoint:
        return QPoint(
            round(self.position_x * self.width() / self.play_res_x),
            round(self.position_y * self.height() / self.play_res_y),
        )

    def _video_point(self, point: QPoint) -> tuple[int, int]:
        x = round(point.x() * self.play_res_x / max(1, self.width()))
        y = round(point.y() * self.play_res_y / max(1, self.height()))
        snap_x = self.play_res_x // 2
        snap_y = round(self.play_res_y * 0.9)
        threshold_x = round(14 * self.play_res_x / max(1, self.width()))
        threshold_y = round(14 * self.play_res_y / max(1, self.height()))
        if abs(x - snap_x) <= threshold_x:
            x = snap_x
        if abs(y - snap_y) <= threshold_y:
            y = snap_y
        return min(self.play_res_x, max(0, x)), min(self.play_res_y, max(0, y))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        point = self._screen_point()
        painter.setPen(QPen(QColor(255, 255, 255, 125), 1, Qt.PenStyle.DashLine))
        painter.drawLine(self.width() // 2, 0, self.width() // 2, self.height())
        painter.drawLine(0, round(self.height() * 0.9), self.width(), round(self.height() * 0.9))
        metrics = QFontMetrics(painter.font())
        width = min(max(140, metrics.horizontalAdvance(self.text) + 28), max(140, self.width() - 16))
        rect = QRectF(point.x() - width / 2, point.y() - 20, width, 40)
        rect.moveLeft(min(max(8, rect.left()), max(8, self.width() - width - 8)))
        rect.moveTop(min(max(8, rect.top()), max(8, self.height() - 48)))
        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.setBrush(QColor(20, 24, 22, 190))
        painter.drawRoundedRect(rect, 5, 5)
        painter.drawText(rect.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignCenter, self.text)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._dragging = True
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.position_x, self.position_y = self._video_point(event.position().toPoint())
        self.position_moved.emit(self.position_x, self.position_y)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._dragging:
            return
        self.position_x, self.position_y = self._video_point(event.position().toPoint())
        self.position_moved.emit(self.position_x, self.position_y)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        self._dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.position_x, self.position_y = self._video_point(event.position().toPoint())
        self.position_moved.emit(self.position_x, self.position_y)
        self.position_committed.emit(self.position_x, self.position_y)
        self.update()


class _TimelineInlineEdit(QLineEdit):
    commit_requested = Signal()
    cancel_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.commit_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _StyleColorEdit(QLineEdit):
    clicked = Signal()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class WaveformTimeline(QWidget):
    cue_selected = Signal(str)
    seek_requested = Signal(float)
    timing_changed = Signal(str, int, int)
    context_menu_requested = Signal(str, object)
    razor_split_requested = Signal(str, int)
    text_edit_committed = Signal(str, bool, str)

    TRACK_HEADER_WIDTH = 228
    RULER_HEIGHT = 34
    SPEAKER_TRACK_HEIGHT = 48
    TRANSLATION_TRACK_HEIGHT = 44
    WAVEFORM_TRACK_HEIGHT = 104

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.project: SubtitleProject | None = None
        self.cache: WaveformCache | None = None
        self.visible_start_ms = 0
        self.visible_duration_ms = 60_000
        self.playhead_ms = 0
        self.selected_id = ""
        self.bilingual = False
        self.waveform_visible = True
        self.hidden_speakers: set[str] = set()
        self.locked_speakers: set[str] = set()
        self._hover_header_action: tuple[str, str] | None = None
        self._drag = None
        self._pan_drag = None
        self._pan_drag_moved = False
        self._drag_preview: tuple[int, int] | None = None
        self.tool_mode = "selection"
        self.horizontal_scrollbar = QScrollBar(Qt.Orientation.Horizontal, self)
        self.horizontal_scrollbar.setObjectName("timelineHorizontalScroll")
        self.horizontal_scrollbar.valueChanged.connect(self._horizontal_scrolled)
        self.vertical_scrollbar = QScrollBar(Qt.Orientation.Vertical, self)
        self.vertical_scrollbar.setObjectName("timelineTrackScroll")
        self.vertical_scrollbar.valueChanged.connect(lambda _value: self.update())
        self._inline_editor: _TimelineInlineEdit | None = None
        self._inline_target: tuple[str, bool] | None = None
        self._cues_by_start: list[StudioCue] = []
        self._cue_starts: list[int] = []
        self._cue_prefix_max_ends: list[int] = []
        self._speaker_ids: list[str] = []
        self._project_duration_ms = 0
        self._text_layout_cache: dict[tuple, str] = {}

    def _duration_ms(self) -> int:
        return self._project_duration_ms

    def _rebuild_cue_index(self) -> None:
        cues = sorted(self.project.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id)) if self.project else []
        self._cues_by_start = cues
        self._cue_starts = [cue.start_ms for cue in cues]
        self._cue_prefix_max_ends = []
        maximum_end = 0
        for cue in cues:
            maximum_end = max(maximum_end, cue.end_ms)
            self._cue_prefix_max_ends.append(maximum_end)
        self._speaker_ids = list(dict.fromkeys(cue.speaker_id for cue in cues))
        self._project_duration_ms = max(
            int(self.project.media.duration_ms or 0) if self.project else 0,
            maximum_end,
        )
        self._text_layout_cache.clear()

    def _cues_intersecting(self, start_ms: int, end_ms: int) -> list[StudioCue]:
        if not self._cues_by_start or end_ms <= start_ms:
            return []
        left = bisect_right(self._cue_prefix_max_ends, int(start_ms))
        right = bisect_left(self._cue_starts, int(end_ms))
        return [cue for cue in self._cues_by_start[left:right] if cue.end_ms > start_ms]

    def visible_cues(self) -> list[StudioCue]:
        return self._cues_intersecting(
            self.visible_start_ms,
            self.visible_start_ms + self.visible_duration_ms,
        )

    def invalidate_cue(self, cue_id: str, *, timing: bool = False) -> None:
        cue_id = str(cue_id)
        self._text_layout_cache = {
            key: value for key, value in self._text_layout_cache.items() if key[0] != cue_id
        }
        if timing:
            self._rebuild_cue_index()
            self._sync_scrollbars()
        self.update()

    def reindex_project(self) -> None:
        self._rebuild_cue_index()
        self._sync_scrollbars()
        self.update()

    def _content_right(self) -> int:
        return max(self.TRACK_HEADER_WIDTH + 1, self.width() - (self.vertical_scrollbar.width() if self.vertical_scrollbar.isVisible() else 0))

    def _canvas_bottom(self) -> int:
        return max(self.RULER_HEIGHT + 1, self.height() - (self.horizontal_scrollbar.height() if self.horizontal_scrollbar.isVisible() else 0))

    def _track_viewport(self) -> QRectF:
        waveform_height = self.WAVEFORM_TRACK_HEIGHT if self.waveform_visible else 0
        return QRectF(
            0,
            self.RULER_HEIGHT,
            self._content_right(),
            max(0, self._canvas_bottom() - self.RULER_HEIGHT - waveform_height),
        )

    def _sync_scrollbars(self) -> None:
        duration = self._duration_ms()
        maximum = max(0, duration - self.visible_duration_ms)
        self.horizontal_scrollbar.blockSignals(True)
        self.horizontal_scrollbar.setRange(0, maximum)
        self.horizontal_scrollbar.setPageStep(min(duration, self.visible_duration_ms))
        self.horizontal_scrollbar.setSingleStep(max(50, self.visible_duration_ms // 20))
        self.horizontal_scrollbar.setValue(min(maximum, self.visible_start_ms))
        self.horizontal_scrollbar.setVisible(maximum > 0)
        self.horizontal_scrollbar.blockSignals(False)

        track_height = len(self.speaker_ids()) * self.SPEAKER_TRACK_HEIGHT
        if self.bilingual:
            track_height += self.TRANSLATION_TRACK_HEIGHT
        track_maximum = max(0, track_height - round(self._track_viewport().height()))
        self.vertical_scrollbar.setRange(0, track_maximum)
        self.vertical_scrollbar.setPageStep(max(1, round(self._track_viewport().height())))
        self.vertical_scrollbar.setVisible(track_maximum > 0)
        scrollbar_height = self.horizontal_scrollbar.sizeHint().height()
        scrollbar_width = self.vertical_scrollbar.sizeHint().width()
        self.horizontal_scrollbar.setGeometry(
            self.TRACK_HEADER_WIDTH,
            self.height() - scrollbar_height,
            max(0, self.width() - self.TRACK_HEADER_WIDTH - (scrollbar_width if self.vertical_scrollbar.isVisible() else 0)),
            scrollbar_height,
        )
        self.vertical_scrollbar.setGeometry(
            self.width() - scrollbar_width,
            self.RULER_HEIGHT,
            scrollbar_width,
            max(0, self._canvas_bottom() - self.RULER_HEIGHT),
        )

    def _horizontal_scrolled(self, value: int) -> None:
        self.visible_start_ms = int(value)
        self.update()

    def set_visible_window(self, start_ms: int, duration_ms: int) -> None:
        duration = self._duration_ms()
        self.visible_duration_ms = min(max(1000, int(duration_ms)), max(1000, duration or int(duration_ms)))
        maximum = max(0, duration - self.visible_duration_ms)
        self.visible_start_ms = min(maximum, max(0, int(start_ms)))
        self._sync_scrollbars()
        self.update()

    def reveal_playhead(self, milliseconds: int, *, force: bool = False) -> bool:
        left = self.visible_start_ms
        right = left + self.visible_duration_ms
        threshold = left + round(self.visible_duration_ms * 0.76)
        if not force and left <= milliseconds <= threshold:
            return False
        target = milliseconds - round(self.visible_duration_ms * (0.18 if milliseconds < left else 0.72))
        self.set_visible_window(target, self.visible_duration_ms)
        return True

    def set_tool_mode(self, mode: str) -> None:
        self.tool_mode = "razor" if mode == "razor" else "selection"
        self.setCursor(Qt.CursorShape.CrossCursor if self.tool_mode == "razor" else Qt.CursorShape.ArrowCursor)
        self.update()

    def set_project(self, project: SubtitleProject | None) -> None:
        self.project = project
        self._rebuild_cue_index()
        duration = project.media.duration_ms if project else 0
        self.visible_duration_ms = min(max(10_000, duration or 60_000), 300_000)
        self.visible_start_ms = 0
        self._sync_scrollbars()
        self.update()

    def set_cache(self, cache: WaveformCache | None) -> None:
        self.cache = cache
        if self.project and not self.project.media.duration_ms and cache:
            self.project.media.duration_ms = cache.metadata.duration_ms
        self.update()

    def set_playhead(self, milliseconds: int) -> None:
        previous = self.playhead_ms
        self.playhead_ms = max(0, int(milliseconds))
        old_x = self._time_to_x(previous)
        new_x = self._time_to_x(self.playhead_ms)
        left = min(old_x, new_x) - 46
        right = max(old_x, new_x) + 46
        dirty = QRectF(left, 0, max(2, right - left), self._canvas_bottom() + 2)
        self.update(dirty.toAlignedRect())

    def set_selected(self, cue_id: str) -> None:
        self.selected_id = str(cue_id)
        self.update()

    def set_bilingual(self, enabled: bool) -> None:
        self.bilingual = bool(enabled)
        self._sync_scrollbars()
        self.updateGeometry()
        self.update()

    def set_waveform_visible(self, enabled: bool) -> None:
        self.waveform_visible = bool(enabled)
        self._sync_scrollbars()
        self.update()

    def speaker_ids(self) -> list[str]:
        return list(self._speaker_ids)

    def _track_layout(self) -> tuple[dict[str, QRectF], QRectF | None, QRectF]:
        speakers = self.speaker_ids()
        speaker_rects: dict[str, QRectF] = {}
        top = self.RULER_HEIGHT - self.vertical_scrollbar.value()
        for speaker_id in speakers:
            speaker_rects[speaker_id] = QRectF(0, top, self.width(), self.SPEAKER_TRACK_HEIGHT)
            top += self.SPEAKER_TRACK_HEIGHT
        translation = None
        if self.bilingual:
            translation = QRectF(0, top, self.width(), self.TRANSLATION_TRACK_HEIGHT)
            top += self.TRANSLATION_TRACK_HEIGHT
        waveform_top = self._canvas_bottom() - (self.WAVEFORM_TRACK_HEIGHT if self.waveform_visible else 0)
        waveform = QRectF(0, waveform_top, self._content_right(), max(0, self._canvas_bottom() - waveform_top))
        return speaker_rects, translation, waveform

    def _time_to_x(self, milliseconds: int) -> float:
        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        return self.TRACK_HEADER_WIDTH + (milliseconds - self.visible_start_ms) * content_width / max(1, self.visible_duration_ms)

    def _x_to_time(self, x: float) -> int:
        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        return round(self.visible_start_ms + (x - self.TRACK_HEADER_WIDTH) * self.visible_duration_ms / content_width)

    def _cue_at(self, point: QPoint) -> tuple[StudioCue | None, str]:
        if not self.project or point.x() < self.TRACK_HEADER_WIDTH:
            return None, ""
        speaker_rects, translation, _waveform = self._track_layout()
        if translation and translation.contains(point):
            translations = self.project.generation_metadata.get("translations", {})
            if isinstance(translations, dict):
                for cue in reversed(self.visible_cues()):
                    if cue.id not in translations:
                        continue
                    if self._time_to_x(cue.start_ms) <= point.x() <= self._time_to_x(cue.end_ms):
                        return cue, "translation"
        for cue in reversed(self.visible_cues()):
            track = speaker_rects.get(cue.speaker_id)
            if not track or cue.speaker_id in self.hidden_speakers or not track.contains(point):
                continue
            left = self._time_to_x(cue.start_ms)
            right = self._time_to_x(cue.end_ms)
            if left - 5 <= point.x() <= right + 5:
                if abs(point.x() - left) <= 6:
                    return cue, "left"
                if abs(point.x() - right) <= 6:
                    return cue, "right"
                if left <= point.x() <= right:
                    return cue, "move"
        return None, ""

    def _snap_time(self, value: int, moving_id: str) -> int:
        threshold_ms = max(25, round(8 * self.visible_duration_ms / max(1, self.width())))
        candidates = [self.playhead_ms]
        if self.project:
            for cue in self._cues_intersecting(value - threshold_ms * 2, value + threshold_ms * 2):
                if cue.id != moving_id:
                    candidates.extend((cue.start_ms, cue.end_ms))
        nearest = min(candidates, key=lambda item: abs(item - value), default=value)
        if abs(nearest - value) <= threshold_ms:
            return nearest
        if self.cache:
            try:
                level, pairs = self.cache.read_window(value - threshold_ms, value + threshold_ms, 64)
                if len(pairs):
                    quiet = int((abs(pairs[:, 0]) + abs(pairs[:, 1])).argmin())
                    silence = max(0, value - threshold_ms) + round(
                        quiet * level.milliseconds_per_frame
                    )
                    if abs(silence - value) <= threshold_ms:
                        return silence
            except (OSError, ValueError):
                pass
        return value

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#eee6d7"))
        painter.fillRect(QRectF(0, 0, self.TRACK_HEADER_WIDTH, self._canvas_bottom()), QColor("#f8f3e9"))
        painter.fillRect(
            QRectF(self.TRACK_HEADER_WIDTH, 0, self._content_right() - self.TRACK_HEADER_WIDTH, self.RULER_HEIGHT),
            QColor("#e8decc"),
        )
        speaker_rects, translation_rect, waveform_rect = self._track_layout()
        track_viewport = self._track_viewport()

        for index, rect in enumerate(speaker_rects.values()):
            visible_rect = rect.intersected(track_viewport)
            if visible_rect.isEmpty():
                continue
            painter.fillRect(
                QRectF(self.TRACK_HEADER_WIDTH, visible_rect.top(), self._content_right() - self.TRACK_HEADER_WIDTH, visible_rect.height()),
                QColor("#f2eadc") if index % 2 == 0 else QColor("#efe6d7"),
            )
        if translation_rect:
            visible_translation = translation_rect.intersected(track_viewport)
            painter.fillRect(
                QRectF(self.TRACK_HEADER_WIDTH, visible_translation.top(), self._content_right() - self.TRACK_HEADER_WIDTH, visible_translation.height()),
                QColor("#f2e5d2"),
            )
        if self.waveform_visible:
            painter.fillRect(
                QRectF(self.TRACK_HEADER_WIDTH, waveform_rect.top(), self._content_right() - self.TRACK_HEADER_WIDTH, waveform_rect.height()),
                QColor("#e9dfcf"),
            )

        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        seconds_visible = max(1.0, self.visible_duration_ms / 1000.0)
        major_ms = 1000 if seconds_visible <= 12 else 2000 if seconds_visible <= 35 else 5000 if seconds_visible <= 100 else 10_000 if seconds_visible <= 300 else 30_000
        minor_ms = max(100, major_ms // 5)
        first_tick = (self.visible_start_ms // minor_ms) * minor_ms
        tick = first_tick
        while tick <= self.visible_start_ms + self.visible_duration_ms:
            x = self._time_to_x(tick)
            is_major = tick % major_ms == 0
            if is_major:
                painter.setPen(QPen(QColor("#c9bdab"), 1))
                painter.drawLine(round(x), self.RULER_HEIGHT - 10, round(x), self._canvas_bottom())
                painter.setPen(QColor("#4e5a52"))
                font = painter.font()
                font.setPointSize(9)
                painter.setFont(font)
                painter.drawText(round(x) + 5, 22, _format_ms(tick))
            else:
                painter.setPen(QPen(QColor("#baae9c"), 1))
                painter.drawLine(round(x), self.RULER_HEIGHT - 5, round(x), self.RULER_HEIGHT)
            tick += minor_ms

        painter.setPen(QPen(QColor("#d5cbbb"), 1))
        for rect in [*speaker_rects.values(), *([translation_rect] if translation_rect else []), waveform_rect]:
            if 0 <= rect.bottom() <= self._canvas_bottom():
                painter.drawLine(0, round(rect.bottom()), self._content_right(), round(rect.bottom()))
        painter.drawLine(self.TRACK_HEADER_WIDTH, 0, self.TRACK_HEADER_WIDTH, self._canvas_bottom())

        painter.save()
        painter.setClipRect(track_viewport)
        visible_cues = self.visible_cues()
        visible_by_speaker: dict[str, list[StudioCue]] = {}
        for cue in visible_cues:
            visible_by_speaker.setdefault(cue.speaker_id, []).append(cue)
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        for index, (speaker_id, rect) in enumerate(speaker_rects.items()):
            color = _speaker_color(self.project, speaker_id)
            name = _speaker_name(self.project, speaker_id)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(QRectF(14, rect.center().y() - 5, 10, 10))
            painter.setPen(QColor("#70766f"))
            painter.drawText(QRectF(34, rect.top(), 24, rect.height()), Qt.AlignmentFlag.AlignVCenter, letters[index % len(letters)])
            painter.setPen(QColor("#29302c"))
            name_font = painter.font()
            name_font.setBold(True)
            painter.setFont(name_font)
            painter.drawText(QRectF(55, rect.top(), 91, rect.height()), Qt.AlignmentFlag.AlignVCenter, name)
            name_font.setBold(False)
            painter.setFont(name_font)
            visibility = "fa5s.eye-slash" if speaker_id in self.hidden_speakers else "fa5s.eye"
            lock = "fa5s.lock" if speaker_id in self.locked_speakers else "fa5s.unlock"
            actions = (("visibility", visibility, 150), ("lock", lock, 178), ("more", "fa5s.ellipsis-h", 206))
            for action, icon_name, left in actions:
                action_rect = QRectF(left, rect.top() + 9, 24, 30)
                if self._hover_header_action == (speaker_id, action):
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor("#e3e5de"))
                    painter.drawRoundedRect(action_rect, 5, 5)
                _icon(icon_name, "#667069").paint(painter, action_rect.adjusted(5, 7, -5, -7).toRect())
            if speaker_id in self.hidden_speakers:
                continue
            for cue in visible_by_speaker.get(speaker_id, ()):
                left = self._time_to_x(cue.start_ms)
                right = self._time_to_x(cue.end_ms)
                if right < self.TRACK_HEADER_WIDTH or left > self._content_right():
                    continue
                clipped_left = max(self.TRACK_HEADER_WIDTH, left)
                clipped_right = min(self._content_right(), right)
                block = QRectF(clipped_left, rect.top() + 7, max(4, clipped_right - clipped_left), rect.height() - 14)
                selected = cue.id == self.selected_id
                fill = color.lighter(123 if selected else 135)
                painter.setPen(QPen(QColor("#267447") if selected else color.darker(118), 2.4 if selected else 1.2))
                painter.setBrush(fill)
                painter.drawRoundedRect(block, 5, 5)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color.darker(103))
                painter.drawRoundedRect(QRectF(block.left() + 1, block.top() + 1, 3, block.height() - 2), 1.5, 1.5)
                painter.setPen(QColor("#26302a"))
                available = max(8, int(block.width()) - 26)
                cache_key = (cue.id, cue.text, available, painter.font().key())
                label = self._text_layout_cache.get(cache_key)
                if label is None:
                    label = QFontMetrics(painter.font()).elidedText(cue.text, Qt.TextElideMode.ElideRight, available)
                    if len(self._text_layout_cache) >= 4096:
                        self._text_layout_cache.clear()
                    self._text_layout_cache[cache_key] = label
                painter.drawText(block.adjusted(11, 2, -8, -2), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine, label)
                if selected:
                    painter.setPen(QPen(QColor("#3d8658"), 1))
                    painter.setBrush(QColor("#fffdf9"))
                    for handle_x in (block.left(), block.right()):
                        painter.drawEllipse(QRectF(handle_x - 3, block.center().y() - 5, 6, 10))

        translations = self.project.generation_metadata.get("translations", {}) if self.project else {}
        if translation_rect:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#c68a52"))
            painter.drawEllipse(QRectF(14, translation_rect.center().y() - 5, 10, 10))
            painter.setPen(QColor("#303632"))
            translation_font = painter.font()
            translation_font.setBold(True)
            painter.setFont(translation_font)
            painter.drawText(QRectF(34, translation_rect.top(), 170, translation_rect.height()), Qt.AlignmentFlag.AlignVCenter, "翻译")
            translation_font.setBold(False)
            painter.setFont(translation_font)
            if isinstance(translations, dict):
                for cue in visible_cues:
                    text = str(translations.get(cue.id, "") or "")
                    if not text:
                        continue
                    left = max(self.TRACK_HEADER_WIDTH, self._time_to_x(cue.start_ms))
                    right = min(self._content_right(), self._time_to_x(cue.end_ms))
                    if right <= self.TRACK_HEADER_WIDTH or left >= self._content_right():
                        continue
                    block = QRectF(left, translation_rect.top() + 6, max(4, right - left), translation_rect.height() - 12)
                    painter.setPen(QPen(QColor("#c58b55"), 1))
                    painter.setBrush(QColor("#f1d6b8"))
                    painter.drawRoundedRect(block, 5, 5)
                    painter.setPen(QColor("#554333"))
                    label = QFontMetrics(painter.font()).elidedText(text, Qt.TextElideMode.ElideRight, max(8, int(block.width()) - 16))
                    painter.drawText(block.adjusted(8, 2, -6, -2), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine, label)

        painter.restore()

        if self.waveform_visible:
            painter.setPen(QColor("#313733"))
            _icon("fa5s.volume-up", "#687069").paint(painter, QRectF(14, waveform_rect.top() + 14, 16, 16).toRect())
            waveform_font = painter.font()
            waveform_font.setBold(True)
            painter.setFont(waveform_font)
            painter.drawText(QRectF(40, waveform_rect.top(), 150, 42), Qt.AlignmentFlag.AlignVCenter, "音频波形")
            waveform_font.setBold(False)
            painter.setFont(waveform_font)
            painter.setPen(QColor("#74766f"))
            painter.drawText(QRectF(40, waveform_rect.top() + 30, 150, 28), Qt.AlignmentFlag.AlignVCenter, "0.0 dB")
        if self.cache and self.waveform_visible:
            try:
                _level, pairs = self.cache.read_window(self.visible_start_ms, self.visible_start_ms + self.visible_duration_ms, content_width)
                if len(pairs):
                    center = waveform_rect.center().y()
                    amplitude = waveform_rect.height() * 0.42
                    peak = max(0.001, float(max(abs(pairs[:, 0]).max(), abs(pairs[:, 1]).max())))
                    gain = min(4.0, 0.72 / peak)
                    x_scale = content_width / max(1, len(pairs))
                    stride = max(1, round(len(pairs) / max(1, content_width / 2)))
                    upper: list[tuple[float, float]] = []
                    lower: list[tuple[float, float]] = []
                    for index in range(0, len(pairs), stride):
                        group = pairs[index : min(len(pairs), index + stride)]
                        high = max(float(pair[1]) for pair in group)
                        low = min(float(pair[0]) for pair in group)
                        x = self.TRACK_HEADER_WIDTH + index * x_scale
                        upper.append((x, center - high * gain * amplitude))
                        lower.append((x, center - low * gain * amplitude))
                    if upper:
                        envelope = QPainterPath()
                        envelope.moveTo(*upper[0])
                        for point in upper[1:]:
                            envelope.lineTo(*point)
                        for point in reversed(lower):
                            envelope.lineTo(*point)
                        envelope.closeSubpath()
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(QColor(62, 94, 68, 165))
                        painter.drawPath(envelope)
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.setPen(QPen(QColor("#385640"), 1.5))
                        for points in (upper, lower):
                            edge = QPainterPath()
                            edge.moveTo(*points[0])
                            for point in points[1:]:
                                edge.lineTo(*point)
                            painter.drawPath(edge)
                    painter.setPen(QPen(QColor("#9e9a90"), 1))
                    painter.drawLine(self.TRACK_HEADER_WIDTH, round(center), self._content_right(), round(center))
            except (OSError, ValueError):
                pass
        x = self._time_to_x(self.playhead_ms)
        painter.setPen(QPen(QColor("#cf4b43"), 1.5))
        painter.drawLine(round(x), 0, round(x), self._canvas_bottom())
        playhead_label = _format_ms(self.playhead_ms)
        label_width = 82
        label_left = min(max(self.TRACK_HEADER_WIDTH, x - label_width / 2), self._content_right() - label_width)
        label_rect = QRectF(label_left, 4, label_width, 23)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#cf4b43"))
        painter.drawRoundedRect(label_rect, 4, 4)
        painter.setPen(QColor("white"))
        label_font = painter.font()
        label_font.setBold(True)
        label_font.setPointSize(8)
        painter.setFont(label_font)
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, playhead_label)

    def mousePressEvent(self, event: QMouseEvent):
        point = event.position().toPoint()
        cue, _mode = self._cue_at(point)
        ruler_pan = (
            event.button() == Qt.MouseButton.LeftButton
            and point.y() < self.RULER_HEIGHT
            and point.x() >= self.TRACK_HEADER_WIDTH
        )
        middle_pan = event.button() == Qt.MouseButton.MiddleButton and cue is None
        if ruler_pan or middle_pan:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._pan_drag = (event.position().x(), self.visible_start_ms)
            self._pan_drag_moved = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if point.x() < self.TRACK_HEADER_WIDTH:
            speaker_rects, _translation, _waveform = self._track_layout()
            for speaker_id, rect in speaker_rects.items():
                if rect.contains(point):
                    if 150 <= point.x() < 178:
                        (self.hidden_speakers.remove if speaker_id in self.hidden_speakers else self.hidden_speakers.add)(speaker_id)
                    elif 178 <= point.x() < 206:
                        (self.locked_speakers.remove if speaker_id in self.locked_speakers else self.locked_speakers.add)(speaker_id)
                    elif 206 <= point.x() <= self.TRACK_HEADER_WIDTH:
                        self.context_menu_requested.emit(self.selected_id, self.mapToGlobal(point))
                    self.update()
                    return
        cue, mode = self._cue_at(point)
        if cue:
            self.selected_id = cue.id
            self.cue_selected.emit(cue.id)
            if self.tool_mode == "razor" and mode != "translation":
                self.razor_split_requested.emit(cue.id, self._x_to_time(event.position().x()))
                self.update()
                return
            if mode != "translation" and cue.speaker_id not in self.locked_speakers:
                self._drag = (cue.id, mode, event.position().x(), cue.start_ms, cue.end_ms)
        else:
            milliseconds = self._x_to_time(event.position().x())
            self.playhead_ms = milliseconds
            self.seek_requested.emit(milliseconds / 1000.0)
        self.update()

    def contextMenuEvent(self, event) -> None:
        cue, _mode = self._cue_at(event.pos())
        self.context_menu_requested.emit(cue.id if cue else "", event.globalPos())

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseDoubleClickEvent(event)
        cue, mode = self._cue_at(event.position().toPoint())
        if not cue:
            return super().mouseDoubleClickEvent(event)
        self.selected_id = cue.id
        self.cue_selected.emit(cue.id)
        translation = mode == "translation"
        translations = self.project.generation_metadata.get("translations", {}) if self.project else {}
        text = str(translations.get(cue.id, "")) if translation and isinstance(translations, dict) else cue.text
        self._open_inline_editor(cue, translation, text)
        event.accept()

    def _open_inline_editor(self, cue: StudioCue, translation: bool, text: str) -> None:
        if self._inline_editor is not None:
            self._cancel_inline_edit()
        speaker_rects, translation_rect, _waveform = self._track_layout()
        track = translation_rect if translation else speaker_rects.get(cue.speaker_id)
        if not track:
            return
        left = max(self.TRACK_HEADER_WIDTH + 2, self._time_to_x(cue.start_ms))
        right = min(self._content_right() - 2, self._time_to_x(cue.end_ms))
        width = min(520, max(280, round(right - left)))
        left = min(left, self._content_right() - width - 2)
        editor = _TimelineInlineEdit(self)
        editor.setObjectName("timelineInlineEditor")
        editor.setText(text)
        editor.selectAll()
        editor.setGeometry(round(left), round(track.top() + 4), width, max(32, round(track.height() - 8)))
        editor.setStyleSheet(
            "QLineEdit { background: #fffefa; border: 2px solid #3d8658; border-radius: 5px; "
            "padding: 3px 8px; color: #1f2923; font-size: 13px; }"
        )
        editor.commit_requested.connect(self._commit_inline_edit)
        editor.cancel_requested.connect(self._cancel_inline_edit)
        self._inline_target = (cue.id, translation)
        self._inline_editor = editor
        editor.show()
        editor.raise_()
        editor.setFocus(Qt.FocusReason.MouseFocusReason)

    def _commit_inline_edit(self) -> None:
        if self._inline_editor is None or self._inline_target is None:
            return
        cue_id, translation = self._inline_target
        text = self._inline_editor.text()
        self._cancel_inline_edit()
        self.text_edit_committed.emit(cue_id, translation, text)

    def _cancel_inline_edit(self) -> None:
        editor = self._inline_editor
        self._inline_editor = None
        self._inline_target = None
        if editor is not None:
            editor.hide()
            editor.deleteLater()

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._pan_drag:
            origin_x, origin_start = self._pan_drag
            if abs(event.position().x() - origin_x) < QApplication.startDragDistance():
                return
            self._pan_drag_moved = True
            content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
            delta_ms = round((event.position().x() - origin_x) * self.visible_duration_ms / content_width)
            self.set_visible_window(origin_start - delta_ms, self.visible_duration_ms)
            return
        if not self._drag:
            point = event.position().toPoint()
            if point.y() < self.RULER_HEIGHT and point.x() >= self.TRACK_HEADER_WIDTH:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(
                    Qt.CursorShape.CrossCursor
                    if self.tool_mode == "razor"
                    else Qt.CursorShape.ArrowCursor
                )
            hovered = None
            if point.x() < self.TRACK_HEADER_WIDTH:
                speaker_rects, _translation, _waveform = self._track_layout()
                for speaker_id, rect in speaker_rects.items():
                    if not rect.contains(point):
                        continue
                    if 150 <= point.x() < 178:
                        hovered = (speaker_id, "visibility")
                        self.setToolTip("显示或隐藏该说话人轨道")
                    elif 178 <= point.x() < 206:
                        hovered = (speaker_id, "lock")
                        self.setToolTip("锁定或解锁该说话人轨道")
                    elif 206 <= point.x() <= self.TRACK_HEADER_WIDTH:
                        hovered = (speaker_id, "more")
                        self.setToolTip("更多轨道操作")
                    break
            if hovered != self._hover_header_action:
                self._hover_header_action = hovered
                if hovered is None:
                    self.setToolTip("")
                    QToolTip.hideText()
                self.update()
            return
        cue_id, mode, origin_x, start_ms, end_ms = self._drag
        delta = round((event.position().x() - origin_x) * self.visible_duration_ms / max(1, self.width()))
        minimum = 50
        if mode == "left":
            start = min(end_ms - minimum, max(0, self._snap_time(start_ms + delta, cue_id)))
            end = end_ms
        elif mode == "right":
            start = start_ms
            end = max(start_ms + minimum, self._snap_time(end_ms + delta, cue_id))
        else:
            duration = end_ms - start_ms
            start = max(0, self._snap_time(start_ms + delta, cue_id))
            end = start + duration
        self._drag_preview = (start, end)
        cue = cue_by_id(self.project, cue_id)
        cue.start_ms, cue.end_ms = start, end
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover_header_action = None
        self.setToolTip("")
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._pan_drag and event.button() in {
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.MiddleButton,
        }:
            origin_x, _origin_start = self._pan_drag
            was_dragged = self._pan_drag_moved or abs(event.position().x() - origin_x) >= QApplication.startDragDistance()
            self._pan_drag = None
            self._pan_drag_moved = False
            point = event.position().toPoint()
            if (
                event.button() == Qt.MouseButton.LeftButton
                and not was_dragged
                and point.y() < self.RULER_HEIGHT
                and point.x() >= self.TRACK_HEADER_WIDTH
            ):
                milliseconds = self._x_to_time(event.position().x())
                self.playhead_ms = milliseconds
                self.seek_requested.emit(milliseconds / 1000.0)
                self.update()
            self.setCursor(
                Qt.CursorShape.OpenHandCursor
                if point.y() < self.RULER_HEIGHT and point.x() >= self.TRACK_HEADER_WIDTH
                else Qt.CursorShape.ArrowCursor
            )
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton or not self._drag:
            return
        cue_id, _mode, _origin_x, old_start, old_end = self._drag
        cue = cue_by_id(self.project, cue_id)
        new_start, new_end = cue.start_ms, cue.end_ms
        cue.start_ms, cue.end_ms = old_start, old_end
        self._drag = None
        self._drag_preview = None
        if (new_start, new_end) != (old_start, old_end):
            self.timing_changed.emit(cue_id, new_start, new_end)
        self.update()

    def wheelEvent(self, event: QWheelEvent):
        delta = event.angleDelta().y()
        duration = self._duration_ms()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            anchor = self._x_to_time(event.position().x())
            factor = 0.8 if delta > 0 else 1.25
            new_duration = min(max(1000, round(self.visible_duration_ms * factor)), max(1000, duration or 18_000_000))
            ratio = event.position().x() / max(1, self.width())
            self.set_visible_window(round(anchor - new_duration * ratio), new_duration)
        else:
            shift = round(self.visible_duration_ms * (-0.12 if delta > 0 else 0.12))
            self.set_visible_window(self.visible_start_ms + shift, self.visible_duration_ms)
        event.accept()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_scrollbars()


class SpeakerManagerDialog(QDialog):
    def __init__(self, page: "SubtitleStudioPage"):
        super().__init__(page)
        self.page = page
        self.setWindowTitle("Speaker Manager")
        self.resize(760, 520)
        apply_secondary_surface_theme(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        title = QLabel("说话人管理")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        note = QLabel("重命名、颜色、默认字幕 Style、合并与 Cue 分配都会进入 Studio 撤销历史。")
        note.setObjectName("studioSaveState")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(("颜色", "ID", "名称", "Cue", "总时长", "默认 Style"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        for column in (0, 1, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._load_selected)
        layout.addWidget(self.table, 1)

        editor = QGridLayout()
        editor.setHorizontalSpacing(8)
        editor.setVerticalSpacing(7)
        editor.addWidget(QLabel("名称"), 0, 0)
        self.name_edit = QLineEdit()
        editor.addWidget(self.name_edit, 0, 1)
        editor.addWidget(QLabel("颜色"), 0, 2)
        self.color_button = QPushButton("选择颜色")
        self.color_button.setObjectName("studioButton")
        self.color_button.clicked.connect(self._choose_color)
        editor.addWidget(self.color_button, 0, 3)
        editor.addWidget(QLabel("默认 Style"), 1, 0)
        self.style_combo = StudioComboBox()
        editor.addWidget(self.style_combo, 1, 1)
        self.apply_button = QPushButton("应用修改")
        self.apply_button.setObjectName("studioPrimary")
        self.apply_button.clicked.connect(self._apply_changes)
        editor.addWidget(self.apply_button, 1, 3)
        layout.addLayout(editor)

        actions = QHBoxLayout()
        actions.addWidget(QLabel("合并到"))
        self.merge_target = StudioComboBox()
        actions.addWidget(self.merge_target, 1)
        self.merge_button = QPushButton("Merge Speaker")
        self.merge_button.setObjectName("studioButton")
        self.merge_button.setIcon(_icon("fa5s.compress-arrows-alt"))
        self.merge_button.clicked.connect(self._merge)
        actions.addWidget(self.merge_button)
        self.assign_button = QPushButton("选中 Cue 改为该 Speaker")
        self.assign_button.setObjectName("studioButton")
        self.assign_button.setIcon(_icon("fa5s.user-check"))
        self.assign_button.clicked.connect(self._assign_selected_cues)
        actions.addWidget(self.assign_button)
        close = QPushButton("完成")
        close.setObjectName("studioPrimary")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        self._color = ""
        self.refresh()

    def _selected_speaker_id(self) -> str:
        row = self.table.currentRow()
        if row < 0:
            return ""
        item = self.table.item(row, 1)
        return str(item.data(Qt.ItemDataRole.UserRole) or item.text()) if item else ""

    def refresh(self, selected_id: str = "") -> None:
        project = self.page.project
        if project is None:
            return
        selected_id = selected_id or self._selected_speaker_id()
        self.table.setRowCount(0)
        for speaker in project.speakers:
            cues = [cue for cue in project.cues if cue.speaker_id == speaker.id]
            duration = sum(max(0, cue.end_ms - cue.start_ms) for cue in cues)
            row = self.table.rowCount()
            self.table.insertRow(row)
            color = _speaker_color(project, speaker.id)
            color_item = QTableWidgetItem("●")
            color_item.setForeground(color)
            color_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            identity = QTableWidgetItem(speaker.id)
            identity.setData(Qt.ItemDataRole.UserRole, speaker.id)
            values = (
                color_item,
                identity,
                QTableWidgetItem(speaker.name or speaker.id),
                QTableWidgetItem(str(len(cues))),
                QTableWidgetItem(_format_ms(duration)),
                QTableWidgetItem(speaker.style_id),
            )
            for column, item in enumerate(values):
                self.table.setItem(row, column, item)
            if speaker.id == selected_id:
                self.table.selectRow(row)
        if self.table.rowCount() and self.table.currentRow() < 0:
            self.table.selectRow(0)
        self._load_selected()

    def _load_selected(self) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        speaker = next((item for item in project.speakers if item.id == speaker_id), None) if project else None
        enabled = speaker is not None
        for control in (self.name_edit, self.color_button, self.style_combo, self.apply_button, self.assign_button):
            control.setEnabled(enabled)
        if not speaker or not project:
            return
        self.name_edit.setText(speaker.name or speaker.id)
        self._color = speaker.color or _speaker_color(project, speaker.id).name()
        self._update_color_button()
        self.style_combo.clear()
        for style in project.styles:
            self.style_combo.addItem(style.name or style.id, style.id)
        self.style_combo.setCurrentIndex(max(0, self.style_combo.findData(speaker.style_id)))
        self.merge_target.clear()
        for candidate in project.speakers:
            if candidate.id != speaker.id:
                self.merge_target.addItem(candidate.name or candidate.id, candidate.id)
        self.merge_button.setEnabled(self.merge_target.count() > 0)

    def _update_color_button(self) -> None:
        color = QColor(self._color)
        self.color_button.setText(color.name() if color.isValid() else "选择颜色")
        if color.isValid():
            self.color_button.setStyleSheet(f"background:{color.name()}; color:white; border:1px solid {color.darker(130).name()};")

    def _choose_color(self) -> None:
        dialog = QColorDialog(QColor(self._color), self)
        dialog.setWindowTitle("选择说话人颜色")
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        apply_secondary_surface_theme(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selectedColor().isValid():
            self._color = dialog.selectedColor().name()
            self._update_color_button()

    def _apply_changes(self) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        if not project or not speaker_id:
            return
        self.page.undo_stack.push(SetSpeakerCommand(
            project,
            speaker_id,
            {
                "name": self.name_edit.text().strip() or speaker_id,
                "color": self._color,
                "style_id": str(self.style_combo.currentData() or "default"),
            },
            changed=self.page._speaker_structure_changed,
        ))
        self.refresh(speaker_id)

    def _merge(self) -> None:
        project = self.page.project
        source_id = self._selected_speaker_id()
        target_id = str(self.merge_target.currentData() or "")
        if not project or not source_id or not target_id:
            return
        answer = studio_message_box(
            self,
            QMessageBox.Icon.Question,
            "合并说话人",
            f"将 {source_id} 的全部 Cue 合并到 {target_id}？\n此操作可用 Ctrl+Z 撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.page.undo_stack.push(MergeSpeakerCommand(
            project, source_id, target_id, self.page._speaker_structure_changed
        ))
        self.refresh(target_id)

    def _assign_selected_cues(self) -> None:
        project = self.page.project
        target_id = self._selected_speaker_id()
        cue_ids = self.page.selected_cue_ids()
        if not project or not target_id or not cue_ids:
            return
        try:
            self.page.undo_stack.push(AssignSpeakerCommand(
                project, cue_ids, target_id, self.page._speaker_structure_changed
            ))
        except ValueError as exc:
            studio_message_box(self, QMessageBox.Icon.Information, "无需修改", str(exc))
        self.refresh(target_id)


class SubtitleStudioPage(QWidget):
    return_requested = Signal()
    waveform_ready_signal = Signal(int, object)
    waveform_failed_signal = Signal(int, str)
    ai_ready_signal = Signal(object)
    ai_failed_signal = Signal(str)
    reasr_ready_signal = Signal(object)
    reasr_failed_signal = Signal(str)
    ass_ready_signal = Signal(int, str)
    ass_failed_signal = Signal(int, str)
    autosave_ready_signal = Signal(int)
    autosave_failed_signal = Signal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("subtitleStudio")
        self.setStyleSheet(STUDIO_QSS)
        self.project: SubtitleProject | None = None
        self.project_path: Path | None = None
        self.selected_cue_id = ""
        self._cue_lookup: dict[str, StudioCue] = {}
        self._manual_text_baselines: dict[str, str] = {}
        self._learning_store = GlossaryLearningStore()
        self._teach_hints = TeachHintStore()
        self._session_teach_hints: set[str] = set()
        self.undo_stack = QUndoStack(self)
        self._updating_editor = False
        self._preview_path: Path | None = None
        self._ass_generation = 0
        self._ass_worker_running = False
        self._autosave_generation = 0
        self._autosave_worker_running = False
        self._autosave_thread: threading.Thread | None = None
        self._autosave_write_lock = threading.Lock()
        self._recovered_autosave_pending = False
        self._waveform_generation = 0
        self._pending_suggestion: StudioSuggestion | None = None
        self._last_context_tab = 0
        self._editor_field_visibility = {
            "speaker": False,
            "start": False,
            "duration": False,
            "language": False,
            "actions": True,
        }
        self._editor_compact_mode: bool | None = None
        self._editor_compact_visibility: tuple[bool, ...] | None = None
        self._studio_shortcuts: list[QShortcut] = []
        self._command_callbacks: dict[str, object] = {}
        self._shortcut_lookup: dict[str, str] = {}
        self._last_shortcut_dispatch: tuple[str, float] = ("", 0.0)
        self._event_filter_installed = False
        self._native_key_filter = None
        self.last_open_profile: dict[str, float] = {}
        self.last_close_profile: dict[str, float] = {}
        self._shortcut_values = self._load_shortcut_values()
        self.runtime_settings = getattr(getattr(parent, "legacy", None), "RUNTIME_SETTINGS", {})
        self.setAcceptDrops(True)
        self._build()
        self._install_shortcuts()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._event_filter_installed = True
            if os.name == "nt":
                self._native_key_filter = _StudioNativeKeyFilter(self)
                app.installNativeEventFilter(self._native_key_filter)
        self.waveform_ready_signal.connect(self._waveform_ready)
        self.waveform_failed_signal.connect(self._waveform_failed)
        self.ai_ready_signal.connect(self._ai_ready)
        self.ai_failed_signal.connect(self._ai_failed)
        self.reasr_ready_signal.connect(self._reasr_ready)
        self.reasr_failed_signal.connect(self._reasr_failed)
        self.ass_ready_signal.connect(self._ass_ready)
        self.ass_failed_signal.connect(self._ass_failed)
        self.autosave_ready_signal.connect(self._autosave_ready)
        self.autosave_failed_signal.connect(self._autosave_failed)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(80)
        self._preview_timer.timeout.connect(self._refresh_ass_preview)
        self._initial_preview_timer = QTimer(self)
        self._initial_preview_timer.setSingleShot(True)
        self._initial_preview_timer.setInterval(1_000)
        self._initial_preview_timer.timeout.connect(self._refresh_ass_preview)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(1_000)
        self._autosave_timer.timeout.connect(self._autosave)
        self._visual_update_timer = QTimer(self)
        self._visual_update_timer.setSingleShot(True)
        # Cue counters and QC scan the full project. They are analysis, not
        # frame-critical feedback, so keep them out of the typing/selection path.
        self._visual_update_timer.setInterval(350)
        self._visual_update_timer.timeout.connect(self._flush_deferred_updates)
        self._manual_learning_timer = QTimer(self)
        self._manual_learning_timer.setSingleShot(True)
        self._manual_learning_timer.setInterval(1_500)
        self._manual_learning_timer.timeout.connect(self._commit_manual_term_learning)
        QTimer.singleShot(0, lambda: self._show_teach_hint("studio"))

    def _load_shortcut_values(self) -> dict[str, str]:
        try:
            payload = json.loads(studio_settings_path().read_text(encoding="utf-8"))
            values = payload.get("shortcuts", {}) if isinstance(payload, dict) else {}
        except (OSError, ValueError, TypeError):
            values = {}
        return {
            command_id: str(values.get(command_id) or default)
            for command_id, (_label, default) in STUDIO_COMMANDS.items()
        }

    def _save_shortcut_values(self) -> None:
        path = studio_settings_path()
        try:
            payload = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError, TypeError):
            payload = {}
        payload["shortcuts"] = dict(self._shortcut_values)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _install_shortcuts(self) -> None:
        for shortcut in self._studio_shortcuts:
            shortcut.deleteLater()
        self._studio_shortcuts.clear()
        self._command_callbacks = {
            "play_pause": self._toggle_playback,
            "selection_tool": lambda: self._set_timeline_tool("selection"),
            "razor_tool": lambda: self._set_timeline_tool("razor"),
            "trim_start": lambda: self._trim_to_playhead("start"),
            "trim_end": lambda: self._trim_to_playhead("end"),
            "delete": self._delete_current,
            "undo": self.undo_stack.undo,
            "redo": self.undo_stack.redo,
            "redo_alt": self.undo_stack.redo,
            "save": self.save,
            "frame_left": lambda: self._frame_step(True),
            "frame_right": lambda: self._frame_step(False),
            "previous_cue": lambda: self._step_cue(-1),
            "next_cue": lambda: self._step_cue(1),
            "reverse": lambda: self._shuttle(-1),
            "pause": lambda: self._shuttle(0),
            "forward": lambda: self._shuttle(1),
            "split": self._split_current,
            "merge": self._merge_next,
            "confirm_review": self._confirm_current_review,
            "confirm_next_review": lambda: self._confirm_current_review(play_next=True),
            "reasr_review": self._reasr_current,
            "edit_review": self._focus_review_editor,
            "skip_review": self._skip_current_review,
        }
        self._shortcut_lookup.clear()
        for command_id in self._command_callbacks:
            sequence = self._shortcut_values.get(command_id, "")
            if not sequence:
                continue
            canonical = QKeySequence(sequence).toString(QKeySequence.SequenceFormat.PortableText)
            if canonical:
                self._shortcut_lookup[canonical] = command_id

    def eventFilter(self, watched, event) -> bool:
        wheel_owners = getattr(self, "_wheel_scroll_owners", {})
        if event.type() == QEvent.Type.Wheel and watched in wheel_owners:
            popup_open = isinstance(watched, QComboBox) and watched.view().isVisible()
            if not watched.hasFocus() and not popup_open:
                event.ignore()
                QApplication.sendEvent(wheel_owners[watched].viewport(), event)
                return True
        if watched is getattr(self, "video", None) and event.type() in {
            QEvent.Type.Resize,
            QEvent.Type.Show,
        }:
            self.position_overlay.setGeometry(self.video.rect())
            if getattr(self, "position_edit_button", None) is not None and self.position_edit_button.isChecked():
                self.position_overlay.raise_()
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            app = QApplication.instance()
            active = app.activeWindow() if app is not None else None
            if self.isVisible() and active is self.window() and not self._editing_has_focus():
                sequence = QKeySequence(event.keyCombination()).toString(
                    QKeySequence.SequenceFormat.PortableText
                )
                if not event.isAutoRepeat() and self._dispatch_shortcut_sequence(sequence):
                    event.accept()
                    return True
        return super().eventFilter(watched, event)

    def _dispatch_shortcut_sequence(self, sequence: str) -> bool:
        command_id = self._shortcut_lookup.get(sequence)
        callback = self._command_callbacks.get(command_id or "")
        if callback is None:
            return False
        now = perf_counter()
        previous_sequence, previous_time = self._last_shortcut_dispatch
        if sequence == previous_sequence and now - previous_time < 0.08:
            return True
        self._last_shortcut_dispatch = (sequence, now)
        callback()
        return True

    def _editing_has_focus(self) -> bool:
        focus = QApplication.focusWidget()
        return (
            isinstance(focus, QLineEdit) and not focus.isReadOnly()
        ) or (
            isinstance(focus, QPlainTextEdit) and not focus.isReadOnly()
        ) or isinstance(focus, QAbstractSpinBox) or (
            isinstance(focus, QComboBox) and focus.isEditable()
        )

    def _show_shortcut_settings(self) -> None:
        dialog = ShortcutSettingsDialog(self._shortcut_values, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._shortcut_values = dialog.values()
            self._save_shortcut_values()
            self._install_shortcuts()

    def _tool_button(self, icon_name: str, tooltip: str, slot) -> QToolButton:
        button = QToolButton()
        button.setObjectName("studioTool")
        button.setIcon(_icon(icon_name))
        button.setIconSize(QSize(18, 18))
        button.setToolTip(tooltip)
        button.clicked.connect(slot)
        return button

    def _window_control(self, icon_name: str, tooltip: str, slot, *, close: bool = False) -> QToolButton:
        """Studio-local chrome remains available while the global header is hidden."""
        button = QToolButton()
        button.setObjectName("studioWindowControlClose" if close else "studioWindowControl")
        button.setIcon(_icon(icon_name))
        button.setIconSize(QSize(13, 13))
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def _toggle_window_maximized(self) -> None:
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()
        self._sync_window_controls()

    def _sync_window_controls(self) -> None:
        if not hasattr(self, "studio_maximize_button"):
            return
        maximized = self.window().isMaximized()
        self.studio_maximize_button.setIcon(_icon("fa5s.compress-alt" if maximized else "fa5s.square"))
        self.studio_maximize_button.setToolTip("还原窗口" if maximized else "最大化")

    def _sync_splitter_layout(self, *_args) -> None:
        """Flush nested splitter geometry during an opaque drag.

        The center video/editor splitter is nested inside the upper workspace;
        explicitly activating the layouts here prevents a deferred second pass
        from making the video appear to jump before the timeline follows it.
        """
        for widget in (self.workspace_splitter, self.upper_splitter, self.center_splitter):
            widget.updateGeometry()
            widget.layout().activate() if widget.layout() is not None else None
        self._update_editor_compactness()
        self.update()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        toolbar = QFrame()
        toolbar.setObjectName("studioToolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 7, 12, 7)
        bar.setSpacing(5)
        back = self._tool_button("fa5s.arrow-left", "返回上一层", self._request_return_home)
        bar.addWidget(back)
        self.filename = QLabel("Subtitle Studio")
        self.filename.setObjectName("studioFilename")
        bar.addWidget(self.filename)
        self.save_state = QLabel("未打开项目")
        self.save_state.setObjectName("studioSaveState")
        bar.addWidget(self.save_state)
        bar.addStretch(1)
        home = self._tool_button("fa5s.home", "返回主页", self._request_return_home)
        bar.addWidget(home)
        shortcut_settings = self._tool_button("fa5s.keyboard", "Studio 快捷键设置", self._show_shortcut_settings)
        bar.addWidget(shortcut_settings)
        open_button = self._tool_button("fa5s.folder-open", "打开 .2byteproj", self.open_project_dialog)
        bar.addWidget(open_button)
        self.relink_button = self._tool_button("fa5s.link", "重新定位源媒体", self._relink_media)
        self.relink_button.hide()
        bar.addWidget(self.relink_button)
        self.save_button = self._tool_button("fa5s.save", "保存项目 (Ctrl+S)", self.save)
        bar.addWidget(self.save_button)
        undo_button = self._tool_button("fa5s.undo", "撤销 (Ctrl+Z)", self.undo_stack.undo)
        redo_button = self._tool_button("fa5s.redo", "重做 (Ctrl+Y)", self.undo_stack.redo)
        undo_button.setEnabled(self.undo_stack.canUndo())
        redo_button.setEnabled(self.undo_stack.canRedo())
        self.undo_stack.canUndoChanged.connect(undo_button.setEnabled)
        self.undo_stack.canRedoChanged.connect(redo_button.setEnabled)
        bar.addWidget(undo_button)
        bar.addWidget(redo_button)
        self.workspace_menu = create_studio_menu(self)
        self.workspace_actions: dict[str, QAction] = {}
        for key, label, callback in (
            ("cue_list", "字幕列表", lambda checked: self._set_major_panel_visible("cue_list", checked)),
            ("editor", "当前字幕编辑器", lambda checked: self._set_major_panel_visible("editor", checked)),
            ("context", "工具面板", lambda checked: self._set_major_panel_visible("context", checked)),
        ):
            action = self.workspace_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(callback)
            self.workspace_actions[key] = action
        self.editor_field_actions: dict[str, QAction] = {}
        self.workspace_menu.addSeparator()
        display_menu = self.workspace_menu.addMenu("字幕显示模式")
        self.mono_display_action = display_menu.addAction("单语")
        self.bilingual_display_action = display_menu.addAction("双语")
        for action in (self.mono_display_action, self.bilingual_display_action):
            action.setCheckable(True)
        self.mono_display_action.setChecked(True)
        self.mono_display_action.triggered.connect(lambda: self._set_bilingual_mode(False))
        self.bilingual_display_action.triggered.connect(lambda: self._set_bilingual_mode(True))
        workspace_button = self._tool_button("fa5s.window-restore", "布局与显示字段", lambda: None)
        workspace_button.setMenu(self.workspace_menu)
        workspace_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        bar.addWidget(workspace_button)
        self.context_expand_button = QPushButton("工具面板")
        self.context_expand_button.setObjectName("studioButton")
        self.context_expand_button.setIcon(_icon("fa5s.columns", GREEN))
        self.context_expand_button.setCheckable(True)
        self.context_expand_button.setChecked(True)
        self.context_expand_button.setToolTip("显示或收起右侧工具面板")
        self.context_expand_button.clicked.connect(self._toggle_context_panel)
        bar.addWidget(self.context_expand_button)
        self.speaker_manager_button = self._tool_button(
            "fa5s.users", "Speaker Manager", self._open_speaker_manager
        )
        bar.addWidget(self.speaker_manager_button)
        export = QPushButton("导出字幕")
        export.setObjectName("studioButton")
        export.setIcon(_icon("fa5s.file-export"))
        export.clicked.connect(self.export_subtitles)
        bar.addWidget(export)
        render = QPushButton("压制成片")
        render.setObjectName("studioPrimary")
        render.setIcon(_icon("fa5s.film", "white"))
        render.clicked.connect(self._open_render_dialog)
        bar.addWidget(render)
        # The application header is intentionally removed in Studio focus
        # mode. Keep the expected desktop controls in the Studio toolbar.
        controls = QFrame()
        controls.setObjectName("studioWindowControls")
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(4, 0, 0, 0)
        controls_layout.setSpacing(1)
        self.studio_minimize_button = self._window_control(
            "fa5s.minus", "最小化", lambda: self.window().showMinimized()
        )
        self.studio_maximize_button = self._window_control(
            "fa5s.square", "最大化", self._toggle_window_maximized
        )
        self.studio_close_button = self._window_control(
            "fa5s.times", "关闭", lambda: self.window().close(), close=True
        )
        for control in (self.studio_minimize_button, self.studio_maximize_button, self.studio_close_button):
            controls_layout.addWidget(control)
        bar.addWidget(controls)
        outer.addWidget(toolbar)
        self.teach_banner = QFrame()
        self.teach_banner.setObjectName("studioTeachBanner")
        self.teach_banner.setStyleSheet(
            "QFrame#studioTeachBanner { background:#f5f0e5; border-bottom:1px solid #d8d0c2; }"
            "QLabel { color:#4f514b; font-size:12px; }"
        )
        teach_layout = QHBoxLayout(self.teach_banner)
        teach_layout.setContentsMargins(14, 6, 10, 6)
        teach_layout.setSpacing(8)
        self.teach_text = QLabel()
        self.teach_text.setWordWrap(True)
        teach_layout.addWidget(self.teach_text, 1)
        self.teach_close = self._tool_button("fa5s.times", "关闭提示", self.teach_banner.hide)
        teach_layout.addWidget(self.teach_close)
        self.teach_banner.hide()
        outer.addWidget(self.teach_banner)

        self.workspace_splitter = QSplitter(Qt.Orientation.Vertical)
        self.workspace_splitter.setObjectName("studioWorkspaceSplitter")
        self.workspace_splitter.setChildrenCollapsible(False)
        self.workspace_splitter.setHandleWidth(5)
        self.workspace_splitter.setOpaqueResize(True)
        self.upper_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.upper_splitter.setObjectName("studioUpperSplitter")
        self.upper_splitter.setChildrenCollapsible(False)
        self.upper_splitter.setHandleWidth(5)
        self.upper_splitter.setOpaqueResize(True)

        self.cue_list_panel = self._cue_list_panel()
        self.upper_splitter.addWidget(self.cue_list_panel)

        self.center_splitter = QSplitter(Qt.Orientation.Vertical)
        self.center_splitter.setObjectName("studioCenterSplitter")
        self.center_splitter.setChildrenCollapsible(False)
        self.center_splitter.setHandleWidth(5)
        self.center_splitter.setOpaqueResize(True)
        video_host = QWidget()
        video_host.setMinimumHeight(220)
        video_layout = QVBoxLayout(video_host)
        video_layout.setContentsMargins(0, 0, 0, 0)
        video_layout.setSpacing(0)
        self.video = MpvCanvas()
        self.video.error.connect(self._show_video_error)
        self.video.position_changed.connect(self._position_changed)
        self.video.playback_state_changed.connect(self._sync_play_button)
        video_layout.addWidget(self.video, 1)
        self.position_overlay = SubtitlePositionOverlay(self.video)
        self.position_overlay.position_moved.connect(self._position_overlay_moved)
        self.position_overlay.position_committed.connect(self._position_overlay_committed)
        self.video.installEventFilter(self)
        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.setRange(0, 1000)
        self.position_slider.sliderMoved.connect(self._slider_seek)
        self.position_slider.hide()
        self.center_splitter.addWidget(video_host)

        self.cue_editor = QFrame()
        self.cue_editor.setObjectName("cueEditor")
        self.cue_editor.setMinimumHeight(88)
        editor_layout = QVBoxLayout(self.cue_editor)
        editor_layout.setContentsMargins(14, 7, 12, 8)
        editor_layout.setSpacing(5)

        self.editor_fields = QHBoxLayout()
        fields = self.editor_fields
        fields.setSpacing(5)
        self.editor_title = QLabel("当前字幕编辑器")
        self.editor_title.setObjectName("sectionTitle")
        fields.addWidget(self.editor_title)
        fields.addSpacing(5)
        self.speaker_label = QLabel("说话人")
        self.speaker_label.setObjectName("fieldLabel")
        fields.addWidget(self.speaker_label)
        self.speaker = StudioComboBox()
        self.speaker.setMinimumWidth(104)
        self.speaker.setMaximumWidth(150)
        self.speaker.currentIndexChanged.connect(self._speaker_changed)
        fields.addWidget(self.speaker)
        self.editor_field_widgets = {"speaker": (self.speaker_label, self.speaker)}
        self.start_label = QLabel("开始")
        self.start_label.setObjectName("fieldLabel")
        fields.addWidget(self.start_label)
        self.start_ms = _time_spinbox()
        self.start_ms.setMaximumWidth(138)
        self.start_ms.editingFinished.connect(self._timing_fields_changed)
        fields.addWidget(self.start_ms)
        self.editor_field_widgets["start"] = (self.start_label, self.start_ms)
        self.duration_label = QLabel("时长")
        self.duration_label.setObjectName("fieldLabel")
        fields.addWidget(self.duration_label)
        self.duration_ms = _time_spinbox()
        self.duration_ms.setMaximumWidth(138)
        self.duration_ms.editingFinished.connect(self._timing_fields_changed)
        fields.addWidget(self.duration_ms)
        self.editor_field_widgets["duration"] = (self.duration_label, self.duration_ms)
        self.end_ms = _time_spinbox()
        fields.addStretch(1)
        self.mono_button = QPushButton("单语")
        self.bilingual_button = QPushButton("双语")
        self.mono_button.setToolTip("单语显示模式")
        self.bilingual_button.setToolTip("双语显示模式")
        self.language_group = QButtonGroup(self)
        self.language_group.setExclusive(True)
        for button in (self.mono_button, self.bilingual_button):
            button.setObjectName("filterChip")
            button.setCheckable(True)
            self.language_group.addButton(button)
            fields.addWidget(button)
        self.mono_button.setChecked(True)
        self.mono_button.clicked.connect(lambda: self._set_bilingual_mode(False))
        self.bilingual_button.clicked.connect(lambda: self._set_bilingual_mode(True))
        self.editor_field_widgets["language"] = (self.mono_button, self.bilingual_button)
        self.editor_metadata = QWidget(self.cue_editor)
        self.editor_metadata.setLayout(fields)
        self.editor_metadata.hide()
        editor_layout.addWidget(self.editor_metadata)

        text_fields = QVBoxLayout()
        text_fields.setSpacing(4)
        self.cue_text = QPlainTextEdit()
        self.cue_text.setObjectName("cueText")
        self.cue_text.setPlaceholderText("当前字幕文本")
        self.cue_text.setMinimumHeight(58)
        self.cue_text.textChanged.connect(self._text_changed)
        text_fields.addWidget(self.cue_text)
        self.translation_text = QPlainTextEdit()
        self.translation_text.setObjectName("cueText")
        self.translation_text.setPlaceholderText("第二语言文本")
        self.translation_text.setMinimumHeight(54)
        self.translation_text.textChanged.connect(self._translation_changed)
        self.translation_text.hide()
        text_fields.addWidget(self.translation_text)
        editor_layout.addLayout(text_fields, 1)
        self.center_splitter.addWidget(self.cue_editor)
        self.center_splitter.setStretchFactor(0, 1)
        self.center_splitter.setStretchFactor(1, 0)
        self.center_splitter.setSizes([500, 148])
        self.upper_splitter.addWidget(self.center_splitter)

        self.context_panel = QFrame()
        self.context_panel.setObjectName("contextPanel")
        self.context_panel.setMinimumWidth(370)
        context_layout = QVBoxLayout(self.context_panel)
        context_layout.setContentsMargins(0, 0, 0, 0)
        context_layout.setSpacing(0)
        context_header = QHBoxLayout()
        context_header.setContentsMargins(10, 5, 6, 0)
        context_title = QLabel("工具面板")
        context_title.setObjectName("sectionTitle")
        context_header.addWidget(context_title)
        context_header.addStretch(1)
        display_menu = create_studio_menu(self)
        display_menu.addAction(self.mono_display_action)
        display_menu.addAction(self.bilingual_display_action)
        display_button = QToolButton()
        display_button.setObjectName("studioButton")
        display_button.setText("字幕显示")
        display_button.setIcon(_icon("fa5s.language"))
        display_button.setMenu(display_menu)
        display_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        context_header.addWidget(display_button)
        collapse = self._tool_button("fa5s.chevron-right", "收起右侧面板", self._collapse_context_panel)
        context_header.addWidget(collapse)
        context_layout.addLayout(context_header)
        self.context_drawer = QTabWidget()
        self.context_drawer.setObjectName("contextDrawer")
        self.context_drawer.tabBar().setUsesScrollButtons(False)
        self.context_drawer.tabBar().setExpanding(True)
        self.context_drawer.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
        self.context_drawer.addTab(self._scroll_context_panel(self._ai_panel()), _icon("fa5s.magic"), "AI 助手")
        self.context_drawer.addTab(self._scroll_context_panel(self._checks_panel()), _icon("fa5s.check-circle"), "检查")
        self.context_drawer.addTab(self._scroll_context_panel(self._style_panel_p213()), _icon("fa5s.palette"), "样式")
        self.context_drawer.currentChanged.connect(self._remember_context_tab)
        context_layout.addWidget(self.context_drawer, 1)
        self.upper_splitter.addWidget(self.context_panel)
        self.upper_splitter.setStretchFactor(0, 0)
        self.upper_splitter.setStretchFactor(1, 1)
        self.upper_splitter.setStretchFactor(2, 0)
        self.upper_splitter.setSizes([520, 940, 400])
        self.upper_splitter.splitterMoved.connect(lambda *_args: self._update_editor_compactness())
        self.workspace_splitter.splitterMoved.connect(self._sync_splitter_layout)
        self.center_splitter.splitterMoved.connect(self._sync_splitter_layout)
        self.upper_splitter.splitterMoved.connect(self._sync_splitter_layout)
        self.workspace_splitter.addWidget(self.upper_splitter)

        timeline_host = QFrame()
        timeline_host.setObjectName("timelineHost")
        timeline_layout = QVBoxLayout(timeline_host)
        timeline_layout.setContentsMargins(0, 0, 0, 0)
        timeline_layout.setSpacing(0)
        timeline_toolbar = QHBoxLayout()
        timeline_toolbar.setContentsMargins(12, 6, 10, 6)
        timeline_title = QLabel("时间轴")
        timeline_title.setObjectName("sectionTitle")
        timeline_toolbar.addWidget(timeline_title)
        timeline_toolbar.addSpacing(10)
        self.selection_tool_button = self._tool_button("fa5s.mouse-pointer", "选择工具 (V)", lambda: self._set_timeline_tool("selection"))
        self.razor_tool_button = self._tool_button("fa5s.cut", "剃刀工具 (C)", lambda: self._set_timeline_tool("razor"))
        for button in (self.selection_tool_button, self.razor_tool_button):
            button.setCheckable(True)
            timeline_toolbar.addWidget(button)
        self.selection_tool_button.setChecked(True)
        timeline_toolbar.addSpacing(12)
        timeline_toolbar.addWidget(self._tool_button("fa5s.cut", "拆分当前字幕 (Ctrl+Shift+S)", self._split_current))
        timeline_toolbar.addWidget(self._tool_button("fa5s.link", "与下一条合并 (Ctrl+Shift+M)", self._merge_next))
        timeline_toolbar.addWidget(self._tool_button("fa5s.trash-alt", "删除当前字幕 (Delete)", self._delete_current))
        timeline_toolbar.addSpacing(10)
        self.ai_optimize_button = self._tool_button("fa5s.magic", "AI 优化当前字幕", lambda: self._toggle_drawer(0))
        self.reasr_button = self._tool_button("fa5s.microphone", "重新识别当前字幕", self._reasr_current)
        self.cue_more_button = self._tool_button("fa5s.ellipsis-h", "更多当前字幕操作", self._show_cue_more_menu)
        for button in (self.ai_optimize_button, self.reasr_button, self.cue_more_button):
            timeline_toolbar.addWidget(button)
        timeline_toolbar.addSpacing(10)
        timeline_toolbar.addWidget(self._tool_button("fa5s.step-backward", "上一帧 (Left)", lambda: self._frame_step(True)))
        self.play_button = self._tool_button("fa5s.play", "播放或暂停 (Space)", self._toggle_playback)
        timeline_toolbar.addWidget(self.play_button)
        timeline_toolbar.addWidget(self._tool_button("fa5s.step-forward", "下一帧 (Right)", lambda: self._frame_step(False)))
        self.position_label = QLabel("00:00.000")
        self.position_label.setObjectName("timelineTimecode")
        self.position_label.setMinimumWidth(82)
        timeline_toolbar.addWidget(self.position_label)
        self.speed_box = StudioComboBox()
        self.speed_box.setFixedWidth(68)
        for value in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 4.0, 8.0):
            self.speed_box.addItem(f"{value:g}x", value)
        self.speed_box.setCurrentIndex(self.speed_box.findData(1.0))
        self.speed_box.currentIndexChanged.connect(
            lambda: self._set_speed(float(self.speed_box.currentData()))
        )
        timeline_toolbar.addWidget(self.speed_box)
        timeline_toolbar.addWidget(_icon_label("fa5s.volume-up"))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(70)
        self.volume_slider.setFixedWidth(72)
        self.volume_slider.valueChanged.connect(self._set_volume)
        timeline_toolbar.addWidget(self.volume_slider)
        timeline_toolbar.addStretch(1)
        timeline_toolbar.addWidget(self._tool_button("fa5s.search-minus", "缩小时间轴 (Ctrl+滚轮)", lambda: self._zoom_timeline(1.25)))
        timeline_toolbar.addWidget(self._tool_button("fa5s.search-plus", "放大时间轴 (Ctrl+滚轮)", lambda: self._zoom_timeline(0.8)))
        fit_button = QPushButton("适应窗口")
        fit_button.setObjectName("studioButton")
        fit_button.clicked.connect(self._fit_timeline)
        timeline_toolbar.addWidget(fit_button)
        self.waveform_toggle = QCheckBox("显示波形")
        self.waveform_toggle.setChecked(True)
        timeline_toolbar.addWidget(self.waveform_toggle)
        self.follow_playhead_toggle = QCheckBox("跟随播放头")
        self.follow_playhead_toggle.setChecked(True)
        self.follow_playhead_toggle.setToolTip("播放时自动选择播放头所在字幕；编辑文字时不会抢走焦点")
        timeline_toolbar.addWidget(self.follow_playhead_toggle)
        timeline_layout.addLayout(timeline_toolbar)
        self.timeline = WaveformTimeline()
        self.timeline.cue_selected.connect(self.select_cue)
        self.timeline.seek_requested.connect(self._seek)
        self.timeline.timing_changed.connect(self._timeline_timing_changed)
        self.timeline.context_menu_requested.connect(self._show_timeline_menu)
        self.timeline.razor_split_requested.connect(self._split_at)
        self.timeline.text_edit_committed.connect(self._timeline_text_edited)
        self.waveform_toggle.toggled.connect(self.timeline.set_waveform_visible)
        timeline_layout.addWidget(self.timeline, 1)
        timeline_host.setMinimumHeight(210)
        self.workspace_splitter.addWidget(timeline_host)
        self.workspace_splitter.setStretchFactor(0, 7)
        self.workspace_splitter.setStretchFactor(1, 3)
        self.workspace_splitter.setSizes([690, 330])
        outer.addWidget(self.workspace_splitter, 1)

        self.studio_empty = QFrame(self)
        self.studio_empty.setObjectName("studioEmptyState")
        self.studio_empty.setStyleSheet(
            "QFrame#studioEmptyState { background:#f8f5ee; border:0; }"
            "QLabel#studioEmptyTitle { color:#292d29; font-size:20px; font-weight:700; }"
            "QLabel#studioEmptyHint { color:#73746e; font-size:13px; }"
        )
        empty_layout = QVBoxLayout(self.studio_empty)
        empty_layout.setContentsMargins(36, 36, 36, 36)
        empty_layout.addStretch(1)
        empty_title = QLabel("开始字幕校对")
        empty_title.setObjectName("studioEmptyTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_title)
        empty_hint = QLabel("拖入视频、字幕或 .2byteproj\n或打开最近工程")
        empty_hint.setObjectName("studioEmptyHint")
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_hint)
        empty_actions = QHBoxLayout()
        empty_actions.addStretch(1)
        open_empty = QPushButton("打开工程")
        open_empty.setObjectName("studioPrimary")
        open_empty.setIcon(_icon("fa5s.folder-open", "white"))
        open_empty.clicked.connect(self.open_project_dialog)
        empty_actions.addWidget(open_empty)
        import_empty = QPushButton("导入媒体")
        import_empty.setObjectName("studioButton")
        import_empty.setIcon(_icon("fa5s.file-video"))
        import_empty.clicked.connect(self.import_media_dialog)
        empty_actions.addWidget(import_empty)
        empty_actions.addStretch(1)
        empty_layout.addLayout(empty_actions)
        self.recent_empty_label = QLabel("暂无最近工程")
        self.recent_empty_label.setObjectName("studioEmptyHint")
        self.recent_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.recent_empty_label)
        empty_layout.addStretch(1)
        self.studio_empty.show()
        self.studio_empty.raise_()
        QTimer.singleShot(0, self._refresh_studio_empty_state)

        for field, visible in self._editor_field_visibility.items():
            self._set_editor_field_visible(field, visible)
        QTimer.singleShot(0, self._update_editor_compactness)

    def _cue_list_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("cueListPanel")
        panel.setMinimumWidth(380)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 9, 8, 8)
        layout.setSpacing(7)
        title = QLabel("字幕列表")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        filters = QHBoxLayout()
        filters.setSpacing(4)
        self.cue_filter_group = QButtonGroup(self)
        self.cue_filter_group.setExclusive(True)
        self.cue_filter_buttons: dict[str, QPushButton] = {}
        for key, caption in (("all", "全部"), ("priority", "优先审核"), ("pending", "待确认"), ("issue", "有问题"), ("done", "已完成")):
            button = QPushButton(caption)
            button.setObjectName("filterChip")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, value=key: self._set_cue_filter(value))
            self.cue_filter_group.addButton(button)
            self.cue_filter_buttons[key] = button
            filters.addWidget(button)
        self.cue_filter_buttons["all"].setChecked(True)
        layout.addLayout(filters)
        self.continuous_review_toggle = QCheckBox("连续审核")
        self.continuous_review_toggle.setToolTip("播放当前审核字幕前后语境，并在片段结束后暂停")
        self.continuous_review_toggle.toggled.connect(self._set_continuous_review)
        layout.addWidget(self.continuous_review_toggle)
        search_row = QHBoxLayout()
        self.cue_search = QLineEdit()
        self.cue_search.setObjectName("cueSearch")
        self.cue_search.setPlaceholderText("搜索文本、说话人...")
        self.cue_search.setClearButtonEnabled(True)
        self.cue_search.textChanged.connect(lambda value: self.cue_model.set_query(value))
        search_row.addWidget(self.cue_search, 1)
        filter_button = self._tool_button("fa5s.filter", "筛选当前字幕列表", self._show_filter_menu)
        search_row.addWidget(filter_button)
        layout.addLayout(search_row)

        self.cue_table = QTableView()
        self.cue_table.setObjectName("cueTable")
        self.cue_model = CueTableModel(parent=self.cue_table)
        self.cue_table.setModel(self.cue_model)
        self.cue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.cue_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.cue_table.setAlternatingRowColors(True)
        self.cue_table.setShowGrid(False)
        self.cue_table.verticalHeader().hide()
        self.cue_table.verticalHeader().setDefaultSectionSize(42)
        self.cue_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        badge_delegate = CueBadgeDelegate(self.cue_table)
        self.cue_table.setItemDelegateForColumn(2, badge_delegate)
        self.cue_table.setItemDelegateForColumn(4, badge_delegate)
        self.cue_table.clicked.connect(self._table_activated)
        header = self.cue_table.horizontalHeader()
        for column, width in ((0, 54), (1, 88), (2, 110), (4, 76)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.cue_table.setColumnWidth(column, width)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.cue_table, 1)
        self.cue_empty_state = QLabel("没有需要检查的字幕\n当前优先审核队列已处理完成。")
        self.cue_empty_state.setObjectName("studioEmptyHint")
        self.cue_empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cue_empty_state.setWordWrap(True)
        self.cue_empty_state.hide()
        layout.addWidget(self.cue_empty_state, 1)

        footer = QHBoxLayout()
        footer.addWidget(QLabel("跳转"))
        self.jump_spin = QSpinBox()
        self.jump_spin.setRange(1, 1)
        self.jump_spin.setFixedWidth(70)
        self.jump_spin.editingFinished.connect(self._jump_to_row)
        footer.addWidget(self.jump_spin)
        self.cue_total_label = QLabel("/ 0")
        self.cue_total_label.setObjectName("studioSaveState")
        footer.addWidget(self.cue_total_label)
        footer.addStretch(1)
        previous = QPushButton("上一条")
        previous.setObjectName("studioButton")
        previous.clicked.connect(lambda: self._step_cue(-1))
        footer.addWidget(previous)
        following = QPushButton("下一条")
        following.setObjectName("studioButton")
        following.clicked.connect(lambda: self._step_cue(1))
        footer.addWidget(following)
        more = self._tool_button("fa5s.ellipsis-h", "更多字幕列表操作", self._show_cue_more_menu)
        footer.addWidget(more)
        layout.addLayout(footer)
        return panel

    def _context_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("contextCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(11, 9, 11, 10)
        card_layout.setSpacing(7)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        card_layout.addWidget(heading)
        return card, card_layout

    def _style_section(self, title: str, *, expanded: bool = True) -> tuple[QFrame, QVBoxLayout]:
        section = QFrame()
        section.setObjectName("styleSection")
        outer = QVBoxLayout(section)
        outer.setContentsMargins(0, 0, 0, 8)
        outer.setSpacing(5)
        header = QToolButton()
        header.setObjectName("styleSectionHeader")
        header.setCheckable(True)
        header.setChecked(expanded)
        header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        header.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        header.setText(title)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(7)
        body.setVisible(expanded)

        def toggle(visible: bool) -> None:
            header.setArrowType(Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)
            body.setVisible(visible)

        header.toggled.connect(toggle)
        outer.addWidget(header)
        outer.addWidget(body)
        return section, body_layout

    @staticmethod
    def _style_field(label: str, control: QWidget) -> QWidget:
        host = QWidget()
        field_layout = QVBoxLayout(host)
        field_layout.setContentsMargins(0, 0, 0, 0)
        field_layout.setSpacing(2)
        caption = QLabel(label)
        caption.setObjectName("styleFieldLabel")
        field_layout.addWidget(caption)
        field_layout.addWidget(control)
        return host

    def _scroll_context_panel(self, panel: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setObjectName("contextScroll")
        area.viewport().setObjectName("contextViewport")
        area.viewport().setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        panel.setObjectName("contextContent")
        panel.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(panel)
        if not hasattr(self, "_wheel_scroll_owners"):
            self._wheel_scroll_owners = {}
        for control_type in (QComboBox, QAbstractSpinBox, QSlider):
            for control in panel.findChildren(control_type):
                control.installEventFilter(self)
                self._wheel_scroll_owners[control] = area
        return area

    def _update_editor_compactness(self) -> None:
        if not hasattr(self, "center_splitter"):
            return
        width = self.center_splitter.width()
        if self._editor_compact_mode is None:
            compact = width < 930
        elif self._editor_compact_mode:
            compact = width < 970
        else:
            compact = width < 900
        visibility = tuple(self._editor_field_visibility.values())
        if (
            compact == self._editor_compact_mode
            and visibility == self._editor_compact_visibility
        ):
            return
        self._editor_compact_mode = compact
        self._editor_compact_visibility = visibility
        self.editor_title.setVisible(not compact)
        self.editor_fields.setSpacing(2 if compact else 5)
        self.speaker_label.setText("角色" if compact else "说话人")
        self.start_label.setVisible(not compact and self._editor_field_visibility["start"])
        self.duration_label.setVisible(not compact and self._editor_field_visibility["duration"])
        self.start_label.setText("开始")
        self.duration_label.setText("时长")
        self.speaker.setMinimumWidth(70 if compact else 104)
        self.speaker.setMaximumWidth(84 if compact else 150)
        self.start_ms.setPrefix("始 " if compact else "")
        self.duration_ms.setPrefix("长 " if compact else "")
        self.start_ms.setToolTip("开始时间")
        self.duration_ms.setToolTip("时长")
        for spin in (self.start_ms, self.duration_ms):
            spin.setMinimumWidth(112)
            spin.setMaximumWidth(120 if compact else 138)
        self.mono_button.setText("单" if compact else "单语")
        self.bilingual_button.setText("双" if compact else "双语")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_editor_compactness()
        if hasattr(self, "studio_empty"):
            origin = self.workspace_splitter.mapTo(self, QPoint(0, 0))
            self.studio_empty.setGeometry(
                origin.x(), origin.y(), self.workspace_splitter.width(), self.workspace_splitter.height()
            )

    def _show_teach_hint(self, key: str) -> None:
        messages = {
            "studio": "Space：播放 / 暂停    Q / W：快速调整字幕边界    双击时间轴字幕：直接编辑",
            "razor": "C：剃刀    V：返回选择",
            "priority_review": "Enter：确认并继续    Space：重听    R：重新识别    E：编辑",
        }
        if key not in messages or key in self._session_teach_hints or not self._teach_hints.should_show(key):
            return
        try:
            self._teach_hints.mark_shown(key)
        except OSError:
            pass
        self._session_teach_hints.add(key)
        self.teach_text.setText(messages[key])
        self.teach_banner.show()

    def import_media_dialog(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "导入媒体",
            "",
            "媒体文件 (*.mp4 *.mkv *.mov *.webm *.avi *.wav *.mp3 *.m4a *.flac *.aac);;所有文件 (*)",
        )
        if path:
            self._open_or_create_media_project(Path(path))

    def _refresh_studio_empty_state(self) -> None:
        if not hasattr(self, "studio_empty"):
            return
        self.studio_empty.setVisible(self.project is None)
        if self.project is not None:
            return
        records = self.recent_project_records()
        if records:
            latest = records[0]
            self.recent_empty_label.setText(f"最近工程：{latest.get('name', '未命名工程')}")
            self.recent_empty_label.setToolTip(str(latest.get("path", "")))
        else:
            self.recent_empty_label.setText("暂无最近工程")

    def _properties_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        heading = QLabel("当前字幕属性")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        card, card_layout = self._context_card("字幕信息")
        self.property_speaker = QLabel("说话人：-")
        self.property_timing = QLabel("字幕：-")
        self.property_style = QLabel("样式：-")
        for label in (self.property_speaker, self.property_timing, self.property_style):
            label.setWordWrap(True)
            label.setObjectName("contextValue")
            card_layout.addWidget(label)
        layout.addWidget(card)
        layout.addStretch(1)
        return panel

    def _checks_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        heading = QLabel("项目检查")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        review_card, review_layout = self._context_card("当前优先审核")
        self.review_risk_label = QLabel("选择字幕后显示风险原因")
        self.review_context_label = QLabel("上下文：-")
        self.review_evidence_label = QLabel("辅助证据：-")
        for label in (self.review_risk_label, self.review_context_label, self.review_evidence_label):
            label.setWordWrap(True)
            label.setObjectName("contextValue")
            review_layout.addWidget(label)
        review_actions = QHBoxLayout()
        accept_review = QPushButton("确认")
        accept_review.setObjectName("studioPrimary")
        accept_review.setToolTip("确认当前字幕并跳到下一条 (Enter)")
        accept_review.clicked.connect(self._confirm_current_review)
        replay_review = QPushButton("重听")
        replay_review.setObjectName("studioButton")
        replay_review.setToolTip("播放当前字幕前后语境 (Space)")
        replay_review.clicked.connect(self._play_review_context)
        skip_review = QPushButton("跳过")
        skip_review.setObjectName("studioButton")
        skip_review.setToolTip("暂不处理，跳到下一条")
        skip_review.clicked.connect(self._skip_current_review)
        for button in (accept_review, replay_review, skip_review):
            review_actions.addWidget(button)
        review_layout.addLayout(review_actions)
        layout.addWidget(review_card)
        language_card, language_layout = self._context_card("内容一致性")
        self.check_glossary = QLabel("术语: 等待项目")
        self.check_speakers = QLabel("说话人一致性：等待项目")
        for label in (self.check_glossary, self.check_speakers):
            label.setWordWrap(True)
            label.setObjectName("contextValue")
            language_layout.addWidget(label)
        layout.addWidget(language_card)
        technical_card, technical_layout = self._context_card("技术检查")
        self.check_timing = QLabel("时间轴异常: 等待项目")
        self.check_fonts = QLabel("字体: 等待项目")
        for label in (self.check_timing, self.check_fonts):
            label.setWordWrap(True)
            label.setObjectName("contextValue")
            technical_layout.addWidget(label)
        layout.addWidget(technical_card)
        refresh = QPushButton("重新检查")
        refresh.setObjectName("studioButton")
        refresh.setIcon(_icon("fa5s.sync-alt"))
        refresh.clicked.connect(self._refresh_checks)
        layout.addWidget(refresh)
        layout.addStretch(1)
        return panel

    def _ai_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        heading = QLabel("当前字幕 AI 建议")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        prompt_card, prompt_layout = self._context_card("优化方向")
        self.ai_prompt = QPlainTextEdit()
        self.ai_prompt.setObjectName("contextText")
        self.ai_prompt.setPlaceholderText("描述需要复核或修改的当前字幕")
        self.ai_prompt.setMinimumHeight(72)
        self.ai_prompt.setMaximumHeight(92)
        prompt_layout.addWidget(self.ai_prompt)
        layout.addWidget(prompt_card)
        suggestion_card, suggestion_layout = self._context_card("建议内容")
        self.ai_preview = QPlainTextEdit()
        self.ai_preview.setObjectName("contextText")
        self.ai_preview.setReadOnly(True)
        self.ai_preview.setPlaceholderText("修改建议与差异预览")
        self.ai_preview.setMinimumHeight(140)
        suggestion_layout.addWidget(self.ai_preview, 1)
        confidence = QLabel("置信度将在分析后显示")
        confidence.setObjectName("cardMeta")
        suggestion_layout.addWidget(confidence)
        layout.addWidget(suggestion_card, 1)
        actions = QHBoxLayout()
        self.ai_generate = QPushButton("重新分析")
        self.ai_generate.setObjectName("studioButton")
        self.ai_generate.clicked.connect(self._request_ai_suggestion)
        actions.addWidget(self.ai_generate)
        apply_button = QPushButton("应用")
        apply_button.setObjectName("studioPrimary")
        apply_button.clicked.connect(self._apply_ai_preview)
        actions.addWidget(apply_button)
        ignore_button = QPushButton("忽略")
        ignore_button.setObjectName("studioButton")
        ignore_button.clicked.connect(self._ignore_ai_preview)
        actions.addWidget(ignore_button)
        layout.addLayout(actions)
        return panel

    def _style_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(7)
        self._updating_style_ui = False
        self._style_debounce_timer = QTimer(self)
        self._style_debounce_timer.setSingleShot(True)
        self._style_debounce_timer.setInterval(180)
        self._style_debounce_timer.timeout.connect(self._style_control_changed)

        preset_card, preset_layout = self._style_section("样式预设")
        self.style_preset = StudioComboBox()
        self._refresh_style_presets()
        self.style_preset.currentIndexChanged.connect(self._load_style_inspector)
        preset_actions = QHBoxLayout()
        preset_actions.setSpacing(5)
        preset_actions.addWidget(self.style_preset, 1)
        preset_more = QToolButton()
        preset_more.setObjectName("studioTool")
        preset_more.setText("...")
        preset_more.setToolTip("管理样式预设")
        preset_menu = create_studio_menu(preset_more)
        for caption, slot in (
            ("新建", self._new_style_preset),
            ("复制", self._duplicate_style_preset),
            ("重命名", self._rename_style_preset),
            ("删除", self._delete_style_preset),
            ("保存为新预设", self._duplicate_style_preset),
        ):
            preset_menu.addAction(caption, slot)
        preset_more.setMenu(preset_menu)
        preset_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        preset_actions.addWidget(preset_more)
        preset_layout.addLayout(preset_actions)
        layout.addWidget(preset_card)

        typography_card, typography_layout = self._style_section("文字")
        self.style_font = LazyFontComboBox()
        self.style_font.setEditable(True)
        self.style_font.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        typography_layout.addWidget(self._style_field("字体", self.style_font))
        size_row = QGridLayout()
        size_row.setContentsMargins(0, 0, 0, 0)
        size_row.setHorizontalSpacing(7)
        self.style_font_size = QSpinBox()
        self.style_font_size.setRange(8, 500)
        self.style_spacing = QSpinBox()
        self.style_spacing.setRange(-100, 200)
        size_row.addWidget(self._style_field("字号", self.style_font_size), 0, 0)
        size_row.addWidget(self._style_field("字距", self.style_spacing), 0, 1)
        typography_layout.addLayout(size_row)
        emphasis_row = QHBoxLayout()
        emphasis_row.setSpacing(5)
        self.style_bold = QToolButton()
        self.style_italic = QToolButton()
        self.style_underline = QToolButton()
        for control, text, tip in (
            (self.style_bold, "B", "粗体"),
            (self.style_italic, "I", "斜体"),
            (self.style_underline, "U", "下划线"),
        ):
            control.setObjectName("styleEmphasis")
            control.setText(text)
            control.setToolTip(tip)
            control.setCheckable(True)
            emphasis_row.addWidget(control)
        emphasis_row.addStretch(1)
        typography_layout.addLayout(emphasis_row)
        layout.addWidget(typography_card)

        position_card, position_layout = self._style_section("位置与对齐")
        self.style_alignment = StudioComboBox()
        for label, value in (
            ("左下", 1), ("居中下", 2), ("右下", 3),
            ("左中", 4), ("居中", 5), ("右中", 6),
            ("左上", 7), ("居中上", 8), ("右上", 9),
        ):
            self.style_alignment.addItem(label, value)
        self.style_alignment.hide()
        anchor_row = QHBoxLayout()
        anchor_row.setSpacing(10)
        anchor_grid = QGridLayout()
        anchor_grid.setSpacing(3)
        self.style_anchor_group = QButtonGroup(self)
        self.style_anchor_group.setExclusive(True)
        self.style_anchor_buttons = {}
        for display_row, values in enumerate(((7, 8, 9), (4, 5, 6), (1, 2, 3))):
            for column, value in enumerate(values):
                button = QToolButton()
                button.setObjectName("styleAnchor")
                button.setCheckable(True)
                button.setText("●")
                button.setToolTip(self.style_alignment.itemText(self.style_alignment.findData(value)))
                button.clicked.connect(
                    lambda _checked=False, alignment=value: self._set_style_alignment(alignment)
                )
                self.style_anchor_group.addButton(button, value)
                self.style_anchor_buttons[value] = button
                anchor_grid.addWidget(button, display_row, column)
        anchor_row.addLayout(anchor_grid)
        anchor_row.addStretch(1)
        anchor_label = QLabel("锚点")
        anchor_label.setObjectName("fieldLabel")
        position_layout.addWidget(anchor_label)
        position_layout.addLayout(anchor_row)

        position_row = QGridLayout()
        position_row.setContentsMargins(0, 0, 0, 0)
        position_row.setHorizontalSpacing(7)
        self.style_position_x = QSpinBox()
        self.style_position_y = QSpinBox()
        for control in (self.style_position_x, self.style_position_y):
            control.setRange(0, 16384)
        position_row.addWidget(self._style_field("X", self.style_position_x), 0, 0)
        position_row.addWidget(self._style_field("Y", self.style_position_y), 0, 1)
        position_layout.addLayout(position_row)
        self.position_edit_button = QPushButton("在画面中拖动字幕")
        self.position_edit_button.setObjectName("studioButton")
        self.position_edit_button.setCheckable(True)
        self.position_edit_button.setIcon(_icon("fa5s.arrows-alt"))
        self.position_edit_button.toggled.connect(self._toggle_position_edit)
        position_layout.addWidget(self.position_edit_button)
        advanced_button = QToolButton()
        advanced_button.setObjectName("styleSectionHeader")
        advanced_button.setText("高级位置设置")
        advanced_button.setCheckable(True)
        advanced_button.setArrowType(Qt.ArrowType.RightArrow)
        advanced_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        position_layout.addWidget(advanced_button)
        advanced_host = QWidget()
        advanced_host.hide()
        margin_row = QHBoxLayout()
        margin_row.setContentsMargins(0, 0, 0, 0)
        margin_row.setSpacing(5)
        self.style_margin_l = QSpinBox()
        self.style_margin_r = QSpinBox()
        self.style_margin_v = QSpinBox()
        for control, prefix in (
            (self.style_margin_l, "左 "),
            (self.style_margin_r, "右 "),
            (self.style_margin_v, "垂直 "),
        ):
            control.setRange(0, 1000)
            control.setPrefix(prefix)
            control.setSuffix(" px")
            margin_row.addWidget(control)
        advanced_host.setLayout(margin_row)
        advanced_button.toggled.connect(advanced_host.setVisible)
        advanced_button.toggled.connect(
            lambda visible: advanced_button.setArrowType(
                Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow
            )
        )
        position_layout.addWidget(advanced_host)
        layout.addWidget(position_card)

        appearance_card, appearance_layout = self._style_section("外观")
        self.style_fill_color = QLineEdit()
        self.style_fill_color.setPlaceholderText("#FFFFFF")
        self.style_outline_color = QLineEdit()
        self.style_outline_color.setPlaceholderText("#000000")
        self.style_fill_swatch = self._style_color_control(self.style_fill_color)
        self.style_outline_swatch = self._style_color_control(self.style_outline_color)
        appearance_layout.addWidget(self._style_field("填充", self.style_fill_swatch))
        stroke_row = QHBoxLayout()
        stroke_row.setSpacing(7)
        self.style_outline_width = QDoubleSpinBox()
        self.style_outline_width.setRange(0.0, 20.0)
        self.style_outline_width.setDecimals(1)
        self.style_shadow = QDoubleSpinBox()
        self.style_shadow.setRange(0.0, 20.0)
        self.style_shadow.setDecimals(1)
        stroke_row.addWidget(self._style_field("描边颜色", self.style_outline_swatch), 1)
        stroke_row.addWidget(self._style_field("粗细", self.style_outline_width))
        appearance_layout.addLayout(stroke_row)
        background_row = QHBoxLayout()
        background_row.setSpacing(7)
        self.style_background = QCheckBox("背景框")
        self.style_back_color = QLineEdit()
        self.style_back_color.setPlaceholderText("#000000")
        self.style_back_swatch = self._style_color_control(self.style_back_color)
        background_row.addWidget(self.style_back_swatch, 1)
        background_row.addWidget(self._style_field("阴影", self.style_shadow))
        background_row.addWidget(self.style_background)
        appearance_layout.addLayout(background_row)
        layout.addWidget(appearance_card)

        effect_card, effect_layout = self._style_section("说话人样式与动效", expanded=False)
        self.effect_preset = StudioComboBox()
        for label, effect_id in (
            ("无", "none"),
            ("淡入淡出", "fade"),
            ("弹出", "pop"),
            ("滑入", "slide"),
            ("缩放", "scale"),
        ):
            self.effect_preset.addItem(label, effect_id)
        effect_layout.addWidget(self._style_field("动效", self.effect_preset))
        layout.addWidget(effect_card)

        scope_card, scope_layout = self._style_section("应用范围", expanded=False)
        self.style_scope = StudioComboBox()
        self.style_scope.addItem("当前字幕", "current")
        self.style_scope.addItem("选中字幕", "selected")
        self.style_scope.addItem("该说话人", "speaker")
        self.style_scope.addItem("全片", "all")
        scope_layout.addWidget(self.style_scope)
        layout.addWidget(scope_card)
        apply_button = QPushButton("应用样式与动效")
        apply_button.setObjectName("studioPrimary")
        apply_button.clicked.connect(self._apply_style)
        layout.addWidget(apply_button)
        layout.addStretch(1)
        for control in (
            self.style_font_size,
            self.style_spacing,
            self.style_margin_l,
            self.style_margin_r,
            self.style_margin_v,
            self.style_position_x,
            self.style_position_y,
            self.style_outline_width,
            self.style_shadow,
        ):
            control.valueChanged.connect(self._queue_style_commit)
            control.editingFinished.connect(self._commit_style_now)
        for control in (self.style_fill_color, self.style_outline_color, self.style_back_color):
            control.textEdited.connect(self._queue_style_commit)
            control.editingFinished.connect(self._commit_style_now)
        self.style_font.lineEdit().textEdited.connect(self._queue_style_commit)
        self.style_font.lineEdit().editingFinished.connect(self._commit_style_now)
        for control in (self.style_bold, self.style_italic, self.style_underline, self.style_background):
            control.toggled.connect(self._style_control_changed)
        self.style_alignment.currentIndexChanged.connect(self._sync_style_anchor)
        self.style_alignment.currentIndexChanged.connect(self._style_control_changed)
        QTimer.singleShot(0, self._load_style_inspector)
        return panel

    def _style_panel_p213(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(9, 7, 9, 9)
        layout.setSpacing(3)
        self._updating_style_ui = False
        self._style_debounce_timer = QTimer(self)
        self._style_debounce_timer.setSingleShot(True)
        self._style_debounce_timer.setInterval(180)
        self._style_debounce_timer.timeout.connect(self._style_control_changed)

        panel_header = QFrame()
        panel_header.setObjectName("stylePanelHeader")
        panel_header_layout = QVBoxLayout(panel_header)
        panel_header_layout.setContentsMargins(10, 7, 10, 7)
        panel_header_layout.setSpacing(1)
        panel_header_title = QLabel("字幕样式")
        panel_header_title.setObjectName("stylePanelHeaderTitle")
        panel_header_meta = QLabel("修改会自动记录；应用范围默认覆盖全部字幕")
        panel_header_meta.setObjectName("stylePanelHeaderMeta")
        panel_header_layout.addWidget(panel_header_title)
        panel_header_layout.addWidget(panel_header_meta)
        layout.addWidget(panel_header)

        preset_card, preset_layout = self._style_section("样式预设")
        self.style_preset = StudioComboBox()
        self.style_preset.setToolTip("选择或管理字幕样式预设")
        self._refresh_style_presets()
        self.style_preset.currentIndexChanged.connect(self._load_style_inspector)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(5)
        preset_row.addWidget(self.style_preset, 1)
        preset_more = QToolButton()
        preset_more.setObjectName("studioTool")
        preset_more.setText("...")
        preset_more.setToolTip("管理样式预设")
        preset_menu = create_studio_menu(preset_more)
        for caption, slot in (
            ("新建", self._new_style_preset),
            ("复制", self._duplicate_style_preset),
            ("重命名", self._rename_style_preset),
            ("删除", self._delete_style_preset),
            ("保存为新预设", self._duplicate_style_preset),
        ):
            preset_menu.addAction(caption, slot)
        preset_more.setMenu(preset_menu)
        preset_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        preset_row.addWidget(preset_more)
        preset_layout.addLayout(preset_row)
        layout.addWidget(preset_card)

        typography_card, typography_layout = self._style_section("文字")
        self.style_font = LazyFontComboBox()
        self.style_font.setEditable(True)
        self.style_font.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        typography_layout.addWidget(self._style_field("字体", self.style_font))
        text_grid = QGridLayout()
        text_grid.setContentsMargins(0, 0, 0, 0)
        text_grid.setHorizontalSpacing(7)
        self.style_font_size = QSpinBox()
        self.style_font_size.setRange(8, 500)
        self.style_spacing = QSpinBox()
        self.style_spacing.setRange(-100, 200)
        text_grid.addWidget(self._style_field("字号", self.style_font_size), 0, 0)
        text_grid.addWidget(self._style_field("字距", self.style_spacing), 0, 1)
        typography_layout.addLayout(text_grid)
        emphasis_row = QHBoxLayout()
        emphasis_row.setSpacing(5)
        self.style_bold = QToolButton()
        self.style_italic = QToolButton()
        self.style_underline = QToolButton()
        for control, text_value, tip in (
            (self.style_bold, "B", "粗体"),
            (self.style_italic, "I", "斜体"),
            (self.style_underline, "U", "下划线"),
        ):
            control.setObjectName("styleEmphasis")
            control.setText(text_value)
            control.setToolTip(tip)
            control.setCheckable(True)
            emphasis_row.addWidget(control)
        emphasis_row.addStretch(1)
        typography_layout.addLayout(emphasis_row)
        layout.addWidget(typography_card)

        appearance_card, appearance_layout = self._style_section("外观")
        self.style_fill_color = _StyleColorEdit()
        self.style_outline_color = _StyleColorEdit()
        self.style_back_color = _StyleColorEdit()
        for editor, placeholder in (
            (self.style_fill_color, "#FFFFFF"),
            (self.style_outline_color, "#000000"),
            (self.style_back_color, "#000000"),
        ):
            editor.setReadOnly(True)
            editor.setPlaceholderText(placeholder)
        self.style_fill_swatch = self._style_color_control(self.style_fill_color)
        self.style_outline_swatch = self._style_color_control(self.style_outline_color)
        self.style_back_swatch = self._style_color_control(self.style_back_color)
        self.style_outline_width = QDoubleSpinBox()
        self.style_outline_width.setRange(0.0, 20.0)
        self.style_outline_width.setDecimals(1)
        self.style_shadow = QDoubleSpinBox()
        self.style_shadow.setRange(0.0, 20.0)
        self.style_shadow.setDecimals(1)
        self.style_background = QCheckBox("背景框")
        appearance_grid = QGridLayout()
        appearance_grid.setContentsMargins(0, 0, 0, 0)
        appearance_grid.setHorizontalSpacing(7)
        appearance_grid.setVerticalSpacing(5)
        appearance_grid.addWidget(self._style_field("填充", self.style_fill_swatch), 0, 0)
        appearance_grid.addWidget(self._style_field("描边", self.style_outline_swatch), 0, 1)
        appearance_grid.addWidget(self._style_field("粗细", self.style_outline_width), 1, 0)
        appearance_grid.addWidget(self._style_field("阴影", self.style_shadow), 1, 1)
        appearance_grid.addWidget(self._style_field("背景", self.style_back_swatch), 2, 0)
        appearance_grid.addWidget(self.style_background, 2, 1, Qt.AlignmentFlag.AlignBottom)
        appearance_layout.addLayout(appearance_grid)
        layout.addWidget(appearance_card)

        effect_card, effect_layout = self._style_section("动效")
        self.effect_preset = StudioComboBox()
        for label, effect_id in (
            ("无", "none"),
            ("淡入淡出", "fade"),
            ("弹出", "pop"),
            ("滑入", "slide"),
            ("缩放", "scale"),
        ):
            self.effect_preset.addItem(label, effect_id)
        self.effect_duration = QSpinBox()
        self.effect_duration.setRange(1, 2000)
        self.effect_duration.setValue(180)
        self.effect_duration.setSuffix(" ms")
        effect_grid = QGridLayout()
        effect_grid.setContentsMargins(0, 0, 0, 0)
        effect_grid.setHorizontalSpacing(7)
        effect_grid.addWidget(self._style_field("动效", self.effect_preset), 0, 0)
        effect_grid.addWidget(self._style_field("持续时间", self.effect_duration), 0, 1)
        effect_layout.addLayout(effect_grid)
        layout.addWidget(effect_card)

        scope_card, scope_layout = self._style_section("应用范围")
        self.style_scope = StudioComboBox()
        self.style_scope.addItem("全部字幕", "all")
        self.style_scope.addItem("当前字幕", "current")
        self.style_scope.addItem("选中字幕", "selected")
        self.style_scope.addItem("该说话人", "speaker")
        self.style_scope.setCurrentIndex(0)
        self.style_scope.setToolTip("选择后，后续样式调整会自动作用于该范围")
        scope_layout.addWidget(self.style_scope)
        layout.addWidget(scope_card)

        position_card, position_layout = self._style_section("高级位置与对齐", expanded=False)
        self.style_alignment = StudioComboBox()
        for label, value in (
            ("左下", 1), ("居中下", 2), ("右下", 3),
            ("左中", 4), ("居中", 5), ("右中", 6),
            ("左上", 7), ("居中上", 8), ("右上", 9),
        ):
            self.style_alignment.addItem(label, value)
        self.style_anchor_buttons = {}
        position_layout.addWidget(self._style_field("对齐", self.style_alignment))
        position_grid = QGridLayout()
        position_grid.setContentsMargins(0, 0, 0, 0)
        position_grid.setHorizontalSpacing(7)
        self.style_position_x = QSpinBox()
        self.style_position_y = QSpinBox()
        for control in (self.style_position_x, self.style_position_y):
            control.setRange(0, 16384)
        position_grid.addWidget(self._style_field("X", self.style_position_x), 0, 0)
        position_grid.addWidget(self._style_field("Y", self.style_position_y), 0, 1)
        position_layout.addLayout(position_grid)
        self.position_edit_button = QPushButton("在画面中拖动字幕")
        self.position_edit_button.setObjectName("studioButton")
        self.position_edit_button.setCheckable(True)
        self.position_edit_button.setIcon(_icon("fa5s.arrows-alt"))
        self.position_edit_button.toggled.connect(self._toggle_position_edit)
        position_layout.addWidget(self.position_edit_button)
        margin_row = QHBoxLayout()
        margin_row.setContentsMargins(0, 0, 0, 0)
        margin_row.setSpacing(5)
        self.style_margin_l = QSpinBox()
        self.style_margin_r = QSpinBox()
        self.style_margin_v = QSpinBox()
        for control, prefix in (
            (self.style_margin_l, "左 "),
            (self.style_margin_r, "右 "),
            (self.style_margin_v, "垂直 "),
        ):
            control.setRange(0, 1000)
            control.setPrefix(prefix)
            control.setSuffix(" px")
            margin_row.addWidget(control)
        position_layout.addLayout(margin_row)
        layout.addWidget(position_card)

        apply_button = QPushButton("立即套用到当前范围")
        apply_button.setObjectName("studioButton")
        apply_button.setToolTip("将当前样式一次性应用到所选范围；平时修改已自动记录")
        apply_button.clicked.connect(self._apply_style)
        layout.addWidget(apply_button)
        layout.addStretch(1)

        for control in (
            self.style_font_size, self.style_spacing,
            self.style_margin_l, self.style_margin_r, self.style_margin_v,
            self.style_position_x, self.style_position_y,
            self.style_outline_width, self.style_shadow, self.effect_duration,
        ):
            control.valueChanged.connect(self._queue_style_commit)
            control.editingFinished.connect(self._commit_style_now)
        self.style_font.lineEdit().textEdited.connect(self._queue_style_commit)
        self.style_font.lineEdit().editingFinished.connect(self._commit_style_now)
        for control in (self.style_bold, self.style_italic, self.style_underline, self.style_background):
            control.toggled.connect(self._style_control_changed)
        self.style_alignment.currentIndexChanged.connect(self._sync_style_anchor)
        self.style_alignment.currentIndexChanged.connect(self._style_control_changed)
        self.effect_preset.currentIndexChanged.connect(self._effect_changed)
        self.style_scope.currentIndexChanged.connect(self._style_control_changed)
        QTimer.singleShot(0, self._load_style_inspector)
        return panel

    def _set_style_alignment(self, alignment: int) -> None:
        index = self.style_alignment.findData(int(alignment))
        if index >= 0:
            self.style_alignment.setCurrentIndex(index)

    def _sync_style_anchor(self, _index: int = -1) -> None:
        alignment = int(self.style_alignment.currentData() or 2)
        for value, button in self.style_anchor_buttons.items():
            button.setChecked(value == alignment)

    def _queue_style_commit(self, *_args) -> None:
        if self._updating_style_ui:
            return
        self._style_debounce_timer.start()

    def _commit_style_now(self) -> None:
        self._style_debounce_timer.stop()
        self._style_control_changed()

    def _effect_changed(self, _index: int = -1) -> None:
        if self._updating_style_ui:
            return
        self.effect_duration.setEnabled(
            str(self.effect_preset.currentData() or "none") != "none"
        )
        self._style_control_changed()

    def _style_color_control(self, editor: QLineEdit) -> QWidget:
        host = QWidget()
        layout = QHBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        swatch = QToolButton()
        swatch.setFixedSize(32, 32)
        swatch.setToolTip("选择颜色")
        swatch.clicked.connect(lambda: self._open_style_color_dialog(editor))
        if isinstance(editor, _StyleColorEdit):
            editor.clicked.connect(lambda: self._open_style_color_dialog(editor))
        editor.setToolTip("点击直接打开颜色选择器")
        editor.textChanged.connect(lambda value, button=swatch: self._update_color_swatch(button, value))
        layout.addWidget(swatch)
        layout.addWidget(editor, 1)
        self._update_color_swatch(swatch, editor.text())
        return host

    def _update_color_swatch(self, button: QToolButton, value: str) -> None:
        color = QColor(value)
        fill = color.name(QColor.NameFormat.HexArgb if color.alpha() < 255 else QColor.NameFormat.HexRgb) if color.isValid() else "#ffffff"
        button.setStyleSheet(
            f"QToolButton {{ background: {fill}; border: 1px solid #aaa49a; border-radius: 5px; }}"
        )

    def _set_style_color(self, editor: QLineEdit, value: str) -> None:
        editor.setText(value)
        self._style_control_changed()

    def _open_style_color_dialog(self, editor: QLineEdit) -> None:
        dialog = self._create_style_color_dialog(editor)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        color = dialog.selectedColor()
        if color.isValid():
            self._set_style_color(editor, color.name(QColor.NameFormat.HexArgb))

    def _create_style_color_dialog(self, editor: QLineEdit) -> QColorDialog:
        initial = QColor(editor.text())
        dialog = QColorDialog(
            initial if initial.isValid() else QColor("#ffffff"), self
        )
        dialog.setWindowTitle("选择字幕颜色")
        dialog.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, True)
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        for index, value in enumerate(
            ("#FFFFFF", "#000000", "#FFF4B8", "#F4C86A", "#B9DDFF", "#BFE6C5", "#F3B8CE", "#CBB9E8", "#F2A65A")
        ):
            QColorDialog.setCustomColor(index, QColor(value))
        apply_secondary_surface_theme(dialog)
        translations = {
            "Basic colors": "基本颜色",
            "Pick Screen Color": "屏幕取色",
            "Custom colors": "常用颜色",
            "Add to Custom Colors": "添加到常用颜色",
            "Hue:": "色相:",
            "Sat:": "饱和度:",
            "Val:": "明度:",
            "Red:": "红:",
            "Green:": "绿:",
            "Blue:": "蓝:",
            "Alpha channel:": "透明度:",
            "HTML:": "Hex:",
            "OK": "确定",
            "Cancel": "取消",
        }
        for control in [*dialog.findChildren(QLabel), *dialog.findChildren(QAbstractButton)]:
            key = control.text().replace("&", "")
            if key in translations:
                control.setText(translations[key])
        return dialog

    def open_project_dialog(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self, "打开 Subtitle Project", "", "2ByteASR Project (*.2byteproj)"
        )
        if path:
            self.open_project(path)

    def most_recent_project(self) -> str:
        try:
            payload = json.loads(studio_settings_path().read_text(encoding="utf-8"))
            recent = payload.get("recent_projects", []) if isinstance(payload, dict) else []
        except (OSError, ValueError, TypeError):
            recent = []
        for item in recent:
            path = item.get("path", "") if isinstance(item, dict) else item
            if Path(str(path)).is_file():
                return str(path)
        return ""

    def recent_project_records(self) -> list[dict[str, object]]:
        try:
            payload = json.loads(studio_settings_path().read_text(encoding="utf-8"))
            recent = payload.get("recent_projects", []) if isinstance(payload, dict) else []
        except (OSError, ValueError, TypeError):
            recent = []
        records: list[dict[str, object]] = []
        for item in recent:
            record = dict(item) if isinstance(item, dict) else {"path": str(item)}
            path = Path(str(record.get("path", "")))
            if not path.is_file():
                continue
            record.setdefault("name", path.stem)
            record.setdefault("source_media", "")
            record.setdefault("modified", "")
            record.setdefault("cue_count", 0)
            record.setdefault("status", "可打开")
            record.setdefault("pinned", False)
            records.append(record)
        return records

    def _remember_recent_project(self, path: Path) -> None:
        settings_path = studio_settings_path()
        try:
            payload = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
        except (OSError, ValueError, TypeError):
            payload = {}
        resolved = str(path.resolve())
        existing = payload.get("recent_projects", []) if isinstance(payload, dict) else []
        previous = next(
            (
                dict(item)
                for item in existing
                if isinstance(item, dict) and str(item.get("path", "")) == resolved
            ),
            {},
        )
        project = self.project
        current = {
            "path": resolved,
            "name": path.stem,
            "source_media": project.media.path if project else "",
            "modified": project.updated_at if project else "",
            "cue_count": len(project.cues) if project else 0,
            "status": "已保存",
            "pinned": bool(previous.get("pinned", False)),
        }
        retained = []
        for item in existing:
            item_path = item.get("path", "") if isinstance(item, dict) else item
            if str(item_path) != resolved and Path(str(item_path)).is_file():
                retained.append(item)
        retained.sort(key=lambda item: not bool(item.get("pinned", False)) if isinstance(item, dict) else True)
        payload["recent_projects"] = [current] + retained[:9]
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _relink_media(self) -> None:
        if not self.project:
            return
        current = Path(self.project.media.path)
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "重新定位源媒体",
            str(current.parent if current.parent.is_dir() else Path.home()),
            "媒体文件 (*.mp4 *.mkv *.mov *.webm *.avi *.wav *.mp3 *.m4a *.flac *.aac);;所有文件 (*)",
        )
        if not path:
            return
        try:
            identity = probe_media_identity(path)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            studio_message_box(
                self,
                QMessageBox.Icon.Critical,
                "无法验证所选媒体",
                f"没有修改工程媒体路径。\n\n{exc}",
            )
            return
        warning = media_relink_warning(self.project.media, identity)
        if warning:
            answer = studio_message_box(
                self,
                QMessageBox.Icon.Warning,
                "所选媒体可能不是原素材",
                warning + "\n\n仍要绑定这个文件吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.project.media.path = str(Path(path).resolve())
        if not self.project.media.duration_ms:
            self.project.media.duration_ms = int(identity.get("duration_ms") or 0)
        self.project.media.fingerprint = str(identity.get("fingerprint") or "")
        self.relink_button.hide()
        self._changed()
        ready_subtitle = str(self._preview_path) if self._preview_path and self._preview_path.is_file() else ""
        self.video.load(self.project.media.path, ready_subtitle)
        self._generate_waveform(self.project.media.path)

    def _request_return_home(self) -> None:
        if self.project and (not self.undo_stack.isClean() or self._recovered_autosave_pending):
            answer = studio_message_box(
                self,
                QMessageBox.Icon.Question,
                "保存工程修改",
                "返回主页前是否保存当前 Subtitle Studio 修改？",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Save:
                self.save()
                if not self.undo_stack.isClean():
                    return
        self.return_requested.emit()

    def dragEnterEvent(self, event) -> None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if any(path.suffix.lower() in STUDIO_MEDIA_SUFFIXES | {PROJECT_SUFFIX, ".srt", ".ass"} for path in paths):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        projects = [path for path in paths if path.suffix.lower() == PROJECT_SUFFIX]
        media = [path for path in paths if path.suffix.lower() in STUDIO_MEDIA_SUFFIXES]
        subtitles = [path for path in paths if path.suffix.lower() in {".srt", ".ass"}]
        if projects:
            self.open_project(projects[0])
        elif media:
            self._open_or_create_media_project(media[0])
        if subtitles:
            self._import_subtitle_file(subtitles[0])
        event.acceptProposedAction()

    def _open_or_create_media_project(self, media_path: Path) -> None:
        candidate = project_archive_path(media_path, media_path)
        if candidate.is_file():
            self.open_project(candidate)
            return
        media = StudioMedia(path=str(media_path.resolve()))
        try:
            identity = probe_media_identity(media_path)
            media.duration_ms = int(identity.get("duration_ms") or 0)
            media.fingerprint = str(identity.get("fingerprint") or "")
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
            pass
        project = SubtitleProject(media=media)
        self.project_path = save_project(project, candidate)
        self.open_project(self.project_path)

    @staticmethod
    def _subtitle_time_ms(value: str) -> int:
        parts = re.split(r"[:,.]", value.strip())
        if len(parts) != 4:
            raise ValueError(f"无效字幕时间：{value}")
        hours, minutes, seconds, fraction = (int(part) for part in parts)
        milliseconds = fraction * (10 if len(parts[-1]) == 2 else 1)
        return ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds

    def _read_subtitle_cues(self, path: Path) -> list[StudioCue]:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        cues: list[StudioCue] = []
        if path.suffix.lower() == ".srt":
            blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
            for index, block in enumerate(blocks, 1):
                lines = block.splitlines()
                timing_index = next((i for i, line in enumerate(lines) if "-->" in line), -1)
                if timing_index < 0:
                    continue
                start, end = (part.strip() for part in lines[timing_index].split("-->", 1))
                cue_text = " ".join(line.strip() for line in lines[timing_index + 1 :] if line.strip())
                cues.append(StudioCue(f"import-{index}", self._subtitle_time_ms(start), self._subtitle_time_ms(end), cue_text, original_text=cue_text))
        else:
            for index, line in enumerate(text.splitlines(), 1):
                if not line.startswith("Dialogue:"):
                    continue
                fields = line.split(",", 9)
                if len(fields) < 10:
                    continue
                cue_text = re.sub(r"\{[^}]*\}", "", fields[9]).replace("\\N", " ").strip()
                speaker = fields[4].strip() or "S00"
                cues.append(StudioCue(f"import-{index}", self._subtitle_time_ms(fields[1]), self._subtitle_time_ms(fields[2]), cue_text, speaker_id=speaker, original_text=cue_text))
        return cues

    def _import_subtitle_file(self, path: Path) -> None:
        if not self.project:
            studio_message_box(
                self,
                QMessageBox.Icon.Information,
                "先加载媒体",
                "请先拖入媒体或 .2byteproj，再导入字幕。",
            )
            return
        try:
            cues = self._read_subtitle_cues(path)
            if not cues:
                raise ValueError("没有读取到有效字幕")
            from .studio_commands import ReplaceCuesCommand
            self.undo_stack.push(ReplaceCuesCommand(self.project, cues, f"Import {path.suffix.upper()}", self._changed))
            self.cue_model.set_project(self.project)
            self.timeline.set_project(self.project)
            self._populate_speakers()
            self.select_cue(cues[0].id)
        except (OSError, ValueError) as exc:
            studio_message_box(self, QMessageBox.Icon.Critical, "导入字幕失败", str(exc))

    def open_project(self, path: str | os.PathLike[str]) -> None:
        profile_started = perf_counter()
        profile_mark = profile_started
        profile: dict[str, float] = {}
        try:
            project = load_project(path)
            project, recovered_autosave = self._resolve_project_recovery(Path(path), project)
        except Exception as exc:
            studio_message_box(self, QMessageBox.Icon.Critical, "无法打开项目", str(exc))
            return
        profile["工程反序列化"] = perf_counter() - profile_mark
        profile_mark = perf_counter()
        self.project = project
        self.project_path = Path(path)
        self._cue_lookup = {cue.id: cue for cue in project.cues}
        self._manual_text_baselines = {cue.id: cue.text for cue in project.cues}
        self._refresh_studio_empty_state()
        self._remember_recent_project(self.project_path)
        self.undo_stack.clear()
        self.undo_stack.setClean()
        self._recovered_autosave_pending = recovered_autosave
        self.filename.setText(self.project_path.name)
        self.save_state.setText("已恢复自动保存（尚未保存）" if recovered_autosave else "已保存")
        self.cue_model.set_project(project)
        self.timeline.set_project(project)
        self._populate_speakers()
        studio_state = project.studio_state
        self._set_bilingual_mode(bool(studio_state.get("bilingual_mode", False)))
        self.continuous_review_toggle.blockSignals(True)
        self.continuous_review_toggle.setChecked(bool(studio_state.get("continuous_review", False)))
        self.continuous_review_toggle.blockSignals(False)
        self.follow_playhead_toggle.setChecked(bool(studio_state.get("follow_playhead", True)))
        self._set_timeline_tool(str(studio_state.get("timeline_tool", "selection")))
        layout_state = studio_state.get("layout", {})
        restored_workspace_sizes = False
        if isinstance(layout_state, dict):
            upper_sizes = layout_state.get("upper_sizes")
            workspace_sizes = layout_state.get("workspace_sizes")
            center_sizes = layout_state.get("center_sizes")
            if isinstance(upper_sizes, list) and len(upper_sizes) == 3:
                self.upper_splitter.setSizes([max(0, int(value)) for value in upper_sizes])
            if isinstance(workspace_sizes, list) and len(workspace_sizes) == 2:
                self.workspace_splitter.setSizes([max(0, int(value)) for value in workspace_sizes])
                restored_workspace_sizes = True
            if isinstance(center_sizes, list) and len(center_sizes) == 2:
                self.center_splitter.setSizes([max(0, int(value)) for value in center_sizes])
            try:
                self._last_context_tab = max(
                    0, min(self.context_drawer.count() - 1, int(layout_state.get("context_tab", 0)))
                )
            except (TypeError, ValueError):
                self._last_context_tab = 0
            self.context_drawer.setCurrentIndex(self._last_context_tab)
            if bool(layout_state.get("context_collapsed", False)):
                self._collapse_context_panel()
            else:
                self._show_context_panel()
            self._set_major_panel_visible(
                "cue_list", bool(layout_state.get("cue_list_visible", True))
            )
            self._set_major_panel_visible(
                "editor", bool(layout_state.get("editor_visible", True))
            )
            self._set_major_panel_visible(
                "context",
                bool(
                    layout_state.get(
                        "context_visible",
                        not bool(layout_state.get("context_collapsed", False)),
                    )
                ),
            )
            editor_fields = layout_state.get("editor_fields", {})
            if isinstance(editor_fields, dict):
                for field in self._editor_field_visibility:
                    self._set_editor_field_visible(
                        field,
                        bool(editor_fields.get(field, self._editor_field_visibility[field])),
                    )
        if not restored_workspace_sizes:
            QTimer.singleShot(0, self._apply_default_timeline_height)
        saved_cue_id = str(studio_state.get("last_selected_cue") or "")
        valid_cue_ids = {cue.id for cue in project.cues}
        self.select_cue(
            saved_cue_id
            if saved_cue_id in valid_cue_ids
            else (project.cues[0].id if project.cues else "")
        )
        duration = project.media.duration_ms or max(
            (cue.end_ms for cue in project.cues), default=60_000
        )
        saved_zoom = studio_state.get("zoom")
        if saved_zoom is None:
            visible_duration = min(60_000, max(1000, duration))
        else:
            try:
                zoom = max(1.0, float(saved_zoom))
            except (TypeError, ValueError):
                zoom = 1.0
            # Legacy zoom=1 must not turn a multi-hour project into a
            # 10,000-cue paint operation on every selection.
            visible_duration = min(
                300_000,
                max(1000, round(duration / zoom)),
                max(1000, duration),
            )
        maximum_scroll = max(0, duration - visible_duration)
        self.timeline.set_visible_window(
            min(maximum_scroll, max(0, int(studio_state.get("scroll_ms", 0) or 0))),
            visible_duration,
        )
        playhead_ms = min(
            duration, max(0, int(studio_state.get("playhead_ms", 0) or 0))
        )
        self.timeline.set_playhead(playhead_ms)
        missing_fonts = missing_project_fonts(project)
        if missing_fonts:
            message = "缺失字体: " + "、".join(missing_fonts)
            self.save_state.setText(message)
            self.save_state.setToolTip("压制前请安装字体或在样式中选择已安装字体。")
        self._refresh_cue_list_summary()
        self._refresh_checks()
        profile["界面与时间轴构建"] = perf_counter() - profile_mark
        profile_mark = perf_counter()
        self._initial_preview_timer.start()
        profile["ASS 后台调度"] = perf_counter() - profile_mark
        profile_mark = perf_counter()
        media_exists = Path(project.media.path).is_file()
        self.relink_button.setVisible(not media_exists)
        if media_exists:
            ready_subtitle = str(self._preview_path) if self._preview_path and self._preview_path.is_file() else ""
            self.video.load(project.media.path, ready_subtitle)
            profile["mpv 初始化与媒体解析"] = perf_counter() - profile_mark
            profile_mark = perf_counter()
            if playhead_ms:
                self._restore_playhead(playhead_ms / 1000.0)
            self._generate_waveform(project.media.path)
            profile["波形缓存调度"] = perf_counter() - profile_mark
        else:
            self.save_state.setText(
                "源媒体已移动 · 自动保存已恢复" if recovered_autosave else "源媒体已移动"
            )
            self.save_state.setToolTip("使用链条按钮重新定位源媒体，工程字幕仍可编辑。")
        profile["窗口打开总计"] = perf_counter() - profile_started
        self.last_open_profile = profile

    def _recovery_choice(self, candidate: Path) -> str:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("检测到可恢复的自动保存")
        box.setText("自动保存比上次正式保存更新。")
        box.setInformativeText("请选择恢复自动保存、打开上次正式保存，或忽略并移除此恢复点。")
        restore = box.addButton("恢复自动保存", QMessageBox.ButtonRole.AcceptRole)
        saved = box.addButton("打开上次正式保存", QMessageBox.ButtonRole.ActionRole)
        ignore = box.addButton("忽略恢复点", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(restore)
        apply_secondary_surface_theme(box)
        box.exec()
        clicked = box.clickedButton()
        if clicked is restore:
            return "recover"
        if clicked is ignore:
            return "ignore"
        return "saved" if clicked is saved else "saved"

    def _resolve_project_recovery(
        self, project_path: Path, official: SubtitleProject
    ) -> tuple[SubtitleProject, bool]:
        candidate = recoverable_autosave(project_path)
        if candidate is None:
            return official, False
        choice = self._recovery_choice(candidate)
        if choice == "recover":
            return load_project(candidate), True
        if choice == "ignore":
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass
        return official, False

    def _restore_playhead(self, seconds: float, attempt: int = 0) -> None:
        if not self.video.controller or not self.video.controller.running:
            if attempt < 20:
                QTimer.singleShot(100, lambda: self._restore_playhead(seconds, attempt + 1))
            return
        try:
            self.video.seek(seconds, accurate=True)
        except RuntimeError as exc:
            if attempt < 20:
                QTimer.singleShot(100, lambda: self._restore_playhead(seconds, attempt + 1))
            else:
                self._show_video_error(str(exc))

    def _populate_speakers(self) -> None:
        self.speaker.blockSignals(True)
        self.speaker.clear()
        if self.project:
            values = list(dict.fromkeys(
                [speaker.id for speaker in self.project.speakers]
                + [cue.speaker_id for cue in self.project.cues]
            ))
            for speaker_id in values or ["S00"]:
                self.speaker.addItem(_speaker_name(self.project, speaker_id), speaker_id)
        self.speaker.blockSignals(False)

    def selected_cue_ids(self) -> list[str]:
        if not self.project:
            return []
        rows = self.cue_table.selectionModel().selectedRows()
        selected = [
            str(self.cue_model.data(self.cue_model.index(index.row(), 0), Qt.ItemDataRole.UserRole) or "")
            for index in rows
        ]
        return [item for item in selected if item] or ([self.selected_cue_id] if self.selected_cue_id else [])

    def _open_speaker_manager(self) -> None:
        if not self.project:
            studio_message_box(self, QMessageBox.Icon.Information, "Speaker Manager", "请先打开字幕工程。")
            return
        if not self.project.speakers:
            studio_message_box(self, QMessageBox.Icon.Information, "Speaker Manager", "当前工程没有可管理的说话人。")
            return
        dialog = SpeakerManagerDialog(self)
        dialog.exec()

    def _speaker_structure_changed(self) -> None:
        self._populate_speakers()
        self._changed()
        self._refresh_checks()

    def select_cue(self, cue_id: str) -> None:
        previous_id = self.selected_cue_id
        if previous_id and previous_id != str(cue_id or ""):
            self._commit_manual_term_learning(previous_id)
        self.selected_cue_id = str(cue_id or "")
        self.timeline.set_selected(self.selected_cue_id)
        cursor_position = self.cue_text.textCursor().position()
        editor_had_focus = self.cue_text.hasFocus()
        self._updating_editor = True
        try:
            if not self.project or not self.selected_cue_id:
                self.cue_text.clear()
                return
            cue = self._cue_lookup.get(self.selected_cue_id)
            if cue is None:
                return
            self._manual_text_baselines.setdefault(cue.id, cue.text)
            if self.cue_text.toPlainText() != cue.text:
                self.cue_text.setPlainText(cue.text)
            translations = self.project.generation_metadata.get("translations", {})
            translation = str(translations.get(cue.id, "") or "") if isinstance(translations, dict) else ""
            if self.translation_text.toPlainText() != translation:
                self.translation_text.setPlainText(translation)
            if editor_had_focus:
                cursor = self.cue_text.textCursor()
                cursor.setPosition(min(cursor_position, len(cue.text)))
                self.cue_text.setTextCursor(cursor)
            self.start_ms.setValue(cue.start_ms)
            self.end_ms.setValue(cue.end_ms)
            self.duration_ms.setValue(cue.end_ms - cue.start_ms)
            speaker_index = self.speaker.findData(cue.speaker_id)
            self.speaker.setCurrentIndex(max(0, speaker_index))
            if hasattr(self, "style_preset"):
                style_index = self.style_preset.findData(cue.style_id)
                if style_index >= 0:
                    self.style_preset.blockSignals(True)
                    self.style_preset.setCurrentIndex(style_index)
                    self.style_preset.blockSignals(False)
                    self._load_style_inspector()
                effect_index = self.effect_preset.findData(cue.effect_id)
                if effect_index >= 0:
                    self.effect_preset.blockSignals(True)
                    self.effect_preset.setCurrentIndex(effect_index)
                    self.effect_preset.blockSignals(False)
                    effect = self.project.effects.get(cue.effect_id, {})
                    entry = effect.get("entry", effect) if isinstance(effect, dict) else {}
                    duration = int(entry.get("duration", 180)) if isinstance(entry, dict) else 180
                    self.effect_duration.blockSignals(True)
                    self.effect_duration.setValue(min(2000, max(1, duration)))
                    self.effect_duration.setEnabled(cue.effect_id != "none")
                    self.effect_duration.blockSignals(False)
            if hasattr(self, "property_speaker"):
                self.property_speaker.setText(f"说话人：{_speaker_name(self.project, cue.speaker_id)}")
                self.property_timing.setText(f"字幕：{_format_ms(cue.start_ms)}  /  {_format_ms(cue.end_ms - cue.start_ms)}")
                self.property_style.setText(f"样式：{cue.style_id}  ·  动效：{cue.effect_id}")
            if hasattr(self, "position_overlay"):
                self.position_overlay.set_text(cue.text)
            self._refresh_current_review_context(cue)
        finally:
            self._updating_editor = False
        row = self.cue_model.row_for_cue_id(self.selected_cue_id)
        if row >= 0:
            index = self.cue_model.index(row, 0)
            current_rows = self.cue_table.selectionModel().selectedRows()
            if not current_rows or current_rows[0].row() != row:
                self.cue_table.selectRow(row)
                self.cue_table.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)

    def _changed(self) -> None:
        """Refresh after a structural or multi-cue project mutation."""
        self.save_state.setText("未保存")
        self._cue_lookup = {cue.id: cue for cue in self.project.cues} if self.project else {}
        self.cue_model.refresh()
        self.timeline.reindex_project()
        self._initial_preview_timer.stop()
        self._visual_update_timer.start()
        self._preview_timer.start()
        self._autosave_timer.start()
        self.select_cue(self.selected_cue_id)

    def _cue_changed(
        self,
        cue_id: str,
        *,
        timing: bool = False,
        columns: tuple[int, ...] | None = None,
    ) -> None:
        """Update one cue immediately and coalesce project-wide derived views."""
        self.save_state.setText("未保存")
        self.cue_model.refresh_cue(cue_id, columns)
        self.timeline.invalidate_cue(cue_id, timing=timing)
        self._initial_preview_timer.stop()
        self._visual_update_timer.start()
        self._preview_timer.start()
        self._autosave_timer.start()
        if cue_id == self.selected_cue_id:
            cue = self._cue_lookup.get(cue_id)
            editor_out_of_sync = cue is not None and self.cue_text.toPlainText() != cue.text
            timing_out_of_sync = cue is not None and timing and (
                self.start_ms.value() != cue.start_ms
                or self.end_ms.value() != cue.end_ms
                or self.duration_ms.value() != cue.end_ms - cue.start_ms
            )
            if editor_out_of_sync or timing_out_of_sync:
                self.select_cue(cue_id)

    def _flush_deferred_updates(self) -> None:
        if not self.project:
            return
        if self.cue_model.filter_status == "priority":
            self._refresh_review_risks()
            self.cue_model.refresh()
        self._refresh_cue_list_summary()
        self._refresh_checks()

    def _text_changed(self) -> None:
        if self._updating_editor or not self.project or not self.selected_cue_id:
            return
        value = self.cue_text.toPlainText()
        cue_id = self.selected_cue_id
        cue = self._cue_lookup.get(cue_id)
        if cue is None or value == cue.text:
            return
        self.undo_stack.push(
            SetCueFieldsCommand(
                self.project,
                cue_id,
                {"text": value},
                "Edit subtitle",
                lambda cue_id=cue_id: self._cue_changed(cue_id, columns=(3, 4)),
            )
        )
        self._manual_learning_timer.start()

    def _commit_manual_term_learning(self, cue_id: str | None = None) -> None:
        cue_id = str(cue_id or self.selected_cue_id or "")
        if not self.project or not cue_id:
            return
        cue = self._cue_lookup.get(cue_id)
        if cue is None:
            return
        before = self._manual_text_baselines.get(cue_id, cue.text)
        after = cue.text
        if before == after:
            return
        cue_index = next((index for index, item in enumerate(self.project.cues) if item.id == cue_id), -1)
        nearby = []
        if cue_index >= 0:
            nearby = [
                item.text
                for item in self.project.cues[max(0, cue_index - 1):cue_index + 2]
                if item.text
            ]
        self._learning_store.record_manual_edit(
            before,
            after,
            project=str(self.project_path or self.project.project_id),
            speaker=_speaker_name(self.project, cue.speaker_id),
            context=" / ".join(nearby)[:240],
            origin="user_manual",
        )
        self._manual_text_baselines[cue_id] = after

    def _translation_changed(self) -> None:
        if self._updating_editor or not self.project or not self.selected_cue_id:
            return
        translations = self.project.generation_metadata.get("translations", {})
        current = str(translations.get(self.selected_cue_id, "") or "") if isinstance(translations, dict) else ""
        value = self.translation_text.toPlainText()
        if value == current:
            return
        cue_id = self.selected_cue_id
        self.undo_stack.push(
            SetCueTranslationCommand(
                self.project,
                cue_id,
                value,
                lambda cue_id=cue_id: self._cue_changed(cue_id, columns=()),
            )
        )

    def _speaker_changed(self, _index: int) -> None:
        value = str(self.speaker.currentData() or "")
        if self._updating_editor or not self.project or not self.selected_cue_id or not value:
            return
        cue = self._cue_lookup.get(self.selected_cue_id)
        if cue is None:
            return
        if value != cue.speaker_id:
            self.undo_stack.push(
                SetCueFieldsCommand(
                    self.project,
                    cue.id,
                    {"speaker_id": value},
                    "Change speaker",
                    lambda cue_id=cue.id: self._cue_changed(cue_id, timing=True, columns=(2, 4)),
                )
            )

    def _timing_fields_changed(self) -> None:
        if self._updating_editor or not self.project or not self.selected_cue_id:
            return
        start = self.start_ms.value()
        self._push_timing(self.selected_cue_id, start, start + self.duration_ms.value())

    def _push_timing(self, cue_id: str, start: int, end: int) -> None:
        if end <= start:
            self.select_cue(cue_id)
            return
        cue = self._cue_lookup.get(cue_id)
        if cue is None:
            return
        if (start, end) != (cue.start_ms, cue.end_ms):
            self.undo_stack.push(
                SetCueFieldsCommand(
                    self.project,
                    cue_id,
                    {"start_ms": start, "end_ms": end},
                    "Adjust timing",
                    lambda cue_id=cue_id: self._cue_changed(cue_id, timing=True, columns=(1, 4)),
                )
            )

    def _timeline_timing_changed(self, cue_id: str, start: int, end: int) -> None:
        self._push_timing(cue_id, start, end)

    def _timeline_text_edited(self, cue_id: str, translation: bool, value: str) -> None:
        if not self.project:
            return
        self.select_cue(cue_id)
        if translation:
            translations = self.project.generation_metadata.get("translations", {})
            current = str(translations.get(cue_id, "")) if isinstance(translations, dict) else ""
            if value != current:
                self.undo_stack.push(
                    SetCueTranslationCommand(
                        self.project,
                        cue_id,
                        value,
                        lambda cue_id=cue_id: self._cue_changed(cue_id, columns=()),
                    )
                )
        else:
            cue = self._cue_lookup.get(cue_id)
            if cue is None:
                return
            if value != cue.text:
                self.undo_stack.push(
                    SetCueFieldsCommand(
                        self.project,
                        cue_id,
                        {"text": value},
                        "Edit subtitle",
                        lambda cue_id=cue_id: self._cue_changed(cue_id, columns=(3, 4)),
                    )
                )

    def _nudge(self, delta: int) -> None:
        if not self.project or not self.selected_cue_id:
            return
        cue = cue_by_id(self.project, self.selected_cue_id)
        start = max(0, cue.start_ms + delta)
        self._push_timing(cue.id, start, start + (cue.end_ms - cue.start_ms))

    def _set_timeline_tool(self, mode: str) -> None:
        mode = "razor" if mode == "razor" else "selection"
        self.timeline.set_tool_mode(mode)
        self.selection_tool_button.setChecked(mode == "selection")
        self.razor_tool_button.setChecked(mode == "razor")
        if mode == "razor":
            self._show_teach_hint("razor")

    def _trim_to_playhead(self, edge: str) -> None:
        if not self.project or not self.selected_cue_id:
            return
        cue = cue_by_id(self.project, self.selected_cue_id)
        playhead = self.timeline._snap_time(self.timeline.playhead_ms, cue.id)
        if edge == "start":
            start = max(0, min(playhead, cue.end_ms - MIN_CUE_DURATION_MS))
            self._push_timing(cue.id, start, cue.end_ms)
        else:
            end = max(cue.start_ms + MIN_CUE_DURATION_MS, playhead)
            self._push_timing(cue.id, cue.start_ms, end)

    def _split_at(self, cue_id: str, split_ms: int) -> None:
        if not self.project:
            return
        cue = cue_by_id(self.project, cue_id)
        split_ms = self.timeline._snap_time(split_ms, cue.id)
        split_ms = min(cue.end_ms - MIN_CUE_DURATION_MS, max(cue.start_ms + MIN_CUE_DURATION_MS, split_ms))
        if len(cue.text) < 2 or not (cue.start_ms < split_ms < cue.end_ms):
            return
        ratio = (split_ms - cue.start_ms) / max(1, cue.end_ms - cue.start_ms)
        position = min(len(cue.text) - 1, max(1, round(len(cue.text) * ratio)))
        self.undo_stack.push(
            split_cue_command(
                self.project, cue.id, split_ms, cue.text[:position], cue.text[position:], self._changed
            )
        )

    def _split_current(self) -> None:
        if not self.project or not self.selected_cue_id:
            return
        cue = cue_by_id(self.project, self.selected_cue_id)
        position = max(1, min(len(cue.text) - 1, len(cue.text) // 2))
        if len(cue.text) < 2:
            return
        self.undo_stack.push(
            split_cue_command(
                self.project,
                cue.id,
                (cue.start_ms + cue.end_ms) // 2,
                cue.text[:position],
                cue.text[position:],
                self._changed,
            )
        )

    def _merge_next(self) -> None:
        if not self.project or not self.selected_cue_id:
            return
        index = next((i for i, cue in enumerate(self.project.cues) if cue.id == self.selected_cue_id), -1)
        if index < 0 or index + 1 >= len(self.project.cues):
            return
        self.undo_stack.push(
            merge_cues_command(
                self.project,
                [self.project.cues[index].id, self.project.cues[index + 1].id],
                self._changed,
            )
        )

    def _delete_current(self) -> None:
        if self.project and self.selected_cue_id:
            target_id = self.selected_cue_id
            index = next(
                (i for i, cue in enumerate(self.project.cues) if cue.id == target_id),
                -1,
            )
            remaining = [cue.id for cue in self.project.cues if cue.id != target_id]
            fallback = remaining[min(max(0, index), len(remaining) - 1)] if remaining else ""
            self.selected_cue_id = fallback
            self.undo_stack.push(
                delete_cues_command(self.project, [target_id], self._changed)
            )
            self.select_cue(fallback)

    def save(self) -> None:
        if not self.project:
            return
        self._capture_studio_state()
        if self.project_path is None:
            path, _selected = QFileDialog.getSaveFileName(
                self, "保存 Subtitle Project", "", "2ByteASR Project (*.2byteproj)"
            )
            if not path:
                return
            self.project_path = Path(path)
        self._autosave_timer.stop()
        try:
            if self._autosave_thread and self._autosave_thread.is_alive():
                self._autosave_thread.join()
            self.project_path = save_project(self.project, self.project_path)
            self.undo_stack.setClean()
            self._recovered_autosave_pending = False
            self.save_state.setText("已保存")
        except Exception as exc:
            self._autosave_timer.start()
            studio_message_box(self, QMessageBox.Icon.Critical, "保存失败", str(exc))

    def _autosave(self) -> None:
        if not self.project or (
            self.undo_stack.isClean() and not self._recovered_autosave_pending
        ):
            return
        self._capture_studio_state()
        self._autosave_generation += 1
        if not self._autosave_worker_running:
            self._start_autosave_worker(self._autosave_generation)

    def _start_autosave_worker(self, generation: int) -> None:
        if not self.project:
            return
        project = self.project
        project_path = self.project_path
        snapshot = copy.deepcopy(project)
        self._autosave_worker_running = True

        def work():
            try:
                with self._autosave_write_lock:
                    save_autosave(snapshot, project_path)
            except Exception as exc:
                try:
                    self.autosave_failed_signal.emit(generation, str(exc))
                except RuntimeError:
                    pass
            else:
                try:
                    self.autosave_ready_signal.emit(generation)
                except RuntimeError:
                    pass

        self._autosave_thread = threading.Thread(
            target=work, daemon=True, name="studio-autosave"
        )
        self._autosave_thread.start()

    def _autosave_ready(self, generation: int) -> None:
        self._autosave_worker_running = False
        if generation != self._autosave_generation:
            self._autosave_timer.start()

    def _autosave_failed(self, generation: int, message: str) -> None:
        self._autosave_worker_running = False
        if generation != self._autosave_generation:
            self._autosave_timer.start()
        elif self.project:
            self.save_state.setToolTip(f"自动保存失败: {message}")

    def flush_autosave(self) -> Path | None:
        """Synchronously preserve the latest dirty state during normal shutdown."""
        if not self.project or (self.undo_stack.isClean() and not self._recovered_autosave_pending):
            return None
        self._capture_studio_state()
        snapshot = copy.deepcopy(self.project)
        with self._autosave_write_lock:
            return save_autosave(snapshot, self.project_path)

    def _capture_studio_state(self) -> None:
        if not self.project:
            return
        duration = self.project.media.duration_ms or max(
            (cue.end_ms for cue in self.project.cues), default=1
        )
        visible = max(1, self.timeline.visible_duration_ms)
        self.project.studio_state.update(
            {
                "last_selected_cue": self.selected_cue_id,
                "playhead_ms": self.timeline.playhead_ms,
                "zoom": max(1.0, duration / visible),
                "scroll_ms": self.timeline.visible_start_ms,
                "bilingual_mode": self.bilingual_button.isChecked(),
                "follow_playhead": self.follow_playhead_toggle.isChecked(),
                "timeline_tool": self.timeline.tool_mode,
                "layout": {
                    "upper_sizes": self.upper_splitter.sizes(),
                    "workspace_sizes": self.workspace_splitter.sizes(),
                    "center_sizes": self.center_splitter.sizes(),
                    "context_collapsed": not self.context_panel.isVisible(),
                    "context_tab": self._last_context_tab,
                    "cue_list_visible": self.cue_list_panel.isVisible(),
                    "editor_visible": self.cue_editor.isVisible(),
                    "context_visible": self.context_panel.isVisible(),
                    "editor_fields": dict(self._editor_field_visibility),
                },
            }
        )

    def _preview_target(self, project: SubtitleProject, project_path: Path | None) -> Path:
        archive_preview = project_path.parent / "preview" if project_path else None
        directory = archive_preview if archive_preview and archive_preview.parent.joinpath("autosave").is_dir() else studio_data_root() / "preview"
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"{project.project_id}.ass"

    @staticmethod
    def _write_ass_content(target: Path, content: str) -> None:
        descriptor, temporary = tempfile.mkstemp(
            prefix=".preview.", suffix=".tmp", dir=str(target.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass

    def _refresh_ass_preview(self) -> None:
        if not self.project:
            return
        self._ass_generation += 1
        if not self._ass_worker_running:
            self._start_ass_worker(self._ass_generation)

    def _start_ass_worker(self, generation: int) -> None:
        if not self.project:
            return
        project = self.project
        project_path = self.project_path
        self._ass_worker_running = True

        def work():
            try:
                snapshot = copy.deepcopy(project)
                target = self._preview_target(snapshot, project_path)
                content = compile_ass(snapshot)
                self._write_ass_content(target, content)
            except Exception as exc:
                try:
                    self.ass_failed_signal.emit(generation, str(exc))
                except RuntimeError:
                    pass
            else:
                try:
                    self.ass_ready_signal.emit(generation, str(target))
                except RuntimeError:
                    pass

        threading.Thread(target=work, daemon=True, name="studio-ass-preview").start()

    def _ass_ready(self, generation: int, path: str) -> None:
        self._ass_worker_running = False
        if generation != self._ass_generation:
            self._preview_timer.start()
            return
        self._preview_path = Path(path)
        self.video.reload_subtitle(path)

    def _ass_failed(self, generation: int, message: str) -> None:
        self._ass_worker_running = False
        if generation != self._ass_generation:
            self._preview_timer.start()
        else:
            self.save_state.setText(f"预览更新失败: {message}")

    def export_subtitles(self) -> None:
        if not self.project:
            return
        base = self.project_path.with_suffix("") if self.project_path else Path(self.project.media.path).with_suffix("")
        ass_path, _selected = QFileDialog.getSaveFileName(
            self, "导出 ASS", str(base) + ".ass", "ASS Subtitle (*.ass)"
        )
        if not ass_path:
            return
        target = Path(ass_path)
        target.write_text(compile_ass(self.project), encoding="utf-8-sig", newline="\n")
        target.with_suffix(".txt").write_text(compile_txt(self.project), encoding="utf-8", newline="\n")

    def _generate_waveform(self, media_path: str) -> None:
        root = Path(__file__).resolve().parents[1]
        ffmpeg = root / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"
        self._waveform_generation += 1
        generation = self._waveform_generation

        def work():
            try:
                cache_dir = generate_waveform_cache(media_path, ffmpeg)
                cache = WaveformCache(cache_dir)
                self.waveform_ready_signal.emit(generation, cache)
            except Exception as exc:
                self.waveform_failed_signal.emit(generation, str(exc))

        threading.Thread(target=work, daemon=True, name="studio-waveform").start()

    def _waveform_ready(self, generation: int, cache: WaveformCache) -> None:
        if generation == self._waveform_generation:
            self.timeline.set_cache(cache)

    def _waveform_failed(self, generation: int, message: str) -> None:
        if generation == self._waveform_generation:
            self.save_state.setText("波形不可用")
            self.timeline.setToolTip(message)

    def _toggle_drawer(self, index: int) -> None:
        self._last_context_tab = max(0, min(self.context_drawer.count() - 1, int(index)))
        self.context_drawer.setCurrentIndex(self._last_context_tab)
        self._show_context_panel()

    def _remember_context_tab(self, index: int) -> None:
        if index >= 0:
            self._last_context_tab = int(index)

    def _show_context_panel(self) -> None:
        self.context_panel.show()
        self.context_drawer.setCurrentIndex(self._last_context_tab)
        self.context_expand_button.setChecked(True)
        if hasattr(self, "workspace_actions"):
            self.workspace_actions["context"].blockSignals(True)
            self.workspace_actions["context"].setChecked(True)
            self.workspace_actions["context"].blockSignals(False)
        sizes = self.upper_splitter.sizes()
        if len(sizes) == 3 and sizes[2] < 370:
            total = max(1110, sum(sizes))
            left = max(380, sizes[0])
            context = min(430, max(380, round(total * 0.22)))
            self.upper_splitter.setSizes([left, max(420, total - left - context), context])

    def _collapse_context_panel(self) -> None:
        self._last_context_tab = self.context_drawer.currentIndex()
        self.context_panel.hide()
        self.context_expand_button.setChecked(False)
        if hasattr(self, "workspace_actions"):
            self.workspace_actions["context"].blockSignals(True)
            self.workspace_actions["context"].setChecked(False)
            self.workspace_actions["context"].blockSignals(False)

    def _toggle_context_panel(self, checked: bool | None = None) -> None:
        show = bool(checked) if checked is not None else not self.context_panel.isVisible()
        self._show_context_panel() if show else self._collapse_context_panel()

    def _set_major_panel_visible(self, panel: str, visible: bool) -> None:
        visible = bool(visible)
        if panel == "cue_list":
            self.cue_list_panel.setVisible(visible)
        elif panel == "editor":
            self.cue_editor.setVisible(visible)
        elif panel == "context":
            self._show_context_panel() if visible else self._collapse_context_panel()
        action = self.workspace_actions.get(panel)
        if action is not None and action.isChecked() != visible:
            action.blockSignals(True)
            action.setChecked(visible)
            action.blockSignals(False)

    def _set_editor_field_visible(self, field: str, visible: bool) -> None:
        if field not in self._editor_field_visibility:
            return
        self._editor_field_visibility[field] = bool(visible)
        for widget in self.editor_field_widgets.get(field, ()):
            widget.setVisible(bool(visible))
        self._editor_compact_visibility = None
        self._update_editor_compactness()
        action = self.editor_field_actions.get(field)
        if action is not None and action.isChecked() != bool(visible):
            action.blockSignals(True)
            action.setChecked(bool(visible))
            action.blockSignals(False)

    def _apply_default_timeline_height(self) -> None:
        if not self.project:
            return
        subtitle_tracks = len(self.timeline.speaker_ids())
        translations = self.project.generation_metadata.get("translations", {})
        if self.timeline.bilingual and isinstance(translations, dict) and translations:
            subtitle_tracks += 1
        if subtitle_tracks <= 2:
            target = 245
        elif subtitle_tracks <= 5:
            target = 325
        else:
            target = 390
        sizes = self.workspace_splitter.sizes()
        total = sum(sizes) or max(500, self.workspace_splitter.height())
        target = min(target, max(210, total - 240))
        self.workspace_splitter.setSizes([max(240, total - target), target])

    def _toggle_cue_list(self) -> None:
        self._set_major_panel_visible("cue_list", not self.cue_list_panel.isVisible())

    def _set_cue_filter(self, status: str) -> None:
        if status == "priority" and self.project:
            self._refresh_review_risks()
            self._show_teach_hint("priority_review")
        self.cue_model.set_filter(status)
        self._refresh_cue_list_summary()
        cue = self._cue_lookup.get(self.selected_cue_id)
        if cue is not None:
            self._refresh_current_review_context(cue)

    def _show_filter_menu(self) -> None:
        menu = create_studio_menu(self)
        for key, caption in (("all", "全部"), ("priority", "优先审核"), ("pending", "待确认"), ("issue", "有问题"), ("done", "已完成")):
            action = menu.addAction(caption)
            action.setCheckable(True)
            action.setChecked(self.cue_model.filter_status == key)
            action.triggered.connect(lambda _checked=False, value=key: self._activate_filter(value))
        menu.exec(self.cue_search.mapToGlobal(QPoint(0, self.cue_search.height())))

    def _activate_filter(self, status: str) -> None:
        self.cue_filter_buttons[status].setChecked(True)
        self._set_cue_filter(status)

    def _refresh_cue_list_summary(self) -> None:
        total = len(self.project.cues) if self.project else 0
        self.jump_spin.setRange(1, max(1, total))
        self.cue_total_label.setText(f"/ {total}")
        if not self.project:
            return
        counts = {"all": total, "priority": 0, "pending": 0, "issue": 0, "done": 0}
        for cue in self.project.cues:
            status = _cue_status(self.project, cue)
            counts[status] += 1
            if not _cue_explicitly_confirmed(self.project, cue) and _cue_review_level(self.project, cue) != "confident":
                counts["priority"] += 1
        captions = {"all": "全部", "priority": "优先", "pending": "待确认", "issue": "有问题", "done": "已完成"}
        for key, button in self.cue_filter_buttons.items():
            if key == "priority" and "review_risks" not in self.project.studio_state:
                button.setText("优先 --")
            else:
                button.setText(f"{captions[key]} {counts[key]}")
        empty_priority = self.cue_model.filter_status == "priority" and self.cue_model.rowCount() == 0
        self.cue_table.setVisible(not empty_priority)
        self.cue_empty_state.setVisible(empty_priority)

    def _jump_to_row(self) -> None:
        if not self.project or not self.project.cues:
            return
        row = min(len(self.project.cues), max(1, self.jump_spin.value())) - 1
        cue = self.project.cues[row]
        self.select_cue(cue.id)
        self._seek(cue.start_ms / 1000.0)

    def _step_cue(self, delta: int) -> None:
        if not self.project or not self.project.cues:
            return
        index = next((i for i, cue in enumerate(self.project.cues) if cue.id == self.selected_cue_id), 0)
        cue = self.project.cues[min(len(self.project.cues) - 1, max(0, index + delta))]
        self.select_cue(cue.id)
        self._seek(cue.start_ms / 1000.0)

    def _refresh_review_risks(self) -> None:
        if self.project:
            store_review_risks(self.project)

    def _set_continuous_review(self, enabled: bool) -> None:
        if not self.project:
            return
        self.project.studio_state["continuous_review"] = bool(enabled)
        if enabled:
            self._activate_filter("priority")
            if self.cue_model.rowCount():
                self.select_cue(self.cue_model.cue_at(0).id)
                self._play_review_context()

    def _play_review_context(self) -> None:
        if not self.project or not self.selected_cue_id or not self.video.controller:
            return
        cue = self._cue_lookup.get(self.selected_cue_id)
        if cue is None:
            return
        start = max(0, cue.start_ms - 250)
        duration = cue.end_ms - start + 300
        try:
            self.video.seek(start / 1000.0, accurate=True)
            self.video.set_paused(False)
            self._sync_play_button(False)
        except RuntimeError as exc:
            self._show_video_error(str(exc))
            return
        generation = getattr(self, "_review_play_generation", 0) + 1
        self._review_play_generation = generation
        QTimer.singleShot(duration, lambda token=generation: self._pause_review_context(token))

    def _pause_review_context(self, generation: int) -> None:
        if generation != getattr(self, "_review_play_generation", 0) or not self.video.controller:
            return
        try:
            self.video.set_paused(True)
            self._sync_play_button(True)
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _confirm_current_review(self, play_next: bool = False) -> None:
        if not self.project or not self.selected_cue_id:
            return
        statuses = self.project.studio_state.setdefault("cue_statuses", {})
        confirmations = self.project.studio_state.setdefault("review_confirmations", {})
        if not isinstance(statuses, dict) or not isinstance(confirmations, dict):
            return
        statuses[self.selected_cue_id] = "done"
        confirmations[self.selected_cue_id] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.save_state.setText("未保存")
        self._autosave_timer.start()
        self.cue_model.refresh()
        self._refresh_cue_list_summary()
        if self.cue_model.filter_status == "priority" and self.cue_model.rowCount():
            next_cue = self.cue_model.cue_at(0)
            self.select_cue(next_cue.id)
            if play_next or self.continuous_review_toggle.isChecked():
                self._play_review_context()

    def _focus_review_editor(self) -> None:
        if self.selected_cue_id:
            self.cue_text.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.cue_text.selectAll()

    def _skip_current_review(self) -> None:
        if not self.project or not self.selected_cue_id:
            return
        if self.cue_model.filter_status != "priority":
            self._activate_filter("priority")
        rows = self.cue_model.rowCount()
        if rows <= 1:
            return
        current = self.cue_model.row_for_cue_id(self.selected_cue_id)
        next_row = (max(0, current) + 1) % rows
        self.select_cue(self.cue_model.cue_at(next_row).id)
        if self.continuous_review_toggle.isChecked():
            self._play_review_context()

    def _refresh_current_review_context(self, cue: StudioCue) -> None:
        if not hasattr(self, "review_risk_label") or not self.project:
            return
        risks = self.project.studio_state.get("review_risks", {})
        row = risks.get(cue.id, {}) if isinstance(risks, dict) else {}
        reasons = row.get("reasons", []) if isinstance(row, dict) else []
        score = _cue_review_score(self.project, cue)
        level = {"high": "高风险", "suggested": "建议检查", "confident": "高置信度"}.get(
            _cue_review_level(self.project, cue), "待检查"
        )
        self.review_risk_label.setText(
            f"{level} · {score} 分\n" + ("；".join(str(reason) for reason in reasons) if reasons else "未发现明确风险原因")
        )
        ordered = sorted(self.project.cues, key=lambda item: (item.start_ms, item.end_ms, item.id))
        try:
            index = ordered.index(cue)
        except ValueError:
            index = -1
        context = []
        if index > 0:
            context.append("上一条：" + ordered[index - 1].text)
        if 0 <= index < len(ordered) - 1:
            context.append("下一条：" + ordered[index + 1].text)
        self.review_context_label.setText("\n".join(context) if context else "上下文：无相邻字幕")
        evidence_lines = []
        for reference in cue.evidence_refs:
            evidence = self.project.asr_evidence.get(reference, {})
            if not isinstance(evidence, dict):
                continue
            texts = [str(value) for key, value in evidence.items() if str(key).lower() == "text" or str(key).lower().endswith("_text")]
            if texts:
                evidence_lines.append(f"{reference}：" + " / ".join(dict.fromkeys(texts)))
        self.review_evidence_label.setText(
            "辅助证据：\n" + "\n".join(evidence_lines[:4]) if evidence_lines else "辅助证据：无独立证据"
        )

    def _show_cue_more_menu(self) -> None:
        menu = create_studio_menu(self)
        cue_settings = menu.addAction(_icon("fa5s.sliders-h"), "显示当前 Cue 设置")
        cue_settings.triggered.connect(self._show_current_cue_settings)
        menu.addSeparator()
        menu.addAction(_icon("fa5s.cut"), "拆分", self._split_current)
        menu.addAction(_icon("fa5s.link"), "与下一条合并", self._merge_next)
        menu.addSeparator()
        for caption, delta in (("提前 100 ms", -100), ("提前 50 ms", -50), ("延后 50 ms", 50), ("延后 100 ms", 100)):
            menu.addAction(caption, lambda amount=delta: self._nudge(amount))
        menu.addSeparator()
        menu.addAction(_icon("fa5s.trash-alt"), "删除", self._delete_current)
        menu.addSeparator()
        menu.addAction(_icon("fa5s.info-circle"), "媒体信息", self._show_media_info)
        menu.exec(QCursor.pos())

    def _show_current_cue_settings(self) -> None:
        self.editor_metadata.show()
        for field in ("speaker", "start", "duration"):
            self._set_editor_field_visible(field, True)
        self._editor_compact_visibility = None
        self._update_editor_compactness()

    def _show_media_info(self) -> None:
        if not self.project:
            return
        media = self.project.media
        path = Path(media.path)
        details = [
            f"文件：{path.name}",
            f"路径：{path}",
            f"时长：{_format_ms(media.duration_ms)}",
        ]
        if media.fingerprint:
            details.append(f"媒体指纹：{media.fingerprint}")
        studio_message_box(self, QMessageBox.Icon.Information, "媒体信息", "\n".join(details))

    def _show_timeline_menu(self, cue_id: str, global_pos: QPoint) -> None:
        if cue_id:
            self.select_cue(cue_id)
        menu = create_studio_menu(self)
        menu.addAction(_icon("fa5s.cut"), "拆分当前字幕", self._split_current)
        menu.addAction(_icon("fa5s.link"), "与下一条合并", self._merge_next)
        menu.addAction(_icon("fa5s.trash-alt"), "删除当前字幕", self._delete_current)
        menu.exec(global_pos)

    def _set_bilingual_mode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self.mono_button.setChecked(not enabled)
        self.bilingual_button.setChecked(enabled)
        self.translation_text.setVisible(enabled)
        self.cue_editor.setMinimumHeight(174 if enabled else 116)
        self.timeline.set_bilingual(enabled)
        self.mono_display_action.blockSignals(True)
        self.bilingual_display_action.blockSignals(True)
        self.mono_display_action.setChecked(not enabled)
        self.bilingual_display_action.setChecked(enabled)
        self.mono_display_action.blockSignals(False)
        self.bilingual_display_action.blockSignals(False)
        if self.project:
            self.project.studio_state["bilingual_mode"] = enabled

    def _refresh_checks(self) -> None:
        if not self.project:
            return
        overlaps = sum(1 for left, right in zip(self.project.cues, self.project.cues[1:]) if right.start_ms < left.end_ms)
        unnamed = sum(1 for speaker in self.project.speakers if not speaker.name or speaker.name == speaker.id)
        missing = missing_project_fonts(self.project)
        self.check_glossary.setText(f"术语: {len(self.project.glossary_ids)} 个词库已关联")
        self.check_speakers.setText(f"说话人一致性：{len(self.timeline.speaker_ids())} 轨，{unnamed} 个未命名")
        self.check_timing.setText(f"时间轴异常: {overlaps} 处重叠")
        self.check_fonts.setText("字体: " + ("缺失 " + "、".join(missing) if missing else "全部可用"))

    def _ignore_ai_preview(self) -> None:
        self._pending_suggestion = None
        self.ai_preview.clear()

    def _zoom_timeline(self, factor: float) -> None:
        if not self.project:
            return
        duration = self.project.media.duration_ms or max((cue.end_ms for cue in self.project.cues), default=60_000)
        visible = min(duration, max(1000, round(self.timeline.visible_duration_ms * factor)))
        center = self.timeline.visible_start_ms + self.timeline.visible_duration_ms // 2
        self.timeline.set_visible_window(center - visible // 2, visible)

    def _fit_timeline(self) -> None:
        if not self.project:
            return
        duration = self.project.media.duration_ms or max((cue.end_ms for cue in self.project.cues), default=60_000)
        self.timeline.set_visible_window(0, duration)

    def timeline_update(self) -> None:
        self.timeline.update()

    def _table_activated(self, index: QModelIndex) -> None:
        cue_id = self.cue_model.data(self.cue_model.index(index.row(), 0), Qt.ItemDataRole.UserRole)
        if cue_id:
            self.select_cue(cue_id)
            cue = cue_by_id(self.project, cue_id)
            self._seek(cue.start_ms / 1000.0)

    def _position_changed(self, seconds: float) -> None:
        milliseconds = round(seconds * 1000)
        self.position_label.setText(_format_ms(milliseconds))
        self.timeline.set_playhead(milliseconds)
        if self.follow_playhead_toggle.isChecked() and not self._editing_has_focus():
            self.timeline.reveal_playhead(milliseconds)
        duration = self.project.media.duration_ms if self.project else 0
        if duration and not self.position_slider.isSliderDown():
            self.position_slider.setValue(round(milliseconds * 1000 / duration))
        if self.project and self.follow_playhead_toggle.isChecked() and not self._editing_has_focus():
            candidates = [cue for cue in self.project.cues if cue.start_ms <= milliseconds < cue.end_ms]
            active = None
            current = next((cue for cue in candidates if cue.id == self.selected_cue_id), None)
            if current:
                active = current
            elif self.selected_cue_id:
                previous = next((cue for cue in self.project.cues if cue.id == self.selected_cue_id), None)
                if previous:
                    active = next((cue for cue in candidates if cue.speaker_id == previous.speaker_id), None)
            if active is None and candidates:
                active = min(candidates, key=lambda cue: (abs(cue.start_ms - milliseconds), cue.end_ms - cue.start_ms))
            if active and active.id != self.selected_cue_id:
                self.select_cue(active.id)

    def _slider_seek(self, value: int) -> None:
        if self.project and self.project.media.duration_ms:
            self._seek(value * self.project.media.duration_ms / 1_000_000)

    def _seek(self, seconds: float) -> None:
        if self.video.controller:
            try:
                self.video.seek(seconds, accurate=True)
            except RuntimeError as exc:
                self._show_video_error(str(exc))

    def _toggle_playback(self) -> None:
        if not self.video.controller:
            return
        try:
            if self.video.at_eof:
                self.video.seek(0.0, accurate=True)
                self.video.set_paused(False)
                self._sync_play_button(False)
                return
            paused = bool(self.video.controller.get_property("pause", True))
            self.video.set_paused(not paused)
            self._sync_play_button(not paused)
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _frame_step(self, backwards: bool) -> None:
        if self.video.controller:
            self.video.controller.frame_step(backwards)
            self._sync_play_button(True)

    def _sync_play_button(self, paused: bool) -> None:
        self.play_button.setIcon(_icon("fa5s.play" if paused else "fa5s.pause"))
        if paused and float(getattr(self, "_shuttle_speed", 1.0) or 1.0) != 1.0:
            self._set_speed(1.0)

    def _jump(self, seconds: float) -> None:
        if not self.video.controller:
            return
        try:
            current = float(self.video.controller.get_property("time-pos", 0.0) or 0.0)
            self.video.seek(max(0.0, current + seconds), accurate=True)
        except (RuntimeError, TypeError, ValueError) as exc:
            self._show_video_error(str(exc))

    def _toggle_fullscreen(self) -> None:
        window = self.window()
        if window.isFullScreen():
            window.showNormal()
        else:
            window.showFullScreen()

    def _set_volume(self, value: int) -> None:
        if self.video.controller:
            self.video.controller.set_volume(value)

    def _set_speed(self, value: float) -> None:
        self._shuttle_speed = float(value)
        if hasattr(self, "speed_box"):
            index = self.speed_box.findData(float(value))
            if index >= 0 and index != self.speed_box.currentIndex():
                self.speed_box.blockSignals(True)
                self.speed_box.setCurrentIndex(index)
                self.speed_box.blockSignals(False)
        if self.video.controller:
            self.video.set_speed(value)

    def _shuttle(self, direction: int) -> None:
        if not self.video.controller:
            return
        reverse_timer = getattr(self, "_reverse_timer", None)
        if reverse_timer is None:
            reverse_timer = QTimer(self)
            reverse_timer.setInterval(42)
            reverse_timer.timeout.connect(lambda: self._frame_step(True))
            self._reverse_timer = reverse_timer
        reverse_timer.stop()
        try:
            if direction < 0:
                self.video.set_paused(True)
                self._sync_play_button(True)
                reverse_timer.start()
            elif direction == 0:
                self.video.set_paused(True)
                self._set_speed(1.0)
                self._sync_play_button(True)
                self._shuttle_speed = 0.0
            else:
                current = float(getattr(self, "_shuttle_speed", 0.0) or 0.0)
                speed = 1.0 if current not in (1.0, 2.0, 4.0) else current * 2.0
                self._set_speed(min(8.0, speed))
                self.video.set_paused(False)
                self._sync_play_button(False)
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _show_video_error(self, message: str) -> None:
        self.save_state.setText("视频预览不可用")
        self.video.setToolTip(message)

    def _request_ai_suggestion(self) -> None:
        if not self.project or not self.selected_cue_id:
            return
        cue_id = self.selected_cue_id
        instruction = self.ai_prompt.toPlainText().strip() or "复核并修正当前字幕"
        self.ai_generate.setEnabled(False)
        self.ai_preview.setPlainText("正在生成建议...")

        def work():
            try:
                suggestion = request_studio_suggestion(
                    self.project, cue_id, instruction, self.runtime_settings
                )
                self.ai_ready_signal.emit(suggestion)
            except Exception as exc:
                self.ai_failed_signal.emit(str(exc))

        threading.Thread(target=work, daemon=True, name="studio-ai").start()

    def _ai_ready(self, suggestion: StudioSuggestion) -> None:
        self.ai_generate.setEnabled(True)
        self._pending_suggestion = suggestion
        rationale = f"\n\n依据: {suggestion.rationale}" if suggestion.rationale else ""
        self.ai_preview.setPlainText(
            f"修改前:\n{suggestion.before_text}\n\n修改后:\n{suggestion.after_text}{rationale}"
        )

    def _ai_failed(self, message: str) -> None:
        self.ai_generate.setEnabled(True)
        self._pending_suggestion = None
        self.ai_preview.setPlainText(message)

    def _apply_ai_preview(self) -> None:
        suggestion = self._pending_suggestion
        if not self.project or not suggestion or suggestion.cue_id != self.selected_cue_id:
            return
        cue_changes = {"text": suggestion.after_text}
        effects = dict(self.project.effects)
        if suggestion.effect:
            effect_id = f"ai-{suggestion.cue_id}"
            effects[effect_id] = suggestion.effect
            cue_changes["effect_id"] = effect_id
        self.undo_stack.push(
            SetCuePresentationCommand(
                self.project,
                suggestion.cue_id,
                cue_changes=cue_changes,
                effects=effects,
                text="AI Apply",
                changed=self._changed,
            )
        )
        self._pending_suggestion = None

    def _refresh_style_presets(self, selected_id: str = "") -> None:
        current = selected_id or str(self.style_preset.currentData() or "") if hasattr(self, "style_preset") else selected_id
        if not hasattr(self, "style_preset"):
            return
        self.style_preset.clear()
        for style_id, style in StylePresetStore().all().items():
            self.style_preset.addItem(style.name, style_id)
        index = self.style_preset.findData(current)
        if index >= 0:
            self.style_preset.setCurrentIndex(index)

    def _preset_name(self, title: str, initial: str) -> str:
        value, accepted = QInputDialog.getText(self, title, "预设名称", text=initial)
        return value.strip() if accepted else ""

    def _clone_selected_preset(self, title: str, suffix: str) -> None:
        source = StylePresetStore().all().get(str(self.style_preset.currentData() or "default"))
        if not source:
            return
        name = self._preset_name(title, source.name + suffix)
        if not name:
            return
        style = copy.deepcopy(source)
        style.id = "user-" + uuid.uuid4().hex[:12]
        style.name = name
        StylePresetStore().upsert(style)
        self._refresh_style_presets(style.id)

    def _new_style_preset(self) -> None:
        self._clone_selected_preset("新建样式预设", " 新预设")

    def _duplicate_style_preset(self) -> None:
        self._clone_selected_preset("复制样式预设", " 副本")

    def _rename_style_preset(self) -> None:
        style_id = str(self.style_preset.currentData() or "")
        if style_id in BUILTIN_PRESETS:
            self.save_state.setText("内置样式不能重命名")
            return
        style = StylePresetStore().load_user().get(style_id)
        if not style:
            return
        name = self._preset_name("重命名样式预设", style.name)
        if name:
            style.name = name
            StylePresetStore().upsert(style)
            self._refresh_style_presets(style.id)

    def _delete_style_preset(self) -> None:
        style_id = str(self.style_preset.currentData() or "")
        if style_id in BUILTIN_PRESETS:
            self.save_state.setText("内置样式不能删除")
            return
        StylePresetStore().delete(style_id)
        self._refresh_style_presets("default")

    def _selected_style_source(self):
        style_id = str(self.style_preset.currentData() or "default")
        if self.project:
            project_style = next((item for item in self.project.styles if item.id == style_id), None)
            if project_style is not None:
                return copy.deepcopy(project_style)
        source = StylePresetStore().all().get(style_id)
        return copy.deepcopy(source) if source is not None else None

    def _load_style_inspector(self, _index: int = -1) -> None:
        if not hasattr(self, "style_font"):
            return
        style = self._selected_style_source()
        if style is None:
            return
        self._updating_style_ui = True
        try:
            # Keep the project font visible even when it is not installed on
            # this machine. setCurrentText() with NoInsert can silently leave
            # the first system font selected instead.
            self.style_font.setEditText(style.font_family)
            self.style_font_size.setValue(style.font_size)
            self.style_spacing.setValue(style.spacing)
            self.style_bold.setChecked(style.bold)
            self.style_italic.setChecked(style.italic)
            self.style_underline.setChecked(style.underline)
            self.style_alignment.setCurrentIndex(
                max(0, self.style_alignment.findData(style.alignment))
            )
            self._sync_style_anchor()
            play_res_x = max(1, int(self.project.render_settings.get("play_res_x", 1920))) if self.project else 1920
            play_res_y = max(1, int(self.project.render_settings.get("play_res_y", 1080))) if self.project else 1080
            horizontal = (style.margin_l, play_res_x // 2, play_res_x - style.margin_r)
            vertical = (play_res_y - style.margin_v, play_res_y // 2, style.margin_v)
            column = (style.alignment - 1) % 3
            row = (style.alignment - 1) // 3
            self.style_position_x.setValue(
                horizontal[column] if style.position_x is None else style.position_x
            )
            self.style_position_y.setValue(
                vertical[row] if style.position_y is None else style.position_y
            )
            if hasattr(self, "position_overlay"):
                self.position_overlay.set_video_position(
                    self.style_position_x.value(),
                    self.style_position_y.value(),
                    play_res_x,
                    play_res_y,
                )
            self.style_margin_l.setValue(style.margin_l)
            self.style_margin_r.setValue(style.margin_r)
            self.style_margin_v.setValue(style.margin_v)
            self.style_fill_color.setText(style.primary_color)
            self.style_outline_color.setText(style.outline_color)
            self.style_outline_width.setValue(style.outline_width)
            self.style_shadow.setValue(style.shadow)
            self.style_background.setChecked(style.border_style == 3)
            self.style_back_color.setText(style.back_color)
        finally:
            self._updating_style_ui = False

    def _style_from_controls(self, source):
        style = copy.deepcopy(source)
        style.font_family = self.style_font.currentText().strip() or style.font_family
        style.font_size = self.style_font_size.value()
        style.spacing = self.style_spacing.value()
        style.bold = self.style_bold.isChecked()
        style.italic = self.style_italic.isChecked()
        style.underline = self.style_underline.isChecked()
        style.alignment = int(self.style_alignment.currentData() or 2)
        style.position_x = self.style_position_x.value()
        style.position_y = self.style_position_y.value()
        style.margin_l = self.style_margin_l.value()
        style.margin_r = self.style_margin_r.value()
        style.margin_v = self.style_margin_v.value()
        for attribute, control in (
            ("primary_color", self.style_fill_color),
            ("outline_color", self.style_outline_color),
            ("back_color", self.style_back_color),
        ):
            value = control.text().strip()
            if QColor(value).isValid():
                setattr(style, attribute, value.upper())
        style.outline_width = self.style_outline_width.value()
        style.shadow = self.style_shadow.value()
        style.border_style = 3 if self.style_background.isChecked() else 1
        style.validate()
        return style

    def _toggle_position_edit(self, enabled: bool) -> None:
        if not hasattr(self, "position_overlay"):
            return
        if enabled and not self.project:
            self.position_edit_button.setChecked(False)
            return
        self.position_overlay.setGeometry(self.video.rect())
        self.position_overlay.setVisible(bool(enabled))
        if enabled:
            self.position_overlay.raise_()

    def _position_overlay_moved(self, x: int, y: int) -> None:
        if not hasattr(self, "style_position_x"):
            return
        self._updating_style_ui = True
        try:
            self.style_position_x.setValue(x)
            self.style_position_y.setValue(y)
        finally:
            self._updating_style_ui = False

    def _position_overlay_committed(self, x: int, y: int) -> None:
        self._position_overlay_moved(x, y)
        self._apply_style()

    def _style_control_changed(self, *_args) -> None:
        if self._updating_style_ui or not self.project or not self.selected_cue_id:
            return
        self._apply_style()

    def _style_target_ids(self) -> list[str]:
        if not self.project or not self.selected_cue_id:
            return []
        scope = str(self.style_scope.currentData() or "current")
        if scope == "all":
            return [cue.id for cue in self.project.cues]
        current = cue_by_id(self.project, self.selected_cue_id)
        if scope == "speaker":
            return [cue.id for cue in self.project.cues if cue.speaker_id == current.speaker_id]
        if scope == "selected":
            rows = self.cue_table.selectionModel().selectedRows()
            selected = [
                str(self.cue_model.data(self.cue_model.index(index.row(), 0), Qt.ItemDataRole.UserRole))
                for index in rows
            ]
            return selected or [self.selected_cue_id]
        return [self.selected_cue_id]

    def _apply_style(self) -> None:
        if not self.project:
            return
        cue_ids = self._style_target_ids()
        if not cue_ids:
            return
        preset_id = str(self.style_preset.currentData() or "default")
        preset = self._selected_style_source()
        if not preset:
            return
        if hasattr(self, "style_font"):
            preset = self._style_from_controls(preset)
        styles = [item for item in self.project.styles if item.id != preset_id] + [preset]
        effect = str(self.effect_preset.currentData() or "none")
        effects = dict(self.project.effects)
        if effect != "none":
            effect_payload = copy.deepcopy(effects.get(effect, {"type": effect}))
            if "entry" in effect_payload:
                effect_payload["entry"]["duration"] = self.effect_duration.value()
                if effect == "fade" and effect_payload.get("exit", {}).get("type") == "fade":
                    effect_payload["exit"]["duration"] = self.effect_duration.value()
            else:
                effect_payload["duration"] = self.effect_duration.value()
            effects[effect] = validate_effect(effect_payload)
        if all(
            cue_by_id(self.project, cue_id).style_id == preset_id
            and cue_by_id(self.project, cue_id).effect_id == effect
            for cue_id in cue_ids
        ) and self.project.styles == styles and self.project.effects == effects:
            return
        if len(cue_ids) == 1:
            self.undo_stack.push(
                SetCuePresentationCommand(
                    self.project,
                    cue_ids[0],
                    cue_changes={"style_id": preset_id, "effect_id": effect},
                    styles=styles,
                    effects=effects,
                    text="Apply style",
                    changed=self._changed,
                )
            )
            return
        self.undo_stack.push(
            SetCuesPresentationCommand(
                self.project,
                cue_ids,
                style_id=preset_id,
                effect_id=effect,
                styles=styles,
                effects=effects,
                text="Apply style to subtitles",
                changed=self._changed,
            )
        )

    def _open_render_dialog(self) -> None:
        if not self.project or not self._preview_path:
            return
        dialog = StudioRenderDialog(
            self.project,
            str(self._preview_path),
            self.timeline.playhead_ms / 1000.0,
            self,
            project_path=self.project_path,
        )
        dialog.render_succeeded.connect(self._render_succeeded)
        dialog.exec()

    def _render_succeeded(self, path: str, preview: bool) -> None:
        if preview:
            self.video.load(path, "")

    def _reasr_current(self) -> None:
        if not self.project or not self.selected_cue_id:
            return
        cue_id = self.selected_cue_id
        self._toggle_drawer(0)
        self.ai_preview.setPlainText("正在提取当前字幕附近音频并重新识别...")
        ffmpeg = Path(__file__).resolve().parents[1] / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"

        def work():
            try:
                result = run_local_reasr(
                    self.project, cue_id, self.runtime_settings, ffmpeg
                )
                self.reasr_ready_signal.emit(result)
            except Exception as exc:
                self.reasr_failed_signal.emit(str(exc))

        threading.Thread(target=work, daemon=True, name="studio-local-reasr").start()

    def _reasr_ready(self, result: LocalReASRResult) -> None:
        if not self.project or result.cue_id != self.selected_cue_id:
            return
        glossary = "、".join(result.glossary_evidence) or "无"
        review = result.review_text or f"未获得结果（后端: {result.backend}）"
        self.ai_preview.setPlainText(
            f"当前文本:\n{result.current_text}\n\n"
            f"Primary result:\n{result.primary_text}\n\n"
            f"Review result:\n{review}\n\n"
            f"Glossary evidence:\n{glossary}\n\n"
            f"建议:\n{result.recommendation}"
        )
        self._pending_suggestion = StudioSuggestion(
            cue_id=result.cue_id,
            before_text=result.current_text,
            after_text=result.recommendation,
            effect=None,
            rationale=f"局部重识别: {result.backend}",
        )

    def _reasr_failed(self, message: str) -> None:
        self._pending_suggestion = None
        self.ai_preview.setPlainText(message)

    def close_page(self) -> None:
        started = perf_counter()
        self._initial_preview_timer.stop()
        self._preview_timer.stop()
        self._autosave_timer.stop()
        if self._autosave_thread and self._autosave_thread.is_alive():
            self._autosave_thread.join()
        try:
            self.flush_autosave()
        except Exception as exc:
            self.save_state.setToolTip(f"关闭前自动保存失败: {exc}")
        autosave_done = perf_counter()
        self.video.close_player()
        player_done = perf_counter()
        app = QApplication.instance()
        if app is not None and self._event_filter_installed:
            app.removeEventFilter(self)
            self._event_filter_installed = False
        if app is not None and self._native_key_filter is not None:
            app.removeNativeEventFilter(self._native_key_filter)
            self._native_key_filter = None
        self.last_close_profile = {
            "自动保存与状态持久化": autosave_done - started,
            "mpv 关闭": player_done - autosave_done,
            "窗口关闭总计": perf_counter() - started,
        }


def _time_spinbox() -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(0, 24 * 60 * 60 * 1000)
    spin.setSuffix(" ms")
    spin.setSingleStep(50)
    spin.setMinimumWidth(112)
    return spin


def _icon_label(name: str) -> QLabel:
    label = QLabel()
    label.setPixmap(_icon(name, MUTED).pixmap(16, 16))
    return label
