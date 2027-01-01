"""The 「个人化识别」 page: switches, the list of samples and its buttons, on a store of the test's own. No model, no network."""
import json
import os
from pathlib import Path
import uuid

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

from twobyteasr.glossary import listen_intent as intent, listen_learning as learning, listen_learning_ui as page

ROOT = Path(__file__).resolve().parents[1]


def capture(widget, name):
    """A picture of the real window, when the run asks for evidence (not offscreen)."""
    if directory := os.getenv("TWOBYTEASR_UI_EVIDENCE"):
        assert QApplication.platformName() == "windows"
        assert QTest.qWaitForWindowExposed(widget, 1500)
        QTest.qWait(120)
        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        assert widget.grab().save(str(target / f"{name}.png"))


def decide(path, n, decision, edit_intent, original, replacement, start, span=None):
    ident = dict(sha256=f"{n:064d}", selection=dict(audio_stream=0))
    word = original[span[0]:span[1]] if span else original
    item = dict(id=f"listen:extra_tail:c{n}:{round(start * 1000)}:{word}", kind="extra_tail", cue_id=f"c{n}", text=original,
                span=list(span) if span else None, source_range=[start, start + .2], clock="source",
                media=dict(identity=ident), evidence=dict(primary=dict(model="qwen-x", version="1", text=original),
                                                          sound=dict(gain=-8., heard=.001), vad=dict(voiced=.02)))
    record = dict(decision_id=uuid.uuid4().hex, item_id=item["id"], cue_id=f"c{n}", decision=decision, edit_intent=edit_intent,
                  original_text=original, replacement_text=replacement, source_time=[start, start + .2], made_by="user",
                  made_at="2026-12-24T00:00:00Z")
    out = learning.record(record, item=item, context=dict(project_id=f"p{n}", media_identity=ident, language="zh",
                                                          primary_model="qwen-x", offer_terms=False), path=path)
    assert out["learned"], out
    return record


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def path(tmp_path):
    target = tmp_path / "listen.sqlite3"
    decide(target, 1, "confirm_extra", "ASR_INSERTION", "一定很漂亮这", "一定很漂亮", 2.7, (5, 6))
    decide(target, 1, "keep_spoken", "ASR_CORRECT_KEEP", "啊这", None, 26.7, (1, 2))
    decide(target, 2, "correct", "ASR_SUBSTITUTION", "打个异色血买", "打个异色血脉", 11.5)
    yield target
    learning.shutdown()


@pytest.fixture
def panel(app, path):
    host = QWidget()
    value = page.PersonalPanel(host, path=path)
    host.resize(1000, 620)
    value.resize(1000, 620)
    yield value
    host.close()
    host.deleteLater()


def cells(panel, column):
    return [panel.table.item(i, column).text() for i in range(panel.table.rowCount())]


def test_the_page_says_what_was_learned_and_what_the_small_model_may_claim(panel):
    assert panel.counts.text() == "已确认多字 1 处 · 确认有说 1 处 · 可用样本 3 条（带声音测量 2 条）· 来自 2 份录音"
    assert panel.shadow.text().startswith("影子模型：数据不足，不估计也不影响任何结果（需要 40 条")
    assert sorted(cells(panel, 1)) == ["改正", "确实有说", "确认多字"]
    assert sorted(cells(panel, 2)) == ["识别多字", "识别正确", "识别错字"]
    assert set(cells(panel, 7)) == {"可用"} and "打个异色血脉" in cells(panel, 5)
    defaults = {key: box.isChecked() for key, box in panel.switches.items()}
    assert defaults == dict(enabled=True, explicit_only=True, recommend_from_edits=False, use_streamer=False,
                            suggestions_only=True, auto_apply=False, keep_audio=False, shadow_mode=True)
    # Nothing is silently active; all four opt-ins have their own behaviour now.
    assert all(box.isEnabled() for box in panel.switches.values())
    assert not panel.disable.isEnabled() and panel.undo.isEnabled()
    panel.window().show()
    capture(panel.window(), "personal-panel")


