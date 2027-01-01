"""Embedded Export Workspace 2.1 for subtitle-burned video delivery."""

from __future__ import annotations

import json
import copy
import re
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import os
from ..design.combo_items import set_choice_enabled
from ..design.typography import MONO_FONT_STACK, TITLE_FONT_STACK
from ..design.tokens import WEIGHT_SCALE
from ..design.presentation import button_role, field_width

from ..i18n import current_language, bind_text

from ..i18n import join_text, tr
from ..design.typography import emphasis_qss

_ASSETS_ROOT = Path(__file__).resolve().parents[2] / "assets"
_EXPORT_CHECK_ICON = (_ASSETS_ROOT / "check-dark.png").as_posix()
_EXPORT_DOT_ICON = (_ASSETS_ROOT / "dot-dark.png").as_posix()

from PySide6.QtCore import QEvent, QSettings, QUrl, Qt, Signal, QTimer, QSize, QRectF
from PySide6.QtGui import QDesktopServices, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from ..storage.half_characters import AS_JSON
from ..projects.studio_project import SubtitleProject
from ..system.platform_media import ffmpeg_tool
from .export_request import ExportRequest


def _preview_volume(controller) -> float:
    """What the preview was last asked for. Asking a busy player would hold the page."""
    requested = getattr(controller, 'requested_volume', None)
    if callable(requested):
        value = requested()
        return 100.0 if value is None else value
    return float(controller.get_property("volume", 100.0) or 0.0)


def _post_preview_volume(controller, value: float) -> None:
    post = getattr(controller, 'post_set_volume', None)
    (post if callable(post) else controller.set_volume)(value)


@dataclass
class _StudioExportRequest(ExportRequest):
    """Keep the route and one-job visual consent with the detached request."""
    accept_soft_shadow_ass: bool = False
    shared_snapshot: bool = False
    cpu_retry_from: str = ''
    pending_turbo: bool = False

    def build(self, *, cancelled=None):
        if self.pending_turbo:
            from dataclasses import replace
            from .studio_render import pending_auto_nvenc
            if pending_auto_nvenc(self.ffmpeg, cancelled):
                self.settings = replace(self.settings, encoder='h264_nvenc', preset='p2',
                                        quality_mode='cq', quality=_automatic_h264_cq(self.settings.quality, 'h264_nvenc'))
            self.pending_turbo = False
        if self.shared_snapshot:
            # output_canvas mutates the design. A queued job must never
            # reflow the source used by the next job or another retry.
            from .render_snapshot import render_snapshot
            source = copy.copy(self.project)
            vars(source).pop('_edit_sequence_runtime', None)
            self.project = render_snapshot(source, cues=source.cues, video_only=True)
            self.shared_snapshot = False
        return super().build(cancelled=cancelled)

    def _choose_route(self, job, ranged):
        import hashlib
        from .smart_render import display_requires_advanced
        super()._choose_route(job, ranged)
        if self.cpu_retry_from and job.settings.encoder.startswith('lib'):
            job.export_context['cpu_retry_from'] = self.cpu_retry_from
        display_advanced = display_requires_advanced(self.project)
        self.advanced = self.advanced or display_advanced
        job.export_context.update(
            studio_engine_v2=True, advanced_display=display_advanced,
            queue_progress_plan=dict(raster=bool(self.composes), advanced=bool(self.advanced),
                                     static_advanced=bool(self.static_captions)),
            accept_soft_shadow_ass=self.accept_soft_shadow_ass,
            ass_sha256=hashlib.sha256(Path(job.ass_path).read_bytes()).hexdigest() if job.ass_path else '',
        )


class ProcessedFrameView(QLabel):
    """Latest processed frame, fitted at paint time in logical coordinates."""
    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self._frame = QPixmap()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setMinimumSize(160, 90)
        self.setAlignment(Qt.AlignCenter)

    def sizeHint(self):
        return QSize(640, 360)

    def setPixmap(self, pixmap):
        self._frame = pixmap
        self.update()
        listener = getattr(self, 'on_frame', None)
        if callable(listener):
            listener(pixmap)

    def pixmap(self):
        return self._frame

    def clear(self):
        # Only the picture goes. QLabel.clear() would also wipe the waiting text, and the box would be
        # plain black until the first frame.
        self._frame = QPixmap()
        self.update()

    def frame_rect(self):
        if self._frame.isNull():
            return QRectF()
        target = QRectF(self.contentsRect())
        size = self._frame.size().scaled(target.size().toSize(), Qt.KeepAspectRatio)
        result = QRectF(0, 0, size.width(), size.height())
        result.moveCenter(target.center())
        return result

    def paintEvent(self, event):
        if self._frame.isNull():
            return super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        radius = float(getattr(self, 'corner_radius', 0) or 0)
        if radius:
            clip = QPainterPath()
            clip.addRoundedRect(self.frame_rect(), radius, radius)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setClipPath(clip)
        painter.drawPixmap(self.frame_rect(), self._frame, QRectF(self._frame.rect()))
        painter.end()
from ..projects.document_read import read_records_only
from .studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts, has_translations
from .subtitle_text_options import SubtitleTextOptions, punctuation_override
from ..design.controls import StyledCheckBox, StyledRadio
from ..timeline.studio_edit_sequence import sequence_of, timeline_duration_ms
from ..rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
from .studio_render import (
    RenderJob, RenderSettings, STAGE_ADVANCED_RENDER, STAGE_ENCODE, STAGE_MUX, STAGE_VALIDATE,
    STAGE_ORDER, STAGE_PREPARE_PROJECT, STAGE_PREPARE_SUBTITLES, STAGE_COMPOSE_VIDEO,
    SVT_AV1_SPEED_PRESETS, encoder_choices_from_snapshot, export_progress, load_encoder_capabilities,
    parse_ffmpeg_out_time_seconds, run_render_job, validate_export_config,
)
from .export_presets import (
    load_user_presets, save_user_presets, visible_product_presets,
)
from .studio_render_queue import get_render_queue
from ..design.studio_theme import apply_secondary_surface_theme, build_secondary_surface_qss
from ..design.themed_icons import install_themed_icon
from .export_plates import clock as _clock, listed
from .export_plates import ExportChoiceBox
from .export_setup_widgets import export_setup_qss, fit_affix, show_field
from ..design.theme_manager import theme_key
from ..design.ui_theme import ThemeDefinition, theme_definition

# "Auto" H.264 on NVENC: the preset number + this keeps the x264 picture.
# Real 1080p60 game footage, 120 s (2026-10-28): x264 medium CRF 20 6.2 Mb/s,
# SSIM 0.9936; NVENC p4 CQ 20 14.8 Mb/s 0.9956; CQ 24 9.3 Mb/s 0.9937.
AUTO_NVENC_CQ_OFFSET = 4
# 2026-11-22: "auto" H.264 also takes AMF and Media Foundation, whose CQ scales
# are constant-QP like NVENC, so they get the same offset (not measured on
# those GPUs). Quick Sync ICQ is already calibrated to x264 CRF: no offset.
AUTO_HARDWARE_CQ_OFFSET_SUFFIXES = ("_nvenc", "_amf", "_mf")


def _automatic_h264_cq(quality, encoder):
    # Both a warm scan and one finishing after the click must produce the
    # same setting. h264_nvenc accepts CQ 0..51, not the generic 0..63.
    return min(51 if encoder == 'h264_nvenc' else 63, quality + AUTO_NVENC_CQ_OFFSET)


def encoder_label(name: str) -> str:
    return ("NVIDIA NVENC" if "nvenc" in name else
            "Intel Quick Sync" if "qsv" in name else
            "AMD AMF" if "amf" in name else
            "GPU (Windows Media Foundation)" if name.endswith("_mf") else
            f"Software {name.replace('lib', '')}")


def _workspace_theme() -> ThemeDefinition:
    return theme_definition(theme_key())


def _directory_is_writable(path: Path) -> bool:
    target = Path(path).expanduser()
    if target.exists():
        return target.is_dir() and os.access(target, os.W_OK)
    parent = target.parent
    while parent != parent.parent and not parent.exists():
        parent = parent.parent
    return parent.is_dir() and os.access(parent, os.W_OK)


def resolve_subtitle_export_destination(
    project: SubtitleProject,
    project_path: Path | None,
    mode: str,
    custom_directory: str = "",
) -> tuple[Path, str]:
    """Resolve ordinary-user subtitle delivery with a safe project fallback."""

    source_path = str(project.media.path or "").strip()
    source_directory = Path(source_path).expanduser().parent if source_path else None
    project_exports = (
        Path(project_path).expanduser().parent / "exports"
        if project_path is not None
        else source_directory / "exports" if source_directory is not None else None
    )
    normalized = str(mode or "source")
    if normalized == "custom":
        custom = Path(str(custom_directory or "").strip()).expanduser()
        if not str(custom_directory or "").strip():
            raise ValueError("请先选择自定义字幕保存文件夹")
        if not _directory_is_writable(custom):
            raise PermissionError(f"自定义字幕目录不可写：{custom}")
        return custom, "自定义位置"
    if normalized == "project":
        if project_exports is None:
            raise ValueError("工程尚未保存且没有源媒体，请选择自定义字幕保存文件夹")
        return project_exports, "工程 exports 目录"
    if source_directory is not None and _directory_is_writable(source_directory):
        return source_directory, "与源媒体同目录"
    if project_exports is None:
        raise ValueError("工程尚未保存且没有源媒体，请选择自定义字幕保存文件夹")
    return project_exports, "源媒体目录不可写，已改用工程 exports 目录"


def _export_workspace_qss(theme: ThemeDefinition) -> str:
    """Page-level export surface sheet, fully token-driven (no warm literals)."""
    return f"""
        QWidget#studioExportWorkspace, QWidget#exportingPage, QWidget#exportSuccessPage, QWidget#exportFailurePage {{
            background: {theme.app_background}; color: {theme.text}; border: 0;
        }}
        QLabel#exportFieldLabel {{ color: {theme.text_secondary}; font-size: 13px; font-weight: 500; background: transparent; }}
        QLabel#exportPageTitle, QLabel#exportFailureTitle {{ color: {theme.text}; font-family: {TITLE_FONT_STACK}; font-weight: {WEIGHT_SCALE['heavy']}; }}
        QFrame#exportPreviewHost, QFrame#renderPreviewHost {{
            background: {theme.media}; border: 1px solid {theme.border}; border-radius: 10px;
        }}
        QLabel#exportPreviewFallback {{ color: {theme.text}; }}
        QLabel#renderPreviewFallback {{ color: rgba(255, 255, 255, 170); }}
        QFrame#exportRunningHeader {{ background: {theme.panel}; border: 1px solid {theme.border}; border-radius: 12px; }}
        QLabel#exportPercentBadge {{
            color: {theme.text}; background: {theme.selected}; border: 1px solid {theme.border_strong};
            border-radius: 18px; font-size: 26px; font-weight: 800;
        }}
        QLabel[exportStage="true"] {{ background: transparent; border: 0; border-radius: 0; padding: 0 2px;
            font-size: 13px; font-weight: 500; }}
        QLabel[stageState="waiting"] {{ color: {theme.text_muted}; }}
        QLabel[stageState="complete"] {{ color: {theme.text_secondary}; }}
        QLabel[stageState="running"] {{ color: {theme.text}; font-weight: 700; }}
        QLabel#exportStageDetail {{ background: transparent; border: 0; padding: 0 2px; color: {theme.text_muted};
            font-family: {MONO_FONT_STACK}; font-size: 12px; font-weight: 500; }}
        QLabel[stageState="running"] QLabel#exportStageDetail {{ color: {theme.accent_text}; font-weight: 700; }}
        QLabel#exportCurrentStage {{
            font-size: 13px; font-weight: 600; color: {theme.accent_text}; background: {theme.accent_tint};
            border: 0; border-radius: 8px; padding: 4px 10px;
        }}
        QLabel#exportRunningTitle {{ color: {theme.text}; font-size: 19px; font-weight: 700; }}
        QLabel#exportEta {{ color: {theme.text}; font-size: 17px; font-weight: 700; }}
        QLabel#exportElapsed {{ color: {theme.text_muted}; font-size: 13px; }}
        QLabel#exportPositionTime {{ color: {theme.text_muted}; font-family: {MONO_FONT_STACK}; font-size: 12px; }}
        QLabel#exportRunningOutput {{ color: {theme.text_muted}; font-size: 12px; }}
        QFrame#exportRollPanel {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 12px; }}
        QWidget#exportRollHead {{ background: transparent; border-bottom: 1px solid {theme.hairline}; }}
        QLabel#exportRollTitle {{ color: {theme.text_muted}; font-size: 13px; background: transparent; }}
        QLabel#exportRollCount {{ color: {theme.text}; font-size: 15px; font-weight: 700; background: transparent; }}
        QLabel#exportProcessingInfo {{ color: {theme.text_muted}; font-size: 12px; }}
        QToolButton#exportRunningDetails {{
            background: {theme.surface}; color: {theme.text}; border: 1px solid {theme.border};
            border-radius: 8px; padding: 6px 10px;
        }}
        QWidget#subtitleExportDialog QCheckBox {{
            spacing: 7px; padding: 3px 5px; color: {theme.text};
        }}
        QWidget#subtitleExportDialog QCheckBox::indicator {{
            width: 16px; height: 16px; border: 1px solid {theme.border_strong};
            border-radius: 3px; background: {theme.surface};
        }}
        QWidget#subtitleExportDialog QCheckBox::indicator:checked {{
            background: {theme.accent}; border-color: {theme.accent};
            image: url({_EXPORT_CHECK_ICON});
        }}
        QWidget#subtitleExportDialog QRadioButton {{
            spacing: 7px; padding: 3px 5px; color: {theme.text};
        }}
        QWidget#subtitleExportDialog QRadioButton::indicator {{
            width: 15px; height: 15px; border: 1px solid {theme.border_strong};
            border-radius: 8px; background: {theme.surface};
        }}
        QWidget#subtitleExportDialog QRadioButton::indicator:checked {{
            background: {theme.accent}; border: 1px solid {theme.accent};
            image: url({_EXPORT_DOT_ICON});
        }}
        QLabel#exportSuccessIcon {{ color: {theme.success}; background: {theme.surface}; border-radius: 8px; font-size:22px; }}
        QLabel#exportSuccessMeta {{ color: {theme.text_muted}; }}
        QFrame#exportResultCard {{
            background: {theme.surface}; border: 1px solid {theme.border};
            border-radius: 14px;
        }}
        QWidget#exportResultInfo {{ background: transparent; }}
        QLabel#exportSectionLabel {{ color: {theme.text_secondary}; font-size: 17px; font-weight: 700; }}
        QLabel#exportResultPath {{ color: {theme.text}; font-size: 16px; }}
        QWidget#exportResultInfo QLabel#exportSuccessMeta {{ font-size: 16px; }}
        QFrame#exportResultRule {{ background: {theme.border}; border: 0; }}
        QPushButton#exportSuccessNav {{
            background: {theme.surface}; color: {theme.text}; border: 1px solid {theme.border_strong};
            border-radius: 8px; font-size: 15px; font-weight: 600; padding: 0 18px;
        }}
        QPushButton#exportSuccessNav:hover {{ background: {theme.selected}; border-color: {theme.accent}; }}
        QWidget#exportSuccessBody, QWidget#exportSuccessPage QScrollArea {{ background:{theme.app_background}; border:0; }}
        QLabel#exportFailureTitle {{ color: {theme.danger}; }}
        QLabel#exportFailureReason {{ color: {theme.text}; font-size: 14px; }}
        QToolButton#exportFailureDetails {{ color: {theme.text}; background: {theme.surface}; border: 1px solid {theme.border}; padding: 8px 12px; border-radius: 8px; }}
        QLabel#exportSuccessTitle {{ font-family: {TITLE_FONT_STACK}; font-size: 28px; font-weight: {WEIGHT_SCALE['heavy']}; color: {theme.text}; }}
        QLabel#exportSuccessName {{ font-size: 15px; font-weight: 600; color: {theme.text_secondary}; }}
        QLabel#exportResultValue {{ font-size:26px; font-weight:700; color:{theme.text}; }}
        QPushButton#exportResultPreview {{ background:{theme.panel}; border:1px solid {theme.border}; border-radius:12px; }}
        QPushButton#exportResultPreview:hover {{ border-color:{theme.accent}; }}
        QPushButton#successOpenVideo {{
            background: {theme.accent}; color: {theme.text_on_accent}; border: 1px solid {theme.accent_pressed};
            border-radius: 8px; font-size: 16px; font-weight: 700; padding: 0 22px; min-height: 58px; max-height: 58px;
        }}
        QPushButton#successOpenVideo:hover {{ background: {theme.accent_hover}; }}
        QPushButton#successOpenFolder {{
            background: {theme.surface_elevated}; color: {theme.text}; border: 1px solid {theme.border_strong};
            border-radius: 8px; font-size: 16px; font-weight: 600; padding: 0 20px; min-height: 48px; max-height: 48px;
        }}
        QPushButton#successOpenFolder:hover {{ background: {theme.selected}; border-color: {theme.accent}; }}
        QPushButton#exportSuccessTertiary {{
            background: {theme.surface}; color: {theme.text}; border: 1px solid {theme.border};
            border-radius: 8px; font-size: 13px; font-weight: 500; padding:0 14px;
        }}
        QPushButton#exportSuccessTertiary:hover {{ background: {theme.selected}; border-color: {theme.accent}; }}
        QPushButton#exportSuccessQuiet {{ background:transparent; color:{theme.text_muted}; border:1px solid transparent; font-size:13px; padding:0 12px; }}
        QPushButton#exportSuccessQuiet:hover {{ color:{theme.text}; background:{theme.selected}; }}
        QWidget#exportSuccessPage QPushButton:pressed {{ background:{theme.selected}; }}
        QPushButton#successOpenVideo:pressed {{ background:{theme.accent_pressed}; }}
        QWidget#exportSuccessPage QPushButton:focus {{ border:1px solid {theme.accent}; }}
        QWidget#exportSuccessPage QPushButton:disabled {{ color:{theme.text_muted}; background:{theme.surface}; border-color:{theme.border}; }}
    """


@dataclass(frozen=True)
class ExportTarget:
    directory: Path
    base_name: str
    extension: str = "mp4"

    @property
    def full_path(self) -> Path:
        extension = self.extension.lstrip(".") or "mp4"
        base_name = self.base_name.strip()
        return self.directory / (base_name if base_name.lower().endswith(f".{extension.lower()}") else f"{base_name}.{extension}")


