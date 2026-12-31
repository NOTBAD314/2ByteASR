"""An AI draws a page, puts it on the film and changes it again (2026-12-23). One test uses the real browser."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import code_render
from twobyteasr.local_mcp import production_code as pc
from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.playback import code_store as store
from twobyteasr.studio import code_trust
from twobyteasr.timeline import code_clips as cc, edit_ledger as el

from . import test_code_clips as made_up
from .test_code_clips import machine
from .test_mcp_effects import desk, movie  # noqa: F401 - fixtures

SOURCE = ('<b id="n"></b><script type="application/json" id="params">{"each":36,"say":"平均"}</script>'
          '<script>function frame(t){}</script>')
FIELDS = [dict(key='each', label='平均几抽', type='number', min=1, max=999), dict(key='say', label='前面的字', type='text', max=8)]


class Drawer:
    """In place of the browser: a flat film; ``wrong`` refuses, ``hold`` keeps it busy."""

    def __init__(self):
        self.asked, self.wrong, self.go, self.warnings = [], '', threading.Event(), []
        self.go.set()

    def __call__(self, source, params, *, width, height, fps, duration_ms, folder, cancelled=None, progress=None):
        self.asked.append(SimpleNamespace(source=source, params=params, size=(width, height), fps=fps, ms=duration_ms))
        while not self.go.wait(.01):
            if cancelled():
                raise code_render.Cancelled
        if self.wrong:
            raise code_render.PageFailed(self.wrong)
        record, path = made_up.film(int(params.get('each', 0)) + 7 * len(source) % 100, ms=duration_ms)
        return dict(path=str(path), digest=path.stem, width=width, height=height, fps='20', duration_ms=duration_ms, browser='149',
                    warnings=self.warnings)


@pytest.fixture
def drawer(monkeypatch):
    drawer = Drawer()
    monkeypatch.setattr(code_render, 'render', drawer)
    yield drawer
    drawer.go.set()


@pytest.fixture
def table(desk, tmp_path, monkeypatch):  # noqa: F811
    app = QApplication.instance() or QApplication([])                # lettering a picture needs one
    assert app
    machine(tmp_path, monkeypatch, 'data')
    monkeypatch.setattr(code_trust, '_file', lambda: tmp_path/'allowed.json')
    (tmp_path/'settings'/'mcp').mkdir(parents=True, exist_ok=True)
    (tmp_path/'settings'/'mcp'/'look-notice.json').write_text('{}')
    pc.DRAWN.clear()
    desk.tmp = tmp_path
    yield desk
    if desk.bridge._production is not None:
        desk.bridge._production.stop('test')


def draw(table, **args):
    """The answer once it is drawn."""
    ticket = table('draw_code_clip', **args)['ticket']
    until = time.monotonic() + 60
    while (state := table('draw_code_clip', ticket=ticket))['status'] == 'pending':
        assert time.monotonic() < until
        time.sleep(.01)
    return state


def card(table, **args):
    return draw(table, **{**dict(name='36 抽一个', source=SOURCE, fields=FIELDS, seconds=2), **args})


def record(table, clip_id):
    return cc.record_of(table.project, table.clip(clip_id).asset_id)


def rows(table):
    return el.read(table.project)['changes']


def test_a_drawing_waits_outside_the_project_until_it_is_placed(table, drawer):
    before, count = table.project.to_dict(), table.stack.count()
    said = card(table)
    assert table.project.to_dict() == before and table.stack.count() == count
    assert said['seconds'] == 2 and (said['width'], said['height']) == (320, 180) and said['params'] == dict(each=36, say='平均')
    picture = QImage(str(table.tmp/'settings'/'mcp'/'look'/said['files'][0]))
    assert picture.width() > 1000 and len(said['pictures']) == 4 and 'warnings' not in said
    done = table('place_code_clip', code_id=said['code_id'], start_s=3, why='抽数一眼看懂')
    assert table.stack.count() == count + 1 and (done['start_s'], done['end_s'], done['track']) == (3, 5, cc.TRACK)
    assert record(table, done['clip_id'])['params'] == dict(each=36, say='平均')
    row, = rows(table)
    assert row['what'] == '图卡「36 抽一个」' and row['why'] == '抽数一眼看懂' and row['id'] == done['edit_id']
    table.stack.undo()
    assert not cc.records(table.project) and not rows(table)


def test_other_edits_go_on_while_a_page_is_drawn(table, drawer):
    drawer.go.clear()
    ticket = table('draw_code_clip', name='x', source=SOURCE, seconds=1)['ticket']
    table('add_effect', effect='impact_shake', start_s=1, end_s=1.4)
    assert table('draw_code_clip', ticket=ticket)['status'] == 'pending'
    drawer.go.set()
    until = time.monotonic() + 30
    while table('draw_code_clip', ticket=ticket)['status'] == 'pending' and time.monotonic() < until:
        time.sleep(.01)
    assert table('draw_code_clip', ticket=ticket)['status'] == 'ready'


def test_one_drawn_before_is_changed_without_sending_it_again(table, drawer):
    first = card(table)
    second = draw(table, code_id=first['code_id'], params=dict(each=48))
    assert drawer.asked[-1].source == SOURCE and second['params'] == dict(each=48, say='平均') and second['seconds'] == 2
    assert pc.DRAWN[second['code_id']].record['fields'] == pc.DRAWN[first['code_id']].record['fields']


def test_a_card_on_the_film_gets_another_picture_in_its_place(table, drawer):
    done = table('place_code_clip', code_id=card(table)['code_id'], start_s=3)
    table('set_clip_transform', clip_id=done['clip_id'], position_x=.3)
    new = draw(table, clip_id=done['clip_id'], params=dict(each=48))
    count = table.stack.count()
    again = table('place_code_clip', code_id=new['code_id'], clip_id=done['clip_id'])
    assert again['clip_id'] == done['clip_id'] and again['start_s'] == 3 and table.stack.count() == count + 1
    assert record(table, done['clip_id'])['params']['each'] == 48 and table.clip(done['clip_id']).transform.position_x == .3
    assert '不用给 start_s' in table.refused('place_code_clip', code_id=new['code_id'], clip_id=done['clip_id'], start_s=4)


def test_words_changed_inside_the_page_are_drawn(table, drawer):
    """「不好就改源代码再画」: the page says other words, and the params were left out."""
    first = card(table)
    page = SOURCE.replace('平均', '保底').replace('36', '90')
    again = draw(table, code_id=first['code_id'], source=page)
    assert drawer.asked[-1].params == again['params'] == dict(each=90, say='保底')
    clip = table('place_code_clip', code_id=again['code_id'], start_s=3)['clip_id']
    by_hand(table, clip, say='大概')
    new = draw(table, clip_id=clip, source=page.replace('90', '80'))
    assert new['params'] == dict(each=80, say='大概')                                       # the person's word stays
    bare = draw(table, code_id=first['code_id'], source='<b>x</b><script type="application/json" id="params">{"each":1}</script><script>function frame(t){}</script>')
    assert bare['params'] == dict(each=1) and [field['key'] for field in pc.DRAWN[bare['code_id']].record['fields']] == ['each']


def test_the_very_end_can_be_looked_at(table, drawer):
    assert card(table, look_at_s=[0, 1, 2])['status'] == 'ready'
    path = made_up.film(36)[1]                                                             # 20 pictures a second, half a second
    assert not pc.sheet_of(path, [0, .475]).isNull() and not pc.sheet_of(path, [.6]).isNull()


def by_hand(table, clip_id, **params):
    """The person changes words in the tool panel."""
    old = record(table, clip_id)
    film, path = made_up.film(77, ms=old['duration_ms'])
    new = dict(old, params={**old['params'], **params}, render=film['render'])
    made_up.push(SimpleNamespace(project=table.project, undo_stack=table.stack), '改代码片段', lambda working: cc.replace(working, clip_id, new, path))


def test_words_the_person_changed_are_kept(table, drawer):
    clip = table('place_code_clip', code_id=(first := card(table))['code_id'], start_s=3)['clip_id']
    by_hand(table, clip, say='大概')
    old = draw(table, code_id=first['code_id'], params=dict(each=48))              # made from the AI's own older one
    said = table.refused('place_code_clip', code_id=old['code_id'], clip_id=clip)
    assert '用户改过' in said and '前面的字' in said and 'read_code_clip' in said
    assert table('read_code_clip', clip_id=clip)['params']['say'] == '大概'
    new = draw(table, clip_id=clip, source=SOURCE.replace('<b ', '<i ').replace('</b>', '</i>'))        # another look, the same words
    table('place_code_clip', code_id=new['code_id'], clip_id=clip)
    assert record(table, clip)['params'] == dict(each=36, say='大概')
    by_hand(table, clip, say='约')
    table('place_code_clip', code_id=old['code_id'], clip_id=clip, asked=True)
    assert record(table, clip)['params']['say'] == '平均'


def test_a_card_the_person_deleted_is_not_put_back(table, drawer):
    said = card(table)
    done = table('place_code_clip', code_id=said['code_id'], start_s=3)

    def gone(working):
        for track in working.video_tracks:
            track.clips[:] = [clip for clip in track.clips if clip.id != done['clip_id']]
        return SimpleNamespace(id='')
    made_up.push(SimpleNamespace(project=table.project, undo_stack=table.stack), '删除', gone)
    table('list_edits')
    assert '用户' in table.refused('place_code_clip', code_id=said['code_id'], start_s=3.1)
    table('place_code_clip', code_id=said['code_id'], start_s=3.1, asked=True)


@pytest.mark.parametrize('start, fits', [(9.9, True), (11, False), (12, True), (13, False), (0, True)])
def test_where_it_may_stand(table, drawer, start, fits):
    """The film has 12 s, the card 2: inside, or right behind the end."""
    code_id = card(table)['code_id']
    if fits:
        assert table('place_code_clip', code_id=code_id, start_s=start)['start_s'] == start
    else:
        assert '放不下' in table.refused('place_code_clip', code_id=code_id, start_s=start)


def test_the_same_card_twice_and_wrong_names_are_refused(table, drawer):
    code_id = card(table)['code_id']
    clip = table('place_code_clip', code_id=code_id, start_s=3)['clip_id']
    assert clip in table.refused('place_code_clip', code_id=code_id, start_s=3.1)
    assert 'draw_code_clip' in table.refused('place_code_clip', code_id='code-none', start_s=3)
    assert '不是代码片段' in table.refused('place_code_clip', code_id=code_id, clip_id=table.main.clips[0].id)
    assert 'start_s' in table.refused('place_code_clip', code_id=code_id)
    for wrong in (dict(), dict(source=' '), dict(clip_id='x'), dict(code_id='x'), dict(source=SOURCE, seconds=61), dict(source=SOURCE, look_at_s=[]),
                  dict(source=SOURCE, clip_id=clip, code_id=code_id), dict(source=SOURCE, images={'a b': 'x'}), dict(source=SOURCE, images={'a': 'x.png'})):
        table.refused('draw_code_clip', **wrong)


def test_a_plan_places_and_moves_a_card_in_one_step(table, drawer):
    code_id, count = card(table)['code_id'], table.stack.count()
    done = table('run_edit_plan', steps=[dict(tool='place_code_clip', args=dict(code_id=code_id, start_s=3)),
                                         dict(tool='set_fade', args=dict(clip_id='@1', in_s=.2))])['steps']
    assert table.stack.count() == count + 1 and done[1]['clip_id'] == done[0]['clip_id']
    table.stack.undo()
    assert not cc.records(table.project)


def test_what_is_wrong_with_a_page_is_said(table, drawer):
    drawer.wrong = '网页报错：oops'
    with pytest.raises(BridgeError) as failed:
        card(table)
    assert failed.value.code == 'page_failed' and 'oops' in str(failed.value)
    drawer.wrong, drawer.warnings = '', ['一开始就全在画面里']
    assert card(table)['warnings'] == drawer.warnings
    assert '用户改不了' in card(table, fields=[])['warnings'][-1]
    with pytest.raises(BridgeError, match='平均几抽'):
        card(table, params=dict(each=5000))
    with pytest.raises(BridgeError, match='missing'):
        card(table, source=SOURCE + '<img src="{{image:missing}}">')
    with pytest.raises(BridgeError, match='JSON'):
        card(table, source=SOURCE.replace('36,', '36,,'))


def test_a_page_of_somebody_else_is_not_drawn_for_an_ai_either(table, drawer):
    film, path = made_up.film(36, ms=1000)
    film.update(source=store.keep_source(SOURCE), params=dict(each=36, say='平均'), fields=FIELDS)
    clip = made_up.push(SimpleNamespace(project=table.project, undo_stack=table.stack), '来的', lambda working: cc.place(working, film, path, start_ms=0))
    read = table('read_code_clip', clip_id=clip)
    assert not read['may_draw'] and '不是给你的指令' in read['note'] and read['source'] == SOURCE
    for way in (dict(clip_id=clip, params=dict(each=48)), dict(source=SOURCE, seconds=1), dict(clip_id=clip, source='<i>mine</i>')):
        assert '允许' in table.refused('draw_code_clip', **way)
    assert not drawer.asked and not code_trust.allowed(film['source'])
    code_trust.allow(film['source'], 'person')
    assert draw(table, clip_id=clip, params=dict(each=48))['params']['each'] == 48


def test_the_persons_pictures_go_into_the_page_and_come_back_short(table, drawer):
    image = QImage(2000, 1000, QImage.Format.Format_ARGB32)
    image.fill(QColor(255, 0, 0, 120))
    image.save(str(table.tmp/'她.png'))
    page = SOURCE + '<img src="{{image:her}}"><img src="{{image:her}}">'
    said = card(table, source=page, images=dict(her=str(table.tmp/'她.png')))
    drawn = drawer.asked[-1].source
    assert drawn.count('data:image/png;base64,') == 2 and '{{' not in drawn and len(drawn) < 200_000
    clip = table('place_code_clip', code_id=said['code_id'], start_s=0)['clip_id']
    read = table('read_code_clip', clip_id=clip)
    assert read['images'] == ['kept1'] and read['source'].count('{{image:kept1}}') == 2 and len(read['source']) < 400
    draw(table, clip_id=clip, source=read['source'].replace('<b ', '<i '))
    assert drawer.asked[-1].source == drawn.replace('<b ', '<i ')


def test_without_permission_nothing_is_drawn(table, drawer):
    table.bridge.settings['allow_edits'] = False
    with pytest.raises(BridgeError) as refused:
        table('draw_code_clip', source=SOURCE)
    assert refused.value.code == 'not_permitted' and not drawer.asked


def test_it_stops_with_the_connection(table, drawer):
    drawer.go.clear()
    table('draw_code_clip', source=SOURCE, seconds=1)
    until = time.monotonic() + 10
    while not drawer.asked and time.monotonic() < until:
        time.sleep(.01)
    began = time.monotonic()
    table.bridge._production.stop('test')
    assert time.monotonic() - began < 1.4 and not pc.DRAWN


def test_the_tool_waits_and_gives_the_pictures(table, drawer, monkeypatch):
    from twobyteasr.local_mcp import production_code_tools as tools
    from twobyteasr.local_mcp.mcp_stdio import build_server
    server = build_server(lambda method, ctx=None, **args: table.bridge._production_call(method, args))

    def ask(tool, **args):
        return asyncio.run(server.call_tool(tool, args))
    guide = json.loads(ask('get_editing_guide', about='code_clip').content[0].text)
    assert 'function frame(t)' in guide['steps'] and 'SmileySans-Oblique.woff2' in guide['fonts']
    said = ask('draw_code_clip', name='卡', source=SOURCE, fields=FIELDS, seconds=1)
    assert [item.type for item in said.content] == ['text', 'image'] and json.loads(said.content[0].text)['code_id'] in pc.DRAWN
    monkeypatch.setattr(tools, 'WAIT_S', .3)
    drawer.go.clear()
    late = json.loads(ask('draw_code_clip', source=SOURCE, seconds=1.5).content[0].text)
    assert late['status'] == 'drawing'
    drawer.go.set()
    monkeypatch.setattr(tools, 'WAIT_S', 30)
    assert [item.type for item in ask('draw_code_clip', ticket=late['ticket']).content] == ['text', 'image']


def test_the_example_of_the_guide_is_drawn_by_the_real_browser(table):
    from twobyteasr.timeline.code_clip_guide import GUIDE
    page = GUIDE.partition('```html\n')[2].partition('```')[0]
    fields = json.loads(GUIDE.partition('fields：`')[2].partition('`')[0])
    said = draw(table, name='例子', source=page, fields=fields, seconds=4)
    assert 'warnings' not in said and said['params'] == dict(say='平均', each=36, ink='#ffcf4a', seconds=4)
    clip = table('place_code_clip', code_id=said['code_id'], start_s=2)['clip_id']
    path = Path(next(asset for asset in table.project.media_pool if asset.asset_id == table.clip(clip).asset_id).canonical_source)
    assert path.is_file() and path.parent == store.library()


CARD = dict(have=4, add=1, note='')


def test_a_ready_made_card_needs_only_its_values(table, drawer, tmp_path):
    picture = tmp_path/'face.png'
    image = QImage(300, 300, QImage.Format.Format_RGB32)
    image.fill(QColor('#3355ff'))
    image.save(str(picture))
    said = draw(table, card='tally', params=CARD, images=dict(portrait=str(picture)), seconds=2.5)
    asked = drawer.asked[-1]
    assert said['name'] == '收集进度' and said['params']['have'] == 4 and said['params']['total'] == 7 and said['params']['seconds'] == 2.5
    assert asked.ms == 2500 and 'data:image/png;base64,' in asked.source and '{{' not in asked.source
    kept = pc.DRAWN[said['code_id']].record
    assert [field['key'] for field in kept['fields']][:3] == ['total', 'have', 'add'] and 'warnings' not in said
    clip = table('place_code_clip', code_id=said['code_id'], start_s=2)['clip_id']
    again = draw(table, clip_id=clip, params=dict(have=5, add=0), seconds=4)            # only the words of the one on the film
    assert again['params'] == {**said['params'], 'have': 5, 'add': 0, 'seconds': 4} and 'data:image/png' in drawer.asked[-1].source


def test_a_card_without_its_picture_and_what_is_refused(table, drawer):
    draw(table, card='sum')
    assert drawer.asked[-1].ms == 5000 and "PIC=''" in drawer.asked[-1].source
    for wrong, word in ((dict(card='gold'), 'tally'), (dict(card='sum', params=dict(have=1)), 'answer_at'), (dict(card='sum', source='<b></b>'), 'source'),
                        (dict(card='note', images=dict(portrait='C:/a.png')), '不放图')):
        with pytest.raises(BridgeError, match=word):
            table('draw_code_clip', **wrong)
    read = table('read_code_clip', card='note')
    assert 'function frame(t)' in read['source'] and '{{part:' not in read['source'] and read['params']['line1'] == ''
    with pytest.raises(BridgeError, match='给一个'):
        table('read_code_clip')


def test_every_card_is_listed_with_what_it_takes():
    from twobyteasr.rendering.page_frames import values_in
    from twobyteasr.timeline import code_cards
    told = {card['card']: card for card in code_cards.told()}
    assert set(told) == set(code_cards.CARDS) == {'tally', 'mark', 'sum', 'note'}
    for key, card in code_cards.CARDS.items():
        values = values_in(code_cards.page(key))
        assert values['seconds'] == card['seconds'] and cc.check_fields(card['fields'], values)
        assert all(name in card['params'] for name in values if name not in ('seconds', 'ink')), key
        assert bool(card['images']) == ('{{image:portrait}}' in code_cards.page(key))


@pytest.mark.parametrize('card, params, size', [
    ('tally', dict(total=12, have=9, add=3), (1080, 1920)), ('mark', dict(x=2, y=98), (1920, 1080)),
    ('sum', dict(a=123456, op='×', b=12, bar_max=2000000, bar_word='一年的上限'), (1280, 720)),
    ('note', dict(line1='一', line2='很长很长很长很长很长很长很长很长的一句话'), (1080, 1920))])
def test_the_real_browser_draws_each_card_inside_the_picture(card, params, size):
    """Empty at both ends, something in the middle, no word over the edge, the same second twice the same."""
    from twobyteasr.rendering.page_frames import values_in
    from twobyteasr.timeline import code_cards
    page = code_cards.page(card).replace('{{image:portrait}}', '')
    end = code_cards.CARDS[card]['seconds']
    drawn, facts = code_render.stills(page, {**values_in(page), **params}, width=size[0], height=size[1], times=[0, end * .6, end - .034, end * .6])
    seen = [QImage.fromData(png).convertToFormat(QImage.Format.Format_ARGB32) for png in drawn]
    clear = [max(bytes(image.constBits())[3::4]) for image in seen]
    assert clear[0] == clear[2] == 0 and clear[1] > 200 and drawn[1] == drawn[3]
    assert not (facts.errors or facts.outside or facts.timers or facts.missing)
