"""What a person typed or locked outlives a proofreading result, up to the file that is opened again.

The proofreading service answers without the punctuation, extra spaces and line
breaks of a caption. That difference was offered as if the service had made it:
a retry that changed nothing suggested to delete the comma a person had just
typed, and adopting a one-character correction deleted it as well.
"""
import copy
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QWidget

import subtitle_core
from tests import proofreading_service
from tests.proofreading_service import edit, reply
from twobyteasr.app import completion_ai_repair as repair
from twobyteasr.app import completion_retry, stage_retry, stage_retry_ui
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.recognition import speech_coverage
from twobyteasr.recognition.processing_recovery import KEY, failure_summary, recover_units
from twobyteasr.recognition.service import CancellationToken, RunOptions
from twobyteasr.studio.studio_find_replace import GlossaryReviewDialog

APP = QApplication.instance() or QApplication([])
HEARD = "他昨天自己唱了首歌"
TYPED = ["他昨天，自己唱了首歌！", "他昨天  自己唱了首歌", "他昨天\n自己唱了首歌", "「他昨天」自己唱了首歌…", "他昨天・自己唱了首歌（笑）", HEARD]


@pytest.fixture(scope="module")
def service():
    with proofreading_service.running() as running:
        yield running


def project(text, language="zh-CN"):
    """Caption ``c1`` was not proofread in the first run; its text is now what a person typed."""
    evidence = {f"segment:{key}": dict(text=heard, start_ms=start, end_ms=start + 1800, speaker_id="S00",
                                       firered_text=heard, qwen_asr_text=heard, caption_arbitration={
                                           "processing_identity": {"polish_record_id": key},
                                           "terminology_polish": {"response_state": state, "input_text": heard}})
                for key, heard, start, state in ((1, HEARD, 0, "fallback"), (2, "谢谢大家", 2000, "validated"))}
    return SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=4000), cues=[
        StudioCue("c1", 0, 1800, text, evidence_refs=["segment:1"], original_text=HEARD),
        StudioCue("c2", 2000, 3800, "谢谢，大家！", evidence_refs=["segment:2"], original_text="谢谢大家")],
        asr_evidence=evidence, generation_metadata={"job_id": "job", "language": {"code": language},
            "polishing_summary": {"fallback_ids": [1], "fallback_cues": 1}})


def options(service):
    return RunOptions(settings_snapshot_json=json.dumps(service.settings(), ensure_ascii=False))


def content(value):
    return [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in value.cues]


def retry_and_adopt(monkeypatch, service, path, *, during=None, options=options, report=None):
    """The real retry window: wait for its worker, take every suggestion it offers, close it."""
    monkeypatch.setattr(subtitle_core, "glossary_catalog", lambda: [])
    page = QWidget()
    opened = load_project(path)
    page.session = SimpleNamespace(project=opened, undo_stack=QUndoStack(page))
    page.project_path = path
    page.selected_cue_ids = lambda: ["c1"]
    page.select_cue = page._show_studio_hint = lambda *_: None
    page._changed = lambda: None
    offered = []

    def drive(dialog):
        loop = QEventLoop()
        if during:
            during(opened)

        def step():
            worker = dialog._glossary_review_worker
            if worker is not None and worker.isRunning():
                return
            timer.stop()
            APP.sendPostedEvents()          # the results the worker sent just before it ended
            offered.extend((hit.original, hit.replacement) for hit in dialog._preview_hits)
            if dialog.all_button.isEnabled():
                dialog.select_all_button.click()
                dialog.all_button.click()
            loop.quit()
        timer = QTimer(dialog)
        timer.timeout.connect(step)
        timer.start(20)
        QTimer.singleShot(30_000, loop.quit)
        loop.exec()
        assert not timer.isActive(), "the retry did not end"
        return 0
    monkeypatch.setattr(GlossaryReviewDialog, "exec", drive)
    stage_retry_ui.open_failed_stage_review(page, report or {}, options(service) if callable(options) else options)
    return page, offered


@pytest.mark.parametrize("typed", TYPED)
def test_a_retry_that_changes_nothing_offers_nothing(monkeypatch, tmp_path, service, typed):
    service.answer(reply((1,), []))
    path = save_project(project(typed), tmp_path / "typed.2byteproj")
    page, offered = retry_and_adopt(monkeypatch, service, path)
    assert offered == [] and len(service.requests) == 1
    assert page.session.project.cues[0].text == typed
    again = load_project(path)
    assert content(again) == content(page.session.project)
    assert failure_summary(again, {})["failed_tasks"] == 0 == failure_summary(again, {})["pending_proposals"]
    page.deleteLater()


