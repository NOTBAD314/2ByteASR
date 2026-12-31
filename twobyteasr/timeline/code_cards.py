"""The picture cards that come with the program, 「游戏工牌」 (2026-12-23).

A card is a page of a code clip like any other, written once: an AI fills in words and numbers instead of writing the
page. The user picked this look from three. The pages are ``assets/code-cards``; each is put together with the parts all
of them share, so what is drawn and kept with a project is one whole page that needs nothing from here later.
"""
from __future__ import annotations

import re
from pathlib import Path

STYLE = '游戏工牌'
_PART = re.compile(r'\{\{part:([a-z.]+)\}\}')
_X = dict(key='x', label='左右位置（%）', type='number', min=0, max=100)
_INK = dict(key='ink', label='强调色', type='colour')
_TITLE = dict(key='title', label='标题', type='text', max=14)


def _number(key, label, low, high):
    return dict(key=key, label=label, type='number', min=low, max=high)


def _text(key, label, most):
    return dict(key=key, label=label, type='text', max=most)


CARDS = {
    'tally': dict(
        name='收集进度', seconds=3,
        when='「还差几个」「抽到第 5 个」。一排吊牌从画面上边垂下来，有的亮着，没有的是问号',
        params='total 一共几个（最多 12），have 已经有几个，add 这次多几个（0 就让还没有的依次亮一下），add_at 第几秒翻开（对准画面里得到的那一刻），'
               'note 下面的小字（{left} 会变成还差几个，留空就不写），letter 牌子角上的字母，x 左右位置，0 到 100',
        images='portrait：角色或物品的头像，方的最好。不给就写 letter',
        fields=[_number('total', '一共几个', 1, 12), _number('have', '已经有几个', 0, 12), _number('add', '这次多几个', 0, 12),
                _number('add_at', '第几秒翻开', 0, 60), _text('note', '下面的字', 16), _text('letter', '角上的字母', 2), _X, _INK]),
    'mark': dict(
        name='框出一处', seconds=2.4,
        when='让人看画面里的一个数字或一个按钮。四个角收拢，下面划一道',
        params='x、y 是中心，w、h 是大小，都是画面的百分之几（0 到 100），照 look_at_timeline 看到的位置填；line 要不要下面那一道',
        images='',
        fields=[_X, _number('y', '上下位置（%）', 0, 100), _number('w', '宽（%）', 1, 100), _number('h', '高（%）', 1, 100), _INK]),
    'sum': dict(
        name='算式', seconds=5,
        when='把几个数算给人看：「180 抽 ÷ 5 个 = 36 抽一个」。答案由软件算，不用你算',
        params='title 标题，title_small 旁边的英文小字（可以留空），a、a_unit、op（÷ × − +）、b、b_unit，answer_unit 答案后面的字，decimals 答案留几位小数，'
               'answer_at 第几秒亮出答案（对准说出答案的那一刻，至少 1.6），bar_max 大于 0 时下面多一条，答案占它的几成，bar_unit、bar_word 是这一条左右的字，letter 头像角上的字母，x 左右位置',
        images='portrait：b 是 1 到 5 的整数时，排成 b 张头像',
        fields=[_TITLE, _number('a', '第一个数', -1e6, 1e6), _text('a_unit', '它的单位', 6),
                dict(key='op', label='怎么算', type='choice', choices=['÷', '×', '−', '+']), _number('b', '第二个数', -1e6, 1e6),
                _text('b_unit', '它的单位', 6), _text('answer_unit', '答案后面的字', 8),
                _number('answer_at', '第几秒出答案', 0, 60), _number('bar_max', '下面那条到几（0 不要）', 0, 1e6),
                _text('bar_word', '那条右边的字', 14), _X, _INK]),
    'note': dict(
        name='说明牌', seconds=4,
        when='一两句要记住的话：规则、目标、条件。字幕已经说了的不要再写一遍',
        params='title 标题，line1、line2、line3 每行一句，空的不出现，每行不超过 14 个字，title_small 标题旁的英文小字（可以留空），x 左右位置',
        images='',
        fields=[_TITLE, _text('line1', '第一行', 24), _text('line2', '第二行', 24), _text('line3', '第三行', 24), _X, _INK]),
}


def _folder() -> Path:
    from ..runtime_paths import detect_install_root
    return detect_install_root() / 'assets' / 'code-cards'


def page(key) -> str:
    """The whole page of a card, with ``{{image:portrait}}`` where a picture may stand."""
    def read(name):
        return (_folder() / name).read_text('utf-8')
    return _PART.sub(lambda found: read(found[1]).strip(), read(f'{key}.html'))


def told() -> list[dict]:
    """The cards as the writing guide lists them."""
    from ..rendering.page_frames import values_in
    return [dict(card=key, name=card['name'], when=card['when'], params=card['params'], images=card['images'],
                 defaults=values_in(page(key))) for key, card in CARDS.items()]
