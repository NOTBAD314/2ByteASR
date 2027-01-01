"""音量曲線、自動閃避、人聲分離都記著「幾秒到幾秒」。剪掉前面或中間後，留下來的每一刻聽起來要跟剪之前一樣。"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_vocal_studio_bridge import lab, write_wav  # noqa: F401  (lab 是 fixture)
from twobyteasr.media import vocal_separation_service as separation
from twobyteasr.media import vocal_studio_bridge as bridge
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of

APP = QApplication.instance() or QApplication([])
STEP = 100


def recording(folder):
    """10 秒的錄影，聲音連著畫面；另有一條 10 秒的配樂。"""
    source = write_wav(folder / "recording.wav", frames=160_000)
    project = SubtitleProject(StudioMedia(str(source), duration_ms=10_000))
    project.validate()
    project.video_tracks[0].locked = project.audio_tracks[0].locked = sequence_of(project).video_track_locked = False
    song = write_wav(folder / "song.wav", frames=160_000)
    project.media_pool.append(MediaAsset("song", str(song), "song.wav", "song", 10_000, {"has_video": False}, {"has_audio": True}))
    project.audio_tracks.append(AudioTrack("music", "音乐", clips=[AudioClip("tune", "song", 0, 10_000, 0, 10_000)]))
    project.studio_state["audio_master_mode"] = "mix_all"
    project.validate()
    return project


def cut(project, what):
    """剪掉一段；第二個值說明剪完後的某一刻原本在哪裡。"""
    if what == "front":
        return playhead_edit_command(project, "ripple_start", 3000), lambda time: time + 3000
    if what == "end":
        return playhead_edit_command(project, "ripple_end", 7000), lambda time: time
    if what == "split":
        return clip_edit_command(project, project.video_tracks[0].id, "split", clip_id=project.video_tracks[0].clips[0].id, time_ms=5000), lambda time: time
    return ripple_ranges_command(project, [(4000, 6000)], include_independent_audio=True), lambda time: time if time < 4000 else time + 2000


def loudness(project, lane):
    """這條音軌每一刻的音量曲線（dB）。"""
    found = {}
    for layer in capture_audio_graph(project)["inputs"]:
        if layer["audio_track_id"] == lane and layer["audio_enabled"]:
            curves = [GainCurve.from_rows(row["points"]) for row in layer["audio_envelopes"] if row["role"] == "track_gain"]
            for time in range(layer["timeline_in_ms"] // STEP * STEP, layer["timeline_out_ms"], STEP):
                found[time] = round(sum(curve.at(time) for curve in curves), 2)
    return found


@pytest.mark.parametrize("kind", ["manual", "duck"])
@pytest.mark.parametrize("lane, what", [("film", "split"), ("film", "end"), ("music", "front"), ("music", "end"),
                                        ("film", "front"), ("film", "middle"),
                                        ("music", "middle")])
def test_the_volume_of_every_kept_moment_is_the_same(tmp_path, kind, lane, what):
    """Q／W 只動錄影自己的聲音，配樂留在原位，所以手畫的配樂曲線也該留在原位。"""
    project = recording(tmp_path)
    track = project.audio_tracks[0].id if lane == "film" else "music"
    points = tuple(Keyframe(time, db) for time, db in ((0, 0.0), (6500, 0.0), (6600, -18.0), (8000, -18.0), (8100, 0.0)))
    replace_curve_command(project, track, kind, GainCurve(points)).redo()
    before = loudness(project, track)
    assert before[7000] == -18 and before[3000] == before[9000] == 0
    command, came_from = cut(project, what)
    film_ends = 10_000
    if lane == "music" and what != "middle":
        if kind == "manual":
            came_from = lambda time: time
        else:       # 自動閃避是讓開錄影裡的人聲：配樂留在原位，壓低的時刻仍跟著人聲走
            film_ends = 7000
    command.redo()
    after = loudness(project, track)
    assert len(after) >= 70
    assert {time: db for time, db in after.items() if time < film_ends and db != before[came_from(time)]} == {}
    command.undo()
    assert loudness(project, track) == before


# ---------------------------------------------------------------- 人聲分離

@pytest.fixture
def separated(tmp_path, lab):  # noqa: F811
    """錄影的 5–9 秒做過人聲分離並放進時間軸：這 4 秒改播分離出來的兩條。"""
    project = recording(tmp_path)
    lane = project.audio_tracks[0].id
    stems = lab.service.separate(project.media.path, mode="fast", start_ms=5000, end_ms=9000, control=bridge.JobControl(timeout=20))
    separation.bind_stems_command(project, stems, start_ms=5000, source_lane=lane).redo()
    project.validate()
    return project


def voice(project):
    """每一刻聽到錄影的哪一秒，以及用的是原聲還是分離後的兩條。"""
    source = {asset.asset_id: asset for asset in project.media_pool}
    found = {}
    for row in capture_audio_graph(project)["segments"]:
        if row["asset_id"] == "song":
            continue
        stem = bool(source[row["asset_id"]].audio_metadata.get("stem_role"))
        for time in range(row["timeline_in_ms"], row["timeline_out_ms"], STEP):
            found.setdefault(time, set()).add(("分離" if stem else "原聲", row["source_in_ms"] + time - row["timeline_in_ms"] + (5000 if stem else 0)))
    return found


@pytest.mark.parametrize("what", ["split", "end", "front", "middle"])
def test_a_separated_voice_stays_with_its_picture(separated, what):
    before = voice(separated)
    assert before[4900] == {("原聲", 4900)} and before[5000] == {("分離", 5000)} and before[9000] == {("原聲", 9000)}
    command, came_from = cut(separated, what)
    command.redo()
    after = voice(separated)
    last = max(clip.timeline_out_ms for clip in separated.video_tracks[0].clips)
    assert last == {"split": 10_000, "end": 7000, "front": 7000, "middle": 8000}[what]
    assert {time: after.get(time) for time in range(0, last, STEP) if after.get(time) != before[came_from(time)]} == {}
    command.undo()
    assert voice(separated) == before
