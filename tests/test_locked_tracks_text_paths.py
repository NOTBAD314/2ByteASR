"""2026-12-26 Term suggestions, proofreading's bulk actions and failed-stage retries leave locked tracks alone.

They read only the captions locked one by one. Every project here has both kinds of lock.
"""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.app import completion_retry, stage_retry
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _issue, _StandalonePage
from twobyteasr.glossary.studio_glossary_service import preview_glossary_correction
from twobyteasr.glossary.terminology import GlossarySnapshot, snapshot_from_pairs
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.recognition.processing_recovery import capture_unit
from twobyteasr.studio import studio_text_tools
from twobyteasr.studio.studio_find_replace import GlossaryReviewDialog
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.subtitle_text_targets import review_project, text_entries
from twobyteasr.subtitle_rules.subtitle_translation import records_of, set_manual

APP = QApplication.instance() or QApplication([])
SPEAKERS = {"free": "S01", "locked_cue": "S01", "track_a": "S02", "track_b": "S02"}
BOTH_LOCKS = {"locked_cue_ids": ["locked_cue"], "locked_speakers": ["S02"]}
NO_TRACK_LOCKED = {"locked_cue_ids": ["locked_cue"], "locked_speakers": []}
CASES = pytest.mark.parametrize("locks, editable", [(BOTH_LOCKS, {"free"}),
                                                    (NO_TRACK_LOCKED, {"free", "track_a", "track_b"})])


def _project(locks, text="迪莫来了", *, language="zh", translation="Dimo 来了", media="video.mp4"):
    project = SubtitleProject(
        media=StudioMedia(media, duration_ms=60_000),
        speakers=[StudioSpeaker("S01", "甲"), StudioSpeaker("S02", "乙")],
        cues=[StudioCue(key, i * 3000, i * 3000 + 1500, text, speaker_id=who, original_text=text)
              for i, (key, who) in enumerate(SPEAKERS.items())],
        studio_state=dict(locks), generation_metadata={"language": {"code": language}})
    project.validate()
    for key in SPEAKERS:
        set_manual(project, key, translation)
    return project


@pytest.fixture(autouse=True)
def one_id_set(monkeypatch):
    """A locked track can hold thousands of ids: no path may turn them into a set for every caption."""
    real = studio_text_tools.cue_locked

    def checked(cue, locked_ids=None):
        assert isinstance(locked_ids, frozenset)
        return real(cue, locked_ids)
    monkeypatch.setattr(studio_text_tools, "cue_locked", checked)


# 应用术语库 -----------------------------------------------------------------

def _preview(project, mode, snapshot=GlossarySnapshot(), **options):
    entries = text_entries(project, mode=mode)
    return preview_glossary_correction(review_project(project, entries), [entry.key for entry in entries],
                                       snapshot, {}, write_diagnostic=False, **options)


def _cues(result):
    return {hit.cue_id for hit in result.hits}


@CASES
def test_local_term_preview(locks, editable):
    result = _preview(_project(locks), "original", snapshot_from_pairs([("迪莫", "迪摩")]), use_ai=False)
    assert _cues(result) == editable
    assert result.receipt["checked_cues"] == len(editable)


@CASES
def test_ai_term_preview_sends_no_locked_caption(monkeypatch, locks, editable):
    import twobyteasr.providers.asr_provider_snapshot as provider
    import twobyteasr.subtitle_rules.polishing as polish
    monkeypatch.setattr(provider, "resolve_provider_snapshot", lambda *_a, **_k: SimpleNamespace(
        public_identity=lambda: {}, timeout_policy=SimpleNamespace(total=120)))
    sent = []

    def answer(rows, *_args, **_kwargs):
        sent.extend(round(row.start * 1000) for row in rows)
        return polish.PolishBatchResult({row.segment_id: "迪摩来了" for row in rows})
    monkeypatch.setattr(polish, "call_correction_api", answer)
    project = _project(locks)
    assert _cues(_preview(project, "original", snapshot_from_pairs([("迪摩", "迪摩")]))) == editable
    assert {cue.id for cue in project.cues if cue.start_ms in sent} == editable


