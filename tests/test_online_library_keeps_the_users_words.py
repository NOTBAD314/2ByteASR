"""What an online word library may do to the words the user changed: nothing.

2026-12-30: installing, updating and removing an online library looked only at the rows of the user's library, never
at the word cards that the term page keeps beside them. Words that were deleted or switched off came back, words that
were withdrawn online went on changing captions, and removing the library could delete the user's own translations.

Invented words only; no network, no signature, no real library.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import subtitle_core as legacy
from twobyteasr.glossary import glossary_hub as hub
from twobyteasr.glossary import multilingual_terms as names
from twobyteasr.glossary import term_batch as batch
from twobyteasr.glossary.terminology import TermResolver, snapshot_glossaries

ROOT = Path(__file__).resolve().parents[1]
GAME = "雾海工坊"
SHIP, SHIP_HEARD, SHIP_HEARD_2 = ("朔鳞舟", "朔鳞舟", "载具"), ("朔林舟", "朔鳞舟", "载具"), ("朔临舟", "朔鳞舟", "载具")
LAMP, LAMP_HEARD, PORT = ("雾栖灯", "雾栖灯", "物品"), ("务栖灯", "雾栖灯", "物品"), ("镜汐港", "镜汐港", "地点")


def use_store(path):
    """Point the program at one glossary file and forget what was read of another, as a new start does."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy.LEARNED_TERMS_PATH = str(path)
    legacy._LEARNED_PAYLOAD_VIEW.update(key=None, payload=None)
    return path


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", legacy.LEARNED_TERMS_PATH)      # put back afterwards
    yield use_store(tmp_path / "2ByteASR" / "learned_game_terms.json")
    legacy._LEARNED_PAYLOAD_VIEW.update(key=None, payload=None)


def published(version, rows, hub_id="aa-lab", game=GAME):
    document = {"schema": 1, "id": hub_id, "game": game,
                "mappings": [{"from": a, "to": b, "category": c} for a, b, c in rows]}
    library = hub.parse_library(json.dumps(document, ensure_ascii=False).encode("utf-8"), {"id": hub_id})
    entry = {"id": hub_id, "game": game, "title": game, "version": version, "sha256": "0" * 64,
             "path": f"libraries/{hub_id}.json", "size": 9, "rows": len(rows)}
    return entry, library


def preview(version, rows, **kwargs):
    return hub.plan_install(*published(version, rows, **kwargs))


def install(version, rows, **kwargs):
    return hub.apply_install(preview(version, rows, **kwargs)).library_key


def statuses(plan):
    return {(item.row["from"], item.row["to"]): item.status for item in plan.rows}


def own_library(*rows, game=GAME):
    key = legacy.create_learned_content(game, create_new=True)
    for source, target, category in rows:
        assert legacy.add_learned_mapping(key, source, target, category=category)
    return key


def written(key, text, script=None):
    """What the caption says after the glossary was applied."""
    return TermResolver(snapshot_glossaries(legacy, [key]), script=script).resolve(text).text


def in_force(key):
    return {(r["from"], r["to"]) for r in legacy.learned_mappings_for_game(key)
            if r.get("confirmed") and r.get("correction_enabled", True) and (r.get("language") or "und") == "und"}


def libraries():
    return legacy.load_learned_term_payload()["games"]


def row(key, source, target):
    return next(r for r in libraries()[key]["mappings"] if (r["from"], r["to"]) == (source, target))


def card(key, name):
    return next(c for c in names.read_concepts(legacy, key) if c["names"].get("und", {}).get("name") == name)


def translate(key, name, text="Scaleboat"):
    """The term page: open a card, add an English name, save."""
    before = card(key, name)
    after = json.loads(json.dumps(before))
    after["names"]["en"] = names.name_record(text, user_modified=True)
    names.save_concept(legacy, key, after, expected=before)


def delete_card(key, name):
    names.delete_concepts(legacy, key, [card(key, name)["id"]])


# ---------------------------------------------------------------- 停用 and other switches

