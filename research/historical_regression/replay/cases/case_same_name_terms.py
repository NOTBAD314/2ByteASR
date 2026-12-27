"""R14: two translations of one name, told apart by their notes, are no longer checked at all.

Until 1.0.1 a sentence that used neither translation was held back for review. 1.0.2 calls every such pair a conflict,
whatever its notes say, and leaves conflicts out of the check. The prompt still asks the model to choose by the note, so
nothing notices when it does not.
"""
import importlib

import pytest


def terms():
    for name in ("twobyteasr.glossary.translation_terms", "twobyteasr.translation_terms"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    pytest.skip("HRM: 此版沒有譯名約定")


def policy(*rows):
    return {"version": 1, "enabled": True, "selected_ids": ["names"], "libraries": [
        {"id": "names", "name": "names", "source_language": "ja", "target_language": "zh-Hans", "terms": list(rows)}]}


APPLE = policy(dict(source="Apple", target="苹果公司", context="仅公司名称"), dict(source="Apple", target="苹果", context="仅水果"))


def issues(module, translation):
    if not hasattr(module, "validation_issues"):
        pytest.skip("HRM: 此版沒有譯名檢查")
    return module.validation_issues("Apple", translation, module.relevant(APPLE, "ja", "zh-Hans", "Apple"))


def test_a_sentence_with_neither_name_is_held_back():
    assert issues(terms(), "我吃了一个水果")


def test_either_name_is_accepted():
    module = terms()
    assert not issues(module, "我吃了一个苹果") and not issues(module, "苹果公司发布了新品")
