"""剪掉多余的: one search over pauses and captions, one list, no Qt, no network (2026-12-22)."""
import copy
import json
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio import cut_list as cuts
from twobyteasr.studio.ai_rough_cut import clear_rough_cut_marks, plan_project_rough_cut, set_cue_cut_mark
from twobyteasr.studio.rough_cut_timeline import INTERVALS

TALK = [("今天我们接着打 呃", 1000, 2500), ("今天我们接着打这个王", 2700, 5000), ("嗯 那个 就是", 9000, 10000),
        ("他一出手就躲", 10200, 12500), ("前面的路已经封了", 13000, 15000), ("好我们走", 21000, 23000)]


def talk():
    project = SubtitleProject(StudioMedia("talk.mp4", duration_ms=30000), cues=[
        StudioCue(f"c{i}", a, b, text) for i, (text, a, b) in enumerate(TALK)])
    project.speakers.append(StudioSpeaker("GAME_BACKGROUND", "游戏背景声"))
    project.cues[4].speaker_id = "GAME_BACKGROUND"
    project.validate()
    return project


def heard(*extra, **more):
    """Two silences and one with music, as ``analyze_speech_pauses`` reports them: the padding is off already."""
    return dict(mode="smart", duration_ms=30000, voices=[[a, b] for _t, a, b in TALK], candidates=[
        dict(start_ms=5200, end_ms=8800, pause_ms=4000, review=False, audio_type="近静音", reason="没有持续人声"),
        dict(start_ms=15200, end_ms=20800, pause_ms=6000, review=True, audio_type="疑似背景音乐", reason="有音乐"),
        *extra], **more)


def says(answers):
    def model(messages):
        rows = json.loads(messages[-1]["content"])["candidates"]
        return {"decisions": [dict(candidate_id=r["candidate_id"], importance=.2, context_required=False,
                                   decision=answers.get(r["cue_id"], ("keep", ""))[0] if r["cue_id"] else "remove",
                                   reason=answers.get(r["cue_id"], ("", "冷场过渡"))[1] or "完整") for r in rows]}
    return model


ANSWERS = {"c0": ("remove", "重录废稿"), "c2": ("remove", "口癖水话"), "c3": ("review", "口癖水话")}


def look(project, wanted=cuts.Wanted(), answers=ANSWERS, sound=None, model=None, **options):
    from twobyteasr.studio.ai_rough_cut import analyze_cues_with_ai, compute_speaker_cut_marks
    calls = []

    def ask(snapshot, **asked):
        calls.append(asked)
        asked.pop("runtime_settings")
        return analyze_cues_with_ai(snapshot, provider=model or says(answers), runtime_settings={}, **asked)

    snapshot = cuts.capture(project, wanted)
    found = cuts.search(snapshot, project, wanted, "work", ask=ask, listen=lambda *a, **k: sound or heard(),
                        background_ids=compute_speaker_cut_marks(project) if cuts.VOICE in wanted.kinds else (), **options)
    found.calls = calls
    if found.result is not None and found.result.ok:
        cuts.take_in(project, found.result, wanted)
    return found


@pytest.fixture(autouse=True)
def voice_check(monkeypatch):
    monkeypatch.setattr(cuts, "voice_check_ready", lambda: True)


def listed(project, **options):
    return [(row.kind, row.start_ms, row.end_ms, row.cut, row.unsure) for row in cuts.rows_of(project, **options)]


def test_pauses_and_sentences_come_out_as_one_list_with_the_unsure_last():
    project = talk()
    look(project)
    assert listed(project) == [
        ("redo", 1000, 2500, True, False), ("pause", 5200, 8800, True, False), ("filler", 9000, 10000, True, False),
        ("filler", 10200, 12500, False, True), ("pause", 15200, 20800, False, True)]
    pause = cuts.rows_of(project)[1]
    assert (pause.total_ms, pause.left_ms) == (4000, 400)
    plan = plan_project_rough_cut(project)
    assert not plan.stale and not plan.blocked
    # Each end keeps what was asked for, also where the AI wanted the whole silence gone.
    assert any(a >= 5200 and b <= 10050 for a, b in plan.cut_ranges)
    assert all(not (a < 5200 and b > 5000) for a, b in plan.cut_ranges)


