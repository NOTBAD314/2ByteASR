"""The first word of a sentence that the recognizer left on the line before (2026-12-23).

Online recognizers cut a sentence where the speaker breathes, and the breath
often falls right after the subject: 那是我的私人信件 | 我 | 我看它掉在地上,
格林还挺有名气的 | 他 | 遇害了, 银行刚才收到的预告信就 | 就和这个长得一模一样.
Every sentence end with a gap of half a second is a fixed cut, so the line
breaker could only glue that character to the line before it.

Only the cut of an audible pause is concerned; a seam without one was never a
fixed cut and stays the line breaker's own business. Outcomes, none of which
changes a character:

``next``    the character opens the next line; the cut moves in front of it.
``tight``   like ``next``, but the next line has no room for one more character.
``either``  the grammar cannot tell a subject from an object (这件事不怪你 | 是我的错,
            他每次都秒我 | 太过分了: the tokenizer takes 怪 and 秒 for other words).
            One of the two cuts has to be there; the line breaker, which reads
            the sentence, chooses which (settle_heads).
``alone``   it belongs to neither side; it is not glued to a finished line.

The decision reads grammar, repetition and the provider's own punctuation,
never a list of characters to remove. An object (抓你, 适合他, 不是我), a final
particle, an answer (啊, 嗯, 不) and a word of two characters never move.
Whether the character was really spoken is a separate question
(recognition/tail_evidence.py); this module keeps every character.
"""
from __future__ import annotations

import re

MAX_JOIN_GAP = 1.2          # a longer silence stays a fixed cut (HARD_GAP_SECONDS)
MIN_BODY = 3                # 啊这 is one expression, not 啊 + a new sentence

PERSONAL = frozenset('我你您他她它')
DEMONSTRATIVE = frozenset('这那')
# Function words that cannot close a Chinese clause. 不 没 别 对 了 过 can.
OPENERS = frozenset('就也都才又还再但而和跟与及把被将从在因虽若并或所')
# These also close one: 还没还, 家里没人在, 你别跟. The line breaker decides.
VERB_TOO = frozenset('还在跟')
DEGREE = frozenset('很太最更挺真好')
# 谢谢你 对不起你: tagged as a name or a phrase, still followed by an object.
COURTESY = frozenset({'谢谢', '对不起', '恭喜', '感谢', '抱歉', '麻烦', '辛苦', '拜托', '求求', '祝'})
# The tokenizer files these verbs under particles and times: 我一直在等你, 你先等等我, 谢谢你们能来看我, 快点过来这.
_STRUCTURE = frozenset({'的', '地', '得', '了', '着', '过', '之', '的话', '似的', '一样', '般', '来说', '来讲', '而言', '云云', '所'})
_COMING = frozenset({'过来', '过去', '回来', '回去', '进来', '进去', '出来', '出去', '上来', '上去', '下来', '下去', '起来'})
LONG_WORD = 1.              # a last word this long was hardly spoken as the start of the next sentence
AFTER_VERB = frozenset({'一下', '一下子', '一会', '一会儿', '一次', '几次', '一眼', '一声'})
_CJK = re.compile(r'[㐀-鿿]')
_MARK = re.compile(r'[，,、；;：:。.！!？?…]')


def _tokens(text):
    from .word_tags import pos_tags
    return [(token.word, token.flag) for token in pos_tags(text)]


# 觉得他 | 他…: the pronoun opens the clause these verbs report.
REPORTING = frozenset({'说', '觉得', '感觉', '知道', '认为', '以为', '发现', '听说', '看', '想', '希望', '相信'})


def governs_object(token):
    """Whether a pronoun right after ``token`` is its object (抓｜你, 给｜他, 不是｜我)."""
    if token is None:
        return False
    word, flag = token
    from .grouping_syntax import PRONOUN_GOVERNORS
    if word in PRONOUN_GOVERNORS or word in COURTESY:
        return True
    if flag[:1] in ('v', 'p', 'c') or flag[:1] == 'u' and word not in _STRUCTURE:
        return True
    return flag[:1] == 'd' and word not in DEGREE or flag.startswith('z') and word not in DEGREE


