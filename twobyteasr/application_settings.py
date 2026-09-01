"""Application-wide settings dialog shared by every workspace.

Recognition, Project Library and Studio Editor all open this exact dialog,
so preferences (including the UI theme) are always one click away and are
managed by a single code path.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .studio_project import project_library_root, studio_settings_path
from .build_identity import about_build_text
from .studio_theme import StudioComboBox, apply_secondary_surface_theme
from .theme_manager import apply_theme, available_themes, theme_key
from .ui_theme import theme_display_label


def read_studio_preferences() -> dict[str, object]:
    try:
        payload = json.loads(studio_settings_path().read_text(encoding="utf-8"))
        value = payload.get("studio_preferences", {}) if isinstance(payload, dict) else {}
        return dict(value) if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write_settings_json(mutate) -> None:
    path = studio_settings_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError, TypeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    mutate(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def clear_recent_project_metadata() -> None:
    def mutate(payload: dict) -> None:
        payload["recent_projects"] = []

    _write_settings_json(mutate)


def save_hub_preferences(
    root: str,
    auto_save: bool,
    interval: int,
    recent_count: int,
    cover: bool,
    restore_layout: bool,
    recovery_policy: str = "ask",
    reduce_motion: bool | None = None,
) -> None:
    def mutate(payload: dict) -> None:
        previous_preferences = payload.get("studio_preferences", {})
        previous_reduce_motion = (
            bool(previous_preferences.get("reduce_motion", False))
            if isinstance(previous_preferences, dict) else False
        )
        if root:
            payload["project_root"] = str(Path(root).expanduser())
        else:
            payload.pop("project_root", None)
        payload["studio_preferences"] = {
            "autosave_enabled": bool(auto_save), "autosave_interval_seconds": int(interval),
            "recent_project_count": int(recent_count), "auto_cover": bool(cover),
            "restore_layout": bool(restore_layout),
            "recovery_policy": recovery_policy if recovery_policy in {"ask", "auto", "official"} else "ask",
            "reduce_motion": (
                previous_reduce_motion if reduce_motion is None else bool(reduce_motion)
            ),
        }

    _write_settings_json(mutate)


def open_application_settings(
    parent: QWidget,
    *,
    on_saved=None,
    reset_layout=None,
    refresh_library=None,
) -> bool:
    """Open the shared Application Settings dialog.

    Returns True when the user saved. The dialog never navigates pages,
    rescans the project library, or touches any project content: saving only
    persists preferences and re-applies the UI theme.
    """
    dialog = QDialog(parent)
    dialog.setWindowTitle("应用设置")
    dialog.setObjectName("toolDialog")
    dialog.setMinimumSize(560, 600)
    dialog.resize(620, 660)
    apply_secondary_surface_theme(dialog)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 18, 20, 16)
    layout.setSpacing(10)

    preferences = read_studio_preferences()

    root_row = QHBoxLayout()
    root_row.addWidget(QLabel("默认工程保存位置"))
    root_edit = QLineEdit(str(project_library_root()))
    root_row.addWidget(root_edit, 1)
    browse = QPushButton("浏览...")
    browse.clicked.connect(lambda: _choose_hub_project_root(dialog, root_edit))
    root_row.addWidget(browse)
    layout.addLayout(root_row)
    reset = QPushButton("恢复默认")
    # The default is resolved by project_library_root when no preference exists.
    reset.clicked.connect(lambda: root_edit.setText(str(Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "2ByteASR" / "Projects")))
    layout.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)

    auto_save = QCheckBox("自动保存")
    auto_save.setChecked(preferences.get("autosave_enabled", True) is not False)
    layout.addWidget(auto_save)
    interval_row = QHBoxLayout()
    interval_row.addWidget(QLabel("自动保存间隔"))
    interval = StudioComboBox()
    interval.addItem("30 秒", 30)
    interval.addItem("60 秒", 60)
    interval.addItem("2 分钟", 120)
    interval.addItem("5 分钟", 300)
    saved_interval = int(preferences.get("autosave_interval_seconds", 60) or 60)
    interval.setCurrentIndex(max(0, interval.findData(saved_interval)))
    interval_row.addWidget(interval)
    interval_row.addStretch(1)
    layout.addLayout(interval_row)

    recent_row = QHBoxLayout()
    recent_row.addWidget(QLabel("工程库按最近使用时间排序"))
    clear_recent = QPushButton("清除使用记录")

    def _clear_recent() -> None:
        clear_recent_project_metadata()
        if callable(refresh_library):
            refresh_library()

    clear_recent.clicked.connect(_clear_recent)
    recent_row.addWidget(clear_recent)
    recent_row.addStretch(1)
    layout.addLayout(recent_row)

    cover = QCheckBox("自动生成工程封面")
    cover.setChecked(preferences.get("auto_cover", True) is not False)
    layout.addWidget(cover)
    restore_layout_box = QCheckBox("打开工程时恢复上次布局")
    restore_layout_box.setChecked(preferences.get("restore_layout", True) is not False)
    layout.addWidget(restore_layout_box)
    recovery_row = QHBoxLayout()
    recovery_row.addWidget(QLabel("工程恢复方式"))
    recovery_policy = StudioComboBox()
    recovery_policy.addItem("每次询问", "ask")
    recovery_policy.addItem("自动打开较新的自动保存", "auto")
    recovery_policy.addItem("始终打开正式保存", "official")
    recovery_policy.setCurrentIndex(max(0, recovery_policy.findData(str(preferences.get("recovery_policy", "ask")))))
    recovery_row.addWidget(recovery_policy, 1)
    layout.addLayout(recovery_row)

    theme_row = QHBoxLayout()
    theme_row.addWidget(QLabel("界面主题"))
    theme_combo = StudioComboBox()
    for theme in available_themes():
        theme_combo.addItem(theme_display_label(theme), theme.key)
    theme_combo.setCurrentIndex(max(0, theme_combo.findData(theme_key())))
    theme_row.addWidget(theme_combo, 1)
    layout.addLayout(theme_row)
    reduce_motion_box = QCheckBox("减少界面动画")
    reduce_motion_box.setChecked(bool(preferences.get("reduce_motion", False)))
    reduce_motion_box.setToolTip("关闭弹层和对话框的淡入位移动效")
    layout.addWidget(reduce_motion_box)

    if callable(reset_layout):
        reset_layout_btn = QPushButton("重置 Studio 布局")
        reset_layout_btn.clicked.connect(reset_layout)
        layout.addWidget(reset_layout_btn, 0, Qt.AlignmentFlag.AlignLeft)

    divider = QFrame()
    divider.setFrameShape(QFrame.Shape.HLine)
    divider.setFrameShadow(QFrame.Shadow.Sunken)
    layout.addWidget(divider)
    about_title = QLabel("关于")
    about_title.setObjectName("settingsSectionTitle")
    layout.addWidget(about_title)
    build_identity = QLabel(about_build_text())
    build_identity.setObjectName("buildIdentityLabel")
    build_identity.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    build_identity.setWordWrap(True)
    layout.addWidget(build_identity)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    previous_root = str(project_library_root())
    save_hub_preferences(
        root_edit.text().strip(), bool(auto_save.isChecked()), int(interval.currentData() or 60),
        int(preferences.get("recent_project_count", 9) or 9), bool(cover.isChecked()), bool(restore_layout_box.isChecked()),
        str(recovery_policy.currentData() or "ask"),
        bool(reduce_motion_box.isChecked()),
    )
    QApplication.instance().setProperty("reduceMotion", bool(reduce_motion_box.isChecked()))
    if callable(on_saved):
        on_saved()
    # A moved project root invalidates the visible library; refresh it only
    # for that data change, never for a pure theme save.
    if root_edit.text().strip() and Path(root_edit.text().strip()).expanduser() != Path(previous_root).expanduser():
        if callable(refresh_library):
            refresh_library()
    apply_theme(str(theme_combo.currentData() or "warm"), QApplication.instance())
    return True


def _choose_hub_project_root(dialog: QDialog, editor: QLineEdit) -> None:
    chosen = QFileDialog.getExistingDirectory(dialog, "选择默认工程目录", editor.text())
    if chosen:
        editor.setText(chosen)
