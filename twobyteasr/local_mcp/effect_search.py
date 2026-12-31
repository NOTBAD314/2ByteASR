"""Finding effects, transitions, looks and easings by name or by use, and reading a name the AI wrote (2026-12-23).

Four tables are searched together: the catalogues, their one-line hints, what other editors call the same things
(``palette_aliases``) and what each is good for (``effect_uses``). Text is compared as the window's search compares it
(``palette_match``): in 简体, without blanks and case, by pinyin too. A query is tried as one name first; a longer one
is read for the names and uses it holds.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
import re

from .mcp_bridge import BridgeError

KINDS = ("effect", "transition", "look", "easing")
WORDS = {"effect": "效果", "transition": "转场", "look": "调色", "easing": "缓动"}
TOOLS = {"effect": "add_effect(effect=id)", "transition": "add_transition(look=id)",
         "look": "apply_looks_preset(preset_id=id)", "easing": "camera_move(ease=id)"}
KIND_WORDS = {"transition": ("转场", "过渡", "transition", "transitions"), "look": ("滤镜", "调色", "filter", "filters")}
SPELLED, NAMED, GROUPED = 90, 70, 52    # palette_match's scores: the whole name or its pinyin; how a word of it begins; the category
TIPPED, FOR, PART, HINTED = 95, 88, 60, 40      # what a tip offers; a use; a use whose word begins so; a hint that has it
ENDINGS = ("", "s", "es", "d", "ed", "ing", "y")
MOST_ROWS = 12
FULL_ROWS = 3                           # so few answers come with their parameters


def _bad(message):
    return BridgeError("bad_params", message)


def _title(preset):
    from ..design.card_grid import split_title
    return split_title(preset.title)[0]


def _range(field):
    return {"color": "#RRGGBB", "text": "最多 64 个字"}.get(field.control) or f"{field.minimum:g}–{field.maximum:g}"


def _easings():
    from ..timeline import easing
    return {"linear": ("匀速", "匀速", "linear"), "hold": ("保持", "保持不动，到时间直接跳过去", easing.HOLD),
            **{key: (name, easing.PRESET_TIPS.get(key, name), curve) for key, name, curve in easing.PRESETS}}


# ---------------------------------------------------------------- what there is to find

@lru_cache(maxsize=1)
def _hits():
    """``{(kind, id): Hit}`` in the order of the catalogues; the first two aliases are the id and the English name."""
    from ..design.card_grid import split_title
    from ..playback.looks_catalog import CATEGORIES, LOOKS
    from ..playback.video_effects_catalog import CATALOG
    from ..playback.video_effects_hints import hint
    from ..studio.palette_aliases import aliases
    from ..studio.palette_match import Hit
    groups = dict(CATEGORIES)
    rows = [Hit(preset.kind, _title(preset), hint(preset.id), None, ident=preset.id, loose=(preset.category,),
                aliases=(preset.id, split_title(preset.title)[1], *preset.tags, *aliases(f"{preset.kind}:{preset.id}")))
            for preset in CATALOG.values()]
    rows += [Hit("look", look.name, f"整套调色 · {groups[look.category]}", None, ident=look.id, loose=(groups[look.category],),
                 aliases=(look.id, look.english)) for look in LOOKS]
    rows += [Hit("easing", name, tip, None, ident=key, aliases=(key,)) for key, (name, tip, _curve) in _easings().items()]
    return {(hit.kind, hit.ident): hit for hit in rows}


@lru_cache(maxsize=1)
def _offers():
    """``[(Hit with the words, what is offered for them, its score)]``: the uses, and the tips on using one of them."""
    from ..playback.effect_uses import TIPS, USES, members
    from ..studio.palette_match import Hit
    return ([(Hit("use", use, "", None, aliases=tuple(words.split("、"))), members(use), FOR) for use, (words, _members) in USES.items()]
            + [(Hit("tip", "", tip, None, aliases=tuple(words.split("、"))), [("effect", key)], TIPPED) for words, (key, tip) in TIPS.items()])


def _said(text):
    """The words of a text as they are compared: 「Screen_Shake效果」 is screen, shake and 效果."""
    from ..studio.palette_match import fold
    return [fold(word) for word in re.findall(r"[^\W_㐀-鿿]+|[㐀-鿿]+", str(text))]


@dataclass
class _Term:
    """A name, use, tip or missing thing as it may stand in a sentence, and what it leads to."""
    points: dict = field(default_factory=dict)      # {(kind, id): score}
    tip: str = ""
    absent: str = ""


@lru_cache(maxsize=1)
def _terms():
    """``{words: _Term}``."""
    from ..playback.effect_uses import ABSENT
    found = defaultdict(_Term)
    for key, hit in _hits().items():
        for text in filter(None, hit.texts):
            found[" ".join(_said(text))].points[key] = FOR
    for hit, members, _top in _offers():
        for text in filter(None, hit.texts):
            term = found[" ".join(_said(text))]
            term.tip = term.tip or hit.detail
            for place, key in enumerate(members):
                term.points.setdefault(key, NAMED - place / 4)
    for words, advice in ABSENT.items():
        for word in words.split("、"):
            found[" ".join(_said(word))].absent = advice
    return dict(found)


def _heard(query, kind=""):
    """``{words: _Term}`` a query holds, the longer one where two overlap: 「放大招」 is no 「放大」. Latin counts as whole
    words, with an ending at most, or as the end of a longer one (screenshake); one Chinese character only alone. With
    ``kind`` only what leads to one of it."""
    words = _said(query)
    line, run = " ".join(words), "".join(words)

    def holds(term):
        if len(term) == 1 or term == line:
            return term == line
        if not term.isascii():
            return term.replace(" ", "") in run
        before, there, after = f" {line} ".partition(term)
        ending = after.partition(" ")[0]
        return bool(there) and (before.endswith(" ") and ending in ENDINGS or not ending and len(term) > 4)
    found = {term: about for term, about in _terms().items()
             if holds(term) and (not kind or any(key[0] == kind for key in about.points))}
    return {term: about for term, about in found.items() if not any(term != other and term in other for other in found)}


# ---------------------------------------------------------------- searching

def _direct(word, kind=""):
    """``{(kind, id): score}``: what is called so, begins so, or is for that."""
    from ..studio.palette_match import fold, has_chinese, score
    found, chinese = {}, has_chinese(word)
    for key, hit in _hits().items():
        value = score(word, hit)
        if not chinese and value < NAMED:       # letters inside another word: rain in grain
            continue
        if not value and word in fold(hit.detail):
            value = HINTED
        if value:
            found[key] = value - (key[0] == "easing")
    for hit, members, top in _offers():
        value = score(word, hit)
        begins = hit.kind == "use" and value >= NAMED and (chinese or word in " ".join(hit.texts).split())     # flash, not flashback
        if value >= SPELLED or begins:
            for place, key in enumerate(members):
                found[key] = max(found.get(key, 0), (top if value >= SPELLED else PART) - place / 4)
    return {key: value for key, value in found.items() if not kind or key[0] == kind}


def find(query, kind=""):
    """What a query asks for, best first, as the window's search has them (``Hit``: kind, ident, title, detail)."""
    words, found = _said(query), Counter()
    whole = "".join(words)
    if whole.isascii() and len(whole) < 2:
        return []
    found.update(_direct(whole, kind))
    if max(found.values(), default=0) < NAMED:
        terms = _heard(query, kind)
        for term in terms.values():
            found.update({key: value for key, value in term.points.items() if not kind or key[0] == kind})
        for word in words if len(words) > 1 else ():
            if len(word) > (3 if word.isascii() else 1) and not any(word in term or term in word for term in terms):
                found.update(_direct(word, kind))
    named = str(query).strip().lower()
    found.update({key: 5 for key in found if key[1] == named})           # teal-orange is the look, teal_orange the effect
    order = {key: place for place, key in enumerate(_hits())}
    ranked = sorted(found, key=lambda key: (-found[key], order[key]))
    return [_hits()[key] for key in ranked if found[key] > GROUPED or found[ranked[0]] <= GROUPED]


