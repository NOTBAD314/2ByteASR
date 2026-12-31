"""2026-12-26 Adopting a candidate, restoring a manuscript, regrouping speakers and recognizing the whole video again refuse locked captions."""
from __future__ import annotations

import json
import os
import wave
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from twobyteasr.app import bunny_tools
from twobyteasr.app.bunny_tools import ToolError
from twobyteasr.exports.export_issues_ui import ExportIssuesDialog
from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.local_mcp.production_recognition import RecognitionOperations
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
from tests.test_recognition_result_identity import (  # noqa: F401
    RuntimeContext, create, create_studio_outputs, cues, media, media_identity_for_task, owned_library,
)
from tests.test_speaker_board import _project as board_project
from tests.test_speaker_manager_cards import _page as board_page
from tests.test_workbench_edits_keep_locked_captions import _rows, studio  # noqa: F401

APP = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- the review desk: adopting a recognizer's text
@pytest.mark.parametrize("state", [{"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}])
def test_adopting_a_candidate_leaves_a_locked_caption_alone_and_says_why(studio, state):
    page = studio(**state)
    before, steps = _rows(page), page.undo_stack.count()
    assert page._adopt_model_text("乙的另一种听法", "复核") is False
    assert _rows(page) == before and page.undo_stack.count() == steps
    assert "已锁定，请先解锁" in page.save_state.text()


def test_adopting_a_candidate_still_works_beside_a_locked_track(studio):
    page = studio(locked_speakers=["S01"])
    assert page._adopt_model_text("乙的另一种听法", "复核") is True
    assert _rows(page)["b"][3] == "乙的另一种听法"


def test_confirming_the_text_a_locked_caption_already_has_is_not_an_edit(studio):
    page = studio(locked_speakers=["S02"])
    before, said = _rows(page), page.save_state.text()
    page._adopt_model_text("乙一乙二", "复核")
    assert _rows(page) == before and "已锁定" not in page.save_state.text().replace(said, "")


# ---------------------------------------------------------------- the check before export: restoring the manuscript
def _emptied(page):
    cue = next(cue for cue in page.project.cues if cue.id == "b")
    cue.original_text, cue.text = "原来的稿子", ""
    dialog = ExportIssuesDialog(page)
    dialog.table.selectRow(next(row for row, issue in enumerate(dialog.issues) if issue.cue_id == "b"))
    return dialog


@pytest.mark.parametrize("state", [{"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}])
def test_restoring_the_manuscript_leaves_a_locked_caption_alone_and_says_why(studio, state):
    page = studio(**state)
    dialog = _emptied(page)
    before, steps = _rows(page), page.undo_stack.count()
    dialog.restore.click()
    assert _rows(page) == before and page.undo_stack.count() == steps
    assert "已锁定，请先解锁" in dialog.status.text()
    dialog.confirm.click()  # leaving it empty on purpose changes no caption
    assert _rows(page) == before and page.undo_stack.count() == steps + 1
    dialog.close()


def test_restoring_the_manuscript_still_works_beside_a_locked_track(studio):
    page = studio(locked_speakers=["S01"])
    dialog = _emptied(page)
    dialog.restore.click()
    assert _rows(page)["b"][3] == "原来的稿子"
    dialog.close()


# ---------------------------------------------------------------- 说话人管理
def _captions(project):
    return [(cue.id, cue.start_ms, cue.end_ms, cue.speaker_id, cue.text) for cue in project.cues]


@pytest.fixture
def manager():
    dialogs = []

    def make(project=None, **state):
        project = project or board_project()
        project.studio_state.update(state)
        dialog = SpeakerManagerDialog(board_page(project))
        dialog.show()
        APP.processEvents()
        dialogs.append(dialog)
        return dialog

    yield make
    for dialog in dialogs:
        dialog.close()
        dialog.page.deleteLater()
    APP.processEvents()


def _own(project):
    """The ID of one caption of the third speaker."""
    return next(cue.id for cue in project.cues if cue.speaker_id == "API_S03")


def _tile_drop(dialog):
    dialog._drop(["API_S03", "API_S04"], "secondary", "API_S02")
    APP.processEvents()
    APP.processEvents()


def _group_merge(dialog):
    dialog._merge_many(dialog._box_keys("secondary"), "API_S01", "观众")


def _with_an_ignored_speaker(dialog):
    dialog._merge_many(["API_S03", "API_S06"], "API_S02")


def _role_merge(dialog):
    dialog._set_role("API_S03", "merge:API_S02")


def _role_ignore(dialog):
    dialog._set_role("API_S03", "ignore")


def _box_ignore(dialog):
    dialog._apply_move(["API_S03", "API_S04"], "ignore")


def _role_game(dialog):
    dialog._set_role("API_S03", "game")


def _one_track(dialog):
    dialog._batch("single", all_rows=True)


def _drop_identity(dialog):
    dialog._batch("identity_delete", ids={"API_S03"})


def _one_person(dialog):
    dialog._confirm_single_identity()


def _by_count(dialog):
    dialog.utterance_threshold.setValue(3)
    dialog._apply_count_policy()


MOVES = [_tile_drop, _group_merge, _role_merge, _role_ignore, _box_ignore, _role_game, _one_track, _drop_identity,
         _one_person, _by_count]


@pytest.mark.parametrize("lock", ["track", "caption"])
@pytest.mark.parametrize("move", MOVES)
def test_regrouping_speakers_refuses_to_move_a_locked_caption(manager, move, lock):
    project = board_project()
    state = {"locked_speakers": ["API_S03"]} if lock == "track" else {"locked_cue_ids": [_own(project)]}
    dialog = manager(project, **state)
    before, steps, speakers = _captions(project), dialog.page.undo_stack.count(), [s.id for s in project.speakers]
    move(dialog)
    assert _captions(project) == before and [s.id for s in project.speakers] == speakers
    assert dialog.page.undo_stack.count() == steps
    assert "已锁定，请先解锁" in dialog.status.text()
    if lock == "track":
        assert dialog._display_name("API_S03") in dialog.status.text()  # which track to open


@pytest.mark.parametrize("move", MOVES)
def test_regrouping_speakers_is_unchanged_without_a_lock(manager, move):
    dialog = manager()
    before = _captions(dialog.page.project)
    move(dialog)
    assert _captions(dialog.page.project) != before and dialog.page.undo_stack.count() == 1
    dialog.page.undo_stack.undo()
    assert _captions(dialog.page.project) == before


@pytest.mark.parametrize("move", [_tile_drop, _role_merge, _role_ignore, _box_ignore, _role_game, _drop_identity, _by_count])
def test_regrouping_other_speakers_still_works_beside_a_locked_track(manager, move):
    dialog = manager(locked_speakers=["API_S01"])
    before = _captions(dialog.page.project)
    move(dialog)
    after = _captions(dialog.page.project)
    assert after != before
    assert [row for row in after if row[3] == "API_S01"] == [row for row in before if row[3] == "API_S01"]


@pytest.mark.parametrize("move", [_tile_drop, _role_merge])
def test_merging_into_a_locked_track_is_refused(manager, move):
    dialog = manager(locked_speakers=["API_S02"])
    before = _captions(dialog.page.project)
    move(dialog)
    assert _captions(dialog.page.project) == before and dialog.page.undo_stack.count() == 0
    assert dialog._display_name("API_S02") in dialog.status.text() and "已锁定" in dialog.status.text()


def test_a_merge_that_also_brings_back_an_ignored_speaker_is_refused_as_a_whole(manager):
    dialog = manager()
    dialog._set_role("API_S06", "ignore")
    dialog.page.project.studio_state["locked_speakers"] = ["API_S03"]
    before, steps = _captions(dialog.page.project), dialog.page.undo_stack.count()
    _with_an_ignored_speaker(dialog)
    assert _captions(dialog.page.project) == before and dialog.page.undo_stack.count() == steps
    assert "已锁定" in dialog.status.text()


def test_a_merge_of_a_speaker_without_recognition_record_is_refused_with_the_rest(manager):
    project = board_project()
    project.speakers.append(StudioSpeaker("HAND", "手加的"))
    project.cues.append(StudioCue("hand", 19_000, 19_800, "手加的一句", speaker_id="HAND"))
    dialog = manager(project)
    dialog._set_role("API_S06", "ignore")
    project.studio_state["locked_speakers"] = ["HAND"]
    before, steps = _captions(project), dialog.page.undo_stack.count()
    dialog._merge_many(["HAND", "API_S06"], "API_S02")
    assert _captions(project) == before and dialog.page.undo_stack.count() == steps
    assert "手加的" in dialog.status.text() and "已锁定" in dialog.status.text()


@pytest.mark.parametrize("merge,undo_the_merge", [
    (_role_merge, lambda dialog: dialog._set_role("API_S03", "unconfirmed")),
    (_tile_drop, lambda dialog: dialog._batch("restore", ids={"API_S02"})),
])
def test_splitting_a_merged_speaker_again_leaves_a_locked_track_whole(manager, merge, undo_the_merge):
    dialog = manager()
    merge(dialog)
    dialog.page.project.studio_state["locked_speakers"] = ["API_S02"]
    before, steps = _captions(dialog.page.project), dialog.page.undo_stack.count()
    undo_the_merge(dialog)
    assert _captions(dialog.page.project) == before and dialog.page.undo_stack.count() == steps
    assert "已锁定" in dialog.status.text()
    dialog.page.project.studio_state["locked_speakers"] = []
    undo_the_merge(dialog)
    assert _captions(dialog.page.project) != before


def test_board_changes_that_move_no_caption_stay_allowed_on_a_locked_track(manager):
    dialog = manager(locked_speakers=["API_S03"])
    before = _captions(dialog.page.project)
    dialog._apply_move(["API_S03"], "game")
    assert "API_S03" in dialog._box_keys("game") and _captions(dialog.page.project) == before
    dialog._apply_move(["API_S03"], "main")  # out of the game box again
    assert "API_S03" not in dialog._box_keys("game") and _captions(dialog.page.project) == before


@pytest.mark.parametrize("locked", [True, False])
def test_voiceprint_candidates_with_a_locked_caption_are_not_merged(manager, monkeypatch, locked):
    from twobyteasr.recognition import scoped_voiceprint
    project = board_project()
    for speaker in project.speakers:
        speaker.name = ""  # nobody has named them, so they are still offered
    dialog = manager(project, **({"locked_speakers": ["API_S03"]} if locked else {}))

    def reviewed(project, _report):
        result = SubtitleProject.from_dict(project.to_dict())
        for cue in result.cues:
            cue.speaker_id = "API_S02" if cue.speaker_id == "API_S03" else cue.speaker_id
        result.speakers = [speaker for speaker in result.speakers if speaker.id != "API_S03"]
        return result

    monkeypatch.setattr(scoped_voiceprint, "apply_reviewed", reviewed)
    dialog._voiceprint_report = report = {"groups": [["API_S02", "API_S03"]]}
    before = _captions(dialog.page.project)
    dialog._voiceprint_merge([["API_S02", "API_S03"]])
    assert (_captions(dialog.page.project) == before) is locked
    assert dialog.page.undo_stack.count() == (0 if locked else 1)
    assert ("已锁定" in dialog.status.text()) is locked
    assert (dialog._voiceprint_report is report) is locked  # still there to be merged after unlocking


@pytest.mark.parametrize("locked", [True, False])
def test_rebuilding_the_tracks_from_the_cache_refuses_locked_captions(tmp_path, locked):
    source, cache = tmp_path / "old.mp4", tmp_path / "moss"
    cache.mkdir()
    rows = [{"speaker": "S01", "start": float(index), "end": index + .8, "text": f"主播第{index}句"} for index in range(12)]
    rows += [{"speaker": "S02", "start": 20.0, "end": 21.0, "text": "旁白一句"}]
    (cache / "moss.json").write_text(json.dumps({"identity": {"path": str(source)}, "data": {"segments": rows}},
                                                ensure_ascii=False), encoding="utf-8")
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=30_000), speakers=[StudioSpeaker("S01", "主播")],
                              cues=[StudioCue("kept", 0, 800, "主播第0句", speaker_id="S01")])
    dialog = SpeakerManagerDialog(board_page(project))
    dialog.show()
    APP.processEvents()
    dialog._load_snapshot(cache)
    dialog.refresh()
    assert dialog._snapshot is not None and not dialog._snapshot_in_project
    dialog._staged_roles = {"S01": "ignore", "S02": "main"}
    if locked:
        project.studio_state["locked_speakers"] = ["S01"]
    before = _captions(project)
    dialog._apply_candidates()
    assert (_captions(project) == before) is locked, dialog.status.text()
    assert dialog.page.undo_stack.count() == (0 if locked else 1)
    assert ("已锁定" in dialog.status.text()) is locked
    dialog.close()


def _reassigned(project):
    changed = {cue.id: cue for cue in project.cues if cue.speaker_id in ("API_S03", "API_S04")}
    project.generation_metadata["speaker_recovery"]["segment_reassignments"] = [
        {"cue_id": key, "old": "API_S01", "new": cue.speaker_id, "text": cue.text} for key, cue in changed.items()]
    return list(changed)


def _speakers_of(project, ids):
    return {cue.id: cue.speaker_id for cue in project.cues if cue.id in ids}


@pytest.mark.parametrize("lock", ["track", "caption"])
def test_undoing_the_voiceprint_corrections_leaves_locked_captions_out(manager, lock):
    project = board_project()
    ids = _reassigned(project)
    held = [cue.id for cue in project.cues if cue.speaker_id == "API_S03"]
    held = held if lock == "track" else held[:1]
    dialog = manager(project, **({"locked_speakers": ["API_S03"]} if lock == "track" else {"locked_cue_ids": held}))
    dialog._restore_segment_speakers()
    after = _speakers_of(project, ids)
    assert {key for key, speaker in after.items() if speaker != "API_S01"} == set(held)
    assert f"跳过锁定的字幕 {len(held)} 条" in dialog.status.text()
    assert dialog.page.undo_stack.count() == 1


@pytest.mark.parametrize("tracks", [["API_S03", "API_S04"], ["API_S01"]])  # theirs, or the one they would go back to
def test_undoing_the_voiceprint_corrections_of_locked_captions_only_says_why(manager, tracks):
    project = board_project()
    ids = _reassigned(project)
    before = _speakers_of(project, ids)
    dialog = manager(project, locked_speakers=tracks)
    dialog._restore_segment_speakers()
    assert _speakers_of(project, ids) == before and dialog.page.undo_stack.count() == 0
    assert "已锁定，请先解锁" in dialog.status.text()


# ---------------------------------------------------------------- the assistant's speaker tool
def _ask(monkeypatch, page, **args):
    monkeypatch.setattr("twobyteasr.app.bunny_chat.current_page", lambda _window: "字幕工作台")
    window = SimpleNamespace(built_page=lambda name: page if name == "studio" else None)
    return bunny_tools._organize_speakers(window, args)[0]


@pytest.mark.parametrize("state", [{"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}, {"locked_speakers": ["S01"]}])
def test_the_assistant_does_not_merge_speakers_with_locked_captions(studio, monkeypatch, state):
    page = studio(**state)
    before, steps = _rows(page), page.undo_stack.count()
    with pytest.raises(ToolError, match="锁定"):
        _ask(monkeypatch, page, operation="merge", speaker_ids=["S02"], target_id="S01")
    assert _rows(page) == before and page.undo_stack.count() == steps


def test_the_assistant_still_merges_and_sorts_speakers(studio, monkeypatch):
    page = studio(locked_speakers=["S02"])
    before = _rows(page)
    _ask(monkeypatch, page, operation="game", speaker_ids=["S02"])  # a board box, no caption moves
    assert _rows(page) == before
    page.project.studio_state["locked_speakers"] = []
    page.timeline.locked_speakers.clear()
    _ask(monkeypatch, page, operation="merge", speaker_ids=["S02"], target_id="S01")
    assert {row[2] for row in _rows(page).values()} == {"S01"}


# ---------------------------------------------------------------- recognizing the whole video again
@pytest.fixture
def sheet(tmp_path, monkeypatch):
    from twobyteasr.app.modal_host_widgets import ModalHost
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    audio = tmp_path / "source.wav"
    with wave.open(str(audio), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        file.writeframes(b"\0\0" * 16000)
    pages = []

    def make(captions=True, **state):
        host = QWidget()
        host.resize(1500, 900)
        host.legacy = SimpleNamespace(RUNTIME_SETTINGS={})
        page = SubtitleStudioPage()
        monkeypatch.setattr(page.video, "load", lambda *_a, **_k: None)
        monkeypatch.setattr(page, "_generate_waveform", lambda *_a, **_k: None)
        project = SubtitleProject(
            StudioMedia(str(audio), duration_ms=1000), speakers=[StudioSpeaker("S01", "一"), StudioSpeaker("S02", "二")],
            cues=[StudioCue("a", 0, 300, "甲", speaker_id="S01"), StudioCue("b", 400, 700, "乙", speaker_id="S02"),
                  StudioCue("c", 700, 900, "丙", speaker_id="S02")] if captions else [], studio_state=state)
        page.open_project(save_project(project, tmp_path / "again.2byteproj"))
        APP.processEvents()
        page._media_ingest_state, page._empty_playback_state = "READY", False
        page.setParent(host)
        host._modal_host = ModalHost(host)
        host.show()
        page.started = []
        page.recognition_requested.connect(lambda action, *_paths: page.started.append(action))
        pages.append((page, host))
        page._open_recognition_sheet()
        QTest.qWait(30)
        return page

    yield make
    for page, host in pages:
        page._recognition_running = False
        if timer := getattr(page, "_recognition_runtime_timer", None):
            timer.stop()
        page.close_page()
        host.close()
        host.deleteLater()
    APP.processEvents()


def _problem(page):
    from PySide6.QtWidgets import QLabel
    label = page._recognition_sheet.findChild(QLabel, "recognitionProblem")
    return "" if label.isHidden() else label.text()


@pytest.mark.parametrize("state,count", [({"locked_speakers": ["S02"]}, 2), ({"locked_cue_ids": ["a"]}, 1)])
def test_recognizing_everything_again_is_refused_while_captions_are_locked(sheet, state, count):
    page = sheet(**state)
    controls = page._recognition_controls
    controls["start"].click()
    assert f"{count} 条" in _problem(page) and "锁定" in _problem(page) and "请先解锁" in _problem(page)
    assert controls["confirm"].isHidden()  # not offered to be confirmed
    controls["confirm_replace"].click()  # locked while the question was open
    assert page.started == [] and not getattr(page, "_recognition_running", False)
    assert [cue.text for cue in page.project.cues] == ["甲", "乙", "丙"]


def test_a_locked_translation_also_refuses_it(sheet):
    page = sheet(locked_speakers=["translation"])
    page.project.generation_metadata["translations"] = {"b": "B"}
    page._recognition_controls["start"].click()
    assert "1 条" in _problem(page) and page.started == []


def test_recognizing_everything_again_starts_once_unlocked(sheet):
    page = sheet(locked_speakers=["S02"])
    controls = page._recognition_controls
    controls["start"].click()
    assert _problem(page)
    page.project.studio_state["locked_speakers"] = []
    page.timeline.locked_speakers.clear()
    controls["start"].click()
    assert not _problem(page) and not controls["confirm"].isHidden()
    controls["confirm_replace"].click()
    assert page.started == ["start_final"]


def test_the_first_recognition_of_a_video_ignores_an_empty_locked_track(sheet):
    page = sheet(captions=False, locked_speakers=["S02"])
    page._recognition_controls["start"].click()
    assert page.started == ["start_final"]


def test_the_quick_local_analysis_replaces_nothing_and_stays_available(sheet):
    page = sheet(locked_speakers=["S02"])
    controls = page._recognition_controls
    for name, value in (("primary", "moss"), ("timeline", "local")):
        combo = controls[name]
        if combo.findData(value) < 0:
            combo.addItem(value, value)
        combo.setCurrentIndex(combo.findData(value))
    controls["local_analysis"].setChecked(True)
    controls["start"].click()
    assert "锁定" not in _problem(page)
    controls["confirm_replace"].click()
    assert page.started == ["start_analysis"]


class _Bridge(RecognitionOperations):
    def __init__(self, page, start):
        self.page, self.jobs, self.recognition_handoffs = page, {}, {}
        self.window = SimpleNamespace(_run_in_progress=False, _handle_studio_recognition_request=start, _cancel_run=lambda: None,
                                      legacy=SimpleNamespace(RUNTIME_SETTINGS={}))
        self.bridge = SimpleNamespace(settings={"enabled": True, "allow_edits": True})

    def require_project(self, _project_id, _revision):
        return self.page, self.page.project

    def snapshot(self, *_args):
        return {}

    def new_job(self, kind, _snapshot):
        self.jobs["j"] = {"job_id": "j", "kind": kind, "status": "running"}
        return self.jobs["j"]

    def fail_job(self, job, error):
        job.update(status="failed", error=error.code)

    def public_job(self, job):
        return job


@pytest.mark.parametrize("locked", [True, False])
def test_an_outside_program_cannot_replace_locked_captions_either(studio, tmp_path, locked):
    page = studio(**({"locked_speakers": ["S02"]} if locked else {}))
    page.project.media.path = str(tmp_path / "video.mp4")
    Path(page.project.media.path).write_bytes(b"x")
    calls = []
    service = _Bridge(page, lambda *args, **_options: calls.append(args[0]))
    if locked:
        with pytest.raises(BridgeError, match="2 条") as refused:
            service.op_start_recognition("p", 1)
        assert refused.value.code == "locked"
        assert calls == [] and service.jobs == {}
    else:
        service.op_start_recognition("p", 1)
        assert calls == ["start_final"]


@pytest.mark.parametrize("program,options,refused", [
    (False, {}, True), (True, {}, True),
    (False, {"recognition_range_ms": [0, 500]}, False),  # a stretch has its own check, on its captions only
])
def test_a_lock_set_while_the_project_was_being_saved_still_stops_the_run(tmp_path, monkeypatch, program, options, refused):
    from twobyteasr.app.ui import MainWindow
    import twobyteasr.recognition.recognition_input as recognition_input
    source, path = tmp_path / "a.mp4", tmp_path / "a.2byteproj"
    source.write_bytes(b"x")
    path.write_text("{}")
    project = SubtitleProject(StudioMedia(str(source), duration_ms=1000), speakers=[StudioSpeaker("S01", "一")],
                              cues=[StudioCue("a", 0, 500, "甲", speaker_id="S01")], studio_state={"locked_speakers": ["S01"]})
    said, started = [], []
    page = SimpleNamespace(project=project, undo_stack=SimpleNamespace(isClean=lambda: True), _canvas_editor=None,
                           timeline=SimpleNamespace(_inline_editor=None, locked_speakers={"S01"}), _recognition_range=None,
                           recognition_request_options=lambda: dict(options), fail_recognition_runtime=said.append)
    shell = SimpleNamespace(studio_page=page, legacy=SimpleNamespace(RUNTIME_SETTINGS={}), _ensure_recognition_page=lambda: None,
                            recognition_mode_combo=SimpleNamespace(findData=lambda _: -1), primary_asr_backend=None,
                            firered_asr_backend=None, qwen_asr_backend=None,
                            speaker_source=SimpleNamespace(currentData=lambda: "native"), _refresh_media_summary=lambda: None,
                            _subtitle_language_options=lambda: {"recognition_language": "zh"}, _run_in_progress=True,
                            _set_backend_combo=lambda *_args: None, _start_run=lambda **_options: started.append(1))
    monkeypatch.setattr(recognition_input, "capture_recognition_snapshot", lambda *_args, **_options: {})
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: None)
    MainWindow._handle_studio_recognition_request(shell, "start_final", str(source), str(path), noninteractive=program,
                                                  _save_ready=True)
    assert started == ([] if refused else [1])
    assert any("锁定" in text for text in said) is refused
    if program:
        assert "锁定" in shell._run_block_reason
    if refused:
        assert shell._studio_recognition_context is None


@pytest.mark.parametrize("locked", [True, False])
def test_captions_locked_during_the_run_stay_and_the_result_is_kept_beside_them(tmp_path, monkeypatch, owned_library, locked):
    import twobyteasr.projects.studio_project as storage
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.recognition.recognition_input import capture_recognition_snapshot
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    monkeypatch.setattr(storage, "studio_settings_path", lambda *_a, **_k: tmp_path / "studio_settings.json")
    source = media(tmp_path)
    path = Path(create(source, "home-job")["project"])
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_a, **_k: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_a, **_k: None)
    page.open_project(path)
    QTest.qWait(200)
    try:
        project = page.project
        before = _captions(project)
        assert before
        snapshot = capture_recognition_snapshot(project, str(path))
        snapshot["merge_in_studio"] = True
        if locked:
            page.timeline.locked_speakers.add(project.cues[0].speaker_id)
            project.studio_state["locked_speakers"] = sorted(page.timeline.locked_speakers)
        target = path.parent / "recognition-results" / "studio-job" / "识别结果.2byteproj"
        identity = media_identity_for_task(source, RuntimeContext())
        identity["fingerprint"] = snapshot["fingerprint"]
        result = create_studio_outputs(source, cues("工作台识别"), txt_path="", target_project_path=str(target),
                                       generation_metadata={"job_id": "studio-job", "media_identity": identity},
                                       recognition_snapshot=snapshot)
        window = SimpleNamespace(studio_page=page, _studio_recognition_context={"snapshot": snapshot})
        window._adopt_studio_recognition_result = lambda *args: MainWindow._adopt_studio_recognition_result(window, *args)
        MainWindow._finish_studio_recognition(window, str(target), result["result_ref_json"])
        QTest.qWait(150)
        if locked:
            assert _captions(project) == before and page.undo_stack.count() == 0
            assert "锁定" in page._recognition_status_sticky
            assert [cue.text for cue in load_project(target).cues] == ["工作台识别"]  # nothing recognized is lost
        else:
            assert [cue.text for cue in project.cues] == ["工作台识别"], page._recognition_status_sticky
    finally:
        page.undo_stack.setClean()
        page.close_page()
        page.hide()
