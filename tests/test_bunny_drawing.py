"""兔白's drawings in the window (2026-12-21): cards from checked data, clicks both ways, resting, no browser."""
from __future__ import annotations

import time

import pytest

from twobyteasr.app import bunny_draw_data as draw

DATA = dict(draw.EMPTY, title='第三期', seconds=2892.0, cue_count=3, per_minute=[12.0] * 49,
            speakers=[dict(name='主播', talk_seconds=900.0), dict(name='嘉宾', talk_seconds=300.0)],
            cues=[dict(start=1052.1, end=1054.0, speaker='主播', text='你往哪边跑'), dict(start=1054.6, end=1056.9, speaker='主播', text='他往左，左边！'),
                  dict(start=1055.3, end=1056.8, speaker='嘉宾', text='跑了</script>跑了')],
            issues=[dict(at=134.0, kind='数字', text='三楼'), dict(at=1062.0, kind='抢话', text='他往左'), dict(at=1085.0, kind='名字', text='寂静岭')])


# ---- cards -------------------------------------------------------------------------------------------------
def test_a_card_gets_its_numbers_from_the_project_not_from_the_ai():
    card = draw.card_from({'kind': 'map', 'parts': [[1]], 'title': '哪里'}, DATA)
    assert card['step'] == 240 and len(card['parts']) == 13 and card['at'] == 4 and card['title'] == '哪里'
    assert [len(part) for part in card['parts']] == [1, 0, 0, 0, 2] + [0] * 8
    assert [item['value'] for item in draw.card_from('numbers', DATA)['items']] == ['3', '2', '3']
    size = draw.card_from({'kind': 'size', 'mbps': 9999}, DATA)
    assert size['mbps'] == 60 and 'GB' in draw.card_words(size, DATA)[0]


def test_two_people_at_once_are_marked():
    card = draw.card_from({'kind': 'lanes', 'from': '17:30', 'to': '17:40'}, DATA)
    assert card['from'] == 1050 and [lane['name'] for lane in card['lanes']] == ['主播', '嘉宾']
    assert [cue['hot'] for lane in card['lanes'] for cue in lane['cues']] == [False, True, True]


@pytest.mark.parametrize('raw', [None, [], 'nothing', {'kind': 'map'}, {'kind': 'size'}, {'kind': 'lanes', 'from': 'x'}, {'kind': 'steps', 'items': ['一']},
                                 {'kind': 'chart', 'items': [{'label': 'a', 'value': 'much'}, {'label': 'b', 'value': float('nan')}]},
                                 {'kind': 'diff', 'before': '一样', 'after': '一样'}, {'kind': 'compare', 'items': [{'title': '只有一个', 'rows': ['x']}]}])
def test_nothing_is_drawn_from_half_a_card(raw):
    assert draw.card_from(raw, draw.EMPTY) is None


def test_every_kind_has_plain_words():
    raws = [{'kind': 'map'}, {'kind': 'lanes', 'from': 1050}, {'kind': 'numbers'}, {'kind': 'steps', 'items': ['一', '二'], 'now': 2},
            {'kind': 'compare', 'items': [{'title': 'A', 'rows': ['MOSS']}, {'title': 'B', 'rows': [{'name': 'Qwen3', 'note': '对齐'}]}]},
            {'kind': 'chart', 'items': [{'label': 'a', 'value': '1,200'}, {'label': 'b', 'value': 2}], 'unit': ' 秒'},
            {'kind': 'diff', 'before': '静冈岭', 'after': '寂静岭'}, {'kind': 'check', 'items': [{'text': '一', 'done': True}, '二']},
            {'kind': 'size'}, {'kind': 'style'}]
    assert [raw['kind'] for raw in raws] == list(draw.KINDS)
    for raw in raws:
        card = draw.card_from(raw, DATA)
        assert card and all(isinstance(row, str) and row for row in draw.card_words(card, DATA)), raw
    assert draw.card_from(raws[4], DATA)['items'][0]['rows'][0]['logo'].startswith('data:image/png')


def test_words_can_never_become_code():
    page = draw.page(':root{}', DATA, card=draw.card_from({'kind': 'steps', 'items': ['</script><script>alert(1)</script>', '二']}, DATA))
    assert '</script><script>alert' not in page and '跑了\\u003c/script>跑了' in page


def test_an_ai_only_sees_what_it_may_read():
    told, hidden = draw.shape(DATA, with_text=True), draw.shape(DATA, with_text=False)
    assert '你往哪边跑' in told and '主播' in told
    assert '你往哪边跑' not in hidden and '主播' not in hidden and '48:12' in hidden
    assert '没有打开工程' in draw.shape(draw.EMPTY, with_text=True)


