"""Decisions of 智能听校 (the listen check): one record, one undo step, one place that learns.

A decision is a plain record (``make_record``) that says which caption, what the text was, what
it becomes, when in the recognised sound, what the user meant (edit intent) and whether it may
be learned from. ``apply`` checks that the caption is still the one the record saw and is not
locked, then makes the text change, the saved decision and the learning call in ONE undo step
through the workbench's own commands; undo takes all three back. ``to_document_command`` is the
same record as the plain dict a document core written in another language has to apply
(``apply_listen_decision``).

Never learned: 剪辑需要, 不确定, 跳过. Their text edit carries ``MutationOrigin.LISTEN_CHECK``
like every other decision made here, an origin the automatic 兔白记忆 observer and the glossary
learner do not read, so nothing is learned twice or by guessing.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import SimpleNamespace

from PySide6.QtGui import QUndoCommand

from .studio_commands import MutationOrigin

DECISIONS_KEY = 'current_issue_decisions'       # subtitle_rules.current_issues.DECISIONS
SCHEMA_VERSION = 1

EDIT_INTENTS = ('ASR_INSERTION', 'ASR_DELETION', 'ASR_SUBSTITUTION', 'ASR_CORRECT_KEEP', 'SEGMENTATION',
                'WORD_BOUNDARY', 'TERMINOLOGY', 'NUMBER_FORMAT', 'PUNCTUATION', 'SPEAKER_ASSIGNMENT',
                'CREATIVE_EDIT', 'RIPPLE_EDIT', 'CONTENT_REMOVAL', 'UNKNOWN', 'SKIPPED')
DECISIONS = ('confirm_extra', 'keep_spoken', 'correct', 'move_prev', 'move_next', 'editing_choice', 'unsure', 'skip')
LABELS = {'confirm_extra': '确认多字，删除', 'keep_spoken': '确实有说，保留', 'correct': '识别错误，修改',
          'move_prev': '移至前一句', 'move_next': '移至后一句', 'editing_choice': '剪辑需要',
          'unsure': '不确定', 'skip': '跳过'}
INTENT_LABELS = {
    'ASR_INSERTION': '没说，识别多写了', 'ASR_DELETION': '说了，识别漏了', 'ASR_SUBSTITUTION': '说的是另一个字',
    'ASR_CORRECT_KEEP': '确实说了', 'SEGMENTATION': '断句', 'WORD_BOUNDARY': '字归哪一句', 'TERMINOLOGY': '术语写法',
    'NUMBER_FORMAT': '数字写法', 'PUNCTUATION': '标点', 'SPEAKER_ASSIGNMENT': '说话人', 'CREATIVE_EDIT': '剪辑改写',
    'RIPPLE_EDIT': '剪辑', 'CONTENT_REMOVAL': '删内容', 'UNKNOWN': '不确定', 'SKIPPED': '跳过'}
# What may be learned, and as what. Everything not named here is never a sample.
_SCOPES = {
    'ASR_INSERTION': dict(acoustic=True, text=True), 'ASR_DELETION': dict(acoustic=True, text=True),
    'ASR_SUBSTITUTION': dict(acoustic=True, text=True), 'ASR_CORRECT_KEEP': dict(acoustic=True, text=True, protect=True),
    'WORD_BOUNDARY': dict(acoustic=False, boundary=True), 'SEGMENTATION': dict(acoustic=False, boundary=True),
    'TERMINOLOGY': dict(acoustic=False, term=True), 'NUMBER_FORMAT': dict(acoustic=False, format=True),
    'PUNCTUATION': dict(acoustic=False, punctuation=True)}
_NEVER = {'editing_choice': '剪辑需要的改动不学习', 'unsure': '不确定的不学习', 'skip': '跳过的不学习'}
_PAUSE_MARKS = ' ，,、'
_FILLERS = frozenset('呃嗯额唔啊哦噢呀吧呢嘛哈诶欸唉')
_MIN_CUE_MS = 50


class DecisionRefused(RuntimeError):
    """This decision cannot be made here; ``str()`` is one plain sentence for the user."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass
class ListenResult:
    ok: bool
    code: str                    # applied | locked | stale | missing | invalid | failed
    message: str = ''
    record: dict | None = None
    learned: dict = field(default_factory=dict)
    boundary_moved: bool = False
    command: object = None       # a bare project gets the step back here; ``command.undo()`` reverts it

    def __bool__(self):
        return self.ok


def text_sha1(text):
    return hashlib.sha1(str(text or '').encode('utf-8')).hexdigest()


def _content(text):
    return ''.join(c for c in str(text or '') if c.isalnum())


def _project_of(target):
    project = getattr(target, 'project', None)
    return (project, target) if project is not None and hasattr(target, 'undo_stack') else (target, None)


def _cue(project, cue_id):
    if not cue_id:
        return None
    runtime = vars(project).get('_studio_state_runtime')
    index = getattr(runtime, 'cue_by_id', None)
    if index:
        found = index.get(str(cue_id))
        if found is not None:
            return found
    try:
        from ..projects.document_read import read_cue_by_id
        return read_cue_by_id(project, str(cue_id))
    except Exception:
        return next((cue for cue in project.cues if cue.id == str(cue_id)), None)


def cue_of(project, cue_id):
    """The caption as ``apply`` will read it, or None."""
    return _cue(project, cue_id)


def project_revision(project):
    try:
        from ..projects.studio_runtime_state import state_for
        return int(state_for(project).revision)
    except Exception:
        return None


def _rust_source(project, session):
    from copy import deepcopy
    return dict(head=session.head, rust_revision=session.client.revision,
                delivery_scope=getattr(session, 'delivery_scope', project.project_id),
                project_id=project.project_id, media_path=str(project.media.path),
                media_identity=deepcopy(learning_context(project).get('media_identity')))


# ---------------------------------------------------------------- intent

_NUMBER = re.compile(r'\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万亿]+')


def _number_key(text):
    """The text with every number, written in digits or in Chinese numerals, as its value."""
    try:
        from ..subtitle_rules.number_fidelity import integer_value as chinese_numeral_value
    except Exception:
        return None
    parts, last, numbers = [], 0, 0
    for match in _NUMBER.finditer(text):
        token = match.group(0)
        value = (token.lstrip('0') or '0') if token[0].isdigit() else chinese_numeral_value(token)
        parts.append(text[last:match.start()])
        if value is None:
            parts.append(token)
        else:
            numbers += 1
            parts.append(('number', str(value)))
        last = match.end()
    parts.append(text[last:])
    return parts if numbers else None


