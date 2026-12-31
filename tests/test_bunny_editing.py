"""问问兔白 edits the film (2026-12-23): 「这里推近一点」 lands where the user was when they said it, and her tools have
Chinese names, one way to do each thing, and rows in the list of the AI's edits."""
import asyncio
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from twobyteasr.app import bunny_hands, bunny_native as native, bunny_permissions, bunny_progress, bunny_tools as bt
from twobyteasr.timeline import edit_ledger as el

from .layer_parity import FPS, pattern, write_movie
from .studio_layers import planted, add_adjustment, opened, select
from .test_bunny_native_mcp import call, model
from .test_mcp_effects import desk, movie, still

SIZE = 320, 180
SECONDS = 6
STICKER = dict(position_x=.8, position_y=.3, scale_x=.25, scale_y=.25)


@pytest.fixture(scope='module')
def film(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('film')/'录像.mkv', SECONDS*FPS, lambda index: pattern(index, SIZE))


@pytest.fixture
def workbench(film, tmp_path, monkeypatch):
    """(window, page) with six seconds of recording and captions every second."""
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app import bunny_chat
    from twobyteasr.local_mcp import mcp_common
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    monkeypatch.setattr(mcp_common, 'settings_root', lambda: tmp_path/'settings')
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    mark = GLOBAL_MEDIA_SERVICE.metadata(str(film)).to_dict()['fingerprint']    # another film's does not open with the writer
    project = SubtitleProject(media=StudioMedia(str(film), film.name, SECONDS*1000, mark, width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue(f'c{n}', n*1000, n*1000 + 800, f'第 {n} 句') for n in range(SECONDS)])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    path = save_project(project, tmp_path/'chat.2byteproj')
    monkeypatch.setattr(bunny_chat, 'current_page', lambda _window: '字幕工作台')
    with opened(path, monkeypatch) as page:
        window = QWidget()
        window.built_page = lambda key: page if key == 'studio' else None
        window.resize(1100, 720)
        window.show()
        yield window, page
        bridge = getattr(window, '_bunny_bridge', None)
        if bridge is not None:
            bridge.stop('test')
        window.close()


def sticker(page, tmp_path, start_ms=1000, length_ms=4000):
    """A small picture on a track of its own, as a person drops it there: (track, clip)."""
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    hand = SimpleNamespace(project=page.project, by_hand=lambda change: page.undo_stack.push(
        media_graph_command(page.project, '手改', change)))
    made = still(hand, tmp_path/'星星.png', (320, 180), start_ms, length_ms, **STICKER)
    page.undo_stack.clear()
    return next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == made)


class StandIn:
    """A model that does what the tools and the state in the request tell it, and nothing it was not told."""

    def __init__(self, before_answer=lambda: None):
        self.before_answer, self.requests, self.move = before_answer, [], None

    def pop(self, _index):
        """The next reply (``test_bunny_native_mcp.model`` takes them off a list)."""
        rows = self.requests[-1]['messages']
        asked = next(row['content'] for row in reversed(rows) if row['role'] == 'user' and '说】' in row['content'])
        done = [json.loads(row['content'].partition('：')[2]) for row in rows if row['role'] == 'tool']
        if not done:
            return dict(tool_calls=[call('mcp__get_status', {})])
        if len(done) == 1:
            self.before_answer()
            fields = dict(line[2:].split('：', 1) for line in asked.splitlines() if line.startswith('- ') and '：' in line)
            here = next(value for label, value in fields.items() if '播放头' in label and '秒' in label)
            seen, chosen = (next((value for label, value in fields.items() if word in label), '')
                            for word in ('看到的画面', '选中的画面片段'))
            sticker = '倍' in chosen
            words = chosen if sticker else seen
            now, x, y = re.search(r'现在 ([\d.]+) 倍.*x=([\d.]+)、y=([\d.]+)', words).groups()
            start = float(here)
            self.move = dict(project_id=done[0]['project']['project_id'], revision=done[0]['project']['revision'],
                             start_s=start, end_s=start + .4, zoom=float(now) + .2, x=float(x), y=float(y), why='看清这里',
                             **({'clip_id': re.search(r'片段 (\S+)（', chosen)[1]} if sticker else {}))
            return dict(tool_calls=[call('mcp__camera_move', self.move, 2)])
        assert done[1].get('undoable'), done[1]
        return dict(content='{"lines":["推近好了，你看看～"]}')


@contextmanager
def talking(monkeypatch, window, level, brain):
    from twobyteasr.app import bunny_chat as bc, bunny_vision
    monkeypatch.setattr(bc.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bc, 'ai_readiness', lambda _: (True, '模拟服务'))
    monkeypatch.setattr(bunny_vision, 'support', lambda _: (False, '文字模型'))
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, level=level))
    _, brain.requests = model(monkeypatch, brain)
    chat = bc.open_bunny_chat(window)
    try:
        yield chat
    finally:
        chat.close_chat()


