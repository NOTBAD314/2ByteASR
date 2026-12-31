"""Dialogue-only evidence. Adjacent turns must share a subject, not just polarity."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .highlight_quality import clean, ROUTINE

# Both sides must refer to the same thing. A sign change alone (e.g. "free
# entry to a park" followed by "the cinema charges") is not a reversal.
PAIRS = (
    ('免费|免費|不要钱|不要錢|免票', '收费|收費|付费|付費|付钱|付錢'),
    ('安全|无害|無害', '危险|危險|有毒|致命'),
    ('永久|无限|無限', '到期|限时|限時|过期|過期'),
    ('隐身|隱身|看不见|看不見', '暴露|看得见|看得見|被发现|被發現'),
    ('开门|開門|解锁|解鎖', '上锁|上鎖|锁死|鎖死'),
    ('退出|出口', '入口|起点|起點'),
    ('保证|保證|肯定|一定|绝对|絕對|当然|當然', '没有|沒有|没能|沒能|根本不|完全不|并不|並不'),
)
POLARITY = tuple((re.compile(a), re.compile(b)) for a, b in PAIRS)
ROLES = re.compile(r'(我|你|他|她|队友|隊友|教练|教練|对手|對手|老板|老闆|警卫|警衛|小偷)'
                   r'(?:们|們)?(?:负责|負責|来|來|要|正|在|一直|正在|帮忙|幫忙){0,3}'
                   r'(保护|保護|追|带|帶|救|抓|教|打|骗|騙|帮|幫|吓|嚇|偷袭|偷襲)'
                   r'(我|你|他|她|队友|隊友|教练|教練|对手|對手|老板|老闆|警卫|警衛|小偷)')
STOP = re.compile(r'大家|今天|现在|現在|我們|我们|这个|這個|那个|那個|这里|這裡|完全|根本|就是|还是|還是|然后|然後|可以|一个|一個|他们|他們|怎么|怎麼')
NEGATED = re.compile(r'(?:不|沒|没|不是|并非|並非|沒有|没有|并不|並不)$')
PROCEDURE = re.compile(r'教程|说明书|說明書|选项|選項|切换|切換|点击|點擊|分别|分別|例如|下一步|设置为|設為')


@dataclass(frozen=True)
class Contrast:
    score: float
    reason: str


def _words(text):
    return clean(unicodedata.normalize('NFKC', text[:300]))


def _pairs(text):
    return {part[i:i+2] for part in STOP.split(text) for i in range(len(part)-1)}


def contrast(a, b):
    """Explainable local semantic score for a two-turn exchange."""
    if any(ROUTINE.search(t) or PROCEDURE.search(t) for t in (a, b)):
        return None
    left, right = _words(a), _words(b)
    if len(left) < 4 or len(right) < 4 or left == right:
        return None
    first, second = ROLES.search(left), ROLES.search(right)
    if (first and second and first[1] != first[3] and first.groups() == second.groups()[::-1]
            and not NEGATED.search(left[:first.start()]) and not NEGATED.search(right[:second.start()])):
        return Contrast(.93, f'角色反差：{first[1]}{first[2]}{first[3]} → {second[1]}{second[2]}{second[3]}')
    for pos, neg in POLARITY:
        la, lb = pos.search(left), neg.search(right)
        if not la or not lb or neg.search(left) or pos.search(right):
            continue
        if NEGATED.search(left[:la.start()]) or NEGATED.search(right[:lb.start()]):
            continue
        context = _pairs(left[:la.start()]) & _pairs(right[:lb.start()])
        if not context:
            continue
        # An assertion and denial must also agree on what is missing.
        if pos is POLARITY[-1][0] and not _pairs(left[la.end():]) & _pairs(right[lb.end():]):
            continue
        overlap = len(context) / max(1, len(_pairs(left[:la.start()]) | _pairs(right[:lb.start()])))
        return Contrast(.78 + .12*overlap, f'同一话题出现反差：「{la[0]}」转为「{lb[0]}」')
    return None


def dialogue_pairs(cues):
    return {i: hit for i in range(1, len(cues))
            if 0 <= cues[i].start_ms-cues[i-1].end_ms < 2000
            and (hit := contrast(cues[i-1].text, cues[i].text))}


def sample_indices(cues, matches, limit=12, *, priorities=()):
    """Reserve space across the source, including weak speech with no peak."""
    eligible = [i for i, c in enumerate(cues) if c.end_ms>c.start_ms>=0
                and not ROUTINE.search(c.text) and clean(c.text)]
    if len(eligible)<=limit:
        return eligible
    if priorities:
        # A real acoustic onset takes precedence over an arbitrary percentile.
        # Deduplicate by source cue; a moved piece of unrelated narration must
        # not displace a supported weak event when a sample slot is available.
        valid = set(eligible)
        ordered = list(dict.fromkeys(i for i in priorities if i in valid))[:limit]
    else:
        ordered = sorted(matches, key=lambda i: -matches[i].score)[:limit//2]
    keep = set(ordered)
    pool = [i for i in eligible if i not in keep]
    slots = limit-len(keep)
    keep.update(pool[round(j*(len(pool)-1)/max(1, slots-1))] for j in range(slots))
    return sorted(keep)
