"""Repair Chinese line breaks that leave a word waiting for the next line (2026-12-23).

The correction round only sends hard errors back (almost always a line over the
limit) and in practice only adds cuts. Lines such as 您之前没有 | 进行过个人财务,
但是已经有 10 起案件 | 之后 你这一起不可能 | 再是 10 起了 and 银行 | 刚才收到的
预告信 stayed as the first answer put them, although a real sentence end, a
pause or a written comma stood a few words away.

Only the neighbourhood of a defective cut is reconsidered: a line that stops on
a function word waiting for the next line (没有, 别的, 把, 的 + noun, a subject
pronoun), a line that opens with 之后/了/吗, or a stray piece of one or two
characters. Inside that neighbourhood cuts may move, disappear or be added; the
cheapest path wins when it is worth at least ``MIN_GAIN``. Every other cut of
the model stays: the tokenizer's opinion about nouns and verbs is not evidence
against it. Text, order, numbers, confirmed terms, fixed cuts and the length
limit are never negotiable, and no request is sent.
"""
from __future__ import annotations

import math
import re

VERSION = 'zh-evidence-path-v6'
MIN_GAIN = 1.2
DEFECT = 1.4            # a cut that breaks at least this much is reconsidered
OWN_CUT = .6            # what a cut the model did not choose costs extra
DROPPED_CUT = .9        # what giving up a sound cut of the model costs
BREATH = 2.             # a silence up to this long inside a phrase may be read across (longer: always a cut)
BREATH_COST = .5        # per second of silence a line is shown across
BREATH_DEFECT = 1.8     # what a cut must break before a silence is read across: 想跟我们 (0.66 s) 叠呀
_REPORTED = frozenset({'说', '觉得', '感觉', '知道', '认为', '以为', '发现', '听说', '希望'})
COMFORT = 14            # a wider limit is no reason to join lines that read well apart
_STRONG = '。！？.!?；;…'
_WEAK = '，、,：:'
_ADVERBS = frozenset({'就', '也', '都', '才', '又', '再', '还', '很', '太', '最', '更', '真', '真的', '可能', '一定', '已经', '正在',
                      '非常', '特别', '明显', '显然', '不', '没', '没有', '别', '只', '却', '并', '这么', '那么', '多么', '其实', '估计', '大概', '肯定', '全都', '一直', '不可能'})
_SENTENCE_ADVERBS = frozenset({'其实', '估计', '大概', '肯定', '可能', '一直', '已经', '明显', '显然'})
_MODALS = frozenset({'能', '会', '要', '可以', '应该', '必须', '需要', '想', '得', '敢', '肯', '能够', '想要', '不能', '不会',
                     '不要', '不想', '不用', '有没有', '能不能', '会不会', '是不是', '要不要', '想不想', '可不可以'})
_WANTING = frozenset({'喜欢', '愿意', '打算', '懒得', '值得', '忍不住'})          # what is wanted is a verb: 喜欢 | 看这种
_PLURALS = frozenset({'我们', '你们', '他们', '她们', '咱们', '大家'})
_DETERMINERS = frozenset({'这个', '那个', '这些', '那些', '这种', '那种', '某个', '每个', '整个', '哪个', '别的', '其他',
                          '所有', '什么', '一些', '任何', '各种', '有的'})
_SUBJECTS = frozenset({'我', '你', '他', '她', '它', '我们', '你们', '他们', '她们', '咱们', '大家', '这', '那', '谁', '您'})
_AFTER_ONLY = frozenset({'之后', '之前', '以后', '以前', '之间', '的时候', '时候', '以上', '以下', '以内', '左右', '起来', '出来', '下去',
                         '出去', '进去', '上去', '下来', '过来', '过去', '回来', '回去', '似的', '一样'})
_DIRECTIONS = frozenset({'起来', '出来', '下去', '出去', '进去', '上去', '下来', '过来', '过去', '回来', '回去'})
_INTERJECTION = re.compile('[啊哎诶欸哦噢呀唉嗯呃哇嗨喂嘿哈哼]+')
_ABOUT = frozenset({'近', '约', '大约', '将近', '超过', '不到', '至少', '最多', '共', '达'})
_SAYING = frozenset({'觉得', '认为', '以为', '感觉'})
_PARTICLES = frozenset('的了吗呢吧啊呀嘛么啦地得着过')
_FINAL = frozenset('吗呢吧啊呀嘛啦哦')            # what a spoken sentence ends with; it has one of them
_EITHER_SIDE = frozenset('啊呀')               # 身板 | 啊换完血: closes this line or opens the next
_AMOUNTS = frozenset('级分秒块元年月日号点岁度米斤倍层')   # 74 级 | 对方…: a complete amount
_VERBS_TOO = frozenset({'别管', '不怕'})                    # the tokenizer calls them conjunctions
_COPULAS = frozenset({'是', '就是', '也是', '不是', '只是', '像是', '好像是', '说是', '算是'})
_WAITING_PREPOSITIONS = frozenset({'在', '根据', '按照', '关于', '通过', '随着', '针对', '为了', '除了', '沿着', '至于'})
_ORDINAL = re.compile(r'第[零一二两三四五六七八九十百\d]+[^零一二两三四五六七八九十百\d]?')
_COUNTED_ACTION = re.compile(r'[一两几](?:点|下|会儿?|步|次|遍|趟|圈|眼|声|回|阵)')      # 往前坐了一点 | 侦探阁下
_GROUP = re.compile(r'(?:[两二三四五六七八九十几俩仨\d]+个?人?|几位|[两三四五六七八九十]位)')   # 我们 | 几个朋友
_THIS = frozenset({'这', '那', '每', '哪', '某'})
_PLACES = frozenset({'这边', '那边', '这里', '那里', '这儿', '那儿'})
_PREDICATES = tuple('vadilz')
_GOVERNED = frozenset({'比', '把', '被', '让', '给', '对', '跟', '向', '替', '为', '像', '叫', '帮', '在'})
_NEEDS_VERB = frozenset({'把', '被', '跟', '向', '替', '为', '和', '与', '同'})        # prepositions whose phrase never ends a statement


def _raw_mark(quality, edge):
    left = quality.index.text[:quality.index.raw_edges[edge]].rstrip()
    mark = left[-1:] if left else ''
    return mark or ' '


def _pause(quality, edge):
    """The silence at ``edge``; a last word held for over a second is as clear an end."""
    return max(quality.pauses.get(edge, 0.), .5 if edge in getattr(quality, 'held_ends', ()) else 0.)


def evidence(quality, edge):
    """How clearly the speech or the source text ends something at ``edge`` (0 none … 1 clear)."""
    mark = _raw_mark(quality, edge)
    pause = _pause(quality, edge)
    written = getattr(quality, 'provider_marks', {}).get(edge, '')
    if mark in _STRONG or pause >= .5:
        return 1.
    if written and written in _STRONG:
        return .9
    if mark in _WEAK or pause >= .3:
        return .8
    if edge in getattr(quality, 'source_edges', ()):
        return .75
    if written:
        return .7
    if edge in getattr(quality, 'pause_edges', ()):
        return .6
    if pause >= .18 or _token_ending(quality, edge) == 'y':
        return .5                                   # 感谢您并选择啊 | 并感谢…
    return 0.