def _punctuated_before(raw, char):
    """The provider itself wrote a mark right before the last character."""
    text = re.sub(r'[\s。.！!？?…，,、]+$', '', str(raw or ''))
    return len(text) > 1 and text[-1] == char and bool(_MARK.match(text[-2]))


def head_role(text, following, *, gap, before='', gap_before=0., raw=''):
    """'next', 'pair', 'either', 'alone' or '' (no head) for the last character of ``text``.

    ``before`` is the line in front when ``text`` is that one character only.
    """
    from .text_rules import content_exact
    content, after = content_exact(text), content_exact(following)
    if not content or not after or not _CJK.match(content[-1]):
        return ''
    single = len(content) == 1
    tokens = _tokens(content)
    word, flag = tokens[-1]
    if len(tokens) == 1 and len(word) == 2 and before and 0 <= gap <= MAX_JOIN_GAP:
        # 是个值得信赖的人 而 | 因为 | 我们离真相又近了一步, 那接下来的话 | 我们 | 打就打叶绿光束吧:
        # a row of one connective or of 我们 is the first word of what follows.
        from .ai_boundary_policy import DANGLING_CONJUNCTIONS
        opens = word in DANGLING_CONJUNCTIONS and flag[:1] == 'c' or flag[:1] == 'r' and word[0] in PERSONAL and word[1] == '们'
        first_word, first_flag = _tokens(after)[0]
        if opens and first_flag[:1] not in ('y', 'e', 'o', 'u') and not (flag[:1] == 'r' and first_word[:1] in PERSONAL):
            return 'pair'
    if len(word) != 1 or flag[:1] in ('y', 'e', 'o'):
        return ''
    if len(content) == 2 and word == '是' and tokens[0][0] in PERSONAL | {'这'} and 0 <= gap <= MAX_JOIN_GAP:
        return 'pair'                             # a row of its own: 这是 | 二次区商业百货
    if not single and len(content)-1 < MIN_BODY:
        return ''
    marked = not single and _punctuated_before(raw, word)
    if not single and word == '是' and len(content) >= MIN_BODY+2 and gap <= MAX_JOIN_GAP:
        subject, body = tokens[-2], tokens[-3] if len(tokens) > 2 else None
        # 正好有个合适的点这是 | 二次区商业百货
        if subject[0] in PERSONAL | DEMONSTRATIVE and not governs_object(body) and body[0] not in ('的', '了'):
            return 'pair'
    previous, context = tokens[-2] if len(tokens) > 1 else None, tokens[:-1]
    if previous and previous[0] in ('过', '了', '着') and previous[1][:1] == 'u' and len(tokens) > 2:
        previous = tokens[-3]                     # 采访过你 | 听起来很巧
    if previous and previous[0] in AFTER_VERB and len(tokens) > 2 and tokens[-3][1][:1] == 'v':
        return ''                                 # 我找一下你 | 等下去找你
    if single and before:
        tail = _tokens(content_exact(before)) if content_exact(before) else []
        closed = bool(re.search(r'[。.！!？?…]\s*$', before))
        context = tail if not closed and gap_before < .3 else []
        previous = context[-1] if context else None
    first_word, first_flag = _tokens(after)[0]
    repeated = after[0] == word
    close = gap <= MAX_JOIN_GAP
    if (word in PERSONAL | DEMONSTRATIVE and governs_object(previous) and not marked
            and not (repeated and previous[0] in REPORTING)):
        return ''
    if word in PERSONAL:
        if first_word[:1] in PERSONAL and not repeated:
            return 'alone' if single else ''        # 她 | 你想买花吗: two different subjects
        # 丹尼尔伯登 | 你 | 你还有你们…: a row of its own that the next row says again is no object.
        open_question = may_be_object(context) and not marked and not (single and repeated)
        return ('either' if open_question else 'next') if close else 'alone' if single else ''
    if word in DEMONSTRATIVE:
        if close and (repeated or first_flag[:1] in ('v', 'd', 'p') or first_word[:1] == '是'):
            described = previous is not None and re.match('[很太真挺好更最]', previous[0])     # 很漂亮 | 这
            return 'either' if may_be_object(context) and not described and not marked else 'next'
        return 'alone' if single or marked else ''
    if word in OPENERS and close and first_flag[:1] not in ('y', 'e', 'o', 'u'):
        return 'either' if word in VERB_TOO and not marked and previous is not None and previous[0] != '的' else 'next'
    if single and close and before and flag[:1] in ('r', 'p', 'c', 'd') and not governs_object(previous):
        # 我这边的信息吧 | 边 | 在外面调查的时候. No list of characters: a row of one pronoun,
        # preposition, conjunction or adverb says nothing by itself, so it is the first word
        # of what follows and never the last word of the finished line before it.
        from .grouping_quality import is_reply
        if is_reply(content) or first_flag[:1] in ('y', 'e', 'o', 'u'):
            return ''
        if flag[:1] == 'd' and not repeated and first_flag[:1] not in ('v', 'a', 'p', 'd', 'l', 'i'):
            return 'alone'                          # 这是你故意为之吗 | 不 | 只是巧合: an answer
        if flag[:1] == 'r' and first_word[:1] in PERSONAL and not repeated:
            return 'alone'
        return 'next'
    return ''


