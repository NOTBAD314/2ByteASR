"""時間軸上「這裡是哪一段、有哪些候選片段與標記」的快速查詢，要和一段一段慢慢找的答案相同；每次編輯後也一樣。"""
import copy
import random

import pytest

from twobyteasr.timeline.studio_edit_sequence import (EditSequence, EditSequenceRuntime, HighlightCandidate, TimelineMarker,
                                                      VideoSegment, next_edit_ms, previous_edit_ms)

SOURCES = ("a.mp4", "b.mp4")


def random_sequence(pick):
    segments, at = [], pick.choice([0, 0, 300])
    for n in range(pick.randrange(1, 9)):
        length, start, speed = pick.randrange(200, 3000), pick.randrange(0, 9000), pick.choice([1, 1, 1, 2, .5])
        segments.append(VideoSegment(f"s{n}", pick.choice(SOURCES), start, start + round(length * speed), at, at + length))
        at += length + pick.choice([0, 0, 0, pick.randrange(50, 700)])
    candidates = []
    for n in range(pick.randrange(0, 12)):
        start = pick.randrange(0, 9000)
        candidates.append(HighlightCandidate(f"c{n}", f"候選 {n}", start, start + pick.randrange(100, 4000), source_path=pick.choice([*SOURCES, ""]),
                                             status=pick.choice(["suggested", "accepted", "ignored"]),
                                             range_status=pick.choice(["suggested", "manual", "unconfirmed"])))
    markers = [TimelineMarker(f"m{n}", pick.randrange(0, at + 500), f"標記 {n}") for n in range(pick.randrange(0, 8))]
    return EditSequence(source_path="a.mp4", source_duration_ms=20_000, segments=segments, clip_candidates=candidates, markers=markers)


def moments(sequence, pick):
    edges = [t for s in sequence.segments for t in (s.timeline_in_ms, s.timeline_out_ms)] + [m.time_ms for m in sequence.markers]
    return sorted({max(0, t + d) for t in edges for d in (-1, 0, 1)} | {pick.randrange(0, 12_000) for _ in range(20)})


def showing(sequence, at):
    end = max((s.timeline_out_ms for s in sequence.segments), default=0)
    return next((s for s in sequence.segments if s.timeline_in_ms <= at < s.timeline_out_ms or at == end == s.timeline_out_ms), None)


def places(sequence, candidate):
    """候選片段在時間軸上出現的每一處：同一個檔案、來源範圍重疊的每一段，照那一段的速度換算。"""
    if candidate.clip_range is None or candidate.status == "ignored":
        return []
    found = []
    for s in sequence.segments:
        low, high = max(candidate.source_in_ms, s.source_in_ms), min(candidate.source_out_ms, s.source_out_ms)
        if high > low and candidate.source_path in ("", s.source_path):
            pace = (s.timeline_out_ms - s.timeline_in_ms) / (s.source_out_ms - s.source_in_ms)
            found.append((s.timeline_in_ms + round((low - s.source_in_ms) * pace), s.timeline_in_ms + round((high - s.source_in_ms) * pace)))
    return found


def check(runtime, pick):
    sequence = runtime.sequence
    assert (runtime.segment_by_id, runtime.candidate_by_id, runtime.marker_by_id) == tuple(
        {item.id: item for item in items} for items in (sequence.segments, sequence.clip_candidates, sequence.markers))
    for at in moments(sequence, pick):
        assert runtime.segment_at(at) is showing(sequence, at), at
        assert runtime.visible_markers(at, at + 1) == tuple(m for m in sequence.markers if m.time_ms == at)
        first = next((s for s in sequence.segments if s.source_in_ms <= at < s.source_out_ms), None)
        tail = sequence.segments[-1]
        assert runtime.segment_for_source(at) is (first or (tail if at == tail.source_out_ms else None)), at
    for _ in range(30):
        start = pick.randrange(0, 12_000)
        end = start + pick.choice([1, 40, 2000])
        assert {s.id for s in runtime.visible_segments(start, end)} == {s.id for s in sequence.segments if s.timeline_in_ms < end and s.timeline_out_ms > start}
        seen = [c.id for c in runtime.visible_candidates(start, end)]
        assert len(seen) == len(set(seen)), "跨好幾段的候選只列一次"
        assert set(seen) == {c.id for c in sequence.clip_candidates if any(a < end and b > start for a, b in places(sequence, c))}
        assert {m.id for m in runtime.visible_markers(start, end)} == {m.id for m in sequence.markers if start <= m.time_ms < end}


@pytest.mark.parametrize("seed", range(40))
def test_quick_answers_equal_slow_ones_before_and_after_edits(seed):
    pick = random.Random(seed)
    runtime = EditSequenceRuntime(random_sequence(pick))
    runtime.reindex()
    check(runtime, pick)
    revision = runtime.revision
    other = copy.deepcopy(runtime)
    assert other.revision == revision
    runtime.replace(random_sequence(pick))
    assert runtime.revision > revision, "內容換了，看版本決定要不要重畫的畫面才會更新"
    check(runtime, pick)
    check(other, pick)
    assert not {id(s) for s in other.sequence.segments} & {id(s) for s in runtime.sequence.segments}


@pytest.mark.parametrize("seed", range(20))
def test_jumping_between_cuts_visits_every_cut_once(seed):
    """從頭一直按「下一個剪輯點」會停在每一段的結尾；從尾巴往回按會停在每一段的開頭。"""
    sequence = random_sequence(random.Random(seed))
    at = 0
    for s in sequence.segments:  # 沒有空白的時間軸
        at, s.timeline_in_ms, s.timeline_out_ms = at + s.timeline_out_ms - s.timeline_in_ms, at, at + s.timeline_out_ms - s.timeline_in_ms
    end, stops, now = at, [], 0
    while (now := next_edit_ms(sequence, now)) is not None:
        stops.append(now)
        assert len(stops) < 50
    assert stops == [s.timeline_out_ms for s in sequence.segments] and next_edit_ms(sequence, end + 5) is None
    stops, now = [], end
    while (now := previous_edit_ms(sequence, now)) is not None:
        stops.append(now)
        assert len(stops) < 50
    assert stops == [s.timeline_in_ms for s in reversed(sequence.segments)]
    for s in sequence.segments:
        assert previous_edit_ms(sequence, s.timeline_in_ms + 1) == s.timeline_in_ms and next_edit_ms(sequence, s.timeline_out_ms - 1) == s.timeline_out_ms


def test_locks_and_selection_are_read_back_as_they_were():
    for locked in (True, False):
        for empty in (True, False):
            before = random_sequence(random.Random(1))
            before.video_track_locked, before.empty_timeline, before.selected_segment_id = locked, empty, "s0"
            before.danmaku_path, before.in_point_ms, before.out_point_ms = "chat.xml", 100, 900
            after = EditSequence.from_dict(before.to_dict())
            assert after == before and (after.video_track_locked, after.empty_timeline) == (locked, empty)
