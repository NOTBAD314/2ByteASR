# SPDX-License-Identifier: GPL-3.0-only
"""「外观主题」: every theme at a glance, and the user's own picture beside them (2026-12-20).

User: 「更多更好看好華麗的主題 … 能讓用戶自定義圖片的」; the approved draft is this window: the cards on the left,
the picture panel on the right. A click changes the whole app at once and keeps it; there is nothing to save.
The colours and the see-through cards are worked out in ``design/picture_theme.py``.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QVBoxLayout, QWidget)

from ..design import picture_theme
from ..design.home_colours import mix
from ..design.theme_gallery import ThemeGallery, paint_theme_miniature
from ..design.theme_manager import request_theme, theme_key
from ..design.ui_theme import contrast_ratio, theme_definition, theme_display_label
from ..i18n import bind_text, tr
from .ui_zoom import px

PANEL_WIDTH = 312
SLIDERS = (("clarity", "图片清晰度", "模糊", "清晰"), ("solidity", "卡片透明度", "透一点", "实一点"), ("brightness", "整体明暗", "暗", "亮"))


def _theme():
    return theme_definition(theme_key())


def _label(text: str, name: str, wrap: bool = False) -> QLabel:
    label = bind_text(QLabel(), text)
    label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


class PictureDrop(QAbstractButton):
    """The picture as it will look behind the pages; click to change it, or drop one here."""

    dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.choice: picture_theme.PictureChoice | None = None
        self._shown: tuple = (None, QPixmap())
        self.setAcceptDrops(True)
        self._over = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        bind_text(self, "换一张，或把图片拖进来" if self.choice else "选一张图片，或把图片拖进来")
        self.setAccessibleName(self.text())

    def set_choice(self, choice) -> None:
        self.choice = choice
        self.retranslate_ui()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(px(274), px(166))

    def _file(self, event) -> str:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        path = urls[0].toLocalFile() if len(urls) == 1 else ""
        return path if path and QImageReader(path).canRead() else ""

    def dragEnterEvent(self, event) -> None:
        if self._file(event):
            self._over = True
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._over = False
        self.update()

    def dropEvent(self, event) -> None:
        self._over = False
        self.update()
        path = self._file(event)
        if path:
            event.acceptProposedAction()
            self.dropped.emit(path)

    def _picture(self) -> QPixmap:
        ratio = self.devicePixelRatioF()
        size = (self.size() * ratio).expandedTo(QSize(1, 1))
        key = (self.choice, size.toTuple())
        if self._shown[0] != key:
            pixmap = QPixmap.fromImage(picture_theme.backdrop(self.choice, size))
            pixmap.setDevicePixelRatio(ratio)
            self._shown = (key, pixmap)
        return self._shown[1]

    def paintEvent(self, event) -> None:
        t = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area, radius = QRectF(self.rect()).adjusted(1, 1, -1, -1), px(14)
        shape = QPainterPath()
        shape.addRoundedRect(area, radius, radius)
        from ..design.themed_icons import cached_icon_pixmap
        if self.choice is not None:
            painter.save()
            painter.setClipPath(shape)
            painter.drawPixmap(0, 0, self._picture())
            painter.restore()
        else:
            painter.fillPath(shape, QColor(mix(t.surface, t.accent, 0.08)))
            painter.setPen(QPen(QColor(t.border_strong), 1.5, Qt.PenStyle.DashLine))
            painter.drawPath(shape)
        if self._over or self.hasFocus() or self.underMouse():
            painter.setPen(QPen(QColor(t.accent), px(2)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(shape)
        font = self.font()
        font.setPixelSize(px(13))
        from ..design.typography import weighted_font
        weighted_font(font, 700)
        painter.setFont(font)
        words = painter.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - px(64))
        width, icon = painter.fontMetrics().horizontalAdvance(words), px(15)
        pill = QRectF(0, 0, width + icon + px(30), px(30))
        if self.choice is not None:
            pill.moveTopLeft(area.bottomLeft() + (QRectF(px(10), -px(40), 0, 0).topLeft()))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(18, 12, 24, 205))
            painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
            ink = "#ffffff"
        else:
            pill.moveCenter(area.center())
            ink = t.text
        mark = cached_icon_pixmap("fa5s.image", ink, QSize(icon, icon))
        painter.drawPixmap(QRectF(pill.left() + px(11), pill.center().y() - icon / 2, icon, icon), mark, QRectF(mark.rect()))
        painter.setPen(QColor(ink))
        painter.drawText(pill.adjusted(px(11) + icon + px(7), 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter), words)


class Swatches(QWidget):
    """The five colours of the picture; the one that leads has a ring and says so."""

    chosen = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.buttons = []
        for index in range(5):
            button = _Swatch(self)
            button.clicked.connect(lambda _checked=False, i=index: self.chosen.emit(i))
            row.addWidget(button, 1)
            self.buttons.append(button)

    def show_colours(self, colours, main: int) -> None:
        for index, (button, colour) in enumerate(zip(self.buttons, colours)):
            button.colour, button.leads = colour, index == main
            bind_text(button, "主色" if index == main else "用作主色", property="accessibleName")
            bind_text(button, "主色" if index == main else "用作主色", property="toolTip")
            button.update()


class _Swatch(QAbstractButton):
    colour, leads = "#000000", False

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(px(56), px(48))

    def paintEvent(self, event) -> None:
        t = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        face = QRectF(self.rect()).adjusted(px(4), px(4), -px(4), -px(4))
        painter.setPen(QPen(QColor(mix(self.colour, t.text, 0.25)), 1))
        painter.setBrush(QColor(self.colour))
        painter.drawRoundedRect(face, px(10), px(10))
        if self.leads or self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.accent if self.leads else t.focus), px(2)))
            painter.drawRoundedRect(face.adjusted(-px(3), -px(3), px(3), px(3)), px(13), px(13))
        if self.leads:
            font = self.font()
            font.setPixelSize(px(12))
            from ..design.typography import weighted_font
            weighted_font(font, 800)
            painter.setFont(font)
            ink = max(("#ffffff", "#1c1420"), key=lambda value: contrast_ratio(value, self.colour))
            painter.setPen(QColor(ink))
            painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter),
                             painter.fontMetrics().elidedText(str(tr("主色")), Qt.TextElideMode.ElideRight, self.width() - px(8)))


class PicturePanel(QFrame):
    """「用自己的图片」: the picture, its colours and three sliders."""

    themeReady = Signal(str)        # a theme key to change to

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pictureThemePanel")
        self.choice = picture_theme.load()
        column = QVBoxLayout(self)
        column.setContentsMargins(18, 16, 18, 18)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(_label("用自己的图片", "pictureThemeTitle"), 1)
        self.state = _label("正在用", "pictureThemeState")
        self.use_button = bind_text(QPushButton(), "用这一套")
        self.use_button.setObjectName("pictureThemeUse")
        self.use_button.clicked.connect(lambda: self._apply(self.choice))
        head.addWidget(self.state)
        head.addWidget(self.use_button)
        column.addLayout(head)
        self.drop = PictureDrop(self)
        self.drop.clicked.connect(self._choose_file)
        self.drop.dropped.connect(self.take)
        column.addWidget(self.drop)
        self.problem = QLabel()
        self.problem.setObjectName("pictureThemeProblem")
        self.problem.setWordWrap(True)
        self.problem.setProperty("i18nUserText", True)
        self.problem.hide()
        column.addWidget(self.problem)
        self.details = QWidget()
        inside = QVBoxLayout(self.details)
        inside.setContentsMargins(0, 6, 0, 0)
        inside.setSpacing(8)
        line = QHBoxLayout()
        line.addWidget(_label("从图里取出的颜色", "pictureThemeCaption"), 1)
        self.other = bind_text(QPushButton(), "换一组")
        self.other.setObjectName("pictureThemeLink")
        from ..design.themed_icons import install_themed_icon
        install_themed_icon(self.other, "fa5s.sync-alt", "accent")
        self.other.clicked.connect(lambda: self._apply(picture_theme.recoloured(self.choice, self.choice.group + 1)))
        line.addWidget(self.other)
        inside.addLayout(line)
        self.swatches = Swatches()
        self.swatches.chosen.connect(lambda index: self._apply(replace(self.choice, main=index)))
        inside.addWidget(self.swatches)
        self.sliders: dict[str, QSlider] = {}
        for name, title, low, high in SLIDERS:
            inside.addSpacing(6)
            inside.addWidget(_label(title, "pictureThemeCaption"))
            row = QHBoxLayout()
            row.setSpacing(10)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setObjectName("pictureThemeSlider")
            slider.setRange(0, 100)
            bind_text(slider, title, property="accessibleName")
            slider.valueChanged.connect(lambda value, key=name: self._slid(key, value))
            slider.sliderReleased.connect(self._settle_now)
            row.addWidget(_label(low, "pictureThemeEnd"))
            row.addWidget(slider, 1)
            row.addWidget(_label(high, "pictureThemeEnd"))
            inside.addLayout(row)
            self.sliders[name] = slider
        inside.addSpacing(4)
        self.check = QWidget()
        checked = QHBoxLayout(self.check)
        checked.setContentsMargins(0, 0, 0, 0)
        checked.setSpacing(6)
        self.check_mark = QLabel()
        checked.addWidget(self.check_mark)
        checked.addWidget(_label("文字和按钮都看得清", "pictureThemeCheck"), 1)
        inside.addWidget(self.check)
        column.addWidget(self.details)
        column.addWidget(_label("图片只放在首页、识别记录和设置。字幕工作台保持纯色，免得影响看颜色和播放速度。", "pictureThemeNote", True))
        column.addStretch(1)
        self._settle = QTimer(self, singleShot=True, interval=350)     # keys and the wheel have no "released"
        self._settle.timeout.connect(self._settle_now)
        self.refresh()

    # ---- what is shown
    def refresh(self, key: str = "") -> None:
        """Show the picture in use. ``key`` is the theme the app is changing to, if it has not got there yet."""
        active = self.choice is not None and (key or theme_key()) == self.choice.key
        self.details.setVisible(self.choice is not None)
        self.state.setVisible(active)
        self.use_button.setVisible(self.choice is not None and not active)
        self.drop.set_choice(self.choice)
        if self.choice is None:
            return
        self.swatches.show_colours(self.choice.colours, self.choice.main)
        self.check.setVisible(picture_theme.readable(self.choice))
        import qtawesome as qta
        self.check_mark.setPixmap(qta.icon("fa5s.check-circle", color=theme_definition(theme_key()).success).pixmap(px(14), px(14)))
        for name, slider in self.sliders.items():
            if not slider.isSliderDown():
                slider.blockSignals(True)
                slider.setValue(getattr(self.choice, name))
                slider.blockSignals(False)

    def _say(self, text: str = "") -> None:
        self.problem.setText(str(text))
        self.problem.setVisible(bool(text))

    # ---- what the user does
    def _choose_file(self) -> None:
        path, _kind = QFileDialog.getOpenFileName(self, str(tr("选一张图片")), "",
                                                  str(tr("图片")) + " (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)")
        if path:
            self.take(path)

    def take(self, path: str) -> None:
        self._say()
        try:
            fresh = picture_theme.take_picture(Path(path))
        except ValueError:
            return self._say(tr("这个文件打不开，换一张 PNG、JPG 或 WebP 图片试试。"))
        except OSError:
            return self._say(tr("图片没能存下来，请看看磁盘空间够不够。"))
        if self.choice is not None:          # the sliders stay where the user left them
            fresh = picture_theme.measured(replace(fresh, **{name: getattr(self.choice, name) for name, *_rest in SLIDERS}))
        self._apply(fresh)
        picture_theme.drop_other_pictures(fresh)

    def _slid(self, name: str, value: int) -> None:
        self.choice = replace(self.choice, **{name: value})
        self.drop.set_choice(self.choice)
        if not self.sliders[name].isSliderDown():
            self._settle.start()

    def _settle_now(self) -> None:
        self._settle.stop()
        self._apply(picture_theme.measured(self.choice))

    def _apply(self, choice) -> None:
        self.choice = choice
        picture_theme.save(choice)
        self.themeReady.emit(picture_theme.register(choice))


class ThemePicker(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        from .rounded_window import SHADOW, RoundedWindow
        self.setObjectName("themePicker")
        bind_text(self, "外观主题", property="windowTitle")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QWidget()
        self.root.setObjectName("themePickerRoot")
        self.root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(self.root)
        column = QVBoxLayout(self.root)
        column.setContentsMargins(24, 18, 24, 24)
        column.setSpacing(14)
        header = QFrame()
        header.setObjectName("themePickerHeader")
        top = QHBoxLayout(header)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)
        top.addWidget(_label("外观主题", "themePickerTitle"))
        top.addWidget(_label("点一下就换，不用重开", "themePickerHint"), 0, Qt.AlignmentFlag.AlignBottom)
        top.addStretch(1)
        close = QPushButton("×")
        close.setObjectName("themePickerClose")
        close.setAutoDefault(False)
        bind_text(close, "关闭", property="toolTip")
        bind_text(close, "关闭", property="accessibleName")
        close.clicked.connect(self.accept)
        top.addWidget(close)
        column.addWidget(header)
        body = QHBoxLayout()
        body.setSpacing(20)
        self.gallery = ThemeGallery(theme_key())
        body.addWidget(self._scrolled(self.gallery), 1)
        self.panel = PicturePanel()
        side = self._scrolled(self.panel)
        side.setFixedWidth(PANEL_WIDTH)
        body.addWidget(side)
        column.addLayout(body, 1)
        self.gallery.themeChosen.connect(self._change)
        self.panel.themeReady.connect(self._change)
        self._look_key = None
        self.refresh_theme_palette()
        self.setMinimumSize(720 + 2 * SHADOW, 460 + 2 * SHADOW)
        self.resize(1120 + 2 * SHADOW, 740 + 2 * SHADOW)
        self.chrome = RoundedWindow(self, self.root, title_areas=[header], radius=26, maximizable=False)

    def _scrolled(self, widget: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setObjectName("themePickerScroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.viewport().setAutoFillBackground(False)
        area.setWidget(widget)
        widget.setAutoFillBackground(False)
        return area

    def _change(self, key: str) -> None:
        from PySide6.QtWidgets import QApplication
        self.gallery.setCurrentKey(key)
        self.panel.refresh(key)
        request_theme(key, QApplication.instance())

    def refresh_theme_palette(self) -> None:
        """Called by the theme manager after every change, and once at the start."""
        from ..design.typography import TITLE_FONT_STACK
        t = _theme()
        if self._look_key != t.key:
            self._look_key = t.key
            panel = mix(t.surface, t.text, 0.045 if t.is_light else 0.06)
            groove = mix(t.surface, t.text, 0.18)
            good = mix(t.surface, t.success, 0.16)
            self.root.setStyleSheet(f"""
