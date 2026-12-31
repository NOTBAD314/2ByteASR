"""Management routes on a worker-bound temporary store. No model, private files or network."""
import json
import os
from pathlib import Path
import time

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QWidget

from twobyteasr.design.theme_manager import apply_application_theme
from twobyteasr.glossary import adaptive_ui as ui
from twobyteasr.glossary.adaptive_memory import Store
from twobyteasr.glossary.adaptive_service import Engine


def wait(dialog):
    for _ in range(200):
        time.sleep(.010)
        QApplication.processEvents()
        if dialog.waiting is None and dialog.history.future is None:
            return
    pytest.fail("UI callback timed out")


def capture(widget, name):
    if directory := os.getenv("TWOBYTEASR_UI_EVIDENCE"):
        assert QApplication.platformName() == "windows"
        assert QTest.qWaitForWindowExposed(widget, 1500)
        QTest.qWait(80)
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        assert widget.grab().save(str(path / f"{name}-{widget.devicePixelRatioF():.2f}.png"))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def owner(app, tmp_path, monkeypatch):
    path = tmp_path / "memory.sqlite3"
    with Store(path) as db:
        for i, (a, b, kind) in enumerate([("十亿之境", "拾忆之境", "name"), ("异色血买", "异色血脉", "homophone"),
                                        ("七星堡垒", "七星堡垒", "speech")]):
            db.record([dict(origin="explicit", action="text", before=a, after=b, kind=kind, project="project",
                            node=f"n{i}{j}", cue=f"c{i}", media=f"src{j}", streamer="小明", game="冒险岛",
                            language="zh", start_ms=1000, end_ms=2250) for j in range(3-i)])
        rule = next(r for r in db.page()[0] if r["kind"] == "name")
        db.log_applications([dict(job="task", project="project", cue="c0", media="src", rule=rule["id"],
                                  version=rule["version"], before_text=rule["source"], after_text=rule["target"],
                                  start_ms=1000, end_ms=2250, outcome="shadow", reason="三份独立录音，用户主动确认")],
                            db.settings())
    worker = Engine(path)
    monkeypatch.setattr(ui, "engine", lambda: worker)
    parent = QWidget()
    yield parent
    if getattr(parent, "_adaptive_memory_dialog", None):
        parent._adaptive_memory_dialog.close()
    parent.close()
    parent.deleteLater()
    worker.close()
    QTest.qWait(20)


@pytest.mark.parametrize("key,width", [("warm", 1070), ("taro", 895)])
def test_memory_and_why(app, owner, key, width, monkeypatch):
    apply_application_theme(app, key)
    dialog = ui.open_memory(owner)
    dialog.resize(width, 650)
    wait(dialog)
    assert dialog.cfg and len(dialog.rows) >= 2, dialog.notice.text()
    assert int(dialog.stats["trusted"].text()) >= 1
    capture(dialog, f"{key}-memory")
    dialog.query.setText("十亿")
    dialog.filters["game"].setText("冒险岛")
    dialog.query.returnPressed.emit()
    wait(dialog)
    assert len(dialog.rows) == 1
    for op, status in [("pause", "paused"), ("resume", "active"), ("freeze", "frozen"), ("resume", "active")]:
        dialog.rules.selectRow(0)
        dialog.actions[op].click()
        wait(dialog)
        assert dialog.rows[0]["status"] == status, dialog.notice.text()
    assert ui.open_memory(owner, project_id="project", cue_id="c0", job="task") is dialog
    wait(dialog)
    assert "三份独立录音" in dialog.explanation.toPlainText()
    capture(dialog, f"{key}-why")
    seen = []

    def close_evidence():
        modal = app.activeModalWidget()
        if modal:
            seen.append(modal.windowTitle())
            capture(modal, f"{key}-evidence")
            modal.reject()

    original = QDialog.exec

    def show_evidence(modal):
        QTimer.singleShot(100, close_evidence)
        return original(modal)

    monkeypatch.setattr(QDialog, "exec", show_evidence)
    dialog.log_evidence.click()
    wait(dialog)
    assert seen == ["纠错证据"]
    dialog.tabs.setCurrentIndex(4)
    dialog.check_local.click()
    wait(dialog)
    assert "FireRed" in dialog.capabilities.text() and "Qwen" in dialog.capabilities.text()
    capture(dialog, f"{key}-preferences")
    for mode in ("suggest", "auto", "off", "observe"):
        dialog.mode.setCurrentIndex(dialog.mode.findData(mode))
        dialog.switches["shadow"].setChecked(mode == "auto")
        dialog.save.click()
        wait(dialog)
        assert dialog.cfg["mode"] == mode and dialog.cfg["shadow"] == (mode == "auto")
        assert not dialog.cfg["cloud"]
    dialog.close()
    assert owner._adaptive_memory_dialog is None