@pytest.fixture
def language_ai(monkeypatch):
    """The AI review of other languages and of translations; collects the captions it was sent."""
    sent = []

    def complete(messages, **_kwargs):
        rows = json.loads(messages[1]["content"])["targets"]
        sent.extend(row["cue_id"] for row in rows)
        return json.dumps({"changes": [dict(target_id=row["target_id"], original=row["target_text"],
            replacement=row["target_text"].replace("Dimo", "Dymo"), reason="名字") for row in rows]})
    monkeypatch.setattr("twobyteasr.providers.ai_providers.provider_for_stage",
                        lambda *_a, **_k: SimpleNamespace(complete=complete))
    monkeypatch.setattr("twobyteasr.providers.subtitle_request_policy.provider_policy", lambda *_a: dict(
        max_output_tokens=100, enable_thinking=False, thinking_protocol=""))
    return sent


@CASES
@pytest.mark.parametrize("mode", ["original", "translation"])
def test_language_review_sends_no_locked_caption_or_its_translation(language_ai, mode, locks, editable):
    project = _project(locks, "Dimo is here", language="en")
    # The review copy calls a translation by its own key, so its owner's lock has to be looked up.
    assert ({entry.key for entry in text_entries(project, mode=mode)} == set(SPEAKERS)) is (mode == "original")
    result = _preview(project, mode)
    assert set(language_ai) == editable and _cues(result) == editable
    assert not result.receipt["request_errors"]


def test_a_locked_translation_lane_stops_only_the_translations_in_it(language_ai):
    project = _project({**NO_TRACK_LOCKED, "locked_speakers": ["translation"]}, "Dimo is here", language="en")
    assert _cues(_preview(project, "translation")) == set() and not language_ai
    assert _cues(_preview(project, "original")) == {"free", "track_a", "track_b"}
    # An imported translation track has a lock of its own.
    project.generation_metadata["subtitle_imports"] = {
        "version": 1, "tracks": {"S02": {"role": "translation", "language": "en"}}, "cues": {}}
    assert _cues(_preview(project, "translation")) == {"track_a", "track_b"}


def test_the_dialog_in_the_studio_offers_no_locked_caption(tmp_path, monkeypatch):
    page = SubtitleStudioPage()
    page.open_project(save_project(_project(BOTH_LOCKS, media=str(tmp_path / "video.mp4")), tmp_path / "studio.2byteproj"))
    APP.processEvents()
    dialog = GlossaryReviewDialog(page, page)
    snapshot = snapshot_from_pairs([("迪莫", "迪摩")])
    monkeypatch.setattr(dialog, "_read_selected_snapshot", lambda: ((), snapshot))
    try:
        dialog._do_preview()
        assert {hit.cue_id for hit in dialog._preview_hits} == {"free"}
    finally:
        dialog.close()
        page.close_page()
        page.deleteLater()
        APP.processEvents()


# 校对页的批量操作 -------------------------------------------------------------

@pytest.fixture
def proofread(tmp_path, monkeypatch):
    pages = []

    def open_(locks):
        project = _project(locks)
        page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
        pages.append(page)
        for name in ("_run", "_persist_soon", "_schedule_local_checks"):
            monkeypatch.setattr(page, name, lambda *_a, **_k: None)
        page._project, page._project_path = project, str(tmp_path / "copy.2byteproj")
        page._standalone = _StandalonePage(project)
        page._bind_stack(page._standalone.session.undo_stack)
        page._snapshot = GlossarySnapshot()
        page._build_rows(project, start_checks=False)
        page.text_targets.mode.setCurrentIndex(page.text_targets.mode.findData("both"))
        for row in page._rows:
            old, new = ("迪莫", "迪摩") if row["target"].layer == "original" else ("Dimo", "Dymo")
            row["issues"] = [_issue("term", (0, len(old)), old, new, checked=False)]
        page._apply_filter()
        return page, project

    yield open_
    from twobyteasr.design.widget_teardown import delete_tree_before_collection
    for page in pages:
        page._save_timer.stop()
        page._rematch_timer.stop()
        page.shutdown()
        page.close()
        delete_tree_before_collection(page)


def _chosen(page):
    return {(page._by_id[key]["target"].cue_id, page._by_id[key]["target"].layer) for key in page._batch_selected}


def _changed(project):
    return ({cue.id for cue in project.cues if cue.text == "迪摩来了"},
            {key for key, row in records_of(project).items() if row["text"] == "Dymo 来了"})


@CASES
def test_proofreading_in_bulk_changes_no_locked_caption_or_its_translation(proofread, locks, editable):
    page, project = proofread(locks)
    page._batch_select_all()
    assert _chosen(page) == {(key, layer) for key in editable for layer in ("original", "translation")}
    page._batch_selected = set(page._by_id)                 # chosen before the track was locked
    page._batch_adopt()
    assert _changed(project) == (editable, editable)


