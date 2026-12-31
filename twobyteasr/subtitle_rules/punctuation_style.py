"""Punctuation style for preview, burn-in and every subtitle export (2026-10-13).

The manuscript (``cue.text``) is never rewritten by this module. A project
stores one choice in ``studio_state['punctuation']``:

* ``original`` — 不添加标点: retain the manuscript except sentence question
  and exclamation marks. Older original settings receive this reversible output policy;
* ``add``      — 添加标点: pause spaces between Chinese/Japanese characters
  become ，/、 and subtitles can end with 。 (or ``.`` for Latin-only text).
  This is a free local inference from the pauses already in the text, not a
  language model; existing marks are kept. New recognition outputs skip the
  automatic terminal mark for a caption that ends inside a sentence, and so does
  choosing the style in the workbench (``caption_sentence_ends``);
* ``none``     — 不加标点: general sentence marks (，。、；：！？… and their
  ASCII forms) are removed. Removed marks between words become one space so
  the pause stays visible and English words never run together.

Symbols with meaning are protected in every mode: decimals and thousands
(3.14, 1,000), times (12:30), versions (v1.2.3), negative numbers, URLs,
e-mail addresses, abbreviations (U.S., e.g.), apostrophes and hyphens inside
words, symbols inside names (Node.js, AT&T, C++), and glossary terms passed in
``protected_terms``. Digits, numerals (一个 stays 一个), letter case and line
breaks are never changed. Applying a style twice gives the same text.

``StyledText.index_map`` maps every manuscript character index to its index in
the styled text (``None`` when removed), so word timings that point into the
manuscript can be shown against the styled text.

2026-12-27: a display copy (:func:`style_cues`) carries over everything its cue
stores by position in the manuscript: the text marks of both languages and the
karaoke units stay on their characters. It also remembers the manuscript, which
is what the caption's measured words belong to.

2026-10-16 (ADR 0124): when the project's ``studio_state['math_formulas']``
switch is on, ``$…$`` formulas are protected from every punctuation mode and
then shown as Unicode text (``subtitle_rules.math_text``) by the same calls,
so preview, burn-in and exports agree. The manuscript is still never rewritten.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

MODE_ORIGINAL = 'original'
MODE_ADD = 'add'
MODE_NONE = 'none'
MODES = (MODE_ORIGINAL, MODE_ADD, MODE_NONE)
STATE_KEY = 'punctuation'
MODE_LABELS = {MODE_ORIGINAL: '不添加标点（去问叹号）', MODE_ADD: '添加标点', MODE_NONE: '纯文字（去标点）'}
MODE_HINTS = {
    MODE_ORIGINAL: '去掉语句问号和感叹号，其他标点与文稿保留',
    MODE_ADD: '停顿处加逗号，句末加句号；连续分行不强加句号',
    MODE_NONE: '去掉语句标点，用空格分开',
}

# Sentence punctuation used by the original and pause-based display modes.
EXPRESSIVE_MARKS = frozenset('?!？！‼⁇⁈⁉')
SENTENCE_MARKS = frozenset('，。、；：！？,.;:!?｡､…') | EXPRESSIVE_MARKS
# In a plain transcript, dialogue quotes, parentheses and title delimiters
# are optional too. The glossary and lexical masks take precedence.
PLAIN_MARKS = SENTENCE_MARKS | frozenset('“”‘’「」｢｣『』《》〈〉«»‹›（）()【】［］[]．⋯،؛؟—―"\'')
TERMINAL_MARKS = frozenset('。！？.!?…｡')
CLOSERS = frozenset('”’」』）)】]》〉"\'')
SPACES = frozenset(' 　')
_SPACE_CLEANUP = re.compile(r'^[ 　]|[ 　]$|[ 　]{2}', re.MULTILINE)

_NUMERAL = '零〇一二两兩三四五六七八九十百千万萬亿億'
_ADDRESSES = (
    re.compile(r'(?:https?://|www\.)[^\s，。！？；：、“”「」（）()<>]+', re.IGNORECASE),
    re.compile(r'(?<![A-Za-z0-9@.-])(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?::\d+)?/[^\s，。！？；：、“”「」（）()<>]*'),   # example.com/a?b=1
)
_PROTECTED = (
    *_ADDRESSES,
    re.compile(r'[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+'),
    re.compile(r'(?<![0-9.])[vV]?\d+(?:[.．,，:：]\d+)+%?'),        # 下午12:30  1,000  v1.2.3
    re.compile(r'(?<![\w\d])[-−]\d+(?:\.\d+)?%?'),                 # -5  −3.5
    re.compile(r'(?<![A-Za-z0-9])[-−][.．]?\d+(?:[.．]\d+)?[%％]?'),  # 气温-5度  -.5
    re.compile(r'(?<![A-Za-z0-9０-９.．…])[.．]\d+[%％]?'),           # .5
    re.compile(r'(?<=\d)[%％]'),                                  # 100%
    # 1~3  3–4  10%—20%  三—五: the sign belongs to the range
    re.compile(rf'(?<=[\d{_NUMERAL}])[%％]?[~～〜–—―−-](?=[.．]?[\d{_NUMERAL}])'),
    re.compile(r'(?<=\d)(?:[℃°][A-Za-z]?|[^\W\d_]{1,2})[~～〜](?=[.．]?\d)'),                               # 5元~10元  10°C~20°C
    re.compile(rf'(?<=[{_NUMERAL}])[元块塊度米岁歲天年月日号號人个個次秒分点點时時][~～〜](?=[{_NUMERAL}])'),       # 三元~五元
    re.compile(r'(?<=\d)[^\W\d_]{1,2}/(?=(?:秒|分|时|時|天|日|月|年|人|次|个|個|s|h|min)(?![A-Za-z]))'),      # 10米/秒
    re.compile(r'(?<![A-Za-z])(?:[A-Za-z]\.){2,}'),               # U.S.A.  e.g. adjacent to Han
    re.compile(r'(?<![A-Za-z])(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|etc|No|Vol|Ep|Lv|ver)\.', re.IGNORECASE),
    re.compile(r"[A-Za-z0-9]+(?:['’&+#/_.\-][A-Za-z0-9]+)+[+#]*"),  # don't  Node.js  AT&T  R&D
    re.compile(r'\b[A-Za-z][+#]{1,2}(?![A-Za-z0-9])'),             # C++  C#  F#
)


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return (0x3040 <= code <= 0x30FF or 0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF or 0x31F0 <= code <= 0x31FF or 0xFF66 <= code <= 0xFF9F
            or 0x20000 <= code <= 0x2FA1F)


def _is_kana(char: str) -> bool:
    code = ord(char)
    return 0x3040 <= code <= 0x30FF or 0x31F0 <= code <= 0x31FF or 0xFF66 <= code <= 0xFF9F


def text_language(text: str, hint: str = '') -> str:
    """'ja', 'zh', 'ko' or 'en' for one subtitle; kana decides Japanese, Hangul Korean."""
    if any('\uac00' <= ch <= '\ud7a3' for ch in text):
        return 'ko'
    if any(_is_kana(ch) for ch in text):
        return 'ja'
    if any(_is_cjk(ch) for ch in text):
        return 'ja' if hint == 'ja' else 'zh'
    return 'en'


@dataclass
class StyledText:
    text: str
    index_map: list = field(default_factory=list)   # manuscript index -> styled index or None
    changed: bool = False
    # manuscript index -> (start, end) of the converted formula that shows this character
    formulas: dict = field(default_factory=dict)

    def shown_range(self, start: int, end: int) -> tuple[int, int] | None:
        """Where the styled text shows manuscript ``[start:end]``; None when nothing of it is left.

        Marks added or removed at either end stay outside; a formula counts as a whole."""
        places = [(value, value + 1) if value is not None else self.formulas.get(index)
                  for index, value in enumerate(self.index_map[start:end], start)]
        places = [place for place in places if place is not None]
        return (places[0][0], places[-1][1]) if places else None


def _protected_mask(text: str, terms=(), math: bool = False) -> list[bool]:
    if math:
        from .math_text import protected_mask
        mask = protected_mask(text)
    else:
        mask = [False] * len(text)
    for pattern in _PROTECTED:
        for match in pattern.finditer(text):
            end = match.end()
            if pattern in _ADDRESSES:
                end = match.start() + len(match.group().rstrip('.,;:!?'))
            for index in range(match.start(), end):
                mask[index] = True
    folded = None
    for term in terms or ():
        term = str(term or '')
        if not term or not any(ch in SENTENCE_MARKS or not ch.isalnum() for ch in term):
            continue  # a term without symbols needs no protection
        haystack = text
        if any(_is_cjk(ch) for ch in term):
            # 2026-10-19 (ADR 0132): a 简体 glossary spelling also protects its
            # 繁體 caption (简/繁 folded, one character for one).
            from .chinese_script import fold
            folded = fold(text) if folded is None else folded
            haystack, term = folded, fold(term)
        start = haystack.find(term)
        while start >= 0:
            for index in range(start, start + len(term)):
                mask[index] = True
            start = haystack.find(term, start + len(term))
    return mask


def _identity(text: str) -> StyledText:
    return StyledText(text, list(range(len(text))), False)


def strip_sentence_punctuation(text: str, *, protected_terms=(), math: bool = False,
                               marks=PLAIN_MARKS, preserve_spacing: bool = False) -> StyledText:
    """不加标点: remove sentence marks outside protected spans."""
    text = str(text or '')
    # Protection can only preserve an existing mark. Even an unpunctuated
    # line still needs the normal pass for doubled or line-edge spaces.
    if (isinstance(marks, (set, frozenset)) and marks.isdisjoint(text)
            and (preserve_spacing or not _SPACE_CLEANUP.search(text))):
        return _identity(text)
    mask = _protected_mask(text, protected_terms, math)
    out: list[str] = []
    mapping: list = [None] * len(text)
    index = 0
    while index < len(text):
        char = text[index]
        if char in marks and not mask[index]:
            end = index
            while end < len(text) and (text[end] in marks or text[end] in "\ufe0e\ufe0f") and not mask[end]:
                end += 1
            # Never let removal glue two words together: keep (at most) one space.
            before = out[-1] if out else ''
            after = text[end] if end < len(text) else ''
            if before and after and before not in SPACES and after not in SPACES and before != '\n' and after != '\n':
                out.append(' ')
            index = end
            continue
        if not preserve_spacing and char in SPACES and out and out[-1] in SPACES:
            index += 1  # one space is enough
            continue
        mapping[index] = len(out)
        out.append(char)
        index += 1
    styled = ''.join(out)
    # Spaces at line edges carry no pause.
    lines = styled.split('\n')
    trimmed = styled if preserve_spacing else '\n'.join(line.strip(' 　') for line in lines)
    if trimmed != styled:
        mapping = _remap_after_trim(styled, trimmed, mapping)
        styled = trimmed
    return StyledText(styled, mapping, styled != text)


def _remap_after_trim(before: str, after: str, mapping: list) -> list:
    """Map indices of ``before`` to ``after`` where only edge spaces were removed."""
    position = {}
    j = 0
    for i, char in enumerate(before):
        if j < len(after) and after[j] == char:
            position[i] = j
            j += 1
    return [position.get(value) if value is not None else None for value in mapping]


def recognition_continuation_rows(cues, *, language='') -> frozenset[int]:
    """Indices of recognition output cues that end inside a sentence (``caption_sentence_ends``)."""
    from .caption_sentence_ends import runtime_rows, unfinished_rows
    return unfinished_rows(runtime_rows(cues), language=language)


def add_pause_punctuation(text: str, *, language: str = '', protected_terms=(), math: bool = False,
                          end_mark: bool = True) -> StyledText:
    """添加标点: pause spaces between CJK characters become ，/、; a final 。 or .

    Korean (2026-10-19): spaces separate words, and a Korean subtitle ends
    without a period (Netflix Korean guide), so nothing is added.
    ``end_mark`` is false for a caption whose final mark the user deleted (:func:`cue_end_mark`).
    """
    return _add_pause(text, language, protected_terms, math, end_mark)[0]


def _add_pause(text, language, protected_terms, math, end_mark):
    """(styled, owner, end_at) of :func:`add_pause_punctuation`.

    ``owner[i]`` is the styled index that shows manuscript character ``i``: a pause
    space shows as its comma, a dropped space belongs to the character before it.
    ``end_at`` is the index of the added final mark, or -1."""
    text = str(text or '')
    if not text.strip():
        return _identity(text), list(range(len(text))), -1
    lang = text_language(text, language)
    comma = '、' if lang == 'ja' else '，'
    mask = _protected_mask(text, protected_terms, math)
    formula_end = math and text.rstrip(' 　\n').endswith('$') and mask[len(text.rstrip(' 　\n')) - 1]
    out: list[str] = []
    mapping: list = [None] * len(text)
    owner = [0] * len(text)
    for index, char in enumerate(text):
        if char in SPACES and not mask[index]:
            before = next((text[k] for k in range(index - 1, -1, -1) if text[k] not in SPACES), '')
            after = next((text[k] for k in range(index + 1, len(text)) if text[k] not in SPACES), '')
            if before and after and before != '\n' and after != '\n':
                if _is_cjk(before) and _is_cjk(after):
                    if not out or out[-1] != comma:
                        out.append(comma)
                    owner[index] = len(out) - 1
                    continue
                if before in SENTENCE_MARKS and _is_cjk(after):
                    owner[index] = len(out) - 1
                    continue  # "好！ 我们" -> "好！我们"
        mapping[index] = owner[index] = len(out)
        out.append(char)
    styled = ''.join(out)
    tail = styled.rstrip(' 　\n')
    last_source = len(text.rstrip(' 　\n')) - 1
    end_at = -1
    if end_mark and tail and last_source >= 0:
        last = tail[-1]
        # A Latin line ending in a URL, version or e-mail gets no '.' (it would
        # read as part of it); a full-width 。 is never ambiguous.
        ambiguous = lang == 'en' and mask[last_source] and not formula_end
        if last not in SENTENCE_MARKS and last not in CLOSERS and (last.isalnum() or _is_cjk(last) or formula_end) \
                and not ambiguous and lang != 'ko':
            end_at = len(tail)
            styled = tail + ('。' if lang in {'zh', 'ja'} else '.') + styled[end_at:]
            # Spaces and line breaks after the mark moved one place on.
            mapping = [value + 1 if value is not None and value >= end_at else value for value in mapping]
            owner = [value + 1 if value >= end_at else value for value in owner]
    return StyledText(styled, mapping, styled != text), owner, end_at


def style_text(text: str, mode: str, *, language: str = '', protected_terms=(), math: bool = False,
               convert_math: bool = True, verbatim: bool = False, end_mark: bool = True) -> StyledText:
    """``math`` protects ``$…$`` formulas from punctuation changes and, unless
    ``convert_math`` is false (writing into the manuscript), shows them as Unicode."""
    mode = mode if mode in MODES else MODE_ORIGINAL
    if (verbatim and mode != MODE_ADD) or (mode == MODE_ORIGINAL and EXPRESSIVE_MARKS.isdisjoint(str(text or ""))):
        styled = _identity(str(text or ""))
    elif mode == MODE_NONE:
        styled = strip_sentence_punctuation(text, protected_terms=protected_terms, math=math)
    elif mode == MODE_ADD:
        styled = add_pause_punctuation(text, language=language, protected_terms=protected_terms, math=math,
                                       end_mark=end_mark)
    else:
        styled = strip_sentence_punctuation(text, protected_terms=protected_terms, math=math,
                                            marks=EXPRESSIVE_MARKS, preserve_spacing=True)
    return _with_math(styled) if math and convert_math else styled


def _with_math(styled: StyledText) -> StyledText:
    from .math_text import convert_located
    text, mapping, changed, located = convert_located(styled.text)
    if not changed:
        return styled
    index_map = [mapping[value] if value is not None else None for value in styled.index_map]
    formulas = {}
    if located:
        shown = {index: (a, b) for start, end, a, b in located for index in range(start, end)}
        formulas = {index: shown[value] for index, value in enumerate(styled.index_map) if value in shown}
    return StyledText(text, index_map, True, formulas)


# ----------------------------------------------------------------- project

def mode_from_state(state) -> str:
    value = (state or {}).get(STATE_KEY) if isinstance(state, dict) else None
    mode = value.get('mode') if isinstance(value, dict) else value
    return mode if mode in MODES else MODE_ORIGINAL


def project_mode(project) -> str:
    return mode_from_state(getattr(project, 'studio_state', None) or {})


def state_value(mode: str) -> dict:
    return {'mode': mode if mode in MODES else MODE_ORIGINAL, 'version': 1}


def use_mode(view, mode: str, *, source=None) -> None:
    """Give ``view``, the caller's own copy of a project, another style for one export.

    It counts as a switch made in the workbench: captions typed by hand follow the new
    style too (without the epoch 去除标点 left their marks in the file), and 添加标点
    decides which captions end inside a sentence. That is read from what was heard, which a
    copy made for drawing no longer carries: ``source`` is the project it was taken from."""
    state = view.studio_state
    if mode == mode_from_state(state):
        return
    view.studio_state = {**state, STATE_KEY: dict(state_value(mode), edit_epoch=punctuation_epoch(state) + 1)}
    if mode == MODE_ADD:
        import dataclasses
        from .caption_sentence_ends import automatic_end_marks
        overrides = automatic_end_marks(view if source is None else source, view.cues)
        view.cues = [dataclasses.replace(cue, appearance_override=overrides[cue.id]) if cue.id in overrides else cue
                     for cue in view.cues]


def protected_terms_of(project) -> tuple[str, ...]:
    """Glossary spellings recorded in the project (kept exactly as written)."""
    from ..projects.document_read import read_fields
    metadata = read_fields(project, 'generation_metadata') or {}
    terms = []
    for key in ('canonical_terms', 'glossary_terms'):
        value = metadata.get(key) if isinstance(metadata, Mapping) else None
        if isinstance(value, (list, tuple)):
            terms.extend(str(item) for item in value if isinstance(item, str))
    snapshot = metadata.get('terminology_snapshot')
    if isinstance(snapshot, dict):
        # The recognition snapshot is replaced as a unit. Table painting can
        # request these spellings for each visible row.
        cache = getattr(project, '__dict__', {})
        previous = cache.get('_punctuation_library_terms')
        if previous is None or previous[0] is not snapshot:
            previous = (snapshot, tuple(_library_terms(snapshot)))
            cache['_punctuation_library_terms'] = previous
        terms.extend(previous[1])
    return tuple(dict.fromkeys(terms))


def _library_terms(snapshot):
    for library in snapshot.get('libraries') or ():
        if not isinstance(library, dict):
            continue
        for row in library.get('terms') or ():
            if isinstance(row, dict) and row.get('confirmed', True):
                for word in (row.get('canonical'), *(row.get('aliases') or ()), *(row.get('legal_aliases') or ())):
                    if isinstance(word, str) and any(not ch.isalnum() for ch in word):
                        yield word


def _language_hint(project) -> str:
    try:
        from .language_rules import project_language
        return project_language(project) or ''
    except Exception:
        return ''


def punctuation_epoch(state):
    policy = (state or {}).get(STATE_KEY)
    return policy.get('edit_epoch', 0) if isinstance(policy, dict) else 0


def cue_verbatim(state, cue):
    from ..projects.studio_revisions import FrozenMap
    data = cue.appearance_override or {}
    if isinstance(data, FrozenMap):
        epoch = next((v for k,v in data.items if k=='manual_punctuation_epoch'), None)
    else:
        epoch = data.get('manual_punctuation_epoch')
    current=punctuation_epoch(state)
    if epoch is None and current==0:
        from ..timeline.studio_edit_sequence import source_cue_id_of
        manual=(state or {}).get('manual_caption_text') or {}
        return bool(manual) and manual.get(cue.id,manual.get(source_cue_id_of(cue.id)))==cue.text
    return epoch == current


# 2026-12-13 (user): under 添加标点 the editors and batch replace show the caption as the
# picture does. Deleting the automatic final mark of one caption stores this key in its
# appearance_override; that caption gets no final mark from then on.
# 2026-12-23: 'auto' is the program's own decision that the sentence goes on
# (caption_sentence_ends), made again whenever 添加标点 is chosen. True and False are the
# user's (True also an older recognition's) and stay.
NO_END_MARK_KEY = 'punctuation_no_end_mark'


def cue_end_mark(cue) -> bool:
    """False when the user deleted this caption's automatic final mark."""
    from ..projects.studio_revisions import FrozenMap
    data = getattr(cue, 'appearance_override', None) or {}
    if isinstance(data, FrozenMap):
        value = next((v for k, v in data.items if k == NO_END_MARK_KEY), None)
    else:
        value = data.get(NO_END_MARK_KEY)
    return not value


