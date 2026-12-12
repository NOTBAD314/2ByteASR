"""2026-12-04 (user's pick D): 动效 is a stage, what the selection already carries, and a shelf.

画面效果 lists the clip's effects one per row (switch off, reorder, the main value on the row,
copy to the track); 过渡 works on one cut point (one click changes its transition, its length,
every other cut point); 字幕动效 plays the tile under the pointer on the cue's own words
without applying it. Each half's tab counts what the selection carries.
"""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox

from twobyteasr.playback import video_effects_engine as engine
from twobyteasr.studio.effects_library_ui import (ROLE, Target, clip_for, entries, seam_record, seam_targets)
from twobyteasr.timeline.studio_transitions import KEY

from .test_w2b_effects_render_and_drag import app, sample, select, studio, wait_for  # noqa: F401  (fixtures)


def click_card(browser, key):
    """A real click on the shelf card of ``key`` (the search box narrows the shelf to it)."""
    browser.query.setText(key)
    item = next(browser.cards.item(row) for row in range(browser.cards.count()) if browser.cards.item(row).data(ROLE) == key)
    browser.cards.scrollToItem(item); QApplication.processEvents()
    browser._last_click = ('', 0.)          # a test clicks faster than a person; this is not a double click
    QTest.mouseClick(browser.cards.viewport(), Qt.LeftButton, pos=browser.cards.visualItemRect(item).center())
    browser.query.setText('')


def test_the_clip_stack_adds_with_one_click_switches_off_reorders_and_copies(studio):
    page = studio; browser = page.effects_library
    target = Target('V2', 'red-1')
    select(page, target)
    wait_for(lambda: browser.target == target)
    assert not browser.stack.rows and browser.empty.isHidden()       # 2026-12-06: no "还没有效果" line
    baseline = page.undo_stack.index()
    for key in ('jpeg_glitch', 'vhs', 'film_grain'):
        click_card(browser, key)
    stack = entries(page.project, target)
    assert [entry['id'] for entry in stack] == ['jpeg_glitch', 'vhs', 'film_grain']
    assert page.undo_stack.index() == baseline + 3 and browser.empty.isHidden()
    assert [row.identity for row in browser.stack.rows] == [entry['instance'] for entry in stack]
    assert browser.identity == stack[-1]['instance']                     # the new one is the open row
    assert not browser.stack.rows[-1].more.isHidden() and browser.stack.rows[0].more.isHidden()

    # The eye switches one effect off without removing it; the renderer skips it.
    browser.stack.rows[1].eye.click()
    stack = entries(page.project, target)
    assert [entry.get('enabled', True) for entry in stack] == [True, False, True]
    clip = clip_for(page.project, target)[1]
    staged = engine.stage_effects(clip.effects, (clip.timeline_in_ms, clip.timeline_out_ms), [], {}, 1000)
    assert [entry['id'] for entry in staged['catalog']['stack']] == ['jpeg_glitch', 'film_grain']
    browser.stack.rows[1].eye.click()
    assert 'enabled' not in entries(page.project, target)[1]             # back on: nothing extra is stored

    # Dragging a row's grip ends in ``moved``; the first row is computed first.
    browser.stack.moved.emit(stack[2]['instance'], 0)
    assert [entry['id'] for entry in entries(page.project, target)] == ['film_grain', 'jpeg_glitch', 'vhs']
    QApplication.processEvents()                     # the history stack rebinds the panels on the next GUI turn

    # The row's own slider is the effect's main value: one undo step when the handle is let go.
    row = browser.stack.rows[1]
    slider = row.middle.itemAt(0).widget()
    steps = page.undo_stack.index()
    slider.setValue(250)
    assert page.undo_stack.index() == steps                              # dragging: only the stage follows
    slider.sliderReleased.emit()
    changed = entries(page.project, target)[1]
    assert page.undo_stack.index() == steps + 1 and abs(changed['params']['amount'] - .25) < .01

    # 「复制到同轨其他片段」: the other clips of the track get the same effects, as one undo step.
    browser.copy_button.click()
    for other in ('blue', 'red-2'):
        copied = entries(page.project, Target('V2', other))
        assert [entry['id'] for entry in copied] == ['film_grain', 'jpeg_glitch', 'vhs']
        assert not {entry['instance'] for entry in copied} & {entry['instance'] for entry in entries(page.project, target)}
    page.undo_stack.undo()
    assert not entries(page.project, Target('V2', 'blue')) and len(entries(page.project, target)) == 3

    # × removes one; the tab counts what the clip carries.
    browser.stack.rows[0].close.click()
    assert [entry['id'] for entry in entries(page.project, target)] == ['jpeg_glitch', 'vhs']
    wait_for(lambda: page.motion_page.counts[1].text() == '2' and not page.motion_page.counts[1].isHidden(), 3,
             lambda: ([badge.text() for badge in page.motion_page.counts], page.timeline.selected_video_clip_id,
                      page.timeline.selected_segment_ids, page.motion_page._wired, page.motion_page.isVisible()))
    assert [button.text() for button in page.motion_page.segments] == ['字幕动效', '画面效果', '过渡']
    # Picking another clip on the timeline keeps this half open and shows that clip's effects.
    select(page, Target('V2', 'blue'))
    assert browser.isVisible() and browser.target == Target('V2', 'blue') and not browser.stack.rows


