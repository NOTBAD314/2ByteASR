"""How far a place may be taken without a person: one rule, whichever way in is used (2026-12-23)."""
import copy

import pytest

from tests.test_cut_list import look, talk, voice_check  # noqa: F401 - the fixture applies here too
from twobyteasr.studio import cut_list as cuts
from twobyteasr.studio import cut_safety as safety
from twobyteasr.studio.ai_rough_cut import (
    change_selection, merge_suggested_marks, plan_project_rough_cut, set_cue_cut_mark, set_reason_enabled,
)
from twobyteasr.studio.rough_cut_timeline import INTERVALS

SPAN = (5000, 9000)


def tune(ticked=False, doubts=("conflict",), **more):
    """The four seconds without a caption in ``talk``, as ``cut_stretches`` tells them."""
    return dict(start_ms=SPAN[0], end_ms=SPAN[1], kind="music", talk=False, ticked=ticked, doubts=list(doubts), why="听不准有没有人",
                cuts=[[5500, 8500]], shape="ends", seconds=3, edge_ms=500, sure=.5, keep=[], vad=.4, sound="疑似背景音乐") | more


def film(stretch=None, wanted=cuts.Wanted(), project=None):
    project = project or talk()
    look(project, wanted, sound=dict(mode="smart", duration_ms=30000, voices=[], candidates=[], stretches=[stretch or tune()]))
    return project


def the_tune(project):
    return next(row for row in cuts.rows_of(project) if row.start_ms == SPAN[0])


def goes(project):
    return any(a < SPAN[1] and b > SPAN[0] for a, b in plan_project_rough_cut(project).cut_ranges)


@pytest.mark.parametrize("doubt", ["conflict", "unseen", "picture", "one_track", "volume_only", "thin", "a new one"])
def test_no_bulk_way_in_ticks_what_nobody_could_tell(doubt):
    """5.png: 纯音乐 pressed as a whole took the rows that say 听不准 and 画面没看过 along."""
    project = film(tune(doubts=[doubt]))
    row = the_tune(project)
    assert row.waits and not row.cut
    cuts.set_kind(project, "music", True)
    assert cuts.decide(project, {m: True for r in cuts.rows_of(project) for m in r.members}, by="bulk") >= 1
    assert cuts.decide(project, {m: True for r in cuts.rows_of(project) for m in r.members}) >= 1      # many is never "a row"
    change_selection(project, {r["id"]: True for r in project.studio_state[INTERVALS]["records"]})
    assert not the_tune(project).cut and not goes(project)
    for level in ("less", "more"):
        film(tune(doubts=[doubt]), cuts.Wanted(level=level), project)
        assert not the_tune(project).cut and not goes(project)


def test_what_is_clear_still_goes_by_itself_and_what_is_mild_with_its_kind():
    assert the_tune(film(tune(True, ()))).cut
    project = film(tune(doubts=["edge"]))
    assert not the_tune(project).cut and not the_tune(project).waits
    cuts.set_kind(project, "music", True)
    assert goes(project)