def may_be_object(before):
    """Whether a pronoun behind the tokens ``before`` can be their object.

    怪, 秒, 奶 and 崇拜 come out of the tokenizer as nouns and measure words, so a
    content word leaves the question open. A real noun shows itself by what it
    hangs on (的私人信件 | 我, 个好消息 | 那, 那个朋友 | 他); 有名气的 | 他 and
    好吧 | 我 are finished clauses.
    """
    before = list(before)
    if len(before) > 1 and before[-1][0] in ('了', '过', '着') and before[-1][1][:1] == 'u':
        before.pop()                              # 他刚刚秒了我
    if not before:
        return False
    word, flag = before[-1]
    if word in _COMING:
        return True
    if word == '的' or not (flag[:1] in tuple('nvaizlbxqm') or flag == 'eng'):
        return False
    if flag[:1] != 'n':
        return True
    if len(word) == 1 and (len(before) == 1 or before[-2][1][:1] != 'n'):
        return True                               # one character says little: 秒, 奶 and 怪 are verbs as well
    while len(before) > 1 and before[-1][1][:1] == 'n':
        before.pop()                              # 黄金 果, 神探 阁下
    head, tag = before[-1]
    return not (head == '的' or tag[:1] in ('q', 'm') or tag[:1] == 'n' or head in _POINTING)


_POINTING = frozenset({'这个', '那个', '这些', '那些', '这种', '那种', '哪个', '每个', '某个', '这位', '那位'})


def head_front(edge, role):
    """The cut in front of the head that ends at ``edge``."""
    return edge-(2 if role == 'pair' else 1)


