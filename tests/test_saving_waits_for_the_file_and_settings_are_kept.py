"""正式存檔要等檔案真的寫好（或說出失敗），使用者改過的設定要一個不少地留下來。"""
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QPushButton, QWidget

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_editor_draft_file_is_never_lost_or_revived import drafts, page, saved, target  # noqa: F401  (fixture)
from twobyteasr.projects import editor_recovery
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.projects.studio_save import capture_manual_save, persist_with_progress
from twobyteasr.storage import settings as store


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window():
    made = QWidget()
    made.show()
    yield made
    made.close()
    made.deleteLater()


def film(text="一句"):
    return SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 900, text)])


def dialogs():
    return [widget for widget in QApplication.topLevelWidgets() if widget.objectName() == "studioManualSaveProgress" and widget.isVisible()]


# ---- 「正在儲存」視窗 --------------------------------------------------------------------------------------------

def test_the_window_stays_until_the_file_is_really_written(window, tmp_path):
    """寫檔慢的時候：介面還在動、「正在儲存」一直在、按關閉沒有用；寫好才回來，之後視窗又能關。"""
    seen, target = [], tmp_path / "慢.2byteproj"
    release = threading.Event()

    def slow(project, path):
        assert release.wait(20), "介面沒有繼續動，寫檔等不到放行"
        return save_project(project, path)

    def look():
        shown = dialogs()
        window.close()
        for dialog in shown:
            dialog.close()
        seen.append((len(shown), window.isVisible(), target.exists()))
        if len(seen) >= 3:
            release.set()
        else:
            QTimer.singleShot(20, look)

    QTimer.singleShot(50, look)
    saved = persist_with_progress(window, capture_manual_save(window, film(), 1), target, save_project_fn=slow)
    assert saved == target and [cue.text for cue in load_project(target).cues] == ["一句"]
    assert seen[:3] == [(1, True, False)] * 3
    assert dialogs() == [] and window.isVisible()
    assert window.close() and not window.isVisible(), "存完就要能關"


@pytest.mark.parametrize("wrong, expected", [(OSError(28, "磁碟滿了"), OSError), (ValueError("格式不對"), ValueError), (SystemExit(3), RuntimeError)])
def test_a_failed_save_is_never_reported_as_saved(window, tmp_path, wrong, expected):
    def broken(_project, _path):
        raise wrong

    with pytest.raises(expected) as told:
        persist_with_progress(window, capture_manual_save(window, film(), 1), tmp_path / "失敗.2byteproj", save_project_fn=broken)
    assert told.value is wrong or told.value.__cause__ is wrong
    assert dialogs() == [] and list(tmp_path.iterdir()) == []
    assert window.close() and not window.isVisible()


@pytest.mark.parametrize("how", ["thread", "lock"])
def test_the_formal_file_is_written_after_an_automatic_save_that_is_still_running(window, tmp_path, how):
    """自動存檔還在寫時按下存檔：要等它寫完再寫正式檔，不然較舊的內容會比較新。"""
    order, target = [], tmp_path / "正式.2byteproj"
    window._autosave_write_lock = threading.Lock()
    started = threading.Event()

    def automatic():
        with window._autosave_write_lock if how == "lock" else threading.Lock():
            started.set()
            time.sleep(.4)
            order.append("automatic")

    running = threading.Thread(target=automatic)
    if how == "thread":
        window._autosave_thread = running
    running.start()
    assert started.wait(10)

    def formal(project, path):
        order.append("formal")
        return save_project(project, path)

    persist_with_progress(window, capture_manual_save(window, film(), 1), target, save_project_fn=formal)
    running.join()
    assert order == ["automatic", "formal"] and target.is_file()


def test_the_ordinary_way_writes_the_same_file(window, tmp_path):
    from twobyteasr.projects import studio_save
    started = time.monotonic()
    saved = persist_with_progress(window, capture_manual_save(window, film("新的"), 7), tmp_path / "一般.2byteproj")
    assert saved == tmp_path / "一般.2byteproj" and [cue.text for cue in load_project(saved).cues] == ["新的"]
    assert time.monotonic() - started < 30 and dialogs() == []
    assert studio_save.persist_with_progress is persist_with_progress


# ---- 設定 --------------------------------------------------------------------------------------------------------

CHANGED = {
    "cache": {"force_refresh_polish": True, "force_refresh_group": True},
    "performance": {"render_cache": False, "render_cache_auto": True, "render_cache_profile": "full", "replay_mib": 2048, "render_cache_gib": 9, "cloud_batch_workers": 2},
    "subtitle_language": {"auto_language_repair": False, "language_backup_review": True, "strict_language": False, "repair_max_requests": 0,
                          "repair_max_audio_seconds": 0, "repair_max_elapsed_seconds": 90, "repair_max_cost_cents": 50},
    "ui": {"language": "en", "reduce_motion": True, "recognition_pairing": "steady"},
}


