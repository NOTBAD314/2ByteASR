"""鎖住的軌道，裡面的片段不會因為別的操作而變短、變長、換掉或消失。

三個入口：替素材換上長度不同的檔案、把聲音從畫面分離、把片段做成嵌套序列。前兩個做不到時要說清楚原因，工程不動；
做成嵌套時聲音留在原位，鎖也留著。
"""
import json
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.projects import studio_project as sp
from twobyteasr.studio import studio_media_availability as availability
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline import studio_media_pool as pool
from twobyteasr.timeline.frame_hold import hold_from
from twobyteasr.timeline.studio_media_commands import media_graph_command

pytestmark = pytest.mark.usefixtures("qapp")
SOUND = {"has_audio": True, "streams": [{"index": 0, "ordinal": 0, "codec": "aac"}]}


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def film():
    """A recording of six seconds on V1, and three seconds of another file on V2, both with sound."""
    project = sp.SubtitleProject(media=sp.StudioMedia("/lab/film.mp4", "film.mp4", 6000, "film", width=100, height=100),
                                 cues=[sp.StudioCue("cue", 0, 900, "字幕")])
    project.validate()
    project.media_pool.append(sp.MediaAsset("extra", "/lab/extra.mp4", "extra.mp4", "extra", 3000,
                                            {"has_video": True, "width": 100, "height": 100, "fps": 10}, dict(SOUND)))
    project.video_tracks.append(sp.VideoTrack("V2", "V2", [sp.VideoClip("upper", "extra", 0, 3000, 1000, 4000)], z_index=1))
    project.validate()
    assert [clip.linked_video_clip_id for clip in lane(project, "A2").clips] == ["upper"]
    return project


def lane(project, name):
    return next(track for track in (*project.video_tracks, *project.audio_tracks) if track.id == name)


def lock(project, *names):
    for name in names:
        lane(project, name).locked = True


def graph(project):
    kept = project.to_dict()
    return json.dumps({key: kept[key] for key in ("video_tracks", "audio_tracks", "av_track_groups", "media_pool")}, sort_keys=True)


def another_file(duration_ms, **more):
    return dict({"duration_ms": duration_ms, "has_video": True, "has_audio": True, "width": 100, "height": 100, "fps": 10,
                 "audio_streams": [{"index": 0, "codec_type": "audio"}]}, **more)


def replace(project, duration_ms, path="/lab/other.mp4", asset="extra"):
    stack = QUndoStack()
    stack.push(media_graph_command(project, "重新链接素材", lambda working: pool.relink_media_asset(
        working, asset, path, identity=another_file(duration_ms))))
    return stack


# ---- another file

@pytest.mark.parametrize("name", ["V2", "A2"])
@pytest.mark.parametrize("duration_ms", [2000, 4000, 500])
def test_a_file_of_another_length_is_refused_when_a_locked_track_would_change(name, duration_ms):
    project = film()
    lane(project, "V2").clips[0].source_in_ms = 600          # shorter than this: the clip would go altogether
    lane(project, "V2").clips[0].timeline_out_ms = 3400
    project.validate()
    lock(project, name)
    before = graph(project)
    with pytest.raises(ValueError, match="锁定"):
        replace(project, duration_ms)
    assert graph(project) == before


@pytest.mark.parametrize("locked", [(), ("V1", "A1")])
def test_a_shorter_file_still_trims_what_is_not_locked(locked):
    project = film()
    lock(project, *locked)
    before = graph(project)
    stack = replace(project, 2000)
    assert [(lane(project, name).clips[0].timeline_in_ms, lane(project, name).clips[0].timeline_out_ms)
            for name in ("V2", "A2")] == [(1000, 3000)] * 2
    assert lane(project, "V1").clips[0].timeline_out_ms == 6000
    stack.undo()
    assert graph(project) == before


def test_the_same_length_or_an_untouched_clip_is_no_reason_to_refuse():
    project = film()
    lock(project, "V2", "A2")
    replace(project, 3000)
    assert project.media_pool[-1].canonical_source.endswith("other.mp4")
    lane(project, "V2").clips[0].source_out_ms, lane(project, "V2").clips[0].timeline_out_ms = 1500, 2500
    project.validate()
    replace(project, 2000, "/lab/shorter.mp4")               # the clip uses the first half only
    assert project.media_pool[-1].duration_ms == 2000 and lane(project, "V2").clips[0].timeline_out_ms == 2500


