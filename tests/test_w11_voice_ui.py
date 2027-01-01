"""Studio voice panel controls, real timeline PCM and history, offline model replay."""
import threading
import time
from types import SimpleNamespace
import wave

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from twobyteasr.projects.speaker_names import initialize_speaker_names
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle
from twobyteasr.recognition.overlap_separation import SpectralSeparator
from twobyteasr.recognition.speaker_vault import SpeakerVault, VoiceProfile
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.studio import director_voice_actions as actions, director_voice_ui as ui
from twobyteasr.studio.history_drawer_ui import HistoryStack


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def panel(app, monkeypatch, tmp_path):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    t = np.arange(16000) / 16000
    a, b = (.11 * np.sin(2 * np.pi * freq * t) for freq in (300, 2000))
    source = tmp_path / "two.wav"
    with wave.open(str(source), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes((np.concatenate([a, b, a+b]) * 32767).astype("<i2").tobytes())
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=3000),
                              speakers=[StudioSpeaker("S00"), StudioSpeaker("S01")],
                              cues=[StudioCue("a", 0, 1000, "solo", "S00"),
                                    StudioCue("b", 1000, 2000, "solo", "S01"),
                                    StudioCue("c", 2000, 3000, "rough", "S00"),
                                    StudioCue("d", 2000, 3000, "early", "S01")])
    project.styles.append(SubtitleStyle("large", "Large", bold=True))
    initialize_speaker_names(project)
    project.validate()
    bank = SpeakerVault(tmp_path / "bank.sqlite", model="ecapa-v1", candidate_threshold=.45)
    monkeypatch.setattr(actions, "voice_bank", lambda: bank)
    monkeypatch.setattr(ui, "voice_bank", lambda: bank)

    def tone(pcm, rate):
        return np.argmax(np.abs(np.fft.rfft(pcm))) * rate / len(pcm)

    def local(*args, **kwargs):
        return lambda pcm, rate: [1, 0] if tone(pcm, rate) < 900 else [0, 1]

    def transcribe(pcm, rate):
        assert threading.current_thread() != threading.main_thread()
        text = "first" if tone(pcm, rate) < 900 else "second"
        return [SpeechSegment(1, 0, 1., text, .9, [])]

    monkeypatch.setattr(actions.EcapaEmbedder, "local", local)
    monkeypatch.setattr(actions.SepFormer, "local", lambda **kw: SpectralSeparator(low_speaker="S00"))
    monkeypatch.setattr(actions, "PrimaryASR", lambda *args, **kw: transcribe)
    page = QWidget()
    page.project = project
    page.session = SimpleNamespace(generation=1)
    page.undo_stack = HistoryStack(page)
    page.timeline = SimpleNamespace(locked_speakers=set())
    page._speaker_structure_changed = page._changed = lambda: None
    widget = ui.VoicePanel(page)
    widget.resize(900, 540)
    widget.show()
    app.processEvents()
    yield widget
    widget.cancel()
    _wait(widget)
    widget.close()
    widget.deleteLater()
    page.deleteLater()
    app.processEvents()


def _wait(panel):
    deadline = time.monotonic() + 25
    while panel.is_busy() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)
    assert not panel.is_busy(), panel.status.text()


def _scan(panel):
    panel.analyze.click()
    _wait(panel)
    assert panel.scan is not None, panel.status.text()
    assert set(panel.scan.probes) == {"S00", "S01"}, panel.status.text()


def test_timeline_preview_checked_application_and_undo(panel):
    _scan(panel)
    assert panel.scan.windows == [(2000, 3000, "S00", "S01")]
    panel.split.click()
    _wait(panel)
    assert panel.preview is not None, panel.status.text()
    assert len(panel.preview.audio) == 3
    assert [line.text() for line in panel.after] == ["first", "second"]
    assert not panel.apply.isEnabled()
    assert all(btn.isEnabled() for btn in panel.listen)
    assert panel.listen_mix.isEnabled()
    assert all(btn.isEnabled() for btn in panel.checks)
    page = panel.page
    assert page.undo_stack.count() == 0
    panel.checks[0].click()
    panel.apply.click()
    assert [c.text for c in page.project.cues[-2:]] == ["first", "early"], panel.status.text()
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert [c.text for c in page.project.cues[-2:]] == ["rough", "early"]
    page.undo_stack.redo()
    assert [c.text for c in page.project.cues[-2:]] == ["first", "early"]


