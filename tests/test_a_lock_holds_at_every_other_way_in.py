"""鎖定的軌道，從比較少走到的入口也動不了：聲音長度、音量關鍵幀、轉場、分離聲音、停格、貼上、混音器、波紋刪除。

每一項都先確認「沒鎖的時候真的會改」，再確認鎖住之後整個工程一點都沒變。
"""
import copy
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QLabel, QWidget

from tests.test_frame_hold_20261216 import film, needs_ffmpeg  # noqa: F401  (fixture)
from tests.test_locks_hold_for_every_edit import LOCKS, app, linked_lane, project, second_track, song_lane, times  # noqa: F401  (fixture)
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project
from twobyteasr.timeline.audio_clip_trim import preview, trim_command
from twobyteasr.timeline.audio_keyframes import Keyframe, edit_keyframe_command
from twobyteasr.timeline.frame_hold import insert_hold
from twobyteasr.timeline.media_clipboard import capture, paste_command
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_commands import delete_video_segments_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_media_asset, detach_clip_audio, set_clip_effect_keys
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
from twobyteasr.timeline.studio_transitions import set_transition


def pushed(command):
    command.redo()


def song(p):
    return song_lane(p).clips[0]


def clips(p):
    return second_track(p).clips


WAYS = {
    "sound length": ("song", lambda p: pushed(trim_command(p, {song(p).id: (13000, 19000)}))),
    "sound length while dragging": ("song", lambda p: p.audio_tracks.__setitem__(slice(None), preview(
        p, dict(clip_id=song(p).id, preview_in=13000, preview_out=19000))[1])),
    "volume keyframe": ("song", lambda p: pushed(edit_keyframe_command(p, song_lane(p).id, point=Keyframe(14000, -6.)))),
    "volume keyframe of linked sound": ("second sound", lambda p: pushed(
        edit_keyframe_command(p, linked_lane(p, second_track(p)).id, point=Keyframe(14000, -6.)))),
    "video transition": ("second picture", lambda p: set_transition(p, "video", second_track(p).id, right_clip_id=clips(p)[0].id, edge="in")),
    "sound transition": ("song", lambda p: set_transition(p, "audio", song_lane(p).id, right_clip_id=song(p).id, edge="in")),
    "detach sound": ("second picture", lambda p: detach_clip_audio(p, second_track(p).id, clips(p)[0].id)),
    "one effect": ("second picture", lambda p: set_clip_effect_keys(p, second_track(p).id, clips(p)[0].id, {"blendMode": "screen"})),
}


@pytest.mark.parametrize("name", WAYS)
def test_a_locked_track_is_refused(project, name):
    lock, act = WAYS[name]
    free = copy.deepcopy(project)
    before = copy.deepcopy(free.to_dict())
    act(free)
    assert free.to_dict() != before, "沒鎖的時候真的會改"
    LOCKS[lock](project)
    before = copy.deepcopy(project.to_dict())
    with pytest.raises(ValueError, match="锁"):
        act(project)
    assert project.to_dict() == before


def test_deleting_from_a_locked_main_picture_changes_nothing(project):
    whole = [segment.id for segment in sequence_of(project).segments]
    free = copy.deepcopy(project)
    delete_video_segments_command(free, whole).redo()
    assert not sequence_of(free).segments
    sequence_of(project).video_track_locked = project.video_tracks[0].locked = True
    before = copy.deepcopy(project.to_dict())
    delete_video_segments_command(project, whole).redo()
    assert project.to_dict() == before


@needs_ffmpeg
@pytest.mark.parametrize("locked", [True, False])
def test_a_freeze_moves_only_the_sound_that_is_not_locked(film, tmp_path, locked):
    """停格把後面的東西往後推；鎖住的配樂留在原來的時間。"""
    (tmp_path / "later.wav").write_bytes(b"x")
    p = SubtitleProject(StudioMedia(str(film), duration_ms=6000, width=64, height=36))
    p.validate()
    p.media_pool[0].offline = False
    p.media_pool[0].audio_metadata = {"has_audio": True}
    sound = add_media_asset(p, tmp_path / "later.wav", duration_ms=2000, video_metadata={"has_video": False}, audio_metadata={"has_audio": True})
    lane, placed = next((lane, clip) for lane in p.audio_tracks for clip in lane.clips if clip.asset_id == sound.asset_id)
    placed.timeline_in_ms, placed.timeline_out_ms, lane.locked = 4000, 6000, locked
    insert_hold(p, "V1", p.video_tracks[0].clips[0].id, 3000, hold_ms=2000, directory=tmp_path).redo()
    now = next(clip for row in p.audio_tracks for clip in row.clips if clip.asset_id == sound.asset_id)
    assert (now.timeline_in_ms, now.timeline_out_ms) == ((4000, 6000) if locked else (6000, 8000))