def ask(chat, question, *, each=lambda: None):
    """Send, let the window live until she is done, press 「帮我做」 when it shows; the texts it showed."""
    from PySide6.QtWidgets import QApplication
    pressed = []
    chat._ask(question)
    deadline = time.monotonic() + 25
    while (chat.busy or chat._pending_edits) and time.monotonic() < deadline:
        QApplication.processEvents()
        each()
        if chat._pending_edits and chat.do_button.isVisible():
            pressed.append(chat._hands_pending[3])
            chat.do_button.click()
        time.sleep(.01)
    assert not chat.busy, chat._work_status
    return pressed


def camera_rows(project):
    return [row for row in el.rows(project) if '推近' in row['what']]


# ------------------------------------------------------------------ 「这里推近一点」
@pytest.mark.parametrize('level', ['auto', 'ask'])
@pytest.mark.parametrize('playing', [False, True])
def test_push_in_here_lands_where_the_question_was_asked(workbench, monkeypatch, level, playing):
    window, page = workbench
    page.timeline.set_playhead(2437)
    page.select_cue('c2')
    thinking, clicked, ticks = threading.Event(), threading.Event(), iter(range(10_000))

    def think():
        thinking.set()
        assert not playing or clicked.wait(5)
    brain = StandIn(think)
    before, index = [vars(clip).copy() for clip in page.project.video_tracks[0].clips], page.undo_stack.index()
    with talking(monkeypatch, window, level, brain) as chat:
        def play():
            """The film runs on. The user clicks another caption while she thinks, and one more while she waits for 「帮我做」."""
            page.timeline.set_playhead(2500 + next(ticks))
            if thinking.is_set():
                page.select_cue('c5' if chat._pending_edits else 'c4')
                clicked.set()
        pressed = ask(chat, '这里推近一点', each=play if playing else lambda: None)
        assert brain.move and brain.move['start_s'] == 2.437 and brain.move['zoom'] == 1.2
        row, = camera_rows(page.project)
        assert row['start_ms'] == 2437 and row['what'] == '推近到 1.2 倍'
        assert page.undo_stack.index() == index + 1 and '推近好了' in chat.last_reply_html()[-1]
        assert len(pressed) == (level == 'ask') and all('镜头' in text and '2.437、结束（秒） 2.837、' in text for text in pressed)
        chat._undo_her()
    assert page.undo_stack.index() == index and not camera_rows(page.project)
    assert [vars(clip) for clip in page.project.video_tracks[0].clips] == before


def test_push_in_with_a_sticker_selected_moves_the_sticker_where_it_is(workbench, monkeypatch, tmp_path):
    from twobyteasr.timeline.video_keyframes import MOTION, sampled_transform
    window, page = workbench
    track, clip = sticker(page, tmp_path)
    select(page, track, clip)
    page.timeline.set_playhead(2000)
    brain = StandIn()
    with talking(monkeypatch, window, 'ask', brain) as chat:
        text, = ask(chat, '这里推近一点')
        assert '星星' in text and clip.id not in text            # she asks by the name on the timeline
        now = next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id)
        pose = sampled_transform(dict(vars(now.transform)), now.effects, now.source_in_ms + 1400)
        assert [round(pose[lane], 3) for lane in STICKER] == [.8, .3, .3, .3]           # larger, and still in its place
        assert not page.project.video_tracks[0].clips[0].effects.get(MOTION)
        chat._undo_her()
        assert not next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id).effects.get(MOTION)


def test_push_in_with_an_effect_layer_selected_moves_the_picture_below(workbench, monkeypatch):
    """Zoomed itself, the layer would zoom the film only as long as it lasts, and the picture would jump back after it."""
    from twobyteasr.timeline.video_keyframes import MOTION
    window, page = workbench
    track, clip = add_adjustment(page, 1500)
    page.undo_stack.clear()
    page.timeline.set_playhead(2000)
    assert '不给 clip_id' in bt.moment(window)['selected_clip']
    with talking(monkeypatch, window, 'auto', StandIn()) as chat:
        ask(chat, '这里推近一点')
        assert page.project.video_tracks[0].clips[0].effects.get(MOTION)
        assert not next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id).effects.get(MOTION)


def test_the_question_carries_the_exact_moment_and_later_rounds_do_not_change_it(workbench, monkeypatch, tmp_path):
    window, page = workbench
    track, clip = sticker(page, tmp_path)
    select(page, track, clip)
    page.timeline.set_playhead(5250)                             # the sticker is over by then
    brain = StandIn()
    with talking(monkeypatch, window, 'auto', brain) as chat:
        ask(chat, '这里推近一点', each=lambda: page.timeline.set_playhead(600))
    first, last = (next(row['content'] for row in request['messages'] if row['role'] == 'user' and '说】' in row['content'])
                   for request in (brain.requests[0], brain.requests[-1]))
    assert '5.25' in first and first == last
    assert clip.id in first and '播放头不在它上面' in first and '星星' in first
    assert '0.2' in brain.requests[0]['messages'][0]['content']
    assert 'get_editing_guide' in brain.requests[0]['messages'][0]['content']
    assert camera_rows(page.project)[0]['start_ms'] == 5250