@pytest.mark.parametrize("typed", TYPED)
def test_an_adopted_correction_keeps_everything_else_through_undo_save_and_reopen(monkeypatch, tmp_path, service, typed):
    service.answer(reply((1,), [(1, [edit("他", "她", typed)])]))
    path = save_project(project(typed), tmp_path / "typed.2byteproj")
    page, offered = retry_and_adopt(monkeypatch, service, path)
    wanted = typed.replace("他", "她")
    assert offered == [(typed, wanted)]
    assert [cue.text for cue in page.session.project.cues] == [wanted, "谢谢，大家！"]
    page.session.undo_stack.undo()
    assert [cue.text for cue in page.session.project.cues] == [typed, "谢谢，大家！"]
    page.session.undo_stack.redo()
    save_project(page.session.project, path)
    again = load_project(path)
    assert content(again) == content(page.session.project) == [("c1", 0, 1800, wanted), ("c2", 2000, 3800, "谢谢，大家！")]
    assert failure_summary(again, {})["pending_proposals"] == 0, "an adopted suggestion is not offered again"
    page.deleteLater()


def test_a_reply_that_comes_after_the_person_typed_again_changes_nothing(monkeypatch, tmp_path, service):
    service.answer(reply((1,), [(1, [edit("他", "她", HEARD)])]))
    path = save_project(project(HEARD), tmp_path / "late.2byteproj")
    page, offered = retry_and_adopt(monkeypatch, service, path, during=lambda opened: setattr(opened.cues[0], "text", "是我自己唱的"))
    assert offered == [] and page.session.project.cues[0].text == "是我自己唱的"
    page.deleteLater()


def test_the_other_retry_window_makes_the_same_difference(service):
    for typed in TYPED:
        service.answer(reply((1,), []))
        result = completion_retry.completion_retry_preview(project(typed), {}, options(service), stage="polish")
        assert result.hits == () and result.receipt["pending_projection"] == [], typed


def test_marks_the_recognizer_wrote_are_kept_by_that_window_too(service):
    """They were deleted only in a run whose language was chosen by hand, not in one that found it out itself."""
    chosen = replace(options(service), recognition_language="zh")
    for heard in TYPED:
        made = project(heard)
        made.asr_evidence["segment:1"].update(text=heard, original_text=heard)
        for edits, wanted in (([], []), ([(1, [edit("他", "她", heard)])], [heard.replace("他", "她")])):
            service.answer(reply((1,), edits))
            result = completion_retry.completion_retry_preview(made, {}, chosen, stage="polish")
            assert [hit.replacement for hit in result.hits] == wanted and result.receipt["pending_projection"] == [], heard


def test_a_suggestion_saved_by_an_older_version_no_longer_deletes_what_was_typed(tmp_path):
    """1.3.3 saved the deletion with the project; opening that project must not offer it."""
    made = project(TYPED[0])
    unit = next(row for row in recover_units(made, {}) if row["stage"] == "polish")
    row = dict(cue_id="c1", target="original", start=0, end=len(TYPED[0]), original=TYPED[0])
    for replacement, wanted in (("他昨天自己唱了首歌！", None), ("她昨天自己唱了首歌！", "她昨天，自己唱了首歌！")):
        stored = {**copy.deepcopy(unit), "status": "proposals_pending", "proposals": [{**row, "replacement": replacement}]}
        made.generation_metadata[KEY] = {"version": 1, "units": {unit["key"]: stored}}
        again = load_project(save_project(made, tmp_path / "old.2byteproj"))
        now = next(item for item in recover_units(again, {}) if item["key"] == unit["key"])
        assert [item["replacement"] for item in now["proposals"]] == ([wanted] if wanted else [])
        assert now["status"] == ("proposals_pending" if wanted else "completed_no_change")
        assert again.cues[0].text == TYPED[0]


