"""軌道音量視窗：旁邊的音量表要顯示那一軌真正的聲音大小（含正在調的音量）；按應用才保存，取消或專案換掉就完全不留。"""
import os
import random
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.projects.studio_project import AudioTrack, StudioMedia, SubtitleProject
from twobyteasr.studio import gain_scale as scale
from twobyteasr.timeline.studio_track_gain import show_track_gain, track_gain_db


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"0")
    project = SubtitleProject(media=StudioMedia(str(media), duration_ms=60_000))
    project.validate()
    project.audio_tracks += [AudioTrack("A2", "解說"), AudioTrack("A3", "音樂", locked=True)]
    for track in (*project.audio_tracks[:2], project.video_tracks[0]):
        track.locked = False
    project.studio_state["audio_track_gain_db"] = {"A1": -3., "A3": 5.}
    page = QWidget()
    page.project, page.undo_stack, page.save_state = project, QUndoStack(page), QLabel(page)
    page.timeline = SimpleNamespace(selected_audio_track_id="A2", selected_video_track_id="")
    page.video, page.heard, page._gain_preview_values = SimpleNamespace(_paused=False), [], {}
    page._refresh_audio_mix_only = lambda: page.heard.append(dict(page._gain_preview_values))
    page.sound = {}
    page.audio_engine = SimpleNamespace(telemetry_snapshot=lambda: page.sound)

    def play(age=0., **peaks):
        page.sound = dict(received_monotonic=time.monotonic() - age, decoder_inputs=[dict(track_id=k, peak=v) for k, v in peaks.items()])

    def shown():
        """音量表慢慢落下，等它停在目前的大小。"""
        for _ in range(40):
            page._track_gain_dialog._tick()
        return {key: strip.meter.level() for key, strip in page._track_gain_dialog.strips.items()}
    page.play, page.shown = play, shown
    show_track_gain(page, "A2")
    yield page
    if page._track_gain_dialog is not None:
        page._track_gain_dialog.done(0)
    page.close()
    app.processEvents()


def height(db):
    return pytest.approx(max(0., min(1., (db + 48) / 48)), abs=1e-6)


def test_each_meter_shows_its_own_track_with_its_volume(window):
    window.play(A1=1., A2=.1, A3=.01)
    assert window.shown() == dict(A1=height(-3), A2=height(-20), A3=height(-35))
    window._track_gain_dialog.strips["A2"].fader.setValue(6.)
    assert window.shown() == dict(A1=height(-3), A2=height(-14), A3=height(-35)), "正在調的音量馬上看得到"
    window.play(A2=.5)
    assert window.shown() == dict(A1=0., A2=height(-6.0206 + 6), A3=0.), "沒有聲音的軌道要落回零"


@pytest.mark.parametrize("why", ["paused", "old", "silent", "broken", "no engine"])
def test_a_meter_never_shows_sound_that_is_not_playing(window, why):
    window.play(A1=1., A2=1.)
    assert min(window.shown()[k] for k in ("A1", "A2")) > .9
    if why == "paused":
        window.video._paused = True
    elif why == "old":
        window.play(age=1., A1=1., A2=1.)
    elif why == "silent":
        window.play(A1=0., A2=0.)
    elif why == "broken":
        window.audio_engine.telemetry_snapshot = lambda: 1 / 0
    else:
        window.audio_engine = None
    assert window.shown() == dict(A1=0., A2=0., A3=0.)


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("ending", ["ok", "cancel", "another project"])
def test_only_accepted_changes_are_kept_as_one_step(window, seed, ending):
    pick = random.Random(seed)
    project, dialog = window.project, window._track_gain_dialog
    before = {key: track_gain_db(project, key) for key in ("A1", "A2", "A3")}
    wanted = dict(before)
    for _ in range(pick.randrange(0, 7)):
        key, value = pick.choice(["A1", "A2"]), pick.choice([before["A1"], 0., 1., -6.5, 24., -60., pick.uniform(-20, 10)])
        moved = abs(dialog.pending[key] - scale.snap(value, fine=True)) > 1e-6
        (dialog.strips[key].fader if pick.random() < .5 else dialog.strips[key].spin).setValue(value)
        wanted[key] = scale.snap(value, fine=True)
        assert dialog.strips[key].fader.value() == pytest.approx(wanted[key]) == dialog.strips[key].spin.value(), "推子和數字永遠一致"
        if moved:
            assert dialog.selected == key and [k for k, strip in dialog.strips.items() if strip.current] == [key], "正在調的那一軌標成目前"
    changed = {k: v for k, v in wanted.items() if abs(v - before[k]) > 1e-6}
    assert window._gain_preview_values == changed and dialog.changed() == changed
    assert {key: track_gain_db(project, key) for key in before} == before, "還沒按應用"
    if ending == "another project":
        window.project = SubtitleProject(media=StudioMedia("other.mp4", duration_ms=1000))
    dialog.commit() if ending != "cancel" else dialog.reject()
    assert window._gain_preview_values == {}
    kept = wanted if ending == "ok" else before
    assert {key: track_gain_db(project, key) for key in before} == kept
    assert window.undo_stack.count() == (1 if ending == "ok" and changed else 0)
    if window.undo_stack.count():
        window.undo_stack.undo()
        assert {key: track_gain_db(project, key) for key in before} == before
        window.undo_stack.redo()
        assert {key: track_gain_db(project, key) for key in before} == wanted


def test_reset_leaves_the_locked_track_alone(window):
    dialog = window._track_gain_dialog
    dialog._reset_all()
    assert dialog.changed() == dict(A1=0.) and dialog.pending["A3"] == 5.
    dialog.commit()
    assert [track_gain_db(window.project, k) for k in ("A1", "A2", "A3")] == [0., 0., 5.]


def test_a_track_locked_meanwhile_is_not_changed(window):
    dialog = window._track_gain_dialog
    dialog.strips["A1"].spin.setValue(4.)
    window.project.audio_tracks[0].locked = True
    dialog.commit()
    assert track_gain_db(window.project, "A1") == -3. and window.undo_stack.count() == 0 and "锁定" in window.save_state.text() and window._gain_preview_values == {}