def _token_ending(quality, edge):
    from .ai_boundary_policy import _token_maps
    return str(_token_maps(quality)[0].get(edge, {}).get('pos', ''))[:1]


_ADDRESSED = frozenset({'老板', '老板娘', '妈妈', '爸爸', '妈', '爸', '老师', '师傅', '老公', '老婆', '宝贝', '兄弟', '兄弟们', '大哥', '大姐', '朋友们', '家人们'})
_CLAUSE_OPENERS = frozenset({'但', '但是', '不过', '可是', '然后', '所以', '因为', '如果', '而且', '虽然', '于是', '结果', '只要', '除非', '既然', '要是'})


def _following(quality, edge, limit=14):
    """The words after ``edge`` up to the next audible or written end."""
    from .ai_boundary_policy import _token_maps
    starts, found, at = _token_maps(quality)[1], [], edge
    while at in starts and starts[at]['end']-edge <= limit:
        found.append(starts[at])
        at = starts[at]['end']
        if evidence(quality, at) >= .5:
            break
    return found


def _preceding(quality, edge, limit=14):
    """The words in front of ``edge`` back to the last audible or written end, the nearest first."""
    from .ai_boundary_policy import _token_maps
    ends, found, at = _token_maps(quality)[0], [], edge
    while at in ends and edge-ends[at]['start'] <= limit:
        found.append(ends[at])
        at = ends[at]['start']
        if at and evidence(quality, at) >= .5:
            break
    return found


def _is_de(token):
    return token['text'] == '的' and token['pos'][:1] == 'u'


def modifier_ahead(quality, edge):
    """The next words describe a noun that follows them: 推理向的 东西, 机械系的 魔攻技能, 作为证物收起来的 预告信."""
    words = _following(quality, edge)
    for at, token in enumerate(words):
        if _is_de(token):
            return 0 < at < len(words)-1 and words[at+1]['pos'][:1] not in tuple('yudpceo')
        if token['pos'][:1] in ('y', 'e') or token['text'] == '是':
            return False
    return False


def _compound(words):
    """预告 + 信, 录音 + 笔 behind 的: the tokenizer calls the first half of the noun a verb."""
    return (len(words) > 1 and words[0]['pos'][:1] == 'v' and len(words[0]['text']) == 2 and words[1]['pos'][:1] == 'n'
            and len(words[1]['text']) == 1 and all(x['pos'][:1] in ('y', 'e', 'u') for x in words[2:]))


def _counted_noun(words):
    """一个新解法: what a number and a measure word count is a noun, whatever the tokenizer calls it."""
    return (len(words) in (2, 3) and words[0]['pos'][:1] == 'm' and len(words[0]['text']) > 1 and words[-1]['pos'][:1] in ('v', 'n')
            and len(words[-1]['text']) == 2 and all(x['pos'][:1] == 'a' for x in words[1:-1]))


def _predicate(words):
    """Whether ``words`` say something themselves; what only describes a noun (… 的) does not count."""
    last = max((at for at, token in enumerate(words) if _is_de(token) and at < len(words)-1), default=-1)
    rest = words[last+1:]
    if last >= 0 and _compound(rest) or _counted_noun(rest):
        return False
    return bool(rest) and (any(token['pos'][:1] in _PREDICATES and token['pos'] not in ('vn', 'zg') for token in rest)
                           or rest[0]['text'][:1] in ('太', '比', '很'))


def _determiner(tokens, token):
    """那位, 这种, or 那 with its measure word, whichever way the tokenizer cut it."""
    word = token['text']
    if word in _DETERMINERS or len(word) == 2 and word[0] in _THIS and token['pos'][:1] == 'r' and word not in _PLACES | {'那么', '这么', '这样', '那样'}:
        return True
    following = tokens.get(token['end'])
    return word in _THIS and following is not None and len(following['text']) == 1 and following['text'] in '把本条张件块台家次位个种些只辆座份段部篇场'


def restarts(quality, edge):
    """对你 | 你觉得, 就是我 | 我想说: the same pronoun closes one phrase and opens the next."""
    from .ai_boundary_policy import _token_maps
    left, right = (tokens.get(edge) for tokens in _token_maps(quality))
    return left is not None and right is not None and left['text'] == right['text'] and left['pos'][:1] == 'r'


def statement_seam(quality, edge):
    """One complete statement ends and a subject or a conjunction opens the next: 我也不太清楚 | 你去问老板.

    A verb that may take the second as its object ends nothing.
    """
    from .ai_boundary_policy import _token_maps
    from .sentence_heads import governs_object
    left, after = _token_maps(quality)[0].get(edge), _following(quality, edge)
    if left is None or len(after) < 2 or evidence(quality, edge) >= .5:
        return False
    if after[0]['text'] in _CLAUSE_OPENERS:
        return left['pos'][:1] not in ('c', 'p', 'd') and left['text'] not in _COPULAS | _SAYING
    if after[0]['text'] not in _SUBJECTS:
        return False
    before = _preceding(quality, edge)[::-1]
    closed = left['text'] == '了' and left['pos'][:1] in ('u', 'y') or left['pos'][:1] == 'a' and len(before) > 1
    if not closed or edge-before[0]['start'] < 4 or not _predicate(before):
        return False
    verb = _token_maps(quality)[0].get(left['start']) if left['text'] == '了' else None
    if verb is not None and verb['pos'][:1] == 'v' and governs_object((verb['text'], verb['pos'])) and verb['text'][:1] not in ('不', '没'):
        return False                                # 我吃了 | 他的饭, 你看见了 | 他在跑
    second = after[1]
    return (second['pos'][:1] in ('d', 'v', 'p') or second['text'] in ('这', '那', '自己')) and _predicate(after)


def _two_statements(quality, edge, first=0):
    """What stands from ``first`` to ``edge`` and what follows have a predicate of their own: 你别管我 | 我自己能走, 一共花了300块 | 还挺便宜的.

    A question word ends its question as well: 今天晚上吃什么 | 火锅还是烤肉.
    """
    before = [x for x in _preceding(quality, edge) if x['start'] >= first]
    after = _following(quality, edge)
    if not before or not after or not _predicate([x for x in before[::-1] if x['pos'][:1] != 'd']) and not any(
            x['pos'][:1] == 'v' or x['text'] in _VERBS_TOO for x in before):
        return False                                # 至少五枚 | 资金就获得一千
    if before[0]['text'] in ('什么', '谁', '哪个', '哪里', '多少') and any(x['text'] == '还是' for x in after):
        return True
    return _predicate(after) and after[0]['text'] not in _AFTER_ONLY