def test_every_changed_setting_is_still_there_after_a_restart(tmp_path):
    """存檔、重開：改過的值一個都不能變回預設，也不能被說成無效。"""
    settings, _path, _notes = store.load_runtime_settings(tmp_path)
    for section, values in CHANGED.items():
        settings[section].update(values)
    _kept, path, warnings = store.save_runtime_settings(settings, tmp_path)
    assert warnings == []
    again, _path, notes = store.load_runtime_settings(tmp_path)
    assert notes == []
    assert {section: {key: again[section].get(key) for key in values} for section, values in CHANGED.items()} == CHANGED
    assert json.loads(open(path, encoding="utf8").read())["schema_version"] == 1


@pytest.mark.parametrize("section, key, choices", [
    ("subtitle_language", "output", ("original", "translation", "bilingual")),
    ("subtitle_language", "chinese_script", ("zh-Hans", "zh-Hant")),
    ("quality", "dialogue_coverage_mode", ("all_dialogue", "host_priority", "host_only")),
    ("models", "primary_asr_backend", ("moss", "firered", "qwen_local", "whisper_turbo", "sensevoice", "paraformer", "api", "none")),
    ("models", "ai_design_vision_mode", ("auto", "off", "on"))])
def test_every_choice_that_is_offered_can_be_kept(tmp_path, section, key, choices):
    kept = {}
    section = next(name for name, values in store.DEFAULT_SETTINGS.items() if isinstance(values, dict) and key in values) if section == "quality" else section
    for choice in choices:
        settings, _path, _notes = store.load_runtime_settings(tmp_path)
        settings[section][key] = choice
        store.save_runtime_settings(settings, tmp_path)
        kept[choice] = store.load_runtime_settings(tmp_path)[0][section][key]
    assert kept == {choice: choice for choice in choices}


def test_a_blank_answer_does_not_replace_a_real_default(tmp_path):
    defaults = store.load_runtime_settings(tmp_path)[0]
    wrong = json.loads(json.dumps(defaults))
    wrong["subtitle_language"]["repair_profile"] = "   "
    wrong["subtitle_language"]["repair_max_requests"] = -1
    wrong["performance"]["render_cache"] = "yes"
    kept, _path, warnings = store.save_runtime_settings(wrong, tmp_path)
    assert kept == defaults and len(warnings) == 3


def test_an_old_settings_file_next_to_the_program_is_brought_over_once(tmp_path, monkeypatch):
    """舊版把設定放在程式旁邊：第一次啟動搬過來，舊的留著；已經有新設定就不再蓋掉。"""
    old, new = tmp_path / "程式" / store.SETTINGS_FILENAME, tmp_path / "使用者" / store.SETTINGS_FILENAME
    old.parent.mkdir()
    settings = store.load_runtime_settings(tmp_path / "空的")[0]
    settings["ui"]["language"] = "en"
    old.write_text(json.dumps(settings), encoding="utf8")
    monkeypatch.setattr(store, "_legacy_settings_candidates", lambda: [tmp_path / "沒有這個檔.json", old])
    monkeypatch.setattr(store, "stable_settings_root", lambda: new.parent)
    loaded, path, _notes = store.load_runtime_settings()
    assert loaded["ui"]["language"] == "en" and path == str(new) and old.is_file()
    settings["ui"]["language"] = "zh"
    old.write_text(json.dumps(settings), encoding="utf8")
    assert store.load_runtime_settings()[0]["ui"]["language"] == "en"
    assert not [entry.name for entry in new.parent.iterdir() if entry.name.endswith(".tmp")], "搬移用的暫存檔要清掉"


def test_a_damaged_old_settings_file_is_not_replaced_by_defaults(tmp_path, monkeypatch):
    old, new = tmp_path / "程式" / store.SETTINGS_FILENAME, tmp_path / "使用者" / store.SETTINGS_FILENAME
    old.parent.mkdir()
    old.write_text('{"ui": {"lang', encoding="utf8")
    monkeypatch.setattr(store, "_legacy_settings_candidates", lambda: [old])
    monkeypatch.setattr(store, "stable_settings_root", lambda: new.parent)
    with pytest.raises(RuntimeError, match="旧设置保留"):
        store.load_runtime_settings()
    assert not new.exists() and old.read_text(encoding="utf8") == '{"ui": {"lang'


# ---- 打字中的草稿 ------------------------------------------------------------------------------------------------

