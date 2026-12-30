"""A word the user deleted is not brought back by an online update, also not by a spelling of it that is new online.

Decided on 2026-12-30. A word the user adds again is a word like any other.
"""
from __future__ import annotations

import json

import pytest

import subtitle_core as legacy
from tests import test_online_library_keeps_the_users_words as t
from tests.test_online_library_keeps_the_users_words import (  # noqa: F401 - store is a fixture
    LAMP, PORT, SHIP, SHIP_HEARD, SHIP_HEARD_2, store)
from twobyteasr.glossary import glossary_hub as hub
from twobyteasr.glossary import multilingual_terms as names
from twobyteasr.glossary import term_batch as batch

WORD = "朔鳞舟"


def delete_rows(key):
    legacy.delete_learned_mappings(key, [(r["from"], r["to"]) for r in t.libraries()[key]["mappings"] if r["to"] == WORD])


DELETE = {"card": lambda key: t.delete_card(key, WORD), "rows": delete_rows,
          "batch": lambda key: batch.delete_terms(legacy, [(key, WORD)])}
ADD = {"word": lambda key: legacy.add_learned_mapping(key, WORD, WORD, category="载具"),
       "spelling": lambda key: legacy.add_learned_mapping(key, "朔璘舟", WORD, category="载具"),
       "card": lambda key: names.save_concept(legacy, key, names.concept(WORD, "und", category="载具"))}


def words(key):
    return {target for _source, target in t.in_force(key)}


# ---------------------------------------------------------------- deleted stays deleted

@pytest.mark.parametrize("how", DELETE)
def test_a_new_spelling_does_not_bring_a_deleted_word_back(store, how):
    key = t.install(1, [SHIP, SHIP_HEARD, LAMP])
    DELETE[how](key)
    for version in (2, 3, 2):
        t.install(version, [SHIP, SHIP_HEARD, SHIP_HEARD_2, LAMP, PORT])
        assert words(key) == {"雾栖灯", "镜汐港"}
        assert t.written(key, "朔临舟") == "朔临舟"


def test_not_even_after_the_word_was_gone_online_for_a_while(store):
    key = t.install(1, [SHIP, LAMP])
    DELETE["card"](key)
    t.install(2, [LAMP])
    t.install(3, [LAMP, SHIP_HEARD])
    assert words(key) == {"雾栖灯"}


def test_the_word_itself_does_not_come_when_only_a_spelling_was_there(store):
    key = t.install(1, [SHIP_HEARD, LAMP])
    DELETE["rows"](key)
    t.install(2, [SHIP, SHIP_HEARD, LAMP])
    assert words(key) == {"雾栖灯"}


def test_a_deleted_own_word_that_was_online_too(store):
    key = t.own_library(SHIP, ("朔璘舟", WORD, "载具"))
    t.install(1, [SHIP, LAMP])
    DELETE["card"](key)
    t.install(2, [SHIP, SHIP_HEARD, LAMP])
    assert words(key) == {"雾栖灯"}


@pytest.mark.parametrize("first, later", ((("Vexara", "Vexara", "角色"), ("vexera", "VEXARA", "角色")),
                                          (LAMP, ("務棲燈", "霧棲燈", "物品"))), ids=("other case", "Traditional"))
def test_nor_in_another_writing_of_the_same_word(store, first, later):
    key = t.install(1, [first, PORT])
    legacy.delete_learned_mappings(key, [first[:2]])
    t.install(2, [later, PORT])
    assert words(key) == {"镜汐港"}


def test_a_word_deleted_from_a_card_that_keeps_its_english_name(store):
    key = t.install(1, [SHIP, SHIP_HEARD, LAMP])
    t.translate(key, WORD)
    DELETE["batch"](key)
    t.install(2, [SHIP, SHIP_HEARD, SHIP_HEARD_2, LAMP])
    assert words(key) == {"雾栖灯"}
    assert "Scaleboat" in {c["names"]["en"]["name"] for c in names.read_concepts(legacy, key) if "en" in c["names"]}


def as_an_older_version_wrote_it(store, key):
    payload = json.loads(store.read_text(encoding="utf-8"))
    for name in ("words", "kept"):
        payload["games"][key]["hub"].pop(name, None)
    store.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    t.use_store(store)


@pytest.mark.parametrize("when", ("since the last update", "before the last update"))
def test_a_word_deleted_while_an_older_version_kept_the_record(store, when):
    key = t.install(1, [SHIP, LAMP])
    if when == "since the last update":
        as_an_older_version_wrote_it(store, key)
        DELETE["card"](key)
    else:
        DELETE["card"](key)
        t.install(2, [SHIP, LAMP])
        as_an_older_version_wrote_it(store, key)
    t.install(3, [SHIP, SHIP_HEARD, LAMP])
    assert words(key) == {"雾栖灯"}


