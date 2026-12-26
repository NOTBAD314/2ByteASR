"""2026-12-26 Retranslating, the translation window and 简繁转换 leave locked captions alone and say how many."""
from __future__ import annotations

import json
import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio import studio_chinese_script, studio_translation_dialog
from twobyteasr.studio.studio_chinese_script import convert_project, open_convert_dialog, plan_conversion
from twobyteasr.studio.studio_translation_dialog import SubtitleTranslationDialog
from twobyteasr.studio.translation_actions import retranslate_cue
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.subtitle_rules.chinese_script import TRADITIONAL, project_script

WORDS = {"apple": "苹果", "river": "河流", "cloud": "云朵"}
TRACK, OWN, LANE = {"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}, {"locked_speakers": ["translation"]}


class Provider:
    provider_id, model = "fake", "fake-model"

    def __init__(self, during=lambda: None):
        self.sent, self.during = [], during

    def structured_complete(self, messages, schema=None, **_options):
        lines = [line for line in json.loads(messages[-1]["content"])["lines"] if line["translate"]]
        self.sent += [line["text"] for line in lines]
        self.during()
        return {"items": [{"id": line["id"], "translation": WORDS[line["text"]]} for line in lines]}


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _page(texts, language, translations=(), **state):
    project = SubtitleProject(
        media=StudioMedia("video.mp4", duration_ms=60_000), speakers=[StudioSpeaker("S01", "一"), StudioSpeaker("S02", "二")],
        cues=[StudioCue(key, index * 2000, index * 2000 + 1500, text, speaker_id="S02" if key == "b" else "S01")
              for index, (key, text) in enumerate(zip("abc", texts))])
    project.validate()
    project.generation_metadata["language"] = {"code": language}
    for key, text in dict(translations).items():
        _before, after = st.set_manual(project, key, text)
        st.restore_snapshot(project, after)
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(), session=SimpleNamespace(generation=1),
                           timeline=SimpleNamespace(locked_speakers=set()), save_state=QLabel(), selected=["b"])
    page.selected_cue_ids = lambda: list(page.selected)
    page._show_studio_hint = page.save_state.setText
    _lock(page, state)
    return page


def _lock(page, state):
    page.project.studio_state.update(state)
    page.timeline.locked_speakers = set(state.get("locked_speakers", ()))


def _translations(page):
    return dict(page.project.generation_metadata.get("translations") or {})


def _texts(page):
    return [cue.text for cue in page.project.cues]


# --- 重翻此句 ----------------------------------------------------------------

@pytest.mark.parametrize("lock", [TRACK, OWN, LANE])
def test_a_locked_caption_is_not_sent_for_retranslation(app, lock):
    page, provider = _page(["apple", "river", "cloud"], "en", {"b": "旧译"}, **lock), Provider()
    assert not retranslate_cue(page, "b", provider=provider, sync=True)
    assert provider.sent == [] and _translations(page) == {"b": "旧译"} and page.undo_stack.count() == 0
    assert "锁定" in page.save_state.text()


@pytest.mark.parametrize("lock", [TRACK, OWN, LANE])
def test_a_caption_locked_while_it_is_retranslated_keeps_its_translation(app, lock):
    page = _page(["apple", "river", "cloud"], "en", {"b": "旧译"})
    provider = Provider(lambda: _lock(page, lock))
    assert not retranslate_cue(page, "b", provider=provider, sync=True)
    assert provider.sent == ["river"] and _translations(page) == {"b": "旧译"} and "锁定" in page.save_state.text()


def test_a_free_caption_is_retranslated(app):
    page, provider = _page(["apple", "river", "cloud"], "en", {"a": "旧译"}, **OWN), Provider()
    assert retranslate_cue(page, "a", provider=provider, sync=True)
    assert _translations(page) == {"a": "苹果"}


# --- the translation window --------------------------------------------------

@pytest.fixture
def window(app, monkeypatch):
    from twobyteasr.caption_design import studio_ai
    from twobyteasr.local_models import local_translation
    from twobyteasr.providers import llm_config
    monkeypatch.setattr(studio_ai.GLOBAL_PROVIDER_REGISTRY, "settings", lambda: {})
    monkeypatch.setattr(local_translation, "chosen", lambda: None)
    monkeypatch.setattr(llm_config, "text_ai_key_missing", lambda *_args: False)
    monkeypatch.setattr(studio_translation_dialog, "load_cache", dict)
    monkeypatch.setattr(studio_translation_dialog, "save_cache", lambda _cache: None)
    monkeypatch.setattr("twobyteasr.studio.studio_bilingual.apply_display", lambda *_args, **_options: None)
    dialogs = []

    def run(page, provider, scope):
        monkeypatch.setattr(local_translation, "translation_provider", lambda *_args, **_options: provider)
        dialog = SubtitleTranslationDialog(page, scope=scope, target="zh-Hans")
        dialogs.append(dialog)
        dialog._start()
        deadline = time.monotonic() + 20
        while dialog._thread is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.005)
        assert dialog._thread is None
        return dialog

    yield run
    for dialog in dialogs:
        dialog.close()
        dialog.deleteLater()


@pytest.mark.parametrize("lock", [TRACK, OWN])
@pytest.mark.parametrize("scope", ["all", "pending"])
def test_the_window_translates_only_the_free_captions(window, scope, lock):
    page, provider = _page(["apple", "river", "cloud"], "en", **lock), Provider()
    dialog = window(page, provider, scope)
    assert sorted(provider.sent) == ["apple", "cloud"]
    assert _translations(page) == {"a": "苹果", "c": "云朵"}
    assert "锁定的字幕 1 条" in dialog.status.text()