def _object_ahead(quality, edge):
    """没有进行过 | 个人财务的信誉证明, 买到了 | 那本一直想看的小说: nothing but the object of the verb follows."""
    words = _following(quality, edge)
    if not words or words[-1]['end'] != quality.total and evidence(quality, words[-1]['end']) < .5:
        return False
    if words[0]['text'] in _SUBJECTS-{'这', '那'} and (len(words) < 3 or not modifier_ahead(quality, edge)):
        return False
    return (words[0]['pos'][:1] in tuple('nmrabl') or words[0]['pos'][:1] == 't' and modifier_ahead(quality, edge)) and (
        words[-1]['end']-edge >= 2 and not _predicate(words))


def _held_noun(quality, edge):
    """把这个关车 | 开出来: 把 and its noun wait for the verb."""
    words, described = _preceding(quality, edge, 10), False
    for at, token in enumerate(words):
        if token['text'] in ('把', '将') and token['pos'][:1] == 'p':
            behind = next((i for i, x in enumerate(words) if _is_de(x)), at)
            return at > 0 and not any(x['pos'][:1] == 'v' and not _is_de(y) and y['text'] not in _DETERMINERS   # 那个开关: a noun
                                      for x, y in zip(words[:behind], words[1:]))
        described = described or _is_de(token)      # 把放在门口的 | 快递拿进来
        if at and not described and token['pos'][:1] not in tuple('nrmqabsfx') and not token['pos'].startswith(('eng', 'vn')):
            return False
    return False


def _reflexive_subject(ends, token):
    """我朋友自己 | 缝的, 又觉得自己 | 这个身份: 自己 opens what follows; in 保护好自己 it closes the line."""
    before = ends.get(token['start'])
    if before is not None and before['pos'][:1] == 'a':
        before = ends.get(before['start'])
    return before is None or before['text'] in _REPORTED | _COPULAS or before['pos'][:1] not in ('v', 'p')


def dependency(quality, edge):
    """What a cut at ``edge`` breaks: 0 nothing, 2–3 a phrase, 4 a particle, 6 a number.

    Closed-class words decide. A comma that was put inside 过 | 个人 does not
    excuse the cut; a measured pause or a source sentence end lowers it.
    """
    return _dependency(quality, edge)[0]


def parts_statements(quality, edge, start):
    """我觉得可能是第一把 | 赢的太顺利了啊: a cut that seems to break a phrase but parts two statements."""
    from .ai_boundary_policy import _token_maps
    governs = _token_maps(quality)[0].get(edge, {}).get('pos', '')[:1] == 'v'          # 喜欢 | 看这种东西
    return not governs and _dependency(quality, edge)[1] and _two_statements(quality, edge, start) or statement_seam(quality, edge)