def add_mode_display(text, *, language='', protected_terms=(), math=False, end_mark=True) -> str:
    """The caption as 添加标点 shows it, formulas left as written: what an editor opens with."""
    return add_pause_punctuation(text, language=language, protected_terms=protected_terms, math=math,
                                 end_mark=end_mark).text


def stored_from_display(manuscript, displayed, *, language='', protected_terms=(), math=False,
                        end_mark=True) -> tuple[str, bool]:
    """(manuscript, end_mark) that 添加标点 shows as ``displayed``.

    ``displayed`` is :func:`add_mode_display` of ``manuscript`` after an edit. An
    automatic comma left alone goes back to the pause space it came from; a deleted one
    takes its space with it; a deleted automatic final mark turns the final mark off.
    Typed text is kept as typed, except a typed final mark 添加标点 would add anyway."""
    import bisect
    from difflib import SequenceMatcher
    manuscript, displayed = str(manuscript or ''), str(displayed or '')
    options = dict(language=language, protected_terms=protected_terms, math=math)
    shown, owner, end_at = _add_pause(manuscript, end_mark=end_mark, **options)
    if displayed == shown.text:
        return manuscript, bool(end_mark)
    chars, typed = [], []
    removed_end = False
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, shown.text, displayed, autojunk=False).get_opcodes():
        if tag == 'equal':
            kept = manuscript[bisect.bisect_left(owner, i1):bisect.bisect_left(owner, i2)]
            chars.extend(kept)
            typed.extend([False] * len(kept))
            continue
        removed_end = removed_end or i1 <= end_at < i2
        chars.extend(displayed[j1:j2])
        typed.extend([True] * (j2 - j1))
    text = ''.join(chars)
    candidates = []
    last = len(text.rstrip(' 　\n')) - 1
    if last >= 0 and typed[last] and text[last] in '。.':
        candidates.append((text[:last] + text[last + 1:], True))
    candidates += [(text, bool(end_mark)), (text, not end_mark)]
    for value, flag in candidates:
        if _add_pause(value, options['language'], protected_terms, math, flag)[0].text == displayed:
            return value, flag
    # 添加标点 turns a typed space between two characters into a comma; its rule wins.
    return text, bool(end_mark) and not removed_end


