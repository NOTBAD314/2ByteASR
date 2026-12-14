"""Bones, parameters, expressions, animations and layers in the 「木偶」 card, on the picture and on the timeline
(``studio/puppet_rig_card.py``, ``studio/puppet_canvas_bones.py``), on a real Studio page, offscreen, the engine faked."""
from __future__ import annotations

import ast
import json
import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QWidget

from twobyteasr.puppet import document as documents
from twobyteasr.puppet import parameters, rig, skeleton, store, weights
from twobyteasr.puppet.clip_binding import KEY
from twobyteasr.studio import puppet_canvas
from twobyteasr.studio import puppet_canvas_tools as pieces
from twobyteasr.studio import puppet_rig_card as rig_card

from .puppet_fakes import quiet_hooks  # noqa: F401
from .studio_layers import select
from .test_puppet_canvas import CONTROL, DOWN, MOVE, UP, bare_clip, bound_clip, engine, made, on, page, png, ready, studio_page  # noqa: F401
from .test_puppet_card import drag, typed
from .test_puppet_project import data_root  # noqa: F401
from .test_w2e_object_mask_and_tracking import await_gui
from .text_page import click, mouse, settle

ROOT = Path(__file__).resolve().parents[1]
ALT = Qt.KeyboardModifier.AltModifier
BOXES = {'body': (380, 450, 240, 450), 'arm': (600, 470, 300, 70), 'head': (350, 100, 300, 330)}


def character():
    """Three layers, four bones, three parameters, an expression, an animation. The stage is 1500 x 1500."""
    textures, parts = [], []
    for order, (name, (x, y, wide, high)) in enumerate(BOXES.items()):
        sha = store.put_texture(png(np.full((high, wide), 255, np.uint8)))
        textures.append({'id': f't_{name}', 'file': f'textures/{sha}.png', 'sha256': sha, 'width': wide, 'height': high})
        parts.append({'id': name, 'name': {'body': '身体', 'arm': '手臂', 'head': '脸'}[name], 'texture': f't_{name}',
                      'rect': [x, y, wide, high], 'origin': [x + wide / 2, y + high / 2], 'order': order, 'visible': True, 'tags': []})
    parts[0]['bone'], parts[2]['bone'] = 'spine', 'neck'

    def param(name, words, group, low=-1., default=0., auto=None):
        return {'id': name, 'name': words, 'min': low, 'max': 1., 'default': default, 'group': group, 'auto': auto}

    def bone(name, words, parent, head, tail, tags=()):
        return {'id': name, 'name': words, 'parent': parent, 'head': list(head), 'tail': list(tail), 'tags': list(tags)}
    return documents.validate({
        'format': documents.FORMAT, 'version': documents.VERSION, 'id': 'pup-rig', 'name': '兔白',
        'canvas': {'width': 1000, 'height': 1000}, 'stage': {'x': -250, 'y': -250, 'width': 1500, 'height': 1500},
        'textures': textures, 'parts': parts, 'meshes': [], 'pins': [], 'chains': [], 'provenance': {'source': 'test'},
        'bones': [bone('spine', '脊柱', None, (500, 900), (500, 450), ['spine']), bone('neck', '头', 'spine', (500, 450), (500, 200)),
                  bone('upper', '上臂', 'spine', (620, 505), (760, 505)), bone('fore', '前臂', 'upper', (760, 505), (890, 505))],
        'parameters': [param('eye_open', '睁眼', '脸', 0., 1.), param('mouth_form', '嘴形', '脸'), param('head_tilt', '歪头', '头')],
        'keyforms': [{'param': 'head_tilt', 'target': 'bone:neck', 'at': [{'value': -1, 'rotation': -20}, {'value': 1, 'rotation': 20}]}],
        'expressions': [{'id': 'smile', 'name': '笑', 'params': {'eye_open': .2, 'mouth_form': 1.}}],
        'animations': [{'id': 'wave', 'name': '挥手', 'duration_ms': 800, 'tracks': {'bone:upper.rotation': [[0, 0, 'linear'], [400, -40, 'linear'], [800, 0, 'linear']]}}]})