def sentence_heads(segments):
    """{cut after the head: 'next' | 'pair' | 'tight' | 'either' | 'alone'} in content offsets of the joined segments.

    'pair' is a two-character head (这是), joined to the next line like 'next'.
    """
    from .language_rules import active_task_language
    if len(segments) < 2 or active_task_language() != 'zh':
        return {}
    from .text_rules import content_exact, display_length
    found, cursor = {}, 0
    doubtful = {id(row) for row, _item in words_to_hear(segments)}
    for position, (row, following) in enumerate(zip(segments, segments[1:])):
        cursor += display_length(row.text)
        if id(row) in doubtful or last_word_seconds(row) > LONG_WORD:
            continue
        if ((row.speaker or 'S00') != (following.speaker or 'S00') or following.start < row.end-.001
                or getattr(row, 'timing_locked', False) or getattr(following, 'timing_locked', False)
                or getattr(row, 'overlapping_speaker_conflict', False)
                or getattr(following, 'overlapping_speaker_conflict', False)):
            continue
        arbitration, next_arbitration = (getattr(r, 'caption_arbitration', None) or {} for r in (row, following))
        if arbitration.get('protected_end') or next_arbitration.get('protected_start'):
            continue
        ahead = segments[position-1] if position else None
        same = ahead is not None and (ahead.speaker or 'S00') == (row.speaker or 'S00')
        role = head_role(row.text, following.text, gap=following.start-row.end,
                         before=ahead.text if same else '', gap_before=row.start-ahead.end if same else 9.,
                         raw=(arbitration.get('provider_source') or {}).get('raw_sentence_text') or '')
        if role in ('next', 'pair'):
            role = _room(row, following, role)
        if role and (cursor > 1 or role != 'alone'):
            found[cursor] = role
    return found


def last_word_seconds(row):
    from .text_rules import content_exact
    words = ((getattr(row, 'caption_arbitration', None) or {}).get('provider_source') or {}).get('valid_word_times') or ()
    last = words[-1] if words else row.words[-1] if getattr(row, 'words', None) else None
    if last is None:
        return 0.
    text, start, end = ((last.get('text'), last.get('start'), last.get('end')) if isinstance(last, dict)
                        else (last.text, last.start, last.end))
    if content_exact(text or '') != content_exact(row.text)[-1:]:
        return 0.
    return float(end)-float(start) if isinstance(start, (int, float)) and isinstance(end, (int, float)) else 0.


def words_to_hear(segments):
    """[(row, finding)]: rows whose last word is listed for a person to hear (recognition/tail_evidence.py).

    Such a word may never have been spoken. It stays at the end of the row it was
    written in; as the first word of the next line it would read as real and
    start that line seconds early.
    """
    from ..recognition.run_context import get_runtime_context
    from .text_rules import content_exact
    listed = [x for x in (get_runtime_context().speech_coverage or {}).get('final_words') or ()
              if isinstance(x, dict) and x.get('action') == 'review' and x.get('suffix')]
    found = []
    for item in listed:
        low, high = float(item['start']), float(item['end'])
        for row in segments:
            if (row.start-.05 <= low < row.end+.05 and abs(row.end-high) <= .3
                    and content_exact(row.text).endswith(content_exact(item['suffix']))):
                found.append((row, item))
                break
    return found


def name_heard_lines(cues):
    """The mark of a doubtful last word names the finished line that holds the word.

    It was written with the recognizer's row; once the lines are cut and numbered
    no line has that text and that start, and the mark was filed as history.
    """
    from ..recognition.run_context import get_runtime_context
    from .text_rules import content_exact
    context = get_runtime_context()
    marks = [x for x in context.review_items or () if x.get('category') == '句尾待试听' and x.get('cue_id') is None]
    for item in (context.speech_coverage or {}).get('final_words') or () if marks else ():
        if not isinstance(item, dict) or item.get('action') not in ('review', 'voice') or not item.get('suffix'):
            continue
        word, low, high = content_exact(item['suffix']), float(item['start']), float(item['end'])
        mark = next((x for x in marks if abs(x['timestamp']-max(0., low)) < .001
                     and f"「{item['suffix']}」" in str(x.get('detail'))), None)
        holding = [cue for cue in cues if word in content_exact(cue.text) and cue.start < high and cue.end > low-.5]
        if mark is None or not holding:
            continue
        cue = max(holding, key=lambda c: (content_exact(c.text).endswith(word), min(c.end, high)-max(c.start, low)))
        mark.update(cue_id=cue.cue_id, text=cue.text)