def display_position(manuscript, position, *, language='', protected_terms=(), math=False, end_mark=True) -> int:
    """The manuscript index shown before styled index ``position`` (a caret in an editor)."""
    import bisect
    owner = _add_pause(manuscript, language, protected_terms, math, end_mark)[1]
    return bisect.bisect_left(owner, int(position))


def display_options(project) -> dict:
    return dict(language=_language_hint(project), protected_terms=protected_terms_of(project),
                math=math_enabled(project))


def add_mode_editing(project) -> bool:
    """Whether original-text editors show and take the 添加标点 text."""
    return project is not None and project_mode(project) == MODE_ADD


def editor_text(project, cue) -> str:
    return add_mode_display(cue.text, end_mark=cue_end_mark(cue), **display_options(project))


def editor_view(project, cue) -> StyledText:
    """:func:`editor_text` with the map from manuscript indices to its characters."""
    return add_pause_punctuation(cue.text, end_mark=cue_end_mark(cue), **display_options(project))


def editor_value(project, cue, displayed) -> tuple[str, bool]:
    """(cue.text, end_mark) to store for ``displayed`` typed into an editor of ``cue``."""
    return stored_from_display(cue.text, displayed, end_mark=cue_end_mark(cue), **display_options(project))


def editor_position(project, text, end_mark, position) -> int:
    return display_position(text, position, end_mark=end_mark, **display_options(project))