def test_explicit_confirmation_and_one_way_safety_interlock(panel, path, monkeypatch):
    boxes = panel.switches
    for key in ('recommend_from_edits', 'use_streamer', 'keep_audio'):
        boxes[key].click()
    monkeypatch.setattr(panel, '_ask', lambda message: False)
    boxes['auto_apply'].click()
    assert not boxes['auto_apply'].isChecked() and boxes['suggestions_only'].isChecked()
    panel.save.click()
    cfg = learning.settings(path)
    assert not cfg['auto_apply'] and cfg['keep_audio'] and cfg['use_streamer'] and cfg['recommend_from_edits']
    boxes['auto_apply'].setChecked(True)     # a restored flag or programmatic check is not consent
    boxes['suggestions_only'].setChecked(False)
    panel.save.click()
    assert not learning.settings(path)['auto_apply']
    monkeypatch.setattr(panel, '_ask', lambda message: True)
    boxes['auto_apply'].click()
    panel.save.click()
    cfg = learning.settings(path)
    assert cfg['auto_apply'] and not cfg['suggestions_only']
    boxes['suggestions_only'].click()
    panel.save.click()
    assert not learning.settings(path)['auto_apply']
    boxes['auto_apply'].click()
    boxes['enabled'].click()
    panel.save.click()
    assert not learning.settings(path)['auto_apply'] and not boxes['auto_apply'].isEnabled()


def test_switches_are_saved_and_read_back(panel, path):
    learning.configure(dict(use_streamer=True), path=path)   # set elsewhere (a later screen): the page shows it and keeps it
    panel.reload()
    assert panel.switches["use_streamer"].isChecked()
    panel.switches["enabled"].setChecked(False)
    panel.switches["explicit_only"].setChecked(False)
    panel.save.click()
    assert panel.notice.text() == "个人化设置已保存。"
    saved = learning.settings(path)
    assert (saved["enabled"], saved["explicit_only"], saved["use_streamer"], saved["keep_audio"], saved["auto_apply"]) == (
        False, False, True, False, False)
    assert not learning.reader(dict(language="zh"), path=path).active      # one switch and recognition reads nothing
    again = page.PersonalPanel(None, path=path)
    assert not again.switches["enabled"].isChecked() and again.switches["use_streamer"].isChecked()
    again.deleteLater()


def test_samples_can_be_switched_off_deleted_undone_and_cleared(panel, path, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    row = cells(panel, 1).index("确认多字")
    panel.table.selectRow(row)
    assert panel.disable.isEnabled()
    panel.disable.click()
    assert cells(panel, 7)[cells(panel, 1).index("确认多字")] == "已停用" and learning.stats(path=path)["confirmed_errors"] == 0
    panel.table.selectRow(cells(panel, 1).index("确认多字"))
    panel.enable.click()
    assert learning.stats(path=path)["confirmed_errors"] == 1
    panel.undo.click()                                         # takes back the newest answer, not the re-enabling
    assert panel.notice.text() == "已撤销最近一次学习。" and learning.stats(path=path)["confirmed_errors"] == 1
    assert cells(panel, 7)[cells(panel, 1).index("改正")] == "已失效"
    panel.table.selectRow(cells(panel, 1).index("改正"))
    panel.delete.click()
    assert "删除所选的 1 条样本" in asked[-1] and "改正" not in cells(panel, 1)
    panel._clear()
    assert "清空智能听校学到的全部样本" in asked[-1]
    assert panel.table.rowCount() == 0 and learning.stats(path=path)["samples"] == 0
    assert panel.notice.text().startswith("已清空") and not panel.undo.isEnabled()


def test_export_and_import_through_the_page(panel, path, tmp_path, monkeypatch):
    file = tmp_path / "out.jsonl"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(file), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(file), ""))
    panel._export()
    assert panel.notice.text().startswith("已导出 3 条样本") and len(file.read_text("utf-8").splitlines()) == 4
    learning.clear(path=path)
    panel._import()
    assert panel.notice.text().startswith("新增 3 条，更新 0 条，跳过 0 条") and panel.table.rowCount() == 3
    file.write_text('{"format":"other"}\n', "utf-8")
    panel._import()
    assert panel.notice.text() == "没有导入：这不是听校学习样本的导出文件。"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    panel._import()                                            # cancelled: nothing happens
    assert panel.table.rowCount() == 3


