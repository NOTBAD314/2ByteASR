"""2026-12-26 AI 断句, AI 清理, 匹配文稿, 标点写进文稿, K 轴 and the assistant's safe fixes leave locked captions alone."""
from __future__ import annotations

import json
import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QThread, QTimer, Signal
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.studio import karaoke_editor_ui, studio_script_match
from twobyteasr.studio.studio_punctuation import open_permanent_dialog
from twobyteasr.studio.studio_text_tools import TextOccurrence
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.subtitle_rules import subtitle_translation as st

TRACK, OWN, LANE = {"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}, {"locked_speakers": ["translation"]}
ALL = {"locked_speakers": ["S01", "S02"]}
SPOKEN = ("今天天气很好我们继续出发", "明天天气不好我们留在家里", "后天天气很好我们一起出门")
ENGLISH = "WWWWWWWWW WWWWWWWWWW WWWWWWWWW WWWWWWW"               # short enough, but too wide for one line


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _project(texts, language="zh", translation="", **state):
    """a and c are spoken by S01, b by S02; every caption has its words' times."""
    evidence = {}
    for index, (key, text) in enumerate(zip("abc", texts)):
        start, half = index * 6000, len(text) // 2
        evidence["e" + key] = {"words": [{"text": text[:half], "start_ms": start, "end_ms": start + 1800},
                                         {"text": text[half:], "start_ms": start + 2100, "end_ms": start + 4000}]}
    project = SubtitleProject(
        media=StudioMedia("video.mp4", duration_ms=60_000), speakers=[StudioSpeaker("S01", "一"), StudioSpeaker("S02", "二")],
        cues=[StudioCue(key, index * 6000, index * 6000 + 4000, text, speaker_id="S02" if key == "b" else "S01",
                        evidence_refs=["e" + key]) for index, (key, text) in enumerate(zip("abc", texts))],
        asr_evidence=evidence, studio_state=dict(state))
    project.generation_metadata["language"] = {"code": language}
    project.validate()
    for key in "abc" if translation else "":
        st.restore_snapshot(project, st.set_manual(project, key, translation)[1])
    return project


def _page(project):
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(), save_state=QLabel(), hints=[], _changed=None,
                           timeline=SimpleNamespace(locked_speakers=set(project.studio_state.get("locked_speakers", ()))))
    page._show_studio_hint = page.hints.append
    return page


def _texts(page):
    return [cue.text for cue in page.project.cues]


def _translations(page):
    return dict(page.project.generation_metadata.get("translations") or {})


@pytest.fixture
def studio(app, tmp_path):
    pages = []

    def make(project):
        page = SubtitleStudioPage()
        page.open_project(save_project(project, tmp_path / "studio.2byteproj"))
        app.processEvents()
        pages.append(page)
        return page

    yield make
    for page in pages:
        page.undo_stack.setClean()
        page.close_page()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(page, QEvent.Type.DeferredDelete)
    app.processEvents()


# --- AI 断句 ------------------------------------------------------------------

@pytest.fixture
def refine(studio, monkeypatch):
    """Runs 断句 over the whole project; the service cuts Chinese in half and keeps English, which is then wrapped."""
    def run(project, during=lambda page: None, layer="original"):
        page, sent = studio(project), []

        def complete(messages, **_options):
            rows = json.loads(messages[-1]["content"])["cues"]
            sent.extend(row["text"] for row in rows)
            during(page)
            return json.dumps({"results": [
                {"cue_id": row["cue_id"], "action": "keep"} if " " in row["text"] else
                {"cue_id": row["cue_id"], "action": "split", "split_after_chars": [5]} for row in rows]})

        monkeypatch.setattr("twobyteasr.providers.ai_providers.provider_for_stage",
                            lambda *_args, **_options: SimpleNamespace(complete=complete))
        monkeypatch.setattr("twobyteasr.providers.llm_config.text_ai_key_missing", lambda *_args: False)
        monkeypatch.setattr(page, "_refine_configuration", lambda: {"model": "fixture"})
        page.timeline.set_subtitle_layer(layer)
        page.run_sentence_refine(whole_project=True)
        task, deadline = getattr(page, "_refine_task", None), time.monotonic() + 20
        while task is not None and task.ended is None and time.monotonic() < deadline:
            # Not QTest.qWait: PySide6 holds the GIL while it waits, which starves the thread that breaks the lines.
            loop = QEventLoop()
            QTimer.singleShot(10, loop.quit)
            loop.exec()
        return page, sent
    return run


