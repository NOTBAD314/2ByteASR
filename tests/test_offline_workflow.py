"""Existing Home → pairing book → local workflow. All media and responses are synthetic."""
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import QObject, Signal

from tests.test_home_pairings import window
from twobyteasr.app import pairing_guide_panel as panel_module
from twobyteasr.app.pairing_book import PairingBook
from twobyteasr.app.pairing_guide import preview, commit, undo, comparison
from twobyteasr.app.pairing_probe import SAMPLE
from twobyteasr.recognition.recognition_choices import run_disclosure
from twobyteasr.storage.settings import DEFAULT_SETTINGS, load_runtime_settings


def _book(win, patch, *, output="original", search=False, ready=True, timeline=True):
    from twobyteasr.providers import ai_connection_record
    from twobyteasr.local_models import model_status_cache as cache
    patch.setattr(ai_connection_record, "service_gate", lambda settings, *args, **kw: "ready" if ready else "no_key")
    patch.setattr(win, "_text_service_search_line", lambda: "Synthetic search")
    installed = {"sensevoice", "paraformer"} if timeline else {"sensevoice"}
    patch.setattr(win, "_cached_home_model_keys", lambda: set(installed))
    registry = NS(installed_keys=lambda: set(installed), pending_keys=set(), error="")
    patch.setattr(cache, "cached_registry", lambda *_: registry)
    patch.setattr(cache, "registry_is_current", lambda *_: True)
    win._home_scan_status = ""
    settings = win.legacy.RUNTIME_SETTINGS
    settings["subtitle_language"].update(recognition_language="zh", output=output, translation_script="en")
    win._apply_ai_feature_gate()
    win.term_search.setChecked(search)
    assert win.subtitle_output.currentData() == (output if ready else "original")
    book = PairingBook(win.pairing)
    book.toggle_guide()
    book.guide.buttons["local"].click()
    return book


@pytest.mark.parametrize("mode", ["bilingual", "translation"])
def test_local_preview_and_undo_cover_saved_output(mode):
    saved = deepcopy(DEFAULT_SETTINGS)
    saved["subtitle_language"].update(output=mode, translation_script="en")
    plan = preview(saved, "local")
    updated = commit(saved, plan)
    assert updated["subtitle_language"]["output"] == "original"
    assert updated["subtitle_language"]["translation_script"] == "en"
    assert any("原文" in line and "字幕" in line for line in plan.lines())
    assert undo(updated, plan) == saved
    changed = deepcopy(saved)
    changed["subtitle_language"]["output"] = "original"
    with pytest.raises(ValueError):
        commit(changed, plan)
    updated["subtitle_language"]["output"] = "translation"
    with pytest.raises(ValueError):
        undo(updated, plan)


@pytest.mark.parametrize("output,search,ready", [
    ("bilingual", False, True), ("translation", True, True), ("original", True, True),
    ("bilingual", False, False), ("original", False, True),
])
def test_local_does_not_inherit_text_service(window, monkeypatch, output, search, ready):
    from twobyteasr.recognition.text_ai_plan import bind_text_ai_snapshots
    from twobyteasr.providers import ai_connection_record
    book = _book(window, monkeypatch, output=output, search=search, ready=ready)
    panel = book.guide
    before = deepcopy(window.legacy.RUNTIME_SETTINGS)
    assert panel.apply.isEnabled()
    panel.apply.click()
    assert "已应用" in panel.status.text()
    saved = load_runtime_settings()[0]
    assert saved == window.legacy.RUNTIME_SETTINGS
    disclosure = run_disclosure(saved)
    assert not disclosure["paid"] and not disclosure["uploads"]
    # A stored output choice can become effective later, even if the AI gate was down at Apply.
    monkeypatch.setattr(ai_connection_record, "service_gate", lambda settings, *args, **kw: "ready")
    window._apply_ai_feature_gate()
    opts = window._subtitle_language_options()
    ctx = NS(recognition_purpose="final", subtitle_output=opts["subtitle_output"],
             enable_term_search=window.term_search.isChecked())
    calls = []
    bind_text_ai_snapshots(ctx, saved, resolver=lambda _, stage: calls.append(stage))
    print("local:", output, search, ready, ctx.subtitle_output, ctx.enable_term_search, calls, flush=True)
    assert not calls and ctx.subtitle_output == "original" and not ctx.enable_term_search
    assert saved["subtitle_language"]["output"] == "original"
    assert saved["models"]["primary_asr_backend"] == "sensevoice"
    assert saved["models"]["firered_asr_backend"] == "paraformer"
    assert saved["models"]["qwen_asr_backend"] == "off"
    panel.restore.click()
    assert load_runtime_settings()[0] == before == window.legacy.RUNTIME_SETTINGS
    assert window.term_search.isChecked() is search
    assert window.subtitle_output.currentData() == output
    book.close()