def bind(page, document, monkeypatch):  # noqa: F811
    from twobyteasr.studio.puppet_commands import set_puppet_command
    track = page.project.video_tracks[1]
    page.undo_stack.push(set_puppet_command(page.project, track.id, track.clips[0].id,
                                            {'id': document['id'], 'doc': store.put_document(document), 'fps': 25.}, '做成木偶'))
    track = page.project.video_tracks[1]
    select(page, track, track.clips[0])
    found = made(page, monkeypatch)
    ready(found)
    return found


@pytest.fixture
def editor(page, monkeypatch):  # noqa: F811
    """The canvas editor on that character; its card has every section."""
    found = bind(page, character(), monkeypatch)
    card = page.puppet_card
    await_gui(lambda: card.ready and card.stage.ready, seconds=20)
    card.open_rig()
    card.rig_card.folded.clear()
    await_gui(lambda: card.rig_card.ready and not card.rig_card._more.isActive(), seconds=20)
    page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
    page.resize(1520, 1800)
    card.rig_card.show()
    card.rig_card.show_moment()
    settle()
    page.undo_stack.clear()
    return found


def stroke(page, *spots, modifiers=Qt.KeyboardModifier.NoModifier):  # noqa: F811
    """Pressed at the first place, over the others, let go at the last; widget pixels."""
    mouse(page, DOWN, spots[0], modifiers)
    for spot in spots[1:]:
        mouse(page, MOVE, spot, modifiers)
        settle(2)
    await_gui(lambda: not page.video_compositor.puppet_editor.pace.isActive(), seconds=3)
    mouse(page, UP, spots[-1], modifiers)
    settle()


def between(a, b, count=5):
    return [a + (b - a) * (k / count) for k in range(count + 1)]


def bone_at(editor, bone, end, share=None):
    at = skeleton.bone_handles(editor.session.document(), editor.session.shown(), editor.session.source_ms())[bone]
    if share is None:
        return editor._space().point(*at[end])
    return editor._space().point(*(a + (b - a) * share for a, b in zip(at['head'], at['tail'])))


def keys(editor):
    return editor.session.record().get('keys') or {}


# ---------------------------------------------------------------- the card
def test_a_puppet_without_bones_has_the_card_it_had(page, monkeypatch):  # noqa: F811
    bound_clip(page)
    editor = made(page, monkeypatch)
    sections = page.puppet_card.rig_card
    assert not sections.ready and sections.above.isHidden() and sections.below.isHidden()
    assert sections.above.layout().count() == 0 and not editor.boned()
    assert not editor.set_tool('weight') and 'weight' not in dict(editor.tools.column.cells())


def test_a_parameter_is_dragged_and_is_one_step(page, editor):  # noqa: F811
    from PySide6.QtTest import QTest
    from .test_puppet_card import RELEASE, pointer
    sections, page.timeline.playhead_ms = page.puppet_card.rig_card, 200
    editor.session.refresh()
    line = next(line for line in sections.lines if line.param['id'] == 'mouth_form')
    assert [line.param['name'] for line in sections.lines] == ['睁眼', '嘴形', '歪头'] and line.value() == 0
    assert [group.words for group in sections.groups if not group.isHidden()] == ['脸', '头']
    drag(line.bar, .8, release=False)
    await_gui(lambda: editor.seen and editor.seen[-1]['keys'].get('param:mouth_form'), seconds=3)
    assert page.undo_stack.count() == 0 and keys(editor) == {} and line.value() == pytest.approx(60, abs=2)
    pointer(line.bar, RELEASE, line.bar._x(line.bar.value()))
    settle()
    assert page.undo_stack.count() == 1 and page.undo_stack.undoText() == '调「嘴形」'
    [[ms, value, _curve]] = keys(editor)['param:mouth_form']
    assert ms == 200 and value == pytest.approx(.6, abs=.02) and line.key.state == 'on'
    page.timeline.playhead_ms = 400
    editor.session.refresh()
    assert line.key.state == 'anim' and line.value() == pytest.approx(60, abs=2)
    line.key.click()
    assert [row[0] for row in keys(editor)['param:mouth_form']] == [200, 400]
    assert editor.session.selected == 'param:mouth_form'    # taking its slider chose it
    editor.session.select(None)
    QTest.mouseClick(line.caption, Qt.MouseButton.LeftButton)
    assert editor.session.selected == 'param:mouth_form' and line.lit and not sections.calm.isHidden()
    sections.calm.click()
    assert keys(editor) == {}
    page.undo_stack.undo()
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert keys(editor) == {} and page.undo_stack.index() == 0


