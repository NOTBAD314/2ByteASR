"""Text and presentation of a review card; all terms, voices and transcript strings are plain data."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QSizePolicy, QStyledItemDelegate, QStyle, QStyleOptionViewItem,
                               QVBoxLayout, QWidget)

from ..i18n import tr
from .listen_check_widgets import FlowLayout


def clock(ms):
    seconds, ms = divmod(ms, 1000)
    return f"{seconds//60:02d}:{seconds%60:02d}.{ms:03d}"


def interval(ref):
    return f"{clock(ref.start_ms)} – {clock(ref.end_ms)}"


def reasons(keys):
    names = {
        "phonetic": tr("读音相近"), "ocr": tr("画面中出现了这个写法"),
        "glossary": tr("系列词库命中"), "history": tr("曾经人工确认"),
        "conflict": tr("来源有分歧，请逐字核对"), "protected": tr("已确认或锁定，仅供核对"),
        "overlap": tr("有多人同时说话"), "acoustic": tr("其他识别结果支持"),
        "unmapped": tr("无法确定对应的原片位置"), "manual_review": tr("需要人工复听"),
        "separated": tr("分离轨质量更好"), "mix": tr("保留原声"),
        "unknown": tr("声纹未匹配"), "voice": tr("声纹匹配"),
        "listen": tr("来自智能听校"),
        "chosen_name": tr("可能是本人指定的名称"),
        "contrast": tr("句中有两种写法，请核对所指"),
        "as_written": tr("也有证据支持原写法"),
        "spelling_hint": tr("说话人解释了用字或读音"),
        "short_action": tr("可能是普通动作，请核对技能名"),
        "cut_word": tr("剪口截断了发音，请听原声"),
        "cut_sentence": tr("剪口只保留了部分句子，请核对上下文"),
    }
    return " · ".join(dict.fromkeys(names[k] for k in keys if k in names))


def voice_text(voice):
    if voice is None or voice.status == "unknown":
        return str(tr("声纹未匹配"))
    who = voice.name or voice.key
    if voice.status == "candidate":
        return str(tr("声纹候选 {who} · 相似度 {score}", who=who, score=f"{voice.score:.2f}"))
    return str(tr("声纹匹配 {who} · 相似度 {score}", who=who, score=f"{voice.score:.2f}"))


def highlighted(text, start, end, colours):
    return (escape(text[:start]) + f'<b style="color:{colours.accent_text};background-color:{colours.accent_wash}">'
            + escape(text[start:end]) + '</b>' + escape(text[end:])).replace("\n", "<br>")


def difference_ranges(cards, *, after=False):
    """Offsets in each displayed sentence, even after a replacement changes its length."""
    delta, spans = 0, []
    for card in cards:
        left = card.start + delta
        spans.append((left, left + len(card.after) if after else card.end))
        if after:
            delta += len(card.after) - len(card.before)
    return spans


class DifferenceDelegate(QStyledItemDelegate):
    """Draw just the changed words on visible rows. Keep native text for selection and accessibility."""
    def __init__(self, table, colours):
        super().__init__(table)
        self.colours = colours

    def paint(self, painter, option, index):
        spans = index.data(Qt.UserRole)
        if not spans:
            return super().paint(painter, option, index)
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        sentence, item.text = item.text, ""
        option.widget.style().drawControl(QStyle.CE_ItemViewItem, item, painter, option.widget)
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(item.font)
        doc.setTextWidth(max(1, option.rect.width() - 20))
        plain, mark = QTextCharFormat(), QTextCharFormat()
        plain.setForeground(QColor(self.colours.ink))
        mark.setForeground(QColor(self.colours.accent_text if index.column() == 2 else self.colours.warn))
        mark.setFontWeight(QFont.Bold)
        mark.setFontUnderline(True)
        cursor, last = QTextCursor(doc), 0
        for left, right in spans:
            cursor.insertText(sentence[last:left], plain)
            cursor.insertText(sentence[left:right], mark)
            last = right
        cursor.insertText(sentence[last:], plain)
        painter.save()
        try:
            painter.setClipRect(option.rect)
            painter.translate(option.rect.left() + 10,
                              option.rect.top() + max(0., (option.rect.height() - doc.size().height()) / 2))
            doc.drawContents(painter)
        finally:
            painter.restore()


def details(card, parent):
    from ..recognition.worded import display

    rows = [card.cue_id, card.text, reasons(card.reasons), voice_text(card.voice)]
    for ref, title in ((card.original, tr("原声")), (card.mix, tr("叠话原声")), (card.separated, tr("分离人声")),
                       (card.focus, tr("只听这个词"))):
        if ref is not None:
            channel = ref.stream if ref.channel is None else ref.channel
            rows.append(f"{title} · {ref.path or tr('本次分离')} · {channel} · {interval(ref)}")
    if card.gate:
        issues = {
            "insufficient_signal": tr("有效声音不足"), "duplicate_mix": tr("分离结果与原声重复"),
            "snr": tr("信噪比提升不足"), "clarity": tr("清晰度提升不足"),
            "weak_mix_support": tr("与原声的相关性不足"), "peer": tr("另一声道缺失或重复"),
            "reconstruction": tr("两路声音无法还原原声"), "missing_confidence": tr("缺少可比的识别置信度"),
            "reference": tr("与参考人声的相关性不足"), "confidence": tr("识别置信度提升不足"),
            "review": tr("仅供试听"),
        }
        rows.append(" · ".join(issues[k] for k in card.gate.reasons if k in issues))
        for quality, title in ((card.gate.mixture, tr("原声")), (card.gate.separated, tr("分离人声"))):
            score = "—" if quality.confidence is None else f"{quality.confidence:.2f}"
            rows.append(tr("{track} · 信噪比 {snr} dB · 清晰度 {clarity} · 置信度 {score}", track=title,
                           snr=f"{quality.snr_db:.1f}", clarity=f"{quality.clarity:.2f}", score=score))
    for candidate in card.candidates:
        rows.extend(("", f"{candidate.target} · {candidate.raw_score:.2f}", reasons(candidate.reasons)))
        rows.extend(candidate.acoustic_models)
        if candidate.listen_reason:
            rows.append(str(display(candidate.listen_reason)))
        rows.extend(candidate.listen_sources)
        rows.extend(candidate.libraries)
        rows.extend(f"{h.series} · {h.project_id} / {h.cue_id} · {h.source} → {h.target}" for h in candidate.history)
    for f in card.frames:
        score = "" if f.confidence is None else f" · {f.confidence:.2f}"
        rows.append(f"OCR · {f.path} · {clock(f.at_ms)} · {f.category} · {f.text}{score}")
    box = QDialog(parent)
    box.setWindowTitle(tr("全部证据来源"))
    box.resize(680, 400)
    body = QVBoxLayout(box)
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setPlainText("\n".join(map(str, rows)))
    body.addWidget(text)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.rejected.connect(box.reject)
    body.addWidget(buttons)
    box.setAttribute(Qt.WA_DeleteOnClose)
    box.open()


def label(text="", role=""):
    item = QLabel()
    item.setProperty("role", role)
    item.setWordWrap(True)
    item.setTextFormat(Qt.PlainText)
    item.setText(str(text))
    item.setTextInteractionFlags(Qt.TextSelectableByMouse)
    item.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return item


def button(value, clicked, role=""):
    item = QPushButton(value)
    item.setProperty("role", role)
    item.setCursor(Qt.PointingHandCursor)
    item.setAutoDefault(False)
    item.clicked.connect(clicked)
    return item


def combo():
    item = QComboBox()
    item.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    item.setMinimumContentsLength(5)
    item.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return item


def row(*children):
    horizontal = QHBoxLayout()
    horizontal.setSpacing(8)
    for item in children:
        horizontal.addWidget(item, int(isinstance(item, (QLabel, QComboBox))))
    return horizontal


def flow(*buttons):
    host = QWidget()
    layout = FlowLayout(host)
    for item in buttons:
        layout.addWidget(item)
    return host


def panel():
    host = QFrame()
    host.setProperty("evidenceSection", True)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(16, 13, 16, 13)
    layout.setSpacing(8)
    return host, layout


def style(c):
    return f"""
        QDialog#listenPanel {{ background: {c.ground}; }}
        QDialog#listenPanel QScrollArea, QDialog#listenPanel QScrollArea > QWidget > QWidget {{
            background: {c.ground}; border: 0; }}
        QDialog#listenPanel QFrame[evidenceSection=true] {{
            background: {c.card}; border: 1px solid {c.card_line}; border-radius: 12px; }}
        QDialog#listenPanel QLabel {{ color: {c.ink}; background: transparent; font-size: 14px; border: 0; }}
        QDialog#listenPanel QLabel[role=muted] {{ color: {c.ink_soft}; font-size: 13px; }}
        QDialog#listenPanel QLabel[role=title] {{ font-size: 16px; font-weight: 600; }}
        QDialog#listenPanel QLabel[role=headline] {{ font-size: 23px; font-weight: 600; }}
        QDialog#listenPanel QLabel[role=sentence] {{ font-size: 18px; }}
        QDialog#listenPanel QLabel[role=accent] {{ color: {c.accent_text}; font-weight: 600; }}
        QDialog#listenPanel QPushButton, QDialog#listenPanel QComboBox {{
            color: {c.ink}; background: {c.button}; border: 1px solid {c.button_line};
            border-radius: 8px; min-height: 24px; padding: 4px 10px; font-size: 13px; }}
        QDialog#listenPanel QPushButton:hover, QDialog#listenPanel QPushButton:focus {{
            color: {c.accent_text}; border-color: {c.accent}; background: {c.accent_wash}; }}
        QDialog#listenPanel QPushButton[role=primary]:enabled {{
            background: {c.accent}; color: {c.on_accent}; border-color: {c.accent_deep}; font-weight: 600; }}
        QDialog#listenPanel QPushButton[role=primary]:hover {{ background: {c.accent_deep}; }}
        QDialog#listenPanel QPushButton:disabled {{ color: {c.ink_mute}; background: {c.ground}; }}
        QDialog#listenPanel QPushButton[role=frame] {{
            background: {c.picture}; color: #ffffff; padding: 0; border: 0; }}
        QDialog#listenPanel QHeaderView::section {{
            background: {c.capsule}; color: {c.ink_soft}; padding: 8px; border: 0; font-weight: 600; }}
        QDialog#listenPanel QTableWidget::item:selected {{ background: {c.accent_wash}; color: {c.ink}; }}
        QDialog#listenPanel QTableWidget {{
            background: {c.card}; color: {c.ink}; gridline-color: {c.line}; border: 1px solid {c.card_line}; }}
    """