def test_search_only_change_rechecks_on_apply_and_never_persists_session_switch(window, monkeypatch):
    book = _book(window, monkeypatch)
    panel = book.guide
    panel.apply.click()
    local = deepcopy(window.legacy.RUNTIME_SETTINGS)
    assert not panel.apply.isEnabled()
    window.term_search.setChecked(True)
    panel.buttons["local"].click()
    assert panel.apply.isEnabled() and "上网再查" in panel.detail.text()
    window.term_search.setChecked(False)
    panel.apply.click()
    assert "重新预览" in panel.status.text()
    assert load_runtime_settings()[0] == local == window.legacy.RUNTIME_SETTINGS
    window.term_search.setChecked(True)
    panel.buttons["local"].click()
    panel.apply.click()
    assert not window.term_search.isChecked()
    assert load_runtime_settings()[0] == local
    panel.restore.click()
    assert window.term_search.isChecked()
    book.close()


def test_unsuccessful_save_keeps_online_and_language_choices(window, monkeypatch):
    book = _book(window, monkeypatch, output="translation", search=True)
    before = deepcopy(window.legacy.RUNTIME_SETTINGS)

    def refused(_):
        raise OSError("disk unavailable")

    monkeypatch.setattr("twobyteasr.storage.settings.save_runtime_settings", refused)
    book.guide.apply.click()
    assert "磁盘" in book.guide.status.text()
    assert window.legacy.RUNTIME_SETTINGS == before
    assert window.term_search.isChecked() and window.subtitle_output.currentData() == "translation"
    assert not book.guide.restore.isEnabled()
    book.close()


def test_missing_saved_timeline_is_checked_before_audio_or_job(window, monkeypatch):
    from twobyteasr.app import home_audio_tracks
    book = _book(window, monkeypatch, timeline=False)
    book.guide.apply.click()
    assert "模型工坊" in book.guide.status.text()
    assert window._shown_asr_backends() == ("sensevoice", "paraformer", "off")
    assert window.firered_asr_backend.currentData() == "off"
    book.close()
    media = Path(panel_module.__file__).with_name("pairing_sample.wav")
    window.media_paths = [str(media)]
    launches = []
    monkeypatch.setattr(home_audio_tracks, "begin", lambda *_: launches.append("audio") or True)
    monkeypatch.setattr(window, "_launch_pipeline_worker", lambda *_: launches.append("job"))
    window._start_run(noninteractive=True)
    print("timeline:", window._run_block_reason, launches, flush=True)
    assert not launches and not window._run_in_progress
    assert window._run_block_code == "configuration_required"
    assert "paraformer" in window._run_block_reason.lower() and "字幕时间轴" in window._run_block_reason
    assert window.legacy.RUNTIME_SETTINGS["models"]["firered_asr_backend"] == "paraformer"


class TrialPipe(QObject):
    readyReadStandardOutput = Signal()
    finished = Signal()
    errorOccurred = Signal(object)
    nullDevice = staticmethod(lambda: "")
    payload = b""
    stops = 0

    def start(self, *args):
        pass

    setStandardErrorFile = setWorkingDirectory = setProcessEnvironment = kill = start

    def closeWriteChannel(self):
        self.stops += 1

    def readAllStandardOutput(self):
        data, self.payload = self.payload, b""
        return data

    def exitCode(self):
        return 0


def _packet(key, text):
    row = dict(model=key, sample=SAMPLE, text=text, terms=[], seconds=0.2, load=0.1)
    return b"PAIRING_RESULT " + json.dumps(row).encode() + b"\n"