def test_a_correction_that_cannot_be_placed_waits_for_the_person(monkeypatch, service):
    monkeypatch.setattr("twobyteasr.glossary.studio_glossary_review.transplant_model_edits", lambda *a, **k: None)
    service.answer(reply((1,), [(1, [edit("他", "她", TYPED[0])])]))
    unit = stage_retry.execute_failed_units(project(TYPED[0]), {}, options(service), cancel_token=CancellationToken())[0]
    assert not unit["proposals"] and unit["pending_projection"]


# --- 兔白处理 on the completion page ---

READING = "他昨天自己唱了手歌"


@pytest.fixture
def helper(tmp_path, monkeypatch):
    """(run, project path): a repair of caption c1, which two recognizers wrote differently."""
    from twobyteasr.subtitle_rules import studio_qc
    monkeypatch.setattr(repair, "text_ai_ready", lambda settings, stage="polish": True)
    monkeypatch.setattr(repair, "speech_backend", lambda settings: ("local", "synthetic"))
    monkeypatch.setattr(repair, "backup_root", lambda: tmp_path / "backups")
    monkeypatch.setattr(studio_qc, "review_candidates", lambda value, cue: tuple(
        studio_qc.QCCandidate(text, (name,)) for name, text in (("current", cue.text), ("firered", READING), ("moss", HEARD)))
        if cue.id == "c1" else ())
    report = dict(job_id="job", status="success", review_items=[
        dict(category="多模型争议", severity="review", cue_id="c1", text=HEARD, timestamp=0.0)])

    def run(answer, *, typed=HEARD, kinds=("text",), prepare=None):
        made = project(typed)
        made.generation_metadata.pop("polishing_summary")
        made.asr_evidence["segment:1"]["caption_arbitration"]["terminology_polish"]["response_state"] = "validated"
        if prepare:
            prepare(made)
        path = save_project(made, tmp_path / "repair.2byteproj")
        plan = repair.plan_repair(load_project(path), report, path, settings={"models": {}})
        return plan, repair.run_repair(plan, set(kinds), ask=lambda *a, **k: answer), path
    return run


def answers(*rows):
    return json.dumps(dict(results=list(rows)), ensure_ascii=False)


def test_a_chosen_reading_keeps_the_marks_a_person_typed(helper):
    plan, result, path = helper(answers(dict(id="i0", choice=0)), typed="他昨天，自己唱了首歌！")
    assert result.project.cues[0].text == "他昨天，自己唱了手歌！"
    repair.commit_repair(plan, result, approved_text_ids=repair.text_change_ids(result))
    assert load_project(path).cues[0].text == "他昨天，自己唱了手歌！"


@pytest.mark.parametrize("answer", [
    answers(dict(id="i0", choice=-1), dict(id="i0", choice=0)), answers(dict(id="i0", choice=0), dict(id="i0", choice=-1)),
    '{"results": [{"id": "i0", "choice": -1, "choice": 0}]}', '{"results": [{"id": "i0", "choice": 0}], "results": []}',
    answers(dict(id="i0", choice=False)), answers(dict(id="i0", choice=True)), answers(dict(id="i0", choice=0.9)),
    answers(dict(id="i0", choice=-0.5)), answers(dict(id="i0", choice=None)), answers(dict(id="i0", choice=[0])),
])
def test_an_answer_that_chooses_nothing_clear_is_left_to_the_person(helper, answer):
    _, result, _ = helper(answer)
    assert result.project.cues[0].text == HEARD and result.categories["text"].left == 1 and not result.changes


@pytest.mark.parametrize("answer", [answers(dict(id="i0", choice=0)), answers(dict(id="i0", choice="0")), answers(dict(id="i0", choice=0.0)),
                                    answers(dict(id="i0", choice=0, reason="甲"), dict(id="i0", choice=0, reason="乙"))])
def test_a_clear_answer_is_still_used(helper, answer):
    assert helper(answer)[1].project.cues[0].text == READING


def lock_caption(value):
    value.studio_state["locked_cue_ids"] = ["c1"]


def lock_track(value):
    value.studio_state["locked_speakers"] = [value.cues[0].speaker_id]


@pytest.mark.parametrize("lock", [lock_caption, lock_track])
def test_a_locked_caption_is_not_changed_by_the_helper(helper, lock):
    _, result, _ = helper(answers(dict(id="i0", choice=0)), prepare=lock)
    assert content(result.project)[0] == ("c1", 0, 1800, HEARD)
    assert not result.changes and result.categories["text"].reasons == [(1, "字幕已锁定，请先解锁")]


