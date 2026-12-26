"""下載的字幕被剪掉中間的詞之後，前後兩段各自跟著自己的畫面：不重疊、之後移動或裁切片段時一起走，存檔重開也一樣。

影片 0–6 秒；第一句 1–3 秒：hello 1.0、big 1.4、world 1.7 秒開始；第二句 3.5–4.5 秒。
同一個工程拿掉下載紀錄後，字幕只由波紋處理，拿來當對照。
"""
import copy

import pytest

from tests.test_downloaded_captions_follow_the_cut import CUT, edit, three_words, times, to_review, words
from tests.test_link_import import bundle, media
from twobyteasr.projects.link_import import LinkImportCommand
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.projects.subtitle_consistency import validate_project
from twobyteasr.timeline.link_timing import cue_start_anchors
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of
from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track


@pytest.fixture
def project():
    return three_words(1400, 1700)


def cut(project, *ranges):
    command = ripple_ranges_command(project, list(ranges))
    command.redo()
    return command


def rows(project):
    return [(cue.text, cue.start_ms, cue.end_ms, words(project, n)) for n, cue in enumerate(project.cues)]


def heard(project):
    """每一句跟著哪一段素材。"""
    receipts = project.studio_state["caption_timeline"]["instances"]
    return {cue.text: receipts[cue.id].get("link_follow", {}).get("source_interval") for cue in project.cues}


def without_download(project):
    plain = copy.deepcopy(project)
    del plain.studio_state["link_imports"]
    return plain


def at_speed(rate):
    data = bundle()
    text = "hello big world"
    data["captions"]["primary"]["captions"][0].update(text=text, anchors=[
        dict(text=word, char_start=text.index(word), char_end=text.index(word) + len(word), start_ms=at, precision="segment_start")
        for word, at in (("hello ", 1000), ("big ", 1401), ("world", 1703))])
    project = SubtitleProject(media=StudioMedia(path="/video.mp4", duration_ms=6000))
    project.validate()
    clip = project.video_tracks[0].clips[0]
    clip.playback_rate, clip.timeline_out_ms = rate, round(6000 / rate)
    LinkImportCommand(project, data, clip_id=clip.id, confirmed_media=True).redo()
    return project


def generate(project, *kept):
    command = generate_edit_command(project, [HighlightCandidate(f"c{n}", f"c{n}", a, b, status="accepted") for n, (a, b) in enumerate(kept)])
    command.redo()
    return command


HELLO, WORLD = ("hello", 1000, 1400, [("hello", 1000, 1400)]), ("world", 1400, 2700, [("world", 1400, 2700)])


def test_each_part_keeps_its_own_words_source_and_word_starts(project):
    cut(project, (1400, 1700))
    assert rows(project) == [HELLO, WORLD, ("yes", 3200, 4200, [("yes", 3200, 4200)])]
    assert heard(project) == {"hello": [1000, 1400], "world": [1700, 3000], "yes": [3500, 4500]}
    assert [[(row["text"], row["char_start"], row["start_ms"]) for row in cue_start_anchors(project, cue)]
            for cue in project.cues] == [[("hello", 0, 1000)], [("world", 0, 1400)], []]
    assert to_review(project) == {}, "剪掉的是完整的詞，沒有需要檢查的文字"
    assert validate_project(project).ok


def test_later_moves_and_trims_carry_both_parts(project):
    cut(project, (1400, 1700))
    edit(project, "move", clip=1, start=8000)
    assert rows(project)[:2] == [HELLO, ("world", 8000, 9300, [("world", 8000, 9300)])]
    edit(project, "move", clip=0, start=300)
    assert times(project) == {"hello": (1300, 1700), "world": (8000, 9300), "yes": (9800, 10800)} and to_review(project) == {}
    edit(project, "trim", clip=1, start=8500, end=12000)
    assert times(project) == {"hello": (1300, 1700), "world": (8500, 9300), "yes": (9800, 10800)}
    assert to_review(project) == {"world": CUT}, "後來才剪到的那一段，才需要檢查"