def test_history_selection_and_undo(owner, tmp_path, monkeypatch):
    path = tmp_path / "工程副本.2byteproj"
    rows = [dict(id=str(i), original_text=a, text=b, start_ms=1000*i, end_ms=1000*i+800)
            for i, (a, b) in enumerate([("十亿之境", "拾忆之境"), ("这个东西真的非常厉害", "神中神"),
                                        ("我我我觉得", "我觉得"), ("异色血买", "异色血脉")], 1)]
    path.write_text(json.dumps(dict(project_id="editor", media={"fingerprint": "source"}, cues=rows,
                                    studio_state={"manual_caption_text": {r["id"]: r["text"] for r in rows}})),
                    encoding="utf8")
    data = path.read_bytes()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(ui, "_confirm", lambda *_: True)
    dialog = ui.open_memory(owner)
    wait(dialog)
    h = dialog.history
    dialog.tabs.setCurrentWidget(h)
    h.original.click()
    assert path.name in h.files.text() and not h.result
    h.start.click()
    wait(dialog)
    assert h.table.rowCount() == 4 and not h.selected and not h.accept.isEnabled(), h.summary.text()
    assert h.table.item(1, 0).data(Qt.ItemDataRole.CheckStateRole) is None
    h.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    capture(dialog, "history")
    h.eligible.click()
    assert h.table.rowCount() == 2 and h.selected == {0}
    h.accept.click()
    wait(dialog)
    assert len(dialog.batches) == 1 and dialog.batches[0]["count"] == 1, dialog.notice.text()
    dialog.tabs.setCurrentIndex(3)
    dialog.imports.selectRow(0)
    dialog.undo.click()
    wait(dialog)
    assert not dialog.batches and path.read_bytes() == data


def test_export_clear_and_import(owner, tmp_path, monkeypatch):
    path = tmp_path / "rules.json"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(ui, "_confirm", lambda *_: True)
    dialog = ui.open_memory(owner)
    wait(dialog)
    count = len(dialog.rows)
    dialog._export()
    wait(dialog)
    assert len(json.loads(path.read_text(encoding="utf8"))["rules"]) == count
    dialog._clear()
    wait(dialog)
    assert dialog.cfg["mode"] == "off" and not dialog.rows and not dialog.records
    dialog._import()
    wait(dialog)
    assert len(dialog.rows) == count and all(r["status"] == "paused" and not r["level"] for r in dialog.rows)
    dialog.rules.selectAll()
    dialog.actions["delete"].click()
    wait(dialog)
    assert not dialog.rows


def test_settings_opens_same_dialog(owner, tmp_path):
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    settings = ApplicationSettingsDialog(owner, {}, tmp_path / "projects", browse=lambda *_: None,
                                         clear_recent=lambda: None, reset_layout=lambda: None)
    try:
        settings.ensure_section("高级设置")
        settings.memory_button.click()
        dialog = settings._adaptive_memory_dialog
        wait(dialog)
        assert dialog.cfg and dialog.isVisible()
        dialog.close()
    finally:
        settings.close()
        settings.deleteLater()


def test_explicit_term_promotion_and_clear_keep_user_glossary(owner, tmp_path, monkeypatch):
    import subtitle_core as legacy
    from twobyteasr.glossary.quick_term_dialog import QuickTermCaptureDialog
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    monkeypatch.setattr(legacy, "load_game_profiles", lambda: {})
    monkeypatch.setattr(legacy, "RUNTIME_SETTINGS", {"glossary": {}})
    key = legacy.create_learned_content("记忆测试", create_new=True)
    monkeypatch.setattr(ui.QInputDialog, "getItem",
                        lambda *args: (next(name for name in args[3] if key in name), True))
    monkeypatch.setattr(ui, "_confirm", lambda *_: True)
    dialog = ui.open_memory(owner)
    wait(dialog)
    index = next(i for i, row in enumerate(dialog.rows) if row["kind"] == "name")
    dialog.rules.selectRow(index)

    def submit(editor):
        assert "拾忆之境" in editor.panel.input_box.toPlainText()
        assert not legacy.learned_mappings_for_game(key)
        editor.panel.commit_button.click()
        return QDialog.Rejected

    monkeypatch.setattr(QuickTermCaptureDialog, "exec", lambda *_: QDialog.Rejected)
    dialog.actions["promote"].click()
    assert not legacy.learned_mappings_for_game(key)
    monkeypatch.setattr(QuickTermCaptureDialog, "exec", submit)
    dialog.actions["promote"].click()
    assert "新增 1" in dialog.notice.text(), dialog.notice.text()
    dialog._clear()
    wait(dialog)
    assert legacy.learned_mappings_for_game(key)[0]["to"] == "拾忆之境"