def test_register_style_undo_and_explicit_delete(panel, monkeypatch):
    _scan(panel)
    panel.name.setText("Mira")
    panel.color.setText("#336699")
    panel.style.setCurrentIndex(panel.style.findData("large"))
    panel.register.click()
    _wait(panel)
    page = panel.page
    assert page.project.speakers[0].name == "Mira", panel.status.text()
    assert page.project.cues[0].style_id == "large"
    assert page.project.cues[0].appearance_override["primary_color"] == "#336699"
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert page.project.speakers[0].name == "S00"
    assert page.project.cues[0].style_id == "default"
    assert ui.voice_bank().profiles()[0].name == "Mira"
    _scan(panel)
    assert panel.profile.currentText() == "Mira"
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    panel.delete.click()
    _wait(panel)
    assert not ui.voice_bank().profiles()


def test_moderate_candidate_explicit_confirmation(panel):
    bank = ui.voice_bank()
    bank.enroll(VoiceProfile("tag", "Mira", threshold=.9), [[.6, .8]])
    _scan(panel)
    assert panel.confirm.isEnabled()
    assert panel.scan.matches["S00"].status == "candidate"
    assert panel.page.project.speakers[0].name == "S00"
    assert bank.match([1, 0]).samples == 1
    panel.confirm.click()
    _wait(panel)
    assert panel.page.project.speakers[0].name == "Mira", panel.status.text()
    assert bank.match([1, 0]).samples == 2
    panel.page.undo_stack.undo()
    assert panel.page.project.speakers[0].name == "S00"


@pytest.mark.parametrize("guard", ["locked", "manual", "confirmed", "translated", "blank", "edited", "done"])
def test_check_again_before_undoable_adoption(panel, guard):
    page = panel.page
    p = page.project
    if guard == "locked":
        page.timeline.locked_speakers.add("S00")
    elif guard == "manual":
        p.studio_state["manual_caption_text"] = {"c": "rough"}
    elif guard == "confirmed":
        p.studio_state["review_confirmations"] = {"c": True}
    elif guard == "done":
        p.studio_state["cue_statuses"] = {"c": "done"}
    elif guard == "translated":
        p.generation_metadata["translations"] = {"c": "draft"}
    elif guard == "blank":
        p.generation_metadata["translation_records"] = {"records": {"c": {"text": ""}}}
    else:
        p.cues[2].original_text = "old"
    lanes = [actions.Lane("S00", "rough", "first", "c"), actions.Lane("S01", "early", "second", "d")]
    assert actions.adoption_command(page, lanes) is None
    assert page.undo_stack.count() == 0


def test_late_callback_and_cancel_do_not_write(panel, monkeypatch):
    began = threading.Event()
    done = threading.Event()

    def busy(project, token):
        began.set()
        while not done.is_set():
            token.wait(.005)
        return actions.Scan([], [], (), {}, {}, "")

    monkeypatch.setattr(actions, "scan", busy)
    panel.analyze.click()
    assert panel.is_busy() and began.wait(timeout=2)
    panel.cancel()
    _wait(panel)
    assert panel.scan is None
    panel.analyze.click()
    panel.page.session.generation += 1
    done.set()
    _wait(panel)
    assert panel.scan is None
    assert panel.page.undo_stack.count() == 0
    assert not ui.voice_bank().profiles()


def test_both_lanes_one_history_entry_and_audio_buffers(panel, monkeypatch):
    from PySide6 import QtMultimedia
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtMultimedia import QAudioFormat

    captured = []

    class Output:
        def isFormatSupported(self, fmt):
            return fmt.channelCount() == 2 and fmt.sampleRate() == 48000

        def preferredFormat(self):
            fmt = QAudioFormat()
            fmt.setSampleRate(48000)
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
            return fmt

        def isNull(self):
            return False

    class Sink(QObject):
        stateChanged = Signal(object)

        def __init__(self, device, fmt, parent):
            super().__init__(parent)
            assert device.isFormatSupported(fmt)

        def start(self, stream):
            pcm = np.frombuffer(bytes(stream.readAll()), dtype="<f4")
            np.testing.assert_array_equal(pcm[::2], pcm[1::2])
            captured.append(pcm[::2])

        def reset(self):
            pass

    monkeypatch.setattr(QtMultimedia, "QAudioSink", Sink)
    monkeypatch.setattr(QtMultimedia, "QMediaDevices", SimpleNamespace(defaultAudioOutput=Output))
    _scan(panel)
    panel.split.click()
    _wait(panel)
    panel.listen_mix.click()
    for index in range(2):
        panel.listen[index].click()
        panel.checks[index].click()
    panel.stop.click()
    assert len(captured) == 3
    assert all(len(samples) == 48000 for samples in captured)
    assert [np.argmax(np.abs(np.fft.rfft(samples))) for samples in captured[1:]] == [300, 2000]
    assert panel.sink is None
    panel.apply.click()
    assert panel.page.undo_stack.count() == 1
    assert [c.text for c in panel.page.project.cues[-2:]] == ["first", "second"]
    panel.page.undo_stack.undo()
    assert [c.text for c in panel.page.project.cues[-2:]] == ["rough", "early"]