def test_typing_is_kept_again_and_again_until_it_is_confirmed(drafts, page):  # noqa: F811
    """打字期間每隔一段時間存一次草稿；沒有新的字就不重寫；確認或放棄之後不留下任何草稿檔。"""
    recovery = page._draft_recovery = editor_recovery.DraftRecovery(page)
    recovery.timer.setInterval(20)
    saved(drafts, "earlier")
    page._autosave_worker_running, page._autosave_generation, page._autosave_write_lock, written = False, 0, threading.Lock(), []

    def write(generation, *, draft_only):
        """和工作室一樣：拿一份獨立的快照去寫，寫成了才記下存到哪一版。"""
        assert draft_only
        draft = editor_recovery.detach_snapshot(recovery.snapshot())
        assert editor_recovery.persist_snapshot(draft, "auto.2byteproj")
        recovery.saved_revision = draft["revision"]
        written.append((generation, json.loads(Path(draft["path"]).read_text(encoding="utf8"))["text"]))

    def open_editor(key, layer):
        page._canvas_editor, page._caption_draft = page.subtitle_edit_input, SimpleNamespace(target=target(key, layer), before="原句")
        page.subtitle_edit_input.setPlainText("原句")

    page._start_autosave_worker, page._open_caption_editor = write, open_editor
    page.subtitle_edit_input.textChanged.connect(recovery.changed)
    assert editor_recovery.restore_into_editor(page, editor_recovery.candidates("p")[0])

    def wait(count):
        end = time.monotonic() + 10
        while len(written) < count and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(.005)

    wait(1)
    assert written == [(1, "改到一半的句子")] and not (drafts / "earlier.json").exists(), "新的寫好，找回來的那份才功成身退"
    for _ in range(40):
        QApplication.processEvents()
        time.sleep(.005)
    assert len(written) == 1, "沒有新的字就不用再寫"
    page._autosave_worker_running = True
    page.subtitle_edit_input.setPlainText("又多打了幾個字")
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(.005)
    assert len(written) == 1, "上一次還在寫，先等"
    page._autosave_worker_running = False
    wait(2)
    assert written[1:] == [(2, "又多打了幾個字")] and len(list(drafts.glob("*.json"))) == 1
    recovery.discard()
    end = time.monotonic() + 10
    while list(drafts.glob("*.json")) and time.monotonic() < end:
        time.sleep(.01)
    assert list(drafts.glob("*.json")) == []
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(.005)
    assert len(written) == 2 and editor_recovery.detach_snapshot(recovery.snapshot()) is None


def test_a_recovered_draft_cannot_be_typed_over_in_the_question(drafts, page):  # noqa: F811
    """問「要不要恢復」的視窗只給看；按了恢復卻放不回去（那句已經改過）時，按鈕變灰、視窗留著讓人複製。"""
    saved(drafts, "one")
    row, = editor_recovery.candidates("p")
    page.project.cues[0].text = "後來改成這樣"
    seen = []

    def press():
        dialog = page.findChild(QDialog)
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "恢复到编辑框")
        button.click()
        seen.append((dialog.isVisible(), button.isEnabled(), dialog.findChild(QPlainTextEdit).isReadOnly(), bool(dialog.windowTitle())))
        dialog.reject()

    QTimer.singleShot(0, press)
    editor_recovery.show_draft(page, row)
    assert seen == [(True, False, True, True)] and Path(row["_file"]).is_file()
    page.project.cues[0].text = "原句"

    def accept():
        dialog = page.findChildren(QDialog)[-1]
        next(b for b in dialog.findChildren(QPushButton) if b.text() == "恢复到编辑框").click()
        seen.append(dialog.isVisible())
        dialog.reject()

    QTimer.singleShot(0, accept)
    editor_recovery.show_draft(page, row)
    assert seen[1:] == [False] and page.subtitle_edit_input.toPlainText() == "改到一半的句子"


# ---- 送去畫字幕的那一份 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cut", [0, 1500, 1800])
def test_words_light_up_when_they_are_said_even_if_the_line_starts_in_a_cut(cut):
    """逐字變色的字幕，開頭那段影片被剪掉：剩下的字仍要在真正說到的時刻變色，不是從頭重新數。"""
    from tests.test_word_motion_workflow import fixture_project
    from twobyteasr.caption_style.motion_application import motion_command
    from twobyteasr.projects.studio_revisions import StudioRevisionStore, thaw_json
    from twobyteasr.rendering.ass_compiler import compile_ass_revision
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
    p = fixture_project()
    motion_command(p, ["a"], words={"type": "karaoke_highlight"}).redo()
    store_sequence(p, EditSequence(segments=[VideoSegment("x", "missing.mp4", cut, 5000, 0, 5000 - cut)]))
    revision = StudioRevisionStore(p).materialize_render()
    line = next(cue for cue in revision.cues if cue.text.startswith("你好"))
    plan, = thaw_json(revision.word_animations).values()
    assert (line.start_ms, line.end_ms) == (max(1000, cut), 4000) and plan["duration_ms"] == 4000 - line.start_ms
    assert [(row["spoken"], line.start_ms + row["start_ms"], line.start_ms + row["end_ms"]) for row in plan["spans"]] == [
        ("你", 1100, 1300), ("好", 1700, 2000), ("world", 2600, 3200)]
    shown = next(row for row in compile_ass_revision(revision).splitlines() if row.startswith("Dialogue") and "world" in row)
    assert f"\\t({2600 - line.start_ms}," in shown
