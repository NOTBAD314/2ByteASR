"""Many glossary terms at once: pasted lists, delete / disable / add with one undo, suspicious terms.

User (2026-12-10): "I want to add terms to the library more easily, and delete them more easily in
AI 词库校对, so some don't pollute the library." Shared by the term library page (术语库), AI 词库校对
(``glossary_proofread``) and 专名与方案's term page:

* ``parse_term_paste_line`` reads the ways people write term lists, one term per line:
  ``误识 → 规范词`` (also ``->`` ``=>`` ``=`` Tab, left heard / right correct, as everywhere in the app), ``规范词, 别名1, 别名2`` (also ``，`` ``;`` ``；`` ``|``; a cell that is a
  category name is the category), ``规范词：别名1、别名2``, ``规范词（别名1、别名2）``, ``甲、乙、丙``
  (three terms), with bullets or numbering in front. The import sheet's preview
  (``main_ui_glossary.preview_term_import``) checks every row against the library
  (``glossary_input.validate_term_records``: new / already there / conflict / invalid) and
  gives the rows that tend to pollute it a ``risk`` (``mark_risky``) before anything is written.
* ``add_terms``, ``delete_terms`` and ``set_terms_enabled`` write ``learned_game_terms.json`` once
  per call, across libraries, under the store lock, and return a ``TermBatchEdit`` whose ``undo``
  puts back exactly the libraries it touched (refused when one changed meanwhile, like
  ``term_editing.LibraryEdit``, whose ``undo(legacy)`` it matches). ``record_edit`` gives the same
  undo to any existing writer (``delete_concepts``, ``delete_learned_mappings`` …).
* Disabling a term (停用) sets the existing ``correction_enabled`` field of its rows to false: the
  same switch as 用于纠错 in the term editor, read by ``terminology`` (``TermResolver`` and the
  proofread page skip such terms). The term stays in the library and is listed; nothing is replaced
  into it until it is enabled again. No field is added and none changes meaning.
* ``suspicious_terms`` finds entries that tend to pollute a library: a name or alias of one
  character, an everyday word as a name or alias, far more proposals in this project than the
  other terms, proposals the user keeps rejecting. Reasons are (template, params) pairs of UI
  source strings for ``i18n.tr``.

Terms are named by ``TermRef`` (library id + canonical spelling); ``term_editing.LibraryTerm``
records, ``(library_id, canonical)`` tuples and dicts are accepted wherever terms are taken.
No widgets; the store lock uses ``QLockFile`` like every other writer of the file.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable

from .glossary_input import clean_glossary_term, parse_term_line

# ----------------------------------------------------------------------------- terms


@dataclass(frozen=True)
class TermRef:
    """One term of one library: its library id and canonical spelling.

    ``builtin``: a built-in reference word (deleting hides it, as the term editor does);
    ``library_name``: used only when the library has no entry in the store yet."""
    library_id: str
    canonical: str
    builtin: bool = False
    library_name: str = ''


def term_ref(value) -> TermRef:
    """A ``TermRef`` from a ``LibraryTerm``, ``TermRef``, ``(library_id, canonical)`` or a dict."""
    if isinstance(value, TermRef):
        return value
    if isinstance(value, Mapping):
        return TermRef(str(value.get('library_id') or value.get('library') or ''),
                       _norm(value.get('canonical') or value.get('to') or ''), bool(value.get('builtin')),
                       str(value.get('library_name') or ''))
    if isinstance(value, (tuple, list)):
        return TermRef(str(value[0]), _norm(value[1]), bool(value[2]) if len(value) > 2 else False)
    return TermRef(str(getattr(value, 'library_id')), _norm(getattr(value, 'canonical')),
                   bool(getattr(value, 'builtin', False)), str(getattr(value, 'library_name', '') or ''))


def _norm(value) -> str:
    return ' '.join(str(value or '').split())


def _unique(terms) -> list[TermRef]:
    refs = []
    for value in terms or ():
        ref = term_ref(value)
        if ref.canonical and ref not in refs:
            refs.append(ref)
    return refs


def _plain(value):
    """A JSON round trip: what the store will read back (tuples become lists)."""
    return None if value is None else json.loads(json.dumps(value, ensure_ascii=False))


@contextmanager
def store_lock(legacy):
    """The lock every writer of ``learned_game_terms.json`` takes (reentrant in one thread)."""
    from .learning_review import storage_lock
    from ..storage.guarded_publish import protect
    with storage_lock(legacy.LEARNED_TERMS_PATH), protect(legacy.LEARNED_TERMS_PATH):
        yield


@dataclass
class TermBatchEdit:
    """What one batch call changed, and its undo.

    ``changes``: (storage key, library entry before or None, entry after) per touched library;
    ``names``: the canonical spellings changed; ``count``: terms changed (rows added for ``add``);
    ``skipped``: names given but not changed (not found, already in that state, built-in)."""
    action: str
    names: tuple[str, ...] = ()
    changes: tuple[tuple[str, Any, Any], ...] = ()
    count: int = 0
    skipped: tuple[str, ...] = ()

    @property
    def library_ids(self) -> tuple[str, ...]:
        return tuple(key for key, _before, _after in self.changes)

    def __bool__(self):
        return bool(self.changes)

    def undo(self, legacy) -> None:
        """Put back the touched libraries as they were, in one write.

        Refused (``ValueError``) when any of them changed after this edit, so a later edit made
        elsewhere is never thrown away."""
        if not self.changes:
            return
        with store_lock(legacy):
            payload = legacy.load_learned_term_payload(strict=True)
            games = payload.setdefault('games', {})
            for key, _before, after in self.changes:
                if _plain(games.get(key)) != after:
                    raise ValueError('词库随后已在别处修改，无法直接撤销；请刷新后检查这些词条')
            for key, before, _after in self.changes:
                if before is None:
                    games.pop(key, None)
                else:
                    games[key] = copy.deepcopy(before)
            legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, payload)


def record_edit(legacy, library_ids: Iterable[str], write: Callable[[], Any], *, action='edit',
                names: Iterable[str] = ()) -> tuple[Any, TermBatchEdit]:
    """Run ``write()`` (any existing writer of the store) and return (its result, its undo).

    ``library_ids``: the libraries ``write`` may change. Their entries are read before and after
    under the store lock, so nothing else can write in between."""
    ids = [str(x) for x in dict.fromkeys(library_ids) if str(x)]
    names = tuple(dict.fromkeys(_norm(n) for n in names if _norm(n)))
    with store_lock(legacy):
        games = legacy.load_learned_term_payload(strict=True).get('games', {})
        before = {}
        for identity in ids:
            key = legacy._glossary_entry_key(identity, games)
            before[identity] = (key, _plain(games.get(key)) if key else None)
        result = write()
        games = legacy.load_learned_term_payload(strict=True).get('games', {})
        changes = []
        for identity in ids:
            key, old = before[identity]
            key = key or legacy._glossary_entry_key(identity, games)
            new = _plain(games.get(key)) if key else None
            if key and new != old:
                changes.append((key, old, new))
    return result, TermBatchEdit(action, names, tuple(changes), len(names) if changes else 0)


def _edit_terms(legacy, terms, change, action) -> TermBatchEdit:
    refs = _unique(terms)
    if not refs:
        raise ValueError('请先选择词条')
    with store_lock(legacy):
        payload = legacy.load_learned_term_payload(strict=True)
        games = payload.setdefault('games', {})
        before, touched, names, skipped = {}, set(), [], []
        for ref in refs:
            key = legacy._glossary_entry_key(ref.library_id, games)
            if not key:
                if not (ref.builtin and action == 'delete'):
                    skipped.append(ref.canonical)
                    continue
                key = legacy._glossary_write_key(ref.library_id, games)
            before.setdefault(key, _plain(games.get(key)))
            entry = games.setdefault(key, {'game': ref.library_name or ref.library_id, 'mappings': []})
            if change(entry, ref):
                touched.add(key)
                names.append(ref.canonical)
            else:
                skipped.append(ref.canonical)
        if not touched:
            return TermBatchEdit(action, (), (), 0, tuple(skipped))
        for key in touched:
            legacy._touch_glossary_entry(games[key], key)
        os.makedirs(os.path.dirname(os.path.abspath(legacy.LEARNED_TERMS_PATH)), exist_ok=True)
        legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, payload)
        changes = tuple((key, before[key], _plain(games[key])) for key in before if key in touched)
    return TermBatchEdit(action, tuple(dict.fromkeys(names)), changes, len(set(names)), tuple(skipped))


def _hide_reference(entry, name) -> bool:
    hidden = [str(x) for x in entry.get('hidden_reference_terms') or ()]
    if name in hidden:
        return False
    entry['hidden_reference_terms'] = sorted({*hidden, name})
    return True


def _drop_term(entry, ref: TermRef) -> bool:
    """Remove one canonical spelling and every alias row writing it (``term_editing.edit_term``'s
    delete, for many terms in one write)."""
    name, changed, kept_concept = ref.canonical, False, False
    concepts = entry.get('concepts')
    if isinstance(concepts, list):
        for concept in list(concepts):
            names = concept.get('names') if isinstance(concept, dict) else None
            if not isinstance(names, dict):
                continue
            codes = [code for code, record in names.items() if isinstance(record, dict) and _norm(record.get('name')) == name]
            if not codes:
                continue
            changed = True
            for code in codes:
                names.pop(code)
            if names:
                kept_concept = True      # the concept lives on in its other languages
                continue
            concepts.remove(concept)
            owned = {tuple(key) for key in concept.get('legacy_keys', ()) if isinstance(key, (list, tuple))}
            if owned:
                entry['mappings'] = [row for row in entry.get('mappings', ())
                                     if not isinstance(row, dict) or (row.get('from'), row.get('to')) not in owned]
            if concept.get('reference_name'):
                _hide_reference(entry, str(concept['reference_name']))
    if not kept_concept:
        rows = list(entry.get('mappings') or ())
        kept = [row for row in rows if not (isinstance(row, dict) and _norm(row.get('to')) == name)]
        if len(kept) != len(rows):
            entry['mappings'] = kept
            changed = True
    if ref.builtin:
        changed = _hide_reference(entry, name) or changed
    return changed


def _enable_term(enabled):
    def change(entry, ref: TermRef) -> bool:
        name, changed = ref.canonical, False
        for concept in entry.get('concepts') or ():
            for record in ((concept.get('names') or {}).values() if isinstance(concept, dict) else ()):
                if isinstance(record, dict) and _norm(record.get('name')) == name \
                        and bool(record.get('correction_enabled', True)) != enabled:
                    record['correction_enabled'] = enabled
                    changed = True
        for row in entry.get('mappings') or ():
            if isinstance(row, dict) and _norm(row.get('to')) == name and bool(row.get('correction_enabled', True)) != enabled:
                row['correction_enabled'] = enabled
                changed = True
        return changed
    return change


def delete_terms(legacy, terms) -> TermBatchEdit:
    """Delete whole terms (the canonical spelling and all its aliases) from their libraries.

    One write for all of them; built-in reference words are hidden instead. Returns the undo."""
    return _edit_terms(legacy, terms, _drop_term, 'delete')


def set_terms_enabled(legacy, terms, enabled: bool) -> TermBatchEdit:
    """停用 (``enabled=False``) or 启用 terms: their rows' ``correction_enabled``.

    A disabled term stays in the library and in lists; nothing is replaced into it. Built-in
    reference words have no row to switch and come back in ``skipped``. Returns the undo."""
    return _edit_terms(legacy, terms, _enable_term(bool(enabled)), 'enable' if enabled else 'disable')


def add_terms(legacy, library_id: str, records, *, expected=None, include_risky=False) -> TermBatchEdit:
    """Add reviewed rows (``preview_term_import`` output) to one library in one write.

    Rows with status ``ready`` are added, those with a ``risk`` only when ``include_risky``;
    others are left out. ``expected``: the store digest the preview was made from
    (``guarded_publish.digest``), so a library changed after the preview is not written. Returns
    the undo; ``count`` is the number of rows the store added."""
    rows = [{k: v for k, v in row.items() if k != 'risk'} for row in records
            if row.get('status', 'ready') == 'ready' and (include_risky or not row.get('risk'))]
    if not rows:
        return TermBatchEdit('add')
    from ..storage.guarded_publish import UNSPECIFIED
    added, edit = record_edit(legacy, [library_id], lambda: legacy.import_reviewed_mappings(
        library_id, rows, expected=UNSPECIFIED if expected is None else expected), action='add',
        names=[row['to'] for row in rows])
    edit.count = int(added or 0)
    return edit


# ----------------------------------------------------------------------------- pasted lists

_QUOTES = '"“”\''
_ARROWS = re.compile(r'→|->|=>|\t|(?<=\s)-(?=\s)')
_BULLET = re.compile(r'^\s*(?:[-*+]\s+|[•·●▪◦]\s*|\d{1,3}\s*[.、．)）]\s*|[（(]\d{1,3}[)）]\s*)')
_EQUAL = re.compile(r'(?<![=<>!])[=＝](?![=>])')
_PAREN = re.compile(r'^(?P<name>[^（()）]+?)\s*[（(](?P<inner>[^（()）]+)[）)]$')
_COLON = re.compile(r'\s*(?:：|:(?=\s))\s*')
_LIST = re.compile(r'\s*[,，;；|｜]\s*')
_ITEMS = re.compile(r'\s*[、,，;；|｜]\s*')


def _category_words() -> frozenset[str]:
    from .ai_term_text import FIXED_CATEGORIES
    return frozenset({*FIXED_CATEGORIES, '选手 ID', '人物', '角色', 'Boss', '物品', '方块', '阵营', '地点', '模型',
                      '技能', '事件', '装备', '机制', '活动', '货币', '玩家用语', '专名', '其他'})


def _items(text) -> list[str]:
    return list(dict.fromkeys(clean_glossary_term(item) for item in _ITEMS.split(str(text or '')) if clean_glossary_term(item)))


def _record(raw, source, target, category='其他'):
    return {'from': clean_glossary_term(source), 'to': clean_glossary_term(target), 'category': category or '其他',
            'raw': raw}


def _term_with_aliases(raw, name, cells):
    """规范词 + cells of aliases; one cell naming a category sets the category instead."""
    name = clean_glossary_term(name)
    category, aliases = None, []
    words = _category_words()
    for cell in cells:
        cell = clean_glossary_term(cell)
        if category is None and cell in words:
            category = cell
            continue
        aliases.extend(_items(cell))
    category = category or '其他'
    rows = [_record(raw, name, name, category)]
    rows.extend(_record(raw, alias, name, category) for alias in dict.fromkeys(aliases) if alias != name)
    return rows


def parse_term_paste_line(line: str) -> list[dict]:
    """The rows one pasted line means; [] for a blank line. Never writes anything.

    Rows are ``{from, to, category, raw}`` (``from == to`` for a canonical spelling), plus
    ``parse_error`` when the line cannot be read. Quoted names and explicit arrows / Tabs go through
    ``glossary_input.parse_term_line`` unchanged."""
    raw = str(line or '').strip(' \r\n')
    text = _BULLET.sub('', raw, count=1).strip()
    if not text:
        return []
    if any(quote in text for quote in _QUOTES) or _ARROWS.search(text):
        row = parse_term_line(text)
        row['raw'] = raw
        return [row]
    match = _EQUAL.search(text)
    if match:   # 误识=规范词: left heard, right correct (as in AI 词库校对's add box)
        left, right = text[:match.start()].strip(), clean_glossary_term(text[match.end():])
        if not left or not right or _EQUAL.search(right):
            return [dict(_record(raw, left or text, right or text), parse_error='等号两边都要有词，请编辑该行')]
        return [_record(raw, alias, right) for alias in _items(left)]
    match = _PAREN.match(text)
    if match:
        return _term_with_aliases(raw, match.group('name'), [match.group('inner')])
    match = _COLON.search(text)
    if match and text[:match.start()].strip() and text[match.end():].strip():
        return _term_with_aliases(raw, text[:match.start()], _LIST.split(text[match.end():]))
    if _LIST.search(text):
        cells = [cell for cell in _LIST.split(text) if cell.strip()]
        return _term_with_aliases(raw, cells[0], cells[1:]) if cells else []
    if '、' in text:
        return [_record(raw, item, item) for item in _items(text)]
    name = clean_glossary_term(text)
    return [_record(raw, name, name)]


# ----------------------------------------------------------------------------- suspicious terms

#: Spoken words common enough that a replacement rule on them changes ordinary sentences. Used
#: when the jieba dictionary is not loaded yet; with it, its frequencies decide (below).
EVERYDAY_WORDS = frozenset((
    '然后 可以 一下 我们 你们 他们 她们 这个 那个 什么 时候 现在 已经 还是 就是 但是 因为 所以 如果 没有 不是 知道 '
    '觉得 感觉 东西 一个 一点 一些 这样 那样 怎么 为什么 真的 其实 应该 可能 需要 开始 出来 起来 过来 回来 下去 看看 '
    '一起 自己 大家 今天 明天 昨天 刚才 马上 好的 不错 厉害 哈哈 好吧 来了 走了 这里 那里 哪里 这边 那边 时间 地方 '
    '问题 意思 知道 告诉 喜欢 一样 而且 或者 不过 只是 还有 那么 这么 多少 怎样 最后 后面 前面 上面 下面 里面 外面 '
    '老板 朋友 兄弟 东西 主角 老师 同学 先生 小姐 不要 不会 不能 可是 结果 比较 非常 特别 稍微 一直 突然 终于 直接'
).split())
#: jieba dictionary frequency from which a word counts as everyday: as an alias (it would be
#: replaced everywhere: 倾斜 1144, 主角 693; 古龙 20, 米亚 22 are not) and as a name itself
#: (然后 16239, 可以 70958; 老板 4402, 风暴 1196 are not).
EVERYDAY_ALIAS_FREQ = 500
EVERYDAY_NAME_FREQ = 5000
#: Proposals in one project from which a term stands out (and at least this share of captions).
MANY_HITS = 5
MANY_HITS_SHARE = 0.08
#: Ignored proposals of one term in one project from which it is flagged.
REJECTED = 2


def _frequency(word) -> int | None:
    """jieba frequency, or None while its dictionary is not loaded (never loads it here)."""
    try:
        from ..subtitle_rules import stutter_cleanup
        if not stutter_cleanup._lexicon.cache_info().currsize:
            stutter_cleanup.warm_text_analysis()
            return None
        return stutter_cleanup.word_frequency(word)
    except Exception:  # noqa: BLE001 - no dictionary: the fixed list decides
        return None


def lexicon_ready() -> bool:
    """Whether everyday-word checks use the full dictionary (otherwise ``EVERYDAY_WORDS``)."""
    return _frequency('然后') is not None


def is_everyday(word, *, threshold=EVERYDAY_ALIAS_FREQ) -> bool:
    """A Chinese word people say all the time (``EVERYDAY_WORDS`` or jieba frequency ≥ ``threshold``)."""
    word = _norm(word)
    if len(word) < 2 or not re.search(r'[㐀-鿿]', word):
        return False
    if word in EVERYDAY_WORDS:
        return True
    frequency = _frequency(word)
    return frequency is not None and frequency >= threshold


def _one_character(word) -> bool:
    word = _norm(word)
    return len(word) == 1 or (word.isascii() and word.isalpha() and len(word) <= 2)


def term_word_reasons(canonical, aliases=()) -> list[tuple[str, dict]]:
    """Why a term's own spellings may pollute: one character, everyday words. (template, params)."""
    reasons = []
    name = _norm(canonical)
    if _one_character(name):
        reasons.append(('规范词「{name}」只有一个字', {'name': name}))
    elif is_everyday(name, threshold=EVERYDAY_NAME_FREQ):
        reasons.append(('「{name}」本身是常用词', {'name': name}))
    for alias in aliases:
        alias = _norm(alias)
        if not alias or alias == name:
            continue
        if _one_character(alias):
            reasons.append(('别名「{alias}」只有一个字，每个「{alias}」都会被改', {'alias': alias}))
        elif is_everyday(alias):
            reasons.append(('别名「{alias}」是常用词，每个「{alias}」都会被改', {'alias': alias}))
    return reasons


