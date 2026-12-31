"""Evidence-first shortlisting. The AI supplies references; only source clocks define cuts."""
from __future__ import annotations

import re

SETUP = re.compile(r'如果|本来|以为|明明|打赌|只要|说好|这次|怎么|为什么|万一|要是|假如|到底|能不能|[?？]|what if|why\b|thought\b|もし|まさか', re.I)
TURN = re.compile(r'结果|却|反而|原来|居然|竟然|但是|没想到|其实|才发现|最后|突然|反杀|翻盘|赢了|输了|成功了|失败了|原本|真相|所以|turns out|instead|but\b|結局|なのに|実は', re.I)
ROUTINE = re.compile(r'谢谢.{0,18}(?:礼物|关注|老板|舰长|投喂|打赏)|欢迎.{0,12}直播间|点个关注|感谢.{0,16}(?:送的|礼物|关注)|家人们上链接')
FILLER = re.compile(r'^(?:嗯+|呃+|啊+|哈哈+|卧槽|我靠|不是吧|好好好|对对对|666+|笑死|离谱|不是|然后|[哇哦欸唉诶呀]+)+$')
EMPTY_REASON = re.compile(r'^(?:这个|这段|非常|很|太|片段|很有|内容|精彩|有趣|好笑|有看点|有意思|气氛热烈|值得剪辑|值得看|情绪激动|弹幕很多|反应强烈|了)+$')


def clean(text):
    return re.sub(r'[^\w\u3040-\u30ff]+', '', text).casefold()


def dialogue_signals(cues, semantic):
    """Linear bounded neighbourhood, not quadratic rescans for each exclamation."""
    for index, cue in enumerate(cues):
        text = cue.text.strip()
        trigger = semantic.search(text)
        expressive = len(re.findall(r'[!?！？]', text))
        turn = TURN.search(text)
        if not (trigger or expressive >= 2 or turn) or ROUTINE.search(text):
            continue
        nearby = [c for c in cues[max(0, index-4):index+4]
                  if abs(c.start_ms - cue.start_ms) <= 14000 and not ROUTINE.search(c.text)]
        lines = [clean(c.text) for c in nearby]
        distinct = {line for line in lines if len(line) >= 3 and not FILLER.fullmatch(line)}
        setup = any(c.start_ms < cue.start_ms and SETUP.search(c.text) for c in nearby)
        reply = any(c.start_ms >= cue.end_ms and len(clean(c.text)) >= 3 for c in nearby)
        if not distinct or (len(distinct) == 1 and sum(map(len, distinct)) < 7):
            continue
        if not trigger and expressive < 2 and not (turn and setup and len(distinct) >= 2):
            continue
        if FILLER.fullmatch(clean(text)) and len(distinct) < 2:
            continue
        information = min(1., sum(min(18, len(line)) for line in distinct) / 50)
        variety = len(distinct) / max(1, len(lines))
        score = (.32 + .15 * information + .11 * variety + .10 * bool(trigger) + .10 * bool(turn)
                 + .10 * setup + .06 * reply + .03 * min(2, expressive))
        yield cue, min(.97, score), '字幕出现强情绪/转折' if trigger or expressive else '对话里出现预期与结果的反差'


def _review(candidate, min_seconds, max_seconds, by_ai, index):
    # Preserve XML-only reactions as leads. Never promote AI guesses or a
    # made-up evidence reference to a suggested cut.
    if by_ai and candidate.origin != 'ai':
        return False
    if by_ai and (EMPTY_REASON.fullmatch(clean(candidate.clip_reason)) or not clean(candidate.title)):
        return False
    if not candidate.clip_range:
        return bool(candidate.danmaku_signal or not by_ai)
    start, end = candidate.clip_range
    lines = [r for r in candidate.evidence if r['kind'] == 'subtitle'
             and r['end_ms'] > start and r['start_ms'] < end]
    useful = {clean(r['text']) for r in lines if not ROUTINE.search(r['text'])}
    useful = {line for line in useful if len(line) >= 2 and not FILLER.fullmatch(line)}
    if not by_ai and candidate.origin=="local" and len(useful)<2:
        from .highlight_links import source_ranges
        sections = source_ranges(candidate)
        if len(sections)==2:
            lo,hi = sections[0]
            useful.update(clean(r["text"]) for r in candidate.evidence
                          if r.get("kind")=="subtitle" and r.get("role") in ("前因","铺垫")
                          and lo<=r["start_ms"]<r["end_ms"]<=hi
                          and not ROUTINE.search(r["text"]) and not FILLER.fullmatch(clean(r["text"])))
    if len(useful) < 2 or sum(map(len, useful)) < 10:
        return False
    # An unsupported boundary is not permission to shorten or pad a clip.
    span = end - start
    # Preserve the normal gap guard. Only a complete, source-verified local
    # event may bridge silence, with no intervening dialogue outside the link.
    from .highlight_links import event_trace
    trace = event_trace(candidate)
    compact = (not by_ai and span <= 60000 and trace.get("setup_ref") in {r.get("id") for r in lines[:2]}
               and lines[0].get("role") == "前因" and lines[-1].get("role") == "反应"
               and any(r["id"] == candidate.key_moment_ref and r.get("role") == "反转" for r in lines))
    if (span < 2500 or span > max_seconds * 1000 or not candidate.key_moment_ref
            or (not compact and any(b['start_ms'] - a['end_ms'] > 9000 for a, b in zip(lines, lines[1:])))
            or lines[0]['start_ms'] < start or lines[-1]['end_ms'] > end
            or lines[-1]['text'].rstrip().endswith(('，', ',', '因为', '然后', '但是', '所以'))):
        return False
    if by_ai:
        # Respect the model's cross-window ordering, not just the local peak.
        # A shorter complete story beats a padded one; length is a preference.
        density = min(1., sum(map(len, useful)) / max(10., span / 500))
        completeness = int(bool(SETUP.search(lines[0]['text']))) + int(any(TURN.search(r['text']) for r in lines))
        score = (.40 * candidate.score + .27 / (1 + index * .3) + .13 * density
                 + .07 * completeness + .06 * (span >= min_seconds * 1000))
        candidate.score = min(.99, score)
        candidate.grade = ''
    return True


def editorial_pass(items, *, limit, max_seconds, min_seconds=0, by_ai):
    from .highlight_evidence import ranked_unique
    shortlist = [item for index, item in enumerate(items)
                 if _review(item, min_seconds, max_seconds, by_ai, index)]
    result = []
    for item in ranked_unique(shortlist):
        if len(result) >= max(0, limit):
            break
        if item.clip_range:
            a, b = item.clip_range
            if any(old.clip_range and min(b, old.source_out_ms) - max(a, old.source_in_ms)
                   >= .80 * min(b-a, old.source_out_ms-old.source_in_ms) for old in result):
                continue
        result.append(item)
    return result
