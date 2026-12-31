"""Where a sentence ends, for the final mark of 添加标点 (GitHub #27, 2026-12-23).

A line break is not the end of a sentence: 今天我们来看一下 | 这个游戏的新角色 | 到底值不值得抽
is one sentence on three captions and gets one 。, not three. The decision reads, in
this order: words that never close a sentence (…んで, 因为…), the punctuation the
recognizer itself wrote there, then the pause, the speaker and how the next caption starts.

Only the *absence* of the automatic mark is decided here. Marks in the manuscript stay,
the manuscript is not rewritten, and a caption whose mark the user deleted or typed back
keeps that choice (``punctuation_style.NO_END_MARK_KEY``).
"""
from __future__ import annotations

import re
from collections.abc import Mapping

from .punctuation_style import CLOSERS, NO_END_MARK_KEY, SENTENCE_MARKS, text_language

AUTO = 'auto'                 # the flag's value when the program decided it, not the user
PAUSE_MS = 600                # a longer silence ends a sentence unless the words say otherwise
OVERLAP_MS = 300              # captions of one speaker overlapping more than this are not one line of speech

# ---------------------------------------------------------------- Chinese
_ZH_NEVER_LAST = re.compile(
    r'(?:以及|並且|并且|而且|或者|還有|还有|因为|因為|所以|因此|但是|可是|然而|如果|假如|要是|虽然|雖然|尽管|儘管|即使'
    r'|既然|除非|只要|不仅|不僅|不但|不管|无论|無論|为了|為了|关于|關於|对于|對於|根据|根據|按照|随着|隨著|比如|例如|包括'
    r'|的时候|的時候|的话|的話|(?<![总總暖平温溫柔饱飽缓緩共随隨])和|(?<![参參给給])与|(?<![高脚腳])跟)$')
_ZH_LEADS = re.compile(r'(?:如果|假如|要是|只要|除非|一旦|因为|因為|既然|虽然|雖然|即使|尽管|儘管|不管|无论|無論)')
_ZH_CARRY = re.compile(r'(?:就|才|那麼|那么|否則|否则|所以|因此|但|可是|仍然|還是|还是|卻|却|也|都)')
# A clause that starts with one of these begins something new, unless the line before still waits for it.
_ZH_NEW = re.compile(
    r'(?:不过|不過|但|可是|然而|总之|總之|另外|接下来|接下來|首先|其次|最后|最後|好了|好的|好[，, ]|对了|對了|是的|嗯|哦|啊|哎|诶|誒'
    r'|那么|那麼|我|咱|你|您|他|她|它|大家|今天|明天|昨天|现在|現在|刚才|剛才|其实|其實|当然|當然|毕竟|畢竟|谢谢|謝謝|再见|再見'
    r'|这就|這就|这是|這是|这不|這不|这样|這樣)')
_ZH_WAITS = re.compile(
    r'(?:觉得|覺得|认为|認為|以为|以為|(?<!不)知道|说|說|想|看到|看见|看見|发现|發現|希望|相信|记得|記得|告诉|告訴|听说|聽說|感觉|感覺'
    r'|一下|看看|说说|說說|聊聊|讲讲|講講|是|的|地|得|给|給|让|讓|叫|把|被|在|对|對|从|從|向|往|比|为|為|到|以|像|这|這|那|个|個|一'
    r'|很|也|都|还|還|就|才|又|再|不|没|沒|会|會|能|可以|要|应该|應該|可能|然后|然後|其实|其實|不过|不過|除了|只有|跟|和|与|與)$')
_ZH_FINAL = re.compile(r'(?:[吧吗嗎呗唄啦喽囉哟喲喔噢耶哇咯]|[太好行算够夠完对對来來走赢贏死没沒].{0,3}了|(?:大家|你|您|早上|晚上|下午)好'
                       r'|谢谢(?:你|大家)?|謝謝(?:你|大家)?|再见|再見|拜拜|没错|沒錯|是的|好的|不客气|对不起|對不起)$')