def test_an_animation_is_chosen(page, editor):  # noqa: F811
    sections = page.puppet_card.rig_card
    menu = sections.animation_menu()
    assert [action.text() for action in menu.actions()] == ['不放', '挥手'] and sections.speed.isHidden()
    menu.actions()[1].trigger()
    assert editor.session.record()['animation'] == {'id': 'wave', 'start_ms': 0, 'speed': 1., 'loop': True}
    assert sections.animation.words == '挥手' and not sections.speed.isHidden()
    typed(sections.speed, 200)
    sections.after.chosen.emit(False)
    page.timeline.playhead_ms = 400
    editor.session.refresh()
    sections.from_here.click()
    assert editor.session.record()['animation'] == {'id': 'wave', 'start_ms': 400, 'speed': 2., 'loop': False}
    assert page.undo_stack.count() == 4
    sections.play(None)
    assert 'animation' not in editor.session.record() and sections.speed.isHidden()


def test_the_list_of_bones(page, editor, monkeypatch):  # noqa: F811
    sections, session = page.puppet_card.rig_card, editor.session
    assert [(row.name, row.depth) for row in sections.bones.rows] == [('脊柱', 0), ('头', 1), ('上臂', 1), ('前臂', 2)]
    assert sections.bones.rows[0].words == '身体' and sections.details.isHidden()
    sections.bones.picked.emit('upper')
    assert session.selected == 'bone:upper' and not sections.details.isHidden() and sections.parent_box.words == '脊柱'
    assert [action.text() for action in sections.parent_menu().actions()] == ['谁也不跟', '脊柱', '头']      # not what it carries
    typed(sections.turn, 30)
    assert keys(editor) == {'bone:upper.rotation': [[0, 30., 'linear']]}
    sections.follow_bone('neck')
    assert next(bone for bone in session.document()['bones'] if bone['id'] == 'upper')['parent'] == 'neck'
    edit = sections.bones.start_naming('upper')
    edit.setText('左上臂')
    edit.keep()
    assert next(bone for bone in session.document()['bones'] if bone['id'] == 'upper')['name'] == '左上臂'
    sections.hang('arm', 'upper')
    assert sections.carries.words == '手臂'
    sections.bones.eye_clicked.emit('upper')
    assert 'upper' not in editor.bones.handles() and not sections.bones.rows[2].eye
    sections.remove.click()
    document = session.document()
    assert [bone['id'] for bone in document['bones']] == ['spine', 'neck', 'fore'] and session.selected is None
    assert next(part for part in document['parts'] if part['id'] == 'arm')['bone'] == 'neck' and keys(editor) == {}
    while page.undo_stack.canUndo():
        page.undo_stack.undo()
    assert session.document() == character()


