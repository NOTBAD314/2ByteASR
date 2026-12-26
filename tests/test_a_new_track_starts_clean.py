"""刪掉一條音軌後再新建一條：新的那條是全新的，不能沿用被刪掉那條的音量、曲線、獨聽或人聲分離結果。"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_sound_settings_move_with_the_cut import recording
from tests.test_vocal_studio_bridge import lab, write_wav  # noqa: F401  (lab 是 fixture)
from twobyteasr.media import vocal_separation_service as separation
from twobyteasr.media import vocal_studio_bridge as bridge
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.playback.audio_playback_graph import set_audio_track_solo
from twobyteasr.projects.studio_project import MediaAsset, load_project, save_project
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_audio_clip, create_audio_track
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand
from twobyteasr.timeline.studio_track_gain import gain_command

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def film(tmp_path):
    """錄影和配樂之外，另有一個旁白素材和一個音效素材。"""
    project = recording(tmp_path)
    for name in ("speech", "effect"):
        path = write_wav(tmp_path / f"{name}.wav", frames=160_000)
        project.media_pool.append(MediaAsset(name, str(path), f"{name}.wav", name, 10_000, {"has_video": False}, {"has_audio": True}))
    project.validate()
    return project


def new_track(project, asset):
    """新建一條音軌，放上素材。"""
    media_graph_command(project, "新建音轨", create_audio_track).redo()
    track = next(track.id for track in project.audio_tracks if not track.clips)
    media_graph_command(project, "放入素材", lambda working: add_audio_clip(working, track, asset, timeline_in_ms=0)).redo()
    return track


def heard(project, asset):
    """成品裡每一刻聽到這個素材的哪一毫秒、多大聲（dB）。"""
    found = {}
    for layer in capture_audio_graph(project)["segments"]:
        if layer["asset_id"] == asset and layer["audio_enabled"]:
            curves = [GainCurve.from_rows(row["points"]) for row in layer["audio_envelopes"] if row["role"] == "track_gain"]
            for time in range(layer["timeline_in_ms"], layer["timeline_out_ms"], 500):
                assert time not in found
                found[time] = (layer["source_in_ms"] + time - layer["timeline_in_ms"],
                               round(float(layer["gain_db"]) + sum(curve.at(time) for curve in curves), 2))
    return found


LEFT_BEHIND = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "刪掉音軌時，它的音量曲線與自動閃避留在工程裡；新建的音軌拿到同一個編號，就變成跟著舊曲線忽大忽小"))
FADES = GainCurve((Keyframe(0, -30.0), Keyframe(4000, -30.0), Keyframe(5000, 0.0)))
SETTINGS = {
    "volume": lambda project, track: gain_command(project, track, -18.0).redo(),
    "solo": lambda project, track: set_audio_track_solo(project, track, True),
    "curve": lambda project, track: replace_curve_command(project, track, "manual", FADES).redo(),
    "duck": lambda project, track: replace_curve_command(project, track, "duck", FADES).redo(),
}


@pytest.mark.parametrize("setting", ["volume", "solo", pytest.param("curve", marks=LEFT_BEHIND), pytest.param("duck", marks=LEFT_BEHIND)])
def test_a_new_track_does_not_take_over_the_settings_of_a_deleted_one(film, tmp_path, setting):
    track = new_track(film, "effect")
    fresh = heard(film, "effect")
    assert fresh == {time: (time, 0.0) for time in range(0, 10_000, 500)}
    SETTINGS[setting](film, track)
    DeleteTrackCommand(film, "audio", track).redo()
    assert heard(film, "effect") == {}
    new_track(film, "speech")
    assert heard(film, "speech") == fresh
    again = load_project(save_project(film, tmp_path / "again.2byteproj"))
    assert heard(again, "speech") == fresh


def test_undoing_the_deletion_brings_the_settings_back(film):
    track = new_track(film, "effect")
    for change in SETTINGS.values():
        change(film, track)
    before = heard(film, "effect")
    command = DeleteTrackCommand(film, "audio", track)
    command.redo()
    command.undo()
    assert heard(film, "effect") == before


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "刪掉做過人聲分離的音軌後，「這幾秒改播分離聲音」的設定還在；新建的音軌拿到同一個編號，那幾秒就聽不到自己的聲音"))
def test_a_new_track_plays_all_of_its_own_sound_after_a_separated_track_is_deleted(film, tmp_path, lab):  # noqa: F811
    """被刪的那條在 3–6 秒做過人聲分離。新的一條放別的素材，這三秒要照樣聽得到。"""
    track = new_track(film, "effect")
    fresh = heard(film, "effect")
    stems = lab.service.separate(str(tmp_path / "effect.wav"), mode="fast", start_ms=3000, end_ms=6000, control=bridge.JobControl(timeout=20))
    separation.bind_stems_command(film, stems, start_ms=3000, source_lane=track).redo()
    assert set(fresh) - set(heard(film, "effect")) == set(range(3000, 6000, 500))
    DeleteTrackCommand(film, "audio", track).redo()
    new_track(film, "speech")
    assert heard(film, "speech") == fresh