def test_only_the_kinds_asked_for_are_listed():
    project = talk()
    found = look(project, cuts.Wanted(kinds=frozenset({"pause"})))
    assert not found.calls                                      # nothing for the AI to do
    assert listed(project) == [("pause", 5200, 8800, True, False), ("pause", 15200, 20800, False, True)]
    look(project, cuts.Wanted(kinds=frozenset({"redo"})))
    assert listed(project) == [("redo", 1000, 2500, True, False)]
    assert all(a >= 850 and b <= 2700 for a, b in plan_project_rough_cut(project).cut_ranges)
    look(project, cuts.Wanted(kinds=frozenset({"voice"})))
    # 2026-12-23 (user, P0): what a game character or a guest says is a real line; it is listed and waits for one yes.
    assert listed(project) == [("voice", 13000, 15000, False, False)]


def test_more_takes_the_unsure_ones_too_but_never_a_voice():
    project = talk()
    sound = heard(dict(start_ms=23200, end_ms=29000, review=True, has_voice=True, audio_type="疑似背景人声或漏识别",
                       reason="有人声"))
    sound["voices"].append([23000, 29200])
    look(project, cuts.Wanted(kinds=frozenset({"pause", "redo", "filler", "voice"}), level="more"), sound=sound)
    rows = {(row.kind, row.start_ms): row for row in cuts.rows_of(project)}
    assert rows["filler", 10200].cut and rows["pause", 15200].cut
    assert rows["filler", 10200].unsure and rows["pause", 15200].unsure
    voice = [row for row in rows.values() if row.kind == "voice" and row.unsure]
    assert voice and not any(row.cut for row in voice)


def test_rows_and_kinds_are_kept_and_cut_again():
    project = talk()
    look(project)
    first = cuts.rows_of(project)
    cuts.decide(project, dict.fromkeys(first[0].members, False))
    cuts.decide(project, dict.fromkeys(first[1].members, False))
    assert [row.cut for row in cuts.rows_of(project)] == [False, False, True, False, False]
    cuts.set_kind(project, "filler", False)
    assert cuts.kind_counts(cuts.rows_of(project)) == [("pause", 2, False), ("redo", 1, False), ("filler", 2, False)]
    assert not plan_project_rough_cut(project).cut_ranges
    cuts.set_kind(project, "filler", True)                       # the same ones again, not the unsure one
    assert [row.start_ms for row in cuts.rows_of(project) if row.cut] == [9000]
    cuts.set_kind(project, "pause", True)
    assert [row.start_ms for row in cuts.rows_of(project) if row.cut] == [5200, 9000]


def test_looking_again_keeps_single_choices_and_frees_a_whole_kind():
    project = talk()
    look(project)
    rows = cuts.rows_of(project)
    cuts.decide(project, dict.fromkeys(rows[1].members, False))          # this pause is meant
    cuts.set_kind(project, "redo", False)
    look(project)
    after = {(row.kind, row.start_ms): row.cut for row in cuts.rows_of(project)}
    assert after["pause", 5200] is False and after["redo", 1000] is True


def test_a_sentence_drawn_through_by_hand_is_in_the_list_and_survives_a_search():
    project = talk()
    set_cue_cut_mark(project, "c5", marked=True)
    assert listed(project) == [("hand", 21000, 23000, True, False)]
    look(project)
    assert ("hand", 21000, 23000, True, False) in listed(project)
    cuts.decide(project, {"cue:c5": False})
    assert "c5" not in project.studio_state["rough_cut_marks"]
    assert ("hand", 21000, 23000, False, False) not in listed(project)
    assert ("hand", 21000, 23000, False, False) in listed(project, also={"c5"})
    clear_rough_cut_marks(project)
    assert not cuts.rows_of(project)


def test_without_a_key_or_a_voice_check_the_rest_is_still_found(monkeypatch):
    project = talk()
    found = look(project, has_key=False)
    assert found.notes == ["no_key"] and not found.calls
    assert [row.kind for row in cuts.rows_of(project)] == ["pause", "pause"]
    monkeypatch.setattr(cuts, "voice_check_ready", lambda: False)
    asked = []

    def listen(_project, _work, **options):
        asked.append(options["mode"])
        return heard()
    snapshot = cuts.capture(project, cuts.Wanted())
    found = cuts.search(snapshot, project, cuts.Wanted(kinds=frozenset({"pause"})), "work", listen=listen)
    assert found.notes == ["no_voice_check"] and asked == ["silence"]