def _numbers_equal(a, b):
    left, right = _number_key(a), _number_key(b)
    return left is not None and left == right


def _sound(text):
    try:
        from ..subtitle_rules.text_similarity import phonetic_text
        return str(phonetic_text(_content(text))).split() or list(_content(text))
    except Exception:
        return list(_content(text))


def _lcs(a, b):
    row = [0]*(len(b)+1)
    for x in a:
        diagonal = 0
        for j, y in enumerate(b):
            diagonal, row[j+1] = row[j+1], diagonal+1 if x == y else max(row[j+1], row[j])
    return row[-1]


def _dropped(longer, shorter):
    """The characters of ``longer`` missing from ``shorter`` when it is a pure deletion, else None."""
    gone, j = [], 0
    for i, char in enumerate(longer):
        if j < len(shorter) and char == shorter[j]:
            j += 1
        else:
            gone.append(i)
    return gone if j == len(shorter) else None


def _strict_classifier():
    try:
        from ..glossary.listen_intent import classify_correction
        return classify_correction
    except Exception:
        return None


def changed_run(original, replacement):
    """(start, characters) of the one stretch of ``original`` that a correction removed or replaced."""
    a, b = str(original or ''), str(replacement or '')
    left = 0
    while left < min(len(a), len(b)) and a[left] == b[left]:
        left += 1
    right = 0
    while right < min(len(a), len(b))-left and a[-right-1] == b[-right-1]:
        right += 1
    return left, a[left:len(a)-right]


def classify_intent(original, replacement, *, glossary_terms=(), term=False):
    """What a hand correction most likely was: ``{intent, choices, reason}``.

    ``intent`` is None when the user has to say which of ``choices`` it was (a repeated
    syllable or a filler was dropped: not said, or said and not wanted). Edit distance alone
    is never a reason for an acoustic intent: a rewrite that no longer sounds like the
    original is 剪辑改写.
    """
    before, after = str(original or ''), str(replacement or '')
    plain_before, plain_after = _content(before), _content(after)
    if before == after:
        return dict(intent='ASR_CORRECT_KEEP', choices=(), reason='unchanged')
    if plain_before == plain_after:
        return dict(intent='PUNCTUATION', choices=(), reason='only_marks')
    if _numbers_equal(plain_before, plain_after):
        return dict(intent='NUMBER_FORMAT', choices=(), reason='same_number')
    strict = _strict_classifier()
    if strict is not None:
        # The learning side's own classifier decides what a sample is; the screen shows the same answer
        # (a long cut is 剪辑改写 there, and must not be preselected as a recognition error here).
        try:
            found = strict(before, after, terms=tuple(str(t) for t in glossary_terms if t), term=bool(term))
            intent = found.get('intent')
            if intent in EDIT_INTENTS and intent != 'UNKNOWN':
                ask = bool(found.get('ask')) and found.get('reason') in ('repeat', 'filler')
                return dict(intent=None if ask else intent, choices=tuple(found.get('choices') or ()),
                            reason=str(found.get('reason') or ''))
        except Exception:
            pass
    terms = [str(t) for t in glossary_terms if t]
    if term or any(t in after and t not in before for t in terms):
        return dict(intent='TERMINOLOGY', choices=(), reason='user_term' if term else 'glossary_term')
    if len(plain_after) < len(plain_before):
        gone = _dropped(plain_before, plain_after)
        if gone is not None:
            def repeated(i):
                return ((i and plain_before[i-1] == plain_before[i])
                        or (i+1 < len(plain_before) and plain_before[i+1] == plain_before[i]))
            if all(plain_before[i] in _FILLERS or repeated(i) for i in gone):
                return dict(intent=None, choices=('ASR_INSERTION', 'CREATIVE_EDIT'), reason='filler_or_repeat')
            return dict(intent='ASR_INSERTION', choices=(), reason='shorter')
    if len(plain_after) > len(plain_before) and _dropped(plain_after, plain_before) is not None:
        return dict(intent='ASR_DELETION', choices=(), reason='longer')
    a, b = _sound(before), _sound(after)
    overlap = _lcs(a, b)/max(1, max(len(a), len(b)))
    if overlap < 0.5:
        return dict(intent='CREATIVE_EDIT', choices=(), reason='sounds_different')
    return dict(intent='ASR_SUBSTITUTION', choices=(), reason='sounds_alike')


def eligibility(decision, intent):
    """``{eligible, scope, reason}``: whether a sample may be made from this decision and as what."""
    if decision in _NEVER:
        return dict(eligible=False, scope={}, reason=_NEVER[decision])
    scope = _SCOPES.get(intent)
    if scope is None:
        return dict(eligible=False, scope={}, reason=INTENT_LABELS.get(intent, intent)+'不学习')
    return dict(eligible=True, scope=dict(scope), reason='听校里的人工决定')


# ---------------------------------------------------------------- the text change

def _edge(text, span):
    """'tail' / 'head' / 'both' / '' — whether only marks stand between the span and the caption's end."""
    start, end = span
    tail = not _content(text[end:])
    head = not _content(text[:start])
    return 'both' if tail and head else 'tail' if tail else 'head' if head else ''


def _without(text, span):
    """The caption without these characters, and without a pause mark they leave hanging."""
    start, end = span
    left, right = text[:start], text[end:]
    if not _content(right):
        left = left.rstrip(_PAUSE_MARKS)                  # 「保密协议，我。」 → 「保密协议。」
    if not _content(left):
        right = right.lstrip(_PAUSE_MARKS)
        left = left.rstrip(_PAUSE_MARKS)
    elif left.endswith(' ') and right.startswith(' '):
        right = right.lstrip(' ')                         # a word between two spaces leaves one space
    return left+right


_UNSPACED = ((0x0E00, 0x0FFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x2E80, 0x9FFF), (0xF900, 0xFAFF),
             (0xFF66, 0xFF9F), (0x20000, 0x3FFFF))   # Thai, Lao, Tibetan, Myanmar, Khmer, kana, Han


def _spaced(char):
    """A letter of a script that writes a space between words (Latin, Cyrillic, Greek, Hangul, ...)."""
    code = ord(char)
    return char.isalpha() and not any(low <= code <= high for low, high in _UNSPACED)


def _latin(char):
    return char.isascii() and char.isalnum()