def _dependency(quality, edge):
    """(damage, whether two complete statements excuse it)."""
    from .ai_boundary_policy import (_token_maps, boundary_structure_violations, commercial_phrase_split,
                                     dangling_edges, phrase_split, DANGLING_CONJUNCTIONS, DANGLING_PREPOSITIONS)
    if _raw_mark(quality, edge) in _STRONG or edge in getattr(quality, 'agreed_seams', ()):
        return 0., False
    if edge in getattr(quality, 'name_interiors', ()):
        return 4., False                            # 异常防御 | 部: one name everywhere else in the film
    # The other structural reasons rest on the tokenizer's nouns and verbs
    # (反应釜 | 能饮下…, 渠道 | 利用…): no evidence against the model's cut.
    ends, starts = _token_maps(quality)
    left, right = ends.get(edge), starts.get(edge)
    if edge in getattr(quality, 'explicit_word_interiors', ()) or edge in getattr(quality, 'hard_lexical_interiors', ()):
        return 4., False                            # 找到这 | 个地方
    if left is not None and right is not None and left['text'] in _ABOUT and right['pos'][:1] == 'm':
        return 6., False                            # 出库了近 | 600000
    broken = {reason for _, reason in boundary_structure_violations(quality, (edge,))}
    if broken & {'number_measure_split', 'object_pronoun_split'}:
        return 6., False
    if left is None or right is None:
        return 0., False
    lw, lp, rw, rp = left['text'], left['pos'], right['text'], right['pos']
    cost, excusable, firm = 0., False, False
    predicate = rp[:1] in ('v', 'a', 'd', 'p', 'i', 'l') and not _INTERJECTION.fullmatch(rw)
    apart = evidence(quality, edge) >= .6
    if apart and (lw in ('没有', '没', '不', '谁') or rw in _DIRECTIONS or rw in _EITHER_SIDE):
        return 0., False                            # 还没有 | 要不要一起去, 势不两立 | 过来 过来
    if lw in ('没有', '没') and rw in ('也', '就', '都', '却', '才', '还'):
        return 0., False                            # 我们没有 | 也会毒死
    before = ends.get(left['start'], {})
    if lp[:1] in ('m', 'q') and (rp[:1] == 'r' or before.get('text') in _PLURALS and rp[:1] not in ('n', 'q')
                                 or lw == '很多' and before.get('pos', '')[:1] == 'n'):
        return 0., False                            # 切成八块 | 每个人…, 你们两个 | 过来帮我, 喜欢他的人很多 | 讨厌…
    governed = before.get('pos', '')[:1] == 'p'
    restarted = (lp[:1] == 'r' and quality.index.content.startswith(lw, edge) and not governed
                 and not _object_position(ends, left))   # 全都归你 | 你当没见过我
    orphan = (len(lw) == 1 and not governed and lp[:1] not in ('y', 'e', 'o', 'u', 'n', 'v') and left['start'] > 0
              and evidence(quality, left['start']) >= .6 > evidence(quality, edge))
    follower = starts.get(right['end'], {})
    after = follower.get('text')
    counted = lp[:1] in ('m', 'q') and lw not in ('一样', '一下', '一起', '一些') and lw[-1:] not in _AMOUNTS
    comes = rw in _DIRECTIONS and lp[:1] in ('m', 'q', 'n', 'r')           # 你们两个 | 过来帮我: the verb itself
    # 该换衣服了 (3 s) 哎呀 (pause) 有点那个灰姑娘跟王子的感觉了: said by itself between two breaks, a line of its own.
    by_itself = apart and (left['start'] == 0 or left['start'] in quality.required)
    if edge not in quality.source_edges and not by_itself and _opening_interjection(quality, ends, starts, left):
        cost, firm = 2.5, True                      # 等您吧 啊 | 他觉得, 朋友们 哎呦 | 我越觉得她
    elif edge in quality.source_edges and _opening_interjection(quality, ends, starts, right):
        return 0., False                            # 等您吧 | 啊他觉得: the recognizer's own sentence end
    elif rp[:1] == 'p' and after == '的':           # 推理 | 向的 东西
        cost = 4.
    elif (rw in _PARTICLES and (rp[:1] in ('u', 'y') or rw in _EITHER_SIDE) and not (rw == '地' and lp[:1] in ('v', 'f'))   # 出来 | 地刺的
            or rw in _AFTER_ONLY and after != '的' and not comes):                                    # 用的 | 之前的那个
        cost = (2. if rw in _EITHER_SIDE else 4.) if edge not in quality.source_edges else 1.5
    elif lw in DANGLING_CONJUNCTIONS or lw == '所' and rp[:1] in ('v', 'd') and not apart or (lw in DANGLING_PREPOSITIONS or lw in _WAITING_PREPOSITIONS) and lp[:1] == 'p':
        cost = 2.5
    elif lw == '连' and rp[:1] == 'v' or lw[-1:] == '在' and lp[:1] == 'v' and rp[:1] in ('n', 's', 'f', 'r'):
        cost = 2.5                                  # 他连 | 杀了四个人, 放在 | 桌上
    elif rp[:1] in ('v', 'd', 'p') and not apart and _held_noun(quality, edge):
        cost = 2.5
    elif (lw in ('过', '了') and lp[:1] == 'u' and rw in _SUBJECTS and rp[:1] == 'r'
          and (after is None or follower.get('pos', '')[:1] in ('u', 'y') and after != '的')):
        cost = 3.                                   # 告诉过 | 你了吗
    elif lp[:1] in ('d', 'a') and governed and before['text'] in _GOVERNED and evidence(quality, edge) < .5:
        cost = 2.5                                  # 被异常 | 防御部丢进: whoever does it has not been named yet
    elif lw in _WANTING and rp[:1] == 'v' and rw not in _COPULAS | {'有', '没有'}:
        cost, excusable = 3., True
    elif lw in _PLURALS and _GROUP.fullmatch(rw) and rp[:1] in ('m', 'q', 'n') and evidence(quality, edge) < .5:
        cost = 2.                                   # 昨天晚上我们 | 几个朋友
    elif rw == '到' and lp[:1] == 'v' and not apart:         # 让我们去认识 | 到这个白银城
        cost = 3.
    elif lw == '着' and lp[:1] == 'u' and (rp[:1] in ('n', 'm') or rp == 'eng') and not apart:   # 火漆上印着 | VI
        cost = 2.5
    elif (lp[:1] == 'v' and rw in _SUBJECTS and lw not in _REPORTED and right['end'] in quality.source_edges
          and edge not in quality.source_edges):      # 你根本没在看 | 我 (the recognizer's sentence ends here)
        cost = 3.
    elif restarted or orphan:                       # 我越觉得她 | 她很可爱, 之后 你 | 这一起
        cost, excusable = 0. if restarted and edge in quality.source_edges else 2.5, bool(restarted)
    elif quality.index.content[edge-1] == quality.index.content[edge] and lp[:1] == rp[:1] == 'n' and evidence(quality, edge) < .5:
        cost = 3.                                   # 小芙 | 芙
    elif (lw in _SAYING and evidence(quality, edge) < .5 and lw not in quality.index.content[edge:edge+len(lw)+2]
          or lw == '还有' and rp[:1] in ('n', 'a', 'i', 'l')):
        cost = 2.                                   # 我觉得 | 肯定不需要; 他觉得 | 又觉得自己… is said again
    elif lw in ('像', '好像', '有点像', '有点', '算', '当') and rw in _DETERMINERS:
        cost = 2.                                   # 有点像 | 那种杀手组织
    elif (lw == '真的' and before.get('pos', '')[:1] in ('u', 'y')
          or lw == '能' and before.get('pos', '')[:1] in ('m', 'q')):
        cost = 0.                                   # 其实就该走的真的 | 萌小妹…, 先回个能 | 斩断…
    elif lw in _ADVERBS and (predicate or rw in ('只是', '就是')) or lw in _MODALS and predicate:
        cost = 2. if lw in _SENTENCE_ADVERBS else 3.
    elif (lp[:1] == 'r' and predicate and ends.get(left['start'], {}).get('text') in _GOVERNED):
        cost, excusable = 2.5, True                 # 比他 | 快, 不能给他 | 回上能; but 不想帮你 | 是我没有钱
        if ends[left['start']]['text'] in _NEEDS_VERB and ends[left['start']]['pos'][:1] == 'p':
            excusable, firm = False, True           # 想跟我们 | 叠呀: 跟我们 says nothing before its verb
    elif lw == '自己' and (predicate or rw in _DETERMINERS or rw in ('这', '那')) and _reflexive_subject(ends, left):
        cost = 2.                                   # 又觉得自己 | 这个身份不符了
    elif rw == '自己' and lp[:1] == 'r' and evidence(quality, edge) < .5:
        cost = 2.                                   # 就是你 | 自己在捣鬼
        excusable = ends.get(left['start'], {}).get('text') not in _COPULAS
    elif (lw == '的' and lp[:1] == 'u' and (rp[:1] in ('n', 'm') or rw in _DETERMINERS or rp[:1] in ('l', 'i', 'b')
            and (after is None or after in _PARTICLES or right['end'] == quality.total or modifier_ahead(quality, edge))
            or _determiner(starts, right) or _described_noun(quality, right) or _compound(_following(quality, edge)))
          and rw not in ('一起', '一样', '一下', '一直') and not _assertion(quality, edge)):
        cost, firm = 2.5, True                      # 右侧的 | 3 号窗口, 这个案件的 | 更深一层, 这件事的 | 更多内幕
        excusable = rp[:1] != 'n' and not _determiner(starts, right) and before.get('pos', '')[:1] not in ('n', 'r', 'f', 's')
    elif lw == '的' and lp[:1] == 'u' and rp[:1] == 'v' and re.search('(?:对|对于).{1,6}的$', quality.index.content[max(0, edge-8):edge]):
        cost = 2.5                                  # 对阿布的 | 了解
    elif (lw in _DETERMINERS and (rp[:1] in ('n', 'a', 'b') or rp == 'vn' or modifier_ahead(quality, edge))
          or before.get('text') in _THIS and _determiner(starts, before) and modifier_ahead(quality, edge)
          or lw in ('这', '那') and (rp[:1] in ('m', 'q') or _determiner(starts, left))):
        cost, excusable, firm = 2.5, lw == '什么', True          # 真的把这 | 五块钱花掉, 这种 | 推理向的东西
    elif (counted and (rp[:1] in ('n', 'q') or rp[:1] in ('v', 'a', 'b') and modifier_ahead(quality, edge))
          and not (re.fullmatch(r'\d{4,}', lw) and len(rw) > 1)):     # 1860000 | 总成绩在女团里…
        # 一个 | 机械系的技能 leaves the measure further from its noun.
        cost = 3. if modifier_ahead(quality, edge) else 2.5
        # What was counted follows (三只 | 兔子准备…), unless somebody is addressed: 我要三个 | 老板给我装起来.
        # 去过两次 | 服务态度…: how often it happened counts no noun.
        excusable = lw[-1:] == '个' and lw[:1] != '一' and rw in _ADDRESSED or lw[-1:] in '次遍趟回'
    elif lw == '个' and before.get('pos', '')[:1] == 'v' and rp[:1] in ('v', 'a') and len(rw) == 1:
        cost = 2.5                                  # 打个 | 赌吧, 洗个 | 澡
    elif lp[:1] == 'v' and rp[:1] == 'm' and lw[-1:] in '剩有' and follower.get('pos', '')[:1] in ('n', 'q'):
        cost = 1.5                                  # 就剩 | 3个人, 只剩 | 2点魔力值
    elif rp[:1] == 'd' and rw in _ADVERBS and evidence(quality, edge) < .5 and _short_subject(quality, edge):
        cost = 2.5                                  # 既然这么合适 这书 | 就送给你们了
    elif lw in _SUBJECTS and predicate and not _object_position(ends, left):
        # 我和他们 | 真的能… reads as a line, 所以我们 | 就没有出门 does not.
        cost = .8 if lw in _PLURALS and before.get('text') not in _CLAUSE_OPENERS | {'是因为'} else 2.5
    elif len(lw) == 1 and lw in _SUBJECTS and rw[:1] in ('这', '那') and not _object_position(ends, left):
        cost = 2.                                   # 你 | 这一起
    elif lw in _COPULAS and rp[:1] not in ('y', 'c', 'e'):
        firm = rp[:1] in ('n', 'm')                 # 阿布现在是 | 80 级
        cost = 2.5 if rp[:1] == 'n' else 2.
    elif (rw in _PLACES and lp[:1] == 'n' and _predicate(_following(quality, right['end']))
          and (not apart or before.get('text') in _COPULAS and evidence(quality, edge) < .8)):
        cost, firm = 3., True                       # 就是银行 | 这边要监守自盗
    elif (rp == 'q' and len(rw) == 1 and lp[:1] in ('v', 'n') and follower.get('pos', '')[:1] in ('v', 'p', 'd')
          and evidence(quality, edge) < .5):
        cost = 2.5                                  # 被异常防御 | 部丢进: a measure word without a number
    elif commercial_phrase_split(quality, edge) or phrase_split(quality, edge):
        cost = 2.5
    elif evidence(quality, edge) < .5 and _noun_split(quality, edge, left, right):
        cost = 2.
    elif evidence(quality, edge) < .5 and ('verb_object_split' in broken or dangling_edges(quality, (edge,))
                                           or lw in ('了', '过', '着') and lp[:1] == 'u' and _object_ahead(quality, edge)):
        cost, excusable = 1.5, True
    pause = _pause(quality, edge)
    if lp[:1] in ('p', 'c') and pause < .75 and left['start'] in (0, *getattr(quality, 'source_edges', ())):
        return cost*.6, False                       # 根据 (0.56 s) 预告信的信息
    return cost*(.4 if pause >= .5 else .6 if pause >= .3 else (.8 if firm else .6) if edge in quality.source_edges else 1.), excusable


