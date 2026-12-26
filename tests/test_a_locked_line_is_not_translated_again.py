"""鎖定的字幕（單句鎖定，或整條軌道鎖定）按「重翻此句」時：不送出、不改字，也不多一步復原。"""
import copy

import pytest

from tests.test_bilingual_cuelist import _MockProvider
from tests.test_one_line_can_be_translated_again import NEW, page, translations  # noqa: F401 - 同一個工程與畫面替身
from twobyteasr.studio.translation_actions import retranslate_cue


def nothing(project):
    pass


def the_line(project):
    project.studio_state.setdefault("caption_timeline", {"version": 1}).setdefault("instances", {}).setdefault("c1", {})["locked"] = True


def the_line_in_the_list(project):
    """單句鎖定有兩種記號：多數功能看這份名單，斷句看上面那種。兩種都要算鎖定。"""
    project.studio_state["locked_cue_ids"] = ["c1"]


def the_track(project):
    project.studio_state["locked_speakers"] = [next(cue.speaker_id for cue in project.cues if cue.id == "c1")]


GAP = pytest.mark.xfail(strict=True, reason="產品缺陷：單句重翻沒有檢查鎖定，鎖定的字幕照樣送出並改掉譯文")


@pytest.mark.parametrize("lock, changes", [(nothing, True), pytest.param(the_line, False, marks=GAP),
                                          pytest.param(the_line_in_the_list, False, marks=GAP), pytest.param(the_track, False, marks=GAP)])
def test_only_a_line_that_is_not_locked_is_translated_again(page, lock, changes):  # noqa: F811
    lock(page.project)
    before, provider = copy.deepcopy(translations(page.project)), _MockProvider({"c1": NEW})
    retranslate_cue(page, "c1", provider=provider, sync=True)
    assert translations(page.project) == ({**before, "c1": NEW} if changes else before)
    assert bool(provider.requested_ids) is changes and page.undo_stack.count() == int(changes)