_ZH_SOFT = re.compile(r'[呢啊呀嘛哦]$')         # closes a sentence, or only its topic: 这个呢 | 其实…
_ZH_TOPIC = re.compile(r'^(?:这|這|那|然后|然後|所以|其实|其實|因为|因為|但是|就是|我|你|他|她|它).{0,3}[呢啊呀嘛哦]$')
_ZH_SOUND = re.compile(r'^[哈呵嘿嘻嗯哦啊噢欸诶誒呃哇唉哎]{2,}$')

# ---------------------------------------------------------------- Japanese
_JA_NEVER_LAST = re.compile(r'(?:んで|ので|けど|けれど(?:も)?|であり|たら|なら|ながら|および|または)$')
_JA_LAST_AFTER_ALL = re.compile(r'(?:^|[、。\s])(?:なんで|さよ(?:う)?なら)$')
_JA_FINAL = re.compile(r'(?:です|ます|ました|ません|でした|ましょう|ください|でしょう?|だろう?|じゃん|かな|かも|っす|[よねぞぜわか])$')
_JA_PLAIN = re.compile(r'(?:た|だ|る|い|う|く|す|つ|ぬ|ぶ|む|ぐ|な|さ|ん|の)$')
_JA_CARRY = re.compile(r'^(?:けど|けれど|って|ので|のに|のは|のが|のを|とか|という|と思|と言|といっ|を|んだ|んです|です|ます|ました|でした|だった|だろう)')
_JA_NEW = re.compile(
    r'^(?:でも|だから|ただし|ただ|それ|これ|あれ|あの|その|この|で[、 　]|じゃあ?|あと|そして|しかし|なので|俺|私|僕|お前|あなた|みんな'
    r'|今|次|さあ|よし|はい|うん|いや|いいえ|まあ|え[、っー 　]|あ[、っー 　]|そう|なるほど|ありがと)')
_JA_WORD = re.compile(r'^(?:[ァ-ヶー・]{1,10}|[一-龥々]{1,4})$')     # a name or a noun on its own: ホンライブ
_JA_ECHO = re.compile(r'^(.{1,3})\1+$')                              # どれどれ, はいはい
_JA_SOUND = re.compile(r'^[あえおうんぁぇぉぅ]+[ーっ]*$')

# ---------------------------------------------------------------- spaced Latin text
_LATIN_NEVER_LAST = re.compile(r'\b(?:and|or|because|the|a|an|of)$', re.IGNORECASE)
_LATIN_WAITS = re.compile(r'\b(?:and|or|because|but|the|a|an|to|of|in|on|at|for|with|from|if|that|my|your|his|her|our|their)$',
                          re.IGNORECASE)


def _never_last(text, language):
    """The words themselves say that more follows, whatever the pause."""
    if language == 'ja':
        return bool(_JA_NEVER_LAST.search(text)) and not _JA_LAST_AFTER_ALL.search(text)
    if language == 'zh':
        return bool(_ZH_NEVER_LAST.search(text))
    return bool(_LATIN_NEVER_LAST.search(text))


def _not_a_sentence(text, language):
    """A name, a noun or a sound alone on a caption (ホンライブ, どれどれ): no 。 of its own."""
    words = re.sub(r'[ 　]', '', text)
    if language == 'ja':
        return bool(_JA_WORD.match(words) or _JA_SOUND.match(words) or len(words) <= 8 and _JA_ECHO.match(words))
    return language == 'zh' and bool(_ZH_SOUND.match(words))


def _goes_on(text, following, language):
    """One speaker, no real pause: does ``following`` carry on the sentence of ``text``?"""
    if language == 'zh':
        clause = re.split(r'[ 　。！？.!?…｡，,；;]', text)[-1] or text
        lead = _ZH_LEADS.search(clause)
        if lead and not _ZH_CARRY.search(clause[lead.end():]):
            return True
        if _ZH_TOPIC.match(clause):
            return True
        if _ZH_FINAL.search(clause) or _ZH_SOFT.search(clause):
            return False
        return not _ZH_NEW.match(following) or bool(_ZH_WAITS.search(clause))
    if language == 'ja':
        if _JA_CARRY.match(following):
            return True
        if _JA_FINAL.search(text):
            return False
        if _JA_PLAIN.search(text):
            # 昨日買った | ゲーム: a plain form in front of a noun describes it.
            return not _JA_NEW.match(following) and bool(re.match(r'[ァ-ヶ一-龥々A-Za-z0-9]', following))
        return True
    return following[:1].islower() or bool(_LATIN_WAITS.search(text))


