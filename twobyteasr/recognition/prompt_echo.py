"""Qwen sometimes writes its own instructions down as if somebody had said them.

Every Chinese window goes out with a sentence of instructions (``asr.build_qwen_asr_context``): the scene, the file name and
the user's names. In sound without speech the model may return that sentence, the file name alone, or the whole list of names.
The wording is read from the context that was really sent, so a changed prompt needs no change here. Single names and a file
name inside a longer text are things people do say; only a stretch of the sentence, or neighbours of the list in the order
they were sent, is a copy.

The local worker listens to such a window once more without the prompt and keeps that answer. A cloud service would charge for
a second question, so there a line is left out only when nothing but the prompt is in it.
"""
import re

LETTERS = 8           # so many letters in a row of the instructions
SCENE_LETTERS = 20    # the scene is written in English words that may be said ("language")
IN_ORDER = 5          # so many neighbours of the list of names
INTERJECTIONS = frozenset('嗯啊哦呃哎唉噢喔欸诶哈呀额唔')

_TITLE = re.compile(r'素材名称《(.*?)》。', re.S)
_SCENE = re.compile(r'当前字幕场景：(.*?)。(?=素材名称《)', re.S)
_NAMES = re.compile(r'(?:专名写法：|未听到时不要补写。|这些专名的读音：|保持大小写和数字）：)(.*?)(?=。|$|仅供参考的专名写法)', re.S)


def _plain(text):
    return ''.join(c for c in str(text or '').casefold() if c.isalnum())


def _pieces(context):
    """(title, names in their order, [(wording, letters needed)]) of the context that was sent."""
    rest = str(context or '')
    title = _TITLE.search(rest)
    scene = _SCENE.search(rest)
    lists = [match.group(1).split('、') for match in _NAMES.finditer(rest)]
    wording = []
    if scene:
        wording.append((_plain(scene.group(1)), SCENE_LETTERS))
        rest = rest.replace(scene.group(1), '|', 1)
    if title:
        rest = rest.replace('素材名称《' + title.group(1) + '》', '|', 1)
    for names in lists:
        rest = rest.replace('、'.join(names), '|', 1)
    wording += [(_plain(piece), LETTERS) for piece in rest.split('|')]
    return (_plain(title.group(1)) if title else '',
            [[name for name in map(_plain, names) if name] for names in lists],
            [(piece, need) for piece, need in wording if len(piece) >= need])


def kind(text, context):
    """'prompt' when a piece of the instructions stands in ``text``, 'title' when it is the file name and nothing else, or ''."""
    said = _plain(text)
    if not said or not context:
        return ''
    title, lists, wording = _pieces(context)
    for piece, need in wording:
        if any(piece[i:i + need] in said for i in range(len(piece) - need + 1)):
            return 'prompt'
    for names in lists:
        if any(''.join(names[i:i + IN_ORDER]) in said for i in range(len(names) - IN_ORDER + 1)):
            return 'prompt'
    # A date in front of the file name is often left out.
    return 'title' if len(said) >= 3 and title.endswith(said) else ''


def second_is_better(found, first, second):
    """Whether the answer without the prompt replaces the first one.

    A file name can really be said. When the second listening heard words of about the same length, somebody spoke and
    the first answer has the better spelling.
    """
    if found == 'prompt':
        return True
    a, b = _plain(first), _plain(second)
    return set(b) <= INTERJECTIONS or not len(a) <= 2 * len(b) <= 4 * len(a)


def only_prompt(text, context):
    """True when hardly anything is left of a copied text once the prompt is taken out."""
    if kind(text, context) != 'prompt':
        return False
    said, sent = _plain(text), _plain(context)
    left = i = 0
    while i < len(said):
        size = 0
        while i + size < len(said) and said[i:i + size + 1] in sent:
            size += 1
        if size >= 4:
            i += size
        else:
            left += 1
            i += 1
    return left <= 4


def without_prompt(rows, context):
    """(kept rows, number left out) for the lines of a cloud service."""
    if not context:
        return rows, 0
    kept = [row for row in rows if row.get('cloud_gap') or not only_prompt(row.get('text'), context)]
    return kept, len(rows) - len(kept)
