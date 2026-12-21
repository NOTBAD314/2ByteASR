"""Widgets and the style sheet of the export page's setup view (design round 10, version 一, 2026-12-20).

The page keeps the controls it always had (the dropdowns and boxes other code reads); these helpers put them
into cells, lay the presets and the audio formats out as tiles, and make the file name one well. What is
painted is in ``export_plates``; the sheet here colours the rest from ``design/home_colours`` and is scoped to
``QWidget#exportSetupPage``. It goes after the older page sheet, so these rules win at equal weight.
"""
from __future__ import annotations

from math import lcm

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QSpinBox,
                               QWidget)

from ..design.combo_items import choice_enabled
from ..design.home_colours import HomeColours, Plate, home_colours, mix
from ..design.plate_paint import plain_font
from ..design.soft_qss import chevron_icon
from ..design.soft_widgets import _repolish
from ..design.typography import emphasized
from ..design.ui_theme import ThemeDefinition
from .export_plates import CELL_LEAST, ChoiceTile, ExportCell

#: Height of a control inside a cell (its name sits above it).
FIELD_HEIGHT = 22


def captioned(caption: str, field: QWidget, *, label: QLabel | None = None, role: str | None = None) -> ExportCell:
    """``field`` in a cell with its name above it.

    ``label`` reuses an existing label whose text the page changes later (CRF / CQ); ``role`` keeps the
    field's old ``fieldWidth`` contract once the cell has made it flexible.
    """
    cell = ExportCell("" if label is not None else caption, field)
    if label is not None:
        lines = cell.layout()
        place = lines.indexOf(cell.caption)
        lines.removeWidget(cell.caption)
        cell.caption.deleteLater()
        label.setObjectName("softCaption")
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lines.insertWidget(place, label)
        cell.caption = label
    field.setMinimumHeight(FIELD_HEIGHT)
    field.setMaximumHeight(FIELD_HEIGHT)
    for spin in field.findChildren(QSpinBox) if type(field) is QWidget else (field,):
        line = spin if isinstance(spin, QLineEdit) else spin.lineEdit() if isinstance(spin, QSpinBox) else None
        if line is not None:
            line.setTextMargins(-2, 0, 0, 0)        # a line edit keeps 2 px free; the name above starts at 0
    if role:
        field.setProperty("fieldWidth", role)
    field._caption_host = cell
    return cell


def show_field(field: QWidget, visible: bool) -> None:
    """Show or hide a field together with the cell around it."""
    field.setVisible(visible)
    host = getattr(field, "_caption_host", None)
    if host is not None:
        host.setVisible(visible)