@pytest.mark.parametrize('text,seconds', [('17:42', 1062), ('1:02:03', 3723), (95.5, 95.5), ('17：42', 1062), ('soon', None), (-3, None), (True, None)])
def test_times(text, seconds):
    assert draw.seconds_of(text) == seconds


# ---- the widget, with the real browser ---------------------------------------------------------------------------
@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def browser():
    from twobyteasr.rendering import page_browser
    try:
        page_browser.find_browser()
    except page_browser.BrowserMissing as missing:
        pytest.skip(str(missing))
    yield page_browser
    from twobyteasr.app.bunny_drawing import close_drawings
    close_drawings()


def until(app, condition, seconds=10.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    assert condition()


@pytest.fixture
def show(app, browser):
    from twobyteasr.app.bunny_drawing import DrawingView
    from twobyteasr.design.chat_colours import chat_colours
    made = []

    def show(card=None, fragment='', width=560, zoom=1.0):
        html = draw.page(chat_colours().css(), DATA, card=draw.card_from(card, DATA) if card else None, fragment=fragment)
        view = DrawingView(html, zoom=zoom, resources=draw.resources)
        view.resize(width, 100)
        view.show()
        made.append(view)
        return view
    yield show
    for view in made:
        view.finish()
        view.deleteLater()
    app.processEvents()


def click(app, view, x, y):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    QTest.mouseMove(view, QPoint(x, y))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))


def test_a_card_shows_and_its_click_jumps(app, show):
    view = show({'kind': 'map'})
    until(app, lambda: view.state == 'live')
    assert not view.facts['errors'] and view.facts['over'] == 0 and view.height() == view.facts['height'] > 300
    assert view.image.width() == round(560 * view.devicePixelRatioF())
    jumps = []
    view.jumped.connect(jumps.append)
    box = []
    view.page.run("JSON.stringify([...document.querySelectorAll('.cue .go')].map(e=>{const r=e.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}))", box.append)
    until(app, lambda: box)
    import json
    x, y = json.loads(box[0])[0]
    click(app, view, round(x), round(y))
    until(app, lambda: jumps)
    assert jumps == [1062.0]


def test_zoom_keeps_the_layout_and_adds_pixels(app, show):
    small, large = show({'kind': 'size'}), show({'kind': 'size'}, width=840, zoom=1.5)
    until(app, lambda: small.state == large.state == 'live')
    assert large.css_width() == 560 and large.height() == round(small.height() * 1.5)
    assert large.image.width() == round(840 * large.devicePixelRatioF())


def test_typing_and_ime_reach_an_input(app, show):
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    view = show(fragment='<input type="text" id="a" style="width:300px"><script>a.addEventListener("change",()=>0)</script>')
    until(app, lambda: view.state == 'live')
    click(app, view, 60, 18)
    QTest.keyClicks(view, 'Ab 1')
    commit = QInputMethodEvent()
    commit.setCommitString('兔白')
    QApplication.sendEvent(view, commit)
    box = []
    until(app, lambda: (view.page.run('a.value', box.append), box and box[-1] == 'Ab 1兔白')[1])


def test_only_a_few_pages_run_and_a_click_wakes_one(app, show):
    from twobyteasr.app import bunny_drawing
    views = []
    for _ in range(bunny_drawing.LIVE_PAGES + 1):
        views.append(show(fragment='<button class="p">点</button>'))
        until(app, lambda: views[-1].state == 'live')
    assert views[0].state == 'still' and not views[0].image.isNull() and views[0].page is None
    click(app, views[0], 20, 20)
    until(app, lambda: views[0].state == 'live')
    assert len(bunny_drawing._live) == bunny_drawing.LIVE_PAGES


def test_a_hidden_drawing_rests(app, show):
    view = show(fragment='<div id="a">0</div><script>let n=0;setInterval(()=>{a.textContent=++n},30)</script>')
    until(app, lambda: view.state == 'live')
    view.hide()
    app.processEvents()
    assert view.page.paused
    view.show()
    until(app, lambda: not view.page.paused)


def test_without_a_browser_it_says_so(app, monkeypatch):
    from twobyteasr.app.bunny_drawing import DrawingView
    from twobyteasr.rendering import page_browser

    def missing(_resources=None):
        raise page_browser.BrowserMissing('没有')
    monkeypatch.setattr(page_browser, 'shared', missing)
    view, why = DrawingView('<p>x</p>'), []
    view.failed.connect(why.append)
    view.resize(560, 100)
    view.show()
    until(app, lambda: why, 3)
    assert why == ['没有'] and view.state == 'failed'
    view.deleteLater()
