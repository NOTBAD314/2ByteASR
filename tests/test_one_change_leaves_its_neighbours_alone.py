"""改一句、貼一段、剪短一個：旁邊沒有動到的建議、軌道、文字和時間都要維持原樣。"""
import copy

import pytest

import subtitle_core  # noqa: F401
from tests.test_a_nested_sequence_loses_nothing import draw, film, host  # noqa: F401  (fixture)
from tests.test_multilingual_terms import store  # noqa: F401  (fixture)
from tests.test_proofread_controls import review  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 校對頁 --------------------------------------------------------------------------------------------

def test_checking_one_caption_again_keeps_the_suggestions_of_the_others(review):  # noqa: F811
    from twobyteasr.studio.studio_text_tools import TextOccurrence
    page, project = review
    waiting = lambda: {row["cue_id"]: [(issue["kind"], issue["original"], tuple(issue["span"])) for issue in row["issues"]] for row in page._rows}
    before = waiting()
    page._add_stutter_issues(project, {"then"}, {"then": [TextOccurrence("then", 6000, "那", "", (2, 3), source="merge_suspect")]})
    assert waiting() == {**before, "then": [("merge", "那", (2, 3))]}


def test_words_chosen_in_one_caption_are_not_chosen_in_another(review):  # noqa: F811
    """在第一句選了幾個字，接著改第二句：游標要在第二句的句尾，不能照第一句的位置選字，否則一打字就蓋掉。"""
    page, _project = review
    page.list.select_text("you", 2, 5)
    page._edit("it")
    assert not page.list.editor.hasSelectedText() and page.list.editor.cursorPosition() == len(page.list.editor.text())
    page.list.cancel_edit()
    page.list.select_text("it", 2, 5)
    page._edit("it")
    assert page.list.editor.selectedText() == page.list.editor.text()[2:5]
    page.list.cancel_edit()


# ---- 字幕 ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("shown", ["春天\n花開", "春天 花開", "春\n天花\n開", "春天花開", "春天花開\n"])
def test_a_wrapped_karaoke_line_keeps_every_character(shown):
    """匯出時自動換行的卡拉OK字幕：一個字都不能少，每個字還是在自己的時間亮。"""
    from twobyteasr.subtitle_rules import karaoke_timing as kt
    timing = kt.make_timing("春天花開", 1200, "char", [(0, 1), (1, 2), (2, 3), (3, 4)], [0, 200, 500, 900, 1200], "words")
    pieces = kt.ass_karaoke_units(kt.karaoke_ass_text(timing, shown_text=shown))
    assert [(length, text.replace("\\N", "").strip()) for _tag, length, text in pieces] == [(20, "春"), (30, "天"), (40, "花"), (30, "開")]
    assert "".join(text for _tag, _length, text in pieces).replace("\\N", "\n") == shown
    assert kt.karaoke_ass_text(timing, shown_text=shown.replace("花", "草")) is None


def test_trimming_several_captions_never_moves_them_to_another_track():
    """選了好幾句一起拉長或縮短，滑鼠剛好滑到別的軌道上：只改時間，不換軌；整段移動時才換。"""
    from twobyteasr.timeline.timeline_cue_gesture import CueInterval, preview_intervals
    lines = {"a": CueInterval(1000, 2000, "S1"), "b": CueInterval(3000, 4500, "S1")}
    options = dict(target_speaker="S2", speaker_rows=("S1", "S2", "S3"))
    assert preview_intervals(lines, "a", "left", 200, **options) == {"a": CueInterval(1200, 2000, "S1"), "b": CueInterval(3200, 4500, "S1")}
    assert preview_intervals(lines, "a", "right", -200, **options) == {"a": CueInterval(1000, 1800, "S1"), "b": CueInterval(3000, 4300, "S1")}
    assert preview_intervals(lines, "a", "move", 200, **options) == {"a": CueInterval(1200, 2200, "S2"), "b": CueInterval(3200, 4700, "S2")}