def test_no_sound_at_all_still_reads_the_captions():
    def silent(*_args, **_options):
        raise ValueError("当前范围没有可分析音频")
    project = talk()
    snapshot = cuts.capture(project, cuts.Wanted())
    from twobyteasr.studio.ai_rough_cut import analyze_cues_with_ai
    found = cuts.search(snapshot, project, cuts.Wanted(), "work", listen=silent, ask=lambda snap, **asked: (
        analyze_cues_with_ai(snap, provider=says(ANSWERS), **{**asked, "runtime_settings": {}})))
    cuts.take_in(project, found.result, cuts.Wanted())
    assert found.notes == ["no_sound"]
    assert [row.kind for row in cuts.rows_of(project)] == ["redo", "filler", "filler"]


def test_unanswered_sentences_can_be_asked_once_more_without_listening_again():
    project = talk()

    def broken(_messages):
        raise RuntimeError("offline")
    found = look(project, model=broken)
    data = project.studio_state[INTERVALS]
    assert "ai_failed" in found.notes and data["failed"] == len(TALK)
    assert [row.kind for row in cuts.rows_of(project)] == ["pause", "pause"]
    snapshot = cuts.capture(project, cuts.Wanted())
    from twobyteasr.studio.ai_rough_cut import analyze_cues_with_ai
    again = cuts.search(snapshot, project, cuts.Wanted(), "work", retry=copy.deepcopy(data),
                        listen=lambda *a, **k: pytest.fail("listened twice"),
                        ask=lambda snap, **asked: analyze_cues_with_ai(
                            snap, provider=says(ANSWERS), **{**asked, "runtime_settings": {}}))
    cuts.take_in(project, again.result, cuts.Wanted())
    assert listed(project) == [
        ("redo", 1000, 2500, True, False), ("pause", 5200, 8800, True, False), ("filler", 9000, 10000, True, False),
        ("filler", 10200, 12500, False, True), ("pause", 15200, 20800, False, True)]
    assert not project.studio_state[INTERVALS]["failed"]


def test_a_pause_that_starts_in_the_middle_of_a_gap_only_takes_its_own_part():
    """Counting caption gaps, or one track by its volume, gives the plan no border of its own."""
    project = talk()
    sound = dict(mode="gaps", duration_ms=30000, voices=[], candidates=[
        dict(start_ms=5300, end_ms=8700, pause_ms=4000, review=True, audio_type="声音未知", reason="仅依据字幕空白")])
    look(project, cuts.Wanted(kinds=frozenset({"pause"}), mode="gaps", padding_s=.3), sound=sound)
    row, = cuts.rows_of(project)
    assert (row.start_ms, row.end_ms, row.unsure, row.left_ms) == (5300, 8700, True, 600)
    cuts.decide(project, dict.fromkeys(row.members, True))
    assert plan_project_rough_cut(project).cut_ranges == [(5300, 8700)]


def test_only_highlights_needs_no_ai_once_some_are_marked():
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of
    project = talk()
    wanted = cuts.Wanted(kinds=frozenset({"dull"}))
    assert not cuts.has_highlights(project) and wanted.needs_ai(False) and wanted.tightness(False) == "highlights"
    sequence_of(project).clip_candidates = [HighlightCandidate("h", "好玩", 9000, 12000, status="accepted")]
    assert cuts.has_highlights(project) and not wanted.needs_ai(True)
    found = look(project, wanted)
    assert not found.calls
    assert {row.kind for row in cuts.rows_of(project)} == {"dull"}
    assert [row.start_ms for row in cuts.rows_of(project)] == [1000, 2700, 21000]


def test_an_old_list_is_no_longer_good_after_an_edit():
    project = talk()
    look(project)
    project.cues[3].text = "改过了"
    assert plan_project_rough_cut(project).stale


