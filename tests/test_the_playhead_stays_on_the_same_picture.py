"""剪輯後播放頭要留在同一格畫面、標記不會重複也不會跑掉、放到畫布上的圖片要是它自己的大小與位置。"""
import copy
import math
import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QLineEdit, QWidget

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.timeline import layer_placement as place
from twobyteasr.timeline.studio_edit_sequence import EditSequence, TimelineMarker, VideoSegment, sequence_of
from twobyteasr.timeline.studio_sequence_mapper import (contiguous_successor, export_source_slices, map_playhead_between_sequences, restore_source_seconds,
                                                        source_to_timeline, timeline_to_source, write_mpv_edl)
from twobyteasr.timeline.timeline_markers import COLORS, add_or_edit, jump_marker, marker_command, next_rate


def edited(seed, rates=(1, 1, 2, .5), files=("甲.mp4", "乙.mp4")):
    pick, segments, at = random.Random(seed), [], 0
    for number in range(8):
        at += pick.choice([0, 0, 0, 640])
        rate, length = pick.choice(rates), pick.randrange(2, 60) * 40
        start = pick.randrange(0, 900) * 40
        segments.append(VideoSegment(f"s{number}", pick.choice(files), start, start + round(length * rate), at, at + length))
        at += length
    return EditSequence(source_path=files[0], source_duration_ms=60_000, segments=segments)


@pytest.mark.parametrize("seed", range(12))
def test_every_moment_has_one_picture_and_goes_back_to_itself(seed):
    sequence, pick = edited(seed), random.Random(seed)
    total = sequence.timeline_duration_ms
    for time in [-5, 0, total - 1, total, total + 900, *(pick.randrange(0, total) for _ in range(200))]:
        found = timeline_to_source(sequence, time)
        at = max(0, time)
        owner = next((s for s in sequence.segments if s.timeline_in_ms <= at < s.timeline_out_ms), sequence.segments[-1] if at >= total else None)
        if owner is None:
            assert found is None, "空隙沒有畫面"
            continue
        rate = owner.source_duration_ms / owner.duration_ms
        wanted = min(owner.source_out_ms, owner.source_in_ms + (at - owner.timeline_in_ms) * rate)
        assert (found.timeline_ms, found.segment_id, found.source_path) == (at, owner.id, owner.source_path) and abs(found.source_ms - wanted) <= .5
        back = source_to_timeline(sequence, found.source_ms, segment=owner)
        if found.source_ms < owner.source_out_ms:
            assert abs(back.timeline_ms - at) <= max(1, 1 / rate) and back.segment_id == owner.id
        assert restore_source_seconds(sequence, at) == (None if not at and sequence.is_linear_source() else found.source_ms / 1000)