def test_what_is_said_while_she_is_busy_carries_its_own_moment(workbench, monkeypatch):
    window, page = workbench
    page.timeline.set_playhead(1000)
    sent = []
    with talking(monkeypatch, window, 'auto', StandIn()) as chat:
        monkeypatch.setattr(chat, '_start_worker', sent.append)
        chat._progress, chat._turn_messages, chat._question = bunny_progress.Progress(), [], '看看这一段'
        page.timeline.set_playhead(5250)
        bunny_progress.steer(chat, '这里推近一点')
        page.timeline.set_playhead(600)                          # the film runs on before she gets to it
        assert bunny_progress.redirect(chat)
        said = sent[0][-1]['content']
        assert '这里推近一点' in said and '5.25' in said


def test_she_is_not_told_names_when_she_may_not_read_the_project(workbench, monkeypatch):
    window, _page = workbench
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, read_subtitles=False))
    assert bt.moment(window) == {}


def test_framing_is_the_zoom_the_camera_tool_counts_from(desk):
    from twobyteasr.local_mcp.this_moment import framing
    assert {name: framing(desk.project, 1000)[name] for name in ('zoom', 'x', 'y')} == dict(zoom=1, x=.5, y=.5)
    desk('camera_move', start_s=1, end_s=1.5, zoom=1.3, x=.3, y=.4)
    found = framing(desk.project, 2000)
    assert (found['zoom'], found['x'], found['y'], found['start_s'], found['end_s']) == (1.3, .3, .4, 0, 12)
    desk('camera_move', start_s=2, end_s=2.5, zoom=found['zoom'] + .2, x=found['x'], y=found['y'])
    assert framing(desk.project, 3000)['zoom'] == 1.5
    assert desk.spot(3000, .3, .4) == pytest.approx((.3, .4), abs=.002)          # it went on into the same point


def test_framing_says_why_nothing_can_be_moved(desk):
    from twobyteasr.local_mcp.mcp_bridge import BridgeError
    from twobyteasr.local_mcp.this_moment import framing
    with pytest.raises(BridgeError, match='没有画面'):
        framing(desk.project, 12_000)
    layer = desk('create_adjustment_layer', start_s=1, end_s=3)['clip_id']
    with pytest.raises(BridgeError, match='调整图层.*不给 clip_id'):
        framing(desk.project, 2000, layer)


def test_get_status_gives_the_playhead_and_the_selected_clips(workbench, tmp_path):
    from twobyteasr.app.bunny_mcp import _bridge
    window, page = workbench
    track, clip = sticker(page, tmp_path)
    page.timeline.set_playhead(1234)
    status = _bridge(window).op_status()['project']
    assert status['playhead_s'] == 1.234 and status['selected_clips'] == []
    select(page, track, clip)
    row, = _bridge(window).op_status()['project']['selected_clips']
    assert row == dict(clip_id=clip.id, name='星星.png', track_id=track.id, track='贴图', start_s=1, end_s=5)


# ------------------------------------------------------------------ what counts as a change under her feet
def test_only_calls_that_name_their_clip_may_run_after_a_click_elsewhere():
    before = '字幕工作台', 1, ('c2',), 4, 'command', (0,), ''
    clicked, edited, other = ('字幕工作台', 1, ('c4',), 4, 'command', (0,), ''), (
        '字幕工作台', 1, ('c2',), 5, 'newer', (0,), ''), ('字幕工作台', 2, ('c2',), 4, 'command', (0,), '')
    camera, look = ('local_mcp', dict(name='camera_move')), ('look', {})
    assert not bt.moved(before, clicked, [camera]) and not bt.moved(before, edited, [camera, look])
    assert bt.moved(before, other, [camera])
    for calls in ([('edit_cue', {})], [camera, ('shift_timing', {})], [('external_call', {})]):
        assert bt.moved(before, clicked, calls)


# ------------------------------------------------------------------ her tools
def test_one_tool_for_each_thing():
    names = [tool['function']['name'] for tool in native.fixed_tools()]
    assert len(names) == len(set(names))
    assert not {'search_video_fx', 'apply_video_fx', 'mcp__cut_out'} & set(names)
    assert {'cut_range', 'mcp__list_effects', 'mcp__add_effect', 'mcp__camera_move'} <= set(names)