def manual_translation_epochs(metadata):
    records = ((metadata or {}).get('translation_records') or {}).get('records') or {}
    return {key:r.get('manual_punctuation_epoch',0) for key,r in records.items()
            if isinstance(r,dict) and r.get('origin')=='manual'}


def translation_verbatim(state, metadata, key):
    from ..timeline.studio_edit_sequence import source_cue_id_of
    metadata = metadata or {}
    epochs = metadata.get('manual_translation_epochs')
    if epochs is not None:
        return epochs.get(key,epochs.get(source_cue_id_of(key))) == punctuation_epoch(state)
    records = (metadata.get('translation_records') or {}).get('records') or {}
    record = records.get(key) or records.get(source_cue_id_of(key)) or {}
    return record.get('origin') == 'manual' and record.get('manual_punctuation_epoch',0) == punctuation_epoch(state)


def _own_field(fields, name):
    """One value of a cue's own (plain or frozen) fields, plain; None when it has none."""
    from ..projects.studio_revisions import FrozenMap, thaw_json
    if isinstance(fields, FrozenMap):
        return next((thaw_json(value) for key, value in fields.items if key == name), None)
    return (fields or {}).get(name)


def _with_fields(fields, updates):
    from ..projects.studio_revisions import FrozenMap, freeze_json, thaw_json
    updated = dict(thaw_json(fields) or {}, **updates)
    return freeze_json(updated) if isinstance(fields, FrozenMap) else updated


