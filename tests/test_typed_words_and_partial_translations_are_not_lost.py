"""譯文輸入框：按 Enter 或點到別處就要存，Shift+Enter 換行，Esc 放棄；中斷的任務把各分片的譯文合在一起；
手動改詞庫只改到那一個詞。"""
import copy

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import subtitle_core as core
from tests.test_manual_translation_track import app, page  # noqa: F401  (fixtures)
from tests.test_unfinished_task_shows_only_verified_parts import results_of, shard, task  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import load_project
from twobyteasr.studio.studio_translation_edit import TranslationTextEdit
from twobyteasr.subtitle_rules import subtitle_translation as st


# ---- 譯文輸入框 ---------------------------------------------------------------------------------

@pytest.fixture
def box(page):  # noqa: F811
    editor = TranslationTextEdit(page)
    editor.bind(page.project, "171", "")
    yield editor
    editor.dirty = False
    editor.deleteLater()


def saved(page, name="171"):  # noqa: F811
    return (st.records_of(page.project).get(name) or {}).get("text")


def test_enter_saves_the_translation_once(page, box):  # noqa: F811
    QTest.keyClicks(box, "managed colour")
    assert saved(page) is None
    QTest.keyClick(box, Qt.Key_Return)
    assert saved(page) == "managed colour" and box.toPlainText() == "managed colour" and page.undo_stack.count() == 1
    QTest.keyClick(box, Qt.Key_Return)
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert saved(page) is None


def test_clicking_somewhere_else_saves_the_translation(page, box):  # noqa: F811
    QTest.keyClicks(box, "managed colour")
    QApplication.sendEvent(box, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason))
    assert saved(page) == "managed colour" and page.undo_stack.count() == 1
    QApplication.sendEvent(box, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason))
    assert page.undo_stack.count() == 1


def test_going_to_another_caption_saves_the_one_being_typed(page, box):  # noqa: F811
    QTest.keyClicks(box, "managed colour")
    box.bind(page.project, "after", "later")
    assert saved(page) == "managed colour" and saved(page, "after") is None and box.toPlainText() == "later"


def test_shift_enter_is_a_new_line_and_escape_gives_up(page, box):  # noqa: F811
    QTest.keyClicks(box, "one")
    QTest.keyClick(box, Qt.Key_Return, Qt.ShiftModifier)
    QTest.keyClicks(box, "two")
    assert box.toPlainText() == "one\ntwo" and saved(page) is None
    QTest.keyClick(box, Qt.Key_Escape)
    assert box.toPlainText() == "" and saved(page) is None and page.undo_stack.count() == 0


# ---- 中斷的任務 ---------------------------------------------------------------------------------

def translated(folder, running, index, text, translation):
    """把一個分片改寫成帶著譯文的版本，保持它自己的檢查碼。"""
    import json
    from twobyteasr.recognition.streaming_recognition import _digest
    path = shard(folder, running, index, text)
    row = json.loads(path.read_text("utf-8"))
    row["data"]["translation"] = translation
    row["checksum"] = _digest(row["data"])
    path.write_text(json.dumps(row, ensure_ascii=False), "utf-8")


def test_translations_of_every_finished_part_are_kept(task):  # noqa: F811
    running, folder = task
    translated(folder, running, 0, "第一段", {"translations": {"100": "One"}, "translation_target": "en"})
    translated(folder, running, 2, "第三段", {"translations": {"300": "Three"}, "translation_target": "en"})
    kept = load_project(results_of(running).results[0].project_path)
    assert [cue.text for cue in kept.cues] == ["第一段", "第三段"]
    assert kept.generation_metadata["translations"] == {"100": "One", "300": "Three"}
    assert kept.generation_metadata["translation_target"] == "en"


# ---- 手動改詞庫 ---------------------------------------------------------------------------------