def test_what_an_editing_tool_refuses_is_not_cut_off():
    from twobyteasr.app.bunny_mcp import catalog
    shown = {tool['function']['name']: tool['function']['description'] for tool in native.fixed_tools()}
    for name in bunny_hands.EDITS & catalog().keys() - {'cut_out', 'set_caption_style'}:      # one hidden, one told anew
        if 'puppet' in name:
            continue
        assert ' '.join(catalog()[name].description.split()) in shown['mcp__' + name], name
    for name, text in shown.items():
        if name.startswith('mcp__'):
            assert len(text) > 40 and text.rstrip()[-1] in '.。）)', (name, text[-60:])


def test_the_whole_texts_leave_room_for_the_longest_conversation():
    from twobyteasr.app import bunny_context, bunny_lore, bunny_persona
    from twobyteasr.providers.provider_input_budget import prepare_input
    messages = bunny_persona.build_messages('问', features=[], core=bunny_lore.CORE, state={'page': '首页'})
    messages[-1] = dict(role='user', content='字' * bunny_context.REQUEST_CHARS)
    tools = native.fixed_tools(sees=True)
    prepare_input(native.Session('问').wire(messages), schema=tools, max_tokens=16384, operation='bunny_chat')
    fade = next(tool['function']['parameters'] for tool in tools if tool['function']['name'] == 'mcp__set_fade')
    assert fade['properties']['in_s'] == dict(type='number') and 'clip_id' in fade['required']
    chapters = next(tool for tool in tools if tool['function']['name'] == 'mcp__apply_chapters')
    assert 'chapters' in chapters['function']['parameters']['properties']


def test_every_editing_tool_is_known_and_named_in_chinese():
    from twobyteasr.app.bunny_mcp import catalog
    from twobyteasr.local_mcp.production_layers import WRITES
    assert WRITES <= bunny_hands.EDITS
    ours = WRITES | {'add_sounds', 'lower_loud_lines', 'withdraw_edits', 'run_edit_plan', 'add_overlay_clip', 'import_lottie',
                     'apply_cut_sheet', 'apply_pause_cuts', 'answer_notes'}
    chinese = re.compile('[\u4e00-\u9fff]')
    for name, tool in catalog().items():
        if bunny_hands.risk(name, {}) != 'read' and 'huazi' not in name:
            assert chinese.search(bunny_hands.LABELS.get(name, '')), name
        if name in ours:
            unnamed = [key for key in tool.input_schema['properties'] if key not in bunny_hands.HIDDEN
                       and not chinese.search(bunny_hands.FIELDS.get(key, ''))]
            assert not unnamed, (name, unnamed)


@pytest.mark.parametrize('name', ['camera_move', 'split_clip', 'trim_clip', 'move_clip', 'delete_clip', 'cut_out',
                                  'set_clip_speed', 'set_blend_mode', 'set_fade', 'add_effect', 'apply_pause_cuts'])
def test_what_one_undo_takes_back_is_an_edit(name):
    assert bunny_hands.risk(name, {}) == 'edit'
    assert not bunny_hands.requires(bunny_hands.risk('run_edit_plan', dict(steps=[dict(tool=name, args={})])),
                                    dict(level='auto'))


def test_she_asks_in_the_words_on_the_timeline(workbench, tmp_path):
    window, page = workbench
    _track, clip = sticker(page, tmp_path)
    words = bunny_hands.describe(window, 'local_mcp', dict(name='run_edit_plan', arguments=dict(
        project_id='p', revision=3, steps=[
            dict(tool='camera_move', args=dict(start_s=1, end_s=1.4, zoom=1.2, clip_id=clip.id, centre=True)),
            dict(tool='set_fade', args=dict(clip_id='@1', out_s=.5))])))
    assert '星星' in words and clip.id not in words and '第 1 步' in words and '是' in words
    assert not re.search('[a-z_]{3,}', words.replace('png', '')), words


def test_she_names_the_card_and_the_edits_she_asks_about(workbench):
    from twobyteasr.app.bunny_mcp import _bridge
    window, page = workbench
    bridge = _bridge(window)
    bridge._page()
    bridge._production_call('add_effect', dict(project_id=page.project.project_id, revision=bridge.revision,
                                               effect='saturation', start_s=1.5, end_s=3))
    row, = el.rows(page.project)

    def asked(tool, **arguments):
        return bunny_hands.describe(window, 'local_mcp', dict(name=tool, arguments=arguments))
    assert asked('withdraw_edits', ids=[row['id']]) == f"撤掉兔白的剪辑 「{row['what']}」（1.5 秒）"
    assert asked('place_code_clip', code_id='code-abcdef', start_s=2, what='平均 36 抽') == '放图卡 开始（秒） 2、对象 平均 36 抽'
    drawing = dict(name='平均三十六抽', source='<div id=a>', fields=[dict(key='each', label='平均几抽', type='number')])
    assert asked('draw_code_clip', **drawing) == '画图卡「平均三十六抽」'
    assert asked('draw_code_clip', **drawing, images=dict(face='D:/图/兔白.png')) == '画图卡「平均三十六抽」，用到图片 D:/图/兔白.png'
    assert '敏感参数已隐藏' in asked('place_code_clip', api_key='sk-1')


