"""Whether a choice of a combo box can be picked, without taking hold of the item.

2026-12-20: ``combo.model().item(row)`` hands Python a wrapper of an item that Qt owns. ``combo.clear()``
deletes the item, but the wrapper stays in PySide's table under the old address. The next small thing Qt
puts there, usually a posted layout event, then reaches the application's event filter as a
``QStandardItem`` and the program ends (0xC0000005, in two of four runs of the export page in a real
window). The model keeps the same state under ``UserRole - 1``, and an index is gone after the call.
"""
from __future__ import annotations

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QComboBox

_FLAGS = int(Qt.ItemDataRole.UserRole) - 1      # where QStandardItem keeps its flags


def _index(combo: QComboBox, row: int) -> QModelIndex:
    return combo.model().index(row, combo.modelColumn(), combo.rootModelIndex())


def choice_enabled(combo: QComboBox, row: int) -> bool:
    return bool(combo.model().flags(_index(combo, row)) & Qt.ItemFlag.ItemIsEnabled)


def set_choice_enabled(combo: QComboBox, row: int, enabled: bool) -> None:
    index = _index(combo, row)
    if not index.isValid() or choice_enabled(combo, row) == bool(enabled):
        return
    flags = combo.model().flags(index)
    flags = flags | Qt.ItemFlag.ItemIsEnabled if enabled else flags & ~Qt.ItemFlag.ItemIsEnabled
    combo.model().setData(index, flags.value, _FLAGS)


__all__ = ["choice_enabled", "set_choice_enabled"]
