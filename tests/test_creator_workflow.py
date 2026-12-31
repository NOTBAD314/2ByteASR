from PySide6.QtWidgets import QApplication, QMainWindow
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


def episode(key):
    return SubtitleProject(project_id=key, media=StudioMedia("sample.mp4", duration_ms=8000),
        cues=[StudioCue("a", 500, 1800, "小林在左边"), StudioCue("b", 2100, 3200, "小林也来了")])


import sqlite3
import time
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def wait_for(condition):
    end = time.monotonic() + 28
    while not condition() and time.monotonic() < end:
        QTest.qWait(15)
    assert condition()


def click(button):
    assert button.isEnabled(), button.text()
    QTest.mouseClick(button, Qt.LeftButton)
    QTest.qWait(50)


def open_memory(dialog):
    click(dialog.creator_button)
    memory = dialog.creator_review
    assert memory.isVisible()
    return memory


def bind(memory, name):
    memory.series.setText(name)
    click(memory.refresh)
    assert memory.db.series_for(memory.project) == name, memory.status.text()


def choose_first(m):
    assert m.results.count() == 1, (m.source.text(), m.status.text(), m.results.count())
    m.results.item(0).setCheckState(Qt.Checked)
    click(m.apply)


def preferences(page, capture):
    from twobyteasr.studio import studio_cut_flow as cuts
    from twobyteasr.studio.creator_review import storage
    from twobyteasr.projects.document_read import read_cues
    page.select_cue("a")
    page._show_context_panel()
    page.context_drawer.setCurrentIndex(next(i for i in range(page.context_drawer.count())
                                              if page.context_drawer.tabText(i) == "样式"))
    QTest.qWait(300)
    combo = page.style_preset
    index = combo.findData("game")
    assert index >= 0
    combo.setCurrentIndex(index)
    combo.activated.emit(index)
    QTest.qWait(300)
    from twobyteasr.caption_style.style_presets import StylePresetStore
    from twobyteasr.caption_style.scoped_style import effective_layer_style
    expected = StylePresetStore().load_patch("game")["font_size"]
    def font_size():
        return effective_layer_style(page.project, read_cues(page.project)[0], "original").font_size
    actual = read_cues(page.project)[0].style_id
    assert font_size() == expected
    print("STYLE", combo.currentData(), actual, expected, flush=True)
    capture("style-chosen", page)
    page.creator_style_action.trigger()
    m = page.creator_review
    assert m.pending.target == "game", m.source.text()
    click(m.remember)
    click(m.cancel)
    page.undo_stack.undo()
    QTest.qWait(300)
    page.select_cue("a")
    print("STYLE UNDO", combo.currentData(), read_cues(page.project)[0].style_id, flush=True)
    assert combo.currentData() != "game"
    page.creator_style_action.trigger()
    capture("style", page.creator_review)
    choose_first(page.creator_review)
    assert combo.currentData() == "game"
    assert read_cues(page.project)[0].style_id == actual and font_size() == expected
    page.undo_stack.undo()
    QTest.qWait(250)
    page.context_drawer.setCurrentIndex(page.highlight_tab_index)
    panel = page.highlight_panel.cut_panel
    click(page.highlight_panel.rough_tab_button)
    QTest.qWait(250)
    cuts.refresh(page)
    print("CANDIDATES", panel.list.rows, flush=True)
    assert panel.list.rows
    panel.list.look_at(0, tell=False)
    capture("candidate", page)
    QTest.keyClick(panel.list, Qt.Key_Return)
    QTest.qWait(250)
    assert not panel.list.current_row().cut
    m = open_memory(panel)
    click(m.remember)
    click(m.cancel)
    page.undo_stack.undo()
    QTest.qWait(250)
    assert panel.list.current_row().cut
    m = open_memory(panel)
    capture("cut", m)
    choose_first(m)
    assert not panel.list.current_row().cut
    page.undo_stack.undo()
    assert panel.list.current_row().cut
    print("CUT UNDO", panel.list.current_row(), flush=True)
    click(page.studio_render_button)
    wait_for(lambda: page.export_workspace and hasattr(page.export_workspace, "preset"))
    w = page.export_workspace
    combo = w.preset
    assert combo.findData("high") >= 0
    combo.setCurrentIndex(combo.findData("high"))
    w.creator_export_action.trigger()
    click(w.creator_review.remember)
    click(w.creator_review.cancel)
    combo.setCurrentIndex(combo.findData("recommended"))
    w.creator_export_action.trigger()
    capture("export", w.creator_review)
    choose_first(w.creator_review)
    assert combo.currentData() == "high"
    assert w.quality_value.value() == w._preset_payload("high")["quality"]
    capture("export-applied", w)
    print("EXPORT", combo.currentText(), w.quality_value.value(), flush=True)
    page._close_export_workspace()
    assert {item.kind for _, item in storage().inventory()} == {"cut", "style", "export"}


