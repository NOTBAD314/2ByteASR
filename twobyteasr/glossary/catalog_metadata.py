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