def unfinished_rows(rows, *, language='') -> frozenset[int]:
    """Indices of ``(start_ms, end_ms, text, speaker, heard)`` rows that end inside a sentence.

    ``heard`` is what the recognizer wrote after the caption's last word: 'end' for a
    sentence mark, 'open' for a comma or for nothing inside its sentence, '' when unknown."""
    hint = str(language or '').lower().replace('_', '-').split('-')[0]
    order = sorted(range(len(rows)), key=lambda i: (rows[i][0], rows[i][1], i))
    following = {}
    last = {}
    for index in order:
        speaker = str(rows[index][3] or '')
        if speaker in last:
            following[last[speaker]] = index
        last[speaker] = index
    result = set()
    for index in order:
        _start, end, text, _speaker, heard = rows[index]
        text = str(text or '').strip()
        if not text or text[-1] in SENTENCE_MARKS or text[-1] in CLOSERS:
            continue
        own = text_language(text, hint)
        if own == 'ko':
            continue
        if _never_last(text, own) or _not_a_sentence(text, own) or heard == 'open':
            result.add(index)
            continue
        after = following.get(index)
        if heard == 'end' or after is None:
            continue
        next_text = str(rows[after][2] or '').strip()
        if not next_text or not -OVERLAP_MS <= rows[after][0] - end < PAUSE_MS:
            continue
        other = text_language(next_text, hint)
        if own != other:
            if 'en' not in (own, other) or 'ko' in (own, other):
                continue
            own = other if own == 'en' else own     # 我们用 | OpenAI 的模型 reads as Chinese
        if _goes_on(text, next_text, own):
            result.add(index)
    return frozenset(result)


def _plain(value) -> dict:
    """A caption's JSON field as a dict; render copies hold frozen ones."""
    if isinstance(value, Mapping):
        return dict(value)
    from ..projects.studio_revisions import FrozenMap, thaw_json
    return thaw_json(value) if isinstance(value, FrozenMap) else {}


def _measured_end(cue, transform):
    """Where the caption's speech ended: the shown end is moved to the next caption to avoid blinking."""
    handoff = transform.get('display_handoff')
    if isinstance(handoff, Mapping):
        shown, base = handoff.get('display_interval_ms') or (), handoff.get('base_display_interval_ms') or ()
        if len(shown) == 2 and len(base) == 2 and int(shown[1]) == int(cue.end_ms):
            return min(int(cue.end_ms), int(base[1]))
    return int(cue.end_ms)


def runtime_rows(cues):
    """Rows of recognition output cues (seconds, no evidence of the recognizer's own marks)."""
    return [(round(float(cue.start) * 1000), round(float(cue.end) * 1000), cue.text, cue.speaker, '') for cue in cues]


def project_rows(project, cues=None):
    from ..projects.document_read import read_cues
    cues = list(read_cues(project) if cues is None else cues)
    heard = heard_marks(project, cues)
    rows = []
    for cue in cues:
        rows.append((int(cue.start_ms), _measured_end(cue, _plain(cue.transform)), cue.text, cue.speaker_id, heard.get(cue.id, '')))
    return cues, rows


