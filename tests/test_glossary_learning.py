import json

from twobyteasr.glossary_learning import GlossaryLearningStore, extract_term_replacements


def test_three_manual_corrections_become_pending_and_accept_to_selected_glossary(tmp_path):
    store = GlossaryLearningStore(tmp_path / "learning.json")
    for index in range(3):
        changed = store.record_manual_edit(
            f"这里是那维来特第{index}段",
            f"这里是那维莱特第{index}段",
            project="原神直播.2byteproj",
            speaker="S01",
            context="这里是那维莱特",
        )
        assert changed

    pending = store.pending()
    assert len(pending) == 1
    assert pending[0]["original_term"] == "那维来特"
    assert pending[0]["corrected_term"] == "那维莱特"
    assert pending[0]["occurrence_count"] == 3
    calls = []

    def add_mapping(glossary, source, target, **metadata):
        calls.append((glossary, source, target, metadata))
        return True

    assert store.accept([pending[0]["id"]], "原神", add_mapping=add_mapping) == 1
    assert calls[0][:3] == ("原神", "那维来特", "那维莱特")
    assert store.pending() == []
    payload = json.loads((tmp_path / "learning.json").read_text(encoding="utf-8"))
    assert payload["candidates"][0]["accepted_glossary"] == "原神"


def test_general_sentence_edits_and_ai_edits_are_not_learned(tmp_path):
    store = GlossaryLearningStore(tmp_path / "learning.json")
    assert extract_term_replacements("今天天气真的不错我们出门吧", "这句话已经被彻底改写成另一句") == []
    assert store.record_manual_edit("一整句普通字幕", "另一整句普通字幕") == []
    assert store.record_manual_edit("那维来特", "那维莱特", origin="ai_apply") == []
    assert not (tmp_path / "learning.json").exists()


def test_ignored_candidate_does_not_resurface(tmp_path):
    store = GlossaryLearningStore(tmp_path / "learning.json", threshold=2)
    store.record_manual_edit("那维来特登场", "那维莱特登场")
    store.record_manual_edit("欢迎那维来特", "欢迎那维莱特")
    candidate = store.pending()[0]
    assert store.ignore([candidate["id"]]) == 1
    store.record_manual_edit("又是那维来特", "又是那维莱特")
    assert store.pending() == []


def test_xingjian_correction_is_compact_persistent_and_filters_automatic_origins(tmp_path):
    path = tmp_path / "learning.json"
    store = GlossaryLearningStore(path, threshold=2)
    assert store.record_manual_edit("我觉得星见鸦很强", "我觉得星见雅很强", origin="safe_fix") == []
    assert store.record_manual_edit("我觉得星见鸦很强", "我觉得星见雅很强", origin="llm") == []
    store.record_manual_edit("我觉得星见鸦很强", "我觉得星见雅很强", origin="user_edit", project="绝区零")
    store.record_manual_edit("星见鸦登场", "星见雅登场", origin="search_replace", project="绝区零")

    candidate = GlossaryLearningStore(path, threshold=2).pending()[0]
    assert (candidate["original_term"], candidate["corrected_term"]) == ("星见鸦", "星见雅")
    assert candidate["occurrence_count"] == 2
    assert candidate["confidence"] > 0.5
    assert candidate["accepted"] is False
    assert candidate["ignored"] is False
