"""What the window offers to change fits the candidate, and goes the way that can really change it."""
import json

import pytest

from twobyteasr import i18n
from twobyteasr.caption_design import candidate_advice as advice
from twobyteasr.caption_design import candidate_words as words

LOOK_KEYS = {'outline-colour', 'outline-width', 'outline-add', 'gradient', 'text-colour', 'size', 'material', 'glow', 'depth',
             'plate-alpha', 'plate-round', 'plate-add', 'weight', 'readable', 'calm'}


def track(phase, target, away, home, **more):
    return dict(target=target, phase=phase, start=0, end=1, ease='power2.out', **{'from': away, 'to': home}, **more)


def design(css, *, html='<div class="cap"><span class="plate"></span>{{words}}</div>', size=82, weight=900, ledger='x', material='',
           tracks=None, **motion):
    tracks = tracks if tracks is not None else [track('build', '.wt-w', dict(y=40, opacity=0), dict(y=0, opacity=1), stagger=dict(amountMs=160)),
                                                track('resolve', '.cap', dict(y=0), dict(y=30, opacity=0))]
    return dict(id='A', name='稿', ledger_path=ledger, materials=[material], authored_theme=dict(
        cueHtml=html, cueCss=css, appearance=dict(fontSize=size, fontWeight=weight),
        motionSpec=dict(dict(version=2, buildMs=520, resolveMs=400, tracks=tracks), **motion)))


def found(concept):
    return {row.key: row for row in advice.suggestions(concept)}


def test_outline_text_and_size_are_read_from_the_design():
    rows = found(design('.wt-w{color:#8A5A34;-webkit-text-stroke:3px #F2E6C8}'))
    assert rows['outline-colour'].sentence.startswith('把描边从米白换成') and rows['outline-colour'].colours[0] == '#F2E6C8'
    assert 'outline-add' not in rows and rows['text-colour'].sentence.startswith('把字的颜色从棕色换成')
    assert rows['size'].sentence == '把字号从 82 改到 95，其他不变。'
    assert rows['entrance'].sentence == '入场从 0.52 秒改到 0.31 秒，利落一点。'
    assert 'plate-add' in rows and 'plate-alpha' not in rows


def test_colours_chosen_together_never_meet():
    rows = found(design('.wt-w{color:#8A5A34;-webkit-text-stroke:3px #F2E6C8}'))
    outline, text = rows['outline-colour'].colours[1], rows['text-colour'].colours[1]
    assert outline != text and advice.contrast(outline, '#8A5A34') >= 3 and advice.contrast(text, '#F2E6C8') >= 3


def test_a_plate_a_material_and_a_template_change_what_is_offered():
    rows = found(design('.plate{background:rgba(20,20,30,.9);border-radius:14px}.wt-w{color:#fff}', material='旧木板'))
    assert rows['plate-alpha'].label == '底框透一点' and rows['plate-round'].label == '底框改直角' and 'plate-add' not in rows
    assert rows['material'].label == '旧木板更明显' and 'outline-add' in rows
    moved = found(design('.wt-w{color:#fff}', tracks=[], template=dict(id='hud', params=dict(intensity='heavy'))))
    assert moved['template'].label == '动作柔和一点' and not {'entrance', 'hold', 'exit', 'bounce'} & set(moved)


def test_what_the_picture_check_found_is_said_and_its_way_out_comes_first():
    """The sentences are picture_check.plain_notes'; a new version's own receipt counts, not the note of the old one."""
    from twobyteasr.caption_design.picture_check import plain_notes
    line = dict(covered=[dict(text='金', share=.4, side='后层')], weak=[dict(ground='dark', share=.6)], missing=[], characters='全是金子', board=9., hidden=0., shredded=1.)
    notes = plain_notes([('一行', line)])
    concept = dict(design('.plate{background:#222}.wt-w{color:#8A5A34;-webkit-text-stroke:3px #7A4A2A}'), picture_notes=notes)
    rows = advice.suggestions(concept)
    assert advice.picture_notes(concept) == notes and [row.key for row in rows[:4]] == ['uncover', 'readable', 'calm', 'plate-size']
    assert not {'outline-colour', 'material'} & {row.key for row in rows} and advice.contrast(rows[1].colours[0], '#8A5A34') > 2
    assert [advice.change_scope(row.sentence) for row in rows[:4]] == ['move', 'look', 'look', 'move']
    concept['preview_receipt'] = dict(validation=dict(picture=dict(notes=[])))
    assert advice.picture_notes(concept) == [] and 'readable' not in found(concept)