def heard_marks(project, cues) -> dict:
    """{caption id: 'end' | 'open'} from the recognizer's own punctuation, which the subtitle cleanup dropped.

    A caption that was edited or moved off its source text has no entry."""
    from subtitle_core import content_exact     # not text_rules: asked first in a session, that one cannot load
    from ..projects.document_read import read_fields
    metadata = read_fields(project, 'generation_metadata')
    spans = (metadata.get('segmentation_source_spans') or {}).get('cues') if isinstance(metadata, Mapping) else None
    evidence = getattr(project, 'asr_evidence', None)
    if not spans or not evidence:
        return {}
    sources, result = {}, {}

    def source(key):
        if key not in sources:
            row = evidence.get('segment:' + key) or {}
            text = str(row.get('text') or '')
            raw = str(((row.get('caption_arbitration') or {}).get('provider_source') or {}).get('raw_sentence_text') or '')
            marks = _marks_after(raw) if raw and content_exact(raw) == content_exact(text) else None
            sources[key] = (text, marks)
        return sources[key]

    writes_marks = None
    for cue in cues:
        parts = (spans.get(cue.id) or {}).get('parts') or ()
        if not parts or not isinstance(parts[-1], Mapping):
            continue
        part = parts[-1]
        try:
            text, marks = source(str(part.get('source_id')))
            end = int(part.get('char_end'))
        except (TypeError, ValueError):
            continue
        said, own = content_exact(text[:end]), content_exact(cue.text)
        if marks is None or not said or not own or said[-1] != own[-1]:
            continue
        mark = marks.get(len(said), '')
        if any(char in '。！？!?…｡' for char in mark) or mark.startswith('.'):
            result[cue.id] = 'end'
        elif any(char in '，、,；;：:' for char in mark):
            result[cue.id] = 'open'
        elif len(said) < len(content_exact(text)):
            if writes_marks is None:
                writes_marks = _writes_marks(evidence)
            if writes_marks:
                result[cue.id] = 'open'
    return result


def _marks_after(raw) -> dict:
    """{number of spoken characters: the marks written after them} of one recognized sentence."""
    from subtitle_core import content_exact
    found, count = {}, 0
    for char in raw:
        if content_exact(char):
            count += 1
        elif not char.isspace():
            found[count] = found.get(count, '') + char
    return found


def _writes_marks(evidence) -> bool:
    """Whether this recognizer punctuates at all: silence from one that never does says nothing."""
    seen = written = 0
    for key, row in evidence.items():
        if not str(key).startswith('segment:') or not isinstance(row, Mapping):
            continue
        raw = str(((row.get('caption_arbitration') or {}).get('provider_source') or {}).get('raw_sentence_text') or '')
        if len(raw) < 6:
            continue
        seen += 1
        written += any(char in '，。、！？；,.!?;' for char in raw)
        if seen >= 200:
            break
    return seen > 0 and written * 2 >= seen


def automatic_end_marks(project, cues=None) -> dict:
    """{caption id: new ``appearance_override``} where the automatic decision changed.

    ``True`` (deleted by the user, or an older recognition) and ``False`` (typed back by
    the user) are the user's words; only a missing or automatic value is decided again."""
    from .punctuation_style import _language_hint
    cues, rows = project_rows(project, cues)
    unfinished = unfinished_rows(rows, language=_language_hint(project))
    changes = {}
    for index, cue in enumerate(cues):
        override = _plain(cue.appearance_override)
        flag = override.get(NO_END_MARK_KEY)
        if flag not in (None, AUTO):
            continue
        if index in unfinished and flag is None:
            changes[cue.id] = {**override, NO_END_MARK_KEY: AUTO}
        elif index not in unfinished and flag == AUTO:
            changes[cue.id] = {key: value for key, value in override.items() if key != NO_END_MARK_KEY}
    return changes


def split_end_mark(override, left, right, *, language='') -> dict:
    """The left half's override after a caption was cut in two; the right half keeps the caption's own flag."""
    override = {key: value for key, value in (override or {}).items() if key != NO_END_MARK_KEY}
    if unfinished_rows([(0, 1, left, '', ''), (1, 2, right, '', '')], language=language) & {0}:
        override[NO_END_MARK_KEY] = AUTO
    return override


def merged_end_mark(override, last) -> dict:
    """A merged caption ends where its last caption ended."""
    override = {key: value for key, value in (override or {}).items() if key != NO_END_MARK_KEY}
    if NO_END_MARK_KEY in (last or {}):
        override[NO_END_MARK_KEY] = last[NO_END_MARK_KEY]
    return override


__all__ = ['AUTO', 'automatic_end_marks', 'heard_marks', 'merged_end_mark', 'project_rows', 'runtime_rows',
           'split_end_mark', 'unfinished_rows']