QWidget#themePickerRoot {{ background: {t.surface}; }}
QFrame#themePickerHeader, QScrollArea#themePickerScroll, QWidget#themeGallery {{ background: transparent; border: 0; }}
QLabel {{ background: transparent; color: {t.text}; }}
QLabel#themePickerTitle {{ font-family: {TITLE_FONT_STACK}; font-size: 22px; font-weight: 900; }}
QLabel#themePickerHint {{ color: {t.text_secondary}; font-size: 13px; padding-bottom: 3px; }}
QLabel#themeFamilyTitle {{ font-size: 15px; font-weight: 800; }}
QPushButton#themePickerClose {{ background: {panel}; color: {t.text}; border: 0; border-radius: 17px; font-size: 18px; padding: 0;
    min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px; }}
QPushButton#themePickerClose:hover {{ background: {groove}; }}
QFrame#pictureThemePanel {{ background: {panel}; border: 0; border-radius: 18px; }}
QLabel#pictureThemeTitle {{ font-size: 16px; font-weight: 800; }}
QLabel#pictureThemeState {{ background: {good}; color: {t.success}; border-radius: 12px; padding: 4px 11px; font-size: 13px; font-weight: 700; }}
QPushButton#pictureThemeUse {{ background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 14px; min-height: 28px;
    padding: 0 14px; font-size: 13px; font-weight: 700; }}
