"""換一組精彩片段再生成一次：新片段要有自己的字幕；剪幾次都能完整回到原本的錄影。智慧修軸與重新分析也只動該動的。"""
import random

import pytest

from tests.test_highlights_make_the_cut_they_promise import after_new_analysis, lines, pick, pieces, simple
from tests.test_six_usage_fixes import _independent_project
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.studio_caption_timeline import KEY, recover_caption_words
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_timing import recommend_many

defect = lambda reason: pytest.mark.xfail(strict=True, raises=AssertionError, reason=reason)


@pytest.fixture(scope="module", autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def recording():
    """60 秒的錄影，三句字幕都有量過的逐字時間。"""
    project = _independent_project()
    project.asr_evidence = {"e": dict(text="第一句话中间一句跨越剪点", start_ms=0, end_ms=60_000)}
    assert all(heard(project).values())
    return project


def make(project, *ranges):
    command = generate_edit_command(project, [pick(f"h{number}", start, end) for number, (start, end) in enumerate(ranges)])
    command.redo()
    return command


def heard(project):
    return {cue.id: [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]] for cue in project.cues}


# ---------------------------------------------------------------- 再生成一次

LEFT_OUT = "第二次生成剪輯時，上一次沒選到的字幕不會回來：新加的精彩片段一句字幕都沒有"


@defect(LEFT_OUT)
def test_a_highlight_added_later_has_its_lines():
    """先用一段生成，覺得不錯又加一段，再按一次「生成」：第二段也要有字幕。"""
    straight = recording()
    make(straight, (9000, 13_000), (29_000, 33_000))
    assert [cue.text for cue in straight.cues] == ["第一句话", "中间一句"]
    project = recording()
    make(project, (9000, 13_000))
    make(project, (9000, 13_000), (29_000, 33_000))
    assert pieces(project) == pieces(straight)
    assert lines(project) == lines(straight)


@defect(LEFT_OUT)
def test_changing_ones_mind_gives_the_lines_of_the_new_choice(tmp_path):
    project = simple(tmp_path)
    cues = sorted(project.cues, key=lambda cue: cue.start_ms)
    first, second = (cues[2].start_ms, cues[4].end_ms), (cues[9].start_ms, cues[11].end_ms)
    make(project, first)
    make(project, second)
    assert {cue.text for cue in project.cues} >= {cues[9].text, cues[10].text, cues[11].text}


CUT_AGAIN = "一句字幕被剪掉一半後又生成了一次：返回完整錄影只拿回第一次剪剩的字（或那半句的逐字時間），後面的字永遠不見"


@pytest.mark.parametrize("cuts", [
    pytest.param([(9000, 11_000)], id="只剪一次"),
    pytest.param([(9000, 11_000), (40_000, 43_000)], id="第二次整句沒選", marks=defect(CUT_AGAIN)),
    pytest.param([(9000, 11_000), (9000, 11_500)], id="第二次放寬"),
    pytest.param([(9000, 13_000), (29_000, 33_000)], id="換到別段"),
    pytest.param([(9000, 11_000), (9000, 10_500)], id="第二次再縮短", marks=defect(CUT_AGAIN)),
    pytest.param([(9000, 11_000), (10_500, 13_000)], id="起點也改了", marks=defect(CUT_AGAIN)),
])
def test_the_whole_recording_comes_back_after_any_number_of_cuts(cuts):
    """一句、一個字的時間都不差；復原這一步又回到剪好的樣子。"""
    project = recording()
    whole, spoken = lines(project), heard(project)
    for span in cuts:
        make(project, span)
    cut, back = lines(project), restore_full_sequence_command(project)
    back.redo()
    assert lines(project) == whole and heard(project) == spoken
    back.undo()
    assert lines(project) == cut


@defect(CUT_AGAIN)
def test_trying_many_different_cuts_never_costs_a_word():
    for seed in range(20):
        rng, project = random.Random(seed), recording()
        whole = lines(project)
        for _ in range(3):
            starts = [rng.choice([9000, 10_250, 11_000, 29_500, 31_000, 43_000, 44_750, 45_500]) for _ in range(rng.randrange(1, 4))]
            command = generate_edit_command(project, [pick(f"h{number}", start, start + rng.choice([800, 1500, 4000])) for number, start in enumerate(starts)])
            if command is not None:
                command.redo()
            assert len({cue.id for cue in project.cues}) == len(project.cues)
        restore_full_sequence_command(project).redo()
        assert lines(project) == whole


