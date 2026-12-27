"""下載的字幕重新對齊之後，量到的逐字時間要跟著片段走：移動、裁切、變速、復原、重開都一樣，不能留在舊的時間。

影片 0–6 秒；第一句 1–3 秒「hello big world」，對齊後 hello 1050–1380、big 1420–1690、world 1720–2600。
"""
import copy
import random

import pytest

from tests.test_downloaded_captions_follow_the_cut import CUT, edit, three_words, times, to_review, words
from tests.test_each_part_of_a_cut_download_follows_its_own_words import at_speed, without_download
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.subtitle_consistency import validate_project
from twobyteasr.studio.studio_realign import RealignWordsCommand
from twobyteasr.timeline.studio_clip_edit import _finalize_edit, _working_copy, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track

TEXT = "hello big world"
SAID = [("hello", 1050, 1380), ("big", 1420, 1690), ("world", 1720, 2600)]
SENTENCE = "downloaded_sentence_or_segment_start"


def align(project, said=SAID):
    """重新對齊第一句，並補上同樣以工程時間記錄的其他資料：證據時鐘、整批替換的逐字時間（各晚 1 毫秒，好分辨用的是哪一份）。"""
    cue = project.cues[0]
    pieces = [dict(text=word, char_start=TEXT.index(word), char_end=TEXT.index(word) + len(word), start_ms=a, end_ms=b,
                   evidence_ref="realign:" + cue.id, granularity="word", start_basis="model", end_basis="model") for word, a, b in said]
    (_, a, b), (_, c, d), (_, e, f) = said
    boundaries = [dict(pos=0, at_ms=[a, a], grade="independent", pause_ms=[a - 150, a - 10]),
                  dict(pos=6, at_ms=[b, c], second_ms=[b + 10, c - 10], grade="independent"),
                  dict(pos=10, at_ms=[d, e], grade="unreliable"), dict(pos=15, at_ms=[f, f], grade="independent")]
    RealignWordsCommand(project, {cue.id: dict(text=TEXT, words=pieces, status="aligned", boundaries=boundaries, second="qwen3",
                                               cue_range_ms=[cue.start_ms, cue.end_ms])}).redo()
    receipt(project)["evidence_clock_offset_ms"] = 0
    return project


def replaced(project):
    project.studio_state["term_word_overrides"] = {project.cues[0].id: dict(
        text=TEXT, alignment_provenance="case_only", words=[dict(text=word, start_ms=a + 1, end_ms=b + 1) for word, a, b in SAID])}
    return project


@pytest.fixture
def project():
    return align(three_words(1400, 1700))


def receipt(project, number=0):
    return project.studio_state["caption_timeline"]["instances"][project.cues[number].id]


def stored(project, number=0, key="words"):
    return [(row["text"], row["start_ms"], row["end_ms"]) for row in receipt(project, number)[key]]


def override(project):
    return [(row["text"], row["start_ms"], row["end_ms"]) for row in project.studio_state["term_word_overrides"][project.cues[0].id]["words"]]


def graded(project, number=0):
    return [[row.get(key) for key in ("at_ms", "second_ms", "pause_ms")] for row in receipt(project, number)["boundaries"]]


def later(said, by):
    return [(word, a + by, b + by) for word, a, b in said]


def graded_later(rows, by):
    return [[found and [value + by for value in found] for found in row] for row in rows]


def everything(project):
    state = project.studio_state
    return copy.deepcopy((project.to_dict()["cues"], state["caption_timeline"], state.get("term_word_overrides")))


def change_speed(project, rate):
    working = _working_copy(project)
    clip = working.video_tracks[0].clips[0]
    clip.playback_rate, clip.timeline_out_ms = rate, clip.timeline_in_ms + round((clip.source_out_ms - clip.source_in_ms) / rate)
    command = _finalize_edit(project, working, "speed")
    command.redo()
    return command


def test_all_that_was_measured_moves_with_the_clip(project):
    before = graded(project)
    edit(project, "move", start=10000)
    assert times(project)[TEXT] == (11000, 13000) and to_review(project) == {}
    assert words(project) == stored(project) == stored(project, key="word_base_words") == later(SAID, 10000)
    assert receipt(project)["word_base_interval"] == [11000, 13000]
    assert receipt(project)["word_alignment"] == receipt(project)["word_base_alignment"] == "exact_token_text"
    assert receipt(project)["evidence_clock_offset_ms"] == 10000
    assert graded(project) == graded_later(before, 10000)
    assert validate_project(project).ok
    edit(project, "move", start=0)
    assert words(project) == SAID and graded(project) == before and receipt(project)["evidence_clock_offset_ms"] == 0