def _room(row, following, role):
    """Joining the head must not push a good line over a limit."""
    from .grouping_quality import limits
    from .text_rules import display_length
    limit, seconds = limits()[:2]
    size = display_length(following.text)
    per_character = (row.end-row.start)/max(1, display_length(row.text))
    # A longer row is divided anyway; the head only lengthens its first line.
    if size <= limit and following.end-row.end+per_character > seconds >= following.end-following.start:
        return ''
    if size <= limit < size+(2 if role == 'pair' else 1):
        return 'tight' if role == 'next' else ''
    return role


# Words that need the next one. 可以, 会, 想, 是 and 我们 end a spoken sentence just as well.
_WAITING = frozenset({'一个', '这个', '那个', '这种', '那种', '有点', '应该', '能', '要', '所', '边', '只是', '就是', '不可能', '一定'})


def waits_for_more(text, following):
    """The line stops on a word that needs the next one (根据, 因为, 只是一个, 我觉得明天可以)."""
    from .language_rules import active_task_language
    from .text_rules import content_exact
    content, after = content_exact(text), content_exact(following)
    if active_task_language() != 'zh' or not content or not after:
        return False
    word, flag = _tokens(content)[-1]
    if content == word and flag[:1] not in ('p', 'c') or after.startswith(word):
        return False                    # a whole line of its own (那个…), or a restart (那个 | 那个衣服)
    return (word in _WAITING or flag[:1] in ('p', 'c')) and word not in ('对', '不是', '既然如此', '的话')