def _gap(left, right, *texts):
    """Is a space due between these two characters that are about to touch?

    Two words of a spaced script stay two words, and a number beside such a word keeps its space.
    Two numbers get one only in a line that is written with spaces; nothing is put beside Chinese."""
    if _spaced(left) and _spaced(right):
        return True
    if left.isdigit() and right.isdigit():
        return any(_spaced(char) for text in texts for char in text)
    return (_spaced(left) and right.isdigit()) or (left.isdigit() and _spaced(right))


def _joined_tail(text, chunk):
    """``chunk`` after the caption's last word, before its closing marks."""
    places = [i for i, c in enumerate(text) if c.isalnum()]
    at = places[-1]+1 if places else len(text)
    gap = ' ' if at and chunk and _gap(text[at-1], chunk[0], text, chunk) else ''   # two words stay two words
    return text[:at]+gap+chunk+text[at:]


def _joined_head(text, chunk):
    places = [i for i, c in enumerate(text) if c.isalnum()]
    at = places[0] if places else 0
    gap = ' ' if chunk and at < len(text) and _gap(chunk[-1], text[at], chunk, text) else ''
    return text[:at]+chunk+gap+text[at:]


def _offset_ms(project, cue, clock):
    """Recognised-sound seconds → this caption's own clock, as a plain offset; None when it is not one."""
    if clock == 'timeline':
        return 0
    if project.render_settings.get('_cue_domain') == 'timeline':
        from ..projects.document_read import read_value
        instances = ((read_value(project, 'studio_state', 'caption_timeline') or {}).get('instances') or {})
        instance = instances.get(cue.id) or {}
        start, end = instance.get('source_start_ms'), instance.get('source_end_ms')
        if start is None or end is None or int(end)-int(start) != int(cue.end_ms)-int(cue.start_ms):
            return None
        return int(cue.start_ms)-int(start)
    try:
        from .studio_edit_sequence import map_timing_to_source
        same = map_timing_to_source(project, cue, int(cue.start_ms), int(cue.end_ms))
    except Exception:
        return None
    return 0 if same == (int(cue.start_ms), int(cue.end_ms)) else None


def _boundary(project, item, first, second, at_s, later):
    """New times of two neighbouring captions when the seam moves to the word's edge; None when unknown.

    ``later`` False: the word leaves ``first`` (the seam moves back to its start). True: it leaves
    ``second`` (the seam moves on to its end)."""
    if at_s is None or (item.get('evidence') or {}).get('range_basis') == 'estimated':
        return None
    clock = item.get('clock') or 'source'
    a, b = _offset_ms(project, first, clock), _offset_ms(project, second, clock)
    if a is None or b is None or a != b:
        return None
    at = int(round(float(at_s)*1000))+a
    if not int(first.start_ms)+_MIN_CUE_MS <= at <= int(second.end_ms)-_MIN_CUE_MS:
        return None
    if abs(at-int(first.end_ms)) > 3000 and abs(at-int(second.start_ms)) > 3000:
        return None                                       # not the seam between these two captions
    end, start = int(first.end_ms), int(second.start_ms)
    new_end, new_start = (max(end, at), max(start, at)) if later else (min(end, at), min(start, at))
    if new_end > new_start or (new_end, new_start) == (end, start):
        return None
    if new_end-int(first.start_ms) < _MIN_CUE_MS or int(second.end_ms)-new_start < _MIN_CUE_MS:
        return None
    return {first.id: [int(first.start_ms), new_end], second.id: [new_start, int(second.end_ms)]}


def _moved_cue(project, moved, word):
    """The caption a word was moved to by the program, when the word still stands where the list saw it."""
    following = _cue(project, moved.get('cue_id'))
    if following is None:
        raise DecisionRefused('missing', '后一句已经不在工程里了。')
    start, end = moved['span']
    if not word or following.text[start:end] != word:
        raise DecisionRefused('stale', '字幕在这之后又改过了，这个决定没有执行。请重新听一遍再决定。')
    return following


