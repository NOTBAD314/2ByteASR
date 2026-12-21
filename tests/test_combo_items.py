"""A dropdown's choice is switched on and off without a Python wrapper of the item (2026-12-20, native crash)."""
import gc
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re
from pathlib import Path

from PySide6.QtGui import QStandardItem
from PySide6.QtWidgets import QApplication, QComboBox

from twobyteasr.design.combo_items import choice_enabled, set_choice_enabled


def _combo():
    QApplication.instance() or QApplication([])
    combo = QComboBox()
    for name in ("one", "two", "three"):
        combo.addItem(name, name)
    return combo


def test_a_choice_goes_off_and_on_again():
    combo = _combo()
    plain = combo.model().flags(combo.model().index(1, 0))
    assert all(choice_enabled(combo, row) for row in range(3))
    set_choice_enabled(combo, 1, False)
    assert [choice_enabled(combo, row) for row in range(3)] == [True, False, True]
    assert combo.model().item(1).isEnabled() is False       # the model says the same to code that asks it
    set_choice_enabled(combo, 1, True)
    assert combo.model().flags(combo.model().index(1, 0)) == plain
    assert [combo.itemText(row) for row in range(3)] == ["one", "two", "three"] and combo.itemData(1) == "two"


def test_the_model_tells_only_about_a_change():
    combo, told = _combo(), []
    combo.model().dataChanged.connect(lambda *_args: told.append(1))
    set_choice_enabled(combo, 0, True)
    assert told == []
    set_choice_enabled(combo, 0, False)
    set_choice_enabled(combo, 0, False)
    assert len(told) == 1


def test_a_row_that_is_not_there_is_left_alone():
    combo = _combo()
    set_choice_enabled(combo, 9, False)
    assert not choice_enabled(combo, 9)


def test_no_item_stays_behind_when_the_list_is_filled_again():
    combo = _combo()
    gc.collect()
    before = sum(type(thing) is QStandardItem for thing in gc.get_objects())
    set_choice_enabled(combo, 1, False)
    combo.clear()
    assert sum(type(thing) is QStandardItem for thing in gc.get_objects()) == before


def test_the_program_never_takes_hold_of_a_dropdowns_item():
    """``combo.model().item(...)`` is how the wrapper of a deleted item came to stand where an event should be."""
    root = Path(__file__).resolve().parents[1] / "twobyteasr"
    found = [f"{path.relative_to(root)}:{number}" for path in root.rglob("*.py") if "acceptance" not in path.parts
             for number, line in enumerate(path.read_text("utf-8").splitlines(), 1)
             if re.search(r"\.model\(\)\.item\(", line) and path.name != "combo_items.py"]
    assert found == []
