"""單獨的聲音片段拉長、縮短：只能長到素材盡頭或旁邊的片段，別的軌道一動也不動，復原後完全一樣。"""
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline import audio_clip_trim as trim
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_media_pool import add_media_asset


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def rows(project):
    return [(track.id, clip.id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms)
            for track in (*project.video_tracks, *project.audio_tracks) for clip in track.clips]


@pytest.fixture
def lane(tmp_path):
    """同一軌三段：A 4–7 秒（素材 1–4 秒）、B 9–11 秒（素材 0–2 秒）、C 12–13 秒（素材 2–3 秒）。"""
    for name in ("main.mp4", "song.wav"):
        (tmp_path / name).write_bytes(b"x")
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "main.mp4"), display_name="main.mp4", duration_ms=30_000, fingerprint="main", width=1920, height=1080),
                              cues=[StudioCue("cue", 0, 1_000, "你好")])
    project.validate()
    project.media_pool[0].audio_metadata["has_audio"] = True
    add_media_asset(project, tmp_path / "song.wav", fingerprint="song", duration_ms=6_000, video_metadata={"has_video": False}, audio_metadata={"has_audio": True})
    song = next(asset for asset in project.media_pool if asset.display_name == "song.wav")
    known, stack = {track.id for track in project.audio_tracks}, QUndoStack()
    stack.push(SourceInsertCommand(project, SourceSelection(song.asset_id, 1000, 4000, "audio"), 4000, "new", "new"))
    key = next(track.id for track in project.audio_tracks if track.id not in known)
    stack.push(SourceInsertCommand(project, SourceSelection(song.asset_id, 0, 2000, "audio"), 9000, "new", key))
    stack.push(SourceInsertCommand(project, SourceSelection(song.asset_id, 2000, 3000, "audio"), 12_000, "new", key))
    track = next(track for track in project.audio_tracks if track.id == key)
    clips = sorted(track.clips, key=lambda clip: clip.timeline_in_ms)
    assert [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms) for clip in clips] == [(4000, 7000, 1000), (9000, 11_000, 0), (12_000, 13_000, 2000)]
    return SimpleNamespace(project=project, undo_stack=stack), track, tuple(clip.id for clip in clips), song


def room(page, track, key):
    return trim.room(page.project, track, trim.find(page.project, key)[1])


def test_a_sound_stops_at_its_material_and_at_its_neighbours(lane):
    page, track, (a, b, c), song = lane
    assert room(page, track, a) == (3000, min(9000, 3000 + song.duration_ms))                                      # 前面素材只剩 1 秒；後面到 B
    assert room(page, track, b) == (9000, min(12_000, 9000 + song.duration_ms))                                      # B 從素材開頭開始，不能往前
    assert room(page, track, c) == (11_000, 10_000 + song.duration_ms)                                         # 前面被 B 擋住，後面只受素材限制


def test_the_order_the_sounds_were_added_in_does_not_matter(lane):
    page, track, keys, _song = lane
    expected = [room(page, track, key) for key in keys]
    for order in ((2, 0, 1), (1, 2, 0), (2, 1, 0)):
        by_time = sorted(track.clips, key=lambda clip: clip.timeline_in_ms)
        track.clips[:] = [by_time[index] for index in order]
        assert [room(page, track, key) for key in keys] == expected
    track.clips.sort(key=lambda clip: clip.timeline_in_ms)


def test_making_a_sound_longer_changes_nothing_else_and_can_be_undone(lane):
    page, track, (a, b, _c), _song = lane
    before = rows(page.project)
    page.undo_stack.push(trim.trim_command(page.project, {a: (3200, 8600), b: (9400, 10_500)}))
    expected = {a: (3200, 8600, 200, 5600), b: (9400, 10_500, 400, 1500)}
    assert rows(page.project) == [row[:2] + expected.get(row[1], row[2:]) for row in before]
    page.undo_stack.undo()
    assert rows(page.project) == before
    page.undo_stack.redo()
    assert rows(page.project) == [row[:2] + expected.get(row[1], row[2:]) for row in before]