def _plan(project, item, decision, typed):
    """What the decision does to the text: a dict, or DecisionRefused."""
    kind = item.get('kind')
    cue = _cue(project, item.get('cue_id'))
    change = dict(cue_id=item.get('cue_id'), original=None, replacement=None, neighbour=None,
                  neighbour_original=None, neighbour_replacement=None, timing=None, insert=None, moved_chars='')
    if item.get('cue_id') is None:
        # A stretch of sound with no caption: the only text decision is to write what was said.
        if decision in ('unsure', 'skip', 'editing_choice'):
            return change
        if decision != 'correct':
            raise DecisionRefused('invalid', '这里是一段没有字幕的声音：听到有话按「修改」补上，不需要字幕按「剪辑需要」。')
        text = str(typed or '').strip()
        if not text:
            raise DecisionRefused('invalid', '没有写内容，什么都没补。')
        start, end = (int(round(float(v)*1000)) for v in item['source_range'])
        if item.get('clock') != 'timeline' or end-start < _MIN_CUE_MS:
            raise DecisionRefused('invalid', '这段声音在时间轴上的位置定不下来，请在时间轴上手动补一条字幕。')
        neighbour = _cue(project, item.get('prev_cue_id')) or _cue(project, item.get('next_cue_id'))
        change['insert'] = dict(cue_id='listen-'+uuid.uuid4().hex[:12], start_ms=start, end_ms=end, text=text,
                                speaker_id=str(getattr(neighbour, 'speaker_id', '') or 'S00'),
                                style_id=str(getattr(neighbour, 'style_id', '') or 'default'))
        change['replacement'] = text
        return change
    if cue is None:
        raise DecisionRefused('missing', '这条字幕已经不在工程里了（可能被删除或重新断句）。')
    text = cue.text
    change['original'] = text
    span = item.get('span')
    word = str((item.get('suggestion') or {}).get('text') or '')
    removed_by_program = span is not None and span[0] == span[1]
    moved = item.get('moved') if (item.get('evidence') or {}).get('action') == 'move' else None
    if decision in ('unsure', 'skip'):
        return change
    if decision == 'editing_choice':
        if typed is not None and str(typed) != text:
            change['replacement'] = str(typed)
        return change
    if decision == 'correct':
        if typed is None or str(typed) == text:
            raise DecisionRefused('invalid', '文字没有变，什么都没改。')
        change['replacement'] = str(typed)
        return change
    if decision == 'keep_spoken':
        if removed_by_program and word:
            change['replacement'] = text[:span[0]]+word+text[span[0]:]      # the program took it out: put it back
        elif span is None and not moved and (item.get('evidence') or {}).get('action') in ('remove', 'move', 'dedupe'):
            # The program took the word out and the line no longer says where it stood: 「保留」 could
            # put nothing back, and would still teach "the word was said here".
            raise DecisionRefused('invalid', '这个字是程序去掉的，但现在说不准它原来在这一句的哪里；确实说了请按「修改」把它写回去。')
        elif span is None and item.get('decision_name') in ('confirm_extra', 'move_prev', 'move_next'):
            # The user's own earlier decision took the word out of this line. 「保留」 would change no
            # text and still teach "the word was said here": the caption and the sample would disagree.
            raise DecisionRefused('invalid', '这个字已经按你之前的决定删掉或移走了；要改回来请按 Ctrl+Z 撤销那个决定。')
        return change
    if decision == 'confirm_extra':
        if moved:
            following = _moved_cue(project, moved, word)
            left = _without(following.text, moved['span'])
            if not _content(left):
                raise DecisionRefused('invalid', '去掉这个字后后一句就空了；整句不要的话请在字幕列表里删除那一句。')
            change.update(neighbour=following.id, neighbour_original=following.text, neighbour_replacement=left)
            return change
        if removed_by_program:
            return change                                  # already gone: the user confirms the program was right
        if span is None:
            raise DecisionRefused('invalid', '这一条没有指明是哪个字，请按「修改」直接改这一句。')
        change['replacement'] = _without(text, span)
        if not _content(change['replacement']):
            raise DecisionRefused('invalid', '去掉这个字后这一句就空了；整句不要的话请在字幕列表里删除这一句。')
        return change
    # move_prev / move_next
    if moved:
        if decision == 'move_next':
            return change                                  # the program already moved it there: confirmed
        following = _moved_cue(project, moved, word)
        start, end = moved['span']
        chunk = following.text[start:end]
        left = _without(following.text, moved['span'])
        if not _content(left):
            raise DecisionRefused('invalid', '移走后后一句就空了；请直接把两句合并。')
        change.update(replacement=_joined_tail(text, chunk), neighbour=following.id,
                      neighbour_original=following.text, neighbour_replacement=left, moved_chars=chunk)
        return change
    if removed_by_program:
        raise DecisionRefused('invalid', '这个字已被程序去掉；确实说了请先按「确实有说」放回去，再移动。')
    if span is None:
        raise DecisionRefused('invalid', '这一条没有指明是哪个字，不能移动。')
    edge = _edge(text, span)
    need = 'head' if decision == 'move_prev' else 'tail'
    if edge not in (need, 'both'):
        raise DecisionRefused('invalid', '这个字不在句首，不能直接移到前一句。' if decision == 'move_prev'
                              else '这个字不在句尾，不能直接移到后一句。')
    target_id = item.get('prev_cue_id') if decision == 'move_prev' else item.get('next_cue_id')
    other = _cue(project, target_id)
    if other is None:
        raise DecisionRefused('invalid', '前面没有字幕了，不能往前移。' if decision == 'move_prev'
                              else '后面没有字幕了，不能往后移。')
    if str(getattr(other, 'speaker_id', '') or '') != str(getattr(cue, 'speaker_id', '') or ''):
        # The caption next in time belongs to someone else: the word is not theirs.
        raise DecisionRefused('invalid', '相邻的那一句是另一位说话人的，不能把字移过去。')
    chunk = text[span[0]:span[1]]
    left = _without(text, span)
    if not _content(left):
        raise DecisionRefused('invalid', '移走后这一句就空了；请直接把两句合并。')
    low, high = (item.get('source_range') or (None, None))[:2]
    if decision == 'move_next':
        change.update(replacement=left, neighbour=other.id, neighbour_original=other.text,
                      neighbour_replacement=_joined_head(other.text, chunk), moved_chars=chunk,
                      timing=_boundary(project, item, cue, other, low, False))
    else:
        change.update(replacement=left, neighbour=other.id, neighbour_original=other.text,
                      neighbour_replacement=_joined_tail(other.text, chunk), moved_chars=chunk,
                      timing=_boundary(project, item, other, cue, high, True))
    return change


def default_intent(item, decision, change, *, glossary_terms=(), term=False):
    """The intent a decision has without asking; None when ``correct`` needs the user's word."""
    if decision == 'confirm_extra':
        return 'ASR_INSERTION'
    if decision == 'keep_spoken':
        return 'ASR_CORRECT_KEEP'
    if decision in ('move_prev', 'move_next'):
        return 'SEGMENTATION' if len(_content(change.get('moved_chars'))) >= 3 else 'WORD_BOUNDARY'
    if decision == 'editing_choice':
        return 'CREATIVE_EDIT'
    if decision == 'unsure':
        return 'UNKNOWN'
    if decision == 'skip':
        return 'SKIPPED'
    if change.get('insert'):
        return 'ASR_DELETION'
    return classify_intent(change.get('original'), change.get('replacement'),
                           glossary_terms=glossary_terms, term=term)['intent']