def _short_subject(quality, edge):
    """这书 | 就送给你们了: two or three characters that name something, begun after a break, cut from what is said of them.

    A long subject is a line of its own (办公桌上的文件 | 都快堆到地上去了).
    """
    words = _preceding(quality, edge)
    start = words[-1]['start'] if words else edge
    return (bool(words) and 2 <= edge-start <= 3 and (start == 0 or evidence(quality, start) >= .5)
            and words[0]['pos'][:1] == 'n' and all(x['pos'][:1] in ('n', 'r', 'm', 'q') for x in words)
            and _predicate(_following(quality, edge)))


def _opening_interjection(quality, ends, starts, token):
    """``token`` is an exclamation that opens what follows it and closes nothing.

    哎呦, 哎呀 behind words that say something (朋友们 哎呦 | 我越觉得她, 好像就是 哎呀 | 帮我办个事啊),
    or one syllable at the start of a recognizer row when the row before already
    ended with a final particle (等您吧 | 啊 他觉得, 真实啊 | 哦 他必须…): a sentence has one.
    """
    after = starts.get(token['end'])
    if after is None or after['pos'] in ('y', 'e', 'o', 'zg') or after['pos'][:1] == 'u' or _INTERJECTION.fullmatch(after['text']):
        return False
    word, before, at = token['text'], ends.get(token['start']), token['start']
    if token['pos'] == 'e' and len(word) == 1:
        first = ends.get(at)                        # 哎 + 呦 come out as two words
        if first is not None and first['pos'] == 'e' and len(first['text']) == 1 and at not in quality.source_edges:
            word, before, at = first['text']+word, ends.get(first['start']), first['start']
    if token['pos'] != 'e' and not (len(word) == 1 and _INTERJECTION.fullmatch(word)) or before is None:
        return False
    if len(word) >= 2:
        return (before['pos'] not in ('e', 'o') and not _INTERJECTION.fullmatch(before['text'])
                and before['text'] not in _REPORTED)        # 跟外面人说 哎呀 | 我们这钱都被偷走了: what was said
    return at in quality.source_edges and before['text'] in _FINAL and before['text'] != word


def _noun_split(quality, edge, left, right):
    """这是昨天我妈 | 作为礼物送给我的围巾, 那个写出过知名贵族 | 新闻的记者: the noun belongs to the description behind it."""
    before = _preceding(quality, edge)[1:]
    if left['pos'][:1] not in ('n', 't') and not left['pos'].endswith('g') or not before or _is_de(before[0]):
        return False
    if before[0]['text'] == '作为' and right['pos'][:1] == 'v':
        return modifier_ahead(quality, edge) and not _predicate(_following(quality, edge))      # 作为证物 | 收起来的预告信
    if left['pos'][:1] == 't' and before[0]['text'] in ('了', '过') and right['pos'][:1] in ('d', 'v'):
        return modifier_ahead(quality, edge) and not _predicate(_following(quality, edge))      # 看完了昨天 | 刚买的新电影
    if right['pos'][:1] == 'p' or right['text'] == '作为':
        return (modifier_ahead(quality, edge) and any(x['pos'][:1] in ('v', 'm', 'q') or x['text'] in _COPULAS for x in before)
                and not _predicate(_following(quality, edge)))      # 我们公司 | 针对这种情况的方案很好: a subject
    # 那个 + verb is a description that stays open until its 的 and its noun.
    opened = any(x['text'] in ('那个', '这个', '那位', '这位') and y['pos'][:1] == 'v' for y, x in zip(before, before[1:]))
    return (opened and right['pos'][:1] == 'n' and modifier_ahead(quality, edge)
            and not any(_is_de(x) for x in before))


def _described_noun(quality, token):
    """更多 内幕(呢), 最好 的…: one describing word and a noun, then the sentence is over."""
    from .ai_boundary_policy import _token_maps
    starts = _token_maps(quality)[1]
    noun = starts.get(token['end'])
    if token['pos'][:1] not in ('d', 'a', 'b') or len(token['text']) < 2 or noun is None or noun['pos'][:1] != 'n':
        return False
    after = starts.get(noun['end'])
    return after is None or after['pos'][:1] in ('y', 'e') or after['text'] in _PARTICLES or evidence(quality, noun['end']) >= .5