@pytest.mark.parametrize("edit", [(4000, 9001), (4000, 9500), (10_000, 11_000)], ids=["one-too-many", "into-the-next", "over-the-next"])
def test_two_sounds_never_lie_on_top_of_each_other(lane, edit):
    page, _track, (a, _b, _c), _song = lane
    before = rows(page.project)
    with pytest.raises(ValueError):
        trim.trim_command(page.project, {a: edit})
    assert rows(page.project) == before


def test_a_sound_that_is_gone_or_nothing_at_all_is_refused(lane):
    page, _track, (a, _b, _c), _song = lane
    before = rows(page.project)
    for edits in ({}, {"沒有這段": (0, 1000)}, {a: (4000, 6000), "沒有這段": (0, 1000)}):
        with pytest.raises(ValueError):
            trim.trim_command(page.project, edits)
    assert rows(page.project) == before


def test_a_locked_lane_or_a_sound_tied_to_its_picture_is_refused(lane):
    page, track, (a, _b, _c), _song = lane
    linked = next(clip for lane_ in page.project.audio_tracks for clip in lane_.clips if trim.owner(page.project, clip.id))
    track_of_picture, picture = trim.owner(page.project, linked.id)
    assert picture.id == linked.linked_video_clip_id and picture in track_of_picture.clips
    with pytest.raises(ValueError, match="链接"):
        trim.trim_command(page.project, {linked.id: (linked.timeline_in_ms, linked.timeline_out_ms - 500)})
    assert trim.owner(page.project, a) is None and trim.owner(page.project, "沒有這段") is None
    track.locked = True
    with pytest.raises(ValueError, match="锁定"):
        trim.trim_command(page.project, {a: (4000, 6000)})


@pytest.mark.parametrize("edge, point, expected, stopped", [
    ("end", 6000, (4000, 6000), False), ("end", 8000, (4000, 8000), False), ("end", 9000, (4000, 9000), False), ("end", 9500, (4000, 9000), True),
    ("start", 5000, (5000, 7000), False), ("start", 3000, (3000, 7000), False), ("start", 2000, (3000, 7000), True),
])
def test_an_edge_goes_to_the_playhead_or_says_why_not(lane, edge, point, expected, stopped):
    page, _track, (a, _b, _c), song = lane
    assert song.duration_ms >= 6000
    edits, note = trim.to_playhead(page.project, [a], edge, point)
    assert edits == {a: expected} and bool(note) is stopped


def test_an_edge_already_there_changes_nothing(lane):
    page, _track, (a, _b, _c), _song = lane
    assert trim.to_playhead(page.project, [a], "start", 4000) == ({}, "") == trim.to_playhead(page.project, [a], "end", 7000)


@pytest.mark.parametrize("edge, point", [("start", 7000), ("start", 8000), ("end", 4000), ("end", 1000)])
def test_a_sound_is_never_cut_down_to_nothing(lane, edge, point):
    page, _track, (a, _b, _c), _song = lane
    with pytest.raises(ValueError):
        trim.to_playhead(page.project, [a], edge, point)


def test_with_several_sounds_chosen_only_those_under_the_playhead_change(lane):
    page, _track, (a, b, c), _song = lane
    assert trim.to_playhead(page.project, [a, b, c], "end", 10_000) == ({b: (9000, 10_000)}, "")
    assert trim.to_playhead(page.project, [a, b, "沒有這段"], "start", 5000) == ({a: (5000, 7000)}, "")
    for beside in (8000, 7000, 9000, 20_000):                                                                            # 空白處和剛好在邊上都不算
        with pytest.raises(ValueError):
            trim.to_playhead(page.project, [a, b, c], "end", beside)
    assert trim.to_playhead(page.project, [a], "end", 8000)[0] == {a: (4000, 8000)}                              # 只選一段時可以拉到播放頭


def test_what_is_shown_while_dragging_is_what_the_edit_gives(lane):
    page, track, (a, _b, _c), _song = lane
    before = rows(page.project)
    shown = trim.preview(page.project, dict(clip_id=a, preview_in=3500, preview_out=8200))[1]
    assert rows(page.project) == before
    page.undo_stack.push(trim.trim_command(page.project, {a: (3500, 8200)}))
    view = next(lane_ for lane_ in shown if lane_.id == track.id)
    real = next(lane_ for lane_ in page.project.audio_tracks if lane_.id == track.id)
    assert [(clip.id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for clip in view.clips] == [row[1:] for row in rows(page.project) if row[0] == real.id]