def make_record(project, item, decision, *, typed=None, edit_intent=None, glossary_terms=(), term=False,
                check_revision=True, sound_checked=None):
    """The decision record of contract section 4 for this item, as things stand now.

    Raises ``DecisionRefused`` when the decision makes no sense for the item (nothing to move,
    nothing typed) and ``ValueError`` for an unknown decision or intent. Nothing is changed.
    """
    if decision not in DECISIONS:
        raise ValueError(f'unknown listen decision: {decision}')
    change = _plan(project, item, decision, typed)
    intent = edit_intent or default_intent(item, decision, change, glossary_terms=glossary_terms, term=term)
    if intent is None:
        raise DecisionRefused('intent', '请先选：这个字是没说，还是说了但不要。')
    if intent not in EDIT_INTENTS:
        raise ValueError(f'unknown edit intent: {intent}')
    if decision in _NEVER:
        intent = default_intent(item, decision, change)    # these three never carry a learnable intent
    evidence = item.get('evidence') or {}
    primary = evidence.get('primary') or {}
    expected = dict(cue_text_sha1=text_sha1(change['original']) if change['original'] is not None else None)
    if check_revision:
        expected['project_revision'] = project_revision(project)
    record = dict(
        decision_id=uuid.uuid4().hex, item_id=item['id'], cue_id=change['cue_id'], neighbour_cue_id=change['neighbour'],
        expected_revision=expected, original_text=change['original'], replacement_text=change['replacement'],
        neighbour_original_text=change['neighbour_original'], neighbour_replacement_text=change['neighbour_replacement'],
        source_time=[float(item['source_range'][0]), float(item['source_range'][1])], clock=item.get('clock') or 'source',
        decision=decision, edit_intent=intent, learning_eligibility=eligibility(decision, intent),
        evidence_ref=dict(item_id=item['id'], policy=evidence.get('policy'), primary_model=primary.get('model'),
                          primary_version=primary.get('version')),
        made_by='user', made_at=datetime.now(timezone.utc).isoformat(timespec='milliseconds'))
    if change['timing']:
        record['timing'] = {key: list(value) for key, value in change['timing'].items()}
    if change['insert']:
        record['insert'] = dict(change['insert'])
    # Whether the recognised sound was heard for this decision is a fact of the decision, fixed now:
    # True / False, or None when nobody said (taken as heard, as before this field existed).
    if sound_checked is None:
        sound_checked = (item.get('media') or {}).get('verified')
    record['sound_checked'] = None if sound_checked is None else bool(sound_checked)
    from ..projects.unified_document import attached
    if check_revision and (session := attached(project)) is not None:
        record['rust_source'] = _rust_source(project, session)
    return record


def to_document_command(record):
    """The record as the plain, JSON-safe dict a document core implements as ``apply_listen_decision``.

    Contract section 4 fields, plus ``command`` / ``schema_version`` and, only when present,
    ``timing`` ({caption id: [start_ms, end_ms]} of a moved boundary), ``insert`` (a caption
    written into a stretch that had none) and ``reloaded`` (the decision came from a label file).
    ``sound_checked`` goes along because the saved decision keeps it as ``heard``: the dictionary
    alone must be enough to leave the document exactly as the full record does.
    """
    keys = ('decision_id', 'item_id', 'cue_id', 'neighbour_cue_id', 'expected_revision', 'original_text',
            'replacement_text', 'neighbour_original_text', 'neighbour_replacement_text', 'source_time', 'clock',
            'decision', 'edit_intent', 'learning_eligibility', 'evidence_ref', 'made_by', 'made_at', 'sound_checked')
    out = dict(command='apply_listen_decision', schema_version=SCHEMA_VERSION)
    for key in keys:
        value = record.get(key)
        out[key] = (dict(value) if isinstance(value, dict) else list(value) if isinstance(value, (list, tuple))
                    else value)
    for key in ('timing', 'insert', 'reloaded'):
        if record.get(key):
            out[key] = {k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in record[key].items()}
    return out


# ---------------------------------------------------------------- learning adapter

def _learning():
    """The learning module, or None while it is not part of this build. Decisions work either way."""
    try:
        from ..glossary import listen_learning
        return listen_learning
    except Exception:
        return None


def learning_advise():
    """``advise`` of the learning module for ``listen_candidates.build``, or None without it."""
    return getattr(_learning(), 'advise', None)


def learning_context(project):
    try:
        from ..subtitle_rules.listen_candidates import context
        return context(project)
    except Exception:
        return {}


def learning_stats(project=None):
    """``stats()`` of the learning module, or None when there is none or it failed."""
    module = _learning()
    if module is None:
        return None
    try:
        return module.stats(learning_context(project) if project is not None else None)
    except Exception:
        return None


def saved_decision(record, *, learned=False):
    after = record.get('replacement_text')
    text = after if after is not None else record.get('original_text')
    saved = dict(status='ignored' if record['decision'] == 'skip' else 'resolved',
                 input_version=text_sha1(text) if record.get('cue_id') else '',
                 decision=record['decision'], decision_id=record['decision_id'], edit_intent=record['edit_intent'],
                 learned=bool(learned), made_by=record.get('made_by') or 'user', made_at=record.get('made_at'),
                 # What a label file says about the answer (subtitle_rules.listen_labels): whether the sound
                 # was heard for it, and the line before and after it. A later edit does not change these.
                 heard=record.get('sound_checked'), text_before=record.get('original_text'), text_after=text)
    if record.get('neighbour_cue_id'):
        saved['neighbour'] = dict(cue_id=record['neighbour_cue_id'], text_before=record.get('neighbour_original_text'),
                                  text_after=record.get('neighbour_replacement_text'))
    if record.get('reloaded'):
        saved['reloaded'] = dict(record['reloaded'])
    return saved


class ListenNotWritten(Exception):
    """A caption did not take its words: the whole decision is dropped."""


