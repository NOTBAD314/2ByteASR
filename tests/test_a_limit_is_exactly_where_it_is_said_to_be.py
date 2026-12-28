"""規則寫的是「最多」「一半以上」「結束不晚於開始」，剛好等於的那一個要算對邊：
差一個就會多送一次付費請求、留下沒有內容的片段，或把使用者已經決定過的剪輯候選當成新的。"""
import pytest

from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track  # noqa: F401  (fixture)
from twobyteasr.exports.srt_codec import parse_srt
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules.subtitle_translation import plan_batches
from twobyteasr.timeline.studio_edit_commands import replace_candidates_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of
from twobyteasr.timeline.studio_media_pool import relink_media_asset


@pytest.mark.parametrize("end, problem", [("00:00:02,001", False), ("00:00:02,000", True), ("00:00:01,999", True)])
def test_a_line_that_ends_when_it_starts_is_reported(end, problem):
    rows, errors = parse_srt(f"1\n00:00:02,000 --> {end}\n字幕\n\n")
    assert len(rows) == 1 and errors == ([(1, "结束时间不晚于开始时间")] if problem else [])


def batches(lengths, **limits):
    cues = [StudioCue(f"c{n}", n * 1000, n * 1000 + 900, "字" * length, speaker_id="S1") for n, length in enumerate(lengths)]
    p = SubtitleProject(media=StudioMedia("a.mp4", duration_ms=len(cues) * 1000 + 1000), cues=cues)
    p.validate()
    return [[line.id for line in batch.lines if line.translate] for batch in plan_batches(p, None, context_cues=0, **limits)]


@pytest.mark.parametrize("count, sizes", [(1, [1]), (3, [3]), (4, [3, 1]), (6, [3, 3]), (7, [3, 3, 1])])
def test_a_batch_is_filled_to_its_number_of_lines_and_no_further(count, sizes):
    assert [len(batch) for batch in batches([5] * count, max_items=3, max_chars=1000)] == sizes


@pytest.mark.parametrize("lengths, sizes", [([10, 10], [2]), ([10, 11], [1, 1]), ([21, 1], [1, 1]), ([5, 15, 1], [2, 1])])
def test_a_batch_is_filled_to_its_number_of_characters_and_no_further(lengths, sizes):
    assert [len(batch) for batch in batches(lengths, max_items=40, max_chars=20)] == sizes


@pytest.mark.parametrize("length, left", [(3000, [(0, 3000)]), (3001, [(0, 3001), (3000, 3001)]), (4000, [(0, 4000), (3000, 4000)])])
def test_a_shorter_film_leaves_no_empty_clip(project, length, left):
    """第二段從素材的第 3 秒開始；換成剛好 3 秒的檔案，那一段就沒有畫面可放。"""
    track, lane = second_track(project), linked_lane(project, second_track(project))
    for row in (track, lane):
        row.clips[1].source_in_ms, row.clips[1].timeline_out_ms = 3000, 22000
    project.validate()
    asset = next(item for item in project.media_pool if item.asset_id == track.clips[0].asset_id)
    relink_media_asset(project, asset.asset_id, asset.canonical_source, identity={"duration_ms": length, "has_audio": True, "has_video": True, "width": 64, "height": 36, "fps": 25})
    project.validate()
    for row in (second_track(project), linked_lane(project, second_track(project))):
        assert [(clip.source_in_ms, clip.source_out_ms) for clip in row.clips] == left
        assert all(clip.timeline_out_ms - clip.timeline_in_ms == clip.source_out_ms - clip.source_in_ms > 0 for clip in row.clips)


@pytest.mark.parametrize("start, same", [(15000, True), (15001, False), (20000, False), (5000, True), (4999, False)])
def test_a_decision_is_kept_when_at_least_half_of_the_moment_is_the_same(project, start, same):
    """使用者已經決定不要的 10–20 秒；重新分析後的候選與它重疊一半以上，就還是「不要」。"""
    film = sequence_of(project).source_path
    sequence_of(project).clip_candidates = [HighlightCandidate("old", "舊", 10000, 20000, status="ignored", source_path=film)]
    replace_candidates_command(project, [HighlightCandidate("new", "新", start, start + 10000, source_path=film)], preserve_decisions=True).redo()
    found = {item.id: item.status for item in sequence_of(project).clip_candidates}
    assert found == ({"old": "ignored"} if same else {"old": "ignored", "new": "suggested"})