def test_a_yes_to_one_row_is_noted_and_lasts_until_the_evidence_changes(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = film()
    key = the_tune(project).key
    assert cuts.decide(project, {key: True}) == 0
    note = project.studio_state[INTERVALS]["confirmed"][key]
    assert note["how"] == "row" and note["at"][:2] == "20" and the_tune(project).confirmed == note["at"] and goes(project)
    again = load_project(save_project(project, tmp_path / "yes.2byteproj"))
    assert the_tune(again).cut and the_tune(again).confirmed == note["at"] and goes(again)
    film(tune(), project=project)                               # the same stretch, looked at again
    assert the_tune(project).cut and the_tune(project).confirmed == note["at"]
    film(tune(vad=.9), project=project)                         # now a voice is heard in most of it
    assert not the_tune(project).cut and not the_tune(project).confirmed and not goes(project)


def test_a_yes_is_gone_once_the_row_or_its_kind_is_kept():
    project = film()
    key = the_tune(project).key
    for keep in (lambda: cuts.decide(project, {key: False}), lambda: cuts.set_kind(project, "music", False)):
        assert cuts.reshape(project, key, "keep", 2) and goes(project)
        assert project.studio_state[INTERVALS]["confirmed"][key]["how"] == "shape"
        keep()
        assert "confirmed" not in project.studio_state[INTERVALS]
        cuts.set_kind(project, "music", True)
        assert not the_tune(project).cut


def test_an_older_list_counts_only_what_every_cue_agreed_on():
    """Saved before this rule: the whole kind had been ticked, and nothing says that a person looked at the row."""
    old = tune()
    del old["doubts"]
    project = film(old)
    data = copy.deepcopy(project.studio_state[INTERVALS])
    data.pop("level")
    gap = next(g for g in data["gaps"] if g["start_ms"] == SPAN[0])
    gap["decision"] = "remove"
    project.studio_state[INTERVALS] = data
    assert not the_tune(project).cut and not goes(project)
    cuts.decide(project, {gap["id"]: True})
    assert the_tune(project).cut and goes(project)
    clear = tune(True, vad=.1)
    del clear["doubts"]
    assert the_tune(film(clear)).cut


def test_an_older_list_whose_separated_voice_was_never_proved_waits(tmp_path):
    """多剪点 used to tick a sung tune because the separated voice was empty; nobody had asked whether it worked."""
    from twobyteasr.projects.studio_project import load_project, save_project
    wanted = cuts.Wanted(level="more")
    works = film(tune(True, ("sung",), stem="quiet"), wanted)
    assert the_tune(works).cut and goes(works)
    old = film(tune(True, ("sung",)), wanted)
    next(g for g in old.studio_state[INTERVALS]["gaps"] if g["start_ms"] == SPAN[0])["decision"] = "remove"
    again = load_project(save_project(old, tmp_path / "old.2byteproj"))
    assert the_tune(again).waits and not the_tune(again).cut and not goes(again)
    assert cuts.decide(again, {the_tune(again).key: True}) == 0 and the_tune(again).cut and goes(again)
    # "Nobody there, only a room": an empty track could hide a sentence that way. A tune or silence speaks for itself.
    room = tune(True, (), kind="empty", sound="环境声", vad=0)
    assert not the_tune(film(room)).cut and the_tune(film(dict(room, stem=""))).cut
    assert the_tune(film(dict(room, sound="近静音"))).cut


def test_suggested_lines_and_kinds_switched_on_again_ask_the_same_rule():
    project = film()
    unsure = next(row for row in cuts.rows_of(project) if row.kind == "filler" and row.unsure)
    merge_suggested_marks(project, {unsure.key: "背景人声", "c5": "背景人声"})
    rows = {row.key: row for row in cuts.rows_of(project)}
    assert not rows[unsure.key].cut and rows["c5"].cut
    cuts.decide(project, {unsure.members[0]: True})
    assert next(r for r in cuts.rows_of(project) if r.key == unsure.key).cut
    set_reason_enabled(project, "口癖水话", False)
    safety.take_back(project.studio_state[INTERVALS], set(unsure.members))
    set_reason_enabled(project, "口癖水话", True)
    assert {r.key: r.cut for r in cuts.rows_of(project) if r.kind == "filler"} == {"c2": True, unsure.key: False}


def test_an_unsure_retake_is_real_speech_and_waits_at_every_strength():
    answers = {"c2": ("review", "口癖水话"), "c4": ("review", "重录废稿")}
    project = talk()
    look(project, cuts.Wanted(level="more"), answers=answers)
    assert {row.kind: row.cut for row in cuts.rows_of(project) if row.text} == {"filler": True, "redo": False}


def test_lines_drawn_through_by_hand_can_be_let_go_as_a_kind():
    project = film()
    set_cue_cut_mark(project, "c5", marked=True)
    from types import SimpleNamespace
    draft = SimpleNamespace(studio_state=project.studio_state)          # what ``edit_marks`` hands over: no captions
    cuts.set_kind(draft, "hand", False)
    assert not any(row.kind == "hand" and row.cut for row in cuts.rows_of(project))
    cuts.set_kind(draft, "hand", True)
    assert any(row.kind == "hand" and row.cut for row in cuts.rows_of(project))


def test_a_line_said_again_with_feeling_is_no_retake():
    """Marked sample H05: 「哎 这位很可爱了」「这位很可爱」, and the AI wanted the second one gone as a repeat."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    said = ["哎 这位很可爱了", "这位很可爱", "一眼就看中了", "今天我们来打", "今天我们来打这个王"]
    project = SubtitleProject(StudioMedia("talk.mp4", duration_ms=9000), cues=[
        StudioCue(f"c{i}", i * 1500, i * 1500 + 1400, text) for i, text in enumerate(said)])
    project.validate()
    look(project, cuts.Wanted(kinds=frozenset({"redo"}), level="more"), answers={"c1": ("remove", "重复上一句"), "c3": ("remove", "重录废稿")})
    assert {row.key: (row.cut, row.waits) for row in cuts.rows_of(project)} == {"c1": (False, True), "c3": (True, False)}


def test_an_outside_ai_cannot_cut_a_pause_nobody_could_tell():
    """MCP names its pauses one by one from the voice check, past the list: it asks the same rule."""
    found = [dict(candidate_id="1", review=False, audio_type="近静音"), dict(candidate_id="2", review=True, audio_type="疑似背景音乐"),
             dict(candidate_id="3", review=True, audio_type="混合声音未知"), dict(candidate_id="4", review=True, has_voice=True, audio_type="疑似背景音乐，人声检测冲突"),
             dict(candidate_id="5", readonly=True, audio_type="近静音")]
    ids = [c["candidate_id"] for c in found]
    assert safety.pauses_for_a_person(dict(candidates=found), ids) == ["3", "4", "5"]
    assert safety.pauses_for_a_person(dict(candidates=found, audio_track_id="A1"), ids) == ["2", "3", "4", "5"]


def test_a_tick_that_did_not_count_goes_with_its_list():
    """2026-12-23, second reader: after one cut the list is dropped, and its refused tick was left as a plain mark."""
    from twobyteasr.studio import cut_safety as safety
    record = dict(id='cue-2', cue_id='c2', start_ms=0, end_ms=900, decision='review', status='review', reaction=True, evidence=[], text='啊')
    data = dict(records=[record], gaps=[], media_stamp='m', level='normal')
    marks = {'c2': dict(keep=False, reason='idle')}
    assert safety.unsettled(data, marks, lambda m, cid: m.get(cid)) == (set(), {'c2'})


def test_real_lines_of_others_wait_one_by_one_and_old_gaps_without_evidence_do_not_count():
    from twobyteasr.studio import cut_safety as safety
    line = dict(id='x', cue_id='c1', start_ms=0, end_ms=900, decision='remove', status='remove', evidence=[], text='欢迎来到这座城')
    assert safety.limit(dict(line, source='background')) == safety.CONFIRM
    assert safety.limit(dict(line, source='highlights')) == safety.SUGGEST
    old = dict(gaps=[dict(id='g1', decision='remove', start_ms=0, end_ms=500), dict(id='g2', decision='keep', start_ms=600, end_ms=700)])
    assert safety.unsettled(old, {}, lambda m, cid: m.get(cid)) == ({'g1'}, set())


def test_the_answer_to_an_ai_names_the_places_that_wait():
    from twobyteasr.studio import cut_safety as safety
    rows = [dict(start_ms=61_000 * n, end_ms=61_000 * n + 2000) for n in range(1, 5)]
    assert safety.refusal([]) == '' and '4 处' in safety.refusal(rows) and '1:01–1:03' in safety.refusal(rows)
