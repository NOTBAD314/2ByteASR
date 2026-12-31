"""Names and words: the terms of a game, and the content words of a caption.

Terms come from the caller (a project's glossary), or from the name lists this repository already ships
(``lexicons/`` and ``game_profiles.json``) when the title or the caller names one of those games.
Matching and tokenizing work on the simplified, casefolded text; that conversion keeps every character
position, so offsets are valid in the caption as written.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re

from .contract import Term

ROOT = Path(__file__).resolve().parents[3]
# Category names used in the shipped lists -> the contract's.
CATEGORIES = {
    'spirit': 'creature', 'weapon': 'equipment', 'enemy': 'boss', 'region': 'location', 'character': 'character',
    'creature': 'creature', 'skill': 'skill', 'equipment': 'equipment', 'boss': 'boss', 'location': 'location',
    'mode': 'mode', 'person': 'person', 'item': 'item', 'game_mechanic': 'mode', 'mechanic': 'mode',
}
ROLE_CATEGORIES = ('character', 'creature', 'boss', 'person')

# Words that say nothing about the subject. Kept short on purpose: weights fade common words per video as well.
STOP = frozenset("""
这个 那个 这些 那些 一个 一下 一点 有点 什么 怎么 怎样 为什么 可以 可能 应该 就是 不是 还是 但是 然后 因为 所以 如果 的话
我们 你们 他们 她们 它们 大家 自己 人家 咱们 现在 刚才 刚刚 今天 昨天 明天 时候 之前 之后 以后 以前 后面 前面 里面 外面 上面
下面 这里 那里 这边 那边 哪里 觉得 感觉 知道 看到 看看 起来 出来 过来 过去 下来 下去 上来 进去 回来 直接 其实 真的 已经 一直
一样 这样 那样 怎么样 没有 不要 不会 不能 不用 需要 开始 继续 结束 东西 事情 问题 地方 有没有 是不是 能不能 会不会 好像 反正
比较 非常 特别 稍微 肯定 当然 而且 或者 不过 只是 只有 只要 还有 又是 都是 也是 那么 这么 多少 几个 两个 三个 一次 一会 一会儿
哈哈 哈哈哈 哈哈哈哈 等等 好吧 好的 行吧 对吧 是吧 来说 说话 说的 所谓 完全 基本 基本上 主要 最后 最近 首先 其次 突然 居然 竟然 终于 马上
赶紧 直播 主播 弹幕 直播间 视频 兄弟 兄弟们 家人 家人们 朋友们 各位 老铁 ok 就行 算了 不行 可是 虽然 不过 差不多 一定 本来 原来 反而 结果
全是 别提 真是 算是 总是 老是 要是 正是 谢谢 感谢 多谢 可算 总算 没事 不够 够了 几次 多少次 哪个 哪些 谁知道 是谁 干嘛 干什么 怎么办
""".split())
_LATIN = re.compile(r'[a-z][a-z0-9+\-]*|\d+(?:\.\d+)?[a-z%]*')
_WORD = re.compile(r'[\u4e00-\u9fff]{2,}|[a-z][a-z0-9+\-]+')


def fold(text: str) -> str:
    """Simplified and casefolded, one character for one character."""
    from ...subtitle_rules.chinese_script import to_simplified
    simple = to_simplified(text)
    lowered = simple.lower()
    return lowered if len(lowered) == len(text) else simple


@lru_cache(maxsize=1)
def _profiles() -> dict:
    try:
        return dict(json.loads((ROOT / 'game_profiles.json').read_text(encoding='utf-8'))['profiles'])
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def known_game(*texts: str) -> str:
    """The shipped game a title or a field names, else ''."""
    folded = ''.join(re.sub(r'[\s:：·]+', '', fold(text)) for text in texts if text)
    found = [name for name in _profiles()
             if any(len(key) >= 2 and key in folded for key in
                    (re.sub(r'[\s:：·]+', '', fold(name)), fold(str(_profiles()[name].get('identity') or name))))]
    return max(found, key=len, default='')


@lru_cache(maxsize=16)
def shipped_terms(game: str) -> tuple[Term, ...]:
    """The names this repository ships for a game; () for a game it does not know."""
    profile = _profiles().get(game)
    if not profile:
        return ()
    rows: dict[str, Term] = {}
    for row in profile.get('terms') or ():
        if row.get('confirmed'):
            rows[row['canonical']] = Term(row['canonical'], CATEGORIES.get(row.get('category'), 'other'),
                                          tuple(row.get('aliases') or ()))
    for name in profile.get('lexicons') or ():
        try:
            payload = json.loads((ROOT / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        category = CATEGORIES.get(payload.get('category'), 'other')
        for entry in payload.get('entries') or ():
            text = str(entry.get('name') or '')
            if text:
                rows.setdefault(text, Term(text, category))
    return tuple(rows.values())


class TermIndex:
    """Longest term at each position. One-character names are left out: they are ordinary words far more often."""

    def __init__(self, terms):
        self.names: dict[str, tuple[str, str]] = {}
        for term in terms:
            for name in (term.text, *term.aliases):
                folded = fold(name.strip())
                if len(folded) >= 2 and folded not in STOP:
                    self.names.setdefault(folded, (term.text, term.category))
        self.longest: dict[str, int] = {}
        for name in self.names:
            self.longest[name[0]] = max(self.longest.get(name[0], 0), len(name))
        self.version = str(len(self.names))

    def find(self, folded: str) -> list[tuple[int, int, str, str]]:
        """(start, end, canonical, category) of every term in a folded text, left to right."""
        rows, at = [], 0
        while at < len(folded):
            for size in range(min(self.longest.get(folded[at], 0), len(folded) - at), 1, -1):
                piece = folded[at:at + size]
                hit = self.names.get(piece)
                if hit and not (piece.isascii() and _inside_word(folded, at, at + size)):
                    rows.append((at, at + size, *hit))
                    at += size - 1
                    break
            at += 1
        return rows


def _inside_word(text, start, end):
    return (start > 0 and text[start - 1].isascii() and text[start - 1].isalnum()
            or end < len(text) and text[end].isascii() and text[end].isalnum())


@lru_cache(maxsize=1)
def _cutter():
    """jieba is part of the app's requirements; without it, runs of characters become overlapping pairs."""
    try:
        import logging
        import jieba
    except ImportError:
        return lambda run: [run[at:at + 2] for at in range(len(run) - 1)]
    jieba.setLogLevel(logging.WARNING)
    return jieba.lcut