def _without(query, words):
    """The query without some of the words it holds."""
    line = " ".join(_said(query))
    for word in words:
        line = re.sub(rf"\b{word}\w*" if word.isascii() else word, " ", line)
    return line.strip()


def _asked(query, kind):
    """``(kind, query, not here, tip)``: the word for a kind taken out of the query, and what is to be said first."""
    from ..studio.palette_match import fold
    named = ""
    if max(_direct(fold(query)).values(), default=0) < SPELLED:         # 「旋转转场」 is a name
        for meant, words in KIND_WORDS.items():
            rest = _without(query, words)
            if rest and rest != " ".join(_said(query)):
                kind, query, named = kind or meant, rest, words[0]
                break
    if kind == "transition" and find(query, kind):                      # a cut can be zoomed into and flashed
        return kind, query, "", ""
    terms = _heard(query)
    missing = [term for term, about in terms.items() if about.absent]
    absent = "".join(dict.fromkeys(terms[term].absent for term in missing))
    tip = "" if kind == "easing" else "".join(dict.fromkeys(about.tip for about in terms.values()))
    if missing:
        rest = _without(query, missing)
        query = rest if len(rest) > 1 else ""                           # the 下 of 「下大雨」
    elif named and not find(query, kind):
        query = named
    return kind, query, absent, tip


