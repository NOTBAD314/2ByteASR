"""PySide6 desktop shell for the 2ByteASR settings, progress, and result flow."""

from __future__ import annotations

import os
import sys
import time
import html
import json
import threading
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import qtawesome as qta
import requests
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPointF,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSettings,
    QSignalBlocker,
    QSize,
    QStandardPaths,
    Qt,
    QThread,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
    QAbstractTableModel,
    QModelIndex,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPalette,
    QRegion,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTableView,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
    QTextEdit,
)

from twobyteasr.typography import TITLE_FONT_STACK, UI_FONT_STACK
from twobyteasr.ui_theme import (
    AMBER,
    BACKGROUND as IVORY,
    BACKGROUND_ALT as PARCHMENT,
    BLUE,
    BORDER as LINE,
    CHARCOAL,
    CORAL,
    GREEN,
    GREEN_HOVER,
    GREEN_PRESSED,
    GREEN_SOFT,
    GREEN_SUBTLE,
    INK,
    MINT,
    MUTED,
    MUTED_LIGHT,
    PURPLE,
    SURFACE,
)
from twobyteasr.i18n import apply_ui_language, current_language, save_language, translate
from twobyteasr.hardware import detect_cuda_runtime
from twobyteasr.model_workshop import (
    MODELS,
    ModelDownloadDialog,
    ModelPickerPanel,
    ModelTechnicalDialog,
    ModelWorkshopPage,
    _model_roles,
    installed_model_keys,
)
from twobyteasr.recognition_history import RecognitionHistoryPage
from twobyteasr.glossary_learning import GlossaryLearningStore
from twobyteasr.project_profiles import ProjectProfile, ProjectProfileStore
from twobyteasr.recognition_plans import (
    lightweight_media_profile,
    matching_plan,
    plan_options,
    recognition_plan,
)
from twobyteasr.studio_ui import SubtitleStudioPage
from twobyteasr.ui_navigation import NAVIGATION_QSS, WorkspaceNavigation
from twobyteasr.settings import save_runtime_settings
from twobyteasr.llm_config import (
    PROVIDER_PRESETS,
    chat_completion_url,
    endpoint_from_settings,
    fetch_openai_compatible_models,
    get_cached_models,
    normalize_base_url,
    qwen_asr_endpoint_from_settings,
    read_api_key,
    resolve_api_key,
    save_api_key_for,
    save_api_keys,
    set_cached_models,
    validate_endpoint,
    validate_qwen_asr_endpoint,
)
from subtitle_core import run_llm_json_self_test
from twobyteasr.service import CancellationToken, RunOptions, run_media_queue
from twobyteasr.updater import (
    RELEASE_PAGE,
    check_for_update,
    current_version,
    download_update,
    launch_update_helper,
)
from twobyteasr.startup_trace import mark as _startup_mark


APP_ROOT = Path(__file__).resolve().parents[1]
APP_ICON_SOURCE_PATH = APP_ROOT / "assets" / "2byteasr-icon-transparent.png"
APP_ICON_FALLBACK_PATH = APP_ROOT / "assets" / "2byteasr-icon.jpg"
APP_ICON_PATH = APP_ROOT / "assets" / "2byteasr.ico"
LAST_MEDIA_DIRECTORY_KEY = "paths/last_media_directory"
SUPPORTED_MEDIA_SUFFIXES = frozenset(
    {
        ".mp4", ".mov", ".mkv", ".webm", ".flv", ".avi",
        ".mp3", ".wav", ".m4a", ".flac", ".aac",
    }
)
GUI_PROFILE_ENABLED = os.environ.get("TWOBYTEASR_GUI_PROFILE") == "1"
QWEN_API_KEY_HELP_URL = "https://help.aliyun.com/zh/model-studio/get-api-key"
ASR_API_PRESETS = {
    "dashscope": {
        "label": "阿里云百炼 Qwen ASR",
        "protocol": "dashscope_multimodal",
        "model": "qwen3-asr-flash",
        "url": "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
    },
    "groq": {
        "label": "Groq Whisper",
        "protocol": "openai_transcription",
        "model": "whisper-large-v3-turbo",
        "url": "https://api.groq.com/openai/v1/audio/transcriptions",
    },
    "openai": {
        "label": "OpenAI Transcribe",
        "protocol": "openai_transcription",
        "model": "gpt-transcribe",
        "url": "https://api.openai.com/v1/audio/transcriptions",
    },
    "custom": {
        "label": "自定义 OpenAI 兼容 ASR",
        "protocol": "openai_transcription",
        "model": "",
        "url": "",
    },
}

PRIMARY_MODEL_CHOICES = (
    ("MOSS（推荐，长音频与说话人区分）", "moss", {"moss", "firered_vad", "speaker_embedding"}),
    ("FireRedASR2-AED（中文与方言）", "firered", {"firered_aed"}),
    ("Qwen3-ASR 1.7B 本地（准确，多语种）", "qwen_local", {"qwen_asr"}),
    ("FireRedASR2-LLM（中文、方言、English）", "firered_llm", {"firered_llm"}),
    ("Whisper large-v3-turbo（多语种，可用 CPU）", "whisper_turbo", {"whisper_turbo"}),
    ("SenseVoice Small（轻量，CPU 友好）", "sensevoice", {"sensevoice"}),
    ("Paraformer（中文快速时间戳）", "paraformer", {"paraformer"}),
    ("Fun-ASR Nano（中文与方言）", "funasr_nano", {"funasr_nano"}),
)
REVIEW_MODEL_CHOICES = (
    ("本地 Qwen3-ASR 1.7B（更准确，约 4.7 GB）", "local", {"qwen_asr"}),
    ("本地 FireRedASR2-LLM（高精度，约 17.57 GiB）", "firered_llm", {"firered_llm"}),
    ("本地 Whisper large-v3-turbo（多语种，约 1.6 GB）", "whisper_turbo", {"whisper_turbo"}),
    ("本地 SenseVoice Small（CPU 友好，约 0.9 GB）", "sensevoice", {"sensevoice"}),
    ("本地 Fun-ASR Nano 2512（中文方言，约 2.4 GB）", "funasr_nano", {"funasr_nano"}),
)
TIMELINE_MODEL_CHOICES = (
    ("FireRed 字幕时间轴（字级，推荐）", "local", {"firered_aed"}),
    ("Qwen3 ForcedAligner 字幕时间轴（多语种强制对齐）", "qwen_aligner", {"qwen_aligner"}),
    ("Whisper 字幕时间轴（多语种，短块级）", "whisper_turbo", {"whisper_turbo"}),
    ("Paraformer 字幕时间轴（中文时间戳）", "paraformer", {"paraformer"}),
)


def populate_available_asr_choices(primary, review, timeline, settings, root=APP_ROOT):
    """Populate selectors from complete local installs, never from catalog claims."""
    installed = installed_model_keys(Path(root))
    desired = settings.get("models", {})
    missing = []

    def fill(combo, local_choices, trailing, setting_key, fallback):
        wanted = str(desired.get(setting_key, fallback))
        combo.blockSignals(True)
        combo.clear()
        for label, value, required in local_choices:
            if required <= installed:
                combo.addItem(label, value)
        for label, value in trailing:
            combo.addItem(label, value)
        index = combo.findData(wanted)
        if index < 0:
            if wanted not in {value for _label, value in trailing}:
                missing.append((setting_key, wanted))
            index = combo.findData(fallback)
        combo.setCurrentIndex(max(0, index))
        combo.blockSignals(False)

    fill(
        primary,
        PRIMARY_MODEL_CHOICES,
        (("在线 ASR API（免下载）", "api"), ("尚未选择（先浏览界面）", "none")),
        "primary_asr_backend",
        "none",
    )
    fill(
        review,
        REVIEW_MODEL_CHOICES,
        (("API（更快、免下载，需配置 Key）", "api"), ("关闭文字复核", "off")),
        "qwen_asr_backend",
        "off",
    )
    fill(
        timeline,
        TIMELINE_MODEL_CHOICES,
        (("不生成字幕时间轴（仅输出 TXT）", "off"),),
        "firered_asr_backend",
        "off",
    )
    return tuple(missing)


def missing_selected_local_models(values: dict, root=APP_ROOT) -> tuple[str, ...]:
    installed = installed_model_keys(Path(root))
    requirements = {
        "primary": {value: required for _label, value, required in PRIMARY_MODEL_CHOICES},
        "review": {value: required for _label, value, required in REVIEW_MODEL_CHOICES},
        "timeline": {value: required for _label, value, required in TIMELINE_MODEL_CHOICES},
    }
    selections = {
        "primary": str(values.get("primary_asr_backend", "none")),
        "review": str(values.get("qwen_asr_backend", "off")),
        "timeline": str(values.get("firered_asr_backend", "off")),
    }
    labels = {"primary": "主力转写", "review": "文字复核", "timeline": "字幕时间轴"}
    missing = []
    for role, selected in selections.items():
        required = requirements[role].get(selected, set())
        absent = sorted(required - installed)
        if absent:
            missing.append(f"{labels[role]}：{selected}（缺少 {', '.join(absent)}）")
    return tuple(missing)


def _show_error(title: str, message: str) -> None:
    """Display a startup error even when the app was launched by pythonw."""
    try:
        QMessageBox.critical(None, title, message)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
        except Exception:
            pass


def _icon(name: str, color: str = INK) -> QIcon:
    return qta.icon(name, color=color)


def _app_icon() -> QIcon:
    # Qt/Windows 对多尺寸 ICO 的窗口图标解析在部分显卡驱动上会退回空白
    # 文档图标；透明 PNG 用于窗口最稳定，EXE/快捷方式仍继续使用 ICO。
    if APP_ICON_SOURCE_PATH.is_file():
        return QIcon(str(APP_ICON_SOURCE_PATH))
    if APP_ICON_PATH.is_file():
        return QIcon(str(APP_ICON_PATH))
    if APP_ICON_FALLBACK_PATH.is_file():
        return QIcon(str(APP_ICON_FALLBACK_PATH))
    return _icon("fa5s.closed-captioning", GREEN)


_BRAND_PIXMAP_CACHE: dict[tuple[str, int, float, tuple | None], QPixmap] = {}


def _brand_pixmap(
    path: Path,
    logical_size: int,
    *,
    focus_crop: tuple[float, float, float, float] | None = None,
) -> QPixmap:
    """Render a crisp logical-size mascot on high-DPI Windows displays."""
    screen = QApplication.primaryScreen()
    ratio = max(1.0, float(screen.devicePixelRatio()) if screen else 1.0)
    cache_key = (str(path), int(logical_size), round(ratio, 3), focus_crop)
    cached = _BRAND_PIXMAP_CACHE.get(cache_key)
    if cached is not None:
        return QPixmap(cached)
    physical_size = max(logical_size, round(logical_size * ratio))
    source = QPixmap(str(path))
    if focus_crop and not source.isNull():
        left, top, right, bottom = focus_crop
        x = round(source.width() * left)
        y = round(source.height() * top)
        width = max(1, round(source.width() * (right - left)))
        height = max(1, round(source.height() * (bottom - top)))
        source = source.copy(x, y, width, height)
    pixmap = source.scaled(
        QSize(physical_size, physical_size),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pixmap.setDevicePixelRatio(ratio)
    _BRAND_PIXMAP_CACHE[cache_key] = QPixmap(pixmap)
    return QPixmap(pixmap)


class HeaderMascot(QLabel):
    """Fixed logical-size header artwork, refreshed only when DPR changes."""

    LOGICAL_WIDTH = 72
    LOGICAL_HEIGHT = 58
    ARTWORK_SIZE = 70

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.LOGICAL_WIDTH, self.LOGICAL_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        self.setStyleSheet("border: 0; background: transparent;")
        self.setToolTip("2ByteASR")
        self._rendered_dpr = -1.0
        self._refresh_pixmap()

    def _refresh_pixmap(self) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        ratio = max(1.0, float(screen.devicePixelRatio()) if screen else 1.0)
        if abs(ratio - self._rendered_dpr) < 0.001:
            return
        self._rendered_dpr = ratio
        artwork_size = self.ARTWORK_SIZE
        if APP_ICON_SOURCE_PATH.is_file():
            pixmap = _brand_pixmap(
                APP_ICON_SOURCE_PATH,
                artwork_size,
                focus_crop=(0.12, 0.22, 0.88, 0.98),
            )
        elif APP_ICON_FALLBACK_PATH.is_file():
            pixmap = _brand_pixmap(APP_ICON_FALLBACK_PATH, artwork_size)
        else:
            pixmap = _app_icon().pixmap(QSize(artwork_size, artwork_size))
        self.setPixmap(pixmap)

    def event(self, event):
        dpr_change = getattr(QEvent.Type, "DevicePixelRatioChange", None)
        screen_change = getattr(QEvent.Type, "ScreenChangeInternal", None)
        watched = {value for value in (dpr_change, screen_change) if value is not None}
        if event.type() in watched:
            self._rendered_dpr = -1.0
            self._refresh_pixmap()
        return super().event(event)


def term_library_game_names(legacy, current_game: str = "") -> list[str]:
    """Build the independent term-library game index in useful display order."""
    canonical = legacy.canonicalize_runtime_game_name
    identity = legacy.runtime_game_identity
    candidates = [canonical(current_game)]
    candidates.extend(getattr(legacy, "BUILTIN_GAME_PROFILES", ()))
    profiles = getattr(legacy, "load_game_profiles", lambda: {})()
    if isinstance(profiles, dict):
        candidates.extend(profiles.keys())
    candidates.extend(legacy.load_runtime_game_history())
    learned_payload = getattr(
        legacy, "load_learned_term_payload", lambda: {"games": {}}
    )()
    learned_games = (
        learned_payload.get("games", {}) if isinstance(learned_payload, dict) else {}
    )
    if isinstance(learned_games, dict):
        for entry in learned_games.values():
            if isinstance(entry, dict):
                candidates.append(entry.get("game", ""))

    result = []
    seen = set()
    for value in candidates:
        game_name = canonical(str(value or ""))
        game_key = identity(game_name)
        hidden = getattr(
            legacy, "is_runtime_game_profile_hidden", lambda _name: False
        )(game_name)
        if game_name and game_key and game_key not in seen and not hidden:
            result.append(game_name)
            seen.add(game_key)
    return result


def parse_ai_game_terms(content: str, limit: int = 36) -> list[dict]:
    """Parse and constrain one search-enabled model response for the term library."""
    text = str(content or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI 没有返回可读取的术语 JSON。")
    payload = json.loads(text[start : end + 1])
    raw_terms = payload.get("terms", []) if isinstance(payload, dict) else []
    if not isinstance(raw_terms, list):
        raise ValueError("AI 返回结果缺少 terms 数组。")
    result = []
    seen = set()
    for item in raw_terms:
        if not isinstance(item, dict):
            continue
        term = " ".join(str(item.get("term", "") or "").split()).strip("，,。；;：:")
        if not (2 <= len(term) <= 18) or term in seen or any(char in term for char in "\r\n<>[]{}"):
            continue
        category = " ".join(str(item.get("category", "游戏术语") or "游戏术语").split())[:12]
        sources = [
            str(url).strip()
            for url in item.get("sources", ())
            if str(url).strip().lower().startswith("https://")
        ][:3]
        result.append({"term": term, "category": category, "sources": sources})
        seen.add(term)
        if len(result) >= max(1, int(limit)):
            break
    if not result:
        raise ValueError("AI 没有找到可加入词库的可靠游戏术语。")
    return result


def request_ai_game_terms(
    endpoint: dict,
    game_name: str,
    requests_module=requests,
    *,
    content_type: str = "game",
) -> list[dict]:
    """Build a bounded, reviewable lexicon with any OpenAI-compatible text model."""
    validate_endpoint(endpoint, "AI 游戏术语搜索")
    supports_forced_search = endpoint.get("provider") == "bailian"
    research_instruction = (
        "请联网检索官方资料、可信百科或大型攻略站"
        if supports_forced_search
        else "请根据你掌握的可靠游戏资料整理；不确定的词不要输出"
    )
    type_labels = {
        "game": "游戏",
        "event": "活动或嘉年华",
        "series": "系列或 IP",
        "creator": "主播或创作者",
        "other": "内容主题",
    }
    type_label = type_labels.get(str(content_type), "内容主题")
    prompt = f"""你是字幕术语资料整理员。目标类型是“{type_label}”，名称为《{game_name}》。{research_instruction}，整理适合语音识别的中文专名。

要求：
1. 优先角色名、技能名、地点、阵营、物品、机制和常用简称；不要收录普通汉语词、整句说明、版本号或未经证实的昵称。
2. 每个词必须是资料中实际出现的正式写法，2-18 个字符；同一词不要重复。
3. 每项给出 category；只有确实知道公开 HTTPS 来源时才填写 sources，禁止编造网址。
4. 最多 36 项。只返回 JSON：{{"terms":[{{"term":"三月七","category":"角色","sources":["https://example.com"]}}]}}。"""
    payload = {
        "model": endpoint["model"],
        "messages": [
            {"role": "system", "content": "只整理可信的游戏专名，不得编造；只输出 JSON。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
        "max_tokens": 4096,
    }
    if supports_forced_search:
        payload.update(
            enable_search=True,
            search_options={"forced_search": True, "search_strategy": "turbo"},
        )
    response = requests_module.post(
        endpoint["url"],
        headers={
            "Authorization": f"Bearer {endpoint['api_key']}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=(10, 180),
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return parse_ai_game_terms(content)


def _register_bundled_fonts() -> None:
    """Register bundled Source Han Sans OTFs so every machine renders alike."""
    from PySide6.QtGui import QFontDatabase
    root = Path(__file__).resolve().parents[1]
    candidates = [root / "assets" / "fonts", root / "tools" / "fonts"]
    found = 0
    for directory in candidates:
        if not directory.is_dir():
            continue
        for font_path in sorted(directory.glob("*.otf")) + sorted(directory.glob("*.ttf")):
            try:
                QFontDatabase.addApplicationFont(str(font_path))
                found += 1
            except Exception:
                pass
    if found:
        print(f"[fonts] registered {found} bundled font file(s)")


def _app_font() -> QFont:
    from twobyteasr.typography import application_font
    return application_font()


def _acquire_instance_lock():
    """Single-instance guard: another running workbench shows an error."""
    from PySide6.QtCore import QLockFile
    base = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "2ByteASR"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    lock = QLockFile(str(base / "app.lock"))
    lock.setStaleLockTime(30000)
    if not lock.tryLock(100):
        return None
    return lock


def _completion_notification_spec(result):
    """Build a concise, user-visible completion message for every queue outcome."""
    success_count = len(result.successes)
    failure_count = len(result.failures)
    cancel_count = len(result.cancelled)
    skipped_count = len(result.skipped)
    if failure_count:
        title = "字幕生成部分失败" if success_count else "字幕生成失败"
        icon = (
            QMessageBox.Icon.Warning
            if success_count
            else QMessageBox.Icon.Critical
        )
        message = (
            f"本批任务已结束：成功 {success_count} 个，失败 {failure_count} 个。"
            "请查看结果页中的失败原因。"
        )
        details = "\n".join(
            f"{Path(item.media_path).name}：{item.error or '任务失败但没有返回异常文本，请查看完整运行日志。'}"
            for item in result.failures[:3]
        )
    elif cancel_count:
        title = "字幕任务已取消"
        icon = QMessageBox.Icon.Warning
        message = (
            f"任务已安全停止：成功 {success_count} 个，取消 {cancel_count} 个。"
        )
        details = "已完成的字幕会保留，尚未开始或未完成的素材不会写入成片。"
    else:
        title = "字幕生成完成"
        icon = QMessageBox.Icon.Information
        message = (
            f"已成功生成 {success_count} 个素材的字幕。"
            if success_count
            else f"任务已完成，跳过 {skipped_count} 个已有结果。"
        )
        details = "可以在结果页查看字幕、分轨和任务报告路径。"
    return title, message, icon, details


def _configure_windows_app_identity() -> None:
    """Give the Qt window its own taskbar identity instead of Python's icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "2ByteASR.Desktop.2026"
        )
    except (AttributeError, OSError):
        pass


APP_QSS = f"""
QWidget {{
    color: {INK};
    font-family: {UI_FONT_STACK};
    font-size: 13px;
}}
QMainWindow, QWidget#appRoot {{ background: {IVORY}; }}
QWidget#appRoot {{ border: 1px solid {LINE}; border-radius: 12px; }}
QWidget#appContent {{ background: {IVORY}; border: 0; }}
QFrame#appHeader {{
    background: {SURFACE};
    border: 0;
    border-bottom: 1px solid {LINE};
}}
QFrame#windowTitleBar {{
    background: {SURFACE};
    border: 0;
    border-bottom: 1px solid #eee7dc;
}}
QLabel#windowChromeTitle {{ color: {MUTED}; font-size: 11px; font-weight: 500; }}
QPushButton#windowControl, QPushButton#windowControlClose {{
    background: transparent;
    color: #494943;
    border: 0;
    border-radius: 6px;
    padding: 0;
    min-width: 32px;
    min-height: 24px;
    max-width: 32px;
    max-height: 24px;
}}
QPushButton#windowControl:hover {{ background: #eee9df; }}
QPushButton#windowControlClose:hover {{ background: #e9e5dc; color: {INK}; }}
QPushButton#windowControl:pressed {{ background: #e3ddd1; }}
QPushButton#windowControlClose:pressed {{ background: #ddd7cc; color: {INK}; }}
QLabel#chromeBrandMark {{ color: {GREEN}; font-size: 11px; font-weight: 700; }}
QLabel#headerSubtitle {{ color: {INK}; font-size: 14px; font-weight: 600; }}
QLabel#headerSubtitle, QLabel#contentHeroTitle, QLabel#sectionTitle,
QLabel#termLibraryTitle, QLabel#termGameTitle, QLabel#smartDialogTitle {{
    font-family: {TITLE_FONT_STACK};
}}
QFrame#headerRule {{ background: {LINE}; border: 0; }}
QLabel#headerStatus {{
    color: {GREEN};
    background: {GREEN_SOFT};
    border: 0;
    border-radius: 10px;
    padding: 4px 9px;
    font-size: 12px;
    font-weight: 600;
}}
QLabel#pageSubtitle {{ color: #5f5d56; font-size: 13px; font-weight: 500; }}
QLabel#contentHeroTitle {{ color: {INK}; font-size: 24px; font-weight: 700; }}
QFrame#contentRule {{ background: {LINE}; border: 0; }}
QFrame#modalBackdrop {{
    /* Alpha is painted directly by _ModalBackdrop; never animate a graphics effect. */
    background: transparent;
    border: 0;
}}
QFrame#modalFooter {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 14px;
}}
QFrame#actionBar {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 16px;
}}
QDialog {{
    background-color: {IVORY};
    color: {INK};
    border: 1px solid {LINE};
    border-radius: 20px;
}}
QDialog QWidget {{ background-color: transparent; color: {INK}; }}
QDialog QLabel, QMessageBox QLabel {{
    background-color: transparent;
    color: {INK};
}}
QMessageBox {{
    background-color: {IVORY};
    color: {INK};
    border: 1px solid {LINE};
    border-radius: 12px;
}}
QFrame#workflow, QFrame#accordion, QFrame#mediaRow {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 16px;
}}
/* 识别方案三角色卡（批准图 #1） */
QFrame#recognitionRoleCard {{
    background: {GREEN_SUBTLE};
    border: 1px solid #bfd2bd;
    border-radius: 14px;
    min-height: 228px;
}}
QFrame#recognitionRoleCard:hover {{ border-color: {GREEN}; background: #eef5ea; }}
QFrame#recognitionRoleCard:focus {{ border: 1px solid {GREEN}; }}
/* 时间轴卡：暖黄底（批准图 #1 三卡 绿/暖黄/绿） */
QFrame#recognitionRoleCard[role="timeline"] {{
    background: #f4ecd9;
    border-color: #d8c9a3;
}}
QFrame#recognitionRoleCard[role="timeline"]:hover {{ background: #faf3e2; border-color: {AMBER}; }}
QLabel#recognitionRoleIcon {{
    background: {GREEN};
    color: #ffffff;
    border-radius: 22px;
    min-width: 44px;
    min-height: 44px;
    max-width: 44px;
    max-height: 44px;
    padding: 0px;
}}
QFrame#recognitionRoleCard[density="compact"] QLabel#recognitionRoleIcon {{
    border-radius: 22px;
    min-width: 44px; min-height: 44px;
    max-width: 44px; max-height: 44px;
}}
QFrame#recognitionRoleCard[density="normal"] QLabel#recognitionRoleIcon {{
    border-radius: 28px;
    min-width: 56px; min-height: 56px;
    max-width: 56px; max-height: 56px;
}}
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionRoleIcon {{
    border-radius: 34px;
    min-width: 68px; min-height: 68px;
    max-width: 68px; max-height: 68px;
}}
QFrame#recognitionRoleCard[density="extra_large"] QLabel#recognitionRoleIcon {{
    border-radius: 38px;
    min-width: 76px; min-height: 76px;
    max-width: 76px; max-height: 76px;
}}
QFrame#recognitionRoleCard[role="timeline"] QLabel#recognitionRoleIcon {{
    background: #e4c36a;
    color: #ffffff;
}}
QFrame#recognitionRoleCard[role="review"] QLabel#recognitionRoleIcon {{
    background: {GREEN};
    color: #ffffff;
}}
QLabel#recognitionRoleLabel {{ color: {INK}; font-size: 17px; font-weight: 600; }}
QFrame#recognitionRoleCard[density="compact"] QLabel#recognitionRoleLabel {{ font-size: 14px; }}
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionRoleLabel {{ font-size: 20px; }}
QFrame#recognitionRoleCard[density="extra_large"] QLabel#recognitionRoleLabel {{ font-size: 22px; }}
QLabel#recognitionModelName {{
    color: {INK};
    font-size: 34px;
    font-weight: 700;
    border: 0;
    background: transparent;
}}
QFrame#recognitionRoleCard[density="compact"] QLabel#recognitionModelName {{ font-size: 28px; }}
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionModelName {{ font-size: 40px; }}
QFrame#recognitionRoleCard[density="extra_large"] QLabel#recognitionModelName {{ font-size: 44px; }}
QLabel#recognitionKindBadge {{
    background: #efe8da;
    color: #5b564c;
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#recognitionStatusGood {{
    background: {GREEN_SOFT};
    color: {GREEN};
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#recognitionStatusWarn {{
    background: {AMBER};
    color: #ffffff;
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#recognitionStatusMuted {{
    background: #e4e0d6;
    color: {MUTED};
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}}
QPushButton#recognitionRecovery {{
    background: {GREEN_SOFT};
    color: {GREEN};
    border: 1px solid #c4d3ba;
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#recognitionRecovery:hover {{ background: #dcead2; }}
QLabel#recognitionChangeHint {{ color: {MUTED}; font-size: 11px; }}
QPushButton#glossaryChip {{
    background: {GREEN_SOFT};
    color: {GREEN};
    border: 1px solid #c4d3ba;
    border-radius: 12px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#glossaryChip:hover {{ background: #f3e3dd; color: {CORAL}; border-color: #d8b3a9; }}
/* 三设置 tile（批准图 #1/#2） */
QFrame#settingTile {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 16px;
    text-align: left;
    min-height: 88px;
}}
QFrame#settingTile:hover {{ border-color: {AMBER}; background: #fffaf2; }}
QFrame#settingTile:checked, QFrame#settingTile[checked="true"] {{ border: 1.5px solid {GREEN}; background: {GREEN_SUBTLE}; }}
QLabel#settingTileIcon {{
    background: {GREEN_SOFT};
    border-radius: 12px;
}}
QLabel#settingTileTitle {{ color: {INK}; font-size: 15px; font-weight: 600; }}
QLabel#settingTileSummary {{ color: {MUTED}; font-size: 12px; }}
QLabel#settingTileChevron {{ color: #9a948a; font-size: 18px; }}
QListWidget#glossaryPickerList::item {{
    padding: 6px 8px;
    border-radius: 6px;
}}
QListWidget#glossaryPickerList::item:selected {{ background: {GREEN_SOFT}; color: {GREEN}; }}
QFrame#batchStrip {{
    background: #eef6ea;
    border: 1px solid #d5e0cb;
    border-radius: 10px;
}}
/* 智能建词三 source 卡（批准图 #7） */
QFrame#smartSourceCard {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 14px;
}}
QFrame#smartSourceCard:hover {{ border-color: {AMBER}; background: #fffaf2; }}
QFrame#smartSourceCard[selected="true"] {{
    border: 1.5px solid {GREEN};
    background: {GREEN_SUBTLE};
}}
QLabel#smartSourceTitle {{ color: {INK}; font-size: 14px; font-weight: 600; }}
QLabel#smartSourceBadge {{
    background: {GREEN};
    color: white;
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 600;
}}
QLabel#smartStep {{
    color: {MUTED};
    font-size: 12px;
    padding: 2px 0;
}}
QLabel#smartStep[active="true"] {{
    color: {GREEN};
    font-weight: 700;
}}
QLabel#smartDialogTitle {{ color: {INK}; font-size: 24px; font-weight: 700; }}
QLabel#smartBreadcrumb {{ color: {MUTED}; font-size: 11px; }}
QFrame#smartStepper {{
    background: {PARCHMENT};
    border: 1px solid {LINE};
    border-radius: 12px;
}}
QFrame#smartStepDot {{
    background: transparent;
    border: 1.5px solid #bdb8ae;
    border-radius: 9px;
}}
QFrame#smartStepDot[active="true"] {{
    background: {GREEN};
    border: 1.5px solid {GREEN};
}}
QFrame#smartStepLine {{
    background: #d5e0cb;
    border: 0;
}}
QFrame#smartAiCard {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 14px;
}}
QLabel#smartAiPill {{
    background: {GREEN_SOFT};
    color: {GREEN};
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QFrame#smartAiWarn {{
    background: #fff6e8;
    border: 1px solid #e8d2a8;
    border-radius: 8px;
}}
QFrame#registryStrip {{
    background: #f2f6ee;
    border: 1px solid #d5e0cb;
    border-radius: 10px;
}}
/* 绿主题 checkbox（禁止 Windows 蓝色系统复选框） */
QListWidget#smartCandidateList::indicator,
QListWidget#glossaryPickerList::indicator,
QListWidget#termGameList::indicator {{
    width: 18px; height: 18px;
    border-radius: 4px;
    border: 1px solid #bdb8ae;
    background: #fffefa;
}}
QListWidget#smartCandidateList::indicator:hover,
QListWidget#glossaryPickerList::indicator:hover,
QListWidget#termGameList::indicator:hover {{ border-color: {GREEN}; }}
QListWidget#smartCandidateList::indicator:checked,
QListWidget#glossaryPickerList::indicator:checked,
QListWidget#termGameList::indicator:checked {{
    background: {GREEN};
    border-color: {GREEN};
    image: url(assets/ui-check.png);
}}
QFrame#settingsSurface {{
    background: transparent;
    border: 0;
}}
QFrame#homeContentProfile, QFrame#homeBatchGlossary {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 12px;
}}
QFrame#homeBatchGlossary {{
    background: #f8f7ef;
    border-color: #d9d8c9;
}}
QLabel#homeCardTitle {{
    color: {INK};
    font-size: 15px;
    font-weight: 600;
}}
QLabel#homeGlossaryStatus {{
    color: #3d4639;
    font-size: 13px;
    font-weight: 600;
}}
QFrame#termLibrarySidebar {{
    background: #f6f2ea;
    border: 1px solid #ddd5c7;
    border-radius: 12px;
}}
QFrame#termLibraryContent {{
    background: #fffefa;
    border: 1px solid #d9d0c1;
    border-radius: 12px;
}}
QFrame#termLibraryContentHeader {{
    background: #fffefa;
    border: 0;
    border-bottom: 1px solid #ece4d8;
    border-top-left-radius: 12px;
    border-top-right-radius: 12px;
}}
QWidget#termLibraryBody {{
    background: #fffefa;
    border: 0;
}}
QFrame#termQuickAdd {{
    background: #faf7f0;
    border: 1px solid #e5dccd;
    border-radius: 10px;
}}
QFrame#termLibraryFooter {{
    background: #faf7f0;
    border: 0;
    border-top: 1px solid #e8dfd2;
    border-bottom-left-radius: 12px;
    border-bottom-right-radius: 12px;
}}
QFrame#termReferencePanel {{
    background: #faf8f3;
    border: 1px solid #e6ddcf;
    border-radius: 10px;
}}
QLabel#termReferencePolicy {{
    color: #6c6961;
    font-size: 11px;
    font-weight: 400;
}}
QLabel#termLibraryTitle {{
    color: #28261f;
    font-size: 21px;
    font-weight: 700;
}}
QLabel#termGameTitle {{
    color: #28261f;
    font-size: 15px;
    font-weight: 700;
}}
QLabel#termLibraryBadge {{
    background: #e4ebdd;
    color: {GREEN};
    border: 1px solid #d4e0ce;
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 700;
}}
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionKindBadge,
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionStatusGood,
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionStatusWarn,
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionStatusMuted {{ font-size: 12px; }}
QLabel#termLibrarySectionTitle {{
    color: {INK};
    font-size: 13px;
    font-weight: 600;
}}
QLabel#termLearnedTitle {{
    color: #3f3b34;
    font-size: 12px;
    font-weight: 600;
}}
QLabel#termEmptyTitle {{
    color: {INK};
    font-size: 14px;
    font-weight: 600;
}}
QLabel#termEmptyHint {{
    color: {MUTED};
    font-size: 12px;
    font-weight: 400;
}}
QLabel#categoryChip {{
    background: {GREEN_SOFT};
    color: {GREEN};
    border: 1px solid #d4e1cf;
    border-radius: 9px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#statusBadgeGood {{
    background: {GREEN_SOFT}; color: {GREEN}; border-radius: 9px;
    padding: 3px 8px; font-size: 11px; font-weight: 600;
}}
QLabel#statusBadgeWarn {{
    background: #f7edd9; color: #8f6228; border-radius: 9px;
    padding: 3px 8px; font-size: 11px; font-weight: 600;
}}
QLabel#statusBadgeMuted {{
    background: #efebe3; color: {MUTED}; border-radius: 9px;
    padding: 3px 8px; font-size: 11px; font-weight: 600;
}}
QListWidget#termGameList {{
    background: transparent;
    border: 0;
    border-radius: 10px;
    padding: 0;
    outline: 0;
}}
QListWidget#termGameList::item {{
    color: #4d4a43;
    border: 0;
    border-radius: 10px;
    padding: 0;
    margin: 3px 0;
}}
QListWidget#termGameList::item:hover {{ background: #eeeae2; }}
QListWidget#termGameList::item:selected {{
    background: transparent;
    color: {GREEN};
    font-weight: 700;
}}
QFrame#termGameRow {{
    background: #fffefa;
    border: 1px solid #e2d9ca;
    border-radius: 9px;
}}
QFrame#termGameRow:hover {{ background: #fbf8f1; border-color: #cfc2af; }}
QFrame#termGameRow[selected="true"] {{
    background: #e6efe2;
    border: 1px solid #9fb994;
}}
QLabel#termGameRowName {{ color: {INK}; font-size: 13px; font-weight: 600; }}
QLabel#termGameRowCount {{ color: {MUTED}; font-size: 11px; font-weight: 500; }}
QLabel#termGameRowType {{
    background: #eee8dc;
    color: #746d61;
    border-radius: 7px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 500;
}}
QLabel#termGameRowIcon {{ background: transparent; border: 0; }}
QFrame#termGameRow[selected="true"] QLabel#termGameRowName {{ color: {GREEN}; }}
QLabel#termSidebarSync {{ color: {MUTED}; font-size: 10px; font-weight: 500; }}
QLabel#termQuickAddTitle {{ color: {INK}; font-size: 12px; font-weight: 600; }}
QTableView#termMappingTable {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 10px;
    gridline-color: #eee7dc;
    outline: 0;
    selection-background-color: {GREEN_SUBTLE};
    selection-color: {INK};
}}
QTableView#termMappingTable QTableCornerButton::section,
QTableView#termMappingTable QHeaderView::section {{
    background: {PARCHMENT};
    color: #5f5a51;
    border: 0;
    border-bottom: 1px solid {LINE};
    padding: 8px 10px;
    font-weight: 600;
    font-family: "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", sans-serif;
}}
QTableView#termMappingTable QHeaderView::section:hover {{
    background: #f0e9dc;
}}
QTableView#termMappingTable::item {{
    background: {SURFACE};
    color: {INK};
    padding: 7px 10px;
    border-bottom: 1px solid #eee7dc;
}}
QTableView#termMappingTable::item:hover {{ background: #f3f7ef; }}
QTableView#termMappingTable::item:selected {{ background: {GREEN_SUBTLE}; color: {INK}; }}
/* Empty area inside the viewport should not be a stark white block */
QTableView#termMappingTable QScrollArea,
QTableView#termMappingTable QWidget#qt_scrollarea_viewport {{
    background: {SURFACE};
}}
/* Scrollbars follow DS warm neutrals */
QTableView#termMappingTable QScrollBar:vertical {{
    background: #f0e9dc; width: 10px; margin: 0; border-radius: 5px;
}}
QTableView#termMappingTable QScrollBar::handle:vertical {{
    background: #c2b6a6; min-height: 28px; border-radius: 5px;
}}
QTableView#termMappingTable QScrollBar::add-line:vertical,
QTableView#termMappingTable QScrollBar::sub-line:vertical {{ height: 0; }}
QPushButton#termRowAction {{
    background: transparent; color: {MUTED}; border: 0; border-radius: 7px;
    padding: 4px 7px; min-height: 22px; font-weight: 600;
}}
QPushButton#termRowAction:hover {{ background: {GREEN_SOFT}; color: {GREEN}; }}
QListWidget#smartCandidateList::item {{
    background: #fffefa;
    border: 1px solid #ece5d8;
    border-radius: 8px;
    padding: 7px 10px;
    margin: 2px 0;
}}
QListWidget#smartCandidateList::item:hover {{ border-color: #d4b783; background: #fffaf2; }}
QFrame#mediaRow[dropActive="true"] {{
    background: #eef6ea;
    border: 2px dashed {GREEN};
}}
QFrame#mediaRow[empty="true"] {{
    background: #fffaf1;
    border: 2px dashed #c7ad84;
}}
QFrame#dropOverlay {{
    background: rgba(248, 245, 238, 238);
    border: 3px dashed {GREEN};
    border-radius: 24px;
}}
QLabel#dropOverlayTitle {{
    color: {INK}; font-size: 22px; font-weight: 700;
}}
QLabel#dropOverlayHint {{
    color: {MUTED}; font-size: 13px;
}}
QLabel#dropHint {{ color: {MUTED}; font-size: 12px; }}
QFrame#endpointCard {{
    background: rgba(255, 253, 248, 0.82);
    border: 1px solid {LINE};
    border-radius: 10px;
}}
QFrame#progressHero {{
    background: #f0e7d8;
    border: 1px solid #d6c5aa;
    border-radius: 14px;
}}
QFrame#phaseCard, QFrame#currentStageCard, QFrame#eventFeedCard, QFrame#consoleCard,
QFrame#resultSummaryCard, QFrame#resultFilesCard, QFrame#resultLogCard {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 12px;
}}
QLabel#progressPercent {{
    background: {CHARCOAL}; color: white; border-radius: 15px;
    font-size: 16px; font-weight: 700; padding: 6px 12px;
}}
QLabel#stageEyebrow {{ color: {AMBER}; font-size: 12px; font-weight: 600; }}
QLabel#stageLarge {{ font-size: 18px; font-weight: 600; }}
QLabel#consoleBadge {{
    background: #e9dfcf; color: #5b4a36; border-radius: 9px;
    padding: 4px 9px; font-size: 11px; font-weight: 700;
}}
QListWidget#eventFeed {{
    background: #fffaf1; border: 0; border-radius: 11px; padding: 5px;
    outline: 0;
}}
QListWidget#eventFeed::item {{
    border: 0; margin: 3px 1px; padding: 0;
}}
QTextEdit#consoleLog {{
    background: #30332f; color: #edf0e9; border: 0; border-radius: 9px;
    padding: 9px; font-family: "Cascadia Mono", "Microsoft YaHei UI"; font-size: 12px;
    selection-background-color: #6d8d67;
}}
QTextEdit#resultFiles {{
    background: #fffaf1; border: 0; border-radius: 9px; padding: 9px;
}}
QTextEdit#resultConsole {{
    background: #30332f; color: #edf0e9; border: 0; border-radius: 9px;
    padding: 9px; font-family: "Cascadia Mono", "Microsoft YaHei UI"; font-size: 12px;
}}
QLineEdit, QPlainTextEdit, QListWidget {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 10px;
    padding: 8px 11px;
    min-height: 22px;
    selection-background-color: {GREEN};
}}
QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus {{
    border: 1px solid {GREEN};
}}
QComboBox {{
    color: {INK};
    background-color: {SURFACE};
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 10px;
    padding: 5px 30px 5px 11px;
    min-height: 22px;
    outline: none;
    selection-background-color: #e5eee2;
    selection-color: {INK};
}}
/* 非可编辑组合框走 CC_ComboBox：锁死不透明白底，否则上下露出 Fusion
   默认面板（Win11 上表现为大块黑带） */
QComboBox:!editable,
QComboBox:!editable:on,
QComboBox:!editable:hover,
QComboBox:!editable:focus {{
    color: {INK};
    background-color: #ffffff;
    background: #ffffff;
}}
QComboBox:hover {{
    border: 1px solid #9a948a;
    background-color: #ffffff;
}}
QComboBox:focus,
QComboBox:on {{
    border: 1px solid {GREEN};
    background-color: #ffffff;
}}
QComboBox:disabled {{
    color: #99958d;
    background-color: #ece7de;
    border: 1px solid #d2cbc0;
}}
/* 关键：origin 用 border（与主框同高），杜绝上下黑带 */
QComboBox::drop-down {{
    subcontrol-origin: border;
    subcontrol-position: center right;
    width: 24px;
    border: none;
    background: transparent;
    border-top-right-radius: 8px;
    border-bottom-right-radius: 8px;
}}
QComboBox::drop-down:hover,
QComboBox::drop-down:on {{
    background: transparent;
    border: none;
}}
QComboBox::down-arrow {{
    width: 12px;
    height: 12px;
    image: url(assets/ui-chevron-down.png);
}}
QComboBox::down-arrow:on {{
    image: url(assets/ui-chevron-down.png);
}}
QComboBox QAbstractItemView {{
    color: {INK};
    background-color: #ffffff;
    background: #ffffff;
    border: 1px solid {LINE};
    border-radius: 8px;
    outline: none;
    padding: 4px;
    selection-background-color: #e5eee2;
    selection-color: {INK};
}}
QComboBox QAbstractItemView::item {{
    min-height: 28px;
    padding: 4px 8px;
    border: none;
    background-color: #ffffff;
    color: {INK};
}}
QComboBox QAbstractItemView::item:hover {{
    background-color: #f0fdf4;
    color: {INK};
}}
QFrame#comboPopupWindow {{
    background: transparent;
    border: 0;
}}
QListWidget#comboPopupList {{
    color: {INK};
    background: #ffffff;
    border: 1px solid {LINE};
    border-radius: 9px;
    outline: 0;
    padding: 4px;
}}
QListWidget#comboPopupList::item {{
    min-height: 30px;
    padding: 4px 9px;
    margin: 0;
    border: 0;
    border-radius: 4px;
    color: {INK};
    background: #ffffff;
}}
QListWidget#comboPopupList::item:hover {{
    background: #f0f6ed;
}}
QListWidget#comboPopupList::item:selected {{
    color: {INK};
    background: #e3ecdf;
    border: 1px solid #9eaa98;
}}
QPushButton {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 10px;
    padding: 8px 16px;
    min-height: 20px;
    font-weight: 600;
}}
QWidget#termMappingEmpty {{
    background: #fbf8f1;
    border: 1px dashed #ddd3c3;
    border-radius: 12px;
}}
QPushButton:hover {{ background: #faf6ee; border-color: #c8b79f; }}
QPushButton:pressed {{ background: #f0e9de; border-color: #b8a990; }}
QPushButton#primary {{
    background: {GREEN};
    color: white; border: 1px solid {GREEN}; border-radius: 11px;
    font-size: 15px; font-weight: 700; padding: 11px 28px;
}}
QPushButton#primary:hover {{
    background: {GREEN_HOVER};
    border-color: {GREEN_HOVER};
}}
QPushButton#primary:pressed {{ background: {GREEN_PRESSED}; border-color: {GREEN_PRESSED}; }}
QPushButton#outline {{
    background: transparent;
    border: 1px solid {GREEN};
    color: {GREEN};
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 600;
}}
QPushButton#outline:hover {{ background: #eef6ea; border-color: #3a6d3e; }}
QPushButton#presetCard {{
    background: #fffdf8;
    color: {INK};
    border: 2px solid #d8cdbc;
    border-radius: 14px;
    padding: 15px 13px;
    min-height: 68px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#presetCard:hover {{
    background: #fbf8f0;
    border-color: #9db092;
}}
QPushButton#presetCard:checked {{
    background: #e4ebdd;
    color: #355f3a;
    border: 2px solid {GREEN};
}}
QPushButton#linkButton {{
    border: 0; background: transparent; color: {GREEN};
    font-weight: 600; padding: 6px 10px; border-radius: 6px;
}}
QPushButton#linkButton:hover {{ background: #eef6ea; color: #3a6d3e; }}
QPushButton:disabled {{ color: #99958d; background: #ece7de; border-color: #d2cbc0; }}
QPushButton#danger {{ color: #8a6524; }}
QPushButton#flat {{ border: 0; background: transparent; padding: 5px; }}
QPushButton#accordionButton {{
    border: 0; background: transparent; text-align: left; padding: 8px 12px;
    font-size: 14px; font-weight: 600;
}}
QPushButton#accordionButton:hover {{ background: rgba(196, 171, 131, 0.12); }}
QWidget#accordionHeader {{ border-radius: 10px; }}
QWidget#accordionHeader:hover {{ background: rgba(196, 171, 131, 0.14); }}
QLabel#accordionSummary {{ color: #8a857a; font-size: 11px; }}
QLabel#brand {{ font-size: 22px; font-weight: 700; padding: 4px 7px; border-radius: 8px; }}
QLabel#brand:hover {{ background: #eee7d9; color: #365f3a; }}
QLabel#title {{ font-size: 16px; font-weight: 600; }}
QLabel#sectionTitle {{
    color: {INK};
    font-size: 24px; font-weight: 800; /* Heavy/Bold for page titles per design tokens */
    padding: 0;
}}
QLabel#muted {{ color: {MUTED}; font-size: 12px; font-weight: 500; }}
QLabel#statusGood {{ color: {GREEN}; font-weight: 600; }}
QLabel#statusWarn {{ color: {AMBER}; font-weight: 600; }}
QLabel#statusBad {{ color: {CORAL}; font-weight: 700; }}
QProgressBar {{
    background: #e4dccf; border: 0; border-radius: 7px; height: 14px; text-align: center;
}}
QProgressBar::chunk {{ background: {GREEN}; border-radius: 7px; }}
QScrollArea, QWidget#qt_scrollarea_viewport, QWidget#settingsPage {{
    border: 0; background: {IVORY};
}}
QScrollBar:vertical {{
    background: #eee7dc; width: 10px; margin: 0; border-radius: 5px;
}}
QScrollBar::handle:vertical {{
    background: #b9ad9d; min-height: 36px; border-radius: 5px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
"""


class BrandLabel(QLabel):
    hover_entered = Signal()
    hover_left = Signal()

    def enterEvent(self, event):
        self.hover_entered.emit()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_left.emit()
        super().leaveEvent(event)


class SwitchControl(QAbstractButton):
    """Accessible animated switch that keeps QAbstractButton's checked API."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(34)
        self._hovered = False
        self._progress = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(150)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._set_progress)
        self.toggled.connect(self._animate_to_state)
        self.setAccessibleName(text)

    def sizeHint(self):
        width = 62 + self.fontMetrics().horizontalAdvance(self.text())
        return QSize(max(155, width), 36)

    def _set_progress(self, value):
        self._progress = float(value)
        self.update()

    def _animate_to_state(self, checked: bool):
        target = 1.0 if checked else 0.0
        if not self.isVisible():
            self._set_progress(target)
            return
        self._animation.stop()
        self._animation.setStartValue(self._progress)
        self._animation.setEndValue(target)
        self._animation.start()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#fff9ef"))
            painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 8, 8)

        track = QRectF(2, (self.height() - 24) / 2, 44, 24)
        if self.isChecked():
            fill, edge, thumb = QColor("#dcebdc"), QColor(GREEN), QColor(GREEN)
        else:
            fill, edge, thumb = QColor("#eee9df"), QColor("#aaa69d"), QColor("#7f7c75")
        if not self.isEnabled():
            fill, edge, thumb = QColor("#efede8"), QColor("#d2cec6"), QColor("#bcb8b0")
        elif self._hovered:
            edge = QColor(AMBER)
        painter.setPen(QPen(edge, 1.4))
        painter.setBrush(fill)
        painter.drawRoundedRect(track, 12, 12)

        knob_x = 5 + self._progress * 20
        knob = QRectF(knob_x, track.y() + 3, 18, 18)
        painter.setPen(QPen(QColor("#ffffff"), 1))
        painter.setBrush(thumb)
        painter.drawEllipse(knob)

        font = painter.font()
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(INK if self.isEnabled() else "#99958d"))
        painter.drawText(QRectF(58, 0, self.width() - 58, self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            focus_pen = QPen(QColor(AMBER), 1)
            focus_pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(focus_pen)
            painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 8, 8)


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


# Global registry: ensure at most one project popup is open at any time.
_active_combo_popup: "_ComboPopup | None" = None


class _ComboPopup(QFrame):
    """Project-owned popup; never creates Qt's black private combo container.

    Rules (per user spec):
    - Click same trigger → toggle (close if open)
    - Click outside popup → close
    - Click another trigger → close current first (no re-animate of old), then open new
    - Never replay the open animation for the same popup while it is already showing
    - Only one popup of this kind open globally
    """

    def __init__(self, combo):
        super().__init__(
            combo,
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.combo = combo
        self.setObjectName("comboPopupWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setAutoFillBackground(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.listing = QListWidget(self)
        self.listing.setObjectName("comboPopupList")
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.listing.verticalScrollBar().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        layout.addWidget(self.listing)
        self.listing.itemClicked.connect(self._choose_item)
        self.listing.itemActivated.connect(self._choose_item)
        self._animation = None
        self._outside_filter_installed = False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        global _active_combo_popup
        if _active_combo_popup is self:
            _active_combo_popup = None
        super().closeEvent(event)

    def eventFilter(self, obj, event):
        # Close when user clicks anywhere outside the popup.
        # IMPORTANT: Do NOT swallow the click. If user clicked another combo trigger,
        # we must let the event propagate so that trigger can open its own popup.
        if event.type() == QEvent.Type.MouseButtonPress and self.isVisible():
            try:
                gp = event.globalPosition().toPoint()
            except Exception:
                gp = event.globalPos()
            popup_rect = self.geometry()
            if not popup_rect.contains(self.mapFromGlobal(gp)):
                # If the press is on our owning combo's rect, set a one-shot suppression
                # so that the same press does not cause an immediate re-open.
                try:
                    cgeo = self.combo.geometry()
                    combo_global = QRect(self.combo.mapToGlobal(cgeo.topLeft()), cgeo.size())
                except Exception:
                    combo_global = QRect()
                if combo_global.contains(gp):
                    try:
                        self.combo._suppress_show_until_click_release = True
                    except Exception:
                        pass
                # Hide without consuming the event → other widgets (e.g., another combo) can react.
                self.hide()
                # return False to let Qt deliver the press to the target widget.
                return False
        return super().eventFilter(obj, event)

    def _apply_mask(self):
        self.clearMask()

    def _choose_item(self, item):
        index = int(item.data(Qt.ItemDataRole.UserRole))
        self.combo.setCurrentIndex(index)
        self.combo.activated.emit(index)
        self.combo.textActivated.emit(self.combo.itemText(index))
        self.hide()

    def rebuild(self):
        self.listing.clear()
        model = self.combo.model()
        for index in range(self.combo.count()):
            item = QListWidgetItem(
                self.combo.itemIcon(index),
                self.combo.itemText(index),
            )
            item.setData(Qt.ItemDataRole.UserRole, index)
            model_index = model.index(index, self.combo.modelColumn())
            if not model.flags(model_index) & Qt.ItemFlag.ItemIsEnabled:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            item.setSizeHint(QSize(0, 40))
            self.listing.addItem(item)
        self.listing.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if self.combo.count() <= self.combo.maxVisibleItems()
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        if self.combo.currentIndex() >= 0:
            self.listing.setCurrentRow(self.combo.currentIndex())

    def _target_geometry(self):
        screen = self.combo.screen().availableGeometry()
        metrics = self.combo.fontMetrics()
        content_width = max(
            (metrics.horizontalAdvance(self.combo.itemText(i)) for i in range(self.combo.count())),
            default=0,
        )
        width = min(max(self.combo.width(), content_width + 64), screen.width() - 20)
        visible = min(max(1, self.combo.maxVisibleItems()), max(1, self.combo.count()))
        height = min(visible * 40 + 10, screen.height() - 20)
        below = self.combo.mapToGlobal(self.combo.rect().bottomLeft()) + QPointF(0, 5).toPoint()
        x = min(max(screen.left() + 5, below.x()), screen.right() - width - 5)
        y = below.y()
        if y + height > screen.bottom() - 5:
            above = self.combo.mapToGlobal(self.combo.rect().topLeft()).y() - height - 5
            y = max(screen.top() + 5, above)
        return QRect(x, y, width, height)

    def _stop_animation(self):
        if self._animation is not None:
            try:
                self._animation.stop()
            except Exception:
                pass
            self._animation = None

    def _immediate_hide(self):
        """Hide without playing any close animation; used when another trigger takes over."""
        self._stop_animation()
        self.hide()

    def hide(self):
        # Ensure animation is stopped and global registry is cleared on any hide path.
        self._stop_animation()
        global _active_combo_popup
        if _active_combo_popup is self:
            _active_combo_popup = None
        app = QApplication.instance()
        if app is not None and self._outside_filter_installed:
            app.removeEventFilter(self)
            self._outside_filter_installed = False
        super().hide()

    def show_animated(self):
        global _active_combo_popup
        # If a different popup is currently active, close it immediately (no re-animate of the old one).
        if _active_combo_popup is not None and _active_combo_popup is not self:
            try:
                if _active_combo_popup.isVisible():
                    _active_combo_popup._immediate_hide()
            except Exception:
                pass
            _active_combo_popup = None

        # Guard: if THIS popup is already visible, do not replay the open animation.
        if self.isVisible():
            # Ensure it is on top and focused, but do not restart geometry/opacity animation.
            try:
                self.raise_()
                self.listing.setFocus(Qt.FocusReason.PopupFocusReason)
            except Exception:
                pass
            _active_combo_popup = self
            return

        self.rebuild()
        if not self.listing.count():
            return
        app = QApplication.instance()
        if app is not None and not self._outside_filter_installed:
            app.installEventFilter(self)
            self._outside_filter_installed = True
        final_rect = self._target_geometry()
        self.setGeometry(final_rect)
        self.setWindowOpacity(1.0)
        self.show()
        self.setVisible(True)
        self.raise_()
        self.listing.setFocus(Qt.FocusReason.PopupFocusReason)
        _active_combo_popup = self


class FramelessPopupCombo(QComboBox):
    """Combo box backed by the project-owned rounded popup.

    Toggle/close semantics:
    - Click trigger while closed → open (animated once)
    - Click trigger while open → close (no re-animate)
    - Click outside → close (handled by popup's eventFilter)
    - Click another trigger → previous is closed immediately without animation replay
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._popup = _ComboPopup(self)
        self._suppress_show_until_click_release = False

    def showPopup(self):
        # If a suppression flag was set by the popup's outside-click filter
        # (user clicked on THIS combo's rect while it was open), eat this show.
        if getattr(self, "_suppress_show_until_click_release", False):
            self._suppress_show_until_click_release = False
            return
        if self._popup.isVisible():
            self._popup.hide()
            return
        self._popup.show_animated()

    def hidePopup(self):
        self._popup.hide()

    def mouseReleaseEvent(self, event):
        # Clear any one-shot suppression on release so next independent click works.
        if getattr(self, "_suppress_show_until_click_release", False):
            self._suppress_show_until_click_release = False
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        # 页面滚动时，鼠标悬停在下拉框上不应误改语言、人数、覆盖策略或模型。
        # 选项只允许通过点击弹层修改；忽略后父级滚动区域仍可接管滚轮。
        event.ignore()


class EditableHistoryCombo(FramelessPopupCombo):
    """Editable combo with an explicit, reliable history dropdown affordance."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(9)
        self.setMinimumHeight(42)
        self.lineEdit().setClearButtonEnabled(True)
        self._history_action = self.lineEdit().addAction(
            _icon("fa5s.chevron-down", "#5f625c"),
            QLineEdit.ActionPosition.TrailingPosition,
        )
        self._history_action.setToolTip("展开历史记录与内置游戏")
        self._history_action.triggered.connect(self.showPopup)
        self.setStyleSheet("QComboBox::drop-down { width: 0px; border: 0; }")

    def setPlaceholderText(self, text: str):
        self.lineEdit().setPlaceholderText(text)


class AnimatedButton(QPushButton):
    """Native button with restrained hover feedback for the flat warm theme."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._motion_shadow = QGraphicsDropShadowEffect(self)
        self._motion_shadow.setBlurRadius(0)
        self._motion_shadow.setOffset(0, 0)
        self._motion_shadow.setColor(QColor(54, 50, 42, 0))
        self.setGraphicsEffect(self._motion_shadow)
        self._blur_motion = QPropertyAnimation(self._motion_shadow, b"blurRadius", self)
        self._offset_motion = QPropertyAnimation(self._motion_shadow, b"offset", self)
        self._color_motion = QPropertyAnimation(self._motion_shadow, b"color", self)
        for animation in (self._blur_motion, self._offset_motion, self._color_motion):
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _animate_elevation(self, blur: float, offset_y: float, alpha: int, duration: int):
        # Reference surfaces are almost shadowless.  Motion remains perceptible
        # without turning every control into a floating SaaS button.
        blur = min(blur, 8)
        offset_y = min(offset_y, 1)
        alpha = min(alpha, 30)
        if self.objectName() in {"flat", "accordionButton"}:
            blur = min(blur, 4)
            alpha = min(alpha, 18)
        targets = (
            (self._blur_motion, self._motion_shadow.blurRadius(), blur),
            (self._offset_motion, self._motion_shadow.offset(), QPointF(0, offset_y)),
            (self._color_motion, self._motion_shadow.color(), QColor(54, 50, 42, alpha)),
        )
        for animation, start, end in targets:
            animation.stop()
            animation.setDuration(duration)
            animation.setStartValue(start)
            animation.setEndValue(end)
            animation.start()

    def enterEvent(self, event):
        if self.isEnabled():
            self._animate_elevation(8, 1, 28, 160)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_elevation(0, 0, 0, 160)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._animate_elevation(3, 0, 20, 75)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self.isEnabled() and self.underMouse():
            self._animate_elevation(8, 1, 28, 140)
        else:
            self._animate_elevation(0, 0, 0, 130)


class WindowTitleBar(QFrame):
    """Native-looking window controls without a native, dark title strip.

    Keeping this small bar inside ``appHeader`` gives the desktop shell one
    visual surface while retaining the expected move/minimize/maximize/close
    behaviour for a Windows tool.
    """

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._window = window
        self._drag_offset: QPoint | None = None
        self.setObjectName("windowTitleBar")
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 1, 8, 1)
        row.setSpacing(4)
        # The product brand belongs to the main header below.  Keeping the
        # draggable chrome intentionally quiet prevents a duplicate wordmark
        # while the title bar still reads as part of the same warm surface.
        self.title = QLabel("2ByteASR · 智能游戏字幕工作台")
        self.title.setObjectName("windowChromeTitle")
        self.title.hide()
        row.addStretch(1)

        self.minimize_button = self._control_button(
            "fa5s.minus", "最小化", self._window.showMinimized
        )
        self.maximize_button = self._control_button(
            "fa5s.square", "最大化", self.toggle_maximized
        )
        self.close_button = self._control_button(
            "fa5s.times", "关闭", self._window.close, close=True
        )
        row.addWidget(self.minimize_button)
        row.addWidget(self.maximize_button)
        row.addWidget(self.close_button)

    def _control_button(self, icon_name: str, tooltip: str, callback, *, close: bool = False):
        button = QPushButton()
        button.setObjectName("windowControlClose" if close else "windowControl")
        button.setIcon(_icon(icon_name, INK))
        button.setIconSize(QSize(12, 12))
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    def set_title(self, text: str):
        self.title.setText(text)

    def toggle_maximized(self):
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()
        self.sync_window_state()

    def sync_window_state(self):
        maximized = self._window.isMaximized()
        self.maximize_button.setIcon(
            _icon("fa5s.compress-alt" if maximized else "fa5s.square", INK)
        )
        self.maximize_button.setToolTip("还原窗口" if maximized else "最大化")
        self.maximize_button.setAccessibleName(self.maximize_button.toolTip())

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            global_pos = event.globalPosition().toPoint()
            if self._window.isMaximized():
                ratio = event.position().x() / max(1, self.width())
                normal = self._window.normalGeometry()
                self._window.showNormal()
                self._drag_offset = QPoint(
                    int(normal.width() * ratio),
                    max(8, int(event.position().y())),
                )
                self._window.move(global_pos - self._drag_offset)
            else:
                self._drag_offset = global_pos - self._window.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)


class _NativeResizeHandle(QWidget):
    """Thin edge overlay that delegates resizing to the window manager."""

    def __init__(self, owner: QWidget, edges: Qt.Edge, cursor: Qt.CursorShape):
        super().__init__(owner)
        self.owner = owner
        self.edges = edges
        self.setCursor(cursor)
        self.setMouseTracking(True)
        self.setStyleSheet("background: transparent; border: 0;")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.owner.isMaximized():
            handle = self.owner.windowHandle()
            if handle is not None and handle.startSystemResize(self.edges):
                event.accept()
                return
        super().mousePressEvent(event)


class SpringDialog(QDialog):
    """Solid warm dialog base.

    - Native background must be warm (IVORY/PARCHMENT) from creation through first paint.
    - No geometry/entrance animation (caused twitch).
    - Early palette + stylesheet + explicit fill in paintEvent.
    - Keep cache/reuse and deferred content population for perf.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._modal_backdrop = None
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        # Solid warm from birth: palette + autofill + explicit paint. OpaquePaintEvent tells Qt we cover every pixel.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(IVORY))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(INK))
        self.setPalette(palette)
        try:
            self.setStyleSheet(APP_QSS)
        except Exception:
            pass

    def paintEvent(self, event):
        # Guarantee the entire client area (including any native surround) is warm from the first frame.
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(IVORY))
        super().paintEvent(event)

    def showEvent(self, event):
        apply_ui_language(self, current_language())
        parent = self.parentWidget()
        if parent is not None and self._modal_backdrop is None:
            host = parent.window()
            backdrop = QFrame(host)
            backdrop.setObjectName("modalBackdrop")
            backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            backdrop.setAutoFillBackground(False)
            backdrop.setStyleSheet("background: rgba(47, 44, 38, 105); border: 0;")
            backdrop.setGeometry(host.rect())
            def _close_on_backdrop(_e):
                try:
                    self.reject()
                except Exception:
                    self.close()
            backdrop.mousePressEvent = _close_on_backdrop
            backdrop.show()
            backdrop.raise_()
            self._modal_backdrop = backdrop
        super().showEvent(event)
        # Force solid warm fill on the very first frame. No black client allowed.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.update()

    def hideEvent(self, event):
        if self._modal_backdrop is not None:
            try:
                self._modal_backdrop.hide()
                self._modal_backdrop.deleteLater()
            except Exception:
                pass
            self._modal_backdrop = None
        super().hideEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)


class CompletionDialog(SpringDialog):
    """Theme-stable completion card that does not inherit native dark dialogs."""

    _VISUALS = {
        QMessageBox.Icon.Information: (GREEN, "#edf5e9", "fa5s.check", "处理完成"),
        QMessageBox.Icon.Warning: (AMBER, "#fff5df", "fa5s.exclamation", "任务提醒"),
        QMessageBox.Icon.Critical: (CORAL, "#fff0eb", "fa5s.exclamation", "需要处理"),
    }

    def __init__(self, title: str, message: str, icon, details: str = "", parent=None):
        super().__init__(parent)
        self.accent, self.tint, icon_name, badge_text = self._VISUALS.get(
            icon,
            self._VISUALS[QMessageBox.Icon.Information],
        )
        self.setObjectName("completionDialog")
        self.setWindowTitle(f"2ByteASR｜{title}")
        self.setWindowIcon(_app_icon())
        self.setModal(True)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(480)
        self.setMaximumWidth(580)
        self.setSizeGripEnabled(False)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 22, 22, 22)
        outer.setSpacing(0)

        self.card = QFrame()
        self.card.setObjectName("completionCard")
        self.card.setStyleSheet(
            f"QFrame#completionCard {{ background: {SURFACE}; border: 1px solid {LINE}; "
            "border-radius: 22px; }}"
        )
        outer.addWidget(self.card)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(24, 20, 24, 22)
        card_layout.setSpacing(17)

        header = QHBoxLayout()
        header.setSpacing(9)
        brand_icon = QLabel()
        brand_icon.setFixedSize(30, 30)
        brand_icon.setPixmap(_app_icon().pixmap(QSize(30, 30)))
        brand_icon.setStyleSheet("border: 0; background: transparent;")
        header.addWidget(brand_icon)

        brand = QLabel("2ByteASR")
        brand.setStyleSheet(f"color: {INK}; font-size: 15px; font-weight: 800; border: 0;")
        header.addWidget(brand)
        header.addSpacing(4)

        self.status_badge = QLabel(badge_text)
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setStyleSheet(
            f"color: {self.accent}; background: {self.tint}; border: 1px solid {self.accent}; "
            "border-radius: 11px; padding: 3px 10px; font-size: 11px; font-weight: 800;"
        )
        header.addWidget(self.status_badge)
        header.addStretch(1)

        close_button = AnimatedButton("×")
        close_button.setObjectName("flat")
        close_button.setAccessibleName("关闭提示")
        close_button.setToolTip("关闭")
        close_button.setFixedSize(32, 32)
        close_button.setStyleSheet(
            f"QPushButton {{ color: {MUTED}; background: transparent; border: 0; "
            "border-radius: 16px; font-size: 22px; font-weight: 500; padding: 0; }}"
            f"QPushButton:hover {{ color: {INK}; background: {PARCHMENT}; }}"
            "QPushButton:pressed { background: #e8dfd0; }"
        )
        close_button.clicked.connect(self.reject)
        header.addWidget(close_button)
        card_layout.addLayout(header)

        body = QHBoxLayout()
        body.setContentsMargins(2, 0, 2, 0)
        body.setSpacing(18)
        icon_well = QLabel()
        icon_well.setFixedSize(72, 72)
        icon_well.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_well.setPixmap(_icon(icon_name, self.accent).pixmap(QSize(34, 34)))
        icon_well.setStyleSheet(
            f"background: {self.tint}; border: 2px solid {self.accent}; border-radius: 36px;"
        )
        body.addWidget(icon_well, 0, Qt.AlignmentFlag.AlignTop)

        copy = QVBoxLayout()
        copy.setSpacing(7)
        self.title_label = QLabel(title)
        self.title_label.setWordWrap(True)
        self.title_label.setStyleSheet(
            f"color: {INK}; font-size: 22px; font-weight: 900; border: 0; background: transparent;"
        )
        copy.addWidget(self.title_label)
        self.message_label = QLabel(message)
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.message_label.setStyleSheet(
            f"color: {MUTED}; font-size: 14px; border: 0; background: transparent;"
        )
        copy.addWidget(self.message_label)
        body.addLayout(copy, 1)
        card_layout.addLayout(body)

        self.details_label = QLabel(details)
        self.details_label.setWordWrap(True)
        self.details_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details_label.setVisible(bool(details))
        self.details_label.setStyleSheet(
            f"color: {INK}; background: {self.tint}; border: 1px solid {LINE}; border-radius: 12px; "
            "padding: 10px 12px; font-size: 12px;"
        )
        card_layout.addWidget(self.details_label)

        footer = QHBoxLayout()
        footer.setSpacing(12)
        hint = QLabel("任务结果已同步到工作台")
        hint.setStyleSheet(f"color: {MUTED}; font-size: 11px; border: 0; background: transparent;")
        footer.addWidget(hint)
        footer.addStretch(1)
        self.confirm_button = AnimatedButton("知道了")
        self.confirm_button.setDefault(True)
        self.confirm_button.setMinimumSize(112, 42)
        self.confirm_button.setStyleSheet(
            f"QPushButton {{ color: white; background: {self.accent}; border: 1px solid {self.accent}; "
            "border-radius: 12px; padding: 8px 22px; font-size: 14px; font-weight: 800; }}"
            "QPushButton:hover { background: #3f7042; border-color: #3f7042; }"
            "QPushButton:pressed { background: #355f38; border-color: #355f38; padding-top: 10px; }"
        )
        if self.accent != GREEN:
            hover = "#ad7629" if self.accent == AMBER else "#bb5d48"
            pressed = "#92601f" if self.accent == AMBER else "#9f4d3c"
            self.confirm_button.setStyleSheet(
                f"QPushButton {{ color: white; background: {self.accent}; border: 1px solid {self.accent}; "
                "border-radius: 12px; padding: 8px 22px; font-size: 14px; font-weight: 800; }}"
                f"QPushButton:hover {{ background: {hover}; border-color: {hover}; }}"
                f"QPushButton:pressed {{ background: {pressed}; border-color: {pressed}; padding-top: 10px; }}"
            )
        self.confirm_button.clicked.connect(self.accept)
        footer.addWidget(self.confirm_button)
        card_layout.addLayout(footer)

        self._fade_in = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_in.setDuration(190)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(1.0)
        self._fade_in.setEasingCurve(QEasingCurve.Type.OutCubic)
        apply_ui_language(self)

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.window().frameGeometry().center())
            self.move(geometry.topLeft())
        self.setWindowOpacity(0.0)
        self._fade_in.stop()
        self._fade_in.start()
        self.confirm_button.setFocus(Qt.FocusReason.ActiveWindowFocusReason)


class SignalTextStream:
    """Tee text written by the pipeline to both the GUI and the original console."""

    def __init__(self, signal, level: str, fallback=None):
        self.signal = signal
        self.level = level
        self.fallback = fallback
        self._buffer = ""
        self._lock = threading.RLock()

    @property
    def encoding(self):
        return "utf-8"

    def isatty(self):
        return False

    def writable(self):
        return True

    def write(self, value):
        text = str(value or "")
        if not text:
            return 0
        with self._lock:
            if self.fallback is not None:
                try:
                    self.fallback.write(text)
                except Exception:
                    pass
            self._buffer += text.replace("\r\n", "\n").replace("\r", "\n")
            lines = self._buffer.split("\n")
            self._buffer = lines.pop()
            for line in lines:
                if line.strip():
                    self.signal.emit(line, self.level)
        return len(text)

    def flush(self):
        with self._lock:
            if self._buffer.strip():
                self.signal.emit(self._buffer, self.level)
            self._buffer = ""
            if self.fallback is not None:
                try:
                    self.fallback.flush()
                except Exception:
                    pass


class ProgressPhaseCard(QFrame):
    """Compact cartoon-like phase card with explicit pending/active/done states."""

    def __init__(self, icon_name: str, title: str, subtitle: str, accent: str):
        super().__init__()
        self.setObjectName("phaseCard")
        self.icon_name = icon_name
        self.accent = accent
        self.setMinimumHeight(84)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 11, 12, 11)
        layout.setSpacing(10)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(42, 42)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_label)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 800;")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("muted")
        self.state_label = QLabel("等待")
        self.state_label.setStyleSheet("font-size: 11px; font-weight: 700;")
        text_layout.addWidget(self.title_label)
        text_layout.addWidget(self.subtitle_label)
        text_layout.addWidget(self.state_label)
        layout.addLayout(text_layout, 1)
        self._state = ""
        self._pulse_light = False
        self._pulse = QTimer(self)
        self._pulse.setInterval(900)
        self._pulse.setTimerType(Qt.TimerType.CoarseTimer)
        self._pulse.timeout.connect(self._toggle_active_pulse)
        self.set_state("pending")

    def _paint_active(self, background: QColor):
        if self._state != "active":
            return
        color = background.name()
        self.setStyleSheet(
            f"QFrame#phaseCard {{ background: {color}; border: 2px solid {self.accent}; "
            "border-radius: 17px; }}"
        )

    def _toggle_active_pulse(self):
        self._pulse_light = not self._pulse_light
        self._paint_active(QColor("#fff9ef" if self._pulse_light else "#ffe7b9"))

    def set_state(self, state: str):
        if state == self._state:
            return
        self._state = state
        palettes = {
            "pending": ("#fffdf8", "#d8cdbc", "#8b8a84", "等待"),
            "active": ("#fff5df", self.accent, self.accent, "进行中"),
            "done": ("#edf5e9", "#8eb08b", GREEN, "已完成"),
            "failed": ("#fff0eb", CORAL, CORAL, "需处理"),
        }
        background, border, icon_color, label = palettes.get(state, palettes["pending"])
        self.setStyleSheet(
            f"QFrame#phaseCard {{ background: {background}; border: 1px solid {border}; "
            "border-radius: 17px; }}"
        )
        self.icon_label.setPixmap(_icon(self.icon_name, icon_color).pixmap(QSize(25, 25)))
        self.icon_label.setStyleSheet(
            f"background: #fffdf8; border: 2px solid {icon_color}; border-radius: 21px;"
        )
        self.state_label.setText(label)
        self.state_label.setStyleSheet(f"color: {icon_color}; font-size: 11px; font-weight: 800;")
        if state == "active":
            self._pulse_light = False
            self._pulse.start()
        else:
            self._pulse.stop()


class RunningIndicator(QLabel):
    """Small animated status pill that remains readable without relying on motion."""

    def __init__(self, parent=None):
        super().__init__("运行中", parent)
        self._step = 0
        self._running = False
        self.setStyleSheet(
            f"background:#fff2d7; color:{AMBER}; border:1px solid #e7c27f; "
            "border-radius:11px; padding:4px 10px; font-size:11px; font-weight:800;"
        )
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(320)
        self._timer.timeout.connect(self._tick)

    def _tick(self):
        self._step = (self._step + 1) % 4
        self.setText("运行中" + " ·" * self._step)

    def set_running(self, running: bool):
        running = bool(running)
        if running == self._running:
            return
        self._running = running
        if running:
            self._timer.start()
            self._tick()
        else:
            self._timer.stop()
            self._step = 0
            self.setText("阶段衔接")


class TaskEventCard(QFrame):
    """Rounded, glanceable representation of one structured pipeline event."""

    ICONS = {
        "准备": "fa5s.hourglass-start",
        "开始": "fa5s.play",
        "完成": "fa5s.check",
        "失败": "fa5s.exclamation",
        "缓存": "fa5s.database",
        "并行": "fa5s.project-diagram",
        "批次": "fa5s.layer-group",
        "素材": "fa5s.file-video",
        "取消": "fa5s.stop",
        "自愈": "fa5s.shield-alt",
    }

    def __init__(self, badge: str, message: str, color: str, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(48)
        self.setStyleSheet(
            f"QFrame {{ background:#fffdf8; border:1px solid #e4dac9; border-radius:13px; }}"
            f"QLabel#eventIcon {{ background:{color}; border:0; border-radius:10px; }}"
            f"QLabel#eventBadge {{ color:{color}; border:0; font-size:11px; font-weight:800; }}"
            f"QLabel#eventMessage {{ color:{INK}; border:0; font-size:12px; }}"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 7, 10, 7)
        row.setSpacing(9)
        icon = QLabel()
        icon.setObjectName("eventIcon")
        icon.setFixedSize(28, 28)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(_icon(self.ICONS.get(badge, "fa5s.circle"), "#ffffff").pixmap(QSize(12, 12)))
        row.addWidget(icon)
        text = QVBoxLayout()
        text.setSpacing(0)
        badge_label = QLabel(str(badge))
        badge_label.setObjectName("eventBadge")
        message_label = QLabel(str(message))
        message_label.setObjectName("eventMessage")
        message_label.setWordWrap(True)
        text.addWidget(badge_label)
        text.addWidget(message_label)
        row.addLayout(text, 1)


class FlowStage(QWidget):
    def __init__(self, icon_name: str, title: str, subtitle: str, color: str):
        super().__init__()
        self.color = color
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(50, 50)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setPixmap(_icon(icon_name, color).pixmap(QSize(31, 31)))
        self.icon_label.setStyleSheet(
            f"border: 2px solid {color}; border-radius: 25px; background: #fffdf8;"
        )
        self.title_label = QLabel(title)
        self.title_label.setObjectName("title")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("muted")
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self.title_label)
        text.addWidget(self.subtitle_label)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self.icon_label)
        layout.addLayout(text)

    def set_state(self, state: str):
        opacity = "1.0" if state in {"active", "done"} else "0.68"
        fill = "#edf5ed" if state == "done" else ("#fff8e9" if state == "active" else "#fffdf8")
        self.setStyleSheet(f"opacity: {opacity};")
        self.icon_label.setStyleSheet(
            f"border: 2px solid {self.color}; border-radius: 25px; background: {fill};"
        )


class WorkflowStrip(QFrame):
    hover_entered = Signal()
    hover_left = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("workflow")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 10, 18, 15)
        outer.setSpacing(7)
        ribbon = QLabel("  字幕生成流程  ")
        ribbon.setObjectName("sectionTitle")
        # P0: keep height minimal but let width breathe; CN text must not truncate.
        ribbon.setMinimumHeight(28)
        ribbon.setMaximumWidth(220)
        outer.addWidget(ribbon, 0, Qt.AlignmentFlag.AlignLeft)
        row = QHBoxLayout()
        row.setSpacing(17)
        specs = [
            ("fa5s.wave-square", "本地识别", "语音转写", GREEN),
            ("fa5s.pen-nib", "字幕校对", "识别错误修正", AMBER),
            ("fa5s.comment-alt", "全文断句", "添加标点与分句", BLUE),
            ("fa5s.file-export", "导出", "生成字幕文件", CORAL),
        ]
        self.stages = []
        for index, spec in enumerate(specs):
            stage = FlowStage(*spec)
            self.stages.append(stage)
            row.addWidget(stage, 1)
            if index < len(specs) - 1:
                arrow = QLabel()
                arrow.setPixmap(_icon("fa5s.arrow-right", "#99978f").pixmap(QSize(22, 22)))
                row.addWidget(arrow)
        outer.addLayout(row)
        self.set_active(0)

    def enterEvent(self, event):
        self.hover_entered.emit()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_left.emit()
        super().leaveEvent(event)

    def set_active(self, index: int, finished: bool = False):
        for stage_index, stage in enumerate(self.stages):
            if finished or stage_index < index:
                state = "done"
            elif stage_index == index:
                state = "active"
            else:
                state = "pending"
            stage.set_state(state)


class MediaPickCard(QFrame):
    """Whole local-media card is one accessible pick/drop target."""

    activated = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mediaRow")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("选择本地视频或音频")
        self.setAccessibleDescription("按回车或空格打开文件选择，也可以把文件拖到这里")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint()) if hasattr(event, "position") else self.childAt(event.pos())
            button = child
            while button is not None and not isinstance(button, QAbstractButton):
                button = button.parentWidget() if button is not self else None
                if button is self:
                    button = None
                    break
            if button is None:
                self.activated.emit()
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activated.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class CollapsibleFrame(QFrame):
    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        icon_name: str,
        summary: str = "",
        expanded: bool = False,
        action_text: str = "",
    ):
        super().__init__()
        self.setObjectName("accordion")
        self._expanded = bool(expanded)
        # B3：整行都是 hit target。header 自身接收空白区/摘要点击，
        # title/chevron 子按钮 accept 自己的事件不会冒泡，天然单次 toggle。
        self.header = QWidget()
        self.header.setObjectName("accordionHeader")
        self.header.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.header.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.header.mousePressEvent = lambda event: (
            self.set_expanded(not self._expanded) if event.button() == Qt.MouseButton.LeftButton else None
        )
        self.header.keyPressEvent = lambda event: (
            self.set_expanded(not self._expanded)
            if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Space)
            else QWidget.keyPressEvent(self.header, event)
        )
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(8, 2, 8, 2)
        header_layout.setSpacing(10)
        self.title_button = AnimatedButton(title)
        self.title_button.setObjectName("accordionButton")
        self.title_button.setIcon(_icon(icon_name))
        self.title_button.setIconSize(QSize(21, 21))
        self.title_button.clicked.connect(lambda: self.set_expanded(not self._expanded))
        header_layout.addWidget(self.title_button)
        header_layout.addStretch(1)
        self.summary_label = QLabel(summary)
        self.summary_label.setObjectName("accordionSummary")
        self.summary_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.summary_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        header_layout.addWidget(self.summary_label)
        if action_text:
            self.action_button = AnimatedButton(action_text)
            self.action_button.clicked.connect(lambda: self.set_expanded(True))
            header_layout.addWidget(self.action_button)
        else:
            self.action_button = None
        self.chevron = AnimatedButton()
        self.chevron.setObjectName("flat")
        self.chevron.setFixedSize(30, 30)
        self.chevron.clicked.connect(lambda: self.set_expanded(not self._expanded))
        header_layout.addWidget(self.chevron)
        self._title = title
        self._summary = summary
        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(16, 3, 16, 12)
        self.content_layout.setSpacing(8)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.content)
        self.animation = QPropertyAnimation(self.content, b"maximumHeight", self)
        self.animation.setDuration(180)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.set_expanded(expanded, animate=False)

    def set_summary(self, summary: str):
        self._summary = summary
        self._refresh_header()

    def _refresh_header(self):
        self.summary_label.setText(self._summary)
        icon_name = "fa5s.chevron-up" if self._expanded else "fa5s.chevron-down"
        self.chevron.setIcon(_icon(icon_name))
        self.chevron.setIconSize(QSize(14, 14))

    def set_expanded(self, expanded: bool, animate: bool = True):
        self._expanded = bool(expanded)
        # 留 6px 余量：不同系统字体度量差异会导致 sizeHint 低估、内容被截
        target = self.content.sizeHint().height() + 6 if expanded else 0
        self.content.setVisible(True)
        self.content.setMinimumHeight(0)
        if animate:
            self.animation.stop()
            self.animation.setStartValue(self.content.maximumHeight())
            self.animation.setEndValue(target)
            self.animation.start()
        else:
            self.content.setMaximumHeight(target)
        self._refresh_header()
        self.toggled.emit(bool(expanded))

    def showEvent(self, event):
        super().showEvent(event)
        # 首次显示后字体/布局已定型，重算展开高度，防止内容被截
        if self._expanded:
            self.content.setMaximumHeight(self.content.sizeHint().height() + 6)


class EndpointEditor(QFrame):
    def __init__(self, title: str, accent: str, stage: str, settings: dict):
        super().__init__()
        self.setObjectName("endpointCard")
        self.stage = stage
        self.accent = accent
        models = settings["models"]
        prefix = "polish" if stage == "polish" else "group"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 13)
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(f"color: {accent}; font-size: 15px; font-weight: 700;")
        layout.addWidget(self.title_label)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.provider = FramelessPopupCombo()
        for key, spec in PROVIDER_PRESETS.items():
            self.provider.addItem(spec["label"], key)
        current_provider = models.get(f"{prefix}_provider", "bailian")
        self.provider.setCurrentIndex(max(0, self.provider.findData(current_provider)))
        self.model = FramelessPopupCombo()
        self.model.setEditable(True)
        defaults = [
            "qwen3.7-flash-2026-07-15",
            "qwen3-max",
            "glm-5.2",
        ]
        self.model.addItems(defaults)
        self.model.setCurrentText(models.get(f"{prefix}_model", ""))
        self.base_url = QLineEdit(models.get(f"{prefix}_base_url", ""))
        self.endpoint_hint = QLabel()
        self.endpoint_hint.setObjectName("fieldHint")
        self.endpoint_hint.setWordWrap(True)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        # Provider-scoped key: read by (provider, base_url) so switching models keeps the key.
        prov = current_provider
        burl = normalize_base_url(models.get(f"{prefix}_base_url", ""))
        existing, source = read_api_key(prov, burl)
        # Legacy fallback is valid only for the historical Bailian preset.
        if not existing and prov in {"bailian", "dashscope"}:
            existing, source = resolve_api_key(stage)
        self.key.setPlaceholderText(f"已配置：{source}" if existing else "请输入 API Key")
        self.test_button = AnimatedButton("测试连接")
        self.status = QLabel("已配置" if existing else "未配置密钥")
        self.status.setObjectName("statusGood" if existing else "statusWarn")
        key_row = QHBoxLayout()
        key_row.addWidget(self.key, 1)
        key_row.addWidget(self.test_button)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status)
        status_row.addStretch(1)
        form.addRow("服务商预设", self.provider)
        form.addRow("模型名称", self.model)
        form.addRow("Base URL", self.base_url)
        form.addRow("", self.endpoint_hint)
        form.addRow("API 密钥", key_row)
        form.addRow("", status_row)
        layout.addLayout(form)
        self.provider.currentIndexChanged.connect(self._provider_or_url_changed)
        self.base_url.textChanged.connect(self._provider_or_url_changed)
        self.base_url.textChanged.connect(self._refresh_endpoint_hint)
        self.test_button.clicked.connect(self.test_connection)
        self._tester = None
        # remember last resolved provider+url to avoid wiping typed key on focus changes
        self._last_key_scope = (str(prov), str(burl))
        self._refresh_endpoint_hint()

    def _current_provider_base(self):
        prov = str(self.provider.currentData() or "custom")
        burl = normalize_base_url(self.base_url.text())
        return prov, burl

    def _refresh_endpoint_hint(self):
        base = normalize_base_url(self.base_url.text())
        self.endpoint_hint.setText(
            f"实际请求：{chat_completion_url(base)}" if base else "填写服务商的 Base URL，程序会自动补全 Chat Completions 路径。"
        )

    def refresh_secret_status(self):
        prov, burl = self._current_provider_base()
        existing, source = read_api_key(prov, burl)
        if not existing and prov in {"bailian", "dashscope"}:
            existing, source = resolve_api_key(self.stage)
        self.key.setPlaceholderText(f"已配置：{source}" if existing else "请输入 API Key")
        self.status.setObjectName("statusGood" if existing else "statusWarn")
        self.status.setText("密钥已保存" if existing else "尚未配置密钥")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _provider_or_url_changed(self):
        prov, burl = self._current_provider_base()
        # Load provider-scoped key for the new (provider, base). Do not overwrite if user has typed something new.
        existing, source = read_api_key(prov, burl)
        if not existing and prov in {"bailian", "dashscope"}:
            existing, source = resolve_api_key(self.stage)
        # If scope changed, update placeholder; if user already typed in this session, keep it.
        scope = (prov, burl)
        if scope != getattr(self, "_last_key_scope", None):
            self._last_key_scope = scope
            # Only reset placeholder text; do not clear an explicitly typed value.
            typed = self.key.text().strip()
            if not typed:
                self.key.setPlaceholderText(f"已配置：{source}" if existing else "请输入 API Key")
            # If nothing typed, show hint of existing for this provider/url.
            if not typed and existing:
                self.status.setObjectName("statusGood")
                self.status.setText("密钥已保存（此服务商）")
                self.status.style().unpolish(self.status)
                self.status.style().polish(self.status)

    def values(self) -> dict:
        return {
            "provider": str(self.provider.currentData()),
            "model": self.model.currentText().strip(),
            "base_url": normalize_base_url(self.base_url.text()),
            "key": self.key.text().strip(),
        }

    def test_connection(self):
        values = self.values()
        prov = str(self.provider.currentData() or "custom")
        burl = values.get("base_url", "")
        # Prefer provider-scoped key so switching models does not drop the credential.
        prov_key, _ = read_api_key(prov, burl) if 'read_api_key' in dir() else ("", "")
        legacy_key = resolve_api_key(self.stage)[0] if prov in {"bailian", "dashscope"} else ""
        key = values["key"] or prov_key or legacy_key
        endpoint = {
            **values,
            "api_key": key,
            "url": chat_completion_url(values["base_url"]),
        }
        try:
            validate_endpoint(endpoint, "当前模型")
        except RuntimeError as exc:
            self.status.setObjectName("statusWarn")
            self.status.setText(str(exc))
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
            return
        self.test_button.setEnabled(False)
        self.status.setText("正在测试…")
        self._tester = ConnectionTester(endpoint)
        self._tester.finished_status.connect(self._connection_finished)
        self._tester.start()

    def _connection_finished(self, ok: bool, message: str):
        self.test_button.setEnabled(True)
        self.status.setObjectName("statusGood" if ok else "statusWarn")
        self.status.setText(message)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)


def persist_ai_configuration(
    legacy,
    polish: dict,
    group: dict,
    *,
    unified: bool,
    share_key: bool,
    require_ready: bool,
    use_ai_grouping: bool = True,
) -> dict:
    """Validate and persist AI form values without requiring a subtitle run."""
    use_ai_grouping = bool(use_ai_grouping)
    unified = bool(unified and use_ai_grouping)
    polish = dict(group) if unified else dict(polish)
    group = dict(group)
    polish_key = str(polish.get("key", "") or "").strip()
    group_key = str(group.get("key", "") or "").strip()
    existing_polish_key = read_api_key(
        polish.get("provider", "custom"), polish.get("base_url", "")
    )[0]
    if not existing_polish_key and polish.get("provider") in {"bailian", "dashscope"}:
        existing_polish_key = resolve_api_key("polish")[0]
    existing_group_key = read_api_key(
        group.get("provider", "custom"), group.get("base_url", "")
    )[0]
    if not existing_group_key and group.get("provider") in {"bailian", "dashscope"}:
        existing_group_key = resolve_api_key("group")[0]
    effective_polish_key = (
        group_key or existing_group_key
        if unified
        else polish_key or existing_polish_key
    )
    effective_group_key = (
        polish_key
        if share_key and not unified and polish_key
        else group_key or existing_group_key
    )
    missing_keys = []
    endpoints = [("字幕校对模型", polish, effective_polish_key)]
    if use_ai_grouping:
        endpoints.append(("全文断句模型", group, effective_group_key))
    for label, values, api_key in endpoints:
        if not api_key:
            missing_keys.append(label)
        validate_endpoint(
            {
                **values,
                "api_key": api_key or ("save-without-key" if not require_ready else ""),
            },
            label,
        )
    models = {
        "polish_provider": polish["provider"],
        "polish_model": polish["model"],
        "polish_base_url": polish["base_url"],
        "group_provider": group["provider"],
        "group_model": group["model"],
        "group_base_url": group["base_url"],
    }
    if polish_key:
        save_api_key_for(polish["provider"], polish["base_url"], polish_key)
    if group_key:
        save_api_key_for(group["provider"], group["base_url"], group_key)
    elif share_key and polish_key and use_ai_grouping:
        save_api_key_for(group["provider"], group["base_url"], polish_key)
    legacy.configure_runtime_llms(
        models,
        polish_key=("" if unified else polish_key),
        group_key=group_key,
        share_key=(share_key and use_ai_grouping and not unified),
        unified_glm_processing=unified,
        use_ai_grouping=use_ai_grouping,
    )
    return {"models": models, "missing_keys": tuple(missing_keys)}


def persist_asr_configuration(
    legacy,
    values: dict,
    *,
    qwen_key: str = "",
    require_ready: bool = False,
) -> dict:
    """Validate and persist local/API ASR backend choices."""
    models = {
        "primary_asr_backend": str(values.get("primary_asr_backend", "moss")),
        "qwen_asr_backend": str(values.get("qwen_asr_backend", "local")),
        "qwen_asr_model": str(values.get("qwen_asr_model", "Qwen/Qwen3-ASR-1.7B")),
        "qwen_asr_api_provider": str(values.get("qwen_asr_api_provider", "dashscope")),
        "qwen_asr_api_protocol": str(values.get("qwen_asr_api_protocol", "dashscope_multimodal")),
        "qwen_asr_api_model": str(values.get("qwen_asr_api_model", "qwen3-asr-flash")),
        "qwen_asr_api_url": str(values.get("qwen_asr_api_url", "")).rstrip("/"),
        "firered_asr_backend": str(values.get("firered_asr_backend", "local")),
    }
    if models["primary_asr_backend"] not in {
        "moss", "firered", "qwen_local", "firered_llm", "whisper_turbo", "sensevoice",
        "paraformer", "funasr_nano", "api", "none",
    }:
        raise RuntimeError("主力转写后端选项无效。")
    if models["qwen_asr_backend"] not in {
        "api", "local", "firered_llm", "whisper_turbo", "sensevoice", "funasr_nano", "off"
    }:
        raise RuntimeError("文字复核后端选项无效。")
    if models["qwen_asr_api_provider"] not in ASR_API_PRESETS:
        raise RuntimeError("ASR API 服务商选项无效。")
    if models["qwen_asr_api_protocol"] not in {"dashscope_multimodal", "openai_transcription"}:
        raise RuntimeError("ASR API 协议选项无效。")
    if models["firered_asr_backend"] not in {"local", "qwen_aligner", "whisper_turbo", "paraformer", "off"}:
        raise RuntimeError("字幕时间轴后端选项无效。")
    missing_keys = []
    if models["qwen_asr_backend"] == "api" or models["primary_asr_backend"] == "api":
        existing_key = resolve_api_key("qwen_asr")[0]
        effective_key = str(qwen_key or "").strip() or existing_key
        validate_qwen_asr_endpoint(
            {
                "provider": models["qwen_asr_api_provider"],
                "protocol": models["qwen_asr_api_protocol"],
                "model": models["qwen_asr_api_model"],
                "url": models["qwen_asr_api_url"],
                "api_key": effective_key,
            },
            require_key=require_ready,
        )
        if not effective_key:
            missing_keys.append("ASR API Key")
    legacy.configure_runtime_asr(models, qwen_asr_key=qwen_key)
    return {"models": models, "missing_keys": tuple(missing_keys)}


class ConnectionTester(QThread):
    finished_status = Signal(bool, str)

    def __init__(self, endpoint: dict):
        super().__init__()
        self.endpoint = endpoint

    def run(self):
        try:
            run_llm_json_self_test(self.endpoint)
            self.finished_status.emit(True, "连接正常 · JSON 结构化输出正常")
        except Exception as exc:
            compact = " ".join(str(exc).split())[:90]
            self.finished_status.emit(False, f"连接失败：{compact}")


class AsrModelsFetchWorker(QThread):
    """Lightweight worker to fetch /v1/models without blocking the UI thread."""
    succeeded = Signal(list)  # list[str]
    failed = Signal(str)

    def __init__(self, base_url: str, api_key: str, parent=None):
        super().__init__(parent)
        self.base_url = base_url
        self.api_key = api_key

    def run(self):
        try:
            models = fetch_openai_compatible_models(self.base_url, self.api_key)
            self.succeeded.emit(models)
        except Exception as exc:
            self.failed.emit(str(exc))


class TermSearchWorker(QThread):
    completed = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, legacy, endpoint: dict, game_name: str, parent=None, content_type="game"):
        super().__init__(parent)
        self.legacy = legacy
        self.endpoint = dict(endpoint)
        self.game_name = str(game_name)
        self.content_type = str(content_type)

    def run(self):
        try:
            terms = request_ai_game_terms(
                self.endpoint,
                self.game_name,
                content_type=self.content_type,
            )
            self.completed.emit(self.game_name, terms)
        except Exception as exc:  # noqa: BLE001 - thread must report a useful UI error
            self.failed.emit(self.game_name, " ".join(str(exc).split())[:240])


class UpdateCheckWorker(QThread):
    result_ready = Signal(object)
    failed = Signal(str)

    def run(self):
        try:
            self.result_ready.emit(check_for_update())
        except Exception as exc:  # noqa: BLE001 - UI must report network failures
            self.failed.emit(" ".join(str(exc).split()) or exc.__class__.__name__)


class UpdateDownloadWorker(QThread):
    progress_changed = Signal(int, int)
    completed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, info, destination: Path):
        super().__init__()
        self.info = info
        self.destination = destination

    def run(self):
        try:
            package, checksum = download_update(
                self.info,
                self.destination,
                progress=self.progress_changed.emit,
            )
            self.completed.emit(str(package), checksum)
        except Exception as exc:  # noqa: BLE001 - UI must report mirror/checksum failures
            self.failed.emit(" ".join(str(exc).split()) or exc.__class__.__name__)


class PipelineWorker(QThread):
    event_received = Signal(object)
    console_received = Signal(str, str)
    result_ready = Signal(object)
    unexpected_error = Signal(str)

    def __init__(self, media_paths, options, token, legacy, pipeline, startup_self_test):
        super().__init__()
        self.media_paths = list(media_paths)
        self.options = options
        self.token = token
        self.legacy = legacy
        self.pipeline = pipeline
        self.startup_self_test = startup_self_test

    def run(self):
        stdout_stream = SignalTextStream(self.console_received, "stdout", sys.stdout)
        stderr_stream = SignalTextStream(self.console_received, "stderr", sys.stderr)
        try:
            with redirect_stdout(stdout_stream), redirect_stderr(stderr_stream):
                startup_self_test = self.startup_self_test
                if startup_self_test is None:
                    print("[后台自测] 首次开始任务，正在检查字幕护栏……")
                    startup_self_test = self.legacy.run_startup_self_test()
                    print(
                        f"[后台自测通过] {startup_self_test['id']}："
                        f"{startup_self_test['checks']} 项关键护栏正常"
                    )
                result = run_media_queue(
                    self.media_paths,
                    self.options,
                    event_sink=self.event_received.emit,
                    cancel_token=self.token,
                    _legacy=self.legacy,
                    _pipeline=self.pipeline,
                    _startup_self_test=startup_self_test,
                )
            self.result_ready.emit(result)
        except BaseException as exc:
            self.unexpected_error.emit(" ".join(str(exc).split()) or exc.__class__.__name__)
        finally:
            stdout_stream.flush()
            stderr_stream.flush()


class PromptDialog(SpringDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("项目内置提示词")
        self.resize(720, 480)
        layout = QVBoxLayout(self)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(
            "字幕校对提示词（项目内置，只读）\n\n"
            "模型会收到 MOSS 主稿、FireRed/Qwen3-ASR 独立证据、项目背景、术语候选和严格安全规则；"
            "只能返回结构化修正，不允许自由改写原话。\n\n"
            "全文断句提示词（项目内置，只读）\n\n"
            "模型只能在已经校对的原文中插入字幕边界；不得增删改字，必须保留硬边界、完整词、"
            "说话人切换与真实停顿。更换服务商或模型不会移除这些提示词。"
        )
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        apply_ui_language(self)


class GuidedSetupDialog(SpringDialog):
    """First-run model-combination chooser. Nothing is downloaded implicitly."""

    cuda_probe_finished = Signal(object)

    PRESETS = {
        "quality": ("moss", "local", "local"),
        "light": ("sensevoice", "off", "off"),
        "online": ("api", "off", "off"),
        "custom": ("none", "off", "off"),
    }
    SIZES = {
        "moss": 1.7,
        "firered": 4.4,
        "qwen_local": 4.7,
        "whisper_turbo": 1.6,
        "sensevoice": 0.9,
        "paraformer": 1.0,
        "funasr_nano": 2.4,
        "local_timeline": 4.4,
        "qwen_aligner": 1.8,
        "local_review": 4.7,
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.open_workshop = False
        self.auto_download = False
        self._applying_preset = False
        self._cuda_status = None
        self._cuda_probe_started = False
        self.cuda_probe_finished.connect(self._cuda_probe_ready)
        self.setWindowTitle("首次使用设置 - 2ByteASR")
        self.setMinimumSize(760, 610)
        self.resize(800, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("先选择一套字幕识别组合")
        title.setStyleSheet("font-size: 21px; font-weight: 700;")
        title_box.addWidget(title)
        hint = QLabel("随时可以在模型工坊替换。这里不会偷偷下载任何模型。")
        hint.setObjectName("muted")
        title_box.addWidget(hint)
        header.addLayout(title_box, 1)
        self.lang_combo = FramelessPopupCombo()
        self.lang_combo.addItem("中文", "zh")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.addItem("日本語", "ja")
        self.lang_combo.setCurrentIndex(max(0, self.lang_combo.findData(current_language())))
        self.lang_combo.currentIndexChanged.connect(self._change_lang)
        header.addWidget(self.lang_combo)
        layout.addLayout(header)

        preset_heading = QLabel("① 先选择一种使用方式")
        preset_heading.setStyleSheet("font-size: 15px; font-weight: 700;")
        layout.addWidget(preset_heading)
        preset_hint = QLabel("选中的方案会用绿色边框标出；下方仍可逐项调整模型。")
        preset_hint.setObjectName("muted")
        layout.addWidget(preset_hint)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(10)
        self.preset_group = QButtonGroup(self)
        preset_copy = (
            ("quality", "质量优先", "MOSS + FireRed + Qwen"),
            ("light", "快速轻量", "CPU 友好，小体积"),
            ("online", "在线疾速", "免下载，需要 API Key"),
            ("custom", "稍后决定", "先看界面，不下载"),
        )
        for index, (key, label, note) in enumerate(preset_copy):
            button = QPushButton(f"{label}\n{note}")
            button.setCheckable(True)
            button.setMinimumHeight(98)
            button.setProperty("preset", key)
            button.setObjectName("presetCard")
            self.preset_group.addButton(button, index)
            preset_row.addWidget(button, 1)
        self.preset_group.buttonClicked.connect(self._preset_clicked)
        layout.addLayout(preset_row)

        panel = QFrame()
        panel.setObjectName("surface")
        form = QFormLayout(panel)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(12)
        self.primary_combo = FramelessPopupCombo()
        for label, value in (
            ("MOSS（推荐，长音频与说话人区分）", "moss"),
            ("FireRedASR2-AED（中文与方言）", "firered"),
            ("Qwen3-ASR 1.7B 本地", "qwen_local"),
            ("FireRedASR2-LLM 本地", "firered_llm"),
            ("Whisper large-v3-turbo", "whisper_turbo"),
            ("SenseVoice Small（CPU 友好）", "sensevoice"),
            ("Paraformer（中文快速）", "paraformer"),
            ("Fun-ASR Nano（中文与方言）", "funasr_nano"),
            ("在线 ASR API", "api"),
            ("尚未选择", "none"),
        ):
            self.primary_combo.addItem(label, value)
        self.timeline_combo = FramelessPopupCombo()
        for label, value in (
            ("FireRed 字幕时间轴（字级，推荐）", "local"),
            ("Qwen3 ForcedAligner 字幕时间轴", "qwen_aligner"),
            ("Whisper 字幕时间轴（短块级）", "whisper_turbo"),
            ("Paraformer 字幕时间轴", "paraformer"),
            ("不生成字幕时间轴（仅 TXT）", "off"),
        ):
            self.timeline_combo.addItem(label, value)
        self.review_combo = FramelessPopupCombo()
        for label, value in (
            ("Qwen3-ASR 本地复核（更准确）", "local"),
            ("FireRedASR2-LLM 本地复核", "firered_llm"),
            ("在线 ASR API 复核", "api"),
            ("Whisper 本地复核", "whisper_turbo"),
            ("SenseVoice 本地复核", "sensevoice"),
            ("Fun-ASR Nano 本地复核", "funasr_nano"),
            ("不使用独立文字复核", "off"),
        ):
            self.review_combo.addItem(label, value)
        form.addRow("主力转写", self.primary_combo)
        form.addRow("字幕时间轴", self.timeline_combo)
        form.addRow("文字复核", self.review_combo)
        layout.addWidget(panel)

        self.combo_summary = QLabel()
        self.combo_summary.setWordWrap(True)
        self.combo_summary.setObjectName("muted")
        layout.addWidget(self.combo_summary)
        self.gpu_info = QLabel()
        self.gpu_info.setWordWrap(True)
        layout.addWidget(self.gpu_info)
        for combo in (self.primary_combo, self.timeline_combo, self.review_combo):
            combo.currentIndexChanged.connect(self._selection_changed)

        layout.addStretch(1)
        actions = QHBoxLayout()
        reminder = QLabel("模型可断点续传，缺少时会在开始任务前明确提示。")
        reminder.setObjectName("muted")
        actions.addWidget(reminder, 1)
        browse = AnimatedButton("只保存，暂不下载")
        browse.setObjectName("outline")
        browse.clicked.connect(self._accept_workshop)
        actions.addWidget(browse)
        self.install_button = AnimatedButton("确认组合并一键安装")
        start = self.install_button
        start.setObjectName("primary")
        start.clicked.connect(self._accept_install)
        actions.addWidget(start)
        layout.addLayout(actions)

        self.preset_group.button(0).setChecked(True)
        self._apply_preset("quality")
        self._start_cuda_probe()

    def _set_combo(self, combo, value):
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _preset_clicked(self, button):
        self._apply_preset(str(button.property("preset")))

    def _apply_preset(self, key):
        if self._applying_preset:
            return
        self._applying_preset = True
        try:
            primary, timeline, review = self.PRESETS[key]
            blockers = [
                QSignalBlocker(self.primary_combo),
                QSignalBlocker(self.timeline_combo),
                QSignalBlocker(self.review_combo),
            ]
            self._set_combo(self.primary_combo, primary)
            self._set_combo(self.timeline_combo, timeline)
            self._set_combo(self.review_combo, review)
            del blockers
            self._selection_changed()
        finally:
            self._applying_preset = False

    def _start_cuda_probe(self):
        if self._cuda_probe_started:
            return
        self._cuda_probe_started = True

        def probe():
            try:
                status = detect_cuda_runtime()
            except Exception:
                status = None
            try:
                self.cuda_probe_finished.emit(status)
            except RuntimeError:
                pass

        threading.Thread(target=probe, name="2ByteASR-CUDA-probe", daemon=True).start()

    def _cuda_probe_ready(self, status):
        self._cuda_status = status
        self._selection_changed()

    def _selection_changed(self, *_args):
        primary = str(self.primary_combo.currentData())
        timeline = str(self.timeline_combo.currentData())
        review = str(self.review_combo.currentData())
        selected_tuple = (primary, timeline, review)
        matched_preset = next(
            (key for key, values in self.PRESETS.items() if values == selected_tuple),
            None,
        )
        self.preset_group.setExclusive(False)
        for button in self.preset_group.buttons():
            button.setChecked(button.property("preset") == matched_preset)
        self.preset_group.setExclusive(True)
        size = self.SIZES.get(primary, 0.0)
        if timeline == "local" and primary != "firered":
            size += self.SIZES["local_timeline"]
        elif timeline == "qwen_aligner":
            size += self.SIZES["qwen_aligner"]
        elif timeline == "whisper_turbo" and primary != "whisper_turbo":
            size += self.SIZES["whisper_turbo"]
        elif timeline == "paraformer" and primary != "paraformer":
            size += self.SIZES["paraformer"]
        if review == "local" and primary != "qwen_local":
            size += self.SIZES["local_review"]
        elif review not in {"off", "api", "local"} and review != primary:
            size += self.SIZES.get(review, 0.0)
        notes = []
        if primary not in {"moss", "none"}:
            notes.append("非 MOSS 主力当前按单说话人输出")
        if primary == "api" or review == "api":
            notes.append("需要在设置页填写对应 API Key")
        if primary == "none":
            notes.append("运行字幕前必须在模型工坊选择主力模型")
        if primary == "none":
            self.install_button.setText("保存并打开模型工坊")
        elif primary == "api":
            self.install_button.setText("保存并配置在线模型")
        else:
            self.install_button.setText("确认组合并一键安装")
        self.combo_summary.setText(
            f"预计模型下载约 {size:.1f} GB。" + ("；".join(notes) if notes else "推荐用于中文长视频与多人内容。")
        )
        from twobyteasr.hardware import selected_cuda_components

        settings = {
            "models": {
                "primary_asr_backend": primary,
                "firered_asr_backend": timeline,
                "qwen_asr_backend": review,
            }
        }
        required = selected_cuda_components(settings)
        if not required:
            self.gpu_info.setObjectName("statusGood")
            self.gpu_info.setText("这套组合不强制要求 NVIDIA CUDA，可在 CPU 或在线模式下开始。")
        elif self._cuda_status is None:
            self.gpu_info.setObjectName("muted")
            self.gpu_info.setText(
                f"正在后台检查 CUDA；需要 CUDA 的组件：{'、'.join(required)}。选择组合时无需等待检查完成。"
            )
        elif self._cuda_status.ready:
            self.gpu_info.setObjectName("statusGood")
            self.gpu_info.setText(
                f"CUDA 已就绪：{self._cuda_status.gpu_name}。需要 CUDA 的组件：{'、'.join(required)}"
            )
        else:
            self.gpu_info.setObjectName("statusBad")
            self.gpu_info.setText(f"当前设备还不能运行：{'、'.join(required)}。可换成轻量/在线组合，或修复 NVIDIA 驱动与 PyTorch。")
        self.gpu_info.style().unpolish(self.gpu_info)
        self.gpu_info.style().polish(self.gpu_info)

    def selected_backends(self):
        return (
            str(self.primary_combo.currentData()),
            str(self.timeline_combo.currentData()),
            str(self.review_combo.currentData()),
        )

    def selected_download_keys(self):
        primary, timeline, review = self.selected_backends()
        primary_keys = {
            "moss": "moss",
            "firered": "firered_aed",
            "qwen_local": "qwen_asr",
            "whisper_turbo": "whisper_turbo",
            "sensevoice": "sensevoice",
            "paraformer": "paraformer",
            "funasr_nano": "funasr_nano",
        }
        timeline_keys = {
            "local": "firered_aed",
            "qwen_aligner": "qwen_aligner",
            "whisper_turbo": "whisper_turbo",
            "paraformer": "paraformer",
        }
        review_keys = {
            "local": "qwen_asr",
            "whisper_turbo": "whisper_turbo",
            "sensevoice": "sensevoice",
            "funasr_nano": "funasr_nano",
        }
        return tuple(
            dict.fromkeys(
                key
                for key in (
                    primary_keys.get(primary),
                    timeline_keys.get(timeline),
                    review_keys.get(review),
                )
                if key
            )
        )

    def _accept_install(self):
        self.open_workshop = True
        self.auto_download = True
        self.accept()

    def _accept_workshop(self):
        self.open_workshop = True
        self.auto_download = False
        self.accept()

    def _change_lang(self, index):
        code = self.lang_combo.itemData(index) or "zh"
        save_language(code)


class DropOverlay(QFrame):
    """Full-window drag target that dims the workbench without stealing drops."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dropOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.addStretch(1)
        icon = QLabel()
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(_icon("fa5s.file-upload", GREEN).pixmap(QSize(82, 82)))
        layout.addWidget(icon)
        layout.addSpacing(12)
        self.title = QLabel("把文件放入这里")
        self.title.setObjectName("dropOverlayTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title)
        self.hint = QLabel("松开鼠标即可添加视频或音频 · 支持多选")
        self.hint.setObjectName("dropOverlayHint")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.hint)
        layout.addStretch(1)

        self.opacity = QGraphicsOpacityEffect(self)
        self.opacity.setOpacity(0.0)
        self.setGraphicsEffect(self.opacity)
        self.animation = QPropertyAnimation(self.opacity, b"opacity", self)
        self.animation.setDuration(150)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.finished.connect(self._finish_animation)
        self._requested_visible = False
        self.hide()

    def set_file_count(self, count: int):
        self.hint.setText(
            f"松开鼠标即可放入 {count} 个可用文件"
            if count > 1
            else "松开鼠标即可添加这个视频或音频"
        )

    def set_active(self, active: bool):
        self._requested_visible = bool(active)
        self.animation.stop()
        if active:
            self.show()
            self.raise_()
            start = max(0.0, float(self.opacity.opacity()))
            self.animation.setDuration(150)
            self.animation.setStartValue(start)
            self.animation.setEndValue(1.0)
        else:
            self.animation.setDuration(105)
            self.animation.setStartValue(float(self.opacity.opacity()))
            self.animation.setEndValue(0.0)
        self.animation.start()

    def _finish_animation(self):
        if not self._requested_visible:
            self.hide()


class _ModalBackdrop(QFrame):
    """Lightweight backdrop whose paint alpha can change without restyling Qt."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._alpha = 0.0
        self.setObjectName("modalBackdrop")
        self.setAutoFillBackground(False)

    @property
    def alpha(self) -> float:
        return self._alpha

    def set_alpha(self, value) -> None:
        alpha = max(0.0, min(1.0, float(value)))
        if abs(alpha - self._alpha) < 0.001:
            return
        self._alpha = alpha
        self.update()

    def paintEvent(self, event):
        if self._alpha <= 0.0:
            return
        color = QColor(35, 32, 28)
        color.setAlphaF(self._alpha)
        painter = QPainter(self)
        painter.fillRect(event.rect(), color)


class ModalHost(QFrame):
    """MainWindow-internal overlay for app popups.

    Eliminates new top-level native windows (SpringDialog / QDialog) for:
    Model Picker, Term Library, Technical Info, Edit/Delete Term, Smart Glossary.

    - Backdrop: direct-painted 0.27 alpha, shown and hidden immediately.
    - Dialog card: always 100% opaque, shown at FINAL size immediately.
    - No geometry/resize/scale/minHeight animation on the card.
    - Three close affordances: X (host header), click backdrop outside card, Esc.
    - Content is a plain QWidget placed into the card body.
    - Only Download/Repair truly independent windows stay as separate top-level.
    """

    closed = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("appModalHost")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        # Host must be fully transparent container. Only its backdrop child dims the main UI.
        self.setStyleSheet("QFrame#appModalHost { background: transparent; border: 0; }")
        self.hide()

        self._current_content: QWidget | None = None
        self._retain_current_content = False
        self._on_closed = None
        self._click_ts: float | None = None

        # Full-size host that covers the window content area.
        # We draw nothing ourselves; backdrop + card are children.

        # Direct painting avoids per-frame stylesheet parsing and keeps the large
        # content tree free of QGraphicsOpacityEffect.
        self.backdrop = _ModalBackdrop(self)
        self._backdrop_target_alpha = 0.27

        # Card: warm, opaque, final-size from first show. No opacity on card.
        self.card = QFrame(self)
        self.card.setObjectName("modalCard")
        self.card.setStyleSheet(
            f"QFrame#modalCard {{ background: {IVORY}; border: 1px solid {LINE}; border-radius: 14px; }}"
        )
        self.card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.card.setAutoFillBackground(True)

        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)

        # Minimal host header with title + X (consistent close).
        self.header = QFrame(self.card)
        self.header.setObjectName("modalCardHeader")
        self.header.setStyleSheet("background: transparent; border: 0; border-bottom: 1px solid #e6e0d4;")
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(14, 8, 8, 8)
        hl.setSpacing(8)
        self.title_label = QLabel("")
        self.title_label.setObjectName("modalCardTitle")
        self.title_label.setStyleSheet("font-weight:700; font-size:14px; color:#292a27;")
        hl.addWidget(self.title_label, 1)
        self.xbtn = QPushButton("×")
        self.xbtn.setObjectName("flat")
        self.xbtn.setFixedSize(28, 28)
        self.xbtn.clicked.connect(self._request_close)
        hl.addWidget(self.xbtn, 0, Qt.AlignmentFlag.AlignTop)
        card_lay.addWidget(self.header, 0)

        # Body area where caller content lives.
        # Force warm ivory/cream everywhere inside the card + any nested scroll/viewport to kill black gaps.
        self.body = QWidget(self.card)
        self.body.setObjectName("modalCardBody")
        # Scope the body chrome to the body itself. An unqualified local sheet
        # cascades into hosted content and erases its card borders/backgrounds.
        self.body.setStyleSheet(
            f"QWidget#modalCardBody {{ background: {IVORY}; border: 0; }}"
        )
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(14, 10, 14, 14)
        self.body_lay.setSpacing(8)
        card_lay.addWidget(self.body, 1)

        # Outside click closes.
        self.backdrop.mousePressEvent = self._backdrop_pressed
        self.backdrop.show()
        self.backdrop.lower()

        # Esc on card.
        self.card.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if obj is self.card and ev.type() == QEvent.Type.KeyPress:
            if ev.key() == Qt.Key.Key_Escape:
                self._request_close()
                return True
        return super().eventFilter(obj, ev)

    def _backdrop_pressed(self, e):
        if not self.card.geometry().contains(e.position().toPoint()):
            self._request_close()

    def _request_close(self):
        # Record close click time for real desktop "close click → dialog gone" measurement.
        self._close_click_ts = time.perf_counter() if GUI_PROFILE_ENABLED else None
        self.hide_content()
        self.closed.emit()
        if self._on_closed:
            try:
                self._on_closed()
            except Exception:
                pass
            self._on_closed = None

    def show_content(
        self,
        content: QWidget,
        title: str = "",
        size=None,
        min_size=None,
        on_closed=None,
        *,
        retain_content: bool = False,
    ):
        """Show the card and stable backdrop at their final state immediately."""
        self._click_ts = time.perf_counter() if GUI_PROFILE_ENABLED else None
        self._first_paint = False
        self._first_paint_marked = False

        # Cached picker/technical widgets remain children of the modal body.
        # Reparenting a large styled tree on every open forces a full polish and
        # layout pass even though none of its content changed.
        if self._current_content is not None:
            self.body_lay.removeWidget(self._current_content)
            self._current_content.hide()
            if not self._retain_current_content:
                self._current_content.setParent(None)
        self._current_content = content
        self._retain_current_content = bool(retain_content)
        self._on_closed = on_closed

        self.title_label.setText(title or "")

        # Swap body content
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            w = it.widget()
            if w and w is not content:
                w.hide()
                w.setParent(None)
        if content.parentWidget() is not self.body:
            content.setParent(self.body)
        self.body_lay.addWidget(content, 1)
        content.show()

        # The body belongs to the shared host, not to any hosted page.  Restore
        # it defensively so one page's stale visibility state cannot blank the
        # next dialog shown through this host.
        self.body.show()

        # Explicitly sized production modals do not need an expensive
        # adjustSize()/sizeHint() traversal over every card or benchmark row.
        if size is None:
            content.adjustSize()
            sh = content.sizeHint()
            hinted_w, hinted_h = sh.width(), sh.height()
        else:
            hinted_w = hinted_h = 0
        target_w = max((size and size[0]) or hinted_w or 520, (min_size and min_size[0]) or 420)
        target_h = max((size and size[1]) or hinted_h or 420, (min_size and min_size[1]) or 320)

        parent = self.parentWidget()
        if parent:
            pr = parent.rect()
            cw = min(target_w, max(360, pr.width() - 80))
            ch = min(target_h, max(280, pr.height() - 80))
            cx = (pr.width() - cw) // 2
            cy = max(36, (pr.height() - ch) // 2 - 10)
            self.card.setGeometry(cx, cy, cw, ch)
            self.setGeometry(pr)
        else:
            self.card.setGeometry(60, 60, target_w, target_h)
            self.setGeometry(self.card.geometry())

        # Card is already at its final geometry and remains fully opaque.
        self.show()
        self.raise_()
        self.card.show()
        self.card.raise_()

        # Real-desktop verification showed a short fade coalescing into 2-4
        # large paint steps under production content. Use the final alpha at
        # once; stable response is preferable to a segmented fade.
        self.backdrop.setGeometry(self.rect())
        self.backdrop.set_alpha(self._backdrop_target_alpha)
        self.backdrop.show()
        self.backdrop.raise_()
        self.card.raise_()
        self.raise_()

        # Record real desktop timing: click → backdrop visible
        try:
            if self._click_ts is not None:
                dt_bd = (time.perf_counter() - self._click_ts) * 1000
                print(f"[perf] backdrop visible ~{int(dt_bd)}ms title={title!r}")
        except Exception:
            pass

        # Critical stacking
        def _force_stack():
            try:
                self.raise_()
            except Exception:
                pass
            try:
                self.backdrop.raise_()
            except Exception:
                pass
            try:
                self.card.raise_()
            except Exception:
                pass
        QTimer.singleShot(0, _force_stack)

        # Schedule the first paint without forcing a nested event loop.
        self.card.update()

    def paintEvent(self, event):
        # Mark first paint relative to the click timestamp captured in show_content.
        try:
            if not getattr(self, "_first_paint_marked", False) and self._click_ts is not None:
                dt = (time.perf_counter() - self._click_ts) * 1000
                title = getattr(self, "title_label", None)
                t = title.text() if title else ""
                print(f"[perf] modal paintEvent first-frame ~{int(dt)}ms title={t!r}")
                self._first_paint_marked = True
        except Exception:
            pass
        super().paintEvent(event)

    def hide_content(self):
        # Card, content, and backdrop disappear together. No large-area effect
        # or coalesced alpha animation is kept alive after the close action.
        _now = time.perf_counter() if GUI_PROFILE_ENABLED else 0.0
        try:
            self.card.hide()
        except Exception:
            pass
        if self._current_content is not None:
            try:
                self.body_lay.removeWidget(self._current_content)
                self._current_content.hide()
                if not self._retain_current_content:
                    self._current_content.setParent(None)
            except Exception:
                pass
            self._current_content = None
        if GUI_PROFILE_ENABLED:
            try:
                base = getattr(self, "_close_click_ts", None) or getattr(self, "_click_ts", None)
                if base is not None:
                    dt = (_now - base) * 1000
                    src = "close_click" if getattr(self, "_close_click_ts", None) else "open_click_fallback"
                    print(f"[perf] close (dialog gone) ~{int(dt)}ms src={src}")
            except Exception:
                pass
        self.backdrop.set_alpha(0.0)
        self.backdrop.hide()
        self.hide()
        self._retain_current_content = False
        self._close_click_ts = None

    def resize_to_parent(self):
        parent = self.parentWidget()
        if not parent:
            return
        self.setGeometry(parent.rect())
        if self.card.isVisible():
            cr = self.card.geometry()
            pr = parent.rect()
            cx = (pr.width() - cr.width()) // 2
            cy = max(36, (pr.height() - cr.height()) // 2 - 10)
            self.card.move(cx, cy)
        if self.backdrop.isVisible():
            self.backdrop.setGeometry(self.rect())


class MainWindow(QWidget):
    def __init__(self, media_paths, legacy, pipeline, startup_self_test):
        super().__init__()
        self.media_paths = list(media_paths)
        self.legacy = legacy
        self.pipeline = pipeline
        self.startup_self_test = startup_self_test
        self.profile_store = ProjectProfileStore()
        self.current_project_profile: ProjectProfile | None = None
        self.token = None
        self.worker = None
        self.update_check_worker = None
        self.update_download_worker = None
        self.started_at = 0.0
        self.result_exit_code = 0
        # P1-4：active run 重入守卫。preparing / runtime checking / worker
        # starting / worker running / cancelling 任一状态为 True；由
        # _release_run_state 统一释放。不能用 worker.isRunning() 代替——
        # worker 创建前（CUDA 探测等准备阶段）isRunning 为 False。
        self._run_in_progress = False
        self._completion_dialog = None
        self.setAcceptDrops(True)
        self.setObjectName("appRoot")
        # Frameless but fully resizable (P0). Custom titlebar + edge resize.
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("2ByteASR｜智能游戏字幕工作台")
        self.setWindowIcon(_app_icon())
        self.resize(1320, 880)
        self.setMinimumSize(1180, 740)
        self.setMouseTracking(True)
        # Logical-pixel resize hit areas. Native Windows hit testing scales
        # these values before comparing them with physical screen coordinates.
        self._resize_border = 8
        self._resize_corner = 12
        self._resize_edge = None  # one of: 'left','right','top','bottom','tl','tr','bl','br'
        self._resize_start_geom = None
        self._resize_start_pos = None
        self._density_comfortable = None
        self._gui_profiler = None
        if GUI_PROFILE_ENABLED:
            try:
                from twobyteasr.gui_performance import GuiPerformanceProfiler

                self._gui_profiler = GuiPerformanceProfiler(
                    QApplication.instance(), APP_ROOT / "reports" / "gui-performance", self
                )
                self._gui_profiler.start()
            except Exception as exc:
                print(f"[perf] GUI profiler unavailable: {exc}")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._header())
        content_host = QWidget()
        content_host.setObjectName("appContent")
        content = QVBoxLayout(content_host)
        self.content_layout = content
        content.setContentsMargins(18, 12, 18, 14)
        content.setSpacing(12)
        # Keep the existing task-state sink, but remove the obsolete hover
        # workflow strip from the visible layout.
        self.workflow = WorkflowStrip(self)
        self.workflow.hide()
        self._workflow_expanded = False
        # Ensure resize cursors are respected over titlebar area too
        try:
            self.window_title_bar.setMouseTracking(True)
        except Exception:
            pass
        self.pages = QStackedWidget()
        self.settings_scroll = self._scrollable(self._settings_page())
        self.pages.addWidget(self.settings_scroll)
        self.pages.addWidget(self._progress_page())
        self.pages.addWidget(self._result_page())
        self.workshop_page = ModelWorkshopPage(
            APP_ROOT,
            self.legacy.RUNTIME_SETTINGS,
            self,
        )
        self.workshop_page.return_requested.connect(self._return_to_settings)
        self.workshop_page.terms_requested.connect(self._open_terms_from_workshop)
        self.workshop_page.history_requested.connect(self._open_recognition_history)
        self.workshop_page.task_settings_requested.connect(self._open_task_settings_from_workshop)
        self.workshop_page.ai_segmentation_requested.connect(self._open_ai_from_workshop)
        self.workshop_page.update_requested.connect(self._check_updates)
        self.workshop_page.api_config_requested.connect(self._open_qwen_api_from_workshop)
        self.workshop_page.api_preset_requested.connect(self._apply_asr_api_preset)
        self.workshop_page.backend_requested.connect(self._apply_workshop_backend)
        self.pages.addWidget(self.workshop_page)
        self.term_library_page = TermLibraryPage(self)
        self.term_library_page.recognition_requested.connect(self._return_to_settings)
        self.term_library_page.workshop_requested.connect(self._open_model_workshop)
        self.term_library_page.history_requested.connect(self._open_recognition_history)
        self.pages.addWidget(self.term_library_page)
        self.history_page = RecognitionHistoryPage(APP_ROOT / "reports", self)
        self.history_page.recognition_requested.connect(self._return_to_settings)
        self.history_page.workshop_requested.connect(self._open_model_workshop)
        self.history_page.terms_requested.connect(self._open_terms_from_history)
        self.pages.addWidget(self.history_page)
        self.studio_page = SubtitleStudioPage(self)
        self.studio_page.return_requested.connect(self._return_to_settings)
        self.pages.addWidget(self.studio_page)
        content.addWidget(self.pages, 1)
        # P1: 底部“取消 / 开始生成字幕”固定在主页面底部，不随中间内容滚动。
        # 无论窗口高度如何（1366x768 / 1920x1080 / 2560x1440），CTA 始终可见。
        # 只有在设置页（index 0）才显示该 bar；进度/结果页使用各自的控制。
        if getattr(self, "bottom_bar", None) is None:
            self.bottom_bar = self._action_bar()
        self.settings_action_bar = self.bottom_bar
        content.addWidget(self.bottom_bar, 0)
        self.bottom_bar.setVisible(True)
        root.addWidget(content_host, 1)
        self.pages.currentChanged.connect(self._page_changed)
        self.pages.currentChanged.connect(self._update_bottom_bar_visibility)
        # Apply sane default geometry once (after construction) to avoid tiny/offscreen windows.
        QTimer.singleShot(0, self._apply_sane_initial_geometry)
        self.drop_overlay = DropOverlay(self)
        self.drop_overlay.setGeometry(self.rect().adjusted(16, 16, -16, -16))
        self.drop_overlay.hide()

        # P0: internal modal host for all app popups (picker, term library, technical, edit/delete, smart build).
        # Eliminates new top-level native windows (no extra HWND black flash). Backdrop fade only; card is final-size opaque.
        self._modal_host = ModalHost(self)
        self._modal_host.setGeometry(self.rect())
        self._modal_host.hide()
        # Safe slot for ModalHost.closed; per-show on_closed callbacks are handled inside show_content/hide_content.
        self._modal_host.closed.connect(self._on_modal_closed)
        # Click-to-first-paint measurement support (mouse timestamp provided by caller).
        self._popup_click_ts = None
        self._popup_first_paint_title = ""

        self._refresh_media_summary()
        self._refresh_ai_summary()
        self._create_resize_handles()
        self._apply_ui_language()
        # P0: background preload of model install status + term index after first paint.
        # Never on click path; cheap FS/metadata only. No spinners.
        QTimer.singleShot(0, self._background_preload)
        QTimer.singleShot(0, self._restore_last_project_profile)

    def _on_modal_closed(self):
        # Lightweight hook for global post-close housekeeping if needed.
        # Individual show_content callers supply their on_closed callback.
        pass

    def _apply_ui_language(self):
        code = current_language()
        self._ui_language = code
        self.setWindowTitle("2ByteASR｜" + translate("智能游戏字幕工作台", code))
        if hasattr(self, "window_title_bar"):
            self.window_title_bar.set_title(
                "2ByteASR · " + translate("智能游戏字幕工作台", code)
            )
        apply_ui_language(self, code)
        if hasattr(self, "recognition_plan"):
            self.recognition_plan.retranslate(code)
            self._refresh_asr_summary()
        if hasattr(self, "_refresh_ai_summary"):
            self._refresh_ai_summary()
        if hasattr(self, "workshop_page"):
            self.workshop_page.refresh()
            for technical in self.workshop_page._technical_cache.values():
                technical.retranslate(code)
        if hasattr(self, "history_page"):
            self.history_page.refresh()
        if (
            hasattr(self, "term_library_page")
            and self.term_library_page.library is not None
        ):
            library = self.term_library_page.library
            library.refresh_current_game()
            apply_ui_language(library, code)
        if hasattr(self, "pages"):
            for index in range(self.pages.count()):
                self.pages.widget(index).setProperty("_2b_language_applied", code)

    def _change_language(self, index):
        code = self.language_combo.itemData(index) or "zh"
        save_language(code)
        self._apply_ui_language()

    def _scrollable(self, widget: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(widget)
        return area

    def _schedule_ai_panel_visibility(self, expanded: bool):
        if hasattr(self, "settings_page_layout"):
            self.settings_page_layout.setContentsMargins(0, 0, 0, 40 if expanded else 0)
        if expanded:
            QTimer.singleShot(0, self._ensure_ai_panel_visible)
            duration = getattr(getattr(self, "ai_panel", None), "animation", None)
            QTimer.singleShot(
                (duration.duration() if duration is not None else 180) + 20,
                self._ensure_ai_panel_visible,
            )

    def _ensure_ai_panel_visible(self):
        """Keep the expanded AI form in view after its layout height settles."""
        if not (
            hasattr(self, "settings_scroll")
            and hasattr(self, "ai_panel")
            and self.ai_panel._expanded
            and self.ai_panel.isVisible()
            and self.settings_page_widget.isAncestorOf(self.ai_panel)
        ):
            return
        self.settings_scroll.ensureWidgetVisible(self.ai_panel.header, 24, 24)
        panel_top = self.ai_panel.mapTo(self.settings_page_widget, QPoint(0, 0)).y()
        scroll_bar = self.settings_scroll.verticalScrollBar()
        scroll_bar.setValue(
            min(scroll_bar.maximum(), max(scroll_bar.minimum(), panel_top - 12))
        )
        if hasattr(self, "polish_editor"):
            self.settings_scroll.ensureWidgetVisible(self.polish_editor, 24, 36)
            editor_top = self.polish_editor.mapTo(
                self.settings_scroll.viewport(), QPoint(0, 0)
            ).y()
            viewport_height = self.settings_scroll.viewport().height()
            if editor_top >= viewport_height - 36:
                scroll_bar.setValue(
                    min(
                        scroll_bar.maximum(),
                        scroll_bar.value() + editor_top - viewport_height + 36,
                    )
                )

    def _header(self):
        header = QFrame()
        header.setObjectName("appHeader")
        header.setFixedHeight(84)
        self.app_header = header
        outer = QVBoxLayout(header)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.window_title_bar = WindowTitleBar(self)
        outer.addWidget(self.window_title_bar)
        header_content = QWidget()
        header_content.setFixedHeight(58)
        self.header_content = header_content
        row = QHBoxLayout(header_content)
        # The mascot owns the visual crop at the header divider. Keeping the
        # bottom margin at zero lets different header heights end at that same
        # boundary instead of clipping the artwork several pixels too early.
        row.setContentsMargins(18, 0, 16, 0)
        row.setSpacing(10)
        mascot = HeaderMascot()
        self.header_mascot = mascot
        self.brand = BrandLabel(
            '<span style="font-size:26px; font-weight:800;">2</span>'
            '<span style="font-size:23px; font-weight:800;">ByteASR</span>'
        )
        self.brand.setObjectName("brand")
        self.brand.setTextFormat(Qt.TextFormat.RichText)
        self.brand.setAccessibleName("2ByteASR")
        self.brand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.brand.setToolTip("2ByteASR")
        subtitle = QLabel("智能游戏字幕工作台")
        subtitle.setObjectName("headerSubtitle")
        self.header_status = QLabel("")
        self.header_status.setObjectName("headerStatus")
        self.header_status.setAccessibleName("当前任务状态")
        row.addWidget(mascot)
        row.addWidget(self.brand)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setStyleSheet(f"color: {LINE};")
        row.addWidget(separator)
        row.addSpacing(5)
        row.addWidget(subtitle)
        row.addSpacing(12)
        row.addWidget(self.header_status)
        row.addStretch(1)
        self.update_button = AnimatedButton("检查更新")
        self.update_button.setIcon(_icon("fa5s.sync-alt", GREEN))
        self.update_button.setToolTip(f"当前版本 {current_version()} · 检查 GitHub Release")
        self.update_button.clicked.connect(self._check_updates)
        row.addWidget(self.update_button)
        self.subtitle_studio_button = AnimatedButton("字幕校对")
        self.subtitle_studio_button.setObjectName("outline")
        self.subtitle_studio_button.setIcon(_icon("fa5s.closed-captioning", GREEN))
        self.subtitle_studio_button.clicked.connect(self._open_subtitle_studio)
        row.addWidget(self.subtitle_studio_button)
        self.model_workshop_button = AnimatedButton("模型工坊")
        self.model_workshop_button.setObjectName("outline")
        self.model_workshop_button.setIcon(_icon("fa5s.cubes", GREEN))
        self.model_workshop_button.clicked.connect(self._open_model_workshop)
        row.addWidget(self.model_workshop_button)
        self.return_recognition_button = AnimatedButton("返回字幕识别")
        self.return_recognition_button.setObjectName("outline")
        self.return_recognition_button.setIcon(_icon("fa5s.arrow-left", GREEN))
        self.return_recognition_button.clicked.connect(self._return_to_settings)
        self.return_recognition_button.hide()
        row.addWidget(self.return_recognition_button)
        self.language_combo = FramelessPopupCombo()
        self.language_combo.setMinimumWidth(100)
        self.language_combo.setMaximumWidth(160)  # soft for CN labels
        self.language_combo.addItem("中文", "zh")
        self.language_combo.addItem("English", "en")
        self.language_combo.addItem("日本語", "ja")
        self.language_combo.setCurrentIndex(
            max(0, self.language_combo.findData(current_language()))
        )
        self.language_combo.currentIndexChanged.connect(self._change_language)
        row.addWidget(self.language_combo)
        outer.addWidget(header_content)
        return header

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "window_title_bar"):
            self.window_title_bar.sync_window_state()
            if hasattr(self, "studio_page"):
                self.studio_page._sync_window_controls()
            self._layout_resize_handles()
        super().changeEvent(event)

    def _create_resize_handles(self):
        specs = {
            "left": (Qt.Edge.LeftEdge, Qt.CursorShape.SizeHorCursor),
            "right": (Qt.Edge.RightEdge, Qt.CursorShape.SizeHorCursor),
            "top": (Qt.Edge.TopEdge, Qt.CursorShape.SizeVerCursor),
            "bottom": (Qt.Edge.BottomEdge, Qt.CursorShape.SizeVerCursor),
            "tl": (Qt.Edge.TopEdge | Qt.Edge.LeftEdge, Qt.CursorShape.SizeFDiagCursor),
            "tr": (Qt.Edge.TopEdge | Qt.Edge.RightEdge, Qt.CursorShape.SizeBDiagCursor),
            "bl": (Qt.Edge.BottomEdge | Qt.Edge.LeftEdge, Qt.CursorShape.SizeBDiagCursor),
            "br": (Qt.Edge.BottomEdge | Qt.Edge.RightEdge, Qt.CursorShape.SizeFDiagCursor),
        }
        self._resize_handles = {
            name: _NativeResizeHandle(self, edges, cursor)
            for name, (edges, cursor) in specs.items()
        }
        self._layout_resize_handles()

    def _layout_resize_handles(self):
        if not hasattr(self, "_resize_handles"):
            return
        hidden = self.isMaximized()
        width, height, edge, corner = self.width(), self.height(), 7, 12
        geometry = {
            "left": QRect(0, corner, edge, max(0, height - corner * 2)),
            "right": QRect(max(0, width - edge), corner, edge, max(0, height - corner * 2)),
            "top": QRect(corner, 0, max(0, width - corner * 2), edge),
            "bottom": QRect(corner, max(0, height - edge), max(0, width - corner * 2), edge),
            "tl": QRect(0, 0, corner, corner),
            "tr": QRect(max(0, width - corner), 0, corner, corner),
            "bl": QRect(0, max(0, height - corner), corner, corner),
            "br": QRect(max(0, width - corner), max(0, height - corner), corner, corner),
        }
        for name, handle in self._resize_handles.items():
            handle.setGeometry(geometry[name])
            handle.setVisible(not hidden)
            handle.raise_()

    def _page_changed(self, index: int):
        current = self.pages.widget(index)
        self.app_header.setVisible(current is not self.studio_page)
        self.model_workshop_button.setVisible(current is self.settings_scroll)
        self.subtitle_studio_button.setVisible(current is not self.studio_page)
        self.return_recognition_button.setVisible(
            current in {self.workshop_page, self.term_library_page, self.history_page}
        )
        # Resident pages are translated once per language. Walking the entire
        # MainWindow tree on every switch caused a visible 50-140 ms stall.
        language = getattr(self, "_ui_language", current_language())
        if current.property("_2b_language_applied") != language:
            apply_ui_language(current, language)
            current.setProperty("_2b_language_applied", language)
        self._update_bottom_bar_visibility(index)

    def _update_bottom_bar_visibility(self, index: int = None):
        # Bottom CTA is only relevant on the main settings page (index 0).
        # Keep it fixed at the content_host level so it never scrolls away.
        try:
            idx = self.pages.currentIndex() if index is None else index
            if hasattr(self, "bottom_bar") and self.bottom_bar is not None:
                self.bottom_bar.setVisible(self.pages.widget(idx) is self.settings_scroll)
        except Exception:
            pass

    def _apply_sane_initial_geometry(self):
        """Apply a sane default/restore geometry using QScreen.availableGeometry().
        Avoids tiny or off-screen windows on start.
        """
        try:
            screen = self.screen()
            avail = screen.availableGeometry() if screen else QApplication.primaryScreen().availableGeometry()
            # Reasonable defaults for supported resolutions
            min_w, min_h = 1180, 740
            def_w, def_h = 1320, 880
            w = max(min_w, min(def_w, avail.width() - 80))
            h = max(min_h, min(def_h, avail.height() - 80))
            # Try to restore previous if sane
            settings = QSettings("2ByteASR", "2ByteASR")
            geo_b = settings.value("mainWindow/geometry")
            restored = False
            if geo_b:
                try:
                    g = QRect()
                    ok = g != g  # force, we'll overwrite below
                    # QSettings may store QByteArray or list; try common paths
                    if isinstance(geo_b, (bytes, bytearray)):
                        ba = QByteArray(geo_b)
                        g = QRect()
                        # best-effort parse not reliable; fall through to default if weird
                    elif isinstance(geo_b, (list, tuple)) and len(geo_b) >= 4:
                        g = QRect(int(geo_b[0]), int(geo_b[1]), int(geo_b[2]), int(geo_b[3]))
                    # Validate
                    if g.width() >= min_w and g.height() >= min_h:
                        # keep within current screen roughly
                        gx = max(avail.left() + 10, min(g.left(), avail.right() - g.width() - 10))
                        gy = max(avail.top() + 10, min(g.top(), avail.bottom() - g.height() - 10))
                        g.moveLeft(gx); g.moveTop(gy)
                        self.setGeometry(g)
                        restored = True
                except Exception:
                    restored = False
            if not restored:
                # Center a good default
                g = QRect(0, 0, w, h)
                g.moveCenter(avail.center())
                self.setGeometry(g)
            # Persist on close
            try:
                self._persist_geometry = True
            except Exception:
                pass
        except Exception:
            # Never break startup on geometry heuristics
            pass

    def closeEvent(self, event):
        try:
            if hasattr(self, "studio_page"):
                self.studio_page.close_page()
            if getattr(self, "_persist_geometry", False):
                settings = QSettings("2ByteASR", "2ByteASR")
                g = self.geometry()
                if g.width() >= 200 and g.height() >= 200:
                    settings.setValue("mainWindow/geometry", [g.x(), g.y(), g.width(), g.height()])
                    settings.sync()
        except Exception:
            pass
        super().closeEvent(event)

    def _open_model_workshop(self):
        self.workshop_page.update_runtime_settings(self.legacy.RUNTIME_SETTINGS)
        self.workshop_page.restore_active_navigation()
        self.pages.setCurrentWidget(self.workshop_page)

    def _open_subtitle_studio(self, project_path=None):
        transition_started = time.perf_counter()
        # Resolve the Studio shell before changing the stack so the first
        # Studio paint already owns the final geometry.
        self.app_header.hide()
        if hasattr(self, "bottom_bar"):
            self.bottom_bar.hide()
        self.layout().activate()
        self.pages.setCurrentWidget(self.studio_page)
        self.pages.layout().activate()
        self.last_studio_transition_profile = {
            "request_to_layout_settled_ms": round((time.perf_counter() - transition_started) * 1000, 3)
        }
        candidate = str(
            project_path
            or getattr(self, "_last_studio_project", "")
            or self.studio_page.most_recent_project()
            or ""
        )
        if candidate and Path(candidate).is_file():
            self.studio_page.open_project(candidate)
            project = self.studio_page.project
            profile_id = str(project.studio_state.get("profile_id", "")) if project else ""
            profile = self.profile_store.get(profile_id)
            if profile is not None:
                self._apply_project_profile(profile, mark_used=False)
        elif not project_path:
            self.studio_page.open_project_dialog()

    def _return_to_settings(self):
        self._refresh_available_asr_choices()
        self.pages.setCurrentWidget(self.settings_scroll)

    def _open_recognition_history(self):
        self.pages.setCurrentWidget(self.history_page)

    def _refresh_available_asr_choices(self):
        """Refresh selectors after a model workshop install or uninstall."""
        if not hasattr(self, "primary_asr_backend"):
            return
        saved_models = self.legacy.RUNTIME_SETTINGS.get("models", {})
        current_models = {
            "primary_asr_backend": self.primary_asr_backend.currentData(),
            "qwen_asr_backend": self.qwen_asr_backend.currentData(),
            "firered_asr_backend": self.firered_asr_backend.currentData(),
        }
        # A saved first-run choice is intentionally absent from selectors until
        # its files are complete.  Preserve that pending choice across workshop
        # refreshes so a successful download activates the requested combination
        # instead of silently replacing its timeline with "off".
        pending_keys = {
            item[0] for item in getattr(self, "_missing_saved_asr_backends", ())
        }
        for key in pending_keys:
            current_models[key] = saved_models.get(key, current_models.get(key))
        live_settings = {
            "models": {
                **saved_models,
                **current_models,
            }
        }
        self._missing_saved_asr_backends = populate_available_asr_choices(
            self.primary_asr_backend,
            self.qwen_asr_backend,
            self.firered_asr_backend,
            live_settings,
        )
        self._apply_asr_backend_mode()

    def _open_terms_from_workshop(self):
        self._manage_terms()

    def _open_terms_from_history(self):
        self._manage_terms()

    def _open_ai_from_workshop(self):
        """Open the exact same AI configuration component used on the home page."""
        panel = self.ai_panel
        dialog = SpringDialog(self)
        dialog.setWindowTitle("AI 模型 / 智能断句")
        dialog.setWindowIcon(_app_icon())
        dialog.resize(980, 660)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        heading = QLabel("AI 模型 / 智能断句")
        heading.setObjectName("termLibraryTitle")
        layout.addWidget(heading)
        note = QLabel("与字幕识别主页共用同一套供应商、模型、Base URL、密钥和开关配置。")
        note.setObjectName("muted")
        layout.addWidget(note)
        panel.setVisible(True)
        panel.set_expanded(True, animate=False)
        layout.addWidget(panel, 1)
        close = AnimatedButton("完成")
        close.setObjectName("primary")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()
        layout.removeWidget(panel)
        panel.setParent(self.settings_page_widget)
        insert_at = max(0, self.settings_page_layout.indexOf(self.settings_action_bar))
        self.settings_page_layout.insertWidget(insert_at, panel)
        panel.set_expanded(False, animate=False)
        panel.hide()
        self.setting_tiles["ai"].setChecked(False)
        self.workshop_page.restore_active_navigation()

    def _open_task_settings_from_workshop(self):
        """Host the existing task/cache controls in one workshop-owned dialog."""
        dialog = SpringDialog(self)
        dialog.setWindowTitle("高级设置 / 任务设置")
        dialog.setWindowIcon(_app_icon())
        dialog.resize(860, 560)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        title = QLabel("高级设置 / 任务设置")
        title.setObjectName("termLibraryTitle")
        layout.addWidget(title)
        note = QLabel("统一管理对白覆盖、复核轨、说话人数、缓存刷新和已有字幕覆盖策略。")
        note.setObjectName("muted")
        layout.addWidget(note)
        for panel in (self.advanced_disclosure, self.advanced_panel):
            panel.setVisible(True)
            panel.set_expanded(True, animate=False)
            layout.addWidget(panel)
        reset_teach = AnimatedButton("重置教学提示")
        reset_teach.setObjectName("outline")
        reset_teach.setIcon(_icon("fa5s.redo"))
        reset_teach.setToolTip("让 Studio、剃刀和优先审核的一次性提示重新显示")
        reset_teach.clicked.connect(self._reset_teach_hints)
        layout.addWidget(reset_teach, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        close = AnimatedButton("完成")
        close.setObjectName("primary")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()
        mode = str(self.dialogue_coverage.currentData() or "all_dialogue")
        self.legacy.RUNTIME_SETTINGS.setdefault("switches", {})[
            "dialogue_coverage_mode"
        ] = mode
        try:
            validated, _path, _warnings = save_runtime_settings(
                self.legacy.RUNTIME_SETTINGS
            )
            self.legacy.RUNTIME_SETTINGS = validated
        except Exception:
            pass
        for panel in (self.advanced_disclosure, self.advanced_panel):
            layout.removeWidget(panel)
            panel.setParent(self.settings_page_widget)
            panel.set_expanded(False, animate=False)
            panel.hide()
        self.workshop_page.restore_active_navigation()

    def _reset_teach_hints(self) -> None:
        self.studio_page._teach_hints.reset()
        self.term_hint.setText("教学提示已重置；下次进入相应功能时会再次显示。")

    def _open_qwen_api_from_workshop(self):
        self._apply_asr_api_preset("dashscope")

    def _apply_asr_api_preset(self, preset_key: str):
        preset = ASR_API_PRESETS.get(str(preset_key))
        if preset is None:
            QMessageBox.warning(self, "无法配置 API", f"未知的 ASR API 预设：{preset_key}")
            return
        target_combo = (
            self.primary_asr_backend
            if getattr(getattr(self, "workshop_page", None), "api_target_role", "") == "primary"
            else self.qwen_asr_backend
        )
        index = target_combo.findData("api")
        if index >= 0:
            target_combo.setCurrentIndex(index)
        provider_index = self.qwen_asr_api_provider.findData(preset_key)
        if provider_index >= 0:
            self.qwen_asr_api_provider.setCurrentIndex(provider_index)
        if preset_key != "custom":
            self.qwen_asr_api_model.setText(preset["model"])
            self.qwen_asr_api_url.setText(preset["url"])
        self.asr_save_status.setObjectName("statusWarn")
        self.asr_save_status.setText(f"已载入 {preset['label']}；请填写该服务的 API Key 后保存")
        self.asr_save_status.style().unpolish(self.asr_save_status)
        self.asr_save_status.style().polish(self.asr_save_status)
        self._open_api_key_dialog()

    def _apply_workshop_backend(self, role: str, value: str):
        self._refresh_available_asr_choices()
        combo = (
            self.primary_asr_backend
            if role == "primary"
            else (self.qwen_asr_backend if role == "qwen" else self.firered_asr_backend)
        )
        index = combo.findData(value)
        if index < 0:
            QMessageBox.warning(self, "无法切换模型", f"不支持的识别后端：{role} / {value}")
            return
        combo.setCurrentIndex(index)
        if self._save_asr_configuration(show_feedback=False):
            self.workshop_page.update_runtime_settings(self.legacy.RUNTIME_SETTINGS)

    def _set_update_idle(self):
        self.update_button.setEnabled(True)
        self.update_button.setText("检查更新")

    def _check_updates(self):
        if self.update_check_worker and self.update_check_worker.isRunning():
            return
        self.update_button.setEnabled(False)
        self.update_button.setText("正在检查…")
        worker = UpdateCheckWorker(self)
        self.update_check_worker = worker
        worker.result_ready.connect(self._update_check_finished)
        worker.failed.connect(self._update_check_failed)
        worker.finished.connect(self._set_update_idle)
        worker.start()

    def _update_check_failed(self, detail: str):
        message = QMessageBox(self)
        message.setWindowTitle("检查更新失败")
        message.setIcon(QMessageBox.Icon.Warning)
        message.setText("暂时无法连接更新服务器。")
        message.setInformativeText(f"{detail}\n\n可稍后重试，或打开发布页手动下载。")
        open_release = message.addButton("打开发布页", QMessageBox.ButtonRole.AcceptRole)
        message.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        message.exec()
        if message.clickedButton() is open_release:
            QDesktopServices.openUrl(QUrl(RELEASE_PAGE))

    def _update_check_finished(self, info):
        if not info.newer:
            QMessageBox.information(
                self,
                "已经是最新版",
                f"当前版本 {info.current_version}，发布版 {info.latest_version}。",
            )
            return
        if not info.can_self_update:
            answer = QMessageBox.question(
                self,
                "发现新版本",
                f"发现 2ByteASR {info.latest_version}。这个旧版尚不支持一键增量更新，"
                "可以下载新版安装包直接覆盖安装；模型、环境和设置都会保留。\n\n现在打开下载页吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                QDesktopServices.openUrl(QUrl(info.installer_url or info.release_url))
            return
        answer = QMessageBox.question(
            self,
            "发现新版本",
            f"发现 2ByteASR {info.latest_version}（当前 {info.current_version}）。\n\n"
            "是否下载小型更新包？下载完成后程序会退出、覆盖程序文件并自动重新打开；"
            "不会重新下载模型或 Python 环境。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._download_update(info)

    def _download_update(self, info):
        if self.update_download_worker and self.update_download_worker.isRunning():
            return
        local_data = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        destination = local_data / "updates"
        self.update_button.setEnabled(False)
        self.update_button.setText("下载更新 0%")
        worker = UpdateDownloadWorker(info, destination)
        self.update_download_worker = worker
        worker.progress_changed.connect(self._update_download_progress)
        worker.completed.connect(self._update_download_finished)
        worker.failed.connect(self._update_download_failed)
        worker.finished.connect(self._set_update_idle)
        worker.start()

    def _update_download_progress(self, received: int, total: int):
        if total > 0:
            percent = min(100, int(received * 100 / total))
            self.update_button.setText(f"下载更新 {percent}%")
        else:
            self.update_button.setText(f"已下载 {received / 1048576:.1f} MB")

    def _update_download_failed(self, detail: str):
        QMessageBox.warning(
            self,
            "更新下载失败",
            f"更新未修改任何程序文件。可稍后重试或直接覆盖安装新版。\n\n{detail}",
        )

    def _update_download_finished(self, package_path: str, checksum: str):
        try:
            launch_update_helper(Path(package_path), checksum, wait_pid=os.getpid())
        except Exception as exc:  # noqa: BLE001 - retain verified package for retry
            QMessageBox.critical(self, "无法启动更新", str(exc))
            return
        self.update_button.setText("正在重启…")
        QApplication.quit()

    def _queue_workflow_show(self):
        return

    def _queue_workflow_hide(self):
        return

    def _keep_workflow_open(self):
        return

    def show_workflow_popover(self):
        return

    def _collapse_workflow(self):
        self._workflow_expanded = False
        self.workflow.hide()

    def _workflow_animation_finished(self):
        self.workflow.hide()

    def _settings_page(self):
        page = QWidget()
        page.setObjectName("settingsPage")
        layout = QVBoxLayout(page)
        self.settings_page_widget = page
        self.settings_page_layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        page_heading = QHBoxLayout()
        page_heading.setSpacing(12)
        title = QLabel("本批字幕")
        title.setObjectName("sectionTitle")
        # P0: allow natural width; CN text must not truncate. Max was causing squeeze on some locales.
        title.setMaximumWidth(320)
        page_heading.addWidget(title)
        page_subtitle = QLabel("依次确认素材、当前内容、启用词库和识别方案")
        page_subtitle.setObjectName("pageSubtitle")
        page_heading.addWidget(page_subtitle)
        page_heading.addStretch(1)
        layout.addLayout(page_heading)
        # 素材区放在最上方：整张卡片是选择/拖放主操作。
        self.media_frame = MediaPickCard()
        self.media_frame.setProperty("dropActive", False)
        self.media_frame.setMinimumHeight(66)
        self.media_frame.activated.connect(self._choose_media)
        media_row = QHBoxLayout(self.media_frame)
        media_row.setContentsMargins(12, 8, 12, 8)
        media_icon = QLabel()
        media_icon.setPixmap(_icon("fa5s.file-audio").pixmap(QSize(20, 20)))
        media_row.addWidget(media_icon)
        media_row.addWidget(QLabel("本地素材"))
        media_row.addSpacing(20)
        media_text = QVBoxLayout()
        media_text.setSpacing(1)
        self.media_name = QLabel("")
        self.media_name.setStyleSheet("font-weight: 700; color: #5d3e20;")
        self.media_drop_hint = QLabel("可把视频 / 音频拖到窗口，或按回车选择")
        self.media_drop_hint.setObjectName("dropHint")
        media_text.addWidget(self.media_name)
        media_text.addWidget(self.media_drop_hint)
        media_row.addLayout(media_text, 1)
        self.choose_media_button = AnimatedButton("选择素材")
        self.choose_media_button.setIcon(_icon("fa5s.folder-open"))
        self.choose_media_button.clicked.connect(self._choose_media)
        media_row.addWidget(self.choose_media_button)
        layout.addWidget(self.media_frame)
        surface = QFrame()
        surface.setObjectName("settingsSurface")
        # P0 Resize: allow vertical growth on tall windows; keep a sensible minimum for density.
        surface.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
        surface.setMinimumHeight(320)
        self.settings_surface = surface
        surface_layout = QHBoxLayout(surface)
        surface_layout.setContentsMargins(22, 18, 22, 18)
        surface_layout.setSpacing(22)
        left = QVBoxLayout()
        left.setSpacing(10)
        self.settings_left_column = left
        content_profile = QFrame()
        content_profile.setObjectName("homeContentProfile")
        self.content_profile_card = content_profile
        profile_layout = QVBoxLayout(content_profile)
        profile_layout.setContentsMargins(16, 14, 16, 16)
        profile_layout.setSpacing(8)
        current_eyebrow = QLabel("当前内容")
        current_eyebrow.setObjectName("muted")
        profile_layout.addWidget(current_eyebrow)
        self.current_content_title = QLabel("通用内容")
        self.current_content_title.setObjectName("contentHeroTitle")
        profile_layout.addWidget(self.current_content_title)
        name_label = QLabel("游戏 / 内容名称")
        name_label.setStyleSheet("font-weight: 600;")
        profile_layout.addWidget(name_label)
        self.game_box = EditableHistoryCombo()
        choices = []
        seen = set()
        for value in (*self.legacy.load_runtime_game_history(), *self.legacy.BUILTIN_GAME_PROFILES):
            canonical = self.legacy.canonicalize_runtime_game_name(value)
            identity = self.legacy.runtime_game_identity(canonical)
            if canonical and identity not in seen:
                choices.append(canonical)
                seen.add(identity)
        self.game_box.addItems(choices)
        self.game_box.setCurrentIndex(-1)
        self.game_box.setPlaceholderText("选择历史记录或内置游戏，也可以直接输入；留空为通用模式")
        self.game_box.setToolTip("点击右侧箭头选择历史记录或内置游戏；输入新名称也会自动保存")
        profile_layout.addWidget(self.game_box)
        self.terms = SwitchControl("游戏术语增强")
        self.terms.setToolTip("本地图鉴候选 + 联网复核；PVP 内容建议开启")
        self.game_box.currentTextChanged.connect(self._auto_enable_terms)
        self.game_box.currentTextChanged.connect(self._refresh_asr_summary)
        self.game_box.currentTextChanged.connect(
            lambda value: self.current_content_title.setText(value.strip() or "通用内容")
        )
        # 术语增强开关与术语库入口同区：两者是同一件事的深浅两级。
        terms_row = QHBoxLayout()
        terms_row.setSpacing(8)
        terms_row.addWidget(self.terms, 1)
        terms_help = AnimatedButton("ⓘ")
        terms_help.setObjectName("flat")
        terms_help.setFixedSize(28, 28)
        terms_help.setToolTip(
            "本地图鉴候选 + 联网复核，提高游戏专名识别准确度；PVP 等内容建议开启。"
        )
        terms_help.clicked.connect(
            lambda: QMessageBox.information(
                self,
                "术语增强说明",
                "术语增强会把本批启用的词库和已确认专名作为识别参考。\n\n"
                "本地图鉴只提供弱候选，不会仅凭名字相似强制改字；"
                "联网复核时再结合上下文确认专名。\n\n"
                "游戏、PVP 或专名密集的内容建议开启；通用闲聊可关闭。",
            )
        )
        terms_row.addWidget(terms_help)
        manage = AnimatedButton("术语库")
        manage.setIcon(_icon("fa5s.book-open"))
        manage.clicked.connect(self._manage_terms)
        manage.setMaximumWidth(130)  # soft; CN label must not truncate
        terms_row.addWidget(manage)
        profile_layout.addLayout(terms_row)
        # 手动添加术语：入口收敛到术语库；首页不再常驻添加框（批准图 #1/#2）。
        self.term_input = QLineEdit()
        self.term_input.setPlaceholderText("添加专名（角色名 / 技能名 / 物品名），回车确认")
        self.term_input.setToolTip("手动确认的专名会作为强参考参与本地校对，也会进入联网复核候选")
        self.term_input.returnPressed.connect(self._add_custom_term)
        self.term_input.hide()
        # 术语添加反馈行（平时为空，添加后由 _add_custom_term 填充）
        term_hint = QLabel("")
        term_hint.setObjectName("muted")
        term_hint.setWordWrap(True)
        profile_layout.addWidget(term_hint)
        self.term_hint = term_hint
        profile_layout.addStretch(1)
        left.addWidget(content_profile, 3)

        # 本批字幕词库：单独呈现状态、用途和管理入口。
        batch_glossary = QFrame()
        batch_glossary.setObjectName("homeBatchGlossary")
        self.batch_glossary_card = batch_glossary
        batch_layout = QVBoxLayout(batch_glossary)
        batch_layout.setContentsMargins(16, 14, 16, 14)
        batch_layout.setSpacing(7)
        enabled_label = QLabel("本批字幕词库")
        enabled_label.setObjectName("homeCardTitle")
        batch_layout.addWidget(enabled_label)
        self.batch_glossary_status = QLabel("当前未启用词库")
        self.batch_glossary_status.setObjectName("homeGlossaryStatus")
        self.batch_glossary_status.setWordWrap(True)
        batch_layout.addWidget(self.batch_glossary_status)
        glossary_note = QLabel("启用后用于专名、角色名与错词修正")
        glossary_note.setObjectName("muted")
        glossary_note.setWordWrap(True)
        batch_layout.addWidget(glossary_note)
        self.glossary_chips_layout = QHBoxLayout()
        self.glossary_chips_layout.setSpacing(6)
        batch_layout.addLayout(self.glossary_chips_layout)
        self.add_glossary_button = AnimatedButton("+ 添加词库")
        self.add_glossary_button.setObjectName("outline")
        self.add_glossary_button.clicked.connect(self._pick_glossaries)
        batch_layout.addWidget(self.add_glossary_button)
        left.addWidget(batch_glossary, 2)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.settings_right_column = right
        recognition_header = QHBoxLayout()
        recognition_header.setSpacing(8)
        recognition_heading = QLabel("识别方案")
        recognition_heading.setObjectName("termGameTitle")
        recognition_header.addWidget(recognition_heading)
        recognition_header.addStretch(1)
        self.home_task_settings_button = AnimatedButton("高级设置")
        self.home_task_settings_button.setObjectName("outline")
        self.home_task_settings_button.setIcon(_icon("fa5s.cog"))
        self.home_task_settings_button.setToolTip("设置对白覆盖、说话人数、复核轨与缓存策略")
        self.home_task_settings_button.clicked.connect(
            self._open_task_settings_from_workshop
        )
        recognition_header.addWidget(self.home_task_settings_button)
        right.addLayout(recognition_header)
        recognition_note = QLabel("三个角色协作，可点击任一模型卡进行更换")
        recognition_note.setObjectName("pageSubtitle")
        right.addWidget(recognition_note)
        profile_row = QHBoxLayout()
        profile_row.setSpacing(7)
        profile_label = QLabel("当前方案")
        profile_label.setObjectName("fieldLabel")
        profile_row.addWidget(profile_label)
        self.project_profile_combo = FramelessPopupCombo()
        self.project_profile_combo.setObjectName("projectProfileCombo")
        self.project_profile_combo.setToolTip("保存并复用模型、词库、样式、输出与审核设置")
        self.project_profile_combo.currentIndexChanged.connect(self._project_profile_selected)
        profile_row.addWidget(self.project_profile_combo, 1)
        self.project_profile_manage = AnimatedButton("")
        self.project_profile_manage.setObjectName("outline")
        self.project_profile_manage.setIcon(_icon("fa5s.ellipsis-h"))
        self.project_profile_manage.setToolTip("管理 Project / Game Profile")
        self.project_profile_manage.setFixedSize(34, 32)
        self.project_profile_manage.clicked.connect(self._show_project_profile_menu)
        profile_row.addWidget(self.project_profile_manage)
        right.addLayout(profile_row)
        self.profile_recommendation = QLabel("")
        self.profile_recommendation.setObjectName("muted")
        self.profile_recommendation.setWordWrap(True)
        right.addWidget(self.profile_recommendation)
        self._refresh_project_profile_combo()
        plan_row = QHBoxLayout()
        plan_row.setSpacing(7)
        plan_label = QLabel("先选目标")
        plan_label.setObjectName("fieldLabel")
        plan_row.addWidget(plan_label)
        self.recognition_mode_combo = FramelessPopupCombo()
        self.recognition_mode_combo.setObjectName("recognitionPlanCombo")
        for plan in plan_options():
            self.recognition_mode_combo.addItem(plan.label, plan.key)
        self.recognition_mode_combo.setToolTip("新手只需选择目标；高级用户可切换到自定义并继续使用模型卡")
        self.recognition_mode_combo.currentIndexChanged.connect(self._apply_recognition_plan_from_ui)
        plan_row.addWidget(self.recognition_mode_combo, 1)
        self.recognition_plan_hint = QLabel("")
        self.recognition_plan_hint.setObjectName("muted")
        self.recognition_plan_hint.setWordWrap(True)
        plan_row.addWidget(self.recognition_plan_hint, 2)
        right.addLayout(plan_row)
        # 识别方案：三张角色模型卡（批准图核心区）
        from twobyteasr.ui_recognition import RecognitionPlanWidget

        self.recognition_plan = RecognitionPlanWidget()
        self.recognition_plan.role_requested.connect(self._open_model_picker)
        self.recognition_plan.recovery_requested.connect(self._recognition_recovery)
        right.addWidget(self.recognition_plan, 1)
        # 兼容属性：旧测试/逻辑引用（内容由 _refresh_asr_summary 同步）
        self.recognition_summary = QLabel("")
        self.recognition_summary.hide()
        self.run_summary = QLabel("")
        self.run_summary.hide()
        self.run_next_action = QLabel("")
        self.run_next_action.hide()
        self.recognition_action = AnimatedButton("")
        self.recognition_action.hide()
        surface_layout.addLayout(left, 44)
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setStyleSheet(f"color: {LINE};")
        surface_layout.addWidget(divider)
        surface_layout.addLayout(right, 56)
        layout.addWidget(surface)

        settings = self.legacy.RUNTIME_SETTINGS
        self.asr_panel = CollapsibleFrame(
            "语音识别增强后端",
            "fa5s.microphone-alt",
            expanded=False,
        )
        asr_form = QFormLayout()
        asr_form.setHorizontalSpacing(14)
        asr_form.setVerticalSpacing(9)
        self.primary_asr_backend = FramelessPopupCombo()
        self.qwen_asr_backend = FramelessPopupCombo()
        self.qwen_asr_api_provider = FramelessPopupCombo()
        for key, preset in ASR_API_PRESETS.items():
            self.qwen_asr_api_provider.addItem(preset["label"], key)
        api_provider = settings["models"].get("qwen_asr_api_provider", "dashscope")
        self.qwen_asr_api_provider.setCurrentIndex(
            max(0, self.qwen_asr_api_provider.findData(api_provider))
        )
        self.qwen_asr_api_model = QLineEdit(
            settings["models"].get("qwen_asr_api_model", "qwen3-asr-flash")
        )
        self.qwen_asr_api_url = QLineEdit(
            settings["models"].get("qwen_asr_api_url", "")
        )
        self.qwen_asr_api_key = QLineEdit()
        self.qwen_asr_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        qwen_key, qwen_key_source = resolve_api_key("qwen_asr")
        self.qwen_asr_api_key.setPlaceholderText(
            f"已配置：{qwen_key_source}" if qwen_key else "请输入当前 ASR 服务的 API Key"
        )
        # P0-4: "获取模型" flow. Prefer dropdown from /v1/models; manual entry is fallback.
        self.qwen_fetch_models_btn = AnimatedButton("获取模型")
        self.qwen_fetch_models_btn.setObjectName("outline")
        self.qwen_fetch_models_btn.setToolTip("调用该服务的 /v1/models 自动列出可用模型")
        self.qwen_models_combo = FramelessPopupCombo()
        self.qwen_models_combo.setEditable(False)
        self.qwen_models_combo.setMinimumContentsLength(18)
        self.qwen_models_combo.setVisible(False)  # shown after a successful fetch
        self.qwen_models_status = QLabel("")
        self.qwen_models_status.setObjectName("muted")
        self.qwen_models_status.setVisible(False)
        # Wire: selecting in fetched list writes into the canonical text field used by save
        def _apply_fetched_model(idx: int):
            try:
                txt = self.qwen_models_combo.itemText(idx) if idx >= 0 else ""
                if txt:
                    self.qwen_asr_api_model.setText(txt)
            except Exception:
                pass
        self.qwen_models_combo.activated.connect(_apply_fetched_model)
        self.qwen_fetch_models_btn.clicked.connect(self._fetch_asr_models)
        self.firered_asr_backend = FramelessPopupCombo()
        self._missing_saved_asr_backends = populate_available_asr_choices(
            self.primary_asr_backend,
            self.qwen_asr_backend,
            self.firered_asr_backend,
            settings,
        )
        asr_form.addRow("主力转写模型", self.primary_asr_backend)
        asr_form.addRow("文字复核模型", self.qwen_asr_backend)
        self.qwen_api_provider_label = QLabel("API 服务")
        asr_form.addRow(self.qwen_api_provider_label, self.qwen_asr_api_provider)
        self.qwen_api_model_label = QLabel("API 模型")
        asr_form.addRow(self.qwen_api_model_label, self.qwen_asr_api_model)
        self.qwen_api_url_label = QLabel("API 地址")
        asr_form.addRow(self.qwen_api_url_label, self.qwen_asr_api_url)
        self.qwen_api_key_label = QLabel("API 密钥")
        asr_form.addRow(self.qwen_api_key_label, self.qwen_asr_api_key)
        # P0-4: 获取模型按钮 + 自动下拉（优先）；保留原模型文本框作为手动回退。
        fetch_row = QHBoxLayout()
        fetch_row.addWidget(self.qwen_fetch_models_btn)
        fetch_row.addStretch(1)
        asr_form.addRow("自动获取", fetch_row)
        asr_form.addRow("可用模型（自动）", self.qwen_models_combo)
        asr_form.addRow("", self.qwen_models_status)
        # 说明：选择后会写入“API 模型”文本框；若厂商不支持 /v1/models，可直接手动填写。
        asr_form.addRow("API 模型（可手动）", self.qwen_asr_api_model)
        asr_form.addRow("字幕时间轴", self.firered_asr_backend)
        self.asr_panel.content_layout.addLayout(asr_form)
        asr_note = QLabel(
            "MOSS 仍是长视频与多人内容的推荐主力；其它主力模型当前按单说话人输出，适合单人、轻量或多语种素材。"
            "本地 Qwen 通常识别更准确，会为每个时间片段增加一份独立文字与词汇证据；"
            "API 可选阿里百炼、Groq、OpenAI 或自定义兼容服务，更快且不占本地显存，"
            "但需要对应服务的 Key，识别精度和国内可访问性取决于服务商。"
            "两者都只提供文字复核；选择字幕时间轴后输出 SRT，关闭时只输出 TXT。"
        )
        asr_note.setWordWrap(True)
        asr_note.setObjectName("muted")
        self.asr_panel.content_layout.addWidget(asr_note)
        asr_actions = QHBoxLayout()
        self.asr_save_status = QLabel("可单独保存，API 密钥使用 Windows DPAPI 加密")
        self.asr_save_status.setObjectName("muted")
        if self._missing_saved_asr_backends:
            self.asr_save_status.setObjectName("statusWarn")
            self.asr_save_status.setText("原配置中的本地模型尚未安装，已自动切换到可用选项")
        # Inline help (ⓘ) preferred. Opens a compact popover; "查看完整教程" opens a proper dialog.
        self.qwen_api_help_button = AnimatedButton("ⓘ")
        self.qwen_api_help_button.setObjectName("outline")
        self.qwen_api_help_button.setToolTip("API 帮助 · 悬停或点击查看简要说明")
        self.qwen_api_help_button.setFixedWidth(36)
        self.qwen_api_help_button.clicked.connect(self._show_qwen_asr_api_inline_help)
        self.save_asr_button = AnimatedButton("保存识别后端")
        self.save_asr_button.setObjectName("outline")
        self.save_asr_button.setIcon(_icon("fa5s.save"))
        self.save_asr_button.clicked.connect(
            lambda: self._save_asr_configuration(show_feedback=True)
        )
        asr_actions.addWidget(self.asr_save_status, 1)
        asr_actions.addWidget(self.qwen_api_help_button)
        asr_actions.addWidget(self.save_asr_button)
        self.asr_panel.content_layout.addLayout(asr_actions)
        self.qwen_asr_backend.currentIndexChanged.connect(
            self._apply_asr_backend_mode
        )
        self.qwen_asr_backend.currentIndexChanged.connect(self._refresh_recognition_recommendation)
        self.primary_asr_backend.currentIndexChanged.connect(
            self._apply_asr_backend_mode
        )
        self.primary_asr_backend.currentIndexChanged.connect(self._refresh_recognition_recommendation)
        self.firered_asr_backend.currentIndexChanged.connect(self._refresh_recognition_recommendation)
        self.qwen_asr_api_provider.currentIndexChanged.connect(
            self._asr_api_provider_changed
        )
        self.qwen_asr_api_provider.currentIndexChanged.connect(self._try_restore_asr_models_from_cache)
        self.qwen_asr_api_url.textChanged.connect(self._try_restore_asr_models_from_cache)
        for control, signal in (
            (self.primary_asr_backend, self.primary_asr_backend.currentIndexChanged),
            (self.qwen_asr_backend, self.qwen_asr_backend.currentIndexChanged),
            (self.qwen_asr_api_provider, self.qwen_asr_api_provider.currentIndexChanged),
            (self.qwen_asr_api_model, self.qwen_asr_api_model.textChanged),
            (self.qwen_asr_api_url, self.qwen_asr_api_url.textChanged),
            (self.qwen_asr_api_key, self.qwen_asr_api_key.textChanged),
            (self.firered_asr_backend, self.firered_asr_backend.currentIndexChanged),
        ):
            signal.connect(self._mark_asr_configuration_dirty)
        self._apply_asr_backend_mode()
        self._refresh_asr_summary()
        # Best-effort: prefill combo from cache on first paint if we have a base URL
        QTimer.singleShot(0, self._try_restore_asr_models_from_cache)
        # 识别增强入口已删除（批准图）：模型选择集中到识别方案角色卡；
        # 表单对象保留（逻辑引用），不再渲染到首页。
        self.asr_panel.hide()
        self.asr_panel.set_expanded(False, animate=False)

        self.ai_panel = CollapsibleFrame(
            "AI 智能断句",
            "fa5s.project-diagram",
            expanded=False,
        )
        self.ai_grouping = SwitchControl("全文断句使用 AI（关闭后使用本地规则）")
        self.ai_grouping.setChecked(
            settings["switches"].get("use_ai_grouping", True)
        )
        self.ai_grouping.setToolTip(
            "关闭后不请求断句模型，也不需要断句 API Key；将使用 MOSS 自然语句、FireRed 停顿与本地护栏断句。"
        )
        self.ai_panel.content_layout.addWidget(self.ai_grouping)
        self.unified_glm = SwitchControl("同一云端模型负责字幕校对与全文断句（推荐）")
        self.unified_glm.setChecked(
            settings["switches"].get("unified_glm_processing", True)
        )
        self.ai_panel.content_layout.addWidget(self.unified_glm)
        endpoint_row = QHBoxLayout()
        self.polish_editor = EndpointEditor("字幕校对模型", CORAL, "polish", settings)
        self.group_editor = EndpointEditor("全文断句模型", BLUE, "group", settings)
        endpoint_row.addWidget(self.polish_editor, 1)
        endpoint_row.addWidget(self.group_editor, 1)
        self.ai_panel.content_layout.addLayout(endpoint_row)
        prompt_row = QHBoxLayout()
        self.share_key = SwitchControl("两阶段共用新填写的校对密钥")
        self.share_key.setChecked(True)
        prompt_button = AnimatedButton("查看项目内置提示词")
        prompt_button.setObjectName("linkButton")
        prompt_button.setIcon(_icon("fa5s.info-circle"))
        prompt_button.clicked.connect(lambda: PromptDialog(self).exec())
        self.save_ai_button = AnimatedButton("保存 AI 配置")
        self.save_ai_button.setObjectName("outline")
        self.save_ai_button.setIcon(_icon("fa5s.save"))
        self.save_ai_button.clicked.connect(
            lambda: self._save_ai_configuration(show_feedback=True)
        )
        prompt_row.addWidget(self.share_key)
        prompt_row.addStretch(1)
        prompt_row.addWidget(prompt_button)
        prompt_row.addWidget(self.save_ai_button)
        self.ai_panel.content_layout.addLayout(prompt_row)
        self.ai_save_status = QLabel("供应商、模型、地址和新填写的密钥可在这里单独保存")
        self.ai_save_status.setObjectName("muted")
        self.ai_panel.content_layout.addWidget(self.ai_save_status)
        self.ai_grouping.toggled.connect(self._apply_ai_grouping_mode)
        self.unified_glm.toggled.connect(self._apply_unified_glm_mode)
        self.ai_panel.toggled.connect(self._schedule_ai_panel_visibility)
        self.ai_panel.animation.finished.connect(self._ensure_ai_panel_visible)
        self.polish_editor.model.currentTextChanged.connect(self._refresh_ai_summary)
        self.group_editor.model.currentTextChanged.connect(self._refresh_ai_summary)
        for editor in (self.polish_editor, self.group_editor):
            editor.provider.currentIndexChanged.connect(self._mark_ai_configuration_dirty)
            editor.provider.currentIndexChanged.connect(self._refresh_ai_summary)
            editor.model.currentTextChanged.connect(self._mark_ai_configuration_dirty)
            editor.base_url.textChanged.connect(self._mark_ai_configuration_dirty)
            editor.key.textChanged.connect(self._mark_ai_configuration_dirty)
        self.ai_grouping.toggled.connect(self._mark_ai_configuration_dirty)
        self.unified_glm.toggled.connect(self._mark_ai_configuration_dirty)
        self.share_key.toggled.connect(self._mark_ai_configuration_dirty)
        self._apply_ai_grouping_mode(self.ai_grouping.isChecked())
        # AI 智能断句留在主要工作区；任务/缓存设置收敛到模型工坊。

        self.advanced_disclosure = CollapsibleFrame("高级选项", "fa5s.sliders-h", expanded=False)
        self.advanced_disclosure.set_summary("对白覆盖 · 复核轨 · 预计说话人数")
        coverage_row = QHBoxLayout()
        coverage_label = QLabel("对白覆盖模式")
        self.dialogue_coverage = FramelessPopupCombo()
        self.dialogue_coverage.addItem("全部对白（推荐）", "all_dialogue")
        self.dialogue_coverage.addItem("主播优先", "host_priority")
        self.dialogue_coverage.addItem("仅主播", "host_only")
        coverage_mode = settings.get("switches", {}).get(
            "dialogue_coverage_mode", "all_dialogue"
        )
        coverage_index = self.dialogue_coverage.findData(coverage_mode)
        self.dialogue_coverage.setCurrentIndex(max(0, coverage_index))
        self.dialogue_coverage.setToolTip(
            "全部对白保留可信角色/NPC 对话；主播优先仅恢复有独立证据的其他说话人；仅主播沿用旧策略。"
        )
        coverage_row.addWidget(coverage_label)
        coverage_row.addWidget(self.dialogue_coverage)
        coverage_row.addStretch(1)
        self.advanced_disclosure.content_layout.addLayout(coverage_row)
        self.review_track = SwitchControl("输出疑似吞字幕复核轨")
        self.review_track.setChecked(self.legacy.RUNTIME_SETTINGS["switches"]["output_review_track"])
        self.review_track.setToolTip("默认关闭；复核轨保存到项目 review_tracks/")
        self.advanced_disclosure.content_layout.addWidget(self.review_track)
        speaker_row = QHBoxLayout()
        speaker_label = QLabel("预计说话人数")
        self.expected_speakers = FramelessPopupCombo()
        self.expected_speakers.addItems(["自动", "1", "2", "3", "4", "5", "6"])
        self.expected_speakers.setMaximumWidth(220)  # soft; avoid CN truncation in forms
        speaker_row.addWidget(speaker_label)
        speaker_row.addWidget(self.expected_speakers)
        speaker_row.addStretch(1)
        self.advanced_disclosure.content_layout.addLayout(speaker_row)

        self.advanced_panel = CollapsibleFrame("高级设置（缓存与覆盖）", "fa5s.cog", expanded=False)
        self.advanced_panel.set_summary("刷新校对 / 断句缓存 · 覆盖策略")
        advanced_row = QHBoxLayout()
        self.refresh_polish = SwitchControl("刷新字幕校对缓存")
        self.refresh_polish.setChecked(settings["cache"]["force_refresh_polish"])
        self.refresh_group = SwitchControl("刷新全文断句缓存")
        self.refresh_group.setChecked(settings["cache"]["force_refresh_group"])
        self.refresh_group.setEnabled(self.ai_grouping.isChecked())
        self.overwrite = FramelessPopupCombo()
        self.overwrite.addItem("覆盖已有结果", "overwrite")
        self.overwrite.addItem("跳过已有结果", "skip")
        self.overwrite.addItem("已有结果则报错", "error")
        advanced_row.addWidget(self.refresh_polish)
        advanced_row.addWidget(self.refresh_group)
        advanced_row.addStretch(1)
        advanced_row.addWidget(QLabel("已有字幕："))
        advanced_row.addWidget(self.overwrite)
        self.advanced_panel.content_layout.addLayout(advanced_row)
        # ------------------------------------------------------------
        # 首页只保留直接影响本批任务的 AI 智能断句入口。
        # ------------------------------------------------------------
        from twobyteasr.ui_widgets import SettingTile, make_tile_row

        self.setting_tiles: dict[str, SettingTile] = {}
        self._tile_panels = [
            ("ai", self.ai_panel, "AI 智能断句", "fa5s.project-diagram"),
        ]
        tiles = []
        for key, _panel, title, icon_name in self._tile_panels:
            tile = SettingTile(title, "", icon_name)
            self.setting_tiles[key] = tile
            tiles.append(tile)

            def _toggle(tile=tile, key=key):
                panels = {k: p for k, p, _t, _i in self._tile_panels}
                panel = panels[key]
                if tile.isChecked():
                    for other_key, other_panel, _t, _i in self._tile_panels:
                        if other_key != key:
                            other_panel.set_expanded(False, animate=False)
                            other_panel.setVisible(False)
                    panel.setVisible(True)
                    panel.set_expanded(True, animate=True)
                else:
                    panel.set_expanded(False, animate=True)
                    panel.setVisible(False)

            tile.toggled.connect(
                lambda _checked=False, tile=tile, key=key: _toggle(tile, key)
            )
        self._refresh_ai_summary()
        layout.addLayout(make_tile_row(tiles))
        for key, panel, _t, _i in self._tile_panels:
            layout.addWidget(panel)
            panel.toggled.connect(
                lambda checked, key=key: self.setting_tiles[key].setChecked(checked)
            )
            panel.set_expanded(False, animate=False)
            panel.setVisible(False)
        # 任务设置仍使用原控件作为运行参数的唯一来源，但不再占用首页。
        for panel in (self.advanced_disclosure, self.advanced_panel):
            panel.setParent(page)
            panel.setVisible(False)
        self.ai_panel.set_expanded(self.ai_panel._expanded, animate=False)
        # NOTE: The primary "取消 / 开始生成字幕" bar is now owned as self.bottom_bar
        # at the content_host level (fixed, outside any scroll). Do not add another here.
        if not self.ai_grouping.isChecked():
            has_required_keys = bool(resolve_api_key("polish")[0])
        elif self.unified_glm.isChecked():
            has_required_keys = bool(resolve_api_key("group")[0])
        else:
            has_required_keys = bool(
                resolve_api_key("polish")[0] and resolve_api_key("group")[0]
            )
        if not has_required_keys:
            self.ai_panel.set_expanded(True, animate=False)
        return page

    def _action_bar(self):
        # 操作条：左状态（就绪摘要）+ 右 取消 / 开始生成字幕
        bar = QFrame()
        bar.setObjectName("actionBar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(16, 10, 16, 10)
        self.action_status = QLabel("")
        self.action_status.setObjectName("statusGood")
        bar_layout.addWidget(self.action_status)
        bar_layout.addStretch(1)
        cancel = AnimatedButton("取消")
        cancel.setObjectName("outline")
        cancel.clicked.connect(self.close)
        self.start_button = AnimatedButton("开始生成字幕")
        self.start_button.setObjectName("primary")
        self.start_button.setIcon(_icon("fa5s.play-circle", "white"))
        self.start_button.setIconSize(QSize(24, 24))
        self.start_button.setMinimumWidth(220)
        self.start_button.setShortcut(QKeySequence("Ctrl+Return"))
        self.start_button.setToolTip("开始生成字幕 (Ctrl+Enter)")
        self.start_button.clicked.connect(self._start_run)
        bar_layout.addWidget(cancel)
        bar_layout.addSpacing(20)
        bar_layout.addWidget(self.start_button)
        self.action_bar = bar
        return bar

    def _progress_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 14, 24, 16)
        layout.setSpacing(10)

        hero = QFrame()
        hero.setObjectName("progressHero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(20, 15, 16, 15)
        hero_layout.setSpacing(13)
        hero_text = QVBoxLayout()
        hero_text.setSpacing(2)
        title = QLabel("2ByteASR 正在制作字幕")
        title.setStyleSheet("font-size: 22px; font-weight: 800;")
        hero_text.addWidget(title)
        self.progress_context = QLabel("正在准备任务…")
        self.progress_context.setObjectName("muted")
        hero_text.addWidget(self.progress_context)
        hero_layout.addLayout(hero_text, 1)
        self.progress_percent = QLabel("0%")
        self.progress_percent.setObjectName("progressPercent")
        hero_layout.addWidget(self.progress_percent)
        layout.addWidget(hero)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)
        self._progress_motion = QPropertyAnimation(self.progress_bar, b"value", self)
        self._progress_motion.setDuration(460)
        self._progress_motion.setEasingCurve(QEasingCurve.Type.OutCubic)

        phase_row = QHBoxLayout()
        phase_row.setSpacing(8)
        self.phase_cards = [
            ProgressPhaseCard("fa5s.wave-square", "本地识别", "转写与主播", GREEN),
            ProgressPhaseCard("fa5s.magic", "字幕校对", "模型安全纠错", AMBER),
            ProgressPhaseCard("fa5s.comment-alt", "全文断句", "语义与时间轴", BLUE),
            ProgressPhaseCard("fa5s.file-export", "字幕导出", "文稿与报告", CORAL),
        ]
        for card in self.phase_cards:
            phase_row.addWidget(card, 1)
        layout.addLayout(phase_row)

        detail_row = QHBoxLayout()
        detail_row.setSpacing(10)
        left_column = QVBoxLayout()
        left_column.setSpacing(10)

        current_card = QFrame()
        current_card.setObjectName("currentStageCard")
        current_layout = QVBoxLayout(current_card)
        current_layout.setContentsMargins(15, 12, 15, 13)
        current_layout.setSpacing(4)
        eyebrow_row = QHBoxLayout()
        eyebrow = QLabel("当前步骤")
        eyebrow.setObjectName("stageEyebrow")
        eyebrow_row.addWidget(eyebrow)
        self.running_indicator = RunningIndicator()
        eyebrow_row.addWidget(self.running_indicator)
        eyebrow_row.addStretch(1)
        self.stage_elapsed = QLabel("00:00")
        self.stage_elapsed.setObjectName("consoleBadge")
        eyebrow_row.addWidget(self.stage_elapsed)
        current_layout.addLayout(eyebrow_row)
        self.progress_stage = QLabel("等待启动")
        self.progress_stage.setObjectName("stageLarge")
        self.progress_stage.setWordWrap(True)
        current_layout.addWidget(self.progress_stage)
        self.progress_resource = QLabel("准备检查运行环境")
        self.progress_resource.setObjectName("muted")
        self.progress_resource.setWordWrap(True)
        current_layout.addWidget(self.progress_resource)
        self.active_tasks_label = QLabel("尚无运行中的子任务")
        self.active_tasks_label.setWordWrap(True)
        self.active_tasks_label.setStyleSheet(
            "background: #f6efe3; border-radius: 8px; padding: 7px 9px; color: #5f5d58;"
        )
        current_layout.addWidget(self.active_tasks_label)
        left_column.addWidget(current_card)

        feed_card = QFrame()
        feed_card.setObjectName("eventFeedCard")
        feed_layout = QVBoxLayout(feed_card)
        feed_layout.setContentsMargins(13, 10, 13, 11)
        feed_header = QHBoxLayout()
        feed_title = QLabel("任务动态")
        feed_title.setStyleSheet("font-size: 15px; font-weight: 800;")
        feed_header.addWidget(feed_title)
        feed_header.addStretch(1)
        feed_note = QLabel("结构化进度")
        feed_note.setObjectName("consoleBadge")
        feed_header.addWidget(feed_note)
        feed_layout.addLayout(feed_header)
        self.event_log = QListWidget()
        self.event_log.setObjectName("eventFeed")
        self.event_log.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.event_log.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.event_log.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        feed_layout.addWidget(self.event_log, 1)
        left_column.addWidget(feed_card, 1)
        detail_row.addLayout(left_column, 5)

        console_card = QFrame()
        console_card.setObjectName("consoleCard")
        console_layout = QVBoxLayout(console_card)
        console_layout.setContentsMargins(13, 10, 13, 11)
        console_header = QHBoxLayout()
        console_title = QLabel("完整运行日志")
        console_title.setStyleSheet("font-size: 15px; font-weight: 800;")
        console_header.addWidget(console_title)
        console_header.addStretch(1)
        console_badge = QLabel("已接入原 CMD 输出")
        console_badge.setObjectName("consoleBadge")
        console_header.addWidget(console_badge)
        console_layout.addLayout(console_header)
        self.console_log = QTextEdit()
        self.console_log.setObjectName("consoleLog")
        self.console_log.setReadOnly(True)
        self.console_log.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.console_log.document().setMaximumBlockCount(800)
        self.console_log.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.console_log.customContextMenuRequested.connect(
            self._show_console_context_menu
        )
        console_layout.addWidget(self.console_log, 1)
        detail_row.addWidget(console_card, 7)
        layout.addLayout(detail_row, 1)

        row = QHBoxLayout()
        self.progress_hint = QLabel("运行日志会同步保存在项目报告中")
        self.progress_hint.setObjectName("muted")
        row.addWidget(self.progress_hint)
        row.addStretch(1)
        self.cancel_run_button = AnimatedButton("安全取消")
        self.cancel_run_button.setObjectName("danger")
        self.cancel_run_button.setShortcut(QKeySequence("Escape"))
        self.cancel_run_button.setToolTip("安全取消当前任务 (Esc)")
        self.cancel_run_button.clicked.connect(self._cancel_run)
        row.addWidget(self.cancel_run_button)
        layout.addLayout(row)

        self._active_stages = {}
        self._completed_stages = set()
        self._failed_stages = set()
        self._stage_total = 11
        self._current_media_index = 1
        self._current_media_total = max(1, len(self.media_paths))
        self._progress_timer = QTimer(self)
        # A precise 200 ms heartbeat makes the displayed integer second advance
        # reliably once per second even when the UI thread briefly handles a burst
        # of log events. A coarse 1000 ms timer can visibly jump by two seconds.
        self._progress_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._progress_timer.setInterval(200)
        self._progress_timer.timeout.connect(self._update_progress_clock)
        return page

    def _show_console_context_menu(self, position):
        menu = QMenu(self.console_log)
        menu.setObjectName("warmContextMenu")
        menu.setStyleSheet(f"""
            QMenu {{
                background: {SURFACE}; color: {INK};
                border: 1px solid {LINE}; border-radius: 8px;
                padding: 5px;
                font-family: {UI_FONT_STACK}; font-size: 13px;
            }}
            QMenu::item {{ padding: 7px 28px 7px 10px; border-radius: 5px; }}
            QMenu::item:selected {{ background: {GREEN_SOFT}; color: {INK}; }}
            QMenu::item:disabled {{ color: {MUTED_LIGHT}; }}
        """)
        copy_action = menu.addAction("复制")
        copy_action.setShortcut("Ctrl+C")
        copy_action.setEnabled(self.console_log.textCursor().hasSelection())
        select_all_action = menu.addAction("全选")
        select_all_action.setShortcut("Ctrl+A")
        selected = menu.exec(self.console_log.mapToGlobal(position))
        if selected is copy_action:
            self.console_log.copy()
        elif selected is select_all_action:
            self.console_log.selectAll()

    def _result_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 18, 28, 20)
        layout.setSpacing(11)
        summary_card = QFrame()
        summary_card.setObjectName("resultSummaryCard")
        summary_layout = QVBoxLayout(summary_card)
        summary_layout.setContentsMargins(18, 14, 18, 14)
        self.result_icon = QLabel()
        self.result_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        summary_layout.addWidget(self.result_icon)
        self.result_title = QLabel("任务完成")
        self.result_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result_title.setStyleSheet("font-size: 26px; font-weight: 800;")
        summary_layout.addWidget(self.result_title)
        self.result_summary = QLabel("")
        self.result_summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result_summary.setObjectName("muted")
        summary_layout.addWidget(self.result_summary)
        self.result_review_summary = QLabel("")
        self.result_review_summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result_review_summary.setWordWrap(True)
        self.result_review_summary.setObjectName("resultReviewSummary")
        summary_layout.addWidget(self.result_review_summary)
        layout.addWidget(summary_card)

        detail_row = QHBoxLayout()
        detail_row.setSpacing(11)
        files_card = QFrame()
        files_card.setObjectName("resultFilesCard")
        files_layout = QVBoxLayout(files_card)
        files_layout.setContentsMargins(13, 10, 13, 12)
        files_title = QLabel("任务与输出")
        files_title.setStyleSheet("font-size: 15px; font-weight: 800;")
        files_layout.addWidget(files_title)
        self.result_files = QTextEdit()
        self.result_files.setObjectName("resultFiles")
        self.result_files.setReadOnly(True)
        files_layout.addWidget(self.result_files, 1)
        detail_row.addWidget(files_card, 5)

        log_card = QFrame()
        log_card.setObjectName("resultLogCard")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(13, 10, 13, 12)
        result_log_header = QHBoxLayout()
        result_log_title = QLabel("本次完整运行日志")
        result_log_title.setStyleSheet("font-size: 15px; font-weight: 800;")
        result_log_header.addWidget(result_log_title)
        result_log_header.addStretch(1)
        result_log_badge = QLabel("成功与失败均保留")
        result_log_badge.setObjectName("consoleBadge")
        result_log_header.addWidget(result_log_badge)
        log_layout.addLayout(result_log_header)
        self.result_console = QTextEdit()
        self.result_console.setObjectName("resultConsole")
        self.result_console.setReadOnly(True)
        self.result_console.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        log_layout.addWidget(self.result_console, 1)
        detail_row.addWidget(log_card, 7)
        layout.addLayout(detail_row, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        self.open_studio_result_button = AnimatedButton("打开字幕校对")
        self.open_studio_result_button.setObjectName("primary")
        self.open_studio_result_button.setIcon(_icon("fa5s.closed-captioning", "white"))
        self.open_studio_result_button.clicked.connect(
            lambda: self._open_subtitle_studio(getattr(self, "_last_studio_project", ""))
        )
        open_reports = AnimatedButton("打开报告目录")
        open_reports.setIcon(_icon("fa5s.folder-open"))
        open_reports.clicked.connect(lambda: os.startfile(str(Path(self.legacy.SCRIPT_DIR) / "reports")))
        open_subtitles = AnimatedButton("打开字幕目录")
        open_subtitles.setIcon(_icon("fa5s.folder-open"))
        open_subtitles.clicked.connect(self._open_subtitle_dir)
        self.retry_failed_button = AnimatedButton("重试失败项")
        self.retry_failed_button.setIcon(_icon("fa5s.redo"))
        self.retry_failed_button.clicked.connect(self._retry_failed_items)
        self.retry_failed_button.hide()
        close = AnimatedButton("完成并返回主菜单")
        close.setObjectName("primary")
        close.clicked.connect(self._return_to_main_menu)
        row.addWidget(self.retry_failed_button)
        self.open_priority_review_button = AnimatedButton("开始优先审核")
        self.open_priority_review_button.setObjectName("outline")
        self.open_priority_review_button.setIcon(_icon("fa5s.flag"))
        self.open_priority_review_button.clicked.connect(self._open_priority_review_from_result)
        self.open_priority_review_button.hide()
        row.addWidget(self.open_priority_review_button)
        row.addWidget(self.open_studio_result_button)
        row.addWidget(open_subtitles)
        row.addWidget(open_reports)
        row.addWidget(close)
        row.addStretch(1)
        layout.addLayout(row)
        return page

    def _return_to_main_menu(self):
        """Leave a completed/failed result on screen until the user is ready,
        then return to recognition without terminating the workbench process."""
        dialog = getattr(self, "_completion_dialog", None)
        if dialog is not None:
            dialog.close()
        self.pages.setCurrentIndex(0)
        self.workflow.set_active(0)
        self._refresh_media_summary()

    def _open_priority_review_from_result(self) -> None:
        project = getattr(self, "_last_studio_project", "")
        if not project:
            return
        self._open_subtitle_studio(project)
        QTimer.singleShot(0, lambda: self.studio_page._activate_filter("priority"))

    def _open_subtitle_dir(self):
        target = getattr(self, "_last_srt_dir", "") or str(Path(self.legacy.SCRIPT_DIR))
        os.startfile(target)

    def _retry_failed_items(self):
        failed = getattr(self, "_last_failed_items", [])
        if not failed:
            return
        self.media_paths = _merge_media_paths(
            self.media_paths, [f.media_path for f in failed])
        self.pages.setCurrentIndex(0)
        self._refresh_media_summary()
        # 已完成阶段会命中阶段缓存，重试只重跑失败部分
        QTimer.singleShot(0, self._start_run)

    @staticmethod
    def _supported_paths(paths):
        accepted = []
        seen = set()
        for raw_path in paths or ():
            path = Path(str(raw_path)).expanduser()
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_MEDIA_SUFFIXES:
                continue
            resolved = str(path.resolve())
            identity = os.path.normcase(resolved)
            if identity not in seen:
                accepted.append(resolved)
                seen.add(identity)
        return accepted

    def _set_drop_active(self, active: bool):
        if not hasattr(self, "media_frame"):
            return
        self.media_frame.setProperty("dropActive", bool(active))
        self.media_frame.style().unpolish(self.media_frame)
        self.media_frame.style().polish(self.media_frame)
        if hasattr(self, "drop_overlay"):
            self.drop_overlay.set_active(bool(active))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "drop_overlay"):
            self.drop_overlay.setGeometry(self.rect().adjusted(16, 16, -16, -16))
        if hasattr(self, "_modal_host") and self._modal_host.isVisible():
            self._modal_host.resize_to_parent()
        if not hasattr(self, "studio_page") or self.pages.currentWidget() is not self.studio_page:
            self.apply_density()
        self._layout_resize_handles()

    # ------------------------- Frameless edge resize (P0) -------------------------
    @staticmethod
    def _resize_edge_in_rect(x, y, width, height, border, corner):
        """Return an edge only when the point is inside a strict edge band."""
        if width <= 0 or height <= 0:
            return None
        if x < 0 or y < 0 or x >= width or y >= height:
            return None

        corner_left = x <= corner
        corner_right = x >= width - corner
        corner_top = y <= corner
        corner_bottom = y >= height - corner
        if corner_top and corner_left: return "tl"
        if corner_top and corner_right: return "tr"
        if corner_bottom and corner_left: return "bl"
        if corner_bottom and corner_right: return "br"
        left = x <= border
        right = x >= width - border
        top = y <= border
        bottom = y >= height - border
        if left: return "left"
        if right: return "right"
        if top: return "top"
        if bottom: return "bottom"
        return None

    def _resize_edge_at(self, pos: QPoint):
        """Hit test a Qt-local point expressed in logical pixels."""
        return self._resize_edge_in_rect(
            pos.x(),
            pos.y(),
            self.width(),
            self.height(),
            self._resize_border,
            self._resize_corner,
        )

    @classmethod
    def _native_resize_edge_at(
        cls,
        screen_x,
        screen_y,
        window_rect,
        device_pixel_ratio,
        logical_border=8,
        logical_corner=12,
    ):
        """Hit test Windows physical coordinates without passing through Qt."""
        left, top, right, bottom = window_rect
        if right <= left or bottom <= top or device_pixel_ratio <= 0:
            return None
        border = max(1, round(logical_border * device_pixel_ratio))
        corner = max(border, round(logical_corner * device_pixel_ratio))
        return cls._resize_edge_in_rect(
            screen_x - left,
            screen_y - top,
            right - left,
            bottom - top,
            border,
            corner,
        )

    def nativeEvent(self, event_type, message):
        """Let Windows own frameless resize hit testing and resize cursors.

        The manual Qt drag path below remains the cross-platform fallback.
        WM_NCHITTEST and GetWindowRect both use physical screen pixels.  They
        must not pass through Qt's logical-coordinate mapFromGlobal().
        """
        if os.name == "nt" and not self.isMaximized():
            try:
                import ctypes
                from ctypes import wintypes

                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x0084:  # WM_NCHITTEST
                    packed = int(msg.lParam)
                    screen_x = ctypes.c_short(packed & 0xFFFF).value
                    screen_y = ctypes.c_short((packed >> 16) & 0xFFFF).value
                    window_rect = wintypes.RECT()
                    user32 = ctypes.windll.user32
                    get_window_rect = user32.GetWindowRect
                    get_window_rect.argtypes = [
                        wintypes.HWND,
                        ctypes.POINTER(wintypes.RECT),
                    ]
                    get_window_rect.restype = wintypes.BOOL
                    if not get_window_rect(msg.hWnd, ctypes.byref(window_rect)):
                        return super().nativeEvent(event_type, message)
                    device_pixel_ratio = float(self.devicePixelRatioF())
                    get_dpi_for_window = getattr(user32, "GetDpiForWindow", None)
                    if get_dpi_for_window is not None:
                        get_dpi_for_window.argtypes = [wintypes.HWND]
                        get_dpi_for_window.restype = wintypes.UINT
                        dpi = int(get_dpi_for_window(msg.hWnd))
                        if dpi > 0:
                            device_pixel_ratio = dpi / 96.0
                    edge = self._native_resize_edge_at(
                        screen_x,
                        screen_y,
                        (
                            window_rect.left,
                            window_rect.top,
                            window_rect.right,
                            window_rect.bottom,
                        ),
                        device_pixel_ratio,
                        self._resize_border,
                        self._resize_corner,
                    )
                    hit_codes = {
                        "left": 10,    # HTLEFT
                        "right": 11,   # HTRIGHT
                        "top": 12,     # HTTOP
                        "tl": 13,      # HTTOPLEFT
                        "tr": 14,      # HTTOPRIGHT
                        "bottom": 15,  # HTBOTTOM
                        "bl": 16,      # HTBOTTOMLEFT
                        "br": 17,      # HTBOTTOMRIGHT
                    }
                    if edge in hit_codes:
                        return True, hit_codes[edge]
            except Exception:
                # A malformed native message must never break ordinary input;
                # Qt's existing manual fallback remains available.
                pass
        return super().nativeEvent(event_type, message)

    def _apply_resize_cursor(self, edge):
        cursors = {
            "left": Qt.CursorShape.SizeHorCursor,
            "right": Qt.CursorShape.SizeHorCursor,
            "top": Qt.CursorShape.SizeVerCursor,
            "bottom": Qt.CursorShape.SizeVerCursor,
            "tl": Qt.CursorShape.SizeFDiagCursor,
            "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor,
            "bl": Qt.CursorShape.SizeBDiagCursor,
        }
        self.setCursor(cursors.get(edge, Qt.CursorShape.ArrowCursor))

    def mouseMoveEvent(self, event):
        if getattr(self, "_resize_dragging", False) and self._resize_edge and self._resize_start_geom and self._resize_start_pos:
            self._perform_resize_drag(event.globalPosition().toPoint())
            event.accept()
            return
        edge = self._resize_edge_at(event.position().toPoint())
        self._apply_resize_cursor(edge)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            edge = self._resize_edge_at(event.position().toPoint())
            if edge and not self.isMaximized():
                self._resize_edge = edge
                self._resize_start_geom = self.geometry()
                self._resize_start_pos = event.globalPosition().toPoint()
                self._resize_dragging = True
                self.grabMouse()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, "_resize_dragging", False):
            self._resize_dragging = False
            self._resize_edge = None
            self._resize_start_geom = None
            self._resize_start_pos = None
            self.releaseMouse()
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        if not getattr(self, "_resize_dragging", False):
            self.unsetCursor()
        super().leaveEvent(event)

    def _perform_resize_drag(self, global_pos: QPoint):
        if not self._resize_start_geom or not self._resize_start_pos:
            return
        dx = global_pos.x() - self._resize_start_pos.x()
        dy = global_pos.y() - self._resize_start_pos.y()
        g = QRect(self._resize_start_geom)
        edge = self._resize_edge
        minw = self.minimumWidth()
        minh = self.minimumHeight()
        if edge in ("left", "tl", "bl"):
            new_left = g.left() + dx
            new_w = max(minw, g.right() - new_left)
            g.setLeft(g.right() - new_w)
        if edge in ("right", "tr", "br"):
            new_w = max(minw, g.width() + dx)
            g.setWidth(new_w)
        if edge in ("top", "tl", "tr"):
            new_top = g.top() + dy
            new_h = max(minh, g.bottom() - new_top)
            g.setTop(g.bottom() - new_h)
        if edge in ("bottom", "bl", "br"):
            new_h = max(minh, g.height() + dy)
            g.setHeight(new_h)
        self.setGeometry(g)

    def apply_density(self):
        """两档密度：Comfortable ≥1600 宽；Compact ≤1440（1366 主力）。

        只调字号与少量高度，不做同比缩放；QSS 静态部分由角色卡等
        组件内 apply_density 覆盖。
        P0 Resize: never force fixed heights on main surfaces that starve content.
        """
        if hasattr(self, "studio_page") and self.pages.currentWidget() is self.studio_page:
            return
        comfortable = self.width() >= 1600
        # Recognition cards also depend on their current height, so let that
        # lightweight cached path run on every resize.
        if hasattr(self, "recognition_plan"):
            self.recognition_plan.apply_density(comfortable)
        if self._density_comfortable is comfortable:
            return
        self._density_comfortable = comfortable
        if hasattr(self, "settings_surface"):
            # Use a minimum; allow layout-driven growth on tall windows.
            self.settings_surface.setMinimumHeight(320 if comfortable else 300)
        if hasattr(self, "setting_tiles"):
            for tile in self.setting_tiles.values():
                tile.apply_density(comfortable)
        if hasattr(self, "workshop_page"):
            self.workshop_page.apply_density(comfortable)

    def _refresh_media_summary(self):
        language = getattr(self, "_ui_language", current_language())
        ready = bool(self.media_paths)
        self.media_frame.setProperty("empty", not ready)
        self.media_frame.style().unpolish(self.media_frame)
        self.media_frame.style().polish(self.media_frame)
        # P1-4：运行期间（含准备/取消）开始按钮保持禁用，
        # 避免切页重选素材等路径重新启用它。
        self.start_button.setEnabled(ready and not self._run_in_progress)
        if ready:
            preview = "、".join(Path(path).name for path in self.media_paths[:2])
            if len(self.media_paths) > 2:
                preview += f" 等 {len(self.media_paths)} 个文件"
            self.media_name.setText(preview)
            self.media_name.setToolTip("\n".join(self.media_paths))
            self.media_drop_hint.setText(
                translate("可继续拖入另一批素材，或点击右侧重新选择", language)
            )
            self.header_status.setText(
                f"●  {len(self.media_paths)} "
                + ("media items ready" if language == "en" else "个素材已就绪")
            )
        else:
            self.media_name.setText(translate("把视频或音频拖到这里", language))
            self.media_name.setToolTip("")
            self.media_drop_hint.setText(
                translate("支持多选；也可以点击右侧“选择素材”", language)
            )
            self.header_status.setText("● " + translate("等待素材", language))
        self.start_button.setEnabled(ready and not self._run_in_progress)
        if hasattr(self, "_refresh_asr_summary"):
            self._refresh_asr_summary()
        self._refresh_recognition_recommendation()

    def _set_backend_combo(self, combo, value: str) -> bool:
        index = combo.findData(value)
        if index < 0:
            return False
        combo.setCurrentIndex(index)
        return True

    def _refresh_project_profile_combo(self, selected_id: str = "") -> None:
        if not hasattr(self, "project_profile_combo"):
            return
        selected_id = selected_id or (
            self.current_project_profile.id if self.current_project_profile else ""
        )
        self.project_profile_combo.blockSignals(True)
        self.project_profile_combo.clear()
        self.project_profile_combo.addItem("未选择（当前自定义）", "")
        for profile in self.profile_store.list():
            self.project_profile_combo.addItem(profile.name, profile.id)
        index = self.project_profile_combo.findData(selected_id)
        self.project_profile_combo.setCurrentIndex(max(0, index))
        self.project_profile_combo.blockSignals(False)

    def _profile_configuration(self) -> dict:
        settings = self.legacy.RUNTIME_SETTINGS
        studio = settings.get("studio", {}) if isinstance(settings.get("studio", {}), dict) else {}
        output = settings.get("output", {}) if isinstance(settings.get("output", {}), dict) else {}
        review = settings.get("review", {}) if isinstance(settings.get("review", {}), dict) else {}
        llm_enabled = bool(getattr(getattr(self, "ai_grouping", None), "isChecked", lambda: False)())
        llm_config_ref = ""
        try:
            llm_config_ref = str(self.group_editor.model.currentText() or "")
        except Exception:
            pass
        return {
            "recognition_plan": str(self.recognition_mode_combo.currentData() or "custom"),
            "primary_asr": str(self.primary_asr_backend.currentData() or ""),
            "timestamp_model": str(self.firered_asr_backend.currentData() or ""),
            "evidence_model": str(self.qwen_asr_backend.currentData() or ""),
            "llm_enabled": llm_enabled,
            "llm_config_ref": llm_config_ref,
            "glossary_ids": self._enabled_glossary_ids(),
            "language": current_language(),
            "subtitle_mode": str(studio.get("subtitle_mode", "monolingual")),
            "subtitle_style_preset": str(studio.get("style_preset", "default")),
            "render_preset": str(studio.get("render_preset", "default")),
            "export_format": str(output.get("format", "srt")),
            "review_threshold": float(review.get("threshold", 0.65)),
            "review_strategy": str(review.get("strategy", "risk_first")),
        }

    def _apply_project_profile(self, profile: ProjectProfile, *, mark_used: bool = True) -> None:
        self.current_project_profile = profile
        self._applying_profile = True
        try:
            self._set_backend_combo(self.primary_asr_backend, profile.primary_asr)
            self._set_backend_combo(self.firered_asr_backend, profile.timestamp_model)
            self._set_backend_combo(self.qwen_asr_backend, profile.evidence_model)
            plan_index = self.recognition_mode_combo.findData(profile.recognition_plan)
            if plan_index >= 0:
                self.recognition_mode_combo.setCurrentIndex(plan_index)
            language_index = self.language_combo.findData(profile.language)
            if language_index >= 0 and language_index != self.language_combo.currentIndex():
                self.language_combo.setCurrentIndex(language_index)
            settings = self.legacy.RUNTIME_SETTINGS
            settings.setdefault("glossary", {})["enabled_glossary_ids"] = list(profile.glossary_ids)
            settings["glossary"]["enable_domain_terms"] = bool(profile.glossary_ids)
            settings.setdefault("studio", {}).update({
                "subtitle_mode": profile.subtitle_mode,
                "style_preset": profile.subtitle_style_preset,
                "render_preset": profile.render_preset,
            })
            settings.setdefault("output", {})["format"] = profile.export_format
            settings.setdefault("review", {}).update({
                "threshold": profile.review_threshold,
                "strategy": profile.review_strategy,
            })
            save_runtime_settings(settings)
        finally:
            self._applying_profile = False
        if mark_used:
            profile = self.profile_store.mark_used(profile.id, self.media_paths)
            self.current_project_profile = profile
        if self.studio_page.project:
            self.studio_page.project.studio_state["profile_id"] = profile.id
        self._refresh_project_profile_combo(profile.id)
        self._refresh_glossary_chips()
        self._refresh_asr_summary()
        self.profile_recommendation.setText(f"已应用：{profile.name}")

    def _project_profile_selected(self, _index: int = -1) -> None:
        if getattr(self, "_applying_profile", False):
            return
        profile = self.profile_store.get(str(self.project_profile_combo.currentData() or ""))
        if profile is not None:
            self._apply_project_profile(profile)

    def _restore_last_project_profile(self) -> None:
        profile = self.profile_store.get(self.profile_store.last_selected_id())
        if profile is not None:
            self._apply_project_profile(profile, mark_used=False)
        else:
            self._refresh_project_profile_combo()

    def _new_project_profile(self) -> None:
        name, accepted = QInputDialog.getText(self, "新建方案", "方案名称：")
        if not accepted or not name.strip():
            return
        try:
            profile = self.profile_store.create(name.strip(), **self._profile_configuration())
        except ValueError as exc:
            QMessageBox.information(self, "无法新建方案", str(exc))
            return
        self._apply_project_profile(profile, mark_used=False)

    def _save_project_profile_as(self) -> None:
        source = self.current_project_profile
        name, accepted = QInputDialog.getText(self, "另存为方案", "新方案名称：")
        if not accepted or not name.strip():
            return
        try:
            if source is None:
                profile = self.profile_store.create(name.strip(), **self._profile_configuration())
            else:
                profile = self.profile_store.save_as(source.id, name.strip(), **self._profile_configuration())
        except (KeyError, ValueError) as exc:
            QMessageBox.information(self, "无法另存方案", str(exc))
            return
        self._apply_project_profile(profile, mark_used=False)

    def _rename_project_profile(self) -> None:
        profile = self.current_project_profile
        if profile is None:
            return
        name, accepted = QInputDialog.getText(self, "重命名方案", "方案名称：", text=profile.name)
        if not accepted or not name.strip():
            return
        try:
            profile = self.profile_store.rename(profile.id, name.strip())
        except ValueError as exc:
            QMessageBox.information(self, "无法重命名", str(exc))
            return
        self.current_project_profile = profile
        self._refresh_project_profile_combo(profile.id)

    def _update_project_profile(self) -> None:
        profile = self.current_project_profile
        if profile is None:
            self._new_project_profile()
            return
        profile = self.profile_store.update(profile.id, **self._profile_configuration())
        self.current_project_profile = profile
        self._refresh_project_profile_combo(profile.id)
        self.profile_recommendation.setText(f"已更新方案：{profile.name}")

    def _delete_project_profile(self) -> None:
        profile = self.current_project_profile
        if profile is None:
            return
        answer = QMessageBox.question(self, "删除方案", f"删除“{profile.name}”？模型文件不会被删除。")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.profile_store.delete(profile.id)
        self.current_project_profile = None
        self._refresh_project_profile_combo()
        self.profile_recommendation.setText("方案已删除；当前配置仍保留。")

    def _show_project_profile_menu(self) -> None:
        menu = QMenu(self)
        new_action = menu.addAction(_icon("fa5s.plus"), "新建")
        save_as_action = menu.addAction(_icon("fa5s.copy"), "另存为")
        update_action = menu.addAction(_icon("fa5s.save"), "更新当前 Profile")
        rename_action = menu.addAction(_icon("fa5s.pen"), "重命名")
        delete_action = menu.addAction(_icon("fa5s.trash-alt"), "删除")
        has_profile = self.current_project_profile is not None
        for action in (update_action, rename_action, delete_action):
            action.setEnabled(has_profile)
        chosen = menu.exec(self.project_profile_manage.mapToGlobal(self.project_profile_manage.rect().bottomLeft()))
        callbacks = {
            new_action: self._new_project_profile,
            save_as_action: self._save_project_profile_as,
            update_action: self._update_project_profile,
            rename_action: self._rename_project_profile,
            delete_action: self._delete_project_profile,
        }
        callback = callbacks.get(chosen)
        if callback:
            callback()

    def _apply_recognition_plan_from_ui(self, _index: int = -1) -> None:
        if getattr(self, "_applying_recognition_plan", False):
            return
        key = str(self.recognition_mode_combo.currentData() or "custom")
        plan = recognition_plan(key)
        if key != "custom" and all(hasattr(self, name) for name in ("primary_asr_backend", "firered_asr_backend", "qwen_asr_backend")):
            self._applying_recognition_plan = True
            try:
                self._set_backend_combo(self.primary_asr_backend, plan.primary)
                self._set_backend_combo(self.firered_asr_backend, plan.timeline)
                self._set_backend_combo(self.qwen_asr_backend, plan.review)
            finally:
                self._applying_recognition_plan = False
            self._mark_asr_configuration_dirty()
            self._refresh_asr_summary()
        self._refresh_recognition_recommendation()

    def _refresh_recognition_recommendation(self) -> None:
        if not hasattr(self, "recognition_mode_combo"):
            return
        primary = str(self.primary_asr_backend.currentData() or "") if hasattr(self, "primary_asr_backend") else ""
        timeline = str(self.firered_asr_backend.currentData() or "") if hasattr(self, "firered_asr_backend") else ""
        review = str(self.qwen_asr_backend.currentData() or "") if hasattr(self, "qwen_asr_backend") else ""
        key = matching_plan(primary, timeline, review)
        blocker = bool(getattr(self, "_applying_recognition_plan", False))
        if not blocker:
            self.recognition_mode_combo.blockSignals(True)
            index = self.recognition_mode_combo.findData(key)
            if index >= 0:
                self.recognition_mode_combo.setCurrentIndex(index)
            self.recognition_mode_combo.blockSignals(False)
        profile = lightweight_media_profile(self.media_paths)
        recommended = recognition_plan(str(profile["recommended_plan"]))
        current = recognition_plan(key)
        self.recognition_plan_hint.setText(
            f"{current.description} · 预计显存约 {current.estimated_vram_gb:.1f} GB。"
            + (f" 当前素材更推荐：{recommended.label}。" if recommended.key != key and self.media_paths else "")
        )
        if hasattr(self, "profile_recommendation"):
            if self.current_project_profile is not None:
                self.profile_recommendation.setText(f"当前使用：{self.current_project_profile.name}")
            else:
                suggested, reason = self.profile_store.recommend(
                    self.media_paths,
                    glossary_ids=self._enabled_glossary_ids(),
                )
                if suggested is not None:
                    self.profile_recommendation.setText(
                        f"最近用于类似素材：{suggested.name} · {reason}，可从上方一键采用。"
                    )
                elif key == "custom":
                    self.profile_recommendation.setText("这套自定义配置可从右侧菜单保存为方案。")
                else:
                    self.profile_recommendation.clear()

    def _choose_media(self):
        paths = _select_media_paths(self)
        if paths:
            self.media_paths = self._supported_paths(paths)
            self._refresh_media_summary()

    def dragEnterEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        accepted = self._supported_paths(paths)
        if accepted:
            event.acceptProposedAction()
            self.drop_overlay.set_file_count(len(accepted))
            self._set_drop_active(True)
            return
        event.ignore()

    def dragMoveEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        accepted = self._supported_paths(paths)
        if accepted:
            self.drop_overlay.set_file_count(len(accepted))
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drop_active(False)
        event.accept()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        accepted = self._supported_paths(paths)
        self._set_drop_active(False)
        if not accepted:
            event.ignore()
            return
        if self.worker and self.worker.isRunning():
            code = getattr(self, "_ui_language", "zh")
            QMessageBox.information(
                self,
                translate("任务运行中", code),
                translate("当前任务正在处理，请结束后再拖入新素材。", code),
            )
            event.ignore()
            return
        # 追加而非替换：提示文案是“可继续拖入另一批素材”，第二批应与第一批合并
        self.media_paths = _merge_media_paths(self.media_paths, accepted)
        _remember_media_directory(accepted)
        self._refresh_media_summary()
        event.acceptProposedAction()

    def _auto_enable_terms(self, value: str):
        if self.legacy.clean_subtitle_text(value):
            self.terms.setChecked(True)

    def _asr_values(self):
        provider = str(self.qwen_asr_api_provider.currentData() or "dashscope")
        preset = ASR_API_PRESETS.get(provider, ASR_API_PRESETS["dashscope"])
        return {
            "primary_asr_backend": str(self.primary_asr_backend.currentData()),
            "qwen_asr_backend": str(self.qwen_asr_backend.currentData()),
            "qwen_asr_model": self.legacy.RUNTIME_SETTINGS["models"].get(
                "qwen_asr_model", "Qwen/Qwen3-ASR-1.7B"
            ),
            "qwen_asr_api_provider": provider,
            "qwen_asr_api_protocol": preset["protocol"],
            "qwen_asr_api_model": self.qwen_asr_api_model.text().strip(),
            "qwen_asr_api_url": self.qwen_asr_api_url.text().strip(),
            "firered_asr_backend": str(self.firered_asr_backend.currentData()),
        }

    # ------------------------------------------------------------------
    # Inline Help / Popover for ASR API (preferred over large modal tutorials)
    # ------------------------------------------------------------------
    def _show_qwen_asr_api_inline_help(self):
        """Compact popover triggered by ⓘ. Click outside or press Esc to dismiss.
        Contains a '查看完整教程' action that opens a properly styled dialog.
        """
        btn = self.qwen_api_help_button
        provider = str(self.qwen_asr_api_provider.currentData() or "dashscope")
        label = ASR_API_PRESETS.get(provider, ASR_API_PRESETS["dashscope"])["label"]

        pop = QFrame(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        pop.setObjectName("apiHelpPopover")
        pop.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        pop.setStyleSheet(
            "QFrame#apiHelpPopover { background: #fffefa; border: 1px solid #d9d0bf; border-radius: 10px; }"
            "QLabel { color: #28261f; }"
            "QPushButton#helpLink { background: transparent; border: 0; color: #3f6b2f; padding: 2px 4px; }"
            "QPushButton#helpLink:hover { text-decoration: underline; }"
            "QPushButton#helpCloseX { background: transparent; border: 0; color: #6f6655; font-size: 16px; padding: 2px 6px; }"
            "QPushButton#helpCloseX:hover { color: #3f3c35; background: #f0e9da; border-radius: 8px; }"
        )

        v = QVBoxLayout(pop)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)

        # Header row with provider + close X
        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel(f"<b>API 帮助</b> · {label}")
        title.setObjectName("muted")
        head.addWidget(title, 1)

        xbtn = QPushButton("×")
        xbtn.setObjectName("helpCloseX")
        xbtn.setFixedSize(22, 22)
        xbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        xbtn.clicked.connect(pop.close)
        head.addWidget(xbtn, 0)
        v.addLayout(head)

        # Concise bullets (per user spec)
        bullets = QLabel(
            "• API：通过服务商在线转写音频（OpenAI 兼容或 DashScope 协议）。\n"
            "• 去哪里申请：各服务商控制台创建 Key（阿里百炼 / Groq / OpenAI 等）。\n"
            "• 是否收费：按服务商计费（通常按音频时长或 token）。\n"
            "• 是否需要联网：需要联网；识别时把音频发往服务商。\n"
            "• Key 存在哪里：本机 Windows DPAPI 加密存储（secrets.dat），不会明文。"
        )
        bullets.setWordWrap(True)
        bullets.setStyleSheet("font-size: 12px; line-height: 1.35;")
        v.addWidget(bullets)

        # Actions row
        row = QHBoxLayout()
        row.addStretch(1)
        full = QPushButton("查看完整教程")
        full.setObjectName("helpLink")
        full.setCursor(Qt.CursorShape.PointingHandCursor)
        full.clicked.connect(lambda: (pop.close(), self._open_asr_api_full_tutorial_dialog(provider)))
        row.addWidget(full)

        doc = QPushButton("服务商文档")
        doc.setObjectName("helpLink")
        doc.setCursor(Qt.CursorShape.PointingHandCursor)
        def _open_doc():
            urls = {
                "dashscope": QWEN_API_KEY_HELP_URL,
                "groq": "https://console.groq.com/docs/speech-to-text",
                "openai": "https://platform.openai.com/docs/guides/speech-to-text",
                "custom": "https://platform.openai.com/docs/api-reference/audio/createTranscription",
            }
            QDesktopServices.openUrl(QUrl(urls.get(provider, urls["dashscope"])))
            pop.close()
        doc.clicked.connect(_open_doc)
        row.addWidget(doc)
        v.addLayout(row)

        # Position near the ⓘ button
        pop.adjustSize()
        gp = btn.mapToGlobal(btn.rect().bottomLeft())
        pop.move(gp + QPoint(0, 6))
        pop.show()
        pop.raise_()

    def _open_asr_api_full_tutorial_dialog(self, provider: str):
        """Styled, non-system dialog for the full tutorial content. Has a real close X."""
        dlg = SpringDialog(self)
        dlg.setWindowTitle("ASR API 设置 · 完整说明")
        dlg.resize(520, 420)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        header = QHBoxLayout()
        header.addWidget(QLabel(f"<b>当前选择</b>：{ASR_API_PRESETS.get(provider, ASR_API_PRESETS['dashscope'])['label']}"), 1)
        x = QPushButton("×")
        x.setObjectName("helpCloseX")
        x.setFixedSize(26, 26)
        x.setStyleSheet("QPushButton { background: transparent; border: 0; color: #6f6655; font-size: 18px; } QPushButton:hover { color: #3f3c35; }")
        x.clicked.connect(dlg.reject)
        header.addWidget(x, 0)
        lay.addLayout(header)

        body = QTextEdit()
        body.setReadOnly(True)
        body.setObjectName("muted")
        body.setStyleSheet("QTextEdit { background: #fffefa; border: 1px solid #d9d0bf; border-radius: 8px; padding: 10px; }")
        body.setPlainText(
            "1. 在所选服务商控制台创建并复制 API Key。\n"
            "2. 回到这里选择“API（更快、免下载，需配置 Key）”。\n"
            "3. 选择 API 服务；程序会预填模型名和地址，再粘贴对应 Key。\n"
            "4. 点击“保存识别后端”。密钥会使用 Windows DPAPI 加密保存在本机。\n\n"
            "本地版：通常更准确、增加独立文字和词汇证据，但约 4.7 GB，且占用 CUDA 显存。\n"
            "API 版：启动和处理更快、无需下载模型，但需要联网、账户额度与自行配置 Key。\n\n"
            "提示：常用说明使用 ⓘ 悬停/点击的轻量提示；只有复杂流程才打开本窗口。"
        )
        lay.addWidget(body, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        ok = AnimatedButton("知道了")
        ok.clicked.connect(dlg.accept)
        btns.addWidget(ok)
        lay.addLayout(btns)

        dlg.exec()

    def _asr_api_provider_changed(self, *_args):
        provider = str(self.qwen_asr_api_provider.currentData() or "dashscope")
        preset = ASR_API_PRESETS.get(provider, ASR_API_PRESETS["dashscope"])
        if provider != "custom":
            self.qwen_asr_api_model.setText(preset["model"])
            self.qwen_asr_api_url.setText(preset["url"])
        self._mark_asr_configuration_dirty()
        # After preset change, try to show cached models for the new base if available.
        QTimer.singleShot(0, self._try_restore_asr_models_from_cache)

    # ------------------------------------------------------------------
    # P0-4: Auto-fetch models from OpenAI-compatible /v1/models
    # ------------------------------------------------------------------
    def _fetch_asr_models(self):
        provider = str(self.qwen_asr_api_provider.currentData() or "dashscope")
        base = self.qwen_asr_api_url.text().strip()
        typed_key = self.qwen_asr_api_key.text().strip()
        persisted, _ = read_api_key(provider, base)
        key = typed_key or persisted
        if not base:
            self.qwen_models_status.setVisible(True)
            self.qwen_models_status.setText("请先填写 API 地址后再获取模型列表。")
            return
        self.qwen_fetch_models_btn.setEnabled(False)
        self.qwen_models_status.setVisible(True)
        self.qwen_models_status.setText("正在获取模型列表…")
        # Kick off worker
        self._asr_models_worker = AsrModelsFetchWorker(base, key)
        self._asr_models_worker.succeeded.connect(self._on_asr_models_fetched)
        self._asr_models_worker.failed.connect(self._on_asr_models_fetch_failed)
        self._asr_models_worker.start()

    def _on_asr_models_fetched(self, models: list[str]):
        self.qwen_fetch_models_btn.setEnabled(True)
        if not models:
            self.qwen_models_status.setText("服务未返回模型列表，可直接手动填写。")
            self.qwen_models_combo.setVisible(False)
            return
        # cache
        prov = str(self.qwen_asr_api_provider.currentData() or "dashscope")
        set_cached_models(prov, self.qwen_asr_api_url.text().strip(), models)
        # populate UI
        self.qwen_models_combo.blockSignals(True)
        self.qwen_models_combo.clear()
        for m in models:
            self.qwen_models_combo.addItem(m)
        self.qwen_models_combo.blockSignals(False)
        self.qwen_models_combo.setVisible(True)
        # try to select current or first
        current = self.qwen_asr_api_model.text().strip()
        idx = -1
        if current:
            idx = self.qwen_models_combo.findText(current)
        if idx < 0:
            idx = 0
        if idx >= 0:
            self.qwen_models_combo.setCurrentIndex(idx)
            # also mirror into the canonical text field
            try:
                self.qwen_asr_api_model.setText(self.qwen_models_combo.currentText())
            except Exception:
                pass
        self.qwen_models_status.setText(f"已获取 {len(models)} 个模型；选择后自动填入“API 模型”。如列表不全可手动填写。")

    def _on_asr_models_fetch_failed(self, err: str):
        self.qwen_fetch_models_btn.setEnabled(True)
        self.qwen_models_combo.setVisible(False)
        # Keep a friendly message; manual entry remains available
        short = " ".join(str(err).split())[:120]
        self.qwen_models_status.setText(f"自动获取失败：{short}；请直接在“API 模型（可手动）”填写。")

    def _try_restore_asr_models_from_cache(self):
        """If we have a cached list for current (provider, base), show the dropdown without network."""
        try:
            prov = str(self.qwen_asr_api_provider.currentData() or "dashscope")
            base = self.qwen_asr_api_url.text().strip()
            if not base:
                return
            cached = get_cached_models(prov, base)
            if not cached:
                return
            self.qwen_models_combo.blockSignals(True)
            self.qwen_models_combo.clear()
            for m in cached:
                self.qwen_models_combo.addItem(m)
            self.qwen_models_combo.blockSignals(False)
            self.qwen_models_combo.setVisible(True)
            current = self.qwen_asr_api_model.text().strip()
            idx = self.qwen_models_combo.findText(current) if current else -1
            if idx >= 0:
                self.qwen_models_combo.setCurrentIndex(idx)
            self.qwen_models_status.setVisible(True)
            self.qwen_models_status.setText(f"已从缓存载入 {len(cached)} 个模型（最近成功获取）。")
        except Exception:
            pass

    def _apply_asr_backend_mode(self, *_args):
        api_mode = (
            self.qwen_asr_backend.currentData() == "api"
            or self.primary_asr_backend.currentData() == "api"
        )
        for widget in (
            self.qwen_api_provider_label,
            self.qwen_asr_api_provider,
            self.qwen_api_model_label,
            self.qwen_asr_api_model,
            self.qwen_api_url_label,
            self.qwen_asr_api_url,
            self.qwen_api_key_label,
            self.qwen_asr_api_key,
        ):
            widget.setEnabled(api_mode)
        self._refresh_asr_summary()

    def _refresh_asr_summary(self):
        if not hasattr(self, "asr_panel"):
            return
        language = getattr(self, "_ui_language", current_language())
        # 短标签：角色卡 / 摘要共用的紧凑叫法。
        primary_short = {
            "moss": "MOSS",
            "firered": "FireRed",
            "qwen_local": "Qwen 本地",
            "firered_llm": "FireRed LLM",
            "whisper_turbo": "Whisper",
            "sensevoice": "SenseVoice",
            "paraformer": "Paraformer",
            "funasr_nano": "Fun-ASR Nano",
            "api": "在线 API",
            "none": "未选择",
        }
        review_short = {
            "api": "Qwen API",
            "local": "Qwen3-ASR",
            "firered_llm": "FireRed LLM",
            "whisper_turbo": "Whisper",
            "sensevoice": "SenseVoice",
            "funasr_nano": "Fun-ASR Nano",
            "off": "已关闭",
        }
        timeline_short = {
            "local": "FireRedASR2-AED",
            "qwen_aligner": "Aligner",
            "whisper_turbo": "Whisper",
            "paraformer": "Paraformer",
            "off": "已关闭",
        }
        primary_backend = str(self.primary_asr_backend.currentData())
        qwen_backend = str(self.qwen_asr_backend.currentData())
        firered_backend = str(self.firered_asr_backend.currentData())
        key_ready = bool(resolve_api_key("qwen_asr")[0] or self.qwen_asr_api_key.text().strip())
        self.asr_panel.set_summary(
            " / ".join(
                (
                    primary_short.get(primary_backend, primary_backend),
                    review_short.get(qwen_backend, qwen_backend),
                    timeline_short.get(firered_backend, firered_backend),
                )
            )
        )
        installed = installed_model_keys(APP_ROOT)
        required = {
            "primary": {
                "moss": {"moss", "firered_vad", "speaker_embedding"},
                "firered": {"firered_aed"},
                "qwen_local": {"qwen_asr"},
                "firered_llm": {"firered_llm"},
                "whisper_turbo": {"whisper_turbo"},
                "sensevoice": {"sensevoice"},
                "paraformer": {"paraformer"},
                "funasr_nano": {"funasr_nano"},
                "api": set(),
            },
            "review": {
                "local": {"qwen_asr"},
                "firered_llm": {"firered_llm"},
                "whisper_turbo": {"whisper_turbo"},
                "sensevoice": {"sensevoice"},
                "funasr_nano": {"funasr_nano"},
                "api": set(),
            },
            "timeline": {
                "local": {"firered_aed"},
                "qwen_aligner": {"qwen_aligner"},
                "whisper_turbo": {"whisper_turbo"},
                "paraformer": {"paraformer"},
                "off": set(),
            },
        }

        def _status(role: str, backend: str) -> tuple[str, str, str]:
            """(kind, status_text, tone)。tone: good/warn/muted。"""
            if backend == "off":
                return ("", "已关闭", "muted")
            if backend == "api":
                if key_ready:
                    return ("在线", "已配置", "good")
                return ("在线", "未配置", "warn")
            needs = required[role].get(backend)
            ready = bool(needs and needs <= installed)
            return ("本地", "已就绪" if ready else "需要下载", "good" if ready else "warn")

        # 角色卡：model 名是视觉主体；卡点击 → 工坊对应角色。
        if hasattr(self, "recognition_plan"):
            role_specs = (
                ("primary", primary_backend, primary_short),
                ("timeline", firered_backend, timeline_short),
                ("review", qwen_backend, review_short),
            )
            for role, backend, labels in role_specs:
                card = self.recognition_plan.cards[role]
                kind, status, tone = _status(role, backend)
                model_name = labels.get(backend, backend)
                if backend == "api" and status == "未配置":
                    recovery = "配置 API"
                elif status == "需要下载":
                    recovery = "安装模型"
                else:
                    recovery = ""
                card.set_state(
                    translate(model_name, language),
                    translate(kind, language),
                    translate(status, language),
                    tone,
                    translate(recovery, language),
                )

        # CTA 状态：识别方案与 N 个词库就绪
        if hasattr(self, "action_status"):
            problems = []
            for role, backend in (
                ("primary", primary_backend),
                ("timeline", firered_backend),
                ("review", qwen_backend),
            ):
                _kind, status, _tone = _status(role, backend)
                if status in {"需要下载", "未配置"}:
                    problems.append(status)
            glossary_count = len(self._enabled_glossary_ids())
            if problems:
                self.action_status.setObjectName("statusWarn")
                pending = ", ".join(translate(item, language) for item in dict.fromkeys(problems))
                self.action_status.setText(
                    f"⚠ Recognition plan needs attention: {pending}"
                    if language == "en"
                    else f"⚠ 识别方案待处理：{'、'.join(dict.fromkeys(problems))}"
                )
            else:
                self.action_status.setObjectName("statusGood")
                self.action_status.setText(
                    f"✔ Recognition plan and {glossary_count} term libraries are ready"
                    if language == "en"
                    else f"✔ 识别方案与 {glossary_count} 个词库已就绪"
                )
            self.action_status.style().unpolish(self.action_status)
            self.action_status.style().polish(self.action_status)
        self._refresh_glossary_chips()

    # ------------------------------------------------------------ P0 background preload (after first paint, never on click)
    def _background_preload(self):
        """Warm cheap caches so first click on ModelPicker/TermLibrary/Glossary/Technical is fast.
        - installed_model_keys FS scan (status)
        - term game list + counts (names only; full per-game mappings deferred until dialog shows a game)
        - touch model logos/icons (qta + bundled) to prime font/icon caches
        No heavy widget creation or 650-term loads here.
        """
        import time as _t
        _t0 = _t.perf_counter()
        try:
            # 1) Model install status (used by workshop + picker cards)
            keys = installed_model_keys(APP_ROOT)
            # Optionally warm the workshop cache if present (cheap assignment, no UI rebuild)
            if hasattr(self, "workshop_page"):
                try:
                    self.workshop_page._installed = set(keys)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            # 2) Term game index (names + counts via cheap path; not full mappings)
            _ = term_library_game_names(self.legacy, self.game_box_text() if hasattr(self, "game_box") else "")
            # Touch counts for a bounded set to warm learned file reads without loading 650-term lists for all games.
            try:
                games = term_library_game_names(self.legacy, self.game_box_text() if hasattr(self, "game_box") else "")
                for g in games[:6]:
                    _ = self.legacy.learned_mappings_for_game(g)  # may be cached by legacy layer; cheap if small
            except Exception:
                pass
        except Exception:
            pass
        try:
            # 3) Prime icons used in pickers/workshop (no-op if already registered)
            for name in ("fa5s.wave-square", "fa5s.fire", "fa5s.magic", "fa5s.cloud", "fa5s.book-open", "fa5s.search"):
                try:
                    _ = _icon(name, GREEN)
                except Exception:
                    pass
            # Touch a couple of model logos
            from twobyteasr.model_workshop import _model_logo, MODELS as _MODELS
            for m in _MODELS[:4]:
                try:
                    _ = _model_logo(m, QSize(24, 24))
                except Exception:
                    pass
        except Exception:
            pass
        capability_worker = None
        try:
            from twobyteasr.studio_render import start_encoder_capability_scan

            ffmpeg = APP_ROOT / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"
            if ffmpeg.is_file():
                capability_worker = start_encoder_capability_scan(ffmpeg)
        except Exception:
            pass
        _dt = (_t.perf_counter() - _t0) * 1000
        try:
            if GUI_PROFILE_ENABLED and _dt > 1:
                print(f"[perf] _background_preload done ~{int(_dt)}ms")
        except Exception:
            pass
        if capability_worker is None:
            _startup_mark("BACKGROUND_READY", duration_ms=round(_dt, 3))
        else:
            def finish_background_ready():
                capability_worker.join()
                total = (_t.perf_counter() - _t0) * 1000
                _startup_mark("BACKGROUND_READY", duration_ms=round(total, 3))

            threading.Thread(
                target=finish_background_ready,
                daemon=True,
                name="startup-background-ready",
            ).start()

    # ------------------------------------------------------------ 角色卡交互

    def _open_model_picker(self, role: str):
        """Choose, install and switch a role model without leaving the home page.
        P0: use MainWindow-internal ModalHost (no new native top-level window) to eliminate black flash.
        Card shows at final size immediately; only backdrop fades. Skeleton + defer heavy work.
        """
        self._popup_click_ts = time.perf_counter() if GUI_PROFILE_ENABLED else None
        self._popup_first_paint_title = f"选择{ModelPickerPanel.ROLE_LABELS.get(role, '识别')}模型"
        self.workshop_page.runtime_settings = self.legacy.RUNTIME_SETTINGS
        latest_installed = installed_model_keys(APP_ROOT)
        if latest_installed != self.workshop_page._installed:
            self.workshop_page._installed = latest_installed
        installed_before = frozenset(self.workshop_page._installed)
        # The picker only needs controller state. Refiltering and repainting the
        # hidden full Workshop page made every open pay for two interfaces.
        key = f"_model_picker_{role}"
        panel = getattr(self, key + "_panel", None)
        if panel is None:
            panel = ModelPickerPanel(self.workshop_page, role, self._modal_host.body)
            panel.close_requested.connect(self._modal_host._request_close)
            setattr(self, key + "_panel", panel)
        else:
            # reparent to host body if needed
            if panel.parent() is not self._modal_host.body:
                panel.setParent(self._modal_host.body)
            panel.refresh()

        def _after_close():
            # Selection changes already update the home controls through
            # _apply_workshop_backend. Refresh only if a download changed local
            # availability while this picker was open.
            if frozenset(self.workshop_page._installed) != installed_before:
                self._refresh_available_asr_choices()
                self._refresh_asr_summary()

        # Show via internal host: backdrop fade only; card at final size; 100% opaque card.
        self._modal_host.show_content(
            panel,
            title=self._popup_first_paint_title,
            size=(860, 680),
            min_size=(760, 560),
            on_closed=_after_close,
            retain_content=True,
        )
        # Log the request time (real first-paint is measured inside ModalHost).
        try:
            if self._popup_click_ts is not None:
                dt = (time.perf_counter() - self._popup_click_ts) * 1000
                print(f"[perf] _open_model_picker({role}) request→host ~{int(dt)}ms")
        except Exception:
            pass

    def _open_workshop_role(self, role: str):
        """Compatibility alias: role-card actions now open the shared picker."""
        self._open_model_picker(role)

    def _recognition_recovery(self, role: str, action: str):
        if "安装" in action or "下载" in action:
            self._open_model_picker(role)
        elif "API" in action or "配置" in action:
            self._open_api_key_dialog()

    def _open_api_key_dialog(self):
        """ASR API Key 配置（批准图：密钥进 AI 与密钥，不再有识别增强卡）。"""
        dialog = SpringDialog(self)
        dialog.setWindowTitle("配置在线 ASR API")
        dialog.setWindowIcon(_app_icon())
        dialog.resize(520, 380)
        dialog_layout = QVBoxLayout(dialog)
        dialog_layout.setContentsMargins(18, 16, 18, 16)
        dialog_layout.setSpacing(10)
        hint = QLabel(
            "在线识别会使用所选服务商；本地模型组合不需要 Key。\n"
            "保存后密钥使用 Windows DPAPI 加密。"
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        dialog_layout.addWidget(hint)
        provider = FramelessPopupCombo()
        for key, preset in ASR_API_PRESETS.items():
            provider.addItem(preset["label"], key)
        provider.setCurrentIndex(max(0, provider.findData(self.qwen_asr_api_provider.currentData())))
        model = QLineEdit(self.qwen_asr_api_model.text())
        url = QLineEdit(self.qwen_asr_api_url.text())
        key_editor = QLineEdit()
        key_editor.setEchoMode(QLineEdit.EchoMode.Password)
        existing, source = resolve_api_key("qwen_asr")
        key_editor.setPlaceholderText(f"已配置：{source}" if existing else "请输入 API Key")

        def provider_changed():
            preset = ASR_API_PRESETS.get(str(provider.currentData()), {})
            if provider.currentData() != "custom":
                model.setText(str(preset.get("model") or model.text()))
                url.setText(str(preset.get("url") or url.text()))

        provider.currentIndexChanged.connect(provider_changed)
        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.addRow("API 服务", provider)
        form.addRow("API 模型", model)
        form.addRow("API 地址", url)
        form.addRow("API 密钥", key_editor)
        dialog_layout.addLayout(form)
        status = QLabel()
        status.setObjectName("muted")
        dialog_layout.addWidget(status)
        actions = QHBoxLayout()
        actions.addStretch(1)
        save_button = AnimatedButton("保存")
        save_button.setObjectName("primary")
        actions.addWidget(save_button)
        close_button = AnimatedButton("关闭")
        close_button.setObjectName("outline")
        close_button.clicked.connect(dialog.accept)
        actions.addWidget(close_button)
        dialog_layout.addLayout(actions)

        def save():
            self.qwen_asr_api_provider.setCurrentIndex(
                max(0, self.qwen_asr_api_provider.findData(provider.currentData()))
            )
            self.qwen_asr_api_model.setText(model.text().strip())
            self.qwen_asr_api_url.setText(url.text().strip())
            self.qwen_asr_api_key.setText(key_editor.text().strip())
            if self._save_asr_configuration(show_feedback=False):
                dialog.accept()

        save_button.clicked.connect(save)
        key_editor.setFocus()
        dialog.exec()

    def _recognition_action_clicked(self):
        """Compatibility entry: basic model recovery stays on the home page."""
        text = self.recognition_action.text()
        if "安装" in text or "下载" in text:
            self._open_model_picker("primary")
        elif "API" in text or "密钥" in text or "配置" in text:
            self._open_api_key_dialog()

    # ------------------------------------------------------------ 多词库

    def _enabled_glossary_ids(self) -> list[str]:
        settings = self.legacy.RUNTIME_SETTINGS
        enabled = [
            str(item).strip()
            for item in settings.get("glossary", {}).get("enabled_glossary_ids", []) or []
            if str(item).strip()
        ]
        return list(dict.fromkeys(enabled))

    def _refresh_glossary_chips(self):
        if not hasattr(self, "glossary_chips_layout"):
            return
        while self.glossary_chips_layout.count():
            item = self.glossary_chips_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        enabled = self._enabled_glossary_ids()
        for identity in enabled:
            chip = AnimatedButton("")
            chip.setObjectName("glossaryChip")
            display = self._glossary_display_name(identity)
            chip.setText(f"{display}  ×")
            chip.setToolTip(translate("点击移出本批词库", current_language()))
            chip.clicked.connect(
                lambda _checked=False, value=identity: self._remove_glossary(value)
            )
            self.glossary_chips_layout.addWidget(chip)
        self.glossary_chips_layout.addStretch(1)
        if hasattr(self, "batch_glossary_status"):
            if enabled:
                names = [self._glossary_display_name(identity) for identity in enabled[:3]]
                suffix = "…" if len(enabled) > 3 else ""
                if current_language() == "en":
                    self.batch_glossary_status.setText(
                        f"{len(enabled)} enabled · {', '.join(names)}{suffix}"
                    )
                else:
                    self.batch_glossary_status.setText(
                        f"已启用 {len(enabled)} 个 · {'、'.join(names)}{suffix}"
                    )
                self.add_glossary_button.setText(
                    translate("管理本批词库", current_language())
                )
            else:
                self.batch_glossary_status.setText(
                    translate("当前未启用词库", current_language())
                )
                self.add_glossary_button.setText(
                    translate("+ 添加词库", current_language())
                )

    def _glossary_display_name(self, identity: str) -> str:
        profiles = getattr(self.legacy, "load_game_profiles", lambda: {})()
        for name, profile in (profiles or {}).items():
            if self.legacy.runtime_game_identity(str(profile.get("identity", name))) == identity:
                return str(name)
        learned = getattr(self.legacy, "load_learned_term_payload", lambda: {"games": {}})()
        for _key, entry in (learned or {}).get("games", {}).items():
            if isinstance(entry, dict) and self.legacy.runtime_game_identity(str(entry.get("game", ""))) == identity:
                return str(entry.get("game", identity))
        return identity

    def _save_glossary_settings(self):
        try:
            self.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
            self.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = self._enabled_glossary_ids()
            self.legacy.RUNTIME_SETTINGS["glossary"]["enable_domain_terms"] = bool(
                self._enabled_glossary_ids()
            )
            save_runtime_settings(self.legacy.RUNTIME_SETTINGS)
        except Exception:
            pass
        self._refresh_asr_summary()

    def _remove_glossary(self, identity: str):
        enabled = [i for i in self._enabled_glossary_ids() if i != identity]
        self.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled
        self._save_glossary_settings()
        self.term_hint.setText(
            translate("已从本批词库移除", current_language())
        )

    def _pick_glossaries(self):
        """打开可搜索的多选词库选择器。 P0: use ModalHost (no native window), skeleton first."""
        import time as _t
        self._popup_click_ts = _t.perf_counter()
        self._popup_first_paint_title = "本批字幕使用的词库"
        picker = GlossaryPickerDialog(self, self._modal_host.body)
        # Populate on next tick
        QTimer.singleShot(0, picker._populate)

        def _after_close():
            chosen = picker.take_result() or []
            if chosen:
                self.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = chosen
                self._save_glossary_settings()
                self.term_hint.setText(
                    f"{len(chosen)} term libraries enabled for this batch"
                    if current_language() == "en"
                    else f"本批已启用 {len(chosen)} 个词库"
                )

        self._modal_host.show_content(
            picker,
            title=self._popup_first_paint_title,
            size=(460, 480),
            min_size=(400, 360),
            on_closed=_after_close,
        )
        try:
            if GUI_PROFILE_ENABLED:
                dt = (_t.perf_counter() - self._popup_click_ts) * 1000
                print(f"[perf] _pick_glossaries host→visible ~{int(dt)}ms")
        except Exception:
            pass

    def _mark_asr_configuration_dirty(self, *_args):
        if not hasattr(self, "asr_save_status"):
            return
        self.asr_save_status.setObjectName("statusWarn")
        self.asr_save_status.setText("有未保存的识别后端修改")
        self.asr_save_status.style().unpolish(self.asr_save_status)
        self.asr_save_status.style().polish(self.asr_save_status)
        self._refresh_asr_summary()

    def _save_asr_configuration(self, *, show_feedback: bool, require_ready: bool = False) -> bool:
        try:
            qk = self.qwen_asr_api_key.text().strip()
            av = self._asr_values()
            # Provider-scoped ASR key persistence: key belongs to provider+base_url, not to model id.
            try:
                if qk:
                    save_api_key_for(av.get("qwen_asr_api_provider", "dashscope"), av.get("qwen_asr_api_url", ""), qk)
            except Exception:
                pass
            result = persist_asr_configuration(
                self.legacy,
                av,
                qwen_key=qk,
                require_ready=require_ready,
            )
        except Exception as exc:
            self.asr_panel.set_expanded(True)
            self.asr_save_status.setObjectName("statusWarn")
            self.asr_save_status.setText(f"保存失败：{exc}")
            self.asr_save_status.style().unpolish(self.asr_save_status)
            self.asr_save_status.style().polish(self.asr_save_status)
            if show_feedback:
                QMessageBox.warning(self, "识别后端未保存", str(exc))
            return False
        self.qwen_asr_api_key.clear()
        # Read back using provider-scoped lookup to show correct placeholder for current provider/base.
        prov = av.get("qwen_asr_api_provider", "dashscope")
        burl = av.get("qwen_asr_api_url", "")
        existing, source = read_api_key(prov, burl)
        if not existing:
            existing, source = resolve_api_key("qwen_asr")
        self.qwen_asr_api_key.setPlaceholderText(
            f"已配置：{source}" if existing else "请输入 DashScope API Key"
        )
        missing = result["missing_keys"]
        self.asr_save_status.setObjectName("statusWarn" if missing else "statusGood")
        self.asr_save_status.setText(
            "配置已保存；运行前还需填写：" + "、".join(missing)
            if missing
            else "识别后端与密钥已保存"
        )
        self.asr_save_status.style().unpolish(self.asr_save_status)
        self.asr_save_status.style().polish(self.asr_save_status)
        self._refresh_asr_summary()
        return True

    def _refresh_ai_summary(self):
        language = getattr(self, "_ui_language", current_language())
        group = self.group_editor.model.currentText().strip()
        if hasattr(self, "ai_grouping") and not self.ai_grouping.isChecked():
            summary = translate("已关闭 · 使用本地断句规则", language)
        else:
            group_provider = str(self.group_editor.provider.currentData() or "custom")
            group_base = normalize_base_url(self.group_editor.base_url.text())
            configured = bool(read_api_key(group_provider, group_base)[0])
            if not configured and group_provider in {"bailian", "dashscope"}:
                configured = bool(resolve_api_key("group")[0])
            if not configured or not group:
                summary = translate("选择 API 厂商、模型并填写 API Key", language)
            else:
                base_url = self.group_editor.base_url.text().strip().casefold()
                provider = (
                    "DeepSeek"
                    if "deepseek" in base_url or group.casefold().startswith("deepseek")
                    else self.group_editor.provider.currentText().strip()
                )
                # P1: distinguish "key present" vs "verified live". We only know key presence here.
                # After a successful test in the editor this session the ConnectionTester will have shown "连接正常".
                # On first load with key we show 未验证 so user knows a live check is still useful.
                summary = f"{provider} · {group} · 已配置 · 未验证"
        self.ai_panel.set_summary(summary)
        if hasattr(self, "setting_tiles"):
            self.setting_tiles["ai"].set_summary(summary)

    def _mark_ai_configuration_dirty(self, *_args):
        if not hasattr(self, "ai_save_status"):
            return
        self.ai_save_status.setObjectName("statusWarn")
        self.ai_save_status.setText("有未保存的 AI 配置修改")
        self.ai_save_status.style().unpolish(self.ai_save_status)
        self.ai_save_status.style().polish(self.ai_save_status)

    def _save_ai_configuration(self, *, show_feedback: bool, require_ready: bool = False) -> bool:
        try:
            p = self.polish_editor.values()
            g = self.group_editor.values()
            # Persist provider-scoped keys first so that switching models keeps the key.
            try:
                pk = (p.get("key") or "").strip()
                gk = (g.get("key") or "").strip()
                if pk:
                    save_api_key_for(p.get("provider", "custom"), p.get("base_url", ""), pk)
                if gk:
                    save_api_key_for(g.get("provider", "custom"), g.get("base_url", ""), gk)
            except Exception:
                pass
            result = persist_ai_configuration(
                self.legacy,
                p,
                g,
                unified=self.unified_glm.isChecked(),
                share_key=self.share_key.isChecked(),
                require_ready=require_ready,
                use_ai_grouping=self.ai_grouping.isChecked(),
            )
        except Exception as exc:
            self.ai_panel.set_expanded(True)
            self.ai_save_status.setObjectName("statusWarn")
            self.ai_save_status.setText(f"保存失败：{exc}")
            self.ai_save_status.style().unpolish(self.ai_save_status)
            self.ai_save_status.style().polish(self.ai_save_status)
            if show_feedback:
                QMessageBox.warning(self, "AI 配置未保存", str(exc))
            return False
        self.polish_editor.key.clear()
        self.group_editor.key.clear()
        self.polish_editor.refresh_secret_status()
        self.group_editor.refresh_secret_status()
        self._refresh_ai_summary()
        missing = result["missing_keys"]
        self.ai_save_status.setObjectName("statusWarn" if missing else "statusGood")
        self.ai_save_status.setText(
            "配置已保存；运行前还需填写：" + "、".join(missing)
            if missing
            else "AI 配置与密钥已保存，重启后仍会保留"
        )
        self.ai_save_status.style().unpolish(self.ai_save_status)
        self.ai_save_status.style().polish(self.ai_save_status)
        return True

    def _apply_unified_glm_mode(self, checked: bool):
        use_ai_grouping = self.ai_grouping.isChecked()
        unified = bool(checked and use_ai_grouping)
        self.polish_editor.setVisible(not unified)
        self.group_editor.setVisible(use_ai_grouping)
        self.share_key.setVisible(use_ai_grouping and not unified)
        self.group_editor.title_label.setText(
            "统一校对与断句模型" if unified else "全文断句模型"
        )
        self.group_editor.setToolTip(
            "这一套模型、地址和密钥将同时用于字幕校对与全文断句。"
            if unified
            else "仅用于全文断句。"
        )
        self._refresh_ai_summary()

    def _apply_ai_grouping_mode(self, enabled: bool):
        enabled = bool(enabled)
        self.unified_glm.setEnabled(enabled)
        if not enabled and self.unified_glm.isChecked():
            self.unified_glm.setChecked(False)
        self._apply_unified_glm_mode(self.unified_glm.isChecked())
        if hasattr(self, "refresh_group"):
            self.refresh_group.setEnabled(enabled)

    def _add_custom_term(self):
        game_name = self.legacy.canonicalize_runtime_game_name(self.game_box.currentText())
        if not game_name:
            QMessageBox.information(self, "添加术语", "请先输入或选择游戏 / 内容名称。")
            return
        value = self.term_input.text().strip()
        if not value:
            return
        if self.legacy.add_learned_mapping(game_name, value, value):
            self.term_input.clear()
            self.term_hint.setText(f"已添加术语：{value}（可在“术语库与学习记录”中删除）")
        else:
            QMessageBox.information(self, "添加术语", "该术语已存在或内容为空。")

    def _manage_terms(self):
        # Full CRUD is a resident page. The lightweight per-batch selector
        # remains in _pick_glossaries().
        self.pages.setCurrentWidget(self.term_library_page)
        QTimer.singleShot(0, self.term_library_page.prepare_for_show)

    def _ensure_runtime_environment(self):
        """Offer Repair Mode when preflight fails.  Versions stay in details."""
        from twobyteasr.environment_repair import (
            diagnose_repair,
            repair_roles,
            user_facing_copy,
        )

        settings = json.loads(json.dumps(self.legacy.RUNTIME_SETTINGS, ensure_ascii=False))
        settings.setdefault("models", {}).update(self._asr_values())
        plan = diagnose_repair(settings)
        if plan is None:
            return True
        copy = user_facing_copy(plan.failures)
        while True:
            message = QMessageBox(self)
            message.setIcon(QMessageBox.Icon.Warning)
            message.setWindowTitle(copy.title)
            message.setText(copy.title)
            message.setInformativeText(copy.subtitle)
            repair_button = message.addButton(
                copy.repair_label, QMessageBox.ButtonRole.AcceptRole
            )
            details_button = message.addButton(
                copy.details_label, QMessageBox.ButtonRole.ActionRole
            )
            message.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            message.exec()
            clicked = message.clickedButton()
            if clicked is details_button:
                details = QMessageBox(self)
                details.setIcon(QMessageBox.Icon.Information)
                details.setWindowTitle(copy.details_label)
                details.setText(copy.subtitle)
                details.setInformativeText(copy.details or "没有额外技术细节。")
                repair_from_details = details.addButton(
                    "立即修复", QMessageBox.ButtonRole.AcceptRole
                )
                details.addButton("返回", QMessageBox.ButtonRole.RejectRole)
                details.exec()
                if details.clickedButton() is not repair_from_details:
                    continue
                clicked = repair_button
            if clicked is not repair_button:
                return False
            progress = QMessageBox(self)
            progress.setIcon(QMessageBox.Icon.Information)
            progress.setWindowTitle(copy.title)
            progress.setText("正在修复运行环境，请稍候…")
            progress.setInformativeText("只重建不兼容的环境，成功后才会替换。")
            progress.setStandardButtons(QMessageBox.StandardButton.NoButton)
            progress.show()
            QApplication.processEvents()
            try:
                result = repair_roles(plan.roles)
            finally:
                progress.close()
            if result.ok:
                QMessageBox.information(self, copy.title, result.success_message)
                follow = diagnose_repair(settings, roles=plan.roles)
                if follow is None:
                    return True
                plan = follow
                copy = user_facing_copy(plan.failures)
                continue
            QMessageBox.warning(
                self,
                copy.title,
                "修复未完成，原环境已保留。\n\n" + (result.error or "请关闭 2ByteASR 后从配置器点击“重新检查”。"),
            )
            return False

    def _ensure_cuda_runtime(self):
        from twobyteasr.hardware import (
            detect_torch_audio_runtime,
            selected_cuda_components,
            selected_local_runtime_components,
        )

        settings = json.loads(json.dumps(self.legacy.RUNTIME_SETTINGS, ensure_ascii=False))
        settings.setdefault("models", {}).update(self._asr_values())
        local_components = selected_local_runtime_components(settings)
        local_status = detect_torch_audio_runtime()
        if local_components and not local_status.ready:
            QMessageBox.critical(
                self,
                "本地模型运行库需要修复",
                local_status.summary
                + "\n\n"
                + local_status.guidance
                + "\n\n请打开模型工坊，选择当前模型并点击“校验并修复”。",
            )
            return False
        required = selected_cuda_components(settings)
        if not required:
            return True
        status = detect_cuda_runtime()
        if status.ready:
            return True
        message = QMessageBox(self)
        message.setIcon(QMessageBox.Icon.Critical)
        message.setWindowTitle("当前模型组合需要 NVIDIA CUDA GPU")
        message.setText("当前组合中的以下组件需要 CUDA：\n" + "\n".join(f"• {item}" for item in required))
        message.setInformativeText(
            status.summary + "\n\n" + status.guidance
            + "\n\n处理完成后请关闭并重新打开 2ByteASR。"
            + "\nNVIDIA 驱动：https://www.nvidia.com/Download/index.aspx"
        )
        message.setDetailedText(
            f"诊断代码：{status.code}\n"
            f"GPU：{status.gpu_name or '未检测到'}\n"
            f"显存：{status.memory_mb or 0} MB\n"
            f"NVIDIA 驱动：{status.driver_version or '未检测到'}\n"
            f"PyTorch：{status.torch_version or '未检测到'}\n"
            f"PyTorch CUDA 构建：{status.cuda_version or '无'}"
        )
        message.setStandardButtons(QMessageBox.StandardButton.Ok)
        message.exec()
        return False

    def _release_run_state(self):
        """统一释放 active run 状态（P1-4）。

        完成 / 失败 / 取消 / 启动前异常 / 验证提前返回 全部经由这里释放；
        worker.start() 成功后由 _handle_result / _handle_unexpected_error
        在 worker 生命周期结束时调用。
        """
        self._run_in_progress = False
        self.start_button.setEnabled(bool(self.media_paths))
        self.cancel_run_button.setEnabled(False)

    def _start_run(self):
        # P1-4 重入守卫：任意时刻最多一个 active run。必须在任何耗时准备
        # （CUDA 探测、配置保存、文件检查、token/worker 构建）之前声明占用；
        # 重复调用为 no-op（不创建 token、不覆盖 worker、不重置 UI）。
        if self._run_in_progress:
            return
        self._run_in_progress = True
        self.start_button.setEnabled(False)
        launched = False
        try:
            if not self.media_paths:
                QMessageBox.information(self, "还没有素材", "请先拖入或选择视频 / 音频文件。")
                return
            if self.primary_asr_backend.currentData() == "none":
                message = QMessageBox(self)
                message.setIcon(QMessageBox.Icon.Information)
                message.setWindowTitle("请先选择主力模型")
                message.setText("当前没有可运行的主力转写模型。")
                message.setInformativeText("请先到模型工坊下载并选择模型，或配置在线 ASR API。")
                open_workshop = message.addButton("打开模型工坊", QMessageBox.ButtonRole.AcceptRole)
                message.addButton("暂不处理", QMessageBox.ButtonRole.RejectRole)
                message.exec()
                if message.clickedButton() is open_workshop:
                    self._open_model_workshop()
                return
            missing_models = missing_selected_local_models(self._asr_values())
            if missing_models:
                message = QMessageBox(self)
                message.setIcon(QMessageBox.Icon.Warning)
                message.setWindowTitle("所选模型尚未下载完整")
                message.setText("当前组合不能开始运行：")
                message.setInformativeText("\n".join(f"• {item}" for item in missing_models))
                open_workshop = message.addButton("打开模型工坊", QMessageBox.ButtonRole.AcceptRole)
                message.addButton("返回设置", QMessageBox.ButtonRole.RejectRole)
                message.exec()
                if message.clickedButton() is open_workshop:
                    self._open_model_workshop()
                return
            if not self._save_asr_configuration(show_feedback=True, require_ready=True):
                return
            # P0 CRITICAL FIX:
            # NEVER call blocking environment repair dialogs, heavy torch imports,
            # or any synchronous preflight that can freeze the main thread when
            # the user clicks "开始生成字幕".
            #
            # Root cause of the reported freeze + spurious repair:
            #   - _ensure_runtime_environment() popped QMessageBox + ran diagnose/repair on UI thread.
            #   - _ensure_cuda_runtime() did torch detection + critical dialogs on UI thread.
            #   - Plus a contract contradiction: main had huggingface_hub==1.24.0 while
            #     transformers==4.57.6 requires huggingface-hub<1.0 → pip resolver blew up during repair.
            #
            # Correct architecture:
            #   - The single source of truth is dependencies.lock.json (environments.main / environments.moss).
            #   - The authoritative gate is inside the worker thread: run_media_queue → ensure_environment_ready.
            #   - UI only does cheap non-blocking hints here.
            #
            # We intentionally skip _ensure_runtime_environment() and _ensure_cuda_runtime()
            # in the hot path. If the worker later fails preflight, it returns failed results
            # and the result handler can offer repair without ever freezing the "Start" click.

            # Ultra-light non-blocking hint only (no dialogs, no heavy imports on this thread).
            try:
                from twobyteasr.environment import fast_preflight, required_environment_roles
                settings = json.loads(json.dumps(self.legacy.RUNTIME_SETTINGS, ensure_ascii=False))
                settings.setdefault("models", {}).update(self._asr_values())
                for r in required_environment_roles(settings):
                    try:
                        fr = fast_preflight(r)
                        if not fr.ok:
                            self._append_console_line(f"[env] {r} 快速检查提示：将在后台验证。")
                    except Exception:
                        pass
            except Exception:
                pass

            if not self._save_ai_configuration(show_feedback=True, require_ready=True):
                return
            game_name = self.legacy.canonicalize_runtime_game_name(self.game_box.currentText())
            if game_name:
                self.legacy.save_runtime_game_history(game_name)
            coverage_control = self.__dict__.get("dialogue_coverage")
            if coverage_control is not None:
                coverage_mode = str(coverage_control.currentData() or "all_dialogue")
            else:
                coverage_mode = str(
                    getattr(self.legacy, "RUNTIME_DIALOGUE_COVERAGE_MODE", "")
                    or getattr(self.legacy, "RUNTIME_SETTINGS", {})
                    .get("switches", {})
                    .get("dialogue_coverage_mode", "all_dialogue")
                    or "all_dialogue"
                )
            enabled_glossary_ids = tuple(self._enabled_glossary_ids())
            options = RunOptions(
                content_name=game_name,
                enable_domain_terms=bool(enabled_glossary_ids),
                enabled_glossary_ids=enabled_glossary_ids,
                output_review_track=self.review_track.isChecked(),
                force_refresh_polish=self.refresh_polish.isChecked(),
                force_refresh_group=self.refresh_group.isChecked(),
                expected_speakers=(
                    int(self.expected_speakers.currentText())
                    if self.expected_speakers.currentText().isdigit()
                    else 0
                ),
                dialogue_coverage_mode=coverage_mode,
                overwrite_policy=str(self.overwrite.currentData()),
            )
            self.token = CancellationToken()
            self.worker = PipelineWorker(
                self.media_paths,
                options,
                self.token,
                self.legacy,
                self.pipeline,
                self.startup_self_test,
            )
            self.worker.event_received.connect(self._handle_event)
            self.worker.console_received.connect(self._append_console_line)
            self.worker.result_ready.connect(self._handle_result)
            self.worker.unexpected_error.connect(self._handle_unexpected_error)
            # P1-4 兜底：run() 中 try 之外的异常（如 SignalTextStream 构造
            # 失败）不会触发 result_ready/unexpected_error；finished 幂等
            # 释放保证 UI 不会永久锁在运行状态（正常路径 finished 晚于
            # 上述信号，重复释放无害）。
            self.worker.finished.connect(self._release_run_state)
            self.started_at = time.perf_counter()
            self._active_stages.clear()
            self._completed_stages.clear()
            self._failed_stages.clear()
            self.event_log.clear()
            self.console_log.clear()
            self.progress_bar.setValue(0)
            self.progress_percent.setText("0%")
            self.cancel_run_button.setEnabled(True)
            self._append_feed("准备", "配置已确认，正在建立任务队列", GREEN)
            self._progress_timer.start()
            self.workflow.set_active(0)
            self.pages.setCurrentIndex(1)
            self.worker.start()
            launched = True
        finally:
            if not launched:
                # 准备阶段（worker.start 前）的任何提前返回 / 异常都必须
                # 释放占用，否则 UI 会永久锁死在运行状态。
                self._release_run_state()

    def _stage_group(self, stage_index: int) -> int:
        if stage_index <= 7:
            return 0
        if stage_index == 8:
            return 1
        if stage_index <= 10:
            return 2
        return 3

    def _append_feed(self, badge: str, message: str, color: str = MUTED):
        item = QListWidgetItem()
        card = TaskEventCard(str(badge), str(message), color)
        item.setSizeHint(QSize(0, max(50, card.sizeHint().height())))
        self.event_log.addItem(item)
        self.event_log.setItemWidget(item, card)
        while self.event_log.count() > 60:
            self.event_log.takeItem(0)
        self.event_log.scrollToBottom()
        # Only the newly created card needs a language overlay. Walking the
        # complete window here made long runs progressively more expensive.
        apply_ui_language(card, getattr(self, "_ui_language", "zh"))

    def _append_console_line(self, line: str, level: str = "stdout"):
        compact = str(line or "").rstrip()
        if not compact:
            return
        lowered = compact.lower()
        fatal_markers = (
            "traceback",
            "[文件失败]",
            "[阶段失败]",
            "已停止写入",
            "fatal error",
            "致命",
        )
        recoverable_markers = (
            "[警告]",
            "warning",
            "最终回退",
            "连续失败",
            "403",
            "forbidden",
        )
        if any(marker in lowered for marker in fatal_markers):
            color, background = "#ffb09d", "#47332e"
        elif any(marker in lowered for marker in recoverable_markers):
            color, background = "#f2c66d", "#3d392c"
        elif level == "stderr":
            color, background = "#c7d3c5", "#303530"
        elif "缓存命中" in compact or "缓存写入" in compact:
            color, background = "#a8d5ef", "#2f383b"
        elif "完成" in compact or "成功" in compact:
            color, background = "#a9d8a4", "#303a30"
        elif compact.startswith("[阶段") or compact.startswith("===="):
            color, background = "#f4e7bd", "#393832"
        else:
            color, background = "#edf0e9", "transparent"
        safe = html.escape(compact).replace(" ", "&nbsp;")
        self.console_log.append(
            f'<div style="color:{color}; background:{background}; margin:1px 0; '
            f'padding:2px 4px; white-space:pre;">{safe}</div>'
        )
        self.console_log.verticalScrollBar().setValue(
            self.console_log.verticalScrollBar().maximum()
        )

    def _refresh_progress_cards(self):
        language = getattr(self, "_ui_language", "zh")
        phase_stages = (
            set(range(1, 8)),
            {8},
            {9, 10},
            {11},
        )
        active_ids = set(self._active_stages)
        for index, (card, ids) in enumerate(zip(self.phase_cards, phase_stages)):
            if ids & self._failed_stages:
                state = "failed"
            elif ids <= self._completed_stages:
                state = "done"
            elif ids & active_ids:
                state = "active"
            else:
                state = "pending"
            card.set_state(state)
        if active_ids:
            focus_id = max(active_ids)
            focus = self._active_stages[focus_id]
            self.progress_stage.setText(translate(focus["label"], language))
            self.progress_resource.setText(translate(focus["resource"], language))
            rows = [
                f'{translate(item["label"], language)}  ·  {translate(item["resource"], language)}'
                for _, item in sorted(self._active_stages.items())
            ]
            prefix = translate("并行运行中" if len(rows) > 1 else "运行中", language)
            self.active_tasks_label.setText(prefix + "\n" + "\n".join(rows))
            self.running_indicator.set_running(True)
            self.workflow.set_active(self._stage_group(focus_id))
        elif self._completed_stages:
            last_id = max(self._completed_stages)
            self.progress_stage.setText(translate("正在衔接下一阶段", language))
            self.progress_resource.setText(
                translate(f"阶段 {last_id} 已完成，正在准备后续资源", language)
            )
            self.active_tasks_label.setText(
                translate("当前没有并行子任务，正在进行阶段切换", language)
            )
            self.running_indicator.set_running(False)
        else:
            self.running_indicator.set_running(False)

        total_stages = max(1, self._stage_total)
        finished = len(self._completed_stages)
        media_total = max(1, self._current_media_total)
        media_index = max(1, self._current_media_index)
        fraction = ((media_index - 1) + finished / total_stages) / media_total
        value = max(0, min(1000, int(round(fraction * 1000))))
        if self.progress_bar.value() != value:
            self._progress_motion.stop()
            self._progress_motion.setStartValue(self.progress_bar.value())
            self._progress_motion.setEndValue(value)
            self._progress_motion.start()
        self.progress_percent.setText(f"{round(value / 10):.0f}%")
        self.progress_context.setText(
            f"素材 {media_index} / {media_total}  ·  已完成 {finished} / {total_stages} 个阶段"
        )

    def _update_progress_clock(self):
        if not self.started_at:
            return
        elapsed = max(0, int(time.perf_counter() - self.started_at))
        minutes, seconds = divmod(elapsed, 60)
        self.stage_elapsed.setText(f"{minutes:02d}:{seconds:02d}")

    def _handle_event(self, event):
        if event.kind == "stage_started":
            self._stage_total = max(1, event.stage_total)
            self._current_media_index = max(1, event.media_index)
            self._current_media_total = max(1, event.media_total)
            self._active_stages[event.stage_index] = {
                "label": event.label,
                "resource": event.resource,
                "started": time.perf_counter(),
            }
            self._append_feed("开始", f"{event.label} · {event.resource}", self.phase_cards[self._stage_group(event.stage_index)].accent)
        elif event.kind == "stage_completed":
            self._active_stages.pop(event.stage_index, None)
            self._completed_stages.add(event.stage_index)
            self._append_feed("完成", f"{event.label} · {event.elapsed_seconds:.1f} 秒", GREEN)
        elif event.kind in {"stage_failed", "media_failed"}:
            if event.stage_index:
                self._active_stages.pop(event.stage_index, None)
                self._failed_stages.add(event.stage_index)
            self._append_feed("失败", f"{event.label or Path(event.media_path).name} · {event.error}", CORAL)
        elif event.kind == "cache_hit":
            stage = event.payload.get("stage", "")
            self._append_feed("缓存", f"复用 {stage}，跳过重复计算", BLUE)
        elif event.kind == "cloud_batches_parallel":
            self._append_feed(
                "并行",
                f"{event.payload.get('batches', 0)} 个云端批次，最多 {event.payload.get('workers', 1)} 路",
                PURPLE,
            )
        elif event.kind == "cloud_batch_completed":
            self._append_feed(
                "批次",
                f"{event.payload.get('batch_index', 0)} / {event.payload.get('batch_total', 0)} 完成 · {event.elapsed_seconds:.1f} 秒",
                BLUE,
            )
        elif event.kind == "final_text_conservation_recovery":
            self._append_feed(
                "自愈",
                "检测到断句调序，已从校对源段安全重建并重新校验",
                GREEN,
            )
        elif event.kind == "media_completed":
            self._append_feed("素材", f"已完成 {Path(event.media_path).name}", GREEN)
        self._refresh_progress_cards()

    def _cancel_run(self):
        if self.token:
            self.token.cancel()
            self.cancel_run_button.setEnabled(False)
            self.progress_stage.setText("正在安全取消…")
            self.progress_resource.setText("将在当前可安全停止的阶段边界退出")
            self._append_feed("取消", "已发出安全取消请求，正在等待当前阶段收尾", AMBER)

    def _show_task_notification(self, title, message, icon, details=""):
        """Raise a modal completion alert even when the workbench is minimized."""
        previous = self._completion_dialog
        if previous is not None:
            previous.close()
        QApplication.beep()
        QApplication.alert(self, 0)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

        dialog = CompletionDialog(title, message, icon, details, self)
        self._completion_dialog = dialog

        def clear_dialog(_result):
            if self._completion_dialog is dialog:
                self._completion_dialog = None

        dialog.finished.connect(clear_dialog)
        dialog.open()

    def _handle_result(self, result):
        self._release_run_state()
        self._progress_timer.stop()
        self.result_exit_code = result.exit_code
        self.progress_bar.setValue(1000)
        self.workflow.set_active(3, finished=True)
        success_count = len(result.successes)
        failure_count = len(result.failures)
        cancel_count = len(result.cancelled)
        if failure_count:
            color, icon_name, title = CORAL, "fa5s.exclamation-circle", "部分任务失败"
        elif cancel_count:
            color, icon_name, title = AMBER, "fa5s.stop-circle", "任务已取消"
        else:
            color, icon_name, title = GREEN, "fa5s.check-circle", "字幕生成完成"
        self.result_icon.setPixmap(_icon(icon_name, color).pixmap(QSize(72, 72)))
        self.result_title.setText(title)
        self.result_summary.setText(
            f"成功 {success_count} 个 · 失败 {failure_count} 个 · 取消 {cancel_count} 个 · 总耗时 {result.elapsed_seconds:.1f} 秒"
        )
        review_total = 0
        high_risk = 0
        cue_total = 0
        for media_result in result.results:
            report_path = getattr(media_result, "report_json_path", "")
            if not report_path:
                continue
            try:
                report = json.loads(Path(report_path).read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            report_result = report.get("result", {}) if isinstance(report, dict) else {}
            cue_total += int(report_result.get("cue_count", 0) or 0)
            counts = report.get("review_severity_counts", {}) if isinstance(report, dict) else {}
            review_total += sum(int(counts.get(key, 0) or 0) for key in ("error", "warning", "review"))
            high_risk += sum(int(counts.get(key, 0) or 0) for key in ("error", "warning"))
        if cue_total and hasattr(self, "result_review_summary"):
            suggested = min(cue_total, review_total)
            confident = max(0, cue_total - suggested)
            minutes = 0 if suggested == 0 else max(1, round(suggested * 0.15))
            self.result_review_summary.setText(
                f"共 {cue_total} 条字幕 · 高置信度 {confident} 条 · 建议检查 {suggested} 条 · 高风险 {high_risk} 条 · 预计人工审核约 {minutes} 分钟"
            )
        elif hasattr(self, "result_review_summary"):
            self.result_review_summary.setText("")
        rows = []
        self._last_studio_project = ""
        for item in result.results:
            status_spec = {
                "success": ("完成", GREEN, "#edf5e9"),
                "failed": ("失败", CORAL, "#fff0eb"),
                "cancelled": ("取消", AMBER, "#fff5df"),
                "skipped": ("跳过", BLUE, "#eaf4f8"),
            }.get(item.status, (item.status, MUTED, "#f1eee8"))
            status_text, status_color, background = status_spec
            details = []
            if item.srt_path:
                details.append(f"字幕：{html.escape(item.srt_path)}")
                self._last_srt_dir = str(Path(item.srt_path).parent)
            if getattr(item, "project_path", "") and Path(item.project_path).is_file():
                self._last_studio_project = item.project_path
            if item.report_text_path:
                details.append(f"报告：{html.escape(item.report_text_path)}")
            if item.error:
                details.append(f"原因：{html.escape(item.error)}")
            detail_html = "<br>".join(details) or "没有额外输出信息"
            rows.append(
                f'<div style="background:{background}; border-left:4px solid {status_color}; '
                f'margin:4px 0 10px 0; padding:9px 11px; border-radius:7px;">'
                f'<span style="color:{status_color}; font-weight:800;">{html.escape(status_text)}</span>'
                f'<span style="font-weight:700; color:{INK};">&nbsp;&nbsp;{html.escape(Path(item.media_path).name)}</span>'
                f'<div style="color:{MUTED}; margin-top:5px; line-height:1.55;">{detail_html}</div>'
                "</div>"
            )
        self.result_files.setHtml("".join(rows))
        self.result_console.setHtml(self.console_log.toHtml())
        # Completion can also be exercised by guard-level tests that build a
        # deliberately minimal MainWindow shell without the full page stack.
        if hasattr(self, "history_page"):
            self.history_page.refresh()
        self.pages.setCurrentIndex(2)
        self._last_failed_items = [
            item for item in result.results if item.status == "failed"
        ]
        self.retry_failed_button.setVisible(bool(self._last_failed_items))
        if hasattr(self, "open_studio_result_button"):
            self.open_studio_result_button.setVisible(bool(self._last_studio_project))
        if hasattr(self, "open_priority_review_button"):
            self.open_priority_review_button.setVisible(bool(self._last_studio_project and review_total))
        self._show_task_notification(*_completion_notification_spec(result))

    def _handle_unexpected_error(self, message: str):
        self._release_run_state()
        self._progress_timer.stop()
        self.result_icon.setPixmap(_icon("fa5s.exclamation-circle", CORAL).pixmap(QSize(72, 72)))
        self.result_title.setText("任务未能启动")
        self.result_summary.setText(message)
        self.result_files.setHtml(
            f'<div style="background:#fff0eb; border-left:4px solid {CORAL}; '
            f'padding:10px; border-radius:7px;"><b>启动失败</b><br>{html.escape(message)}</div>'
        )
        self.result_console.setHtml(self.console_log.toHtml())
        self.pages.setCurrentIndex(2)
        apply_ui_language(self, getattr(self, "_ui_language", "zh"))
        self._show_task_notification(
            "字幕任务异常中止",
            "任务未能正常完成，请查看结果页和运行日志。",
            QMessageBox.Icon.Critical,
            message,
        )

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            answer = QMessageBox.question(
                self,
                "任务仍在运行",
                "要安全取消当前任务并关闭窗口吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.token.cancel()
            event.ignore()
            self.worker.finished.connect(self.close)
            return
        studio = getattr(self, "studio_page", None)
        if studio is not None:
            try:
                studio.close_page()
            except Exception as exc:
                print(f"[studio] final close failed: {exc}")
        if getattr(self, "_persist_geometry", False):
            try:
                settings = QSettings("2ByteASR", "2ByteASR")
                geometry = self.geometry()
                if geometry.width() >= 200 and geometry.height() >= 200:
                    settings.setValue(
                        "mainWindow/geometry",
                        [geometry.x(), geometry.y(), geometry.width(), geometry.height()],
                    )
                    settings.sync()
            except Exception as exc:
                print(f"[ui] geometry persistence failed: {exc}")
        if self._gui_profiler is not None:
            try:
                target = self._gui_profiler.stop()
                if target is not None:
                    print(f"[perf] GUI profile written: {target}")
            except Exception as exc:
                print(f"[perf] GUI profile write failed: {exc}")
        event.accept()


class GlossaryPickerDialog(QWidget):
    """本批词库多选器（hosted inside ModalHost）。

    No top-level native window. Host provides title/X/backdrop/Esc.
    Content shows at final size immediately; only backdrop fades.
    """

    def __init__(self, owner: "MainWindow", container: QWidget | None = None):
        parent = container if container is not None else owner
        super().__init__(parent)
        self.owner = owner
        self.legacy = owner.legacy
        self._selected: set[str] = set(owner._enabled_glossary_ids())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(8)
        hint = QLabel("本批字幕同时使用选中的词库；关闭一个不会影响其它词库。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索词库…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        layout.addWidget(self.search)
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("glossaryPickerList")
        layout.addWidget(self.list_widget, 1)
        self.select_all = AnimatedButton("全选")
        self.select_all.setObjectName("flat")
        self.select_all.clicked.connect(self._toggle_select_all)
        layout.addWidget(self.select_all, 0, Qt.AlignmentFlag.AlignRight)
        actions = QHBoxLayout()
        actions.addStretch(1)
        save_button = AnimatedButton("确定")
        save_button.setObjectName("primary")
        save_button.clicked.connect(self._accept_choice)
        actions.addWidget(save_button)
        close_button = AnimatedButton("取消")
        close_button.setObjectName("outline")
        close_button.clicked.connect(self._cancel_choice)
        actions.addWidget(close_button)
        layout.addLayout(actions)
        self._result = None
        self._populate()

    def _accept_choice(self):
        self._result = self.selected_ids()
        # Notify host to close (if hosted) or do nothing if used directly.
        mw = self._find_main_window()
        if mw and hasattr(mw, "_modal_host") and mw._modal_host.isVisible():
            mw._modal_host._request_close()
        else:
            # Fallback if somehow not hosted: try to close parent dialog if any.
            p = self.parentWidget()
            while p and not isinstance(p, QDialog):
                p = p.parentWidget()
            if p:
                p.accept()
            else:
                self.hide()

    def _cancel_choice(self):
        self._result = None
        mw = self._find_main_window()
        if mw and hasattr(mw, "_modal_host") and mw._modal_host.isVisible():
            mw._modal_host._request_close()
        else:
            p = self.parentWidget()
            while p and not isinstance(p, QDialog):
                p = p.parentWidget()
            if p:
                p.reject()
            else:
                self.hide()

    def _find_main_window(self):
        p = self.parentWidget()
        while p:
            if hasattr(p, "_modal_host"):
                return p
            p = p.parentWidget()
        return None

    def selected_ids(self) -> list[str]:
        result = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                result.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return list(dict.fromkeys(result))

    def take_result(self):
        r = self._result
        self._result = None
        return r

    # Keep the rest of the behavior identical.

    def _available_entries(self) -> list[tuple[str, str]]:
        """(display_name, identity) 可用词库：profiles + learned + history。"""
        entries: dict[str, str] = {}
        profiles = getattr(self.legacy, "load_game_profiles", lambda: {})() or {}
        for name in profiles:
            entries[self.legacy.runtime_game_identity(name)] = str(name)
        learned = getattr(self.legacy, "load_learned_term_payload", lambda: {"games": {}})()
        for _key, entry in (learned or {}).get("games", {}).items():
            if isinstance(entry, dict):
                name = str(entry.get("game", ""))
                if name:
                    entries.setdefault(self.legacy.runtime_game_identity(name), name)
        return [(name, identity) for identity, name in entries.items()]

    def _populate(self):
        self.list_widget.clear()
        for name, identity in self._available_entries():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, identity)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if identity in self._selected else Qt.CheckState.Unchecked
            )
            self.list_widget.addItem(item)

    def _apply_filter(self, text=""):
        query = text.strip().casefold()
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            item.setHidden(bool(query) and query not in item.text().casefold())

    def _toggle_select_all(self):
        all_checked = all(
            self.list_widget.item(i).checkState() == Qt.CheckState.Checked
            for i in range(self.list_widget.count())
        )
        state = Qt.CheckState.Unchecked if all_checked else Qt.CheckState.Checked
        for i in range(self.list_widget.count()):
            self.list_widget.item(i).setCheckState(state)

    def selected_ids(self) -> list[str]:
        result = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                result.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return list(dict.fromkeys(result))


class TermGameListRow(QFrame):
    """Two-level glossary nav row: strong name, quiet count."""

    clicked = Signal()

    def __init__(
        self,
        name: str,
        count: int,
        content_type: str,
        reference_count: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("termGameRow")
        self.setProperty("selected", False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.setSpacing(8)
        self.icon_label = QLabel()
        self.icon_label.setObjectName("termGameRowIcon")
        self.icon_label.setPixmap(_icon("fa5s.book", GREEN).pixmap(QSize(18, 18)))
        self.icon_label.setFixedSize(24, 24)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.name_label = QLabel(name)
        self.name_label.setObjectName("termGameRowName")
        self.name_label.setWordWrap(True)
        self.name_label.setMaximumHeight(34)
        self.name_label.setToolTip(name)
        self.count_label = QLabel()
        self.count_label.setObjectName("termGameRowCount")
        meta = QHBoxLayout()
        meta.setSpacing(5)
        meta.addWidget(self.count_label)
        meta.addStretch(1)
        text.addWidget(self.name_label)
        text.addLayout(meta)
        layout.addLayout(text, 1)
        for child in (self.icon_label, self.name_label, self.count_label):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_content(name, count, content_type, reference_count)

    def update_content(
        self, name: str, count: int, content_type: str, reference_count: int = 0
    ):
        self.name_label.setText(name)
        self.name_label.setToolTip(name)
        self.count_label.setText(
            f"{count} confirmed · {reference_count} references"
            if current_language() == "en"
            else f"{count} 已确认 · {reference_count} 参考"
        )

    def set_selected(self, selected: bool):
        self.setProperty("selected", bool(selected))
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


# P0-5: Lightweight model + delegate for 650-row term table.
# No per-row QWidget creation (no setCellWidget for chips or action buttons).
# Category is painted; actions handled via clicked -> edit (bulk delete via toolbar).
class _TermMappingsModel(QAbstractTableModel):
    HEADERS = ["术语 / 纠错", "分类", "来源", "操作"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []  # term_text, category, origin, raw, source, target
        self._language = current_language()

    def set_language(self, language: str):
        language = str(language or "zh")
        if language == self._language:
            return False
        self._language = language
        self.headerDataChanged.emit(
            Qt.Orientation.Horizontal, 0, len(self.HEADERS) - 1
        )
        if self._rows:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._rows) - 1, self.columnCount() - 1),
                [Qt.ItemDataRole.DisplayRole],
            )
        return True

    def set_data(self, items: list[dict]):
        self.beginResetModel()
        self._rows = list(items) if items else []
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 4

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.HEADERS):
                return translate(self.HEADERS[section], self._language)
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return r.get("term_text", "")
            if col == 1:
                return translate(r.get("category", "其他"), self._language)
            if col == 2:
                return translate(r.get("origin", ""), self._language)
            if col == 3:
                return "Edit  Delete" if self._language == "en" else "编辑  删除"
            return ""
        if role == Qt.ItemDataRole.UserRole:
            return r.get("raw", {})
        if role == Qt.ItemDataRole.UserRole + 1:
            return (r.get("source"), r.get("target"))
        return None

    def data_for_row(self, row: int):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None


class _CategoryPillDelegate(QStyledItemDelegate):
    """Paint a compact category pill without creating a QWidget per row."""

    def paint(self, painter, option, index):
        painter.save()
        text = str(
            index.data(Qt.ItemDataRole.DisplayRole)
            or translate("其他", current_language())
        )
        bg = QColor("#e6f0df")
        fg = QColor("#4a7040")
        br = QColor("#d4e1cf")
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(GREEN_SUBTLE))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor("#f3f7ef"))
        painter.setFont(option.font)
        fm = painter.fontMetrics()
        pill_width = min(option.rect.width() - 12, max(46, fm.horizontalAdvance(text) + 20))
        pill_height = min(22, max(18, option.rect.height() - 8))
        r = QRect(
            option.rect.x() + (option.rect.width() - pill_width) // 2,
            option.rect.y() + (option.rect.height() - pill_height) // 2,
            pill_width,
            pill_height,
        )
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(bg)
        painter.setPen(QPen(br, 1))
        painter.drawRoundedRect(r, pill_height // 2, pill_height // 2)
        painter.setPen(fg)
        tw = fm.horizontalAdvance(text)
        tx = r.x() + max(0, (r.width() - tw) // 2)
        ty = r.y() + (r.height() + fm.ascent() - fm.descent()) // 2 - 1
        painter.drawText(tx, ty, text)
        painter.restore()

    def sizeHint(self, option, index):
        text = str(
            index.data(Qt.ItemDataRole.DisplayRole)
            or translate("其他", current_language())
        )
        return QSize(max(72, option.fontMetrics.horizontalAdvance(text) + 32), 34)


class TermLibraryDialog(QWidget):
    """术语库与学习记录（C 轮重排）。

    Hosted inside MainWindow ModalHost (no new native top-level window).
    Card chrome (title + X + backdrop + Esc) is provided by the host.
    Dialog card shows at final size immediately; only backdrop fades.
    """

    def __init__(
        self,
        owner: "MainWindow",
        container: QWidget | None = None,
        *,
        page_mode: bool = False,
    ):
        parent = container if container is not None else owner
        super().__init__(parent)
        self.setObjectName("termLibraryRoot")
        self.owner = owner
        self.legacy = owner.legacy
        self.page_mode = bool(page_mode)
        self._search_visible = False
        self._builtin_expanded = False
        # No window flags here — we are a content card inside the overlay host.
        # The host provides consistent title/X/backdrop/Esc behavior.

        def canonical(value):
            return self.legacy.canonicalize_runtime_game_name(str(value or ""))

        def game_identity(value):
            return self.legacy.runtime_game_identity(canonical(value))

        self._canonical = canonical
        self._game_identity = game_identity
        self.state = {"game": "", "mappings": [], "builtin_names": [], "loaded": []}
        # P0 perf: in-memory cache so switching between games (e.g. 原神 <-> 异环) is instant after first load.
        # 650 rows should switch in <200ms when cached. We still pay the first load cost once per game.
        self._mappings_cache: dict[str, list] = {}
        self._builtin_cache: dict[str, tuple] = {}
        self._builtin_entry_cache: dict[str, list[dict[str, str]]] = {}
        self._learning_store = GlossaryLearningStore()
        getattr(self.legacy, "migrate_user_verified_profile_terms", lambda: 0)()
        # P0 perf: build skeleton fast; do NOT load per-game mappings/builtins or select synchronously.
        # Heavy work (learned_mappings_for_game + builtin_for_game for 650-term sets) is deferred after show().
        games = term_library_game_names(self.legacy, self.game_box_text())
        profiles = getattr(self.legacy, "load_game_profiles", lambda: {})()
        self.profile_game_ids = {
            game_identity(name)
            for name in profiles
            if game_identity(name)
        }
        self.protected_game_ids = {
            game_identity(name)
            for name, profile in profiles.items()
            if game_identity(name) and (
                bool(profile.get("lexicons"))
                or bool(getattr(
                    self.legacy,
                    "builtin_reference_terms_for_game",
                    lambda _name: [],
                )(name))
            )
        }
        self._build(games)
        # Do not setCurrentRow(0) here — that triggers sync heavy refresh_current_game.
        # After show(), the owner will kick refresh on next tick. If no games, just enable editor focus later.
        if not self.game_list.count():
            # Still allow manual focus on editor for empty state; no heavy load yet.
            QTimer.singleShot(0, lambda: self.term_editor.setFocus() if hasattr(self, "term_editor") else None)

    # ------------------------------------------------------------ helpers

    def game_box_text(self) -> str:
        return self.owner.game_box.currentText()

    def builtin_for_game(self, game_name):
        saved = self.legacy.RUNTIME_GAME_NAME
        self.legacy.RUNTIME_GAME_NAME = game_name
        try:
            names, loaded = self.legacy.load_active_game_lexicon_names()
            profile_terms = getattr(
                self.legacy,
                "builtin_reference_terms_for_game",
                lambda _name: [],
            )(game_name)
            names = list(dict.fromkeys([*names, *profile_terms]))
            if profile_terms:
                loaded = [
                    *loaded,
                    ("profile", len(profile_terms), len(set(profile_terms))),
                ]
            return names, loaded
        finally:
            self.legacy.RUNTIME_GAME_NAME = saved

    def _reference_entries_for_game(self, game_name):
        if game_name in self._builtin_entry_cache:
            return self._builtin_entry_cache[game_name]
        names = set(self._builtin_cache.get(game_name, ([], []))[0])
        category_labels = {"skill": "技能", "spirit": "角色"}
        entries: dict[str, dict[str, str]] = {}
        saved = self.legacy.RUNTIME_GAME_NAME
        self.legacy.RUNTIME_GAME_NAME = game_name
        try:
            for path in getattr(self.legacy, "active_profile_lexicon_paths", lambda: [])():
                try:
                    payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
                except (OSError, ValueError, TypeError):
                    continue
                raw_category = str(payload.get("category") or "其他")
                category = category_labels.get(raw_category.casefold(), raw_category)
                source = str(payload.get("attribution") or Path(path).name)
                for item in payload.get("entries", []):
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "").strip()
                    if name and name in names:
                        entries.setdefault(name, {"name": name, "category": category, "source": source})
        finally:
            self.legacy.RUNTIME_GAME_NAME = saved
        for name in names:
            entries.setdefault(name, {"name": name, "category": "其他", "source": "内置资料"})
        result = list(entries.values())
        self._builtin_entry_cache[game_name] = result
        return result

    @staticmethod
    def parse_term(value):
        source = target = value.strip()
        for separator in ("→", "->", "=>", "\t"):
            if separator in value:
                source, target = (part.strip() for part in value.split(separator, 1))
                break
        return source, target

    def _type_labels(self):
        labels = {
            "game": "游戏", "event": "活动", "series": "系列",
            "creator": "创作者", "other": "其它内容",
        }
        return {key: translate(value, current_language()) for key, value in labels.items()}

    def _focus_new_game(self):
        self.game_input.setFocus()
        self.game_input.selectAll()

    def _toggle_game_search(self):
        visible = self.game_search.isHidden()
        self.game_search.setVisible(visible)
        if visible:
            self.game_search.setFocus()
            self.game_search.selectAll()

    # ------------------------------------------------------------ build

    def _build(self, games):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(8)

        # C1 Header：标题 + 计数 badge + 一句副文案 + [?] + 🔍
        heading = QHBoxLayout()
        heading_text = QVBoxLayout()
        heading_text.setSpacing(2)
        title_row = QHBoxLayout()
        title = QLabel("术语库")
        title.setObjectName("termLibraryTitle")
        title_row.addWidget(title)
        self.library_badge = QLabel()
        self.library_badge.setObjectName("termLibraryBadge")
        title_row.addWidget(self.library_badge)
        title_row.addStretch(1)
        heading_text.addLayout(title_row)
        intro = QLabel("让角色名、技能和游戏专名更容易识别正确。")
        intro.setObjectName("muted")
        heading_text.addWidget(intro)
        # P0: show skeleton immediately; heavy list population happens after show() via refresh_current_game / timers.
        heading.addLayout(heading_text, 1)
        self.help_button = AnimatedButton("?")
        self.help_button.setObjectName("flat")
        self.help_button.setFixedSize(30, 30)
        self.help_button.setToolTip(
            "已确认/学习映射会参与纠错；内置词库只提供弱候选，不会仅凭名字相似强制改字。"
        )
        self.help_button.clicked.connect(
            lambda: QMessageBox.information(
                self,
                "术语库说明",
                "已确认/学习映射会参与纠错；内置词库只提供弱候选，"
                "不会仅凭名字相似强制改字。\n\n"
                "专名 → 专名：拼写候选，只有读音和上下文支持时才修正；\n"
                "常见错词 → 正确词：保存明确纠错关系。",
            )
        )
        heading.addWidget(self.help_button)
        self.search_toggle = AnimatedButton("")
        self.search_toggle.setObjectName("flat")
        self.search_toggle.setIcon(_icon("fa5s.search"))
        self.search_toggle.setFixedSize(30, 30)
        self.search_toggle.setToolTip("搜索术语")
        self.search_toggle.clicked.connect(self._toggle_search)
        heading.addWidget(self.search_toggle)
        layout.addLayout(heading)

        # C2 顶部 toolbar：创建游戏 + 删除当前游戏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.content_type = FramelessPopupCombo()
        for label, value in (
            ("游戏", "game"),
            ("活动 / 嘉年华", "event"),
            ("系列 / IP", "series"),
            ("主播 / 创作者", "creator"),
            ("其它内容", "other"),
        ):
            self.content_type.addItem(label, value)
        self.content_type.setMaximumWidth(180)  # soft cap; allow CN text to breathe
        toolbar.addWidget(self.content_type)
        self.game_input = QLineEdit()
        self.game_input.setPlaceholderText("输入游戏 / 内容名称")
        self.game_input.returnPressed.connect(self.create_game)
        toolbar.addWidget(self.game_input, 1)
        self.add_game_button = AnimatedButton("")
        self.add_game_button.setObjectName("outline")
        self.add_game_button.setIcon(_icon("fa5s.plus", GREEN))
        self.add_game_button.setToolTip("创建该游戏 / 内容的术语库")
        self.add_game_button.clicked.connect(self.create_game)
        toolbar.addWidget(self.add_game_button)
        layout.addLayout(toolbar)
        # 术语搜索（默认折叠，🔍 展开）
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索术语、错词、正确写法或来源…")
        self.search.setClearButtonEnabled(True)
        self.search.hide()
        self.search.textChanged.connect(self.apply_filter)
        layout.addWidget(self.search)

        body = QHBoxLayout()
        body.setSpacing(12)

        # C3 左栏：左列相对固定，右侧自适应增长（P0 responsive）。用 min/max + Preferred 取代硬 setFixed* 以支持窗口自由缩放。
        # Restore classic two-pane visual with clear separation (sidebar list + main content card area).
        sidebar = QFrame()
        sidebar.setObjectName("termLibrarySidebar")
        sidebar.setMinimumWidth(210)
        sidebar.setMaximumWidth(260)
        sidebar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.library_sidebar = sidebar
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(10, 10, 10, 10)
        sidebar_layout.setSpacing(6)
        sidebar_head = QHBoxLayout()
        sidebar_head.setSpacing(4)
        games_title = QLabel("我的词库")
        games_title.setObjectName("termLibrarySectionTitle")
        sidebar_head.addWidget(games_title, 1)
        self.sidebar_new_button = AnimatedButton("新建")
        self.sidebar_new_button.setObjectName("flat")
        self.sidebar_new_button.setIcon(_icon("fa5s.plus", GREEN))
        self.sidebar_new_button.setToolTip("新建游戏 / 内容词库")
        self.sidebar_new_button.clicked.connect(self._focus_new_game)
        sidebar_head.addWidget(self.sidebar_new_button)
        self.sidebar_search_button = AnimatedButton("")
        self.sidebar_search_button.setObjectName("flat")
        self.sidebar_search_button.setIcon(_icon("fa5s.search", MUTED))
        self.sidebar_search_button.setFixedSize(28, 28)
        self.sidebar_search_button.setToolTip("搜索我的词库")
        self.sidebar_search_button.clicked.connect(self._toggle_game_search)
        sidebar_head.addWidget(self.sidebar_search_button)
        sidebar_layout.addLayout(sidebar_head)
        self.game_search = QLineEdit()
        self.game_search.setPlaceholderText("搜索游戏…")
        self.game_search.setClearButtonEnabled(True)
        self.game_search.hide()
        self.game_search.textChanged.connect(self._filter_games)
        sidebar_layout.addWidget(self.game_search)
        self.game_list = QListWidget()
        self.game_list.setObjectName("termGameList")
        self.game_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.game_list.currentItemChanged.connect(self.select_game)
        sidebar_layout.addWidget(self.game_list, 1)
        self.sidebar_sync = QLabel("官方词库已同步")
        self.sidebar_sync.setObjectName("termSidebarSync")
        self.sidebar_sync.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sidebar_layout.addWidget(self.sidebar_sync)
        body.addWidget(sidebar)

        # 右侧内容区：包一个视觉 Card 容器，恢复旧参考的清晰边界和层级。
        content = QFrame()
        content.setObjectName("termLibraryContent")
        self.library_content = content
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        content_header = QFrame()
        content_header.setObjectName("termLibraryContentHeader")
        content_header_layout = QVBoxLayout(content_header)
        content_header_layout.setContentsMargins(16, 11, 16, 11)
        content_header_layout.setSpacing(9)

        selected_row = QHBoxLayout()
        self.selected_title = QLabel("请选择游戏")
        self.selected_title.setObjectName("termGameTitle")
        selected_row.addWidget(self.selected_title, 1)
        self.selected_stats = QLabel()
        self.selected_stats.setObjectName("termLibraryBadge")
        self.selected_stats.setText(translate("尚未选择", current_language()))
        selected_row.addWidget(self.selected_stats)
        self.official_stats = QLabel("0 条参考")
        self.official_stats.setObjectName("statusBadgeMuted")
        selected_row.addWidget(self.official_stats)
        self.delete_game_button = AnimatedButton("")
        self.delete_game_button.setObjectName("flat")
        self.delete_game_button.setIcon(
            qta.icon("fa5s.trash-alt", color="#8a5a4c", color_disabled="#8a5a4c")
        )
        self.delete_game_button.setToolTip("删除当前游戏及其术语")
        self.delete_game_button.setEnabled(False)
        self.delete_game_button.setFixedSize(30, 30)
        self.delete_game_button.clicked.connect(self.delete_current_game)
        selected_row.addWidget(self.delete_game_button)
        content_header_layout.addLayout(selected_row)

        # C4 添加术语：右侧第一个输入
        quick_add_panel = QFrame()
        quick_add_panel.setObjectName("termQuickAdd")
        quick_add = QVBoxLayout(quick_add_panel)
        quick_add.setContentsMargins(10, 7, 8, 7)
        quick_add.setSpacing(5)
        quick_add_title = QLabel("添加术语")
        quick_add_title.setObjectName("termQuickAddTitle")
        quick_add.addWidget(quick_add_title)
        quick_add_row = QHBoxLayout()
        quick_add_row.setSpacing(7)
        self.term_editor = QLineEdit()
        self.term_editor.setPlaceholderText("专名，或 错词 → 正确词")
        self.term_editor.returnPressed.connect(self.add_single_term)
        quick_add_row.addWidget(self.term_editor, 1)
        self.term_category = FramelessPopupCombo()
        for category in ("角色", "Boss", "物品", "方块", "阵营", "地点", "模型", "人物", "事件", "其他"):
            self.term_category.addItem(category, category)
        self.term_category.setMaximumWidth(140)  # soft; CN labels must not truncate
        quick_add_row.addWidget(self.term_category)
        self.add_term_button = AnimatedButton("添加术语")
        self.add_term_button.setIcon(_icon("fa5s.plus"))
        self.add_term_button.clicked.connect(self.add_single_term)
        quick_add_row.addWidget(self.add_term_button)
        quick_add.addLayout(quick_add_row)
        content_header_layout.addWidget(quick_add_panel)
        content_layout.addWidget(content_header)

        content_body = QWidget()
        content_body.setObjectName("termLibraryBody")
        content_body_layout = QVBoxLayout(content_body)
        content_body_layout.setContentsMargins(16, 10, 16, 10)
        content_body_layout.setSpacing(8)

        term_tools = QHBoxLayout()
        self.term_tools_layout = term_tools
        term_tools.setSpacing(6)
        self.smart_build_button = AnimatedButton("智能建词")
        self.smart_build_button.setObjectName("outline")
        self.smart_build_button.setIcon(_icon("fa5s.magic", GREEN))
        self.smart_build_button.clicked.connect(self.open_smart_build)
        term_tools.addWidget(self.smart_build_button)
        self.import_terms = AnimatedButton("批量导入")
        self.import_terms.setIcon(_icon("fa5s.file-import"))
        self.import_terms.clicked.connect(self.show_import_dialog)
        term_tools.addWidget(self.import_terms)
        term_tools.addStretch(1)
        self.current_search_button = AnimatedButton("搜索当前词库")
        self.current_search_button.setObjectName("outline")
        self.current_search_button.setIcon(_icon("fa5s.search", MUTED))
        self.current_search_button.clicked.connect(self._toggle_search)
        term_tools.addWidget(self.current_search_button)
        content_body_layout.addLayout(term_tools)

        self.learning_panel = QFrame()
        self.learning_panel.setObjectName("termLearningSuggestions")
        self.learning_panel.setMinimumHeight(92)
        learning_layout = QVBoxLayout(self.learning_panel)
        learning_layout.setContentsMargins(10, 9, 10, 9)
        learning_layout.setSpacing(7)
        learning_head = QHBoxLayout()
        self.learning_title = QLabel("自动学习建议")
        self.learning_title.setObjectName("termLearnedTitle")
        learning_head.addWidget(self.learning_title, 1)
        self.learning_count = QLabel()
        self.learning_count.setObjectName("statusBadgeMuted")
        learning_head.addWidget(self.learning_count)
        learning_layout.addLayout(learning_head)
        self.learning_list = QListWidget()
        self.learning_list.setObjectName("termLearningList")
        self.learning_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.learning_list.setFixedHeight(40)
        learning_actions = QHBoxLayout()
        learning_actions.addWidget(self.learning_list, 1)
        self.learning_accept_project = AnimatedButton("加入项目词库")
        self.learning_accept_project.setObjectName("outline")
        self.learning_accept_project.setToolTip("批量接受所选建议并加入当前项目关联词库")
        self.learning_accept_project.clicked.connect(lambda: self._accept_learning_suggestions("project"))
        learning_actions.addWidget(self.learning_accept_project)
        self.learning_accept_profile = AnimatedButton("加入 Profile 词库")
        self.learning_accept_profile.setObjectName("outline")
        self.learning_accept_profile.setToolTip("批量接受所选建议并加入当前 Profile 使用的词库")
        self.learning_accept_profile.clicked.connect(lambda: self._accept_learning_suggestions("profile"))
        learning_actions.addWidget(self.learning_accept_profile)
        self.learning_ignore = AnimatedButton("忽略")
        self.learning_ignore.setObjectName("flat")
        self.learning_ignore.clicked.connect(self._ignore_learning_suggestions)
        learning_actions.addWidget(self.learning_ignore)
        learning_layout.addLayout(learning_actions)
        content_body_layout.addWidget(self.learning_panel)

        # 已确认术语 — P0-5: QTableView + model + delegate (no per-row QWidget for 650 rows)
        self.learned_title = QLabel("已确认术语")
        self.learned_title.setObjectName("termLearnedTitle")
        content_body_layout.addWidget(self.learned_title)
        self.listing = QTableView()
        self.listing.setObjectName("termMappingTable")
        self._term_model = _TermMappingsModel(self)
        self.listing.setModel(self._term_model)
        self.listing.setItemDelegateForColumn(1, _CategoryPillDelegate(self.listing))
        self.listing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.listing.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.listing.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.listing.setShowGrid(False)
        self.listing.verticalHeader().hide()
        # Double-click row to edit (no per-cell editors)
        self.listing.doubleClicked.connect(self._on_table_double_click)
        # Click on "操作" column (col 3) triggers edit (no per-row QWidgets).
        self.listing.clicked.connect(self._on_table_clicked)
        header = self.listing.horizontalHeader()
        # Term stretches; category fixed wide enough for full "其他/角色/Boss"
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(48)
        header.setFixedHeight(38)
        self.listing.setColumnWidth(1, 86)   # P0-5: >=72-88px guarantees full "其他/角色/Boss/物品/技能/阵营/地点"
        self.listing.setColumnWidth(3, 110)
        # Reasonable row height so it doesn't look collapsed (QTableView has no per-row setRowHeight on model rows easily; use vertical header default + stylesheet hint)
        self.listing.verticalHeader().setDefaultSectionSize(36)
        # Selection change still drives toolbar enablement
        try:
            self.listing.selectionModel().selectionChanged.connect(self.update_remove_action)
        except Exception:
            pass
        content_body_layout.addWidget(self.listing, 3)
        # 空态：不画大空白列表，换成居中的引导（含智能建词入口）
        self.listing_empty = QWidget()
        self.listing_empty.setObjectName("termMappingEmpty")
        empty_layout = QVBoxLayout(self.listing_empty)
        empty_layout.setContentsMargins(12, 24, 12, 24)
        empty_layout.setSpacing(6)
        empty_layout.addStretch(1)
        self.listing_empty_title = QLabel("让识别更懂你的游戏")
        self.listing_empty_title.setObjectName("termEmptyTitle")
        self.listing_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.listing_empty_title)
        self.listing_empty_label = QLabel("加入角色名、地点和专有词，可以减少同音词误识别。")
        self.listing_empty_label.setObjectName("termEmptyHint")
        self.listing_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.listing_empty_label.setWordWrap(True)
        empty_layout.addWidget(self.listing_empty_label)
        empty_actions = QHBoxLayout()
        empty_actions.addStretch(1)
        self.listing_empty_build = AnimatedButton("新建词库")
        self.listing_empty_build.setObjectName("outline")
        self.listing_empty_build.setIcon(_icon("fa5s.plus", GREEN))
        self.listing_empty_build.clicked.connect(self._focus_new_game)
        empty_actions.addWidget(self.listing_empty_build)
        self.listing_empty_import = AnimatedButton("导入词库")
        self.listing_empty_import.setObjectName("outline")
        self.listing_empty_import.setIcon(_icon("fa5s.file-import", GREEN))
        self.listing_empty_import.clicked.connect(self.show_import_dialog)
        empty_actions.addWidget(self.listing_empty_import)
        empty_actions.addStretch(1)
        empty_layout.addLayout(empty_actions)
        empty_layout.addStretch(1)
        self.listing_empty.hide()
        content_body_layout.addWidget(self.listing_empty, 3)

        # C6 内置参考：默认折叠
        self.builtin_toggle = AnimatedButton("内置参考")
        self.builtin_toggle.setObjectName("linkButton")
        self.builtin_toggle.setIcon(_icon("fa5s.chevron-right"))
        self.builtin_toggle.setToolTip("内置词库只提供弱候选，点击展开查看")
        self.builtin_toggle.clicked.connect(self._toggle_builtin)
        content_body_layout.addWidget(self.builtin_toggle)
        self.builtin_panel = QFrame()
        self.builtin_panel.setObjectName("termReferencePanel")
        self.builtin_panel.setMinimumHeight(220)
        builtin_panel_layout = QVBoxLayout(self.builtin_panel)
        builtin_panel_layout.setContentsMargins(10, 9, 10, 9)
        builtin_panel_layout.setSpacing(7)
        builtin_tools = QHBoxLayout()
        builtin_tools.setSpacing(6)
        self.builtin_search = QLineEdit()
        self.builtin_search.setPlaceholderText("搜索参考条目…")
        self.builtin_search.setClearButtonEnabled(True)
        self.builtin_search.textChanged.connect(self.refresh_builtin)
        builtin_tools.addWidget(self.builtin_search, 1)
        self.builtin_category = FramelessPopupCombo()
        self.builtin_category.addItem("全部分类", "")
        self.builtin_category.setMinimumWidth(110)
        self.builtin_category.currentIndexChanged.connect(self.refresh_builtin)
        builtin_tools.addWidget(self.builtin_category)
        self.builtin_select_category = AnimatedButton("全选当前分类")
        self.builtin_select_category.setObjectName("outline")
        self.builtin_select_category.clicked.connect(self._select_visible_references)
        builtin_tools.addWidget(self.builtin_select_category)
        self.builtin_add_selected = AnimatedButton("加入已确认术语")
        self.builtin_add_selected.setObjectName("outline")
        self.builtin_add_selected.setIcon(_icon("fa5s.plus", GREEN))
        self.builtin_add_selected.clicked.connect(self._add_selected_references)
        builtin_tools.addWidget(self.builtin_add_selected)
        builtin_panel_layout.addLayout(builtin_tools)
        self.builtin_policy = QLabel(
            "启用词库后，参考条目会按本批声音证据筛选为弱候选；不会直接机械替换字幕。"
        )
        self.builtin_policy.setObjectName("termReferencePolicy")
        self.builtin_policy.setWordWrap(True)
        builtin_panel_layout.addWidget(self.builtin_policy)
        self.builtin = QListWidget()
        self.builtin.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.builtin.setMinimumHeight(130)
        self.builtin.hide()
        builtin_panel_layout.addWidget(self.builtin, 1)
        self.builtin_panel.hide()
        content_body_layout.addWidget(self.builtin_panel, 2)
        content_layout.addWidget(content_body, 1)

        # C7 + D1：本批词库状态 + 底部动作行（删除术语与删除游戏分离）
        footer = QFrame()
        footer.setObjectName("termLibraryFooter")
        self.library_footer = footer
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(16, 9, 16, 10)
        footer_layout.setSpacing(7)
        batch_strip = QFrame()
        batch_strip.setObjectName("batchStrip")
        batch_bar = QHBoxLayout(batch_strip)
        batch_bar.setContentsMargins(10, 6, 10, 6)
        batch_bar.setSpacing(8)
        self.batch_status = QLabel()
        self.batch_status.setObjectName("muted")
        batch_bar.addWidget(self.batch_status, 1)
        self.batch_toggle = AnimatedButton("加入本批")
        self.batch_toggle.setObjectName("outline")
        self.batch_toggle.clicked.connect(self.toggle_current_game_in_batch)
        batch_bar.addWidget(self.batch_toggle)
        footer_layout.addWidget(batch_strip)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.remove_terms = AnimatedButton("删除所选术语")
        self.remove_terms.setObjectName("danger")
        self.remove_terms.setIcon(_icon("fa5s.trash-alt"))
        self.remove_terms.setEnabled(False)
        self.remove_terms.clicked.connect(self.remove_selected_terms)
        actions.addWidget(self.remove_terms)
        actions.addStretch(1)
        self.use_game = AnimatedButton("用于本批字幕")
        self.use_game.setObjectName("primary")
        self.use_game.setIcon(_icon("fa5s.check", SURFACE))
        self.use_game.setEnabled(False)
        self.use_game.clicked.connect(self.use_selected_game)
        actions.addWidget(self.use_game)
        if not self.page_mode:
            close = AnimatedButton("关闭")
            close.setObjectName("outline")
            close.clicked.connect(self._close_hosted)
            actions.addWidget(close)
        footer_layout.addLayout(actions)
        content_layout.addWidget(footer)
        body.addWidget(content, 1)
        layout.addLayout(body, 1)

        self.refresh_learning_suggestions()

        for game_name in games:
            self.add_game_item(game_name)
        self.library_badge.setText(
            f"{self.game_list.count()} games"
            if current_language() == "en"
            else f"{self.game_list.count()} 个游戏"
        )

    def _close_hosted(self):
        if self.page_mode:
            self.owner._return_to_settings()
            return
        # Hosted path: traverse all ancestors before using a local fallback.
        containing_dialog = None
        p = self.parentWidget()
        while p:
            request_close = getattr(p, "_request_close", None)
            if callable(request_close):
                try:
                    request_close()
                    return
                except Exception:
                    pass
            if containing_dialog is None and isinstance(p, QDialog):
                containing_dialog = p
            p = p.parentWidget()
        if containing_dialog is not None:
            containing_dialog.reject()
            return
        self.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # P0 Resize: do NOT force fixed width on sidebar; let it keep a comfortable min and let content grow.
        # The sidebar has a reasonable initial fixed in _build; here we only ensure minimums for usability.
        if hasattr(self, "library_sidebar"):
            try:
                self.library_sidebar.setMinimumWidth(210)
            except Exception:
                pass

    # ------------------------------------------------------------ 列表与刷新

    def add_game_item(self, game_name, select=False):
        game_name = self._canonical(game_name)
        identity = self._game_identity(game_name)
        if not game_name or not identity:
            return None
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            if self._game_identity(item.data(Qt.ItemDataRole.UserRole)) == identity:
                item.setText("")
                item.setToolTip(self._game_item_tooltip(game_name))
                row = self.game_list.itemWidget(item)
                if isinstance(row, TermGameListRow):
                    row.update_content(
                        game_name,
                        self._game_term_count(game_name),
                        self._game_type_label(game_name),
                        self._game_reference_count(game_name),
                    )
                if select:
                    self.game_list.setCurrentItem(item)
                return item
        item = QListWidgetItem("")
        item.setData(Qt.ItemDataRole.UserRole, game_name)
        item.setToolTip(self._game_item_tooltip(game_name))
        item.setSizeHint(QSize(0, 58))
        self.game_list.addItem(item)
        row = TermGameListRow(
            game_name,
            self._game_term_count(game_name),
            self._game_type_label(game_name),
            self._game_reference_count(game_name),
            parent=self.game_list,
        )
        row.clicked.connect(lambda target=item: self.game_list.setCurrentItem(target))
        self.game_list.setItemWidget(item, row)
        if select:
            self.game_list.setCurrentItem(item)
        return item

    def _game_term_count(self, game_name):
        mappings = (
            getattr(
                self.legacy,
                "user_confirmed_mappings_for_game",
                self.legacy.learned_mappings_for_game,
            )(game_name)
            if game_name
            else []
        )
        return len(mappings or [])

    def _game_reference_count(self, game_name):
        if not game_name:
            return 0
        if game_name not in self._builtin_cache:
            self._builtin_cache[game_name] = self.builtin_for_game(game_name)
        return len(self._builtin_cache[game_name][0])

    def _game_type_label(self, game_name):
        content_type = getattr(
            self.legacy, "learned_content_type", lambda _name: "game"
        )(game_name)
        return self._type_labels().get(content_type, translate("其它内容", current_language()))

    def _game_item_text(self, game_name):
        return str(game_name)

    def _game_item_tooltip(self, game_name):
        type_labels = self._type_labels()
        current_type = getattr(self.legacy, "learned_content_type", lambda _name: "game")(game_name)
        return (
            f"类型：{type_labels.get(current_type, '其它内容')}\n"
            f"已确认术语 {self._game_term_count(game_name)} 条\n"
            f"查看《{game_name}》的已学习术语与内置词库"
        )

    def _refresh_game_item_counts(self):
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            name = str(item.data(Qt.ItemDataRole.UserRole) or "")
            if not name:
                continue
            item.setText("")
            item.setToolTip(self._game_item_tooltip(name))
            row = self.game_list.itemWidget(item)
            if isinstance(row, TermGameListRow):
                row.update_content(
                    name,
                    self._game_term_count(name),
                    self._game_type_label(name),
                    self._game_reference_count(name),
                )

    def _filter_games(self, text=""):
        query = text.strip().casefold()
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            name = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
            item.setHidden(bool(query) and query not in name.casefold())

    @staticmethod
    def _mapping_origin(item: dict) -> str:
        explicit = str(item.get("origin") or "").strip()
        if explicit:
            return explicit
        verification = str(item.get("verification") or "")
        sources = " ".join(map(str, item.get("sources", ())))
        if verification == "web_official" or "official" in sources.casefold():
            return "官方"
        if verification.startswith("ai_"):
            return "AI 学习"
        if verification == "user_manual":
            return "手动"
        if item.get("confirmed"):
            return "用户确认"
        if verification or sources:
            return "AI 学习"
        return "手动"

    @staticmethod
    def _mapping_category(item: dict) -> str:
        from twobyteasr.ui_widgets import category_label

        return category_label(str(item.get("category") or "其他").strip())

    def refresh_learned(self):
        """P0-5: populate QTableView model only. No per-row QWidget creation.
        This keeps 650-row switches cheap (paint only)."""
        import time as _t
        _t_rows0 = _t.perf_counter()
        game_name = self.state["game"]
        # state["mappings"] already populated by refresh_current_game (cached or disk)
        self._term_model.set_language(current_language())
        query = self.search.text().strip().lower()
        items_for_model = []
        for item in (self.state.get("mappings") or []):
            source = str(item.get("from", ""))
            target = str(item.get("to", ""))
            reason = str(item.get("reason", ""))
            sources = " / ".join(map(str, item.get("sources", ())))
            category = self._mapping_category(item)
            origin = self._mapping_origin(item)
            searchable = f"{source} {target} {reason} {sources} {category} {origin}".lower()
            if query and query not in searchable:
                continue
            term_text = target if source == target else f"{source} → {target}"
            items_for_model.append({
                "term_text": term_text,
                "category": category,
                "origin": origin,
                "raw": dict(item),
                "source": source,
                "target": target,
            })
        # Set model data (this is "row creation" cost now — just list of dicts + reset)
        _t_model0 = _t.perf_counter()
        self._term_model.set_data(items_for_model)
        _t_model1 = _t.perf_counter()
        # Update title/count
        if current_language() == "en":
            learned = f"Confirmed terms · {len(self.state.get('mappings', []))} total"
            if query:
                learned += f" · showing {len(items_for_model)}"
        else:
            learned = (
                f"已确认术语 · 共 {len(self.state.get('mappings', []))} 条"
                + (f"，当前显示 {len(items_for_model)} 条" if query else "")
            )
        self.learned_title.setText(learned)
        has_rows = len(items_for_model) > 0
        self.listing.setVisible(has_rows)
        self.listing_empty.setVisible(not has_rows)
        _t_rows1 = _t.perf_counter()
        try:
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term rows model_set ~{int((_t_model1-_t_model0)*1000)}ms  total_refresh_learned ~{int((_t_rows1-_t_rows0)*1000)}ms  shown={len(items_for_model)}")
        except Exception:
            pass

    def refresh_learning_suggestions(self):
        pending = self._learning_store.pending()
        game_name = str(self.state.get("game", "") or "")
        if game_name:
            existing = {
                (str(item.get("from", "")), str(item.get("to", "")))
                for item in getattr(
                    self.legacy,
                    "user_confirmed_mappings_for_game",
                    self.legacy.learned_mappings_for_game,
                )(game_name)
                if isinstance(item, dict)
            }
            pending = [
                item for item in pending
                if (str(item.get("original_term", "")), str(item.get("corrected_term", ""))) not in existing
            ]
        self.learning_list.clear()
        for entry in pending:
            contexts = [str(item) for item in entry.get("contexts", []) if str(item).strip()]
            item = QListWidgetItem(
                f"{entry.get('original_term', '')}  →  {entry.get('corrected_term', '')}"
                f"    {int(entry.get('occurrence_count', 0))} 次"
            )
            item.setData(Qt.ItemDataRole.UserRole, str(entry.get("id", "")))
            item.setToolTip("\n".join(contexts[-3:]) or "来源：用户人工修改")
            self.learning_list.addItem(item)
        self.learning_count.setText(f"{len(pending)} 条待确认")
        self.learning_panel.setVisible(bool(pending))
        self.learned_title.setVisible(not pending)
        if pending:
            self.learning_list.selectAll()

    def _selected_learning_ids(self):
        selected = self.learning_list.selectedItems()
        return [str(item.data(Qt.ItemDataRole.UserRole) or "") for item in selected]

    def _learning_destination(self, mode):
        if mode == "project":
            project = getattr(getattr(self.owner, "studio_page", None), "project", None)
            if project and project.glossary_ids:
                return str(project.glossary_ids[0])
        if mode == "profile":
            profile = getattr(self.owner, "current_project_profile", None)
            glossaries = getattr(profile, "glossary_ids", None)
            if glossaries:
                return str(glossaries[0])
        return str(self.state.get("game", "") or self.game_box_text()).strip()

    def _accept_learning_suggestions(self, mode):
        candidate_ids = self._selected_learning_ids()
        destination = self._learning_destination(mode)
        if not candidate_ids:
            self._show_toast("请选择要接受的自动学习建议。")
            return
        if not destination:
            self._show_toast("请先选择词库，再接受建议。")
            return
        accepted = self._learning_store.accept(
            candidate_ids,
            destination,
            add_mapping=self.legacy.add_learned_mapping,
        )
        self._mappings_cache.pop(destination, None)
        self.refresh_learning_suggestions()
        if self._game_identity(destination) == self._game_identity(self.state.get("game", "")):
            self.refresh_current_game()
        self._show_toast(f"已将 {accepted} 条建议加入《{destination}》词库。")

    def _ignore_learning_suggestions(self):
        candidate_ids = self._selected_learning_ids()
        if not candidate_ids:
            self._show_toast("请选择要忽略的自动学习建议。")
            return
        ignored = self._learning_store.ignore(candidate_ids)
        self.refresh_learning_suggestions()
        self._show_toast(f"已忽略 {ignored} 条建议。")

    def refresh_builtin(self, *_args):
        query = self.builtin_search.text().strip().casefold()
        game_name = self.state.get("game", "")
        entries = self._reference_entries_for_game(game_name) if game_name else []
        categories = sorted({entry["category"] for entry in entries if entry.get("category")})
        current_category = str(self.builtin_category.currentData() or "")
        existing_categories = [
            str(self.builtin_category.itemData(index) or "")
            for index in range(self.builtin_category.count())
        ]
        desired_categories = ["", *categories]
        if existing_categories != desired_categories:
            self.builtin_category.blockSignals(True)
            self.builtin_category.clear()
            self.builtin_category.addItem("全部分类", "")
            for category in categories:
                self.builtin_category.addItem(category, category)
            category_index = self.builtin_category.findData(current_category)
            self.builtin_category.setCurrentIndex(max(0, category_index))
            self.builtin_category.blockSignals(False)
        category_filter = str(self.builtin_category.currentData() or "")
        self.builtin.clear()
        for entry in entries:
            name = entry["name"]
            category = entry["category"]
            if query and query not in f"{name} {category} {entry.get('source', '')}".casefold():
                continue
            if category_filter and category != category_filter:
                continue
            item = QListWidgetItem(f"{name}  ·  {category}")
            item.setData(Qt.ItemDataRole.UserRole, dict(entry))
            item.setToolTip(entry.get("source", ""))
            self.builtin.addItem(item)
        loaded = self.state["loaded"]
        if loaded:
            if current_language() == "en":
                summary = ", ".join(f"{label} {unique}" for label, _count, unique in loaded)
                suffix = (
                    f" · {len(self.state['builtin_names'])} total, {self.builtin.count()} shown"
                    if query else f" · {summary}"
                )
                self.builtin_toggle.setText(f"Built-in references{suffix}")
            else:
                loaded_labels = {"skill": "技能", "spirit": "精灵", "profile": "资料"}
                summary = "、".join(
                    f"{loaded_labels.get(str(label), label)} {unique} 个"
                    for label, _count, unique in loaded
                )
                suffix = (
                    f" · 共 {len(self.state['builtin_names'])} 个，当前显示 {self.builtin.count()} 个"
                    if query else f" · {summary}"
                )
                self.builtin_toggle.setText(f"内置参考{suffix}")
        else:
            self.builtin_toggle.setText(
                "This content has no built-in library" if current_language() == "en"
                else "当前游戏没有内置词库"
            )

    def refresh_current_game(self):
        import time as _t
        _t0 = _t.perf_counter()
        game_name = self.state["game"]
        type_labels = self._type_labels()
        selected_type = (
            getattr(self.legacy, "learned_content_type", lambda _name: "game")(game_name)
            if game_name
            else ""
        )
        self.selected_title.setText(
            f"{game_name}  ·  {type_labels.get(selected_type, translate('其它内容', current_language()))}"
            if game_name
            else translate("请选择游戏 / 内容", current_language())
        )
        # P0-5: MUST profile real timings for "点击 原神 → 650 条首次显示".
        # Segments (as requested): click handler, disk read, JSON parse (if any inside legacy), library lookup,
        # model reset (state), row creation (model list), style/polish (delegate paint), first paint.
        t_click = getattr(self, "_term_click_ts", None)
        if GUI_PROFILE_ENABLED and t_click:
            print(f"[perf] Term click→handler ~{int((_t.perf_counter()-t_click)*1000)}ms game={game_name!r}")
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term switch start game={game_name!r} cached={'yes' if game_name in self._mappings_cache else 'no'}")
        t0 = _t.perf_counter()
        if game_name:
            if game_name in self._mappings_cache:
                t_lookup0 = _t.perf_counter()
                self.state["mappings"] = self._mappings_cache[game_name]
                t_lookup1 = _t.perf_counter()
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term mappings cache hit {game_name!r} lookup~{int((t_lookup1-t_lookup0)*1000)}ms")
            else:
                t_disk0 = _t.perf_counter()
                raw = getattr(
                    self.legacy,
                    "user_confirmed_mappings_for_game",
                    self.legacy.learned_mappings_for_game,
                )(game_name)
                t_disk1 = _t.perf_counter()
                self.state["mappings"] = raw or []
                self._mappings_cache[game_name] = self.state["mappings"]
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term disk+parse {game_name!r} ~{int((t_disk1-t_disk0)*1000)}ms rows={len(self.state['mappings'])}")
                # "JSON parse" is inside legacy call for this baseline; we log disk+parse combined as requested.
            # model "reset" = state assignment above; now row creation (model) + paint below
            if game_name in self._builtin_cache:
                self.state["builtin_names"], self.state["loaded"] = self._builtin_cache[game_name]
            else:
                t_b0 = _t.perf_counter()
                self.state["builtin_names"], self.state["loaded"] = self.builtin_for_game(game_name)
                t_b1 = _t.perf_counter()
                self._builtin_cache[game_name] = (self.state["builtin_names"], self.state["loaded"])
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term builtin load {game_name!r} ~{int((t_b1-t_b0)*1000)}ms")
        else:
            self.state["builtin_names"], self.state["loaded"] = [], []
        t_state = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term state+lookup ~{int((t_state-t0)*1000)}ms")
        # Now the visible "row creation" step: populate model (no QWidget per row)
        t_row0 = _t.perf_counter()
        self.refresh_learned()
        self.refresh_learning_suggestions()
        self.refresh_builtin()
        t_row1 = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term row creation (model set) ~{int((t_row1-t_row0)*1000)}ms")
        self.selected_stats.setText(
            (
                f"{len(self.state['mappings'])} confirmed"
                if current_language() == "en"
                else f"{len(self.state['mappings'])} 条已确认"
            ) if game_name else translate("尚未选择", current_language())
        )
        self.official_stats.setText(
            (
                f"{len(self.state['builtin_names'])} references"
                if current_language() == "en"
                else f"{len(self.state['builtin_names'])} 条参考"
            )
            if game_name
            else translate("0 条参考", current_language())
        )
        # Schedule the viewport paint without entering a nested event loop from
        # a selection handler.
        try:
            vp = self.listing.viewport()
            if vp is not None:
                vp.update()
        except Exception:
            pass
        t_paint = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term viewport update scheduled ~{int((t_paint-t_row1)*1000)}ms")
        total = (t_paint - (t_click or t0)) * 1000 if (t_click or t0) else (t_paint - t0) * 1000
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term TOTAL click→update scheduled ~{int(total)}ms game={game_name!r} rows={len(self.state.get('mappings',[]))}")
        _dt = (_t.perf_counter() - _t0) * 1000
        try:
            # P0-5: always emit real measured timing for 650-row switch (disk vs cache)
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term refresh_current_game {game_name or ''} ~{int(_dt)}ms (mappings={len(self.state.get('mappings',[]))}, builtin={len(self.state.get('builtin_names',[]))})")
            if GUI_PROFILE_ENABLED and hasattr(self, "_term_click_ts") and self._term_click_ts:
                _total = (_t.perf_counter() - self._term_click_ts) * 1000
                print(f"[perf] Term click→first table ~{int(_total)}ms game={game_name!r}")
                self._term_click_ts = None
        except Exception:
            pass
        enabled = bool(game_name)
        for widget in (
            self.search,
            self.listing,
            self.builtin,
            self.builtin_search,
            self.builtin_category,
            self.builtin_select_category,
            self.builtin_add_selected,
            self.term_editor,
            self.term_category,
            self.add_term_button,
            self.smart_build_button,
            self.import_terms,
        ):
            widget.setEnabled(enabled)
        is_current = enabled and self._current_game_in_batch()
        self.use_game.setEnabled(enabled and not is_current)
        self.use_game.setText(
            ("✓ Used in this batch" if is_current else "Use in this batch")
            if current_language() == "en"
            else ("✓ 已用于本批字幕" if is_current else "用于本批字幕")
        )
        # 删除游戏只对非保护游戏可用（C7 与删除术语分离）
        protected = self._game_identity(game_name) in self.protected_game_ids
        self.delete_game_button.setEnabled(enabled and not protected)
        self.delete_game_button.setIcon(
            qta.icon("fa5s.trash-alt", color="#8a5a4c", color_disabled="#8a5a4c")
        )
        self.delete_game_button.setToolTip(
            translate(
                "内置/受保护游戏不可删除"
                if protected else "删除当前游戏及其术语",
                current_language(),
            )
        )
        self.library_badge.setText(
            f"{self.game_list.count()} games" if current_language() == "en"
            else f"{self.game_list.count()} 个游戏"
        )
        # 游戏搜索仅在列表较多时出现（C5 搜索降级）
        self.game_search.setVisible(self.game_list.count() > 8)
        self._refresh_game_item_counts()
        self._refresh_batch_bar()
        self.update_remove_action()

    def update_remove_action(self):
        selected = len(self.listing.selectionModel().selectedRows(0))
        self.remove_terms.setText(
            (f"Delete selected terms ({selected})" if selected else "Delete selected terms")
            if current_language() == "en"
            else (f"删除所选术语（{selected}）" if selected else "删除所选术语")
        )
        self.remove_terms.setEnabled(bool(selected))

    # ------------------------------------------------------------ 交互

    def select_game(self, current, _previous=None):
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            row = self.game_list.itemWidget(item)
            if isinstance(row, TermGameListRow):
                row.set_selected(item is current)
        game_name = str(current.data(Qt.ItemDataRole.UserRole)) if current else ""
        self.state["game"] = game_name
        self.search.clear()
        # P0 perf: switch header instantly (<100ms feel), defer the 650-row table build.
        type_labels = self._type_labels()
        selected_type = (
            getattr(self.legacy, "learned_content_type", lambda _name: "game")(game_name)
            if game_name else ""
        )
        self.selected_title.setText(
            f"{game_name}  ·  {type_labels.get(selected_type, translate('其它内容', current_language()))}"
            if game_name else translate("请选择游戏 / 内容", current_language())
        )
        # Use cached counts if available for instant badge
        mcount = len(self._mappings_cache.get(game_name, [])) if game_name else 0
        bcount = len(self._builtin_cache.get(game_name, ([],[]))[0]) if game_name else 0
        if game_name:
            self.selected_stats.setText(
                (
                    f"{mcount} confirmed"
                    if current_language() == "en"
                    else f"{mcount} 条已确认"
                )
                if mcount or bcount
                else translate("加载中…", current_language())
            )
        else:
            self.selected_stats.setText(translate("尚未选择", current_language()))
        # Defer the real table + builtin list population to next tick for instant switch feel.
        # P0-5: record click->handler time here (select_game is the click handler for sidebar).
        import time as _t
        self._term_click_ts = _t.perf_counter()
        try:
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term select_game handler enter game={game_name!r}")
        except Exception:
            pass
        QTimer.singleShot(0, self.refresh_current_game)

    def apply_filter(self, _text=""):
        self.refresh_learned()
        self.refresh_builtin()
        if self.state["game"]:
            self.selected_stats.setText(
                f"{len(self.state['mappings'])} confirmed"
                if current_language() == "en"
                else f"{len(self.state['mappings'])} 条已确认"
            )

    def _toggle_search(self):
        self._search_visible = not self._search_visible
        self.search.setVisible(self._search_visible)
        if self._search_visible:
            self.search.setFocus()
        else:
            self.search.clear()
            self.refresh_learned()

    def _toggle_builtin(self):
        self._builtin_expanded = not self._builtin_expanded
        self.builtin_panel.setVisible(self._builtin_expanded)
        self.builtin.setVisible(self._builtin_expanded)
        if self._builtin_expanded:
            self.listing.hide()
            self.listing_empty.hide()
        else:
            self.refresh_learned()
        self.builtin_toggle.setIcon(
            _icon("fa5s.chevron-down" if self._builtin_expanded else "fa5s.chevron-right")
        )

    def _select_visible_references(self):
        for index in range(self.builtin.count()):
            item = self.builtin.item(index)
            if item is not None and not item.isHidden():
                item.setSelected(True)

    def _add_selected_references(self):
        game_name = self.state.get("game", "")
        if not game_name:
            return
        added = 0
        for item in self.builtin.selectedItems():
            entry = item.data(Qt.ItemDataRole.UserRole)
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            if name and self.legacy.add_learned_mapping(
                game_name,
                name,
                name,
                category=str(entry.get("category") or "其他"),
                origin="用户确认",
            ):
                added += 1
        if added:
            self._mappings_cache.pop(game_name, None)
            self.refresh_current_game()
            self._refresh_game_item_counts()
            self._show_toast(f"已将 {added} 条参考加入已确认术语。")
        else:
            self._show_toast("所选参考已在已确认术语中。")

    def create_game(self):
        game_name = self._canonical(self.game_input.text())
        if not game_name:
            self.game_input.setFocus()
            return
        getattr(self.legacy, "ensure_learned_content", lambda *_args: True)(
            game_name, str(self.content_type.currentData() or "game")
        )
        self.add_game_item(game_name, select=True)
        self.game_input.clear()
        self.library_badge.setText(
            f"{self.game_list.count()} games"
            if current_language() == "en"
            else f"{self.game_list.count()} 个游戏"
        )
        self.owner.term_hint.setText(
            f"Created the {game_name} term library"
            if current_language() == "en"
            else f"已创建《{game_name}》术语库"
        )

    def delete_current_game(self):
        game_name = self.state["game"]
        if not game_name or self._game_identity(game_name) in self.protected_game_ids:
            return
        self._show_delete_game_confirm(game_name)

    def _show_delete_game_confirm(self, game_name: str):
        """Warm in-app confirm for deleting a game term set (no native black dialog)."""
        if hasattr(self, "_del_game_sheet") and self._del_game_sheet is not None:
            try:
                self._del_game_sheet.setParent(None)
            except Exception:
                pass
        dim = QFrame(self)
        dim.setObjectName("termDelDim")
        dim.setStyleSheet("background: rgba(47,44,38,90); border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termDelSheet")
        sheet.setStyleSheet(
            f"QFrame#termDelSheet {{ background:{IVORY}; border:1px solid {LINE}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        q = QLabel(f"要从术语库中删除《{game_name}》以及它的术语吗？\n内置词库文件不会被修改。")
        q.setWordWrap(True)
        q.setStyleSheet("font-weight:600;")
        lay.addWidget(q)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        do_del = QPushButton("删除")
        do_del.setStyleSheet(
            "QPushButton { background:#f6e9e5; color:#8a5a4c; border:1px solid #e3c9c2; border-radius:10px; padding:6px 14px; font-weight:700; }"
            "QPushButton:hover { background:#f3e0db; }"
        )
        row.addWidget(cancel)
        row.addWidget(do_del)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            sw, sh = 420, 140
            sheet.setGeometry((pr.width() - sw)//2, max(40, (pr.height() - sh)//2 - 10), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._del_game_sheet = None
            self._del_game_dim = None

        self._del_game_sheet = sheet
        self._del_game_dim = dim

        def _confirm():
            identity = self._game_identity(game_name)
            learned_deleted = getattr(
                self.legacy, "delete_learned_game", lambda _name: False
            )(game_name)
            getattr(self.legacy, "delete_runtime_game_history", lambda _name: False)(game_name)
            profile_hidden = False
            if identity in self.profile_game_ids:
                profile_hidden = getattr(
                    self.legacy, "hide_runtime_game_profile", lambda _name: False
                )(game_name)
            enabled_ids = [
                item for item in self.owner._enabled_glossary_ids()
                if item != identity
            ]
            self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
            self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled_ids
            self.owner._save_glossary_settings()
            if self._game_identity(self.game_box_text()) == self._game_identity(game_name):
                self.owner.game_box.setCurrentText("")
                self.owner.terms.setChecked(False)
            # remove from list if present
            for i in range(self.game_list.count()):
                it = self.game_list.item(i)
                if it and self._game_identity(it.data(Qt.ItemDataRole.UserRole) or it.text()) == self._game_identity(game_name):
                    self.game_list.takeItem(i)
                    break
            self.state["game"] = ""
            _cleanup()
            if self.game_list.count():
                self.game_list.setCurrentRow(0)
            else:
                self.refresh_current_game()
            self.owner.term_hint.setText(
                f"Deleted {game_name} and its terms"
                if current_language() == "en"
                else (
                    f"已删除《{game_name}》及其术语"
                    if learned_deleted or profile_hidden
                    else f"《{game_name}》没有可删除的用户术语"
                )
            )

        def _cancel():
            _cleanup()

        do_del.clicked.connect(_confirm)
        cancel.clicked.connect(_cancel)
        sheet.installEventFilter(self)
        self._del_game_cleanup = _cleanup

    def add_single_term(self):
        game_name = self.state["game"]
        value = self.term_editor.text().strip()
        if not game_name or not value:
            return
        source, target = self.parse_term(value)
        category = str(self.term_category.currentData() or "其他")
        if self.legacy.add_learned_mapping(
            game_name,
            source,
            target,
            category=category,
            origin="手动",
        ):
            self.term_editor.clear()
            self.refresh_current_game()
            self.owner.term_hint.setText(
                f"Added term: {target} ({game_name})"
                if current_language() == "en"
                else f"已添加术语：{target}（《{game_name}》）"
            )
        else:
            # Replace native info with a small warm in-app toast sheet.
            self._show_toast(f"添加术语失败：该术语已存在或内容为空。")

    def _show_toast(self, text: str, ms: int = 1600):
        """Tiny warm toast over current view (no native dialog)."""
        try:
            t = QLabel(text, self)
            t.setObjectName("termToast")
            t.setStyleSheet(f"background:{IVORY}; color:#292a27; border:1px solid {LINE}; border-radius:10px; padding:8px 12px;")
            t.setWordWrap(True)
            t.adjustSize()
            pr = self.rect()
            tw, th = t.sizeHint().width(), t.sizeHint().height()
            t.setGeometry((pr.width() - tw)//2, pr.height() - th - 16, tw, th)
            t.show()
            t.raise_()
            QTimer.singleShot(ms, lambda: (t.hide(), t.deleteLater()))
        except Exception:
            pass

    # ------------------------- P0: Warm in-app Edit / Delete (no native black dialogs) -------------------------

    def _show_edit_sheet(self, mapping: dict):
        """Show a warm styled edit sheet inside the term library card (hosted or standalone).
        Replaces QInputDialog to avoid black system dialogs.
        """
        game_name = self.state["game"]
        if not game_name:
            return
        source = str(mapping.get("from") or "")
        target = str(mapping.get("to") or "")
        current = target if source == target else f"{source} → {target}"

        # Local dim layer + card (child of this content so no new HWND).
        if hasattr(self, "_edit_sheet") and self._edit_sheet is not None:
            try:
                self._edit_sheet.setParent(None)
            except Exception:
                pass

        dim = QFrame(self)
        dim.setObjectName("termEditDim")
        dim.setStyleSheet("background: rgba(47,44,38,90); border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termEditSheet")
        sheet.setStyleSheet(
            f"QFrame#termEditSheet {{ background:{IVORY}; border:1px solid {LINE}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = QLabel("编辑术语")
        title.setStyleSheet("font-weight:700; font-size:14px; color:#292a27;")
        lay.addWidget(title)

        form = QFormLayout()
        form.setContentsMargins(0, 4, 0, 4)
        form.setSpacing(6)

        term_edit = QLineEdit(current)
        term_edit.setPlaceholderText("专名，或 错词 → 正确词")
        form.addRow("术语 / 错词 → 正确词", term_edit)

        cat = QComboBox()
        for c in ("角色", "Boss", "物品", "方块", "阵营", "地点", "人物", "模型", "技能", "事件", "其他"):
            cat.addItem(c, c)
        cur_cat = self._mapping_category(mapping) or "其他"
        idx = cat.findData(cur_cat)
        if idx >= 0:
            cat.setCurrentIndex(idx)
        form.addRow("分类", cat)
        lay.addLayout(form)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        save = QPushButton("保存")
        save.setObjectName("workshopAction")
        row.addWidget(cancel)
        row.addWidget(save)
        lay.addLayout(row)

        def _place():
            # center sheet over current view
            pr = self.rect()
            sw, sh = 420, 180
            sheet.setGeometry((pr.width() - sw)//2, max(40, (pr.height() - sh)//2 - 20), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()
        term_edit.setFocus()
        term_edit.selectAll()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._edit_sheet = None
            self._edit_dim = None

        self._edit_sheet = sheet
        self._edit_dim = dim

        def _save():
            val = term_edit.text().strip()
            if not val:
                _cleanup()
                return
            new_source, new_target = self.parse_term(val)
            if (new_source, new_target) == (source, target) and (cat.currentData() or "其他") == self._mapping_category(mapping):
                _cleanup()
                return
            ok = self.legacy.add_learned_mapping(
                game_name, new_source, new_target,
                category=str(cat.currentData() or "其他"),
                origin=self._mapping_origin(mapping),
            )
            if not ok:
                # keep simple; surface via owner hint
                self.owner.term_hint.setText("修改后的术语已存在或内容为空")
                _cleanup()
                return
            self.legacy.delete_learned_mappings(game_name, [(source, target)])
            _cleanup()
            self.refresh_current_game()

        def _cancel():
            _cleanup()

        save.clicked.connect(_save)
        cancel.clicked.connect(_cancel)
        # allow Esc on sheet
        sheet.installEventFilter(self)

        # keep refs so we can close on resize etc.
        self._edit_cleanup = _cleanup

    def _show_delete_confirm(self, key):
        """Small warm delete confirm, replacing QMessageBox.question."""
        game_name = self.state["game"]
        if not game_name:
            return
        source, target = key
        label = target if source == target else f"{source} → {target}"

        if hasattr(self, "_del_sheet") and self._del_sheet is not None:
            try:
                self._del_sheet.setParent(None)
            except Exception:
                pass

        dim = QFrame(self)
        dim.setObjectName("termDelDim")
        dim.setStyleSheet("background: rgba(47,44,38,90); border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termDelSheet")
        sheet.setStyleSheet(
            f"QFrame#termDelSheet {{ background:{IVORY}; border:1px solid {LINE}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        q = QLabel(f"确定删除「{label}」吗？")
        q.setWordWrap(True)
        q.setStyleSheet("font-weight:600;")
        lay.addWidget(q)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        do_del = QPushButton("删除")
        # low-saturation danger
        do_del.setStyleSheet(
            "QPushButton { background:#f6e9e5; color:#8a5a4c; border:1px solid #e3c9c2; border-radius:10px; padding:6px 14px; font-weight:700; }"
            "QPushButton:hover { background:#f3e0db; }"
        )
        row.addWidget(cancel)
        row.addWidget(do_del)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            sw, sh = 360, 120
            sheet.setGeometry((pr.width() - sw)//2, max(40, (pr.height() - sh)//2 - 10), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._del_sheet = None
            self._del_dim = None

        self._del_sheet = sheet
        self._del_dim = dim

        def _confirm():
            self.legacy.delete_learned_mappings(game_name, [key])
            _cleanup()
            self.refresh_current_game()

        def _cancel():
            _cleanup()

        do_del.clicked.connect(_confirm)
        cancel.clicked.connect(_cancel)
        sheet.installEventFilter(self)
        self._del_cleanup = _cleanup

    def edit_mapping(self, mapping: dict):
        self._show_edit_sheet(mapping)

    def delete_mapping(self, key):
        self._show_delete_confirm(key)

    def remove_selected_terms(self):
        """P0-5: use model data, not QTableWidget .item()."""
        game_name = self.state["game"]
        if not game_name:
            return
        keys = []
        for idx in self.listing.selectionModel().selectedRows(0):
            rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
            if rd:
                st = (rd.get("source"), rd.get("target"))
                if st[0] and st[1]:
                    keys.append(st)
        if keys and self.legacy.delete_learned_mappings(game_name, keys):
            self.refresh_current_game()

    # P0-5: action handlers for the table (no per-row QWidgets)
    def _on_table_double_click(self, idx: QModelIndex):
        if not idx.isValid():
            return
        rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
        if rd and rd.get("raw"):
            self.edit_mapping(rd["raw"])

    def _on_table_clicked(self, idx: QModelIndex):
        if not idx.isValid():
            return
        # Only react on the 操作 column (col 3) for quick edit
        if idx.column() == 3:
            rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
            if rd and rd.get("raw"):
                self.edit_mapping(rd["raw"])

    def show_import_dialog(self):
        """P0: Warm hosted import sheet inside TermLibrary content (no native SpringDialog)."""
        game_name = self.state["game"]
        if not game_name:
            return

        # Avoid stacking multiple import sheets
        if hasattr(self, "_import_sheet") and self._import_sheet is not None:
            try:
                self._import_sheet.setParent(None)
            except Exception:
                pass

        dim = QFrame(self)
        dim.setObjectName("termImportDim")
        dim.setStyleSheet("background: rgba(47,44,38,90); border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termImportSheet")
        sheet.setStyleSheet(
            f"QFrame#termImportSheet {{ background:{IVORY}; border:1px solid {LINE}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = QLabel(f"批量导入术语｜{game_name}")
        title.setStyleSheet("font-weight:700; font-size:14px; color:#292a27;")
        lay.addWidget(title)

        hint = QLabel("每行一条。只写“角色名”表示确认正确写法；也可写“常见错词 → 正确词”。")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        lay.addWidget(hint)

        editor = QPlainTextEdit()
        editor.setPlaceholderText("芙宁娜\n水神 → 芙宁娜\n星见雅")
        lay.addWidget(editor, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        do_imp = QPushButton("导入")
        do_imp.setObjectName("workshopAction")
        row.addWidget(cancel)
        row.addWidget(do_imp)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            sw = min(560, max(420, pr.width() - 80))
            sh = min(420, max(260, pr.height() - 120))
            sheet.setGeometry((pr.width() - sw)//2, max(24, (pr.height() - sh)//2 - 10), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()
        editor.setFocus()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._import_sheet = None
            self._import_dim = None

        self._import_sheet = sheet
        self._import_dim = dim

        def _save():
            added = 0
            for raw in editor.toPlainText().splitlines():
                value = str(raw or "").strip()
                if not value or value.startswith("#"):
                    continue
                source, target = self.parse_term(value)
                if self.legacy.add_learned_mapping(
                    game_name, source, target, category="其他", origin="批量导入"
                ):
                    added += 1
            _cleanup()
            self.refresh_current_game()
            self.owner.term_hint.setText(
                f"Imported {added} terms into {game_name}"
                if current_language() == "en"
                else f"已批量导入 {added} 条术语到《{game_name}》"
            )

        def _cancel():
            _cleanup()

        do_imp.clicked.connect(_save)
        cancel.clicked.connect(_cancel)
        sheet.installEventFilter(self)
        self._import_cleanup = _cleanup

    def use_selected_game(self):
        game_name = self.state["game"]
        if not game_name:
            return
        self.owner.game_box.setCurrentText(game_name)
        self.owner.terms.setChecked(True)
        self.legacy.save_runtime_game_history(game_name)
        identity = self._game_identity(game_name)
        enabled = list(self.owner._enabled_glossary_ids())
        if identity and identity not in enabled:
            enabled.append(identity)
        self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
        self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled
        self.owner._save_glossary_settings()
        self.owner.term_hint.setText(
            f"This batch will use the {game_name} term library"
            if current_language() == "en"
            else f"本批字幕将使用《{game_name}》术语库"
        )
        self.refresh_current_game()

    def _current_game_in_batch(self) -> bool:
        game_name = self.state["game"]
        if not game_name:
            return False
        identity = self._game_identity(game_name)
        return bool(identity) and identity in self.owner._enabled_glossary_ids()

    def _refresh_batch_bar(self):
        enabled_ids = self.owner._enabled_glossary_ids()
        in_batch = self._current_game_in_batch()
        if in_batch:
            self.batch_status.setText(
                translate("当前词库已用于本批", current_language())
            )
            self.batch_toggle.setText(
                translate("从本批移除", current_language())
            )
        else:
            self.batch_status.setText(
                f"{len(enabled_ids)} term libraries enabled for this batch"
                if current_language() == "en"
                else f"本批已启用 {len(enabled_ids)} 个词库"
            )
            self.batch_toggle.setText(translate("加入本批", current_language()))
        self.batch_toggle.setEnabled(bool(self.state["game"]))

    def toggle_current_game_in_batch(self):
        game_name = self.state["game"]
        if not game_name:
            return
        identity = self._game_identity(game_name)
        if not identity:
            return
        enabled = list(self.owner._enabled_glossary_ids())
        if identity in enabled:
            enabled = [item for item in enabled if item != identity]
            self.owner.term_hint.setText(
                f"Removed {game_name} from this batch"
                if current_language() == "en"
                else f"已从本批移除《{game_name}》"
            )
        else:
            enabled.append(identity)
            self.owner.term_hint.setText(
                f"Added {game_name} to this batch"
                if current_language() == "en"
                else f"已将《{game_name}》加入本批"
            )
        self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
        self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled
        self.owner._save_glossary_settings()
        self._refresh_batch_bar()

    def open_smart_build(self):
        game_name = self.state["game"]
        if not game_name:
            return
        # P0: host inside ModalHost (no new native window). Content at final size; backdrop fade only.
        content = SmartGlossaryDialog(self.owner, game_name, self.owner._modal_host.body if hasattr(self.owner, "_modal_host") else self)
        mw = self.owner
        if hasattr(mw, "_modal_host"):
            def _after():
                self.refresh_current_game()
            mw._modal_host.show_content(
                content,
                title=f"智能建词｜{game_name}",
                size=(980, 720),
                min_size=(760, 560),
                on_closed=_after,
            )
        else:
            # Fallback path (tests/capture): wrap
            from twobyteasr.ui import SpringDialog
            host = SpringDialog(self)
            host.setWindowTitle(f"智能建词｜{game_name}")
            lay = QVBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(content, 1)
            host.resize(980, 720)
            host.show()
            QTimer.singleShot(0, self.refresh_current_game)


TERM_LIBRARY_PAGE_QSS = NAVIGATION_QSS + f"""
QWidget#termLibraryPage {{
    background: transparent;
}}
QFrame#recognitionRoleCard[density="compact"] QLabel#recognitionModelName {{ font-size: 27px; }}
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionModelName {{ font-size: 34px; }}
QFrame#termWorkspaceSidebar {{
    background: #f4f1ea;
    border: 1px solid #ded7ca;
    border-radius: 12px;
}}
QLabel#termWorkspaceLabel {{
    color: {MUTED};
    font-weight: 600;
}}
QLabel#termSyncStatus {{
    color: {GREEN};
    font-size: 12px;
}}
"""


class TermLibraryPage(QWidget):
    """Resident workbench shell around the existing high-performance library."""

    recognition_requested = Signal()
    workshop_requested = Signal()
    history_requested = Signal()

    def __init__(self, owner: "MainWindow", parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.setObjectName("termLibraryPage")
        self.setStyleSheet(TERM_LIBRARY_PAGE_QSS)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        sidebar = QFrame()
        sidebar.setObjectName("termWorkspaceSidebar")
        sidebar.setMinimumWidth(180)
        sidebar.setMaximumWidth(260)
        sidebar.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Expanding,
        )
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 12, 12, 12)
        side.setSpacing(6)
        heading = QLabel("工作台")
        heading.setObjectName("termWorkspaceLabel")
        side.addWidget(heading)
        self.workspace_navigation = WorkspaceNavigation("terms")
        self.workspace_navigation.recognition_requested.connect(self.recognition_requested)
        self.workspace_navigation.workshop_requested.connect(self.workshop_requested)
        self.workspace_navigation.history_requested.connect(self.history_requested)
        side.addWidget(self.workspace_navigation)
        side.addStretch(1)
        sync_status = QLabel("●  官方词库已同步")
        sync_status.setObjectName("termSyncStatus")
        side.addWidget(sync_status)
        outer.addWidget(sidebar)

        self._content_layout = outer
        self.library = None
        self._placeholder = QFrame()
        self._placeholder.setObjectName("termLibraryContent")
        placeholder_layout = QVBoxLayout(self._placeholder)
        placeholder_layout.setContentsMargins(24, 24, 24, 24)
        placeholder_layout.addStretch(1)
        loading = QLabel("正在载入术语库…")
        loading.setObjectName("muted")
        loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(loading)
        placeholder_layout.addStretch(1)
        outer.addWidget(self._placeholder, 1)

    def _ensure_library(self):
        if self.library is not None:
            return self.library
        self.library = TermLibraryDialog(self.owner, self, page_mode=True)
        self.owner._term_library_dialog = self.library
        self._content_layout.replaceWidget(self._placeholder, self.library)
        self._placeholder.hide()
        self.library.show()
        language = getattr(self.owner, "_ui_language", current_language())
        apply_ui_language(self, language)
        self.setProperty("_2b_language_applied", language)
        return self.library

    def prepare_for_show(self):
        self.workspace_navigation.set_active("terms")
        library = self._ensure_library()
        current = library.game_list.currentItem()
        target = library._canonical(library.game_box_text())
        if target:
            target_identity = library._game_identity(target)
            matching = None
            for index in range(library.game_list.count()):
                item = library.game_list.item(index)
                if library._game_identity(
                    item.data(Qt.ItemDataRole.UserRole)
                ) == target_identity:
                    matching = item
                    break
            if matching is None:
                matching = library.add_game_item(target)
            if current is None and matching is not None:
                library.game_list.setCurrentItem(matching)
                return
        if current is None and library.game_list.count():
            library.game_list.setCurrentRow(0)
            return
        QTimer.singleShot(0, library.refresh_current_game)


class SmartGlossaryWorker(QThread):
    """智能建词提取：Builtin / 粘贴文本 / Wiki（可选联网）+ AI 增强（可选）。"""

    completed = Signal(str, object, object)   # game, candidates, ai_error
    failed = Signal(str, str)

    def __init__(self, legacy, game_name: str, mode: str, text: str, ai_endpoint, parent=None):
        super().__init__(parent)
        self.legacy = legacy
        self.game_name = str(game_name)
        self.mode = str(mode)          # builtin / pasted / wiki
        self.text = str(text)
        self.ai_endpoint = dict(ai_endpoint) if ai_endpoint else None

    def run(self):
        from twobyteasr.smart_glossary import (
            AiEnhancementError,
            BuiltinGlossarySource,
            PastedTextSource,
            StructuredWikiSource,
            ai_enhance,
            build_candidates,
            parse_ai_glossary_tsv,
        )

        try:
            root = Path(__file__).resolve().parents[1]
            collected = []
            if self.mode == "builtin":
                payload = {}
                try:
                    payload = json.loads(
                        (root / "game_profiles.json").read_text(encoding="utf-8-sig")
                    )
                except (OSError, ValueError, TypeError):
                    pass
                collected = BuiltinGlossarySource(payload, root).collect(self.game_name)
            elif self.mode == "pasted":
                collected = PastedTextSource().collect(self.game_name, self.text)
            elif self.mode == "ai_tsv":
                collected = parse_ai_glossary_tsv(self.text)
            elif self.mode == "wiki":
                from twobyteasr.smart_glossary import fetch_web_text

                html_text = self.text
                if html_text.strip().lower().startswith("http"):
                    html_text = fetch_web_text(html_text.strip())
                collected = StructuredWikiSource().collect(self.game_name, html_text)
            candidates = build_candidates(collected)
            ai_error = None
            if self.mode == "ai_tsv":
                ai_error = None
            elif self.ai_endpoint:
                candidates, ai_error = ai_enhance(self.ai_endpoint, candidates)
            elif not self.ai_endpoint:
                ai_error = AiEnhancementError("missing_key", "未配置 API 密钥")
            self.completed.emit(self.game_name, candidates, ai_error)
        except Exception as exc:  # noqa: BLE001 - thread must report a useful UI error
            self.failed.emit(self.game_name, " ".join(str(exc).split())[:240])


class SmartGlossaryDialog(QWidget):
    """智能建词（D 轮）：来源选择 → 候选提取 → 勾选审核 → 添加到词库。

    Hosted inside MainWindow ModalHost (no new native top-level window).
    Card shows at final size immediately; only backdrop fades.
    Retrieval first, AI optional.
    """

    def __init__(self, owner: "MainWindow", game_name: str, container: QWidget | None = None):
        parent = container if container is not None else owner
        super().__init__(parent)
        self.owner = owner
        self.legacy = owner.legacy
        self.game_name = str(game_name)
        self._candidates = []
        self._worker = None
        # Content only — host provides title/X/backdrop/Esc.
        self._build()
        apply_ui_language(self, current_language())

    # ------------------------------------------------------------ build

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        heading = QHBoxLayout()
        heading_text = QVBoxLayout()
        heading_text.setSpacing(2)
        breadcrumb = QLabel(
            f"{self.game_name} · {translate('独立词库', current_language())}"
        )
        breadcrumb.setObjectName("smartBreadcrumb")
        heading_text.addWidget(breadcrumb)
        title = QLabel("智能建词")
        title.setObjectName("smartDialogTitle")
        heading_text.addWidget(title)
        subtitle = QLabel("优先使用本地或公开资料；AI 只作为可选增强。")
        subtitle.setObjectName("pageSubtitle")
        heading_text.addWidget(subtitle)
        heading.addLayout(heading_text)
        heading.addStretch(1)
        self.progress_badge = QLabel()
        self.progress_badge.setObjectName("termLibraryBadge")
        self.progress_badge.hide()
        heading.addWidget(self.progress_badge)
        layout.addLayout(heading)

        stepper_frame = QFrame()
        stepper_frame.setObjectName("smartStepper")
        stepper = QHBoxLayout(stepper_frame)
        stepper.setContentsMargins(12, 8, 12, 8)
        stepper.setSpacing(6)
        self._step_labels = []
        self._step_dots = []
        for index, caption in enumerate(("1 选择来源", "2 提取预览", "3 确认添加")):
            if index:
                line = QFrame()
                line.setObjectName("smartStepLine")
                line.setFixedHeight(2)
                line.setFixedWidth(24)
                stepper.addWidget(line, 0, Qt.AlignmentFlag.AlignVCenter)
            group = QHBoxLayout()
            group.setContentsMargins(0, 0, 0, 0)
            group.setSpacing(6)
            dot = QFrame()
            dot.setObjectName("smartStepDot")
            dot.setFixedSize(18, 18)
            dot.setProperty("active", index == 0)
            label = QLabel(caption)
            label.setObjectName("smartStep")
            label.setProperty("active", index == 0)
            group.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
            group.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
            stepper.addLayout(group)
            self._step_dots.append(dot)
            self._step_labels.append(label)
        stepper.addStretch(1)
        layout.addWidget(stepper_frame)

        # 来源选择（审核态整体隐藏，避免与候选列表争高度）
        self.source_section = QWidget()
        self.source_section.setMinimumHeight(440)
        source_layout = QVBoxLayout(self.source_section)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.setSpacing(8)
        # 三个来源卡同一行、同一高度（批准图 #7）
        source_cards = QHBoxLayout()
        source_cards.setSpacing(10)
        self.source_group = QButtonGroup(self)
        self.source_group.setExclusive(True)
        self._source_cards: dict[str, QFrame] = {}
        self._source_subtitles: dict[str, QLabel] = {}

        def make_source_card(key: str, title: str, subtitle: str, badge: str = ""):
            card = QFrame()
            card.setObjectName("smartSourceCard")
            card.setProperty("selected", False)
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setMinimumHeight(116)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(4)
            title_row = QHBoxLayout()
            title_label = QLabel(title)
            title_label.setObjectName("smartSourceTitle")
            title_row.addWidget(title_label)
            if badge:
                badge_label = QLabel(badge)
                badge_label.setObjectName("smartSourceBadge")
                title_row.addWidget(badge_label)
            title_row.addStretch(1)
            card_layout.addLayout(title_row)
            subtitle_label = QLabel(subtitle)
            subtitle_label.setObjectName("muted")
            subtitle_label.setWordWrap(True)
            card_layout.addWidget(subtitle_label)
            self._source_subtitles[key] = subtitle_label
            card_layout.addStretch(1)
            card.mousePressEvent = (
                lambda event, key=key: self._select_source_card(key)
                if event.button() == Qt.MouseButton.LeftButton
                else None
            )
            card.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            card.keyPressEvent = (
                lambda event, key=key: self._select_source_card(key)
                if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Space)
                else QFrame.keyPressEvent(card, event)
            )
            self._source_cards[key] = card
            return card

        source_cards.addWidget(
            make_source_card("builtin", "2ByteASR 内置参考", "本地已有只读参考，最快", "推荐"), 1
        )
        source_cards.addWidget(
            make_source_card("wiki", "Wiki / 网页", "输入 URL 或粘贴网页内容"), 1
        )
        source_cards.addWidget(
            make_source_card("pasted", "粘贴资料", "直接粘贴角色/技能文本"), 1
        )
        source_layout.addLayout(source_cards)
        # Registry strip（官方 source 选中时显示匹配状态）
        self.registry_strip = QFrame()
        self.registry_strip.setObjectName("registryStrip")
        registry_layout = QHBoxLayout(self.registry_strip)
        registry_layout.setContentsMargins(10, 6, 10, 6)
        self.registry_label = QLabel()
        self.registry_label.setObjectName("muted")
        registry_layout.addWidget(self.registry_label, 1)
        self.registry_refresh = AnimatedButton("刷新状态")
        self.registry_refresh.setObjectName("flat")
        self.registry_refresh.clicked.connect(self._refresh_builtin_hint)
        registry_layout.addWidget(self.registry_refresh)
        source_layout.addWidget(self.registry_strip)
        self.registry_strip.hide()
        self.builtin_hint = QLabel()
        self.builtin_hint.setObjectName("muted")
        self.builtin_hint.setWordWrap(True)
        source_layout.addWidget(self.builtin_hint)
        self.pasted_editor = QPlainTextEdit()
        self.pasted_editor.setPlaceholderText(
            "粘贴角色名 / 技能名 / 物品名等，每行一个；\n"
            "支持「角色：A、B」分节，或「名称（类别）」。"
        )
        self.pasted_editor.hide()
        self.pasted_editor.setMaximumHeight(150)
        source_layout.addWidget(self.pasted_editor)
        wiki_row = QHBoxLayout()
        self.wiki_url = QLineEdit()
        self.wiki_url.setPlaceholderText("输入 Wiki / 网页 URL（如 wiki.biligame.com/…）")
        self.wiki_url.setClearButtonEnabled(True)
        self.wiki_url.returnPressed.connect(self.start_extraction)
        wiki_row.addWidget(self.wiki_url, 1)
        self.wiki_fetch_hint = QLabel("会联网获取该页面")
        self.wiki_fetch_hint.setObjectName("muted")
        wiki_row.addWidget(self.wiki_fetch_hint)
        source_layout.addLayout(wiki_row)
        self.wiki_url.hide()

        # AI 增强（可选）独立卡
        self.ai_card = QFrame()
        self.ai_card.setObjectName("smartAiCard")
        self.ai_card.setMinimumHeight(148)
        self.ai_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        ai_card_layout = QVBoxLayout(self.ai_card)
        ai_card_layout.setContentsMargins(12, 10, 12, 10)
        ai_card_layout.setSpacing(8)
        ai_header = QHBoxLayout()
        ai_title = QLabel("AI 增强（可选）")
        ai_title.setObjectName("smartSourceTitle")
        ai_header.addWidget(ai_title)
        ai_header.addStretch(1)
        self.copy_ai_prompt_button = AnimatedButton("复制 AI 建词提示词")
        self.copy_ai_prompt_button.setObjectName("flat")
        self.copy_ai_prompt_button.setIcon(_icon("fa5s.copy"))
        self.copy_ai_prompt_button.clicked.connect(self._copy_ai_glossary_prompt)
        ai_header.addWidget(self.copy_ai_prompt_button)
        self.ai_check = SwitchControl("")
        self.ai_check.setAccessibleName("AI 增强")
        self.ai_check.setToolTip("使用 AI 增强（分类 / 去重 / 别名建议）")
        ai_header.addWidget(self.ai_check)
        ai_card_layout.addLayout(ai_header)
        ai_pills = QHBoxLayout()
        ai_pills.setSpacing(6)
        for caption in ("自动分类", "去重", "别名建议", "结构化补全"):
            pill = QLabel(caption)
            pill.setObjectName("smartAiPill")
            pill.setFixedHeight(28)
            ai_pills.addWidget(pill)
        ai_pills.addStretch(1)
        ai_card_layout.addLayout(ai_pills)
        ai_description = QLabel(
            "用于候选分类、去重和别名建议；关闭后仍可继续使用基础提取。"
        )
        ai_description.setObjectName("muted")
        ai_description.setWordWrap(True)
        ai_card_layout.addWidget(ai_description)
        self.ai_warn = QFrame()
        self.ai_warn.setObjectName("smartAiWarn")
        warn_layout = QHBoxLayout(self.ai_warn)
        warn_layout.setContentsMargins(8, 6, 8, 6)
        warn_layout.setSpacing(8)
        self.ai_status = QLabel("尚未配置 AI 模型与密钥")
        self.ai_status.setObjectName("muted")
        self.ai_status.setWordWrap(True)
        warn_layout.addWidget(self.ai_status, 1)
        self.ai_config_button = AnimatedButton("前往配置")
        self.ai_config_button.setObjectName("linkButton")
        self.ai_config_button.clicked.connect(self._goto_ai_config)
        warn_layout.addWidget(self.ai_config_button)
        ai_card_layout.addWidget(self.ai_warn)
        source_layout.addWidget(self.ai_card)
        layout.addWidget(self.source_section, 1)

        # 候选 review 区
        self.review_panel = QFrame()
        self.review_panel.setObjectName("endpointCard")
        review_layout = QVBoxLayout(self.review_panel)
        review_layout.setContentsMargins(12, 10, 12, 10)
        review_layout.setSpacing(6)
        review_top = QHBoxLayout()
        self.review_count = QLabel("发现 0 个候选")
        self.review_count.setStyleSheet("font-weight: 600;")
        review_top.addWidget(self.review_count)
        review_top.addStretch(1)
        self.category_filter = FramelessPopupCombo()
        self.category_filter.addItem("全部分类", "")
        self.category_filter.currentIndexChanged.connect(self.apply_review_filter)
        review_top.addWidget(self.category_filter)
        self.source_filter = FramelessPopupCombo()
        self.source_filter.addItem("全部来源", "")
        self.source_filter.currentIndexChanged.connect(self.apply_review_filter)
        review_top.addWidget(self.source_filter)
        self.select_all_button = AnimatedButton("全选")
        self.select_all_button.setObjectName("flat")
        self.select_all_button.clicked.connect(self.toggle_select_all)
        review_top.addWidget(self.select_all_button)
        review_layout.addLayout(review_top)
        self.candidate_list = QListWidget()
        self.candidate_list.setObjectName("smartCandidateList")
        self.candidate_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.candidate_list.setSpacing(2)
        review_layout.addWidget(self.candidate_list, 1)
        self.review_panel.hide()
        layout.addWidget(self.review_panel, 1)

        # Footer remains visually anchored like the rest of the application.
        layout.addStretch(1)
        footer = QFrame()
        footer.setObjectName("modalFooter")
        actions = QHBoxLayout(footer)
        actions.setContentsMargins(14, 10, 14, 10)
        actions.setSpacing(10)
        self.back_button = AnimatedButton("返回")
        self.back_button.setObjectName("outline")
        self.back_button.clicked.connect(self._back_to_sources)
        self.back_button.hide()
        actions.addWidget(self.back_button)
        actions.addStretch(1)
        self.extract_button = AnimatedButton("开始提取")
        self.extract_button.setObjectName("primary")
        self.extract_button.setIcon(_icon("fa5s.search"))
        self.extract_button.clicked.connect(self.start_extraction)
        actions.addWidget(self.extract_button)
        self.add_button = AnimatedButton("添加 0 条到词库")
        self.add_button.setObjectName("primary")
        self.add_button.setIcon(_icon("fa5s.check", SURFACE))
        self.add_button.setEnabled(False)
        self.add_button.clicked.connect(self.add_selected)
        self.add_button.hide()
        actions.addWidget(self.add_button)
        self.source_summary = QLabel("已选择：2ByteASR 官方词库")
        self.source_summary.setObjectName("muted")
        actions.addWidget(self.source_summary)
        close = AnimatedButton("关闭")
        close.setObjectName("outline")
        close.clicked.connect(self._request_host_close)
        actions.addWidget(close)
        layout.addWidget(footer)

        self._refresh_ai_state()
        self._refresh_builtin_hint()
        self._select_source_card("builtin")

    def _set_smart_step(self, step: int):
        for index, label in enumerate(self._step_labels):
            active = index == step
            label.setProperty("active", active)
            label.style().unpolish(label)
            label.style().polish(label)
            dot = self._step_dots[index]
            dot.setProperty("active", active)
            dot.style().unpolish(dot)
            dot.style().polish(dot)

    def _select_source_card(self, key: str):
        """三 source 卡单选：选中绿框 + 输入区按 mode 显隐 + Registry 条。"""
        for card_key, card in self._source_cards.items():
            selected = card_key == key
            card.setProperty("selected", selected)
            card.style().unpolish(card)
            card.style().polish(card)
        self._mode_key = key
        self.pasted_editor.setVisible(key == "pasted")
        self.wiki_url.setVisible(key == "wiki")
        self.wiki_fetch_hint.setVisible(key == "wiki")
        self.registry_strip.setVisible(key == "builtin")
        self.builtin_hint.hide()
        titles = {
            "builtin": "2ByteASR 内置参考",
            "wiki": "Wiki / 网页",
            "pasted": "粘贴资料",
        }
        self.source_summary.setText(
            f"{translate('已选择：', current_language())}"
            f"{translate(titles.get(key, ''), current_language())}"
        )
        self.extract_button.setText(translate("开始提取", current_language()))

    def _copy_ai_glossary_prompt(self):
        from twobyteasr.smart_glossary import build_ai_glossary_prompt

        QApplication.clipboard().setText(build_ai_glossary_prompt(self.game_name))
        self._select_source_card("pasted")
        self._mode_key = "ai_tsv"
        self.pasted_editor.setPlaceholderText(
            "将 ChatGPT / DeepSeek / Gemini 返回的 TSV 粘贴到这里。\n"
            "列顺序：标准词  分类  别名或常见错写"
        )
        self.source_summary.setText("已选择：AI 建词 TSV")
        self.extract_button.setText("解析并预览")
        self.pasted_editor.setFocus()
        self._toast("提示词已复制。将 AI 返回的 TSV 粘贴到此处后解析预览。", 2200)

    def _mode(self):
        return str(getattr(self, "_mode_key", "builtin"))

    def _refresh_builtin_hint(self):
        from twobyteasr.smart_glossary import BuiltinGlossarySource

        root = Path(__file__).resolve().parents[1]
        payload = {}
        try:
            payload = json.loads(
                (root / "game_profiles.json").read_text(encoding="utf-8-sig")
            )
        except (OSError, ValueError, TypeError):
            pass
        source = BuiltinGlossarySource(payload, root)
        count = len(source.collect(self.game_name))
        version = "v1"
        found = source._profile_for(self.game_name)
        if found:
            _name, profile = found
            updated = str(profile.get("updated", "") or "").strip()
            if updated:
                version = updated if updated.lower().startswith("v") else f"v{updated}"
        if current_language() == "en":
            subtitle = f"{count} terms · {version} · verified" if count else "No built-in references"
        else:
            subtitle = f"{count} 条 · {version} · 已校验" if count else "暂无内置参考"
        label = self._source_subtitles.get("builtin")
        if label is not None:
            label.setText(subtitle)
        self.builtin_hint.setText(
            f"This game has {count} built-in reference terms"
            if current_language() == "en" else f"该游戏已有 {count} 个内置参考词"
        )
        self.builtin_hint.hide()
        if count:
            self.registry_label.setText(
                f"Built-in references matched · {count} reference terms"
                if current_language() == "en" else f"已匹配内置参考 · {count} 条参考词"
            )
        else:
            self.registry_label.setText(
                translate("未找到该游戏的官方词库包", current_language())
            )

    def _refresh_ai_state(self):
        try:
            endpoint = self.legacy.polish_llm_settings()
            validate_endpoint(endpoint, "智能建词 AI 增强")
            has_key = True
        except Exception:
            endpoint = None
            has_key = False
        self._ai_endpoint = endpoint
        self.ai_check.setEnabled(has_key)
        self.ai_warn.setVisible(not has_key)
        self.ai_config_button.setVisible(not has_key)
        if has_key:
            self.ai_status.setText("已配置，可增强")
        else:
            self.ai_status.setText("尚未配置 AI 模型与密钥（未配置 API）")

    def _goto_ai_config(self):
        self.owner.ai_panel.set_expanded(True)
        try:
            self.owner.polish_editor.key.setFocus()
        except Exception:
            pass

    # ------------------------------------------------------------ 提取

    def start_extraction(self):
        if self._worker is not None and self._worker.isRunning():
            return
        mode = self._mode()
        text = ""
        if mode in {"pasted", "ai_tsv"}:
            text = self.pasted_editor.toPlainText().strip()
            if not text:
                self._toast("请先粘贴资料文本。")
                return
        elif mode == "wiki":
            url = self.wiki_url.text().strip()
            if not url:
                self._toast("请先输入网页 URL。")
                return
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            text = url
        ai_endpoint = self._ai_endpoint if self.ai_check.isEnabled() and self.ai_check.isChecked() else None
        self.progress_badge.setText("正在提取…")
        self.progress_badge.show()
        self.extract_button.setEnabled(False)
        self._worker = SmartGlossaryWorker(
            self.legacy, self.game_name, mode, text, ai_endpoint, self
        )
        self._worker.completed.connect(self._extraction_completed)
        self._worker.failed.connect(self._extraction_failed)
        self._worker.start()

    def _extraction_completed(self, _game, candidates, ai_error):
        self.progress_badge.setText("")
        self.progress_badge.hide()
        self.extract_button.setEnabled(True)
        if ai_error is not None and ai_error.code != "missing_key":
            self._show_ai_error(ai_error)
        if not candidates:
            self._toast("没有提取到候选词。请换一个来源或粘贴更多资料。")
            return
        self._candidates = candidates
        self._populate_review()

    def _extraction_failed(self, _game, message):
        self.progress_badge.setText("")
        self.progress_badge.hide()
        self.extract_button.setEnabled(True)
        self._toast(f"智能建词失败：{message}")

    def _toast(self, text: str, ms: int = 1600):
        try:
            t = QLabel(text, self)
            t.setObjectName("smartToast")
            t.setStyleSheet("background:#fffefa; color:#292a27; border:1px solid #e6e0d4; border-radius:10px; padding:8px 12px;")
            t.setWordWrap(True)
            t.adjustSize()
            pr = self.rect()
            tw, th = t.sizeHint().width(), t.sizeHint().height()
            t.setGeometry((pr.width() - tw)//2, pr.height() - th - 18, tw, th)
            t.show()
            t.raise_()
            QTimer.singleShot(ms, lambda: (t.hide(), t.deleteLater()))
        except Exception:
            pass

    # ------------------------------------------------------------ 401 友好 UI

    def _exec_dialog(self, dialog):
        """模态执行（可被测试/截图替换为 show 以非阻塞渲染）。"""
        dialog.exec()

    def _show_ai_error(self, error):
        from twobyteasr.smart_glossary import AiEnhancementError

        message = QMessageBox(self)
        message.setWindowTitle("AI 增强不可用")
        message.setIcon(QMessageBox.Icon.Warning)
        message.setIconPixmap(_icon("fa5s.exclamation-triangle", AMBER).pixmap(QSize(40, 40)))
        message.setText("AI 增强不可用")
        message.setInformativeText(
            "当前 API 密钥无效或未授权。\n基础建词仍可继续使用，结果已保留。"
        )
        continue_button = message.addButton(
            "继续无 AI 建词", QMessageBox.ButtonRole.AcceptRole
        )
        config_button = message.addButton(
            "配置 API", QMessageBox.ButtonRole.ActionRole
        )
        message.addButton("查看详情", QMessageBox.ButtonRole.ActionRole)
        message.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        self._exec_dialog(message)
        clicked = message.clickedButton()
        if clicked is None:
            return message  # 非模态展示（截图/预览）时不处理按钮
        if clicked is config_button:
            self.owner.ai_panel.set_expanded(True)
            self.owner.polish_editor.key.setFocus()
        elif clicked == continue_button:
            pass  # 基础流程继续
        else:
            detail = f"错误码：{error.code}\nendpoint：{error.endpoint or '未记录'}\n{error.detail}"
            QMessageBox.information(self, "AI 增强详情", detail)
        return message

    # ------------------------------------------------------------ review

    def _populate_review(self):
        from twobyteasr.smart_glossary import CATEGORY_LABELS

        self.category_filter.blockSignals(True)
        self.category_filter.clear()
        self.category_filter.addItem(
            translate("全部分类", current_language()), ""
        )
        for key, label in CATEGORY_LABELS.items():
            self.category_filter.addItem(
                translate(label, current_language()), key
            )
        self.category_filter.blockSignals(False)
        self.source_filter.blockSignals(True)
        self.source_filter.clear()
        self.source_filter.addItem(
            translate("全部来源", current_language()), ""
        )
        seen_sources = []
        for candidate in self._candidates:
            for source in candidate.source.split("/"):
                if source and source not in seen_sources:
                    seen_sources.append(source)
        for source in seen_sources:
            source_label = {
                "builtin": "2ByteASR 词库",
                "pasted": "粘贴资料",
                "wiki": "网页资料",
                "ai": "AI 增强",
            }.get(source, source)
            self.source_filter.addItem(
                translate(source_label, current_language()), source
            )
        self.source_filter.blockSignals(False)
        self._render_candidates()
        self.review_panel.show()
        self.source_section.hide()
        self.back_button.show()
        self.extract_button.hide()
        self.source_summary.hide()
        self.add_button.show()
        self._set_smart_step(1)
        self._update_add_count()

    def _render_candidates(self):
        from twobyteasr.smart_glossary import (
            CATEGORY_LABELS,
            STATUS_AI_SUGGESTED,
        )

        source_labels = {
            "builtin": "2ByteASR 词库",
            "pasted": "粘贴资料",
            "wiki": "网页资料",
            "ai": "AI 增强",
        }
        self.candidate_list.clear()
        category = self.category_filter.currentData() or ""
        source = self.source_filter.currentData() or ""
        for candidate in self._candidates:
            if category and candidate.category != category:
                continue
            if source and source not in candidate.source.split("/"):
                continue
            label = translate(
                CATEGORY_LABELS.get(candidate.category, "其它"),
                current_language(),
            )
            separator = ", " if current_language() == "en" else "、"
            sources = separator.join(
                translate(source_labels.get(part, part), current_language())
                for part in candidate.source.split("/")
                if part
            ) or ("Not recorded" if current_language() == "en" else "未记录")
            source_prefix = "Source: " if current_language() == "en" else "来源："
            item = QListWidgetItem(
                f"{candidate.term}    [{label}]    {source_prefix}{sources}"
            )
            item.setData(Qt.ItemDataRole.UserRole, candidate)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            # D6：AI 建议默认不勾选，用户主动勾选 + 添加才是确认。
            item.setCheckState(
                Qt.CheckState.Unchecked
                if candidate.status == STATUS_AI_SUGGESTED
                else Qt.CheckState.Checked
            )
            if candidate.aliases:
                item.setToolTip(
                    ("Aliases: " if current_language() == "en" else "别名： ")
                    + separator.join(candidate.aliases)
                    + (
                        " (AI suggestion; confirm it before adding a correction mapping)"
                        if current_language() == "en" and candidate.status == STATUS_AI_SUGGESTED
                        else "（AI 建议，确认后才会写入纠错映射）"
                        if candidate.status == STATUS_AI_SUGGESTED
                        else ""
                    )
                )
            self.candidate_list.addItem(item)
        self.review_count.setText(
            f"Found {len(self._candidates)} candidates ({self.candidate_list.count()} shown)"
            if current_language() == "en"
            else f"发现 {len(self._candidates)} 个候选（当前显示 {self.candidate_list.count()}）"
        )

    def apply_review_filter(self, _index=0):
        self._render_candidates()

    def toggle_select_all(self):
        all_checked = all(
            self.candidate_list.item(i).checkState() == Qt.CheckState.Checked
            for i in range(self.candidate_list.count())
        )
        new_state = Qt.CheckState.Unchecked if all_checked else Qt.CheckState.Checked
        for i in range(self.candidate_list.count()):
            self.candidate_list.item(i).setCheckState(new_state)
        self._update_add_count()

    def _update_add_count(self):
        count = sum(
            1
            for i in range(self.candidate_list.count())
            if self.candidate_list.item(i).checkState() == Qt.CheckState.Checked
        )
        self.add_button.setText(
            f"Add {count} to library"
            if current_language() == "en"
            else f"添加 {count} 条到词库"
        )
        self.add_button.setEnabled(count > 0)

    def _back_to_sources(self):
        self.review_panel.hide()
        self.source_section.show()
        self.back_button.hide()
        self.extract_button.show()
        self.add_button.hide()

    def add_selected(self):
        added_terms = 0
        added_aliases = 0
        for index in range(self.candidate_list.count()):
            item = self.candidate_list.item(index)
            if item.checkState() != Qt.CheckState.Checked:
                continue
            candidate = item.data(Qt.ItemDataRole.UserRole)
            from twobyteasr.ui_widgets import category_label

            origin = "AI 学习" if "ai" in str(candidate.source).casefold() else "用户确认"
            category = category_label(candidate.category)
            if self.legacy.add_learned_mapping(
                self.game_name,
                candidate.term,
                candidate.term,
                category=category,
                origin=origin,
            ):
                added_terms += 1
            for alias in candidate.aliases:
                if self.legacy.add_learned_mapping(
                    self.game_name,
                    alias,
                    candidate.term,
                    category=category,
                    origin=origin,
                ):
                    added_aliases += 1
        message = f"已添加 {added_terms} 条术语"
        if added_aliases:
            message += f"、{added_aliases} 条纠错映射"
        message += f" 到《{self.game_name}》"
        self.owner.term_hint.setText(message)
        # Warm hosted close (no native dialog). Show a small toast in content if possible.
        try:
            self._show_inline_toast(message, 1400)
        except Exception:
            pass
        self._request_host_close()  # hosted path (ModalHost)

    def _show_inline_toast(self, text: str, ms: int = 1400):
        t = QLabel(text, self)
        t.setObjectName("smartToast")
        t.setStyleSheet("background:#fffefa; color:#292a27; border:1px solid #e6e0d4; border-radius:10px; padding:8px 12px;")
        t.setWordWrap(True)
        t.adjustSize()
        pr = self.rect()
        tw, th = t.sizeHint().width(), t.sizeHint().height()
        t.setGeometry((pr.width() - tw)//2, pr.height() - th - 20, tw, th)
        t.show()
        t.raise_()
        QTimer.singleShot(ms, lambda: (t.hide(), t.deleteLater()))

    def _request_host_close(self):
        # If hosted by ModalHost, traverse all ancestors before using a local fallback.
        containing_dialog = None
        p = self.parentWidget()
        while p:
            request_close = getattr(p, "_request_close", None)
            if callable(request_close):
                try:
                    request_close()
                    return
                except Exception:
                    pass
            if containing_dialog is None and isinstance(p, QDialog):
                containing_dialog = p
            p = p.parentWidget()
        if containing_dialog is not None:
            containing_dialog.reject()
            return
        self.hide()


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


def run_desktop_app(
    legacy,
    pipeline,
    startup_self_test,
    *,
    select_media: bool = True,
    initial_paths=(),
) -> int:
    _configure_windows_app_identity()
    app = QApplication.instance() or QApplication(sys.argv)
    _startup_mark("QAPPLICATION_CREATED")
    app.setApplicationName("2ByteASR")
    app.setApplicationDisplayName("2ByteASR")
    app.setWindowIcon(_app_icon())
    app.setStyle("Fusion")
    app.setStyleSheet(APP_QSS)
    _register_bundled_fonts()
    app.setFont(_app_font())
    lock = _acquire_instance_lock()
    if lock is None:
        _show_error(
            "2ByteASR 已在运行",
            "检测到另一个 2ByteASR 实例正在运行，请先关闭它再启动。",
        )
        return 2
    app._instance_lock = lock
    media_paths = MainWindow._supported_paths(initial_paths)
    if select_media and not media_paths:
        media_paths = _select_media_paths()
        if not media_paths:
            return 0
    _startup_mark("SETTINGS_LOADED")
    window = MainWindow(media_paths, legacy, pipeline, startup_self_test)
    _startup_mark("MAIN_WINDOW_CREATED")

    class _FirstPaintProbe(QObject):
        def eventFilter(self, watched, event):
            if watched is window and event.type() == QEvent.Type.Paint:
                _startup_mark("FIRST_PAINT")
                QTimer.singleShot(0, lambda: _startup_mark("INTERACTIVE"))
                if os.environ.get("TWOBYTEASR_STARTUP_EXIT_AFTER_INTERACTIVE") == "1":
                    QTimer.singleShot(2500, app.quit)
                window.removeEventFilter(self)
            return False

    paint_probe = _FirstPaintProbe(window)
    window._startup_paint_probe = paint_probe
    window.installEventFilter(paint_probe)
    window.show()
    _startup_mark("FIRST_SHOW")
    _run_first_run_wizard(window)
    app.exec()
    return int(window.result_exit_code)


def _run_first_run_wizard(parent) -> None:
    """Show the reversible first-run model chooser once per install directory."""
    root = Path(__file__).resolve().parents[1]
    marker = root / "2byteasr.first-run-done"
    if marker.is_file():
        return
    try:
        dialog = GuidedSetupDialog(parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        primary, timeline, review = dialog.selected_backends()
        download_keys = dialog.selected_download_keys()
        desired = parent._asr_values()
        desired.update(
            primary_asr_backend=primary,
            firered_asr_backend=timeline,
            qwen_asr_backend=review,
        )
        # Persist the user's desired backends even though incomplete local models
        # are deliberately hidden from the main selectors.  Once downloading
        # finishes, refresh selects these saved roles automatically.
        persist_asr_configuration(parent.legacy, desired, require_ready=False)
        parent._missing_saved_asr_backends = populate_available_asr_choices(
            parent.primary_asr_backend,
            parent.qwen_asr_backend,
            parent.firered_asr_backend,
            parent.legacy.RUNTIME_SETTINGS,
        )
        parent._apply_asr_backend_mode()
        marker.write_text("done", encoding="ascii")
        if dialog.open_workshop:
            def open_selected_combination():
                parent._open_model_workshop()
                parent.workshop_page.focus_primary_backend(primary)
                if dialog.auto_download and download_keys:
                    parent.workshop_page.download_combination(
                        download_keys,
                        "首次选择的字幕识别组合",
                        auto_start=True,
                    )

            QTimer.singleShot(0, open_selected_combination)
    except Exception:
        pass


def _preview(screenshot_path: str, state: str = "settings") -> int:
    import moss_firered_pipeline
    import subtitle_core

    _configure_windows_app_identity()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("2ByteASR")
    app.setWindowIcon(_app_icon())
    app.setStyle("Fusion")
    app.setStyleSheet(APP_QSS)
    _register_bundled_fonts()
    app.setFont(_app_font())
    preview_media = [] if state in {"empty", "terms"} else [
        r"F:\直播回放\舰礼有等身抱枕～代刮刮刮乐～_vocal.wav"
    ]
    window = MainWindow(
        preview_media,
        subtitle_core,
        moss_firered_pipeline,
        {"id": "preview", "checks": 0},
    )
    if preview_media:
        window.game_box.setCurrentText("舰礼有等身抱枕～代刮刮刮乐～")
    show_workflow_after_show = state == "workflow"
    if state == "ai":
        window.ai_panel.set_expanded(True, animate=False)
    elif state == "local-grouping":
        window.ai_grouping.setChecked(False)
        window.ai_panel.set_expanded(True, animate=False)
    elif state == "progress":
        window.pages.setCurrentIndex(1)
        window.started_at = time.perf_counter() - 89
        for stage_index in range(1, 8):
            window._completed_stages.add(stage_index)
        window._active_stages[8] = {
            "label": "云端模型受限校对",
            "resource": "OpenAI 兼容 API + 本地安全裁决",
            "started": time.perf_counter(),
        }
        window._append_feed("完成", "本地识别与说话人筛选 · 40.5 秒", GREEN)
        window._append_feed("并行", "3 个字幕校对批次正在运行", PURPLE)
        window._append_feed("自愈", "异常断句会回退源段重建并重新校验", GREEN)
        window._append_console_line("[阶段 8/11] 云端模型受限校对（OpenAI 兼容 API+本地安全裁决）")
        window._append_console_line("   [并行加速] 3 个校对批次，最多 4 路并发。")
        window._append_console_line("   校对批次 1/3")
        window._append_console_line("   [缓存命中] polished_batch，复用已完成批次。")
        window._refresh_progress_cards()
        window._progress_motion.setCurrentTime(window._progress_motion.duration())
        window.phase_cards[1]._paint_active(QColor("#ffe7b9"))
        window._update_progress_clock()
    elif state == "result":
        window.pages.setCurrentIndex(2)
        window.workflow.set_active(3, finished=True)
        window.result_icon.setPixmap(_icon("fa5s.check-circle", GREEN).pixmap(QSize(72, 72)))
        window.result_title.setText("字幕生成完成")
        window.result_summary.setText("成功 1 个 · 失败 0 个 · 取消 0 个 · 总耗时 168.4 秒")
        window.result_files.setHtml(
            f'<div style="background:#edf5e9; border-left:4px solid {GREEN}; '
            f'padding:10px; border-radius:7px;"><b style="color:{GREEN};">完成</b>'
            "&nbsp;&nbsp;<b>示例素材.wav</b><br>字幕：桌面\\示例素材_剪映文稿.srt"
            "<br>报告：项目\\reports\\示例素材_字幕任务报告.txt</div>"
        )
        window._append_console_line("[完成] 断句：35 条，中位 5 字/1.22 秒。")
        window._append_console_line("[阶段 11/11] 写入剪映文稿、总SRT与分轨SRT（磁盘）")
        window._append_console_line("[文件完成 1/1] 168.4秒")
        window.result_console.setHtml(window.console_log.toHtml())
    elif state in {
        "workshop",
        "workshop-api",
        "workshop-download",
        "workshop-timeline",
        "workshop-review",
        "workshop-technical",
    }:
        window.resize(1440, 960)
        window._open_model_workshop()
        if state == "workshop-api":
            window.workshop_page._set_role("api")
            window.workshop_page._view_model("qwen_api")
        elif state == "workshop-timeline":
            window.workshop_page._set_role("timeline")
            window.workshop_page._view_model("firered")
        elif state == "workshop-review":
            window.workshop_page._set_role("review")
            window.workshop_page._view_model("qwen_local")
        elif state == "workshop-download":
            model = window.workshop_page._cards["moss"].model
            dialog = ModelDownloadDialog(window.workshop_page.root, model, window.workshop_page)
            window.workshop_page._download_dialogs.append(dialog)
            dialog.show()
        elif state == "workshop-technical":
            dialog = ModelTechnicalDialog(
                window.workshop_page._cards["paraformer"].model,
                window.workshop_page,
            )
            window.workshop_page._technical_preview_dialog = dialog
            dialog.show()
    elif state == "history":
        window.resize(1440, 960)
        window._open_recognition_history()
    window.show()
    app.processEvents()
    if state == "first-run":
        dialog = GuidedSetupDialog(window)
        dialog.show()
        app.processEvents()
        target = Path(screenshot_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        ok = dialog.grab().save(str(target), "PNG")
        dialog.close()
        window.close()
        return 0 if ok else 1
    if state == "terms":
        target = Path(screenshot_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        capture_result = {"ok": False}

        def capture_term_library():
            active = QApplication.activeModalWidget()
            if active is not None:
                capture_result["ok"] = active.grab().save(str(target), "PNG")
                active.accept()

        QTimer.singleShot(180, capture_term_library)
        window._manage_terms()
        window.close()
        return 0 if capture_result["ok"] else 1
    if state == "smart-terms":
        target = Path(screenshot_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        capture_result = {"ok": False}

        def capture_smart_terms():
            active = QApplication.activeModalWidget()
            if active is not None:
                capture_result["ok"] = active.grab().save(str(target), "PNG")
                active.accept()

        QTimer.singleShot(180, capture_smart_terms)
        SmartGlossaryDialog(window, "我的世界", window).exec()
        window.close()
        return 0 if capture_result["ok"] else 1
    if state == "drop":
        window.drop_overlay.set_file_count(2)
        window._set_drop_active(True)
        window.drop_overlay.animation.setCurrentTime(window.drop_overlay.animation.duration())
        app.processEvents()
    if show_workflow_after_show:
        window.show_workflow_popover()
        window._workflow_animation.setCurrentTime(window._workflow_animation.duration())
        app.processEvents()
    capture_widget = window
    if state == "workshop-download":
        capture_widget = window.workshop_page._download_dialogs[-1]
    if state == "workshop-technical":
        capture_widget = window.workshop_page._technical_preview_dialog
    if state == "combo":
        window.language_combo.showPopup()
        app.processEvents()
        popup = window.language_combo._popup
        if popup._animation is not None:
            popup._animation.setCurrentTime(popup._animation.duration())
        app.processEvents()
        capture_widget = popup
    target = Path(screenshot_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    ok = capture_widget.grab().save(str(target), "PNG")
    window.close()
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) in {3, 4} and sys.argv[1] == "--screenshot":
        raise SystemExit(_preview(sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else "settings"))
    raise SystemExit("请通过 2ByteASR.bat 启动 2ByteASR。")