@pytest.mark.parametrize("lock", [TRACK, OWN])
def test_line_breaking_leaves_out_the_locked_caption(refine, lock):
    page, sent = refine(_project(SPOKEN, **lock))
    assert sorted(set(sent)) == sorted([SPOKEN[0], SPOKEN[2]])
    assert _texts(page) == [SPOKEN[0][:6], SPOKEN[0][6:], SPOKEN[1], SPOKEN[2][:6], SPOKEN[2][6:]]
    assert "跳过锁定的字幕 1 条" in page.save_state.text()


def test_line_breaking_sends_nothing_when_everything_is_locked(refine):
    page, sent = refine(_project(SPOKEN, **ALL))
    assert not sent and _texts(page) == list(SPOKEN) and page.save_state.text() == "轨道已锁定，请先解锁"


def test_line_breaking_does_not_cut_a_locked_translation(refine):
    project = _project(SPOKEN, translation="天气很好，继续出发。", **LANE)
    st.restore_snapshot(project, st.set_manual(project, "c", "")[1])
    page, sent = refine(project)
    assert set(sent) == {SPOKEN[2]} and _texts(page) == [*SPOKEN[:2], SPOKEN[2][:6], SPOKEN[2][6:]]
    assert _translations(page) == {"a": "天气很好，继续出发。", "b": "天气很好，继续出发。"}


def test_a_result_without_a_task_leaves_out_the_locked_caption(studio):
    from twobyteasr.subtitle_rules.sentence_refine import CueRefineAction, RefineOutcome
    page = studio(_project(SPOKEN, **TRACK))
    outcome = RefineOutcome(actions=[CueRefineAction(key, "split", split_after_chars=[5]) for key in "abc"])
    page._apply_sentence_refine(outcome, list(page.project.cues))
    assert _texts(page) == [SPOKEN[0][:6], SPOKEN[0][6:], SPOKEN[1], SPOKEN[2][:6], SPOKEN[2][6:]]


def test_a_caption_locked_during_the_run_keeps_its_line(refine):
    page, _sent = refine(_project(SPOKEN), during=lambda page: page.project.studio_state.update(OWN))
    assert _texts(page) == [SPOKEN[0][:6], SPOKEN[0][6:], SPOKEN[1], SPOKEN[2][:6], SPOKEN[2][6:]]


@pytest.mark.parametrize("lock, kept", [({}, ""), (TRACK, "b"), (LANE, "abc")])
def test_translations_are_wrapped_except_the_locked_ones(refine, lock, kept):
    page, sent = refine(_project(SPOKEN, translation=ENGLISH, **lock), layer="translation")
    assert {key for key, text in _translations(page).items() if text == ENGLISH} == set(kept)
    assert _texts(page) == list(SPOKEN) and bool(sent) == (kept != "abc")
    assert ("锁定" in page.save_state.text()) == bool(kept)


# --- AI 清理 ------------------------------------------------------------------

@pytest.fixture
def cleanup(studio, monkeypatch):
    """Runs 清理 with both halves on: labels are removed here, the service turns 嗯 into 好."""
    from twobyteasr.studio import link_caption_cleanup
    from twobyteasr.studio.ai_cleanup_dialog import AiCleanupDialog
    dialogs = []

    def run(project):
        page, sent = studio(project), []

        def request(source, ids, _options, _settings, **_callbacks):
            sent.extend(ids)
            return [TextOccurrence(cue.id, cue.start_ms, cue.text, cue.text.replace("嗯", "好"), (0, len(cue.text)))
                    for cue in source.cues if cue.id in ids and "嗯" in cue.text]

        monkeypatch.setattr(link_caption_cleanup, "request_text_cleanup", request)
        monkeypatch.setattr("twobyteasr.app.api_key_explainer.ask_for_key_if_missing", lambda *_args, **_options: False)
        dialog = AiCleanupDialog(page, page)
        dialogs.append(dialog)
        dialog._do_ai_preview()
        deadline = time.monotonic() + 20
        while dialog._cleanup_running and time.monotonic() < deadline:
            QTest.qWait(10)
        return page, dialog, sent

    yield run
    for dialog in dialogs:
        dialog.reject()
        dialog.deleteLater()


