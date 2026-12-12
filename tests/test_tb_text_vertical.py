"""Vertical text as the engine sets and draws it (2026-12-11, motion workbench M4).

``para.dir`` = "vertical": characters go down, columns go from right to left. The table below says where each
character of the clreq / jlreq cases stands: the cell exactly, the ink to a hundredth of the size. It holds for
a font with vertical forms (Source Han Sans) and for one without any (ZCOOL QingKe HuangYou), and every row was
compared with Chromium's ``writing-mode: vertical-rl`` when it was written. Where the two differ, the table
has ours and the comment says why.

The tests need the built extension module and are skipped with the reason when it is not built, or was built
before vertical text. No graphics adapter needed.
"""

from __future__ import annotations

import hashlib
import json
import random
import threading

import numpy as np
import pytest

from tests.test_tb_text_engine import CJK, HEAVY, Engine, native  # noqa: F401 - native is a fixture

PLAIN = 'ZCOOLQingKeHuangYou-Regular.ttf'       # no vert, no vmtx, no VORG
SIZE, RIGHT, TOP = 100, 180, 20                 # the first column of a table row: its right edge and its top


@pytest.fixture(scope='module')
def text(native):  # noqa: F811
    made = Engine(native)
    try:
        made.layout(made.frame('字', para={'dir': 'vertical'}))
    except ValueError as error:
        if 'unknown field "dir"' not in str(error):
            raise
        pytest.skip('the engine module was built before vertical text: python -X utf8 scripts/build_native_engine.py')
    return made


def column(text, content, font=CJK, size=SIZE, **changes):
    """One column from the top right corner of a narrow layer, 25 % of its width beside the characters."""
    frame = text.frame(content, font, size, layer=(200, 1000), frame={'x': 200 - .2 * SIZE + .25 * size, 'y': TOP, 'valign': 'top'},
                       para={'dir': 'vertical', 'align': 'start', 'leading': 1.5, 'squeeze': False})
    return changed(frame, changes)


def changed(frame, changes):
    out = dict(frame)
    for key, value in changes.items():
        out[key] = {**out[key], **value} if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def cells(text, frame):
    """[(the characters, where the cell starts, how long it is)], in hundredths of the size."""
    answer, size = text.layout(frame), frame['style']['size']
    return [(frame['text'][c['start']:c['end']], round((c['y'] - TOP) / size * 100), round(c['h'] / size * 100)) for c in answer['clusters']]


def sits(text, frame):
    return [(frame['text'][c['start']:c['end']], c['sits']) for c in text.layout(frame)['clusters']]


def inks(text, frame):
    """The ink of each cell of one column: left, top, right, bottom from its centre line and its upper edge."""
    alpha = text.draw(frame)[..., 3]
    answer, found = text.layout(frame), []
    for cluster in answer['clusters']:
        top, centre = round(cluster['y']), round(answer['lines'][cluster['line']]['baseline'])
        rows, columns = np.nonzero(alpha[max(0, top):round(cluster['y'] + cluster['h'])] > 127)
        found.append((int(columns.min()) - centre, int(rows.min()), int(columns.max()) + 1 - centre, int(rows.max()) + 1) if len(rows) else None)
    return found