def test_a_card_is_drawn_without_the_permission_to_look_but_not_with_the_users_pictures():
    values = dict(bunny_permissions.DEFAULTS, level='ask')
    assert not values['see_screen']
    bunny_hands.check_mcp('draw_code_clip', dict(source='<p>', images={}), values)
    for method, arguments in (('draw_code_clip', dict(source='<p>', images=dict(face='D:/a.png'))),
                              ('look_at_timeline', {}), ('camera_move', dict(observe=True))):
        with pytest.raises(PermissionError, match='看画面'):
            bunny_hands.check_mcp(method, arguments, values, confirmed=True)


def test_a_text_only_model_finds_the_editing_tools_by_group():
    assert {native.group_for(name) for name in ('camera_move', 'run_edit_plan', 'list_edits', 'list_notes', 'answer_notes')} == {'timeline'}
    assert native.group_for('add_transition') == native.group_for('list_effects') == native.group_for('set_blend_mode') == 'effects'
    assert native.group_for('edit_cue') == 'subtitles' and native.group_for('edit_file') == 'files'


# ------------------------------------------------------------------ cut_range is one of the AI's edits
def test_a_cut_by_chat_is_a_row_in_the_list_and_one_undo_step(workbench):
    window, page = workbench
    before = el.capture(page.project).rows
    result = bt.run_turn(window, [('cut_range', dict(ranges=[dict(start='0:01', end='0:02'), dict(start='0:04', end='0:04.5')]))],
                         dict(bunny_permissions.DEFAULTS, level='auto'))
    assert '：成功。' in result.receipts[0], result.receipts
    rows = el.rows(page.project)
    assert [(row['start_ms'], row['state']) for row in rows] == [(1000, 'fixed'), (3000, 'fixed')]
    assert rows[0]['what'].startswith('删掉 00:01–00:02') and page.undo_stack.index() == 1
    bt.undo_records(result.undo)
    assert page.undo_stack.index() == 0 and not el.rows(page.project) and el.capture(page.project).rows == before


def test_a_cut_by_chat_keeps_the_rows_of_what_it_shortens(workbench):
    """The AI's own layer loses its beginning, and stays the one the list names."""
    from twobyteasr.app.bunny_mcp import _bridge
    window, page = workbench
    bridge = _bridge(window)
    bridge._page()
    made = bridge._production_call('add_effect', dict(project_id=page.project.project_id, revision=bridge.revision,
                                                      effect='saturation', start_s=1.5, end_s=3))
    result = bt.run_turn(window, [('cut_range', dict(ranges=[dict(start='0:01', end='0:02')]))],
                         dict(bunny_permissions.DEFAULTS, level='auto'))
    assert '：成功。' in result.receipts[0], result.receipts
    effect = next(row for row in el.rows(page.project) if row['state'] != 'fixed')
    assert effect['state'] == 'on' and not effect['gone'] and (effect['start_ms'], effect['end_ms']) == (1000, 2000)
    assert any(clip.id == made['clip_id'] for track in page.project.video_tracks for clip in track.clips)


def test_a_cut_by_chat_names_what_the_user_put_there(workbench, tmp_path):
    window, page = workbench
    sticker(page, tmp_path, 1200, 600)
    receipt = bt.run_turn(window, [('cut_range', dict(ranges=[dict(start='0:01', end='0:02')]))],
                          dict(bunny_permissions.DEFAULTS, level='auto')).receipts[0]
    assert '：成功。' in receipt and '「星星.png」' in receipt


def test_saying_the_captions_moved_up_needs_a_tool_that_moves_them():
    from twobyteasr.app import bunny_lines
    chat = SimpleNamespace(_progress=bunny_progress.Progress(), action_log=[], _pending_edits=[], _undo_batch=[])
    reply = SimpleNamespace(lines=['第二段剪掉了，后面的字幕都往前挪到新位置。'], tools=[], detail=[])
    chat._progress.done_keys.add(('local_mcp', json.dumps(dict(name='apply_chapters', arguments={}))))
    assert bunny_lines.unsupported(chat, reply)
    plan = dict(name='run_edit_plan', arguments=dict(steps=[dict(tool='add_effect', args={})]))
    chat._progress.done_keys.add(bunny_progress.key('local_mcp', plan))
    assert bunny_lines.unsupported(chat, reply)
    plan['arguments']['steps'].append(dict(tool='delete_clip', args={}))
    chat._progress.done_keys.add(bunny_progress.key('local_mcp', plan))
    assert not bunny_lines.unsupported(chat, reply)