def _assertion(quality, edge):
    """迟早要出事故的 | 协会必须…, 雇佣兵之类的 | 父亲…: 的 closes the statement."""
    from .ai_boundary_policy import _token_maps
    ends, starts = _token_maps(quality)
    if ends.get(ends[edge]['start'], {}).get('pos', '')[:1] in ('f', 's'):
        return False                                # 要先到右侧的 | 3 号窗口: a place describes what follows
    words = _following(quality, edge)
    if words and _determiner(starts, words[0]) and not _predicate(words[1:]):
        return False                                # 就是当年被误会的 | 那个孩子
    start = max((x for x in quality.source_edges if x < edge), default=0)
    clause = quality.index.content[max(start, edge-14):edge]
    return bool(re.search(r'(?:是|会|要|挺|够|能|可以|应该|肯定|一定).{1,10}的$|(?:之类|什么|似)的$', clause))


def _object_position(ends, token):
    """保护我 | 先走, 是我 | 说的: the pronoun closes the line before."""
    from .sentence_heads import REPORTING, governs_object
    before = ends.get(token['start'])
    if before is not None and before['text'] in ('过', '了', '着') and before['pos'][:1] == 'u':
        before = ends.get(before['start'])
        if before is not None and before['text'][:1] in ('没', '不'):
            return False                            # 这事没了 | 您这也太…, 真不行了 | 您…
    # 没在看我 | 在外面就别吵了: looking at someone, not reporting what they do.
    if before is not None and before['text'] in _VERBS_TOO:
        return True
    return (before is not None and before['text'] not in REPORTING - {'看', '想', '相信'} and before['pos'][:1] != 'c'
            and governs_object((before['text'], before['pos'])))


def stray_piece(quality, left, right):
    if right-left > 2 or (left, right) in quality.source_ranges or quality.independent_short(left, right):
        return False
    if left in quality.required and right in quality.required:
        return False
    if quality.index.content[right-1] in '吗吧呢啊呀哦嘛啦哎':        # 是吗 | 不是我
        return False
    # 啊 他觉得 | 是吗 | 朋友们: said with a clear break on both sides.
    return min(evidence(quality, left) if left else 1.,
               evidence(quality, right) if right < quality.total else 1.) < .6


def breaths(quality, cuts):
    """Fixed cuts of ``cuts`` that are only a breath: the same voice goes on within ``BREATH`` seconds.

    A change of speaker, a reply, a protected or promised cut, a doubtful last word and a
    longer silence are not among them. Whether a breath stands inside a phrase is for the
    caller to weigh; until 2026-12-24 every pause of 0.75 s was a cut nobody could cross
    (他是不是想跟我们 | 叠呀). Where the tokenizer misreads the words the cut still stands:
    她的一个先手的 | 盾会…, 我们得看一下这个 | 回合 (回合 as a verb).
    """
    gaps, turns = getattr(quality, 'row_gaps', {}), getattr(quality, 'turn_cuts', ())
    return {edge for edge in set(cuts) & quality.required
            if edge in gaps and edge not in turns and gaps[edge] <= BREATH
            and quality.boundary_reasons.get(edge) in ('source_silence', 'source_gap_or_independent_turn')}


def breaths_read_across(quality, cues, ends):
    """Offsets inside the finished ``cues`` (ending at ``ends``) where their batch read a line across a breath.

    Only where ``quality``, built anew over everything, still measures no more than a breath.
    """
    found = set()
    for cue, start in zip(cues, [0, *ends]):
        inside = (getattr(cue, 'grouping_boundary_receipt', None) or {}).get('breaths_inside', ())
        found.update(start+x for x in inside)
    return breaths(quality, found)


def _restart(quality, cuts, edge):
    """上出这个 | 上出我们的这个电环吧: the speaker stopped and began again; the pause is the cut."""
    from .ai_boundary_policy import _token_maps
    start = max((x for x in cuts if x < edge), default=0)
    first = _token_maps(quality)[1].get(start)
    return first is not None and len(first['text']) > 1 and quality.index.content.startswith(first['text'], edge)


class _Costs:
    def __init__(self, quality, current, soft=()):
        self.quality, self.current, self.soft = quality, current, frozenset(soft)
        self.cut_cache, self.line_cache, self.evidence, self.breaks, self.strays = {}, {}, {}, {}, {}
        self.overlong = _overlong(quality, sorted(current | {quality.total}))

    def strength(self, edge):
        if edge not in self.evidence:
            self.evidence[edge] = 1. if edge in self.soft else max(
                evidence(self.quality, edge), .5 if statement_seam(self.quality, edge) else 0.)
        return self.evidence[edge]

    def damage(self, edge):
        if edge not in self.breaks:
            damage, excusable = _dependency(self.quality, edge)
            if edge in self.current and damage >= DEFECT and (
                    excusable and _two_statements(self.quality, edge, self._line_start(edge)) or self._ordinal(edge)):
                damage = 0.                         # the model read two statements and wrote two lines
            self.breaks[edge] = damage
        return self.breaks[edge]

    def _line_start(self, edge):
        return max((x for x in self.current if x < edge), default=0)

    def _ordinal(self, edge):
        """第二封 | 警方作为证物…, 第二条 | 不要相信…: a line that only counts."""
        return bool(_ORDINAL.fullmatch(self.quality.index.content[self._line_start(edge):edge]))

    def cut(self, edge):
        if edge in self.quality.required:
            return 0.
        damage = self.damage(edge)
        if edge in self.current and damage < DEFECT:
            return .3*(1.-self.strength(edge))
        if edge not in self.cut_cache:
            strength = self.strength(edge)
            if damage >= DEFECT and strength == .75:
                strength = 0.                       # the end of a recognizer row inside a phrase ends nothing
            self.cut_cache[edge] = 1.8*(1.-strength) + damage
        return self.cut_cache[edge] + (0. if edge in self.current else OWN_CUT)

    def line(self, left, right):
        key = left, right
        if key not in self.line_cache:
            self.line_cache[key] = self._line(left, right)
        return self.line_cache[key]

    def _line(self, left, right):
        from .ai_boundary_policy import is_flash_fragment, length_cost
        quality = self.quality
        units, limit = length_cost(quality, left, right), quality.max_chars
        intact = quality.intact_overhang(left, right)
        too_slow = bool(quality.units) and quality.duration(left, right) > quality.max_seconds
        if units > limit and not intact or too_slow:
            # Only a line that is already there may stay over the limit, or what is left of it.
            if not any(a <= left and right <= b for a, b in self.overlong) and not (
                    right in self.current | {quality.total} and left in self.current | {0}
                    and not any(left < x < right for x in self.current)):
                return math.inf
            return 4.+.5*max(0., units-limit)
        cost = .6
        if stray_piece(quality, left, right):
            cost += 2. if right-left <= 2 else .8
        elif self._connective(left, right):         # 是因为 on a line of its own
            cost += 2.
        if units > limit-2 and not intact:
            cost += .2*(units-(limit-2))
        if units > COMFORT and not intact:
            cost += .02*(units-COMFORT)**2
        if is_flash_fragment(quality, left, right):
            cost += 3.
        for edge in range(left+1, right):
            if edge in getattr(quality, 'sentence_heads', {}):
                continue
            strength, damage = self.strength(edge), self.damage(edge)
            if edge in self.soft:
                cost += .36+BREATH_COST*quality.row_gaps[edge]      # the line stays up while nobody speaks
            elif edge in self.current and damage < DEFECT and not self.stray(edge):
                cost += DROPPED_CUT*(1.+strength)
            elif (edge in quality.source_edges or edge in quality.pause_edges) and self.opens(edge):
                cost += 2.5                         # 朋友们 | 哎呦我越觉得她, 面料太轻柔了 | 哎呀真不敢用力: a sentence begins inside the line
            elif strength >= .75:
                weight = 1.2 if strength >= .9 else .8
                cost += weight*(.3 if min(edge-left, right-edge) <= 2 or damage >= 1. else 1.)
        return cost

    def opens(self, edge):
        from .ai_boundary_policy import _token_maps
        ends, starts = _token_maps(self.quality)
        token = starts.get(edge)
        if token is not None and token['pos'] == 'e' and len(token['text']) == 1:
            token = starts.get(token['end'], token)         # 哎 + 呦
        return token is not None and _opening_interjection(self.quality, ends, starts, token)

    def _connective(self, left, right):
        from .ai_boundary_policy import _token_maps
        token = _token_maps(self.quality)[1].get(left)
        return token is not None and token['end'] == right and token['pos'][:1] in ('c', 'p') and right < self.quality.total

    def stray(self, edge):
        """An edge of a 1–2 character piece that says nothing on its own."""
        if edge not in self.strays:
            cuts = sorted(self.current | {0, self.quality.total})
            at = cuts.index(edge)
            self.strays[edge] = any(stray_piece(self.quality, a, b)
                                    for a, b in zip(cuts[max(0, at-1):at+1], cuts[at:at+2]))
        return self.strays[edge]

    def path(self, left, cuts):
        total, previous = 0., left
        for index, edge in enumerate(cuts):
            total += self.line(previous, edge)
            if index+1 < len(cuts):
                total += self.cut(edge)
            previous = edge
        return total


