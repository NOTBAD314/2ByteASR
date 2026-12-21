"""Localized labels without changing saved font identities."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QComboBox, QCompleter, QSizePolicy

from ..i18n import bind_text


def style_label(style):
    return {'Regular': '常规', 'Normal': '常规', 'Medium': '中等', 'Light': '细体',
            'Thin': '极细', 'ExtraLight': '特细', 'SemiBold': '半粗', 'DemiBold': '半粗',
            'Bold': '粗体', 'ExtraBold': '特粗', 'Heavy': '特粗', 'Black': '超粗',
            'Italic': '斜体', 'Bold Italic': '粗斜体'}.get(style, style)


def fit_side_panel_combo(combo):
    """Fill the side panel's inner width, never push it wider.

    2026-12-06 (user screenshot): a long font name such as 「锐字逼格青春体简2.0」
    made the 字体 / 字重 boxes part of a row wider than the cover side panel; the
    panel clipped the right edge, the arrows disappeared and no font could be
    picked. The box now takes the width the row gives it; the list widens
    itself when it opens (``widen_popup``).
    """
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(0)
    combo.setMinimumWidth(0)
    combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)


def widen_popup(combo):
    """Let the drop-down list show whole item names, within the screen."""
    view = combo.view()
    metrics = view.fontMetrics()
    longest = max((metrics.horizontalAdvance(combo.itemText(index)) for index in range(combo.count())), default=0)
    wanted = longest + 48  # item padding + scroll bar
    screen = combo.screen()
    if screen is not None:
        wanted = min(wanted, int(screen.availableGeometry().width() * 0.6))
    view.setMinimumWidth(max(combo.width(), wanted))


class SidePanelCombo(QComboBox):
    """Non-editable side-panel combo (字重) with the same width contract."""

    def __init__(self, parent=None):
        super().__init__(parent)
        fit_side_panel_combo(self)

    def showPopup(self):  # noqa: N802 - Qt override
        widen_popup(self)
        super().showPopup()


class FontFamilyCombo(QComboBox):
    def __init__(self, faces, parent=None):
        super().__init__(parent)
        self._opening = False
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        fit_side_panel_combo(self)
        self.setMaxVisibleItems(12)
        bind_text(self.lineEdit(), '搜索中文或英文字体名', property='placeholderText')
        # A click anywhere in the text opens the list; typing still searches
        # (keys typed while the list is open go back to the text box).
        self.lineEdit().installEventFilter(self)
        self.view().installEventFilter(self)
        groups = {}
        for face in faces:
            groups.setdefault(face.family, []).append(face)
        suggestions = set()
        self.aliases = {}
        labels = {}
        for family, group in groups.items():
            label = next((f.display_family for f in group if f.display_family and f.display_family != family), family)
            labels[family] = label
            for face in group:
                for alias in (*face.aliases, family, label):
                    self.aliases.setdefault(alias.casefold(), family)
            suggestions.update((label, family))
        for family in sorted(groups, key=lambda f: (labels[f] == f, labels[f].casefold())):
            self.addItem(labels[family], family)
            self.setItemData(self.count()-1, family, Qt.ToolTipRole)
        completer = QCompleter(sorted(suggestions, key=str.casefold), self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self.setCompleter(completer)

    def showPopup(self):  # noqa: N802 - Qt override
        widen_popup(self)
        super().showPopup()

    def _popup_click(self, event):
        # Windows can deliver the opening release outside the new popup.
        # Finish the click on its original widget before giving the list focus.
        kind = event.type()
        if kind not in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) or event.button() != Qt.LeftButton:
            return False
        if kind == QEvent.MouseButtonPress:
            self._opening = True
            self.setFocus(Qt.MouseFocusReason)
        elif self._opening:
            self._opening = False
            if self.rect().contains(self.mapFromGlobal(event.globalPosition().toPoint())) and self.isEnabled():
                self.showPopup()
        else:
            return False
        event.accept()
        return True

    def mousePressEvent(self, event):  # noqa: N802
        if not self._popup_click(event):
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if not self._popup_click(event):
            super().mouseReleaseEvent(event)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if watched is self.lineEdit() and self._popup_click(event):
            return True
        if kind == QEvent.Type.KeyPress and watched is self.view() and watched.isVisible():
            text = event.text()
            if text and text.isprintable() and not event.modifiers() & (
                    Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
                self.hidePopup()
                edit = self.lineEdit()
                edit.setFocus(Qt.FocusReason.OtherFocusReason)
                edit.selectAll()
                edit.insert(text)
                completer = self.completer()
                if completer is not None:
                    completer.setCompletionPrefix(edit.text())
                    completer.complete()
                return True
        return super().eventFilter(watched, event)

    def family(self):
        text = self.currentText().strip()
        if self.currentIndex() >= 0 and text == self.itemText(self.currentIndex()):
            return self.currentData()
        return self.aliases.get(text.casefold(), text)

    def show_family(self, family):
        index = self.findData(self.aliases.get(family.casefold(), family))
        if index >= 0:
            self.setCurrentIndex(index)
            self.setEditText(self.itemText(index))
        else:
            self.setCurrentIndex(-1)
            self.setEditText(family)
