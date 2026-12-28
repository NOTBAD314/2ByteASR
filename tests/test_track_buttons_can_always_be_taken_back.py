"""軌道上的每個開關（顯示、鎖定、靜音、獨奏、改名）：按下去只動那一條軌道，復原、重做、跳歷史、重開都回得來。"""
import copy
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, AVTrackGroup, StudioCue, StudioMedia,
                                                SubtitleProject, VideoClip, VideoTrack, load_project, save_project)
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_commands import TrackStateCommand
from twobyteasr.timeline.studio_media_pool import active_video_clips, rename_video_track, set_video_track_state


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def project(*, linked=True, alias=False):
    """V1 有自己的聲音；V2 疊在上面；A9 是單獨的配樂。"""
    p = SubtitleProject(media=StudioMedia("main.mp4", duration_ms=30_000, fingerprint="main"), cues=[StudioCue("c", 0, 1000, "你好")])
    p.validate()
    asset = p.media_pool[0]
    asset.offline = False
    p.video_tracks.append(VideoTrack("V2", name="貼圖", z_index=1, clips=[VideoClip("over", asset.asset_id, 0, 9000, 1000, 10_000)]))
    p.audio_tracks.append(AudioTrack("A9", name="配樂", clips=[AudioClip("music", asset.asset_id, 0, 9000, 0, 9000)]))
    p.audio_tracks.append(AudioTrack("A2", name="貼圖的聲音"))
    p.av_track_groups.append(AVTrackGroup("G2", "V2", "A2", linked=linked))
    if alias:
        p.studio_state["audio_solo_track_ids"] = ["V2", "A9"]
    p.validate()
    return p


FIELDS = ("enabled", "locked", "muted", "soloed", "name")


def switches(p):
    return {track.id: {name: getattr(track, name) for name in FIELDS if hasattr(track, name)} for track in [*p.video_tracks, *p.audio_tracks]}


def everything(p):
    payload = copy.deepcopy(p.to_dict())
    payload.pop("updated_at"), payload["studio_state"].pop("edit_journal", None)
    for name in [name for name in payload["studio_state"] if "journal" in name]:
        payload["studio_state"].pop(name)
    return payload


def on_audio(track_id, field):
    def change(working):
        track = next(t for t in working.audio_tracks if t.id == track_id)
        setattr(track, field, not getattr(track, field))
    return change


def on_video(track_id, field):
    return lambda working: set_video_track_state(working, track_id, **{field: not getattr(next(t for t in working.video_tracks if t.id == track_id), field)})


# 開關：（怎麼按、應該改變的軌道與欄位）；連著的聲音跟著畫面軌一起變
BUTTONS = {
    "hide V2": (on_video("V2", "enabled"), {("V2", "enabled")}),
    "lock V2": (on_video("V2", "locked"), {("V2", "locked"), ("A2", "locked")}),
    "mute V2": (on_video("V2", "muted"), {("V2", "muted"), ("A2", "muted")}),
    "solo V2": (on_video("V2", "soloed"), {("V2", "soloed"), ("A2", "soloed")}),
    "rename V2": (lambda working: rename_video_track(working, "V2", " 新名字 "), {("V2", "name")}),
    "mute music": (on_audio("A9", "muted"), {("A9", "muted")}),
    "solo music": (on_audio("A9", "soloed"), {("A9", "soloed")}),
}


def differing(before, after):
    return {(track, name) for track, values in before.items() for name, value in values.items() if after[track][name] != value}


@pytest.mark.parametrize("name", list(BUTTONS))
@pytest.mark.parametrize("linked", [True, False], ids=["with its sound", "sound on its own"])
def test_a_button_changes_only_its_own_track_and_comes_back(name, linked):
    p = project(linked=linked)
    mutate, expected = BUTTONS[name]
    if not linked:
        expected = {(track, field) for track, field in expected if track != "A2"}
    before, buttons = everything(p), switches(p)
    command = TrackStateCommand(p, name, mutate)
    assert everything(p) == before, "還沒按下去之前不可以先改"
    command.redo()
    after = everything(p)
    assert differing(buttons, switches(p)) == expected
    if name == "rename V2":
        assert next(t for t in p.video_tracks if t.id == "V2").name == "新名字"
    for _ in range(2):
        command.undo()
        assert everything(p) == before
        command.redo()
        assert everything(p) == after


