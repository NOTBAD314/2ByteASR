"""Translation styles (2026-12-08): the tone rule of the translation prompt.

A style is one sentence-level instruction that replaces rule 5 ("keep the
speaker's tone…") of the system prompt. Every other rule (one output per id,
no merging or splitting, glossary, JSON shape) stays as written, so a badly
written style cannot break a translation run.

Built-in styles live here; the user's own styles are a small JSON file in the
user data folder. "标准" has an empty prompt: requests and cache keys are then
exactly what they were before styles existed.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Mapping

STYLES_FILE = "translation-styles.json"
STANDARD_ID = "standard"
MAX_PROMPT_CHARS = 600
MAX_NAME_CHARS = 24
PROJECT_KEY = "translation_style"

# What the unchanged prompt asks for; shown when "标准" is selected.
STANDARD_TEXT = "保留说话人的语气和情绪（惊叹、吐槽、口头禅），用简短的字幕口吻；语气词意译即可。"

# (id, name, prompt, targets): targets "" = any, "zh" = Chinese targets, or one exact target.
_BUILTIN = (
    (STANDARD_ID, "标准", "", ""),
    ("live", "口语实况",
     "译文要像主播本人在用中文直播：用口语短句，不用书面语和长定语；保留惊叫、笑声、口头禅和碎碎念的节奏，"
     "语气词换成中文里自然的说法（诶、哇、啊这）；宁可意译也不要翻译腔，不出现“非常地”“进行”“对于”这类书面词。", ""),
    ("meme", "网感玩梗",
     "用年轻观众熟悉的网络口语来翻：吐槽、自嘲、夸张的地方可以换成通行的网络说法，但一句最多一个梗，不硬造、"
     "不用过时的梗；原文没有玩笑的地方照常翻，不要每句都加梗；脏话按力度换成不会被平台屏蔽的说法。", ""),
    ("literal", "忠实直译",
     "贴近原文的用词和语序，不增不减：不补原文没说的话，不删语气词和重复，不换成别的比喻；专有名词和拟声词"
     "尽量保留原貌；在读得通的前提下优先准确，适合对照原文学习。", ""),
    ("fansub", "字幕组风",
     "按字幕组的习惯翻：句子凝练通顺，一条字幕一口气能读完；保留“桑、酱、前辈”等称谓和原文感叹的味道；"
     "文化梗用最短的意译带过，不加括号注释；避免网络流行语，耐看不过时。", "zh"),
    ("taiwan", "台湾用语",
     "用台湾观众日常的说法：词汇用台湾惯用语（影片、螢幕、滑鼠、超扯、很可以），语尾助词自然使用（啦、喔、欸、吼）；"
     "不用中国大陆的网络用语；游戏名和角色名用台湾通行译名。", "zh-Hant"),
    ("formal", "正式书面",
     "用清楚、完整的书面语：去掉口头禅、重复和无意义的语气词，保留信息本身；句子通顺克制，不用网络用语和感叹号；"
     "适合教学、解说和资讯类视频。", ""),
)

# The same four styles when the subtitles are translated into a language other than Chinese:
# the Chinese wording above names Chinese particles and Chinese bookish words.
_BUILTIN_OTHER = {
    "live": "Write the way the streamer would talk live in the target language: short spoken sentences, "
            "contractions and everyday words, nothing bookish; keep shouts, laughter, catchphrases and muttering, "
            "and turn interjections into what a native speaker would actually say; prefer a natural free "
            "rendering over a word-for-word one.",
    "meme": "Use the casual internet register young viewers of the target language know: jokes, self-mockery and "
            "exaggeration may take a current slang phrase, at most one per line, never forced or dated; lines "
            "that are not jokes are translated plainly; swear words keep their strength in a form platforms "
            "will not mute.",
    "literal": "Stay close to the original wording and order, adding and dropping nothing: do not supply words "
               "the speaker did not say, keep interjections and repetitions, keep the original image instead of "
               "another idiom; keep proper nouns and sound words as they are; accuracy first as long as it reads, "
               "for viewers comparing with the original.",
    "formal": "Use clear, complete written language: drop catchphrases, repetitions and empty interjections and "
              "keep the information; restrained, fluent sentences, no slang and no exclamation marks; suited to "
              "tutorials, commentary and news-style videos.",
}

_RULE_5 = re.compile(r"^5\. .*$", re.M)


def clean_prompt(text: Any) -> str:
    """One line, trimmed, at most MAX_PROMPT_CHARS."""
    return " ".join(str(text or "").split())[:MAX_PROMPT_CHARS].strip()


def clean_name(text: Any) -> str:
    return " ".join(str(text or "").split())[:MAX_NAME_CHARS].strip()


def style_digest(prompt: Any) -> str:
    text = clean_prompt(prompt)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16] if text else ""


def _fits(targets: str, target: str) -> bool:
    if not targets or not target:
        return True
    return target.startswith("zh") if targets == "zh" else target == targets


def builtin_styles(target: str = "") -> list[dict]:
    target = str(target or "")
    other = bool(target) and not target.startswith("zh")
    return [{"id": identity, "name": name, "builtin": True,
             "prompt": _BUILTIN_OTHER.get(identity, prompt) if other else prompt}
            for identity, name, prompt, targets in _BUILTIN if _fits(targets, target)]


def shown_prompt(style: Mapping) -> str:
    """The text the editor shows: "标准" shows the rule the unchanged prompt already carries."""
    return STANDARD_TEXT if style.get("id") == STANDARD_ID else str(style.get("prompt") or "")


# -- the user's own styles ---------------------------------------------------

def styles_path() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / STYLES_FILE


def _load() -> dict:
    try:
        payload = json.loads(styles_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _save(payload: Mapping) -> None:
    from ..storage.atomic_files import write_text_atomic
    write_text_atomic(styles_path(), json.dumps(dict(payload, version=1), ensure_ascii=False, indent=1))


def user_styles() -> list[dict]:
    rows, seen = [], {identity for identity, *_rest in _BUILTIN}
    for row in _load().get("styles") or ():
        if not isinstance(row, Mapping):
            continue
        identity, name = str(row.get("id") or ""), clean_name(row.get("name"))
        if not identity or identity in seen or not name:
            continue
        seen.add(identity)
        rows.append({"id": identity, "name": name, "prompt": clean_prompt(row.get("prompt")), "builtin": False})
    return rows


def save_user_style(name: Any, prompt: Any, style_id: str = "") -> dict:
    """Create (no ``style_id``) or update one of the user's styles; returns the stored row."""
    payload = _load()
    rows = user_styles()
    row = next((item for item in rows if item["id"] == style_id), None)
    if row is None:
        row = {"id": "u-" + uuid.uuid4().hex[:10], "builtin": False}
        rows.append(row)
    row["name"] = clean_name(name) or "我的风格"
    row["prompt"] = clean_prompt(prompt)
    payload["styles"] = [{"id": item["id"], "name": item["name"], "prompt": item["prompt"]} for item in rows]
    _save(payload)
    return dict(row)


