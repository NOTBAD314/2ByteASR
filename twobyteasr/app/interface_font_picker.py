"""The 界面字体 / 点缀字体 rows of 设置 → 外观 (2026-12-18). design/interface_fonts.py owns the faces;
the choice is saved with the other studio preferences and shows at the next start."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QLabel

from ..design.interface_fonts import ACCENT_DEFAULT, BODY_DEFAULT, BUNDLED, families_for
from ..design.presentation import field_width
from ..design.studio_theme import StudioComboBox
from ..i18n import tr

PREVIEW_TEXT = '兔白字幕 · 识别记录 · 字幕工作台 · Aa 0123'


def installed_chinese_families() -> list[str]:
    """Faces on this computer that draw Chinese: no vertical '@' twins, no bundled faces."""
    bundled = {name.casefold() for key, (_label, names) in BUNDLED.items() for name in (key, *names)}
    found = {}
    for system in (QFontDatabase.WritingSystem.SimplifiedChinese, QFontDatabase.WritingSystem.TraditionalChinese):
        for name in QFontDatabase.families(system):
            if (name.startswith('@') or QFontDatabase.isPrivateFamily(name)
                    or name.casefold() in bundled):
                continue
            found.setdefault(name.casefold(), name)
    return sorted(found.values(), key=str.casefold)


def preview_families(key: str, *, accent: bool) -> tuple[str, ...]:
    """The names a saved key draws with (the default face where it says nothing)."""
    default = ACCENT_DEFAULT if accent else BODY_DEFAULT
    return families_for(key, accent=accent) or BUNDLED[default][1]


class FontChoiceBox(StudioComboBox):
    """Bundled faces, then the Chinese faces of this computer; each name drawn in its own face."""

    def __init__(self, saved: str = '', *, accent: bool, parent=None):
        super().__init__(parent)
        self.accent = accent
        default = ACCENT_DEFAULT if accent else BODY_DEFAULT
        self._add(tr('{name}（默认）', name=tr(BUNDLED[default][0])), '')
        for key, (label, _names) in BUNDLED.items():
            if key != default:
                self._add(tr(label), key)
        saved = str(saved or '').strip()
        if saved == default:
            saved = ''
        installed = installed_chinese_families()
        if saved and saved not in BUNDLED and saved not in installed:
            self._add(tr('{name}（这台电脑上没有）', name=saved), saved)
        if installed:
            self.insertSeparator(self.count())
            for name in installed:
                self._add(name, name)
        index = self.findData(saved)
        self.setCurrentIndex(max(0, index))

    def _add(self, label, key):
        self.addItem(label, key)
        font = QFont(self.font())
        font.setFamilies(list(preview_families(key, accent=self.accent)))
        self.setItemData(self.count() - 1, font, Qt.ItemDataRole.FontRole)

    def choice(self) -> str:
        return str(self.currentData() or '')


def font_choice_box(saved: str, *, accent: bool) -> FontChoiceBox:
    return field_width(FontChoiceBox(saved, accent=accent), 'preferred')


def preview_label(body: FontChoiceBox, accent: FontChoiceBox) -> QLabel:
    """One line in each chosen face. Rich text: a sheet's font-family would win over setFont."""
    label = QLabel()
    label.setObjectName('settingsFontPreview')
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setProperty('i18nUserText', True)

    def stack(box):
        return ', '.join(f"'{name}'" for name in preview_families(box.choice(), accent=box.accent))

    def refresh(*_):
        rows = ((tr('界面'), body), (tr('点缀'), accent))
        label.setText('<br>'.join(
            f'<span style="font-family:{escape(stack(box), quote=True)}; font-size:15px;">'
            f'{escape(name)}：{escape(PREVIEW_TEXT)}</span>' for name, box in rows))

    body.currentIndexChanged.connect(refresh)
    accent.currentIndexChanged.connect(refresh)
    refresh()
    return label
