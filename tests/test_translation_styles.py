"""Translation styles (2026-12-08): the tone rule, the user's own styles and the two windows."""
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.subtitle_rules import translation_styles as styles

STYLE = "像朋友聊天，用短句。"


@pytest.fixture(autouse=True)
def _own_styles_file(tmp_path, monkeypatch):
    monkeypatch.setattr(styles, "styles_path", lambda: tmp_path / styles.STYLES_FILE)


def _batch():
    return st.TranslationBatch((st.BatchLine("c1", "やばい、強すぎるだろ", "", True),))


def _project(language="ja", count=4):
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=60_000),
                              cues=[StudioCue(f"c{i}", i * 1000, i * 1000 + 900, f"これは{i}番目の字幕です")
                                    for i in range(count)])
    project.generation_metadata["language"] = {"code": language}
    return project


def _page(project, selected=()):
    return SimpleNamespace(project=project, selected_cue_ids=lambda: list(selected), undo_stack=QUndoStack(),
                           _cue_jump_order=list(project.cues),
                           _cue_jump_index={cue.id: i for i, cue in enumerate(project.cues)}, _review_mode=False)


@pytest.mark.parametrize("language,target", [("ja", "zh-Hans"), ("en", "zh-Hant"), ("ko", "zh-Hans"),
                                              ("es", "zh-Hans"), ("zh", "en"), ("ja", "ko")])
def test_style_replaces_only_the_tone_rule(language, target):
    plain = st.build_messages(_batch(), source_language=language, target=target)[0]["content"]
    styled = st.build_messages(_batch(), source_language=language, target=target, style_prompt=STYLE)[0]["content"]
    before, after = plain.splitlines(), styled.splitlines()
    assert len(before) == len(after)
    changed = [index for index, (old, new) in enumerate(zip(before, after)) if old != new]
    assert len(changed) == 1
    assert before[changed[0]].startswith("5. ") and after[changed[0]].startswith("5. ")
    assert STYLE in after[changed[0]]


def test_standard_style_leaves_the_request_as_it_was():
    plain = st.build_messages(_batch(), source_language="ja")
    assert st.build_messages(_batch(), source_language="ja", style_prompt="") == plain
    assert styles.builtin_styles()[0]["prompt"] == ""
    assert styles.apply_style("1. a\n5. b", "") == "1. a\n5. b"


def test_prompt_is_one_capped_line():
    assert styles.clean_prompt("  第一行\n\n第二行  ") == "第一行 第二行"
    assert len(styles.clean_prompt("字" * 2000)) == styles.MAX_PROMPT_CHARS
    assert styles.style_digest("") == "" and styles.style_digest(STYLE)


class _Provider:
    model, provider_id = "fixture-model", "fixture"

    def __init__(self):
        self.systems = []

    def structured_complete(self, messages, schema, **_kwargs):
        import json
        self.systems.append(messages[0]["content"])
        payload = json.loads(messages[-1]["content"])
        return {"items": [{"id": line["id"], "translation": "再来一次吧"}
                          for line in payload["lines"] if line["translate"]]}


def test_style_changes_the_cache_key():
    """A cached standard translation must not answer a styled request, and the reverse."""
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=60_000),
                              cues=[StudioCue("c0", 0, 900, "もう一回やろう")])
    project.generation_metadata["language"] = {"code": "ja"}
    provider, cache = _Provider(), {}
    first = st.translate(project, None, provider, target="zh-Hans", cache=cache)
    again = st.translate(project, None, provider, target="zh-Hans", cache=cache)
    styled = st.translate(project, None, provider, target="zh-Hans", cache=cache, style_prompt=STYLE)
    assert first.translations and not first.cache_hits
    assert again.cache_hits == ["c0"]
    assert not styled.cache_hits and len(provider.systems) == 2
    assert STYLE in provider.systems[1] and STYLE not in provider.systems[0]
    assert st.translate(project, None, provider, target="zh-Hans", cache=cache, style_prompt=STYLE).cache_hits


