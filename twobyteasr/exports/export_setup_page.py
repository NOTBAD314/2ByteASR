"""The setup view of the export page (design round 10, version 一, user-picked 2026-12-20).

「照现在的位置，全部摊开：左边设定、右边画面。进阶编码不用再展开，画面放到最大」 Three frames on the left (the file,
picture and sound, encoding), the picture as large as the window lets it be on the right with the timeline and
the export range under it, and one bar below with the whole path, what will be made and the buttons.
影片 / 音频 / 只要字幕 stand beside the title; 只要字幕 is ``export_subtitle_page``.

``StudioExportWorkspace`` owns the behaviour and the controls by name (``codec``, ``preview_host`` …); this
module builds them and puts them in their places.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea, QSizePolicy, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from ..design.elided_label import ElidedLabel
from ..design.plate_paint import PlateFrame
from ..design.presentation import field_width
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text
from .export_plates import (ExportButton, ExportChoiceBox, ExportFrame, ExportSegments, ExportSwitch, ExportTimelineSlider, LinkWords,
                            SpareWords, clock, fills_its_row)
from .export_setup_widgets import FIELD_HEIGHT, PresetChips, captioned, name_well, source_is_audio_only
from .subtitle_text_options import plain_checkbox

SIDE, GAP, BETWEEN = 24, 14, 16             # page margin, between frames, between the two columns
TITLE, FOOTER = 44, 68
AROUND = 12 + TITLE + 12 + GAP + FOOTER + 12        # everything above and below the two columns
TRANSPORT = 44
UNDER_PICTURE = 2 * (13 + TRANSPORT)        # the timeline and the range row with their gaps
TWO_POINTS = 496                            # the in and out points beside each other, with the frame round them


def column_widths(width: int, height: int, ratio: float, compact: bool, under: int = UNDER_PICTURE) -> int:
    """How wide the settings may be: the picture takes the height first, the rest is the settings'.

    A 16:9 picture that fills the height leaves 553 px of 1640; a portrait one leaves more than the
    settings can use, so they stop at 760 and the picture gets a wider stage.
    """
    least, most = 480, 760
    if compact:
        room = width - 2 * SIDE - BETWEEN - TWO_POINTS
        least, most = max(360, min(410, room)), max(360, min(460, room))
    picture = max(0, height - AROUND - 24 - under) * min(21 / 9, max(4 / 3, ratio))
    return round(max(least, min(most, width - 2 * SIDE - BETWEEN - picture - 24)))


def _scroll(name: str, viewport: str) -> QScrollArea:
    area = QScrollArea()
    area.setObjectName(name)
    area.viewport().setObjectName(viewport)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return area


def _row(*items, spacing: int = 10) -> QHBoxLayout:
    """(widget, stretch) pairs side by side."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(spacing)
    for widget, stretch in items:
        row.addWidget(widget, stretch)
    return row


class RowWhenNeeded(QWidget):
    """A row that takes no room while everything in it is hidden."""

    def __init__(self, *items):
        super().__init__()
        self.setLayout(_row(*items))
        self._items = [widget for widget, _stretch in items]
        for widget in self._items:
            widget.installEventFilter(self)

    def eventFilter(self, _watched, event):  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            self.setVisible(any(not widget.isHidden() for widget in self._items))
        return False


