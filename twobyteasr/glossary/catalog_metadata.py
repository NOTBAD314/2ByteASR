"""Read-only catalog formatting shared by the desktop startup snapshot and runtime."""
import os
import re
from ..subtitle_rules.text_cleanup import clean_subtitle_text

BUILTIN_GAME_PROFILES = ("洛克王国：世界", "绝区零", "白银之城")


def runtime_game_identity(game_name):
    """忽略中英文冒号和常见分隔符，识别同一个游戏名称。"""
    cleaned = clean_subtitle_text(game_name)
    return re.sub(r"[\s:：·._/\\-]+", "", cleaned).lower()


def canonicalize_runtime_game_name(game_name):
    cleaned = clean_subtitle_text(game_name)
    identity = runtime_game_identity(cleaned)
    if identity == "洛克王国世界":
        return "洛克王国：世界"
    if identity == "绝区零":
        return "绝区零"
    if identity in {"白银之城", "silverpalace"}:
        return "白银之城"
    return cleaned


def catalog_rows(profiles, games, hidden):
    games = games if isinstance(games, dict) else {}
    result = {}
    for name, profile in profiles.items():
        identity = runtime_game_identity(profile.get("identity", name))
        if identity and identity not in hidden:
            result[identity] = {"id": identity, "name": str(name), "content_type": "game", "revision": "builtin"}
    for key, entry in games.items():
        if not isinstance(entry, dict):
            continue
        identity = str(entry.get("library_id", key))
        if identity in hidden:
            # 2026-10-25: a deleted built-in stays deleted although opening the
            # term library migrates its user-verified profile rows back here.
            continue
        result[identity] = {"id": identity, "name": str(entry.get("game", key)),
                            "content_type": str(entry.get("content_type", "game")),
                            "revision": str(entry.get("revision", 0))}
    return list(result.values())


def resolve_identity(value, catalog):
    value = str(value or "").strip()
    if not value:
        return ""
    exact = [row["id"] for row in catalog if row["id"] == value]
    if exact:
        return exact[0]
    matching = [row["id"] for row in catalog
                if runtime_game_identity(row["name"]) == runtime_game_identity(value)]
    return matching[0] if len(matching) == 1 else ""


def profile_lexicon_paths(profile, root):
    """只加载配置明确列出的脚本目录内词库，拒绝越界路径。"""
    paths = []
    script_root = os.path.abspath(root)
    for relative in profile.get("lexicons", []):
        if not isinstance(relative, str) or not relative.strip():
            continue
        candidate = os.path.abspath(os.path.join(root, relative))
        try:
            if os.path.commonpath((script_root, candidate)) != script_root:
                continue
        except ValueError:
            continue
        if os.path.isfile(candidate):
            paths.append(candidate)
    return list(dict.fromkeys(paths))


def entry_key(value, games):
    """Resolve immutable storage IDs first; ambiguous display names are unsafe."""
    value = str(value or "").strip()
    if value in games:
        return value
    matches = [str(key) for key, entry in games.items() if isinstance(entry, dict)
               and str(entry.get("library_id", key)) == value]
    if len(matches) == 1:
        return matches[0]
    display_matches = [str(key) for key, entry in games.items() if isinstance(entry, dict)
                       and runtime_game_identity(entry.get("game", "")) == runtime_game_identity(value)]
    return display_matches[0] if len(display_matches) == 1 else ""


def profile_of(profiles, game_name):
    """The program's own profile of one game; {} when it has none."""
    identity = runtime_game_identity(canonicalize_runtime_game_name(game_name))
    return next((profile for name, profile in profiles.items()
                 if runtime_game_identity(str(profile.get("identity", name))) == identity), {})


def hidden_references(entry):
    """The words of the program's own lists the user has put away, from the library's saved entry."""
    names = entry.get("hidden_reference_terms", ()) if isinstance(entry, dict) else ()
    return {text for text in map(clean_subtitle_text, names) if text}


