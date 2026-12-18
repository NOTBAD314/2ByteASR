"""Built-in Silver Palace (白银之城) glossary profile, lexicons, and resolution."""

from __future__ import annotations

import json
from pathlib import Path

import subtitle_core as legacy
from twobyteasr.glossary.catalog_metadata import (
    BUILTIN_GAME_PROFILES,
    canonicalize_runtime_game_name,
)
from twobyteasr.glossary.glossary_lint import lint_rows
from twobyteasr.glossary.smart_glossary import BuiltinGlossarySource, STATUS_BUILTIN
from twobyteasr.glossary.terminology import TermResolver, snapshot_glossaries

ROOT = Path(__file__).resolve().parents[1]


def test_silver_palace_registered_and_canonicalized():
    assert "白银之城" in BUILTIN_GAME_PROFILES
    assert canonicalize_runtime_game_name("白银之城") == "白银之城"
    assert canonicalize_runtime_game_name("Silver Palace") == "白银之城"


def test_silver_palace_profile_terms_and_lexicon_counts():
    data = json.loads((ROOT / "game_profiles.json").read_text(encoding="utf-8"))
    profile = data["profiles"]["白银之城"]
    terms = profile["terms"]
    names = {item["canonical"] for item in terms}
    required = (
        "白银之城", "厄什栗", "灰姑娘", "馨西亚二世", "库拉蒂", "汀思黎",
        "考狄莱", "雷可司", "红蔷薇", "雾宁", "海基", "法索", "阿芙",
        "尔阁", "摩戈", "边沁", "反应釜", "液态银马", "潮汐骑士团",
        "希尔伯特旅馆", "动机卡", "破幕", "行装", "盎司",
    )
    for term in required:
        assert term in names
    assert len(terms) >= 60

    for rel in ("lexicons/silver_palace_characters.json", "lexicons/silver_palace_terms.json"):
        lexicon = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        entries = lexicon["entries"]
        entry_names = [row["name"] for row in entries]
        assert lexicon["entry_count"] == len(entries)
        assert lexicon["unique_name_count"] == len(set(entry_names)) == len(entries)


def test_silver_palace_profile_passes_glossary_lint():
    data = json.loads((ROOT / "game_profiles.json").read_text(encoding="utf-8"))
    terms = data["profiles"]["白银之城"]["terms"]
    rows = []
    for item in terms:
        canonical = item["canonical"]
        rows.append({"from": canonical, "to": canonical})
        for alias in item.get("aliases", ()):
            rows.append({"from": alias, "to": canonical})
    assert lint_rows(rows) == []


def test_silver_palace_snapshot_resolver_and_builtin_source(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(tmp_path / "learned.json"))
    snapshot = snapshot_glossaries(legacy, ["白银之城"])
    assert len(snapshot.libraries) == 1
    library = snapshot.libraries[0]
    assert library.found
    assert len(library.terms) >= 60
    assert "电激" in library.reference_terms
    assert "艾尔宁" in library.reference_terms

    resolver = TermResolver(snapshot)
    assert not resolver.conflicts
    assert resolver.resolve("厄什丽和反应斧在希尔伯特旅社").text == "厄什栗和反应釜在希尔伯特旅馆"

    payload = json.loads((ROOT / "game_profiles.json").read_text(encoding="utf-8-sig"))
    candidates = BuiltinGlossarySource(payload, ROOT).collect("白银之城")
    assert len(candidates) >= 120
    assert all(c.status == STATUS_BUILTIN for c in candidates)
    candidate_names = {c.term for c in candidates}
    assert {"厄什栗", "反应釜", "希尔伯特旅馆", "电激"} <= candidate_names
