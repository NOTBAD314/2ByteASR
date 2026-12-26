"""匯入下載的影片與字幕後再剪片：每一句要留在說那句話的畫面上；被剪到的要標出來，不能無聲地錯位或消失。

影片 0–6 秒；第一句 1–3 秒（hello 從 1 秒、world 從 2 秒），第二句 3.5–4.5 秒。
"""
import copy

import pytest

from tests.test_link_import import bundle, media
from twobyteasr.projects.link_import import LinkImportCommand
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.subtitle_rules.sentence_refine import allocate_split_times
from twobyteasr.timeline.link_timing import cue_start_anchors
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import merge_cues_command, split_cue_command

CUT, GONE = "download_clip_cut_needs_text_review", "download_media_removed_needs_text_review"


@pytest.fixture
def project():
    project = SubtitleProject(media=StudioMedia(path=""))
    project.validate()
    LinkImportCommand(project, bundle(), media()).redo()
    return project


def edit(project, action, **where):
    lane = project.video_tracks[0]
    if action in ("ripple_start", "ripple_end"):
        command = playhead_edit_command(project, action, where["time_ms"])
    else:
        clip = where.pop("clip", 0)
        command = clip_edit_command(project, lane.id, action, clip_id=lane.clips[clip].id, **where)
    command.redo()
    return command


def times(project):
    return {cue.text: (cue.start_ms, cue.end_ms) for cue in project.cues}


def to_review(project):
    names = {cue.id: cue.text for cue in project.cues}
    receipts = project.studio_state["caption_timeline"]["instances"]
    marked = {names[key]: row["review"] for key, row in receipts.items() if key in names and row.get("review")}
    assert [names[key] for key in project.studio_state.get("link_import_clip_review", [])] == list(marked)
    return marked


def words(project, number=0):
    return [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, project.cues[number])[0]]


def test_nothing_changes_when_the_cut_misses_every_line(project):
    before = times(project)
    edit(project, "trim", start=1000, end=4500)
    assert times(project) == before == {"hello world": (1000, 3000), "yes": (3500, 4500)}
    assert to_review(project) == {} and words(project) == [("hello", 1000, 2000), ("world", 2000, 3000)]


@pytest.mark.parametrize("start, end, first, second, marked", [
    (1001, 6000, (1001, 3000), (3500, 4500), ["hello world"]),
    (1500, 6000, (1500, 3000), (3500, 4500), ["hello world"]),
    (0, 4499, (1000, 3000), (3500, 4499), ["yes"]),
    (0, 4000, (1000, 3000), (3500, 4000), ["yes"]),
    (2999, 3501, (2999, 3000), (3500, 3501), ["hello world", "yes"]),
])
def test_a_line_that_was_cut_into_keeps_its_text_and_is_marked(project, start, end, first, second, marked):
    command = edit(project, "trim", start=start, end=end)
    assert times(project) == {"hello world": first, "yes": second}
    assert to_review(project) == dict.fromkeys(marked, CUT)
    command.undo()
    assert times(project) == {"hello world": (1000, 3000), "yes": (3500, 4500)}


@pytest.mark.parametrize("start, end", [(3000, 6000), (3200, 6000)])
def test_a_line_whose_picture_is_gone_keeps_its_text_and_is_marked(project, start, end):
    """3000 剛好是第一句的結尾：一毫秒都沒留下，也算沒有了。"""
    edit(project, "trim", start=start, end=end)
    assert times(project)["yes"] == (3500, 4500) and "hello world" in times(project)
    assert to_review(project) == {"hello world": GONE}


def test_words_follow_a_line_that_moved_and_are_dropped_for_one_that_was_cut(project):
    edit(project, "move", start=10000)
    assert words(project) == [("hello", 11000, 12000), ("world", 12000, 13000)]
    assert [row["start_ms"] for row in cue_start_anchors(project, project.cues[0])] == [11000, 12000]
    edit(project, "trim", start=11500, end=16000)
    assert times(project)["hello world"] == (11500, 13000)
    assert words(project) == [], "只剩半句時，舊的逐字時間不能再用"
    assert [(row["text"], row["start_ms"]) for row in cue_start_anchors(project, project.cues[0])] == [("world", 12000)]


@pytest.mark.parametrize("point, action, first, second", [
    (500, "ripple_start", (500, 2500), (3000, 4000)),
    (1000, "ripple_start", (0, 2000), (2500, 3500)),
    (4500, "ripple_end", (1000, 3000), (3500, 4500)),
])
def test_a_ripple_cut_outside_the_lines_moves_them_with_their_picture(project, point, action, first, second):
    edit(project, action, time_ms=point)
    assert times(project) == {"hello world": first, "yes": second} and to_review(project) == {}