def test_cancel_resume_close_and_clear_during_preview(owner, tmp_path, monkeypatch):
    from twobyteasr.glossary import adaptive_history
    path = tmp_path / "example.2byteproj"
    path.write_text("{}", encoding="utf8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(ui, "_confirm", lambda *_: True)
    starts = []

    def delayed(original, edited, stop, checkpoint):
        starts.append(checkpoint)
        if not checkpoint:
            stop.wait(timeout=2)
        return dict(cancelled=stop.is_set(), checkpoint={"offset": 32}, summary={}, rows=[])

    monkeypatch.setattr(adaptive_history, "inspect_files", delayed)
    dialog = ui.open_memory(owner)
    wait(dialog)
    h = dialog.history
    h.original.click()
    h.start.click()
    h.cancel.click()
    wait(dialog)
    assert h.result["cancelled"] and h.start.text() == "继续分析"
    h.start.click()
    wait(dialog)
    assert starts == [None, {"offset": 32}]
    h.start.click()
    dialog._clear()
    wait(dialog)
    assert not h.result and not dialog.rows
    h.original.click()
    h.start.click()
    dialog.close()
    assert h.stop.is_set()


def test_invalid_identity_and_cloud_consent(owner, monkeypatch):
    dialog = ui.open_memory(owner)
    wait(dialog)
    dialog.mode.setCurrentIndex(dialog.mode.findData("auto"))
    dialog.switches["cloud"].setChecked(True)
    monkeypatch.setattr(ui, "_confirm", lambda *_: False)
    dialog.save.click()
    assert not dialog.cfg["cloud"] and not dialog.waiting
    dialog.switches["cloud"].setChecked(False)
    dialog.switches["learn"].setChecked(False)
    dialog.profiles["streamer"].setText("S00")
    dialog.save.click()
    wait(dialog)
    assert "主播" in dialog.notice.text()
    assert dialog.cfg["learn"] and not dialog.cfg["streamer"]


def test_edit_scope_and_forget_one_vote(owner, monkeypatch):
    dialog = ui.open_memory(owner)
    wait(dialog)
    monkeypatch.setattr(ui, "_confirm", lambda *_: True)
    dialog.query.setText("十亿")
    dialog._search()
    wait(dialog)
    dialog.rules.selectRow(0)

    def accept(modal):
        if modal.windowTitle() == "修改记忆":
            for field in modal.findChildren(ui.QLineEdit):
                if field.text() == "冒险岛":
                    field.setText("另一个游戏")
        return QDialog.Accepted

    monkeypatch.setattr(QDialog, "exec", accept)
    dialog.actions["edit"].click()
    wait(dialog)
    assert dialog.rows[0]["scope"]["game"] == "另一个游戏"
    assert dialog.rows[0]["positive"] == 3
    dialog.rules.selectRow(0)
    dialog.actions["evidence"].click()
    wait(dialog)
    assert dialog.rows[0]["positive"] == 2


def test_corruption_recovery_requires_action(app, tmp_path, monkeypatch):
    path = tmp_path / "broken.sqlite3"
    path.write_bytes(b"broken memory" * 20)
    worker = Engine(path)
    monkeypatch.setattr(ui, "engine", lambda: worker)
    parent = QWidget()
    dialog = ui.open_memory(parent)
    try:
        wait(dialog)
        assert not dialog.cfg and not dialog.tabs.isEnabled() and dialog.repair.isEnabled()
        assert not list(tmp_path.glob("damaged-*"))
        monkeypatch.setattr(ui, "_confirm", lambda *_: True)
        dialog.repair.click()
        wait(dialog)
        assert list(tmp_path.glob("damaged-*")) and dialog.tabs.isEnabled()
        assert dialog.cfg["mode"] == "off"
    finally:
        dialog.close()
        parent.close()
        worker.close()