def test_dozens_of_pins_are_folded_until_one_is_chosen(page, monkeypatch):  # noqa: F811
    document = {**character(), 'id': 'pup-pins'}
    for k in range(9):
        document = rig.add_pin(document, 'fixed', (420 + 40 * (k % 4), 130 + 60 * (k // 4)), name=f'钉{k}', layer='head')[0]
    editor = bind(page, document, monkeypatch)
    card = page.puppet_card
    card.rig_card.folded.add('部位')                                 # as it is at first
    card.open_rig()
    await_gui(lambda: card.rig_card.ready and not card.rig_card._more.isActive(), seconds=20)
    settle()
    assert card.rig_card.heads['部位'].isVisibleTo(card.card) and all(row.isHidden() for row in card.rows)
    editor.session.select(card.own_parts()[0].id)
    await_gui(lambda: sum(not row.isHidden() for row in card.rows) == 9, seconds=5)
    card.rig_card.heads['部位'].click()
    assert all(row.isHidden() for row in card.rows)


def test_the_list_of_layers(page, editor):  # noqa: F811
    sections, session = page.puppet_card.rig_card, editor.session
    assert [(row.name, row.box) for row in sections.layers.rows] == [('脸', '头'), ('手臂', '谁也不跟'), ('身体', '脊柱')]
    await_gui(lambda: 'head' in sections.layers.images, seconds=5)
    sections.layers.picked.emit('head')
    assert sections.split.isEnabled() and sections.solo.isEnabled()
    before, steps = session.record(), page.undo_stack.count()
    sections.solo.click()
    assert [p['id'] for p in store.get_document(session.shown()['doc'])['parts'] if p['visible']] == ['head']
    assert session.record() == before and all(p['visible'] for p in session.layers()) and page.undo_stack.count() == steps
    sections.solo.click()
    assert session.shown() == before and page.undo_stack.count() == steps
    sections.layers.eye_clicked.emit('head')
    assert not next(part for part in session.document()['parts'] if part['id'] == 'head')['visible']
    sections.layers.picked.emit('arm')
    assert session.layer == 'arm' and sections.auto.isEnabled() and not sections.brush.isEnabled()
    assert [action.text() for action in sections.bones_menu('arm').actions()][:2] == ['谁也不跟', '脊柱']
    page.undo_stack.undo()


def test_a_moving_playhead_makes_no_widgets(page, editor):  # noqa: F811
    sections = page.puppet_card.rig_card
    editor.session.select('bone:neck')
    settle()
    before = len(page.puppet_card.holder.findChildren(QWidget))
    for ms in range(0, 900, 40):
        page.timeline.playhead_ms = ms
        editor.session.refresh()
    assert len(page.puppet_card.holder.findChildren(QWidget)) == before
    assert sections.above.isVisible()


# ---------------------------------------------------------------- the picture
def test_bones_are_drawn_turned_and_reached_with(page, editor):  # noqa: F811
    assert editor.set_tool('bone')
    await_gui(lambda: 'weight' in dict(editor.tools.column.cells()), seconds=3)
    start, session = on(editor, 400, 700), editor.session
    stroke(page, *between(start, on(editor, 300, 800)))
    first = session.document()['bones'][-1]
    assert page.undo_stack.undoText() == '加骨骼' and first['parent'] is None and session.selected == 'bone:' + first['id']
    assert [*first['head'], *first['tail']] == pytest.approx([400, 700, 300, 800], abs=3)
    stroke(page, *between(bone_at(editor, first['id'], 'tail'), on(editor, 200, 700)))
    child = session.document()['bones'][-1]
    assert child['parent'] == first['id'] and child['head'] == first['tail']            # joined, not just near
    stroke(page, *between(bone_at(editor, first['id'], 'tail'), on(editor, 320, 860)), modifiers=ALT)
    bones = {bone['id']: bone for bone in session.document()['bones']}
    assert bones[first['id']]['tail'] == bones[child['id']]['head'] == pytest.approx([320, 860], abs=3)
    assert page.undo_stack.count() == 3 and keys(editor) == {}
    while page.undo_stack.canUndo():
        page.undo_stack.undo()
    assert session.document() == character()

    page.undo_stack.clear()
    assert editor.set_tool('select')
    page.timeline.playhead_ms = 400
    session.refresh()
    middle, body = bone_at(editor, 'fore', 'head'), bone_at(editor, 'fore', 'tail', .6)
    stroke(page, *[middle + QPointF(math.cos(a) * (body - middle).x(), math.sin(a) * (body - middle).x()) for a in np.linspace(0, math.pi / 4, 6)])
    assert list(keys(editor)) == ['bone:fore.rotation'] and editor.seen
    time, turned, _curve = keys(editor)['bone:fore.rotation'][0]
    assert time == 400 and 20 < turned < 70 and page.undo_stack.undoText() == '转动「前臂」'
    to = on(editor, 760, 700)
    stroke(page, *between(bone_at(editor, 'fore', 'tail'), to))
    assert set(keys(editor)) == {'bone:fore.rotation', 'bone:upper.rotation'}           # the parent bends along
    there = bone_at(editor, 'fore', 'tail')
    assert (there.x(), there.y()) == pytest.approx((to.x(), to.y()), abs=1.5) and page.undo_stack.count() == 2
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert keys(editor) == {}


def test_fixed_pins_and_chains_keep_out_of_sight_among_bones(page, monkeypatch):  # noqa: F811
    document = rig.add_pin({**character(), 'id': 'pup-quiet'}, 'fixed', (400, 180), name='钉', layer='head')[0]
    document = rig.add_chain(document, [(520, 160), (520, 300), (560, 380)], name='发', layer='head')[0]
    editor = bind(page, document, monkeypatch)
    drawn = {}
    monkeypatch.setattr(puppet_canvas, 'paint_part',
                        lambda painter, kind, *rest: drawn.update({kind: round(painter.opacity(), 2)}))

    def seen():
        drawn.clear()
        page.video_compositor.grab()
        return dict(drawn)
    assert editor.set_tool('select') and seen() == {'chain': puppet_canvas.QUIET}
    for tool, shown in (('fixed', {'fixed': 1., 'chain': puppet_canvas.QUIET}), ('chain', {'chain': 1.})):
        assert editor.set_tool(tool) and seen() == shown
    assert editor.set_tool('select')
    pin = next(part for part in editor.session.parts() if part.kind == 'fixed')
    mouse(page, MOVE, on(editor, 400, 180))
    assert seen()['fixed'] == 1. and editor.session.selected is None
    click(page, on(editor, 400, 180))
    mouse(page, MOVE, on(editor, 30, 30))
    assert editor.session.selected == pin.id and seen() == {'fixed': 1., 'chain': puppet_canvas.QUIET}
    plain = {key: value for key, value in document.items() if key not in ('bones', 'keyforms', 'animations')}
    plain['parts'] = [{key: value for key, value in part.items() if key != 'bone'} for part in plain['parts']]
    editor = bind(page, documents.validate({**plain, 'id': 'pup-plain'}), monkeypatch)
    assert editor.set_tool('select') and seen() == {'fixed': 1., 'chain': 1.}       # without bones as ever


def test_a_bone_is_stored_where_the_picture_at_rest_has_it(page, editor):  # noqa: F811
    session = editor.session
    session.edit('转', lambda document, record: (document, skeleton.bone_keyed(record, 'spine', 0, rotation=90)))
    assert editor.set_tool('bone')
    start = bone_at(editor, 'neck', 'tail')
    away = editor._space().point(*(np.array(skeleton.bone_handles(session.document(), session.record(), 0)['neck']['tail']) + [120, 0]))
    stroke(page, *between(start, away))
    ear = session.document()['bones'][-1]
    assert ear['parent'] == 'neck' and ear['head'] == [500, 200]
    assert ear['tail'] == pytest.approx([500, 80], abs=3)           # a quarter turn back


def test_weights_are_worked_out_and_brushed(page, editor):  # noqa: F811
    sections, session = page.puppet_card.rig_card, editor.session
    session.select_layer('arm')
    session.select('bone:fore')
    sections.auto.click()
    await_gui(lambda: page.undo_stack.count() == 1, seconds=10)
    mesh = next(mesh for mesh in session.document()['meshes'] if mesh['part'] == 'arm')
    assert {'upper', 'fore'} <= set(mesh['weights']['bones']) and sections.brush.isEnabled()
    sections.brush.click()
    assert editor.tool == 'weight' and editor.hint() == pieces.HINTS['weight']
    before = editor.bones.radius
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    scene, at = page.video_compositor, on(editor, 640, 505)
    for notch in (120, -120, -120, -120):
        QApplication.sendEvent(scene, QWheelEvent(at, QPointF(scene.mapToGlobal(at)), QPoint(), QPoint(0, notch), Qt.MouseButton.NoButton,
                                                  Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert editor.bones.radius < before

    def share(place=(640, 505)):
        mesh = next(mesh for mesh in session.document()['meshes'] if mesh['part'] == 'arm')
        held = weights.weights_of(mesh)
        near = ((np.array(mesh['vertices']).reshape(-1, 2) - place) ** 2).sum(axis=1).argmin()
        return held[near][mesh['weights']['bones'].index('fore')] / held[near].sum()
    low = share()
    stroke(page, *between(on(editor, 630, 505), on(editor, 650, 505)))
    high = share()
    assert high > low + .05 and page.undo_stack.undoText() == '刷「前臂」的权重' and page.undo_stack.count() == 2
    stroke(page, *between(on(editor, 630, 505), on(editor, 650, 505)), modifiers=ALT)
    assert share() < high
    click(page, bone_at(editor, 'upper', 'tail', .5), CONTROL)
    assert session.selected == 'bone:upper' and page.undo_stack.count() == 3
    for _step in range(3):
        page.undo_stack.undo()
    assert session.document() == character()


def test_a_bone_takes_hold_of_a_picture_that_is_one_piece(page, monkeypatch):  # noqa: F811
    bare_clip(page, png(np.full((1000, 1000), 255, np.uint8)))
    editor = made(page, monkeypatch)
    ready(editor)
    assert editor.set_tool('bone')
    stroke(page, *between(on(editor, 300, 500), on(editor, 600, 500)))
    await_gui(lambda: page.undo_stack.count() == 1, seconds=10)
    document = editor.session.document()
    assert document['meshes'][0]['weights']['bones'] == [document['bones'][0]['id']] and editor.said == []
    card = page.puppet_card
    await_gui(lambda: card.rig_card.ready and not card.rig_card.above.isHidden(), seconds=10)
    assert card.rig_open and card.stage.widget.isHidden()           # nothing of it can be adjusted by its place: it begins here
    assert editor.tool == 'bone'
    page.undo_stack.undo()
    settle()
    assert 'bones' not in editor.session.document() and card.rig_card.above.isHidden() and card.track.isHidden()


def test_a_chain_goes_on_the_layer_under_the_stroke(page, editor):  # noqa: F811
    assert editor.set_tool('chain')
    stroke(page, *between(on(editor, 450, 200), on(editor, 560, 400), 12))
    await_gui(lambda: editor.waiting is None, seconds=10)
    document = editor.session.document()
    mesh = next(mesh for mesh in document['meshes'] if mesh['id'] == document['pins'][0]['mesh'])
    assert document['chains'] and mesh['part'] == 'head' and page.puppet_card.chosen().kind == 'chain'
    click(page, on(editor, 100, 100))
    assert editor.said[-1:] == [puppet_canvas.NOTHING]


# ---------------------------------------------------------------- the timeline
def test_only_bones_and_parameters_with_keys_have_rows(page, editor):  # noqa: F811
    from twobyteasr.studio.timeline_puppet_rows import of as rows_of
    session, rows, track = editor.session, rows_of(page.timeline), page.project.video_tracks[1]
    rows.toggle(track.id, track.clips[0].id)

    def names():
        rows.look()
        return [part and rows.title(part) for part, _rect in rows.rows(track.id)]
    assert names() == []
    session.select('bone:neck')
    assert names() == ['头']
    session.edit('调', lambda document, record: (document, parameters.param_keyed(document, record, 'mouth_form', 80, .5)))
    session.select(None)
    assert names() == ['嘴形']
    session.select('param:mouth_form')
    rows._take(session.clip().id, 'param:mouth_form', 80)
    assert rows.delete() and keys(editor) == {}
    page.undo_stack.undo()
    session.select('param:mouth_form')
    rows.let_go()
    assert rows.delete() and keys(editor) == {} and len(session.document()['parameters']) == 3
    rows.toggle(track.id, track.clips[0].id)


# ---------------------------------------------------------------- words
def test_every_word_is_translated():
    tables = [json.loads((ROOT / 'twobyteasr' / 'locales' / f'{name}.json').read_text(encoding='utf-8')) for name in ('en', 'ja')]
    for name in ('puppet_rig_card', 'puppet_canvas_bones', 'puppet_canvas_tools'):
        tree = ast.parse((ROOT / 'twobyteasr' / 'studio' / f'{name}.py').read_text(encoding='utf-8'))
        texts = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
                 and node.body and isinstance(node.body[0], ast.Expr)}
        words = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                 and id(node) not in texts and any('\u4e00' <= letter <= '\u9fff' for letter in node.value)}
        assert [word for word in words if any(word not in table for table in tables)] == []


def test_the_pure_pieces():
    document = character()
    assert [(bone['id'], depth) for bone, depth in rig_card.in_order(document['bones'])] == [('spine', 0), ('neck', 1), ('upper', 1), ('fore', 2)]
    assert rig_card.bones_near(document, document['parts'][1]) == ['upper', 'fore']
    record = parameters.param_keyed(document, {'id': 'x', 'doc': ''}, 'mouth_form', 80, .5)
    assert 'keys' not in rig_card.without_key(record, 'param:mouth_form', 80)
