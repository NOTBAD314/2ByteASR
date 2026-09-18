"""VII 轮：完整建库引擎纯函数测试（无网络、无真实词库写入）。"""

from __future__ import annotations

import json

import pytest

from twobyteasr import glossary_build as gb
from twobyteasr.glossary_skill import (
    SearchedTerm,
    diff_term_updates,
    quote_normalize_term,
)


# ---------------------------------------------------------------- 归一

def test_quote_normalize_variants_collapse():
    assert quote_normalize_term("「11号」") == quote_normalize_term("11号")
    assert quote_normalize_term("《绝区零》") == quote_normalize_term("绝区零")
    assert quote_normalize_term(" 希格莉德 ") == "希格莉德"


def test_diff_treats_quoted_existing_as_duplicate():
    candidate = SearchedTerm(
        term="11号",
        category="角色",
        category_key="character",
        sources=({"url": "https://a.b/c", "title": ""},),
        verification="page_verified",
    )
    diffs = diff_term_updates(
        [candidate],
        existing_terms=["「11号」"],
        confirmed_pairs=[],
        excluded_terms=[],
    )
    assert diffs == []  # 引号变体不算新增（幂等）


def test_diff_flags_cross_game_term_not_default_checked():
    candidate = SearchedTerm(
        term="马娘",
        category="角色",
        category_key="character",
        sources=({"url": "https://a.b/c", "title": ""},),
    )
    diffs = diff_term_updates(
        [candidate],
        existing_terms=[],
        confirmed_pairs=[],
        excluded_terms=[],
        cross_game_terms=["马娘"],
    )
    assert len(diffs) == 1
    assert diffs[0].cross_game is True
    assert diffs[0].checked_by_default is False


# ---------------------------------------------------------------- 目录发现

def test_normalize_catalogs_filters_and_caps():
    payload = {
        "current_version": "1.8",
        "version_note": "新角色居多",
        "catalogs": [
            {"url": "https://wiki.a/agents", "title": "代理人一览", "covers": "characters"},
            {"url": "https://wiki.a/agents", "title": "dup", "covers": "characters"},  # 重复 URL
            {"url": "http://insecure/x", "title": "http", "covers": "misc"},          # 非 https
            {"url": "https://wiki.a/weapons", "title": "音擎图鉴", "covers": "weapons"},
        ],
    }
    result = gb.normalize_catalogs(payload)
    urls = [item["url"] for item in result["catalogs"]]
    assert urls == ["https://wiki.a/agents", "https://wiki.a/weapons"]
    assert result["current_version"] == "1.8"


def test_normalize_catalogs_rejects_empty():
    with pytest.raises(ValueError):
        gb.normalize_catalogs({"catalogs": []})


# ---------------------------------------------------------------- 名称提取

ROSTER_HTML = """
<html><body>
<table><tr><th>代理人</th><th>属性</th></tr>
<tr><td>安比</td><td>电</td></tr>
<tr><td>「11号」</td><td>火</td></tr>
<tr><td>编辑</td><td>噪音</td></tr></table>
<ul><li>青衣</li><li>朱鸢</li></ul>
</body></html>
"""


def test_extract_catalog_names_filters_existing_and_noise():
    pages = {"https://wiki.a/agents": ROSTER_HTML}
    catalogs = [{"url": "https://wiki.a/agents", "title": "代理人一览", "covers": "characters"}]
    entries = gb.extract_catalog_names(
        pages, catalogs, existing_terms=["安比", "「11号」"]
    )
    names = [entry.name for entry in entries]
    assert "青衣" in names and "朱鸢" in names
    assert "安比" not in names and "11号" not in names   # 引号归一后视为已有
    assert "编辑" not in names                            # 停用词
    assert all(entry.source_url == "https://wiki.a/agents" for entry in entries)
    assert entries[0].hint_key  # 有类别提示


# ---------------------------------------------------------------- 整理批

def _entry(name: str) -> gb._NameEntry:
    return gb._NameEntry(
        name=name, hint_key="character",
        source_url="https://wiki.a/agents", title="代理人一览", context="",
    )


def test_enrich_messages_carry_source_table_and_names():
    batch = [_entry("青衣"), _entry("朱鸢")]
    table = gb._enrich_source_table(batch)
    messages = gb.build_enrich_messages("绝区零", batch, table, today="2026-09-18")
    payload = json.loads(messages[1]["content"])
    assert payload["names"][0]["name"] == "青衣"
    assert payload["sources"][0]["id"].startswith("s")
    assert payload["sources"][0]["url"] == "https://wiki.a/agents"
    assert "不得新增清单外的名称" in messages[0]["content"]