def test_word_times_of_a_replaced_text_move_too(project):
    """整批替換留下的逐字時間會優先使用，所以它也要跟著走；沒有重新對齊過的下載字幕也一樣。"""
    for each in (replaced(project), replaced(three_words(1400, 1700))):
        edit(each, "move", start=10000)
        assert words(each) == override(each) == later(SAID, 10001)


def test_undo_redo_and_reopening_keep_every_value(project, tmp_path):
    replaced(project)
    for number, change in enumerate((lambda: edit(project, "move", start=10000), lambda: edit(project, "trim", start=11500, end=16000))):
        before = everything(project)
        command = change()
        after = everything(project)
        assert after != before
        for _ in range(2):
            command.undo()
            assert everything(project) == before
            command.redo()
            assert everything(project) == after
        reopened = load_project(save_project(project, tmp_path / f"{number}.2byteproj"))
        assert words(reopened) == words(project) and stored(reopened) == stored(project) and override(reopened) == override(project)
        assert {key: receipt(reopened).get(key) for key in receipt(project)} == receipt(project)


@pytest.mark.parametrize("ranges", [[(200, 700)], [(1400, 1700)], [(200, 500), (3100, 3300)], [(100, 300), (1400, 1700)], [(1500, 2000)]])
def test_a_ripple_moves_them_once(project, ranges):
    """波紋自己已經移動過逐字時間；拿掉下載紀錄的同一個工程只經過波紋，結果必須完全相同。"""
    replaced(project)
    plain = without_download(project)
    for each in (project, plain):
        ripple_ranges_command(each, ranges).redo()
    fields = ("words", "word_alignment", "word_base_words", "word_base_interval", "word_clock_offset_ms", "evidence_clock_offset_ms", "boundaries")
    assert [cue.text for cue in project.cues] == [cue.text for cue in plain.cues]
    for number, cue in enumerate(project.cues[:-1]):
        assert (cue.start_ms, cue.end_ms) == (plain.cues[number].start_ms, plain.cues[number].end_ms)
        assert words(project, number) == words(plain, number)
        assert [receipt(project, number).get(key) for key in fields] == [receipt(plain, number).get(key) for key in fields]
    assert override(project) == override(plain)


def test_a_ripple_moves_them_once_at_every_speed():
    """變速片段取整會讓字幕差 1 毫秒左右；那不是移動，波紋放好的逐字時間不能再動。"""
    for seed in range(60):
        pick = random.Random(seed)
        rate = pick.choice([0.25, 0.5, 0.75, 1.25, 1.5, 2])
        project = align(at_speed(rate), [(word, round(a / rate), round(b / rate)) for word, a, b in SAID])
        plain = without_download(project)
        at = pick.randrange(0, round(900 / rate))
        removed = (at, at + pick.choice([7, 60, 211]))
        for each in (project, plain):
            ripple_ranges_command(each, [removed]).redo()
        assert stored(project) == stored(plain), (seed, rate, removed)


def test_parts_of_a_cut_line_keep_following(project):
    ripple_ranges_command(project, [(1400, 1700)]).redo()
    assert [words(project, number) for number in (0, 1)] == [[("hello", 1050, 1380)], [("world", 1420, 2300)]]
    edit(project, "move", clip=1, start=8000)
    assert [words(project, number) for number in (0, 1)] == [[("hello", 1050, 1380)], [("world", 8020, 8900)]]
    assert (project.cues[1].start_ms, project.cues[1].end_ms) == (8020, 8900) == tuple(receipt(project, 1)["word_base_interval"])


@pytest.mark.parametrize("removed", [(200, 700), (1400, 1700)])
def test_words_come_back_with_the_line_when_its_picture_did_not_move(project, removed):
    """主畫面鎖住、只剪上面那條：波紋先移動字幕，字幕再回到畫面上，逐字時間也要一起回來。"""
    before = graded(project)
    above = create_video_track(project)
    add_video_clip(project, above.id, project.media_pool[0].asset_id, timeline_in_ms=0)
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = True
    ripple_ranges_command(project, [removed]).redo()
    spoken = [word for number, _ in enumerate(project.cues[:-1]) for word in words(project, number)]
    assert spoken == [word for word in SAID if not removed[0] <= word[1] < removed[1]]
    assert receipt(project)["evidence_clock_offset_ms"] == 0 and graded(project) == before


@pytest.mark.parametrize("removed", [(200, 700), (900, 1040), (2700, 2900)])
def test_word_times_of_a_replaced_text_stay_with_a_picture_that_did_not_move(project, removed):
    """只剪到第一句前後的靜音、三個詞都完整：畫面沒動，整批替換的逐字時間也要留在原處。"""
    replaced(project)
    above = create_video_track(project)
    add_video_clip(project, above.id, project.media_pool[0].asset_id, timeline_in_ms=0)
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = True
    ripple_ranges_command(project, [removed]).redo()
    assert project.cues[0].text == TEXT and words(project) == override(project) == later(SAID, 1)