@pytest.mark.parametrize("late", ["lock", "translate", "source", "text"])
def test_stale_after_preview_refused(panel, late):
    _scan(panel)
    panel.split.click()
    _wait(panel)
    assert panel.checks[0].isEnabled()
    panel.checks[0].click()
    page = panel.page
    expected = "rough"
    if late == "lock":
        page.timeline.locked_speakers.add("S00")
    elif late == "translate":
        page.project.generation_metadata["translations"] = {"c": "translated"}
    elif late == "source":
        with open(page.project.media.path, "ab") as f:
            f.write(b"new source")
    else:
        page.project.cues[2].text = expected = "human"
    panel.apply.click()
    assert page.undo_stack.count() == 0
    assert page.project.cues[2].text == expected


def test_disabled_panel_does_not_read_voice_bank(panel, monkeypatch):
    monkeypatch.delenv("TWOBYTEASR_ASR_NEXTGEN")
    panel.analyze.click()
    assert not panel.is_busy() and not ui.voice_bank().path.exists()


def _evidence_input(panel, tmp_path, *, deleted=False, absent_speaker=False):
    from twobyteasr.recognition.recognition_result import media_identity_for_task, stamp_result
    from twobyteasr.timeline.studio_commands import delete_cues_command

    page = panel.page
    p = page.project
    if not deleted:
        p.cues.pop()
    p.asr_evidence = {
        "segment:1": dict(start_ms=2000, end_ms=3000, speaker_id="S00", text="rough",
                          primary_source="moss-host", confidence=.92),
        "segment:2": dict(start_ms=2000, end_ms=3000, speaker_id="S01", text="early",
                          primary_source="sensevoice", confidence=.85,
                          words=[dict(text="early", start_ms=2020, end_ms=2980)]),
    }
    p.cues[2].evidence_refs = ["segment:1", "segment:2"]
    if absent_speaker:
        p.speakers.pop()
        p.cues.pop(1)
        initialize_speaker_names(p)
        p.asr_evidence["segment:3"] = dict(start_ms=1000, end_ms=2000, speaker_id="S01",
                                           text="solo", primary_source="moss", confidence=.9)
    stamp_result(p, tmp_path / "receipt.2byteproj", job_id="w11-gap",
                 media_identity=media_identity_for_task(p.media.path))
    if deleted:
        page.undo_stack.push(delete_cues_command(p, ["d"]))
    return p


def _audition(panel):
    _scan(panel)
    assert panel.scan.windows == [(2000, 3000, "S00", "S01")], panel.scan.windows
    assert all(sample["end"] < 2 for sample in panel.scan.samples)
    panel.split.click()
    _wait(panel)
    assert panel.preview is not None, panel.status.text()
    assert panel.preview.missing


@pytest.mark.parametrize("absent_speaker", [False, True])
def test_explicit_missing_track_insertion_undo_redo_reopen(panel, tmp_path, absent_speaker):
    from twobyteasr.projects.studio_project import load_project, save_project

    p = _evidence_input(panel, tmp_path, absent_speaker=absent_speaker)
    p.cues[-1].text = "saved"
    p.studio_state["manual_caption_text"] = {"c": "saved"}
    p.studio_state["review_confirmations"] = {"c": True}
    p.generation_metadata["translation_records"] = {"records": {"c": {"text": "", "cleared": True}}}
    old = [(c.id, c.text, c.speaker_id) for c in p.cues]
    _audition(panel)
    assert not panel.checks[0].isEnabled()
    assert panel.checks[1].isEnabled(), (panel.status.text(), panel.preview.lanes)
    lane = panel.preview.lanes[1]
    assert lane.addition and lane.addition.ref == "segment:2"
    assert not panel.checks[1].isChecked()
    assert not panel.apply.isEnabled() and not panel.page.undo_stack.count()
    panel.checks[1].click()
    panel.apply.click()
    assert panel.page.undo_stack.count() == 1, panel.status.text()
    assert len(p.cues) == len(old) + 1, panel.status.text()
    cue = next(c for c in p.cues if c.id == lane.target)
    assert (cue.speaker_id, cue.text, cue.start_ms, cue.end_ms) == ("S01", "second", 2000, 3000)
    assert cue.original_text == "early" and cue.evidence_refs == ["segment:2"]
    assert "S01" in [s.id for s in p.speakers]
    assert [c.text for c in p.cues if c.id == "c"] == ["saved"]
    panel.page.undo_stack.undo()
    assert [(c.id, c.text, c.speaker_id) for c in p.cues] == old
    assert ("S01" in [s.id for s in p.speakers]) == (not absent_speaker)
    panel.page.undo_stack.redo()
    saved = load_project(save_project(p, tmp_path / "recovered.2byteproj"))
    restored = next(c for c in saved.cues if c.id == lane.target)
    assert restored.evidence_refs == ["segment:2"]
    assert saved.asr_evidence[restored.evidence_refs[0]]["words"][0]["start_ms"] == 2020
    assert saved.studio_state["review_confirmations"]["c"]
    assert saved.generation_metadata["translation_records"]["records"]["c"]["cleared"]


