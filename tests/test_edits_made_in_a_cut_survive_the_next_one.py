"""剪輯裡改過的字幕：再生成一次、回到完整錄影，改的還在，沒改的跟直接從整段錄影剪出來一樣；每一步都能復原、重做。"""
import copy
import json
import random
from dataclasses import asdict

import pytest

from tests.test_highlights_make_the_cut_they_promise import lines, pick, pieces
from tests.test_making_the_cut_again_brings_the_right_lines import heard, recording
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.timeline.studio_caption_timeline import KEY, STASH_KEY
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
from twobyteasr.timeline.studio_commands import (
    EditCueIntervalsCommand, SetCueFieldsCommand, delete_cues_command, merge_cues_command, split_cue_command,
)
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.timeline_cue_gesture import CueInterval

FIRST, SECOND, THIRD = (10_000, 12_000, "第一句话", "S01"), (30_000, 32_000, "中间一句", "S01"), (44_000, 46_000, "跨越剪点", "S01")


@pytest.fixture(scope="module", autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


class Desk:
    """記住每一步前後的樣子，最後一路復原、再一路重做。"""

    def __init__(self, project):
        self.project, self.done = project, []

    def state(self):
        rows = [asdict(cue) for cue in self.project.cues]
        for row in rows:
            row.pop("appearance_generation")                 # 只是「要重畫」的計數
        stash = copy.deepcopy(self.project.studio_state.get(STASH_KEY))
        return rows, heard(self.project), pieces(self.project), stash

    def do(self, command):
        before = self.state()
        command.redo()
        self.done.append((command, before, self.state()))
        assert len({cue.id for cue in self.project.cues}) == len(self.project.cues)
        self.project.validate()

    def cut(self, *ranges, **more):
        self.do(generate_edit_command(self.project, [pick(f"h{number}", *span) for number, span in enumerate(ranges)], **more))

    def back(self, **more):
        self.do(restore_full_sequence_command(self.project, **more))

    def write(self, cue_id, **fields):
        self.do(SetCueFieldsCommand(self.project, cue_id, fields, "改"))

    def put(self, cue_id, start, end):
        self.do(EditCueIntervalsCommand(self.project, {cue_id: CueInterval(start, end, "S01")}))

    def cue(self, cue_id):
        return next(cue for cue in self.project.cues if cue.id == cue_id)

    def walk(self):
        for command, before, after in reversed(self.done):
            assert self.state() == after
            command.undo()
            assert self.state() == before
        for command, _before, after in self.done:
            command.redo()
            assert self.state() == after


@pytest.fixture
def desk():
    made = Desk(recording())
    yield made
    made.walk()


# ---------------------------------------------------------------- 沒改過的

def test_any_number_of_cuts_gives_what_one_cut_gives():
    """有逐字時間和沒有的都一樣：文字、時間、逐字時間、待檢查標記。"""
    def seen(project):
        review = {cue.id: project.studio_state[KEY]["instances"][cue.id].get("needs_review") for cue in project.cues}
        spoken = heard(project)
        return sorted((cue.start_ms, cue.end_ms, cue.text, spoken[cue.id], str(review[cue.id])) for cue in project.cues)

    for seed in range(25):
        rng, project = random.Random(seed), recording()
        project.studio_state[KEY]["instances"][rng.choice("abc")] = {}
        whole, start = copy.deepcopy(project), lines(project)
        for _ in range(3):
            spans = [(at, at + rng.choice([700, 1500, 4000])) for at in (rng.randrange(8000, 46_000, 250) for _ in range(rng.randrange(1, 4)))]
            picked, direct = [pick(f"h{number}", *span) for number, span in enumerate(spans)], copy.deepcopy(whole)
            again, once = generate_edit_command(project, picked), generate_edit_command(direct, picked)
            if again is None:
                continue
            again.redo()
            once.redo()
            assert seen(project) == seen(direct), (seed, spans)
            assert again.left_out_captions == once.left_out_captions
        restore_full_sequence_command(project).redo()
        assert lines(project) == start and STASH_KEY not in project.studio_state
        assert restore_full_sequence_command(project) is None


def test_a_saved_cut_still_knows_the_whole_recording():
    project = recording()
    whole, spoken = lines(project), heard(project)
    for span in ((9000, 11_000), (9000, 10_500)):
        generate_edit_command(project, [pick("h", *span)]).redo()
    opened = SubtitleProject.from_dict(json.loads(json.dumps(project.to_dict(), ensure_ascii=False)))
    restore_full_sequence_command(opened).redo()
    assert lines(opened) == whole and heard(opened) == spoken


def test_a_cut_saved_by_an_older_version_gets_its_words_back():
    """舊版剪兩次會留下兩筆同一句字幕：第一筆是整句，第二筆只剩半句。"""
    project = recording()
    whole, spoken = lines(project), heard(project)
    half = dict(asdict(project.cues[0]), start_ms=1000, end_ms=2000, text="第一")
    receipts = copy.deepcopy(project.studio_state[KEY]["instances"])
    path = generate_and_find_path(project)
    short = dict(receipts["a"], text="第一", words=[dict(word, start_ms=word["start_ms"] - 9000, end_ms=word["end_ms"] - 9000)
                                                  for word in receipts["a"]["words"][:2]])
    project.studio_state[STASH_KEY]["entries"] = [
        dict(cue=asdict(cue), receipt=receipts[cue.id], parts=["a"] if cue.id == "a" else [],
             anchor=dict(source_path=path, source_start_ms=cue.start_ms, source_end_ms=cue.end_ms)) for cue in recording().cues
    ] + [dict(cue=half, receipt=short, parts=["a"], anchor=dict(source_path=path, source_start_ms=10_000, source_end_ms=11_000))]
    restore_full_sequence_command(project).redo()
    assert lines(project) == whole and heard(project) == spoken


def generate_and_find_path(project):
    generate_edit_command(project, [pick("h", 9000, 10_500)]).redo()
    return project.studio_state[STASH_KEY]["entries"][0]["anchor"]["source_path"]


# ---------------------------------------------------------------- 改過半句

def test_a_corrected_half_stays_and_is_part_of_the_whole_line_later(desk):
    desk.cut((9000, 11_000))
    desk.write("a", text="弟一")
    desk.cut((9000, 11_000), (29_000, 33_000))
    assert lines(desk.project) == [(1000, 2000, "弟一", "S01"), (3000, 5000, "中间一句", "S01")]
    desk.cut((9000, 13_000))
    assert lines(desk.project) == [(1000, 3000, "弟一句话", "S01")]
    desk.back()
    assert lines(desk.project) == [(10_000, 12_000, "弟一句话", "S01"), SECOND, THIRD]
    assert heard(desk.project)["a"][-2:] == [("句", 11_000, 11_500), ("话", 11_500, 12_000)]


def test_both_corrected_halves_go_into_the_line(desk):
    desk.cut((11_000, 13_000), (9000, 11_000))
    late, early = sorted(desk.project.cues, key=lambda cue: cue.start_ms)
    assert (late.text, early.text) == ("句话", "第一")
    desk.write(late.id, text="句话啊")
    desk.write(early.id, text="第")
    desk.back()
    assert lines(desk.project) == [(10_000, 12_000, "第句话啊", "S01"), SECOND, THIRD]


def test_the_look_of_half_a_line_is_the_look_of_the_line(desk):
    desk.cut((9000, 11_000))
    desk.write("a", raw_ass_override="{\\b1}")
    desk.cut((9000, 11_000), (11_250, 13_000))
    assert [cue.raw_ass_override for cue in desk.project.cues] == ["{\\b1}", "{\\b1}"]
    desk.back()
    assert lines(desk.project) == [FIRST, SECOND, THIRD] and desk.cue("a").raw_ass_override == "{\\b1}"


def test_marked_letters_stay_the_same_letters(desk):
    desk.write("a", appearance_override={"text_marks": [dict(start=2, end=4, bold=True)]})
    desk.cut((11_000, 13_000))
    assert desk.cue("a").text == "句话" and desk.cue("a").appearance_override["text_marks"] == [dict(start=0, end=2, bold=True)]
    desk.write("a", text="句话啊")
    desk.back()
    assert desk.cue("a").text == "第一句话啊" and desk.cue("a").appearance_override["text_marks"] == [dict(start=2, end=4, bold=True)]


@pytest.mark.parametrize("start, end, wanted", [(1200, 2000, 10_200), (1000, 1800, 10_000)], ids=["字幕自己的起點", "剪點造成的終點"])
def test_only_the_lines_own_edge_is_remembered(desk, start, end, wanted):
    """拖動字幕原本的起點是改這句字幕；拖動剪點那一側只跟這次剪輯有關。"""
    desk.cut((9000, 11_000))
    desk.put("a", start, end)
    desk.back()
    assert lines(desk.project)[0] == (wanted, 12_000, "第一句话", "S01")


def test_two_halves_that_look_different_stay_two_lines(desk):
    desk.cut((11_000, 13_000), (9000, 11_000))
    late, early = sorted(desk.project.cues, key=lambda cue: cue.start_ms)
    desk.write(late.id, raw_ass_override="{\\b1}")
    desk.write(early.id, raw_ass_override="{\\i1}")
    desk.back()
    assert lines(desk.project) == [(10_000, 11_000, "第一", "S01"), (11_000, 12_000, "句话", "S01"), SECOND, THIRD]
    assert [cue.raw_ass_override for cue in desk.project.cues[:2]] == ["{\\i1}", "{\\b1}"]


# ---------------------------------------------------------------- 刪除、拆開、合併

def test_a_deleted_half_stays_away_while_the_same_half_is_shown(desk):
    desk.cut((9000, 11_000), (29_000, 33_000))
    desk.do(delete_cues_command(desk.project, ["a"]))
    desk.cut((9000, 11_000), (29_000, 33_000), (43_000, 47_000))
    assert [cue.text for cue in desk.project.cues] == ["中间一句", "跨越剪点"]
    desk.back()
    assert lines(desk.project) == [FIRST, SECOND, THIRD]


def test_a_line_deleted_with_all_its_words_shown_does_not_come_back(desk):
    desk.project.studio_state[KEY]["instances"]["a"] = {}
    desk.cut((8000, 11_000), (29_000, 33_000))
    assert desk.cue("a").text == "第一句话"
    desk.do(delete_cues_command(desk.project, ["a"]))
    desk.back()
    assert lines(desk.project) == [SECOND, THIRD]


@pytest.mark.parametrize("again", [False, True], ids=["直接返回", "再剪一次才返回"])
def test_a_split_half_and_the_rest_of_the_line_are_all_there_once(desk, again):
    desk.cut((9000, 11_500))
    desk.do(split_cue_command(desk.project, "a", 1500, "第", "一句"))
    if again:
        desk.cut((9000, 11_500), (29_000, 33_000))
        assert [cue.text for cue in desk.project.cues] == ["第", "一句", "中间一句"]
    desk.back()
    assert lines(desk.project) == [(10_000, 10_500, "第", "S01"), (10_500, 11_500, "一句", "S01"), (11_500, 12_000, "话", "S01"), SECOND, THIRD]


@pytest.mark.parametrize("other", ["拆開", "刪掉"])
def test_a_half_written_anew_is_kept_beside_the_other_half(desk, other):
    """整個改寫的半句已經對不上原本的逐字時間：另外半句拆開或刪掉以後，改寫的字也不能跟著不見。"""
    desk.cut((11_000, 13_000), (9000, 11_000))
    late, early = (cue.id for cue in sorted(desk.project.cues, key=lambda cue: cue.start_ms))
    desk.write(early, text="完全不同的內容")
    if other == "拆開":
        desk.do(split_cue_command(desk.project, late, 500, "句", "话"))
    else:
        desk.do(delete_cues_command(desk.project, [late]))
    desk.back()
    rest = [(11_000, 11_500, "句", "S01"), (11_500, 12_000, "话", "S01")] if other == "拆開" else []
    assert lines(desk.project) == [(10_000, 11_000, "完全不同的內容", "S01"), *rest, SECOND, THIRD]


@pytest.mark.parametrize("again", [False, True], ids=["直接返回", "再剪一次才返回"])
def test_lines_joined_across_a_cut_go_back_to_where_each_was_said(desk, again):
    desk.cut((9000, 11_000), (29_000, 33_000))
    desk.do(merge_cues_command(desk.project, ["a", "b"]))
    assert [cue.text for cue in desk.project.cues] == ["第一中间一句"]
    if again:
        desk.cut((9000, 11_000), (43_000, 47_000))
        assert [cue.text for cue in desk.project.cues] == ["第一", "跨越剪点"]
    desk.back()
    assert "".join(cue.text for cue in desk.project.cues) == "第一句话中间一句跨越剪点"
    spoken = sorted((start, end, text) for words in heard(desk.project).values() for text, start, end in words)
    assert spoken == sorted((start, end, text) for words in heard(recording()).values() for text, start, end in words)


# ---------------------------------------------------------------- 時間軸上的其他動作

def test_a_word_moved_onto_the_edge_of_a_clip_is_not_lost(desk):
    desk.cut((9000, 13_000), (29_000, 33_000))
    desk.put("a", 2250, 4250)
    desk.back()
    assert lines(desk.project) == [(11_250, 13_250, "第一句话", "S01"), SECOND, THIRD]


def test_a_line_shortened_by_a_ripple_cut_comes_back_whole(desk):
    desk.cut((9000, 11_500))
    desk.do(playhead_edit_command(desk.project, "ripple_end", 1500))
    assert [cue.text for cue in desk.project.cues] == ["第"]
    desk.back()
    assert lines(desk.project) == [FIRST, SECOND, THIRD]


def test_what_a_ripple_cut_left_can_be_corrected(desk):
    desk.cut((9000, 11_500))
    desk.do(playhead_edit_command(desk.project, "ripple_end", 1500))
    desk.write("a", text="弟")
    desk.back()
    assert lines(desk.project) == [(10_000, 12_000, "弟一句话", "S01"), SECOND, THIRD]


def test_a_locked_track_stays_and_is_whole_again_once_unlocked(desk):
    desk.cut((9000, 11_000))
    desk.cut((29_000, 33_000), locked_speakers={"S01"})
    assert lines(desk.project) == [(1000, 2000, "第一", "S01")]
    desk.back()
    assert lines(desk.project) == [FIRST, SECOND, THIRD]


def test_a_locked_line_past_the_end_of_the_cut_is_not_lost(desk):
    desk.cut((9000, 13_000), locked_speakers={"S01"})
    assert lines(desk.project) == [FIRST, SECOND, THIRD]
    desk.back()
    assert lines(desk.project) == [FIRST, SECOND, THIRD]


def test_a_line_joined_before_the_track_was_locked_is_there_once(desk):
    desk.cut((9000, 11_000), (29_000, 33_000))
    desk.do(merge_cues_command(desk.project, ["a", "b"]))
    held = lines(desk.project)
    desk.cut((43_000, 47_000), locked_speakers={"S01"})
    assert lines(desk.project) == held
    desk.back()
    assert sorted("".join(cue.text for cue in desk.project.cues)) == sorted("第一句话中间一句跨越剪点")


@pytest.mark.parametrize("again", [False, True], ids=["back at once", "after another cut"])
@pytest.mark.parametrize("ranges, move, joined, at, letters, wanted", [
    ([(500, 6500)], True, ["host1", "pass1"], 5000, 4, [("大家好看", 5000, 5250)]),
    ([(500, 6500), (11_500, 14_000)], False, ["host1", "pass1", "host2"], 1000, 8, [("大家好看这边", 1000, 5750), ("我们", 12_000, 12_500)]),
], ids=["before the recording", "words of two clips"])
def test_a_caption_that_ends_before_its_words_comes_back_where_they_are_heard(again, ranges, move, joined, at, letters, wanted):
    """合併後在還沒說到的地方就切開：前半句的結尾比最後幾個字早。回到完整錄影時它在那幾個字的位置，一個字都不少。"""
    from tests.test_a_speaker_set_aside_comes_back_in_place import film
    from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
    desk = Desk(film())
    whole = sorted("".join(cue.text for cue in desk.project.cues))
    desk.cut(*ranges)
    if move:            # 片段往後移 9 秒，開頭那句留在原地
        clip = desk.project.video_tracks[0].clips[0]
        desk.do(move_selection_command(desk.project, ClipSelection(video_ids={clip.id}, cue_ids={"pass1"}), 9000))
    desk.do(merge_cues_command(desk.project, joined))
    text = desk.cue("host1").text
    desk.do(split_cue_command(desk.project, "host1", at, text[:letters], text[letters:]))
    if again:
        desk.cut((500, 6500))
    desk.back()
    parts = [(cue.text, cue.start_ms, cue.end_ms) for cue in desk.project.cues if cue.text in {row[0] for row in wanted}]
    assert parts == wanted
    assert sorted("".join(cue.text for cue in desk.project.cues)) == whole
    desk.walk()