@defect("沒有逐字時間、又被剪掉半句的字幕：返回完整錄影後時間仍停在剪點，回不到原本的長度")
@pytest.mark.parametrize("cut", [(8000, 11_000), (11_000, 15_000)], ids=["後半被剪", "前半被剪"])
def test_a_line_without_word_times_gets_its_length_back(cut):
    project = recording()
    project.studio_state[KEY]["instances"] = {}
    whole = lines(project)
    make(project, cut)
    restore_full_sequence_command(project).redo()
    assert lines(project) == whole


def test_a_line_that_came_back_can_still_be_moved_with_its_words():
    """回到完整錄影後再拖動字幕：每個字跟著走，不多縮也不多拉。"""
    project = recording()
    make(project, (9000, 13_000))
    restore_full_sequence_command(project).redo()
    before = heard(project)["b"]
    SetCueFieldsCommand(project, "b", {"start_ms": 30_700, "end_ms": 32_700}, "移動").redo()
    assert heard(project)["b"] == [(text, start + 700, end + 700) for text, start, end in before]


# ---------------------------------------------------------------- 重新分析

def test_two_new_highlights_at_the_same_place_leave_one_row(tmp_path):
    project = simple(tmp_path)
    after_new_analysis(project, [pick("old", 10_000, 20_000)], [pick("n1", 10_000, 19_000, status="suggested"), pick("n2", 11_000, 20_000, status="suggested"),
                                                                pick("n3", 50_000, 60_000, status="suggested")])
    assert [(item.id, item.status, item.source_in_ms) for item in sequence_of(project).clip_candidates] == [("old", "accepted", 10_000), ("n3", "suggested", 50_000)]


def test_a_decision_from_another_recording_is_not_used(tmp_path):
    project = simple(tmp_path)
    found, _ = after_new_analysis(project, [pick("old", 10_000, 20_000, status="ignored", source_path="D:/昨天.mp4")], [pick("new", 10_000, 20_000, status="suggested")])
    assert found["new"].status == "suggested" and found["old"].status == "ignored"


def test_a_choice_of_unknown_length_can_still_be_cut(tmp_path):
    """錄影長度還不知道（檔案剛接上）：片段自己寫的長度或終點就夠用。"""
    project = recording()
    project.media.duration_ms = 0
    assert generate_edit_command(project, [pick("a", 9000, 13_000)]) is not None
    assert generate_edit_command(project, [pick("a", 9000, 13_000, source_duration_ms=60_000)]) is not None


# ---------------------------------------------------------------- 智慧修軸