def test_the_page_tells_imported_answers_from_the_persons_own(panel, path, tmp_path, monkeypatch):
    file = tmp_path / "out.jsonl"
    learning.export(file, path=path)
    learning.delete_sample(next(r["id"] for r in panel.samples if r["decision"] == "confirm_extra"), path=path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(file), ""))
    panel._import()
    assert sorted(cells(panel, 1)) == ["改正", "确实有说", "确认多字（导入）"]
    assert panel.notice.text().startswith("新增 1 条，更新 0 条，跳过 0 条")
    assert panel.notice.text().endswith("另有 2 处你在这台电脑上已经决定过，保留你自己的。")


def test_a_store_that_cannot_be_read_is_said_plainly(app, tmp_path):
    broken = tmp_path / "broken.sqlite3"
    broken.write_bytes(b"not a database" * 100)
    panel = page.PersonalPanel(None, path=broken)
    assert panel.counts.text().startswith("学习样本库打不开。为了不误删，识别时会保留所有被怀疑的字。") and panel.table.rowCount() == 0
    panel.clear_all()
    assert panel.notice.text().startswith("没有清空")
    panel.deleteLater()
    learning.shutdown()


def test_the_page_is_a_tab_of_the_memory_window_and_clearing_there_reaches_both(app, tmp_path, monkeypatch):
    from twobyteasr.glossary import adaptive_ui as ui
    from twobyteasr.glossary.adaptive_service import Engine
    from tests.test_adaptive_ui import wait
    worker = Engine(tmp_path / "memory.sqlite3")
    monkeypatch.setattr(ui, "engine", lambda: worker)
    own = learning.path_for_samples()
    assert Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() in own.resolve().parents
    learning.shutdown()
    for suffix in ("", "-wal", "-shm"):
        Path(str(own) + suffix).unlink(missing_ok=True)
    decide(None, 1, "keep_spoken", "ASR_CORRECT_KEEP", "啊这", None, 26.7, (1, 2))
    owner = QWidget()
    try:
        dialog = ui.open_memory(owner)
        wait(dialog)
        titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
        assert titles[-1] == "个人化识别" and dialog.personal.table.rowCount() == 1
        dialog.tabs.setCurrentWidget(dialog.personal)
        capture(dialog, "memory-window-personal-tab")
        monkeypatch.setattr(ui, "_confirm", lambda *a: True)
        dialog._clear()
        wait(dialog)
        assert learning.stats()["samples"] == 0 and dialog.personal.table.rowCount() == 0
    finally:
        if getattr(owner, "_adaptive_memory_dialog", None):
            owner._adaptive_memory_dialog.close()
        owner.close()
        owner.deleteLater()
        worker.close()
        learning.shutdown()
        QTest.qWait(20)


