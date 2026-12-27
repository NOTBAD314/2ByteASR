"""精彩片段：按「生成剪輯」得到的就是選的範圍，字幕跟著聲音走；回到完整錄影時一個字、一毫秒都不少。"""
import random

import pytest

from tests.test_long_projects_edit_like_short_ones import project as film
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, replace_candidates_command, restore_full_sequence_command, ripple_trim_command, set_video_lock_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of
from twobyteasr.timeline.studio_media_pool import primary_video_track_id, track_by_id

WHOLE = 400_000


def pick(name, start, end, **more):
    return HighlightCandidate(name, name, start, end, **dict(dict(status="accepted"), **more))


def simple(tmp_path, seed=1, count=40):
    """一條主影片、每句都有字詞時間的長錄影。"""
    from twobyteasr.timeline.studio_media_pool import add_video_clip, sync_linked_av_contract
    p = film(tmp_path, seed, count)
    main = p.media_pool[0].asset_id
    p.video_tracks = p.video_tracks[:1]
    p.audio_tracks = [track for track in p.audio_tracks if track.linked_video_track_id == p.video_tracks[0].id]
    clip = add_video_clip(p, p.video_tracks[0].id, main, timeline_in_ms=0)
    clip.source_in_ms, clip.source_out_ms, clip.timeline_out_ms = 0, WHOLE, WHOLE
    sync_linked_av_contract(p)
    p.validate()
    return p