def test_undo_redo_and_reopening_keep_every_value(project, tmp_path):
    start = copy.deepcopy(project.to_dict())
    command = cut(project, (1400, 1700))
    done = copy.deepcopy(project.to_dict())
    for _ in range(2):
        command.undo()
        assert (project.to_dict()["cues"], project.studio_state["caption_timeline"]) == (start["cues"], start["studio_state"]["caption_timeline"])
        command.redo()
        assert (project.to_dict()["cues"], project.studio_state["caption_timeline"]) == (done["cues"], done["studio_state"]["caption_timeline"])
    reopened = load_project(save_project(project, tmp_path / "cut.2byteproj"))
    assert rows(reopened) == rows(project) and heard(reopened) == heard(project)
    edit(reopened, "move", clip=1, start=8000)
    assert times(reopened) == {"hello": (1000, 1400), "world": (8000, 9300), "yes": (9800, 10800)}


def test_a_part_can_be_cut_again_in_the_same_step_or_later():
    data = bundle()
    text = "one two three four five"
    data["captions"]["primary"]["captions"][0].update(text=text, anchors=[
        dict(text=word, char_start=text.index(word), char_end=text.index(word) + len(word), start_ms=at, precision="segment_start")
        for word, at in (("one ", 1000), ("two ", 1200), ("three ", 1500), ("four ", 1900), ("five", 2200))])
    together, apart = (SubtitleProject(media=StudioMedia(path="")) for _ in range(2))
    for project in (together, apart):
        project.validate()
        LinkImportCommand(project, data, media()).redo()
    cut(together, (1200, 1500), (1900, 2200))
    cut(apart, (1200, 1500))
    cut(apart, (1600, 1900))
    assert rows(together) == rows(apart) and heard(together) == heard(apart)
    assert times(together) == {"one": (1000, 1200), "three": (1200, 1600), "five": (1600, 2400), "yes": (2900, 3900)}
    assert heard(together) == {"one": [1000, 1200], "three": [1500, 1900], "five": [2200, 3000], "yes": [3500, 4500]}
    edit(together, "move", clip=2, start=9000)
    assert times(together) == {"one": (1000, 1200), "three": (1200, 1600), "five": (9000, 9800), "yes": (10300, 11300)}


def test_a_word_cut_in_half_marks_the_parts_beside_it_until_someone_looks(project):
    cut(project, (1400, 1600))
    assert times(project) == {"hello": (1000, 1400), "world": (1500, 2800), "yes": (3300, 4300)}
    assert to_review(project) == {"hello": CUT, "world": CUT}
    edit(project, "move", clip=1, start=8000)
    assert times(project)["world"] == (8100, 9400) and to_review(project) == {"hello": CUT, "world": CUT}


@pytest.mark.parametrize("start, end, shown", [(1400, 1700, (1400, 2700)), (2300, 2600, (1000, 2300))])
def test_a_line_without_word_times_stays_one_line_on_the_longer_piece(start, end, shown):
    data = bundle()
    data["manifest"]["subtitles"][0]["track"]["source"] = "manual"
    data["captions"]["primary"]["captions"][0].update(anchors=[], precision="sentence")
    project = SubtitleProject(media=StudioMedia(path=""))
    project.validate()
    LinkImportCommand(project, data, media()).redo()
    cut(project, (start, end))
    assert times(project) == {"hello world": shown, "yes": (3200, 4200)} and words(project) == []
    assert to_review(project) == {"hello world": CUT}
    assert heard(project)["hello world"] == [1000, 3000]


def test_a_line_timed_by_hand_is_cut_where_it_is_and_no_part_follows(project):
    project.cues[0].end_ms = 2900
    plain = without_download(project)
    cut(project, (1400, 1700))
    cut(plain, (1400, 1700))
    assert rows(project)[:2] == rows(plain)[:2]
    before = rows(project)[:2]
    edit(project, "move", clip=1, start=8000)
    assert rows(project)[:2] == before and times(project)["yes"] == (9800, 10800)