GUO, GUO_PLAIN = (-42, 8, 42, 97), (-33, 7, 34, 99)
# text, squeeze, [(characters, cell start, cell length, ink from the centre line and the cell's top)]
PLACES = {
    'stops in the upper right corner': (CJK, '国，。、', False, [
        ('国', 0, 100, GUO), ('，', 100, 100, (15, 2, 36, 37)), ('。', 200, 100, (15, 6, 45, 37)), ('、', 300, 100, (16, 5, 45, 33))]),
    'corner brackets': (CJK, '「国」『国』', False, [
        ('「', 0, 100, (-23, 65, 48, 97)), ('国', 100, 100, GUO), ('」', 200, 100, (-48, 4, 23, 37)),
        ('『', 300, 100, (-19, 62, 47, 97)), ('国', 400, 100, GUO), ('』', 500, 100, (-47, 3, 19, 39))]),
    'other brackets': (CJK, '（国）《国》【】', False, [
        ('（', 0, 100, (-48, 68, 48, 95)), ('国', 100, 100, GUO), ('）', 200, 100, (-48, 5, 48, 32)), ('《', 300, 100, (-47, 53, 47, 97)),
        ('国', 400, 100, GUO), ('》', 500, 100, (-47, 3, 47, 47)), ('【', 600, 100, (-47, 67, 47, 97)), ('】', 700, 100, (-47, 3, 47, 34))]),
    # Chromium has · 5/100 to the left; ours is on the centre line
    'colon, marks, middle dot, wave, long vowel': (CJK, '：；！？·～ー', False, [
        ('：', 0, 100, (14, 11, 31, 76)), ('；', 100, 100, (12, 11, 33, 92)), ('！', 200, 100, (15, 6, 30, 81)), ('？', 300, 100, (-2, 5, 47, 81)),
        ('·', 400, 100, (-12, 39, 12, 62)), ('～', 500, 100, (-14, 4, 14, 96)), ('ー', 600, 100, (-7, 10, 5, 88))]),
    # and the dash and the dots too: ours run down the centre line, two characters long
    'dash and ellipsis': (CJK, '国——国……国', False, [
        ('国', 0, 100, GUO), ('——', 100, 200, (-2, 7, 2, 193)), ('国', 300, 100, GUO),
        ('…', 400, 100, (-7, 10, 7, 91)), ('…', 500, 100, (-7, 10, 7, 91)), ('国', 600, 100, GUO)]),
    'curly quotes become corner brackets': (CJK, '“国”‘国’', False, [
        ('“', 0, 100, (-19, 62, 47, 97)), ('国', 100, 100, GUO), ('”', 200, 100, (-47, 3, 19, 39)),
        ('‘', 300, 100, (-23, 65, 48, 97)), ('国', 400, 100, GUO), ('’', 500, 100, (-48, 4, 23, 37))]),
    # Chromium sets turned letters 5/100 to the left; ours share the Chinese characters' box
    'letters lie on their side': (CJK, '国Ag国', False, [
        ('国', 0, 100, GUO), ('A', 100, 62, (-38, 0, 36, 62)), ('g', 162, 58, (-63, 5, 18, 57)), ('国', 220, 100, GUO)]),
    # Chromium has the 12 6/100 lower; ours is in the middle of its cell
    'two digits in one cell, four lie': (CJK, '12月2026', False, [
        ('12', 0, 100, (-44, 15, 46, 88)), ('月', 100, 100, (-47, 9, 33, 96)), ('2', 200, 57, (-38, 4, 37, 52)), ('0', 257, 57, (-40, 5, 37, 52)),
        ('2', 314, 57, (-38, 4, 37, 52)), ('6', 371, 57, (-39, 5, 37, 53))]),
    'one digit and small kana': (CJK, '1ぁっゃ', False, [
        ('1', 0, 100, (-20, 14, 22, 88)), ('ぁ', 100, 100, (-18, 17, 45, 83)), ('っ', 200, 100, (-23, 27, 44, 78)), ('ゃ', 300, 100, (-23, 17, 46, 86))]),
    'marks in a row give up their empty halves': (CJK, '国」，「国', True, [
        ('国', 0, 100, GUO), ('」', 100, 50, (-48, 4, 23, 37)), ('，', 150, 50, (15, 2, 36, 37)), ('「', 200, 100, (-23, 65, 48, 97)), ('国', 300, 100, GUO)]),
    'a stop before a bracket, and ！？ keep theirs': (CJK, '。）国！？国', True, [
        ('。', 0, 50, (15, 6, 45, 37)), ('）', 50, 100, (-48, 5, 48, 32)), ('国', 150, 100, GUO),
        ('！', 250, 100, (15, 6, 30, 81)), ('？', 350, 100, (-2, 5, 47, 81)), ('国', 450, 100, GUO)]),
    # a font without vertical forms: Chromium leaves the brackets and the stops as they are in a line
    'no vertical forms: stops': (PLAIN, '国，。、', False, [
        ('国', 0, 100, GUO_PLAIN), ('，', 100, 100, (24, 2, 36, 24)), ('。', 200, 100, (22, 3, 36, 22)), ('、', 300, 100, (26, 2, 36, 18))]),
    'no vertical forms: brackets': (PLAIN, '「国」（国）', False, [
        ('「', 0, 100, (-40, 54, 50, 82)), ('国', 100, 100, GUO_PLAIN), ('」', 200, 100, (-40, 18, 50, 46)),
        ('（', 300, 100, (-48, 63, 43, 83)), ('国', 400, 100, GUO_PLAIN), ('）', 500, 100, (-48, 17, 43, 38))]),
    'no vertical forms: marks': (PLAIN, '：！？', False, [
        ('：', 0, 100, (-5, 25, 5, 74)), ('！', 100, 100, (-6, 8, 6, 99)), ('？', 200, 100, (-33, 7, 1, 88))]),
    'no vertical forms: digits': (PLAIN, '12月26号', False, [
        ('12', 0, 100, (-37, 17, 34, 89)), ('月', 100, 100, (-33, 7, 25, 99)), ('26', 200, 100, None), ('号', 300, 100, None)]),
}