@pytest.mark.parametrize("layer", ["original", "translation"])
def test_pasting_several_lines_of_one_person_adds_one_track(layer):
    from twobyteasr.timeline.caption_copy_command import PasteCaptionsCommand, capture_captions
    source = SubtitleProject(StudioMedia("", duration_ms=9000), speakers=[StudioSpeaker("S1", "甲")],
                             cues=[StudioCue(key, n * 1000, n * 1000 + 900, f"第{n}句", speaker_id="S1") for n, key in enumerate("abc")])
    source.generation_metadata["translations"] = {key: f"line {key}" for key in "abc"}
    source.validate()
    other = SubtitleProject(StudioMedia("", duration_ms=60_000), speakers=[StudioSpeaker("X", "別人")], cues=[StudioCue("x", 0, 900, "原有", speaker_id="X")])
    other.validate()
    before = [speaker.id for speaker in other.speakers]
    command = PasteCaptionsCommand(other, capture_captions(source, list("abc"), layer=layer), 20_000)
    command.redo()
    added = [speaker for speaker in other.speakers if speaker.id not in before]
    pasted = [cue for cue in other.cues if cue.id != "x"]
    assert len(pasted) == 3 and {cue.speaker_id for cue in pasted} == {speaker.id for speaker in added} and len(added) == 1
    command.undo()
    assert [speaker.id for speaker in other.speakers] == before and [cue.id for cue in other.cues] == ["x"]


# ---- 嵌套序列與詞庫 --------------------------------------------------------------------------------------

def test_a_trimmed_nest_that_gets_shorter_inside_keeps_its_place_and_speed(draw):  # noqa: F811
    """外面的片段已經剪掉開頭又加速；裡面改短後，外面從同一個位置開始，只剩還有內容的部分，速度不變。"""
    from twobyteasr.timeline import nested_sequences as nests
    project = film()
    command, info = nests.nest_command(project, ["a", "b"], render=draw)
    command.redo()
    clip = host(project, info)
    clip.source_in_ms, clip.playback_rate = 1000, 2.0       # 剩 3 秒的內容，兩倍速放 1.5 秒
    clip.timeline_out_ms = clip.timeline_in_ms + 1500
    begin = clip.timeline_in_ms
    inner = nests.subproject(project, info["sequence_id"])
    inner.video_tracks[0].clips = [row for row in inner.video_tracks[0].clips if row.id == "a"]
    inner.studio_state["clip_transitions"] = []
    nests.write_back_command(project, info["sequence_id"], inner, render=draw).redo()
    clip = host(project, info)
    assert (clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) == (1000, 2000, begin, begin + 500)


def test_the_same_word_in_a_copied_library_can_be_joined_but_never_with_itself(store):  # noqa: F811
    """匯入的詞庫常是同一份的複本，裡面的詞編號一樣：可以把那邊的外文名帶過來；同一個詞庫裡不能把詞和自己合併。"""
    from twobyteasr.glossary import multilingual_terms as terms
    mine = terms.save_concept(store, "test", terms.concept("艾莉娅", "zh-Hans"))
    theirs = copy.deepcopy(mine)
    theirs["names"]["en"] = terms.name_record("Aria")
    theirs = terms.save_concept(store, "copy", theirs)
    assert theirs["id"] == mine["id"]
    with pytest.raises(ValueError):
        terms.link_concepts(store, "test", mine["id"], mine["id"])
    count = len(terms.read_concepts(store, "test"))
    joined = terms.link_concepts(store, "test", mine["id"], theirs["id"], source_library="copy")
    assert joined["names"]["en"]["name"] == "Aria" and len(terms.read_concepts(store, "test")) == count


# ---- 最後核對 -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("nearer", ["the first", "the second"])
def test_a_line_between_two_turns_belongs_to_the_nearer_one(nearer):
    """句子的時間落在同一個人兩次說話之間的空檔：算在近的那一次，內容本來就完整，不能整段重切。"""
    from tests.test_the_last_check_gives_back_every_word import core, finish, times
    segments = [core.SpeechSegment(1, 0.0, 2.0, "我们先去打这个怪物", .9, [], speaker="S00"), core.SpeechSegment(2, 8.0, 10.0, "然后回来补给", .9, [], speaker="S00")]
    early, late = (.2, 1.0, "我们先去打"), (8.8, 10.0, "回来补给")
    cues = [core.SubtitleCue(1, *early, speaker="S00")]
    cues += [core.SubtitleCue(2, 2.4, 3.2, "这个怪物", speaker="S00"), core.SubtitleCue(3, 8.0, 8.7, "然后", speaker="S00")] if nearer == "the first" else [
        core.SubtitleCue(2, 1.1, 2.0, "这个怪物", speaker="S00"), core.SubtitleCue(3, 6.9, 7.6, "然后", speaker="S00")]
    cues.append(core.SubtitleCue(4, *late, speaker="S00"))
    before = times(cues)
    assert times(finish(copy.deepcopy(cues), copy.deepcopy(cues), segments)) == before