def test_a_locked_translation_lane_leaves_the_originals_in_the_bulk_choice(proofread):
    page, project = proofread({**NO_TRACK_LOCKED, "locked_speakers": ["translation"]})
    page._batch_select_all()
    page._batch_adopt()
    assert _changed(project) == ({"free", "track_a", "track_b"}, set())


@CASES
def test_adopting_everything_skips_locked_captions_and_says_so(proofread, locks, editable):
    page, project = proofread(locks)
    page._set_all(True)
    assert _changed(project) == (editable, editable)
    kept = 2 * len(set(SPEAKERS) - editable)                # a caption and its translation are two texts
    assert f"锁定的 {kept} 条文本没有改" in page.status_label.text()
    page._undo()
    assert _changed(project) == (set(), set())


def test_adopting_everything_with_only_locked_captions_changes_nothing(proofread):
    page, project = proofread({"locked_cue_ids": ["locked_cue"], "locked_speakers": ["S01", "S02"]})
    page._set_all(True)
    assert _changed(project) == (set(), set()) and not page._standalone.session.undo_stack.canUndo()
    assert "没有可采用的建议" in page.status_label.text() and "锁定的 8 条文本没有改" in page.status_label.text()


def _toggle(page, cue_id, layer):
    key = next(row["cue_id"] for row in page._rows
               if row["target"].cue_id == cue_id and row["target"].layer == layer)
    page._toggle_issue(key, 0)


@pytest.mark.parametrize("layer", ["original", "translation"])
@CASES
def test_one_suggestion_on_a_locked_caption_is_refused(proofread, layer, locks, editable):
    page, project = proofread(locks)
    for cue_id in SPEAKERS:
        _toggle(page, cue_id, layer)
        assert ("已锁定，请先解锁" in page.status_label.text()) is (cue_id not in editable)
    assert _changed(project) == ((editable, set()) if layer == "original" else (set(), editable))


def test_an_adopted_suggestion_stays_once_its_track_is_locked(proofread):
    page, project = proofread(NO_TRACK_LOCKED)
    _toggle(page, "track_a", "original")
    project.studio_state["locked_speakers"] = ["S02"]
    _toggle(page, "track_a", "original")                    # would take it back
    assert _changed(project) == ({"track_a"}, set())
    project.studio_state["locked_speakers"] = []
    _toggle(page, "track_a", "original")
    assert _changed(project) == (set(), set())


def test_a_locked_translation_lane_leaves_the_originals_to_adopt(proofread):
    page, project = proofread({**NO_TRACK_LOCKED, "locked_speakers": ["translation"]})
    _toggle(page, "free", "translation")
    assert _changed(project) == (set(), set()) and "已锁定" in page.status_label.text()
    page._set_all(True)
    assert _changed(project) == ({"free", "track_a", "track_b"}, set())


def test_a_caption_that_is_gone_is_not_called_locked(proofread):
    page, project = proofread(BOTH_LOCKS)
    del project.cues[0]
    _toggle(page, "free", "original")
    assert "锁定" not in page.status_label.text()


# 校对页: the user's own edits ---------------------------------------------------

LAYERS = pytest.mark.parametrize("layer", ["original", "translation"])


def _key(page, cue_id, layer="original"):
    return next(row["cue_id"] for row in page._rows
                if row["target"].cue_id == cue_id and row["target"].layer == layer)


def _texts(project):
    return [cue.text for cue in project.cues], {key: row["text"] for key, row in records_of(project).items()}


def _replace_box(page, old="迪莫", new="迪摩", scope="project"):
    page.replace_scope.setCurrentIndex(page.replace_scope.findData(scope))
    page.search.setText(old)
    page.replace_input.setText(new)
    page._apply_filter()


@LAYERS
@CASES
def test_a_locked_caption_does_not_open_for_typing(proofread, layer, locks, editable):
    page, _project_ = proofread(locks)
    for cue_id in SPEAKERS:
        key = _key(page, cue_id, layer)
        for start in (lambda: page.list.edit_requested.emit(key), lambda: page._manual_group(key, 0)):
            page._set_status("")
            start()
            assert bool(page.list.editing()) is (cue_id in editable)
            assert ("已锁定，请先解锁" in page.status_label.text()) is (cue_id not in editable)
            page.list.cancel_edit()