@pytest.mark.parametrize('name', PLACES)
def test_every_mark_stands_where_chinese_and_japanese_typography_puts_it(text, name):
    font, content, squeeze, rows = PLACES[name]
    frame = column(text, content, font, para={'squeeze': squeeze})
    assert cells(text, frame) == [row[:3] for row in rows]
    for (characters, _start, _length, wanted), seen in zip(rows, inks(text, frame)):
        if wanted is not None:
            assert seen == pytest.approx(wanted, abs=1.01), characters


def test_the_answer_of_a_column(text):
    answer = text.layout(column(text, '国12月A\n字'))
    first, second = answer['lines']
    assert answer['dir'] == 'vertical' and first['w'] == pytest.approx(150) and first['y'] == pytest.approx(TOP)
    assert second['x'] + second['w'] == pytest.approx(first['x']), 'the next column is at the left'
    assert first['baseline'] == pytest.approx(first['x'] + first['w'] / 2) and first['h'] == pytest.approx(362, abs=1)
    assert answer['block'] == pytest.approx([second['x'], TOP, 300, first['h']])
    assert [c['sits'] for c in answer['clusters']] == ['upright', 'combined', 'upright', 'turned', 'upright']
    stops = answer['clusters'][1]['stops']
    assert len(stops) == 3 and stops == sorted(stops) and stops[0] >= first['x'] and stops[2] <= first['x'] + first['w']


def test_digits_share_a_cell_when_asked_to(text):
    def seen(content, tcy=None, spans=()):
        frame = column(text, content, spans=list(spans))
        if tcy is not None:
            frame['para']['tcy'] = tcy
        return [(characters, how) for characters, how in sits(text, frame) if how == 'combined']
    assert seen('12月') == [('12', 'combined')] and seen('12月', 0) == [] and seen('123号') == []
    assert seen('123号', 3) == [('123', 'combined')] and seen('2026年', 3) == [] and seen('2026年', 4) == [('2026', 'combined')]
    assert seen('A12号') == [] and seen('3.14元') == [], 'only a number that stands alone'
    assert seen('第12回', spans=[dict(start=1, end=3, tcy=False)]) == []
    assert seen('好OK吗', spans=[dict(start=1, end=3, tcy=True)]) == [('OK', 'combined')]
    for content, tcy in (('12', 2), ('123', 3), ('2026', 4)):           # a combined cell is one character long and one wide
        frame = column(text, content, CJK, para={'tcy': tcy})
        (cell,), (ink,) = cells(text, frame), inks(text, frame)
        assert cell == (content, 0, 100) and ink[0] >= -51 and ink[2] <= 51, content


def test_a_line_takes_no_notice_of_what_is_for_columns(text):
    plain = text.frame('第12回，山神庙', CJK, 60)
    asked = changed(plain, {'para': {'dir': 'horizontal', 'tcy': 4}, 'spans': [dict(start=1, end=3, tcy=True)]})
    assert np.array_equal(text.draw(plain), text.draw(asked)) and 'dir' not in text.layout(asked)
    round_ = changed(plain, {'path': {'source': {'type': 'ellipse', 'cx': 300, 'cy': 100, 'rx': 120, 'ry': 60}}})
    assert np.array_equal(text.draw(round_), text.draw(changed(round_, {'para': {'dir': 'vertical'}}))), 'a path has its own direction'


def test_no_column_starts_with_a_stop_or_ends_with_an_opening_bracket(text):
    for content, height in (('床前明月光，疑是', 5), ('他说道：「明月」好', 5), ('一二三四」五六', 4), ('一二三「四五六', 4)):
        frame = column(text, content, frame={'h': height * SIZE}, para={'kinsoku': 'strict'})
        lines = [content[line['start']:line['end']] for line in text.layout(frame)['lines']]
        assert len(lines) > 1 and ''.join(lines) == content
        assert not any(line[0] in '，。」：' for line in lines[1:]) and not any(line[-1] in '「' for line in lines[:-1]), lines
    frame = column(text, '一二三四」五六', frame={'h': 4 * SIZE}, para={'kinsoku': 'off'})
    assert [frame['text'][line['start']:line['end']] for line in text.layout(frame)['lines']][1][0] == '」'


