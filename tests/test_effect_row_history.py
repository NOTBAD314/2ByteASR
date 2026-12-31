"""18513c02: does the clip stack row's own slider/number follow a parameter change, undo and redo?"""
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QLabel, QPushButton
from PySide6.QtTest import QTest
from tests.test_w2b_effects_render_and_drag import app, sample, select, studio, wait_for  # noqa: F401
from twobyteasr.studio.effects_library_ui import Target, clip_for, entries, edit_entry, apply_preset, EffectsLibrary
from twobyteasr.playback.video_effects_catalog import CATALOG
from twobyteasr.timeline.studio_media_commands import media_graph_command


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


def test_an_effect_that_fades_can_be_changed(studio):
    """Its keys lie in the clip's own time (the AI's fades, the keyframe rows): the panel shows how strong it gets."""
    page = studio; browser = page.effects_library
    target = Target('V2', 'red-1')
    clip = clip_for(page.project, target)[1]
    start, length = clip.source_in_ms, clip.source_out_ms - clip.source_in_ms
    fade = [[start, 0., 'linear'], [start + length//2, .8, 'linear']]
    page.undo_stack.push(media_graph_command(page.project, 'fade', lambda working: clip_for(working, target)[1].effects.update(
        fxStack=[dict(id='mono', params={'mix': .8, 'amount': 1.}, keyframes={}, instance='ai', source_keys={'mix': fade})])))
    select(page, target)
    wait_for(lambda: browser.target == target and browser.identity == 'ai')

    def keys():
        return entries(page.project, target)[0]['source_keys'].get('mix')

    def at(phase):
        page.timeline.playhead_ms = clip.timeline_in_ms + round(phase*(clip.timeline_out_ms - clip.timeline_in_ms))
        browser.refresh_form()
        return browser.scroll.form.findChild(QDoubleSpinBox, 'fxParam_mix'), browser.scroll.form.findChild(QPushButton, 'fxKey_mix')
    number, button = at(.25)
    assert number.value() == .8 and button.text() == '◇'
    number.setValue(.4); number.editingFinished.emit()
    assert [key[:2] for key in keys()] == [[start, 0.], [start + length//2, .4]]
    number, button = at(.5)
    assert number.value() == .4 and button.text() == '◆'
    number, button = at(.25)
    button.click()                                      # nothing typed: what is seen there stays as it is
    assert [key[1] for key in keys()] == [0., pytest.approx(.2, abs=.01), .4] and at(.25)[1].text() == '◆'
    at(.25)[1].customContextMenuRequested.emit(QPoint())
    assert len(keys()) == 2
    number, button = at(1.)
    number.blockSignals(True); number.setValue(.1); number.blockSignals(False)
    button.click()
    assert keys()[-1][1] == .1 and keys()[-1][0] in range(start + length - 2, start + length)