def test_a_line_over_a_razor_cut_stays_one_line_until_the_halves_part(project):
    edit(project, "split", time_ms=2000)
    assert times(project) == {"hello world": (1000, 3000), "yes": (3500, 4500)} and to_review(project) == {}
    edit(project, "move", clip=1, start=8000)
    left, right = project.video_tracks[0].clips
    assert (left.timeline_out_ms, right.timeline_in_ms) == (2000, 8000)
    assert to_review(project) == {"hello world": CUT}, "前半句在原處、後半句在 8 秒：不能當成連著的一句"
    assert times(project)["hello world"] in ((1000, 2000), (8000, 9000)) and times(project)["yes"] == (9500, 10500)


def test_halves_put_back_together_in_the_wrong_order_are_not_one_line(project):
    """後半句移到前半句之前：兩段在工程裡並不相接。"""
    edit(project, "move", start=10000)
    edit(project, "split", time_ms=12000)
    edit(project, "move", clip=1, start=2000)
    assert [clip.source_in_ms for clip in project.video_tracks[0].clips] == [2000, 0]
    assert to_review(project) == {"hello world": CUT} and times(project)["yes"] == (3500, 4500)


@pytest.mark.parametrize("cut, shown", [(1400, (8000, 9600)), (2600, (1000, 2600))])
def test_the_longer_part_is_the_one_shown(project, cut, shown):
    edit(project, "split", time_ms=cut)
    edit(project, "move", clip=1, start=8000)
    assert times(project)["hello world"] == shown and to_review(project) == {"hello world": CUT}


def test_a_line_moved_by_hand_no_longer_follows(project):
    """使用者自己調過時間的字幕，之後剪片不能把它拉回原處。"""
    cue = project.cues[1]
    cue.start_ms, cue.end_ms = 3600, 4400
    edit(project, "move", start=10000)
    assert times(project)["hello world"] == (11000, 13000)
    by_hand = times(project)["yes"]
    edit(project, "trim", start=10000, end=13200)
    assert times(project)["yes"] == by_hand and "yes" not in to_review(project)


def test_a_word_cut_in_half_is_dropped_and_noticed(project):
    """剪掉 1.5–2 秒：hello 只剩一半，整個詞拿掉；world 完整留下並往前移。"""
    ripple_ranges_command(project, [(1500, 2000)]).redo()
    assert times(project) == {"world": (1500, 2500), "yes": (3000, 4000)}
    assert to_review(project) == {"world": CUT}


def three_words(big, world):
    data = bundle()
    text = "hello big world"
    data["captions"]["primary"]["captions"][0].update(text=text, anchors=[
        dict(text=word, char_start=text.index(word), char_end=text.index(word) + len(word), start_ms=at, precision="segment_start")
        for word, at in (("hello ", 1000), ("big ", big), ("world", world))])
    project = SubtitleProject(media=StudioMedia(path=""))
    project.validate()
    LinkImportCommand(project, data, media()).redo()
    return project


@pytest.mark.parametrize("big, world", [
    (2300, 2600),
    pytest.param(1400, 1700, marks=pytest.mark.xfail(strict=True, reason=(
        "產品缺陷：剪掉中間的詞後，前半句被移到較長的後半句的時間，兩句疊在一起"))),
])
def test_removing_a_word_leaves_the_words_around_it_where_they_are_said(big, world):
    project = three_words(big, world)
    ripple_ranges_command(project, [(big, world)]).redo()
    assert times(project) == {"hello": (1000, big), "world": (big, 3000 - (world - big)), "yes": (3500 - (world - big), 4500 - (world - big))}


def test_a_second_copy_of_the_same_video_does_not_pull_the_captions(project):
    """同一支影片在別處又放了一次：字幕屬於原來那一段。"""
    lane = project.video_tracks[0]
    twin = copy.deepcopy(lane.clips[0])
    twin.id, twin.timeline_in_ms, twin.timeline_out_ms = "twin", 20000, 26000
    lane.clips.append(twin)
    edit(project, "move", clip=1, start=30000)
    assert times(project) == {"hello world": (1000, 3000), "yes": (3500, 4500)} and to_review(project) == {}
    edit(project, "trim", clip=0, start=3000, end=6000)
    assert to_review(project) == {"hello world": GONE}


@pytest.fixture
def timed():
    """有些下載字幕每個詞還有結束時間：hello 1.0–1.4 秒、world 2.0–2.9 秒。"""
    data = bundle()
    for anchor, end in zip(data["captions"]["primary"]["captions"][0]["anchors"], (1400, 2900)):
        anchor.update(end_ms=end, precision="segment_interval")
    project = SubtitleProject(media=StudioMedia(path=""))
    project.validate()
    LinkImportCommand(project, data, media()).redo()
    return project


def ends(project):
    return [(row["text"], row["start_ms"], row.get("end_ms"), row["precision"]) for row in cue_start_anchors(project, project.cues[0])]