class SubtitleExportDialog(QDialog):
    """Focused subtitle-only export dialog used by the Studio toolbar.

    2026-10-18: format cards with a line on each format's use, segmented
    speaker / destination choices, a short path with “打开文件夹” and a preview
    of the files that will be written. With ``export_on_accept`` the dialog
    exports itself and ends on a result page (打开文件夹 / 复制路径).
    """

    def __init__(self, project: SubtitleProject, project_path: str | Path | None = None, parent=None, *,
                 export_on_accept: bool = False, base_name: str = "", defer_setup: bool = False):
        super().__init__(parent)
        from ..design.studio_theme import _active_theme
        from .subtitle_export_widgets import build_subtitle_export_qss
        self.project = project
        self.project_path = Path(project_path).resolve() if project_path else None
        self.export_on_accept = bool(export_on_accept)
        self.base_name = str(base_name or Path(project.media.path).stem or "subtitles")
        self.artifacts: tuple = ()
        self.result_reason = ""
        self._settings = QSettings("2ByteASR", "2ByteASR")
        bind_text(self, '导出字幕', property='windowTitle')
        self.setMinimumWidth(680)
        self.setObjectName("subtitleExportDialog")
        theme = _active_theme(None)
        # 2026-11-23 (user: the export window should not be a Windows window but rounder, like the
        # app): frameless and rounded (RoundedWindow), its content on a card of the dialog colour.
        self._setup_stylesheet = emphasis_qss(
            build_secondary_surface_qss(theme) + build_subtitle_export_qss(theme)
            + f"QDialog#subtitleExportDialog {{ background: transparent; }}"
            f"QFrame#subtitleExportRoot {{ background: {theme.surface}; }}")
        if defer_setup:
            self.setStyleSheet(f'QFrame#subtitleExportRoot {{ background: {theme.surface}; }} '
                               f'QLabel#exportDialogTitle {{ color: {theme.text}; font-size: 18px; }}')
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.chrome_root = QFrame()
        self.chrome_root.setObjectName("subtitleExportRoot")
        self.chrome_root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        chrome_layout = QVBoxLayout(self.chrome_root)
        chrome_layout.setContentsMargins(0, 0, 0, 0)
        chrome_layout.setSpacing(0)
        root.addWidget(self.chrome_root)
        self.pages = QStackedWidget()
        chrome_layout.addWidget(self.pages)
        from ..app.rounded_window import RoundedWindow
        self._loading_setup = None
        if defer_setup:
            self._loading_setup = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            self._loading_setup.setObjectName('exportDialogTitle')
            bind_text(self._loading_setup, '正在准备字幕导出…')
            self.pages.addWidget(self._loading_setup)
            self.resize(680, 680)
        self.chrome = RoundedWindow(self, self.chrome_root, title_areas=[self._loading_setup] if defer_setup else [],
                                    radius=22, maximizable=False)
        if not defer_setup:
            self._build_setup()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._loading_setup is not None and not getattr(self, '_setup_scheduled', False):
            self._setup_scheduled = True
            QTimer.singleShot(32, self, self._load_setup_after_paint)

    def _load_setup_after_paint(self):
        if not self.isVisible():
            self._setup_scheduled = False
            return
        self._build_setup()
        self.pages.setCurrentIndex(1)
        self.pages.removeWidget(self._loading_setup)
        self._loading_setup.deleteLater()
        self._loading_setup = None

    def _build_setup(self):
        from .subtitle_export_widgets import (
            DESTINATION_CHOICES, LANGUAGE_CHOICES, SPEAKER_CHOICES, FileList, PathRow, SegmentedChoice,
            chip, footer_frame, format_grid, section_label,
        )
        project = self.project
        apply_secondary_surface_theme(self)
        self.setStyleSheet(self._setup_stylesheet)

        setup = QWidget()
        outer = QVBoxLayout(setup)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body_host = QWidget()
        body = QVBoxLayout(body_host)
        body.setContentsMargins(22, 18, 22, 12)
        body.setSpacing(9)
        self.setup_scroll = QScrollArea()
        self.setup_scroll.setWidgetResizable(True)
        self.setup_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.setup_scroll.setWidget(body_host)
        outer.addWidget(self.setup_scroll, 1)
        title = QLabel()
        title.setObjectName("exportDialogTitle")
        bind_text(title, "导出字幕")
        body.addWidget(title)
        self.chrome.title_areas = [title, body_host]
        for area in self.chrome.title_areas:
            area.installEventFilter(self.chrome)
        from .export_preferences import output_basename
        name = QLabel()
        name.setObjectName("exportDialogMeta")
        bind_text(name, "文件名：{name}", name=output_basename(self.base_name))
        body.addWidget(name)
        body.addSpacing(4)

        body.addWidget(section_label("格式（可多选）"))
        saved_formats = str(self._settings.value("subtitle/export_formats", "srt") or "srt").split(",")
        self.format_checks: dict = {}
        body.addWidget(format_grid(self.format_checks, saved_formats))
        for card in self.format_checks.values():
            card.toggled.connect(lambda _checked: self._refresh_preview())

        # Language layers, only when the project has translations: the same
        # original / translation / bilingual SRT set as the export page.
        self.language_checks: dict = {}
        self.language_row = QWidget()
        language = QVBoxLayout(self.language_row)
        language.setContentsMargins(0, 2, 0, 0)
        language.setSpacing(6)
        language.addWidget(section_label("语言"))
        chips = QHBoxLayout()
        chips.setSpacing(6)
        from .studio_subtitle_export import saved_language_choice
        saved_layers, saved_first = saved_language_choice(self._settings)   # last choice (2026-12-10)
        for layer, label in LANGUAGE_CHOICES:
            button = chip(label, checked=layer in saved_layers)
            button.toggled.connect(lambda _checked: self._refresh_preview())
            self.language_checks[layer] = button
            chips.addWidget(button)
        self.translation_first = StyledCheckBox("双语译文在上")
        self.translation_first.setChecked(saved_first)
        chips.addSpacing(6)
        chips.addWidget(self.translation_first)
        chips.addStretch(1)
        language.addLayout(chips)
        self.language_row.setVisible(has_translations(project))
        body.addWidget(self.language_row)

        body.addWidget(section_label("说话人"))
        self.speaker_choice = SegmentedChoice(SPEAKER_CHOICES)
        self.speaker_modes = self.speaker_choice.buttons
        saved_speaker = str(self._settings.value("subtitle/export_speaker_mode", "combined") or "combined")
        self.speaker_choice.set_value(saved_speaker if saved_speaker in self.speaker_modes else "combined")
        self.speaker_choice.group.buttonToggled.connect(lambda *_args: self._refresh_preview())
        body.addWidget(self.speaker_choice)
        self.text_options = SubtitleTextOptions(project)
        self.text_options.changed.connect(self._refresh_preview)
        body.addWidget(self.text_options)
        self.speaker_hint = QLabel()
        self.speaker_hint.setObjectName("exportHint")
        self.speaker_hint.setWordWrap(True)
        body.addWidget(self.speaker_hint)

        body.addWidget(section_label("存到"))
        self.destination_choice = SegmentedChoice(DESTINATION_CHOICES)
        self.destination_modes = self.destination_choice.buttons
        saved_destination = str(self._settings.value("subtitle/export_destination", "source") or "source")
        if saved_destination not in self.destination_modes:
            saved_destination = "source"
        self.custom_directory = QLineEdit(str(self._settings.value("subtitle/custom_directory", "") or ""))
        self.custom_directory.setReadOnly(True)
        self.custom_directory.hide()
        if saved_destination == "custom" and not self.custom_directory.text().strip():
            saved_destination = "source"
        self.destination_choice.set_value(saved_destination)
        self.destination_choice.changed.connect(self._destination_clicked)
        body.addWidget(self.destination_choice)
        self.path_row = PathRow()
        self.path_row.open_clicked.connect(self._open_destination)
        self.path_row.change_clicked.connect(self._choose_custom_directory)
        body.addWidget(self.path_row)
        self.destination_status = QLabel()
        self.destination_status.setObjectName("exportHint")
        self.destination_status.setWordWrap(True)
        body.addWidget(self.destination_status)
        self.file_list = FileList()
        body.addWidget(self.file_list)
        self.warning = QLabel()
        self.warning.setObjectName("checkWarning")
        self.warning.setWordWrap(True)
        self.warning.hide()
        error_host = QWidget()
        error_row = QHBoxLayout(error_host)
        error_row.setContentsMargins(22, 0, 22, 0)
        error_row.addWidget(self.warning, 1)
        self._error_details = ""
        self.error_details_button = QPushButton("错误详情…")
        self.error_details_button.setObjectName("subtitleErrorDetails")
        button_role(self.error_details_button, "secondary")
        self.error_details_button.clicked.connect(self._show_error_details)
        self.error_details_button.hide()
        error_row.addWidget(self.error_details_button)
        body.addStretch(1)
        outer.addWidget(error_host)
        footer, row = footer_frame()
        row.addStretch(1)
        cancel = QPushButton()
        bind_text(cancel, "取消")
        button_role(cancel, "secondary")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.export_button = QPushButton()
        bind_text(self.export_button, "导出字幕")
        button_role(self.export_button, "primary")
        self.export_button.setDefault(True)
        self.export_button.clicked.connect(self._accept)
        row.addWidget(self.export_button)
        outer.addWidget(footer)
        self.pages.addWidget(setup)
        self.setup_page = setup

        done = QWidget()
        done_outer = QVBoxLayout(done)
        done_outer.setContentsMargins(0, 0, 0, 0)
        done_outer.setSpacing(0)
        done_body = QVBoxLayout()
        done_body.setContentsMargins(24, 22, 24, 12)
        done_body.setSpacing(10)
        badge = QLabel("✓")
        badge.setObjectName("exportDoneBadge")
        badge.setFixedSize(36, 36)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        done_body.addWidget(badge)
        self.done_title = QLabel()
        self.done_title.setObjectName("exportDialogTitle")
        done_body.addWidget(self.done_title)
        self.done_note = QLabel()
        self.done_note.setObjectName("exportHint")
        self.done_note.setWordWrap(True)
        done_body.addWidget(self.done_note)
        self.done_files = FileList()
        done_body.addWidget(self.done_files)
        self.done_path = PathRow(can_change=False)
        self.done_path.open_button.hide()  # the footer's primary button opens it
        done_body.addWidget(self.done_path)
        done_body.addStretch(1)
        done_outer.addLayout(done_body, 1)
        done_footer, done_row = footer_frame()
        self.copy_paths_button = QPushButton()
        bind_text(self.copy_paths_button, "复制路径")
        button_role(self.copy_paths_button, "secondary")
        self.copy_paths_button.clicked.connect(self._copy_paths)
        done_row.addWidget(self.copy_paths_button)
        done_row.addStretch(1)
        self.done_button = QPushButton()
        bind_text(self.done_button, "完成")
        button_role(self.done_button, "secondary")
        self.done_button.clicked.connect(self.accept)
        done_row.addWidget(self.done_button)
        self.open_folder_button = QPushButton()
        bind_text(self.open_folder_button, "打开文件夹")
        button_role(self.open_folder_button, "primary")
        self.open_folder_button.clicked.connect(lambda: (self._open_result_folder(), self.accept()))
        done_row.addWidget(self.open_folder_button)
        done_outer.addWidget(done_footer)
        self.pages.addWidget(done)
        self.done_page = done
        for button in self.findChildren(QPushButton):
            if button is not self.export_button:
                button.setAutoDefault(False)
        self._last_destination = saved_destination
        self._destination_changed(saved_destination, persist=False)

    # ----------------------------------------------------------- choices
    def _selected_destination(self) -> str:
        return self.destination_choice.value() or "source"

    def selected_speaker_mode(self) -> str:
        return self.speaker_choice.value() or "combined"

    def _selected_formats(self) -> frozenset[str]:
        return frozenset(name for name, box in self.format_checks.items() if box.isChecked())

    def _selected_layers(self) -> tuple[str, ...]:
        if self.language_row.isHidden():
            return ()
        return tuple(layer for layer, button in self.language_checks.items() if button.isChecked())

    def selected_options(self) -> SubtitleExportOptions:
        return self.text_options.options(self.project, self._selected_formats(), self.selected_speaker_mode())

    def selected_destination(self) -> tuple[Path, str]:
        return resolve_subtitle_export_destination(self.project, self.project_path, self._selected_destination(), self.custom_directory.text())

    def _destination_clicked(self, mode: str) -> None:
        if mode == "custom" and not self.custom_directory.text().strip():
            if not self._choose_custom_directory():
                self.destination_choice.set_value(self._last_destination)
            return
        self._destination_changed(mode)

    def _destination_changed(self, mode: str, *, persist: bool = True) -> None:
        if not mode:
            return
        self._last_destination = mode
        if persist:
            self._settings.setValue("subtitle/export_destination", mode)
        self.path_row.change_button.setVisible(mode == "custom")
        try:
            destination, reason = resolve_subtitle_export_destination(
                self.project, self.project_path, mode, self.custom_directory.text()
            )
            self.path_row.set_path(str(destination))
            fallback = reason not in {"自定义位置", "工程 exports 目录", "与源媒体同目录"}
            bind_text(self.destination_status, reason) if fallback else self.destination_status.clear()
        except (ValueError, PermissionError) as exc:
            self.path_row.set_path("", exists=False)
            self.destination_status.setText(str(exc))
        self.destination_status.setVisible(bool(self.destination_status.text()))
        self._refresh_preview()

    def _choose_custom_directory(self) -> bool:
        path = QFileDialog.getExistingDirectory(self, tr('选择字幕保存文件夹'), self.custom_directory.text() or str(Path(self.project.media.path).parent))
        if not path:
            return False
        self.custom_directory.setText(path)
        self._settings.setValue("subtitle/custom_directory", path)
        self.destination_choice.set_value("custom")
        self._destination_changed("custom")
        return True

    def _open_destination(self) -> None:
        from .subtitle_export_widgets import open_folder
        open_folder(self.path_row.path_label.path())

    def _refresh_preview(self) -> None:
        from .studio_subtitle_export import planned_subtitle_files
        formats = self._selected_formats()
        layers = self._selected_layers()
        mode = self.selected_speaker_mode()
        self.text_options.refresh(self.project, formats, mode, layers=layers)
        try:
            directory, _reason = self.selected_destination()
        except (ValueError, PermissionError):
            directory = None
        planned = planned_subtitle_files(self.project, directory, self.base_name,
                                         self.selected_options(), layers) if formats else ()
        self.file_list.set_files(planned)
        missing_layer = bool(self.language_row.isVisibleTo(self) and "srt" in formats and not layers)
        if missing_layer:
            bind_text(self.file_list.header, "SRT 至少选一种语言")
        self.export_button.setEnabled(getattr(self, "_subtitle_task", None) is None and bool(planned) and not missing_layer)
        (bind_text(self.export_button, "导出 {count} 个文件", count=len(planned)) if planned
         else bind_text(self.export_button, "导出字幕"))
        from ..projects.speaker_names import display_speaker_name
        visible = dict.fromkeys(cue.speaker_id for cue in self.project.visible_cues())
        used = {cue.speaker_id for cue in read_records_only(self.project)}
        names = {speaker.id: display_speaker_name(self.project, speaker) for speaker in self.project.speakers}
        shown = [names.get(speaker_id, speaker_id) for speaker_id in visible]
        hidden = [names[speaker.id] for speaker in self.project.speakers
                  if speaker.hidden and speaker.id not in visible
                  and speaker.id in used]
        parts = []
        if mode != "combined" and shown:
            parts.append(tr("每人一份：{names}", names="、".join(shown)))
        if hidden:
            parts.append(tr("已隐藏的说话人不导出：{names}", names="、".join(hidden)))
        self.speaker_hint.setText("\n".join(parts))
        self.speaker_hint.setVisible(bool(parts))

    # ------------------------------------------------------------ export
    def _accept(self) -> None:
        from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
        GLOBAL_STUDIO_TRACE.emit("SUBTITLE_EXPORT_REQUEST", dict(
            entry="studio_subtitles", project_id=self.project.project_id,
            schema_version=self.project.schema_version, formats=sorted(self._selected_formats()),
            layers=list(self._selected_layers()), speaker_mode=self.selected_speaker_mode(),
            cue_count=len(read_records_only(self.project))))
        self.warning.hide()
        if not self._selected_formats():
            bind_text(self.warning, '至少选择一种字幕格式')
            self.warning.show()
            return
        try:
            self.selected_destination()
        except (ValueError, PermissionError) as exc:
            self.warning.setText(str(exc))
            self.warning.show()
            return
        self._settings.setValue("subtitle/export_formats", ",".join(name for name, box in self.format_checks.items() if box.isChecked()))
        self._settings.setValue("subtitle/export_speaker_mode", self.selected_speaker_mode())
        self.text_options.remember()
        self._settings.setValue("subtitle/export_destination", self._selected_destination())
        if not self.language_row.isHidden():
            from .studio_subtitle_export import remember_language_choice
            remember_language_choice(self._settings, self._selected_layers(), self.translation_first.isChecked())
        if not self.export_on_accept:
            self.accept()
            return
        self._run_export()

    def _run_export(self) -> None:
        if getattr(self, '_subtitle_task', None) is not None:
            return
        from .studio_subtitle_export import export_language_layers
        directory, reason = self.selected_destination()
        formats = set(self._selected_formats())
        layers = self._selected_layers()
        mode = self.selected_speaker_mode()
        self.export_button.setEnabled(False)
        bind_text(self.export_button, "正在写入并回读验证…")
        self._error_details = ""
        self.error_details_button.hide()
        self.warning.hide()
        from .subtitle_snapshot import SubtitleSnapshot
        from .subtitle_export_task import SubtitleExportTask
        started = time.perf_counter()
        try:
            snapshot = SubtitleSnapshot.capture(self.project)
        except Exception as exc:
            self._export_failure(exc, traceback.format_exc(), ())
            return
        self._subtitle_task = SubtitleExportTask(snapshot, directory, self.base_name,
            formats, layers, mode, self.translation_first.isChecked(),
            export_subtitle_artifacts, export_language_layers, time.perf_counter() - started,
            label_combined_txt=self.selected_options().label_combined_txt,
            punctuation_mode=self.selected_options().punctuation_mode,
            jianying_mode=self.selected_options().jianying_mode,
            karaoke_tag=self.selected_options().karaoke_tag)
        self._subtitle_result_reason = reason
        self._subtitle_result_directory = directory
        self._subtitle_poll = QTimer(self)
        self._subtitle_poll.setInterval(30)
        self._subtitle_poll.timeout.connect(self._poll_subtitle_export)
        self.destroyed.connect(lambda *_, cancel=self._subtitle_task.cancel: cancel.set())
        self._subtitle_task.start()
        self._subtitle_poll.start()

    def _poll_subtitle_export(self):
        task = self._subtitle_task
        if task is None:
            return
        owner = self.parent()
        if owner is not None and hasattr(owner, 'project') and owner.project is not self.project:
            self.reject()
            return
        if not task.done.is_set():
            return
        self._subtitle_poll.stop()
        self._subtitle_task = None
        if task.error is not None:
            self._export_failure(task.error, task.details, task.artifacts)
            return
        layered = task.layered
        artifacts = task.artifacts
        reason = self._subtitle_result_reason
        directory = self._subtitle_result_directory
        self.artifacts = tuple(artifacts)
        from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
        GLOBAL_STUDIO_TRACE.emit("SUBTITLE_EXPORT_FINISHED", dict(
            entry="studio_subtitles", project_id=self.project.project_id,
            files=len(self.artifacts), cue_counts=[a.cue_count for a in self.artifacts]))
        self.result_reason = reason
        bind_text(self.done_title, "已导出并检查 {count} 个文件", count=len(self.artifacts))
        notes = [tr(reason)]
        from .studio_subtitle_export import missing_translation_count
        missing = missing_translation_count(task)      # every format exported by language, not only SRT
        if missing:
            notes.append(tr("{count} 条没有译文：译文文件跳过，双语保留原文", count=missing))
        if layered is not None and layered.needs_update_count:
            notes.append(tr("{count} 条译文需要更新", count=layered.needs_update_count))
        self.done_note.setText(" · ".join(notes))
        from .subtitle_formats_extra import display_name
        self.done_files.set_files([display_name(artifact) for artifact in self.artifacts],
                                  header=tr("已写入并回读检查："))
        folder = (self.artifacts[0].path.parent.parent if self.artifacts[0].format == 'jianying'
                  else self.artifacts[0].path.parent) if self.artifacts else Path(directory)
        self.done_path.set_path(str(folder))
        # The result is shorter than the choices: drop the choices page so the
        # dialog can shrink to the result (the format cards' height-for-width
        # would otherwise keep the old height).
        self.pages.setCurrentWidget(self.done_page)
        self.pages.removeWidget(self.setup_page)
        self.resize(self.width(), self.sizeHint().height())
        self.open_folder_button.setDefault(True)
        self.open_folder_button.setFocus()

    def _export_failure(self, exc, details, published):
        self.artifacts = tuple(published)
        partial = ('已写入：' + '、'.join(a.path.name for a in published) + '。其余文件未全部完成。\n') if published else ''
        self._error_details = partial + details
        self.warning.setTextFormat(Qt.TextFormat.PlainText)
        bind_text(self.warning, '导出字幕失败：{error}', error=partial + str(exc))
        self.warning.show()
        self.error_details_button.show()
        self._refresh_preview()

    def done(self, result):
        task = getattr(self, '_subtitle_task', None)
        if task is not None:
            task.cancel.set()
            self._subtitle_task = None
            self._subtitle_poll.stop()
        super().done(result)

    def _show_error_details(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("字幕导出错误详情")
        dialog.resize(760, 520)
        layout = QVBoxLayout(dialog)
        note = QLabel("详情可能含字幕原文，仅保留在本机；请自行决定是否复制并提供。")
        note.setWordWrap(True)
        layout.addWidget(note)
        details = QTextEdit()
        details.setReadOnly(True)
        details.setPlainText(self._error_details)
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy_button = buttons.addButton("复制详情", QDialogButtonBox.ButtonRole.ActionRole)
        copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self._error_details))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _open_result_folder(self) -> None:
        from .subtitle_export_widgets import open_folder
        open_folder(self.done_path.path_label.path())

    def _copy_paths(self) -> None:
        QApplication.clipboard().setText("\n".join(str(item.path.resolve()) for item in self.artifacts))
        bind_text(self.done_note, "已复制 {count} 个字幕路径", count=len(self.artifacts))