def test_a_picture_on_a_locked_track_may_be_replaced():
    """A still lasts as long as its clip, whatever length its file reports."""
    project = film()
    still = sp.MediaAsset("still", "/lab/one.png", "one.png", "one", 5000, {"has_video": True, "width": 100, "height": 100})
    project.media_pool.append(still)
    project.video_tracks.append(sp.VideoTrack("V3", "V3", [sp.VideoClip("held", "still", 0, 9000, 0, 9000, audio_enabled=False)],
                                              z_index=2))
    project.validate()
    lock(project, "V3")
    replace(project, 4000, "/lab/two.png", "still")
    assert lane(project, "V3").clips[0].timeline_out_ms == 9000 and project.media_pool[-1].canonical_source.endswith("two.png")


def test_the_window_says_why_and_leaves_the_project_alone(monkeypatch):
    project = film()
    lock(project, "V2")
    before, said, words = graph(project), [], []
    monkeypatch.setattr(availability, "QMessageBox", SimpleNamespace(
        Yes=1, No=2, Cancel=4, question=lambda *_args: 1, warning=lambda _page, title, text: said.append((title, text))))
    monkeypatch.setattr(availability, "bind_text", lambda _label, text, **_values: words.append(text))
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(), save_state=object())
    flow = SimpleNamespace(page=page, relink_generation=1, cancel_relink=lambda: None)
    availability.StudioMediaAvailability.apply_relink(flow, project, "extra", "/lab/extra.mp4", 1, {
        "status": "available", "path": "/lab/other.mp4", "identity": another_file(2000, fingerprint="other")})
    assert [text for _title, text in said] == ["新素材会改动已锁定轨道上的片段，请先解锁"] and words[-1] == "重新链接失败"
    assert page.undo_stack.count() == 0 and graph(project) == before


# ---- sound taken off its picture

def test_sound_on_a_locked_track_is_not_released():
    project = film()
    lock(project, "A2")
    before = graph(project)
    assert pool.can_detach_clip_audio(project, "V2", "upper") == "轨道已锁定"      # the greyed menu entry says so
    with pytest.raises(ValueError, match="锁定"):
        media_graph_command(project, "分离音频", lambda working: pool.detach_clip_audio(working, "V2", "upper"))
    assert graph(project) == before


def test_sound_is_released_while_only_another_track_is_locked():
    project = film()
    lock(project, "V1", "A1")
    QUndoStack().push(media_graph_command(project, "分离音频", lambda working: pool.detach_clip_audio(working, "V2", "upper")))
    (sound,) = lane(project, "A2").clips
    assert not sound.linked_video_clip_id and (sound.timeline_in_ms, sound.timeline_out_ms) == (1000, 4000)


def test_a_held_picture_does_not_release_locked_sound_either(tmp_path):
    project = film()
    lock(project, "A2")
    before = graph(project)
    with pytest.raises(ValueError, match="锁定"):
        hold_from(project, "V2", "upper", 2000, directory=tmp_path)
    assert graph(project) == before


# ---- nests: the sound stays outside, as a clip of its own

def nest(project):
    drawn = dict(path="/lab/nest.mp4", digest="nest", width=100, height=100, fps=10)
    command, _made = nests.nest_command(project, ["upper"], render=lambda _working, _record: drawn)
    QUndoStack().push(command)


def test_a_nest_leaves_the_sound_on_its_locked_track_as_it_was():
    """The picture goes into the nest; the sound stays in its place, and the track stays locked."""
    project = film()
    lock(project, "A2")
    (was,) = [(clip.asset_id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.gain_db) for clip in lane(project, "A2").clips]
    assert nests.refusal(project, ["upper"]) == ""
    nest(project)
    assert [(clip.asset_id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.gain_db)
            for clip in lane(project, "A2").clips] == [was] and lane(project, "A2").locked


def test_a_nest_keeps_the_sound_outside_while_another_track_is_locked():
    project = film()
    lock(project, "V1", "A1")
    nest(project)
    sounds = [clip for track in project.audio_tracks if track.id != "A1" for clip in track.clips]
    assert [(clip.asset_id, clip.timeline_in_ms, clip.timeline_out_ms) for clip in sounds] == [("extra", 1000, 4000)]