# ------------------------------------------------------------------ the guide both kinds of AI read
def test_the_guide_has_the_new_tools_and_the_user_at_the_same_time():
    from twobyteasr.timeline.editing_guide import STEPS
    for tool in ('split_clip', 'trim_clip', 'move_clip', 'delete_clip', 'cut_out', 'set_clip_speed', 'set_blend_mode',
                 'set_fade', 'list_effects', 'list_notes', 'answer_notes'):
        assert f'`{tool}`' in STEPS, tool
    assert 'region' in STEPS and '0.2' in STEPS and '同时在改' in STEPS and '锁住' in STEPS and 'locked_by_user' in STEPS
    assert len(STEPS) < 2450                                     # 100 more for the notes and what is locked (2026-12-23)


# ------------------------------------------------------------------ what a press sets off after her turn, and the locks
@pytest.fixture
def pressing(workbench):
    """The workbench with an effect from 1 to 2 s that the user locked, and buttons that change the film."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QPushButton, QSlider, QVBoxLayout
    from twobyteasr.app.bunny_mcp import _bridge
    from twobyteasr.timeline.ai_review_commands import lock_command
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    window, page = workbench
    bridge = _bridge(window)
    bridge._page()
    edit = bridge._production_call('add_effect', dict(project_id=page.project.project_id, revision=bridge.revision,
                                                      effect='saturation', start_s=1, end_s=2))['edit_id']
    page.undo_stack.push(lock_command(page.project, edit))

    def turn():
        def change(project):
            project.video_tracks[0].clips[0].transform.rotation = 180.
        page.undo_stack.push(media_graph_command(page.project, '翻转', change))

    def ask():
        dialog = QDialog(window)
        dialog.setWindowTitle('翻转画面')
        ok = QPushButton('好的', dialog)
        ok.clicked.connect(dialog.accept)
        QTimer.singleShot(60, lambda: opened_dialog(ok))
        if dialog.exec():
            turn()
        dialog.deleteLater()
    opened_dialog = lambda ok: ok.click()               # noqa: E731 - the user, unless a test says otherwise

    def by(who):
        nonlocal opened_dialog
        opened_dialog = who
    later = QTimer(window, singleShot=True, interval=120)
    later.timeout.connect(turn)
    column = QVBoxLayout(window)
    for words, act in (('翻转画面', turn), ('问一下再翻转', ask), ('看一下', lambda: None), ('看两下', lambda: None),
                       ('解锁', lambda: page.undo_stack.push(lock_command(page.project, edit, on=False)))):
        button = QPushButton(words)
        button.clicked.connect(act)
        column.addWidget(button)
    slider = QSlider()
    slider.setAccessibleName('翻转程度')
    slider.valueChanged.connect(lambda _value: later.start())
    column.addWidget(slider)
    return SimpleNamespace(window=window, page=page, by=by, slider=slider,
                           flipped=lambda: page.project.video_tracks[0].clips[0].transform.rotation == 180.)


def hers(at, *calls):
    """Her calls and all they set off: the receipts she goes on with."""
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.bunny_mcp import late_refused, late_waiting
    QApplication.processEvents()
    receipts = bt.run_turn(at.window, list(calls), None).receipts
    QApplication.processEvents()                            # a window she opens runs in here, for seconds after many tests
    deadline = time.monotonic() + 5
    while late_waiting(at.window) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.005)
    return late_refused(at.window, receipts)


@pytest.mark.parametrize('name, args', [('ui_press', dict(text='翻转画面')), ('ui_press', dict(text='解锁')),
                                        ('ui_set', dict(text='翻转程度', value=40))])
def test_what_her_press_sets_off_later_does_not_get_past_a_lock(pressing, name, args):
    from twobyteasr.timeline import ai_review
    steps, before = pressing.page.undo_stack.index(), el.capture(pressing.page.project).rows
    receipt, = hers(pressing, (name, args))
    assert '：没做成。' in receipt and '1.0–2.0 秒' in receipt and '解锁' in receipt, receipt
    assert pressing.page.undo_stack.index() == steps and el.capture(pressing.page.project).rows == before
    assert ai_review.locked(pressing.page.project) and not pressing.window._bunny_late


def test_in_a_window_she_opened_the_users_own_press_counts_and_hers_does_not(pressing):
    steps = pressing.page.undo_stack.index()
    pressing.by(lambda _ok: bt.run_turn(pressing.window, [('ui_press', dict(text='好的'))], None))
    assert any('：没做成。' in line for line in hers(pressing, ('ui_press', dict(text='问一下再翻转'))))
    assert pressing.page.undo_stack.index() == steps and not pressing.flipped()
    pressing.by(lambda ok: ok.click())
    receipt, = hers(pressing, ('ui_press', dict(text='问一下再翻转')))
    assert '：成功。' in receipt and pressing.flipped()


@pytest.mark.parametrize('kind', ['dialog', 'card'])
def test_the_apps_own_dialogs_and_cards_do_not_keep_her_waiting(pressing, kind):
    """They wait in a loop of their own and are not modal to Qt: with a lock standing she never went on (2026-12-23)."""
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QLabel
    from twobyteasr.app.bunny_mcp import late, late_waiting
    from twobyteasr.app.modal_host_widgets import ModalHost
    from twobyteasr.design.main_ui_dialogs import SpringDialog
    window, page, waited = pressing.window, pressing.page, []
    if kind == 'card':
        window._modal_host = ModalHost(window)

    def opens():
        if kind == 'dialog':
            dialog, loop = SpringDialog(window), None
        else:
            loop = QEventLoop()
            window._modal_host.show_content(QLabel('好吗'), size=(300, 200), on_closed=loop.quit)

        def look(left=40):                                  # the first picture of it may take its time
            if late_waiting(window) and left:
                QTimer.singleShot(100, page, lambda: look(left - 1))
                return
            waited.append(late_waiting(window))
            dialog.reject() if loop is None else window._modal_host._request_close()
        QTimer.singleShot(100, page, look)
        dialog.exec() if loop is None else loop.exec()
    late(window, opens)
    deadline = time.monotonic() + 8
    while not waited and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.005)
    assert waited == [False]


@pytest.mark.skipif(os.name != 'nt', reason='Windows gives the workbench its keys before Qt')
@pytest.mark.parametrize('button', ['翻转画面', '看一下'])
def test_the_users_own_key_right_after_her_press_is_theirs(pressing, button):
    """Their Delete within the 0.4 s came back with her step, or alone, and could not be done again (2026-12-23)."""
    import ctypes
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_shortcuts import _WindowsMessage
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    window, page = pressing.window, pressing.page
    QApplication.processEvents()
    bt.run_turn(window, [('ui_press', dict(text=button))], None)
    QApplication.processEvents()
    QApplication.processEvents()
    assert window._bunny_late[0].lock is not None and not window._bunny_late[0].over
    key = _WindowsMessage()
    key.hwnd, key.message, key.wParam = int(page.window().winId()), 0x0100, 0xE5          # an input method at work: no key yet
    page._native_key_filter.nativeEventFilter(b'windows_generic_MSG', ctypes.addressof(key))
    assert not window._bunny_late[0].over
    key.wParam = 0x2E
    page._native_key_filter.nativeEventFilter(b'windows_generic_MSG', ctypes.addressof(key))
    assert window._bunny_late[0].over and not pressing.flipped() and not page._before_keys
    page.undo_stack.push(media_graph_command(
        page.project, '删除', lambda project: project.video_tracks[0].clips.pop(0)))         # with the lock on it: theirs to do
    deadline = time.monotonic() + .8
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.005)
    assert page.undo_stack.undoText() == '删除'
    assert any('：没做成。' in line for line in hers(pressing)) == (button == '翻转画面')


def test_what_is_dropped_right_after_her_press_is_the_users(pressing):
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    page = pressing.page

    class Lane(QWidget):
        def dragEnterEvent(self, event):  # noqa: N802
            event.acceptProposedAction()

        def dropEvent(self, _event):  # noqa: N802
            page.undo_stack.push(media_graph_command(page.project, '拖进来', lambda project: setattr(
                project.video_tracks[0].clips[0].transform, 'opacity', .5)))
    lane = Lane(pressing.window)
    lane.setAcceptDrops(True)
    lane.show()
    QApplication.processEvents()
    bt.run_turn(pressing.window, [('ui_press', dict(text='翻转画面'))], None)
    QApplication.processEvents()
    QApplication.processEvents()
    data, how = QMimeData(), (Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(lane, QDragEnterEvent(QPoint(5, 5), how[0], data, *how[1:]))
    QApplication.sendEvent(lane, QDropEvent(QPointF(5, 5), how[0], data, *how[1:]))
    assert any('：没做成。' in line for line in hers(pressing))
    assert not pressing.flipped() and page.undo_stack.undoText() == '拖进来'


def test_what_the_user_types_to_her_does_not_let_her_past_a_lock(pressing):
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtWidgets import QApplication, QLineEdit
    words = QLineEdit(pressing.window)
    words.setObjectName('bunnyChatInput')
    words.show()
    words.setFocus()
    QApplication.processEvents()
    typing = QTimer(words, interval=30)
    typing.timeout.connect(lambda: QApplication.sendEvent(words, QInputMethodEvent('zai', [])))
    typing.start()
    receipt, = hers(pressing, ('ui_set', dict(text='翻转程度', value=40)))
    typing.stop()
    assert '：没做成。' in receipt and not pressing.flipped()


def test_her_press_waits_until_the_user_lets_go_of_a_value(pressing):
    """A drag is one open step: what she did in it could not be taken out again, and she was told it had been."""
    from PySide6.QtWidgets import QApplication
    page = pressing.page
    QApplication.processEvents()
    page._scrub_active = True
    page.undo_stack.beginMacro('拖动调整样式')
    bt.run_turn(pressing.window, [('ui_press', dict(text='翻转画面'))], None)
    deadline = time.monotonic() + .3
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.005)
    assert not pressing.flipped()
    page._scrub_active = False
    page.undo_stack.endMacro()
    assert any('：没做成。' in line for line in hers(pressing)) and not pressing.flipped()


def test_a_press_refused_after_the_question_was_cancelled_is_not_told_in_the_next(pressing, monkeypatch):
    told = []

    class Model:
        def pop(self, _index):
            told.append([row['content'] for row in self.requests[-1]['messages'] if row['role'] == 'tool'])
            return dict(content='{"lines":["好"]}')
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    bt.run_turn(pressing.window, [('ui_press', dict(text='翻转画面'))], None)
    deadline = time.monotonic() + .8
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.005)
    assert pressing.window._bunny_late[0].refused
    with talking(monkeypatch, pressing.window, 'auto', Model()) as chat:
        ask(chat, '这个工程多长')
    assert not pressing.window._bunny_late and not any(told)


def test_a_tool_that_only_reads_is_no_change_of_hers(workbench):
    from twobyteasr.app.bunny_mcp import _bridge
    from twobyteasr.timeline.ai_review_commands import writes
    window, page = workbench
    _bridge(window)
    was = writes(page.project)
    for name, args in (('project_info', {}), ('select_cue', dict(number=2)), ('zoom_timeline', dict(how='in'))):
        receipt, = bt.run_turn(window, [(name, args)], None).receipts
        assert '：成功。' in receipt and writes(page.project) == was, name       # else a false 「改好了」 would pass for it


def test_a_press_that_takes_long_is_heard_out(pressing, monkeypatch):
    monkeypatch.setattr('twobyteasr.app.bunny_mcp.MOST_WAIT_S', 0.)         # over before the press had its turn
    receipt, = hers(pressing, ('ui_press', dict(text='翻转画面')))
    assert '：没做成。' in receipt and not pressing.flipped()


@pytest.mark.parametrize('button', ['翻转画面', '看一下'])
def test_what_she_does_after_a_press_waits_for_the_locks(pressing, monkeypatch, button):
    """In one answer: a press, an effect far from the lock, one more press. The effect was written while the press was still
    looked at, went with it when the lock took it back, and her receipt said it was there (2026-12-23)."""
    from twobyteasr.app.bunny_mcp import _bridge
    page, bridge = pressing.page, _bridge(pressing.window)
    steps = page.undo_stack.index()

    class Model:
        def pop(self, _index):
            if any(row['role'] == 'tool' for row in self.requests[-1]['messages']):
                return dict(content='{"lines":["弄完了"]}')
            effect = dict(project_id=page.project.project_id, revision=bridge.revision, effect='saturation', start_s=4, end_s=5)
            return dict(tool_calls=[call('ui_press', dict(text=button)), call('mcp__add_effect', effect, 2),
                                    call('ui_press', dict(text='看两下'), 3)])
    brain = Model()
    with talking(monkeypatch, pressing.window, 'auto', brain) as chat:
        ask(chat, '按一下，4 秒那里加个效果')
    told = next(rows for rows in ([row['content'] for row in request['messages'] if row['role'] == 'tool']
                                  for request in reversed(brain.requests)) if rows)     # the last one only asks what to suggest next
    press, effect, last = told
    assert not pressing.flipped()
    if button == '看一下':
        assert '：成功。' in press and json.loads(effect.partition('：')[2])['undoable'], (press, effect)
        assert page.undo_stack.index() == steps + 1 and [row['start_ms'] for row in el.rows(page.project)] == [1000, 4000]
    else:
        assert '：没做成。' in press and '前一步失败，未执行' in effect and '前一步失败，未执行' in last, (press, effect, last)
        assert page.undo_stack.index() == steps and [row['start_ms'] for row in el.rows(page.project)] == [1000]
        assert not any('：成功。' in line for entry in chat.log_entries for line in entry['receipts'])


def test_a_press_that_leaves_the_lock_alone_is_kept_and_no_lock_costs_nothing(pressing):
    from twobyteasr.app.bunny_mcp import late
    from twobyteasr.timeline.ai_review_commands import note_command
    page = pressing.page
    late(pressing.window, lambda: page.undo_stack.push(note_command(page.project, 0, '看这里')))
    assert hers(pressing) == [] and page.undo_stack.undoText() == 'AI 剪辑：记下意见'
    page.undo_stack.clear()
    page.project.studio_state.pop('ai_review')
    receipt, = hers(pressing, ('ui_press', dict(text='翻转画面')))
    assert '：成功。' in receipt and pressing.flipped() and not pressing.window._bunny_late
    planted(page)