def measured(*rows):
    """rows：(名字, 字幕起, 字幕迄, 第一個字起, 最後一個字迄, 說話人)"""
    cues = [StudioCue(name, start, end, "甲乙", speaker) for name, start, end, _a, _b, speaker in rows]
    project = SubtitleProject(StudioMedia("x.mp4", duration_ms=60_000), cues=cues)
    project.validate()
    project.render_settings["_cue_domain"] = "timeline"
    project.studio_state[KEY] = {"version": 1, "instances": {name: dict(text="甲乙", word_alignment="exact_token_text", words=[
        dict(text="甲", char_start=0, char_end=1, start_ms=a, end_ms=(a + b) // 2, evidence_ref=""),
        dict(text="乙", char_start=1, char_end=2, start_ms=(a + b) // 2, end_ms=b, evidence_ref="")]) for name, _s, _e, a, b, _who in rows}}
    return project


def fitted(project, *ids):
    report = recommend_many(project, ids or None)
    found = {item.cue_id: (item.current_start if item.recommended_start is None else item.recommended_start,
                           item.current_end if item.recommended_end is None else item.recommended_end) for item in report.recommendations if item.changed}
    return found, report.skipped


def test_a_line_starts_with_its_first_word_and_ends_a_moment_after_the_last():
    found, skipped = fitted(measured(("a", 300, 1500, 0, 900, "S1"), ("b", 5000, 7000, 5400, 6000, "S1")))
    assert found == {"a": (0, 1020), "b": (5400, 6120)} and skipped == []


@pytest.mark.parametrize("off, moved", [(1999, True), (2000, True), (2001, False)])
def test_words_far_from_the_line_do_not_pull_it_away(off, moved):
    found, _ = fitted(measured(("a", 10_000, 14_000, 10_000 + off, 13_000, "S1")))
    assert found["a"] == (10_000 + off if moved else 10_000, 13_120)
    found, _ = fitted(measured(("a", 10_000, 14_000, 10_000, 14_000 - off - 120, "S1")))
    assert found.get("a", (10_000, 14_000)) == (10_000, 14_000 - off if moved else 14_000)


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
def test_a_longer_line_never_covers_the_next_one_of_the_same_person(order):
    """字幕在清單裡的先後不影響結果；別人的字幕可以同時出現。"""
    project = measured(("a", 1000, 2000, 1000, 2500, "S1"), ("b", 2100, 3000, 2050, 2800, "S1"), ("c", 2200, 3500, 2000, 3000, "S2"))
    project.cues = [project.cues[index] for index in order]
    found, _ = fitted(project)
    assert found == {"a": (1000, 2100), "b": (2100, 2920), "c": (2000, 3120)}


def test_only_the_chosen_lines_are_fitted():
    found, _ = fitted(measured(("a", 1000, 2000, 1200, 1800, "S1"), ("b", 3000, 4000, 3200, 3800, "S1")), "b")
    assert set(found) == {"b"}


# ---------------------------------------------------------------- 舊工程裡遺失的逐字時間

@pytest.mark.parametrize("odd", [0, 1], ids=["每個字都對得上", "有一個字被改過時間"])
def test_missing_words_come_back_on_the_clock_of_the_lines_around_them(odd):
    """片頭加了五秒：旁邊的字幕說明整段往後移了五秒，遺失逐字時間的那句也要照這個時間找回來。"""
    texts = {"a": "甲乙丙丁", "b": "戊己庚辛"}
    evidence, cues, receipts = {}, [], {}
    for number, (name, text) in enumerate(texts.items()):
        start = 1000 + number * 3000
        tokens = [dict(text=letter, start_ms=start + at * 300 + at, end_ms=start + (at + 1) * 300) for at, letter in enumerate(text)]
        evidence[f"segment:{number}"] = dict(text=text, start_ms=start, end_ms=start + 1200, final_timing_owner="FireRed", caption_arbitration=dict(acoustic_words=tokens), words=[])
        cues.append(StudioCue(name, start + 5000, start + 6200, text, "S1", evidence_refs=[f"segment:{number}"]))
        words = [dict(text=t["text"], char_start=at, char_end=at + 1, start_ms=t["start_ms"] + 5000, end_ms=t["end_ms"] + 5000, evidence_ref=f"segment:{number}") for at, t in enumerate(tokens)]
        receipts[name] = dict(text=text, words=words, word_alignment="exact_token_text", evidence_refs=[f"segment:{number}"])
    wanted = [(word["text"], word["start_ms"], word["end_ms"]) for word in receipts["b"]["words"]]
    for at in range(odd):
        receipts["a"]["words"][at]["start_ms"] -= 40
        receipts["a"]["words"][at]["end_ms"] -= 40
    receipts["b"].update(words=[], word_alignment="exact_text_not_unique")
    project = SubtitleProject(StudioMedia("x.mp4", duration_ms=60_000), cues=cues, asr_evidence=evidence)
    project.validate()
    project.render_settings["_cue_domain"] = "timeline"
    project.studio_state[KEY] = {"version": 1, "instances": receipts}
    assert recover_caption_words(project) == 1
    assert heard(project)["b"] == wanted
    kept = project.studio_state[KEY]["instances"]["b"]["word_recovery"]
    assert kept["clock_offset_ms"] == 5000 and kept["previous_alignment"] == "exact_text_not_unique"
    assert recover_caption_words(project) == 0