def lines(p):
    return sorted((cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in p.cues)


def pieces(p):
    return [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in track_by_id(p, primary_video_track_id(p)).clips]


@pytest.mark.parametrize("seed", range(4))
def test_the_cut_is_the_picked_ranges_in_the_picked_order(tmp_path, seed):
    p, rng = simple(tmp_path, seed), random.Random(seed)
    cues = sorted(p.cues, key=lambda cue: cue.start_ms)
    whole = lines(p)
    late, early = cues[rng.randrange(8, 11)], cues[rng.randrange(1, 4)]
    ranges = [(late.start_ms, late.end_ms), (early.start_ms, early.end_ms)]              # 後面的先放
    before = pieces(p)
    command = generate_edit_command(p, [pick(f"h{n}", *span) for n, span in enumerate(ranges)])
    command.redo()
    at, wanted = 0, []
    for start, end in ranges:
        wanted.append((start, end, at, at + end - start))
        at += end - start
    assert pieces(p) == wanted
    kept = [(row[0], row[2]) for row in lines(p)]
    assert (0, late.text) in [(start, text) for start, text in kept]
    assert (late.end_ms - late.start_ms, early.text) in kept
    command.undo()
    assert pieces(p) == before and lines(p) == whole
    command.redo()
    assert pieces(p) == wanted


@pytest.mark.parametrize("seed", range(4))
def test_going_back_to_the_whole_recording_loses_nothing(tmp_path, seed):
    p = simple(tmp_path, seed)
    whole, cues = lines(p), sorted(p.cues, key=lambda cue: cue.start_ms)
    generate_edit_command(p, [pick("a", cues[2].start_ms, cues[4].end_ms), pick("b", cues[9].start_ms, cues[9].end_ms)]).redo()
    cut = lines(p)
    assert cut != whole
    back = restore_full_sequence_command(p)
    back.redo()
    assert lines(p) == whole and pieces(p) == [(0, WHOLE, 0, WHOLE)]
    back.undo()
    assert lines(p) == cut
    back.redo()
    assert lines(p) == whole
    assert restore_full_sequence_command(p) is None                   # 已經是完整錄影，不再多一步


def test_the_same_choice_twice_adds_no_step(tmp_path):
    p = simple(tmp_path)
    choice = [pick("a", 1000, 9000), pick("b", 20_000, 26_000)]
    generate_edit_command(p, choice).redo()
    assert generate_edit_command(p, choice) is None
    assert generate_edit_command(p, choice[::-1]) is not None         # 順序不同就是另一種剪法
    assert generate_edit_command(p, [pick("a", 1000, 9001), choice[1]]) is not None


@pytest.mark.parametrize("start, end, fine", [(1000, 1040, True), (1000, 1039, False), (WHOLE - 40, WHOLE, True), (WHOLE - 39, WHOLE + 500, False), (WHOLE - 5000, WHOLE + 500, True)])
def test_a_range_too_short_to_show_is_refused(tmp_path, start, end, fine):
    p = simple(tmp_path)
    if fine:
        generate_edit_command(p, [pick("a", start, end)]).redo()
        assert pieces(p) == [(start, min(end, WHOLE), 0, min(end, WHOLE) - start)]
        return
    with pytest.raises(ValueError):
        generate_edit_command(p, [pick("a", start, end), pick("b", 2000, 9000)])      # 不能悄悄只做一半
    assert pieces(p) == [(0, WHOLE, 0, WHOLE)]


def test_only_accepted_highlights_are_used(tmp_path):
    p = simple(tmp_path)
    with pytest.raises(ValueError):
        generate_edit_command(p)
    replace_candidates_command(p, [pick("a", 1000, 5000, status="ignored"), pick("b", 8000, 9000), pick("c", 11_000, 12_000, status="suggested")]).redo()
    generate_edit_command(p).redo()
    assert pieces(p) == [(8000, 9000, 0, 1000)]
    assert [item.id for item in sequence_of(p).clip_candidates] == ["a", "b", "c"]     # 清單還在，可以改主意


def test_a_locked_picture_is_never_cut(tmp_path):
    p = simple(tmp_path)
    lock = set_video_lock_command(p, True)
    lock.redo()
    whole, before = lines(p), pieces(p)
    with pytest.raises(ValueError, match="锁定"):
        generate_edit_command(p, [pick("a", 1000, 5000)])
    for edge in ("start", "end"):
        ripple_trim_command(p, edge, 3000).redo()
    assert lines(p) == whole and pieces(p) == before
    lock.undo()
    cut = generate_edit_command(p, [pick("a", 1000, 5000)])
    cut.redo()
    set_video_lock_command(p, True).redo()
    with pytest.raises(ValueError, match="锁定"):
        restore_full_sequence_command(p)
    assert pieces(p) == [(1000, 5000, 0, 4000)]


# ---------------------------------------------------------------- 重新分析

def after_new_analysis(p, old, fresh):
    for item in fresh:
        item.source_path = p.media.path                               # 分析結果一定帶著是哪個檔案
    replace_candidates_command(p, old).redo()
    command = replace_candidates_command(p, fresh, preserve_decisions=True)
    command.redo()
    return {item.id: item for item in sequence_of(p).clip_candidates}, command


@pytest.mark.parametrize("start, end, same", [(15_000, 25_000, True), (15_001, 25_001, False), (10_000, 20_000, True), (12_000, 13_000, True), (20_000, 30_000, False)])
def test_a_decision_follows_the_same_moment_when_half_of_it_overlaps(tmp_path, start, end, same):
    p = simple(tmp_path)
    found, _ = after_new_analysis(p, [pick("old", 10_000, 20_000, status="ignored")], [pick("new", start, end, status="suggested")])
    if same:
        assert set(found) == {"old"} and found["old"].status == "ignored" and found["old"].source_in_ms == start
    else:
        assert set(found) == {"old", "new"}
        assert found["old"].status == "ignored" and found["new"].status == "suggested"


def test_a_range_moved_by_hand_stays_where_it_was_put(tmp_path):
    p = simple(tmp_path)
    mine = pick("old", 10_500, 19_500, user_adjusted=True, range_status="manual", key_moment_ms=12_345)
    found, command = after_new_analysis(p, [mine], [pick("new", 10_000, 20_000, status="suggested", key_moment_ms=11_000)])
    assert (found["old"].source_in_ms, found["old"].source_out_ms, found["old"].range_status, found["old"].key_moment_ms, found["old"].status) == (10_500, 19_500, "manual", 12_345, "accepted")
    command.undo()
    assert [(item.id, item.source_in_ms) for item in sequence_of(p).clip_candidates] == [("old", 10_500)]


def test_choices_the_new_analysis_missed_are_kept(tmp_path):
    p = simple(tmp_path)
    old = [pick("yes", 1000, 5000), pick("no", 30_000, 35_000, status="ignored"), pick("maybe", 50_000, 55_000, status="suggested"),
           pick("hand", 60_000, 65_000, status="suggested", origin="manual"), pick("moved", 70_000, 75_000, status="suggested", user_adjusted=True)]
    found, _ = after_new_analysis(p, old, [pick("new", 100_000, 110_000, status="suggested")])
    assert set(found) == {"new", "yes", "no", "hand", "moved"}


def test_one_decision_is_not_handed_to_two_highlights(tmp_path):
    p = simple(tmp_path)
    found, _ = after_new_analysis(p, [pick("old", 10_000, 20_000)], [pick("n1", 10_000, 19_000, status="suggested"), pick("n2", 11_000, 20_000, status="suggested")])
    assert [(item.id, item.status) for item in found.values()] == [("old", "accepted")]
