"""本片术语收割：词边界、虚词、倍率写法与存量脏候选（2026-12-09 用户反馈）。"""
from __future__ import annotations

import os

import pytest

from twobyteasr.glossary.ai_term_distiller import local_harvest
from twobyteasr.glossary.glossary_learning import (GlossaryLearningStore, dirty_term_pair,
                                                   extract_term_replacements)
from twobyteasr.glossary.silent_term_harvester import term_sound_score


WEAPON = ("没错 他如果打这个武器技能的话", "没错 他如果打这个武系技能的话")
MOE = ("因为我们的蒙西技能是不是", "因为我们的萌系技能是不是")


def test_weapon_sentence_never_cuts_words_in_half():
    pairs = extract_term_replacements(*WEAPON)
    assert pairs in ([("武器", "武系")], [("武器技能", "武系技能")])


def test_moe_sentence_drops_pronoun_tail_and_particle():
    assert extract_term_replacements(*MOE) == [("蒙西", "萌系")]


@pytest.mark.parametrize("before,after", [
    ("奖金×3", "奖金x3"), ("这次奖金乘3了", "这次奖金x3了"), ("伤害×2", "伤害x2"), ("连击X5", "连击x5")])
def test_multiplier_spelling_tweaks_are_not_terms(before, after):
    assert extract_term_replacements(before, after) == []


@pytest.mark.parametrize("before,after,pair", [
    ("这里是那维来特第0段", "这里是那维莱特第0段", ("那维来特", "那维莱特")),
    ("那维来特很强", "那维莱特很强", ("那维来特", "那维莱特")),
    ("星见鸦登场", "星见雅登场", ("星见鸦", "星见雅")),
    ("我觉得星见鸦很强", "我觉得星见雅很强", ("星见鸦", "星见雅")),
    ("我们一起打芙宁哪吧", "我们一起打芙宁娜吧", ("芙宁哪", "芙宁娜")),
])
def test_unknown_names_split_into_single_characters_are_rejoined(before, after, pair):
    assert extract_term_replacements(before, after) == [pair]


def test_known_glossary_term_anchors_the_span():
    assert extract_term_replacements(*MOE, canonical_terms=("萌系",)) == [("蒙西", "萌系")]


def test_change_core_sound_is_not_inflated_by_shared_context():
    assert term_sound_score("个武器技", "个武系技") < 0.75
    assert term_sound_score("奖金×3", "奖金x3") < 0.5
    assert term_sound_score("那维来特", "那维莱特") >= 0.9
    assert term_sound_score("蒙西", "萌系") >= 0.9
    assert term_sound_score("C+", "C++") >= 0.75


@pytest.mark.parametrize("source,target", [("个武器技", "个武系技"), ("们的蒙西技", "们的萌系技"),
                                           ("奖金×3", "奖金x3"), ("奖金乘3", "奖金x3")])
def test_old_window_fragments_are_recognised_as_dirty(source, target):
    contexts = [WEAPON[1], MOE[1], "这次奖金x3了"]
    assert dirty_term_pair(source, target, contexts)


@pytest.mark.parametrize("source,target", [("那维来特", "那维莱特"), ("蒙西", "萌系"), ("星见鸦", "星见雅"),
                                           ("Cpp", "C++")])
def test_clean_pairs_are_not_dirty(source, target):
    assert not dirty_term_pair(source, target, ["这里是那维莱特第0段", MOE[1], "星见雅登场", "使用C++开发"])


def _row(identity, source, target, *, text, hits=1, project="p1", status="pending", **extra):
    events = {f"ev-{identity}-{index}": {"project_id": project, "hits": 1,
                                         "contexts": [{"cue": "c1", "text": text}], "after_text": text}
              for index in range(hits)}
    return dict(id=identity, original_term=source, corrected_term=target, status=status,
                glossary_id="g1", glossary_ids=["g1"], language="und", scope="original",
                evidences=events, **extra)


