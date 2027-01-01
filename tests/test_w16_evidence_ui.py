"""W16: from Studio entries to explicit, occurrence-scoped changes. No ASR or network required."""
from dataclasses import replace
import os
from pathlib import Path
import time
from types import SimpleNamespace
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.evidence_graph import AudioRef, build_graph
from twobyteasr.recognition.service import CancellationToken
from twobyteasr.studio import evidence_proofread_actions as actions
from twobyteasr.studio import evidence_proofread_media as media
from twobyteasr.studio import evidence_proofread_ui as ui
from twobyteasr.studio.listen_check_ui import add_recognition_fix_menu


def film(path, lines=("给我月影箭", "月影箭在这里", "我更喜欢月影箭"), *, duration_ms=None):
    project = SubtitleProject(media=StudioMedia(str(path), duration_ms=duration_ms or len(lines)*2500),
                              cues=[StudioCue(str(i), i*2500, i*2500+2000, line, "A")
                                    for i, line in enumerate(lines)], speakers=[StudioSpeaker("A")])
    project.validate()
    glossary = GlossarySnapshot((GlossaryLibrary("星河传说", "星河传说", "1",
                                                 (TermEntry("月影剑", ("月影箭",)),)),))
    project.generation_metadata["terminology_snapshot"] = glossary.to_dict()
    return project


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def page(tmp_path, app, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_EVIDENCE_PROOFREAD", "1")
    monkeypatch.setattr("twobyteasr.runtime_paths.user_data_root", lambda: tmp_path)
    p = QWidget()
    p.project = film(tmp_path / "test.wav")
    p.undo_stack = QUndoStack(p)
    p._changed = lambda *_a, **_k: None
    p.timeline = SimpleNamespace(locked_speakers=set())
    p.show()
    yield p
    if getattr(p, "_evidence_proofread", None) is not None:
        p._evidence_proofread.close()
    p.close()
    app.processEvents()


def wait(dialog):
    until = time.monotonic() + 12
    while dialog.token is not None and time.monotonic() < until:
        QTest.qWait(30)
        time.sleep(.01)
    assert dialog.token is None and dialog.card, dialog.status.text()


def texts(page):
    return [c.text for c in page.project.cues]


def offers(page):
    return tuple(c for c in build_graph(page.project).cards if c.after)


def test_visible_menu_and_disable(page, monkeypatch):
    monkeypatch.delenv("TWOBYTEASR_EVIDENCE_PROOFREAD")
    menu = QMenu(page)
    add_recognition_fix_menu(page, menu, "1")
    entry, = [a for a in menu.actions() if a.objectName() == "evidenceProofreadEntry"]
    entry.trigger()
    dialog = page._evidence_proofread
    wait(dialog)
    assert dialog.isVisible() and dialog.card.cue_id == "1" and dialog.card.after == "月影剑"
    assert dialog.single.isEnabled() and dialog.batch.isVisible()
    assert not dialog.stem.isEnabled()
    assert not page.undo_stack.canUndo()
    dialog.close()
    monkeypatch.setenv("TWOBYTEASR_EVIDENCE_PROOFREAD", "0")
    other = QMenu(page)
    add_recognition_fix_menu(page, other, "1")
    assert not any(a.objectName() == "evidenceProofreadEntry" for a in other.actions())


def test_batch_preview_cancel_apply_and_one_undo(page):
    page.project.studio_state["manual_caption_text"] = {"2": page.project.cues[2].text}
    before = texts(page)
    ui.show_evidence(page, "0")
    dialog = page._evidence_proofread
    wait(dialog)
    assert len(dialog.others) == 1
    dialog.batch.click()
    assert dialog.diffs.rowCount() == 2 and dialog.diffs.item(1, 2).text() == "月影剑在这里"
    dialog.back.click()
    assert texts(page) == before and not page.undo_stack.canUndo()
    dialog.batch.click()
    dialog.accept_all.click()
    assert texts(page) == ["给我月影剑", "月影剑在这里", before[2]], dialog.status.text()
    wait(dialog)
    assert page.undo_stack.index() == 1 and dialog.undo.isEnabled()
    assert page.project.studio_state["manual_caption_text"]["1"] == "月影剑在这里"
    dialog.undo.click()
    wait(dialog)
    assert texts(page) == before and page.undo_stack.index() == 0
    assert page.project.studio_state["manual_caption_text"] == {"2": before[2]}
    assert not page.project.generation_metadata.get("glossary_review_jobs")
    page.undo_stack.redo()
    assert texts(page) == ["给我月影剑", "月影剑在这里", before[2]]


def test_one_only_and_whitelist_across_dialog_reopen(page):
    ui.show_evidence(page, "1")
    dialog = page._evidence_proofread
    wait(dialog)
    before = texts(page)
    dialog.ignore.click()
    assert dialog.ignored and texts(page) == before
    dialog.close()
    ui.show_evidence(page, "1")
    dialog = page._evidence_proofread
    wait(dialog)
    assert not dialog.single.isEnabled() and not dialog.batch.isVisible()
    other = film("another.mp4")
    assert not actions.ExceptionsList(other).entries()
    dialog.ignore.click()
    assert dialog.single.isEnabled()
    dialog.single.click()
    wait(dialog)
    assert texts(page) == [before[0], "月影剑在这里", before[2]]
    assert page.undo_stack.index() == 1
    assert "2" in dialog.batch.text()
    dialog.batch.click()
    assert dialog.diffs.rowCount() == 2
    dialog.accept_all.click()
    wait(dialog)
    assert page.undo_stack.index() == 2
    assert texts(page) == [t.replace("月影箭", "月影剑") for t in before]
    dialog.undo.click()
    wait(dialog)
    assert texts(page) == [before[0], "月影剑在这里", before[2]]


def test_occurrences_unicode_same_cue_wrong_entity_and_collisions(page):
    page.project = film("p.wav", ["🐰月影箭和月影箭"])
    first, second = offers(page)
    assert (first.start, second.start) == (1, 5)
    assert not actions.planned_changes(page, (first, first))
    assert not actions.planned_changes(page, (first, replace(second, entity_id="alien")))
    assert not actions.planned_changes(page, (replace(first, start=0),))
    assert actions.planned_changes(page, (second,))[0].after == "🐰月影箭和月影剑"
    changes = actions.planned_changes(page, (second, first))
    assert len(changes) == 1 and changes[0].after == "🐰月影剑和月影剑"
    assert actions.adopt(page, changes, actions.revision(page))
    assert texts(page) == ["🐰月影剑和月影剑"]
    page.undo_stack.undo()
    assert texts(page) == ["🐰月影箭和月影箭"]


@pytest.mark.parametrize("changed", ["deleted", "edited", "time", "track", "confirmed", "manual", "ignored",
                                     "editor", "other_project", "filepath"])
def test_stale_batch_is_refused_as_a_unit(page, changed):
    cards = offers(page)
    version = actions.revision(page)
    plan = actions.planned_changes(page, cards)
    assert len(plan) == 3
    project = page.project
    if changed == "deleted":
        project.cues.pop()
    elif changed == "edited":
        project.cues[1].text = "新字"
    elif changed == "time":
        project.cues[1].start_ms += 1
    elif changed == "track":
        page.timeline.locked_speakers.add("A")
    elif changed == "confirmed":
        project.studio_state["cue_statuses"] = {"1": "done"}
    elif changed == "manual":
        project.studio_state["manual_caption_text"] = {"1": project.cues[1].text}
    elif changed == "ignored":
        actions.ExceptionsList(project).set_ignored(cards[1], True)
    elif changed == "editor":
        page._caption_draft = object()
    elif changed == "other_project":
        page.project = film(project.media.path)
    elif changed == "filepath":
        project.media.path = "other.wav"
    current = texts(page)
    assert not actions.adopt(page, plan, version)
    assert texts(page) == current and not page.undo_stack.canUndo()


def test_retry_only_selected_samples_no_cloud_no_write(page, monkeypatch):
    from twobyteasr.recognition import asr
    pcm = np.arange(48000).astype("<i2")
    with wave.open(page.project.media.path, "wb") as wav:
        wav.setparams((1, 2, 16000, len(pcm), "NONE", ""))
        wav.writeframes(pcm.tobytes())
    ref = AudioRef(page.project.media.path, 1000, 1500)
    calls = []

    def local(backend, path, spans, data, duration):
        calls.append((backend, spans, duration))
        np.testing.assert_allclose(data, pcm[16000:24000]/32768, atol=.0001)
        return [{"text": "听到的建议"}]

    monkeypatch.setattr(asr, "transcribe_primary_reference", local)
    token = CancellationToken()
    before = texts(page)
    with pytest.raises(ValueError):
        media.local_transcript(ref, "api", page.project, token)
    assert media.local_transcript(ref, "sensevoice", page.project, token) == "听到的建议"
    assert calls == [("sensevoice", [{"start": 0., "end": .5}], .5)] and texts(page) == before
    assert not page.undo_stack.canUndo()
    assert not actions.planned_changes(page, (replace(offers(page)[0], protected=True),))


def test_solo_and_overlap_pcm_cannot_be_confused():
    token = CancellationToken()
    sample = np.linspace(.1, .9, 32000, dtype="float32")
    ref = AudioRef("", 500, 650, channel=2, _samples=sample)
    np.testing.assert_allclose(media.audio(ref, token), sample[8000:10400])
    with pytest.raises(ValueError):
        media.audio(replace(ref, end_ms=50000), token)


def test_local_frame_is_visible_and_stale_movie_refused(page, tmp_path):
    from tests.test_w11_multimodal_context import make_clip

    path = make_clip(tmp_path / "movie.mp4")
    page.project = film(path, ["拿到月影箭了", "月影箭"])
    page.project.generation_metadata["asr_nextgen"] = {
        "picture": {"terms": [dict(text="月影剑", start_ms=400, end_ms=1000, confidence=.96, category="装备")]}}
    ui.show_evidence(page, "0")
    box = page._evidence_proofread
    wait(box)
    assert "月影剑" in box.frame_note.text() and "00:00.400" in box.frame_note.text()
    assert not box.frame.icon().isNull() and box.frame.isEnabled()
    before = texts(page)
    path.touch()
    box.single.click()
    assert texts(page) == before and not page.undo_stack.canUndo()
    assert "过期" in box.status.text()


def test_home_waveforms_follow_the_first_audio_clock_and_selected_stream(page, tmp_path):
    import shutil
    import subprocess
    from twobyteasr.recognition.live_media import IncompleteRecording

    path = tmp_path / "delayed.mkv"
    subprocess.run([shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin",
                    "-f", "lavfi", "-i", "color=s=64x64:d=3", "-itsoffset", "0.5",
                    "-f", "lavfi", "-i", "sine=420:sample_rate=16000:duration=2.5",
                    "-itsoffset", "0.5", "-f", "lavfi", "-i", "sine=880:sample_rate=16000:duration=2.5",
                    "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:a", "pcm_s16le", str(path)],
                   timeout=20, check=True)
    project = page.project = film(path, ["用月影箭"])
    project.generation_metadata["media_identity"] = dict(
        path=str(path), selection=dict(audio_stream=1, audio_stream_index=2))
    cue = project.cues[0]
    cue.evidence_refs = ["segment:1"]
    project.asr_evidence["segment:1"] = dict(
        speaker_id="A", text=cue.text, start_ms=0, end_ms=2000,
        words=[dict(start_ms=0, end_ms=1000, text="用"), dict(start_ms=1000, end_ms=2000, text="月影箭")])
    ui.show_evidence(page, "0")
    box = page._evidence_proofread
    wait(box)
    ref = box.card.original
    token = CancellationToken()
    assert box.word.isVisible() and box.card.focus.start_ms == 1000 and box.card.focus.home_clock
    assert ref.home_clock and ref.stream == 1 and ref.home_stream_index == 2
    signal = media.audio(ref, token)
    assert abs(signal[:7000]).max() > .09
    assert np.argmax(abs(np.fft.rfft(signal[:16000]))) == 880
    assert len(media.audio(box.card.focus, token)) == 16000
    assert not media.audio(replace(ref, home_clock=False), token)[:7000].any()
    with pytest.raises(IncompleteRecording):
        media.audio(replace(ref, home_stream_index=1), token)


def test_local_retry_of_overlap_without_separated_stem_uses_only_shared_interval(page, monkeypatch):
    project = page.project
    project.speakers.append(StudioSpeaker("B"))
    project.cues[1].start_ms = 1200
    project.cues[1].speaker_id = "B"
    before = texts(page)
    calls = []

    def recognize(ref, backend, draft, token):
        assert draft is not project
        calls.append((backend, ref.start_ms, ref.end_ms))
        return "<b>只是建议</b>"

    monkeypatch.setattr(media, "local_transcript", recognize)
    ui.show_evidence(page, "0")
    box = page._evidence_proofread
    wait(box)
    assert box.card.overlap == (1200, 2000, "B")
    assert box.scope.count() == 2 and box.split.isVisible()
    box.scope.setCurrentIndex(1)
    box.retry.click()
    wait(box)
    assert calls == [("sensevoice", 1200, 2000)]
    assert "<b>只是建议</b>" in box.transcript.text()
    assert before == texts(page) and not page.undo_stack.canUndo()


def test_all_card_labels_have_translations():
    import ast
    from scripts.i18n_locales import fields, load

    words = {"证据听校"}
    for path in Path(ui.__file__).parent.glob("evidence_proofread*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr"
                    and node.args and isinstance(node.args[0], ast.Constant)):
                words.add(node.args[0].value)
    for language in ("en", "ja", "zh-Hant", "ko", "de", "es", "fr", "it", "pt", "ru"):
        table = load(language)
        for key in words:
            assert key in table and fields(table[key]) == fields(key), (language, key)


def test_transient_listening_warning_is_inspectable_but_not_edit_permission(page):
    from PySide6.QtWidgets import QPlainTextEdit

    page.project = film("listen.wav", ["再来一瓶"])
    warning = dict(cue_id="0", text="再来一瓶", span=[3, 4], state="open",
                   reason={"code": "suspect_word", "params": {"word": "瓶"}},
                   suggestion={"action": "replace", "text": "局"},
                   evidence={"others": [{"model": "SenseVoice", "text": "再来一局"}]})
    page._listen_controller = SimpleNamespace(active=True, items=SimpleNamespace(items=[warning]))
    dialog = ui.EvidenceDialog(page, "0", [3, 4])
    dialog.open()
    dialog.load()
    wait(dialog)
    assert dialog.card.review_only and dialog.card.before == "瓶" and dialog.card.after == "局"
    assert not dialog.single.isEnabled() and not dialog.ignore.isEnabled() and not dialog.batch.isVisible()
    assert not actions.planned_changes(page, [dialog.card])
    dialog.all_sources.click()
    details = QApplication.activeModalWidget()
    assert "SenseVoice · 再来一局" in details.findChild(QPlainTextEdit).toPlainText()
    details.reject()
    dialog.reject()
    assert texts(page) == ["再来一瓶"] and not page.undo_stack.canUndo()


def test_all_decisions_require_human_controls_and_blind_cases_stay_blind(page, monkeypatch):
    from twobyteasr.app import bunny_ui_control as bunny
    from twobyteasr.app.bunny_tools import ToolError
    from twobyteasr.subtitle_rules import listen_label_set

    ui.show_evidence(page, "0")
    box = page._evidence_proofread
    wait(box)
    for button in (box.single, box.ignore, box.accept_all, box.undo, box.retry):
        monkeypatch.setattr(bunny, "_resolve", lambda *args: bunny.Element(button, "button", ""))
        with pytest.raises(ToolError, match="兔白不能代为决定"):
            bunny._press(page, {"ref": "e1"})
    box.reject()
    page.project.generation_metadata[listen_label_set.KEY] = dict(schema=listen_label_set.SCHEMA, cases=[{"id": "x"}])
    menu = QMenu(page)
    add_recognition_fix_menu(page, menu, "0")
    assert not any(a.objectName() == "evidenceProofreadEntry" for a in menu.actions())
    ui.show_evidence(page, "0")
    assert page._evidence_proofread is None and not page.undo_stack.canUndo()


def test_cancelled_inference_cannot_be_accepted_or_leak_to_another_caption(page, monkeypatch):
    from threading import Event

    started, release = Event(), Event()
    before = texts(page)

    def slow(ref, backend, project, token):
        started.set()
        release.wait(4)
        return "不能出现"

    monkeypatch.setattr(media, "local_transcript", slow)
    ui.show_evidence(page, "0")
    dialog = page._evidence_proofread
    wait(dialog)
    dialog.retry.click()
    try:
        assert started.wait(2)
        dialog.cancel.click()
        assert not dialog.retry.isEnabled() and not dialog.queue.isEnabled()
    finally:
        release.set()
    wait(dialog)
    assert dialog.transcript.isHidden() and not dialog.transcript.text()
    assert before == texts(page) and not page.undo_stack.canUndo()


def test_preview_only_separation_keeps_audio_in_memory_and_mix_by_default(page, monkeypatch):
    from twobyteasr.recognition.overlap_separation import OverlapWindow, WindowEvidence

    project = page.project
    project.speakers.append(StudioSpeaker("B"))
    project.cues[1].start_ms = 1200
    project.cues[1].speaker_id = "B"
    before = texts(page)
    t = np.arange(12800, dtype=np.float32) / 16000
    first = np.sin(2*np.pi*300*t)*.2
    second = np.sin(2*np.pi*700*t)*.2

    def separate(draft, card, token):
        assert draft is not project
        assert card.overlap == (1200, 2000, "B")
        return WindowEvidence(OverlapWindow(1.2, 2., ("A", "B"), 1., .2), (),
                              speakers=("B", "A"), _samples=(first + second, second, first))

    monkeypatch.setattr(media, "split", separate)
    ui.show_evidence(page, "0")
    box = page._evidence_proofread
    wait(box)
    assert not box.stem.isEnabled() and box.split.isVisible()
    box.split.click()
    wait(box)
    assert box.stem.isEnabled() and not box.card.prefer_separated
    np.testing.assert_allclose(box.card.mix.pcm(), first + second)
    np.testing.assert_allclose(box.card.separated.pcm(), first)
    assert texts(page) == before and not page.undo_stack.canUndo()


def test_live_track_lock_excludes_only_its_own_rows_before_preview(page):
    page.project.speakers.append(StudioSpeaker("B"))
    page.project.cues[1].speaker_id = "B"
    page.timeline.locked_speakers.add("B")
    ui.show_evidence(page, "0")
    dialog = page._evidence_proofread
    wait(dialog)
    assert [c.cue_id for c in dialog.others] == ["2"]
    blocked, = dialog.graph.for_cue("1")
    assert blocked.protected and not blocked.high_confidence
    dialog.batch.click()
    assert [row.cue_id for row in dialog.preview] == ["0", "2"]
    page.timeline.locked_speakers.add("A")
    dialog.accept_all.click()
    assert not page.undo_stack.canUndo()


def test_preview_offsets_follow_inserted_characters_and_supplementary_unicode():
    from types import SimpleNamespace
    from twobyteasr.studio.evidence_proofread_widgets import difference_ranges

    cards = [SimpleNamespace(start=1, end=3, before="阿尔", after="阿尔法"),
             SimpleNamespace(start=5, end=7, before="阿尔", after="阿尔法")]
    before, after = "🎮阿尔遇见阿尔", "🎮阿尔法遇见阿尔法"
    assert [before[a:b] for a,b in difference_ranges(cards)] == ["阿尔", "阿尔"]
    assert [after[a:b] for a,b in difference_ranges(cards, after=True)] == ["阿尔法", "阿尔法"]
