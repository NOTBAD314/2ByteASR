"""AI boundary acceptance: hard validation and strictly owned repair windows.

Two layers (2026-11-18):

* Hard constraints decide acceptance or retention of the original source: protected
  boundaries, explicit terms/numbers, and the character limit.
* Advisory risks only send a window back to the AI for a bounded second look:
  a cut inside a dictionary word, a named entity or a grammatical dependency
  (的|名词, 也|可以, 两个|快捷键, 说话|人, 记得|在…), and a short tail that
  depends on the previous cue. When the AI keeps its answer, or no request is
  available, the AI boundary stays. Local POS guesses never overrule it.
"""
import math
import re

from .grouping_contract import validate_boundary_offsets
from .grouping_syntax import PRONOUN_GOVERNORS

HARD_KINDS = frozenset({'protected_boundary_missing', 'semantic_boundary', 'length',
                        'incomplete_expression', 'excessive_fragmentation'})
ADVISORY_KINDS = frozenset({'word_or_dependency_split', 'dependent_tail', 'dependent_opener', 'fragmented',
                            'dangling_edge', 'short_display_fragment'})

# 2026-11-22 (real DeepSeek run on the 崩铁 report: no line over 14, but
# 无敌的｜飞飞狐, 让我们在这场｜本该, 上演一出｜漂亮的, 被他吞下｜后,
# 如你们所见他｜对这片银河, 这些都不重要因为｜在受罪…). A line that stops on
# the word whose head or object is on the next line. Advisory: the window goes
# back to the AI and its best answer prefers fewer of these; nothing moves locally.
DANGLING_CONJUNCTIONS = frozenset({
    '因为', '所以', '但是', '但', '而且', '而', '如果', '虽然', '并且', '或者', '不过', '可是', '然后',
    '只要', '只有', '除非', '即使', '尽管', '无论', '不管', '既然', '和', '跟', '与', '及', '以及'})
DANGLING_PREPOSITIONS = frozenset({'把', '被', '让', '给', '对', '向', '往', '从', '比', '用', '将', '由',
                                   '对于', '关于', '朝', '替'})
LOCALIZER_OPENERS = frozenset('后前里中内外上下')
_MEASURE_TAILS = frozenset('个条位张块枚轮只次本部件项份台名届种套款把支首段句集期页步回场出些')
_NEW_CLAUSE_POS = ('r', 'c', 'p', 'd', 't', 'y', 'e', 'o', 'u', 'w', 'x', 'm')
_SUBJECT_PRONOUNS = frozenset({'我', '你', '他', '她', '它'})
# What follows a subject left at the end of a line (你｜会这么容易, 他｜对这片银河);
# an ordinary verb after it is usually a new clause (这杯敬你｜说说).
_SUBJECT_FOLLOWERS = frozenset({'会', '能', '要', '就', '都', '也', '还', '才', '对', '把', '被', '可以',
                                '已经', '一直', '却', '并', '竟然', '必须', '应该', '得'})
_ADVERBIAL_MEASURES = frozenset({'一些', '一点', '一下', '一样', '有些', '一点儿', '一会', '一会儿'})
# Verbs that close a clause before a new subject (我觉得｜阿布…, 你看｜弹幕).
_CLAUSE_FINAL_VERBS = frozenset({'说', '觉得', '知道', '看', '想', '感觉', '发现', '听', '以为', '认为', '好像',
                                 '比如说', '提到', '谈到', '说到', '讲到', '是不是', '对不对', '有没有', '行', '好', '来', '走', '去', '吧'})
_HEDGE_ADVERBS = frozenset({'可能', '也许', '大概', '估计', '其实', '一定', '肯定', '真的', '已经', '还是', '就是'})
_LOCALIZER_WORDS = frozenset({'之后', '之前', '以后', '以前', '之间', '之内', '以内', '以上', '以下'})
_DIRECTIONAL_OPENERS = frozenset({'出来', '起来', '进去', '出去', '上来', '下来', '下去', '上去', '进来',
                                  '回来', '回去', '过来', '过去'})


_QUESTION_TAIL = re.compile(r"^(?:对不对|是不是|行不行|好不好|对吧|是吧)")
_TRAILING_QUESTION = re.compile(r"(?:对不对|行不行|好不好|对吧|是吧)$")
_COUNT_TOPIC = re.compile(r"([零〇一二两三四五六七八九十百千万\d]+(?:抽|发|次|轮|局|把|场|回))$")
_NEW_PREDICATE = re.compile(r"^(?:还(?:有|要|得|差|剩|能|可以)|不过|但是|只要|接着|结果|我[们还又要]|你[们还又要])")
_CONDITIONAL_RESTART = re.compile(r"^(?:只要|只有|除非|要是|如果|即使|哪怕)")


def commercial_phrase_split(quality, edge):
    """Evidence for productive spoken phrases that can be absent from a dictionary."""
    content = quality.index.content
    left, right = content[max(0, edge-10):edge], content[edge:edge+12]
    if getattr(quality, "mai_pause_aware", False):
        from .grouping_quality import mai_seam_damage
        raw_edge = quality.index.raw_edges[edge]
        damage = mai_seam_damage(content[max(0, edge-24):edge], right,
                                 quality.index.text[max(0, raw_edge-24):raw_edge])
        if damage:
            return damage
    if left and re.match(r"感(?:十足|拉满|爆棚|很|挺|太|更|强|弱|不足)", right):
        return "productive_nominal_suffix_split"
    if left.endswith("感") and right.startswith(("十足", "拉满", "爆棚", "不足")):
        return "nominal_description_predicate_split"
    if left.endswith(("不", "未")) and right.startswith(("可能", "应该", "一定", "敢", "能", "会", "想", "必")):
        return "negation_without_predicate"
    pos = _token_maps(quality)[1].get(edge, {}).get("pos", "")
    if (left.endswith(("的这个", "的那个", "的这些", "的那些"))
            and pos.startswith(("n", "vn"))):
        return "demonstrative_without_head"
    if (left.endswith("的") and re.match(r"一[个项件种段层类份部]", right)
            and edge not in getattr(quality, "recovery_seams", ())):
        return "attributive_without_head"
    if re.search(r"(?:很多|太多|更多|不少|许多|好些|若干)$", left):
        if pos.startswith(("n", "vn", "an")) or re.match(r".{1,4}的[^的]", right):
            return "quantity_modifier_without_head"
    return None


def _commercial_window_issues(quality, edges):
    content = quality.index.content
    for left, edge, right in zip(edges, edges[1:], edges[2:]):
        if edge in quality.required:
            continue
        before, after = content[left:edge], content[edge:right]
        tag = _QUESTION_TAIL.match(after)
        if tag and len(after) > tag.end() and not after[tag.end():].startswith(("呀", "啊", "呢", "吗")):
            # The tag completes the prior utterance and an independent source
            # phrase begins just after it.
            tag_end = edge + tag.end()
            if len(before) >= 4 and tag_end in quality.source_edges:
                yield dict(kind="incomplete_expression", start=edge, end=edge,
                           reason="question_tail_attached_to_next_topic", preferred_cut=tag_end)
        amount = _COUNT_TOPIC.search(before)
        if amount and re.match(r"(?:不可能|不会|肯定|应该|才会|就能)", after):
            topic_start = left+amount.start()
            if topic_start in quality.source_edges and topic_start > left:
                yield dict(kind="incomplete_expression", start=edge, end=edge,
                           reason="count_topic_attached_to_previous_line", preferred_cut=topic_start)
    from bisect import bisect_right
    for pos in sorted(quality.source_edges):
        if not 0 < pos < quality.total:
            continue
        index = bisect_right(edges, pos)
        left, right = edges[index-1], edges[index]
        if not left+2 < pos < right:
            continue
        ending, opening = content[left:pos], content[pos:pos+8]
        tag = _TRAILING_QUESTION.search(ending)
        if tag and tag.start() >= 3:
            yield dict(kind="incomplete_expression", start=left, end=right,
                       reason="question_tail_then_new_topic", preferred_cut=pos)
        elif ending.endswith(("了", "啊", "呀", "吧", "呢")) and _CONDITIONAL_RESTART.match(opening):
            yield dict(kind="incomplete_expression", start=left, end=right,
                       reason="conditional_clause_attached_to_previous_line", preferred_cut=pos)
    for pos, evidence in getattr(quality, "measured_edges", {}).items():
        index = bisect_right(edges, pos)
        left, right = edges[index-1], edges[index]
        if not left+2 < pos < right-2 or evidence["gap_ms"] < 500:
            continue
        if (evidence["speaker_change"] or evidence["speaker_conflict"]
                or pos in quality.forbidden or commercial_phrase_split(quality, pos)):
            continue
        fresh_predicate = _NEW_PREDICATE.match(content[pos:right])
        vad_support = evidence.get("vad_silence", 0.) >= .5
        if fresh_predicate and (vad_support or pos in quality.source_edges):
            yield dict(kind="incomplete_expression", start=left, end=right,
                       reason="missed_measured_clause_pause", preferred_cut=pos)