@pytest.mark.parametrize("version", (1, 2, 3), ids=("down", "same", "up"))
def test_a_switched_off_word_stays_off(store, version):
    key = install(2, [SHIP, SHIP_HEARD, LAMP])
    batch.set_terms_enabled(legacy, [(key, "朔鳞舟")], False)
    assert written(key, "朔林舟") == "朔林舟"
    install(version, [SHIP, SHIP_HEARD, LAMP])
    assert written(key, "朔林舟") == "朔林舟"
    assert in_force(key) == {LAMP[:2]}


def test_a_new_spelling_of_a_switched_off_word_starts_switched_off(store):
    key = install(1, [SHIP, LAMP])
    batch.set_terms_enabled(legacy, [(key, "朔鳞舟")], False)
    install(2, [SHIP, SHIP_HEARD, LAMP])
    assert written(key, "朔林舟") == "朔林舟"
    batch.set_terms_enabled(legacy, [(key, "朔鳞舟")], True)
    assert written(key, "朔林舟") == "朔鳞舟"


def test_a_row_set_aside_stays_aside(store):
    key = install(1, [SHIP, SHIP_HEARD])
    legacy.review_legacy_mappings(key, [SHIP_HEARD[:2]], ignore=True)
    assert written(key, "朔林舟") == "朔林舟"
    install(2, [SHIP, SHIP_HEARD])
    assert written(key, "朔林舟") == "朔林舟"


def test_emphasis_the_user_switched_on_stays_on(store):
    key = install(1, [SHIP])
    legacy.edit_learned_mapping(key, SHIP[:2], *SHIP[:2], category=SHIP[2], emphasis_enabled=True)
    install(2, [SHIP])
    assert row(key, *SHIP[:2]).get("emphasis_enabled") is True


# ---------------------------------------------------------------- words taken away online or by the user

@pytest.mark.parametrize("touch", (lambda key: translate(key, "雾栖灯", "Mistlamp"), lambda key: delete_card(key, "雾栖灯")),
                         ids=("another card translated", "another card deleted"))
def test_a_word_withdrawn_online_goes_although_another_card_was_changed(store, touch):
    key = install(1, [SHIP, SHIP_HEARD, LAMP])
    touch(key)
    install(2, [PORT])
    assert not in_force(key) & {SHIP[:2], SHIP_HEARD[:2]}
    assert written(key, "朔林舟") == "朔林舟"


def test_removing_the_library_leaves_no_rule_behind(store):
    key = own_library(PORT)
    assert install(1, [SHIP, SHIP_HEARD, LAMP]) == key
    delete_card(key, "雾栖灯")
    hub.uninstall("aa-lab")
    assert in_force(key) == {PORT[:2]}
    assert written(key, "朔林舟") == "朔林舟"


def test_switching_a_word_off_and_on_does_not_make_it_the_users(store):
    key = own_library(PORT)
    install(1, [SHIP, SHIP_HEARD, LAMP])
    translate(key, "雾栖灯", "Mistlamp")
    batch.set_terms_enabled(legacy, [(key, "朔鳞舟")], False)
    batch.set_terms_enabled(legacy, [(key, "朔鳞舟")], True)
    hub.uninstall("aa-lab")
    assert in_force(key) == {PORT[:2], LAMP[:2]}


def test_removing_the_library_keeps_the_words_the_user_changed(store):
    key = install(1, [SHIP, SHIP_HEARD, LAMP])
    translate(key, "朔鳞舟")
    hub.uninstall("aa-lab")
    assert key in libraries(), "the library with the user's translation was deleted"
    assert card(key, "朔鳞舟")["names"]["en"]["name"] == "Scaleboat"
    assert LAMP[:2] not in in_force(key)


def test_removing_the_library_keeps_a_word_the_user_added_to_it(store):
    key = install(1, [SHIP])
    names.save_concept(legacy, key, names.concept("ナナシ", "ja"))
    hub.uninstall("aa-lab")
    assert key in libraries(), "the library with the user's word was deleted"
    assert "ja" in {language for c in names.read_concepts(legacy, key) for language in c["names"]}


def test_the_number_of_removed_words_leaves_out_what_stayed(store):
    key = own_library(PORT)
    install(1, [SHIP, SHIP_HEARD, LAMP])
    translate(key, "朔鳞舟")
    assert hub.uninstall("aa-lab") == 1         # "已移除 1 条线上词条；你改过的词条保留。"
    assert in_force(key) == {PORT[:2], SHIP[:2], SHIP_HEARD[:2]}