def lexicon_names(paths, game_name, hidden=()):
    """(names, [(category, entries, names kept)]) of a profile's lexicon files."""
    import json
    identity = runtime_game_identity(game_name)
    names, loaded = [], []
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8-sig") as file:
                payload = json.load(file)
            if runtime_game_identity(payload.get("game", "")) != identity:
                continue
            entries = payload.get("entries", [])
            # Clean each name once (it was cleaned three times; 2026-11-18).
            cleaned = (clean_subtitle_text(item.get("name", "")) for item in entries if isinstance(item, dict))
            current = [name for name in cleaned if name and name not in hidden]
            names.extend(current)
            loaded.append((payload.get("category", os.path.basename(path)), len(entries), len(set(current))))
        except (OSError, ValueError, TypeError):
            continue
    return list(dict.fromkeys(names)), loaded


def user_confirmed_term(item):
    """A profile row whose source says the user had confirmed it."""
    source = str(item.get("source") or "").strip().lower() if isinstance(item, dict) else ""
    return "user_verified" in source or "user_manual" in source or "manual_srt" in source


def profile_reference_names(profile, hidden=()):
    names = (clean_subtitle_text(item.get("canonical", "")) for item in profile.get("terms", [])
             if isinstance(item, dict) and not user_confirmed_term(item))
    return list(dict.fromkeys(name for name in names if name and name not in hidden))


def unmoved_user_rows(profile, mappings):
    """The profile's user-confirmed words that are not in the user's file yet, as rows for it
    (``subtitle_core.migrate_user_verified_profile_terms`` writes them there)."""
    import time
    # Home may count words before subtitle_core has initialized text_rules.
    # Use the same alphabet without pulling the recognition pipeline into startup.
    from ..subtitle_rules.language_rules import CONTENT_CHAR_CLASS

    def content_only(text):
        return "".join(re.findall(f"[{CONTENT_CHAR_CLASS}]+", str(text))).lower()

    existing = {(content_only(item.get("from", "")), content_only(item.get("to", "")))
                for item in mappings if isinstance(item, dict)}
    rows = []
    for term in filter(user_confirmed_term, profile.get("terms", [])):
        target = content_only(term.get("canonical", ""))
        if not target:
            continue
        for source in map(content_only, (target, *term.get("aliases", []))):
            if not source or (source, target) in existing:
                continue
            existing.add((source, target))
            rows.append({
                "from": source,
                "to": target,
                "reason": "从旧版用户核验 profile 迁移",
                "sources": [clean_subtitle_text(term.get("source", "user_verified"))],
                "verification": "user_profile_migration",
                "confirmed": True,
                "provenance": "user_confirmed",
                "category": clean_subtitle_text(term.get("category", "其他")) or "其他",
                "origin": "用户整理",
                "updated": time.strftime("%Y-%m-%d"),
            })
    return rows


MAPPING_PROVENANCES = {"builtin", "official", "user_confirmed", "learned", "candidate"}


def mapping_provenance(mapping):
    """Who a saved word comes from; what still needs the user's yes is a candidate."""
    from .learning_review import requires_review
    if requires_review(mapping):
        return "candidate"
    explicit = str(mapping.get("provenance") or "").strip().lower()
    if explicit in MAPPING_PROVENANCES:
        return explicit
    verification = str(mapping.get("verification") or "").strip().lower()
    sources = {str(item).strip().lower() for item in mapping.get("sources", [])}
    origin = str(mapping.get("origin") or "").strip().lower()
    if (verification == "user_manual" or "user_manual" in sources
            or origin in {"手动", "批量导入", "用户确认", "ai 学习"}):
        return "user_confirmed"
    if bool(mapping.get("confirmed")) and verification.startswith("user_"):
        return "user_confirmed"
    return "learned" if bool(mapping.get("confirmed")) else "candidate"


def recent_games(path):
    import json
    try:
        with open(path, "r", encoding="utf-8") as file:
            payload = json.load(file)
        values = payload.get("recent_games", [])
        if not isinstance(values, list):
            return []
        result = []
        seen = set()
        for value in values:
            canonical = canonicalize_runtime_game_name(value)
            identity = runtime_game_identity(canonical)
            if canonical and identity and identity not in seen:
                result.append(canonical)
                seen.add(identity)
        return result[:12]
    except (OSError, ValueError, TypeError):
        return []