def _token_maps(quality):
    cached = getattr(quality, '_dangling_token_maps', None)
    if cached is None:
        tokens = getattr(quality, 'tagged_tokens', ()) or ()
        cached = ({t['end']: t for t in tokens}, {t['start']: t for t in tokens})
        try:
            quality._dangling_token_maps = cached
        except AttributeError:
            pass
    return cached


def source_supported_edge(quality, edge):
    """A real utterance edge or clear pause outranks a cross-edge word guess."""
    if edge in getattr(quality, 'source_edges', ()) or quality.pauses.get(edge, 0.) >= .45:
        return True
    return edge in getattr(quality, 'pause_edges', ())


def spoken_object_edge(quality, edge):
    content = quality.index.content
    if not re.search(r'(?:满了?|来|抽|吃)一个$', content[max(0, edge - 5):edge]):
        return False
    if content[edge:edge + 1] in _NUMBER_CHARACTERS:
        return True
    right = _token_maps(quality)[1].get(edge, {})
    return source_supported_edge(quality, edge) and right.get('pos', '').startswith(('r', 'v', 'd', 'c'))


def dangling_edges(quality, boundaries):
    """Advisory ``dangling_edge`` issues: a line ends on a word that needs the next line."""
    ends, starts = _token_maps(quality)
    if not ends:
        return []
    issues = []
    for edge in boundaries:
        if edge >= quality.total or edge in quality.required or quality.pauses.get(edge, 0) >= .45:
            continue
        left_raw = quality.index.text[:quality.index.raw_edges[edge]].rstrip()
        if left_raw.endswith(('。', '！', '？', '，', '、', '.', '!', '?', ',', '；', ';', '…', '：', ':')):
            continue
        if edge in getattr(quality, 'pause_edges', ()):
            continue  # a marked pause (2026-11-22) is a clause edge
        left, right = ends.get(edge), starts.get(edge)
        if left is None or right is None:
            continue
        lw, lp, rw, rp = left['text'], left['pos'], right['text'], right['pos']
        left_is_noun = lp == "vn" and quality.index.content[max(0, left["start"]-2):left["start"]] in {
            "这个", "那个", "这些", "那些", "一个", "一名"}
        left_is_noun |= quality.index.content[max(0, left['start']-1):left['start']] == '的'
        after = starts.get(right['end'], {})
        next_predicate = after.get('pos', '').startswith(('v', 'a', 'd', 'p'))
        new_clause = next_predicate and (lp == 'vn' or edge in getattr(quality, 'source_edges', ()))
        reason = None
        if (lw in ('的', '地') and lp.startswith('u')
                and (rp.startswith('n') or rp in ('vn', 'an', 'a', 'b'))):
            reason = 'modifier_without_head'
        elif lw in DANGLING_CONJUNCTIONS:
            reason = 'conjunction_at_line_end'
        elif lw in DANGLING_PREPOSITIONS and lp.startswith('p') and not rw.startswith(('不', '没')):
            reason = 'preposition_at_line_end'
        elif (lp in ('m', 'mq', 'q') and len(lw) >= 2 and lw[-1] in _MEASURE_TAILS
              and lw not in _ADVERBIAL_MEASURES
              and not rp.startswith(('r', 'c', 'p', 't', 'y', 'e', 'o', 'u', 'w', 'x'))):
            reason = 'measure_without_noun'
        elif rw in LOCALIZER_OPENERS and rp.startswith('f'):
            reason = 'localizer_opener'
        elif lw in _SUBJECT_PRONOUNS and lp.startswith('r') and rw in _SUBJECT_FOLLOWERS:
            reason = 'subject_at_line_end'
        # 2026-11-22 (real DeepSeek reruns of the 1 h stream): the reference cut
        # and the AI copied it at 或者是使用｜幸运大转盘, 不管是开｜buff,
        # 阿布现在是｜80 级, 我们一定是｜比他快, 他带了一个｜什么防防御技能,
        # 他打死｜之后, 食尘短绒｜出来.
        elif (lp.startswith('v') and not left_is_noun and not new_clause and rp.startswith(('n', 'm', 'eng'))
              and lw not in _CLAUSE_FINAL_VERBS
              and not lw.endswith(('了', '过', '着'))):
            reason = 'verb_object_split'
        elif lw == '是' and lp.startswith('v') and not rp.startswith(('y', 'c', 'e', 'o', 'w', 'x')):
            reason = 'copula_at_line_end'
        elif lw in _HEDGE_ADVERBS and not rp.startswith(('y', 'c', 'e', 'o', 'w', 'x', 'r')):
            reason = 'adverb_at_line_end'      # 我觉得可能｜是第一把
        elif (lp in ('m', 'mq', 'q') and lw[-1:] in _MEASURE_TAILS and lw not in _ADVERBIAL_MEASURES
              and not rp.startswith(('c', 'y', 'e', 'o', 'w', 'x'))):
            reason = 'measure_without_noun'
        elif rw in _LOCALIZER_WORDS:
            reason = 'localizer_opener'
        elif rw in _DIRECTIONAL_OPENERS and lp.startswith(('n', 'v', 'r')):
            reason = 'complement_opener'
        if reason == 'measure_without_noun' and spoken_object_edge(quality, edge):
            continue
        if reason:
            issues.append(dict(kind='dangling_edge', start=edge, end=edge, reason=reason))
    return issues
# 2026-11-22 (user, 4 h stream, Qwen Audio 3.1 + DeepSeek flash): 1,370 window
# corrections were logged "improved" while splitting phrases no local check
# saw: 联系不上｜你我担心你, 永远陪着｜你如果你愿意, 应该是住｜在对门,
# 红包中了会｜有人, 这里是梦大家｜讨论的时候, 过了｜段时间, 您所｜拨打,
# 杀不｜掉的. Each fixed an over-long line (a hard issue), so the gate let
# them through. These are hard now: the answer goes back to the AI.
_POTENTIAL_COMPLEMENTS = frozenset('上下掉到完动起住懂见着出开走过来去清好通透满')
_POSTURE_VERBS = frozenset('住睡坐站躺放摆挂写停落留待呆藏躲关贴装堆种埋扔丢印刻')
_OBJECT_PRONOUNS = frozenset({'你', '我', '他', '她', '它', '你们', '我们', '他们', '她们', '咱们'})
_PLURAL_SUBJECTS = frozenset({'大家', '我们', '你们', '他们', '她们', '咱们'})
_LINE_END_MODALS = frozenset({'会', '能', '可以', '应该', '要', '敢', '肯'})
_ASPECT_AFTER_VERB = frozenset({'着', '了', '过'})


