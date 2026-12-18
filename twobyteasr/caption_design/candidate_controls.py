"""Theme-aware candidate transport with absolute mouse seeking."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QSlider, QStyle, QStyleOptionSlider


class SeekSlider(QSlider):
    def _seek(self, event):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self)
        groove = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderGroove, self)
        value = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
            round(event.position().x() - groove.x() - handle.width() / 2),
            max(1, groove.width() - handle.width()), option.upsideDown)
        self.setValue(value)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
            self.setSliderDown(True)
            self._seek(event)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self._seek(event)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.isSliderDown():
            self._seek(event)
            self.setSliderDown(False)
        else:
            super().mouseReleaseEvent(event)


def playback_icon(running, color):
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    if running:
        painter.drawRoundedRect(6, 5, 4, 14, 1, 1)
        painter.drawRoundedRect(14, 5, 4, 14, 1, 1)
    else:
        painter.drawPolygon(QPolygonF([QPointF(7, 4), QPointF(20, 12), QPointF(7, 20)]))
    painter.end()
    return QIcon(pixmap)


def workbench_qss(theme):
    """The caption candidate window (2026-12-15): rounded cards on the theme's own surfaces, pink where a click leads on.

    Every rule names the window: the shared dialog sheet before it has two-name rules for plain buttons and labels.
    What floats on the picture is dark in every theme, as the picture under it can be anything."""
    from ..design.ui_theme import blend_hex
    t, w = theme, 'QDialog#candidateWorkbench'
    on = t.text_on_accent or '#ffffff'
    low = blend_hex(t.accent, '#000000', .22)
    card = blend_hex(t.panel, t.surface_elevated, .45)
    box = blend_hex(card, t.accent, .07 if t.is_light else .1)
    box_edge = blend_hex(t.border_strong, t.accent, .5)
    field = '#ffffff' if t.is_light else blend_hex(t.surface_elevated, '#ffffff', .07)
    chip = '#ffffff' if t.is_light else t.surface_elevated
    over = blend_hex(chip, t.accent, .12)

    def exact(height):
        return f'min-height:{height}px;max-height:{height}px;min-width:0'
    return f'''
{w} {{ background:transparent; color:{t.text}; }}
QFrame#candidateRoot {{ background:{t.app_background}; border:none; }}
{w} QLabel {{ background:transparent; border:none; color:{t.text_secondary}; font-size:13px; }}
QFrame#candidateTop {{ background:{t.panel}; border:none; border-bottom:1px solid {t.border}; }}
{w} QLabel#candidateHeading {{ color:{t.text}; font-size:16px; font-weight:800; }}
{w} QLabel#candidateRequest {{ color:{t.text_muted}; font-size:14px; }}
{w} QLabel#candidateDot {{ border-radius:4px; background:{t.text_muted}; }}
{w} QLabel#candidateDot[tone="ready"] {{ background:{t.success}; }}
{w} QLabel#candidateDot[tone="busy"] {{ background:{t.accent_text}; }}
{w} QLabel#candidateDot[tone="failed"] {{ background:{t.danger}; }}
{w} QLabel#candidateSummary {{ color:{t.text_secondary}; font-size:13px; }}
{w} QPushButton#windowControl, {w} QPushButton#windowControlClose {{ background:transparent; border:none; border-radius:10px; padding:0;
    min-width:34px; max-width:34px; min-height:34px; max-height:34px; }}
{w} QPushButton#windowControl:hover {{ background:{t.surface_elevated}; }}
{w} QPushButton#windowControl:pressed {{ background:{t.selected}; }}
{w} QPushButton#windowControlClose:hover, {w} QPushButton#windowControlClose:pressed {{ background:{t.danger}; }}

{w} QFrame#stageBar {{ background:rgba(20,16,22,222); border:none; border-radius:11px; }}
{w} QPushButton#stageChoice {{ background:transparent; border:none; border-radius:8px; color:rgba(244,238,233,190); padding:0 12px;
    font-size:13px; {exact(26)}; }}
{w} QPushButton#stageChoice:hover {{ color:#f4eee9; background:rgba(255,255,255,24); }}
{w} QPushButton#stageChoice:checked {{ background:rgba(255,255,255,46); color:#ffffff; font-weight:800; }}
{w} QPushButton#stageChoice:disabled {{ color:rgba(244,238,233,80); background:transparent; }}
{w} QFrame#stageHint, {w} QFrame#stageNotice {{ background:rgba(20,16,22,222); border:none; border-radius:9px; }}
{w} QLabel#stageHintText, {w} QLabel#stageNoticeText {{ color:#f4eee9; font-size:12.5px; }}
{w} QLabel#stageKey {{ color:#ffffff; background:rgba(255,255,255,46); border-radius:6px; padding:1px 9px; font-size:12.5px; font-weight:800; }}
{w} QLabel#noteTitle {{ color:#ffffff; font-size:20px; font-weight:800; }}
{w} QLabel#noteText {{ color:#f4eee9; font-size:14px; }}
{w} QLabel#noteMore {{ color:rgba(244,238,233,165); font-size:12.5px; }}
{w} QToolButton#stagePlay {{ background:{t.surface_elevated}; border:1.5px solid {t.border_strong}; border-radius:20px; padding:0; }}
{w} QToolButton#stagePlay:hover {{ border-color:{t.accent_text}; background:{over}; }}
{w} QToolButton#stagePlay:pressed {{ background:{t.accent_soft}; }}
{w} QToolButton#stagePlay:disabled {{ background:{t.panel}; border-color:{t.border}; }}
{w} QLabel#timecode {{ color:{t.text_secondary}; font-size:13px; }}
{w} QFrame#speedBar {{ background:{t.panel}; border:1px solid {t.border}; border-radius:11px; }}
{w} QFrame#speedBar QPushButton#stageChoice {{ color:{t.text_muted}; }}
{w} QFrame#speedBar QPushButton#stageChoice:hover {{ color:{t.text}; background:{t.surface_elevated}; }}
{w} QFrame#speedBar QPushButton#stageChoice:checked {{ background:{t.selected}; color:{t.text}; }}
{w} QFrame#speedBar QPushButton#stageChoice:disabled, {w} QFrame#speedBar QPushButton#stageChoice:checked:disabled {{ background:transparent; color:{t.disabled}; }}
{w} QListWidget#candidateList {{ background:transparent; border:none; outline:0; padding:0; }}

{w} QFrame#candidateRail {{ background:{t.panel}; border:none; border-left:1px solid {t.border}; }}
{w} QScrollArea#railScroll, {w} QWidget#railBody, {w} QWidget#railDetails, {w} QWidget#railFoot {{ background:transparent; border:none; }}
{w} QFrame#railCard {{ background:{card}; border:1px solid {t.border}; border-radius:16px; }}
{w} QLabel#railName {{ color:{t.text}; font-size:20px; font-weight:800; }}
{w} QLabel#railHeading {{ color:{t.text}; font-size:13px; font-weight:800; }}
{w} QLabel#railHeadingBig {{ color:{t.text}; font-size:16px; font-weight:800; }}
{w} QLabel#railAside {{ color:{t.text_muted}; font-size:12px; }}
{w} QLabel#railAbout {{ color:{t.text_secondary}; font-size:13.5px; }}
{w} QFrame#railBadge {{ border:none; border-radius:12px; background:{t.surface_elevated}; }}
{w} QFrame#railBadge[tone="ready"] {{ background:{blend_hex(card, t.success, .2)}; }}
{w} QFrame#railBadge[tone="busy"] {{ background:{t.accent_soft}; }}
{w} QFrame#railBadge[tone="failed"] {{ background:{t.danger_soft}; }}
{w} QLabel#railBadgeText {{ color:{t.text_secondary}; font-size:12.5px; font-weight:800; }}
{w} QLabel#railBadgeText[tone="ready"] {{ color:{t.success}; }}
{w} QLabel#railBadgeText[tone="busy"] {{ color:{t.accent_text}; }}
{w} QLabel#railBadgeText[tone="failed"] {{ color:{t.danger}; }}
{w} QPushButton#changeNext {{ background:transparent; border:none; border-radius:8px; color:{t.accent_text}; padding:0 6px;
    font-size:12.5px; font-weight:800; {exact(24)}; }}
{w} QPushButton#changeNext:hover {{ background:{t.accent_soft}; }}
{w} QPushButton#railSmall, {w} QToolButton#railMore, {w} QToolButton#railBack, {w} QPushButton#changeRedo {{ background:transparent;
    border:1.5px solid {t.border_strong}; border-radius:12px; color:{t.text_secondary}; padding:0 10px; font-size:13px; {exact(31)}; }}
{w} QToolButton#railMore, {w} QToolButton#railBack {{ min-width:35px; max-width:35px; padding:0; }}
{w} QToolButton#railMore::menu-indicator {{ image:none; width:0; }}
{w} QPushButton#railSmall:hover, {w} QToolButton#railMore:hover, {w} QToolButton#railBack:hover, {w} QPushButton#changeRedo:hover {{
    background:{over}; border-color:{t.accent_text}; color:{t.text}; }}
{w} QPushButton#railSmall:pressed, {w} QToolButton#railMore:pressed, {w} QToolButton#railBack:pressed, {w} QPushButton#changeRedo:pressed {{ background:{t.accent_soft}; }}
{w} QPushButton#railSmall:focus, {w} QToolButton#railMore:focus, {w} QToolButton#railBack:focus, {w} QPushButton#changeRedo:focus {{ border-color:{t.focus}; }}

{w} QFrame#changeBox {{ background:{box}; border:1.5px solid {box_edge}; border-radius:18px; }}
{w} QLabel#changeTitle {{ color:{t.text}; font-size:15px; font-weight:800; }}
{w} QPushButton#changeChip {{ background:{chip}; border:1.5px solid {t.border_strong}; border-radius:14px; color:{t.text}; padding:0 10px;
    font-size:13px; {exact(26)}; }}
{w} QPushButton#changeChip:hover {{ border-color:{t.accent_text}; background:{over}; }}
{w} QPushButton#changeChip:pressed {{ background:{t.accent_soft}; }}
{w} QPushButton#changeChip:checked {{ border-color:{t.accent_text}; background:{t.accent_soft}; color:{t.text}; }}
{w} QPushButton#changeChip:focus {{ border-color:{t.focus}; }}
{w} QFrame#changeField {{ background:{field}; border:2px solid {box_edge}; border-radius:14px; }}
{w} QFrame#changeField:hover {{ border-color:{blend_hex(box_edge, t.accent_text, .5)}; }}
{w} QFrame#changeField[active="true"] {{ border-color:{t.accent_text}; }}
{w} QPlainTextEdit#changeText {{ background:transparent; border:none; padding:0; color:{t.text}; font-size:14px;
    placeholder-text-color:{t.text_muted}; selection-background-color:{t.accent}; selection-color:{on}; }}
{w} QLabel#changeScope {{ color:{t.text_secondary}; font-size:12px; }}
{w} QPushButton#changeSend {{ background:{t.accent}; border:none; border-bottom:3px solid {low}; border-radius:16px; color:{on}; padding:0 14px;
    font-size:14px; font-weight:800; {exact(30)}; }}
{w} QPushButton#changeSend:hover {{ background:{t.accent_hover}; }}
{w} QPushButton#changeSend:pressed {{ background:{t.accent_pressed}; border-bottom:1px solid {low}; }}
{w} QPushButton#changeSend:focus {{ border-bottom:3px solid {t.focus}; }}
{w} QPushButton#changeSend:disabled {{ background:{blend_hex(field, t.text, .1)}; border-bottom-color:{blend_hex(field, t.text, .16)}; color:{t.text_muted}; }}

{w} QWidget#railFoot {{ border-top:1px solid {t.border}; }}
{w} QLabel#railNotes {{ background:{t.warning_soft}; color:{t.text}; border-radius:10px; padding:6px 10px; font-size:12px; }}
{w} QLabel#railFeedback {{ background:{t.accent_soft}; color:{t.text}; border-radius:12px; padding:7px 12px; font-size:13px; }}
{w} QLabel#railFeedback[tone="bad"] {{ background:{t.warning_soft}; }}
{w} QPushButton#railPrimary {{ background:{t.accent}; border:none; border-bottom:4px solid {low}; border-radius:24px; color:{on};
    font-size:16px; font-weight:800; padding:0 18px; {exact(46)}; }}
{w} QPushButton#railPrimary:hover {{ background:{t.accent_hover}; }}
{w} QPushButton#railPrimary:pressed {{ background:{t.accent_pressed}; border-bottom:2px solid {low}; }}
{w} QPushButton#railPrimary:focus {{ border-bottom-color:{t.focus}; }}
{w} QPushButton#railPrimary[act="cancel"] {{ background:{card}; border:2px solid {t.border_strong}; color:{t.text}; }}
{w} QPushButton#railPrimary[act="cancel"]:hover {{ border-color:{t.danger}; color:{t.danger}; }}
{w} QPushButton#railPrimary[act="cancel"]:pressed {{ background:{t.danger_soft}; }}
{w} QPushButton#railLater {{ background:transparent; border:none; border-radius:10px; color:{t.text_muted}; padding:0 12px; font-size:13px; {exact(26)}; }}
{w} QPushButton#railLater:hover {{ color:{t.text}; background:{t.surface_elevated}; }}
{w} QPushButton#railLater:focus {{ color:{t.text}; }}
{w} QPlainTextEdit#railDetailText {{ background:{t.input_surface}; border:1px solid {t.border}; border-radius:12px; padding:8px 10px;
    color:{t.text_secondary}; font-size:12.5px; selection-background-color:{t.selected}; selection-color:{t.text}; }}
'''
