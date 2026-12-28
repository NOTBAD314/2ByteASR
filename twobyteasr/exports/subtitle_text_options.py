"""Text choices shared by completion, subtitle and movie export surfaces."""
from __future__ import annotations

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..i18n import bind_text, current_language, join_text, tr
from ..subtitle_rules.punctuation_style import MODE_NONE, MODE_ORIGINAL, project_mode

LABEL_SETTING = "subtitle/label_combined_txt"
JIANYING_SETTING = "subtitle/jianying_mode"
JIANYING_CHOICES = (("speaker", "按说话人分轨"), ("bilingual", "原文 / 译文分轨"))
KARAOKE_SETTING = "subtitle/karaoke_tag"
KARAOKE_CHOICES = (("", "不写"), ("kf", "\\kf 渐变"), ("k", "\\k 逐字"), ("ko", "\\ko 描边"))

KARAOKE_NUMBERS = 6         # captions without tags named in the hint
KARAOKE_ROWS = 20           # and in its tooltip, with time and text


def _clock(milliseconds):
    seconds = max(0, int(milliseconds)) // 1000
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def saved_txt_labels():
    return QSettings("2ByteASR", "2ByteASR").value(LABEL_SETTING, False, type=bool)


def save_txt_labels(checked):
    QSettings("2ByteASR", "2ByteASR").setValue(LABEL_SETTING, bool(checked))


class HomeTranscriptLabels(QCheckBox):
    """Refresh the shared default when returning from Studio or completion."""
    def showEvent(self, event):
        with QSignalBlocker(self):
            self.setChecked(saved_txt_labels())
        super().showEvent(event)


def plain_checkbox(project, factory=QCheckBox):
    check = factory()
    bind_text(check, "去除标点（纯文字）")
    check.setChecked(project_mode(project) == MODE_NONE)
    bind_text(check, "仅影响本次导出。保留小数、时间和术语中的必要符号。", property="toolTip")
    return check


def punctuation_override(project, checked):
    mode = project_mode(project)
    if checked == (mode == MODE_NONE):
        return None
    return MODE_NONE if checked else MODE_ORIGINAL