def _best_path(costs, left, right, candidates):
    points = [left, *sorted(x for x in candidates if left < x < right), right]
    best = {left: (0., ())}
    reach = 3*max(1, int(costs.quality.max_chars))
    for index, point in enumerate(points[1:], 1):
        options = []
        for previous in points[:index]:
            if previous not in best or point-previous > reach and previous != left:
                continue
            line = costs.line(previous, point)
            if line == math.inf:
                continue
            cost, path = best[previous]
            options.append((cost+line+(costs.cut(point) if point != right else 0.), (*path, point)))
        if options:
            best[point] = min(options, key=lambda row: (row[0], len(row[1])))
    return list(best[right][1]) if right in best else None


def refine_boundaries(quality, boundaries, *, record=None, batch_index=None):
    """``boundaries`` with every defective neighbourhood repaired; sorted content offsets."""
    current = set(boundaries)
    if quality.total < 2 or not getattr(quality, 'tagged_tokens', ()):
        return sorted(current)
    # A cut behind a sentence's first word was never a choice.
    heads = {edge for edge, role in getattr(quality, 'sentence_heads', {}).items() if role != 'alone'}
    current -= heads
    # A line the model left over the limit stays its own and is marked for a person
    # (2026-12-07: never a local split in place of the AI's answer).
    overlong = _overlong(quality, sorted(current | {quality.total}))
    first = _Costs(quality, current)
    for edge in sorted(current-quality.required):
        # 不行了您 | 这也太贵了: the model's cut, one word beside the place where the next statement begins.
        if first.damage(edge) >= DEFECT:
            words = _preceding(quality, edge)[:1]+_following(quality, edge)[:1]
            seam = next((x for word in words for x in (word['start'], word['end'])
                         if x != edge and x not in current and statement_seam(quality, x) and first.damage(x) < DEFECT), None)
            if seam is not None:
                current = current-{edge} | {seam}
    parted = joined_sentences(quality, sorted(current | {quality.total}), skip=overlong)-heads
    current |= parted
    # A breath inside a phrase is weighed like any other cut; every other fixed cut stays fixed.
    # 不是我 | 是我一个朋友 looks like subject | predicate to the tokenizer: a guess does not cross a silence.
    soft = {x for x in breaths(quality, current) if first.damage(x) >= BREATH_DEFECT and not _restart(quality, current, x)}
    quality.required -= soft
    result = sorted(current)
    try:
        result = _refined(quality, current, soft, heads, overlong, parted, record, batch_index)
    finally:
        quality.required |= soft & set(result)
    # 就这么定了 | 我去接待别的客人了 回头见 侦探: a line the repair has just made may hold two sentences as well.
    made = [(a, b) for a, b in zip([0, *result], [*result, quality.total]) if a not in current | {0} or b not in current | {quality.total}
            or any(a < x < b for x in current)]
    again = {x for x in joined_sentences(quality, sorted(set(result) | {quality.total}), skip=overlong)-heads
             if any(a < x < b for a, b in made)}
    if again:
        result = sorted(set(result) | again)
        if record:
            record('grouping_sentences_parted', batch_index=batch_index, policy=VERSION, boundaries=sorted(again))
    crossed = sorted(soft-set(result))
    for edge in crossed:
        quality.boundary_reasons[edge] = 'breath_inside_phrase'
    if crossed and record:
        record('grouping_breaths_crossed', batch_index=batch_index, policy=VERSION, boundaries=crossed)
    return result