@pytest.mark.parametrize("cancel", [False, True])
def test_late_trial_bytes_do_not_publish_after_stop(window, monkeypatch, cancel):
    book = _book(window, monkeypatch)
    panel = book.guide
    monkeypatch.setattr(panel_module, "QProcess", TrialPipe)
    monkeypatch.setattr(panel_module, "probe_command", lambda *_: (["in-memory"], {}))
    panel.run.click()
    pipe = panel.process
    second = _packet("sensevoice", "late second")
    pipe.payload = _packet("paraformer", "first accepted") + second[:23]
    pipe.readyReadStandardOutput.emit()
    assert [r["text"] for r in panel.rows] == ["first accepted"]
    first_display = panel.result.toPlainText()
    if cancel:
        panel.run.click()
    pipe.payload = second[23:] + b"START late\n"
    pipe.finished.emit()
    text = panel.result.toPlainText()
    print("trial:", cancel, text, flush=True)
    assert "first accepted" in text
    assert ["first accepted"] + ([] if cancel else ["late second"]) == [r["text"] for r in panel.rows]
    if cancel:
        # A single valid row already includes the hint "需要两个模型都完成才能比较分歧".
        assert text == first_display + "\n已停止或超过两分钟。"
        assert not panel.pending and pipe.stops == 1
    else:
        assert "late second" in text and any(line.startswith("分歧（") for line in text.splitlines())
    assert ("已停止" in text) is cancel and ("正在试跑 late" in text) is not cancel
    assert panel.process is None and all(box.isEnabled() for box in panel.checks.values())
    panel.run.click()
    replacement = panel.process
    pipe.finished.emit()
    assert panel.process is replacement and not panel.rows
    replacement.payload = _packet("paraformer", "new") + _packet("sensevoice", "new")
    replacement.finished.emit()
    assert "文字相同" in panel.result.toPlainText()
    book.close()


def test_missing_trial_explains_local_next_step():
    message = comparison([dict(model="sensevoice", error="FileNotFoundError")])
    assert "SenseVoice" in message and "模型工坊" in message and "没有切换到云端" in message


@pytest.mark.parametrize("cancel,fail", [(True, True), (True, False), (False, True), (False, False)])
def test_late_update_after_user_cancel_never_offers_restart(monkeypatch, cancel, fail):
    from twobyteasr.app import update_dialog
    worker = update_dialog.UpdateDownloadWorker(object())
    results = []
    worker.cancelled.connect(lambda: results.append("cancelled"))
    worker.failed.connect(lambda _message: results.append("failed"))
    worker.completed.connect(lambda _prepared: results.append("completed"))
    worker.progress_changed.connect(lambda *_: results.append("progress"))

    def prepare(_check, **kw):
        kw["progress"]("fixture", 1, 2)
        if cancel:
            kw["cancel"].set()
        kw["progress"]("fixture", 2, 2)
        if fail:
            raise TimeoutError("after cancellation")
        return object()

    monkeypatch.setattr(update_dialog, "prepare_update", prepare)
    worker.run()
    assert results == (["progress", "cancelled"] if cancel else
                       ["progress", "progress", "failed" if fail else "completed"])


def test_saved_missing_sensevoice_offers_local_recovery_only(window, monkeypatch):
    from twobyteasr.app import home_audio_tracks
    book = _book(window, monkeypatch)
    monkeypatch.setattr(window, "_cached_home_model_keys", lambda: set())
    book.guide.apply.click()
    assert window.primary_asr_backend.currentData() == "none"
    assert window._shown_asr_backends() == ("sensevoice", "paraformer", "off")
    book.close()
    window.media_paths = [str(Path(panel_module.__file__).with_name("pairing_sample.wav"))]
    monkeypatch.setattr(home_audio_tracks, "begin", lambda *_: pytest.fail("unexpected audio selection"))
    monkeypatch.setattr(window, "_launch_pipeline_worker", lambda *_: pytest.fail("unexpected task"))
    window._start_run(noninteractive=True)
    assert window._run_block_code == "configuration_required" and not window._run_in_progress
    assert "SenseVoice" in window._run_block_reason
    assert "模型工坊" in window._run_block_reason and "API" not in window._run_block_reason
    assert load_runtime_settings()[0]["models"]["primary_asr_backend"] == "sensevoice"