def test_stored_dirty_candidates_never_reach_the_harvest_card():
    rows = [_row("a", "个武器技", "个武系技", text=WEAPON[1], hits=3),
            _row("b", "们的蒙西技", "们的萌系技", text=MOE[1], hits=3),
            _row("c", "奖金×3", "奖金x3", text="这次奖金x3了", hits=3)]
    assert local_harvest(rows, "p1").cards == ()


def test_single_unproven_edit_is_not_shown_just_because_the_sentence_says_skill():
    rows = [_row("a", "武器", "武系", text=WEAPON[1])]
    assert local_harvest(rows, "p1").cards == ()


def test_multiplier_is_not_an_identifier_that_skips_the_threshold():
    rows = [_row("c", "奖金×3", "奖金x3", text="奖金x3")]
    assert local_harvest(rows, "p1").cards == ()


def test_clean_name_correction_is_offered_once_it_repeats():
    assert local_harvest([_row("a", "那维来特", "那维莱特", text="这里是那维莱特第0段")], "p1").cards == ()
    cards = local_harvest([_row("a", "那维来特", "那维莱特", text="这里是那维莱特第0段", hits=2)], "p1").cards
    assert [card.term for card in cards] == ["那维莱特"]
    moe = local_harvest([_row("m", "蒙西", "萌系", text=MOE[1], hits=2)], "p1").cards
    assert [card.term for card in moe] == ["萌系"]


def test_identifier_single_edit_is_still_offered():
    cards = local_harvest([_row("c", "C+", "C++", text="学习C++")], "p1").cards
    assert [card.term for card in cards] == ["C++"]


def test_category_ignores_a_generic_word_far_from_the_term():
    from twobyteasr.glossary.ai_term_distiller import _category
    assert _category("那维莱特", ["那维莱特今天上场之后我们再看看别的技能"]) != "技能名"
    assert _category("萌系", [MOE[1]]) == "技能名"


def test_user_edited_candidate_is_trusted_by_the_harvest(tmp_path):
    store = GlossaryLearningStore(tmp_path / "learning.json")
    store.record_manual_edit("这里是那维来特第0段", "这里是那维莱特第0段", origin="user_edit",
                             evidence_details={"project_id": "p1", "contexts": [{"cue": "c", "text": "这里是那维莱特第0段"}]})
    row = store.pending()[0]
    store.edit_candidate(row["id"], "纳维来特", "那维莱特", "g1")
    edited = store.pending()[0]
    assert (edited["original_term"], edited["corrected_term"]) == ("纳维来特", "那维莱特")
    assert edited.get("edited_at")
    cards = local_harvest(store.load()["candidates"], "p1").cards
    assert [card.aliases for card in cards] == [("纳维来特",)]


@pytest.fixture
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class _Service:
    allow_ai = False
    page = None

    def __init__(self):
        self.calls = []

    def set_ai(self, _enabled):
        pass

    def dismiss(self, card):
        self.calls.append(("dismiss", card))

    def submit(self, action, *args):
        self.calls.append((action, args))


