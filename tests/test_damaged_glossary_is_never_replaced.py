"""詞庫檔壞掉（當機寫到一半、被別的程式改壞）時，任何寫入都不可以把它換成一份空的。

歷史問題：讀不懂的檔案被當成「沒有詞」，下一次儲存就把使用者幾年的詞清空。
每一個會寫詞庫的入口都要拒絕，並讓原檔一個位元組都不變，才救得回來。
"""
import json

import pytest

import subtitle_core as legacy
from tests.test_glossary_hub import ROWS_V1, _entry, _library_doc
from twobyteasr.glossary import glossary_hub, multilingual_terms, term_batch, term_editing
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore

LIBRARY = "library:one"
GOOD = {"schema": 2, "games": {LIBRARY: {"game": "测试", "library_id": LIBRARY, "mappings": [
    {"from": "旧词", "to": "旧词", "category": "其他", "confirmed": True, "origin": "手动"}]}}}
CUT_SHORT = json.dumps(GOOD, ensure_ascii=False).encode("utf-8")[:-20]
DAMAGE = {"cut short": CUT_SHORT, "not a library": b'["a", "b"]', "empty": b"", "not text": b"\xff\xfe\x00bad"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "learned.json"
    path.write_text(json.dumps(GOOD, ensure_ascii=False), "utf-8")
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(path))
    return path


def add_one():
    return lambda: legacy.add_learned_mapping("测试", "新词", "新词")


def add_many():
    rows = [{"from": "新词", "to": "新词", "category": "其他"}]
    return lambda: term_batch.add_terms(legacy, LIBRARY, rows)


def delete_many():
    return lambda: term_batch.delete_terms(legacy, [term_batch.TermRef(LIBRARY, "旧词")])


def undo_delete():
    edit = term_batch.delete_terms(legacy, [term_batch.TermRef(LIBRARY, "旧词")])
    assert edit.count == 1
    return lambda: edit.undo(legacy)


def save_name():
    return lambda: multilingual_terms.save_concept(legacy, LIBRARY, multilingual_terms.concept("新词"))


def undo_term_edit():
    before = json.loads(json.dumps(GOOD["games"][LIBRARY]))
    edit = term_editing.LibraryEdit(LIBRARY, None, before)
    return lambda: edit.undo(legacy)


def install_online():
    plan = glossary_hub.plan_install(_entry(1, ROWS_V1), _library_doc(ROWS_V1))
    return lambda: glossary_hub.apply_install(plan)


def remove_online():
    glossary_hub.apply_install(glossary_hub.plan_install(_entry(1, ROWS_V1), _library_doc(ROWS_V1)))
    return lambda: glossary_hub.uninstall("genshin")


def confirm_candidate():
    return lambda: legacy.confirm_learning_candidate("测试", "九词", "旧词")


def confirm_candidates():
    rows = [{"from": "九词", "to": "旧词", "category": "其他"}, {"from": "新词", "to": "新词", "category": "其他"}]
    return lambda: legacy.confirm_learning_candidates("测试", rows)


def import_rows():
    return lambda: legacy.import_reviewed_mappings("测试", [{"from": "新词", "to": "新词"}])


def set_row_aside():
    return lambda: legacy.review_legacy_mappings("测试", [("旧词", "旧词")])


WRITERS = [add_one, add_many, confirm_candidate, confirm_candidates, import_rows, set_row_aside,
           delete_many, undo_delete, save_name, undo_term_edit, install_online, remove_online]


@pytest.mark.parametrize("prepare", WRITERS)
def test_the_writer_works_on_a_healthy_library(store, prepare):
    """不然下面的「檔案沒變」可能只是因為這個入口根本沒有寫。"""
    write = prepare()
    before = store.read_bytes()
    write()
    assert store.read_bytes() != before


@pytest.mark.parametrize("damage", DAMAGE)
@pytest.mark.parametrize("prepare", WRITERS)
def test_a_damaged_library_is_refused_and_left_as_it_is(store, prepare, damage):
    write = prepare()
    store.write_bytes(DAMAGE[damage])
    with pytest.raises((ValueError, OSError)):
        write()
    assert store.read_bytes() == DAMAGE[damage]


@pytest.fixture
def learning(store, tmp_path):
    learning = GlossaryLearningStore(tmp_path / "learning.json")
    assert learning.record_manual_edit("他用了芙宁那的技能", "他用了芙宁娜的技能", token="first")
    return learning


LEARNING_WRITERS = {
    "learn": lambda s, one: s.record_manual_edit("星见鸦登来了", "星见雅登来了", token="second"),
    "ignore": lambda s, one: s.ignore([one]),
    "undo": lambda s, one: s.revert_evidence(["first"]),
    "edit": lambda s, one: s.edit_candidate(one, "芙宁那", "芙宁娜", LIBRARY),
}


@pytest.mark.parametrize("writer", LEARNING_WRITERS)
def test_the_learning_writer_works_on_healthy_data(learning, writer):
    before = learning.path.read_bytes()
    LEARNING_WRITERS[writer](learning, learning.pending()[0]["id"])
    assert learning.path.read_bytes() != before


@pytest.mark.parametrize("damage", DAMAGE)
@pytest.mark.parametrize("writer", LEARNING_WRITERS)
def test_damaged_learning_data_is_left_as_it_is(learning, writer, damage):
    one = learning.pending()[0]["id"]
    learning.path.write_bytes(DAMAGE[damage])
    with pytest.raises((ValueError, OSError)):
        LEARNING_WRITERS[writer](learning, one)
    assert learning.path.read_bytes() == DAMAGE[damage]
