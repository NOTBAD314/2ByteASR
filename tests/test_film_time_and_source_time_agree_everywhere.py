"""時間軸時間與原片時間互換、從某處往後全選、拖曳複製：每一段、每一軌都要對。"""
import copy

import pytest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_locks_hold_for_every_edit import app, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
from twobyteasr.timeline.studio_sequence_mapper import (contiguous_successor, export_source_slices, map_playhead_between_sequences, open_preview_position,
                                                        source_to_timeline, timeline_to_source)
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, forward_selection


def cut():
    """三段：原速、兩倍速（原片順序在前面）、空隙之後另一個檔案的一段。"""
    return EditSequence(source_path="主片.mp4", segments=[
        VideoSegment("a", "", 5000, 7000, 0, 2000), VideoSegment("b", "", 1000, 3000, 2000, 3000), VideoSegment("c", "另一片.mp4", 400, 1400, 4000, 5000)])


# ---- 換算 --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("film, source, owner, path", [
    (0, 5000, "a", "主片.mp4"), (1999, 6999, "a", "主片.mp4"), (2000, 1000, "b", "主片.mp4"), (2500, 2000, "b", "主片.mp4"), (4000, 400, "c", "另一片.mp4"),
    (4999, 1399, "c", "另一片.mp4"), (5000, 1400, "c", "另一片.mp4")])
def test_a_place_on_the_timeline_is_one_place_in_one_file(film, source, owner, path):
    sequence = cut()
    there = timeline_to_source(sequence, film)
    assert (there.source_ms, there.segment_id, there.source_path) == (source, owner, path)
    back = source_to_timeline(sequence, source, segment=next(row for row in sequence.segments if row.id == owner))
    assert (back.timeline_ms, back.segment_id, back.source_path) == (film, owner, path)


def test_an_empty_place_has_no_source():
    assert timeline_to_source(cut(), 3000) is None and timeline_to_source(cut(), 3999) is None
    assert source_to_timeline(cut(), 4000) is None and source_to_timeline(cut(), 3000) is None
    assert timeline_to_source(EditSequence(), 0) is None


def test_every_millisecond_goes_there_and_back():
    sequence = cut()
    for film in [*range(0, 3000, 7), *range(4000, 5000, 7)]:
        there = timeline_to_source(sequence, film)
        owner = next(row for row in sequence.segments if row.id == there.segment_id)
        assert owner.timeline_in_ms <= film < owner.timeline_out_ms and source_to_timeline(sequence, there.source_ms, segment=owner).timeline_ms == film


@pytest.mark.parametrize("change, follows", [
    ({}, True), (dict(source_path="別的.mp4"), False), (dict(timeline_in_ms=2001, timeline_out_ms=3001), False), (dict(source_in_ms=7001, source_out_ms=8001), False),
    (dict(source_out_ms=9000), False), (dict(timeline_out_ms=2000, source_out_ms=7000), False), (dict(source_path="主片.mp4"), True)],
    ids=["razor cut", "another file", "a gap", "a jump", "another speed", "nothing in it", "same file written out"])
def test_playing_on_over_a_cut_needs_the_very_next_picture(change, follows):
    """剪開但沒動過的地方可以直接播過去；差一格、換檔案、換速度都要重新定位。"""
    second = VideoSegment(**{**dict(id="b", source_path="", source_in_ms=7000, source_out_ms=8000, timeline_in_ms=2000, timeline_out_ms=3000), **change})
    first, last = VideoSegment("a", "", 5000, 7000, 0, 2000), VideoSegment("z", "", 0, 1000, 9000, 10_000)
    sequence = EditSequence(source_path="主片.mp4", segments=[last, second, first])
    assert contiguous_successor(sequence, first) is (second if follows else None)
    assert contiguous_successor(sequence, last) is None and contiguous_successor(sequence, VideoSegment("沒有", "", 0, 1, 0, 1)) is None


def test_the_last_two_pieces_are_joined_too():
    first, second = VideoSegment("a", "x.mp4", 0, 1000, 0, 1000), VideoSegment("b", "x.mp4", 1000, 2000, 1000, 2000)
    assert contiguous_successor(EditSequence(segments=[first, second]), first) is second


@pytest.mark.parametrize("before_ms, expected", [
    (500, (500, 500, "a")), (1200, (1000, 1500, "a2")), (1600, (1100, 1600, "a2")), (2500, (2000, 2500, "a2")), (3500, (2500, 3000, "a2"))])
