"""What a listen-check decision means and whether it may teach. Text and numbers only: no Qt, no files.

The words of the contract (edit intents, decisions) are fixed strings; see
docs/architecture/listen-check-learning.md. A label never authorizes a
correction: it only says which kind of evidence a confirmed case is.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
import re
import unicodedata

from .adaptive_intent import LOCAL_ID, NUMERIC, PARTICLE, PUNCT, REPEAT, SENSITIVE, clean, diff_parts, written_around

INTENTS = ("ASR_INSERTION", "ASR_DELETION", "ASR_SUBSTITUTION", "ASR_CORRECT_KEEP", "SEGMENTATION",
           "WORD_BOUNDARY", "TERMINOLOGY", "NUMBER_FORMAT", "PUNCTUATION", "SPEAKER_ASSIGNMENT",
           "CREATIVE_EDIT", "RIPPLE_EDIT", "CONTENT_REMOVAL", "UNKNOWN", "SKIPPED")
# Whatever the caller says, these never become a sample.
NEVER = frozenset(("CREATIVE_EDIT", "RIPPLE_EDIT", "CONTENT_REMOVAL", "UNKNOWN", "SKIPPED"))
# The intents each decision may carry. A pair outside this table is a caller's mistake and teaches nothing.
DECISIONS = {
    "confirm_extra": frozenset(("ASR_INSERTION",)),
    "keep_spoken": frozenset(("ASR_CORRECT_KEEP",)),
    "correct": frozenset(("ASR_SUBSTITUTION", "ASR_DELETION", "ASR_INSERTION", "TERMINOLOGY", "NUMBER_FORMAT",
                          "PUNCTUATION")),
    "move_prev": frozenset(("WORD_BOUNDARY", "SEGMENTATION")),
    "move_next": frozenset(("WORD_BOUNDARY", "SEGMENTATION")),
    "editing_choice": frozenset(),
    "unsure": frozenset(),
    "skip": frozenset(),
}
# +1: the person heard that the word was not said. -1: the person heard it. 0: says nothing about the sound.
POLARITY = {"ASR_INSERTION": 1, "ASR_CORRECT_KEEP": -1, "WORD_BOUNDARY": -1, "SEGMENTATION": -1}
ACOUSTIC = frozenset(("ASR_INSERTION", "ASR_CORRECT_KEEP"))       # the two answers the small model may learn from
PAIRS = frozenset(("ASR_SUBSTITUTION", "ASR_DELETION", "TERMINOLOGY"))   # a wrong writing and the right one
# listen_check: a decision in 智能听校. marked_correction: 「标记为识别修正」 on a normal edit.
# recommended: an edit the program offered and the person accepted as a correction (off unless allowed).
SOURCES = frozenset(("listen_check", "marked_correction", "recommended"))
POSITIONS = {"extra_tail": "tail", "final_word": "tail", "extra_head": "head", "first_word": "head",
             "extra_inside": "inside", "edge_word": "inside", "repeated": "inside"}
REASONS = {
    "ok": "可以学习",
    "off": "个人化识别已关闭",
    "paused": "已暂停新的学习",
    "not_user": "只学习你亲自确认的结果，程序和 AI 的决定不算",
    "not_listen_check": "只学习智能听校里的明确决定",
    "unknown_decision": "未知的决定",
    "editing_choice": "剪辑需要的修改不参与学习",
    "unsure": "不确定的结果不参与学习",
    "skip": "跳过的条目不参与学习",
    "intent_never": "这类修改不参与学习",
    "intent_mismatch": "修改类型与决定不符",
    "caller_declined": "这条已标为不参与学习",
    "unchanged": "文字没有变化",
    "move_changed_text": "移动前后文字不一致，不当作断句修正",
    "not_a_removal": "删掉的不是原文里连续的一段",
    "nothing_to_learn": "没有可以对应的字",
    "unsafe_text": "文字过长或含有不该保存的内容",
    "speaker": "这一轮不学习说话人归属",
    "taken_back": "这一条你收回或删除过，没有再学",
    "busy": "学习库正忙，这次没有记下",
    "unreadable": "学习库打不开，这次没有记下",
}
# What the screens call a decision and an intent (Chinese source text; shown through tr()).
DECISION_LABELS = {"confirm_extra": "确认多字", "keep_spoken": "确实有说", "correct": "改正", "move_prev": "移到上一句",
                   "move_next": "移到下一句", "editing_choice": "剪辑需要", "unsure": "不确定", "skip": "跳过"}
INTENT_LABELS = {
    "ASR_INSERTION": "识别多字", "ASR_DELETION": "识别漏字", "ASR_SUBSTITUTION": "识别错字", "ASR_CORRECT_KEEP": "识别正确",
    "SEGMENTATION": "断句", "WORD_BOUNDARY": "字的归属", "TERMINOLOGY": "术语", "NUMBER_FORMAT": "数字写法",
    "PUNCTUATION": "标点", "SPEAKER_ASSIGNMENT": "说话人", "CREATIVE_EDIT": "剪辑改写", "RIPPLE_EDIT": "波纹剪辑",
    "CONTENT_REMOVAL": "内容删除", "UNKNOWN": "不确定", "SKIPPED": "跳过"}
_HAN = re.compile(r"[\u3400-\u9fff]")
_LATIN = re.compile(r"[A-Za-z0-9]+")
_NUMBER_RUN = re.compile(r"[零〇一二两兩三四五六七八九十百千萬万亿億兆\d.]+")
FEATURES = ("gain", "other", "heard", "near", "known", "voiced", "room", "onset_db", "quieter_db",
            "second_gain", "second_heard", "pause_before", "pause_after", "duration")


def content(text):
    return PUNCT.sub("", unicodedata.normalize("NFC", str(text or "")))


@lru_cache(maxsize=4096)
def syllables(text):
    """Toneless syllables: one per Chinese character, one per Latin word. Other marks are dropped."""
    text = content(text)
    if not text:
        return ()
    try:
        from pypinyin import lazy_pinyin
    except ImportError:
        lazy_pinyin = None
    out = []
    for piece in re.findall(r"[\u3400-\u9fff]|[A-Za-z0-9]+|[^\s]", text):
        if _HAN.match(piece) and lazy_pinyin is not None:
            out.append(lazy_pinyin(piece)[0].casefold())
        else:
            out.append(piece.casefold())
    return tuple(out)


def sound_key(text):
    return " ".join(syllables(text))


def confirmed_name(value):
    """A streamer's name the person typed, or "". A label like S00 belongs to one project and names nobody."""
    text = clean(value, 128)
    return "" if not text or LOCAL_ID.fullmatch(text) else text