def test_own_styles_are_saved_updated_and_deleted():
    created = styles.save_user_style("恐怖游戏", "尖叫要短。")
    assert created["id"].startswith("u-") and styles.user_styles() == [created]
    styles.save_user_style("恐怖游戏专用", "尖叫要短促。", created["id"])
    assert [(row["name"], row["prompt"]) for row in styles.user_styles()] == [("恐怖游戏专用", "尖叫要短促。")]
    styles.set_default_style(created["id"])
    assert styles.default_style()["id"] == created["id"]
    styles.delete_user_style(created["id"])
    assert styles.user_styles() == [] and styles.default_style()["id"] == styles.STANDARD_ID


def test_target_language_filters_built_in_styles():
    assert "taiwan" in {row["id"] for row in styles.builtin_styles("zh-Hant")}
    assert "taiwan" not in {row["id"] for row in styles.builtin_styles("zh-Hans")}
    assert "fansub" not in {row["id"] for row in styles.builtin_styles("en")}
    project = _project()
    styles.remember_project_style(project, styles.find_style("taiwan", "zh-Hant"))
    assert styles.project_style(project, "zh-Hant")["id"] == "taiwan"
    assert styles.project_style(project, "zh-Hans")["id"] == styles.STANDARD_ID


def test_project_keeps_a_deleted_own_style_as_a_snapshot():
    created = styles.save_user_style("温柔", "语气温和。")
    project = _project()
    styles.remember_project_style(project, created)
    styles.delete_user_style(created["id"])
    assert styles.project_style_prompt(project) == "语气温和。"


def test_style_window_lists_edits_and_returns_the_choice():
    from twobyteasr.studio.translation_style_dialog import TranslationStyleDialog
    app = QApplication.instance() or QApplication([])
    project = _project()
    calls = []

    def trial(ids, prompt):
        calls.append((ids, prompt))
        return {cue_id: "译文 " + cue_id for cue_id in ids}

    dialog = TranslationStyleDialog(_page(project, selected=["c2"]), target="zh-Hans", trial=trial)
    try:
        dialog.show()
        app.processEvents()
        assert list(dialog._options) == [row["id"] for row in styles.builtin_styles("zh-Hans")]
        assert dialog.name_edit.isReadOnly() and dialog.delete_button.isHidden() and dialog.save_button.isHidden()
        dialog._options["live"].click()
        assert "口语" in dialog.prompt_edit.toPlainText()
        dialog.trial_button.click()                       # the selected subtitle, with the style's prompt
        assert calls == [(["c2"], styles.find_style("live")["prompt"])]
        assert dialog._results["c2"].text() == "译文 c2"
        dialog.prompt_edit.setPlainText("改过的语气。")     # editing a built-in offers "save as mine"
        assert not dialog.save_button.isHidden()
        assert dialog._results["c2"].property("state") == "idle"
        dialog.use_button.click()
        assert dialog.chosen["prompt"] == "改过的语气。" and not dialog.chosen["builtin"]
        assert styles.find_style("live")["prompt"] != "改过的语气。"
        assert styles.default_style()["id"] == dialog.chosen["id"]
    finally:
        dialog.close()
        dialog.deleteLater()


def test_style_window_creates_renames_and_deletes_own_styles():
    from twobyteasr.studio.translation_style_dialog import TranslationStyleDialog
    app = QApplication.instance() or QApplication([])
    dialog = TranslationStyleDialog(_page(_project()), target="zh-Hans", trial=lambda ids, prompt: {})
    try:
        dialog.show()
        app.processEvents()
        dialog.add_button.click()
        created = dialog._style["id"]
        assert not dialog.name_edit.isReadOnly() and not dialog.delete_button.isHidden()
        dialog.use_button.click()                          # an empty prompt is not accepted
        assert dialog.chosen is None
        dialog.name_edit.setText("恐怖游戏")
        dialog.name_edit.textEdited.emit("恐怖游戏")
        dialog.prompt_edit.setPlainText("尖叫要短。")
        dialog._options["standard"].click()                # leaving saves the user's own edits
        assert [(row["name"], row["prompt"]) for row in styles.user_styles()] == [("恐怖游戏", "尖叫要短。")]
        dialog._options[created].click()
        dialog.delete_button.click()                       # first click only arms the delete
        assert styles.user_styles()
        dialog.delete_button.click()
        assert styles.user_styles() == [] and dialog._style["id"] == styles.STANDARD_ID
    finally:
        dialog.close()
        dialog.deleteLater()