def test_the_playhead_goes_to_the_next_picture_that_is_left(before_ms, expected):
    """剪掉 1–1.5 秒與 3 秒之後：停在留下的畫面上就不動；被剪掉的跳到右邊第一格；右邊沒有了就到結尾。"""
    before = EditSequence(source_path="主片.mp4", segments=[VideoSegment("a", "", 0, 4000, 0, 4000)])
    after = EditSequence(source_path="主片.mp4", segments=[VideoSegment("a", "", 0, 1000, 0, 1000), VideoSegment("a2", "", 1500, 3000, 1000, 2500)], segment_lineage={"a2": ["a"]})
    there = map_playhead_between_sequences(before, after, before_ms)
    assert (there.timeline_ms, there.source_ms, there.segment_id) == expected and there.source_path == "主片.mp4"
    assert map_playhead_between_sequences(before, EditSequence(), before_ms) is None
    back = map_playhead_between_sequences(after, before, there.timeline_ms if there.timeline_ms < 2500 else 2499)
    assert back.segment_id == "a" and abs(back.timeline_ms - there.source_ms) <= 1, "復原後回到同一個畫面"


@pytest.mark.parametrize("saved, expected", [(-5, (0, 0)), (1200, (1200, 1200)), (5000, (5000, 4999)), (99_999, (5000, 4999))])
def test_reopening_at_the_very_end_shows_the_last_picture(saved, expected):
    """存檔時停在片尾：游標仍在片尾，但載入的是最後一格真的有的畫面。"""
    asked = []

    def find(at):
        asked.append(at)
        return dict(clip_id="c", timeline_in_ms=4000, timeline_out_ms=5000, source_in_ms=400, source_out_ms=1400, source_ms=1400) if 4000 <= at < 5000 else None

    logical, shown, target, tail = open_preview_position(saved, 5000, find)
    assert (logical, shown) == expected and asked[-1] == shown
    if expected[0] == 5000:
        assert target["source_ms"] == 1399 and tail == dict(source_range=(400, 1400), fallback_ms=4000, clip_id="c")
    else:
        assert target is None and tail is None


def test_an_end_that_is_an_empty_place_is_not_made_up():
    earlier = dict(clip_id="c", timeline_in_ms=0, timeline_out_ms=4000, source_in_ms=0, source_out_ms=4000, source_ms=3999)
    assert open_preview_position(5000, 5000, lambda at: earlier if at < 5000 else None) == (5000, 5000, None, None)
    assert open_preview_position(0, 0, lambda _at: None) == (0, 0, None, None)


@pytest.mark.parametrize("start, length, expected", [
    (None, None, [(5, 7), (1, 3), (.4, 1.4)]), (1500, 1000, [(6.5, 7), (1, 2)]), (3000, 1000, []), (2000, 2500, [(1, 3), (.4, .9)]), (4000, 0, [])])
def test_exported_ranges_read_the_right_parts_of_the_source(start, length, expected):
    assert export_source_slices(cut(), start, length) == [pytest.approx(pair) for pair in expected]


# ---- 往後全選、拖曳複製 ------------------------------------------------------------------------------------------

def test_selecting_everything_after_a_point_leaves_locked_tracks_out(project):  # noqa: F811
    song, second = song_lane(project), second_track(project)
    everything = forward_selection(project, 0)
    assert everything.cue_ids == {"host", "guest"} and {clip.id for clip in second.clips} <= everything.video_ids and {clip.id for clip in song.clips} <= everything.audio_ids
    later = forward_selection(project, 13_000)
    assert later.cue_ids == {"guest"}, "13 秒說完的那句不算在後面"
    assert [clip.id in later.video_ids for clip in sorted(second.clips, key=lambda clip: clip.timeline_in_ms)] == [True, True]
    assert forward_selection(project, 15_000).video_ids & {clip.id for clip in second.clips} == {max(second.clips, key=lambda clip: clip.timeline_in_ms).id}
    assert not forward_selection(project, song.clips[0].timeline_out_ms, lane=("audio", song.id)).audio_ids
    assert forward_selection(project, song.clips[0].timeline_out_ms - 1, lane=("audio", song.id)).audio_ids == {song.clips[0].id}
    second.locked = song.locked = True
    rest = forward_selection(project, 0, locked_speakers=("S1",))
    assert rest.cue_ids == {"guest"} and not rest.video_ids & {clip.id for clip in second.clips} and not rest.audio_ids & {clip.id for clip in song.clips}
    for lane in (("video", second.id), ("audio", song.id), ("subtitle", "S1")):
        chosen = forward_selection(project, 0, lane=lane, locked_speakers=("S1",))
        assert not (chosen.video_ids or chosen.audio_ids or chosen.cue_ids), lane