def test_parts_stay_with_a_locked_picture_that_was_not_cut(project):
    """主畫面鎖住、只剪上面那條：主畫面仍在原處說話，兩段都留在原處。"""
    above = create_video_track(project)
    add_video_clip(project, above.id, project.media_pool[0].asset_id, timeline_in_ms=0)
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = True
    cut(project, (1400, 1700))
    assert times(project) == {"hello": (1000, 1400), "world": (1700, 3000), "yes": (3500, 4500)}


@pytest.mark.parametrize("rate", [0.5, 0.75, 1.25, 1.5, 2])
def test_parts_and_their_words_follow_a_clip_with_another_speed(rate):
    project = at_speed(rate)
    _, big, world = words(project)[1]
    plain = without_download(project)
    cut(plain, (big, world))
    cut(project, (big, world))
    assert rows(project)[:2] == rows(plain)[:2] and [row[0] for row in rows(project)] == ["hello", "world", "yes"]
    before = rows(project)
    for clip, by in ((1, 7001), (0, 333)):
        edit(project, "move", clip=clip, start=project.video_tracks[0].clips[clip].timeline_in_ms + by)
    for (text, at, end, spoken), (_, now, stop, saying), by in zip(before, rows(project), (333, 7001, 7001)):
        assert abs(now - at - by) <= 1 and abs(stop - end - by) <= 1, text
        assert [word for word, _, _ in saying] == [word for word, _, _ in spoken], "取整差 1 毫秒不能讓逐字時間消失"
        assert all(now <= a < b <= stop for _, a, b in saying)


@pytest.mark.parametrize("rate", [0.5, 0.75])
def test_a_slowed_clip_can_be_cut_anywhere_in_a_line(rate):
    """放慢的片段切開後，最後一毫秒取整會超出片段：以前會直接出錯。"""
    start, end = round(1000 / rate), round(3000 / rate)
    for at in range(start + 1, end - 60, 37):
        project = at_speed(rate)
        cut(project, (at, at + 50))
        shown = sorted((cue.start_ms, cue.end_ms) for cue in project.cues)
        assert all(a < b for a, b in shown) and all(left[1] <= right[0] for left, right in zip(shown, shown[1:])), at


def test_an_edit_made_from_kept_ranges_leaves_the_parts_where_they_are_said(project):
    before = rows(project)
    command = generate(project, (0, 1400), (1700, 6000))
    assert rows(project)[:2] == [HELLO, WORLD] and to_review(project) == {}
    command.undo()
    assert rows(project) == before
    command.redo()
    edit(project, "move", clip=1, start=8000)
    assert times(project) == {"hello": (1000, 1400), "world": (8000, 9300), "yes": (9800, 10800)}
    restore_full_sequence_command(project).redo()
    assert rows(project) == before and heard(project) == {"hello big world": [1000, 3000], "yes": [3500, 4500]}
    edit(project, "move", start=10000)
    assert times(project) == {"hello big world": (11000, 13000), "yes": (13500, 14500)}


def test_a_passage_played_twice_keeps_each_caption_on_its_own_clip(project):
    generate(project, (1700, 3000), (0, 1400), (1700, 6000))
    assert [(cue.text, cue.start_ms, cue.end_ms) for cue in project.cues] == [
        ("world", 0, 1300), ("hello", 2300, 2700), ("world", 2700, 4000), ("yes", 4500, 5500)]
    edit(project, "move", clip=2, start=9000)
    assert [(cue.text, cue.start_ms, cue.end_ms) for cue in project.cues] == [
        ("world", 0, 1300), ("hello", 2300, 2700), ("world", 9000, 10300), ("yes", 10800, 11800)]