@pytest.fixture
def glossary(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    from twobyteasr.glossary import multilingual_terms as terms
    core.atomic_write_json(core.LEARNED_TERMS_PATH, {"schema": 2, "games": {"mine": {"game": "我的", "library_id": "mine", "mappings": []}}})
    first = terms.concept("艾莉娅", "zh-Hans", category="角色")
    first["names"]["zh-Hans"]["mishearings"] = ["艾丽呀"]
    first["names"]["en"] = terms.name_record("Aria")
    terms.save_concept(core, "mine", first)
    terms.save_concept(core, "mine", terms.concept("洛克", "zh-Hans"))
    return core


def names_in(glossary):
    from twobyteasr.glossary.multilingual_terms import read_concepts
    return [{code: name["name"] for code, name in row["names"].items()} for row in read_concepts(glossary, "mine")]


def term(glossary, canonical):
    from twobyteasr.glossary.term_editing import library_terms
    from twobyteasr.glossary.terminology import snapshot_glossaries
    return next(row for row in library_terms(snapshot_glossaries(glossary, ["mine"])) if row.canonical == canonical)


def test_deleting_one_language_keeps_the_others_and_deleting_the_last_removes_the_entry(glossary):
    from twobyteasr.glossary.term_editing import edit_term
    before = names_in(glossary)
    assert before == [{"zh-Hans": "艾莉娅", "en": "Aria"}, {"zh-Hans": "洛克"}]
    change = edit_term(glossary, term(glossary, "艾莉娅"), delete=True)
    assert names_in(glossary) == [{"en": "Aria"}, {"zh-Hans": "洛克"}]
    change.undo(glossary)
    assert names_in(glossary) == before
    change = edit_term(glossary, term(glossary, "洛克"), delete=True)
    assert names_in(glossary) == [{"zh-Hans": "艾莉娅", "en": "Aria"}]
    change.undo(glossary)
    assert names_in(glossary) == before


def test_renaming_to_a_name_that_exists_is_refused(glossary):
    from twobyteasr.glossary.term_editing import edit_term
    before = copy.deepcopy(glossary.load_learned_term_payload())
    with pytest.raises(ValueError, match="已存在"):
        edit_term(glossary, term(glossary, "艾莉娅"), "洛克")
    assert glossary.load_learned_term_payload() == before


def test_a_new_word_goes_to_the_library_that_already_knows_it(glossary):
    """套用兩個詞庫時：認得這個詞的那一個收下；兩個都不認得就不猜。"""
    from twobyteasr.glossary import glossary_autosave as auto
    from twobyteasr.glossary import multilingual_terms as terms
    payload = glossary.load_learned_term_payload()
    payload["games"]["other"] = {"game": "別的", "library_id": "other", "mappings": []}
    glossary.atomic_write_json(glossary.LEARNED_TERMS_PATH, payload)
    terms.save_concept(glossary, "other", terms.concept("米娜", "zh-Hans", category="角色"))
    both, _ = auto.applied_terms(["mine", "other"], legacy=glossary)
    assert auto.choose_library(both, "米娜")[0] == "other" and auto.choose_library(both, "洛克")[0] == "mine"
    assert auto.choose_library(both, "沒聽過") == (None, auto.AMBIGUOUS, "")
    one, _ = auto.applied_terms(["mine"], legacy=glossary)
    assert auto.choose_library(one, "沒聽過")[0] == "mine"
    assert auto.choose_library(None, "米娜")[0] is None


# ---- 太稀疏的識別結果 -----------------------------------------------------------------------------

@pytest.mark.parametrize("text, length", [("好的", 40.), ("好", 40.), ("今天天气真好", 60.)])
def test_very_slow_speech_keeps_every_character_and_never_stays_on_screen_too_long(text, length):
    from twobyteasr.subtitle_rules.segmentation_profiles import current_profile
    from twobyteasr.subtitle_rules.timing import _repair_cue_on_own_timeline
    longest = current_profile().max_seconds
    cue = core.SubtitleCue(cue_id=1, start=10., end=10. + length, text=text, speaker="S07")
    pieces = _repair_cue_on_own_timeline(cue)
    assert "".join(piece.text for piece in pieces) == text
    assert pieces[0].start == 10. and pieces[-1].end <= 10. + length + 1e-6
    assert all(0 < piece.end - piece.start <= longest + 1e-6 for piece in pieces)
    assert all(a.end <= b.start + 1e-6 for a, b in zip(pieces, pieces[1:]))
    assert {piece.speaker for piece in pieces} == {"S07"}