def test_copies_are_put_in_order_and_never_before_the_start(project):  # noqa: F811
    """把後面的字幕和音樂往前複製：最早的那個停在開頭，相對距離不變，清單照時間排。"""
    song = song_lane(project)
    before = copy.deepcopy(project.to_dict())
    host, guest = (cue.text for cue in project.cues)
    command = copy_selection_command(project, ClipSelection(cue_ids={"guest"}, audio_ids={song.clips[0].id}), -50_000)
    command.redo()
    lane = next(track for track in project.audio_tracks if track.id == song.id)
    assert [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in lane.clips] == [(0, 8000), (12_000, 20_000)]
    assert [(cue.start_ms, cue.end_ms, cue.text) for cue in project.cues] == [(9000, 11_000, guest), (11_000, 13_000, host), (21_000, 23_000, guest)]
    assert command.copied_selection.cue_ids == {project.cues[0].id} and command.copied_selection.audio_ids == {lane.clips[0].id}
    command.undo()
    assert project.to_dict()["cues"] == before["cues"] and project.to_dict()["audio_tracks"] == before["audio_tracks"]


def test_copying_nothing_that_may_be_copied_says_so(project):  # noqa: F811
    with pytest.raises(ValueError, match="没有可复制"):
        copy_selection_command(project, ClipSelection(cue_ids={"host"}), 1000, locked_speakers=("S1",))


# ---- 剪輯改過之後，改一句字幕的時間 --------------------------------------------------------------------------

def recognised(*segments):
    """對著剪好的時間軸辨識出來的字幕；``segments``：(編號, 檔案, 原片起, 迄, 時間軸起, 迄)。"""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    p = SubtitleProject(StudioMedia("主片.mp4", duration_ms=60_000), cues=[StudioCue("第一句", 500, 1500, "第一句"), StudioCue("第二句", 2200, 2800, "第二句")])
    captured = EditSequence(source_path="主片.mp4", segments=[VideoSegment(*row) for row in segments])
    p.generation_metadata["timeline_recognition"] = dict(sequence=copy.deepcopy(captured.to_dict()))
    return p


CAPTURED = (("a", "主片.mp4", 10_000, 12_000, 0, 2000), ("b", "主片.mp4", 20_000, 22_000, 2000, 3000))


def now_cut(p, *segments, lineage=None):
    from twobyteasr.timeline.studio_edit_sequence import store_sequence
    store_sequence(p, EditSequence(source_path="主片.mp4", segments=[VideoSegment(*row) for row in segments], segment_lineage=lineage or {}))
    p.render_settings.pop("_cue_domain", None)
    return p


@pytest.mark.parametrize("segments, lineage, line, asked, written", [
    # 整段往後搬 4 秒：改後的時間減去 4 秒
    ([("a", "主片.mp4", 10_000, 12_000, 4000, 6000), CAPTURED[1]], {}, 0, (4600, 5400), (600, 1400)),
    # 兩倍速那段（原片 2 秒放成 1 秒）改回原速：同一句話佔的時間變兩倍，寫回時要除回來
    ([CAPTURED[0], ("b", "主片.mp4", 20_000, 22_000, 5000, 7000)], {}, 1, (5400, 6600), (2200, 2800)),
    # 剪開成兩段、後半搬走：只認得後半段的那一句
    ([("a", "主片.mp4", 10_000, 10_400, 0, 400), ("a2", "主片.mp4", 10_400, 12_000, 8000, 9600)], {"a2": ["a"]}, 0, (8100, 9100), (500, 1500)),
    # 時間超出那一段：不猜
    ([("a", "主片.mp4", 10_000, 12_000, 4000, 6000)], {}, 0, (3900, 5000), None),
    ([("a", "主片.mp4", 10_000, 12_000, 4000, 6000)], {}, 0, (5000, 6001), None),
    # 那一段換成別的檔案，或整段刪掉
    ([("a", "別的.mp4", 10_000, 12_000, 4000, 6000)], {}, 0, (4600, 5400), None),
    ([CAPTURED[1]], {}, 0, (2100, 2400), None),
    # 另一段的時間不能借用
    ([CAPTURED[0], CAPTURED[1], ("c", "主片.mp4", 10_000, 12_000, 7000, 9000)], {}, 0, (7500, 8500), None)],
    ids=["moved", "speed changed", "cut and moved", "starts before", "ends after", "other file", "deleted", "unrelated copy"])