def test_the_preview_lists_it_unticked_and_ticking_it_installs_it_for_good(store):
    key = t.install(1, [SHIP, LAMP])
    DELETE["card"](key)
    plan = t.preview(2, [SHIP, SHIP_HEARD, LAMP])
    assert {(i.row["from"], i.status, i.checked) for i in plan.rows} == {
        ("朔鳞舟", "declined", False), ("朔林舟", "declined", False), ("雾栖灯", "installed", True)}
    hub.apply_install(plan, {hub.row_key({"from": a, "to": b}) for a, b, _c in (SHIP_HEARD, LAMP)})
    for version in (2, 3):
        assert t.written(key, "朔林舟") == WORD
        t.install(version, [SHIP, SHIP_HEARD, LAMP])
    assert t.in_force(key) == {SHIP_HEARD[:2], LAMP[:2]}


# ---------------------------------------------------------------- the user adds it again

@pytest.mark.parametrize("updates", (0, 1, 2), ids=("at once", "after an update", "after two updates"))
@pytest.mark.parametrize("how", ADD)
def test_a_word_added_again_works_and_gets_its_new_spellings(store, how, updates):
    online = [SHIP, SHIP_HEARD_2, LAMP]                         # the second spelling is new since the deletion
    key = t.install(1, [SHIP, LAMP])
    DELETE["card"](key)
    for version in range(2, 2 + updates):
        t.install(version, online)
    ADD[how](key)
    assert WORD in words(key)
    if how == "spelling":
        assert t.written(key, "朔璘舟") == WORD
    for version in (4, 5, 5):
        t.install(version, online)
        assert WORD in words(key) and t.written(key, "朔临舟") == WORD
        if how == "spelling":
            assert t.written(key, "朔璘舟") == WORD
    hub.uninstall("aa-lab")
    assert words(key) == {WORD}, "the user's own word went with the library"


def test_added_again_and_deleted_again(store):
    key = t.install(1, [SHIP, LAMP])
    DELETE["card"](key)
    t.install(2, [SHIP, SHIP_HEARD, LAMP])
    ADD["word"](key)
    t.install(3, [SHIP, SHIP_HEARD, LAMP])
    DELETE["card"](key)
    t.install(4, [SHIP, SHIP_HEARD, SHIP_HEARD_2, LAMP])
    assert words(key) == {"雾栖灯"}


def test_undoing_the_deletion_is_as_if_it_never_was(store):
    key = t.install(1, [SHIP, LAMP])
    DELETE["batch"](key).undo(legacy)
    t.install(2, [SHIP, SHIP_HEARD, LAMP])
    assert t.in_force(key) == {SHIP[:2], SHIP_HEARD[:2], LAMP[:2]}


# ---------------------------------------------------------------- what is not a deleted word

def test_deleting_one_spelling_does_not_stop_the_others(store):
    key = t.install(1, [SHIP, SHIP_HEARD, LAMP])
    legacy.delete_learned_mappings(key, [SHIP_HEARD[:2]])
    t.install(2, [SHIP, SHIP_HEARD, SHIP_HEARD_2, LAMP])
    assert t.in_force(key) == {SHIP[:2], SHIP_HEARD_2[:2], LAMP[:2]}


def test_a_deleted_own_spelling_stays_out_while_its_word_stays(store):
    key = t.own_library(SHIP_HEARD)                             # the same spelling is online too
    t.install(1, [SHIP, SHIP_HEARD, LAMP])
    legacy.delete_learned_mappings(key, [SHIP_HEARD[:2]])
    t.install(2, [SHIP, SHIP_HEARD, LAMP])
    assert t.in_force(key) == {SHIP[:2], LAMP[:2]}


def test_a_word_only_withdrawn_online_may_come_back(store):
    key = t.install(1, [SHIP, LAMP])
    t.install(2, [LAMP])
    assert words(key) == {"雾栖灯"}
    t.install(3, [LAMP, SHIP, SHIP_HEARD])
    assert t.in_force(key) == {SHIP[:2], SHIP_HEARD[:2], LAMP[:2]}


def test_a_risky_rule_left_out_by_default_does_not_keep_the_word_out(store):
    key = t.install(1, [("朔鳞", WORD, "载具"), LAMP])
    assert words(key) == {"雾栖灯"}
    t.install(2, [("朔鳞", WORD, "载具"), SHIP, SHIP_HEARD, LAMP])
    assert t.in_force(key) == {SHIP[:2], SHIP_HEARD[:2], LAMP[:2]}


def test_a_renamed_word_is_not_a_deleted_one(store):
    """Not part of the decision: this only says that nothing changed here."""
    key = t.install(1, [SHIP, LAMP])
    t.change_card(key, WORD, name="朔鳞艇")
    t.install(2, [SHIP_HEARD, LAMP])
    assert t.in_force(key) == {("朔鳞艇", "朔鳞艇"), SHIP_HEARD[:2], LAMP[:2]}
