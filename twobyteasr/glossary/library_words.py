"""The words of one library: its cards from what the user confirmed and what came with the program, and
how many there are (2026-12-21).

The term library page and Home write the same number: both count here. Home used to count only the
confirmed words and said a library was empty while the page said 453.
"""
from __future__ import annotations

import json
from pathlib import Path

from .catalog_metadata import (
    hidden_references, lexicon_names, profile_lexicon_paths, profile_of, profile_reference_names, unmoved_user_rows,
)

_REFERENCE_CATEGORY_LABELS = {
    "character": "角色",
    "spirit": "角色",
    "skill": "技能",
    "item": "物品",
    "equipment": "装备",
    "material": "材料",
    "merchandise_name": "周边",
    "merchandise_term": "周边",
    "boss": "Boss",
    "location": "地点",
    "region": "地点",
    "mechanic": "机制",
    "game_mechanic": "机制",
    "game_system": "机制",
    "faction": "阵营",
    "event": "活动",
    "community": "玩家用语",
    "spoken_game_abbreviation": "玩家用语",
    "spoken_skill_abbreviation": "玩家用语",
    "game_term": "游戏术语",
    "game_collocation": "常用搭配",
    "common_collocation": "常用搭配",
    "art_term": "美术术语",
    "term": "术语",
    "currency": "货币",
    "other": "其他",
}


def term_library_game_names(legacy, current_game: str = "") -> list[str]:
    """Build the independent term-library game index in useful display order."""
    canonical = legacy.canonicalize_runtime_game_name
    identity = legacy.runtime_game_identity
    candidates = [canonical(current_game)]
    candidates.extend(getattr(legacy, "BUILTIN_GAME_PROFILES", ()))
    profiles = getattr(legacy, "load_game_profiles", lambda: {})()
    if isinstance(profiles, dict):
        candidates.extend(profiles.keys())
    candidates.extend(legacy.load_runtime_game_history())
    names = getattr(legacy, "learned_game_names", None)
    if names is not None:
        candidates.extend(canonical(value) for value in names())
    else:
        load = (getattr(legacy, "_learned_term_payload_view", None)
                or getattr(legacy, "load_learned_term_payload", lambda: {}))
        payload = load()
        games = payload.get("games", {}) if isinstance(payload, dict) else {}
        if isinstance(games, dict):
            candidates.extend(canonical(entry.get("game","")) for entry in games.values() if isinstance(entry,dict))

    result = []
    seen = set()
    for value in candidates:
        game_name = canonical(str(value or ""))
        game_key = identity(game_name)
        hidden = getattr(
            legacy, "is_runtime_game_profile_hidden", lambda _name: False
        )(game_name)
        if game_name and game_key and game_key not in seen and not hidden:
            result.append(game_name)
            seen.add(game_key)
    return result


def reference_category_label(raw: str) -> str:
    key = str(raw or "").strip().casefold()
    return _REFERENCE_CATEGORY_LABELS.get(key, str(raw or "其他").strip() or "其他")


def reference_names(legacy, game_name, library_id):
    """(全部参考名, 资料构成, 已隐藏参考名)——统一主列表的数据底座。"""
    if str(library_id).startswith("library:"):
        return [], [], []
    profile = profile_of(legacy.load_game_profiles(), game_name)
    names, loaded = lexicon_names(profile_lexicon_paths(profile, legacy.SCRIPT_DIR), game_name)
    profile_terms = profile_reference_names(profile)
    names = list(dict.fromkeys([*names, *profile_terms]))
    if profile_terms:
        loaded = [*loaded, ("profile", len(profile_terms), len(set(profile_terms)))]
    identity = legacy.runtime_game_identity(legacy.canonicalize_runtime_game_name(game_name))
    hidden = sorted(hidden_references(legacy._learned_term_payload_view().get("games", {}).get(identity)))
    return names, loaded, hidden