def split_at_pauses(rows, *, max_cues, max_chars):
    """Request batches that end where the speaker does.

    Every fortieth row used to be a seam: 8 of the reported hour's 24 seams
    stood inside a sentence (因为 | 我们离真相又近了一步), and no later step can
    join two batches. The seam now moves back to the clearest break among the
    last fifth of a full batch; limits stay as they were.
    """
    from .correction import split_items_for_api
    rows, batches = list(rows), []
    while rows:
        full = len(split_items_for_api(rows, max_cues=max_cues, max_chars=max_chars)[0])
        if full < len(rows) and full >= 10:
            full = max(range(full-full//5, full+1), key=lambda at: (_seam(rows, at), at))
        batches.append(rows[:full])
        rows = rows[full:]
    return batches


def _seam(rows, at):
    from .text_rules import content_exact
    left, right = rows[at-1], rows[at]
    gap = max(0., min(2., float(right.start)-float(left.end)))
    if (left.speaker or 'S00') != (right.speaker or 'S00'):
        return round(gap+1., 1)
    text, following = content_exact(left.text), content_exact(right.text)
    raw = str(((getattr(left, 'caption_arbitration', None) or {}).get('provider_source') or {}).get('raw_sentence_text') or left.text)
    score = gap+(.6 if raw.rstrip()[-1:] in '。！？!?…' and raw.strip() else 0.)
    if not text or not following:
        return round(score, 1)
    word, flag = _tokens(text)[-1]
    if (head_role(left.text, right.text, gap=min(gap, 1.)) or flag[:1] in ('c', 'p', 'd') or word in REPORTING
            or len(text) <= 2 or following[0] in '的了吗呢吧啊地得'):
        score -= 1.5
    return round(score, 1)


def move_required(required, heads, *, fixed=(), undecided=False):
    """Required cuts with each head's cut moved in front of it; ``fixed`` cuts never move.

    ``undecided``: leave out both cuts of an 'either' head for settle_heads().
    """
    result = set(required)
    for edge, role in heads.items():
        if edge in fixed:
            continue
        if role in ('either', 'tight') and undecided:
            result.discard(edge)
            continue
        if role == 'either':
            continue                              # nobody reads the sentence here: the heard pause stands
        front = head_front(edge, role)
        if role != 'alone':
            result.discard(edge)
        if front > 0 and heads.get(front, 'alone') == 'alone':     # 我 | 我 | 还要…: one new sentence
            result.add(front)
    return result


def settle_heads(quality, cuts):
    """The line breaker's choice for every 'either' head becomes that pause's fixed cut.

    A head at a seam without a pause (loose_heads) only follows its sentence when
    the line breaker did cut there: 好消息那 | 是几年前 moves, 昨天晚上他也没有来 stays whole.
    """
    from .ai_boundary_policy import length_cost
    quality.offered_pauses = set()                # read and decided
    result, chosen, apart = set(cuts), {}, set()
    # 一定很漂亮 | 这: the doubtful word stays with the row it was written in.
    result -= {edge-1 for edge in getattr(quality, 'doubtful_ends', ())}-quality.required
    for edge, front in getattr(quality, 'loose_heads', {}).items():
        if edge in result:
            end = min((x for x in result if x > edge), default=quality.total)
            # 这就怪了 | 因为 | 第二封警方作为证物收起来的预告信: two characters more must still fit.
            if ((front not in result or edge-front > 1) and length_cost(quality, front, end) > quality.max_chars
                    and not quality.intact_overhang(front, end)):
                # 丹尼尔伯登 | 你 | 你还有你们给我拦住所有人一步都不许退: a recognizer row that is the first
                # word of the next sentence and has no room there still leaves the finished line before it.
                if front not in result and (front, edge) in quality.source_ranges and front not in quality.forbidden:
                    result.add(front)
                    apart.add(front)
                    quality.awkward.discard(front)
                    quality.boundary_reasons[front] = 'sentence_head'
                continue
            chosen[edge] = front
            result.discard(edge)
            result.add(front)
            quality.forbidden.discard(front)
            quality.awkward.discard(front)
            quality.boundary_reasons[front] = 'sentence_head'
        quality.forbidden.add(edge)
        quality.sentence_heads[edge] = 'next'
        quality.boundary_reasons[edge] = 'sentence_head_joins_next'
    quality.loose_heads = {}
    for edge, front in getattr(quality, 'undecided_heads', {}).items():
        first, other = (edge, front) if edge in quality.object_heads else (front, edge)
        kept = other if other in result and first not in result else first
        chosen[edge] = kept
        result.discard(edge)
        result.add(kept)
        quality.required.discard(edge)
        quality.required.add(kept)
        quality.forbidden.discard(kept)
        quality.awkward.discard(kept)
        quality.boundary_reasons[kept] = 'source_silence' if kept == edge else 'sentence_head'
        if kept == front:
            quality.forbidden.add(edge)
            quality.sentence_heads[edge] = 'next'
            quality.boundary_reasons[edge] = 'sentence_head_joins_next'
    quality.undecided_heads = {}
    # Only what was just decided changes: the model's own domain is wider than
    # "everything not forbidden", and narrowing it back refused its good lines.
    joined = {edge for edge, front in chosen.items() if front != edge}
    quality.allowed = sorted((set(quality.allowed) | set(chosen.values()) | apart) - joined)
    return sorted(result), chosen


def spaced_restarts(segments):
    """A restarted first word keeps its audible pause as a space: 我 我看它掉在地上."""
    import copy
    from .text_rules import content_exact, display_length
    heads = sentence_heads(segments)
    result, cursor = list(segments), 0
    for index, row in enumerate(segments):
        cursor += display_length(row.text)
        if (heads.get(cursor, 'alone') != 'alone' and row.text and not row.text[-1].isspace()
                and content_exact(segments[index+1].text)[:1] == content_exact(row.text)[-1:]):
            spaced = copy.copy(row)
            spaced.text = row.text+' '
            if getattr(row, 'final_text', None) == row.text:
                spaced.final_text = spaced.text
            result[index] = spaced
    return result


__all__ = ['governs_object', 'head_front', 'head_role', 'move_required', 'name_heard_lines', 'sentence_heads', 'settle_heads',
           'spaced_restarts', 'may_be_object', 'split_at_pauses', 'words_to_hear']