class ListenDecisionStateCommand(QUndoCommand):
    """The saved decision of one item and its learned sample; undo revokes the sample."""

    listen_decision = True
    origin = MutationOrigin.LISTEN_CHECK

    def __init__(self, project, record, item=None, changed=None, *, learning='auto'):
        super().__init__('听校：'+LABELS.get(record['decision'], record['decision']))
        self.project, self.record, self.item, self.changed = project, dict(record), item, changed
        self.key = str(record['item_id'])
        saved = (project.studio_state.get(DECISIONS_KEY) or {}).get(self.key)
        self._previous = dict(saved) if isinstance(saved, dict) else None
        self._container_present = DECISIONS_KEY in project.studio_state
        self._value = saved_decision(record)
        self._learning = _learning() if learning == 'auto' else learning
        self.learned = {}
        self.learning_calls = 0
        self.deferred = False

    def journal_scope(self):
        return (), {('studio_state', DECISIONS_KEY, self.key)}

    def _write(self, value):
        from ..projects.studio_runtime_state import DirtyDomain, state_for
        project = self.project
        with state_for(project).transaction(project, action_id=self.text(), dirty=DirtyDomain.AUTOSAVE,
                                            affected_cue_ids=(), snapshot_cues=False):
            decisions = project.studio_state.get(DECISIONS_KEY)
            if isinstance(decisions, dict):
                # Same dict object: the caption issue list is keyed on it and none of its rows
                # reads a listen key, so 10,000 captions are not checked again for one decision.
                if value is None:
                    decisions.pop(self.key, None)
                    if not decisions and not self._container_present:
                        project.studio_state.pop(DECISIONS_KEY, None)
                else:
                    decisions[self.key] = dict(value)
            elif value is not None:
                project.studio_state[DECISIONS_KEY] = {self.key: dict(value)}
        if self.changed:
            self.changed()

    def _remember(self):
        records = vars(self.project).setdefault('_listen_records', {})
        records[self.record['decision_id']] = (self.record, self.item)
        if len(records) > 256:
            for key in list(records)[:64]:
                records.pop(key, None)

    def _item_for_learning(self):
        """The item as the learning side may read it.

        A correction that removed or replaced other characters than the item's word is about those
        characters: the item's place in the line and its sound measurements belong to the word that
        is still there, and do not go into the sample."""
        item, record = self.item, self.record
        span = (item or {}).get('span')
        if (record['decision'] != 'correct' or not isinstance(item, dict) or record.get('replacement_text') is None
                or not span or span[0] == span[1]):
            return item
        at, run = changed_run(record.get('original_text'), record['replacement_text'])
        if at == span[0] and run == str(item.get('text') or '')[span[0]:span[1]]:
            return item
        evidence = item.get('evidence') or {}
        return dict(item, span=None, suggestion=dict(action='none', text=''),
                    evidence={key: evidence[key] for key in ('primary',) if key in evidence})

    def _item_as_decided(self):
        """The item for the learning side, carrying what the record says about the sound - not what
        the shared item says by the time of a redo."""
        item, checked = self._item_for_learning(), self.record.get('sound_checked')
        if checked is None or not isinstance(item, dict):
            return item
        return dict(item, media=dict(item.get('media') or {}, verified=bool(checked)))

    def _learn(self):
        """One call per decision. A failure in the learning module never stops the decision."""
        module, record = self._learning, self.record
        learned = dict(sample_id=None, learned=False, reason='' if module is not None else 'learning_absent')
        eligible = bool(record['learning_eligibility'].get('eligible'))
        # The sound was never checked against the recognised file (not played to the end of the
        # doubtful part, played silent or through separated vocals, another file, no identity on
        # record): the decision stands, and it is no acoustic sample.
        unverified = eligible and record.get('sound_checked') is False
        previous = self._previous or {}
        self._kept = False
        if module is not None:
            try:
                if eligible:
                    # The store is told first and is not asked to drop the earlier decision: it
                    # replaces or stops the older sample of this place itself. When this decision is
                    # not learned and repeats the answer of an older one that was heard, the store
                    # keeps that one and says so (``kept_sample``).
                    self.learning_calls += 1
                    answer = module.record(to_document_command(record), item=self._item_as_decided(),
                                           context=learning_context(self.project))
                    if isinstance(answer, dict):
                        learned = dict(sample_id=answer.get('sample_id'), learned=bool(answer.get('learned')),
                                       reason=str(answer.get('reason') or ''))
                        if (not learned['learned'] and answer.get('kept_sample') and previous.get('learned')
                                and previous.get('decision_id')):
                            self._kept = True
                            learned = dict(sample_id=answer['kept_sample'], learned=True, reason='kept_earlier')
                else:
                    if previous.get('learned') and previous.get('decision_id'):
                        module.revoke(previous['decision_id'])       # a decision that teaches nothing ends the old sample
                    learned['reason'] = record['learning_eligibility'].get('reason') or ''
            except Exception as exc:
                self._kept = False
                learned = dict(sample_id=None, learned=False, reason=f'learning_failed: {type(exc).__name__}')
        if self._kept:
            # The earlier decision is still the one in force: the item goes on pointing at it, so a
            # later decision or undo deals with that sample and not with this one, which left none.
            self.learned = learned
            self._value.update(learned=True, decision_id=previous['decision_id'])
            return
        if unverified:
            if learned.get('learned') and module is not None:
                try:
                    module.revoke(record['decision_id'])             # a module that did not look at the flag
                except Exception:
                    pass
            learned = dict(sample_id=None, learned=False, reason='unverified')
            self._value['unverified'] = True
        self.learned = learned
        self._value['learned'] = bool(learned['learned'])

    def _unlearn(self):
        module = self._learning
        if module is None or getattr(self, '_kept', False):
            return                                         # nothing of this decision ever reached the store
        try:
            if self.learned.get('learned') or self.record['learning_eligibility'].get('eligible'):
                module.revoke(self.record['decision_id'])
            previous = self._previous or {}
            if not previous.get('learned') or not previous.get('decision_id'):
                return
            # The store still has the earlier decision and puts it back in force, also when learning is
            # switched off by now or the project was reopened. Only one it no longer knows is sent again.
            restore = getattr(module, 'restore', None)
            if callable(restore) and restore(previous['decision_id']):
                return
            earlier = vars(self.project).get('_listen_records', {}).get(previous['decision_id'])
            if earlier is not None:
                module.record(to_document_command(earlier[0]), item=earlier[1], context=learning_context(self.project))
        except Exception:
            pass

    def redo(self):
        if not self.deferred:
            self._learn()
        self._remember()
        self._write(self._value)

    def undo(self):
        if not self.deferred:
            self._unlearn()
        self._write(self._previous)


class _Steps(QUndoCommand):
    """Several commands as one step, for a project that has no workbench stack."""

    listen_decision = True
    origin = MutationOrigin.LISTEN_CHECK

    def __init__(self, label, steps):
        super().__init__(label)
        self.steps = list(steps)

    def redo(self):
        for step in self.steps:
            step.redo()

    def undo(self):
        for step in reversed(self.steps):
            step.undo()


# ---------------------------------------------------------------- apply

def locked_reason(project, cue, page=None):
    """Why this caption may not be changed, or '' when it may."""
    state = project.studio_state or {}
    lanes = set(state.get('locked_speakers') or ())
    lanes.update(state.get('subtitle_track_locks') or ())
    timeline = getattr(page, 'timeline', None)
    lanes |= set(getattr(timeline, 'locked_speakers', ()) or ())
    if bool(getattr(cue, 'locked', False)) or str(cue.id) in {str(k) for k in state.get('locked_cue_ids') or ()}:
        return '这条字幕已锁定，没有改动。解锁后再处理。'
    if str(cue.speaker_id) in lanes:
        return '这条字幕所在的字幕轨道已锁定，没有改动。解锁轨道后再处理。'
    return ''


def _refuse(code, message, record):
    return ListenResult(False, code, message, record)