def test_hiding_a_picture_track_takes_it_out_of_the_picture_and_repaints():
    p = project()
    asset = p.media_pool[0]
    asset.offline = False
    seen = []
    state_for(p).subscribe(lambda event: seen.append(event.dirty))
    shown = lambda: [track.id for track, _ in active_video_clips(p, 2000)]
    assert shown() == ["V1", "V2"]
    command = TrackStateCommand(p, "hide", BUTTONS["hide V2"][0])
    for act, expected in ((command.redo, ["V1"]), (command.undo, ["V1", "V2"])):
        seen.clear()
        act()
        assert shown() == expected
        assert any(dirty & DirtyDomain.VIDEO_COMPOSITION for dirty in seen), "畫面要重新合成，不能停在舊的那格"
    seen.clear()
    TrackStateCommand(p, "mute", BUTTONS["mute V2"][0]).redo()
    assert seen and not any(dirty & DirtyDomain.VIDEO_COMPOSITION for dirty in seen), "只是靜音，不需要重畫"
    assert any(dirty & DirtyDomain.VIDEO_TRACKS for dirty in seen) and any(dirty & DirtyDomain.AUDIO_TRACKS for dirty in seen)
    assert all(dirty & DirtyDomain.AUTOSAVE for dirty in seen)


def test_locking_the_main_track_also_locks_its_editing():
    """主畫面軌的鎖有兩份記錄；其中一份沒跟上，剪輯就會繞過鎖定。"""
    p = project()
    assert sequence_of(p).video_track_locked is False
    lock = TrackStateCommand(p, "lock", on_video("V1", "locked"))
    lock.redo()
    assert sequence_of(p).video_track_locked is True and p.video_tracks[0].locked
    lock.undo()
    assert sequence_of(p).video_track_locked is False and not p.video_tracks[0].locked
    lock.redo()
    TrackStateCommand(p, "hide the other", BUTTONS["hide V2"][0]).redo()
    assert sequence_of(p).video_track_locked is True, "動別的軌道不影響主軌的鎖"


@pytest.mark.parametrize("name", ["hide V2", "mute V2", "solo V2", "rename V2"])
def test_a_locked_track_ignores_its_other_buttons(name):
    p = project()
    TrackStateCommand(p, "lock", BUTTONS["lock V2"][0]).redo()
    before = everything(p)
    with pytest.raises(ValueError):
        TrackStateCommand(p, name, BUTTONS[name][0])
    assert everything(p) == before


def test_an_old_solo_mark_is_retired_only_for_the_track_that_was_pressed():
    """舊工程把獨奏記在另一份清單；按過 V2 以後只有 V2 改用新記法，復原要連清單一起回來。"""
    p = project(alias=True)
    kept = list(p.studio_state["audio_solo_track_ids"])
    command = TrackStateCommand(p, "solo", BUTTONS["solo V2"][0])
    command.redo()
    assert "V2" not in p.studio_state["audio_solo_track_ids"] and "A9" in p.studio_state["audio_solo_track_ids"]
    command.undo()
    assert p.studio_state["audio_solo_track_ids"] == kept


@pytest.mark.parametrize("seed", range(4))
def test_history_can_return_to_any_combination_of_buttons(tmp_path, seed):
    pick = random.Random(seed)
    page = QWidget()
    p = page.project = project(alias=seed % 2 == 1)
    stack = history.HistoryStack(page)
    seen = {history.journal(p)["head"]: switches(p)}
    for _ in range(12):
        name = pick.choice(list(BUTTONS) + ["lock V1"])
        mutate = on_video("V1", "locked") if name == "lock V1" else BUTTONS[name][0]
        try:
            command = TrackStateCommand(p, name, mutate)
        except ValueError:  # 那條軌道正鎖著
            continue
        if command.edits:
            stack.push(command)
            seen[history.journal(p)["head"]] = switches(p)
    assert len(seen) > 4
    route = list(seen) * 2
    pick.shuffle(route)
    for node in route:
        if node != history.journal(p)["head"]:
            assert stack.checkout(node)
        assert switches(p) == seen[node]
        assert sequence_of(p).video_track_locked == p.video_tracks[0].locked
    path = save_project(p, tmp_path / "tracks.2byteproj")
    again = load_project(path)
    assert switches(again) == switches(p) and sequence_of(again).video_track_locked == again.video_tracks[0].locked