def test_normalize_enriched_maps_source_ids_and_drops_unknown():
    batch = [_entry("青衣"), _entry("朱鸢")]
    table = [{"id": "s1", "url": "https://wiki.a/agents", "title": "代理人一览"}]
    payload = {
        "results": [
            {
                "name": "青衣", "category": "角色", "aliases": ["青衣姐"],
                "priority": "core", "sources": ["s1"], "evidence": "目录页在列",
            },
            {"name": "朱鸢", "category": "角色", "keep": False},
            {"name": "发明的词", "category": "角色"},   # 不在清单 → 丢弃
            {"name": "马娘", "category": "玩家用语", "aliases": ["青衣"], "priority": "optional",
             "sources": ["s1"]},                        # 改写名（清单外）→ 丢弃
        ]
    }
    terms = gb.normalize_enriched(payload, batch, table)
    assert [term.term for term in terms] == ["青衣"]
    term = terms[0]
    assert term.verification == "page_verified"
    assert term.sources[0]["url"] == "https://wiki.a/agents"
    assert term.aliases == ("青衣姐",)


def test_normalize_enriched_requires_results_array():
    with pytest.raises(ValueError):
        gb.normalize_enriched({"nope": 1}, [], [])


# ---------------------------------------------------------------- 跨游戏

class _FakeLegacy:
    def load_learned_term_payload(self):
        return {
            "games": {
                "zzz": {"game": "绝区零", "mappings": [
                    {"from": "安比", "to": "安比"},
                ]},
                "uma": {"game": "赛马娘", "mappings": [
                    {"from": "马娘", "to": "马娘"},
                ]},
            }
        }


def test_other_game_canonical_terms_excludes_current_game():
    terms = gb.other_game_canonical_terms(_FakeLegacy(), "绝区零")
    assert "马娘" in terms
    assert "安比" not in terms


# ---------------------------------------------------------------- 检查点

def test_checkpoint_term_roundtrip():
    term = SearchedTerm(
        term="青衣", category="角色", category_key="character",
        aliases=("青衣姐",), priority="core", formality="official",
        sources=({"url": "https://wiki.a/agents", "title": "代理人一览"},),
        evidence="目录页在列", verification="page_verified",
    )
    data = gb.serialize_term(term)
    assert json.loads(json.dumps(data)) == data  # 可 JSON 序列化
    restored = gb._deserialize_term(data)
    assert restored.term == term.term
    assert restored.aliases == term.aliases
    assert restored.verification == "page_verified"
    assert restored.sources == term.sources


def test_checkpoint_entry_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    entry = _entry("青衣")
    payload = gb._checkpoint_payload(
        "绝区零", [{"url": "https://wiki.a/agents", "title": "t", "covers": "characters"}],
        [entry], {"青衣"}, [], "1.8", "note", False,
    )
    gb.save_task_checkpoint("task-x", payload)
    loaded = gb.load_task_checkpoint("task-x")
    assert loaded is not None
    assert loaded["names"][0]["name"] == "青衣"
    assert loaded["processed"] == ["青衣"]
    restored_entry = gb._deserialize_entry(loaded["names"][0])
    assert restored_entry.source_url == entry.source_url


# ---------------------------------------------------------------- 引擎编排（伪 provider/网络）

class _FakeProvider:
    """按 schema 分发（目录发现 / 整理批 / 社区用语），与调用顺序无关。"""

    def __init__(self):
        self.calls: list[dict] = []

    def structured_complete(self, messages, schema, **kwargs):
        self.calls.append({"messages": messages, "enable_search": kwargs.get("enable_search")})
        props = (schema.get("properties") or {})
        if "catalogs" in props:  # 目录发现
            return {
                "current_version": "1.8",
                "version_note": "",
                "catalogs": [
                    {"url": "https://wiki.a/agents", "title": "代理人一览", "covers": "characters"},
                ],
            }, {"search_evidence": True}
        if "results" in props:  # 整理批
            return {
                "results": [
                    {"name": "青衣", "category": "角色", "aliases": [], "priority": "core",
                     "sources": ["s1"], "evidence": "目录页在列"},
                    {"name": "朱鸢", "category": "角色", "aliases": [], "priority": "recommended",
                     "sources": ["s1"], "evidence": "目录页在列"},
                ]
            }, {}
        # 社区用语
        return {
            "terms": [
                {"term": "深渊", "category": "玩家用语", "aliases": [], "priority": "optional",
                 "sources": ["https://bbs.a/thread/1"], "evidence": "社区讨论"},
            ]
        }, {"search_evidence": True}