def test_nothing_is_offered_where_nothing_can_be_changed():
    assert advice.suggestions(dict(id='A', name='只有说明', composition='……', ledger_path='x')) == []
    assert advice.suggestions(design('.wt-w{color:#fff}', ledger='')) == []


def test_every_batch_is_full_and_the_turns_show_everything():
    rows = advice.suggestions(design('.wt-w{color:#fff}'))
    assert len(rows) > advice.BATCH
    seen = [advice.batch(rows, turn) for turn in range(4)]
    assert all(len(part) == advice.BATCH for part in seen) and {row.key for part in seen for row in part} == {row.key for row in rows}


@pytest.mark.parametrize('language', ['zh', 'zh-Hant', 'en', 'ja'])
def test_each_sentence_takes_the_route_that_can_do_it(monkeypatch, language):
    """Colour, outline, size and box cannot be changed by the movement route, nor movement by the other one."""
    monkeypatch.setattr(advice, 'tr', lambda text, **values: i18n.translate(text, language).format(**values))
    for concept in (design('.wt-w{color:#8A5A34;-webkit-text-stroke:3px #F2E6C8;text-shadow:0 0 30px #fff}', weight=500),
                    design('.plate{background:rgba(20,20,30,.5)}.wt-w{color:#fff;-webkit-text-stroke:12px #000;text-shadow:2px 3px 0 #000}', material='冰', size=110),
                    design('.plate{background:#222;border-radius:9px}.wt-w{background:linear-gradient(#fff,#f80);-webkit-background-clip:text}', buildMs=200, resolveMs=0),
                    design('.wt-w{color:#fff}', tracks=[dict(track('build', '.wt-w', dict(scaleX=.4), dict(scaleX=1)), ease='back.out(1.6)')]),
                    design('.wt-w{color:#fff}', tracks=[], template=dict(id='hud', params=dict(intensity='normal'))),
                    dict(design('.wt-w{color:#fff}'), picture_notes=['压住', '太接近', '太碎', '底板偏大'])):
        for row in advice.suggestions(concept):
            assert advice.change_scope(row.sentence) == (advice.LOOK if row.key in LOOK_KEYS else advice.MOVE), (language, row)


@pytest.mark.parametrize('text,scope', [
    ('', ''), ('描边换成金色，动作别动', 'look'), ('入场慢一点', 'move'), ('入场慢一点，字大一点', 'both'), ('框窄一点，字体不变', 'move'), ('底框再小一点', 'move'), ('底框换成大红色', 'look'),
    ('完全不要这个样子', 'both'), ('make it bigger', 'look'), ('slower entrance, keep the colours', 'move')])
def test_scope_of_what_the_user_wrote(text, scope):
    assert advice.change_scope(text) == scope


def test_the_request_says_which_half_may_change(tmp_path):
    ledger = tmp_path/'ledger.json'
    ledger.write_text(json.dumps(dict(visual_revision_counts=dict(A=1))), 'utf8')
    concept = dict(id='A', ledger_path=str(ledger))
    assert advice.revision_request(concept, ' 描边粗一点 ') == ('描边粗一点', dict(art_revision=True))
    assert advice.revision_request(concept, '入场慢一点') == ('入场慢一点', {})
    text, route = advice.revision_request(concept, '入场慢一点，字换成蓝色')
    assert route == dict(scoped_revision=True) and text.startswith('入场慢一点，字换成蓝色\n只改上面点名的地方')
    ledger.write_text(json.dumps(dict(visual_revision_counts=dict(A=2))), 'utf8')      # the movement route refuses a third one
    assert advice.revision_request(concept, '入场慢一点')[1] == dict(scoped_revision=True)


@pytest.mark.parametrize('technical,plain', [
    (dict(category='motion_structure', actual='transformOrigin at track level'), '动作写法有问题'),
    (dict(category='output_incomplete', actual='输出截断'), 'AI 写到一半就断了'),
    (dict(category='transport_error', actual='503 read timeout'), '等太久没有结果'),
    (dict(category='x', actual='something nobody has seen'), '没有通过检查')])
def test_failures_are_said_in_plain_words(technical, plain):
    assert plain in words.failure_reason(dict(technical_errors=[technical]))


def test_messages_of_the_task_code_are_said_in_plain_words():
    assert words.plain_message('已有生成/恢复任务在运行，未重复发送；可继续等待或停止并保留').startswith('上一件事还没做完')
    assert words.plain_message('当前请求已取消；已应用的主题保留') == '停下来了，写好的部分都留着。'
    assert words.plain_message('正在渲染 36/144 帧', busy=True) == '正在画预览：25%'
    assert words.plain_message('恢复未完成：材质增强改变了保护的结构或动作：motionSpec') == '改动碰到了字的位置或动作，没有换上去。'