def _near(query, kind):
    """What a wrong name may have meant."""
    from ..studio.palette_match import fold, near
    return find(query, kind)[:8] or [
        hit for _value, hit in near(fold(query), [hit for hit in _hits().values() if not kind or hit.kind == kind])]


def _names(hit):
    from ..studio.palette_match import fold
    return {fold(text) for text in (hit.title, *hit.aliases[:2]) if text}


def _preset(name, kind):
    """The effect or transition with this id or name; for a name of another kind the refusal says which tool takes it."""
    from ..playback.video_effects_catalog import CATALOG
    from ..studio.palette_match import fold
    named = str(name or "").strip().lower()
    called = [hit for hit in _hits().values() if fold(named) in _names(hit)]
    own = [hit for hit in called if hit.kind == kind]
    found = [hit for hit in called if hit.ident == named] or own or called
    if len(found) == 1 and found[0].kind == kind:
        return CATALOG[found[0].ident]
    _kind, rest, absent, _tip = _asked(named, kind)
    near = "、".join(f"{hit.ident}（{hit.title}）" for hit in own or _near(rest, kind))
    reasons = [f"{hit.ident}（{hit.title}）是{WORDS[hit.kind]}，用 {TOOLS[hit.kind].replace('=id', '=' + hit.ident)}"
               for hit in found if hit.kind != kind] + [absent.rstrip("。")] * bool(absent) + [f"相近的有：{near}"] * bool(near)
    raise _bad(f"没有{WORDS[kind]} {name}；" + ("；".join(reasons) or f"用 list_effects(kind='{kind}') 看全部名称"))


# ---------------------------------------------------------------- the answer

def _params(hit):
    from ..playback.looks_catalog import spec_of
    from ..playback.video_effects_catalog import CATALOG
    if hit.kind == "look":
        return [{"key": "strength", "name": "强度", "default": spec_of(hit.ident)["strength"], "type": "number", "low": 0., "high": 1.}]
    return [{"key": field.key, "name": field.label, "default": field.default,
             "type": {"slider": "number"}.get(field.control, field.control),
             **({} if field.control in ("text", "color") else {"low": field.minimum, "high": field.maximum})}
            for field in (CATALOG[hit.ident].parameters if hit.kind != "easing" else ())]


def _everything(kind):
    """The uses, and the names by category."""
    from ..playback.effect_uses import USES, members
    listed = {} if kind == "easing" else {"uses": [use for use in USES if not kind or any(row[0] == kind for row in members(use))]}
    for (of, key), hit in _hits().items():
        if kind in ("", of):
            names = listed.setdefault(of + "s", {})
            for group in hit.loose:
                names = names.setdefault(group, {})
            names[key] = hit.title
    return listed


def list_effects(kind="", query=""):
    """Effects, transitions, looks and easings: every name and use, or what ``query`` asks for."""
    from ..playback.effect_uses import uses_of
    from ..studio.palette_match import fold
    kind, query, more = str(kind or ""), str(query or "").strip(), []
    if kind and kind not in KINDS:
        raise _bad(f"kind 须是 {' / '.join(KINDS)}，或留空")
    if not query:
        return dict(_everything(kind), more="query 可以是名字、编号或用途（冲击、回忆）：每一行会说样子、用途和用哪个工具")
    kind, rest, absent, tip = _asked(query, kind)
    hits = find(rest, kind)
    shown = hits[:MOST_ROWS]
    full = [hit for hit in shown if len(shown) <= FULL_ROWS or fold(query) in _names(hit)]
    rows = [dict(id=hit.ident, kind=hit.kind, name=hit.title, says=hit.detail, uses=uses_of(hit.kind, hit.ident), tool=TOOLS[hit.kind],
                 **({"params": _params(hit)} if hit in full else {})) for hit in shown]
    answer = {**({"not_here": absent} if absent else {}), **({"tip": tip} if tip else {}), "found": rows}
    if not rows and not absent:
        rest_of = "easings" if kind == "easing" else "uses"
        near = {hit.ident: hit.title for hit in _near(rest, kind)}
        answer.update({**({"nearest": near} if near else {}), rest_of: _everything(kind)[rest_of]})
        more.append(f"没有这个名字或用途。换个说法，或从 {rest_of} 里挑一个再查")
    if len(hits) > len(shown):
        more.append(f"还有 {len(hits) - len(shown)} 个，给 kind 会少一点")
    if len(full) < len(shown):
        more.append("query 给一个编号就有它的参数和范围")
    if any(hit.kind == "look" for hit in shown):
        more.append("调色盖住整个片段；只要一段时间，先用 create_adjustment_layer 建一层，再套在那一层上")
    return {**answer, **({"more": "；".join(more)} if more else {})}