def test_the_cut_point_changes_its_transition_with_one_click_and_shares_it(studio):
    page = studio; browser = page.effects_library
    first, second = seam_targets(page.project)
    assert (first.clip, first.right, second.clip, second.right) == ('red-1', 'blue', 'blue', 'red-2')
    page._seek(2.9); wait_for(lambda: page.timeline.playhead_ms == 2900)
    page.motion_page.segments[2].click()
    assert browser.kind == 'transition' and browser.target == first      # the cut point nearest the playhead
    assert browser.edit.isHidden() and browser.empty.isHidden() and browser.seam_count.text() == '1 / 2'

    click_card(browser, 'impact_push')
    record = seam_record(page.project, first)
    assert record['look']['id'] == 'impact_push' and not browser.edit.isHidden() and browser.empty.isHidden()
    assert browser.cards.currentItem().data(ROLE) == 'impact_push'       # the ringed card is the one in use

    seconds = browser.edit.findChild(QDoubleSpinBox, 'fxSeamDuration')
    seconds.setValue(.8); seconds.editingFinished.emit()
    record = seam_record(page.project, first)
    assert record['duration_ms'] == 800 and record['look']['id'] == 'impact_push'

    click_card(browser, 'impact_whip')                                   # another card replaces the look, not the length
    record = seam_record(page.project, first)
    assert record['look']['id'] == 'impact_whip' and record['duration_ms'] == 800
    assert sum(row.get('edge') == 'seam' for row in page.project.studio_state[KEY]) == 1

    browser.seam_all_button.click()
    other = seam_record(page.project, second)
    assert other['look'] == record['look'] and other['duration_ms'] == 800
    wait_for(lambda: page.motion_page.counts[2].text() == '2')

    browser.step_seam(1)
    assert browser.target == second and browser.seam_count.text() == '2 / 2'
    assert page.timeline.selected_transition_id == other['id']
    # A clip picked on the timeline does not take the 过渡 half away from its cut point.
    select(page, Target('V2', 'red-2'))
    assert browser.target is not None and browser.target.right

    browser.remove_seam(seam_record(page.project, browser.target)['id'])
    assert seam_record(page.project, second) is None and seam_record(page.project, first) is not None
    page.motion_page.segments[1].click()
    assert browser.kind == 'effect' and browser.target == Target('V2', 'red-2') and browser.cut_row.isHidden()


def test_a_caption_tile_under_the_pointer_plays_on_the_stage_without_being_applied(studio):
    page = studio
    page.select_cue('c1')
    page.motion_page.segments[0].click()
    inspector, sample_stage = page.motion_inspector, page.motion_sample
    wait_for(lambda: ('entry', 'drop_in') in inspector._cards and sample_stage.snapshot is not None)
    # 2026-12-04 (user): no title rows; 「更多预设」 is the stage's top-corner button.
    assert sample_stage.replay_button is not None and sample_stage.more_button is page.motion_library_button
    assert page.motion_library_button.parent() is sample_stage and not hasattr(page, 'motion_section_note')
    assert page.motion_status.isHidden()                                 # no 「选择预设或调整参数即生效」 line

    def stored():
        return dict(page.project.effects), [cue.effect_id for cue in page.project.cues], page.undo_stack.index()
    before = stored()
    inspector._cards['entry', 'drop_in'].hovered.emit(True)
    wait_for(lambda: inspector.workflow.trying == ('entry', 'drop_in'))
    assert '落下' in sample_stage.tag and sample_stage.focus[0] == 0 and sample_stage.focus[1] < 1400
    assert sample_stage.snapshot.text == '转场效果验收' and stored() == before        # this cue's words; nothing applied
    inspector._cards['entry', 'drop_in'].hovered.emit(False)
    wait_for(lambda: inspector.workflow.trying is None)
    assert sample_stage.tag == '' and sample_stage.focus is None and stored() == before

    inspector._cards['entry', 'drop_in'].click()
    assert inspector.selected('entry') == 'drop_in' and stored() != before
    assert sample_stage.tag == ''
    wait_for(lambda: page.motion_page.counts[0].text() == '1' and not page.motion_page.counts[0].isHidden())


def test_strength_is_a_number_dragged_left_and_right(studio):
    """2026-12-04 (user): 强度 is a slider of 20%–200%; the three old names still read and store."""
    from twobyteasr.caption_style.effect_dsl import validate_effect
    from twobyteasr.caption_style.studio_style_controller import strength_data
    page = studio
    page.select_cue('c1')
    page.motion_page.segments[0].click()
    inspector = page.motion_inspector
    wait_for(lambda: ('entry', 'drop_in') in inspector._cards)
    inspector._cards['entry', 'drop_in'].click()
    assert inspector.strength_spin.value() == 100 and strength_data(page) == 'medium'
    effect_id = next(cue.effect_id for cue in page.project.cues if cue.id == 'c1')
    steps = page.undo_stack.index()
    inspector.strength_slider.sliderPressed.emit()
    for value in (110, 125, 137):
        inspector.strength_slider.setValue(value)
    inspector.strength_slider.sliderReleased.emit()
    assert inspector.strength_spin.value() == 137 and strength_data(page) == 1.37
    wait_for(lambda: page.project.effects[next(cue.effect_id for cue in page.project.cues if cue.id == 'c1')]['entry']['strength'] == 1.37)
    assert page.undo_stack.index() - steps <= 1                          # one drag, one undo step
    inspector.strength_spin.setValue(72)                                 # a preset factor is stored by its name
    wait_for(lambda: page.project.effects[next(cue.effect_id for cue in page.project.cues if cue.id == 'c1')]['entry']['strength'] == 'low')
    assert validate_effect({'entry': {'type': 'fade', 'strength': 1.5}})['entry']['strength'] == 1.5
    assert validate_effect({'entry': {'type': 'fade', 'strength': 9}})['entry']['strength'] == 2.0
    assert validate_effect({'entry': {'type': 'fade', 'strength': 'high'}})['entry']['strength'] == 'high'
    assert effect_id