def _skeleton(text):
    return _NUMBER_RUN.sub("#", text)


def hard_class(original, replacement):
    """PUNCTUATION or NUMBER_FORMAT when the pair is provably only that, else ""."""
    a, b = content(original), content(replacement)
    if a.casefold() == b.casefold():
        return "PUNCTUATION"
    if _skeleton(a) == _skeleton(b):
        from ..subtitle_rules.number_fidelity import numeric_event_values
        try:
            left, right = numeric_event_values(a), numeric_event_values(b)
        except Exception:
            return ""
        if left and left == right:
            return "NUMBER_FORMAT"
    return ""


def _result(intent, reason, ask=False, choices=()):
    return dict(intent=intent, ask=bool(ask), choices=list(choices), reason=reason)


def classify_correction(original, replacement, *, terms=(), term=False, spoken=None):
    """The intent of a 「识别错误，修改」 pair, shown to the person before it is saved.

    ``terms``: writings of the enabled glossaries. ``term``: the person ticked 术语.
    ``spoken``: the answer to 「没说 / 说了但我不要」 when the text only got shorter
    (None: not asked yet, the result then carries ``ask`` and the non-learning default
    for a dropped repeat or filler).
    """
    a, b = content(original), content(replacement)
    if str(original or "") == str(replacement or ""):
        return _result("UNKNOWN", "unchanged")
    hard = hard_class(original, replacement)
    if hard:
        return _result(hard, "format")
    left, x, y, right = diff_parts(a, b)
    if term or (x and y and any(t and content(t) in b and content(t) not in a for t in terms)):
        return _result("TERMINOLOGY", "term")
    marked = any(unicodedata.category(ch) == "So" for ch in str(replacement)) or re.search(r"[【】（）()\[\]]", str(replacement))
    if (x and y and written_around(x, y)) or marked or (SENSITIVE.search(x + y) and x and y):
        return _result("CREATIVE_EDIT", "effect")
    if not y:
        doubled = len(set(a + b)) == 1 or REPEAT.sub(r"\1", a) == REPEAT.sub(r"\1", b)
        filler = bool(PARTICLE.fullmatch(x))
        if spoken is False:
            return _result("ASR_INSERTION", "not_said")
        if spoken is True:
            return _result("CREATIVE_EDIT", "said_but_cut")
        choices = ("ASR_INSERTION", "CREATIVE_EDIT")
        if doubled or filler:
            return _result("CREATIVE_EDIT", "repeat" if doubled else "filler", True, choices)
        if len(syllables(x)) <= 2:
            return _result("ASR_INSERTION", "short_cut", True, choices)
        return _result("CREATIVE_EDIT", "long_cut", True, choices)
    if not x:
        if len(syllables(y)) <= 6:
            return _result("ASR_DELETION", "words_added")
        return _result("CREATIVE_EDIT", "long_addition", True, ("ASR_DELETION", "CREATIVE_EDIT"))
    whole = SequenceMatcher(None, syllables(a), syllables(b), autojunk=False).ratio()
    if whole < .5 or len(b) < len(a) * .6:
        return _result("CREATIVE_EDIT", "rewrite")
    near = SequenceMatcher(None, "".join(syllables(x)), "".join(syllables(y)), autojunk=False).ratio()
    if near < .5 and len(syllables(x)) >= 2:
        return _result("CREATIVE_EDIT", "other_words", True, ("ASR_SUBSTITUTION", "CREATIVE_EDIT"))
    return _result("ASR_SUBSTITUTION", "similar_sound" if near >= .5 else "one_word")