def phrase_split(quality, edge):
    """Why a cut at ``edge`` separates words that read as one phrase, or None."""
    ends, starts = _token_maps(quality)
    left, right = ends.get(edge), starts.get(edge)
    interiors = getattr(quality, '_complement_interiors', None)
    if interiors is None:
        interiors = {x for t in getattr(quality, 'tagged_tokens', ()) or () if _potential_complement(t['text'])
                     for x in range(t['start']+1, t['end'])}
        try:
            quality._complement_interiors = interiors
        except AttributeError:
            pass
    if edge in interiors:
        return 'potential_complement_split'          # 杀不｜掉, 联系不｜上
    if left is None or right is None:
        return None
    lw, lp, rw, rp = left['text'], left['pos'], right['text'], right['pos']
    after = starts.get(right['end'])
    if lw in _OBJECT_PRONOUNS and rw == '所':
        return 'relative_clause_split'
    if rw in _OBJECT_PRONOUNS and lw in PRONOUN_GOVERNORS:
        return 'object_pronoun_split'
    if _potential_complement(rw) and lp.startswith(('v', 'n')):
        return 'potential_complement_split'          # 联系｜不上, 杀｜不掉
    if lw == '所' and lp.startswith('u') and rp.startswith('v'):
        return 'suo_before_verb'                     # 您所｜拨打
    if lw in _POSTURE_VERBS and lp.startswith('v') and rw in ('在', '到'):
        return 'verb_and_place_split'                # 住｜在对门
    if (rw in _OBJECT_PRONOUNS and rp.startswith('r')
            and (lp.startswith('v') or lw in _ASPECT_AFTER_VERB and lp.startswith('u'))
            and (after is None or after['text'] in _OBJECT_PRONOUNS or after['pos'].startswith(('w', 'y'))
                 or after['pos'].startswith('c') and after['text'] in DANGLING_CONJUNCTIONS - {'和', '跟', '与', '及', '以及'})):
        return 'object_pronoun_split'                # 陪着｜你如果, 联系不上｜你我
    if lw in _LINE_END_MODALS and lp.startswith('v') and not rp.startswith(('c', 'y', 'e', 'o', 'w', 'x')):
        before = ends.get(left['start'])
        if not (before and before['text'] in ('不', '没', '没有', '才')):
            return 'modal_at_line_end'               # 红包中了会｜有人
    if (lw in _PLURAL_SUBJECTS and rp.startswith(('v', 'd'))
            and not (edge in getattr(quality, 'pause_edges', ())
                     or ends.get(left['start'], {}).get('text') in PRONOUN_GOVERNORS)):
        return 'subject_at_line_end'                 # 这里是梦大家｜讨论的时候
    if ((lw in ('了', '过') or lp.startswith('m')) and rw[:1] in _MEASURE_TAILS
            and len(rw) > 1 and not rp.startswith('c') and not _whole_word(rw)):
        return 'measure_opener'                      # 过了｜段时间
    return None


def _whole_word(text):
    """个人, 回头见, 位置 start with a measure character but are words of their own.

    段时间 is a measure and a noun: 段时 is no word.
    """
    import jieba
    return (jieba.dt.FREQ.get(text[:2]) or 0) >= 50


def _potential_complement(text):
    return (len(text) == 2 and text[0] == '不' and text[1] in _POTENTIAL_COMPLEMENTS
            or len(text) == 3 and text[0] == '不' and text[1:] in _DIRECTIONAL_PAIRS)


_DIRECTIONAL_PAIRS = frozenset({'出来', '起来', '进去', '出去', '上来', '下来', '下去', '上去',
                                '进来', '回来', '回去', '过来', '过去'})


# Particles that complete the previous words (来自星穹铁道｜的客人).
DEPENDENT_OPENERS = frozenset('了的得地着过吗呢吧么嘛啊呀哦啦')


def _dependent_opener(quality, edge):
    """A line that opens with a particle completing the previous line; 的确/地刺/过来 are words."""
    content = quality.index.content
    return (edge < len(content) and content[edge] in DEPENDENT_OPENERS and edge in quality.awkward
            and edge not in quality.required
            and edge+1 not in getattr(quality, 'known_word_interiors', ()))


def length_cost(quality, left, right):
    measure = getattr(quality, "length_cost", None)
    return measure(left, right) if measure is not None else right - left