def apply(target, record, *, item=None, learning='auto'):
    """Apply a decision record to a workbench page (its undo stack) or to a bare project.

    One undo step holds the text change(s), a moved boundary, the saved decision and the
    learning call. Refuses, changing nothing, when the caption is gone, was changed since the
    record was made (stale), or is locked. Returns a ``ListenResult``.
    """
    project, page = _project_of(target)
    decision = record.get('decision')
    if decision not in DECISIONS or record.get('edit_intent') not in EDIT_INTENTS or not record.get('item_id'):
        return _refuse('invalid', '这个决定的记录不完整，没有改动。', record)
    expected = record.get('expected_revision') or {}
    from ..projects.unified_document import attached
    session = attached(project)
    if session is not None:
        if page is not None and (getattr(page.undo_stack, 'macro_depth', 0)
                                 or getattr(page.undo_stack, '_rust_listen', None) is not None):
            return _refuse('unsupported_macro', 'Rust 工程暂不支持在成组操作中写入听校决定，未修改或学习。', record)
        if (page is None
                or record.get('made_by') != 'user' or not record.get('decision_id')
                or not isinstance(item, dict) or item.get('id') != record['item_id']
                or item.get('cue_id') != record.get('cue_id')
                or record.get('learning_eligibility') != eligibility(decision, record['edit_intent'])):
            return _refuse('invalid', '请在听校页面重新确认这条决定。', record)
        source = _rust_source(project, session)
        identity = (item.get('media') or {}).get('identity')
        if (expected.get('project_revision') is None or source != record.get('rust_source')
                or identity != source['media_identity'] or record.get('source_time') != list(item.get('source_range') or ())
                or record.get('clock') != (item.get('clock') or 'source')):
            return _refuse('stale', '识别来源或工程已改变，请重新听一遍再决定。', record)
    cue = _cue(project, record.get('cue_id'))
    other = _cue(project, record.get('neighbour_cue_id'))
    insert = record.get('insert')
    if record.get('cue_id') and cue is None or record.get('neighbour_cue_id') and other is None:
        return _refuse('missing', '这条字幕已经不在工程里了，没有改动。', record)
    stale = '字幕在这之后又改过了，这个决定没有执行。请重新听一遍再决定。'
    if cue is not None and expected.get('cue_text_sha1') not in (None, text_sha1(cue.text)):
        return _refuse('stale', stale, record)
    if cue is not None and record.get('original_text') is not None and record['original_text'] != cue.text and not (
            session and record.get('marked') and record.get('replacement_text') == cue.text):
        return _refuse('stale', stale, record)
    if expected.get('project_revision') is not None and expected['project_revision'] != project_revision(project):
        return _refuse('stale', stale, record)
    if expected.get('input_version') is not None and cue is not None:
        try:
            from ..subtitle_rules.current_issues import reviewed_version
            if expected['input_version'] != reviewed_version(project, cue):
                return _refuse('stale', stale, record)
        except Exception:
            return _refuse('stale', stale, record)
    if other is not None and record.get('neighbour_original_text') != other.text:
        return _refuse('stale', stale, record)
    text_after, other_after = record.get('replacement_text'), record.get('neighbour_replacement_text')
    changes_cue = cue is not None and text_after is not None and text_after != cue.text
    changes_other = other is not None and other_after is not None and other_after != other.text
    timing = record.get('timing') or {}
    for row, touched in ((cue, changes_cue or (cue is not None and cue.id in timing)),
                         (other, changes_other or (other is not None and other.id in timing))):
        if row is not None and touched:
            reason = locked_reason(project, row, page)
            if reason:
                return _refuse('locked', reason, record)
    if insert:
        lanes = set((project.studio_state or {}).get('locked_speakers') or ())
        lanes.update((project.studio_state or {}).get('subtitle_track_locks') or ())
        lanes |= set(getattr(getattr(page, 'timeline', None), 'locked_speakers', ()) or ())
        if str(insert.get('speaker_id')) in lanes:
            return _refuse('locked', '要补字幕的那条字幕轨道已锁定，没有改动。解锁轨道后再处理。', record)
    label = '听校：'+LABELS[decision]
    refresh = getattr(getattr(page, 'cue_controller', None), 'model_changed', None)
    state = ListenDecisionStateCommand(project, record, item, learning=learning)
    intervals = None
    if timing:
        values = {}
        for row in (cue, other):
            if row is not None and row.id in timing:
                start, end = timing[row.id]
                values[row.id] = SimpleNamespace(start_ms=int(start), end_ms=int(end), speaker_id=row.speaker_id)
        try:
            from .studio_commands import EditCueIntervalsCommand
            intervals = EditCueIntervalsCommand(project, values, refresh) if values else None
        except (KeyError, ValueError):
            intervals = None                               # the text still moves; the times stay
    added = None
    if insert:
        from ..projects.studio_project import StudioCue
        from .studio_commands import add_cue_command
        try:
            added = add_cue_command(project, StudioCue(str(insert['cue_id']), int(insert['start_ms']), int(insert['end_ms']),
                                                       str(insert['text']), speaker_id=str(insert['speaker_id']),
                                                       style_id=str(insert.get('style_id') or 'default')), refresh)
        except Exception as exc:
            return _refuse('failed', f'字幕没有补上：{exc}', record)
    # Every step of a decision carries the listen origin, the moved boundary and the added caption
    # too: 兔白记忆 watches each pushed step and would take an unnamed one for a hand edit of its own.
    for step in (intervals, added):
        if step is not None:
            step.origin = MutationOrigin.LISTEN_CHECK
    result = ListenResult(True, 'applied', '', record, boundary_moved=intervals is not None)
    if page is not None:
        stack, controller = page.undo_stack, page.cue_controller
        first = int(stack.index())
        if session is not None:
            from ..glossary import listen_outbox
            if timing and intervals is None:
                return _refuse('invalid', '句边时间无法写入，未改动。', record)
            state.deferred = True
            command = dict(to_document_command(record), **source, origin=MutationOrigin.LISTEN_CHECK.value,
                           marked=record.get('marked') is True)
            try:
                if not listen_outbox.prepare(command, state._item_as_decided(), learning_context(project),
                                             enabled=state._learning is not None, previous=state._previous):
                    return _refuse('duplicate', '已处理过这条听校决定。', record)
            except Exception:
                return _refuse('failed', '暂时无法保存学习请求，未改动。', record)
            stack._rust_listen = command
        from ..studio.rehearsal import one_step
        unwritten = '字幕写入没有成功，没有改动。'
        try:
            with one_step(stack, project, label) as step:
                for row, text, changes in ((cue, text_after, changes_cue), (other, other_after, changes_other)):
                    if changes and not controller.set_text(row.id, text, command_text=label, origin=MutationOrigin.LISTEN_CHECK):
                        raise ListenNotWritten(unwritten)
                for part in (intervals, added, state):
                    if part is not None:
                        step.push(part)
        except ListenNotWritten as exc:
            if session is not None:
                listen_outbox.cancel(command['decision_id'])
            return _refuse('failed', str(exc), record)
        except Exception as exc:
            if session is None:
                raise
            if session.head == source['head']:
                listen_outbox.cancel(command['decision_id'])
            return _refuse('failed', f'听校事务未确认，请核对工程：{exc}', record)
        finally:
            if session is not None:
                del stack._rust_listen
        fresh, neighbour = _cue(project, record.get('cue_id')), _cue(project, record.get('neighbour_cue_id'))
        if (changes_cue and (fresh is None or fresh.text != text_after)
                or changes_other and (neighbour is None or neighbour.text != other_after)):
            if int(stack.index()) > first:
                stack.undo()
            return _refuse('failed', unwritten, record)
        result.command = stack.command(first) if stack.count() > first else None
        if session is not None:
            if session.head == source['head']:
                listen_outbox.cancel(command['decision_id'])
                return _refuse('failed', '听校决定未写入工程。', record)
            state._remember()                               # it ran on a copy of the project
            pending = dict(learned=False, pending=True, reason='busy')
            try:
                receipts = listen_outbox.reconcile(session._send('studio_snapshot'))
                state.learned = receipts.get(command['decision_id'], pending)
            except Exception:
                state.learned = pending
            if state.learned.get('pending'):
                result.message = '工程已修改，个人化学习待同步。重开工程或切换历史后会重试。'
                if hasattr(page, 'save_state'):
                    page.save_state.setText(result.message)
    else:
        from .studio_commands import SetCueFieldsCommand
        steps = []
        if changes_cue:
            steps.append(SetCueFieldsCommand(project, cue.id, {'text': text_after}, label,
                                             origin=MutationOrigin.LISTEN_CHECK))
        if changes_other:
            steps.append(SetCueFieldsCommand(project, other.id, {'text': other_after}, label,
                                             origin=MutationOrigin.LISTEN_CHECK))
        steps.extend(step for step in (intervals, added) if step is not None)
        steps.append(state)
        command = _Steps(label, steps)
        command.redo()
        result.command = command
    result.learned = dict(state.learned)
    return result