def _refined(quality, current, soft, heads, overlong, parted, record, batch_index):
    from .ai_boundary_policy import HARD_KINDS, break_candidates, inspect
    fixed = {0, quality.total} | {x for x in quality.required if 0 < x < quality.total}
    first = _Costs(quality, current, soft)
    # A word stranded beside such a line may still join it or leave it; nothing else in it moves.
    fixed.update(edge for line in overlong for edge in line if edge in (0, quality.total) or first.damage(edge) < DEFECT)
    defects = [x for x in sorted(current-fixed) if first.damage(x) >= DEFECT or first.stray(x)]
    if parted and record:
        record('grouping_sentences_parted', batch_index=batch_index, policy=VERSION, boundaries=sorted(parted))
    if not defects:
        return sorted(current)
    # New cuts must sit between two words and must not be defects themselves.
    # The cut between a verb and its long object is the least of the defects: 学到 | 一个机械系的魔攻技能.
    candidates = {x for x in (set(break_candidates(quality)) | (set(quality.source_edges)-quality.forbidden)) - heads
                  if (first.damage(x) < DEFECT or first.damage(x) <= 1.5 and modifier_ahead(quality, x))
                  and (first.strength(x) >= .5 or _between_words(quality, x))
                  and not any(a+3 < x < b-3 for a, b in overlong)} | current
    result, changes = set(current), []
    named = {x['start'] for x in inspect(quality, sorted(current)) if x['kind'] in HARD_KINDS}

    def hard(cuts, left, right):
        # 真的 | 能 weighs as much as an error the gate knows by name.
        return (sum(1 for x in inspect(quality, sorted(cuts)) if x['kind'] in HARD_KINDS and left <= x['start'] < right)
                + sum(1 for x in cuts if left < x < right and x not in named and first.damage(x) >= 3.))

    for left, right in _neighbourhoods(sorted(current | {0}), defects, fixed):
        costs = _Costs(quality, result, soft)
        now = sorted(x for x in result if left < x < right)+[right]
        best = _best_path(costs, left, right, candidates)
        if best is None or best == now:
            continue
        shared = [left, *sorted(set(best) & set(now))]
        for start, end in zip(shared, shared[1:]):
            old = [x for x in now if start < x <= end]
            new = [x for x in best if start < x <= end]
            gain = costs.path(start, old)-costs.path(start, new)
            if old == new or gain < MIN_GAIN:
                continue
            proposed = (result-set(old[:-1])) | set(new[:-1])
            if hard(proposed, start, end) > hard(result, start, end):
                continue
            changes.append(dict(start=start, end=end, before=quality_pieces(quality, start, old),
                                after=quality_pieces(quality, start, new), gain=round(gain, 2)))
            result = proposed
    if changes and record:
        record('grouping_evidence_path', batch_index=batch_index, policy=VERSION, changes=changes)
    return sorted(result)


def _overlong(quality, cuts):
    from .ai_boundary_policy import length_cost
    return {(left, right) for left, right in zip([0, *cuts], cuts)
            if length_cost(quality, left, right) > quality.max_chars and not quality.intact_overhang(left, right)}


def _continuing_clause(quality, left, edge, right, before, after):
    """A recognition seam alone is not a second utterance inside a fluent line."""
    gap = getattr(quality, 'row_gaps', {}).get(edge)
    if (gap is None or gap > .12 or edge in getattr(quality, 'turn_cuts', ())
            or edge in quality.required or quality.pauses.get(edge, 0.) >= .3):
        return False
    text = quality.index.content
    first, rest = text[left:edge], text[edge:right]
    # Repeated short lead-in followed immediately by another copy and its continuation.
    echo = re.fullmatch(r'(.{1,4})\1+', first)
    if echo and rest.startswith(echo[1]) and len(rest) > len(echo[1]):
        return True
    # A time expression at the end of the subject, followed by an adverb
    # and a predicate. A completed clause on the left still stands alone.
    if before['pos'].startswith('t') and after['pos'].startswith('d'):
        words = [w for w in _preceding(quality, edge) if w['start'] >= left]
        return bool(words and not _predicate(words[1:]) and _predicate(_following(quality, edge)))
    return False


def joined_sentences(quality, cuts, *, skip=()):
    """Recognizer sentence ends inside a line that reads as two (也为了保护你 | 会遇到危险).

    Only two parts that can stand alone and make a line of ten or more; nothing
    that ``dependency`` or an unfinished verb ties together (拿到了力增盾的 | 奇丽花).
    A pause the pause marker put behind a finished clause counts the same in a
    line of twelve or more with four characters on either side.
    """
    from .ai_boundary_policy import _token_maps
    ends, starts = _token_maps(quality)
    found, content = set(), quality.index.content
    spaces = set(getattr(quality, 'pause_edges', ()))-set(quality.source_edges)
    for left, right in zip([0, *cuts], cuts):
        if right-left < 10 or (left, right) in skip:
            continue
        for edge in sorted(set(quality.source_edges) | spaces):
            before, after = ends.get(edge), starts.get(edge)
            if before is None or after is None:
                continue
            if edge in spaces and not (right-left >= 12 and left+4 <= edge <= right-4 and content[edge-1] in _FINAL | {'了'}
                                       and _predicate(_following(quality, edge))):
                continue                            # 我去接待别的客人了 | 回头见 侦探: a pause after a finished clause
            closed = before['pos'][:1] in ('y', 'e') or content[edge-1] in '啊吧吗呢哦嘛呀'
            moved = (_COUNTED_ACTION.fullmatch(before['text']) and ends.get(before['start'], {}).get('text') == '了'
                     and after['pos'][:1] in ('n', 'r', 'v'))                    # 往前坐了一点 | 侦探阁下
            if (not left+(3 if closed and right-edge >= 6 else 4) <= edge < right or edge in quality.forbidden
                    or dependency(quality, edge) and not moved):
                continue
            if right-edge < (2 if closed or moved else 4) or content.startswith(before['text'], edge) and len(before['text']) == 1:
                continue
            following = starts.get(after['end'], {}).get('text')
            thing = after['pos'][:1] in ('m', 'q') or after['text'] in _DETERMINERS or following == '的'
            if (before['pos'][:1] == 'v' and thing or before['text'] in ('去', '来', '和', '跟', '还是')
                    or before['text'] in _DETERMINERS or before['pos'][:1] in ('m', 'q') and not moved):
                continue                            # 直接上出来 | 我们的钢云车, 决定开炮去 | 点杀你的
            if not _continuing_clause(quality, left, edge, right, before, after):
                found.add(edge)
    return found


def _between_words(quality, edge):
    """False beside a lone content character: 切那个食 | 尘短绒, 铠甲 | 虫, 阿 | 布 are names it does not know."""
    from .ai_boundary_policy import _token_maps
    ends, starts = _token_maps(quality)
    left, right = ends.get(edge), starts.get(edge)
    if (left is None or right is None or left['pos'][:1] == right['pos'][:1] == 'n'
            or edge in getattr(quality, 'name_interiors', ())):
        return False
    return not (len(left['text']) == 1 and left['pos'][:1] not in ('u', 'y', 'r', 'm', 'q', 'c', 'f', 'e')
                or len(right['text']) == 1 and right['pos'][:1] not in ('u', 'y', 'r', 'm', 'c', 'd', 'p', 'v', 'e'))


def _neighbourhoods(cuts, defects, fixed):
    """The two lines at each defect plus one line on either side, inside the fixed cuts."""
    windows = []
    for edge in defects:
        at = cuts.index(edge)
        low = high = at
        for _ in range(2):
            if cuts[low] not in fixed or low == at:
                low -= 1
            if cuts[high] not in fixed or high == at:
                high += 1
        left, right = cuts[low], cuts[high]
        if windows and left < windows[-1][1]:
            windows[-1] = (windows[-1][0], max(right, windows[-1][1]))
        else:
            windows.append((left, right))
    return windows


def quality_pieces(quality, start, cuts):
    return [quality.index.slice(a, b) for a, b in zip([start, *cuts[:-1]], cuts)]


__all__ = ['MIN_GAIN', 'VERSION', 'dependency', 'evidence', 'joined_sentences', 'refine_boundaries']
