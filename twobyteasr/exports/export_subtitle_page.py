"""导出 › 只要字幕: which files, what they say, where they go, and what will be in them (2026-12-20).

It used to be a fold at the bottom of the video settings. The choices and their names on the workspace
(``subtitle_format_checks`` …) are the same, and so is the export; new is the right half, which shows the
beginning of every file that will be written (``subtitle_file_preview``).
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QScrollArea,
                               QVBoxLayout, QWidget)

from ..design.elided_label import ElidedLabel
from ..design.home_colours import home_colours
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr
from .export_plates import (ChoiceTrack, ExportButton, ExportCell, ExportFrame, ExportSegments, ExportSwitch, FormatTile,
                            TrackCheck, TrackRadio, listed)
from .studio_subtitle_export import has_translations, planned_subtitle_files, saved_language_choice
from .subtitle_export_widgets import FORMAT_CARDS
from .subtitle_file_preview import PreviewFile, SubtitleFilePreview
from .subtitle_text_options import SubtitleTextOptions

# In the order people reach for them; the long description is the tile's tooltip.
FORMATS = (("srt", "保留工程时间"), ("jianying", "直接在剪映里打开"), ("ass", "带样式和动画"), ("txt", "只有文字"),
           ("vtt", "网页播放器"), ("bcc", "上传 B 站字幕"), ("fcpxml", "Final Cut、达芬奇"), ("json", "给程序读"))
LANGUAGES = (("原文", "original"), ("译文", "translation"), ("双语两行", "bilingual"))
SPEAKERS = (("说话人合并", "combined"), ("每人一份", "per_speaker"), ("两种都要", "both"))
PLACES = (("视频旁边", "source"), ("工程的 exports", "project"), ("别的位置", "custom"))


class _QuietLines(QSyntaxHighlighter):
    """The numbers and times of a subtitle file step back behind what is said."""

    format_name = "srt"

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - Qt override
        if self.format_name in ("srt", "vtt", "jianying") and ("-->" in text or text.strip().isdigit()):
            quiet = QTextCharFormat()
            quiet.setForeground(QColor(home_colours().work.cell_soft))
            quiet.setFontWeight(QFont.Weight.Normal)
            self.setFormat(0, len(text), quiet)


class SubtitleFilesPage(QWidget):
    def __init__(self, workspace):
        super().__init__()
        self.w = workspace
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("exportSettingsScroll")
        self.scroll.viewport().setObjectName("exportSettingsViewport")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        settings = QWidget()
        settings.setObjectName("exportSettingsPage")
        column = QVBoxLayout(settings)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(14)
        self._files(column)
        self._words(column)
        self._place(column)
        self.scroll.setWidget(settings)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.scroll, 1)
        body.addWidget(self._preview())
        root.addLayout(body, 1)
        root.addWidget(self._footer())
        self.engine = SubtitleFilePreview(self)
        self.engine.ready.connect(self._show_text)
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(160)
        self._wait.timeout.connect(self._ask)
        self._planned: tuple = ()
        self._narrow = None

    # ---- the left column -----------------------------------------------------------
    def _files(self, column: QVBoxLayout) -> None:
        w = self.w
        frame = ExportFrame("要哪几种文件", "可以多选")
        frame.note.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        cards = {name: (title, hint) for name, title, hint in FORMAT_CARDS}
        self._tiles = QGridLayout()
        self._tiles.setSpacing(12)
        w.subtitle_format_checks = {}
        for name, note in FORMATS:
            title, hint = cards[name]
            tile = FormatTile(note)
            tile.setChecked(name == "srt")
            tile.setProperty("formatLabel", title)
            if title.isascii():
                tile.setText(title)
            else:
                bind_text(tile, title)
            bind_text(tile, hint, property="toolTip")
            tile.toggled.connect(w._refresh_subtitle_summary)
            w.subtitle_format_checks[name] = tile
        self._tile_columns = 0
        self._arrange_tiles(4)
        frame.rows.addLayout(self._tiles, 1)
        column.addWidget(frame, 250)

    def _arrange_tiles(self, columns: int) -> None:
        if columns == self._tile_columns:
            return
        tiles = list(self.w.subtitle_format_checks.values())
        for tile in tiles:
            self._tiles.removeWidget(tile)
        for index in range(4):
            self._tiles.setColumnStretch(index, int(index < columns))
            self._tiles.setRowStretch(index, int(index < len(tiles) // columns))
        for index, tile in enumerate(tiles):
            self._tiles.addWidget(tile, index // columns, index % columns)
        self._tile_columns = columns

    def _words(self, column: QVBoxLayout) -> None:
        w = self.w
        frame = ExportFrame("里面写什么")
        frame.note.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        saved_layers, saved_first = saved_language_choice(w._settings)        # shared with the 导出字幕 window
        w.subtitle_language_checks = {}
        for label, layer in LANGUAGES:
            item = TrackCheck()
            item.setChecked(layer in saved_layers)
            bind_text(item, label)
            item.toggled.connect(w._refresh_subtitle_summary)
            w.subtitle_language_checks[layer] = item
        bind_text(w.subtitle_language_checks["bilingual"], "双语（同一条两行）", property="toolTip")
        w.subtitle_language_row = ChoiceTrack(*w.subtitle_language_checks.values())
        translated = has_translations(w.project)
        w.subtitle_language_row.setVisible(translated)
        if translated:
            bind_text(frame.note, "语言可以多选，每种一份")
        w.subtitle_speaker_group, w.subtitle_speaker_modes = QButtonGroup(w), {}
        for label, mode in SPEAKERS:
            item = TrackRadio()
            item.setChecked(mode == "combined")
            item.setProperty("modeLabel", label)
            bind_text(item, label)
            item.toggled.connect(w._refresh_subtitle_summary)
            w.subtitle_speaker_group.addButton(item)
            w.subtitle_speaker_modes[mode] = item
        self._tracks = QGridLayout()
        self._tracks.setSpacing(10)
        self._speakers = ChoiceTrack(*w.subtitle_speaker_modes.values())
        frame.rows.addLayout(self._tracks)

        w.subtitle_text_options = options = SubtitleTextOptions(w.project, lambda: ExportSwitch(cell=True), sample=False)
        options.changed.connect(w._refresh_subtitle_summary)
        w.subtitle_translation_first = ExportSwitch(cell=True)
        bind_text(w.subtitle_translation_first, "译文在上")
        w.subtitle_translation_first.setChecked(saved_first)
        w.subtitle_translation_first.setVisible(translated)
        w.subtitle_translation_first.toggled.connect(w._refresh_subtitle_summary)
        bind_text(options.plain, "不带标点")
        bind_text(options.labels, "TXT 写上说话人名字")
        switches = QHBoxLayout()
        switches.setSpacing(10)
        for switch in (w.subtitle_translation_first, options.plain, options.labels):
            switches.addWidget(switch, 1)
        frame.rows.addLayout(switches, 1)
        frame.rows.addWidget(options)           # 剪映 tracks and ASS karaoke, when those files are chosen
        column.addWidget(frame, 190)

    def _arrange_tracks(self, beside: bool) -> None:
        grid, language = self._tracks, self.w.subtitle_language_row
        for widget in (language, self._speakers):
            grid.removeWidget(widget)
        grid.addWidget(language, 0, 0)
        if language.isHidden():
            grid.addWidget(self._speakers, 0, 0)
        elif beside:
            grid.addWidget(self._speakers, 0, 1)
        else:
            grid.addWidget(self._speakers, 1, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, int(beside and not language.isHidden()))

    def _place(self, column: QVBoxLayout) -> None:
        w = self.w
        self.place = frame = ExportFrame("存到哪里", "文件名和前缀、后缀与影片共用")
        saved = str(w._settings.value("subtitle/export_destination", "source") or "source")
        if saved not in {mode for _label, mode in PLACES}:
            saved = "source"
        w.subtitle_destination_group, w.subtitle_destination_modes = QButtonGroup(w), {}
        for label, mode in PLACES:
            item = TrackRadio()
            bind_text(item, label)
            item.setChecked(mode == saved)
            item.toggled.connect(lambda chosen, picked=mode: w._subtitle_destination_changed(picked if chosen else ""))
            w.subtitle_destination_group.addButton(item)
            w.subtitle_destination_modes[mode] = item
        frame.rows.addWidget(ChoiceTrack(*w.subtitle_destination_modes.values()))
        # The folder the user picked last; the cell shows where the files really go.
        w.subtitle_custom_directory = QLineEdit(str(w._settings.value("subtitle/custom_directory", "") or ""), frame)
        w.subtitle_custom_directory.setReadOnly(True)
        w.subtitle_custom_directory.hide()
        self.folder = ElidedLabel("", minimum=0)
        self.folder.setObjectName("exportCellValue")
        self.folder_cell = ExportCell("文件夹", self.folder)
        self.folder_cell.setCursor(Qt.CursorShape.ArrowCursor)
        from .export_setup_page import folder_button
        w.subtitle_custom_choose = folder_button()
        w.subtitle_custom_choose.clicked.connect(w._choose_subtitle_custom_directory)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.folder_cell, 1)
        row.addWidget(w.subtitle_custom_choose)
        frame.rows.addLayout(row, 1)
        column.addWidget(frame, 228)

    def take_name(self, well: QWidget) -> None:
        """The file name is shared with 影片 and 音频; here it stands under the folder."""
        if well.parentWidget() is not self.place:
            self.place.rows.addWidget(well, 1)

    # ---- the right column ------------------------------------------------------------
    def _preview(self) -> QWidget:
        self.right = frame = ExportFrame("预览", kind="work")
        self.choice = QComboBox()
        self.choice.currentIndexChanged.connect(self._ask_soon)
        self.files = ExportSegments(self.choice, small=True)
        self.files.setMaximumWidth(420)
        frame.head.addWidget(self.files, 100)
        self.text = QPlainTextEdit()
        self.text.setObjectName("exportFileText")
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        bind_text(self.text, "字幕文件的内容", property="accessibleName")
        self.quiet = _QuietLines(self.text.document())
        frame.rows.addWidget(self.text, 1)
        return frame

    def _footer(self) -> QWidget:
        from .export_setup_page import footer_bar, issues_button
        w = self.w
        bar, row, words = footer_bar()
        self.names = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideMiddle)
        self.names.setObjectName("exportOutputPath")
        w.subtitle_export_status = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideRight)
        w.subtitle_export_status.setObjectName("exportSummaryBody")
        words.addWidget(self.names)
        words.addWidget(w.subtitle_export_status)
        w.subtitle_open_folder = ExportButton(role="quiet", height=46, depth=3, size=16, pad=18)
        bind_text(w.subtitle_open_folder, "打开所在文件夹")
        w.subtitle_open_folder.clicked.connect(w._open_subtitle_export_folder)
        w.subtitle_copy_path = ExportButton(role="quiet", height=46, depth=3, size=16, pad=18)
        bind_text(w.subtitle_copy_path, "复制路径")
        w.subtitle_copy_path.clicked.connect(w._copy_subtitle_export_paths)
        self.issues = issues_button(w)
        w.subtitle_export_button = ExportButton(height=46, depth=5, size=18, width=250)
        bind_text(w.subtitle_export_button, "导出字幕")
        install_themed_icon(w.subtitle_export_button, "fa5s.closed-captioning", "on_accent")
        w.subtitle_export_button.clicked.connect(w._export_subtitles)
        for button in (w.subtitle_open_folder, w.subtitle_copy_path, self.issues, w.subtitle_export_button):
            row.addWidget(button)
        w.subtitle_open_folder.hide()
        w.subtitle_copy_path.hide()
        return bar

    def fit(self, width: int, compact: bool) -> None:
        right = round(max(320, (width - 64) * 0.43))
        left = width - 64 - right
        self.right.setFixedWidth(right)
        self.w.subtitle_export_button.least_width = 170 if compact else 250
        self.w.subtitle_export_button.updateGeometry()
        self._arrange_tiles(4 if left >= 620 else 2)
        beside = left >= 760
        if self._narrow is not beside:
            self._narrow = beside
            self._arrange_tracks(beside)

    # ---- what will be written ----------------------------------------------------------
    def layers(self) -> list:
        w = self.w
        if w.subtitle_language_row.isHidden():
            return []
        return [layer for layer, item in w.subtitle_language_checks.items() if item.isChecked()]

    def formats(self) -> list:
        return [name for name, tile in self.w.subtitle_format_checks.items() if tile.isChecked()]

    def speaker_mode(self) -> str:
        return next((mode for mode, item in self.w.subtitle_speaker_modes.items() if item.isChecked()), "combined")

    def options(self):
        from dataclasses import replace
        w = self.w
        made = w.subtitle_text_options.options(w.project, self.formats(), self.speaker_mode())
        return replace(made, language_layers=tuple(self.layers()), translation_first=w.subtitle_translation_first.isChecked())

    def show_folder(self, folder: Path | None, problem: str = "") -> None:
        if folder is None:
            bind_text(self.folder, "尚未选择自定义文件夹")
        else:
            self.folder.setText(str(folder))
        self.folder_cell.setToolTip(problem or (str(folder) if folder else ""))

    def refresh(self) -> None:
        """Follow every choice: which switches count, the names in the bar, the files in the preview."""
        w = self.w
        if not hasattr(w, "subtitle_export_status") or not hasattr(self, "engine"):
            return
        formats, mode, layers = self.formats(), self.speaker_mode(), self.layers()
        w.subtitle_text_options.refresh(w.project, set(formats), mode, layers=layers)
        w.subtitle_text_options.setVisible(not (w.subtitle_text_options.jianying_row.isHidden()
                                                and w.subtitle_text_options.karaoke_row.isHidden()))
        w.subtitle_translation_first.setEnabled("bilingual" in layers)
        if self.isHidden():
            return
        from .export_setup_page import tell_issues
        tell_issues(self.issues, len(getattr(w, "_preflight_issues", ())))
        folder, problem = w._subtitle_folder()
        if not formats:
            self._planned = ()
            bind_text(self.names, "至少选择一种字幕格式")
            w.subtitle_export_status.setText("")
        else:
            self._planned = planned_subtitle_files(w.project, folder, w.export_target().base_name, self.options(), layers)
            self._say(folder, problem, layers)
        self._fill_choice()
        self._ask_soon()

    def _say(self, folder, problem: str, layers: list) -> None:
        w, names = self.w, list(dict.fromkeys(self._shown_name(item) for item in self._planned))
        if len(names) == 1:
            self.names.setText(names[0])
        elif len(names) == 2:
            bind_text(self.names, "{first} 和 {second}，共 {count} 个文件", first=names[0], second=names[1], count=len(names))
        else:
            bind_text(self.names, "{first} 等 {count} 个文件", first=names[0] if names else "", count=len(names))
        if problem and folder is None:
            w.subtitle_export_status.setText(tr(problem))
            return
        parts = [tr("{count} 条字幕", count=w._caption_count())]
        if layers:
            parts.append(" / ".join(str(tr(label)) for label, layer in LANGUAGES if layer in layers))
        if w.subtitle_text_options.plain.isChecked():
            parts.append(tr("不带标点"))
        parts.append(tr(problem) if problem else tr("存到 {folder}", folder=str(folder)))
        bind_text(w.subtitle_export_status, listed(parts))

    @staticmethod
    def _shown_name(item) -> str:
        return item.name.split("/")[0]          # a 剪映 draft is a folder

    def _fill_choice(self) -> None:
        """One entry for each file to be written; the segments turn into a list when they are too many."""
        w = self.w
        titles = {name: tile.text() for name, tile in w.subtitle_format_checks.items()}
        languages = {layer: tr(label) for label, layer in LANGUAGES}
        speakers = {speaker.id: str(speaker.name or speaker.id) for speaker in w.project.speakers}
        several = {item.format for item in self._planned if sum(other.format == item.format for other in self._planned) > 1}
        order = {name: index for index, (name, _note) in enumerate(FORMATS)}
        rows = []
        for item in sorted(self._planned, key=lambda item: order.get(item.format, 99)):
            parts = [titles.get(item.format, item.format)]
            if item.format in several:
                parts += [part for part in (languages.get(item.layer), speakers.get(item.speaker_id)) if part]
            rows.append((" ".join(parts), (item.format, item.speaker_id, item.layer)))
        now = [(self.choice.itemText(i), self.choice.itemData(i)) for i in range(self.choice.count())]
        if rows == now:
            return
        kept = self.choice.currentData()
        self.choice.blockSignals(True)
        self.choice.clear()
        for text, data in rows:
            self.choice.addItem(text, data)
        self.choice.setCurrentIndex(max(0, next((i for i, (_text, data) in enumerate(rows) if data == kept), 0)))
        self.choice.blockSignals(False)
        self.files.rebuild()
        self.files.setVisible(len(rows) > 1)
        self.right.note.setText(rows[0][0] if len(rows) == 1 else "")       # one file has nothing to switch to

    # ---- the beginning of the chosen file -----------------------------------------------
    def _ask_soon(self, *_args) -> None:
        if not self.isHidden():
            self._wait.start()

    def clear_preview(self):
        self._wait.stop()
        self.engine.forget()
        self.text.clear()

    def _ask(self) -> None:
        data = self.choice.currentData()
        if self.isHidden() or not data:
            self.text.setPlainText("")
            return
        try:
            preflight = self.w._preflight
            revision = None
            if preflight is not None:
                checked = preflight.checked
                if preflight.pending or checked is None or preflight.error:
                    # Completion calls refresh() for the visible subtitle page.
                    self.clear_preview()
                    return
                if not checked.revision.current(self.w.project):
                    self.clear_preview()
                    preflight.recheck_preview()
                    return
                revision = checked.subtitle_revision
                if revision is None:
                    self.clear_preview()
                    return
            self.engine.ask(self.w.project, PreviewFile(*data), self.options(), verified=revision)
        except Exception as exc:        # an edit that is not finished, or a document the export would refuse as well
            self._write(str(exc), "")

    def _show_text(self, ticket: int, text: str, ok: bool) -> None:
        if self.engine.is_newest(ticket) and not self.isHidden():
            self._write(text if text.strip() else tr("这个文件里还没有字幕"), (self.choice.currentData() or ("",))[0] if ok else "")

    def _write(self, text: str, name: str) -> None:
        if text == self.text.toPlainText() and name == self.quiet.format_name:
            return
        self.quiet.format_name = name
        self.text.setPlainText(text)
        spaced = QTextBlockFormat()
        spaced.setLineHeight(128, int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value))
        cursor = QTextCursor(self.text.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(spaced)
        self.text.verticalScrollBar().setValue(0)

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        QTimer.singleShot(0, self, self.refresh)

    def hideEvent(self, event):  # noqa: N802 - Qt override
        self._wait.stop()
        self.engine.forget()
        super().hideEvent(event)

    def repaint_text(self) -> None:
        """A new theme: the quiet lines take its colour."""
        self.quiet.rehighlight()


__all__ = ["FORMATS", "SubtitleFilesPage"]