def test_every_text_of_the_feature_has_english_and_japanese():
    import ast
    wanted = set(page.SWITCHES.values()) | set(page.HINTS.values()) | set(intent.REASONS.values())
    wanted |= set(intent.DECISION_LABELS.values()) | set(intent.INTENT_LABELS.values())
    for name in ("listen_learning.py", "listen_learning_ui.py", "listen_samples.py", "listen_suggestions.py"):
        tree = ast.parse((ROOT / "twobyteasr" / "glossary" / name).read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                called = getattr(node.func, "id", getattr(node.func, "attr", ""))
                if called in ("tr", "_button", "_label", "QLabel", "Newer", "Damaged", "FileNotFoundError") or (
                        called == "ValueError" and name == "listen_samples.py"):
                    wanted.add(node.args[0].value)
            if isinstance(node, ast.Dict) and name == "listen_learning_ui.py":      # the table's headings
                wanted |= {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    wanted = {text for text in wanted if any("一" <= c <= "鿿" for c in text)}
    wanted |= set(learning._FRESH_REFUSED.values()) | {"个人化识别", "清空记忆、证据、应用记录、学习设置和智能听校的学习样本，并关闭学习？此操作无法撤销，工程与正式术语会保留。"}
    assert len(wanted) > 100
    for language in ("en", "ja"):
        table = json.loads((ROOT / "twobyteasr" / "locales" / f"{language}.json").read_text("utf-8"))
        assert sorted(wanted - set(table)) == [], language


def test_the_page_counts_how_often_the_shadow_suggestions_matched(panel, path):
    assert "影子提示" not in panel.shadow.text()
    start = learning.stats(path=path)["suggestions"]["similar"]["made"]
    assert start == 0
    for n in (3, 4):
        decide(path, n, "confirm_extra", "ASR_INSERTION", "一定很漂亮这", "一定很漂亮", 2.7, (5, 6))
    ident = dict(sha256=f"{8:064d}", selection=dict(audio_stream=0))
    item = dict(id="listen:extra_tail:c8:2700:这", kind="extra_tail", cue_id="c8", text="一定很漂亮这", span=[5, 6],
                source_range=[2.7, 2.9], clock="source", media=dict(identity=ident), evidence={})
    learning.advise([item], dict(project_id="p8", media_identity=ident, language="zh"), path=path)
    decide(path, 8, "confirm_extra", "ASR_INSERTION", "一定很漂亮这", "一定很漂亮", 2.7, (5, 6))
    panel.reload()
    assert "类似案例提示过 1 处，之后你决定了 1 处，1 处和提示一样" in panel.shadow.text()
    assert "还不到 20 处，看不出准不准。" in panel.shadow.text() and "%" not in panel.shadow.text()
    panel.window().show()
    capture(panel.window(), "personal-panel-shadow")


def test_shadow_mode_is_a_switch_of_its_own(panel, path):
    assert panel.switches["shadow_mode"].isEnabled() and panel.switches["shadow_mode"].isChecked()
    panel.switches["shadow_mode"].setChecked(False)
    panel.save.click()
    assert learning.settings(path)["shadow_mode"] is False and learning.settings(path)["enabled"] is True


def test_the_hint_is_on_the_line_under_the_picture_and_in_the_details(app, tmp_path, monkeypatch):
    """One sentence more in the listen bar, in the real workbench page; the caption and the buttons stay as they were."""
    from tests import test_listen_check_ui as bar
    from twobyteasr.studio import listen_check_widgets as parts
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(bar.ui, "make_player", bar.FakePlayer)
    bar.ui.save_options(dict(bar.ui.DEFAULTS))
    store = bar.Learning()
    known = next(i for i in bar.lc.build(bar.sample()).items if i["cue_id"] == "c0")
    hint = "类似的地方你听过 4 次：3 次是多字，1 次确实说了"
    store.advice = {known["id"]: dict(rank_delta=.2, protect=False, basis=[], shadow=None, known=None, codes=[], hints=[hint])}
    monkeypatch.setattr(bar.cmd, "_learning", lambda: store)
    studio = bar.SubtitleStudioPage()
    try:
        monkeypatch.setattr(studio.video, "load", lambda *_a, **_k: None)
        monkeypatch.setattr(studio, "_generate_waveform", lambda *_a, **_k: None)
        studio.resize(1600, 950)
        studio.show()
        studio.open_project(bar.save_project(bar.sample(), tmp_path / "listen.2byteproj"))
        app.processEvents()
        control, _view = bar.enter(studio)
        item = bar.go(control, "c0")
        assert control.strip.reason.text().endswith(" · " + hint) and hint in parts.detail_html(item)
        assert bar.text(studio, "c0") == bar.LINES[0]
        bar.go(control, "c1")
        assert "类似的地方" not in control.strip.reason.text()
    finally:
        studio.close_page()