def _style_cue(cue, mode, language, terms, math, state=None, metadata=None):
    """Style a display copy, including the shared translation of a split cue.

    What the cue stores by position in a text moves with that text. The marks of an
    ordinary translation move where it is laid out (:meth:`StyledTranslations.shown_marks`):
    an export styles its cues twice, and the project's translations stay as written."""
    import dataclasses
    text = str(cue.text or '')
    changes = {}
    moved = {}
    appearance = getattr(cue, "appearance_override", None)
    if mode != MODE_ORIGINAL or math or not EXPRESSIVE_MARKS.isdisjoint(text):
        styled = style_text(text, mode, language=language, protected_terms=terms, math=math, verbatim=cue_verbatim(state,cue),
                            end_mark=cue_end_mark(cue))
        if styled.changed:
            changes["text"] = styled.text
            marks = _own_field(appearance, "text_marks")
            if marks:
                from ..caption_style.text_marks import shown_marks
                moved["text_marks"] = shown_marks(text, styled, marks)
            transform = getattr(cue, "transform", None)
            if _own_field(transform, "karaoke"):
                from .karaoke_timing import KEY, on_shown_text, timing_of
                timing = timing_of(cue)
                if timing is not None and timing["text"] == text:
                    changes["transform"] = _with_fields(transform, {KEY: on_shown_text(timing, styled)})
    group = _own_field(appearance, "translation_group") if appearance else None
    if group and group.get("text"):
        translated = styled_translation(group["text"], mode, math=math, protected_terms=terms, verbatim=translation_verbatim(state,metadata,cue.id))
        if translated.text != group["text"]:
            moved["translation_group"] = dict(group, text=translated.text)
            layer = _own_field(appearance, "translation")
            if layer and layer.get("text_marks"):
                from ..caption_style.text_marks import shown_marks
                moved["translation"] = dict(layer, text_marks=shown_marks(group["text"], translated, layer["text_marks"]))
    if moved:
        changes["appearance_override"] = _with_fields(appearance, moved)
    if not changes:
        return cue
    params = getattr(type(cue), '__dataclass_params__', None)
    if params is not None and params.frozen:
        return dataclasses.replace(cue, **changes)
    copied = copy.copy(cue)
    for key, value in changes.items():
        setattr(copied, key, value)
    if "text" in changes and not hasattr(copied, "_manuscript_text"):   # an export styles its cues twice
        copied._manuscript_text = text
    return copied


