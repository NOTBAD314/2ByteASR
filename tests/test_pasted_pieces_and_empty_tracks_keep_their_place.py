"""貼上、複製與空的聲音軌：貼上的片段不超過檔案結尾，也不會留下空軌、多出一條軌，或因為別的軌鎖著就貼不上。"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.studio_project import save_project
from twobyteasr.timeline import media_clipboard
from twobyteasr.timeline import studio_media_pool as pool
from twobyteasr.timeline.studio_media_commands import TrackStateCommand, media_graph_command
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, delete_selection_command


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


def film():
    project = sp.SubtitleProject(media=sp.StudioMedia("/lab/film.mp4", "film.mp4", 9000, "film", width=100, height=100),
                                 cues=[sp.StudioCue("cue", 0, 900, "字幕")])
    project.validate()
    return project


def add_track(project, name, *clips, asset=None):
    first = asset or project.media_pool[0].asset_id
    project.video_tracks.append(sp.VideoTrack(name, name, [sp.VideoClip(key, first, a, b, c, d) for key, a, b, c, d in clips],
                                              z_index=len(project.video_tracks)))
    project.validate()


@pytest.fixture(params=["never saved", "opened from a file"])
def desk(request, tmp_path):
    pages = []

    def begin(project):
        if request.param != "never saved":
            project = opened(save_project(project, tmp_path / "work.2byteproj"))
        page, stack = workspace(project)
        pages.append(page)
        return project, stack

    yield begin
    for page in pages:
        page.deleteLater()


def lanes(project):
    return [(track.id, len(track.clips)) for track in (*project.video_tracks, *project.audio_tracks)]


def there_and_back(project, stack, before):
    """The step just made can be undone, made again, and walked past in the history."""
    after, end = content(project), head(project)
    stack.undo()
    assert content(project) == before
    stack.redo()
    assert content(project) == after and head(project) == end


# ---- a file that became shorter after the copy

def replaced(project, stack, duration_ms):
    stack.push(media_graph_command(project, "重新链接素材", lambda working: pool.relink_media_asset(
        working, "extra", "/lab/other.mp4", identity={"duration_ms": duration_ms, "width": 100, "height": 100, "has_video": True})))


def copied_from_another_file(desk):
    project = film()
    project.media_pool.append(sp.MediaAsset("extra", "/lab/extra.mp4", "extra.mp4", "extra", 2000,
                                            {"has_video": True, "width": 100, "height": 100}, {"has_audio": False, "streams": []}))
    add_track(project, "V2", ("piece", 500, 1500, 0, 1000), asset="extra")
    project, stack = desk(project)
    return project, stack, media_clipboard.capture(project, ClipSelection({"piece"}), set())


def test_a_piece_is_not_pasted_past_the_end_of_a_shorter_file(desk):
    project, stack, board = copied_from_another_file(desk)
    replaced(project, stack, 1000)
    before = content(project)
    with pytest.raises(ValueError, match="重新复制"):
        media_clipboard.paste_command(project, board, 4000, locked=set())
    assert content(project) == before


@pytest.mark.parametrize("duration_ms", [1500, 2000, 5000])
def test_a_piece_that_the_new_file_still_holds_is_pasted(desk, duration_ms):
    project, stack, board = copied_from_another_file(desk)
    replaced(project, stack, duration_ms)
    before = content(project)
    stack.push(media_clipboard.paste_command(project, board, 4000, locked=set()))
    clip = max(project.video_tracks[1].clips, key=lambda one: one.timeline_in_ms)
    assert (clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) == (500, 1500, 4000, 5000)
    there_and_back(project, stack, before)


# ---- a copy beside a locked track

def test_a_locked_track_with_sounds_that_start_together_does_not_stop_a_copy(desk):
    project = film()
    first = project.media_pool[0].asset_id
    project.audio_tracks += [
        sp.AudioTrack("A8", "A8", [sp.AudioClip("z", first, 0, 1000, 500, 1500), sp.AudioClip("a", first, 0, 2000, 500, 2500)], locked=True),
        sp.AudioTrack("A9", "A9", [sp.AudioClip("own", first, 0, 1000, 0, 1000)])]
    project.validate()
    project, stack = desk(project)
    before = content(project)
    stack.push(copy_selection_command(project, ClipSelection(audio_ids={"own"}, alone=True), 5000))
    now = {track["id"]: track for track in content(project)["audio_tracks"]}
    assert [clip["timeline_in_ms"] for clip in now["A9"]["clips"]] == [0, 5000]
    assert now["A8"] == next(track for track in before["audio_tracks"] if track["id"] == "A8")
    there_and_back(project, stack, before)


# ---- sound that comes back with a paste

def released(desk):
    """Sound on A2, taken off the picture on V2 and copied."""
    project = film()
    add_track(project, "V2", ("upper", 0, 1000, 0, 1000))
    project, stack = desk(project)
    stack.push(media_graph_command(project, "分离音频", lambda working: pool.detach_clip_audio(working, "V2", "upper")))
    (sound,) = project.audio_tracks[1].clips
    return project, stack, sound.id, media_clipboard.capture(project, ClipSelection(audio_ids={sound.id}), set())


def test_a_track_that_came_back_with_a_paste_goes_when_it_is_emptied_again(desk):
    project, stack, sound, board = released(desk)
    stack.push(delete_selection_command(project, ClipSelection({"upper"}, audio_ids={sound})))
    assert lanes(project) == [("V1", 1), ("A1", 1)]
    stack.push(media_clipboard.paste_command(project, board, 5000, locked=set()))
    before = content(project)
    assert lanes(project) == [("V1", 1), ("A1", 1), ("A2", 1)]
    stack.push(delete_selection_command(project, ClipSelection(audio_ids={project.audio_tracks[1].clips[0].id})))
    assert lanes(project) == [("V1", 1), ("A1", 1)]
    there_and_back(project, stack, before)


def test_sound_pasted_on_its_former_track_does_not_hold_an_empty_picture_track(desk):
    project, stack, sound, board = released(desk)
    stack.push(delete_selection_command(project, ClipSelection(audio_ids={sound})))
    assert lanes(project) == [("V1", 1), ("V2", 1), ("A1", 1)]
    stack.push(media_clipboard.paste_command(project, board, 5000, locked=set()))
    assert lanes(project) == [("V1", 1), ("V2", 1), ("A1", 1), ("A2", 1)]
    before = content(project)
    stack.push(delete_selection_command(project, ClipSelection({"upper"})))
    assert lanes(project) == [("V1", 1), ("A1", 1), ("A2", 1)]
    there_and_back(project, stack, before)


def test_a_picture_pasted_with_its_sound_keeps_the_two_together(desk):
    project = film()
    add_track(project, "V2", ("upper", 0, 1000, 0, 1000))
    project, stack = desk(project)
    board = media_clipboard.capture(project, ClipSelection({"upper"}), set())
    stack.push(delete_selection_command(project, ClipSelection({"upper"})))
    stack.push(media_clipboard.paste_command(project, board, 5000, locked=set()))
    (picture,), (sound,) = project.video_tracks[1].clips, project.audio_tracks[1].clips
    assert sound.linked_video_clip_id == picture.id and (sound.timeline_in_ms, sound.timeline_out_ms) == (5000, 6000)


# ---- an empty sound track that was locked or muted

@pytest.mark.parametrize("switch", ["locked", "muted"])
def test_an_empty_track_can_be_unlocked_and_unmuted(desk, switch):
    project = film()
    project.media_pool.append(sp.MediaAsset("silent", "/lab/silent.mp4", "silent.mp4", "silent", 3000,
                                            {"has_video": True, "width": 100, "height": 100}, {"has_audio": False, "streams": []}))
    project.video_tracks.append(sp.VideoTrack("V2", "V2", [sp.VideoClip("mute", "silent", 0, 1000, 0, 1000, audio_enabled=False)], z_index=1))
    project.audio_tracks.append(sp.AudioTrack("A2", "A2", [], linked_video_track_id="V2", **{switch: True}))
    project.av_track_groups.append(sp.AVTrackGroup("av-v2-a2", "V2", "A2"))
    project.validate()
    project, stack = desk(project)
    before, start = content(project), head(project)
    assert ("A2", 0) in lanes(project)

    def turn_off(working):
        setattr(next(track for track in working.audio_tracks if track.id == "A2"), switch, False)

    stack.push(TrackStateCommand(project, "轨道", turn_off))
    end, after = head(project), content(project)
    assert not any(getattr(track, switch) for track in project.audio_tracks)
    there_and_back(project, stack, before)
    for node, was in ((start, before), (end, after), (start, before)):
        assert stack.checkout(node) and content(project) == was