class PresetChips(QWidget):
    """The rows of a dropdown as tiles in full rows; the dropdown stays the model the page reads.

    As many columns as the words allow, or one fewer when that fills the last row better (six presets stand
    in 3 + 3, eight in 4 + 4). The tiles of a shorter last row are wider, so no hole is left.
    ``notes`` maps a row's data to a second line (the audio formats).
    """

    GAP = 8

    def __init__(self, combo: QComboBox, parent: QWidget | None = None, *, most: int = 4, notes: dict | None = None):
        super().__init__(parent)
        self.combo, self.most, self.notes = combo, most, notes or {}
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(self.GAP)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idClicked.connect(self._picked)
        self.buttons: list[ChoiceTile] = []
        self._shape = None
        model = combo.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.dataChanged, model.modelReset):
            signal.connect(self.rebuild)
        combo.currentIndexChanged.connect(self.sync)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.rebuild()

    def rebuild(self, *_args) -> None:
        texts = [self.combo.itemText(index) for index in range(self.combo.count())]
        if texts == [button.text() for button in self.buttons]:
            self.sync()
            return
        for button in self.buttons:
            self.group.removeButton(button)
            self.grid.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.buttons = []
        for index, text in enumerate(texts):
            button = ChoiceTile(text, self.notes.get(self.combo.itemData(index), ""), self)
            self.group.addButton(button, index)
            self.buttons.append(button)
            button.show()
        self._shape = None
        self._arrange()
        self.sync()
        self.updateGeometry()

    def columns(self) -> int:
        count = len(self.buttons)
        if count < 2:
            return 1
        # A word may step down from 15 to 13 px before a column has to go.
        widest = max(button.words_width() for button in self.buttons) * 13 / 15 + 14
        fits = int((max(self.width(), 200) + self.GAP) // (widest + self.GAP))
        fits = max(2, min(self.most, fits, count))
        return min(range(fits, max(1, fits - 2), -1), key=lambda columns: -count % columns)

    def _arrange(self) -> None:
        count, columns = len(self.buttons), self.columns()
        if not count or self._shape == (count, columns):
            return
        for button in self.buttons:
            self.grid.removeWidget(button)
        for row in range(self.grid.rowCount()):
            self.grid.setRowStretch(row, 0)
        for column in range(self.grid.columnCount()):
            self.grid.setColumnStretch(column, 0)
        self._shape = (count, columns)
        last = count % columns or columns
        steps = lcm(columns, last)
        for index, button in enumerate(self.buttons):
            row, place = divmod(index, columns)
            span = steps // (last if row == (count - 1) // columns else columns)
            self.grid.addWidget(button, row, place * span, 1, span)
            self.grid.setRowStretch(row, 1)
        for column in range(steps):
            self.grid.setColumnStretch(column, 1)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def sync(self, *_args) -> None:
        current = self.combo.currentIndex()
        for index, button in enumerate(self.buttons):
            button.blockSignals(True)
            if index < self.combo.count():
                button.setEnabled(choice_enabled(self.combo, index))
                button.setToolTip(str(self.combo.itemData(index, Qt.ItemDataRole.ToolTipRole) or ""))
            button.setChecked(index == current)
            button.blockSignals(False)
            button.update()

    def _picked(self, index: int) -> None:
        if index != self.combo.currentIndex():
            self.combo.setCurrentIndex(index)
        self.combo.activated.emit(index)
        self.sync()


class _WellFocus(QObject):
    """Mark the file-name well while one of its boxes has keyboard focus."""

    def __init__(self, well: QFrame, *editors: QWidget):
        super().__init__(well)
        self.well = well
        for editor in editors:
            editor.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            focused = any(child.hasFocus() for child in self.well.findChildren(QWidget))
            if bool(self.well.property("focused")) != focused:
                self.well.setProperty("focused", focused)
                _repolish(self.well)
        return False


def name_well(prefix: QComboBox, name: QWidget, suffix: QComboBox, extension: QLabel) -> QFrame:
    """One well that reads as the file's name: [prefix] name [suffix] .ext"""
    well = QFrame()
    well.setObjectName("exportNameWell")
    row = QHBoxLayout(well)
    row.setContentsMargins(5, 5, 16, 5)
    row.setSpacing(8)
    for affix in (prefix, suffix):
        affix.setObjectName("exportAffix")
        affix.setCursor(Qt.CursorShape.IBeamCursor)
        affix.setMinimumHeight(30)
        affix.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        affix.editTextChanged.connect(lambda _text, combo=affix: fit_affix(combo))
        fit_affix(affix)
    name.setMinimumHeight(30)
    name.setMaximumHeight(30)
    name.setMinimumWidth(60)
    name.setMaximumWidth(16777215)
    extension.setObjectName("exportNameExtension")
    row.addWidget(prefix)
    row.addWidget(name, 1)
    row.addWidget(suffix)
    row.addWidget(extension)
    well.setMinimumHeight(CELL_LEAST)
    well.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    _WellFocus(well, prefix.lineEdit(), name, suffix.lineEdit())
    return well


def fit_affix(combo: QComboBox) -> None:
    """A prefix / suffix chip as wide as its text (or its placeholder)."""
    edit = combo.lineEdit()
    text = combo.currentText()
    shown = text or (edit.placeholderText() if edit is not None else "")
    width = QFontMetricsF(plain_font(15, heavy=True)).horizontalAdvance(shown) + 46
    combo.setFixedWidth(max(72, min(220, round(width))))
    empty = not text
    if combo.property("empty") != empty:
        combo.setProperty("empty", empty)
        _repolish(combo)


def source_is_audio_only(project) -> bool:
    """True when no media in the project has a picture (an MP3 project):
    the export then draws subtitles on a black frame."""
    assets = list(getattr(project, "media_pool", None) or [])
    if not assets:
        return False
    return all((getattr(asset, "video_metadata", None) or {}).get("has_video") is False for asset in assets)


def _plate_rules(scope: str, plate: Plate, home: HomeColours) -> str:
    """Everything a sheet can colour on one kind of frame."""
    fields = ("QComboBox", "QLineEdit", "QAbstractSpinBox")
    cell = f"{scope} QFrame#softCaptionField"
    hover, pressed = mix(plate.cell, home.ink, 0.06), mix(plate.cell, home.ink, 0.12)
    quiet = mix(plate.cell, home.ink, 0.09)
    off = mix(plate.cell, home.ink, 0.42)
    well = f"{scope} QFrame#exportNameWell"
    affix = f"{scope} QComboBox#exportAffix"
    segment = f"{scope} QFrame#rangeSegment"
    return f"""
{scope} QLabel {{ background: transparent; color: {home.ink}; font-size: 14px; }}
{scope} QLabel#exportFrameTitle {{ color: {home.ink}; font-size: 18px; font-weight: 800; }}
{scope} QLabel#exportFrameNote, {scope} QLabel#exportHint, {scope} QLabel#cardMeta {{ color: {plate.soft}; font-size: 14px; font-weight: 500; }}
{scope} QLabel#exportFieldLabel {{ color: {plate.soft}; font-size: 14px; font-weight: 500; }}

{cell} {{ background: {plate.cell}; border: 2px solid transparent; border-radius: 13px; }}
{cell}:hover {{ background: {hover}; }}
{cell}[focused="true"] {{ border-color: {plate.link}; }}
{cell} QLabel#softCaption {{ color: {plate.cell_soft}; font-size: 13px; font-weight: 500; }}
{", ".join(f"{cell} {f}, {cell} {f}:hover, {cell} {f}:focus" for f in fields)} {{
    background: transparent; color: {home.ink}; border: 0; border-radius: 0; padding: 0; min-height: 22px; max-height: 22px;
    font-size: 15px; font-weight: 800; selection-background-color: {home.main.face}; selection-color: {home.main.ink};
}}
{", ".join(f"{cell} {f}:disabled" for f in fields)} {{ background: transparent; color: {off}; border: 0; padding: 0; }}
{cell} QComboBox::drop-down {{ width: 0; border: 0; background: transparent; }}
{cell} QComboBox::down-arrow {{ image: none; width: 0; height: 0; }}
{cell} QAbstractSpinBox::up-button, {cell} QAbstractSpinBox::down-button {{ width: 0; border: 0; }}
{cell} QLabel#exportCellValue {{ color: {home.ink}; font-size: 15px; font-weight: 800; }}

{well} {{ background: {plate.cell}; border: 2px solid transparent; border-radius: 13px; }}
{well}[focused="true"] {{ border-color: {plate.link}; }}
{well} QLineEdit, {well} QLineEdit:hover, {well} QLineEdit:focus {{
    background: transparent; color: {home.ink}; border: 0; padding: 0 2px; font-size: 16px; font-weight: 800;
    selection-background-color: {home.main.face}; selection-color: {home.main.ink};
}}
{affix}, {affix}:hover, {affix}:focus {{
    background: {home.chosen.face}; color: {home.chosen.ink}; border: 0; border-radius: 10px;
    min-height: 30px; max-height: 200px; padding: 0 4px 0 11px; font-size: 15px; font-weight: 800;
}}
{affix}[empty="true"], {affix}[empty="true"]:focus {{ background: {quiet}; color: {plate.cell_soft}; }}
{affix}[empty="true"]:hover {{ background: {pressed}; color: {plate.cell_soft}; }}
{affix} QLineEdit, {affix} QLineEdit:hover, {affix} QLineEdit:focus {{ color: {home.chosen.ink}; padding: 0; font-size: 15px; font-weight: 800; }}
{affix}[empty="true"] QLineEdit {{ color: {plate.cell_soft}; }}
{affix}::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 16px; height: 16px; margin-right: 4px; border: 0; background: transparent; }}
{affix}::down-arrow {{ image: url({chevron_icon(home.chosen.ink)}); width: 11px; height: 11px; }}
{affix}[empty="true"]::down-arrow {{ image: url({chevron_icon(plate.cell_soft)}); width: 11px; height: 11px; }}
{well} QLabel#exportNameExtension {{ color: {plate.cell_soft}; font-size: 15px; font-weight: 700; }}

{segment} {{ background: {plate.cell}; border: 0; border-radius: 13px; }}
{segment} QPushButton#rangeMark {{
    background: {quiet}; color: {home.ink}; border: 0; border-radius: 10px; min-height: 34px; max-height: 34px;
    padding: 0 11px; margin: 5px 0 5px 5px; font-size: 14px; font-weight: 800;
}}
{segment} QPushButton#rangeMark:hover {{ background: {home.chosen.face}; color: {home.chosen.ink}; }}
{segment} QPushButton#rangeMark:pressed {{ background: {home.chosen.side}; color: {home.chosen.ink}; }}
{segment} QLineEdit#rangeField, {segment} QLineEdit#rangeField:hover, {segment} QLineEdit#rangeField:focus {{
    background: transparent; color: {home.ink}; border: 0; padding: 0 4px 0 11px; font-size: 15px; font-weight: 800;
    selection-background-color: {home.main.face}; selection-color: {home.main.ink};
}}
{segment} QPushButton#rangeJump {{ background: transparent; border: 0; border-radius: 10px; min-height: 34px; max-height: 34px; padding: 0; margin: 5px 5px 5px 0; }}
{segment} QPushButton#rangeJump:hover {{ background: {quiet}; }}
{scope} QPushButton#exportLink, {scope} QPushButton#rangeClear {{
    background: transparent; color: {plate.link}; border: 0; border-radius: 10px; min-height: 30px; padding: 0 12px;
    font-size: 14px; font-weight: 800;
}}
{scope} QPushButton#exportLink:hover, {scope} QPushButton#rangeClear:hover, {scope} QPushButton#exportLink:checked {{ background: {plate.cell}; color: {plate.link}; }}
{scope} QPushButton#exportLink:pressed, {scope} QPushButton#rangeClear:pressed {{ background: {pressed}; }}
{scope} QPushButton#exportLink:focus, {scope} QPushButton#rangeClear:focus {{ background: {plate.cell}; }}
{scope} QPushButton#rangeClear:disabled {{ color: {mix(plate.ground, plate.soft, 0.45)}; background: transparent; }}
{scope} QToolButton#exportPresetMenu {{
    background: {plate.cell}; border: 0; border-radius: 10px; min-width: 34px; max-width: 34px; min-height: 30px; max-height: 30px; padding: 0;
}}
{scope} QToolButton#exportPresetMenu:hover {{ background: {pressed}; }}
{scope} QToolButton::menu-indicator {{ image: none; width: 0; }}

{scope} QFrame#softSegmented {{ background: transparent; border: 0; }}
{scope} QFrame#softSegmented QPushButton, {scope} QFrame#softSegmented QPushButton:hover, {scope} QFrame#softSegmented QPushButton:focus {{
    background: transparent; color: {home.ink}; border: 0; border-radius: 10px; min-height: 36px; max-height: 36px;
    padding: 0 8px; font-size: 15px; font-weight: 800;
}}
{scope} QFrame#softSegmented[small="true"] QPushButton {{ min-height: 28px; max-height: 28px; font-size: 14px; }}
{scope} QFrame#softSegmented[small="true"] QComboBox {{ min-height: 34px; max-height: 34px; font-size: 14px; }}
{scope} QFrame#softSegmented QPushButton:hover {{ background: {quiet}; }}
{scope} QFrame#softSegmented QPushButton:checked, {scope} QFrame#softSegmented QPushButton:checked:hover {{
    background: transparent; color: {home.chosen.ink}; padding-bottom: 3px;
}}
{scope} QFrame#softSegmented QPushButton:disabled {{ color: {off}; }}
{scope} QFrame#softSegmented QComboBox, {scope} QFrame#softSegmented QComboBox:hover, {scope} QFrame#softSegmented QComboBox:focus {{
    background: transparent; color: {home.ink}; border: 0; min-height: 40px; max-height: 42px; padding: 0 12px 0 16px;
    font-size: 15px; font-weight: 800;
}}
{scope} QFrame#softSegmented QComboBox::drop-down {{ subcontrol-position: center right; width: 18px; height: 18px; margin-right: 12px; border: 0; background: transparent; }}
{scope} QFrame#softSegmented QComboBox::down-arrow {{ image: url({chevron_icon(plate.link)}); width: 12px; height: 12px; }}
{scope} QPushButton#segmentChoice {{
    background: {plate.cell}; color: {home.ink}; border: 0; border-radius: 0; min-height: 36px; max-height: 36px; padding: 0 8px;
    font-size: 14px; font-weight: 800;
}}
{scope} QPushButton#segmentChoice[segment="first"] {{ border-top-left-radius: 11px; border-bottom-left-radius: 11px; }}
{scope} QPushButton#segmentChoice[segment="last"] {{ border-top-right-radius: 11px; border-bottom-right-radius: 11px; }}
{scope} QPushButton#segmentChoice:hover {{ background: {hover}; }}
{scope} QPushButton#segmentChoice:checked {{ background: {home.chosen.face}; color: {home.chosen.ink}; }}
{scope} QPushButton#segmentChoice:disabled {{ color: {off}; }}

{scope} QPlainTextEdit#exportFileText {{
    background: {plate.cell}; color: {home.ink}; border: 0; border-radius: 13px; padding: 12px 8px 12px 16px; font-size: 15px;
    selection-background-color: {home.main.face}; selection-color: {home.main.ink};
}}
{scope} QLabel#exportPreviewTime {{ color: {home.ink}; font-size: 15px; font-weight: 800; }}
{scope} QLabel#exportPreviewTime[end="true"] {{ color: {plate.soft}; }}
{scope} QLabel#exportOutputPath {{ color: {home.ink}; font-size: 15px; font-weight: 800; }}
{scope} QLabel#exportSummaryBody, {scope} QLabel#exportEstimate {{ color: {plate.soft}; font-size: 14px; font-weight: 500; }}
"""


@emphasized
def export_setup_qss(t: ThemeDefinition) -> str:
    """The setup view's sheet, worked out from the theme's home colours."""
    home = home_colours(t)
    page = "QWidget#exportSetupPage"
    rules = "".join(_plate_rules(f'{page} QFrame[plate="{kind}"]', plate, home)
                    for kind, plate in (("calm", home.calm), ("work", home.work)))
    handle = mix(t.app_background, home.ink, 0.22)
    segment = f"{page} QFrame#softSegmented"
    return f"""
{page} QFrame#exportFrame, {page} QFrame#exportPreviewPanel {{ background: transparent; border: 0; }}
{page} QWidget {{ outline: 0; }}
{page} QLabel#exportPageTitle {{ background: transparent; color: {home.ink}; font-size: 25px; font-weight: 800; }}
{page} QLabel#exportPageContext, {page} QLabel#exportRendererBadge, {page} QLabel#exportRendererBadge[rendererKind="advanced"] {{
    background: transparent; color: {home.ink_window}; border: 0; padding: 0; font-size: 14px; font-weight: 500;
}}
{page} QLabel#exportSourcePill {{
    background: {home.calm.ground}; color: {home.ink}; border-radius: 13px; padding: 0 12px; min-height: 26px; max-height: 26px;
    font-size: 13px; font-weight: 700;
}}
{segment} {{ background: transparent; border: 0; }}
{segment} QPushButton, {segment} QPushButton:hover, {segment} QPushButton:focus {{
    background: transparent; color: {home.ink}; border: 0; border-radius: 10px; min-height: 36px; max-height: 36px;
    padding: 0 8px; font-size: 15px; font-weight: 800;
}}
{segment} QPushButton:hover {{ background: {mix(home.calm.ground, home.ink, 0.08)}; }}
{segment} QPushButton:checked, {segment} QPushButton:checked:hover {{ background: transparent; color: {home.chosen.ink}; padding-bottom: 3px; }}
{rules}
{page} QLabel#rangeStatus[problem="true"] {{ color: {home.ink}; font-size: 14px; font-weight: 800; }}
{page} QFrame#exportPreviewHost {{ background: {t.media}; border: 0; border-radius: 13px; }}
{page} QLabel#exportPreviewFallback {{ background: transparent; }}
{page} QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
{page} QScrollBar::handle:vertical {{ background: {handle}; border-radius: 2px; min-height: 40px; }}
{page} QScrollBar::add-line:vertical, {page} QScrollBar::sub-line:vertical {{ height: 0; }}
"""


__all__ = ["FIELD_HEIGHT", "PresetChips", "captioned", "export_setup_qss", "fit_affix", "name_well", "show_field",
           "source_is_audio_only"]