def test_the_window_sends_nothing_when_everything_chosen_is_locked(window):
    for lock in (TRACK, OWN, LANE):
        page, provider = _page(["apple", "river", "cloud"], "en", **lock), Provider()
        dialog = window(page, provider, "selected")
        assert provider.sent == [] and _translations(page) == {} and page.undo_stack.count() == 0
        assert "锁定" in dialog.status.text()


@pytest.mark.parametrize("lock", [TRACK, OWN])
def test_a_caption_locked_during_the_run_is_not_written(window, lock):
    page = _page(["apple", "river", "cloud"], "en")
    dialog = window(page, Provider(lambda: _lock(page, lock)), "all")
    assert _translations(page) == {"a": "苹果", "c": "云朵"}
    assert "锁定的字幕 1 条" in dialog.status.text()


def test_accepting_ai_text_leaves_a_caption_locked_since_then(window):
    page = _page(["apple", "river", "cloud"], "en", {"a": "人工a", "b": "人工b"})
    dialog = window(page, Provider(), "all")
    assert _translations(page) == {"a": "人工a", "b": "人工b", "c": "云朵"}
    _lock(page, OWN)
    dialog._accept_suggestions()
    assert _translations(page) == {"a": "苹果", "b": "人工b", "c": "云朵"}


def test_the_window_translates_everything_when_nothing_is_locked(window):
    page, provider = _page(["apple", "river", "cloud"], "en"), Provider()
    dialog = window(page, provider, "all")
    assert _translations(page) == {"a": "苹果", "b": "河流", "c": "云朵"} and "锁定" not in dialog.status.text()


# --- 简繁转换 ----------------------------------------------------------------

@pytest.mark.parametrize("lock", [TRACK, OWN])
def test_converting_the_script_leaves_locked_captions(app, lock):
    page = _page(["国语", "国语", "国语"], "zh", **lock)
    assert [change.cue_id for change in plan_conversion(page.project, TRADITIONAL)] == ["a", "c"]
    assert convert_project(page, TRADITIONAL)
    assert _texts(page) == ["國語", "国语", "國語"] and "锁定的字幕 1 条" in page.save_state.text()
    page.undo_stack.undo()
    assert _texts(page) == ["国语"] * 3
    page.undo_stack.redo()
    _lock(page, {"locked_speakers": [], "locked_cue_ids": []})
    assert convert_project(page, TRADITIONAL) and _texts(page) == ["國語"] * 3      # the rest, once it is unlocked


@pytest.mark.parametrize("lock", [TRACK, OWN, LANE])
def test_converting_translations_leaves_the_locked_ones(app, lock):
    page = _page(["apple", "river", "cloud"], "en", {"a": "国语", "b": "国语"}, **lock)
    done = convert_project(page, TRADITIONAL, layer="translation")
    assert done is (lock is not LANE)
    assert _translations(page) == {"a": "国语" if lock is LANE else "國語", "b": "国语"}


def test_a_locked_translation_track_does_not_stop_the_original_text(app):
    page = _page(["国语", "国语", "国语"], "zh", **LANE)
    assert convert_project(page, TRADITIONAL) and _texts(page) == ["國語"] * 3


@pytest.mark.parametrize("cue_ids", [None, ["b"]])
def test_nothing_changes_when_every_caption_to_convert_is_locked(app, cue_ids):
    page = _page(["国语", "国语", "国语"], "zh", locked_speakers=["S01", "S02"])
    script = project_script(page.project)
    assert not convert_project(page, TRADITIONAL, cue_ids=cue_ids)
    assert _texts(page) == ["国语"] * 3 and project_script(page.project) == script and page.undo_stack.count() == 0
    assert "锁定" in page.save_state.text()


@pytest.mark.parametrize("locks, enabled", [({"locked_cue_ids": ["b"]}, True), ({"locked_speakers": ["S01", "S02"]}, False)])
def test_the_preview_says_how_many_are_skipped(app, monkeypatch, locks, enabled):
    page = _page(["国语", "国语", "国语"], "zh", **locks)
    page.selected = []
    seen = []

    def look(dialog):
        seen.append((dialog.findChild(QLabel, "chineseScriptSummary").text(),
                     dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).isEnabled()))
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", look)
    open_convert_dialog(page, TRADITIONAL)
    count = 1 if enabled else 3
    assert f"锁定的字幕 {count} 条" in seen[0][0] and seen[0][1] is enabled
    assert studio_chinese_script.plan_conversion(page.project, TRADITIONAL) or not enabled


@pytest.mark.parametrize("lock", [TRACK, OWN, LANE])
def test_the_start_button_counts_only_what_will_be_translated(app, lock):
    page = _page(["apple", "river", "cloud"], "en", **lock)
    dialog = SubtitleTranslationDialog(page, scope="all", target="zh-Hans")
    try:
        free = 0 if lock is LANE else 2
        assert f"{free} 条" in dialog.start_button.text() and f"锁定的字幕 {3 - free} 条" in dialog.start_button.toolTip()
        _lock(page, {"locked_speakers": [], "locked_cue_ids": []})
        dialog._refresh_counts()
        assert "3 条" in dialog.start_button.text() and "锁定" not in dialog.start_button.toolTip()
    finally:
        dialog.deleteLater()