def test_studio_flow(tmp_path):
    import os
    import sys
    import traceback
    errors = []
    previous = sys.excepthook
    def report(kind, exc, tb):
        errors.append("".join(traceback.format_exception(kind, exc, tb)))
        previous(kind, exc, tb)
    def capture(name, widget):
        print("VIEW", name, flush=True)
        if os.getenv("CREATOR_WINDOW_LOG"):
            from pathlib import Path
            import psutil
            import json
            output = Path(os.environ["CREATOR_WINDOW_LOG"])
            assert output == Path(os.environ["TWOBYTE_UNIFIED_HOME"])
            assert QApplication.platformName() == "windows"
            QTest.qWait(240)
            window = widget.window()
            assert window.isVisible() and window.windowHandle().isExposed()
            image = window.screen().grabWindow(int(window.winId())).toImage()
            assert not image.isNull()
            colors = {image.pixelColor(x, y).rgb() for y in range(4, image.height(), 9)
                      for x in range(4, image.width(), 9)}
            assert len(colors) > 12
            assert image.save(str(output / (name + ".png")))
            children = []
            for proc in psutil.Process().children(recursive=True):
                try:
                    if not proc.is_running():
                        continue
                    env = proc.environ()
                    roots = {key: env[key] for key in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP",
                             "TMP", "2BYTEASR_USER_DATA_ROOT", "TWOBYTE_UNIFIED_HOME", "TWOBYTEASR_TEST_ROOT")}
                    assert all(Path(path).resolve().is_relative_to(output) for path in roots.values())
                    children.append(dict(pid=proc.pid, exe=proc.name(), roots=roots))
                except psutil.NoSuchProcess:
                    continue
            assert any(c["exe"] == "twobyte-document.exe" for c in children)
            with (output / "windows.jsonl").open("a", encoding="utf8") as stream:
                print(json.dumps(dict(view=name, pixels=[image.width(),image.height()], colors=len(colors),
                                      children=children), ensure_ascii=False), file=stream)
    sys.excepthook = report
    try:
        exercise(tmp_path, capture)
    finally:
        from twobyteasr.system.resident_worker import close_shared_worker
        close_shared_worker()
        sys.excepthook = previous
    assert not errors, errors