def test_a_deleted_own_word_that_is_also_online_does_not_come_back(store):
    key = own_library(SHIP)
    install(1, [SHIP, LAMP])
    legacy.delete_learned_mappings(key, [SHIP[:2]])
    install(1, [SHIP, LAMP])
    assert in_force(key) == {LAMP[:2]}


def test_a_word_changed_first_and_deleted_later_does_not_come_back(store):
    key = install(1, [SHIP, LAMP])
    legacy.edit_learned_mapping(key, SHIP[:2], *SHIP[:2], category="角色")
    install(2, [SHIP, LAMP])
    legacy.delete_learned_mappings(key, [SHIP[:2]])
    install(3, [SHIP, LAMP])
    assert in_force(key) == {LAMP[:2]}


def change_card(key, word, **changes):
    """The term page: open a card, change its standard name or its mishearings, save."""
    before = card(key, word)
    after = json.loads(json.dumps(before))
    after["names"]["und"].update(user_modified=True, **changes)
    names.save_concept(legacy, key, after, expected=before)


def test_a_card_the_user_changed_keeps_its_category_when_the_same_word_comes_online(store):
    key = install(1, [("vexera", "Vexara", "物品")])
    change_card(key, "Vexara", mishearings=[])
    install(2, [("Vexara", "Vexara", "角色")])
    assert {r["category"] for r in legacy.learned_mappings_for_game(key) if r["to"] == "Vexara"} == {"物品"}


def test_the_old_name_of_a_renamed_word_does_not_block_a_new_one(store):
    key = install(1, [SHIP_HEARD])
    change_card(key, "朔鳞舟", name="雾栖盏")
    install(2, [("朔鳞舟", "朔鳞号", "载具")])
    assert ("朔鳞舟", "朔鳞号") in in_force(key) and written(key, "朔林舟") == "雾栖盏"


# ---------------------------------------------------------------- a preview that is out of date

def install_old_preview(plan):
    try:
        hub.apply_install(plan)
    except hub.HubError:
        pass                                    # refusing and asking for a new preview is fine


@pytest.mark.parametrize("change", (
    lambda key: delete_card(key, "朔鳞舟"),
    lambda key: legacy.delete_learned_mappings(key, [SHIP[:2], SHIP_HEARD[:2]]),
    lambda key: batch.set_terms_enabled(legacy, [(key, "朔鳞舟")], False)), ids=("card deleted", "rows deleted", "switched off"))
def test_an_old_preview_does_not_undo_what_the_user_did_since(store, change):
    key = install(1, [SHIP, SHIP_HEARD, LAMP])
    plan = preview(2, [SHIP, SHIP_HEARD, LAMP])
    change(key)
    install_old_preview(plan)
    assert not in_force(key) & {SHIP[:2], SHIP_HEARD[:2]}


def test_an_old_preview_does_not_stop_a_rule_added_since(store):
    key = install(1, [LAMP])
    plan = preview(2, [LAMP, ("朔林舟", "朔鳞号", "载具")])
    legacy.add_learned_mapping(key, *SHIP_HEARD[:2], category="载具")
    install_old_preview(plan)
    assert written(key, "朔林舟") == "朔鳞舟"


# ---------------------------------------------------------------- the user's own rules keep working

@pytest.mark.parametrize("own, online, said, script", (
    (("VEXERA", "薇晓拉", "角色"), ("vexera", "Vexara", "角色"), "vexera", None),
    (("朔鳞舟", "朔鳞号", "载具"), SHIP_HEARD, "朔鳞舟", None),
    (("霧棲燈", "霧棲盞", "物品"), LAMP_HEARD, "霧棲燈", "zh-Hant")), ids=("other case", "reverse chain", "Traditional"))
def test_installing_does_not_stop_an_own_rule(store, own, online, said, script):
    key = own_library(own)
    assert written(key, said, script) == own[1]
    install(1, [online, PORT])
    assert written(key, said, script) == own[1]
    assert PORT[:2] in in_force(key)


# ---------------------------------------------------------------- two writers