def _labelled(**state):
    project = _project(("[音乐]嗯甲", "[音乐]嗯乙", "嗯丙"), **state)
    project.asr_evidence.clear()
    for cue in project.cues:
        cue.evidence_refs = []
    return project


@pytest.mark.parametrize("lock", [{}, TRACK, OWN])
def test_cleaning_up_leaves_out_the_locked_caption(cleanup, lock):
    page, dialog, sent = cleanup(_labelled(**lock))
    assert sent == (["a", "c"] if lock else ["a", "b", "c"])
    assert ("跳过锁定的字幕 1 条" in dialog.status_label.text()) == bool(lock)
    dialog._set_all_preview_checked(True)
    dialog._apply_checked()
    assert _texts(page) == ["好甲", "[音乐]嗯乙" if lock else "好乙", "好丙"]


def test_cleaning_up_keeps_locked_translations(cleanup):
    """A label comes off and a wrong word is put right; a caption that is only a label would take its translation along."""
    project = _labelled(**LANE)
    project.cues[1].text = "[音乐]"
    for key in "abc":
        st.restore_snapshot(project, st.set_manual(project, key, "译" + key)[1])
    page, dialog, sent = cleanup(project)
    assert sent == ["a", "b", "c"] and "跳过锁定的字幕 1 条" in dialog.status_label.text()
    dialog._set_all_preview_checked(True)
    dialog._apply_checked()
    assert _texts(page) == ["好甲", "[音乐]", "好丙"] and _translations(page) == {"a": "译a", "b": "译b", "c": "译c"}


def test_cleaning_up_starts_nothing_when_everything_is_locked(cleanup):
    page, dialog, sent = cleanup(_labelled(**ALL))
    assert not sent and dialog.preview.count() == 0 and dialog.status_label.text() == "轨道已锁定，请先解锁"


def test_a_caption_locked_after_the_preview_is_not_cleaned_up(cleanup):
    page, dialog, _sent = cleanup(_labelled())
    dialog._set_all_preview_checked(True)
    page.timeline.locked_speakers.add("S02")
    dialog._apply_checked()
    assert _texts(page)[1] == "[音乐]嗯乙"


# --- splitting ----------------------------------------------------------------

@pytest.mark.parametrize("split", ["split_at", "commit_text_split"])
def test_a_caption_with_a_locked_translation_is_not_split(studio, split):
    project = _project(SPOKEN, **LANE)
    st.restore_snapshot(project, st.set_manual(project, "a", "天气很好，继续出发。")[1])
    page = studio(project)
    controller = page.cue_controller
    choice = SimpleNamespace(kind="cut", position=6, split_ms=2000, left_text=SPOKEN[0][:6], right_text=SPOKEN[0][6:])
    for key, start in (("a", 0), ("b", 6000)):
        choice.split_ms = start + 2000
        controller.commit_text_split(key, choice) if split == "commit_text_split" else controller.split_at(key, start + 2000)
    assert _texts(page)[0] == SPOKEN[0] and len(page.project.cues) == 4
    assert _translations(page) == {"a": "天气很好，继续出发。"}


# --- 匹配文稿 ------------------------------------------------------------------

SCRIPT = "今天天气真好我们继续出发\n明天天气真好我们留在家里\n后天天气真好我们一起出门"


class _Host(QWidget):
    """The page the wizard needs, without the workbench."""

    def __init__(self, project):
        super().__init__()
        self.__dict__.update(_page(project).__dict__)
        self.runtime_settings = {}