def test_translation_window_shows_the_style_and_sends_it(monkeypatch):
    from twobyteasr.studio.studio_translation_dialog import SubtitleTranslationDialog
    app = QApplication.instance() or QApplication([])
    project = _project()
    styles.remember_project_style(project, styles.find_style("live"))
    dialog = SubtitleTranslationDialog(_page(project))
    try:
        dialog.show()
        app.processEvents()
        assert dialog.style_pill.text() == "口语实况"
        assert "口语" in dialog.style_peek.text()
        assert not dialog.style_section.isHidden()
        dialog._set_phase("run")
        assert dialog.style_section.isHidden()
    finally:
        dialog.close()
        dialog.deleteLater()


def test_other_target_languages_get_prompts_that_do_not_ask_for_chinese():
    chinese = {style["id"]: style["prompt"] for style in styles.builtin_styles("zh-Hans")}
    english = {style["id"]: style["prompt"] for style in styles.builtin_styles("en")}
    assert set(english) == {"standard", "live", "meme", "literal", "formal"}
    for identity in ("live", "meme", "literal", "formal"):
        assert english[identity] != chinese[identity] and "中文" not in english[identity]
        assert english[identity].isascii() and len(english[identity]) <= styles.MAX_PROMPT_CHARS
    assert styles.builtin_styles("")[1]["prompt"] == chinese["live"]      # no target known: as written
    system = st.build_messages(st.TranslationBatch((st.BatchLine("c1", "今天打这个", "", True),)), target="en",
                               source_language="zh", style_prompt=english["live"])[0]["content"]
    assert english["live"] in system


def test_style_window_without_a_project_has_no_trial():
    QApplication.instance() or QApplication([])
    from twobyteasr.studio.translation_style_dialog import TranslationStyleDialog
    window = TranslationStyleDialog(None, target="zh-Hans", current=styles.find_style("live"))
    try:
        assert not window._results and window.trial_button.isHidden()
        window._options["formal"].click()
        window.use_button.click()
        assert window.chosen["id"] == "formal" and styles.default_style("zh-Hans")["id"] == "formal"
    finally:
        window.close()
        window.deleteLater()


def test_home_page_offers_the_style_while_translating(monkeypatch):
    import subtitle_core
    from twobyteasr.app import ui
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "_ai_unlocked", lambda owner: True)
    monkeypatch.setitem(subtitle_core.RUNTIME_SETTINGS, "subtitle_language",
                        {"recognition_language": "ja", "output": "original", "translation_script": "zh-Hans"})
    mine = styles.save_user_style("温柔杂谈", "语气温和亲切。")
    home = ui.MainWindow([], subtitle_core, object(), None)
    try:
        combo = home.translation_style
        assert home.translation_style_field.isHidden()                     # only shown while translating
        home.subtitle_output.setCurrentIndex(home.subtitle_output.findData("bilingual"))
        assert not home.translation_style_field.isHidden()
        ids = [combo.itemData(i) for i in range(combo.count())]
        assert ids == ["standard", "live", "meme", "literal", "fansub", "formal", mine["id"], ""]
        assert combo.currentData() == "standard" and combo.itemText(combo.count() - 1) == "自己写…"
        combo.setCurrentIndex(combo.findData("live"))
        combo.activated.emit(combo.currentIndex())
        assert styles.default_style("zh-Hans")["id"] == "live"
        home.translation_script.setCurrentIndex(home.translation_script.findData("zh-Hant"))
        assert "taiwan" in [combo.itemData(i) for i in range(combo.count())] and combo.currentData() == "live"
        styles.set_default_style(mine["id"])                               # changed in the translation window
        combo.showPopup()
        combo.hidePopup()
        assert combo.currentData() == mine["id"]
    finally:
        home.close()
        home.deleteLater()
        app.processEvents()