class SubtitleTextOptions(QWidget):
    changed = Signal()

    def __init__(self, project, checkbox=QCheckBox, *, sample=True):
        """``sample=False``: the page shows the files themselves, and may place ``plain`` and ``labels`` elsewhere."""
        super().__init__()
        self._sample = bool(sample)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        choices = QHBoxLayout()
        self.plain = plain_checkbox(project, checkbox)
        self.labels = checkbox()
        bind_text(self.labels, "在合并 TXT 中标注说话人")
        self.labels.setChecked(saved_txt_labels())
        choices.addWidget(self.plain)
        choices.addWidget(self.labels)
        choices.addStretch()
        layout.addLayout(choices)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setObjectName("exportHint")
        self.preview.setWordWrap(True)
        self.preview.hide()
        layout.addWidget(self.preview)
        self._preview_key = None
        self.labels.toggled.connect(self.changed)
        self.plain.toggled.connect(self.changed)
        # 2026-12-09: 剪映 draft tracks, shown while the 剪映草稿 format is chosen.
        from .subtitle_export_widgets import SegmentedChoice
        from .studio_subtitle_export import has_translations
        self.jianying_row = QWidget()
        jianying = QHBoxLayout(self.jianying_row)
        jianying.setContentsMargins(0, 2, 0, 0)
        label = QLabel()
        label.setObjectName("exportFieldLabel")
        bind_text(label, "剪映轨道")
        self.jianying = SegmentedChoice(JIANYING_CHOICES)
        translated = has_translations(project)
        self.jianying.buttons["bilingual"].setEnabled(translated)
        if not translated:
            bind_text(self.jianying.buttons["bilingual"], "工程还没有译文", property="toolTip")
        saved = str(QSettings("2ByteASR", "2ByteASR").value(JIANYING_SETTING, "speaker") or "speaker")
        self.jianying.set_value(saved if saved == "speaker" or (saved == "bilingual" and translated) else "speaker")
        self.jianying.changed.connect(lambda _value: self.changed.emit())
        jianying.addWidget(label)
        jianying.addWidget(self.jianying, 1)
        self.jianying_row.hide()
        layout.addWidget(self.jianying_row)
        # K-axis captions: ASS karaoke tags, shown while ASS is chosen and some caption has a K axis.
        self.karaoke_row = QWidget()
        karaoke = QVBoxLayout(self.karaoke_row)
        karaoke.setContentsMargins(0, 2, 0, 0)
        karaoke.setSpacing(4)
        line = QHBoxLayout()
        caption = QLabel()
        caption.setObjectName("exportFieldLabel")
        bind_text(caption, "ASS 卡拉 OK 标签")
        self.karaoke = SegmentedChoice(KARAOKE_CHOICES)
        saved_tag = str(QSettings("2ByteASR", "2ByteASR").value(KARAOKE_SETTING, "kf") or "")
        self.karaoke.set_value(saved_tag if saved_tag in dict(KARAOKE_CHOICES) else "kf")
        self.karaoke.changed.connect(lambda _value: self.changed.emit())
        line.addWidget(caption)
        line.addWidget(self.karaoke, 1)
        karaoke.addLayout(line)
        self.karaoke_hint = QLabel()
        self.karaoke_hint.setObjectName("exportHint")
        self.karaoke_hint.setWordWrap(True)
        self._count_karaoke(project)
        karaoke.addWidget(self.karaoke_hint)
        self.karaoke_row.hide()
        layout.addWidget(self.karaoke_row)

    def _count_karaoke(self, project, layers=()):
        """Say what the ASS files will hold: how many lines get tags, and which timed ones do not."""
        from .karaoke_lines import karaoke_lines
        lines = karaoke_lines(project, layers)
        self._karaoke_ready, self._karaoke_stale = lines.ready, lines.stale
        self._karaoke_animated = lines.animated
        parts, rows = [], []
        if lines.ready:
            parts.append(tr("{count} 条字幕有 K 轴，会写成 Aegisub 能读的卡拉 OK 标签。", count=lines.ready))
        if lines.animated:
            comma = "、" if current_language() in ("zh", "zh-Hant", "ja") else ", "
            numbers = comma.join(str(number) for number, _cue in lines.animated[:KARAOKE_NUMBERS])
            parts.append(tr("{count} 条字幕用了逐字、循环或特殊进出场动效，动效保留，不写卡拉 OK 标签：第 {numbers} 条。",
                            count=len(lines.animated),
                            numbers=numbers + (" …" if len(lines.animated) > KARAOKE_NUMBERS else "")))
            rows = [f"{number}  {_clock(cue.start_ms)}  {' '.join(cue.text.split())[:30]}"
                    for number, cue in lines.animated[:KARAOKE_ROWS]]
            if len(lines.animated) > KARAOKE_ROWS:
                rows.append("…")
        if lines.stale:
            parts.append(tr("有 {count} 条字幕改过文字或时长，K 轴和字幕不匹配，这些字幕导出时不写 K 轴；请在「K 轴编辑」里重新对齐。",
                            count=lines.stale))
        bind_text(self.karaoke_hint, join_text(parts, "\n"))
        bind_text(self.karaoke_hint, join_text(rows, "\n"), property="toolTip")

    def options(self, project, formats, mode):
        from .studio_subtitle_export import SubtitleExportOptions
        return SubtitleExportOptions(frozenset(formats), mode, self.labels.isChecked(),
                                     punctuation_override(project, self.plain.isChecked()),
                                     jianying_mode=self.jianying.value() or "speaker",
                                     karaoke_tag=(self.karaoke.value() if self._karaoke_ready and "ass" in formats else ""))

    def refresh(self, project, formats, mode, *, selection=None, layers=()):
        formats = set(formats)
        self.jianying_row.setVisible("jianying" in formats)
        if "ass" in formats:
            self._count_karaoke(project, layers)
        self.karaoke_row.setVisible("ass" in formats and bool(
            self._karaoke_ready or self._karaoke_animated or self._karaoke_stale))
        active = "txt" in formats and mode in {"combined", "both"}
        self.labels.setEnabled(active)
        self.preview.setVisible(active and self._sample)
        if active and self._sample:
            options = self.options(project, formats, mode)
            key = (project.project_id, project.updated_at, selection, options.punctuation_mode,
                   project_mode(project), options.label_combined_txt)
            if key != self._preview_key:
                from .studio_subtitle_export import combined_txt_preview
                try:
                    sample = combined_txt_preview(project, options)
                except (KeyError, ValueError) as exc:
                    sample = str(exc)
                self.preview.setText(sample)
                self._preview_key = key

    def remember(self):
        if self.labels.isEnabled():
            save_txt_labels(self.labels.isChecked())
        if not self.jianying_row.isHidden():
            QSettings("2ByteASR", "2ByteASR").setValue(JIANYING_SETTING, self.jianying.value() or "speaker")
        if not self.karaoke_row.isHidden():
            QSettings("2ByteASR", "2ByteASR").setValue(KARAOKE_SETTING, self.karaoke.value())