CUES_STYLED_KEY = '_cues_display_styled'


def mark_cues_styled(project) -> None:
    """For a frozen copy whose cue texts are already display text (export and
    playback snapshots): later styling passes leave those cues alone. Converted
    formulas no longer carry ``$``, so a second 不加标点 pass would strip their
    commas. Translations are styled later and are not affected."""
    project.studio_state[CUES_STYLED_KEY] = True


def _cues_already_styled(state) -> bool:
    return isinstance(state, dict) and state.get(CUES_STYLED_KEY) is True


def math_enabled(project) -> bool:
    from .math_text import project_enabled
    return project_enabled(project)


def math_enabled_from_state(state) -> bool:
    from .math_text import enabled_from_state
    return enabled_from_state(state)


def styling_active(state) -> bool:
    """Whether display text can differ from the manuscript for this state."""
    return True


def style_cues(project, cues, *, mode: str | None = None, math: bool | None = None) -> list:
    """Copies of ``cues`` with the project's (or the given) style applied."""
    mode = project_mode(project) if mode is None else mode
    math = math_enabled(project) if math is None else math
    cues = list(cues)
    if _cues_already_styled(getattr(project, 'studio_state', None)):
        return cues
    hint = _language_hint(project)
    terms = protected_terms_of(project)
    return [_style_cue(cue, mode, hint, terms, math, project.studio_state,project.generation_metadata) for cue in cues]