def test_a_new_time_is_written_back_to_the_moment_it_was_heard(segments, lineage, line, asked, written):
    from twobyteasr.timeline.studio_edit_sequence import map_timing_to_source
    p = recognised(*CAPTURED)
    now_cut(p, *segments, lineage=lineage)
    assert map_timing_to_source(p, p.cues[line], *asked) == written


def test_an_unchanged_cut_takes_the_time_as_it_is():
    from twobyteasr.timeline.studio_edit_sequence import map_timing_to_source, sequence_of
    p = now_cut(recognised(*CAPTURED), *CAPTURED)
    p.generation_metadata["timeline_recognition"]["sequence"] = copy.deepcopy(sequence_of(p).to_dict())
    assert map_timing_to_source(p, p.cues[0], 100, 2900) == (100, 2900)


# ---- 舊專案存下的說話時間 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("stored, read", [
    ([[1, 2], [1.5, 2.25]], [(1000, 2000), (1500, 2250)]), ([[100, 250], [1300, 1700]], [(100, 250), (1300, 1700)]), ([[99, 100]], [(99, 100)]), ([[98, 99]], [(98_000, 99_000)]),
    ([[100.0, 101]], [(100_000, 101_000)]), ([[2, 1], [3, 3], [4, 5]], [(4000, 5000)]), ([[True, 2], [1, True], [1, 2]], [(1000, 2000)]), ([["x", 2], [None, 1], [1], "12", 7, None, [1, 2, "字"]], [(1000, 2000)]),
    ([dict(start=1.2, end=1.9), dict(begin=2, finish=3), dict(start_ms=10, end_ms=20), dict(start_ms=5, end=1), dict(start=1)], [(1200, 1900), (2000, 3000), (10, 20), (5, 1000)]), ("abc", []), (None, []), ({"a": 1}, []),
    ([[float("inf"), 1], [0, 1]], [(0, 1000)])])
def test_stored_times_in_seconds_and_in_milliseconds_are_told_apart(stored, read):
    from twobyteasr.timeline.studio_timing import _points
    assert _points(stored) == read


def test_a_broken_record_does_not_hide_the_good_ones():
    """一句有好幾份紀錄：壞掉的跳過；每份只取一種寫法，不重複計算；依據只列一次。"""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.timeline.studio_timing import recommend_cue_alignment
    cue = StudioCue("a", 1000, 3000, "一句", evidence_refs=["壞", "沒有", "一", "二"])
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[cue])
    p.asr_evidence = {"壞": "不是紀錄", "一": {"words": [[1.2, 1.5]], "tokens": [[0.7, 3.3]], "vad": [[1100, 2000]], "regions": [[700, 3300]]}, "二": {"alignment": [[1.6, 2.8]], "speech_regions": [[2100, 2700]]}}
    row = recommend_cue_alignment(p, cue)
    assert (row.recommended_start, row.recommended_end) == (1200, 2700) and row.evidence == ("首字/末字时间", "语音起止") and row.confidence == .9
    assert row.start_reason == row.end_reason == "首字/末字时间 + 语音起止" and row.changed
    p.asr_evidence["二"] = {"alignment": [[1.6, 3.0]]}
    p.asr_evidence["一"].pop("vad"), p.asr_evidence["一"].pop("regions")
    row = recommend_cue_alignment(p, cue)
    assert (row.recommended_start, row.recommended_end) == (1200, None) and row.changed and row.evidence == ("首字/末字时间",) and row.confidence < .9


@pytest.mark.parametrize("text, at, reason", [("一", 1500, "single_character"), ("一二", 1020, "too_short")])
def test_what_cannot_be_split_says_why(text, at, reason):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.timeline.studio_timing import describe_split
    found = describe_split(StudioCue("a", 1000, 3000 if len(text) < 2 else 1040, text), at)
    assert not hasattr(found, "left_text") and found.reason == reason


def test_a_word_cut_near_the_end_moves_only_if_enough_is_left():
    """切在字的中間會移到下一個字；移過去右邊剩太短就留在原處，那個字歸左邊。"""
    from types import SimpleNamespace
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.timeline.studio_timing import describe_split
    words = tuple(SimpleNamespace(text=text, start_ms=a, end_ms=b, char_start=at, char_end=at + 1) for text, a, b, at in (("甲", 1000, 1500, 0), ("乙", 1500, 1950, 1)))
    for end, cut, why in ((1580, 1500, "snapped_to_word_boundary"), (1579, 1400, "inside_token_kept_left")):
        found = describe_split(StudioCue("a", 1000, end, "甲乙"), 1400, alignment=(words, "exact_token_text"), min_duration_ms=80)
        assert (found.split_ms, found.timing_reason, found.left_text, found.right_text) == (cut, why, "甲", "乙")