def many_hits_threshold(hits: Mapping[str, int], captions: int) -> int:
    """Proposals from which a term stands out: ``MANY_HITS``, ``MANY_HITS_SHARE`` of the captions and
    three times the median of the terms that have proposals, whichever is highest."""
    counts = sorted(count for count in hits.values() if count > 0)
    median = counts[len(counts) // 2] if counts else 0
    return max(MANY_HITS, math.ceil(MANY_HITS_SHARE * max(0, captions)), 3 * median)


def suspicious_terms(records, *, hits: Mapping[str, int] | None = None, rejections: Mapping[str, int] | None = None,
                     captions: int = 0, words: Mapping | None = None) -> dict[tuple[str, str], list[tuple[str, dict]]]:
    """``{(library_id, canonical): reasons}`` for the terms worth a second look.

    ``records``: ``LibraryTerm``-like objects (``library_id``, ``canonical``, ``aliases``);
    ``hits``: proposals per canonical spelling in this project; ``rejections``: ignored proposals per
    canonical spelling; ``captions``: how many captions were checked; ``words``: precomputed
    ``term_word_reasons`` per (library_id, canonical), to skip the word checks of a large library."""
    hits, rejections = dict(hits or {}), dict(rejections or {})
    many = many_hits_threshold(hits, captions)
    found = {}
    for record in records:
        key = (str(record.library_id), _norm(record.canonical))
        reasons = list(words.get(key, ()) if words is not None else term_word_reasons(record.canonical, record.aliases))
        count = hits.get(record.canonical, 0)
        if count >= many:
            reasons.append(('这次有 {count} 处建议，比别的词多很多', {'count': count}))
        rejected = rejections.get(record.canonical, 0)
        if rejected >= REJECTED:
            reasons.append(('你已经拒绝过它的建议 {count} 次', {'count': rejected}))
        if reasons:
            found[key] = reasons
    return found


def mark_risky(rows: list[dict]) -> list[dict]:
    """Rows ready to add whose spellings tend to pollute get ``risk``: the reasons as interface
    text. Their status stays ``ready`` (callers that only read the status are unchanged);
    ``add_terms`` leaves them out unless asked."""
    result = []
    for original in rows:
        row = dict(original)
        row.pop('risk', None)
        if row.get('status') == 'ready':
            source, target = row.get('from', ''), row.get('to', '')
            reasons = term_word_reasons(target, (source,) if source != target else ())
            if reasons:
                row['risk'] = '；'.join(reason_texts(reasons))
        result.append(row)
    return result


def rejection_counts(decisions) -> dict[str, int]:
    """Ignored proposals per written name, from a project's AI 词库校对 decisions
    (``studio_state['glossary_proofread_decisions']``: cue id → decision records)."""
    counts: dict[str, int] = {}
    for records in (decisions or {}).values() if isinstance(decisions, Mapping) else ():
        for record in records if isinstance(records, (list, tuple)) else ():
            if isinstance(record, Mapping) and record.get('state') == 'ignored' and record.get('replacement'):
                name = str(record['replacement'])
                counts[name] = counts.get(name, 0) + 1
    return counts


def reason_texts(reasons) -> list[str]:
    """Reasons as interface text."""
    from ..i18n import tr
    return [str(tr(template, **params)) for template, params in reasons or ()]


__all__ = [
    'EVERYDAY_WORDS', 'TermBatchEdit', 'TermRef', 'add_terms', 'delete_terms', 'is_everyday', 'lexicon_ready',
    'many_hits_threshold', 'mark_risky', 'parse_term_paste_line', 'reason_texts', 'record_edit', 'rejection_counts',
    'set_terms_enabled', 'store_lock', 'suspicious_terms', 'term_ref', 'term_word_reasons',
]