@pytest.mark.parametrize("lengths, plain", [
    ([(9000, 9000)], True), ([(4000, 4000), (5000, 5000)], True),
    ([(9000, 4500)], False), ([(9000, 18000)], False), ([(4000, 4000), (5000, 2500)], False),
    ([(4000, 2000), (5000, 5000)], False), ([(4000, 2000), (5000, 7000)], False),              # 一快一慢，總長剛好和原片一樣
])
def test_only_a_film_at_its_own_speed_has_the_times_of_its_recording(lengths, plain):
    """整部影片都在、片段相接，也要每一段都是原速，錄影的時間才能直接當工程的時間。"""
    segments, source, at = [], 0, 0
    for number, (recorded, length) in enumerate(lengths):
        segments.append(VideoSegment(f"s{number}", "a", source, source + recorded, at, at + length))
        source, at = source + recorded, at + length
    sequence = EditSequence(source_path="a", source_duration_ms=9000, segments=segments)
    assert sequence.is_linear_source() is plain
    for time in (1, 1234, at // 2, at - 1):
        assert abs(restore_source_seconds(sequence, time) * 1000 - timeline_to_source(sequence, time).source_ms) < .001


def test_the_very_end_belongs_to_the_last_clip_only():
    sequence = EditSequence(source_path="a", source_duration_ms=9000, segments=[VideoSegment("x", "a", 0, 1000, 0, 1000), VideoSegment("y", "a", 5000, 6000, 1000, 2000)])
    assert source_to_timeline(sequence, 1000) is None and source_to_timeline(sequence, 6000).timeline_ms == 2000
    assert source_to_timeline(sequence, 5000).timeline_ms == 1000 and source_to_timeline(sequence, 999).timeline_ms == 999
    assert source_to_timeline(sequence, 6001) is None and source_to_timeline(sequence, 4999) is None


@pytest.mark.parametrize("seed", range(12))
def test_a_cut_leaves_the_playhead_on_its_picture(seed):
    """切開、刪掉一段、復原：同一個來源畫面還在就留在它上面；不在了就到右邊第一格還在的畫面。"""
    before, pick = edited(seed, rates=(1, 1, 2, .75), files=("甲.mp4",)), random.Random(seed)
    after = copy.deepcopy(before)
    index = pick.randrange(8)
    row = after.segments[index]
    rate = row.source_duration_ms / row.duration_ms
    cuts = sorted(pick.sample(range(1, max(4, row.duration_ms // 40)), 2)) if row.duration_ms >= 160 else [1, 1]
    a, b = (row.timeline_in_ms + 40 * cut for cut in cuts)
    if not row.timeline_in_ms < a < b < row.timeline_out_ms:
        pytest.skip("這段太短，切不出三塊")
    source = lambda time: row.source_in_ms + round((time - row.timeline_in_ms) * rate)
    left = VideoSegment("left", row.source_path, row.source_in_ms, source(a), row.timeline_in_ms, a)
    right = VideoSegment("right", row.source_path, source(b), row.source_out_ms, a, row.timeline_out_ms - (b - a))
    after.segments[index:index + 1] = [left, right]
    for later in after.segments[index + 2:]:
        later.timeline_in_ms -= b - a
        later.timeline_out_ms -= b - a
    after.segment_lineage = {"left": [row.id], "right": [row.id]}
    for time in range(0, before.timeline_duration_ms, 37):
        if timeline_to_source(before, time) is None:
            assert map_playhead_between_sequences(before, after, time) is None
            continue
        wanted = time if time < a else a if time < b else time - (b - a)
        found = map_playhead_between_sequences(before, after, time)
        assert abs(found.timeline_ms - wanted) <= max(1, 1 / rate), time
        if not a <= time < b and found.timeline_ms != a:  # 落在切口上的是右邊那一格
            again = map_playhead_between_sequences(after, before, found.timeline_ms)
            assert abs(again.timeline_ms - time) <= 2 * max(1, 1 / rate), "復原後回到原來那格"


@pytest.mark.parametrize("rate", [1., 2., .75, .5, .25])
def test_an_edit_elsewhere_never_moves_the_playhead(rate):
    """放慢到一半以下的片段，播放頭停在最後一兩毫秒時，改別的地方以前會讓它跳到整條時間軸的結尾。"""
    before = EditSequence(source_path="a", source_duration_ms=20_000, segments=[VideoSegment("x", "a", 0, round(2000 * rate), 0, 2000), VideoSegment("y", "a", 9000, 12_000, 2000, 5000)])
    after = copy.deepcopy(before)
    after.segments[1].source_out_ms, after.segments[1].timeline_out_ms = 11_000, 4000
    for time in range(1900, 2100):
        assert abs(map_playhead_between_sequences(before, after, time).timeline_ms - time) <= max(1, 1 / rate), time


@pytest.mark.parametrize("change, goes_on", [({}, True), (dict(source_path="b"), False), (dict(source_in_ms=1001), False), (dict(source_in_ms=999), False), (dict(timeline_in_ms=1040), False),
                                             (dict(source_out_ms=3000), False), (dict(source_path=""), True)])
def test_playing_on_over_a_cut_only_when_nothing_jumps(change, goes_on):
    first = VideoSegment("x", "a", 0, 1000, 0, 1000)
    second = VideoSegment(**dict(dict(id="y", source_path="a", source_in_ms=1000, source_out_ms=2000, timeline_in_ms=1000, timeline_out_ms=2000), **change))
    last = VideoSegment("z", "a", 7000, 8000, 5000, 6000)
    sequence = EditSequence(source_path="a", source_duration_ms=9000, segments=[last, second, first])
    assert (contiguous_successor(sequence, first) is second) is goes_on and contiguous_successor(sequence, second) is None and contiguous_successor(sequence, last) is None
    assert contiguous_successor(sequence, VideoSegment("not here", "a", 0, 1, 0, 1)) is None


@pytest.mark.parametrize("seed", range(8))
def test_an_export_window_is_cut_from_the_same_pictures(seed, tmp_path):
    sequence, pick = edited(seed), random.Random(seed)
    total = sequence.timeline_duration_ms
    whole = export_source_slices(sequence)
    assert whole == [(s.source_in_ms / 1000, s.source_out_ms / 1000) for s in sequence.segments]
    start, length = pick.randrange(0, total), pick.randrange(1, total)
    shown = sum((b - a) / (s.source_duration_ms / s.duration_ms) for (a, b), s in zip(
        export_source_slices(sequence, start, length), [s for s in sequence.segments if min(start + length, s.timeline_out_ms) > max(start, s.timeline_in_ms)]))
    covered = sum(max(0, min(start + length, s.timeline_out_ms) - max(start, s.timeline_in_ms)) for s in sequence.segments)
    assert shown * 1000 == pytest.approx(covered)
    lines = write_mpv_edl(sequence, tmp_path / "a" / "清單.edl").read_bytes().decode("utf-8").split("\n")
    assert lines[0] == "# mpv EDL v0" and lines[-1] == "" and len(lines) == 10
    for line, segment in zip(lines[1:], sequence.segments):
        size, rest = line[1:].split("%", 1)
        path, tail = rest.encode()[:int(size)].decode(), rest.encode()[int(size):].decode()
        assert path.endswith(segment.source_path) and tail == f",{segment.source_in_ms / 1000:.6f},{segment.duration_ms / 1000:.6f}"


@pytest.fixture
def page():
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    page.project = SubtitleProject(media=StudioMedia("甲.mp4", duration_ms=60_000))
    page.project.validate()
    page.undo_stack, page.sought, page.hints, page._sequence_changed = QUndoStack(page), [], [], lambda *a: None
    page.timeline = SimpleNamespace(playhead_ms=0)
    page._seek = lambda seconds, **_: page.sought.append(seconds)
    page._show_studio_hint = page.hints.append
    yield page
    page.close()
    app.processEvents()


def test_marks_are_added_edited_and_found_in_time_order(page):
    marks = lambda: [(m.time_ms, m.label, m.kind) for m in sequence_of(page.project).markers]
    for time in (3000, 1000, 2000):
        page.timeline.playhead_ms = time
        assert add_or_edit(page) is True
    gold = COLORS["金色"]
    assert marks() == [(1000, "标记", gold), (2000, "标记", gold), (3000, "标记", gold)]
    for time, direction, found in [(0, 1, 1), (1000, 1, 2), (999, 1, 1), (1000, -1, None), (1001, -1, 1), (3000, 1, None), (2500, -1, 2), (2500, 1, 3)]:
        page.timeline.playhead_ms = time
        page.sought.clear()
        assert jump_marker(page, direction) is (found is not None) and page.sought == ([found] if found else [])
    page.timeline.playhead_ms = 2001
    assert add_or_edit(page) is True and len(marks()) == 4, "差一毫秒就是新的標記"
    page.undo_stack.undo()
    page.timeline.playhead_ms = 2000
    dialog = add_or_edit(page)
    dialog.findChild(QLineEdit).setText("  精彩  ")
    dialog.findChild(QComboBox).setCurrentIndex(2)
    dialog.findChild(QDialogButtonBox).accepted.emit()
    assert marks()[1] == (2000, "精彩", COLORS["绿色"]) and len(marks()) == 3
    assert page.undo_stack.undoText() == "编辑标记"
    page.undo_stack.undo()
    assert marks()[1] == (2000, "标记", gold)
    same = sequence_of(page.project).markers[1]
    page.undo_stack.push(marker_command(page.project, TimelineMarker("new id", 2000, "同一點")))
    assert len(marks()) == 3 and sequence_of(page.project).markers[1].id == same.id and marks()[1][1] == "同一點"


def test_the_shuttle_doubles_and_turns_round():
    speeds, now = [], 0
    for key in (1, 1, 1, 1, 1, -1, -1, -1, 0, -1):
        now = next_rate(now, key)
        speeds.append(now)
    assert speeds == [1, 2, 4, 8, 8, -1, -2, -4, 0, -1]


@pytest.mark.parametrize("seed", range(40))
def test_a_picture_can_be_taken_back_from_where_it_was_put(seed):
    pick = random.Random(seed)
    look = dict(place.GEOMETRY, position_x=pick.uniform(-1, 2), position_y=pick.uniform(-1, 2), scale_x=pick.choice([.01, .02, .5, 1, 7]), scale_y=pick.choice([.01, .3, 1, 4]),
                rotation=pick.choice([0, 90, 180, 37.5, -90, 360]), anchor_x=pick.random(), anchor_y=pick.random(), fit_mode=pick.choice(["contain", "cover", "stretch"]))
    aspect, w, h = pick.choice([16 / 9, 9 / 16, 1]), pick.choice([1, 64, 1920]), pick.choice([1, 64, 1080])
    matrix = place.placement(aspect, look, {}, w, h)
    back = place.inverse(matrix)
    for x, y in ((0, 0), (1, 0), (.3, .8)):
        assert place.point(back, *place.point(matrix, x, y)) == pytest.approx((x, y), abs=1e-6)
    assert place.then(matrix, back) == pytest.approx(place.IDENTITY, abs=1e-6)
    assert place.point(matrix, look["anchor_x"], look["anchor_y"]) == pytest.approx((look["position_x"] * aspect, look["position_y"])), "定位點就在指定的位置"
    turned = math.radians(look["rotation"])
    across = [b - a for a, b in zip(place.point(matrix, 0, 0), place.point(matrix, 1, 0))]
    assert math.hypot(*across) == pytest.approx(place.picture_box(aspect, 1, look, {}, w, h)[2]) and across[1] == pytest.approx(math.hypot(*across) * math.sin(turned), abs=1e-6)


@pytest.mark.parametrize("flat", [(0., 0., 0., 1., 0., 0.), (1., 2., 2., 4., 0., 0.), (1., 0., 0., float("nan"), 0., 0.), (float("inf"), 0., 0., 1., 0., 0.)])
def test_a_flat_picture_is_refused(flat):
    with pytest.raises(ValueError):
        place.inverse(flat)


@pytest.mark.parametrize("canvas", [(1920, 1080), (1080, 1920), (1000, 1000)])
@pytest.mark.parametrize("source", [(200, 100), (100, 200), (64, 64), (4000, 3000), (3000, 500), (1, 1)])
@pytest.mark.parametrize("fit", ["contain", "cover", "stretch"])
def test_a_dropped_picture_has_its_own_size(canvas, source, fit):
    scale = place.own_size_scale(*canvas, *source, fit)
    _, _, wide, _ = place.picture_box(canvas[0] / canvas[1], 1, dict(fit_mode=fit, scale_x=scale, scale_y=scale), None, *source)
    shown = wide * canvas[1]
    assert .01 <= scale <= .5
    if .01 < scale < .5:
        assert shown == pytest.approx(source[0])
    elif scale == .5:
        assert shown <= source[0] * (1 + 1e-9), "太大的縮到一半"


@pytest.mark.parametrize("source", [(0, 100), (100, 0), (None, None), (-5, 100)])
def test_a_picture_of_unknown_size_gets_half(source):
    assert place.own_size_scale(1920, 1080, *source) == .5