def moved_text(decision, original, replacement, neighbour_original, neighbour_replacement):
    """The characters a move carried over the caption boundary, or None when the two lines' text changed."""
    if None in (original, replacement, neighbour_original, neighbour_replacement):
        return None
    a, b, c, d = (str(v) for v in (original, replacement, neighbour_original, neighbour_replacement))
    if decision == "move_next":
        same = content(a + c) == content(b + d)
        moved = content(a)[len(content(b)):] if content(a).startswith(content(b)) else None
    else:
        same = content(c + a) == content(d + b)
        moved = content(a)[:len(content(a)) - len(content(b))] if content(a).endswith(content(b)) else None
    return moved if same and moved else None


def classify_move(decision, original, replacement, neighbour_original, neighbour_replacement):
    """WORD_BOUNDARY for a word or two, SEGMENTATION for a phrase, "" when it is no pure move."""
    moved = moved_text(decision, original, replacement, neighbour_original, neighbour_replacement)
    if not moved:
        return ""
    return "WORD_BOUNDARY" if len(syllables(moved)) <= 2 else "SEGMENTATION"


def removed_part(original, replacement):
    """(start, text) of the one run that was taken out of ``original``, or None."""
    a, b = str(original or ""), str(replacement or "")
    if len(b) >= len(a):
        return None
    left, x, y, right = diff_parts(a, b)
    return (left, x) if x and not y else None


def eligibility(record):
    """{eligible, reason, intent}: the rules of the contract's section 3, whatever the caller claims."""
    def no(reason):
        return dict(eligible=False, reason=reason, intent=str(record.get("edit_intent") or "UNKNOWN"))
    if record.get("made_by") != "user":
        return no("not_user")
    if str(record.get("source") or "listen_check") not in SOURCES:
        return no("not_listen_check")
    decision, intent = record.get("decision"), record.get("edit_intent")
    if decision not in DECISIONS:
        return no("unknown_decision")
    if decision in ("editing_choice", "unsure", "skip"):
        return no(decision)
    if intent == "SPEAKER_ASSIGNMENT":
        return no("speaker")
    if intent in NEVER or intent not in INTENTS:
        return no("intent_never")
    if intent not in DECISIONS[decision]:
        return no("intent_mismatch")
    stated = record.get("learning_eligibility")
    if isinstance(stated, dict) and stated.get("eligible") is False:
        return no("caller_declined")
    original, replacement = record.get("original_text"), record.get("replacement_text")
    if decision == "correct":
        if replacement is None or str(replacement) == str(original or ""):
            return no("unchanged")
        hard = hard_class(original, replacement)
        if hard:
            intent = hard                        # a format change is never evidence about the sound
        elif intent in ("NUMBER_FORMAT", "PUNCTUATION"):
            return no("intent_mismatch")
        elif intent == "ASR_INSERTION" and removed_part(original, replacement) is None:
            return no("not_a_removal")
    elif decision in ("move_prev", "move_next"):
        found = classify_move(decision, original, replacement, record.get("neighbour_original_text"),
                              record.get("neighbour_replacement_text"))
        if not found:
            return no("move_changed_text")
        intent = found
    elif decision == "confirm_extra" and replacement is not None and removed_part(original, replacement) is None:
        return no("not_a_removal")
    return dict(eligible=True, reason="ok", intent=intent)