class ExportSetupPage(QWidget):
    def __init__(self, workspace):
        super().__init__()
        self.w = workspace
        self._warm_running = workspace._preflight is not None
        self.pending = self._warm_running and workspace._preview_widget is not None
        if self.pending:
            # The project-load heap sweep can otherwise land between moving
            # mpv and the first frame. Use the existing time and memory guard.
            from contextlib import ExitStack
            from ..playback.playback_gc_budget import gui_collection_window
            self._opening = ExitStack()
            self._opening.enter_context(gui_collection_window('export_setup', max_seconds=2))
            self.destroyed.connect(self._opening.close)
        self.setObjectName("exportSetupPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root = QVBoxLayout(self)
        root.setContentsMargins(SIDE, 12, SIDE, 12)
        root.setSpacing(12)
        root.addWidget(self._title_row())
        self.media = QWidget()
        media = QVBoxLayout(self.media)
        media.setContentsMargins(0, 0, 0, 0)
        media.setSpacing(GAP)
        body = QHBoxLayout()
        body.setSpacing(BETWEEN)
        body.addWidget(self._settings(), 1000)
        body.addWidget(self._picture(), 1)
        media.addLayout(body, 1)
        media.addWidget(self._footer())
        root.addWidget(self.media, 1)
        self.kind = "video"
        self.subtitles = None
        if self.pending:
            # File name, destination, preview and range are usable now. Until
            # the codec controls exist there is no layout to preflight.
            workspace.output_kind_choice.setEnabled(False)
            self.container.setEnabled(False)
        if workspace._preflight is None:
            self.prepare_subtitles()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._warm_running:
            self._warm_running = False
            if self.pending:
                from ..playback.playback_gc_budget import note_gui_interaction
                note_gui_interaction()
                QTimer.singleShot(16, self, self._prepare_picture)
            QTimer.singleShot(220, self.w, self.w._prepare_running)

    def _prepare_picture(self):
        if not self.pending or self.w._released or hasattr(self.w, 'picture_card'):
            return
        from ..playback.playback_gc_budget import note_gui_interaction
        note_gui_interaction()
        self._column.takeAt(self._column.count()-1)
        self._picture_and_sound(self._column)
        self.w.picture_card.setEnabled(False)
        self._column.addStretch(226)
        QTimer.singleShot(16, self, self.finish_setup)

    def finish_setup(self):
        """Finish before a programmatic mode change or after the first visible frame."""
        w = self.w
        if not self.pending or w._released:
            return
        self._prepare_picture()
        self._column.takeAt(self._column.count()-1)
        self._encoding(self._column)
        self.pending = False
        self.show_kind("video")
        w.output_kind_choice.setEnabled(True)
        self.container.setEnabled(True)
        w.picture_card.setEnabled(True)
        w._restore_export_preferences()
        QTimer.singleShot(0, self, self._opening.close)

    def prepare_subtitles(self):
        """Build hidden subtitle controls during ticket verification or an immediate mode change."""
        if self.subtitles is not None:
            return
        from .export_subtitle_page import SubtitleFilesPage
        w = self.w
        self.subtitles = SubtitleFilesPage(w)
        self.subtitles.hide()
        self.layout().addWidget(self.subtitles, 1)
        if w._preflight is not None:
            w._subtitle_destination_changed(w._selected_subtitle_destination_mode(), persist=False)
            self.subtitles.fit(w.width(), w._compact_layout)
            if w._preflight.checked is not None:
                tell_issues(self.subtitles.issues, len(w._preflight.checked.issues))
            elif w._preflight.error:
                w._preflight._status('预检失败，请查看预检错误')
            elif w._preflight.pending:
                w._preflight._status('正在准备工程预检…')
            w._preflight._buttons()

    # ---- the title ---------------------------------------------------------------
    def _title_row(self) -> QWidget:
        w, holder = self.w, QWidget()
        holder.setFixedHeight(TITLE)
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        back = w.back_button = ExportButton(role="pill", height=38, depth=3, radius=12, size=15, pad=14, ground="window")
        bind_text(back, "返回字幕工作台")
        back.setObjectName("exportBackButton")
        install_themed_icon(back, "fa5s.arrow-left", "secondary")
        back.clicked.connect(w._back)
        w.setup_title = QLabel()
        w.setup_title.setObjectName("exportPageTitle")
        bind_text(w.setup_title, "导出")
        w.output_kind = w._combo((("影片", "video"), ("音频", "audio"), ("只要字幕", "subtitles")))
        from .audio_export_ui import change_mode
        w.output_kind.currentIndexChanged.connect(lambda: change_mode(w))
        w.output_kind_choice = ExportSegments(w.output_kind, on_window=True)
        w.output_kind_choice.setMaximumWidth(330)
        w.output_kind_choice.setMinimumWidth(150)
        for name in ("toolTip", "accessibleName"):
            bind_text(w.output_kind_choice, "导出类型", property=name)
        w.source_pill = QLabel()
        w.source_pill.setObjectName("exportSourcePill")
        bind_text(w.source_pill, "源是音频 · 黑色画面")
        w.source_pill.setVisible(source_is_audio_only(w.project))
        w.export_context = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideMiddle)
        w.export_context.setObjectName("exportPageContext")
        w.export_context.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        w.renderer_badge = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideRight)
        w.renderer_badge.setObjectName("exportRendererBadge")
        w.renderer_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        row.addWidget(back)
        row.addWidget(w.setup_title)
        row.addWidget(w.output_kind_choice, 100)
        row.addWidget(w.source_pill)
        row.addWidget(w.export_context, 1)
        row.addWidget(w.renderer_badge)
        w._refresh_context()
        return holder

    # ---- the left column ---------------------------------------------------------
    def _settings(self) -> QScrollArea:
        w = self.w
        scroll = w.settings_scroll = _scroll("exportSettingsScroll", "exportSettingsViewport")
        scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        settings = QWidget()
        settings.setObjectName("exportSettingsPage")
        column = QVBoxLayout(settings)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(GAP)
        scroll.setWidget(settings)
        self._file(column)
        self._column = column
        if self.pending:
            column.addStretch(272 + 226)
        else:
            self._picture_and_sound(column)
            self._encoding(column)
        return scroll

    def prepare_audio(self):
        w = self.w
        if hasattr(w, 'audio_delivery'):
            return
        from .audio_export_ui import AudioExportControls, AudioFormats
        w.audio_formats = AudioFormats(w)
        w.audio_delivery = AudioExportControls(w)
        index = self._column.indexOf(w.encoding_card)
        self._column.insertWidget(index, w.audio_formats, 290)
        self._column.insertWidget(index + 1, w.audio_delivery, 190)

    def _file(self, column: QVBoxLayout) -> None:
        w = self.w
        frame = w.file_card = ExportFrame("输出文件", "前缀、后缀和位置会记住")
        from .export_preferences import clean_affix
        assets = {asset.canonical_source for asset in w.project.media_pool}
        stem = (str(w.project.studio_state.get("project_name") or (w.project_path.stem if w.project_path else "字幕视频"))
                if len(assets) > 1 else Path(w.project.media.path).stem)
        saved = w._saved_export_preferences
        suffix = clean_affix(saved.get("suffix", w._settings.value("render/export_suffix", "")))
        try:
            affixes = json.loads(str(w._settings.value("render/affixes_v1", "{}")))
        except (ValueError, TypeError):
            affixes = {}
        if not isinstance(affixes, dict):
            affixes = {}
        w._filename_source = str(w.project_path or w.project.media.path)
        if affixes.get("base_source") == w._filename_source:
            stem = str(affixes.get("base", stem))
        w.filename = field_width(QLineEdit(stem), "expanding", size="compact")
        w.filename.textChanged.connect(w._target_changed)
        w.filename.editingFinished.connect(w._save_affix_preferences)
        from .export_affix import ExportAffixCombo
        w.filename_prefix = ExportAffixCombo(str(affixes.get("prefix", saved.get("prefix", ""))),
                                             affixes.get("prefix_history", []), "前缀")
        w.filename_suffix = ExportAffixCombo(str(affixes.get("suffix", suffix)), affixes.get("suffix_history", []), "后缀")
        for widget, short, hint in ((w.filename_prefix, "前缀", "前缀，可留空"), (w.filename_suffix, "后缀", "后缀，可留空")):
            # Short words inside the chip; the whole hint on hover.
            bind_text(widget.lineEdit(), short, property="placeholderText")
            bind_text(widget, hint, property="toolTip")
            widget.currentTextChanged.connect(w._target_changed)
            widget.confirmed.connect(w._save_affix_preferences)
        w.filename_extension = QLabel(".mp4")
        self.well = name_well(w.filename_prefix, w.filename, w.filename_suffix, w.filename_extension)
        frame.rows.addWidget(self.well, 1)
        # The whole name stays readable for checks; the well and the bar below show it.
        w.complete_name_preview = QLabel(frame)
        w.complete_name_preview.hide()
        fallback = w.project_path.parent / "exports" if w.project_path else Path(w.project.media.path).parent
        folder = str(saved.get("directory") or w._settings.value("render/last_export_directory", "") or "")
        from .studio_export_ui import _directory_is_writable
        usable = bool(folder and Path(folder).is_dir() and _directory_is_writable(Path(folder)))
        w.directory = field_width(QLineEdit(folder if usable else str(fallback)), "expanding", size="compact")
        if folder and not usable:
            bind_text(w.directory, "上次保存目录不存在或不可写，已回退到工程导出目录。", property="toolTip")
        w.directory.textChanged.connect(w._target_changed)
        choose = w.choose_folder = folder_button()
        choose.clicked.connect(w._choose_directory)
        w.extension = w._combo((("MP4", "mp4"), ("MKV", "mkv"), ("MOV", "mov"), ("WebM / AV1", "webm")))
        w.extension.currentIndexChanged.connect(w._container_changed)
        self.container = captioned("格式", w.extension)
        self.container.setMaximumWidth(170)
        frame.rows.addLayout(_row((captioned("保存位置", w.directory, role="expanding"), 3), (choose, 0), (self.container, 2)), 1)
        column.addWidget(frame, 174)

    def _picture_and_sound(self, column: QVBoxLayout) -> None:
        w = self.w
        frame = w.picture_card = w.video_group = w.video_audio_group = ExportFrame("画面与声音")
        w.burn_plain = plain_checkbox(w.project, ExportSwitch)
        bind_text(w.burn_plain, "不带标点")
        w.burn_plain.toggled.connect(w._target_changed)
        w.preset_menu_button = QToolButton()
        w.preset_menu_button.setObjectName("exportPresetMenu")
        install_themed_icon(w.preset_menu_button, "fa5s.ellipsis-h", "secondary")
        bind_text(w.preset_menu_button, "管理导出预设", property="accessibleName")
        bind_text(w.preset_menu_button, "管理预设：保存、另存为、删除", property="toolTip")
        menu = QMenu(w.preset_menu_button)
        menu.addAction("保存预设", w._save_current_preset)
        menu.addAction("另存为…", w._save_preset_as)
        menu.addSeparator()
        menu.addAction("删除自定义预设", w._delete_user_preset)
        from ..studio.creator_review import open_review
        w.creator_export_action = menu.addAction("创作者记忆…", lambda: open_review(w, w.project, kind="export"))
        from ..design.tool_menu import set_click_menu
        set_click_menu(w.preset_menu_button, menu)
        w.delivery_mode = w._combo((("智能导出", "auto"), ("Rust 快速导出", "rust"),
                                    ("完整进阶渲染", "full"),
                                    # its window is a script beside the source tree: an installed program has none
                                    *(() if getattr(sys, 'frozen', False) else (("独立救援导出", "rescue"),)),
                                    ("无损快速导出", "lossless"), ("智能渲染（精确剪切）", "smart")))
        w.delivery_mode.setObjectName("exportDeliveryMode")
        bind_text(w.delivery_mode, "导出加速方式", property="accessibleName")
        bind_text(w.delivery_mode, "无损模式保留视频原包，混音或音频边界不连续时单独编码音频。不会移动剪切点。", property="toolTip")
        w.delivery_mode.currentIndexChanged.connect(w._target_changed)
        w.burn_captions = ExportSwitch()
        bind_text(w.burn_captions, "烧录")
        bind_text(w.burn_captions, "将字幕烧录到视频画面", property="toolTip")
        bind_text(w.burn_captions, "烧录字幕", property="accessibleName")
        w.burn_captions.setChecked(True)
        w.burn_captions.toggled.connect(w.burn_plain.setEnabled)
        w.burn_captions.toggled.connect(w._target_changed)
        frame.head.setSpacing(3)
        frame.head.setContentsMargins(2, 0, 2, 0)
        frame.head.addWidget(w.burn_captions)
        frame.head.addWidget(w.burn_plain)
        frame.head.addWidget(w.preset_menu_button)

        w.preset = field_width(ExportChoiceBox(), "preferred", size="compact")
        w._reload_preset_combo()
        remembered = str(w._settings.value("render/preset", "recommended") or "recommended")
        w.preset.setCurrentIndex(max(0, w.preset.findData(remembered)))
        w.preset.currentIndexChanged.connect(w._preset_changed)
        w.preset_chips = PresetChips(w.preset)
        w.preset.setParent(w.preset_chips)
        w.preset.hide()
        frame.rows.addWidget(w.preset_chips, 15)

        w.codec = w._combo((("H.264", "h264"), ("HEVC / H.265", "hevc"), ("AV1", "av1")))
        w._apply_codec_capabilities()
        w.codec.currentIndexChanged.connect(w._codec_changed)
        w.quality = w._combo((("推荐", "recommended"), ("高质量", "high"), ("极高质量", "very_high"),
                              ("体积优先", "size"), ("自定义", "custom")))
        w.quality.currentIndexChanged.connect(w._quality_changed)
        resolutions = [("跟随源视频", (0, 0))]
        source_h = int(w.project.media.height or 0)
        for width, height in ((3840, 2160), (2560, 1440), (1920, 1080), (1280, 720)):
            if not source_h or height <= max(1080, source_h):
                resolutions.append((f"{width} × {height}", (width, height)))
        resolutions.append(("自定义", (-1, -1)))
        w.resolution = w._combo(resolutions)
        w.resolution.currentIndexChanged.connect(w._resolution_changed)
        w.fps = w._combo((("源帧率", 0.0), ("60 fps", 60.0), ("30 fps", 30.0), ("24 fps", 24.0), ("自定义", -1.0)))
        w.fps.currentIndexChanged.connect(w._fps_changed)
        w.audio = w._combo((("直接复制", "copy"), ("保留独立音轨", "separate"), ("AAC", "aac"), ("无音频", "none")))
        w.audio.currentIndexChanged.connect(w._audio_changed)
        w.parallel_segments = w._combo((("自动", 0), ("标准（单路）", 1), ("加速（双路）", 2),
                                        ("最多 4 路", 4), ("最多 5 路", 5), ("最多 6 路", 6)))
        w.parallel_segments.setObjectName("exportParallelSegments")
        acceleration = captioned("导出加速方式", w.delivery_mode)
        bind_text(acceleration, "视频并行编码。自动根据任务和可用资源选择。并行加速时，压制画面显示的是第一段。", property="toolTip")
        grid = QGridLayout()
        grid.setSpacing(10)
        for index, cell in enumerate((captioned("编码", w.codec), captioned("分辨率", w.resolution), captioned("帧率", w.fps),
                                      captioned("质量", w.quality), captioned("音频", w.audio), acceleration)):
            grid.addWidget(cell, index // 3, index % 3)
        for index in range(3):
            grid.setColumnStretch(index, 1)
        frame.rows.addLayout(grid, 19)
        w.shadow_compat = ExportSwitch()
        bind_text(w.shadow_compat, "高速相容导出 · 本次接受 ASS 字影不柔化")
        bind_text(w.shadow_compat, "仅智能导出可用。字影边缘会变硬，其他不支持的效果仍用完整渲染。需 H.264 均衡、VBR、AAC 192 或无音频。", property="toolTip")
        def sync_shadow():
            w.shadow_compat.setChecked(False)
            w.shadow_compat.setVisible(w.delivery_mode.currentData() == 'auto' and w.burn_captions.isChecked())
        w.delivery_mode.currentIndexChanged.connect(sync_shadow)
        w.burn_captions.toggled.connect(sync_shadow)
        sync_shadow()
        frame.rows.addWidget(w.shadow_compat)
        w.incremental = ExportSwitch()
        w.incremental.setObjectName('exportIncremental')
        w.incremental.toggled.connect(w._target_changed)
        bind_text(w.incremental, '断点续算与增量重导出 · 复用已验证的段')
        bind_text(w.incremental, 'H.264 MP4/MOV，x264 或 NVIDIA。首次按独立 GOP 编码，需要额外时间和磁盘。重开后在导出队列继续。不能安全切分的合成会完整渲染。', property='toolTip')
        def sync_incremental():
            w.incremental.setVisible(w.delivery_mode.currentData() == 'full')
        w.delivery_mode.currentIndexChanged.connect(sync_incremental)
        sync_incremental()
        frame.rows.addWidget(w.incremental)
        # What the quality means is said on its cell, so the heading stays one line.
        w.quality_hint = w.quality._caption_host
        self._custom_numbers(frame)
        column.addWidget(frame, 272)

    def _custom_numbers(self, frame: ExportFrame) -> None:
        """Own size, own frame rate and the AAC rate: each shows only once it is chosen above."""
        w = self.w
        media = w.project.media
        w.custom_resolution_width, w.custom_resolution_height = QSpinBox(), QSpinBox()
        for spin, low, high, value in ((w.custom_resolution_width, 160, 7680, max(1920, int(media.width or 0))),
                                       (w.custom_resolution_height, 90, 4320, max(1080, int(media.height or 0)))):
            spin.setRange(low, high)
            spin.setValue(value)
            field_width(spin, "numeric", size="compact")
            spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            spin.valueChanged.connect(w._target_changed)
        w.custom_resolution_separator = QLabel("×")
        w.custom_resolution_separator.setObjectName("exportFieldLabel")
        w.custom_resolution_label = QLabel("自定义尺寸")
        pair = QWidget()
        pair.setLayout(_row((w.custom_resolution_width, 1), (w.custom_resolution_separator, 0),
                            (w.custom_resolution_height, 1), spacing=6))
        w.custom_resolution_host = captioned("", pair, label=w.custom_resolution_label)
        for spin in (w.custom_resolution_width, w.custom_resolution_height):
            spin.setMinimumWidth(0)
            spin.setMaximumWidth(16777215)
            spin.setFixedHeight(FIELD_HEIGHT)
        w.custom_fps = QSpinBox()
        w.custom_fps.setRange(1, 240)
        w.custom_fps.setValue(30)
        w.custom_fps.setSuffix(" fps")
        field_width(w.custom_fps, "numeric", size="compact")
        w.custom_fps.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        w.custom_fps_label = QLabel("自定义帧率")
        w.custom_fps_host = captioned("", w.custom_fps, label=w.custom_fps_label, role="numeric")
        w.custom_fps.valueChanged.connect(w._target_changed)
        w.audio_bitrate = w._combo(tuple((f"{value} kbps", value) for value in (128, 192, 256, 320)))
        w.audio_bitrate.setCurrentIndex(1)
        w.audio_bitrate.currentIndexChanged.connect(w._target_changed)
        w.audio_bitrate_label = QLabel("AAC 码率")
        w.audio_bitrate_host = captioned("", w.audio_bitrate, label=w.audio_bitrate_label)
        frame.rows.addWidget(RowWhenNeeded((w.custom_resolution_host, 2), (w.custom_fps_host, 1), (w.audio_bitrate_host, 1)), 9)
        for widget in (w.custom_resolution_width, w.custom_resolution_height, w.custom_resolution_separator,
                       w.custom_resolution_label, w.custom_resolution_host, w.custom_fps, w.custom_fps_label, w.custom_fps_host,
                       w.audio_bitrate, w.audio_bitrate_label, w.audio_bitrate_host):
            widget.hide()

    def _encoding(self, column: QVBoxLayout) -> None:
        w = self.w
        frame = w.encoding_card = ExportFrame("高级编码")
        w.actual_encoder_hint = frame.note
        # Two numbers nobody needs for a normal export stay behind one word; they come out by
        # themselves when one of them has been set.
        w.expert_button = LinkWords()
        w.expert_button.setCheckable(True)
        w.expert_button.toggled.connect(self._show_expert)
        frame.head.addWidget(w.expert_button)
        w.encoder = field_width(ExportChoiceBox(), "preferred", size="compact")
        w._populate_encoders()
        w.encoder.currentIndexChanged.connect(w._encoder_changed)
        w.encoder_preset = w._combo((("最快", "fastest"), ("极速", "turbo"),
                                     ("快速", "fast"), ("均衡（推荐）", "balanced"),
                                     ("高质量", "quality"), ("最高质量", "best")))
        w.encoder_preset.setItemData(w.encoder_preset.findData("turbo"),
                                     "NVENC 使用 p2，其他编码器按快速处理。", Qt.ItemDataRole.ToolTipRole)
        w.encoder_preset.setCurrentIndex(w.encoder_preset.findData("balanced"))
        frame.rows.addLayout(_row((captioned("编码器", w.encoder, role="preferred"), 1),
                                  (captioned("编码速度", w.encoder_preset), 1),
                                  (captioned("并行编码", w.parallel_segments), 1)), 10)
        w.rate_control = field_width(ExportChoiceBox(), "compact", size="compact")
        w.rate_control.currentIndexChanged.connect(w._rate_control_changed)
        w.rate_control_choice = ExportSegments(w.rate_control)
        for name in ("toolTip", "accessibleName"):
            bind_text(w.rate_control_choice, "质量控制方式", property=name)
        frame.rows.addWidget(w.rate_control_choice)

        w.quality_value, w.bitrate, w.max_bitrate, w.gop = (QSpinBox() for _ in range(4))
        for spin, low, high, value, unit in ((w.quality_value, 0, 63, 20, ""), (w.bitrate, 100, 200_000, 8000, " kbps"),
                                             (w.max_bitrate, 100, 300_000, 12000, " kbps"), (w.gop, 0, 600, 0, "")):
            spin.setRange(low, high)
            spin.setValue(value)
            spin.setSuffix(unit)
            field_width(spin, "numeric", size="compact")
            spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        w.quality_value_label, w.bitrate_label, w.max_bitrate_label = QLabel("质量"), QLabel("目标码率"), QLabel("最大码率")
        numbers = [captioned("", spin, label=label, role="numeric") for spin, label in (
            (w.quality_value, w.quality_value_label), (w.bitrate, w.bitrate_label), (w.max_bitrate, w.max_bitrate_label))]
        for spin in (w.quality_value, w.bitrate, w.max_bitrate):
            spin.valueChanged.connect(w._manual_encoding_changed)
        w.profile = w._combo((("自动", ""), ("High", "high"), ("Main", "main")))
        w.level = w._combo((("自动", ""), ("4.1", "4.1"), ("5.1", "5.1")))
        w.pixel_format = w._combo((("yuv420p", "yuv420p"), ("yuv420p10le", "yuv420p10le")))
        for field in (w.encoder_preset, w.profile, w.level, w.pixel_format):
            field.currentIndexChanged.connect(w._target_changed)
        w.gop.valueChanged.connect(w._target_changed)
        bind_text(w.gop, "自动", property="specialValueText")
        cells = []
        for caption, field, hint in (("兼容档位", w.profile, "控制编码兼容性。通常保持自动即可。"),
                                     ("颜色格式", w.pixel_format, "影响颜色格式和兼容性。yuv420p 兼容性最好。"),
                                     ("解码等级", w.level, "限制解码复杂度。除特殊播放设备外建议自动。"),
                                     ("关键帧间隔", w.gop, "关键帧间隔。一般无需手动修改。")):
            cell = captioned(caption, field)
            bind_text(cell, hint, property="toolTip")
            cells.append(cell)
        self._numbers, self._formats, self._expert = numbers, cells[:2], cells[2:]
        for cell in (*numbers, *cells):
            cell.setParent(frame)       # a layout shows a newcomer later, and ``arrange_encoding`` asks who is shown
        self._cells = QGridLayout()
        self._cells.setSpacing(10)
        for index in range(6):
            self._cells.setColumnStretch(index, 1)
        self._cell_rows: tuple = ()
        frame.rows.addLayout(self._cells, 10)
        w.expert_panel = self._expert[0]
        column.addWidget(frame, 226)
        self._show_expert(False)
        w._encoder_changed()

    def _show_expert(self, shown: bool) -> None:
        bind_text(self.w.expert_button, "收起" if shown else "更多")
        for cell in self._expert:
            cell.setVisible(shown)
        self.arrange_encoding()

    def arrange_encoding(self) -> None:
        """One number and the two formats share a row; two numbers (a limit as well) take a row of their own."""
        shown = [cell for cell in self._numbers if not cell.isHidden()]
        rows = [shown, self._formats] if len(shown) > 1 else [[*shown, *self._formats]]
        if not self._expert[0].isHidden():
            rows.append(self._expert)
        plan = tuple(tuple(row) for row in rows)
        if plan == self._cell_rows:
            return
        for cell in (*self._numbers, *self._formats, *self._expert):
            self._cells.removeWidget(cell)
        for index in range(3):
            self._cells.setRowStretch(index, 0)
        self._cell_rows = plan
        for index, row in enumerate(plan):
            span = 6 // len(row)
            for place, cell in enumerate(row):
                self._cells.addWidget(cell, index, place * span, 1, span)
            self._cells.setRowStretch(index, 1)

    # ---- the right column --------------------------------------------------------
    def _picture(self) -> QScrollArea:
        w = self.w
        panel = w.preview_panel = PlateFrame("work")
        panel.setObjectName("exportPreviewPanel")
        panel.setProperty("plate", "work")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(13)
        w.preview_host = QFrame()
        w.preview_host.setObjectName("exportPreviewHost")
        w.preview_host.setMinimumSize(520, 292)
        w.preview_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        w.preview_host_layout = QVBoxLayout(w.preview_host)
        w.preview_host_layout.setContentsMargins(0, 0, 0, 0)
        if w._preview_widget is None:
            w.preview = QLabel("当前视频预览\n播放器将在 Studio 中复用")
            w.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w.preview.setObjectName("exportPreviewFallback")
            w.preview.setStyleSheet("color:#f8f5ee;padding:20px")
            w.preview_host_layout.addWidget(w.preview)
            w._load_cover()
        layout.addWidget(w.preview_host, 1)

        w.preview_play_button = ExportButton(height=41, depth=3, size=15, pad=18, ground="work")
        w.preview_play_button.setObjectName("exportPlayButton")
        w.preview_play_button.setFixedWidth(52)
        w.preview_play_button.clicked.connect(w._toggle_preview)
        w._preview_state_changed(True)
        w.preview_time = QLabel(clock(0, True))
        w.duration_label = QLabel(clock(w._duration_ms(), True))
        for label in (w.preview_time, w.duration_label):
            label.setObjectName("exportPreviewTime")
        w.duration_label.setProperty("end", True)
        w.preview_scrub = ExportTimelineSlider()
        w.preview_scrub.setRange(0, w._duration_ms())
        w.preview_scrub.seek_requested.connect(w._seek_preview)
        w.preview_scrub.valueChanged.connect(lambda value: w.preview_time.setText(clock(value, True)))
        transport = QWidget()
        transport.setFixedHeight(TRANSPORT)
        transport.setLayout(_row((w.preview_play_button, 0), (w.preview_time, 0), (w.preview_scrub, 1), (w.duration_label, 0),
                                 spacing=14))
        layout.addWidget(transport)
        from .output_caption_layout import OutputCaptionLayoutPreview
        w.output_layout_preview = OutputCaptionLayoutPreview(panel)
        w.output_layout_preview.hide()
        layout.addWidget(w.output_layout_preview)
        layout.addLayout(self._range(panel))
        if w.project_path and hasattr(w, "open_outputs"):
            w.outputs_button = ExportButton(role="quiet", height=36, depth=2, size=14, pad=12)
            w.outputs_button.setObjectName("exportOutputsButton")
            bind_text(w.outputs_button, "成片清单与交付检查")
            w.outputs_button.clicked.connect(lambda: w.open_outputs())
            layout.addWidget(w.outputs_button)

        scroll = w.preview_scroll = _scroll("exportPreviewScroll", "exportPreviewViewport")
        if os.name == "nt" and w._preview_widget is not None:
            # Clip mpv both at the picture and at the visible scroll area. Qt sizes the canvas to the
            # frame; mpv letterboxes inside it. The moving panel must itself move a HWND during scroll.
            for clip in (scroll.viewport(), panel, w.preview_host):
                clip.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
                clip.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        scroll.setWidget(panel)
        scroll.installEventFilter(w)
        return scroll

    def _range(self, panel: QWidget) -> QVBoxLayout:
        """整个视频 / 入点到出点, the two points and 清除范围 on one row; on two in a narrow column."""
        w = self.w
        w.export_range = w._combo((("整个视频", "all"), ("入点到出点", "in_out")))
        w.export_range.currentIndexChanged.connect(w._range_mode_changed)
        w.export_range_choice = ExportSegments(w.export_range)
        w.export_range_choice.setMinimumWidth(180)
        from ..studio.project_range_ui import ProjectRangeBar
        w.project_range_bar = bar = ProjectRangeBar(lambda: w.project, lambda: w.preview_scrub.value(), w._seek_preview,
                                                    getattr(w.parentWidget(), "undo_stack", None), w)
        bar.layout().setContentsMargins(0, 0, 0, 0)
        bar.layout().setSpacing(10)
        for field in bar.fields:
            field.setMinimumWidth(96)
            field.setMaximumWidth(16777215)
        for segment in bar.findChildren(QFrame, "rangeSegment"):
            segment.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            segment.setFixedHeight(TRANSPORT)
            bar.layout().setStretchFactor(segment, 1)
        bar.changed.connect(w._update_range)
        bar.changed.connect(self._range_changed)
        # 清除范围 belongs to the row, and the bar's line is only shown when it has a problem to tell:
        # how long the range is stands in the bar below.
        self.clear_range = bar.findChild(QWidget, "rangeClear")
        for widget in (bar.status, self.clear_range):
            bar.layout().removeWidget(widget)
            widget.setParent(panel)
        bar.problem_shown.connect(bar.status.setVisible)
        bar.status.hide()
        w.range_label = QLabel(panel)               # kept for code that reads the range in words
        w.range_label.setObjectName("exportRangeLabel")
        w.range_label.hide()
        box = QVBoxLayout()
        box.setSpacing(10)
        w._range_grid = grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        box.addWidget(bar.status)
        self._stacked = None
        self.stack_range(False)
        self._range_changed()
        return box

    def _range_changed(self) -> None:
        from ..projects.project_range import range_points
        self.clear_range.setEnabled(range_points(self.w.project) != (None, None))

    def stack_range(self, stacked: bool) -> None:
        if self._stacked is stacked:
            return
        self._stacked = self.w._range_stacked = stacked
        grid, choice, bar, clear = self.w._range_grid, self.w.export_range_choice, self.w.project_range_bar, self.clear_range
        for widget in (choice, bar, clear):
            grid.removeWidget(widget)
        middle = Qt.AlignmentFlag.AlignVCenter
        if stacked:
            choice.setMaximumWidth(16777215)
            grid.addWidget(choice, 0, 0, 1, 2)
            grid.addWidget(clear, 0, 2, middle)
            grid.addWidget(bar, 1, 0, 1, 3)
        else:
            choice.setMaximumWidth(260)
            grid.addWidget(choice, 0, 0)
            grid.addWidget(bar, 0, 1)
            grid.addWidget(clear, 0, 2, middle)
        choice.setFixedHeight(42)

    def fit_range(self, width: int) -> None:
        """One row only when the choice, both points and 清除范围 fit beside each other."""
        # Windows may clamp a top-level workspace to a small high-DPI desktop.
        narrow = width < 445
        self.w.preview_scrub.parentWidget().layout().setSpacing(4 if narrow else 14)
        self.w.duration_label.setVisible(width >= 355)
        self.w.project_range_bar.layout().setDirection(
            QHBoxLayout.Direction.TopToBottom if narrow else QHBoxLayout.Direction.LeftToRight)
        if self.w._compact_layout:
            self.w.preview_host.setMinimumWidth(230 if narrow else 360)
        choice = max(self.w.export_range_choice._needed_width(), 220)
        needed = choice + self.w.project_range_bar.minimumSizeHint().width() + self.clear_range.sizeHint().width() + 2 * 10 + 24
        self.w.export_range_choice.setMinimumWidth(122 if narrow else min(choice, 260) if width >= needed else 180)
        self.stack_range(width < needed)

    # ---- the bar below -----------------------------------------------------------
    def _footer(self) -> QWidget:
        w = self.w
        bar, row, words = footer_bar(plan_line=True)
        w.status = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideMiddle)
        w.status.setObjectName("exportOutputPath")
        w.summary = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideRight)
        w.summary.setObjectName("exportSummaryBody")
        w.summary.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        w.estimated_size = SpareWords("", minimum=0, mode=Qt.TextElideMode.ElideRight)
        w.estimated_size.setObjectName("exportEstimate")
        w.delivery_summary = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideRight)
        w.delivery_summary.setObjectName("exportOutputPath")
        words.setSpacing(0)
        # Show the decision above the entire row. Beside the four actions
        # Windows elided the percentages even though the tooltip was complete.
        w.delivery_summary.setContentsMargins(28, 0, 12, 0)
        w.delivery_summary.setFixedHeight(20)
        bar.layout().insertWidget(0, w.delivery_summary)
        words.addWidget(w.status)
        words.addLayout(_row((w.summary, 0), (w.estimated_size, 1), spacing=14))
        w.subtitle_issues_button = issues_button(w)
        w.queue_button = ExportButton(role="quiet", height=46, depth=3, size=16, pad=20)
        bind_text(w.queue_button, "加入队列")
        w.queue_button.setObjectName("exportQueueButton")
        w.queue_button.clicked.connect(lambda _checked=False: w._enqueue())
        # 2026-12-09 (user): export in the background and go straight back to editing.
        from .background_exports_ui import follow_enabled
        w.background_button = ExportButton(role="quiet", height=46, depth=3, size=16, pad=20)
        bind_text(w.background_button, "后台导出")
        bind_text(w.background_button, "加入导出队列并回到编辑，可以接着打开下一个工程", property="toolTip")
        w.background_button.setObjectName("exportQueueButton")
        w.background_button.clicked.connect(w._export_in_background)
        follow_enabled(w.queue_button, w.background_button)
        w.export_button = ExportButton(height=46, depth=5, size=18, width=250)
        bind_text(w.export_button, "开始导出")
        w.export_button.setObjectName("exportStartButton")
        install_themed_icon(w.export_button, "fa5s.file-export", "on_accent")
        w.export_button.clicked.connect(w._start)
        for button in (w.subtitle_issues_button, w.queue_button, w.background_button, w.export_button):
            row.addWidget(button)
        return bar

    # ---- which kind of file --------------------------------------------------------
    def show_kind(self, kind: str) -> None:
        """影片, 音频 or 只要字幕: what each needs, in the same places."""
        w, self.kind = self.w, kind
        audio, files = kind == "audio", kind == "subtitles"
        self.media.setVisible(not files)
        if files:
            self.prepare_subtitles()
        if self.subtitles is not None:
            self.subtitles.setVisible(files)
        w.renderer_badge.setVisible(not files)
        w.source_pill.setVisible(kind == "video" and source_is_audio_only(w.project))
        for widget in (w.picture_card, w.encoding_card, self.container):
            widget.setVisible(not audio)
        if audio:
            self.prepare_audio()
        if hasattr(w, 'audio_delivery'):
            w.audio_formats.setVisible(audio)
            w.audio_delivery.setVisible(audio)
        w.delivery_summary.setVisible(not audio and not files)
        if (audio or files) and hasattr(w, '_plan_preview'):
            w._plan_preview.stop()
        w.subtitle_issues_button.setVisible(not audio)
        w.filename_extension.setVisible(not files)
        # One name for all three: the well moves to the frame that is shown.
        if files:
            self.subtitles.take_name(self.well)
        elif self.well.parentWidget() is not w.file_card:
            w.file_card.rows.insertWidget(1, self.well, 1)
        self.well.show()

    def fit(self, width: int, height: int) -> None:
        """Share the window: the picture takes the height, the settings the rest."""
        w = self.w
        compact = width < 1180 or height < 680
        w._compact_layout = compact
        media = w.project.media
        ratio = (media.width / media.height) if media.width and media.height else 16 / 9
        left = column_widths(width, height, ratio, compact)
        if self.width_left != (left, compact):
            self.width_left = (left, compact)
            w.settings_scroll.setMinimumWidth(360 if compact else 480)
            w.settings_scroll.setMaximumWidth(left)
            w.preview_host.setMinimumSize(*((360, 203) if compact else (520, 292)))
            w.export_button.least_width = 170 if compact else 250
            w.export_button.updateGeometry()
        if self.subtitles is not None:
            self.subtitles.fit(width, compact)

    width_left = None


