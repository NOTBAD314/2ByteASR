"""18513c02: does the clip stack row's own slider/number follow a parameter change, undo and redo?"""
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtTest import QTest
from tests.test_w2b_effects_render_and_drag import app, sample, select, studio, wait_for  # noqa: F401
from twobyteasr.studio.effects_library_ui import Target, entries, edit_entry, apply_preset, EffectsLibrary
from twobyteasr.playback.video_effects_catalog import CATALOG


def shown(browser):
    QApplication.processEvents(); QTest.qWait(60); QApplication.processEvents()
    row = browser.stack.rows[0]
    label = row.findChild(QLabel, 'fxValue')
    return label.text() if label is not None else None


def test_row_number_follows(studio):
    page = studio; browser = page.effects_library
    target = Target('V2', 'red-1')
    select(page, target)
    wait_for(lambda: browser.target == target)
    preset = next(p for p in CATALOG.values() if p.kind != 'transition' and (f := EffectsLibrary._main_field(p)) is not None and f.key == 'amount')
    identity = apply_preset(page, preset, target)
    start = shown(browser)
    edit_entry(page, target, identity, 'amount', 0.9)
    after_edit = shown(browser)
    stored = entries(page.project, target)[0]['params']['amount']
    page.undo_stack.undo()
    after_undo = shown(browser)
    stored_undo = entries(page.project, target)[0]['params']['amount']
    assert after_edit != start, 'row number did not follow the parameter edit'
    assert after_undo == start, 'row number did not follow undo'
    page.undo_stack.redo()
    assert shown(browser)==after_edit
    assert stored_undo!=stored