def _speed(value: object) -> float:
    match = re.search(r"[0-9]+(?:\.[0-9]+)?", str(value or ""))
    return float(match.group()) if match else 0.0


class StudioExportWorkspace(QWidget):
    """A four-state Export surface that reuses Studio's one mpv canvas."""

    back_requested = Signal()
    render_succeeded = Signal(str)
    video_export_succeeded = Signal(str)
    render_failed = Signal(str)
    render_cancelled = Signal()
    progress_updated = Signal(int, dict)
    trace_line = Signal(str)
    renderer_install_finished = Signal(bool, str)
    run_event = Signal(int, str, object)
    export_queued = Signal(str, int, str, object)
    encoder_scan_ready = Signal(object)

    def __init__(self, project: SubtitleProject, ass_path: str, project_path: str | Path | None = None,
                 parent=None, preview_widget: QWidget | None = None):
        super().__init__(parent)
        self.project, self.ass_path = project, str(ass_path)
        self._version_page = parent
        from ..playback.playback_gc_budget import note_gui_interaction
        note_gui_interaction()
        from ..projects.unified_document import attached
        self._preflight = None
        if attached(project) is not None:
            from .unified_preflight import Preflight
            self._preflight = Preflight(self)
        self.project_path = Path(project_path).resolve() if project_path else None
        self.ffmpeg = ffmpeg_tool()
        self._capabilities = load_encoder_capabilities(self.ffmpeg)
        self._product_presets = visible_product_presets(self.ffmpeg, self._capabilities)
        if (choices := encoder_choices_from_snapshot(self._capabilities, 'h264')) is None or 'h264_nvenc' in choices:
            # The CUDA effect route starts on a thread while the settings are chosen (first export).
            if self._preflight is not None:
                QTimer.singleShot(60, self, self._warm_video)
            else:
                self._warm_video()
        self._user_presets = load_user_presets()
        self._updating_export_controls = False
        self._settings = QSettings("2ByteASR", "2ByteASR")
        try:
            self._saved_export_preferences = json.loads(str(self._settings.value('render/preferences_v1', '{}')))
        except (ValueError, TypeError):
            self._saved_export_preferences = {}
        if not isinstance(self._saved_export_preferences, dict):
            self._saved_export_preferences = {}
        overrides = project.render_settings.get('export_preferences', {})
        if isinstance(overrides, dict):
            self._saved_export_preferences.update(overrides)
        self._cancelled, self._running = threading.Event(), False
        self._released = False
        self._run_generation = 0
        self.on_queued_video_success = None
        self._worker, self._last_job = None, None
        self._last_failure, self._started_at, self._last_preview_sync_ms = "", 0.0, -10_000
        self._preview_volume_before_export = None
        self._preview_widget = preview_widget
        self._preview_signals_connected = False
        origin_parent = preview_widget.parentWidget() if preview_widget else None
        self._preview_origin_parent = origin_parent
        self._preview_origin_layout = origin_parent.layout() if origin_parent else None
        self._preview_origin_index = self._preview_origin_layout.indexOf(preview_widget) if self._preview_origin_layout else -1
        self._preview_origin_cell = (
            self._preview_origin_layout.getItemPosition(self._preview_origin_index)
            if self._preview_origin_index >= 0 and hasattr(self._preview_origin_layout, "getItemPosition")
            else None
        )
        self.setObjectName("studioExportWorkspace")
        self._queue_worker = None
        self._after_leaving = None        # what goes on once a film still being prepared is in the background
        self._compact_layout = None
        # The workspace sheet goes on before the controls exist, so each is styled once as it is
        # first shown. 2026-11-19 (user: dialogs stutter when they open): set after the build it
        # restyled the whole finished subtree, a third of the 0.9 s the workspace took to open.
        self._apply_workspace_theme()
        try:
            self._build()
        except BaseException:
            self.release_preview()
            self.deleteLater()
            raise
        if hasattr(self, "preview_scrub"):
            self.preview_scrub.set_theme(_workspace_theme())
        self._apply_responsive_layout()
        self.render_succeeded.connect(self._show_success)
        self.render_failed.connect(self._show_failure)
        self.render_cancelled.connect(self._show_cancelled)
        self.progress_updated.connect(self._apply_progress)
        self.trace_line.connect(self._append_running_log)
        self.renderer_install_finished.connect(self._renderer_install_done)
        self.run_event.connect(self._receive_run_event)
        self.export_queued.connect(self._export_was_queued)
        from .delivery_feedback import PlanPreview
        self._plan_preview = PlanPreview(self)
        self.encoder_scan_ready.connect(self._refresh_encoders, Qt.ConnectionType.QueuedConnection)
        if self._capabilities is None:
            from .studio_render import start_encoder_capability_scan
            start_encoder_capability_scan(self.ffmpeg, on_ready=self.encoder_scan_ready.emit)
        self._update_range()
        self._progress_target = 0
        self._progress_display = 0.0
        self._progress_payload = {}
        self._progress_indeterminate = True
        self._progress_clock = QTimer(self)
        self._progress_clock.setInterval(80)
        self._progress_clock.timeout.connect(self._tick_progress)
        self._preview_lock = threading.Lock()
        self._pending_export_preview = None
        self._advanced_route = False

    def _warm_video(self):
        if not getattr(self, '_released', False):
            from .cuda_effect_route import prewarm
            prewarm(self.ffmpeg, self.project)

    def _apply_workspace_theme(self) -> None:
        """One token-driven sheet for the whole export surface (never warm)."""
        theme = _workspace_theme()
        local = build_secondary_surface_qss(theme) + _export_workspace_qss(theme) + export_setup_qss(theme)
        if hasattr(self, "preview_scrub"):
            self.preview_scrub.set_theme(theme)
        if hasattr(self, "exporting_page"):
            self.exporting_page.set_theme(theme)
        app = QApplication.instance()
        # A detached workspace inherits the application root typography on
        # first Show. Keep that same base when its palette is refreshed.
        if self.parentWidget() is None and app is not None:
            self._theme_root_local_sheet = local
            self._theme_root_sheet = getattr(app, '_theme_window_qss', '') + local
            self.setStyleSheet(emphasis_qss(self._theme_root_sheet))
        else:
            self.setStyleSheet(emphasis_qss(local))

    def refresh_theme_palette(self) -> None:
        self._apply_workspace_theme()
        if hasattr(self, "page") and self.page.subtitles is not None:
            self.page.subtitles.repaint_text()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_responsive_layout()

    def _apply_responsive_layout(self) -> None:
        if hasattr(self, "page") and hasattr(self, "preview_scroll"):
            self.page.fit(self.width(), self.height())

    def eventFilter(self, watched, event) -> bool:
        if watched is getattr(self, "preview_scroll", None) and event.type() == QEvent.Type.Resize:
            self._fit_range_row(watched.width())
        return super().eventFilter(watched, event)

    def _fit_range_row(self, width: int) -> None:
        """Range choice and in / out points share a row only when both fit."""
        if hasattr(self, "page"):
            self.page.fit_range(width)

    def _export_trace(self, event: str, value: object = None, **fields: object) -> None:
        record = {
            "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "event": str(event),
            **({"value": value} if value is not None else {}),
            **fields,
        }
        from ..diagnostics.event_bridge import legacy_event,technical
        from ..diagnostics.editor_diagnostics import safe
        legacy_event('video.export.'+str(event),record,module='exports',project_id=getattr(getattr(self,'project',None),'project_id',None))
        record=safe(technical(record))
        if not self._released:
            try:
                self.trace_line.emit(f"[{record['time']}] {record['event']}  {json.dumps(record, ensure_ascii=False, default=str)}")
            except RuntimeError:
                pass  # A released export may still be draining its own worker.

    def _combo(self, items) -> ExportChoiceBox:
        combo = field_width(ExportChoiceBox(), "compact", size="compact")
        for label, value in items:
            combo.addItem(label, value)
        return combo

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        from .export_success import ExportPages
        self.pages = ExportPages()
        self.pages.currentChanged.connect(self.pages.updateGeometry)
        root.addWidget(self.pages)
        setup_started = time.perf_counter()
        self.setup_page = self._setup_page()
        self._setup_ms = round((time.perf_counter()-setup_started)*1000, 2)
        self._success_slot = QWidget()
        self._success_panel = None
        self._pending_run_lines = []
        self.pages.addWidget(self.setup_page)
        self.pages.addWidget(self._success_slot)
        if self._preflight is None:
            self._prepare_run_pages()
        # Managed projects build the progress page after the settings' first
        # paint, or immediately when export is requested. See ExportSetupPage.
        # The Studio's 设置入点 / 设置出点 keys, rebinds included (2026-10-17: were I / O literals).
        from ..projects.project_range import text_input_focused
        from ..studio import shortcut_registry
        for command_id, callback in (("mark_in", self._set_in), ("mark_out", self._set_out)):
            shortcut = QShortcut(QKeySequence(), self)
            shortcut.activated.connect(lambda cb=callback: None if text_input_focused() else cb())
            setattr(self, f"_shortcut_{command_id}", shortcut)
        shortcut_registry.keep_keys({"mark_in": self._shortcut_mark_in, "mark_out": self._shortcut_mark_out})

    def _setup_page(self) -> QWidget:
        from .export_setup_page import ExportSetupPage
        self.page = page = ExportSetupPage(self)
        self._last_subtitle_artifacts = ()
        if page.pending:
            self._preflight.pending = True
            self._preflight._status('正在准备工程预检…')
            self._preflight._buttons()
            return page
        page.show_kind("video")
        # The initial encoder state may already match restored preferences,
        # in which case no signal will rearrange the now hidden number cells.
        page.arrange_encoding()
        if page.subtitles is not None:
            self._subtitle_destination_changed(self._selected_subtitle_destination_mode(), persist=False)
        QTimer.singleShot(0, self, self._restore_export_preferences)
        return page

    def _refresh_context(self) -> None:
        media = self.project.media
        name = Path(media.path).name if media.path else str(media.display_name or "")
        bind_text(self.export_context, join_text([name, _clock(self._duration_ms(), True),
                                                  tr("{count} 条字幕", count=self._caption_count())]))

    def _caption_count(self) -> int:
        return len(read_records_only(self.project))

    def _refresh_subtitle_summary(self, *_args) -> None:
        if hasattr(self, "page") and self.page.subtitles is not None:
            self.page.subtitles.refresh()

    def _subtitle_folder(self) -> tuple[Path | None, str]:
        """(where the subtitle files go, why not there or why somewhere else)"""
        try:
            folder, reason = resolve_subtitle_export_destination(
                self.project, self.project_path, self._selected_subtitle_destination_mode(),
                self.subtitle_custom_directory.text())
        except (ValueError, PermissionError) as exc:
            return None, str(exc)
        return folder, reason if reason.startswith("源媒体目录不可写") else ""

    def _selected_subtitle_destination_mode(self) -> str:
        return next(
            (
                mode for mode, control in self.subtitle_destination_modes.items()
                if control.isChecked()
            ),
            "source",
        )

    def _subtitle_destination_changed(self, mode: str, *, persist: bool = True) -> None:
        if not mode:
            return
        if persist:
            self._settings.setValue("subtitle/export_destination", mode)
        if hasattr(self, "page"):
            self.page.subtitles.show_folder(*self._subtitle_folder())
        self._refresh_subtitle_summary()

    def _choose_subtitle_custom_directory(self) -> None:
        initial = self.subtitle_custom_directory.text().strip()
        if not initial:
            initial = str(Path(self.project.media.path).parent)
        path = QFileDialog.getExistingDirectory(self, tr('选择字幕保存文件夹'), initial)
        if not path:
            return
        self.subtitle_custom_directory.setText(path)
        self._settings.setValue("subtitle/custom_directory", path)
        self.subtitle_destination_modes["custom"].setChecked(True)
        self._subtitle_destination_changed("custom")

    def _export_subtitles(self) -> None:
        if self._released or self.page.pending or self.page.subtitles is None:
            return
        if getattr(self, '_subtitle_task', None) is not None:
            return
        if self._preflight and not self._preflight.authorize(self._render_settings(commit=False)):
            return
        formats = frozenset(
            format_name
            for format_name, control in self.subtitle_format_checks.items()
            if control.isChecked()
        )
        if not formats:
            bind_text(self.subtitle_export_status, '至少选择一种字幕格式')
            return
        mode = next(
            (name for name, control in self.subtitle_speaker_modes.items() if control.isChecked()),
            "combined",
        )
        try:
            directory, destination_reason = resolve_subtitle_export_destination(
                self.project,
                self.project_path,
                self._selected_subtitle_destination_mode(),
                self.subtitle_custom_directory.text(),
            )
        except (ValueError, PermissionError) as exc:
            self.subtitle_export_status.setText(str(exc))
            return
        base_name = self.export_target().base_name
        self._confirm_affixes()
        self.subtitle_export_button.setEnabled(False)
        self.subtitle_open_folder.hide()
        self.subtitle_copy_path.hide()
        bind_text(self.subtitle_export_status, '正在写入并回读验证…')
        from .subtitle_snapshot import SubtitleSnapshot
        from .subtitle_export_task import SubtitleExportTask
        from .studio_subtitle_export import export_language_layers
        layers = [layer for layer, control in getattr(self, "subtitle_language_checks", {}).items()
                  if control.isChecked()] if not self.subtitle_language_row.isHidden() else []
        began = time.perf_counter()
        try:
            snapshot = SubtitleSnapshot.capture(self.project)
        except Exception as exc:
            self.subtitle_export_status.setText(str(exc))
            self.subtitle_export_button.setEnabled(True)
            return
        options = self.subtitle_text_options.options(self.project, formats, mode)
        self.subtitle_text_options.remember()
        if not self.subtitle_language_row.isHidden():
            from .studio_subtitle_export import remember_language_choice
            remember_language_choice(self._settings, layers, self.subtitle_translation_first.isChecked())
        self._subtitle_task = SubtitleExportTask(snapshot, directory, base_name, formats, layers,
            mode, self.subtitle_translation_first.isChecked(), export_subtitle_artifacts,
            export_language_layers, time.perf_counter() - began,
            label_combined_txt=options.label_combined_txt, punctuation_mode=options.punctuation_mode,
            jianying_mode=options.jianying_mode, karaoke_tag=options.karaoke_tag)
        self._subtitle_task_project = self.project
        self._subtitle_destination_reason = destination_reason
        self._subtitle_poll = QTimer(self)
        self._subtitle_poll.setInterval(30)
        self._subtitle_poll.timeout.connect(self._poll_workspace_subtitle)
        self.destroyed.connect(lambda *_, cancel=self._subtitle_task.cancel: cancel.set())
        self._subtitle_task.start()
        self._subtitle_poll.start()

    def _poll_workspace_subtitle(self):
        task = self._subtitle_task
        if task is None:
            return
        if self.project is not self._subtitle_task_project:
            task.cancel.set()
            self._subtitle_poll.stop()
            self._subtitle_task = None
            self._subtitle_task_project = None
            self.subtitle_export_button.setEnabled(True)
            return
        if not task.done.is_set():
            return
        self._subtitle_poll.stop()
        self._subtitle_task = None
        self._subtitle_task_project = None
        self.subtitle_export_button.setEnabled(True)
        from ..storage.project_stage_history import record_stage

        project_id = getattr(self.project, "project_id", "")
        if task.error is not None:
            self._last_subtitle_artifacts = list(task.artifacts)
            record_stage(project_id, "export", "partial" if task.artifacts else "failed",
                         subtitle_files=len(task.artifacts))
            bind_text(self.subtitle_export_status, '字幕导出失败：{value0}', value0=str(task.error))
            return
        artifacts = list(task.artifacts)
        layered = task.layered
        destination_reason = self._subtitle_destination_reason
        self._last_subtitle_artifacts = artifacts
        from .studio_subtitle_export import missing_translation_count
        missing = missing_translation_count(task)      # every format exported by language, not only SRT
        stale = int(getattr(layered, "needs_update_count", 0))
        record_stage(project_id, "export", "partial" if missing or stale else "completed",
                     subtitle_files=len(artifacts), missing_translations=missing, stale_translations=stale)
        self._settings.setValue(
            "subtitle/export_destination", self._selected_subtitle_destination_mode()
        )
        bind_text(self.subtitle_export_status, '已导出并验证 {value0} 个文件 · {destination_reason}', value0=len(artifacts), destination_reason=tr(destination_reason))
        if missing or stale:
            bind_text(self.subtitle_export_status,
                      '已导出并验证 {value0} 个文件 · {destination_reason} · {missing} 条没有译文：译文文件跳过，双语保留原文 · {stale} 条译文需要更新',
                      value0=len(artifacts), destination_reason=tr(destination_reason),
                      missing=missing, stale=stale)
        self.subtitle_open_folder.show()
        self.subtitle_copy_path.show()

    def _open_subtitle_export_folder(self) -> None:
        if not self._last_subtitle_artifacts:
            return
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self._last_subtitle_artifacts[0].path.parent.resolve()))
        )

    def _copy_subtitle_export_paths(self) -> None:
        if not self._last_subtitle_artifacts:
            return
        QApplication.clipboard().setText(
            "\n".join(str(item.path.resolve()) for item in self._last_subtitle_artifacts)
        )
        bind_text(self.subtitle_export_status, '已复制 {value0} 个字幕路径', value0=len(self._last_subtitle_artifacts))

    def _prepare_run_pages(self):
        self._prepare_running()
        if not self._released and not hasattr(self, 'failure_page'):
            self.failure_page = self._failure_page()
            self.pages.addWidget(self.failure_page)

    def _prepare_running(self):
        if self._released or hasattr(self, 'exporting_page'):
            return
        started = time.perf_counter()
        self.exporting_page = self._exporting_page()
        self.pages.insertWidget(1, self.exporting_page)
        for line in self._pending_run_lines:
            self._append_running_log(line)
        self._pending_run_lines.clear()
        self._run_pages_ms = round((time.perf_counter()-started)*1000, 2)

    def _exporting_page(self) -> QWidget:
        from .export_running_page import RunningPage
        page = RunningPage(self, ProcessedFrameView)
        page.set_theme(_workspace_theme())
        return page

    def _append_running_log(self, text):
        if not hasattr(self, 'running_log'):
            self._pending_run_lines.append(text)
            return
        bar = self.running_log.verticalScrollBar()
        position = bar.value()
        follow = position >= bar.maximum()-2
        self.running_log.append(text)
        bar.setValue(bar.maximum() if follow else position)

    @property
    def success_page(self) -> QWidget:
        if self._success_panel is None:
            slot = self._success_slot
            self._success_panel = self._success_page()
            self.pages.insertWidget(self.pages.indexOf(slot), self._success_panel)
            self.pages.removeWidget(slot)
            slot.deleteLater()
            self._success_slot = None
        return self._success_panel

    def _success_page(self) -> QWidget:
        from .export_success import ExportSuccessPanel
        panel = ExportSuccessPanel(self._open_success_video, self._open_success_folder, self._back, self._return_to_settings)
        self.success_name, self.success_meta = panel.name, panel.elapsed
        self.open_video_button, self.open_folder_button = panel.play, panel.reveal
        return panel

    def _failure_page(self) -> QWidget:
        page, layout = QWidget(), QVBoxLayout(); page.setLayout(layout); page.setObjectName("exportFailurePage"); layout.setContentsMargins(60, 60, 60, 60); layout.addStretch(1)
        title = self.failure_title = QLabel("导出失败"); title.setAlignment(Qt.AlignmentFlag.AlignCenter); title.setObjectName("exportFailureTitle"); title.setStyleSheet(emphasis_qss("font-size:29px;font-weight:800")); layout.addWidget(title)
        self.failure_reason = QLabel(); self.failure_reason.setObjectName('exportFailureReason'); self.failure_reason.setAlignment(Qt.AlignmentFlag.AlignCenter); self.failure_reason.setWordWrap(True); layout.addWidget(self.failure_reason)
        self.delivery_choices = QWidget()
        choices = QHBoxLayout(self.delivery_choices)
        choices.addStretch()
        for label, mode in (('智能渲染（精确剪切）', 'smart'), ('完整重新编码', 'full')):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, value=mode: self._choose_delivery(value))
            choices.addWidget(button)
        self.snap_export_range = QPushButton()
        self.snap_export_range.clicked.connect(self._apply_inward_range)
        choices.addWidget(self.snap_export_range)
        choices.addStretch()
        self.delivery_choices.hide()
        layout.addWidget(self.delivery_choices)
        row = QHBoxLayout(); row.addStretch(1)
        back, self.retry_button, self.install_renderer_button, self.details_button = QPushButton("返回设置"), QPushButton("重试"), QPushButton("安装渲染环境"), QToolButton()
        back.clicked.connect(self._return_to_settings); self.retry_button.clicked.connect(self._retry); self.retry_button.setProperty("studioPrimary", True)
        self.install_renderer_button.clicked.connect(self._install_renderer_environment)
        self.install_renderer_button.hide()
        self.cpu_retry_button = QPushButton("改用 CPU 编码…")
        self.cpu_retry_button.clicked.connect(self._prepare_cpu_retry)
        self.cpu_retry_button.hide()
        self.diagnostics_button = QPushButton("打开诊断目录")
        self.diagnostics_button.clicked.connect(self._open_export_diagnostics)
        self.diagnostics_button.hide()
        bind_text(self.details_button, '查看详情'); self.details_button.setCheckable(True); self.details_button.toggled.connect(self._toggle_details)
        self.details_button.setObjectName('exportFailureDetails')
        for button in (back, self.retry_button, self.cpu_retry_button, self.install_renderer_button, self.details_button, self.diagnostics_button): row.addWidget(button)
        row.addStretch(1); layout.addLayout(row)
        self.details = QTextEdit(); self.details.setReadOnly(True); self.details.setMaximumSize(900, 220); self.details.hide(); layout.addWidget(self.details, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1); return page

    def _duration_ms(self) -> int:
        return max(0, timeline_duration_ms(self.project))

    def _load_cover(self) -> None:
        from .audio_export_ui import is_audio
        if is_audio(self): return
        if self.project_path:
            cover = self.project_path.parent / "preview" / "project-cover.jpg"
            if cover.is_file(): self.preview.setPixmap(QPixmap(str(cover)).scaled(960, 540, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _preview_position_changed(self, seconds: float) -> None:
        if self._running or self.preview_scrub.isSliderDown(): return
        value = round(float(seconds) * 1000)
        host = self.parentWidget()
        if getattr(host,'_playback_mode','source') == 'mapped':
            from ..timeline.studio_sequence_mapper import source_to_timeline
            mapped = source_to_timeline(sequence_of(self.project),value,
                segment=host._mapped_sequence_segment())
            if mapped is None:return
            value = mapped.timeline_ms
        value = max(0, min(self._duration_ms(), value))
        self.preview_scrub.setValue(value); self.preview_time.setText(_clock(value, True))
        if hasattr(self, 'output_layout_preview'):
            self.output_layout_preview.set_time(value)

    def _preview_state_changed(self, paused: bool) -> None:
        # A round accent button: the icon shows the action, the name says it.
        install_themed_icon(self.preview_play_button, "fa5s.play" if paused else "fa5s.pause", "on_accent")
        label = '播放' if paused else '暂停'
        bind_text(self.preview_play_button, label, property='accessibleName')
        bind_text(self.preview_play_button, label, property='toolTip')

    def _toggle_preview(self) -> None:
        callback = getattr(self.parentWidget(), "_toggle_playback", None)
        if callable(callback): callback()

    def _scrub_preview(self) -> None:
        self._seek_preview(self.preview_scrub.value())

    def _seek_preview(self, milliseconds: int) -> None:
        callback = getattr(self.parentWidget(), "_seek", None)
        if callable(callback): callback(max(0, int(milliseconds)) / 1000.0)
        self.preview_time.setText(_clock(milliseconds, True))
        if hasattr(self, 'output_layout_preview'):
            self.output_layout_preview.set_time(milliseconds)

    def _set_in(self) -> None:
        if self._running or self.pages.currentWidget() is not self.setup_page: return
        self.project_range_bar.mark(0)

    def _set_out(self) -> None:
        if self._running or self.pages.currentWidget() is not self.setup_page: return
        self.project_range_bar.mark(1)

    def open_outputs(self):
        if self._released:
            return
        self.page.finish_setup()
        from .output_collection import Collection
        from .output_collection_ui import OutputPanel
        from .output_delivery import StudioDelivery
        from ..projects.project_range import validated_range
        from ..projects.project_snapshot import document_snapshot
        from ..projects.unified_background import capture_background
        from ..projects.unified_document import attached

        try:
            validated_range(self.project)
            if not self.project_path or not self.directory.text().strip():
                raise ValueError("请先保存工程并选择交付目录")
            page = self._version_page
            if attached(self.project) is None:
                project = document_snapshot(self.project)
            else:
                revision = capture_background(page, self.project,
                    getattr(getattr(self.project, "_studio_state_runtime", None), "revision", 0))
                project = SubtitleProject.from_dict(revision.resolve().to_payload(), owned=True)
            sidecar = self.project_path.with_name(self.project_path.name + ".outputs.json")
            book = Collection(project, sidecar, follow_revision=True)
            folder = Path(self.directory.text().strip()).expanduser().resolve()
            settings = self._render_settings(commit=False)
            if settings.output_kind != "video":
                raise ValueError("请先切换到视频导出")
            book.initial_settings = dict(bitrate=settings.bitrate_kbps, audio=settings.audio_codec!="none",
                                         width=settings.width or project.media.width or 1920,
                                         height=settings.height or project.media.height or 1080)
            delivery = StudioDelivery(self.project_path, self.ffmpeg, settings,
                                      int(self.parallel_segments.currentData() or 0),
                                      self.delivery_mode.currentData(), self._requires_encoding())
            # A cold capability scan may resolve Auto differently on the next
            # opening. Keep the user's request separate from execution details.
            selector = getattr(self, "encoder", None)
            if (selector is not None and selector.currentData() == "auto" and settings.codec == "h264"
                    and settings.quality_mode in ("cq", "crf")):
                delivery.auto_quality_request = (
                    settings.encoder, settings.quality_mode, settings.quality, settings.preset,
                    int(self.quality_value.value()), str(self.encoder_preset.currentData() or "balanced"))
            panel = OutputPanel(book, self.ffmpeg, folder, delivery, page=page)
            panel.initial_range = self.in_ms, min(self.out_ms, project.media.duration_ms)
            from .output_review_ui import revision
            panel.review_revision = revision(page)
            panel.review_requested.connect(self._open_output_review)
            panel.setObjectName("studioOutputCollection")
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(panel)
            back = QPushButton(tr("返回导出设置"))
            def leave():
                self._close_output_review()
                if panel.worker or panel._dirty() or panel.text.text():
                    panel.note.setText(tr("请先完成交付或处理未应用修改"))
                    return
                self.pages.setCurrentWidget(self.setup_page)
                self.pages.removeWidget(scroll)
                self.outputs_panel = None
                scroll.deleteLater()
            back.clicked.connect(leave)
            panel.layout().insertWidget(0, back)
            panel.return_button = back
            self.outputs_panel = panel
            self.pages.addWidget(scroll)
            self.pages.setCurrentWidget(scroll)
            return panel
        except Exception as exc:
            self._show_failure(str(exc))

    def _open_output_review(self):
        from .output_review_ui import OutputReview
        panel = self.outputs_panel
        if panel.worker or not panel.book.active or getattr(self, "_output_review", None) is not None:
            return
        preview = self._preview_widget
        if preview is not None:
            preview.set_paused(True)
        self._output_return_page = self.pages.currentWidget()
        self._output_review = view = OutputReview(self, panel)
        view.setObjectName("studioOutputReview")
        view.returned.connect(self._close_output_review)
        self.pages.addWidget(view)
        self.pages.setCurrentWidget(view)

    def _close_output_review(self):
        view = getattr(self, "_output_review", None)
        if view is None:
            return
        self._output_review = None
        view.release()
        self.pages.setCurrentWidget(self._output_return_page)
        self.pages.removeWidget(view)
        self._output_return_page = None
        view.deleteLater()

    def _clear_range(self) -> None:
        from ..projects.project_range import set_range
        set_range(self.project,None,None,getattr(self.parentWidget(),'undo_stack',None))
        self._update_range()

    @property
    def in_ms(self):
        from ..projects.project_range import effective_range
        return effective_range(self.project)[0]

    @property
    def out_ms(self):
        from ..projects.project_range import effective_range
        return effective_range(self.project)[1]

    def _update_range(self, *_args) -> None:
        if not hasattr(self, "preview_scrub"): return
        from ..projects.project_range import range_points, validated_range
        points = range_points(self.project)
        mode = 'all' if points == (None,None) else 'in_out'
        from PySide6.QtCore import QSignalBlocker
        with QSignalBlocker(self.export_range):
            self.export_range.setCurrentIndex(self.export_range.findData(mode))
        start, end = self.in_ms, self.out_ms
        self.preview_scrub.set_range_points(start, end)
        error = ''
        try:validated_range(self.project)
        except ValueError as exc:error=str(exc)
        if error:
            bind_text(self.range_label, error)
        else:
            bind_text(self.range_label, '入点 {start}  →  出点 {end} · 时长 {duration}', start=_clock(start, True), end=_clock(end, True), duration=_clock(end-start, True))
        choice = getattr(self, "export_range_choice", None)
        if choice is not None:
            choice.sync()
        for name in ('queue_button','export_button'):
            button=getattr(self,name,None)
            if button is not None:button.setEnabled(not error and not self.page.pending)
        self._target_changed()

    def _range_mode_changed(self, *_args):
        if not hasattr(self,'project_range_bar'):return
        if self.export_range.currentData() == 'all':self._clear_range()
        else:self._update_range()

    def _refresh_encoders(self, available):
        self._capabilities = available
        self._product_presets = visible_product_presets(self.ffmpeg, available)
        if self._released:
            return
        if self.page.pending:
            if hasattr(self, 'picture_card'):
                self._reload_preset_combo()
                self._apply_codec_capabilities()
            return
        selected = self.encoder.currentData()
        from PySide6.QtCore import QSignalBlocker
        with QSignalBlocker(self.encoder):
            self._populate_encoders()
            self.encoder.setCurrentIndex(max(0, self.encoder.findData(selected)))
        self._reload_preset_combo()
        self._apply_codec_capabilities()
        self._encoder_changed()
        if selected and selected != 'auto' and self.encoder.findData(selected) < 0:
            self._cpu_retry = None
            bind_text(self.actual_encoder_hint, '上次编码器当前不可用，已回退到自动选择。')

    def _populate_encoders(self, *, requested=None) -> None:
        if not hasattr(self, "encoder"): return
        # Cache-only: the capability scan runs in the background and the
        # render worker does the authoritative probe at export time.
        choices = encoder_choices_from_snapshot(
            self._capabilities, str(self.codec.currentData() or "h264")
        ) or []
        if self._capabilities is None:
            # An unfinished scan is not evidence that the explicitly saved
            # encoder is unavailable. The worker must still verify it.
            from .studio_render import VIDEO_ENCODERS
            wanted = requested or self._saved_export_preferences.get('encoder')
            if wanted in VIDEO_ENCODERS.get(str(self.codec.currentData() or "h264"), ()) and wanted not in choices:
                choices = [*choices, wanted]
        if [self.encoder.itemData(i) for i in range(self.encoder.count())] == ["auto", *choices]:
            return
        self.encoder.clear()
        self.encoder.addItem("自动", "auto")
        for choice in choices:
            self.encoder.addItem(encoder_label(choice), choice)

    def _resolved_encoder(self) -> str:
        codec = str(self.codec.currentData() or "h264")
        selected = str(self.encoder.currentData() or "auto")
        if selected != "auto":
            return selected
        # Cache-only hint resolution: encoder_choices would probe FFmpeg
        # synchronously on the UI thread when the cache is cold.
        choices = encoder_choices_from_snapshot(self._capabilities, codec) or []
        software = {"h264": "libx264", "hevc": "libx265", "av1": "libaom-av1"}[codec]
        # 2026-10-28 (users: burning is slow and unsteady): "auto" took the
        # software encoder whenever it existed. The HEVC / AV1 presets are only
        # offered when a hardware encoder exists, yet ran libx265 / libaom-av1;
        # H.264 never used a verified NVENC. Now: the capability order
        # (hardware first, only encoders whose test encode passed; SVT-AV1
        # before libaom). H.264 takes NVENC only: measured on real 1080p60
        # game footage it is 2-4.6x faster than x264 medium at the same SSIM
        # (AUTO_NVENC_CQ_OFFSET). A hardware failure still falls back to software.
        # 2026-11-22 (user: no NVIDIA card or an older driver means no GPU at
        # all): H.264 used to skip Quick Sync / AMF, so those machines always
        # burned on the CPU. Every encoder in the list passed a real test
        # encode, so take the first hardware one (NVENC, Quick Sync, AMF,
        # Media Foundation); software only when none passed.
        if not choices:
            return software
        return next((name for name in choices if not name.startswith("lib")), choices[0])

    def _encoder_changed(self, *_args) -> None:
        if _args:
            self._cpu_retry = None
        if not hasattr(self, "rate_control"):
            return
        encoder = self._resolved_encoder()
        friendly = encoder_label(encoder)
        bind_text(self.actual_encoder_hint, '完整编码时使用 {friendly}', friendly=friendly)
        previous = str(self.rate_control.currentData() or "")
        # The short words stand side by side; CRF and CQ are named on the number they set.
        choices = (
            (("恒定质量", "crf"), ("目标码率", "target"), ("限制码率", "limited"))
            if encoder.startswith("lib")
            else (("恒定质量", "cq"), ("可变码率", "vbr"), ("恒定码率", "cbr"))
        )
        if tuple(self.rate_control.itemData(i) for i in range(self.rate_control.count())) != tuple(
                value for _, value in choices):
            from PySide6.QtCore import QSignalBlocker
            with QSignalBlocker(self.rate_control):
                self.rate_control.clear()
                for label, value in choices:
                    self.rate_control.addItem(label, value)
                self.rate_control.setCurrentIndex(max(0, self.rate_control.findData(previous)))
        self._rate_control_changed()

    def _rate_control_changed(self, *_args) -> None:
        if not hasattr(self, "rate_control"):
            return
        if _args:
            self._mark_custom_export()
        mode = str(self.rate_control.currentData() or "crf")
        quality_visible = mode in {"crf", "cq"}
        bitrate_visible = mode in {"target", "limited", "vbr", "cbr"}
        max_visible = mode in {"limited", "vbr"}
        bind_text(self.quality_value_label, "{name}，越小越清晰", name="CRF" if mode == "crf" else "CQ")
        self.quality_value_label.setVisible(quality_visible); show_field(self.quality_value, quality_visible)
        (bind_text(self.bitrate_label, '码率') if mode == 'cbr' else bind_text(self.bitrate_label, '目标码率'))
        self.bitrate_label.setVisible(bitrate_visible); show_field(self.bitrate, bitrate_visible)
        self.max_bitrate_label.setVisible(max_visible); show_field(self.max_bitrate, max_visible)
        # The mode list is refilled with signals blocked: show the pick.
        if hasattr(self, "rate_control_choice"):
            self.rate_control_choice.rebuild()
        if hasattr(self, "page"):
            self.page.arrange_encoding()
        self._target_changed()

    def _mark_custom_export(self) -> None:
        if self._updating_export_controls:
            return
        if hasattr(self, 'quality'):
            self.quality.setCurrentIndex(max(0, self.quality.findData('custom')))
        if hasattr(self, 'preset'):
            previous = self.preset.blockSignals(True)
            self.preset.setCurrentIndex(max(0, self.preset.findData('custom')))
            self.preset.blockSignals(previous)
            if hasattr(self, 'preset_chips'):
                self.preset_chips.sync()

    def _manual_encoding_changed(self, *_args) -> None:
        self._mark_custom_export()
        self._target_changed()

    def _commit_export_fields(self) -> None:
        # QSpinBox's editor can hold a newer value than value() until focus leaves.
        for name in ('quality_value', 'bitrate', 'max_bitrate', 'custom_resolution_width',
                     'custom_resolution_height', 'custom_fps', 'gop'):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.interpretText()

    def _apply_codec_capabilities(self) -> None:
        cached = self._capabilities
        if not cached: return
        available = cached.get("available_by_codec", {})
        for index in range(self.codec.count()):
            codec = str(self.codec.itemData(index))
            if not available.get(codec, []):
                set_choice_enabled(self.codec, index, False)
                self.codec.setItemData(index, str(tr('当前 FFmpeg / GPU 不支持')), Qt.ItemDataRole.ToolTipRole)

    def _codec_changed(self, *_args) -> None:
        self._cpu_retry = None
        if self.extension.currentData() == "webm" and self.codec.currentData() != "av1":
            self.codec.setCurrentIndex(self.codec.findData("av1")); return
        if self.extension.currentData() == "mov" and self.codec.currentData() == "av1": self.codec.setCurrentIndex(self.codec.findData("h264")); return
        self._populate_encoders(); self._encoder_changed(); self._target_changed()

    def _container_changed(self, *_args) -> None:
        if getattr(getattr(self, 'page', None), 'pending', False):
            return
        from .audio_export_ui import is_audio
        if is_audio(self):
            self.audio_delivery.update_settings(); return
        if self.extension.currentData() == "webm":
            self.codec.setCurrentIndex(self.codec.findData("av1"))
            self.audio.setCurrentIndex(self.audio.findData("aac"))
        if self.extension.currentData() == "mov" and self.codec.currentData() == "av1": self.codec.setCurrentIndex(self.codec.findData("h264"))
        self._target_changed()

    def _audio_changed(self, *_args) -> None:
        visible = self.audio.currentData() == "aac"; show_field(self.audio_bitrate, visible); self.audio_bitrate_label.setVisible(visible); self._target_changed()

    def _resolution_changed(self, *_args) -> None:
        custom = (self.resolution.currentData() or (0, 0))[0] < 0
        self.custom_resolution_width.setVisible(custom); self.custom_resolution_height.setVisible(custom); self.custom_resolution_separator.setVisible(custom); self.custom_resolution_label.setVisible(custom)
        self.custom_resolution_host.setVisible(custom)
        self._target_changed()

    def _fps_changed(self, *_args) -> None:
        custom = float(self.fps.currentData() or 0.0) < 0
        show_field(self.custom_fps, custom); self.custom_fps_label.setVisible(custom); self._target_changed()

    def _preset_catalog(self) -> list[dict]:
        return [*self._product_presets, *self._user_presets]

    def _reload_preset_combo(self, *, keep: str | None = None) -> None:
        current = keep or (str(self.preset.currentData() or "") if hasattr(self, "preset") else "")
        self.preset.blockSignals(True)
        self.preset.clear()
        for item in self._preset_catalog():
            self.preset.addItem(str(item.get("label") or item.get("id")), str(item.get("id")))
            if self._capabilities is None and str(item.get('requires', '')).endswith('-hw'):
                row = self.preset.count() - 1
                set_choice_enabled(self.preset, row, False)
                self.preset.setItemData(row, str(tr('尚未检测到可用的硬件编码器')), Qt.ItemDataRole.ToolTipRole)
        index = self.preset.findData(current)
        self.preset.setCurrentIndex(max(0, index))
        self.preset.blockSignals(False)
        if hasattr(self, "preset_chips"):
            self.preset_chips.sync()

    def _preset_payload(self, preset_id: str) -> dict | None:
        return next((item for item in self._preset_catalog() if str(item.get("id")) == preset_id), None)

    def _capture_export_preset(self, preset_id: str, label: str) -> dict:
        self._commit_export_fields()
        resolution = self.resolution.currentData() or (0, 0)
        return {
            "id": preset_id,
            "label": label,
            "container": str(self.extension.currentData() or "mp4"),
            "codec": str(self.codec.currentData() or "h264"),
            "encoder": str(self.encoder.currentData() or "auto"),
            "quality_mode": str(self.rate_control.currentData() or "cq"),
            "quality": int(self.quality_value.value()),
            "bitrate_kbps": int(self.bitrate.value()),
            "max_bitrate_kbps": int(self.max_bitrate.value()),
            "custom_resolution_width": self.custom_resolution_width.value(),
            "custom_resolution_height": self.custom_resolution_height.value(),
            "custom_fps": self.custom_fps.value(),
            "preset_speed": str(self.encoder_preset.currentData() or "balanced"),
            "resolution": list(resolution) if isinstance(resolution, (list, tuple)) else [0, 0],
            "fps": float(self.fps.currentData() or 0.0),
            "audio_codec": str(self.audio.currentData() or "copy"),
            "audio_bitrate_kbps": int(self.audio_bitrate.currentData() or 192),
            "user": True,
        }

    def _apply_preset_payload(self, payload: dict) -> None:
        if not hasattr(self, "encoder"):
            return
        self._updating_export_controls = True
        try:
            self._apply_preset_controls(payload)
        finally:
            self._updating_export_controls = False
        self._target_changed()

    def _apply_preset_controls(self, payload: dict) -> None:
        self.extension.setCurrentIndex(max(0, self.extension.findData(payload.get("container", "mp4"))))
        self.codec.setCurrentIndex(max(0, self.codec.findData(payload.get("codec", "h264"))))
        encoder = str(payload.get("encoder") or "auto")
        self._populate_encoders(requested=encoder)
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(encoder)))
        quality = int(payload['quality']) if payload.get('quality') is not None else 20
        if quality <= 17:
            self.quality.setCurrentIndex(max(0, self.quality.findData("high")))
        elif quality >= 26:
            self.quality.setCurrentIndex(max(0, self.quality.findData("size")))
        else:
            self.quality.setCurrentIndex(max(0, self.quality.findData("recommended")))
        if str(payload.get("id")) == "custom" or payload.get("user"):
            self.quality.setCurrentIndex(max(0, self.quality.findData("custom")))
        self.quality_value.setValue(quality)
        mode = str(payload.get('quality_mode') or 'cq')
        if self._resolved_encoder().startswith('lib') and mode == 'cq':
            mode = 'crf'
        index = self.rate_control.findData(mode)
        if index >= 0:
            self.rate_control.setCurrentIndex(index)
        if payload.get("bitrate_kbps"):
            self.bitrate.setValue(int(payload["bitrate_kbps"]))
        if payload.get('max_bitrate_kbps'):
            self.max_bitrate.setValue(int(payload['max_bitrate_kbps']))
        resolution = tuple(payload.get('resolution') or (0, 0))
        resolution_index = next((i for i in range(self.resolution.count())
            if tuple(self.resolution.itemData(i) or ()) == resolution), -1)
        if resolution_index < 0 and len(resolution) == 2 and min(resolution) > 0:
            resolution_index = next(i for i in range(self.resolution.count())
                if tuple(self.resolution.itemData(i) or ()) == (-1, -1))
            self.custom_resolution_width.setValue(int(resolution[0]))
            self.custom_resolution_height.setValue(int(resolution[1]))
        self.resolution.setCurrentIndex(max(0, resolution_index))
        for name in ('custom_resolution_width', 'custom_resolution_height', 'custom_fps'):
            if name in payload:
                getattr(self, name).setValue(int(payload[name]))
        speed = str(payload.get("preset_speed") or "balanced")
        self.encoder_preset.setCurrentIndex(max(0, self.encoder_preset.findData(speed)))
        fps = float(payload.get("fps") or 0.0)
        self.fps.setCurrentIndex(max(0, self.fps.findData(fps)))
        self.audio.setCurrentIndex(max(0, self.audio.findData(payload.get("audio_codec", "copy"))))

    def _preset_changed(self, *_args) -> None:
        if not hasattr(self, "encoder"):
            return
        preset_id = str(self.preset.currentData() or "recommended")
        payload = self._preset_payload(preset_id)
        if payload and preset_id != "custom":
            self._apply_preset_payload(payload)
        self._target_changed()

    def _save_current_preset(self) -> None:
        preset_id = str(self.preset.currentData() or "")
        payload = self._preset_payload(preset_id)
        if not payload or not payload.get("user"):
            self._save_preset_as()
            return
        presets = load_user_presets()
        updated = self._capture_export_preset(preset_id, str(payload.get("label") or preset_id))
        presets = [updated if item.get("id") == preset_id else item for item in presets]
        save_user_presets(presets)
        self._user_presets = presets
        bind_text(self.status, '已保存导出预设')

    def _save_preset_as(self) -> None:
        name, ok = QInputDialog.getText(self, tr('另存为导出预设'), tr('预设名称'))
        if not ok or not str(name).strip():
            return
        label = str(name).strip()
        preset_id = f"user-{abs(hash(label)) % 10_000_000}"
        presets = load_user_presets()
        presets.append(self._capture_export_preset(preset_id, label))
        save_user_presets(presets)
        self._user_presets = presets
        self._reload_preset_combo(keep=preset_id)
        bind_text(self.status, '已另存为「{label}」', label=label)

    def _delete_user_preset(self) -> None:
        preset_id = str(self.preset.currentData() or "")
        payload = self._preset_payload(preset_id)
        if not payload or not payload.get("user"):
            bind_text(self.status, '只能删除自定义预设')
            return
        presets = [item for item in load_user_presets() if item.get("id") != preset_id]
        save_user_presets(presets)
        self._user_presets = presets
        self._reload_preset_combo(keep="recommended")
        self._preset_changed()

    def _quality_changed(self, *_args) -> None:
        selected = str(self.quality.currentData() or 'recommended')
        custom = selected == "custom"
        if not custom and hasattr(self, 'rate_control') and not self._updating_export_controls:
            self._updating_export_controls = True
            try:
                mode = 'target' if selected == 'size' else ('crf' if self._resolved_encoder().startswith('lib') else 'cq')
                self.rate_control.setCurrentIndex(max(0, self.rate_control.findData(mode)))
                self.quality_value.setValue({'very_high':16, 'high':18, 'recommended':20, 'size':28}[selected])
            finally:
                self._updating_export_controls = False
        if custom and hasattr(self, "encoding_card"):
            QTimer.singleShot(0, self, lambda: self.settings_scroll.ensureWidgetVisible(self.encoding_card, 0, 0))
        self._target_changed()

    def _open_subtitle_issues(self, error=None):
        from .export_issues_ui import show_export_issues
        page = self.parentWidget()
        if page is None or not hasattr(page, 'session'): return
        if self._preflight and not isinstance(error, Exception):
            if self._preflight.pending:
                return
            error = self._preflight.error
            if not error and self._preflight_issues:
                from .export_issues import ExportPreflightError
                error = ExportPreflightError(self._preflight_issues)
        show_export_issues(page, error=error if isinstance(error, Exception) else None,
            scope=dict(start_ms=self.in_ms, end_ms=self.out_ms),
            continue_callback=lambda: page._open_render_dialog(skip_preflight=True))

    def _target_changed(self, *_args) -> None:
        if self._released or self._updating_export_controls:
            return
        if not hasattr(self, "status"): return
        self.status.setText(str(self.export_target().full_path))
        if self.page.pending:
            return
        checked = effective = None
        if self._preflight is not None:
            if not hasattr(self, '_plan_preview'):
                return  # Setup still assembling controls. _update_range follows.
            effective = self._render_settings(commit=False)
            checked = self._preflight.select(effective)
            if checked is None:
                return
            from .export_setup_page import tell_issues
            if self.page.subtitles is not None:
                tell_issues(self.page.subtitles.issues, len(checked.issues))
            tell_issues(self.subtitle_issues_button, len(checked.issues))
        duration = self.out_ms - self.in_ms if self.export_range.currentData() == "in_out" else self._duration_ms()
        from .audio_export_ui import is_audio
        if is_audio(self):
            settings = self.audio_delivery.settings()
            self._effective_export_settings = settings
            self.renderer_badge.setText(tr('工程音频'))
            bind_text(self.summary, listed([self.extension.currentText(), self.audio_delivery.rate.currentText(),
                self.audio_delivery.channels.currentText(), tr('导出时长 {duration}', duration=_clock(duration))]))
            if hasattr(self, 'filename_extension'): self.filename_extension.setText('.'+str(self.extension.currentData()))
            self.estimated_size.setText(tr('只处理工程音轨，不渲染影片与字幕'))
            return
        resolution = self.resolution.currentData() or (0, 0)
        if resolution[0] < 0: resolution = (self.custom_resolution_width.value(), self.custom_resolution_height.value())
        resolution_text = f"{resolution[0]} × {resolution[1]}" if resolution[0] > 0 else (f"{self.project.media.width} × {self.project.media.height}" if self.project.media.width else "跟随源视频")
        fps_text = f"{self.custom_fps.value()} fps" if float(self.fps.currentData() or 0.0) < 0 else self.fps.currentText()
        effective = effective or self._render_settings(commit=False)
        self._effective_export_settings = effective
        if effective.quality_mode == 'cq':
            if self.quality_value.value() != effective.quality:
                bind_text(self.quality_value_label, '折算后 CQ {value}', value=effective.quality)
            else:
                bind_text(self.quality_value_label, '{name}，越小越清晰', name='CQ')
        if checked:
            frozen = checked.preview
        else:
            frozen, self._preflight_issues = self._layout_of(effective)
        if not checked and hasattr(self, 'subtitle_issues_button'):
            from .export_setup_page import tell_issues
            tell_issues(self.subtitle_issues_button, len(self._preflight_issues))
        self._output_layout_project = frozen
        if hasattr(self, 'output_layout_preview'):
            canvas = getattr(frozen, '_output_canvas', {})
            width, height = canvas.get('output', (1920, 1080))
            self.output_layout_preview.setVisible(bool(canvas.get('relayout')))
            if canvas.get('relayout'):
                self.output_layout_preview.set_project(frozen, width, height, self.preview_scrub.value())
            else:
                self.output_layout_preview.clear_view()
        advanced = checked.advanced if checked else project_requires_advanced(frozen)
        subtitle_text = tr('烧录 {count} 条字幕', count=len(frozen.cues)) if frozen.cues else tr('不烧录字幕')
        route = ("字幕样式：合成烧录" if advanced else "普通字幕：直接烧录") if frozen.cues else tr('无字幕处理')
        self.renderer_badge.setProperty("rendererKind", "advanced" if advanced else "native")
        self.renderer_badge.style().unpolish(self.renderer_badge)
        self.renderer_badge.style().polish(self.renderer_badge)
        bind_text(self.renderer_badge, route)
        mode_text = (f'{effective.quality_mode.upper()} {effective.quality}' if effective.quality_mode in {'crf', 'cq'}
                     else f'{tr(self.rate_control.currentText())} {effective.bitrate_kbps} kbps')
        bind_text(self.summary, listed([tr(self.codec.currentText()), tr(resolution_text), tr(fps_text), mode_text, subtitle_text,
                                     tr('导出时长 {duration}', duration=_clock(duration))]))
        if hasattr(self, "filename_extension"):
            self.filename_extension.setText("." + str(self.extension.currentData() or "mp4"))
        audio_rate = int(self.audio_bitrate.currentData() or 0) if self.audio.currentData() == "aac" else 0
        if effective.quality_mode in {'crf', 'cq'}:
            bind_text(self.estimated_size, '文件大小随画面复杂度变化')
        else:
            size = max(1, round((effective.bitrate_kbps + audio_rate) * duration / 8000000))
            bind_text(self.estimated_size, '约 {size} MB', size=size)
            bind_text(self.estimated_size, '预计文件大小：~{value0} MB（十进制，音频复制及封装另计）', property='toolTip', value0=size)
        # Estimates are arithmetic only. The worker checks the real volumes before encoding.
        from .export_delivery_status import capacity, estimate
        from .export_checkpoints import unavailable_reason
        draft = RenderJob("", "", "", effective, duration_seconds=duration/1000,
                          direct_video_graph={"width": self.project.media.width, "height": self.project.media.height},
                          export_context={"delivery_mode": self.delivery_mode.currentData()})
        output_bytes, cache_bytes = estimate(draft)
        estimate_text = tr("预留约 {amount}", amount=capacity(output_bytes+cache_bytes))
        detail = tr("输出和临时文件约 {size}", size=capacity(output_bytes))
        if cache_bytes:
            detail += tr("，另需断点缓存约 {size}", size=capacity(cache_bytes))
        reason = unavailable_reason(draft) if effective.incremental else ""
        initial = self.estimated_size.text()
        self.estimated_size.setText(estimate_text + " · " + initial)
        self.estimated_size.setToolTip("\n".join(filter(None, (detail, initial, reason))))
        bind_text(self.incremental, ('不能续算 · ' + reason) if reason else '断点续算与增量重导出 · 复用已验证的段')
        hints = {"recommended":"推荐：适合普通上传", "high":"高质量：更高码率，文件较大", "very_high":"极高质量：适合存档", "size":"体积优先：更小文件", "custom":"自定义：使用高级参数"}
        bind_text(self.quality_hint, hints.get(str(self.quality.currentData()), ""), property="toolTip")
        if checked and not self._preflight.ready:
            bind_text(self.delivery_summary, '请先处理导出问题')
        elif hasattr(self, '_plan_preview'):
            self._plan_preview.schedule(frozen, effective)
        if self.delivery_mode.currentData() == 'rescue':
            bind_text(self.delivery_mode, '另开救援窗口，只读已保存工程，使用救援窗口所示的固定参数。', property='toolTip')
        elif self.delivery_mode.currentData() == 'rust':
            bind_text(self.delivery_mode, '只用快速引擎，无法保留效果或参数时停止并说明原因。', property='toolTip')
        elif self.delivery_mode.currentData() != 'full':
            if frozen.cues:
                hint = '完整编码 · 烧录字幕'
            elif self._requires_encoding() or effective.codec not in ('h264', 'hevc') or effective.container not in ('mp4', 'mkv'):
                hint = '完整编码 · 输出参数'
            else:
                hint = '优先复制视频 · 开始时核验剪切点与音轨'
            bind_text(self.delivery_mode, hint, property='toolTip')
        else:
            bind_text(self.delivery_mode, '按所选参数编码完整视频', property='toolTip')
        if self.page.subtitles is not None and not self.page.subtitles.isHidden():
            self.page.subtitles.refresh()           # the same name, and the same problems

    def _layout_of(self, effective):
        """The captions laid out for these settings, and what is wrong with them.

        For looking only: ``_start`` and ``_job`` always read the project again and check it. A file
        name, a codec or a bit rate changes neither, so typing them must not read the project.
        """
        from ..projects.studio_runtime_state import state_for
        from .export_issues import export_issues
        from .export_timeline import export_project_snapshot
        state = state_for(self.project)
        attrs = vars(self.project)
        key = (id(self.project), state.revision, state.commit_count, id(attrs.get('_caption_revision')),
               id(attrs.get('_edit_sequence_runtime')), self.in_ms, self.out_ms, self.burn_captions.isChecked(),
               punctuation_override(self.project, self.burn_plain.isChecked()),
               effective.width or self.project.media.width, effective.height or self.project.media.height)
        held = getattr(self, '_layout_held', None)
        if held is not None and held[0] == key:
            return held[1:]
        issues = export_issues(self.project, start_ms=self.in_ms, end_ms=self.out_ms)
        frozen = export_project_snapshot(self.project, check_integrity=False, start_ms=self.in_ms, end_ms=self.out_ms,
                                         render_only=True, burn=self.burn_captions.isChecked(),
                                         punctuation_mode=key[-3], width=key[-2], height=key[-1])
        self._layout_held = key, frozen, issues
        return frozen, issues

    def export_target(self) -> ExportTarget:
        directory = Path(self.directory.text().strip() or self.project.media.path).expanduser()
        from .export_preferences import output_basename
        base = output_basename(self.filename.text().strip() or Path(self.project.media.path).stem,
                               self.filename_prefix.text(), self.filename_suffix.text())
        if hasattr(self, 'complete_name_preview'):
            self.complete_name_preview.setText(base + '.' + str(self.extension.currentData() or 'mp4'))
        return ExportTarget(directory, base, str(self.extension.currentData() or "mp4"))

    def _restore_export_preferences(self):
        self._updating_export_controls = True
        try:
            self._restore_export_controls()
        finally:
            self._updating_export_controls = False
        self._target_changed()

    def _restore_export_controls(self):
        values = self._saved_export_preferences
        if not values:
            self._preset_changed()
            return
        # Restore dependency owners first, then encoder-dependent fields.
        for name in ('extension', 'codec', 'encoder', 'quality', 'rate_control', 'resolution', 'fps',
                     'audio', 'audio_bitrate', 'encoder_preset', 'profile', 'level', 'pixel_format', 'preset'):
            if name not in values:
                continue
            widget = getattr(self, name)
            if name == 'resolution':
                raw = values[name]
                # Old/invalid combo state can have been saved as null. Keep
                # the current valid default instead of throwing in a Qt slot.
                if not isinstance(raw, (list, tuple)) or len(raw) != 2:
                    continue
                value = tuple(raw)
                index = next((i for i in range(widget.count())
                    if isinstance(widget.itemData(i), (list, tuple)) and tuple(widget.itemData(i)) == value), -1)
            else:
                value = values[name]
                index = widget.findData(value)
            if index >= 0:
                blocked = widget.blockSignals(name == 'preset')
                widget.setCurrentIndex(index)
                widget.blockSignals(blocked)
            elif name == 'encoder':
                bind_text(self.actual_encoder_hint, '上次编码器当前不可用，已回退到自动选择。')
        for name in ('quality_value','bitrate','max_bitrate','custom_resolution_width','custom_resolution_height','custom_fps','gop'):
            if name in values:
                getattr(self, name).setValue(int(values[name]))
        if self.level.currentData() or self.gop.value():
            self.expert_button.setChecked(True)         # a number that counts is not hidden
        self._target_changed()

    def _confirm_export_preferences(self):
        from .audio_export_ui import is_audio
        if is_audio(self): return
        self._commit_export_fields()
        self._confirm_affixes()
        values = {name: getattr(self,name).currentData() for name in (
            'extension','codec','encoder','quality','rate_control','resolution','fps','audio','audio_bitrate',
            'encoder_preset','profile','level','pixel_format','preset')}
        values.update({name: getattr(self,name).value() for name in (
            'quality_value','bitrate','max_bitrate','custom_resolution_width','custom_resolution_height','custom_fps','gop')})
        values.update(prefix=self.filename_prefix.text(), suffix=self.filename_suffix.text(), directory=self.directory.text())
        self._settings.setValue('render/preferences_v1', json.dumps(values, ensure_ascii=False))
        self._settings.setValue('render/export_suffix', values['suffix'])
        self._settings.setValue('render/last_export_directory', values['directory'])
        self._settings.setValue('render/preset', values['preset'])
        self._settings.sync()

    def _save_affix_preferences(self):
        values = dict(prefix=self.filename_prefix.currentText(), suffix=self.filename_suffix.currentText(),
                      prefix_history=self.filename_prefix.history(), suffix_history=self.filename_suffix.history(),
                      base=self.filename.text(), base_source=self._filename_source)
        self._settings.setValue('render/affixes_v1', json.dumps(values, ensure_ascii=False))
        self._settings.sync()

    def _confirm_affixes(self):
        self.filename_prefix.confirm()
        self.filename_suffix.confirm()

    def closeEvent(self, event):
        from .foreground_export_leave import prepare_to_leave
        if not prepare_to_leave(self):
            event.ignore()
            return
        task = getattr(self, '_subtitle_task', None)
        if task is not None:
            task.cancel.set()
            self._subtitle_poll.stop()
            self._subtitle_task = None
        self.release_preview()
        super().closeEvent(event)

    def _choose_directory(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr('选择导出目录'), self.directory.text())
        if path: self.directory.setText(path)

    def _render_settings(self, *, commit=True) -> RenderSettings:
        from .audio_export_ui import is_audio
        if is_audio(self): return self.audio_delivery.settings()
        if commit:
            self._commit_export_fields()
        codec, encoder = str(self.codec.currentData() or "h264"), self._resolved_encoder()
        # Presets update visible controls; the visible mode owns execution.
        quality = self.quality_value.value()
        rate_mode = str(self.rate_control.currentData() or ('crf' if encoder.startswith('lib') else 'cq'))
        if (str(self.encoder.currentData() or "auto") == "auto" and codec == "h264"
                and encoder.endswith(AUTO_HARDWARE_CQ_OFFSET_SUFFIXES) and rate_mode in {"cq", "crf"}):
            # The H.264 preset numbers were always run as x264 CRF; keep that picture.
            quality = _automatic_h264_cq(quality, encoder)
        resolution = self.resolution.currentData() or (0, 0)
        width, height = (self.custom_resolution_width.value(), self.custom_resolution_height.value()) if resolution[0] < 0 else resolution
        fps_value = float(self.custom_fps.value()) if float(self.fps.currentData() or 0.0) < 0 else float(self.fps.currentData() or 0.0)
        speed = str(self.encoder_preset.currentData() or "balanced")
        if speed == "turbo" and not encoder.endswith("_nvenc"):
            speed = "fast"
        if encoder.endswith("_nvenc"):
            encoder_preset = {"fastest":"p1", "turbo":"p2", "fast":"p3", "balanced":"p4", "quality":"p6", "best":"p7"}[speed]
        elif encoder.endswith("_amf"):
            encoder_preset = {"fastest":"speed", "fast":"speed", "balanced":"balanced", "quality":"quality", "best":"quality"}[speed]
        elif encoder == "libaom-av1":
            encoder_preset = ""
        elif encoder == "libsvtav1":
            encoder_preset = SVT_AV1_SPEED_PRESETS[speed]
        else:
            encoder_preset = {"fastest":"ultrafast", "fast":"fast", "balanced":"medium", "quality":"slow", "best":"slower"}[speed]
        return RenderSettings(container=str(self.extension.currentData()), codec=codec, encoder=encoder,
            quality_mode=rate_mode, quality=quality,
            bitrate_kbps=self.bitrate.value(), max_bitrate_kbps=self.max_bitrate.value(),
            width=int(width), height=int(height), fps=max(0.0, fps_value),
            audio_codec=("opus" if self.extension.currentData()=="webm" and self.audio.currentData()!="none" else "copy" if self.audio.currentData()=="separate" else str(self.audio.currentData())), audio_bitrate_kbps=int(self.audio_bitrate.currentData() or 192),
            preset=encoder_preset, profile=str(self.profile.currentData()), level=str(self.level.currentData()),
            pixel_format=str(self.pixel_format.currentData()), gop=self.gop.value(),
            incremental=self.delivery_mode.currentData() == 'full' and self.incremental.isChecked())

    def _range_seconds(self) -> tuple[float | None, float | None, float]:
        from ..projects.project_range import validated_range
        start,end = validated_range(self.project)
        duration = (end-start)/1000.0
        return start/1000.0,duration,duration

    def _requires_encoding(self):
        if (self.preset.currentData() == 'fast' and self.quality_value.value() == 23
                and self.encoder.currentData() == 'auto' and self.encoder_preset.currentData() == 'fast'
                and self.rate_control.currentData() in ('cq', 'crf')):
            return False
        return (self.quality_value.value() != 20 or self.quality.currentData() != 'recommended'
                or self.encoder.currentData() != 'auto' or self.encoder_preset.currentData() != 'balanced'
                or self.rate_control.currentData() not in ('cq', 'crf') or self.preset.currentData() not in ('recommended', 'custom'))

    def _request(self, output: Path, settings=None):
        """What an export needs from this window and its project, taken now. The rest is worker's work."""
        from .export_timeline import export_project_snapshot
        started = time.perf_counter()
        start, duration, effective = self._range_seconds()
        settings = settings or self._render_settings()
        if self._preflight:
            if not self._preflight.authorize(settings):
                raise RuntimeError('当前工程与导出设置尚未通过预检')
            snapshot = self._preflight.checked.source
        else:
            snapshot = export_project_snapshot(self.project, start_ms=round((start or 0)*1000),
                                               render_only=True, burn=self.burn_captions.isChecked(),
                                               end_ms=round(((start or 0)+effective)*1000),
                                               punctuation_mode=punctuation_override(self.project, self.burn_plain.isChecked()))
        retry = getattr(self, '_cpu_retry', None)
        request = _StudioExportRequest(
            ffmpeg=str(self.ffmpeg), shared_snapshot=self._preflight is not None,
            accept_soft_shadow_ass=self.shadow_compat.isChecked(),
            cpu_retry_from=(retry[2] if retry and retry[:2] == (settings.codec, settings.encoder) else ''),
            pending_turbo=(self._capabilities is None and self.encoder.currentData() == 'auto'
                           and self.encoder_preset.currentData() == 'turbo'
                           and settings.encoder == 'libx264' and settings.quality_mode == 'crf'),
            project=snapshot, output=Path(output), settings=settings, start=start, duration=duration, effective=effective,
            delivery=self.delivery_mode.currentData(), separate_audio=self.audio.currentData() == 'separate',
            needs_encoding=self._requires_encoding(), parallel=int(self.parallel_segments.currentData() or 0),
            project_path=str(self.project_path or ''), encoder=str(self.encoder.currentData() or 'auto'),
            availability=dict(getattr(self.project, '_media_availability', {}) or {}), preview=self._receive_export_preview,
            snapshot_seconds=time.perf_counter()-started)
        self._cpu_retry = None
        return request

    def _job(self, output: Path, settings=None) -> RenderJob:
        """The finished job at once, for callers without a worker of their own."""
        from .audio_export_ui import is_audio, audio_job
        if is_audio(self):
            if self._preflight and not self._preflight.authorize(settings or self._render_settings(commit=False)):
                raise RuntimeError('当前工程与导出设置尚未通过预检')
            return audio_job(self, output, settings)
        request = self._request(output, settings)
        job = request.build()
        self._export_project = request.project
        return job

    def _check_target(self, target, effective_duration):
        """Reasons this window can give at once; the worker checks the media itself."""
        output = target.full_path
        if not self.ffmpeg.is_file(): raise FileNotFoundError(f"FFmpeg 不存在：{self.ffmpeg}")
        target.directory.mkdir(parents=True, exist_ok=True)
        if not target.directory.is_dir(): raise NotADirectoryError(f"输出目录无效：{target.directory}")
        if output.exists(): raise FileExistsError(f"输出文件已存在：{output}\n请修改文件名，或移走现有文件后重试。")
        from .studio_render_queue import existing_render_queue, ACTIVE_STATUSES
        queue = existing_render_queue()
        if queue and any(row["status"] in ACTIVE_STATUSES and Path(row["output_path"]) == output
                         for row in queue.summaries()):
            raise FileExistsError(tr('队列里已有同名的输出：{path}', path=output))
        if effective_duration <= 0: raise ValueError("导出范围为空，请重新设置入点和出点。")
        return output

    def _open_rescue(self):
        from .smart_render import open_rescue
        try:
            open_rescue()
            bind_text(self.status, '已打开救援窗口。只读取已保存的工程，请在新窗口确认素材与参数。')
        except (OSError, RuntimeError) as exc:
            self.status.setText(str(exc))

    def _start(self) -> None:
        if self._released or self._running:
            return
        requested_started = time.monotonic()
        self.page.finish_setup()
        from .audio_export_ui import is_audio, start_audio
        if self._preflight:
            self._commit_export_fields()
            if not self._preflight.authorize(self._render_settings(commit=False),
                    final=is_audio(self) or self.delivery_mode.currentData() == 'rescue'):
                return
        self._prepare_running()
        if is_audio(self): return start_audio(self)
        if self.delivery_mode.currentData() == 'rescue' and not self._running:
            return self._open_rescue()
        from ..projects.version_service import snapshot
        snapshot(self._version_page, "正式导出", kind="导出")
        self._export_trace("button_clicked")
        self._export_trace("EXPORT_CLICK")
        self.pages.setCurrentWidget(self.exporting_page)
        self.exporting_page.repaint()
        self._last_job = None
        self._export_notice = ''
        self._plan_preview.stop()
        self._packet_failed = False
        self._full_encode = False
        self._video_encoder = ''
        self._video_lanes = 0
        self._leave_when_ready, self._after_leaving = False, None
        self._progress_payload = export_progress(STAGE_PREPARE_PROJECT, step='capture', stage_label='读取工程')
        try:
            target = self.export_target()
            start, _duration, effective_duration = self._range_seconds()
            output = self._check_target(target, effective_duration)
            request = self._request(output, self._render_settings())
        except Exception as exc:
            from .export_issues import ExportPreflightError
            if self._preflight and self._preflight.pending:
                self.pages.setCurrentWidget(self.setup_page)
                return
            if isinstance(exc, ExportPreflightError) or getattr(exc, 'result', None) is not None:
                self.pages.setCurrentWidget(self.setup_page)
                self._open_subtitle_issues(exc)
                return
            stack = traceback.format_exc()
            self._export_trace("target_validated", False, reason=str(exc), traceback=stack)
            self._show_failure(f"{exc}\n\n{stack}")
            return
        self.shadow_compat.setChecked(False)
        self._export_project = request.project
        self._running, self._started_at = True, requested_started
        self._completion_notified = False
        self._advanced_route = self._has_composition_stage = False
        from .export_progress import ExportProgress
        self._work_progress = ExportProgress(effective_duration)
        with self._preview_lock:
            self._pending_export_preview = None
        self.render_preview.clear()
        bind_text(self.render_preview_time, '等待首个处理帧')
        self._cancelled = threading.Event()
        self._run_generation += 1
        generation, cancellation = self._run_generation, self._cancelled
        self._last_preview_sync_ms = -10_000
        bind_text(self.processing_output, '输出：{output}', output=output)
        self._progress_target = 0; self._progress_display = 0.0; self._progress_indeterminate = True
        self._show_advanced_stage(False)
        self.exporting_page.begin_run()
        self._apply_progress(-1, export_progress(
            STAGE_PREPARE_PROJECT, message="已读取 {count} 条字幕，正在后台准备…".format(count=len(request.project.cues)),
            step='capture', stage_label='读取工程'))
        self._move_preview_to_render(); self.pages.setCurrentWidget(self.exporting_page)
        if self._preview_widget and callable(getattr(self._preview_widget, "set_paused", None)): self._preview_widget.set_paused(True)
        self._export_preview_visible = self.isVisible() and not self.window().isMinimized()
        # 转到后台 (2026-12-09): once the queue holds this run, its events go there instead.
        route = self._run_route = {'handle': None, 'finished': False, 'lock': threading.Lock(), 'request': None, 'job': None}
        from ..diagnostics.export_activity import ExportActivity
        from .export_steps import ExportSteps, export_steps
        from .export_watch import ExportWatch
        from .render_lifecycle import RenderRun
        from .studio_render_queue import install_render_shutdown, track_page_worker
        install_render_shutdown(QApplication.instance())
        owner = route["owner"] = RenderRun(cancellation)
        activity = route["activity"] = ExportActivity(len(request.project.cues), effective_duration, run=owner)
        def deliver(kind, payload=None):
            if kind == "progress":
                if owner.state not in {"Running", "Background"}:
                    return
                activity.progress(payload)
            with route['lock']:
                handle = route['handle']
                if kind not in ('progress', 'prepared', 'step'):
                    route['finished'] = True
            if handle is not None:
                if kind not in ('prepared', 'step'):
                    handle.deliver(kind, payload)
                return
            # Only the UI thread consumes run state. This worker owns its event
            # even if another export has started or its QWidget was destroyed.
            if self._released or generation != self._run_generation:
                return  # do not enter a Qt emitter after its page was retired
            try:
                self.run_event.emit(generation, kind, payload)
            except RuntimeError:
                pass
        steps = activity.live = ExportSteps(lambda data: deliver('progress', data),
                                             log=lambda step, seconds: deliver('step', (step, seconds)))
        def prepare():
            job = request.build(cancelled=owner)
            validate_export_config(job)
            settings = job.settings
            job.completion_metadata.clear()
            job.completion_metadata['requested_started_monotonic'] = requested_started
            self._export_trace(
                "EXPORT_CONFIG", START=start, END=(start or 0.0) + effective_duration,
                DURATION=effective_duration, FPS=settings.fps, WIDTH=settings.width,
                HEIGHT=settings.height, CRF=settings.quality if settings.quality_mode == "crf" else None,
                CQ=settings.quality if settings.quality_mode == "cq" else None,
                BITRATE=settings.bitrate_kbps if settings.quality_mode not in {"crf", "cq"} else None,
                PRESET=settings.preset, ENCODER=settings.encoder, RATE_CONTROL=settings.quality_mode,
                OUTPUT_PATH=str(output), RENDER_ROUTE="advanced" if request.advanced else "native",
            )
            self._export_trace(
                "target_validated", True, media_path=job.media_path, project_path=request.project_path,
                ass_path=job.ass_path, output_path=str(output), range_start=start or 0.0,
                range_end=(start or 0.0) + effective_duration, codec=settings.codec, encoder=settings.encoder,
            )
            with route['lock']:
                route['request'], route['job'] = request, job
            deliver('prepared', (request, job))
            return job
        def work():
            job = prepare()
            tell = lambda data: deliver('progress', steps.observe(data))
            from .export_running_note import noted_run
            from .smart_render import render_studio_job
            from functools import partial
            runner = partial(AdvancedRendererBackend().render, request.project) if request.advanced else run_render_job
            def keep_failed(failed, reason):
                if not owner() and get_render_queue(self.ffmpeg, start=False).retain_failure(failed, reason):
                    failed.export_context['listed_failure'] = True
            with noted_run(job, on_failure=keep_failed, interrupted=lambda: owner.interrupted):
                return render_studio_job(self.ffmpeg, job, runner, advanced=request.advanced,
                                         progress=tell, cancelled=owner, trace=self._export_trace)
        def worker():
            owner.start()
            watch = ExportWatch(steps, threading.current_thread(), output, run=owner,
                                note=lambda record: self._export_trace("export_standstill", record)).start()
            try:
                with export_steps(steps):
                    result = work()
            except Exception as exc:
                from .export_issues import ExportPreflightError
                stack = traceback.format_exc()
                from .cuda_drain import DrainTimeout
                if cancellation.is_set() and not isinstance(exc, DrainTimeout):
                    outcome, payload = 'cancelled', None
                elif route['job'] is None and (isinstance(exc, ExportPreflightError) or getattr(exc, 'result', None) is not None):
                    outcome, payload = 'issues', exc
                else:
                    outcome, payload = 'failure', f"{exc}\n\n{stack}"
                    try:
                        if route['job'] is None:
                            self._export_trace("target_validated", False, reason=str(exc), traceback=stack)
                        self._export_trace("EXPORT_FAILURE", reason=str(exc), traceback=stack)
                    except Exception:
                        pass  # Diagnostics must not lose the terminal queue signal.
            else:
                outcome, payload = 'success', str(result)
            finally:
                watch.close()
            try:
                owner.reclaim()
                deliver(outcome, payload)
            finally:
                owner.finish({'success': 'Completed', 'cancelled': 'Cancelled'}.get(outcome, 'Failed'))
                activity.finish()
                track_page_worker(owner, False)
        self._worker = threading.Thread(target=worker, daemon=True, name="studio-export")
        owner.worker = self._worker
        self._export_trace("worker_started", {"name": self._worker.name})
        track_page_worker(owner)
        try:
            self._worker.start()
        except Exception as exc:
            track_page_worker(owner, False)
            owner.finish("Failed")
            activity.finish()
            self._show_failure(str(exc))

    def _run_prepared(self, request, job) -> None:
        """The worker's preparation is done: this window learns what the film goes through."""
        from .export_progress import ExportProgress
        self._last_job, self._export_project = job, request.project
        self._advanced_route, self._has_composition_stage = request.advanced, request.composes
        self._work_progress = ExportProgress(request.effective, raster=request.composes, advanced=request.advanced,
                                             static_advanced=request.static_captions)
        self._show_advanced_stage(bool(request.advanced))
        self.exporting_page.fit_picture(job.settings)
        self._confirm_export_preferences()
        if self._leave_when_ready:
            self._leave_when_ready = False
            self._send_to_background()

    def _receive_run_event(self, generation: int, kind: str, payload: object) -> None:
        if self._released or generation != self._run_generation or not self._running:
            return
        if kind == 'progress':
            self._progress(payload)
        elif kind == 'step':
            from .export_steps import STEPS
            self._append_running_log(tr('{step} · {seconds} 秒', step=tr(STEPS[payload[0]][0]), seconds=f'{payload[1]:.1f}'))
        elif kind == 'prepared':
            self._run_prepared(*payload)
        elif kind == 'issues':
            self._finish_run()
            self.pages.setCurrentWidget(self.setup_page)
            self._open_subtitle_issues(payload)
        elif kind == 'success':
            if self._last_job is not None and self._last_job.settings.output_kind == 'video':
                self.video_export_succeeded.emit(str(payload))
            self.render_succeeded.emit(str(payload))
        elif kind == 'cancelled':
            self.render_cancelled.emit()
        elif kind == 'failure':
            self.render_failed.emit(str(payload))

    def _finish_run(self) -> None:
        self._running = False
        self._progress_clock.stop()
        with self._preview_lock:
            self._pending_export_preview = None
        if self._preview_widget is not None:
            pause = getattr(self._preview_widget, 'set_paused', None)
            if callable(pause):
                try: pause(True)
                except RuntimeError: pass
        self._move_preview_to_setup()

    def _visible_stage_specs(self) -> list[tuple[str, str]]:
        from .audio_export_ui import is_audio
        if is_audio(self): return [(STAGE_PREPARE_PROJECT, "准备工程音轨"), (STAGE_ENCODE, "音频编码"), (STAGE_MUX, "验证与发布")]
        return [item for item in self._stage_specs
                if (item[0] != STAGE_ADVANCED_RENDER or self._advanced_route)
                and (item[0] != STAGE_PREPARE_SUBTITLES or bool(getattr(self._last_job, 'ass_path', True)))
                and (item[0] != STAGE_COMPOSE_VIDEO or getattr(self,'_has_composition_stage',False))]

    def _show_advanced_stage(self, visible: bool) -> None:
        advanced = self.render_stage_labels[3]
        advanced.setVisible(bool(visible))

    def _progress(self, payload: dict) -> None:
        data = {str(key): str(value) for key, value in dict(payload or {}).items()}
        if data.get('video_encoder'):
            self._video_encoder = data['video_encoder']
        if data.get('video_lanes', '').isdecimal():
            self._video_lanes = int(data['video_lanes'])
        if data.get('notice'):
            self._export_notice = data['notice']
            if data.get('encode_mode') == 'full' or data.get('fallback_kind') == 'packet' or (
                    data.get('fallback') and '完整重新编码' in data['notice']):
                self._packet_failed = data.get('encode_mode') != 'full'
                self._full_encode = True
                self._progress_payload = export_progress(STAGE_PREPARE_PROJECT, stage_label='准备工程')
            self._append_running_log(data['notice'])
            if self._progress_payload:
                self._paint_progress_copy(self._progress_payload)
            else:
                self.processing_info.setText(data['notice'])
            return
        stage = data.get("stage") or ""
        percent = None
        if data.get("percent") not in {"", None}:
            try:
                percent = float(data["percent"])
            except (TypeError, ValueError):
                percent = None
        elapsed = parse_ffmpeg_out_time_seconds(data)
        if percent is None and elapsed is not None and stage in {STAGE_ENCODE, STAGE_MUX, STAGE_VALIDATE, ""}:
            percent = elapsed / max(0.05, self._range_seconds()[2]) * 100.0
        if percent is not None:
            self.progress_updated.emit(max(0, min(100, round(percent))), data)
        else:
            self.progress_updated.emit(-1, data)

    def _apply_progress(self, value: int, payload: dict) -> None:
        if self._released:
            return
        self._progress_payload = dict(payload)
        from .export_progress import ExportProgress
        if not hasattr(self, '_work_progress'):
            self._work_progress = ExportProgress(self._range_seconds()[2], raster=payload.get('stage') == STAGE_COMPOSE_VIDEO)
        overall, stage_percent = self._work_progress.update(payload)
        self._progress_target = overall
        self._stage_percent = stage_percent
        self._progress_indeterminate = False
        if not self._progress_clock.isActive():
            self._progress_clock.start()
        self._paint_progress_copy(payload)
        self._tick_progress()

    def _tick_progress(self) -> None:
        self._export_preview_visible = self.isVisible() and not self.window().isMinimized()
        if self.progress.maximum() != 100:
            self.progress.setRange(0, 100)
        self._progress_display = float(self._progress_target)
        from .export_steps import BEFORE_ENCODING
        shown = int(self._progress_target)
        waiting = str(self._progress_payload.get('step') or '') in BEFORE_ENCODING
        self.progress.setValue(0 if waiting else shown)
        if waiting:
            bind_text(self.render_percent, '准备中')
        else:
            self.render_percent.setText(f"{shown}%")
        if self._started_at:
            seconds = max(0, time.monotonic()-self._started_at)
            stale = max(0, time.monotonic()-self._work_progress.last_update)
            bind_text(self.elapsed_label, '已用时 {value0}{value1}', value0=_clock(round(seconds * 1000)), value1=tr(' · {seconds} 秒无新进度', seconds=int(stale)) if stale >= 15 else '')
        with self._preview_lock:
            preview, self._pending_export_preview = self._pending_export_preview, None
        if preview:
            frame, milliseconds, phase = preview
            self.render_preview.setPixmap(QPixmap.fromImage(frame))
            self.render_preview_time.setText(f'{_clock(round(milliseconds), True)} · {phase}')
            self._export_trace('processed_preview', {'project_ms': milliseconds, 'phase': phase})
        if shown >= 100 or not self._running:
            self._progress_clock.stop()

    def _receive_export_preview(self, image, milliseconds, phase):
        with self._preview_lock:
            if not self._released:
                self._pending_export_preview = (image, milliseconds, phase)

    def retranslate_ui(self):
        if self.page.pending:
            return
        self._refresh_context()
        self._refresh_subtitle_summary()
        for affix in (self.filename_prefix, self.filename_suffix):
            fit_affix(affix)
        bind_text(self.gop, '自动', property='specialValueText')
        self._target_changed()
        self._update_range()
        if self._running and self._progress_payload:
            self._paint_progress_copy(self._progress_payload)
        elif self.pages.currentWidget() is getattr(self, 'failure_page', None):
            self._show_failure(self._last_failure)

    def _paint_progress_copy(self, payload: dict) -> None:
        stage = str(payload.get("stage") or STAGE_PREPARE_PROJECT)
        if getattr(getattr(self._last_job, 'settings', None), 'output_kind', '') == 'audio':
            bind_text(self.processing_title, '正在导出工程音频')
        elif not payload.get('packet_title') and (getattr(self, '_full_encode', False)
                or getattr(self, '_video_encoder', '') or stage == STAGE_ENCODE):
            from .delivery_feedback import encoding_title
            bind_text(self.processing_title, encoding_title(self._last_job,
                encoder=getattr(self, '_video_encoder', ''), lanes=getattr(self, '_video_lanes', 0),
                packet_failed=getattr(self, '_packet_failed', False)))
        else:
            bind_text(self.processing_title, payload.get('packet_title') or
                      ('正在导出视频' if not getattr(self._last_job, 'ass_path', '') else '正在压制字幕视频'))
        if stage == STAGE_COMPOSE_VIDEO:
            self._has_composition_stage = True
        label = str(payload.get("stage_label") or {
            STAGE_PREPARE_PROJECT: "准备工程",
            STAGE_PREPARE_SUBTITLES: "准备字幕",
            STAGE_ADVANCED_RENDER: "高级样式渲染",
            STAGE_ENCODE: "视频编码",
            STAGE_MUX: "封装收尾", STAGE_VALIDATE: "检查成片",
        }.get(stage, "准备工程"))
        label = tr(label)
        from .export_steps import NOTHING_ENCODED, describe_step
        message = describe_step(payload) or tr(str(payload.get("message") or ""))
        specs = self._visible_stage_specs()
        keys = [item[0] for item in specs]
        active_index = keys.index(stage) if stage in keys else 0
        states = []
        for index, _key in enumerate(keys):
            if index < active_index:
                states.append("complete")
            elif index == active_index:
                states.append("running" if stage not in {STAGE_MUX, STAGE_VALIDATE} or str(payload.get("percent")) != "100.000" else "complete")
            else:
                states.append("waiting")
        if stage in {STAGE_MUX, STAGE_VALIDATE} and str(payload.get("indeterminate")) != "1":
            states = ["complete"] * len(keys)
            states[-1] = "running" if str(payload.get("percent")) != "100.000" else "complete"
        self._set_pipeline_stage_state(tuple(states), label, specs)
        elapsed = parse_ffmpeg_out_time_seconds(payload) or 0.0
        total = max(.05, self._range_seconds()[2])
        speed_text = str(payload.get("speed") or "--").strip()
        speed = _speed(speed_text)
        eta = max(0.0, (total - elapsed) / speed) if speed else 0.0
        size = "--"
        try:
            if self._last_job:
                size = f"{Path(self._last_job.output_path).stat().st_size / 1048576:.1f} MB"
        except OSError:
            pass
        if stage == STAGE_ENCODE and str(payload.get("indeterminate")) != "1" and payload.get('step') not in NOTHING_ENCODED:
            fps_text = str(payload.get("fps") or "--")
            if speed:
                bind_text(self.eta_label, '剩余约 {time}', time=_clock(round(eta * 1000)))
            else:
                self.eta_label.setText(label)
            self.exporting_page.set_position(round(((self._range_seconds()[0] or 0) + elapsed) * 1000))
            # Speed, frames per second, frame count and written size are on the speed card; the text line
            # under the stages stays free for stage messages and warnings.
            self.exporting_page.set_speed(speed, fps_text, str(payload.get('frame') or ''), payload.get('copied_size') or size)
            self.processing_info.setText(message if payload.get('packet_title') else '')
            self.render_percent.setToolTip(
                f"{int(self._progress_target)}% · {_clock(round(elapsed*1000))} / {_clock(round(total*1000))} · {fps_text} FPS · ETA {_clock(round(eta*1000)) if speed else '--'}"
            )
        else:
            self.eta_label.setText(label)
            if stage in {STAGE_MUX, STAGE_VALIDATE}:
                self.exporting_page.finish_position()
            bind_text(self.processing_info, message) if message else bind_text(self.processing_info, '当前步骤：{label}。编码还没开始。', label=label)
        stage_percent = getattr(self, '_stage_percent', None)
        self.exporting_page.set_stage_percent(stage_percent)
        if message and (stage != STAGE_ENCODE or payload.get('step') in NOTHING_ENCODED):
            self.processing_info.setText(message + (f' · {payload["fps"]} FPS' if payload.get('fps') else ''))
        if payload.get('total_segments') and stage == STAGE_ENCODE:
            self.processing_info.setText(tr('已保存 {done}/{total} 段 · 复用 {used} 段 · {encoder}',
                done=payload.get('completed_segments', '0'), total=payload['total_segments'],
                used=payload.get('reused_segments', '0'), encoder=payload.get('encoder', '')))
        if payload.get('space_warning'):
            self.processing_info.setText(payload['space_warning'])
        if getattr(self, '_export_notice', ''):
            self.processing_info.setText('\n'.join(part for part in (self.processing_info.text(), self._export_notice) if part))
        # QLabel.heightForWidth never returns less than the label's own minimum height, so the
        # old minimum has to go first; otherwise every update adds 2 px and squeezes the log away.
        # Two lines are always reserved, so a one-line stage message does not shift what is below it.
        self.processing_info.setMinimumHeight(0)
        self.processing_info.setMinimumHeight(max(self.processing_info.fontMetrics().lineSpacing()*2,self.processing_info.heightForWidth(max(120,self.processing_info.width())))+2)

    def _set_pipeline_stage_state(self, states: tuple[str, ...], active: str, specs: list[tuple[str, str]] | None = None) -> None:
        specs = specs or self._visible_stage_specs()
        key = (states, active, tuple(item[0] for item in specs), current_language())
        if key == getattr(self, "_pipeline_stage_states", None):
            return
        self._pipeline_stage_states = key
        labels = {"waiting": "等待", "running": "运行中", "complete": "完成"}
        visible_labels = []
        for widget, (stage_key, name) in zip(self.render_stage_labels, self._stage_specs):
            if stage_key not in {key for key,_name in specs}:
                widget.hide()
                continue
            widget.show()
            visible_labels.append(widget)
        for widget, (_stage_key, name), state in zip(visible_labels, specs, states):
            widget.setText(tr(name))
            widget.setProperty("stageState", state)
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.note_state(state)
        bind_text(self.current_stage_title, '当前步骤  ·  {active} · 运行中', active=active)

    def _enqueue(self, then=None) -> bool:
        """Hand this export to the queue. ``then`` runs here once it is in it.

        2026-12-23: laying out and writing the captions took a second or two of this window's time
        (19 s on a long edit). The window reads the project; a worker makes the job and queues it,
        also when the page has been left by then.
        """
        if self._released or self.page.pending:
            return False
        if self._queue_worker is not None and self._queue_worker.is_alive():
            return False
        if self._preflight:
            self._commit_export_fields()
            if not self._preflight.authorize(self._render_settings(commit=False), final=False):
                return False
        from .audio_export_ui import is_audio
        if not is_audio(self) and self.delivery_mode.currentData() == 'rescue':
            bind_text(self.status, '救援窗口独立运行，请点「开始导出」打开。')
            return False
        try:
            output = self.export_target().full_path
            if output.exists(): raise FileExistsError(f"输出文件已存在：{output}\n请修改文件名，或移走现有文件后重试。")
            from ..projects.version_service import snapshot
            snapshot(self._version_page, "队列导出", kind="导出")
            queue = get_render_queue(self.ffmpeg)
            same = os.path.normcase(str(output))
            if any(os.path.normcase(row['output_path']) == same and row['status'] in {'Queued', 'Rendering', 'Cancelling', 'Pausing'}
                   for row in queue.summaries()):
                raise FileExistsError(tr('队列里已有同名的输出：{path}\n请修改文件名后再加入。', path=output))
            if is_audio(self):
                job = self._job(output)
                build, completion = (lambda: job), None
            else:
                build, completion = self._request(output).build, self.on_queued_video_success
                self.shadow_compat.setChecked(False)
        except Exception as exc:
            self.status.setText(str(exc))
            return False

        def work():
            error, position = '', 0
            try:
                job = build()
                job.preview_callback = None
                validate_export_config(job)
                queued = (queue.enqueue_id(job, on_success=completion) if hasattr(queue, 'enqueue_id')
                          else queue.enqueue(job, on_success=completion).id)
                position = max(1, queue.position(queued))
            except Exception as exc:
                error = str(exc) or type(exc).__name__
            for signal, said in ((self.export_queued, (error, position, str(output), then)),
                                 (watch.entry_ended, (entry, error))):
                try:
                    signal.emit(*said)
                except RuntimeError:
                    pass  # the page is gone; the job is in the queue all the same

        from .background_exports_ui import QueueWatch
        watch = QueueWatch.instance()
        entry = watch.prepare_entry(lambda: not self._released)
        for button in (self.queue_button, self.export_button):
            button.setEnabled(False)
        bind_text(self.status, '正在准备这次导出，准备好就进队列…')
        self._queue_worker = threading.Thread(target=work, daemon=True, name='studio-export-queue-entry')
        self._queue_worker.start()
        return True

    def _export_was_queued(self, error, position, output, then) -> None:
        if self._released:
            return
        if self._preflight:
            self._queue_worker = None
        self._update_range()                    # the buttons come back, unless the range is wrong
        if error:
            self.status.setText(error)
            return
        self._confirm_export_preferences()
        bind_text(self.status, '已加入队列（第 {position} 个）：{value0}', position=position, value0=output)
        from .background_exports_ui import QueueWatch
        QueueWatch.instance().refresh()
        if then is not None:
            then()

    def _export_in_background(self) -> None:
        """后台导出: add to the queue and go back to editing; the queue button shows how it goes."""
        def leave():
            from .background_exports_ui import QueueWatch
            QueueWatch.instance().announce('已在后台导出，可以继续编辑或打开下一个工程')
            self._back()
        if not self._running:
            self._enqueue(leave)

    def _send_to_background(self) -> None:
        then, self._after_leaving = self._after_leaving, None
        if self._adopt_foreground():
            self._back()
            if then is not None:
                then()

    def _adopt_foreground(self) -> bool:
        """Transfer the running worker and its cancellation flag without navigating."""
        route = getattr(self, '_run_route', None)
        if not self._running or route is None:
            return False
        with route['lock']:
            request, job = route.get('request'), route.get('job') or self._last_job
        if job is None:
            # Still reading the project for this film: a second or two. It goes as soon as it is ready.
            self._leave_when_ready = True
            bind_text(self.processing_info, '准备好以后就转到后台…')
            return False
        from .background_exports_ui import QueueWatch
        _start, _duration, effective = self._range_seconds()
        try:
            queue = get_render_queue(self.ffmpeg, start=False)
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            self.processing_info.setText(tr("转到后台失败，压制继续在当前窗口运行。{error}", error=str(exc)))
            return False
        completion = self.on_queued_video_success if job.settings.output_kind == 'video' else None
        with route['lock']:
            if route['finished'] or route['handle'] is not None:
                return False  # it ended while the click travelled; this page shows the result
            activity = route.get("activity")
            if activity:
                activity.handoff()
            try:
                handle = queue.adopt(job, self._cancelled, duration_seconds=effective,
                                     raster=bool(request.composes if request else self._has_composition_stage),
                                     advanced=bool(request.advanced if request else self._advanced_route),
                                     progress=self._progress_payload, on_success=completion, run=route.get("owner"))
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                self.processing_info.setText(tr("转到后台失败，压制继续在当前窗口运行。{error}", error=str(exc)))
                return False
            if activity:
                activity.background()
            route['handle'] = handle
        job.preview_callback = None
        self._export_trace('moved_to_background', job_id=handle.id)
        # The queue owns the old cancel flag now: leaving this page must not stop the run.
        self._cancelled = threading.Event()
        self._run_generation += 1
        self._finish_run()
        QueueWatch.instance().refresh()
        QueueWatch.instance().announce('已转到后台导出，可以继续编辑或打开下一个工程')
        return True

    def _show_success(self, path: str) -> None:
        if self._released:
            return
        self._finish_run()
        output = Path(path); self._settings.setValue("render/last_export_directory", str(output.parent))
        self.success_page.name.setText(output.name)
        audio_output = getattr(getattr(self._last_job,"settings",None),"output_kind", "video") == "audio"
        bind_text(self.success_page.title,"音频导出完成" if audio_output else "压制完成")
        self.success_page.preview_host.setVisible(not audio_output)
        bind_text(self.success_page.section_label,"音频信息" if audio_output else "成片信息")
        for key,audio_label in (("分辨率","采样率"),("帧率","声道")):
            bind_text(self.success_page.metric_labels[key],audio_label if audio_output else key)
        self.success_page._fit()
        bind_text(self.success_page.play, "播放音频" if audio_output else "播放成片")
        panel=self.success_page
        panel.path.setText(str(output.parent))
        job=getattr(self,'_last_job',None)
        receipt=getattr(job,'completion_metadata',{}) or {}
        # A delayed callback must never display metadata from another output.
        if receipt.get('output_path') != str(output.resolve()):
            receipt={}
        from .export_validation import positive_number
        elapsed = positive_number(receipt.get('elapsed_seconds'))
        elapsed_display = '—'
        if elapsed is not None:
            minutes, tenths = divmod(round(elapsed * 10), 600)
            elapsed_display = (tr('{minutes} 分 {seconds} 秒', minutes=minutes, seconds=f'{tenths / 10:.1f}')
                if minutes else tr('{seconds} 秒', seconds=f'{tenths / 10:.1f}'))
        bind_text(self.success_meta, '压制耗时  {value0}', value0=elapsed_display)
        stream=next((s for s in receipt.get('streams',[]) if s.get('codec_type')=='video'),{})
        resolution_text=f"{stream['width']} × {stream['height']}" if stream.get('width') and stream.get('height') else '—'
        fps=stream.get('avg_frame_rate')
        from fractions import Fraction
        try: fps_text=f"{float(Fraction(str(fps))):g} fps"
        except (ValueError,ZeroDivisionError):fps_text='—'
        codec=stream.get('codec_name','')
        codec_text={'h264':'H.264','hevc':'HEVC','av1':'AV1'}.get(codec,codec.upper() or '—')
        duration=receipt.get('duration_seconds')
        size=receipt.get('size_bytes')
        bitrate=receipt.get('average_bitrate_bps')
        for key,value in {'格式':codec_text,'分辨率':resolution_text,'帧率':fps_text,
                          '时长':_clock(round(duration*1000)) if duration else '—',
                          '大小':f'{size / 1_000_000:.1f} MB' if size is not None else '—',
                          '平均码率':f'{bitrate / 1_000_000:.1f} Mb/s' if bitrate else '—'}.items():
            panel.values[key].setText(value)
        if audio_output:
            audio = next((s for s in receipt.get('streams', []) if s.get('codec_type') == 'audio'), {})
            panel.values['格式'].setText(audio.get('codec_name', '').upper())
            panel.values['分辨率'].setText(str(audio.get('sample_rate', '—'))+' Hz')
            panel.values['帧率'].setText(str(audio.get('channels', '—'))+' '+tr('声道'))
            bind_text(self.success_meta, '导出耗时  {value0}', value0=elapsed_display)
        panel.preview.image=QPixmap()
        thumbnail=getattr(job,'completion_preview_path','')
        if receipt and thumbnail and Path(thumbnail).is_file():
            panel.preview.image=QPixmap(thumbnail);panel.preview.update()
            Path(thumbnail).unlink(missing_ok=True)
        panel.preview.update()
        request = receipt.get('requested_video_bitrate_bps')
        measured = (receipt.get('video_bitrate') or {}).get('average_bitrate_bps')
        if request:
            actual = f'{measured / 1000:.0f} kbps' if measured is not None else tr('无法可靠测量')
            mode = str(receipt.get('actual_rate_control') or getattr(getattr(job, 'settings', None), 'quality_mode', ''))
            bind_text(self.success_meta, '压制耗时 {elapsed}\n请求视频码率 {requested} kbps · 实测平均视频码率 {actual} · 实际模式 {mode}',
                elapsed=elapsed_display, requested=f'{request / 1000:g}', actual=actual, mode=mode)
        from . import export_bottleneck
        from .cuda_effect_route import route_text as effects_text
        from .gpu_caption_layers import route_text
        routes = [] if audio_output else [line for line in (effects_text(receipt.get('effects_route')),
                                                            route_text(receipt.get('caption_route')),
                                                            export_bottleneck.text(receipt.get('export_bottleneck'))) if line]
        if not audio_output:
            from .picture_notices import frame_count, warning_lines
            routes.extend(warning_lines(frame_count(receipt.get('picture_fallback_frames')), receipt.get('hdr_sources'),
                                        frame_count(receipt.get('puppet_fallback_frames'))))
        if not audio_output and receipt and getattr(job, 'export_context', {}).get('delivery_mode'):
            from .delivery_feedback import summary
            routes.insert(0, summary(job, receipt))
            if receipt.get('studio_route', {}).get('engine') == 'rust':
                if receipt['studio_route'].get('status') == 'accepted_soft_shadow_ass':
                    routes.insert(0, '高速相容导出 · 本次使用 ASS 字影，未保留原有柔化')
                else:
                    routes.insert(0, '快速引擎 · 已按所选参数验证成片')
            bind_text(panel.title, '视频导出完成')
        if receipt.get('delta'):
            routes.insert(0, receipt['delta']['summary'])
        if routes:
            # Where the picture and the captions were made: on the card (CUDA), or why not.
            from ..i18n import TranslatedText, join_text
            source, arguments = self.success_meta._i18n_bindings['text']
            bind_text(self.success_meta, join_text([TranslatedText(source, arguments), *routes], separator='\n'))
        if request and receipt.get('bitrate_target_met') is False:
            bind_text(panel.error, '导出完成，但码率目标未达到。成片与诊断信息已保留。'); panel.error.show()
        elif request and receipt.get('bitrate_target_met') is None:
            bind_text(panel.error, '导出完成，视频码率无法可靠测量。成片与诊断信息已保留。'); panel.error.show()
        else:
            panel.error.hide()
        preview_warning=(getattr(job,'export_context',{}) or {}).get('preview_warning') if job is not None else None
        if preview_warning:
            text=panel.error.text()+'\n' if not panel.error.isHidden() else ''
            text+=tr('导出完成；仅实时预览曾中断，成片检查已通过。诊断目录：{path}',
                path=(job.export_context or {}).get('diagnostics_path',''))
            panel.error.setText(text)
            panel.error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            panel.error.show()
        self._success_output = output
        if receipt and output.is_file():
            from ..storage.project_stage_history import record_stage

            record_stage(getattr(self.project, "project_id", ""), "export", "completed",
                         audio_files=int(bool(audio_output)), video_files=int(not audio_output))
        panel.painted = False   # ExportSuccessPanel.paintEvent sets it
        self.pages.setCurrentWidget(self.success_page)
        panel._fit()
        panel.body.layout().activate()
        panel.play.setFocus()
        self._export_trace("success_page_shown", {"output": str(output)})
        if not getattr(self, "_completion_notified", False):
            self._completion_notified = True
            # 2026-10-27 (user report: 压制完成 arrived while the window still
            # showed 97%): the notification creates a tray icon and calls into
            # Explorer synchronously (0.24 s on the real desktop here, before
            # the result page could paint). Show the page first.
            after_paint = getattr(panel, "call_after_paint", None)
            if callable(after_paint):
                after_paint(lambda: self._notify_completed(output))
            else:
                StudioExportWorkspace._notify_completed(self, output)
        # Not reproduced here: a result page that has not painted 3 s later is
        # written down with the window's state, so the next support bundle
        # tells a blocked GUI thread (watchdog dump) from a window that stopped
        # repainting.
        from .export_success import report_unpainted_success
        QTimer.singleShot(3000, panel, lambda: report_unpainted_success(self, panel, output))

    def _notify_completed(self, output: Path) -> None:
        from .export_notification import notify_export_completed
        try:
            notify_export_completed(self, output)
        except Exception as exc:
            # OS notification failure must not turn a published video into
            # an export failure or hide its completion receipt.
            self._export_trace("completion_notification_failed", {"error": str(exc)})

    def _open_success_video(self) -> None:
        output = getattr(self, "_success_output", None)
        if output is None or not output.is_file():
            bind_text(self.success_page.error, '找不到成片文件，可能已被移动或删除。');self.success_page.error.show();return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(output))):
            bind_text(self.success_page.error, '无法启动默认播放器，请在文件夹中打开成片。');self.success_page.error.show()

    def _open_success_folder(self) -> None:
        output = getattr(self, "_success_output", None)
        if output is None or not output.is_file():
            bind_text(self.success_page.error, '找不到成片文件，可能已被移动或删除。');self.success_page.error.show();return
        from ..system.file_manager import reveal_file
        self.success_page.error.hide()
        if not reveal_file(output):
            bind_text(self.success_page.error, '无法打开资源管理器；可复制输出位置后手动打开。');self.success_page.error.show()

    def _apply_inward_range(self):
        from ..projects.project_range import set_range
        plan = self._last_job.export_context.get('inward_range')
        if plan:
            set_range(self.project, plan[0], plan[1], getattr(self.parentWidget(), 'undo_stack', None))
            self._update_range()
        self._return_to_settings()

    def _choose_delivery(self, mode):
        self._return_to_settings()
        self.delivery_mode.setCurrentIndex(self.delivery_mode.findData(mode))

    def _show_failure(self, message: str) -> None:
        if self._released:
            return
        self.page.finish_setup()
        self._prepare_run_pages()
        self._finish_run()
        self._last_failure = str(message)
        blocked_copy = self.delivery_mode.currentData() == 'lossless' and '无损' in str(message)
        self.delivery_choices.setVisible(blocked_copy)
        self.retry_button.setVisible(not blocked_copy)
        context = getattr(getattr(self, '_last_job', None), 'export_context', {}) or {}
        offer = context.get('inward_range') if blocked_copy else None
        self.snap_export_range.setVisible(bool(offer))
        if offer:
            self.snap_export_range.setText(f'吸附导出范围到 IDR（入点 {offer[2]:+d} ms，出点 {offer[3]:+d} ms）')
        failure = context.get('failure') or {}
        from .studio_render import STAGE_LABELS, parse_ffmpeg_out_time_seconds
        phase = STAGE_LABELS.get(failure.get('stage')) or str(getattr(self,'_progress_payload',{}).get('stage_label') or '准备工程')
        detail = str(message).strip().split('\n\n',1)[0] or '未返回可读原因'
        detail = detail.split('（cue.style_id=',1)[0]
        progress = failure.get('progress') or getattr(self, '_progress_payload', {})
        elapsed = parse_ffmpeg_out_time_seconds(progress)
        started = elapsed is not None and elapsed > 0
        bind_text(self.failure_title, '导出中断' if started else '导出失败')
        reason = failure.get('reason') or detail[:400]
        self.failure_reason.setToolTip(str(reason))
        lines = [tr('失败阶段：{phase}', phase=tr(phase)), str(reason)[:600]]
        if failure.get('returncode') is not None:
            lines.append(tr('FFmpeg 退出码：{value}', value=failure['returncode']))
        if failure.get('renderer_exitcode') is not None:
            lines.append(tr('字幕渲染器退出码：{value}', value=failure['renderer_exitcode']))
        encoder = failure.get('encoder') or context.get('requested_encoder')
        if encoder:
            lines.append(tr('编码器：{value}', value=encoder))
        if elapsed is not None:
            lines.append(tr('最近成功输出：{seconds} 秒', seconds=f'{elapsed:.3f}'))
        video_time=failure.get('video_time_seconds') or progress.get('video_time_seconds')
        if video_time is not None:
            lines.append(tr('视频进度：{seconds} 秒', seconds=f'{float(video_time):.3f}'))
        lines.append(failure.get('suggestion') or tr('请查看完整诊断日志，修正后重试。'))
        if context.get('listed_failure'):
            lines.append(tr('任务已保留在导出队列。处理问题后可从那里继续，已完成段会重新校验。'))
        self.failure_reason.setText('\n'.join(lines))
        self.cpu_retry_button.setVisible(bool(failure.get('retry_cpu')))
        self.install_renderer_button.setVisible("高级字幕渲染环境尚未安装" in str(message))
        diagnostics = (getattr(getattr(self, '_last_job', None), 'export_context', {}) or {}).get('diagnostics_path')
        details = str(message)
        if diagnostics:
            details += '\n\n' + tr('导出诊断目录：{path}', path=diagnostics)
        self.diagnostics_button.setVisible(bool(diagnostics))
        self.details.setPlainText(details); self.details.hide(); self.details_button.setChecked(False); self.pages.setCurrentWidget(self.failure_page)

    def _open_export_diagnostics(self):
        context = getattr(getattr(self, '_last_job', None), 'export_context', {}) or {}
        path = context.get('diagnostics_path')
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _prepare_cpu_retry(self):
        from .studio_render import _software_encoder
        job = getattr(self, '_last_job', None)
        if job is None:
            return
        self._return_to_settings()
        software = _software_encoder(job.settings.codec)
        if self._capabilities is None and self.encoder.findData(software) < 0:
            self._populate_encoders(requested=software)
        index = self.encoder.findData(software)
        if index < 0:
            return
        self.encoder.setCurrentIndex(index)
        failure = (job.export_context or {}).get('failure') or {}
        if failure.get('retry_cpu'):
            self._cpu_retry = (job.settings.codec, self.encoder.currentData(),
                               failure.get('encoder') or job.settings.encoder)
        bind_text(self.actual_encoder_hint, '已切换到 CPU 编码。请检查质量、预设和音频设置后再开始导出；CQ 与 CRF 的相同数值不代表相同画质。')
        # Return to the explicit settings review. Hardware CQ and CPU CRF
        # numbers are not identical quality controls; the user submits again.

    def _install_renderer_environment(self) -> None:
        self.install_renderer_button.setEnabled(False)
        bind_text(self.failure_reason, '正在安装高级字幕渲染环境…')
        def install() -> None:
            from ..rendering.renderer_environment import install_renderer
            try:
                detail = install_renderer()
                ok = True
            except Exception as exc:
                ok, detail = False, str(exc)
            self.renderer_install_finished.emit(ok, detail)
        threading.Thread(target=install, daemon=True, name="advanced-renderer-install").start()

    def _renderer_install_done(self, ok: bool, detail: str) -> None:
        self.install_renderer_button.setEnabled(True)
        self.install_renderer_button.setVisible(not ok)
        (bind_text(self.failure_reason, '高级字幕渲染环境已安装，可以重试。') if ok else bind_text(self.failure_reason, '高级字幕渲染环境安装失败，请查看详情。'))
        self.details.setPlainText(detail)

    def _show_cancelled(self) -> None:
        if self._released:
            return
        self._finish_run()
        diagnostics = (getattr(getattr(self, '_last_job', None), 'export_context', {}) or {}).get('diagnostics_path')
        if diagnostics:
            bind_text(self.status, '导出已取消，未生成可交付文件。诊断目录：{path}', path=diagnostics)
        else:
            bind_text(self.status, '导出已取消，未生成可交付文件。')
        self.pages.setCurrentWidget(self.setup_page)

    def _cancel_export(self) -> None:
        if self._running:
            owner = (getattr(self, '_run_route', None) or {}).get('owner')
            if owner is None:
                self._cancelled.set()
            elif not owner.cancel():
                return
            bind_text(self.processing_info, '正在取消导出…')

    def _retry(self) -> None:
        if not self._running: self.pages.setCurrentWidget(self.setup_page); self._start()

    def _return_to_settings(self) -> None:
        self._layout_held = None
        self._move_preview_to_setup(); self.pages.setCurrentWidget(self.setup_page); self._target_changed()

    def _toggle_details(self, expanded: bool) -> None:
        self.details.setVisible(expanded); self.details_button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    def _move_preview_to_render(self) -> None:
        if self._released:
            return
        if not self._preview_widget or self.render_preview_layout.indexOf(self._preview_widget) >= 0: return
        controller = getattr(self._preview_widget, "controller", None)
        if controller is not None:
            try:
                self._preview_volume_before_export = _preview_volume(controller)
                _post_preview_volume(controller, 0.0)
                self._export_trace("preview_muted", {"volume_before": self._preview_volume_before_export, "volume": 0.0})
            except (RuntimeError, TypeError, ValueError):
                self._preview_volume_before_export = None
        self.preview_host_layout.removeWidget(self._preview_widget)
        self.render_preview_layout.addWidget(self._preview_widget); self._preview_widget.hide()
        self.render_preview.show()

    def _move_preview_to_setup(self) -> None:
        if self._released:
            return
        if not self._preview_widget or self.preview_host_layout.indexOf(self._preview_widget) >= 0: return
        self.render_preview_layout.removeWidget(self._preview_widget)
        self.preview_host_layout.addWidget(self._preview_widget); self._preview_widget.show()
        controller = getattr(self._preview_widget, "controller", None)
        if controller is not None and self._preview_volume_before_export is not None:
            try: _post_preview_volume(controller, self._preview_volume_before_export)
            except RuntimeError: pass
        self._preview_volume_before_export = None

    def attach_preview(self) -> None:
        """Borrow the canvas hidden; Studio shows it after layout settles."""
        preview = self._preview_widget
        if preview is None or self._released or self._preview_signals_connected:
            return
        preview.hide()
        suspend = getattr(self._preview_origin_parent, 'suspend_canvas', None)
        if callable(suspend):
            suspend(preview)
        self.preview_host_layout.addWidget(preview)
        self.preview_host_layout.activate()
        preview.position_changed.connect(self._preview_position_changed)
        preview.playback_state_changed.connect(self._preview_state_changed)
        self._preview_signals_connected = True

    def release_preview(self) -> None:
        self._close_output_review()
        task = getattr(self, '_subtitle_task', None)
        if task is not None:
            task.cancel.set()
            self._subtitle_poll.stop()
            self._subtitle_task = None
        self._subtitle_task_project = None
        if self._released:
            return
        self._released = True
        opening = getattr(getattr(self, 'page', None), '_opening', None)
        if opening is not None:
            opening.close()
        if self._preflight:
            self._preflight.stop()
        if hasattr(self, '_plan_preview'):
            self._plan_preview.stop()
        self._run_generation += 1
        owner = (getattr(self, '_run_route', None) or {}).get('owner')
        if owner is not None and owner.event is self._cancelled:
            owner.cancel()
        else:
            self._cancelled.set()
        if hasattr(self, '_progress_clock'):
            self._progress_clock.stop()
        if hasattr(self, 'filename_prefix'):
            try: self._confirm_affixes()
            except (OSError, RuntimeError): pass
        preview, self._preview_widget = self._preview_widget, None
        if preview is None:
            return
        pause = getattr(preview, 'set_paused', None)
        if callable(pause):
            try: pause(True)
            except RuntimeError: pass
        controller = getattr(preview, 'controller', None)
        if controller is not None and self._preview_volume_before_export is not None:
            try: _post_preview_volume(controller, self._preview_volume_before_export)
            except RuntimeError: pass
        self._preview_volume_before_export = None
        for signal, callback in ((preview.position_changed, self._preview_position_changed),
                                 (preview.playback_state_changed, self._preview_state_changed)):
            if not self._preview_signals_connected:
                break
            try:
                signal.disconnect(callback)
            except (RuntimeError, TypeError):
                pass
        self._preview_signals_connected = False
        if preview.parentWidget() is self._preview_origin_parent:
            return
        preview.hide()
        restore = getattr(self._preview_origin_parent, 'set_canvas', None)
        if self._preview_origin_index < 0 and callable(restore):
            restore(preview)
            return
        if self._preview_origin_layout is not None and self._preview_origin_layout.indexOf(preview) < 0:
            current_parent = preview.parentWidget()
            if current_parent is not None and current_parent.layout() is not None:
                current_parent.layout().removeWidget(preview)
            if self._preview_origin_cell is not None:
                self._preview_origin_layout.addWidget(preview, *self._preview_origin_cell)
            elif self._preview_origin_index < 0:
                preview.setParent(self._preview_origin_parent)
            else:
                self._preview_origin_layout.insertWidget(max(0, self._preview_origin_index), preview, 1)
        elif self._preview_origin_layout is None:
            preview.setParent(self._preview_origin_parent)
        preview.show()

    def _back(self) -> None:
        if getattr(self, "_output_review", None) is not None:
            self._close_output_review()
            return
        if getattr(self, "outputs_panel", None) is not None:
            self.outputs_panel.return_button.click()
            return
        from .foreground_export_leave import prepare_to_leave
        if not prepare_to_leave(self):
            return
        self._confirm_affixes()
        try:
            self.release_preview()
        except Exception:
            pass
        self.back_requested.emit()