class _EngineLegacy:
    RUNTIME_GAME_NAME = ""
    RUNTIME_SETTINGS = {}

    def load_active_game_lexicon_names(self, include_hidden=True):
        return [], []

    def builtin_reference_terms_for_game(self, game, include_hidden=True):
        return []

    def learned_canonical_terms(self, game=None):
        return []

    def user_confirmed_mappings_for_game(self, game):
        return []

    def hidden_reference_terms_for_game(self, game):
        return []

    def learned_content_type(self, name):
        return "game"

    def load_learned_term_payload(self):
        return {"games": {}}


def _patch_capability(monkeypatch, provider):
    from twobyteasr import glossary_build as gbuild
    from twobyteasr import glossary_skill as gskill

    monkeypatch.setattr(
        gskill, "detect_search_capability",
        lambda settings: {
            "provider_search": True, "url_fetch": False, "reason": "", "transport": "grok_cli",
            "model": "grok-test", "service": "Grok CLI",
        },
        raising=True,
    )
    # 引擎模块内 from-import 的引用也要替换
    monkeypatch.setattr(gbuild, "detect_search_capability", gskill.detect_search_capability)
    monkeypatch.setattr(gbuild, "_structured_call",
                        lambda provider_, settings, messages, schema, **kw: provider.structured_complete(messages, schema, **kw))


def test_run_full_library_update_end_to_end(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    provider = _FakeProvider()
    _patch_capability(monkeypatch, provider)
    monkeypatch.setattr(gb, "fetch_catalog_pages",
                        lambda catalogs, **kw: {"https://wiki.a/agents": ROSTER_HTML})
    events: list[tuple[str, str]] = []
    snapshots: list[int] = []
    checkpoints: list[dict] = []

    result = gb.run_full_library_update(
        _EngineLegacy(),
        "绝区零",
        {},
        report=lambda stage, note, counters: events.append((stage, note)),
        cancel_check=lambda: False,
        checkpoint_writer=lambda payload: checkpoints.append(dict(payload)),
        on_candidates=lambda cands: snapshots.append(len(cands)),
    )
    assert result["mode"] == "full"
    assert result["search_evidence"] is True
    stats = result["build_stats"]
    assert stats["names_extracted"] >= 2
    assert stats["batches_total"] == 1
    assert stats["community_terms"] == 1
    assert stats["page_verified"] >= 2
    terms = {d.term.term for d in result["diffs"] if d.change_type == "new"}
    assert {"青衣", "朱鸢", "深渊"} <= terms
    # 阶段顺序
    stages = [stage for stage, _ in events]
    assert stages[0] == "目录检索"
    assert "分批整理" in stages and "社区用语" in stages and "汇总比对" in stages
    # 快照与检查点都推过
    assert snapshots and checkpoints
    assert checkpoints[-1]["community_done"] is True


def test_run_full_library_update_requires_search(monkeypatch):
    from twobyteasr import glossary_build as gbuild
    from twobyteasr import glossary_skill as gskill
    from twobyteasr.glossary_skill import GlossarySearchError

    monkeypatch.setattr(gskill, "detect_search_capability",
                        lambda s: {"provider_search": False, "reason": "no"})
    monkeypatch.setattr(gbuild, "detect_search_capability", gskill.detect_search_capability)
    with pytest.raises(GlossarySearchError) as excinfo:
        gb.run_full_library_update(_EngineLegacy(), "绝区零", {})
    assert excinfo.value.code == "unsupported_search"


def test_resume_skips_discovery(monkeypatch, tmp_path):
    """resume 检查点：不再调用目录发现（provider 只会收到整理批+社区请求）。"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    provider = _FakeProvider()
    _patch_capability(monkeypatch, provider)
    resume = {
        "names": [
            {"name": "青衣", "hint_key": "character", "source_url": "https://wiki.a/agents",
             "title": "代理人一览", "context": ""},
        ],
        "catalogs": [{"url": "https://wiki.a/agents", "title": "代理人一览", "covers": "characters"}],
        "processed": [],
        "candidates": [],
        "community_done": False,
        "current_version": "1.8",
        "version_note": "",
    }
    result = gb.run_full_library_update(
        _EngineLegacy(), "绝区零", {}, resume=resume,
    )
    # provider 第 1 次调用应是整理批（无搜索），而不是目录发现
    assert provider.calls[0]["enable_search"] is False
    assert result["build_stats"]["names_extracted"] == 1