def other_writer(monkeypatch, action):
    """Run ``action`` in another thread between this program's read and write. Returns what it reported."""
    real, report, started = legacy._touch_glossary_entry, {}, threading.Event()

    def work():
        try:
            report["saved"] = bool(action())
        except (OSError, ValueError) as exc:
            report["refused"] = str(exc)

    def touch(*args, **kwargs):
        if not started.is_set():
            started.set()
            thread = threading.Thread(target=work)
            thread.start()
            thread.join(20)
            assert not thread.is_alive()
        return real(*args, **kwargs)
    monkeypatch.setattr(legacy, "_touch_glossary_entry", touch)
    return report


@pytest.mark.parametrize("what", ("install", "remove"))
def test_a_word_saved_meanwhile_is_not_overwritten(store, monkeypatch, what):
    key = own_library(PORT)
    install(1, [SHIP, LAMP])
    report = other_writer(monkeypatch, lambda: legacy.add_learned_mapping(key, "静汐港", "镜汐港", category="地点"))
    try:
        install(2, [SHIP, LAMP, LAMP_HEARD]) if what == "install" else hub.uninstall("aa-lab")
    except ValueError as exc:                   # "changed elsewhere": nothing was written over it
        report["this one"] = str(exc)
    assert report.get("saved") or report.get("refused")
    if report.get("saved"):
        assert ("静汐港", "镜汐港") in in_force(key), report


# ---------------------------------------------------------------- what works already and must stay

@pytest.mark.parametrize("versions", ((1, 2, 1, 3), (3, 3, 2, 3)), ids=str)
def test_personal_changes_survive_updates_and_downgrades(store, versions):
    online = {1: [SHIP, LAMP], 2: [SHIP, SHIP_HEARD, LAMP], 3: [SHIP, SHIP_HEARD, SHIP_HEARD_2, LAMP, PORT]}
    key = own_library(("朔璘舟", "朔鳞舟", "角色"))
    install(versions[0], online[versions[0]])
    legacy.edit_learned_mapping(key, LAMP[:2], "雾栖灯", "雾栖灯", category="地点")
    for version in versions[1:]:
        install(version, online[version])
        assert row(key, "朔璘舟", "朔鳞舟")["category"] == "角色"
        assert row(key, *LAMP[:2])["category"] == "地点" and "hub" not in row(key, *LAMP[:2])
        assert in_force(key) == {(a, b) for a, b, _c in online[version]} | {("朔璘舟", "朔鳞舟"), LAMP[:2]}


def test_installing_the_same_version_again_changes_nothing(store):
    key = own_library(PORT)
    install(1, [SHIP, SHIP_HEARD, LAMP, PORT])
    legacy.delete_learned_mappings(key, [LAMP[:2]])
    install(1, [SHIP, SHIP_HEARD, LAMP, PORT])
    first = json.loads(store.read_text(encoding="utf-8"))
    install(1, [SHIP, SHIP_HEARD, LAMP, PORT])
    second = json.loads(store.read_text(encoding="utf-8"))
    for payload in (first, second):
        for entry in payload["games"].values():
            for field in ("revision", "updated", "updated_at"):
                entry.pop(field, None)
    assert first["games"] == second["games"]


def test_installing_again_after_a_card_was_changed_changes_nothing(store):
    key = install(1, [("朔林舟", "朔鳞号", "载具")])
    translate(key, "朔鳞号")
    seen = []
    for _ in range(3):
        install(2, [("朔鳞号", "朔鳞号", "载具")])
        entry = json.loads(store.read_text(encoding="utf-8"))["games"][key]
        seen.append((entry["hub"], in_force(key)))
    assert seen[0] == seen[1] == seen[2]


def test_a_second_library_of_the_same_game_is_refused_without_writing(store):
    install(1, [SHIP], hub_id="aa-lab")
    before = store.read_bytes()
    with pytest.raises(hub.HubError):
        install(1, [("朔鳞舟", "朔鳞号", "载具")], hub_id="bb-lab")
    assert store.read_bytes() == before


