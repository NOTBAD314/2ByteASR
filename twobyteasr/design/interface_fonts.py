"""The interface faces the user picked: 设置 → 外观 → 界面字体 / 点缀字体 (2026-12-18).

A user asked to choose the software's own font, 思源黑体, 猫啃什锦黑 or another. Two choices:
the body face (menus, buttons, lists, notes; default 思源黑体) and the accent face (the
navigation such as 识别记录, page titles, the header row and 「兔白字幕」; default 猫啃什锦黑).

Style sheets put the family names in when they are built, many of them once at start-up, so
``typography`` reads the choice once when it loads and a change shows at the next start.
"""
from __future__ import annotations

import functools
import json

BODY_KEY = "ui_font_family"
ACCENT_KEY = "accent_font_family"

# The bundled faces worth reading a whole interface in: label, then the names Qt may know the
# face by (DirectWrite, GDI and the Chinese names). An empty tuple is the default face.
_SOURCE_HAN_HEAVY = ("Source Han Sans SC Heavy", "思源黑体 Heavy", "Source Han Sans SC")
BUNDLED = {
    "Source Han Sans SC": ("思源黑体", ("Source Han Sans SC Medium", "思源黑体 Medium", "Source Han Sans SC")),
    "MaokenAssortedSans": ("猫啃什锦黑", ("MaokenAssortedSans",)),
    "Source Han Serif SC": ("思源宋体", ("Source Han Serif SC Medium", "思源宋体 Medium", "Source Han Serif SC")),
    "ZCOOL KuaiLe": ("站酷快乐体", ("ZCOOL KuaiLe", "站酷快乐体")),
    "ZCOOL QingKe HuangYou": ("站酷庆科黄油体", ("ZCOOL QingKe HuangYou", "站酷庆科黄油体")),
    "Cubic 11": ("俐方体 11 号（像素）", ("Cubic 11",)),
}
BODY_DEFAULT = "Source Han Sans SC"
ACCENT_DEFAULT = "MaokenAssortedSans"


def _settings_path():
    from ..runtime_paths import user_data_root
    # projects.studio_project.studio_settings_path(); design cannot import projects.
    return user_data_root() / "SubtitleStudioPreview" / "settings.json"


def stored_choice(preferences=None) -> tuple[str, str]:
    """(body, accent) family keys as saved; '' where the user kept the default."""
    if preferences is None:
        try:
            payload = json.loads(_settings_path().read_text(encoding="utf-8"))
            preferences = payload.get("studio_preferences") or {}
        except (OSError, ValueError, TypeError, AttributeError):
            preferences = {}
    if not isinstance(preferences, dict):
        preferences = {}
    clean = lambda value: value.strip() if isinstance(value, str) else ""
    return clean(preferences.get(BODY_KEY)), clean(preferences.get(ACCENT_KEY))


def families_for(key: str, *, accent: bool = False) -> tuple[str, ...]:
    """The names to put first in a stack for a saved key; () keeps the stack as it is."""
    if not key or key == (ACCENT_DEFAULT if accent else BODY_DEFAULT):
        return ()
    if accent and key == BODY_DEFAULT:
        return _SOURCE_HAN_HEAVY         # the accent is drawn heavy; 思源黑体 there means its Heavy face
    if key in BUNDLED:
        return BUNDLED[key][1]
    return (key,)                        # a face installed on this computer


@functools.lru_cache(maxsize=1)
def chosen_families() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(body, accent) names to lead the stacks with, read once per process."""
    body, accent = stored_choice()
    return families_for(body), families_for(accent, accent=True)


def label_for(key: str) -> str:
    return BUNDLED[key][0] if key in BUNDLED else key