def test_words_of_a_locked_caption_go_with_it_when_its_picture_ripples(project):
    before = graded(project)
    ripple_ranges_command(project, [(200, 700)], locked_speakers=("S00",)).redo()
    assert times(project)[TEXT] == (500, 2500)
    assert words(project) == later(SAID, -500) and graded(project) == graded_later(before, -500)


@pytest.mark.parametrize("start, end, shown, kept", [
    (1050, 6000, (1050, 3000), True), (1051, 6000, (1051, 3000), False),
    (0, 2600, (1000, 2600), True), (0, 2599, (1000, 2599), False),
    (1050, 2600, (1050, 2600), True), (1500, 6000, (1500, 3000), False),
])
def test_a_trim_keeps_the_words_only_while_every_one_is_whole(project, start, end, shown, kept):
    """裁切不會移動聲音：每個詞都還完整時照樣可用；只要有一個被剪到，整句退回句級時間，等人重新對齊。"""
    before = graded(project)
    edit(project, "trim", start=start, end=end)
    assert times(project)[TEXT] == shown and to_review(project)[TEXT] == CUT
    assert words(project) == stored(project) == stored(project, key="word_base_words") == (SAID if kept else [])
    assert receipt(project)["word_base_interval"] == list(shown)
    assert receipt(project)["word_alignment"] == ("exact_token_text" if kept else SENTENCE)
    if kept:
        assert graded(project) == before and receipt(project)["evidence_clock_offset_ms"] == 0
    else:
        assert not {"boundaries", "boundary_policy", "boundary_second", "evidence_clock_offset_ms"} & receipt(project).keys()
    assert validate_project(project).ok
    edit(project, "move", start=20000)
    assert words(project) == (later(SAID, 20000 - start) if kept else [])


def test_no_word_time_of_a_replaced_text_is_left_after_a_cut(project):
    replaced(project)
    edit(project, "trim", start=1500, end=6000)
    assert words(project) == override(project) == [] and times(project)[TEXT] == (1500, 3000)


@pytest.mark.parametrize("cut, shown, kept", [(1030, (8000, 9970), True), (1400, (8000, 9600), False), (2700, (1000, 2700), True)])
def test_words_go_with_the_half_the_line_is_shown_on(project, cut, shown, kept):
    edit(project, "split", time_ms=cut)
    assert words(project) == SAID, "只是切開，兩半還相連"
    edit(project, "move", clip=1, start=8000)
    assert times(project)[TEXT] == shown
    assert words(project) == (later(SAID, shown[0] - max(1000, cut) if shown[0] == 8000 else 0) if kept else [])


@pytest.mark.parametrize("rate, said", [
    (2, [("hello", 525, 690), ("big", 710, 845), ("world", 860, 1300)]),
    (0.5, [("hello", 2100, 2760), ("big", 2840, 3380), ("world", 3440, 5200)]),
])
def test_after_a_change_of_speed_each_word_is_where_its_sound_plays(project, rate, said):
    """聲音沒有換，只是播得快或慢：詞落在新的位置。證據時鐘是固定的差值，說不了變速，所以拿掉。"""
    before = everything(project)
    command = change_speed(project, rate)
    assert times(project)[TEXT] == (round(1000 / rate), round(3000 / rate)) and to_review(project) == {}
    assert words(project) == stored(project) == stored(project, key="word_base_words") == said
    assert graded(project)[0] == [[said[0][1]] * 2, None, [round(900 / rate), round(1040 / rate)]]
    assert receipt(project)["word_base_interval"] == [round(1000 / rate), round(3000 / rate)]
    assert "evidence_clock_offset_ms" not in receipt(project) and validate_project(project).ok
    edit(project, "move", start=7000)
    assert words(project) == later(said, 7000)
    edit(project, "move", start=0)
    change_speed(project, 1)
    assert words(project) == SAID
    command = change_speed(project, rate)
    command.undo()
    assert words(project) == SAID and before[0] == everything(project)[0]


@pytest.mark.parametrize("rate", [0.25, 0.3, 0.75, 1.1, 1.5, 2.3, 3])
def test_words_at_the_edge_of_a_clip_survive_the_rounding_of_its_speed(rate):
    """最後一個詞說到片段結尾：變速取整後的 1 毫秒不算剪到。"""
    project = align(three_words(1400, 1700), [("hello", 1000, 1380), ("big", 1420, 1690), ("world", 1720, 3000)])
    edit(project, "trim", start=1000, end=3000)
    for speed in (rate, 1, rate, 1):
        change_speed(project, speed)
        spoken = words(project)
        assert [word for word, _, _ in spoken] == ["hello", "big", "world"], speed
        clip = project.video_tracks[0].clips[0]
        assert spoken[0][1] == clip.timeline_in_ms and spoken[-1][2] == clip.timeline_out_ms