def lines_needed(quality, left, right):
    """Lines the character limit and the duration limit require for [left, right)."""
    needed = math.ceil(length_cost(quality, left, right) / max(1, quality.max_chars))
    if getattr(quality, 'units', None) and quality.max_seconds:
        needed = max(needed, -(-int(quality.duration(left, right)*100)//max(1, int(quality.max_seconds*100))))
    return max(1, needed)


# 2026-11-22 (user, 1 h 洛克王国 stream): lines counted against "length ÷ 14"
# pushed every retry toward 13–14 character lines that cut clauses in half
# (你们别着急这时候罗隐开完古镜｜之后…). Natural spoken lines average about
# 60% of the limit; line-count checks use that, not the hard limit.
NATURAL_LINE_SHARE = .6
# A correction may join lines only into a short one (碎片并成一条); joining
# complete clauses into a long line is not an improvement.
SHORT_JOIN_SHARE = .7
# A measured gap this long is a clause edge a correction may not remove.
CLAUSE_PAUSE_SECONDS = .3


def natural_lines(quality, left, right):
    """Lines a stretch reads as when cut at clauses: at least what the limits need."""
    target = max(1., NATURAL_LINE_SHARE*max(1, int(quality.max_chars)))
    return max(lines_needed(quality, left, right), int(-(-(right-left)//target)))


def short_join_limit(quality):
    return max(1, int(SHORT_JOIN_SHARE*max(1, int(quality.max_chars))))


def _fragmented_stretches(quality, boundaries):
    """Stretches between protected edges cut into more lines than clauses explain.

    2026-11-20 (reported job): 梦游步梦游步会｜召唤三名空军局｜士兵一同向敌人｜发起攻击而｜…
    put one 50-character sentence on seven lines where four suffice. The
    prompt says 14 is a cap, not a target; nothing checked it.
    2026-11-22: counted against natural line length (``natural_lines``); a
    79-character turn on nine clause lines is not fragmented.
    """
    edges = [0, *boundaries]
    hard = [0, *sorted(x for x in quality.required if 0 < x < quality.total), quality.total]
    result = []
    for left, right in zip(hard, hard[1:]):
        lines = sum(1 for x in edges[1:] if left < x <= right)
        if lines > natural_lines(quality, left, right)+1:
            result.append((left, right))
    return result


def flagged_edges(quality, boundaries):
    """Cuts a correction may remove: those with an issue of their own, and the
    edges of a dependent short tail (it may join either neighbour)."""
    flagged = set()
    for issue in inspect(quality, boundaries, advisory=True):
        if issue['start'] == issue['end']:
            flagged.add(issue['start'])
            if issue.get("reason") == "detached_particle":
                for a,b in quality.source_ranges:
                    if b == issue["start"]+1 and b-a <= quality.max_chars:
                        flagged.update(x for x in boundaries if a < x < b and quality.pauses.get(x, 0) < .18)
        elif issue.get("short_source"):
            flagged.update(x for x in boundaries if issue['start'] < x < issue['end'])
        elif issue['kind'] == 'dependent_tail':
            flagged.update((issue['start'], issue['end']))
    return flagged - {0, quality.total}


def _reliable_interiors(quality):
    """Edges whose damage is evidenced by more than an HMM/unknown token."""
    dictionary = {edge for edge in quality.known_word_interiors if not source_supported_edge(quality, edge)}
    reliable = (dictionary
                | getattr(quality, 'named_entity_interiors', set())
                | getattr(quality, 'named_component_interiors', set())
                | getattr(quality, 'pos_dependency_edges', set())
                | set(getattr(quality, 'syntax_reasons', {})))
    return (reliable & quality.forbidden) - quality.required


def _dependent_tail(quality, start, end, boundaries):
    """A 1–2 character cue that only completes its neighbour (做成｜字幕)."""
    if end-start > 2 or len(boundaries) < 2:
        return False
    if start in quality.required and end in quality.required:
        return False
    if (start, end) in getattr(quality, 'source_ranges', set()):
        return False
    independent = getattr(quality, 'independent_short', None)
    if callable(independent) and independent(start, end):
        return False
    return bool(re.search(r'[㐀-鿿A-Za-z0-9]', quality.index.content[start:end]))


def indivisible_spans(quality, left=0, right=None):
    """Report impossible length constraints without selecting a segmentation."""
    right = quality.total if right is None else right
    edges = [left, *(edge for edge in quality.allowed if left < edge < right), right]
    return [(a, b) for a, b in zip(edges, edges[1:]) if length_cost(quality, a, b) > quality.max_chars]


def select_model_boundary_domain(quality):
    from .segmentation_profiles import legal_raw_boundaries

    raw_allowed = legal_raw_boundaries(quality.index.text, 'zh')
    numeric_interiors = {pos for match in re.finditer(r'[0-9０-９]+', quality.index.text)
                         for pos in range(match.start() + 1, match.end())}
    blocked = (quality.explicit_word_interiors - quality.required) | quality.hard_lexical_interiors
    quality.allowed = [edge for edge in range(1, quality.total)
                       if quality.index.raw_edges[edge] in raw_allowed and edge not in blocked
                       and (edge in quality.required or quality.index.raw_edges[edge] not in numeric_interiors)]
    quality.allowed.append(quality.total)
    quality.strict_model_boundaries = True


def blocked_evidence_edges(quality):
    """Keep independently supported lexical/dependency findings in the AI domain."""
    cached = getattr(quality, '_blocked_evidence_edges', None)
    if cached is not None:
        return cached
    blocked = set()
    # A recipient immediately followed by a determiner is still in the same
    # giving phrase, even when the tokenizer joined 给 to the previous name.
    recipient_edges = {match.end() for match in re.finditer(
        r'给(?=(?:我们|你们|他们|她们|咱们|我|你|他|她)(?:那个|这个|这些|那些|一个|一次|一条))',
        quality.index.content)}
    ends, starts = _token_maps(quality)
    # Use both POS and a known aspect adverb. A POS guess alone can mark a
    # real clause break as dependent in game dialogue.
    aspect_edges = {edge for edge in getattr(quality, 'pos_dependency_edges', ())
                    if ends.get(edge, {}).get('text') in {'已经', '正在', '仍然', '依然'}
                    and starts.get(edge, {}).get('pos', '').startswith('v')}
    for edge in (aspect_edges | recipient_edges) - quality.required:
        before = quality.index.text[:quality.index.raw_edges[edge]].rstrip()
        if (quality.pauses.get(edge, 0) < .55
                and not before.endswith(('。', '！', '？', '.', '!', '?', '；', ';'))):
            blocked.add(edge)
    if getattr(quality, "commercial_rules", False):
        blocked.update(edge for edge in range(1, quality.total)
                       if edge not in quality.required and commercial_phrase_split(quality, edge))
    quality._blocked_evidence_edges = frozenset(blocked)
    return quality._blocked_evidence_edges


def _short_source_damage(quality, boundaries):
    """Require evidence inside one utterance, never short length by itself."""
    from .grouping_quality import correction_seam, STANDALONE_RESPONSES
    cuts = set(boundaries)
    text = quality.index.content
    for a, b in sorted(quality.source_ranges):
        # A longer row is joined again without a request (boundary_refine).
        if not 4 <= b-a <= quality.max_chars or not re.search(r"[\u3400-\u9fff]", text[a:b]):
            continue
        if quality.units and quality.duration(a, b) > quality.max_seconds:
            continue
        inner = [x for x in range(a+1, b) if x in cuts]
        if not inner or any(x in quality.required or x in quality.independent_edges
                            or x in quality.semantic_required or quality.pauses.get(x, 0.) >= .18
                            or x in quality.pause_edges for x in range(a+1, b)):
            continue
        parts = [text[i:j] for i,j in zip([a, *inner], [*inner, b])]
        if (any(part in STANDALONE_RESPONSES for part in parts)
                or len(set(parts)) == 1 or re.search(r"[，。！？；：,!?;:]", quality.index.slice(a, b).strip()[:-1])):
            continue
        # Several imperatives or responses can occupy one ASR segment.
        # A complete clause followed by a fresh directive is not a stutter.
        ends, starts = _token_maps(quality)
        independent = any(
            text[x-1] in "啊呀呢吧吗啦哦"
            or text[x:].startswith(("别", "快点", "请", "不要", "赶紧"))
            or (x-a >= 3 and b-x >= 3 and text[a] == "先" and text[x] == "再"
                and text[a+1] == text[x+1] and text[x+1] in "看听选按拿放点读写走找打")
            or (text[x-1] == "了" or ends.get(x, {}).get("pos") == "v")
               and starts.get(x, {}).get("pos") == "v"
               and text[x-1] not in "是会要能想"
            for x in inner)
        fragments = (not independent and b-a >= 6 and max(map(len, parts)) <= 4
                     and not any(x in quality.clause_edges for x in inner))
        damage = next((reason for x in inner if (
            reason := correction_seam(quality, a, x, b)[0])), "")
        if any(text[a:x].endswith(("了", "过", "着"))
               and re.match(r"(?:我|你|他|她|它|咱)们?的", text[x:b]) for x in inner):
            damage = "verb_object_split"
        if fragments or damage:
            yield dict(kind="excessive_fragmentation" if fragments else "incomplete_expression",
                       start=a, end=b, short_source=True, reason=damage or "split_short_utterance")


def inspect(quality, boundaries, *, advisory=False):
    validate_boundary_offsets(list(boundaries), quality.total)
    issues = [dict(kind='protected_boundary_missing', start=x, end=x)
              for x in sorted(quality.required-set(boundaries))]
    # Explicit terms and numeric units are hard evidence. POS/HMM, relative
    # length, inferred timing and complete-expression preferences are advisory.
    confirmed = quality.explicit_word_interiors-quality.required
    immutable = getattr(quality, "hard_lexical_interiors", set())
    issues.extend(dict(kind='semantic_boundary', start=x, end=x, reason='immutable_word_split')
                  for x in boundaries if x in immutable)
    issues.extend(dict(kind='semantic_boundary', start=x, end=x, reason='confirmed_term_split')
                  for x in boundaries if x in confirmed and x != quality.total)
    if getattr(quality, 'strict_model_boundaries', False):
        allowed = set(quality.allowed) - blocked_evidence_edges(quality)
        issues.extend(dict(kind='semantic_boundary', start=x, end=x, reason='boundary_not_allowed')
                      for x in boundaries if x not in allowed and x not in confirmed and x not in immutable)
    indivisible = set(indivisible_spans(quality))
    edges = [0, *boundaries]
    for left, right in zip(edges, boundaries):
        units = length_cost(quality, left, right)
        if units > quality.max_chars and not quality.intact_overhang(left, right):
            issue = dict(kind='length',start=left,end=right,length=units)
            if (left, right) in indivisible:
                issue['reason'] = 'indivisible_unit'
            issues.append(issue)
        for match in re.finditer(r'(?:太对了|说得对|是啊|对啊|好了)(?=(?:我们|你们|他们|咱们))',
                                 quality.index.content[left:right]):
            offset = left + match.end()
            if quality.pauses.get(offset, 0) >= .45:
                issues.append(dict(kind='incomplete_expression', start=left, end=right,
                                   reason='standalone_response_then_new_turn', preferred_cut=offset))
    content = quality.index.content
    for left, edge, right in zip(edges, edges[1:], edges[2:]):
        if edge in quality.required or edge in confirmed or edge in immutable:
            continue
        ltext, rtext = content[left:edge], content[edge:right]
        raw_edge = quality.index.raw_edges[edge]
        left_raw = quality.index.text[:raw_edge].rstrip()
        if left_raw.endswith(('。', '！', '？', '.', '!', '?', '；', ';')):
            continue
        if (edge not in quality.source_edges and (left, right) in quality.source_ranges
                and length_cost(quality, left, right) > quality.max_chars and not quality.intact_overhang(left, right)
                and not phrase_split(quality, edge)):
            from .grouping_quality import correction_seam
            damage, _ = correction_seam(quality, left, edge, right)
            if damage:
                issues.append(dict(kind="semantic_boundary", start=edge, end=edge, reason=damage,
                                   phrase_window=[left, right]))
                continue
        if getattr(quality, "commercial_rules", False):
            damage = commercial_phrase_split(quality, edge)
            if damage:
                issues.append(dict(kind="semantic_boundary", start=edge, end=edge, reason=damage))
                continue
        if (rtext.startswith('的') and not rtext.startswith(('的确', '的士', '的卢'))
                or rtext.startswith('了') and not rtext.startswith(('了解', '了结', '了然', '了得', '了不起', '了断'))):
            issues.append(dict(kind='incomplete_expression', start=edge, end=edge,
                               reason='detached_postposition'))
            continue
        if quality.pauses.get(edge, 0) >= .55:
            continue
        if (edge not in quality.source_edges and not source_supported_edge(quality, edge)
                and not left_raw.endswith(("，", ",", "、", "：", ":"))):
            from .grouping_quality import correction_seam
            damage, _ = correction_seam(quality, left, edge, right)
            opener = content[edge]
            if (opener in DEPENDENT_OPENERS and edge+1 not in quality.known_word_interiors
                    and (edge+1 in quality.source_edges or _dependent_opener(quality, edge)
                         or _token_maps(quality)[1].get(edge, {}).get("pos", "").startswith(("u", "y")))):
                damage = "detached_particle"
            if damage in {"detached_particle", "modifier_without_head", "localizer_opener",
                          "stranded_adverb", "purpose_verb_split", "clause_taking_verb",
                          "stranded_preposition", "stranded_connective"}:
                issues.append(dict(kind="incomplete_expression", start=edge, end=edge,
                                   reason=damage, retry_only=True))
                continue
        inside_word = (edge in getattr(quality, 'known_word_interiors', ()) and not source_supported_edge(quality, edge)
                       or edge in getattr(quality, 'named_entity_interiors', ()))
        repeated_syllable = ltext[-1:] == rtext[:1] and ltext[-1:] in '咕喵汪吱嗡呜'
        if inside_word or repeated_syllable:
            issues.append(dict(kind='semantic_boundary', start=edge, end=edge,
                               reason='known_word_split' if inside_word else 'split_reduplicated_sound'))
            continue
        split = phrase_split(quality, edge)
        if split:
            issues.append(dict(kind='semantic_boundary', start=edge, end=edge, reason=split))
            continue
        right_pos = str(_token_maps(quality)[1].get(edge, {}).get('pos', ''))
        dependent = (
            re.search(r'(?:等到|直到|来到)$', ltext)
            or re.search(r'(?:才能|才可以|就能|就可以|以便)$', ltext) and bool(rtext)
            or re.search(r'(?:到|的)$', ltext) and rtext.startswith(('那个', '这个', '时候', '各项'))
            or ltext.endswith('们') and re.search(r'^(?:在|等到|直到)[^。！？]{1,10}$', ltext)
               and re.match(r'[^。！？]{1,5}的', rtext)
            # 这个｜东西 waits for its noun; 关于这个｜我这边, 提到了这个｜一直没想通
            # and 拿这个｜靠近 start a new clause (2026-11-22 snaps moved them to
            # 关于这个我｜这边 and 这个新｜版本).
            or re.search(r'(?:那个|这个)$', ltext) and rtext[0:1].isalpha() and not rtext[0:1].isascii()
               and not right_pos.startswith(('r', 'c', 'd', 'p', 'v', 't', 'y', 'e', 'u', 'm'))
            or getattr(quality, 'dependent_quantity', lambda *_: False)(edge, right)
        )
        if dependent:
            issues.append(dict(kind='incomplete_expression', start=edge, end=edge,
                               reason='dependent_adjacent_text'))
    issues.extend(_short_source_damage(quality, boundaries))
    if getattr(quality, "commercial_rules", False):
        issues.extend(_commercial_window_issues(quality, edges))
    for left, right in _fragmented_stretches(quality, boundaries):
        if right-left <= 192 and any(left <= issue['start'] < right and issue['kind'] in {'semantic_boundary', 'incomplete_expression'}
               for issue in issues):
            issues.append(dict(kind='excessive_fragmentation', start=left, end=right))
    if advisory:
        issues.extend(dict(kind='short_display_fragment', start=a, end=b)
                      for a, b in sorted(flash_fragments(quality, boundaries, 0, quality.total)))
        reliable = _reliable_interiors(quality)-confirmed
        issues.extend(dict(kind='word_or_dependency_split', start=x, end=x,
                           reason=quality.syntax_reasons.get(x, 'word_or_dependency'))
                      for x in boundaries if x in reliable and x != quality.total)
        for left, right in zip([0,*boundaries],boundaries):
            if _dependent_tail(quality, left, right, boundaries):
                issues.append(dict(kind='dependent_tail', start=left, end=right))
        issues.extend(dict(kind='dependent_opener', start=x, end=x) for x in boundaries
                      if x != quality.total and x not in reliable and _dependent_opener(quality, x))
        issues.extend(dict(kind='fragmented', start=left, end=right)
                      for left, right in _fragmented_stretches(quality, boundaries))
        flagged = {(x['start'], x['end']) for x in issues}
        issues.extend(x for x in dangling_edges(quality, boundaries) if (x['start'], x['end']) not in flagged)
    return issues


_DE_WORDS = ('的确', '的士', '的卢')
_LE_WORDS = ('了解', '了结', '了然', '了得', '了不起', '了断')


def break_candidates(quality):
    """Cut positions offered to the model as ‹N› marks (2026-11-22).

    The model copied numbers off an indexed list and missed by one or two
    (英雄了各｜位). It now picks marks placed in the gaps themselves, and gaps
    inside a dictionary word, a confirmed term or before a dependent 的/了 get
    no mark. Required cuts always have one. Where the remaining marks leave a
    stretch longer than the limit, that stretch gets every allowed mark back,
    so a legal segmentation always exists.
    """
    content, total = quality.index.content, quality.total
    blocked = {edge for edge in getattr(quality, 'known_word_interiors', ())
               if not source_supported_edge(quality, edge)}
    blocked.update(getattr(quality, 'explicit_word_interiors', ()))
    for edge in range(1, total):
        right = content[edge:]
        if getattr(quality, "commercial_rules", False) and commercial_phrase_split(quality, edge):
            blocked.add(edge)
        elif (right.startswith('的') and not right.startswith(_DE_WORDS)
                or right.startswith('了') and not right.startswith(_LE_WORDS)):
            left_raw = quality.index.text[:quality.index.raw_edges[edge]].rstrip()
            if not left_raw.endswith(('。', '！', '？', '.', '!', '?', '；', ';')):
                blocked.add(edge)
        # 2026-11-22: 联系不上｜你我, 住｜在对门 … were offered marks and picked.
        elif quality.pauses.get(edge, 0) < .55 and phrase_split(quality, edge):
            left_raw = quality.index.text[:quality.index.raw_edges[edge]].rstrip()
            if not left_raw.endswith(('。', '！', '？', '，', '、', '.', '!', '?', ',', '；', ';', '…')):
                blocked.add(edge)
    # The model's legal domain (select_model_boundary_domain); without it every
    # gap is a candidate. Syntax preferences (移动｜到) are never removed here.
    strict = getattr(quality, 'strict_model_boundaries', False)
    domain = quality.allowed if strict else range(1, total+1)
    blocked_by_evidence = blocked_evidence_edges(quality) if strict else set()
    allowed = (({edge for edge in domain if 0 < edge <= total} | {total})
               - getattr(quality, "hard_lexical_interiors", set()) - blocked_by_evidence)
    required = {edge for edge in quality.required if 0 < edge < total}
    marks = (allowed - blocked) | required | {total}
    edges = [0, *sorted(marks)]
    for left, right in zip(edges, edges[1:]):
        if length_cost(quality, left, right) > quality.max_chars:
            marks.update(edge for edge in allowed if left < edge < right)
    return sorted(marks)


def place_on_marks(boundaries, marks, *, left=0, right=None, immutable=(), quality=None):
    """A pick between marks moves to the nearest mark; returns (boundaries, moves)."""
    marks = set(marks)
    right = max(boundaries, default=0) if right is None else right
    inner = sorted(mark for mark in marks if left < mark < right)
    result, moves = set(), []
    for value in boundaries:
        if value in marks or value in immutable or not left < value < right or not inner:
            result.add(value)
            continue
        target = min(inner, key=lambda option: (abs(option-value), option))
        result.add(target)
        moves.append((value, target))
    proposed = sorted(result)
    if moves and quality is not None:
        if (boundary_structure_violations(quality, result - set(boundaries))
                or answer_score(quality, proposed, left, right) > answer_score(quality, boundaries, left, right)):
            return list(boundaries), []
    return proposed, moves


# What still blocks acceptance after the AI has had its rounds: a line over the
# limit that could be cut, a missing protected cut, a split confirmed term.
# Dictionary/POS evidence keeps sending a window back but no longer turns the
# AI's final answer into the ASR sentence (user, 2026-11-22: AI only).
def blocking_issues(issues):
    return [x for x in issues
            if x['kind'] == 'length' and x.get('reason') != 'indivisible_unit'
            or x['kind'] == 'protected_boundary_missing'
            or x['kind'] == 'semantic_boundary' and x.get('reason') in {
                'confirmed_term_split', 'immutable_word_split', 'boundary_not_allowed'}]


def unsplittable_lengths(quality, issues):
    """Length issues on a span with no legal cut inside under ``quality``'s domain.

    2026-11-22 (user, 1 h stream): 87249，8724987249 (15 characters, digits
    only) has no legal cut, but the display-side check offers the comma and
    reported it as a cuttable over-long line, so the whole 32-sentence batch
    was left as 断句待重试 and the task as partial. Nothing can fix it.
    """
    spans = set(indivisible_spans(quality))
    return [x for x in issues if x['kind'] == 'length' and (x['start'], x['end']) in spans]


def is_flash_fragment(quality, start, end):
    if not getattr(quality, 'units', None) or quality.independent_short(start, end):
        return False
    low = getattr(quality, 'acoustic_starts', {}).get(start, (quality.units[start].start,))[0]
    high = getattr(quality, 'acoustic_ends', {}).get(end, (quality.units[end-1].end,))[0]
    return high - low < max(.4, quality.display_floor)


def flash_fragments(quality, boundaries, left, right):
    return {(a, b) for a, b in zip([0, *boundaries], boundaries)
            if left <= a < b <= right and is_flash_fragment(quality, a, b)}


def answer_score(quality, boundaries, left=0, right=None):
    """Lower is better: blocking issues, then other hard issues, then advisory risks."""
    right = quality.total if right is None else right
    issues = [x for x in inspect(quality, boundaries, advisory=True) if left <= x['start'] < right]
    hard = [x for x in issues if x['kind'] in HARD_KINDS]
    blocking = blocking_issues(hard)
    overflow = sum(x.get('length', 0) - quality.max_chars for x in blocking if x['kind'] == 'length')
    damage = boundary_structure_violations(quality, (x for x in boundaries if left < x < right))
    score = (len(damage) + len(flash_fragments(quality, boundaries, left, right)),
             len(blocking), overflow, len(hard), len(issues))
    if not getattr(quality, "commercial_rules", False):
        return score
    starts, ends = quality.acoustic_starts, quality.acoustic_ends
    reading_excess = 0.
    for a, b in zip([0, *boundaries], boundaries):
        if a < right and b > left and a in starts and b in ends:
            duration = ends[b][0]-starts[a][0]
            if duration > 0:
                reading_excess += max(0., length_cost(quality, a, b) - 14.*duration)
    return (*score, round(reading_excess, 3))


EDGE_DAMAGE_KINDS = frozenset({'semantic_boundary', 'incomplete_expression'})
# The observed miss is one character late; then one early, then two either way.
SNAP_STEPS = (-1, 1, -2, 2)


# Advisory splits (有点｜低, 两发｜暴风雪) never move locally: 这把比较｜难打
# would become 比较难｜打. They go back to the AI as a window retry.


def _edge_damage(quality, boundaries, edge):
    return [x for x in inspect(quality, boundaries)
            if x['start'] == x['end'] == edge and x['kind'] in EDGE_DAMAGE_KINDS
            and 'phrase_window' not in x and not x.get('retry_only')]


def _hard_between(quality, boundaries, left, right):
    return [x for x in inspect(quality, boundaries) if left <= x['start'] < right]


_NUMBER_CHARACTERS = frozenset('零〇一二两三四五六七八九十百千万亿0123456789０１２３４５６７８９')
_COUNT_UNITS = frozenset('抽发次轮局把场回个条位张块枚只本部件项份台名届种套款支首段句集期页步')
# These are ordinary words as well (一起, 万一点错, 10 起来): a unit only behind a digit, as a word of its own.
_DIGIT_UNITS = _COUNT_UNITS | frozenset('起点关折寸斤连杀胜级岁元瓶杯米倍颗层星刀卡分秒号年月日度人天季滴帧克桶趟封座楼')


def boundary_structure_violations(quality, boundaries):
    """High-confidence damage that a local correction may never introduce."""
    content = quality.index.content
    ends, starts = _token_maps(quality)
    violations = set()
    for edge in boundaries:
        if not 0 < edge < len(content):
            continue
        right = content[edge:edge + 2]
        modifier = '多余'
        unit = starts.get(edge)
        counted = (right[0] in _COUNT_UNITS or (len(right) == 2 and right[0] in modifier and right[1] in _COUNT_UNITS)
                   or right[0] in _DIGIT_UNITS and content[edge-1].isascii() and content[edge-1].isdigit()
                   and (unit is None or len(unit['text']) == 1 or unit['pos'][:1] in ('m', 'q')))
        after_number = content[edge - 1] in _NUMBER_CHARACTERS
        after_modifier = edge >= 2 and content[edge - 2] in _NUMBER_CHARACTERS and content[edge - 1] in modifier
        if (after_number and (right[0] in _NUMBER_CHARACTERS or counted)
                or after_modifier and right[0] in _COUNT_UNITS):
            violations.add((edge, 'number_measure_split'))
        # Tokenizers may split 出/了 or form a cross-sentence 抽出 token.
        left_token, right_token = ends.get(edge), starts.get(edge)
        if left_token is None or right_token is None:
            continue
        lw, lp = str(left_token.get('text', '')), str(left_token.get('pos', ''))
        rw, rp = str(right_token.get('text', '')), str(right_token.get('pos', ''))
        after = starts.get(right_token['end'], {})
        previous = ends.get(left_token['start'], {})
        if rw in _OBJECT_PRONOUNS and lw in PRONOUN_GOVERNORS:
            violations.add((edge, 'object_pronoun_split'))
        if lw == '的' and (rp.startswith(('n', 'v', 'a')) or rp == 'b'):
            violations.add((edge, 'modifier_without_head'))
        if lp.startswith('n') and (
                rp.startswith('n') and (previous.get('text') == '的' or after.get('text') == '们')
                or rp.startswith('v') and (after.get('pos') == 'f' or
                    left_token['start'] in getattr(quality, 'source_edges', ()) and after.get('pos', '').startswith('n'))):
            violations.add((edge, 'compound_nominal_split'))
        if lp.startswith('u') and lw in _ASPECT_AFTER_VERB:
            previous = ends.get(left_token['start'], {})
            if previous.get('pos', '').startswith('v') and rp in {'m', 'mq', 'q'}:
                violations.add((edge, 'verb_object_split'))
        measured_object = re.match(r'^[一两这那][个位次份套只件]', rw)
        # A marked pause before 这个是… starts a new clause, not a counted object.
        if (measured_object and edge in quality.pause_edges
                and re.match(r"^(?:这|那)个(?:是|也|就|还|已经)", content[edge:])):
            continue
        if lp.startswith('v') and (measured_object or rp in {'m', 'mq', 'q'} and lw.endswith(('了', '完', '到', '出', '满'))):
            violations.add((edge, 'verb_object_split'))
    return violations


def agreed_seams(quality, boundaries):
    """The model's cuts at a recognizer sentence end behind a pronoun that may be an object.

    怪 in 这件事不怪你 | 是我的错 is an adjective to the tokenizer, so 你 looks like
    the next subject and the cut like damage. Where the model, which reads the
    sentence, and the recognizer, which heard it, end the line at the same
    place, that guess does not move the cut.
    """
    from .sentence_heads import PERSONAL, may_be_object
    ends = _token_maps(quality)[0]
    unsafe = quality.hard_lexical_interiors | quality.explicit_word_interiors
    found = set()
    for edge in set(boundaries) & set(getattr(quality, 'source_edges', ())) - unsafe:
        token = ends.get(edge)
        if not token or token['text'] not in PERSONAL:
            continue
        before, start = [], token['start']
        while start in ends and len(before) < 6:
            row = ends[start]
            before.insert(0, (row['text'], row['pos']))
            start = row['start']
        if may_be_object(before):
            found.add(edge)
    return frozenset(found)


def trust_agreed_seams(quality, boundaries):
    quality.agreed_seams = agreed = agreed_seams(quality, boundaries)
    if agreed & quality.forbidden:
        quality.forbidden -= agreed
        quality.allowed = sorted(set(quality.allowed) | agreed)
    if agreed:
        quality.awkward -= agreed
        quality.pos_dependency_edges = set(quality.pos_dependency_edges)-agreed
        quality._blocked_evidence_edges = blocked_evidence_edges(quality)-agreed
    return agreed


def snap_offset_errors(quality, boundaries, *, left=0, right=None, record=None, batch_index=None):
    """Move an AI cut that landed one or two characters off a legal edge.

    2026-11-22 (崩铁 2-hour report): 56 of the 60 first answers that cut inside
    a word were clean one character earlier (英雄了各｜位小心, 阿格尼丝所｜以,
    复杂我｜们先): the model returned the number printed on the next line's
    first character. Window retries, which carry no numbered text, missed by
    one or two (持续关｜注, 阿格｜尼丝, 动力｜学构造). Each miss was a hard
    failure, the retry answer was rejected and the whole range fell back to the
    ASR sentence: 204 of 1,546 cues over 14 characters, up to 34.

    Only a cut with hard damage at its own edge (a dictionary word, a confirmed
    term or a detached particle) moves; it moves to the nearest
    allowed edge within two characters that removes that damage and leaves
    fewer hard issues in its two lines. Protected cuts never move. Returns
    (boundaries, [(old, new), ...]).
    """
    right = quality.total if right is None else right
    result = list(boundaries)
    blocked_by_evidence = (blocked_evidence_edges(quality)
                           if getattr(quality, 'strict_model_boundaries', False) else set())
    allowed = set(quality.allowed) - blocked_by_evidence if getattr(quality, 'allowed', None) else None
    moves = []
    known = getattr(quality, 'known_word_interiors', set())
    inside = set(known) | quality.hard_lexical_interiors | quality.explicit_word_interiors
    interiors = {x for t in getattr(quality, 'tagged_tokens', ()) or () for x in range(t['start']+1, t['end'])}
    for edge in [x for x in boundaries if left < x < right]:
        mai_seam = (getattr(quality, "mai_pause_aware", False)
                    and commercial_phrase_split(quality, edge))
        if (edge in quality.required or edge not in result
                or (not mai_seam and (edge in getattr(quality, "hard_lexical_interiors", ())
                    or edge in getattr(quality, 'source_edges', ()) and edge not in quality.explicit_word_interiors))):
            continue
        # A guessed personal name alone (王敬 in 末王｜敬未到场) is weaker
        # evidence than the model's own cut; that edge keeps the retry path.
        damage = [x for x in _edge_damage(quality, result, edge)
                  if x.get('reason') != 'known_word_split' or edge in known]
        if getattr(quality, 'written_lines', False):
            # 真的能 | 从我的项目, 认识到 | 这个城市: only a cut inside a word or in
            # front of 的/了 is a slip; the rest is weighed with its neighbours.
            damage = [x for x in damage if str(x.get('reason', '')).startswith('detached') or edge in inside]
        if not damage:
            continue
        index = result.index(edge)
        prev = result[index-1] if index else 0
        nxt = result[index+1]
        before = len(_hard_between(quality, result, prev, nxt))
        for step in SNAP_STEPS:
            target = edge+step
            if not max(prev, left) < target < min(nxt, right):
                continue
            if allowed is not None and target not in allowed:
                continue
            # 2026-11-22: a move may not land inside a tokenizer word or open a
            # line with 着/了/的 (住｜在对门 → 住在对｜门, 陪着｜你 → 陪｜着你).
            if (target in interiors or quality.index.content[target:target+1] in DEPENDENT_OPENERS
                    or _token_maps(quality)[1].get(target, {}).get('text') == '所'):
                continue
            candidate = sorted((set(result)-{edge}) | {target})
            if boundary_structure_violations(quality, (target,)):
                continue
            if getattr(quality, 'written_lines', False):
                from .boundary_refine import DEFECT, dependency
                if dependency(quality, target) >= DEFECT:       # 打个赌 | 输的人 must not become 打个 | 赌输的人
                    continue
            if _edge_damage(quality, candidate, target):
                continue
            if len(_hard_between(quality, candidate, prev, nxt)) >= before:
                continue
            result = candidate
            moves.append((edge, target))
            break
    if record is not None and moves:
        content = quality.index.content
        record('grouping_boundary_snapped', batch_index=batch_index, rule='ai_offset_within_two',
               moves=[dict(model=a, final=b, model_text=content[max(0, a-6):a]+'｜'+content[a:a+6],
                           final_text=content[max(0, b-6):b]+'｜'+content[b:b+6]) for a, b in moves])
    return result, moves


def windows(quality, boundaries, *, advisory=False):
    """The minimal invalid AI segment; a bad edge owns its two adjacent pieces."""
    edges=[0,*boundaries]
    ranges=[]
    for issue in inspect(quality,boundaries,advisory=advisory):
        a,b=issue['start'],issue['end']
        if a==b:
            a=max((x for x in edges if x<a),default=0)
            b=min((x for x in edges if x>b),default=quality.total)
        elif issue['kind'] == 'dependent_tail':
            # The tail and both neighbours: it may belong to either side.
            a=max((x for x in edges if x<a),default=0)
            b=min((x for x in edges if x>b),default=quality.total)
        if issue.get("reason") == "detached_particle":
            for start, end in quality.source_ranges:
                if end == issue['start']+1 and end-start <= quality.max_chars:
                    a = min(a, start)
                if start == issue['start']+1 and end-start <= quality.max_chars:
                    b = max(b, end)
        ranges.append((a,b))
    result=[]
    for a,b in sorted(set(ranges)):
        if result and a < result[-1][1]:
            result[-1]=(result[-1][0],max(b,result[-1][1]))
        else:
            result.append((a,b))
    return result


def _retry_status(statuses, left, right):
    """The AI retry status of the window overlapping [left, right)."""
    found = [status for (a, b), status in (statuses or {}).items() if a < right and left < b]
    if not found:
        return 'retry_not_attempted'
    order = ('request_failed', 'input_budget_conflict', 'not_allocated', 'no_answer',
             'rejected_by_gate', 'unchanged_with_violations', 'unchanged', 'improved')
    return min(found, key=lambda s: order.index(s) if s in order else len(order))


FALLBACK_REASONS = {
    'not_allocated': 'retry_budget_not_allocated',
    'input_budget_conflict': 'retry_input_budget_conflict',
    'request_failed': 'retry_request_failed',
    'no_answer': 'retry_no_answer',
    'rejected_by_gate': 'retry_answer_rejected',
    'unchanged_with_violations': 'retry_unchanged_with_violations',
    'retry_not_attempted': 'retry_not_attempted',
}


def _retained_windows(quality, boundaries, retain):
    edges = [0, *boundaries]
    ranges = []
    for issue in inspect(quality, boundaries):
        if not retain(issue):
            continue
        a, b = issue['start'], issue['end']
        if a == b:
            a = max((x for x in edges if x < a), default=0)
            b = min((x for x in edges if x > b), default=quality.total)
        ranges.append((a, b))
    return sorted(set(ranges))


def must_retain_source(issue):
    """Keep the source when the model has no safe decision for a hard boundary."""
    return (issue['kind'] == 'protected_boundary_missing'
            or issue['kind'] == 'semantic_boundary' and issue.get('reason') in {
                'confirmed_term_split', 'immutable_word_split', 'boundary_not_allowed'})


def preserve_rejected_windows(quality, boundaries, source_boundaries, *, record=None, statuses=None,
                              retain=None):
    """Retain original source boundaries wherever a model decision failed.

    Expand a rejected window to common endpoints so later AI cuts never
    inherit part of a rejected cue or ownership from a different source.
    ``retain(issue)`` limits which issues count as failed (default: every hard issue).
    """
    common = sorted({0, *source_boundaries} & {0, *boundaries})
    rejected = []
    for left, right in (windows(quality, boundaries) if retain is None
                        else _retained_windows(quality, boundaries, retain)):
        start = max(edge for edge in common if edge <= left)
        end = min(edge for edge in common if edge >= right)
        if rejected and start < rejected[-1][1]:
            rejected[-1] = (rejected[-1][0], max(end, rejected[-1][1]))
        else:
            rejected.append((start, end))
    result = list(boundaries)
    receipts = []
    for left, right in rejected:
        before = [edge for edge in boundaries if left < edge <= right]
        after = [edge for edge in source_boundaries if left < edge <= right]
        issues = [issue for issue in inspect(quality, boundaries) if left <= issue['start'] < right
                  and (retain is None or retain(issue))]
        retry_status = _retry_status(statuses, left, right)
        receipt = dict(content_start=left, content_end=right, origin='unresolved',
                       before=before, after=after, remaining_issues=issues,
                       reason=FALLBACK_REASONS.get(retry_status, 'retry_' + retry_status),
                       retry_status=retry_status)
        receipts.append(receipt)
        result = sorted({edge for edge in result if not left < edge <= right} | set(after))
        if record:
            record('grouping_source_range_retained', **receipt)
    return result, receipts


AI_OVERLIMIT_RETAINED = 'ai_overlimit_retained'


def retain_residual_overlimit_spans(quality, boundaries, *, record=None, statuses=None):
    """Receipts for cuttable lines the AI left over the limit; the boundaries are not touched.

    2026-12-07 (user: no local split in place of the AI's answer): the AI's
    line stands as it is and is marked for a person to confirm. Nothing here
    computes a cut.
    """
    issues = inspect(quality, boundaries)
    unsplittable = {(x['start'], x['end']) for x in unsplittable_lengths(quality, issues)}
    receipts = []
    for issue in issues:
        left, right = issue['start'], issue['end']
        if (issue['kind'] != 'length' or issue.get('reason') == 'indivisible_unit'
                or (left, right) in unsplittable or left not in {0, *boundaries} or right not in boundaries):
            continue
        retry_status = _retry_status(statuses, left, right)
        receipt = dict(content_start=left, content_end=right, origin=AI_OVERLIMIT_RETAINED,
                       requires_review=True, before=[right], after=[right],
                       reason=FALLBACK_REASONS.get(retry_status, 'retry_' + retry_status),
                       retry_status=retry_status, remaining_issues=[issue])
        receipts.append(receipt)
        if record:
            record('grouping_overlimit_retained', **receipt)
    return receipts


def is_retained_overlimit(issue, receipts):
    """True for the length issue of a line already kept for review by ``receipts``."""
    return issue['kind'] == 'length' and any(
        r.get('origin') == AI_OVERLIMIT_RETAINED and r['content_start'] == issue['start']
        and r['content_end'] == issue['end'] for r in receipts)


def annotate(cues, model_boundaries, final_boundaries, receipts, quality=None):
    cursor=0
    for cue,end in zip(cues,final_boundaries):
        overlaps=[r for r in receipts if r['content_start'] < end and cursor < r['content_end']]
        cue.grouping_origin=next((r['origin'] for r in reversed(overlaps)), 'ai_accepted')
        receipt = dict(origin=cue.grouping_origin,content_start=cursor,
            content_end=end,model_boundaries=[x for x in model_boundaries if cursor < x <= end],
            final_boundaries=[end],repairs=overlaps)
        if any(bool(r.get('requires_review')) for r in overlaps):
            receipt['requires_review'] = True
        if quality is not None and quality.intact_overhang(cursor, end):
            receipt['kept_whole'] = True            # over the limit, and every cut would break it
        # 他是不是想跟我们 (0.66 s) 叠呀: where this line was read across a breath (boundary_refine); the
        # check of the whole result reads it here, also from a cached answer.
        inside = [x-cursor for x in range(cursor+1, end)
                  if quality is not None and quality.boundary_reasons.get(x) == 'breath_inside_phrase']
        if inside:
            receipt['breaths_inside'] = inside
        # Every local move leaves a trace: a cut that is not the model's, or one of its cuts left out.
        moved = [x for x in (cursor, end) if x and x != final_boundaries[-1] and x not in model_boundaries]
        dropped = [x for x in model_boundaries if cursor < x < end]
        if (moved or dropped) and not overlaps:
            receipt['adjusted_locally'] = dict(cuts=moved, dropped=dropped)
        cue.grouping_boundary_receipt=receipt
        cursor=end


def provenance(cues, validated):
    origins={getattr(c,'grouping_origin','ai_accepted') for c in cues}
    if not validated or 'unresolved' in origins:
        return 'fallback','unresolved'
    if any(o.startswith(('local_','source_retained')) for o in origins):
        return 'mixed','local_split'
    return 'ai','ai_targeted_correction' if 'ai_targeted_correction' in origins else 'ai_accepted'