def test_where_columns_stand_in_their_box(text):
    def lines(align, valign='top', **frame):
        made = column(text, '一二\n三', size=50, frame={'x': 100, 'y': 300, 'valign': valign, **frame}, para={'align': align})
        return text.layout(made)['lines']
    assert [line['y'] for line in lines('start', h=400)] == pytest.approx([300, 300])
    assert [line['y'] for line in lines('center', h=400)] == pytest.approx([450, 475])
    assert [line['y'] for line in lines('end', h=400)] == pytest.approx([600, 650])
    assert [line['y'] for line in lines('center')] == pytest.approx([250, 275]), 'no height: y is the middle'
    assert [line['x'] for line in lines('start')] == pytest.approx([25, -50]), 'top: the first column ends at x'
    assert [line['x'] for line in lines('start', 'bottom')] == pytest.approx([175, 100]), 'bottom: the last one starts there'
    assert [line['x'] for line in lines('start', 'middle')] == pytest.approx([100, 25])
    frame = column(text, '一二三四五六七', size=100, frame={'h': 450}, para={'align': 'justify'})
    answer = text.layout(frame)
    ends = [max(c['y'] + c['h'] for c in answer['clusters'] if c['line'] == index) for index in (0, 1)]
    assert ends[0] == pytest.approx(TOP + 450, abs=.5) and ends[1] == pytest.approx(TOP + 300, abs=.5), 'all but the last column are full'


def test_everything_the_card_can_put_on_a_line_works_on_a_column(text):
    """The document model's own frames: every look and every animation changes the picture, none is refused."""
    from twobyteasr.timeline import content_text as ct
    from twobyteasr.timeline import text_presets as tp
    font = text.font(HEAVY)
    base = ct.clean(dict(kind='text', doc=dict(size=[640, 640], text='第12回，' + chr(10) + '风雪山神庙', para=dict(dir='vertical'),
                                               frame=dict(x=320, y=320, w=None, h=None, valign='middle'))))
    assert ct.is_vertical(base)

    def drawn(layer, at):
        pixels = text.draw(json.loads(ct.frame_json(layer, at, lambda _font: font)))
        assert pixels[..., 3].any()
        return hashlib.sha256(pixels.tobytes()).hexdigest()
    plain = drawn(base, 400)
    looks = {kind: drawn(tp.apply_look(base, kind), 400) for kind in tp.LOOKS}
    assert len(set(looks.values())) == len(looks)
    moving = {kind: drawn(tp.apply_anim(base, kind, 0, 800), 300) for kind in tp.ANIMS}
    assert len({plain, *moving.values()}) == len(moving) + 1, moving


def test_a_column_is_the_same_twice_and_from_four_threads(text):
    frame = column(text, '第12回，“风雪”\n山神庙——Remix', HEAVY, 60, animators=[])
    first = text.draw(frame).tobytes()
    found, problems = [], []

    def work():
        try:
            for _ in range(4):
                found.append(text.draw(frame).tobytes() == first)
        except Exception as error:  # noqa: BLE001 - told below
            problems.append(error)
    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not problems and len(found) == 16 and all(found)


@pytest.mark.parametrize('changes, named', [
    ({'para': {'dir': 'up'}}, 'para.dir'), ({'para': {'dir': 3}}, 'para.dir'), ({'para': {'tcy': 5}}, 'para.tcy'),
    ({'para': {'tcy': 'two'}}, 'para.tcy'), ({'spans': [dict(start=0, end=1, tcy=2)]}, 'tcy'), ({'style': {'tcy': 'yes'}}, 'tcy')])
def test_a_refusal_names_the_field(text, changes, named):
    with pytest.raises(ValueError, match=named):
        text.layout(column(text, '字', **changes))


def test_odd_columns_do_not_stop_the_engine(text):
    dice = random.Random(20261211)
    pieces = [*'国字，。、「」『』（）：；！？·～ー—…“”‘’ぁっゃ1290Ag&% \n\t', '12', '2026', 'Hello', '１２', '𠮷', '👨‍👩‍👧', 'ا', '́', '‍', '↑', '㎏', '①']
    for _ in range(300):
        content = ''.join(dice.choice(pieces) for _ in range(dice.randint(0, 24)))
        units = len(content.encode('utf-16-le')) // 2
        spans = [dict(start=0, end=dice.randint(1, units), tcy=dice.choice([True, False]))] if units and dice.random() < .4 else []
        frame = column(text, content, dice.choice((CJK, PLAIN)), dice.choice((1, 12, 47.5, 180)), spans=spans,
                       frame={'h': dice.choice((None, 1, 90, 700)), 'valign': dice.choice(('top', 'middle', 'bottom'))},
                       para={'align': dice.choice(('start', 'center', 'end', 'justify')), 'tcy': dice.choice((0, 2, 3, 4)),
                             'squeeze': dice.random() < .5, 'kinsoku': dice.choice(('strict', 'normal', 'loose', 'off'))})
        try:
            answer = text.layout(frame)
        except ValueError as error:
            assert 'spans' in str(error) or 'tcy' in str(error), error      # a combined cell holds eight characters
            continue
        text.draw(frame)
        ranges = sorted((c['start'], c['end']) for c in answer['clusters'])
        assert all(before[1] <= after[0] for before, after in zip(ranges, ranges[1:])), content