def style_cues_for_state(state, cues, *, language: str = '', metadata=None) -> list:
    """Same as :func:`style_cues` for worker DTOs that carry a state mapping only."""
    mode = mode_from_state(state)
    math = math_enabled_from_state(state)
    cues = list(cues)
    if _cues_already_styled(state):
        return cues
    holder = type('_Holder', (), {})()
    holder.studio_state = state
    holder.generation_metadata = metadata or {}
    terms = protected_terms_of(holder)
    return [_style_cue(cue, mode, language, terms, math,state,metadata) for cue in cues]


def style_translation(text: str, mode: str, *, math: bool = False, protected_terms=(), verbatim=False) -> str:
    """Translations already come punctuated; only 不加标点 changes them (formulas
    are converted when the math switch is on)."""
    return styled_translation(text, mode, math=math, protected_terms=protected_terms, verbatim=verbatim).text


def styled_translation(text: str, mode: str, *, math: bool = False, protected_terms=(), verbatim=False) -> StyledText:
    """:func:`style_translation` with the map from the translation as written."""
    if verbatim or mode == MODE_ADD or (mode == MODE_ORIGINAL and EXPRESSIVE_MARKS.isdisjoint(str(text or ""))):
        styled = _identity(str(text or ''))
    else:
        styled = strip_sentence_punctuation(text, math=math, protected_terms=protected_terms,
            marks=PLAIN_MARKS if mode == MODE_NONE else EXPRESSIVE_MARKS,
            preserve_spacing=mode != MODE_NONE)
    return _with_math(styled) if math else styled