def delete_user_style(style_id: str) -> None:
    payload = _load()
    payload["styles"] = [{"id": item["id"], "name": item["name"], "prompt": item["prompt"]}
                         for item in user_styles() if item["id"] != style_id]
    if payload.get("default") == style_id:
        payload["default"] = STANDARD_ID
    _save(payload)


def all_styles(target: str = "") -> list[dict]:
    return builtin_styles(target) + user_styles()


def find_style(style_id: Any, target: str = "") -> dict | None:
    return next((style for style in all_styles(target) if style["id"] == str(style_id or "")), None)


def default_style(target: str = "") -> dict:
    """The style last confirmed with "使用这个风格"; "标准" until then."""
    return find_style(_load().get("default"), target) or builtin_styles()[0]


def set_default_style(style_id: str) -> None:
    payload = _load()
    if payload.get("default") != style_id:
        payload["default"] = str(style_id or STANDARD_ID)
        _save(payload)


# -- per project -------------------------------------------------------------

def project_style(project, target: str = "") -> dict:
    """The project's style: the saved one when it still exists, its snapshot otherwise, else the default."""
    meta = getattr(project, "generation_metadata", None)
    saved = meta.get(PROJECT_KEY) if isinstance(meta, Mapping) else None
    if isinstance(saved, Mapping) and saved.get("id"):
        current = find_style(saved.get("id"), target)
        if current is not None:
            return current
        if not str(saved["id"]).startswith("u-"):
            return builtin_styles()[0]          # a built-in that does not fit this target language
        name, prompt = clean_name(saved.get("name")), clean_prompt(saved.get("prompt"))
        if name and prompt:
            return {"id": str(saved["id"]), "name": name, "prompt": prompt, "builtin": False}
    return default_style(target)


def remember_project_style(project, style: Mapping) -> None:
    project.generation_metadata[PROJECT_KEY] = {"id": str(style.get("id") or STANDARD_ID),
                                                "name": clean_name(style.get("name")),
                                                "prompt": clean_prompt(style.get("prompt"))}


def project_style_prompt(project, target: str = "") -> str:
    return clean_prompt(project_style(project, target).get("prompt"))


# -- prompt ------------------------------------------------------------------

def apply_style(system: str, prompt: Any, *, chinese: bool = True) -> str:
    """Replace rule 5 of a translation system prompt with the user's style; "" leaves it untouched."""
    text = clean_prompt(prompt)
    if not text:
        return system
    if chinese:
        line = ("5. 译文的语气和用词按用户指定的风格：" + text + " 这一条只决定语气和用词；与其他规则冲突时以其他规则为准，"
                "不得因此合并、拆分、增删字幕，也不改变输出格式。")
    else:
        line = ("5. Tone and wording follow the style the user asked for (it may be written in Chinese; apply it to "
                "the language you translate into): " + text + " This rule decides tone and wording only: every other "
                "rule wins on conflict, and it never allows merging, splitting, adding or dropping lines or changing "
                "the output format.")
    replaced, count = _RULE_5.subn(lambda _match: line, system, count=1)
    return replaced if count else system + "\n" + line