def _wizard(page, drive):
    from twobyteasr.studio.studio_script_match import open_script_match_dialog
    failures = []

    def go():
        try:
            drive(page._script_match_dialog)
        except BaseException as exc:                              # noqa: BLE001 - raised again below, outside the event loop
            failures.append(exc)
        page._script_match_dialog.reject()

    QTimer.singleShot(0, go)
    open_script_match_dialog(page)
    if failures:
        raise failures[0]


@pytest.mark.parametrize("lock", [TRACK, OWN, LANE])
def test_the_whole_script_is_not_written_over_a_locked_caption(app, lock):
    page = _Host(_project(SPOKEN, translation="译文", **lock))

    def drive(dialog):
        dialog._editor.input.setPlainText(SCRIPT)
        dialog._run_preview()
        assert "锁定" in dialog._status.text() and dialog._status.isVisibleTo(dialog)
        dialog._accept_match()
        assert dialog.isVisible()

    _wizard(page, drive)
    match = studio_script_match.match_project(page.project, SCRIPT)[1]
    assert studio_script_match.apply_match(page, match) is None
    assert _texts(page) == list(SPOKEN) and page.undo_stack.count() == 0


def test_the_whole_script_is_written_when_nothing_is_locked(app):
    page = _Host(_project(SPOKEN))

    def drive(dialog):
        dialog._editor.input.setPlainText(SCRIPT)
        dialog._run_preview()
        assert not dialog._status.text()
        dialog._accept_match()

    _wizard(page, drive)
    assert _texts(page) == SCRIPT.split("\n")


@pytest.mark.parametrize("lock", [TRACK, OWN])
def test_reference_fixes_leave_out_the_locked_caption(app, lock):
    from twobyteasr.recognition.script_reference import ReferenceFix
    page = _Host(_project(("爱弥丝来了", "爱弥丝来了", "爱弥丝来了"), **lock))
    fixes = [ReferenceFix(cue_id=key, span=(0, 3), heard="爱弥丝", reference="爱弥斯", confidence=1.0) for key in "abc"]
    seen = []

    def drive(dialog):
        dialog._set_mode("reference")
        dialog._editor.input.setPlainText("爱弥斯是一位歌手")
        dialog._run_reference_diff()
        seen.append(dialog._ref_table.rowCount())
        assert "跳过锁定的字幕 1 条" in dialog._status.text()

    _wizard(page, drive)
    assert seen == [2]
    studio_script_match.apply_reference_fixes(page, fixes)
    assert _texts(page) == ["爱弥斯来了", "爱弥丝来了", "爱弥斯来了"]


@pytest.mark.parametrize("lock, asked", [({}, "abc"), (TRACK, "ac"), (OWN, "ac"), (ALL, "")])
def test_the_service_is_not_asked_about_locked_captions(app, monkeypatch, lock, asked):
    from twobyteasr.recognition.script_reference import ReferenceMatchResult
    page, sent = _Host(_project(("爱弥丝来了", "爱弥丝来了", "爱弥丝来了"), **lock)), []

    class Worker(QThread):
        succeeded = Signal(object)
        failed = Signal(str)

        def start(self):
            self.succeeded.emit(ReferenceMatchResult())

    def create(cues, *_args):
        sent.extend(cue.id for cue in cues)
        return Worker()

    monkeypatch.setattr(studio_script_match, "_create_ai_worker", create)

    def drive(dialog):
        dialog._set_mode("reference")
        dialog._editor.input.setPlainText("爱弥斯是一位歌手")
        dialog._run_ai_reference()
        assert ("锁定" in dialog._status.text()) == bool(lock)

    _wizard(page, drive)
    assert "".join(sent) == asked


# --- 标点写进文稿 --------------------------------------------------------------

@pytest.mark.parametrize("lock, after", [(TRACK, ["甲", "乙！", "丙"]), (OWN, ["甲", "乙！", "丙"]),
                                         (LANE, ["甲", "乙", "丙"]), (ALL, ["甲！", "乙！", "丙！"])])
