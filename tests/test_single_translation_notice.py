"""Single retranslation must not equate an in-memory change with durable recovery."""
from types import SimpleNamespace
from pathlib import Path
from PySide6.QtCore import QEvent

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio.translation_actions import retranslate_cue
from twobyteasr.studio.studio_widgets import StudioStatusLabel
from twobyteasr.subtitle_rules import subtitle_translation as tr, translation_jobs as jobs


@pytest.fixture
def controls():
    app = QApplication.instance() or QApplication([])
    label, stack = StudioStatusLabel(), QUndoStack()
    try:
        yield label, stack
    finally:
        stack.clear()
        label.deleteLater()
        stack.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.mark.parametrize("case", ["normal", "lost", "marker", "manual", "twin", "refused", "saved", "save_failed"])
def test_single_translation_notice(case, monkeypatch, tmp_path, controls):
    monkeypatch.setattr(jobs, "folder", lambda: tmp_path / "receipts")
    original = SubtitleProject(StudioMedia("", duration_ms=4000), cues=[StudioCue("c0", 100, 1300, "Welcome home.")])
    original.generation_metadata["language"] = {"code": "en"}
    path = save_project(original, tmp_path / "a.2byteproj")
    twin_path = tmp_path / "b.2byteproj"
    twin_path.write_bytes(path.read_bytes())
    p, twin = load_project(path), load_project(twin_path)
    assert p.project_id == twin.project_id
    label, stack = controls
    page = SimpleNamespace(project=p, project_path=path, undo_stack=stack, save_state=label)
    calls = []

    class Fake:
        provider_id = "fixture"
        model = "fixed"

        def structured_complete(self, *args, **kwargs):
            calls.append(1)
            return {"items": [{"id": "c0", "source_head": "Welcom", "translation": "歡迎回家"}]}

    def text(project):
        return tr.read_records(project).get("c0", {}).get("text")

    class Delivery:
        def push(self, command):
            if case == "refused":
                raise RuntimeError("synthetic refusal")
            stack.push(command)

    page.undo_stack = Delivery()
    real_line = jobs.TranslationJob._line

    def fail_line(self, kind, **fields):
        lost = case in {"lost", "saved", "save_failed"} and kind in {"back", "checked", "written"}
        if lost or (case == "marker" and kind == "written"):
            self.error = "synthetic journal failure"
            return False
        return real_line(self, kind, **fields)

    real_open = Path.open

    def fail_rescue(file, *args, **kw):
        if file.parent == jobs.folder() and file.suffix == ".partial":
            raise OSError(28, "synthetic disk full")
        return real_open(file, *args, **kw)

    from twobyteasr.studio import translation_actions as actions
    deliver = actions._apply_single_retranslation

    def before_delivery(*args, **kw):
        if case == "manual":
            tr.set_manual(p, "c0", "人工保留", target="zh-Hans")
        if case == "twin":
            page.project, page.project_path = twin, twin_path
            label.setText("other project")
        return deliver(*args, **kw)

    with monkeypatch.context() as fault:
        fault.setattr(jobs.TranslationJob, "_line", fail_line)
        fault.setattr(Path, "open", fail_rescue)
        fault.setattr(actions, "_apply_single_retranslation", before_delivery)
        applied = retranslate_cue(page, "c0", provider=Fake(), sync=True)
    assert calls == [1] and not text(twin), label.text()
    assert label.text() == label.toolTip() == label.accessibleName()
    if case in {"refused", "manual", "twin"}:
        assert not applied and stack.count() == 0
        if case == "manual":
            assert text(p) == "人工保留" and "没有覆盖" in label.text()
        elif case == "twin":
            assert not text(p) and label.text() == "other project"
        else:
            assert not text(p) and "synthetic refusal" in label.text()
        return
    assert applied and text(p) == "歡迎回家" and stack.count() == 1
    if case == "normal":
        assert "已重翻此句" in label.text() and "暂勿重发" not in label.text()
        stack.undo()
        assert not text(p)
        stack.redo()
        assert text(p) == "歡迎回家" and calls == [1]
        return
    assert label.text().startswith("先保存，暂勿重发")
    assert "保存失败请另存" in label.text()
    assert ("回复已有记录" in label.text()) == (case == "marker")
    assert ("重开后可能无法取回" in label.text()) == (case != "marker")
    if case == "saved":
        save_project(p, path)
        assert text(load_project(path)) == "歡迎回家" and calls == [1]
        return
    if case == "save_failed":
        def refuse_save(*a, **kw):
            raise OSError(28, "synthetic project save failure")
        with monkeypatch.context() as fault:
            fault.setattr("twobyteasr.projects.studio_project._atomic_json_write", refuse_save)
            with pytest.raises(OSError):
                save_project(p, path)
        assert text(p) == "歡迎回家" and path.read_bytes() == twin_path.read_bytes()
    reopened = load_project(path)
    assert not text(reopened)
    page.project = reopened
    again = retranslate_cue(page, "c0", provider=Fake(), sync=True)
    assert calls == [1] and again == (case == "marker")
    if again:
        assert text(reopened) == "歡迎回家" and "暂勿重发" not in label.text()
    else:
        assert not text(reopened) and "阻止重复发送" in label.text()
