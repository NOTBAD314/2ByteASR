"""Separate the operator's tick choices from the authority to change a locked cue."""
import pytest

from tests import test_replace_next_leaves_unticked_captions_alone as cases
from tests.test_batch_replace_locked_tracks import studio, app, _await, _ready, _find
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.mark.parametrize("run", [
    cases.test_the_unticked_caption_is_passed_over,
    cases.test_stepping_to_the_end_changes_every_ticked_caption_and_no_other,
    cases.test_undo_brings_the_caption_back_and_leaves_the_ticks,
    cases.test_a_new_replacement_text_keeps_the_ticks,
    cases.test_replacing_the_ticked_ones_leaves_the_others_unticked_when_the_new_words_hold_the_old,
    cases.test_replacing_while_the_list_is_being_made_again_keeps_the_ticks,
    cases.test_replacing_the_ticked_ones_again_does_not_take_the_others,
])
def test_each_original_action_on_an_editable_document(studio, run):
    page, dialog = studio(locked_cue_ids=[])
    dialog.lock_box.setChecked(False)
    assert _find(dialog, "迪莫", "迪摩") == set(cases.CUES)
    run((page, dialog))


def test_two_matches_after_a_real_text_transaction(studio):
    page, dialog = studio(locked_cue_ids=[])
    page.undo_stack.push(SetCueFieldsCommand(page.project, "locked_cue", {"text": "迪莫和迪莫"}, "改字"))
    dialog.lock_box.setChecked(False)
    assert _find(dialog, "迪莫", "迪摩") == set(cases.CUES)
    cases.tick(dialog, "free")
    cases.step(page, dialog)
    assert cases.texts(page)["locked_cue"] == "迪摩和迪莫"
    cases.step(page, dialog)
    assert cases.texts(page)["locked_cue"] == "迪摩和迪摩"
    assert cases.replaced(page) == {"locked_cue"}


def test_a_checked_but_locked_hit_cannot_change_the_project(studio):
    page, dialog = studio()
    dialog.lock_box.setChecked(False)
    assert _find(dialog, "迪莫", "迪摩") == set(cases.CUES)
    cases.tick(dialog, "free", "track_a", "track_b")
    initial = (page.undo_stack.count(), page.undo_stack.index(), cases.texts(page))
    dialog._do_replace_next()
    _await(lambda: _ready(dialog))
    assert initial == (page.undo_stack.count(), page.undo_stack.index(), cases.texts(page))
    assert page.project.studio_state["locked_cue_ids"] == ["locked_cue"]