def test_punctuation_is_not_written_into_locked_captions(app, monkeypatch, lock, after):
    page = _Host(_project(("甲！", "乙！", "丙！"), **lock))
    said = []
    monkeypatch.setattr(QDialog, "exec", lambda dialog: said.extend(
        label.text() for label in dialog.findChildren(QLabel)) or QDialog.DialogCode.Accepted)
    assert open_permanent_dialog(page) is (lock is not ALL)
    assert _texts(page) == after
    if lock is ALL:
        assert "锁定" in " ".join(said)
    else:
        assert ("跳过锁定的字幕 1 条" in " ".join(said)) == (lock is not LANE)


# --- K 轴 ---------------------------------------------------------------------

@pytest.mark.parametrize("lock", [TRACK, OWN])
def test_karaoke_timing_of_a_locked_caption_is_refused(app, monkeypatch, lock):
    said = []
    monkeypatch.setattr("twobyteasr.design.studio_theme.studio_message_box", lambda _page, _icon, _title, text: said.append(text))
    page = _page(_project(SPOKEN, **lock))
    assert karaoke_editor_ui.open_karaoke_editor(page, "b", exec_dialog=False) is None and "锁定" in said[0]
    timing = {"split": "char", "marks": [0, 4000]}
    assert not karaoke_editor_ui.apply_timing(page, "b", timing)
    assert page.undo_stack.count() == 0 and "锁定" in page.hints[-1]
    assert karaoke_editor_ui.apply_timing(page, "a", timing)
    assert karaoke_timing.KEY in page.project.cues[0].transform and karaoke_timing.KEY not in page.project.cues[1].transform


# --- the assistant ------------------------------------------------------------

def _broken(**state):
    """Double spaces in a and b; c repeats b and starts 40 ms after it: a safe fix would join them."""
    project = _project(("甲  甲", "乙  乙", "乙  乙"), **state)
    project.cues[2].speaker_id = "S02"
    project.cues[2].start_ms, project.cues[2].end_ms = project.cues[1].end_ms + 40, project.cues[1].end_ms + 2000
    return project


def _fix(page, monkeypatch):
    from twobyteasr.app import bunny_subtitle_tools as tools
    monkeypatch.setattr(tools, "_studio", lambda _window: page)
    monkeypatch.setattr(tools, "_pushed", lambda *_args: None)
    return tools._fix_subtitles(None, {})[0]


@pytest.mark.parametrize("lock, after", [
    ({}, ["甲 甲", "乙 乙"]), (TRACK, ["甲 甲", "乙  乙", "乙  乙"]), (OWN, ["甲 甲", "乙  乙", "乙 乙"])])
def test_safe_fixes_leave_out_locked_captions(app, monkeypatch, lock, after):
    page = _page(_broken(**lock))
    before = [(cue.start_ms, cue.end_ms) for cue in page.project.cues]
    said = _fix(page, monkeypatch)
    assert _texts(page) == after and ("锁定" in said) == bool(lock)
    if lock:
        assert [(cue.start_ms, cue.end_ms) for cue in page.project.cues] == before


def test_safe_fixes_do_not_join_captions_with_a_locked_translation(app, monkeypatch):
    project = _broken(**LANE)
    for key in "bc":
        st.restore_snapshot(project, st.set_manual(project, key, "译" + key)[1])
    page = _page(project)
    assert "锁定" in _fix(page, monkeypatch)
    assert _texts(page) == ["甲 甲", "乙 乙", "乙 乙"] and _translations(page) == {"b": "译b", "c": "译c"}


def test_an_empty_caption_with_a_locked_translation_is_not_deleted(app, monkeypatch):
    project = _broken(**LANE)
    project.cues[0].text = ""
    st.restore_snapshot(project, st.set_manual(project, "a", "译a")[1])
    page = _page(project)
    _fix(page, monkeypatch)
    assert page.project.cues[0].id == "a" and _translations(page) == {"a": "译a"}


def test_safe_fixes_say_so_when_only_locked_captions_need_them(app, monkeypatch):
    from twobyteasr.app.bunny_tools import ToolError
    page = _page(_broken(**ALL))
    with pytest.raises(ToolError, match="锁定"):
        _fix(page, monkeypatch)
    assert page.undo_stack.count() == 0
