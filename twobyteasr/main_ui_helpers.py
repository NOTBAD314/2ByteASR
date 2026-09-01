"""Constants and non-widget path helpers for the main desktop shell."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths
from PySide6.QtWidgets import QFileDialog

from twobyteasr.runtime_paths import detect_install_root

APP_ROOT = detect_install_root()
APP_ICON_SOURCE_PATH = APP_ROOT / "assets" / "2byteasr-icon-transparent.png"
APP_ICON_FALLBACK_PATH = APP_ROOT / "assets" / "2byteasr-icon.jpg"
APP_ICON_PATH = APP_ROOT / "assets" / "app_icon.ico"  # Dedicated Taskbar/app icon (face-zoomed)
LAST_MEDIA_DIRECTORY_KEY = "paths/last_media_directory"
SUPPORTED_MEDIA_SUFFIXES = frozenset(
    {
        ".mp4", ".mov", ".mkv", ".webm", ".flv", ".avi",
        ".mp3", ".wav", ".m4a", ".flac", ".aac",
    }
)
GUI_PROFILE_ENABLED = os.environ.get("TWOBYTEASR_GUI_PROFILE") == "1"

def _merge_media_paths(existing, incoming):
    """Append incoming media paths, de-duplicated by normalized absolute path."""
    merged = []
    seen = set()
    for item in (*existing, *incoming):
        key = os.path.normcase(os.path.abspath(item))
        if key not in seen:
            seen.add(key)
            merged.append(item)
    return merged



def _media_dialog_initial_directory(settings=None):
    settings = settings or QSettings("2ByteASR", "2ByteASR")
    remembered = str(settings.value(LAST_MEDIA_DIRECTORY_KEY, "") or "").strip()
    if remembered and Path(remembered).is_dir():
        return str(Path(remembered).resolve())
    desktop = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DesktopLocation
    )
    if desktop and Path(desktop).is_dir():
        return str(Path(desktop).resolve())
    fallback = Path.home() / "Desktop"
    return str(fallback if fallback.is_dir() else Path.home())


def _remember_media_directory(paths, settings=None):
    if not paths:
        return
    directory = Path(paths[0]).expanduser().resolve().parent
    if not directory.is_dir():
        return
    settings = settings or QSettings("2ByteASR", "2ByteASR")
    settings.setValue(LAST_MEDIA_DIRECTORY_KEY, str(directory))
    settings.sync()


def _select_media_paths(parent=None, settings=None):
    settings = settings or QSettings("2ByteASR", "2ByteASR")
    paths, _ = QFileDialog.getOpenFileNames(
        parent,
        "请选择一个或多个原视频 / 音频文件",
        _media_dialog_initial_directory(settings),
        "视频 / 音频 (*.mp4 *.mov *.mkv *.webm *.mp3 *.wav *.m4a *.flac *.aac)",
    )
    _remember_media_directory(paths, settings)
    return list(paths)