@pytest.mark.parametrize("start, end, expected", [
    (0, 6000, [("hello ", 1000, 1400, "segment_interval"), ("world", 2000, 2900, "segment_interval")]),
    (0, 2900, [("hello ", 1000, 1400, "segment_interval"), ("world", 2000, 2900, "segment_interval")]),
    (0, 2899, [("hello ", 1000, 1400, "segment_interval"), ("world", 2000, None, "segment_start")]),
    (0, 2000, [("hello ", 1000, 1400, "segment_interval")]),
    (1000, 1400, [("hello ", 1000, 1400, "segment_interval")]),
    (1001, 6000, [("world", 2000, 2900, "segment_interval")]),
])
def test_a_words_end_is_kept_only_while_it_is_still_in_the_picture(timed, start, end, expected):
    edit(timed, "trim", start=start, end=end)
    assert ends(timed) == expected
    edit(timed, "move", start=10000)
    delta = 10000 - start
    assert ends(timed) == [(text, at + delta, stop and stop + delta, kind) for text, at, stop, kind in expected]


@pytest.fixture
def gappy():
    """中間的詞沒有時間：不能當逐字時間，但知道 hello、world、again 從哪裡開始。"""
    data = bundle()
    text = "hello big world again"
    data["captions"]["primary"]["captions"][0].update(text=text, anchors=[
        dict(text=word, char_start=text.index(word), char_end=text.index(word) + len(word), start_ms=at, precision="segment_start")
        for word, at in (("hello ", 1000), ("world ", 1700), ("again", 2400))])
    project = SubtitleProject(media=StudioMedia(path=""))
    project.validate()
    LinkImportCommand(project, data, media(), position_ms=10000).redo()
    assert words(project) == []
    return project


@pytest.mark.parametrize("splits, expected", [
    ([9], [(11000, 11700), (11700, 13000)]),
    ([15], [(11000, 12400), (12400, 13000)]),
    ([9, 15], [(11000, 11700), (11700, 12400), (12400, 13000)]),
    ([8], [(11000, 11700), (11700, 13000)]),
    ([5], []), ([7], []), ([10], []), ([20], []), ([5, 9], []),
])
def test_a_line_is_split_where_the_next_word_is_known_to_start(gappy, splits, expected):
    """hello␣(5) big␣(9) world␣(15) again：不知道 big 何時開始，就不猜。"""
    assert allocate_split_times(gappy.cues[0], splits, project=gappy) == (expected, not expected)


@pytest.mark.parametrize("onset, allowed", [(1049, False), (1050, True), (2950, True), (2951, False)])
def test_no_part_is_shorter_than_can_be_read(gappy, onset, allowed):
    receipt = gappy.studio_state["caption_timeline"]["instances"][gappy.cues[0].id]
    receipt["segment_anchors"][1]["start_ms"] = 10000 + onset
    pieces, refused = allocate_split_times(gappy.cues[0], [9], project=gappy)
    assert pieces == ([(11000, 10000 + onset), (10000 + onset, 13000)] if allowed else []) and refused is not allowed


@pytest.mark.parametrize("precision", ["estimated", "shared_segment", "row_start"])
def test_a_guessed_start_is_not_used_to_split(gappy, precision):
    receipt = gappy.studio_state["caption_timeline"]["instances"][gappy.cues[0].id]
    receipt["segment_anchors"][1]["precision"] = precision
    assert allocate_split_times(gappy.cues[0], [9], project=gappy) == ([], True)


def test_known_starts_survive_a_split_and_a_merge(gappy):
    cue = gappy.cues[0]
    halves = split_cue_command(gappy, cue.id, 11700, "hello big ", "world again")
    halves.redo()
    left, right = gappy.cues[:2]
    assert (left.text, right.text) == ("hello big ", "world again")
    assert [(row["text"], row["char_start"], row["start_ms"]) for row in cue_start_anchors(gappy, left)] == [("hello ", 0, 11000)]
    assert [(row["text"], row["char_start"], row["start_ms"]) for row in cue_start_anchors(gappy, right)] == [
        ("world ", 0, 11700), ("again", 6, 12400)]
    assert allocate_split_times(right, [5], project=gappy) == ([(11700, 12400), (12400, 13000)], False)
    merge_cues_command(gappy, [left.id, right.id]).redo()
    whole = gappy.cues[0]
    starts = {row["text"]: (row["char_start"], row["start_ms"]) for row in cue_start_anchors(gappy, whole)}
    if whole.text == "hello big world again":
        assert starts == {"hello ": (0, 11000), "world ": (10, 11700), "again": (16, 12400)}
    else:
        assert starts == {}, "合併時改了文字，位置就不能沿用"


def test_other_captions_are_left_alone(project):
    own = copy.deepcopy(project.cues[0])
    own.id, own.text, own.start_ms, own.end_ms = "own", "自己加的", 5000, 5500
    project.cues.append(own)
    edit(project, "trim", start=1500, end=6000)
    assert times(project)["自己加的"] == (5000, 5500) and "自己加的" not in to_review(project)
