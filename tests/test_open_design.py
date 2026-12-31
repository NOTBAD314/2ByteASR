"""How one answer is read, changed and drawn again. No provider is called."""
import copy
from types import SimpleNamespace

import pytest

from tests.caption_subjects import ALL, MINECRAFT, OCEAN, SAKURA
from tests.old_drafts import build_score, palette, resolve_layers
from tests.test_caption_subjects import drawn
from twobyteasr.caption_design import open_design as od
from twobyteasr.caption_design.motion_artwork import revise_scene


def state(case):
    rows, style, score, _, _ = drawn(case)
    return dict(layers=rows, style=style, score=score)


def session(tmp_path, answer, **context):
    asked = []

    def ask(phase, contract, read):
        asked.append((phase, contract))
        return read(copy.deepcopy(answer))
    return SimpleNamespace(context=dict(context), adjustments=[], preview={}, folder=tmp_path, progress=lambda *a: None, ask=ask, asked=asked,
                           cancel=lambda: False, budget=SimpleNamespace(check=lambda cancel: None))


def test_the_questions_teach_a_craft_and_name_no_work():
    words = ''.join((od.TASTE, od.SKETCH, od.LETTERING, od.MOTION, od.PATCH))
    for work in ('法杖', '礼帽', '王冠', '草方块', '钻石镐', '祭坛', '炼金', '朱砂', '警示', '录像带', 'Noita', 'Minecraft', '我的世界', '芙宁娜', '绝区零', '特摄', '沃兹', '冰女皇'):
        assert work not in words
    assert words.count('禁') + words.count('严禁') + words.count('不得') == 0
    for technique in ('pixels', 'blocks', 'brush', 'print', 'flow', 'path'):
        assert technique in words
    assert len(words) < 5000, 'five short questions, not a rule book'


def test_a_things_colour_place_and_pace_can_be_changed():
    before = state(OCEAN)
    after = od.apply_patch(before, [dict(target='L2', set=dict(x=20, fill='accent')), dict(target='lettering', set=dict(size=110, light='#FFE9C9')),
                                    dict(target='timing', set=dict(build=600, exit='wipe'))], [], dict(text=OCEAN['text']), 96)
    assert after['layers'][1]['x'] == 20 and after['layers'][1]['fill'] == 'accent'
    assert after['style']['size'] == 110 and after['style']['light'].upper() == '#FFE9C9' and after['score']['build'] == 600
    assert after['layers'][0] == before['layers'][0] and before == state(OCEAN)


def test_a_thing_can_be_taken_out_and_another_added():
    """What the user asked of the Minecraft draft: the drawing itself changes, not only its size."""
    before = state(MINECRAFT)
    extra = dict(kind='pixels', rows=['.ee.', 'eeee', '.mm.'], cell=14, x=-220, y=-120)
    after = od.apply_patch(before, [dict(target='L3', remove=True), dict(target='add', set=extra)], [], dict(text=MINECRAFT['text']), 96)
    assert after == od.apply_patch(before, [dict(target='L3', set=dict(remove=True)), dict(target='add', set=extra)], [], dict(text=MINECRAFT['text']), 96)
    assert [r['kind'] for r in after['layers']] == ['blocks', 'blocks', 'pixels'] and after['layers'][2]['rows'] == extra['rows']
    assert len(after['score']['parts']) == 3 and [p['i'] for p in after['score']['parts']] == [0, 1, 2]


def test_a_locked_thing_stays():
    with pytest.raises(ValueError):
        od.apply_patch(state(OCEAN), [dict(target='L2', set=dict(x=20))], ['L2'], dict(text=OCEAN['text']), 96)


@pytest.mark.parametrize('mode', ['digital', 'ornamental'])
def test_an_older_draft_can_be_drawn_again_openly(tmp_path, mode):
    rows = resolve_layers([dict(kind='prism', r=140, width=80), dict(kind='arc', r=190, sweep=60)])
    old = dict(layers=rows, style=palette({}, mode, '夜之城的春天'), score=build_score(rows, {}))
    answer = {k: SAKURA[k] for k in ('layers', 'style', 'score')}
    job = session(tmp_path, answer, subject=SAKURA['subject'], text=SAKURA['text'], language=mode, **old)
    revise_scene(job, dict(name='夜樱', design='霓虹与枯枝'), dict(locks=[], changes=['换成樱花枝']))
    assert [phase for phase, _ in job.asked] == ['patch'] and '重画整份' in job.asked[0][1]
    assert job.context['style']['open'] and [r['kind'] for r in job.context['layers']] == [r['kind'] for r in SAKURA['layers']]


def test_an_older_draft_keeps_its_own_small_changes(tmp_path):
    rows = resolve_layers([dict(kind='prism', r=140, width=80), dict(kind='arc', r=190, sweep=60)])
    old = dict(layers=rows, style=palette({}, 'ornamental', '月夜'), score=build_score(rows, {}))
    job = session(tmp_path, dict(patch=[dict(target='L1', set=dict(width=95))]), subject='月夜', text='月夜', language='ornamental', **old)
    revise_scene(job, dict(name='月', design='月下的轮廓'), dict(locks=[], changes=['宽一点']))
    assert job.context['layers'][0]['width'] == 95 and not job.context['style'].get('open')


def test_a_layer_that_leaves_takes_its_own_movement(tmp_path):
    case = ALL['stardew']
    layers = [case['layers'][0], dict(kind='path', d='M0 0L40 0L20 40Z', opacity=0), case['layers'][1]]
    score = dict(case['score'], parts=[dict(i=0, action='draw', at=0, span=.6), dict(i=2, action='float', at=.5, span=.4)])
    job = session(tmp_path, None, subject=case['subject'], text=case['text'])
    od.read_whole(job, dict(name='钓鱼', design='小屋与鱼竿'), dict(layers=layers, style=case['style'], score=score))
    assert [r['kind'] for r in job.context['layers']] == ['pixels', 'pixels']
    assert [p['action'] for p in job.context['score']['parts']] == ['draw', 'float']


def test_the_first_study_that_can_be_drawn_is_taken(tmp_path):
    """No area, no genre and no likeness decides; the author's own order does."""
    text = ALL['ocean']['text']
    job = session(tmp_path, None, subject='海洋科普', text=text)
    broken = dict(name='坏稿', layers=[dict(kind='path', d='not a path')])
    good = dict(name='鲸', layers=ALL['ocean']['layers'])
    try:
        rows = od.choose_layers(job, dict(name='鲸歌', design='鲸从浪里起身'), dict(studies=[broken, good]))
    except Exception as exc:
        if 'node' in str(exc).lower() or 'gsap' in str(exc).lower():
            pytest.skip('this copy has no page runtime')
        raise
    assert [r['kind'] for r in rows] == [r['kind'] for r in ALL['ocean']['layers']]
    assert job.context['selected_study'] == dict(index=2, name='鲸')