def reference_entries(legacy, game_name, names, hidden):
    """内置参考条目（含隐藏标记与 profile 别名/分类），用于统一主列表。"""
    names, hidden = set(names), set(hidden)
    entries: dict[str, dict] = {}
    profile = profile_of(legacy.load_game_profiles(), game_name)
    for path in profile_lexicon_paths(profile, legacy.SCRIPT_DIR):
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, TypeError):
            continue
        category = reference_category_label(str(payload.get("category") or "其他"))
        source = str(payload.get("attribution") or Path(path).name)
        for item in payload.get("entries", []):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if name and name in names:
                entries.setdefault(name, {
                    "name": name,
                    "category": category,
                    "source": source,
                    "aliases": list(item.get("aliases") or []),
                    "hidden": name in hidden,
                })
    for item in profile.get("terms", []):
        if not isinstance(item, dict):
            continue
        canonical = str(item.get("canonical") or "").strip()
        if not canonical or canonical not in names:
            continue
        entry = entries.setdefault(canonical, _plain_entry(canonical, hidden))
        category = reference_category_label(str(item.get("category") or ""))
        if category and category != "其他":
            entry["category"] = category
        for alias in item.get("aliases", []):
            alias = str(alias or "").strip()
            if alias and alias != canonical and alias not in entry["aliases"]:
                entry["aliases"].append(alias)
    for name in names:
        entries.setdefault(name, _plain_entry(name, hidden))
    return sorted(entries.values(), key=lambda entry: entry["name"])


def _plain_entry(name, hidden):
    return {"name": name, "category": "其他", "source": "内置资料", "aliases": [], "hidden": name in hidden}


def cards_from_sources(mappings, references, concepts):
    from .glossary_skill import quote_normalize_term
    from .multilingual_terms import card_rows
    confirmed_names = {quote_normalize_term(str(row["to"])) for row in mappings
                       if isinstance(row, dict) and row.get("from") and row.get("to")}
    represented = {n['name'] for c in concepts for n in c['names'].values()}
    represented.update(k[1] for c in concepts for k in c.get('legacy_keys', ()))
    return [*reference_cards(confirmed_names, represented, references), *card_rows(concepts)]


def reference_cards(confirmed_names, represented, references):
    from .glossary_skill import quote_normalize_term
    rows = []
    seen_reference_keys: set[str] = set()
    for entry in references:
        name = entry["name"]
        name_key = quote_normalize_term(name)
        if name_key in confirmed_names or name_key in seen_reference_keys:
            continue  # already shown as a confirmed row / 引号变体已合并
        seen_reference_keys.add(name_key)
        hidden = bool(entry.get("hidden"))
        aliases = [
            alias
            for alias in (entry.get("aliases", ()) or [])
            if quote_normalize_term(alias) != name_key
        ]
        term_text = name + (f"（别名 {'、'.join(aliases[:3])}）" if aliases else "")
        rows.append({
            "term_text": term_text,
            "category": entry.get("category", "其他"),
            "origin_labels": ["内置参考"],
            "status": "hidden" if hidden else "reference",
            "raw": None,
            "source": name,
            "target": name,
            "reference": entry,
            "actions": ("恢复",) if hidden else ("确认", "隐藏"),
            "tooltip": "\n".join(filter(None, [
                f"资料：{entry.get('source', '')}",
                "用户已隐藏，不参与识别弱候选" if hidden else "参考词条：按本批声音证据筛选为弱候选，不会直接机械替换字幕",
            ])),
            "searchable": " ".join([name, *aliases, entry.get("category", ""), entry.get("source", "")]).lower(),
        })
    return [r for r in rows if r['target'] not in represented]