def test_harvest_card_can_be_corrected_in_place_before_accepting(qt_app, tmp_path, monkeypatch):
    # 2026-12-10: the window moved to studio/term_harvest_window.py (series folder draft 2). The wrong and
    # right spellings are fields in the detail pane; 「收下」 sends what was typed and accept_cards
    # rewrites the evidence before accepting (the full write is in tests/test_series_folder.py).
    from types import SimpleNamespace
    from PySide6.QtWidgets import QLineEdit
    from twobyteasr.glossary import glossary_harvest_ui as ui
    from twobyteasr.studio import series_folder_flow as flow
    from twobyteasr.studio.term_harvest_window import TermHarvestWindow
    monkeypatch.setattr(flow, "_catalog", lambda: {"g1": "原神"})
    store = GlossaryLearningStore(tmp_path / "learning.json")
    for token in ("ev-1", "ev-2"):
        store.record_manual_edit("这里是那维来特第0段", "这里是那维莱特第0段", origin="user_edit", glossary_id="g1",
                                 glossary_ids=["g1"], token=token,
                                 evidence_details={"project_id": "p1",
                                                   "contexts": [{"cue": "c", "text": "这里是那维莱特第0段"}]})
    result = local_harvest(store.load()["candidates"], "p1")
    assert [card.term for card in result.cards] == ["那维莱特"]
    service = _Service()
    service.page = SimpleNamespace(project=None, _term_harvest=service)
    panel = TermHarvestWindow(service)
    panel.render(result, {"g1": "原神"})
    term = panel.findChild(QLineEdit, "harvestTermEdit")
    alias = panel.findChild(QLineEdit, "harvestAliasEdit")
    assert term.text() == "那维莱特" and alias.text() == "那维来特"
    alias.setText("纳维来特")
    alias.textEdited.emit("纳维来特")
    assert panel.rows[0].check.isChecked()
    panel.accept_button.click()
    action, (rows, catalog) = service.calls[-1]
    assert action is ui.accept_cards and catalog == {"g1": "原神"}
    card, destination, category, aliases, typed = rows[0]
    assert (destination, aliases, typed) == ("g1", ("纳维来特",), "那维莱特")
    panel.close()


@pytest.mark.parametrize("before,after", [
    ("啊法索是到底法索到底有多猛啊", "啊法索到底有多猛啊"),
    ("到底法索", "法索"), ("法索是到底", "法索"), ("法索法索", "法索"),
    ("我看法索啊", "我看法索"), ("是发索", "法索"), ("你看索", "法索"),
])
def test_adjacent_speech_and_deletion_do_not_become_aliases(before, after, tmp_path):
    from twobyteasr.glossary.glossary_autosave import glossary_pairs
    assert not glossary_pairs(before, after, ("法索",))
    assert not extract_term_replacements(before, after, canonical_terms=("法索",))
    store = GlossaryLearningStore(tmp_path / "learning.json")
    assert not store.record_manual_edit(before, after, canonical_terms=("法索",), origin="user_edit",
                                        evidence_details={"project_id": "p1"})
    assert not store.path.exists()


@pytest.mark.parametrize("source", ["法索是到底法索", "法索是到底", "到底法索", "法索法索", "是发索", "风雪冰霜刀"])
def test_legacy_speech_edits_cannot_be_revived_by_known_canonical(source):
    from twobyteasr.glossary.ai_term_distiller import _noise
    from twobyteasr.glossary.glossary_autosave import _clean_pair
    assert not _clean_pair(source, "法索", source, "法索", explicit=True)
    assert dirty_term_pair(source, "法索") and _noise(source, "法索", True)
    row = _row("old", source, "法索", text="啊法索到底有多猛啊", hits=3)
    for event in row["evidences"].values():
        event["known_canonical"] = True
    assert not local_harvest([row], "p1").cards


def test_known_name_needs_sound_support_and_keeps_inner_correction(tmp_path):
    store = GlossaryLearningStore(tmp_path / "learning.json")
    for source in ("皮靴", "发索", "法尔索"):
        store.record_manual_edit(source, "法索", canonical_terms=("法索",), origin="user_edit",
                                 evidence_details={"project_id": "p1"})
    card, = local_harvest(store.load()["candidates"], "p1").cards
    assert set(card.aliases) == {"发索", "法尔索"}
    assert card.hits == 2 and not card.high


def test_nonpositive_target_growth_is_never_forced_to_one(tmp_path, monkeypatch):
    from twobyteasr.glossary import glossary_learning
    monkeypatch.setattr(glossary_learning, "extract_term_replacements", lambda *a, **k: [("法索法索", "法索")])
    store = GlossaryLearningStore(tmp_path / "learning.json")
    assert not store.record_manual_edit("法索法索", "法索", canonical_terms=("法索",), origin="user_edit",
                                        evidence_details={"project_id": "p1"})
    assert not store.path.exists()