@pytest.mark.parametrize("lock", [None, lock_caption, lock_track])
def test_the_times_of_a_locked_caption_are_not_stretched(helper, lock):
    """Times are written without asking first, so a lock was the only thing that could have stopped it."""
    def short(value):
        value.cues[0].end_ms = 200
        if lock:
            lock(value)
    _, result, _ = helper("{}", kinds=("short", "fast"), prepare=short)
    end = result.project.cues[0].end_ms
    assert end == 200 if lock else end > 200


@pytest.mark.parametrize("missing", [False, True])
def test_a_caption_without_a_measured_time_still_waits_for_someone_to_listen(tmp_path, monkeypatch, missing):
    """The text AI hears nothing: "keep it as it is" says nothing about when the words were said."""
    monkeypatch.setattr(repair, "text_ai_ready", lambda settings, stage="polish": True)
    monkeypatch.setattr(repair, "speech_backend", lambda settings: ("local", "synthetic"))
    monkeypatch.setattr(repair, "backup_root", lambda: tmp_path / "backups")
    report = dict(job_id="job", status="success", review_items=[
        dict(category="边界待看", severity="review", cue_id="c1", text=HEARD, timestamp=0.0, **(dict(time_missing=True) if missing else {}))])

    def keep(cues, value, cancelled):
        ranges = [SimpleNamespace(cue=cue, originals=[cue]) for cue in cues]
        return SimpleNamespace(requests=[1], ranges=ranges, actions=[SimpleNamespace(cue_id=cue.id, action="keep") for cue in cues])
    path = save_project(project(HEARD), tmp_path / "repair.2byteproj")
    plan = repair.plan_repair(load_project(path), report, path, settings={"models": {}})
    result = repair.run_repair(plan, {"boundary"}, refine=keep).categories["boundary"]
    assert (result.fixed, result.left) == ((0, 1) if missing else (1, 0))


@pytest.mark.parametrize("locked", [False, True])
def test_a_locked_track_takes_no_new_caption_from_the_helper(tmp_path, monkeypatch, locked):
    """On the timeline a locked track takes no caption in either."""
    monkeypatch.setattr(repair, "text_ai_ready", lambda settings, stage="polish": True)
    monkeypatch.setattr(repair, "speech_backend", lambda settings: ("local", "synthetic"))
    monkeypatch.setattr(repair, "backup_root", lambda: tmp_path / "backups")
    monkeypatch.setattr(repair, "_clip", lambda runner, value, start, end, clip: None)
    made = project(HEARD)
    made.media.duration_ms = 9000
    made.generation_metadata[speech_coverage.KEY] = speech_coverage.make_state([dict(start=5, end=7)], [], duration=9)
    if locked:
        lock_track(made)
    path = save_project(made, tmp_path / "repair.2byteproj")
    plan = repair.plan_repair(load_project(path), dict(job_id="job", status="success"), path, settings={"models": {}})
    result = repair.run_repair(plan, {"speech"}, transcribe=lambda *a: [dict(text="一起出发吧")],
                               ask=lambda *a, **k: answers(dict(id="s0", verdict="speech", text="一起出发吧")))
    added = [cue.text for cue in result.project.cues if cue.id not in ("c1", "c2")]
    speech = result.categories["speech"]
    assert (added, speech.fixed, speech.left) == (([], 0, 1) if locked else (["一起出发吧"], 1, 0))


def test_a_waiting_suggestion_for_a_locked_caption_keeps_waiting(helper):
    def waiting(value):
        value.generation_metadata["polishing_summary"] = {"fallback_ids": [1], "fallback_cues": 1}
        unit = next(row for row in recover_units(value, dict(job_id="job")) if row["stage"] == "polish")
        unit.update(status="proposals_pending", proposals=[dict(cue_id="c1", target="original", start=0, end=len(HEARD),
                                                                original=HEARD, replacement=HEARD.replace("他", "她"))])
        value.generation_metadata[KEY] = {"version": 1, "units": {unit["key"]: unit}}
        lock_caption(value)
    _, result, _ = helper("{}", kinds=("stage",), prepare=waiting)
    assert result.project.cues[0].text == HEARD and not result.changes
    assert failure_summary(result.project, dict(job_id="job"))["pending_proposals"] == 1