def group_rows(rows: list[dict]) -> list[dict]:
    """One card per correct spelling (2026-11-03): confirmed mappings that
    lead to the same target become one row whose ``heard`` lists every
    spelling recognition turns into it; ``members`` keeps the original
    mapping rows for editing, selection and deletion.  A target with one
    mapping keeps its original row unchanged."""
    from .glossary_skill import quote_normalize_term

    groups: dict[str, list[dict]] = {}
    order: list[object] = []
    for row in rows:
        if row.get('concept_id'):
            order.append(row)
            continue
        if row.get("status") == "confirmed" and row.get("raw") is not None:
            key = quote_normalize_term(str(row.get("target") or ""))
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(row)
        else:
            order.append(row)
    result = []
    for entry in order:
        if isinstance(entry, dict):
            result.append(entry)
            continue
        members = groups[entry]
        if len(members) == 1:
            row = dict(members[0])
            row["members"] = [members[0]]
            row["heard"] = [str(row["source"])] if row.get("source") != row.get("target") else []
            result.append(row)
            continue
        base = next((m for m in members if m.get("source") == m.get("target")), members[0])
        heard = list(dict.fromkeys(str(m["source"]) for m in members if m.get("source") != m.get("target")))
        row = dict(base)
        labels = list(dict.fromkeys(label for m in members for label in m.get("origin_labels", ())))
        row.update({
            "members": members,
            "heard": heard,
            "origin_labels": labels,
            "term_text": f"{base['target']}（听成 {'、'.join(heard[:3])}）" if heard else str(base.get("term_text", "")),
            "searchable": " ".join(str(m.get("searchable", "")) for m in members),
            "tooltip": "\n".join(dict.fromkeys(str(m.get("tooltip", "")) for m in members if m.get("tooltip"))),
        })
        result.append(row)
    return result


def count_cards(cards):
    stats = {'total': 0, 'confirmed': 0, 'reference': 0, 'hidden': 0}
    for row in cards:
        stats['total'] += 1
        status = str(row.get('status', 'reference'))
        stats[status] = stats.get(status, 0) + 1
    return stats


def index_spec(legacy, name, library_id):
    """(file, library, stamp) of the index a large library is read through; None for a small one."""
    if not name or not hasattr(legacy, "GAME_PROFILES_PATH"):
        return None
    from .query_index import cache_file, source_stamp
    stamp, large = source_stamp(legacy, name, library_id)
    return (cache_file(legacy.LEARNED_TERMS_PATH, library_id), library_id, stamp) if large else None


def library_stats(legacy, library_id, spec, references, *, indexing=None, unmoved=False):
    """How many cards of each kind one library has; None while ``indexing``, its index, is being made.
    ``references``: what gives the words that came with the program, asked only when they are needed.
    ``unmoved``: with the words that building the page will move into the user's file."""
    from .multilingual_terms import legacy_is_confirmed, library_entry
    from .query_index import CardIndex, index_source
    if spec:
        cached = CardIndex.open(*spec)
        if cached:
            cached.db.close()
            return cached.info["stats"]
        if spec == indexing:
            return None
    # The index's own way through the file: nothing is copied and no card is made for a plain word.
    key, entry = library_entry(legacy, library_id)
    if unmoved:
        mappings = entry.get("mappings", [])
        entry = {**entry, "mappings": [*mappings, *unmoved_user_rows(
            profile_of(legacy.load_game_profiles(), library_id), mappings)]}
    cards, _mappings = index_source(legacy, key or library_id, entry, references(), reference_cards)
    return count_cards(
        card if isinstance(card, dict)
        else {"status": "confirmed" if any(map(legacy_is_confirmed, card[2])) else "candidate"}
        for card in cards)


def words_in_library(legacy, name, library_id, *, page_built) -> int:
    """The number written beside a library's name: what the user confirmed and what came with it.
    Home's start-up object has everything this reads (``recognition_entry.HomeSummary``)."""
    def references():
        key = getattr(legacy, "resolve_glossary_identity", lambda _name: "")(name) or name
        names, _loaded, hidden = reference_names(legacy, name, key)
        return reference_entries(legacy, name, names, hidden) if names else []
    stats = library_stats(legacy, library_id, index_spec(legacy, name, library_id), references,
                          unmoved=not page_built)
    return stats["confirmed"] + stats["reference"]