def style_translations(state, translations, *, protected_terms=(), metadata=None):
    mode = mode_from_state(state)
    math = math_enabled_from_state(state)
    if (mode == MODE_ADD and not math) or not translations:
        return translations
    return {key: style_translation(value, mode, math=math, protected_terms=protected_terms, verbatim=translation_verbatim(state,metadata,key))
            for key, value in dict(translations).items()}


class StyledTranslations(Mapping):
    """``style_translations`` for the captions that are asked for.

    One visible caption of a 10,000-caption project used to style every translation."""
    def __init__(self, state, translations, *, protected_terms=(), metadata=None):
        self.source, self.state, self.metadata, self.terms = translations, state, metadata, protected_terms
        self.mode, self.math = mode_from_state(state), math_enabled_from_state(state)
        self.known = {}

    def _styled(self, key):
        return styled_translation(self.source[key], self.mode, math=self.math, protected_terms=self.terms,
                                  verbatim=translation_verbatim(self.state, self.metadata, key))

    def __getitem__(self, key):
        if key not in self.known:
            self.known[key] = self._styled(key).text
        return self.known[key]

    def shown_marks(self, key, marks):
        """``marks`` of the translation as written, on the text this mapping gives for ``key``."""
        if self[key] == self.source[key]:
            return marks
        from ..caption_style.text_marks import shown_marks
        return shown_marks(self.source[key], self._styled(key), marks)

    def __contains__(self, key):
        return key in self.source

    def __iter__(self):
        return iter(self.source)

    def __len__(self):
        return len(self.source)

    def __bool__(self):
        return bool(self.source)


def preview_rows(project=None, mode: str = MODE_ADD, limit: int = 3) -> list[tuple[str, str]]:
    """(manuscript, styled) pairs for the choice preview: real cues when there
    are any, otherwise built-in examples that show the protected symbols."""
    rows = []
    if project is not None:
        hint = _language_hint(project)
        terms = protected_terms_of(project)
        math = math_enabled(project)
        cues = list(getattr(project, 'cues', []) or [])
        flags = {}
        if mode == MODE_ADD:
            from .caption_sentence_ends import automatic_end_marks
            flags = automatic_end_marks(project, cues)
        for cue in cues[:200]:
            if not str(cue.text or '').strip():
                continue
            styled = style_text(cue.text, mode, language=hint, protected_terms=terms, math=math,
                                end_mark=not flags[cue.id].get(NO_END_MARK_KEY) if cue.id in flags else cue_end_mark(cue))
            rows.append((cue.text, styled.text))
            if len(rows) >= limit:
                break
    if not rows:
        samples = ('大家好 今天来玩 v1.2.3 版本 胜率提升到 98.5% 了', '真的吗？我们上 bilibili.com 看看，好不好。',
                   "It's 12:30 now, see you at the U.S. server!")
        rows = [(sample, style_text(sample, mode).text) for sample in samples[:limit]]
    return rows


def default_mode_for_new_tasks(settings: dict) -> str:
    value = ((settings or {}).get('switches') or {}).get('subtitle_punctuation')
    return value if value in MODES else MODE_ORIGINAL