def folder_button() -> ExportButton:
    button = fills_its_row(ExportButton(role="nav", height=43, depth=3, radius=13, size=18, pad=16))
    button.setObjectName("exportChooseFolder")
    button.setFixedWidth(52)
    install_themed_icon(button, "fa5s.folder-open", "secondary")
    for name in ("toolTip", "accessibleName"):
        bind_text(button, "选择…", property=name)
    return button


def footer_bar(*, plan_line=False) -> tuple[PlateFrame, QHBoxLayout, QVBoxLayout]:
    """(bar, its row, the two lines at its left)"""
    bar = PlateFrame("calm")
    bar.setObjectName("exportFooter")
    bar.setProperty("plate", "calm")
    bar.setFixedHeight(FOOTER)
    if plan_line:
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(0, 1, 0, 1)
        outer.setSpacing(0)
        row = QHBoxLayout()
        outer.addLayout(row, 1)
    else:
        row = QHBoxLayout(bar)
    row.setContentsMargins(28, 0, 12, 0)
    row.setSpacing(12)
    holder = QWidget()
    words = QVBoxLayout(holder)
    words.setContentsMargins(0, 0, 8, 0)
    words.setSpacing(2)
    row.addWidget(holder, 1, Qt.AlignmentFlag.AlignVCenter)
    return bar, row, words


def issues_button(w) -> ExportButton:
    button = ExportButton(role="quiet", height=46, depth=3, size=16, pad=20)
    button.setObjectName("exportIssuesButton")
    install_themed_icon(button, "fa5s.check-circle", "secondary")
    bind_text(button, "没有导出问题")
    button.clicked.connect(w._open_subtitle_issues)
    return button


def tell_issues(button: ExportButton, count: int) -> None:
    install_themed_icon(button, "fa5s.exclamation-circle" if count else "fa5s.check-circle", "secondary")
    if count:
        bind_text(button, "导出问题（{count}）…", count=count)
    else:
        bind_text(button, "没有导出问题")


__all__ = ["ExportSetupPage", "column_widths", "folder_button", "footer_bar", "issues_button", "tell_issues"]
