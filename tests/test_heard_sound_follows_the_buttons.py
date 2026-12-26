"""每條軌道的靜音、獨奏、片段開關與音量怎麼按，試聽與匯出聽到的就是哪些聲音。

靜音與獨奏的每一種組合都逐一驗證；連動的畫面與聲音不管按在哪一邊，結果都一樣。
"""
from itertools import product

import pytest

from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.playback.audio_graph import capture_audio_graph, preview_audio_layers
from twobyteasr.playback.audio_playback_graph import set_audio_track_solo, solo_track_ids

SPANS = {"main": [(0, 60000)], "second": [(10000, 15000), (20000, 25000)], "song": [(12000, 20000)]}
MOMENTS = (0, 9999, 10000, 11999, 12000, 14999, 15000, 19999, 20000, 24999, 25000, 59999)


def lanes(p):
    return {"main": p.audio_tracks[0], "second": linked_lane(p, second_track(p)), "song": song_lane(p)}


def heard(p, moment):
    names = {lane.id: name for name, lane in lanes(p).items()}
    return {names[row["audio_track_id"]] for row in preview_audio_layers(capture_audio_graph(p), moment)}


def on_at(moment):
    return {name for name, spans in SPANS.items() if any(start <= moment < end for start, end in spans)}


@pytest.mark.parametrize("muted", list(product((False, True), repeat=3)), ids=str)
def test_every_combination_of_mute_and_solo(project, muted):
    for (name, lane), flag in zip(lanes(project).items(), muted):
        lane.muted = flag
    loud = {name for name, flag in zip(SPANS, muted) if not flag}
    for solo in product((False, True), repeat=3):
        chosen = {name for name, flag in zip(SPANS, solo) if flag}
        for name, lane in lanes(project).items():
            set_audio_track_solo(project, lane.id, name in chosen)
        for moment in MOMENTS:
            assert heard(project, moment) == on_at(moment) & loud & (chosen or set(SPANS)), (chosen, moment)


def test_solo_is_the_same_button_on_the_picture_and_on_its_sound(project):
    picture, sound = second_track(project), linked_lane(project, second_track(project))
    for pressed, released in ((picture, sound), (sound, picture)):
        set_audio_track_solo(project, pressed.id, True)
        assert heard(project, 13000) == {"second"}
        set_audio_track_solo(project, song_lane(project).id, True)
        assert heard(project, 13000) == {"second", "song"}
        set_audio_track_solo(project, released.id, False)
        assert heard(project, 13000) == {"song"}
        set_audio_track_solo(project, song_lane(project).id, False)
        assert not solo_track_ids(project) and heard(project, 13000) == {"main", "second", "song"}


@pytest.mark.parametrize("switch", ["clip off", "sound of the clip off", "lane off", "picture lane off"])
def test_a_switched_off_part_is_silent_and_the_rest_plays_on(project, switch):
    picture, sound = second_track(project), linked_lane(project, second_track(project))
    owned = next(clip for clip in sound.clips if clip.linked_video_clip_id == picture.clips[0].id)
    {"clip off": picture.clips[0], "sound of the clip off": owned, "lane off": sound, "picture lane off": picture}[switch].enabled = False
    assert heard(project, 13000) == {"main", "song"}
    assert heard(project, 22000) == ({"main"} if "lane" in switch else {"main", "second"})


def test_each_sound_plays_its_own_file_from_the_right_place(project):
    song_lane(project).clips[0].gain_db = -6.0
    rows = {row["audio_track_id"]: row for row in preview_audio_layers(capture_audio_graph(project), 14000)}
    names = {lanes(project)[name].id: name for name in SPANS}
    found = {names[key]: (row["source_path"].replace("\\", "/").rsplit("/", 1)[-1], row["source_ms"], row["gain_db"])
             for key, row in rows.items()}
    assert found == {"main": ("main.mp4", 14000, 0), "second": ("clip.mp4", 4000, 0), "song": ("song.wav", 2000, -6.0)}