def test_mixed_insert_and_adopt_share_one_native_history_step(panel, tmp_path):
    p = _evidence_input(panel, tmp_path)
    _audition(panel)
    assert all(c.isEnabled() for c in panel.checks), panel.status.text()
    for box in panel.checks:
        box.click()
    panel.apply.click()
    assert panel.page.undo_stack.count() == 1, panel.status.text()
    assert {c.text for c in p.cues if c.start_ms == 2000} == {"first", "second"}
    panel.page.undo_stack.undo()
    assert [(c.id, c.text) for c in p.cues if c.start_ms == 2000] == [("c", "rough")]


@pytest.mark.parametrize("guard", ["deleted", "unstamped", "partial", "foreign", "locked", "tampered"])
def test_missing_voice_retained_for_audition_only(panel, tmp_path, guard):
    p = _evidence_input(panel, tmp_path, deleted=guard == "deleted")
    if guard == "unstamped":
        p.generation_metadata.pop("recognition_result")
    elif guard == "partial":
        p.asr_evidence["segment:2"]["start_ms"] = 1900
    elif guard == "foreign":
        p.generation_metadata["recognition_result"]["project_id"] = "another"
    elif guard == "locked":
        panel.page.timeline.locked_speakers.add("S01")
    elif guard == "tampered":
        with open(p.media.path, "ab") as stream:
            stream.write(b"changed")
    _audition(panel)
    assert all(btn.isEnabled() for btn in panel.listen)
    assert not any(check.isEnabled() for check in panel.checks)
    assert not panel.apply.isEnabled()
    assert not [c for c in p.cues if c.start_ms == 2000 and c.speaker_id == "S01"]


@pytest.mark.parametrize("guard", ["ime", "draft", "dirty", "composing"])
def test_editor_guard_and_busy_signal(panel, guard):
    changes = []
    panel.busyChanged.connect(changes.append)
    _scan(panel)
    assert changes == [True, False]
    page = panel.page
    if guard == "ime":
        page._studio_ime_composing = True
    elif guard == "draft":
        page._caption_draft = {}
    else:
        page.translation_text = SimpleNamespace(**{guard: True})
    panel.analyze.click()
    assert not panel.is_busy()
    assert not panel._current()
    assert changes == [True, False]


def test_untrusted_activity_not_interpreted_as_a_missing_track(panel, tmp_path):
    p = _evidence_input(panel, tmp_path)
    b = p.asr_evidence["segment:2"]
    b["confidence"] = .01
    assert not actions._regions(p)[1]
    b.update(confidence=.99, primary_source="llm")
    assert not actions._regions(p)[1]
    b["primary_source"] = "qwen3-asr"
    p.video_tracks[0].clips[0].playback_rate = 1.5
    assert actions._regions(p)[2]


@pytest.mark.parametrize("change", ["evidence", "receipt", "lock", "ime"])
def test_gap_rechecks_live_approval(panel, tmp_path, change):
    p = _evidence_input(panel, tmp_path)
    _audition(panel)
    panel.checks[1].click()
    if change == "evidence":
        p.asr_evidence["segment:2"]["confidence"] = .01
    elif change == "receipt":
        p.generation_metadata.pop("recognition_result")
    elif change == "lock":
        panel.page.timeline.locked_speakers.add("S01")
    else:
        panel.page._studio_ime_composing = True
    panel.apply.click()
    assert panel.page.undo_stack.count() == 0
    assert sum(c.start_ms == 2000 for c in p.cues) == 1


def test_deleted_recovery_is_not_offered_again(panel, tmp_path):
    from twobyteasr.timeline.studio_commands import delete_cues_command

    p = _evidence_input(panel, tmp_path)
    _audition(panel)
    cue_id = panel.preview.lanes[1].target
    panel.checks[1].click()
    panel.apply.click()
    assert any(c.id == cue_id for c in p.cues)
    panel.page.undo_stack.push(delete_cues_command(p, [cue_id]))
    assert not any(c.id == cue_id for c in p.cues)
    # The original caption digest now matches again. The live history still
    # proves that this particular candidate was deleted intentionally.
    _audition(panel)
    assert not panel.checks[1].isEnabled()