@LAYERS
def test_typing_does_not_land_once_the_track_is_locked(proofread, layer):
    page, project = proofread(NO_TRACK_LOCKED)
    before = _texts(project)
    page.list.edit_requested.emit(_key(page, "track_a", layer))
    page.list.editor.setText("改到一半")
    project.studio_state["locked_speakers"] = ["S02"]
    page.list.commit_pending_edit()
    assert _texts(project) == before and "已锁定，请先解锁" in page.status_label.text()
    project.studio_state["locked_speakers"] = []
    page._edit_committed(_key(page, "track_a", layer), "改完了")
    assert _texts(project) != before


def test_restoring_a_caption_waits_for_its_lock(proofread):
    page, project = proofread(NO_TRACK_LOCKED)
    key = _key(page, "track_a")
    page._edit_committed(key, "手改")
    project.studio_state["locked_speakers"] = ["S02"]
    page._revert(key)
    assert project.cues[2].text == "手改" and "已锁定，请先解锁" in page.status_label.text()
    project.studio_state["locked_speakers"] = []
    page._revert(key)
    assert project.cues[2].text == "迪莫来了"


@pytest.mark.parametrize("scope", ["list", "project"])
@CASES
def test_replace_all_leaves_locked_captions_and_counts_them(proofread, scope, locks, editable):
    page, project = proofread(locks)
    kept = len(set(SPEAKERS) - editable)
    note = f"锁定的字幕里 {kept} 处不改"
    _replace_box(page, scope=scope)
    assert f"将替换 {len(editable)} 处" in page.replace_count.text() and note in page.replace_count.text()
    assert "即全部字幕里的" not in page.replace_count.text()
    assert page.replace_counts("迪莫") == (len(editable), len(editable))
    page._replace_enter()
    assert _changed(project) == (editable, set()) and note in page.status_label.text()
    _replace_box(page, "Dimo", "Dymo", scope)
    page._replace_enter()
    assert _changed(project) == (editable, editable)
    page._replace_enter()                                   # only the locked ones are left
    assert _changed(project) == (editable, editable) and not page.replace_go.isEnabled()


def test_replace_all_without_locks_reads_as_before(proofread):
    page, project = proofread({"locked_cue_ids": [], "locked_speakers": []})
    _replace_box(page)
    assert "即全部字幕里的" in page.replace_count.text() and "锁定" not in page.replace_count.text()
    page._replace_enter()
    assert _changed(project) == (set(SPEAKERS), set()) and "锁定" not in page.status_label.text()


@CASES
def test_replacing_one_by_one_steps_over_locked_captions(proofread, locks, editable):
    page, project = proofread(locks)
    _replace_box(page)
    for _ in range(3 * len(SPEAKERS)):
        page._replace_current()
        framed = page.list.find.get("current")
        assert framed is None or page._by_id[framed[0]]["target"].cue_id in editable
    assert _changed(project) == (editable, set())
    assert "已锁定，请先解锁" in page.status_label.text()      # nothing else is left to replace
    page._set_current_hit((_key(page, "locked_cue"), 0))    # framed with 下一处
    page._replace_current()
    assert _changed(project) == (editable, set())


def test_hits_excluded_by_hand_are_not_called_locked(proofread):
    page, project = proofread({"locked_cue_ids": ["locked_cue"], "locked_speakers": []})
    project.cues[1].text = "别的字"
    page._sync_from_project()
    _replace_box(page)
    for cue_id in ("free", "track_a", "track_b"):
        page._toggle_hit(_key(page, cue_id), 0)
    page._set_status("")
    page._replace_current()
    assert _changed(project) == (set(), set()) and "锁定" not in page.status_label.text()


@CASES
def test_the_list_shows_which_hits_stay(proofread, locks, editable):
    page, project = proofread(locks)
    _replace_box(page)

    def shown():
        return {row["target"].cue_id: page.list._marks(row)[0]["below"] for row in page._rows
                if row["target"].layer == "original"}
    assert shown() == {key: "迪摩" if key in editable else "不替换" for key in SPEAKERS}
    page.list.hit_toggled.emit(_key(page, "locked_cue"), 0)
    assert not page._excluded and "已锁定，请先解锁" in page.status_label.text()
    key = page.list._row_key(page._by_id[_key(page, "free")])
    project.studio_state["locked_speakers"] = ["S01"]       # locked in Studio, then back to this page
    page._sync_from_project()
    assert shown()["free"] == "不替换" and page.list._row_key(page._by_id[_key(page, "free")]) != key


@CASES
def test_replacing_a_word_in_the_whole_project(proofread, locks, editable):
    page, project = proofread(locks)
    kept = len(set(SPEAKERS) - editable)
    assert page.replace_everywhere("迪莫", "迪摩") == len(editable)
    assert _changed(project) == (editable, set()) and f"锁定的字幕里 {kept} 处不改" in page.status_label.text()
    assert page.replace_everywhere("迪莫", "迪摩") == 0
    assert f"锁定的字幕里还有 {kept} 处「迪莫」" in page.status_label.text()