def test_the_project_keeps_the_same_three_keys(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = talk()
    before = set(project.studio_state)
    look(project)
    cuts.set_kind(project, "pause", False)
    assert set(project.studio_state) - before <= {"rough_cut_marks", "rough_cut_reasons_off", INTERVALS}
    again = load_project(save_project(project, tmp_path / "cut.2byteproj"))
    assert listed(again) == listed(project)
    assert plan_project_rough_cut(again) == plan_project_rough_cut(project)
    assert SimpleNamespace(**again.studio_state[INTERVALS]).count == len(again.studio_state[INTERVALS]["records"])


def test_a_whole_passage_is_one_row_that_waits_for_a_yes():
    """「一段一段看」: the AI may want a long stretch gone; it is one row, with its silences, never cut by itself."""
    project = talk()

    def model(messages):
        asked = json.loads(messages[-1]["content"])["paragraphs"]
        return json.dumps(dict(paragraphs=[dict(p=x["p"], action="drop", ranges=[], confidence=.95, reason="机械等待，没有内容")
                                           if any("他一出手" in u[2] for u in x["units"]) else
                                           dict(p=x["p"], action="keep", ranges=[], confidence=.9, reason="有内容")
                                           for x in asked]), ensure_ascii=False)
    wanted = cuts.Wanted(extra=dict(paragraph_mode=True), level="more")
    look(project, wanted, model=model)
    rows = [row for row in cuts.rows_of(project) if row.kind == cuts.IDLE]
    assert rows and all(row.unsure and not row.cut for row in rows)
    passage = next(row for row in rows if "他一出手" in row.text)
    assert len(passage.members) > 1 and any(not key.startswith("cue:") for key in passage.members)
    before = plan_project_rough_cut(project).total_cut_ms
    cuts.set_kind(project, cuts.IDLE, True)
    assert not any(r.cut for r in cuts.rows_of(project) if r.kind==cuts.IDLE)
    assert plan_project_rough_cut(project).total_cut_ms==before
    cuts.decide(project, dict.fromkeys(passage.members, True))
    after = plan_project_rough_cut(project).total_cut_ms
    assert after - before > 2300                # the sentences and the silence between them
    again = next(row for row in cuts.rows_of(project) if row.key == passage.key)
    assert again.cut and again.members == passage.members
    cuts.set_kind(project, passage.kind, False)
    cuts.set_kind(project, passage.kind, True)
    assert not any(r.cut for r in cuts.rows_of(project) if r.paragraph)
    cuts.decide(project, dict.fromkeys(passage.members, False))
    assert plan_project_rough_cut(project).total_cut_ms == before


@pytest.mark.parametrize("word", ["不", "如果", "至少十个"])
@pytest.mark.parametrize("vote", ["review", "remove"])
def test_more_does_not_restore_a_decision_downgraded_by_safety_rules(word, vote):
    project = talk()
    project.cues[2].text = word
    wanted = cuts.Wanted(kinds=cuts.FIRST_CHOICE | {cuts.DULL}, level="more")
    look(project, wanted, answers={"c2": (vote, "口癖水话")})
    row = next(r for r in cuts.rows_of(project) if "cue:c2" in r.members)
    assert row.unsure and not row.cut
    cuts.decide(project, {"cue:c2": True})
    assert any(r.cut and "cue:c2" in r.members for r in cuts.rows_of(project))


def test_asking_once_more_leaves_every_choice_alone():
    project = talk()
    failing = lambda messages: 1 / 0
    look(project, model=failing)
    unsure = next(row for row in cuts.rows_of(project) if row.unsure and row.kind == cuts.PAUSE)
    cuts.decide(project, dict.fromkeys(unsure.members, True))
    wanted, data = cuts.Wanted(), project.studio_state[INTERVALS]
    found = cuts.search(cuts.capture(project, wanted), project, wanted, "work", retry=copy.deepcopy(data),
                        ask=lambda snap, **o: _asked(snap, o))
    cuts.take_in(project, found.result, wanted, again=True)
    rows = cuts.rows_of(project)
    assert next(row for row in rows if row.key == unsure.key).cut
    assert any(row.kind == cuts.REDO and row.cut for row in rows)


def _asked(snapshot, options):
    from twobyteasr.studio.ai_rough_cut import analyze_cues_with_ai
    options.pop("runtime_settings")
    return analyze_cues_with_ai(snapshot, provider=says(ANSWERS), runtime_settings={}, **options)


def test_unlisted_keep_is_guarded_and_legacy_keeps_stay_out_of_bulk_selection():
    project = talk()
    look(project)
    data = project.studio_state[INTERVALS]
    hidden = next(r for r in data["records"] if not r["cue_id"] and r["decision"] == "keep"
                  and not r["protected"] and r["id"] not in {g["id"] for g in data["gaps"]})
    span = hidden["start_ms"], hidden["end_ms"]
    plan = plan_project_rough_cut(project, extra_cut_ranges=[span])
    assert all(b <= span[0] or a >= span[1] for a, b in plan.cut_ranges)
    data["gaps"].append(dict(hidden))
    assert all(hidden["id"] not in row.members for row in cuts.rows_of(project))