def test_libraries_of_two_games_do_not_touch_each_other(store):
    first = install(1, [SHIP, SHIP_HEARD], hub_id="aa-lab")
    second = install(1, [("朔林舟", "朔鳞号", "载具")], hub_id="bb-lab", game="琉璃回廊")
    assert first != second
    batch.set_terms_enabled(legacy, [(first, "朔鳞舟")], False)
    install(2, [("朔林舟", "朔鳞号", "载具"), PORT], hub_id="bb-lab", game="琉璃回廊")
    assert written(first, "朔林舟") == "朔林舟" and written(second, "朔林舟") == "朔鳞号"
    hub.uninstall("bb-lab")
    assert set(libraries()) == {first}


def test_ordinary_words_are_not_changed_by_a_default_install(store):
    plan = preview(1, [("落地", "珞砥石", "地点"), ("gg", "GigaGlider", "载具"), ("朔鳞", "朔鳞舟", "载具"), LAMP])
    assert [item.row["to"] for item in plan.rows if item.checked] == ["雾栖灯"]
    key = hub.apply_install(plan).library_key
    for text in ("他一落地就跑到落地窗前", "gg 了我们再来", "朔鳞的光很亮"):
        assert written(key, text) == text


def test_removing_and_installing_again_brings_the_library_back(store):
    key = own_library(PORT)
    install(1, [SHIP, LAMP])
    legacy.delete_learned_mappings(key, [LAMP[:2]])
    hub.uninstall("aa-lab")
    install(1, [SHIP, LAMP])
    assert in_force(key) == {PORT[:2], SHIP[:2], LAMP[:2]}


def test_undo_after_an_update_does_not_bring_back_an_old_state(store):
    key = install(1, [SHIP, LAMP])
    edit = batch.delete_terms(legacy, [(key, "朔鳞舟")])
    install(2, [SHIP, LAMP, PORT])
    before = store.read_bytes()
    with pytest.raises(ValueError):
        edit.undo(legacy)
    assert store.read_bytes() == before and SHIP[:2] not in in_force(key)


def test_a_record_written_by_an_older_version_still_updates(store):
    key = install(1, [SHIP, LAMP])
    payload = json.loads(store.read_text(encoding="utf-8"))
    payload["games"][key]["hub"].pop("kept", None)      # a field that older versions do not write
    store.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    use_store(store)
    install(2, [SHIP, PORT])
    assert in_force(key) == {SHIP[:2], PORT[:2]}


KILLED = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1]); os.environ["TWOBYTEASR_TEST_ROOT"] = sys.argv[2]
from twobyteasr.test_isolation import install; install()
from tests import test_online_library_keeps_the_users_words as t
from twobyteasr.storage import atomic_files
t.use_store(sys.argv[3])
real, point = atomic_files.replace_atomic, sys.argv[4]
def die(temporary, target):
    if point == "after":
        real(temporary, target)
    os._exit(23)
if point == "flush":
    atomic_files.os.fsync = lambda _fd: os._exit(23)
else:
    atomic_files.replace_atomic = die
if sys.argv[5] == "install":
    t.install(2, [t.SHIP, t.SHIP_HEARD, t.PORT])
else:
    t.hub.uninstall("aa-lab")
"""


@pytest.mark.parametrize("what", ("install", "remove"))
@pytest.mark.parametrize("point", ("flush", "before", "after"))
def test_a_killed_program_leaves_the_old_or_the_new_library(store, point, what):
    key = own_library(("朔璘舟", "朔鳞舟", "角色"))
    install(1, [SHIP, LAMP])
    legacy.delete_learned_mappings(key, [LAMP[:2]])
    before = store.read_bytes()
    root = store.parents[1] / "tmp" / "child"
    root.mkdir(parents=True)
    done = subprocess.run([sys.executable, "-c", KILLED, str(ROOT), str(root), str(store), point, what],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    assert done.returncode == 23, done.stderr[-2000:]
    use_store(store)                            # started again
    if point != "after":
        assert store.read_bytes() == before
    mine = ("朔璘舟", "朔鳞舟")
    if what == "install":
        install(2, [SHIP, SHIP_HEARD, PORT])
        assert in_force(key) == {mine, SHIP[:2], SHIP_HEARD[:2], PORT[:2]}
        install(1, [SHIP, LAMP])
        assert in_force(key) >= {mine, SHIP[:2]}
    else:
        hub.uninstall("aa-lab")
        assert in_force(key) == {mine}