@lru_cache(maxsize=1)
def _tags() -> dict:
    """jieba's own word -> part of speech table; {} without jieba."""
    try:
        import jieba.posseg as posseg
    except ImportError:
        return {}
    _cutter()
    posseg.dt.initialize()
    return posseg.dt.word_tag_tab


def common_word(word: str, above: int = 2_000) -> bool:
    """An everyday word by jieba's corpus counts. False when jieba is missing."""
    if word.isascii() or not _tags():
        return False
    import jieba
    return (jieba.dt.FREQ.get(word) or 0) > above


def known_word(word: str) -> bool:
    """In jieba's dictionary. A word it had to guess is often a wrong cut."""
    return not _tags() or word in _tags()


def names_something(word: str) -> bool:
    """Could stand in a title: a noun, or a word no dictionary knows (usually a name)."""
    tag = _tags().get(word)
    return tag is None or tag[:1] in ('n', 'j', 'l', 'i') or tag in ('vn', 'an', 'eng', 'x')


def does_something(word: str) -> bool:
    return (_tags().get(word) or 'v')[:1] == 'v'


def words(folded: str) -> list[str]:
    """Content words of a folded text, in order."""
    found = []
    for piece in _WORD.findall(folded):
        parts = [piece] if piece.isascii() else _cutter()(piece)
        found.extend(part for part in parts if len(part) >= 2 and part not in STOP)
    return found