@pytest.mark.parametrize("lock", ["second picture", "second sound"])
def test_nothing_is_pasted_onto_a_locked_pair(project, lock):
    copied = capture(project, ClipSelection(video_ids={clips(project)[0].id}))
    free = copy.deepcopy(project)
    paste_command(free, copied, 40000).redo()
    assert [times(clip)[1:3] for clip in clips(free)][-1] == (40000, 45000)
    LOCKS[lock](project)
    before = copy.deepcopy(project.to_dict())
    with pytest.raises(ValueError, match="锁定"):
        paste_command(project, copied, 40000)
    assert project.to_dict() == before


def test_a_locked_caption_does_not_hold_back_what_is_moved_with_it(project):
    """一起選取時，鎖住的字幕留在原地；它的時間也不該限制別的東西能往前移多少。"""
    project.cues[0].start_ms, project.cues[0].end_ms = 500, 1500
    chosen = ClipSelection(video_ids={clip.id for clip in clips(project)}, cue_ids={"host"})
    move_selection_command(project, chosen, -4000, locked_speakers={"S1"}).redo()
    assert [clip.timeline_in_ms for clip in clips(project)] == [6000, 16000]
    assert (project.cues[0].start_ms, project.cues[0].end_ms) == (500, 1500)


class Page(QWidget):
    """混音器用得到的那一小部分工作頁。"""

    def __init__(self, project):
        super().__init__()
        self.project, self.undo_stack, self.save_state = project, QUndoStack(self), QLabel(self)
        self._gain_preview_values, self.heard = {}, []

    def _refresh_audio_mix_only(self):
        self.heard.append(dict(self._gain_preview_values))


def test_the_mixer_leaves_a_locked_track_alone(project):
    """鎖住的推桿拉不動；「全部回到 0」也跳過它；其餘的改動照樣存下，並且可以一次復原。"""
    from twobyteasr.timeline.track_gain_mixer import TrackGainMixer, scale
    locked, free = song_lane(project).id, linked_lane(project, second_track(project)).id
    project.studio_state["audio_track_gain_db"] = {locked: -9., free: -4.}
    song_lane(project).locked = True
    page = Page(project)
    mixer = TrackGainMixer(page, project, free)
    mixer.choose(locked)
    assert mixer.selected == free, "選不到鎖住的那一條"
    mixer.strips[locked].fader.setValue(3.)
    mixer.strips[locked].spin.setValue(3.)
    assert mixer.changed() == {}
    mixer.buttons.button(mixer.buttons.StandardButton.Reset).click()
    assert mixer.changed() == {free: 0.} and page.heard[-1] == {free: 0.}
    assert mixer.strips[free].words.text() == str(scale.words(0.)) != str(scale.words(-4.)), "旁邊的說明跟著新的音量"
    assert mixer.changed_label.text() == "改了 1 条轨道"
    mixer.commit()
    assert project.studio_state["audio_track_gain_db"] == {locked: -9., free: 0.}
    page.undo_stack.undo()
    assert project.studio_state["audio_track_gain_db"] == {locked: -9., free: -4.}


def test_a_lock_saved_with_the_project_holds_without_being_told(tmp_path):
    """工程裡記著鎖住的說話人：波紋刪除即使沒有另外被告知，也不能動他的字幕。"""
    whole = recognised(7)
    whole.studio_state["locked_speakers"] = ["S01"]
    p = opened(save_project(whole, tmp_path / "p.2byteproj"))
    before = {cue.id: (cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in copy.copy(p).cues}
    command = ripple_ranges_command(p, [(60_000, 75_000)])
    assert command.caption_roots is not None, "大工程走的是快速的那條路"
    command.redo()
    after = {cue.id: (cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in copy.copy(p).cues}
    held = {key: row for key, row in before.items() if row[3] == "S01"}
    assert {key: after.get(key) for key in held} == held
    assert any(after.get(key) != row for key, row in before.items() if row[3] == "S00" and row[0] > 75_000)
    assert json.dumps(sorted(command.skipped_caption_speakers)) == '["S01"]'