# ---------------------------------------------------------------- 「标记为识别修正」

def recognition_fix_item(project, cue_id, original_text):
    """A minimal item for a normal edit the user marks as a recognition fix (no evidence, whole caption)."""
    cue = _cue(project, cue_id)
    if cue is None:
        raise DecisionRefused('missing', '这条字幕已经不在工程里了。')
    from ..subtitle_rules.listen_candidates import item_id
    try:
        from ..projects.document_read import read_value
        identity = read_value(project, 'generation_metadata', 'media_identity', None) or None
    except Exception:
        identity = None
    instances = ((read_value(project, 'studio_state', 'caption_timeline') or {}).get('instances') or {})
    instance = instances.get(cue.id) or {}
    timeline = project.render_settings.get('_cue_domain') == 'timeline'
    if timeline and instance.get('source_start_ms') is not None and instance.get('source_end_ms') is not None:
        low, high, clock = instance['source_start_ms']/1000, instance['source_end_ms']/1000, 'source'
    else:
        low, high, clock = cue.start_ms/1000, cue.end_ms/1000, 'timeline' if timeline else 'source'
    return dict(id=item_id('suspect_word', cue.id, low, 'fix:'+text_sha1(original_text)[:8]), kind='suspect_word',
                group='other', cue_id=cue.id, prev_cue_id=None, next_cue_id=None, text=cue.text, span=None,
                suggestion=dict(action='none', text=''), reason=dict(code='marked_fix', params={}),
                source_range=[round(low, 3), round(high, 3)], clock=clock, media=dict(identity=identity, lane=None),
                priority=0.0, evidence=dict(sources=['marked_fix']), state='open', decision=None)


def mark_recognition_fix(target, cue_id, original_text, *, edit_intent=None, glossary_terms=(), term=False,
                         learning='auto'):
    """Record an edit that was already made in the workbench as a recognition fix.

    The caption's text is not touched (it already is the corrected text); ``original_text`` is
    what recognition had written. Raises ``DecisionRefused`` with code 'intent' when the user
    must say what the edit was. One undo step: the saved mark and the sample.
    """
    project, page = _project_of(target)
    item = recognition_fix_item(project, cue_id, original_text)
    cue = _cue(project, cue_id)
    if str(original_text) == cue.text:
        raise DecisionRefused('invalid', '这一句和识别出来的文字一样，没有修正可记。')
    intent = edit_intent or classify_intent(original_text, cue.text, glossary_terms=glossary_terms, term=term)['intent']
    if intent is None:
        raise DecisionRefused('intent', '请先选：这个字是没说，还是说了但不要。')
    if intent not in EDIT_INTENTS:
        raise ValueError(f'unknown edit intent: {intent}')
    record = dict(
        decision_id=uuid.uuid4().hex, item_id=item['id'], cue_id=cue.id, neighbour_cue_id=None,
        expected_revision=dict(cue_text_sha1=text_sha1(cue.text)), original_text=str(original_text),
        replacement_text=cue.text, neighbour_original_text=None, neighbour_replacement_text=None,
        source_time=list(item['source_range']), clock=item['clock'], decision='correct', edit_intent=intent,
        learning_eligibility=eligibility('correct', intent),
        evidence_ref=dict(item_id=item['id'], policy=None, primary_model=None, primary_version=None),
        made_by='user', made_at=datetime.now(timezone.utc).isoformat(timespec='milliseconds'), marked=True)
    from ..projects.unified_document import attached
    if (session := attached(project)) is not None:
        record['expected_revision']['project_revision'] = project_revision(project)
        record['rust_source'] = _rust_source(project, session)
        record['sound_checked'] = False
        return apply(target, record, item=item, learning=learning)
    state = ListenDecisionStateCommand(project, record, item, learning=learning)
    state.setText('标记为识别修正')
    if page is not None:
        page.undo_stack.push(state)
    else:
        state.redo()
    return ListenResult(True, 'applied', '', record, learned=dict(state.learned), command=state)