def exercise(tmp_path, capture):
    import os
    import subprocess
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.studio.ai_rough_cut import set_cue_cut_mark
    movie = tmp_path / "silent.mp4"
    subprocess.run([os.environ.get("TWOBYTEASR_FFMPEG", "ffmpeg"), "-nostdin", "-v", "error",
        "-f", "lavfi", "-i", "color=c=teal:size=320x180:rate=25:duration=8", "-f", "lavfi",
        "-i", "anullsrc=d=8:r=48000:cl=stereo", "-c:v", "libx264", "-threads", "2",
        "-preset", "ultrafast", "-g", "25", "-c:a", "aac", str(movie)], check=True, timeout=15)
    def make(key):
        project = episode(key)
        project.media.path = str(movie)
        if key == "one":
            project.cues[1].text = "小陈也来了"
        else:
            project.cues.append(StudioCue("c", 4000, 5200, "另一位小林"))
        set_cue_cut_mark(project, "b", marked=True)
        return save_project(project, tmp_path / (key + ".2byteproj"))
    first, second = make("one"), make("two")
    def load(path):
        ready = []
        page.open_project(path, on_ready=lambda: ready.append(True))
        wait_for(lambda: ready and page.project)
        QTest.qWait(1600)
        if os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
            assert attached(page.project) and not attached(page.project).broken
        print("OPEN", page.project.project_id, flush=True)
    from twobyteasr.studio.creator_review import storage
    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    page = SubtitleStudioPage()
    page.audio_engine.set_output_suppressed(True)
    window.setCentralWidget(page)
    window.resize(1440, 900)
    window.show()
    window.activateWindow()
    try:
        load(first)
        capture("workbench", window)
        click(page.studio_find_replace_button)
        dialog = page._prepare_find_dialog()
        wait_for(lambda: dialog.isVisible())
        assert dialog.creator_button.text() == "创作者记忆"
        QTest.qWait(500)
        click(dialog.more_options_button)
        click(dialog.project_entity_box)
        dialog.find_edit.setText("小林")
        dialog.replace_edit.setText("晓琳")
        dialog._do_preview()
        wait_for(lambda: not dialog._search_pending)
        assert dialog._preview_hits, dialog.status_label.text()
        QTest.qWait(350)
        print("READY", dialog.isVisible(), dialog.project_entity_box.isChecked(),
              dialog.replace_edit.text(), dialog._preview_binding.matches(page.project), len(dialog._checked_hits()),
              dialog.all_button.size(), dialog.all_button.isVisible(), flush=True)
        assert dialog._preview_binding.matches(page.project)
        dialog._apply_extras(dialog._checked_hits())
        assert dialog._preview_binding.matches(page.project), "receipt invalidated snapshot"
        dialog.all_button.clicked.connect(lambda: print("CLICKED", dialog.status_label.text(), flush=True))
        capture("edit", dialog)
        click(dialog.all_button)
        QTest.qWait(500)
        from twobyteasr.projects.document_read import read_cues
        print("APPLY", [c.text for c in read_cues(page.project)], dialog.status_label.text(),
              getattr(page, "_last_text_edit_result", None), flush=True)
        assert [c.text for c in read_cues(page.project)] == ["晓琳在左边", "小陈也来了"]
        assert not storage().inventory()
        m = open_memory(dialog)
        if not m.active:
            click(m.toggle)
        bind(m, "访谈")
        assert m.pending and m.pending.kind == "name", m.status.text()
        click(m.cancel)
        assert not storage().inventory()
        m = open_memory(dialog)
        capture("consent", m)
        click(m.remember)
        assert len(storage().inventory()) == 1, m.status.text()
        capture("remembered", m)
        click(m.cancel)
        dialog.reject()
        page.undo_stack.undo()
        QTest.qWait(300)
        load(second)
        click(page.studio_find_replace_button)
        m = open_memory(dialog)
        bind(m, "其他")
        assert not m.results.count()
        capture("other-series", m)
        bind(m, "访谈")
        assert m.results.count() == 3, m.status.text()
        assert not m.checked() and not m.apply.isEnabled()
        capture("preview", m)
        for index in range(2):
            m.results.item(index).setCheckState(Qt.Checked)
        capture("selected", m)
        click(m.apply)
        print("ADOPT", [c.text for c in read_cues(page.project)], flush=True)
        capture("adopt", window)
        assert [c.text for c in read_cues(page.project)] == ["晓琳在左边", "晓琳也来了", "另一位小林"]
        page.undo_stack.undo()
        assert [c.text for c in read_cues(page.project)] == ["小林在左边", "小林也来了", "另一位小林"]
        capture("undo", window)
        m = open_memory(dialog)
        click(m.toggle)
        assert not storage().enabled and m.results.count() == 0
        capture("disabled", m)
        click(m.manage)
        m.results.item(0).setCheckState(Qt.Checked)
        capture("inventory", m)
        click(m.forget)
        capture("forgotten", m)
        assert not storage().inventory()
        click(m.toggle)
        click(m.cancel)
        dialog.reject()
        preferences(page, capture)
    finally:
        page.close_page()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_sqlite_abort_is_atomic(tmp_path):
    from twobyteasr.glossary.creator_memory import CreatorMemory, Choice
    db = CreatorMemory(tmp_path)
    db.set_enabled(True)
    with sqlite3.connect(db.path) as conn:
        conn.execute("CREATE TRIGGER interrupt BEFORE UPDATE ON consent BEGIN SELECT RAISE(ABORT,'interrupted'); END")
    with pytest.raises(sqlite3.IntegrityError):
        db.record(Choice("correction", "小林", "晓琳", "p1", "a"), origin="user_edit", decision="remember")
    with pytest.raises(sqlite3.IntegrityError):
        db.bind_series(episode("p1"), "访谈")
    assert not CreatorMemory(tmp_path).inventory()
    assert not db.series_for(episode("p1"))