def _variants(page, monkeypatch):
    from twobyteasr.studio import variant_evidence_ui
    from twobyteasr.subtitle_rules import variant_unifier
    seen = {}
    monkeypatch.setattr(variant_evidence_ui, "VariantEvidenceDialog",
                        lambda groups, **calls: seen.update(calls) or SimpleNamespace(
                            setAttribute=lambda *_: None, setWindowModality=lambda *_: None, open=lambda: None))
    page._open_variant_review()
    hits = tuple(variant_unifier.Hit(row["cue_id"], "迪莫", 0, row["base"], 0, 0) for row in page._rows
                 if row["target"].layer == "original")
    return lambda: seen["apply"](variant_unifier.Group(("迪莫", "迪摩"), hits, (), ()), "迪摩")


@CASES
def test_unifying_variants_leaves_locked_captions(proofread, monkeypatch, locks, editable):
    page, project = proofread(locks)
    message = _variants(page, monkeypatch)()
    assert _changed(project) == (editable, set())
    assert f"已统一 {len(editable)} 句，锁定的 {len(SPEAKERS) - len(editable)} 句没有改" in message


def test_unifying_only_locked_captions_is_refused(proofread, monkeypatch):
    page, project = proofread({"locked_cue_ids": ["locked_cue"], "locked_speakers": ["S01", "S02"]})
    with pytest.raises(ValueError, match="都已锁定"):
        _variants(page, monkeypatch)()
    assert _changed(project) == (set(), set())


def test_a_locked_translation_lane_still_lets_the_originals_be_typed_and_replaced(proofread):
    page, project = proofread({**NO_TRACK_LOCKED, "locked_speakers": ["translation"]})
    page._edit(_key(page, "free", "translation"))
    assert not page.list.editing()
    page._edit(_key(page, "free"))
    assert page.list.editing()
    page.list.cancel_edit()
    page.replace_everywhere("Dimo", "Dymo")
    page.replace_everywhere("迪莫", "迪摩")
    assert _changed(project) == ({"free", "track_a", "track_b"}, set())


# 重试未完成的阶段 -------------------------------------------------------------

@CASES
def test_retry_proposals_leave_a_note_instead_of_a_change_for_locked_captions(locks, editable):
    project = _project(locks)
    for number, cue in enumerate(project.cues):
        cue.evidence_refs = [f"segment:{number}"]
        project.asr_evidence[f"segment:{number}"] = dict(text=cue.text, start_ms=cue.start_ms, end_ms=cue.end_ms)
    hits, pending = completion_retry._project_proposals(project, dict.fromkeys(range(len(SPEAKERS)), "迪摩来了"), "polish")
    assert {hit.cue_id for hit in hits} == editable
    assert {list(SPEAKERS)[row["processing_id"]] for row in pending} == set(SPEAKERS) - editable


class _WentOn(Exception):
    pass


@pytest.fixture
def retry(monkeypatch):
    def went_on(*_args):
        raise _WentOn
    monkeypatch.setattr(stage_retry, "_settings", went_on)  # the first step after the lock check

    def run(project, stage, *cue_ids):
        unit = dict(stage=stage, cue_ids=list(cue_ids), capture_by_id=True)
        unit["input"] = capture_unit(project, unit)
        try:
            return stage_retry.execute_unit(project, {}, None, unit, SimpleNamespace(raise_if_cancelled=lambda: None))
        except _WentOn:
            return "went on"
    return run


@pytest.mark.parametrize("stage", ["polish", "grouping", "translation"])
@CASES
def test_a_stage_is_not_retried_over_a_locked_caption(retry, stage, locks, editable):
    project = _project(locks)
    for cue_ids in (*((key,) for key in SPEAKERS), ("free", "track_a")):
        result = retry(project, stage, *cue_ids)
        if set(cue_ids) <= editable:
            assert result == "went on"
        else:
            assert (result["status"], result["retryable"]) == ("blocked", False) and "解锁" in result["reason"]


def test_a_locked_translation_lane_stops_only_the_translation_retry(retry):
    project = _project({**NO_TRACK_LOCKED, "locked_speakers": ["translation"]})
    assert retry(project, "translation", "free")["status"] == "blocked"
    assert retry(project, "polish", "free") == retry(project, "grouping", "free") == "went on"