def suspect_of(record, item):
    """(text, characters before, characters after) of the place the decision is about."""
    item = item or {}
    text, span = str(item.get("text") or ""), item.get("span")
    decision = record.get("decision")
    original, replacement = record.get("original_text"), record.get("replacement_text")
    if decision in ("move_prev", "move_next"):
        moved = moved_text(decision, original, replacement, record.get("neighbour_original_text"),
                           record.get("neighbour_replacement_text")) or ""
        base = content(original)
        if decision == "move_next":
            return moved, base[:len(base) - len(moved)][-3:], content(record.get("neighbour_original_text"))[:3]
        return moved, content(record.get("neighbour_original_text"))[-3:], base[len(moved):][:3]
    if decision == "correct" and original is not None and replacement is not None:
        # A hand correction is about the characters it removed or replaced, wherever the item's own
        # word stands: that word may still be in the line.
        left, cut, _new, _right = diff_parts(str(original), str(replacement))
        if cut:
            return cut, content(str(original)[:left])[-3:], content(str(original)[left + len(cut):])[:3]
    if isinstance(span, (list, tuple)) and len(span) == 2 and 0 <= span[0] < span[1] <= len(text):
        return text[span[0]:span[1]], content(text[:span[0]])[-3:], content(text[span[1]:])[:3]
    part = removed_part(original, replacement) if replacement is not None else None
    if part and decision in ("confirm_extra", "correct"):
        at, cut = part
        return cut, content(str(original)[:at])[-3:], content(str(original)[at + len(cut):])[:3]
    suggestion = item.get("suggestion") or {}
    if suggestion.get("action") in ("remove", "move_prev", "move_next") and suggestion.get("text"):
        return str(suggestion["text"]), "", ""
    # 'listen:<kind>:<cue_id>:<source_start_ms>:<suspect text>': the last part is the word itself.
    parts = str(item.get("id") or record.get("item_id") or "").split(":", 4)
    if len(parts) == 5 and parts[0] == "listen" and parts[4]:
        return parts[4], "", ""
    return "", "", ""


def changed_pair(original, replacement):
    """The wrong writing and the right one with a little of the line around them, or None."""
    a, b = str(original or ""), str(replacement or "")
    left, x, y, right = diff_parts(a, b)
    if not y:
        return None
    if x:
        # The glossary's own word finder knows where the word around a changed character ends
        # (副本, 芙宁娜). It is used when it finds exactly one word; otherwise the rule below.
        try:
            from .glossary_learning import extract_term_replacements
            found = extract_term_replacements(a, b)
        except Exception:
            found = []
        if len(found) == 1 and len(content(found[0][0])) >= 2 and a.count(found[0][0]) == 1:
            source, target = clean(found[0][0], 32), clean(found[0][1], 32)
            if source and target and source != target:
                return source, target
    # One character alone matches everywhere: keep the two characters before it (after it when the
    # line starts there), so the suggestion fits the same word in another sentence and nothing else.
    if len(content(x)) < 2:
        lead = a[max(0, left - 2):left]
        trail = right[:2 - len(content(lead))]
        source, target = lead + x + trail, lead + y + trail
    else:
        source, target = x, y
    source, target = clean(source, 32), clean(target, 32)
    return (source, target) if len(content(source)) >= 2 and target and source != target else None


def _number(value):
    if type(value) in (int, float) and value == value and abs(value) < 1e6:
        return round(float(value), 4)
    return None


def features_of(item):
    """The evidence numbers of an item as the program measured them, or None when nothing was measured.

    Only values that are really there: an absent key stays absent, nothing is filled in.
    """
    evidence = (item or {}).get("evidence") or {}
    if not isinstance(evidence, dict):
        return None
    pools = [evidence.get(k) for k in ("sound", "vad", "facts")] + [evidence]
    found = {}
    for name in ("gain", "other", "heard", "near", "known", "voiced", "room", "onset_db", "quieter_db"):
        for pool in pools:
            value = _number(pool.get(name)) if isinstance(pool, dict) else None
            if value is not None:
                found[name] = value
                break
    sound = evidence.get("sound") if isinstance(evidence.get("sound"), dict) else {}
    if "known" not in found:
        sides = [v for v in (_number(sound.get("known_before")), _number(sound.get("known_after"))) if v is not None]
        if sides:
            found["known"] = max(sides)
    second = evidence.get("second") if isinstance(evidence.get("second"), dict) else {}
    for name in ("gain", "heard"):
        value = _number(second.get(name))
        if value is not None:
            found["second_" + name] = value
    if not found:
        return None                             # no audio was looked at: there is nothing acoustic to keep
    span = (item or {}).get("source_range")
    if isinstance(span, (list, tuple)) and len(span) == 2:
        low, high = _number(span[0]), _number(span[1])
        if low is not None and high is not None and high >= low:
            found["duration"] = round(high - low, 4)
            words = [w for w in evidence.get("words") or () if isinstance(w, dict)
                     and _number(w.get("start")) is not None and _number(w.get("end")) is not None]
            before = [w["end"] for w in words if w["end"] <= low + .02]
            after = [w["start"] for w in words if w["start"] >= high - .02]
            if before:
                found["pause_before"] = round(max(0., low - max(before)), 4)
            if after:
                found["pause_after"] = round(max(0., min(after) - high), 4)
    primary = evidence.get("primary") if isinstance(evidence.get("primary"), dict) else {}
    found["position"] = POSITIONS.get(str((item or {}).get("kind") or ""), "other")
    if primary.get("timing_source"):
        found["timing_source"] = str(primary["timing_source"])[:48]
    if primary.get("model"):
        found["primary_model"] = str(primary["model"])[:64]
    return found
