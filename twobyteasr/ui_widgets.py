"""首页/术语库共用的原子 UI 控件（UI IMPLEMENTATION 轮）。

- ThemedCheckBox：绿主题勾选（禁止 Windows 蓝色系统复选框）
- CategoryChip：内容宽度自适应分类 pill（角色 / Boss / 物品 / 方块…）
- SettingTile：首页三设置卡（AI 与密钥 / 任务选项 / 缓存与覆盖）
- StatusBadge：绿/琥珀/灰小状态标签

全部使用暖色视觉体系，不引入新的样式系统。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from twobyteasr.ui_theme import GREEN, INK  # for defaults if needed
from twobyteasr.ui_theme import (
    AMBER,
    CORAL,
    GREEN,
    GREEN_SOFT,
    GREEN_SUBTLE,
    INK,
    MUTED,
)

TRACK = "#e8e2d8"

_CATEGORY_LABELS = {
    "character": "角色",
    "skill": "技能",
    "item": "物品",
    "weapon": "武器",
    "location": "地点",
    "enemy": "Boss",
    "faction": "阵营",
    "mechanic": "机制",
    "quest": "任务",
    "common": "常用词",
    "block": "方块",
    "other": "其他",
}

_VISIBLE_CATEGORIES = {
    "角色", "Boss", "物品", "方块", "阵营", "地点",
    "模型", "人物", "事件", "其他",
}


def category_label(category: str) -> str:
    """短分类标签：Boss/物品/方块等（批准图用短词，不用长胶囊）。"""
    value = str(category or "").strip()
    if value == "其它":
        return "其他"
    if value in _VISIBLE_CATEGORIES:
        return value
    return _CATEGORY_LABELS.get(value, "其他")


class ThemedCheckBox(QAbstractButton):
    """绿主题方形勾选框。选中 = 暖绿实心 + 白勾；悬停边框加深。

    禁止使用 QCheckBox 原生（Win11 蓝底白勾）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(20, 20)
        self.setAccessibleName("选择")

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(2.0, 2.0, 16.0, 16.0)
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(GREEN))
            painter.drawRoundedRect(rect, 4.0, 4.0)
            # 白勾
            path = QPainterPath()
            path.moveTo(5.5, 9.5)
            path.lineTo(8.5, 12.5)
            path.lineTo(14.5, 5.5)
            painter.setPen(QColor("white"))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        else:
            painter.setPen(QColor("#9a948a") if self.underMouse() else "#bdb8ae")
            painter.setBrush(QColor("#fffefa"))
            painter.drawRoundedRect(rect, 4.0, 4.0)


class CategoryChip(QLabel):
    """内容宽度自适应分类 pill；短标签，不做固定长胶囊。
    Size is determined by text + stylesheet padding only.
    """

    def __init__(self, category: str, parent=None):
        super().__init__(parent)
        self.setObjectName("categoryChip")
        txt = category_label(category)
        self.setText(txt)
        self.setToolTip(txt)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def sizeHint(self):
        sh = super().sizeHint()
        try:
            from PySide6.QtCore import QSize
            return sh + QSize(6, 0)
        except Exception:
            return sh

    def minimumSizeHint(self):
        return self.sizeHint()


class PillLabel(QLabel):
    """Shared auto-sizing pill/badge.

    - Width is purely text width + padding (from QSS or style).
    - Never clips Chinese or long size strings like "安装约 4.7 GB".
    - Use setObjectName to apply different visual styles (e.g. "workshopSizeBadge", "langPill", "recTag", "workshopBadge").
    - Always Maximum size policy horizontally.
    """

    def __init__(self, text: str = "", object_name: str | None = None, parent=None):
        super().__init__(text, parent)
        if object_name:
            self.setObjectName(object_name)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def sizeHint(self):
        # Compute width from actual text metrics + padding so long labels like
        # "安装约 4.7 GB", "★ 2ByteASR 推荐", categories, languages never clip.
        fm = self.fontMetrics()
        text = self.text() or ""
        # Account for typical QSS horizontal padding (left+right ~12-16px total + border).
        w = fm.horizontalAdvance(text) + 18
        h = max(super().sizeHint().height(), fm.height() + 8)
        from PySide6.QtCore import QSize
        return QSize(w, h)

    def minimumSizeHint(self):
        return self.sizeHint()


class StatusBadge(QLabel):
    """状态小标签：已就绪（绿）/ 需要下载（琥珀）/ 已关闭（灰）。"""

    def __init__(self, text: str = "", tone: str = "muted", parent=None):
        super().__init__(text, parent)
        self.setObjectName(f"statusBadge{tone.capitalize()}")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)


class SettingTile(QFrame):
    """首页三设置卡：图标 + 标题 + 一行摘要 + chevron。整卡可点展开。"""

    # QFrame 无原生 checked：setProperty + unpolish/polish 驱动 QSS
    clicked = Signal(bool)
    toggled = Signal(bool)

    def __init__(self, title: str, summary: str, icon_name: str, parent=None):
        super().__init__(parent)
        self.setObjectName("settingTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(88)
        self._checked = False
        self._pressed = False
        self.setProperty("checked", False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(40, 40)
        self.icon_label.setObjectName("settingTileIcon")
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        from qtawesome import icon as qta_icon

        self.icon_label.setPixmap(qta_icon(icon_name, color=GREEN).pixmap(19, 19))
        layout.addWidget(self.icon_label)

        text_box = QVBoxLayout()
        text_box.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("settingTileTitle")
        text_box.addWidget(self.title_label)
        self.summary_label = QLabel(summary)
        self.summary_label.setObjectName("settingTileSummary")
        self.summary_label.setWordWrap(True)
        self.summary_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        text_box.addWidget(self.summary_label)
        layout.addLayout(text_box, 1)

        self.chevron = QLabel("›")
        self.chevron.setObjectName("settingTileChevron")
        self.chevron.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        layout.addWidget(self.chevron)

        # 子控件不截获鼠标，保证整卡可点
        for child in (
            self.icon_label,
            self.title_label,
            self.summary_label,
            self.chevron,
        ):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_summary(self, text: str) -> None:
        """更新摘要文案。"""
        self.summary_label.setText(text)

    def apply_density(self, comfortable: bool) -> None:
        """Keep cards readable without forcing a scroll at 1366x768."""
        self.setMinimumHeight(104 if comfortable else 88)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool) -> None:
        checked = bool(checked)
        if self._checked == checked:
            return
        self._checked = checked
        self.setProperty("checked", checked)
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()
        self.toggled.emit(checked)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._pressed
            and self.rect().contains(event.position().toPoint())
        ):
            self.setChecked(not self._checked)
            self.clicked.emit(self._checked)
        self._pressed = False
        super().mouseReleaseEvent(event)


def make_tile_row(tiles) -> QHBoxLayout:
    """把 3 张 SettingTile 排成等宽一行。"""
    row = QHBoxLayout()
    row.setSpacing(10)
    for tile in tiles:
        row.addWidget(tile, 1)
    return row