QPushButton#pictureThemeUse:hover {{ background: {t.accent_hover}; }}
QPushButton#pictureThemeLink {{ background: transparent; color: {t.accent_text}; border: 0; min-height: 24px; padding: 0 4px; font-size: 13px; font-weight: 600; }}
QPushButton#pictureThemeLink:hover {{ text-decoration: underline; }}
QLabel#pictureThemeCaption {{ font-size: 14px; font-weight: 700; }}
QLabel#pictureThemeEnd {{ color: {t.text_secondary}; font-size: 13px; }}
QLabel#pictureThemeCheck {{ color: {t.success}; font-size: 14px; font-weight: 700; }}
QLabel#pictureThemeNote {{ color: {t.text_secondary}; font-size: 13px; }}
QLabel#pictureThemeProblem {{ color: {t.danger}; font-size: 13px; }}
QSlider#pictureThemeSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {groove}; }}
QSlider#pictureThemeSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {t.accent}; }}
QSlider#pictureThemeSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 8px;
    background: {t.surface_elevated}; border: 2px solid {t.accent}; }}
""")
        self.gallery.setCurrentKey(t.key)
        self.panel.refresh()


class ThemeNow(QWidget):
    """The theme in use and the way to the others; the row in the settings window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        self.picture = _Miniature()
        self.name = QLabel()
        self.name.setObjectName("settingsRowTitle")
        self.name.setProperty("i18nUserText", True)
        self.button = bind_text(QPushButton(), "换主题")
        from ..design.presentation import button_role
        button_role(self.button, "secondary")
        self.button.setAutoDefault(False)
        self.button.clicked.connect(lambda: open_theme_picker(self.window()))
        row.addWidget(self.picture)
        row.addWidget(self.name, 1)
        row.addWidget(self.button)
        self.refresh_theme_palette()

    def refresh_theme_palette(self) -> None:
        self.name.setText(theme_display_label(_theme()))
        self.picture.update()

    def currentData(self) -> str:
        return theme_key()

    def currentText(self) -> str:
        return self.name.text()


class _Miniature(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(138, 78)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        paint_theme_miniature(painter, QRectF(self.rect()), _theme())


def open_theme_picker(parent=None) -> None:
    dialog = ThemePicker(parent)
    dialog.exec()
    dialog.deleteLater()


__all__ = ["PicturePanel", "ThemeNow", "ThemePicker", "open_theme_picker"]
