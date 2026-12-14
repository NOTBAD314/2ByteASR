"""The handles on a character and the strip of her faces (``studio/puppet_canvas_face.py``), on a real Studio page,
offscreen, the engine and the small pictures faked."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import transform_gizmo
from twobyteasr.puppet import document as documents
from twobyteasr.puppet import acts, store
from twobyteasr.studio import puppet_canvas_face as faces
from twobyteasr.studio import puppet_pictures, puppet_speech

from .puppet_fakes import quiet_hooks  # noqa: F401
from .studio_layers import select
from .test_puppet_canvas import DOWN, MOVE, UP, bound_clip, engine, made, page, pixels, png, studio_page  # noqa: F401
from .test_puppet_project import data_root  # noqa: F401
from .test_puppet_rig_ui import bind
from .test_w2e_object_mask_and_tracking import await_gui
from .text_page import click, double, key, mouse, settle

ROOT = Path(__file__).resolve().parents[1]
BOXES = {'body': (400, 700, 200, 250, 'body'), 'face': (250, 200, 500, 500, 'face'), 'left': (330, 420, 120, 100, 'eye_l'),
         'right': (550, 420, 120, 100, 'eye_r'), 'mouth': (460, 590, 80, 40, 'mouth')}


def bunny():
    """A head with two eyes and a mouth, a hand, the agreed parameters and two expressions; canvas 1000 x 1000."""
    textures, parts = [], []
    for order, (name, (x, y, wide, high, tag)) in enumerate(BOXES.items()):
        sha = store.put_texture(png(np.full((high, wide), 255 - order, np.uint8)))
        textures.append({'id': f't_{name}', 'file': f'textures/{sha}.png', 'sha256': sha, 'width': wide, 'height': high})
        parts.append({'id': name, 'name': name, 'texture': f't_{name}', 'rect': [x, y, wide, high], 'origin': [x + wide / 2, y + high / 2],
                      'order': order, 'visible': True, 'tags': [tag], 'bone': 'spine' if name == 'body' else 'head'})

    def param(name, words, low=-1., default=0., auto=None):
        return {'id': name, 'name': words, 'min': low, 'max': 1., 'default': default, 'group': '脸', 'auto': auto}

    def bone(name, words, parent, head, tail, tags):
        return {'id': name, 'name': words, 'parent': parent, 'head': list(head), 'tail': list(tail), 'tags': tags}
    return documents.validate({
        'format': documents.FORMAT, 'version': documents.VERSION, 'id': 'pup-face', 'name': '兔白',
        'canvas': {'width': 1000, 'height': 1000}, 'stage': {'x': -250, 'y': -250, 'width': 1500, 'height': 1500},
        'textures': textures, 'parts': parts, 'meshes': [], 'pins': [], 'chains': [], 'provenance': {'source': 'test'},
        'bones': [bone('spine', '脊柱', None, (500, 950), (500, 700), ['spine']), bone('head', '头', 'spine', (500, 700), (500, 200), ['head']),
                  bone('upper', '上臂', 'spine', (600, 750), (740, 750), ['arm_l']), bone('hand', '左手', 'upper', (740, 750), (880, 780), ['hand_l'])],
        'parameters': [param('head_x', '左右转头'), param('head_y', '上下点头'), param('head_tilt', '歪头'),
                       param('eye_open', '睁眼', 0., 1., {'kind': 'blink', 'period_s': 4., 'amount': 1., 'seed': 1}),
                       param('mouth_open', '张嘴', 0.), param('mouth_form', '嘴形')],
        'keyforms': [{'param': 'head_x', 'target': 'bone:head', 'at': [{'value': -1, 'x': -40}, {'value': 1, 'x': 40}]},
                     {'param': 'head_tilt', 'target': 'bone:head', 'at': [{'value': -1, 'rotation': -20}, {'value': 1, 'rotation': 20}]},
                     {'param': 'eye_open', 'target': 'part:left', 'at': [{'value': 0, 'scale_y': .1}, {'value': 1, 'scale_y': 1.}]}],
        'expressions': [{'id': 'happy', 'name': '开心', 'params': {'eye_open': .4, 'mouth_form': .8}},
                        {'id': 'sad', 'name': '难过', 'params': {'head_y': .5}}], 'animations': []})


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    picture = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(Qt.GlobalColor.red)
    monkeypatch.setattr(puppet_pictures.PuppetPictures, 'face', lambda self, *_asked, **_more: picture)


@pytest.fixture
def handles(page, monkeypatch):  # noqa: F811
    """The handles of that character's clip, half a second in (she does not blink there)."""
    editor = bind(page, bunny(), monkeypatch)
    seek(page, 480)
    await_gui(lambda: editor.face.strip is not None and editor.face.strip.isVisible(), seconds=20)
    page.undo_stack.clear()
    return editor.face


def seek(page, ms):  # noqa: F811
    page.timeline.playhead_ms = ms
    page._sync_video_compositor(ms)
    page.video_compositor.puppet_editor.session.refresh()
    settle()


def mark(handles, name):
    return next(found for found in handles.marks(handles._space()) if found.name == name)


def spot(handles, name):
    found = mark(handles, name)
    return found.ring[0] if found.ring is not None else found.spots[0]


def place(handles, name):
    """Where its middle is, canvas pixels."""
    at = spot(handles, name)
    return QPointF(*handles._space().layer(at.x(), at.y()))


def pull(page, handles, name, x, y, lift=True):  # noqa: F811
    """The handle dragged this many canvas pixels (the test's picture is wider than the stage); where the pointer is."""
    at, space = spot(handles, name), handles._space()
    way = space.point(x, y) - space.point(0, 0)
    mouse(page, DOWN, at)
    for share in (.25, .5, .75, 1.):
        mouse(page, MOVE, at + way * share)
        settle(2)
    await_gui(lambda: not handles.pace.isActive(), seconds=3)
    if lift:
        mouse(page, UP, at + way)
        settle()
    return at + way


def value(handles, name):
    return handles.session.own_value(f'param:{name}')


# ---------------------------------------------------------------- what is there
def test_they_are_there_for_a_character_and_the_tools_come_when_they_are_wanted(page, handles):
    editor, tools, scene = handles.editor, handles.editor.tools, page.video_compositor
    assert [found.name for found in handles.marks(handles._space())] == ['face', 'tilt', 'eyes', 'mouth', 'hand:hand']
    assert scene._face_editing() is handles and scene._crop_editing() is None
    assert tools.column.isHidden() and handles.hint.isVisible() and handles.strip.SLOT not in (tools.column.SLOT, tools.hint.SLOT)
    assert [cell for cell, _box in handles.strip.cells()] == [('face', None), ('face', 'happy'), ('face', 'sad'), ('say', None)]
    editor.set_tool('select')
    assert tools.column.isVisible() and handles.strip.isHidden() and handles.hint.isHidden() and scene._face_editing() is None
    tools.choose('layer')
    assert tools.column.isHidden() and handles.strip.isVisible()
    editor.show_tools(True)                                 # 「改骨架」
    assert tools.column.isVisible() and handles.strip.isHidden() and scene._face_editing() is None and editor.tool == 'layer'
    editor.show_tools(False)
    assert tools.column.isHidden() and handles.strip.isVisible() and scene._face_editing() is handles
    page.video.playback_state_changed.emit(False)
    scene._paused = False
    assert handles.strip.isHidden() and handles.hint.isHidden() and scene._face_editing() is None
    scene._paused = True
    page.video.playback_state_changed.emit(True)
    assert handles.strip.isVisible()
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    await_gui(lambda: handles.strip.isHidden(), seconds=3)
    assert scene._face_editing() is None


def test_a_puppet_of_one_picture_and_a_clip_without_one_are_as_before(page, monkeypatch):
    scene = page.video_compositor

    def marks():
        scene._handle_raster_key = None
        scene._render_composition()
        return pixels(scene._rendered_frames[1])
    if scene.face_editor is not None:                       # an earlier test's page made it
        with_it, handles = marks(), scene.face_editor
        scene.face_editor = None
        without = marks()
        scene.face_editor = handles
        assert np.array_equal(with_it, without)
    bound_clip(page)
    editor = made(page, monkeypatch)
    await_gui(lambda: editor.tools.column.isVisible(), seconds=3)
    assert scene._face_editing() is None and editor.face.strip is None or editor.face.strip.isHidden()


def test_they_stand_over_the_box_and_go_with_her_head(page, handles):
    scene = page.video_compositor
    scene._render_composition()
    shown = scene._rendered_frames[1]
    eye, middle = spot(handles, 'eyes'), spot(handles, 'face')
    assert shown.pixelColor(eye.toPoint()).rgb() == faces.WHITE.rgb()
    at_rest = {name: place(handles, name) for name in ('face', 'tilt', 'eyes', 'mouth')}
    handles.session.pose({'param:head_x': 1., 'param:head_tilt': 1.}, '摆')
    settle()
    turn = math.radians(20)
    for name in ('face', 'eyes', 'mouth'):                  # 40 px along the spine and 20 degrees round the neck
        x, y = at_rest[name].x() - 500, at_rest[name].y() - 700
        now = place(handles, name) - QPointF(500, 660)
        if name != 'face':                                  # the ring's knob is in it, its middle goes along
            assert math.hypot(now.x() - x * math.cos(turn) + y * math.sin(turn), now.y() - x * math.sin(turn) - y * math.cos(turn)) < .6, name
    assert place(handles, 'tilt').x() > at_rest['tilt'].x() + 40 and middle != spot(handles, 'face') and eye != spot(handles, 'eyes')


# ---------------------------------------------------------------- dragging
@pytest.mark.parametrize('name, way, moved', [
    ('face', (100, 0), {'head_x': 1}), ('face', (0, -90), {'head_y': -1}), ('tilt', (100, 5), {'head_tilt': 1}),
    ('eyes', (0, 30), {'eye_open': -1}), ('mouth', (0, 40), {'mouth_open': 1}), ('mouth', (-40, 0), {'mouth_form': -1})])
def test_a_drag_is_one_key_and_one_undo_step(page, handles, name, way, moved):
    session, before = handles.session, {item: value(handles, item) for item in (*faces.HEAD, *faces.FEATURES)}
    record = session.record()
    end = pull(page, handles, name, *way, lift=False)
    assert session.record() is record and session.shown() is not record, 'shown, not written'
    mouse(page, UP, end)
    settle()
    for item, was in before.items():
        assert (value(handles, item) - was) * moved.get(item, 0) > .2 if item in moved else value(handles, item) == pytest.approx(was), item
    assert page.undo_stack.count() == 1 and page.undo_stack.text(0) == f'摆「{faces.NAMES[name][2]}」'
    assert not session.acts() and set(session.record()['keys']) == {f'param:{item}' for item in moved}
    assert all(len(rows) == 1 and rows[0][0] == session.source_ms() for rows in session.record()['keys'].values())
    assert session.place == faces.NAMES[name][0]
    page.undo_stack.undo()
    settle()
    assert session.record() == record and value(handles, next(iter(moved))) == before[next(iter(moved))]


def test_the_full_turn_is_half_a_face_away_and_the_middle_holds(page, handles):
    half = 250
    pull(page, handles, 'face', .5 * half, 0)
    assert value(handles, 'head_x') == pytest.approx((.5 - faces.SLACK) / (1 - faces.SLACK), abs=.01) and value(handles, 'head_y') == 0
    pull(page, handles, 'face', 2 * half, 0)
    assert value(handles, 'head_x') == 1.
    pull(page, handles, 'face', -half, 0)
    assert value(handles, 'head_x') == 0.


def test_a_hand_is_brought_where_the_pointer_is(page, handles):
    session, start = handles.session, place(handles, 'hand:hand')
    pull(page, handles, 'hand:hand', -20, 30)
    there = place(handles, 'hand:hand') - start
    assert math.hypot(there.x() + 20, there.y() - 30) < 1.
    assert page.undo_stack.count() == 1 and page.undo_stack.text(0) == '摆「左手」' and not session.acts()
    assert set(session.record()['keys']) == {'bone:upper.rotation', 'bone:hand.rotation'}
    pull(page, handles, 'hand:hand', 15, -60)               # again, inside the act
    again = place(handles, 'hand:hand') - start
    assert math.hypot(again.x() + 5, again.y() + 30) < 1. and not session.acts()
    double(page, spot(handles, 'hand:hand'))
    settle()
    back = place(handles, 'hand:hand') - start
    assert math.hypot(back.x(), back.y()) < .1 and not session.acts()


def test_a_press_chooses_the_place_and_a_double_click_puts_it_back(page, handles):
    session = handles.session
    click(page, spot(handles, 'mouth'))
    assert session.place == 'mouth' and page.undo_stack.count() == 0 and not session.acts()
    pull(page, handles, 'mouth', 0, 40)
    pull(page, handles, 'face', 100, 0)
    assert value(handles, 'mouth_open') > .2 and value(handles, 'head_x') > .2
    steps = page.undo_stack.count()
    double(page, spot(handles, 'mouth'))
    settle()
    assert value(handles, 'mouth_open') == 0 and value(handles, 'head_x') > .2 and page.undo_stack.count() == steps + 1


@pytest.mark.parametrize('code, modifiers', [(Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
                                             (Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)])
def test_escape_puts_it_back(page, handles, code, modifiers):
    session, record = handles.session, handles.session.record()
    pull(page, handles, 'face', 100, 0, lift=False)
    assert handles.busy and value(handles, 'head_x') > .2
    assert key(page, code, modifiers)
    mouse(page, UP, spot(handles, 'face'))
    settle()
    assert not handles.busy and session.record() is record and value(handles, 'head_x') == 0 and page.undo_stack.count() == 0


def test_playing_or_losing_the_window_keeps_what_is_there(page, handles):
    pull(page, handles, 'face', 100, 0, lift=False)
    page.video.playback_state_changed.emit(False)
    assert not handles.busy and page.undo_stack.count() == 1 and value(handles, 'head_x') > .2
    page.video.playback_state_changed.emit(True)
    settle()
    pull(page, handles, 'mouth', 0, 40, lift=False)
    QApplication.sendEvent(page.video_compositor, QEvent(QEvent.Type.WindowDeactivate))
    await_gui(lambda: not handles.busy, seconds=3)
    assert page.undo_stack.count() == 2 and value(handles, 'mouth_open') > .2


def test_another_clip_drops_a_drag(page, handles):
    record, track = handles.session.record(), page.project.video_tracks[0]
    pull(page, handles, 'face', 100, 0, lift=False)
    select(page, track, track.clips[0])
    handles.session.refresh()
    assert not handles.busy and page.undo_stack.count() == 0
    select(page, page.project.video_tracks[1], page.project.video_tracks[1].clips[0])
    handles.session.refresh()
    assert handles.session.record() == record and not handles.session.acts()


def test_the_box_still_moves_and_scales_her(page, handles):
    scene, done = page.video_compositor, []
    listen = scene.transform_committed.connect(lambda track, clip, values: done.append(values))
    _layer, frame = scene._selected_frame()
    corner, inside = frame[1].map(transform_gizmo.corners(frame[0])[2]), handles._space().point(80, 800)
    assert handles.hit(corner) is None and handles.hit(inside) is None
    record = handles.session.record()
    for start in (corner, inside):
        mouse(page, DOWN, start)
        mouse(page, MOVE, start + QPointF(9, 5))
        mouse(page, MOVE, start + QPointF(18, 10))
        mouse(page, UP, start + QPointF(18, 10))
        settle()
    scene.transform_committed.disconnect(listen)
    assert len(done) == 2 and done[0]['scale_x'] > 1. and done[1]['position_x'] > done[0]['position_x'] and handles.session.record() == record


# ---------------------------------------------------------------- the strip
def test_the_strip_makes_faces_and_starts_the_talking(page, handles, monkeypatch):
    strip, session, talked = handles.strip, handles.session, []
    monkeypatch.setattr(session, 'auto_key', False)

    def press(what):
        at = dict(strip.cells())[what].center()
        for kind in (DOWN, UP):
            from PySide6.QtGui import QMouseEvent
            held = Qt.MouseButton.NoButton if kind == UP else Qt.MouseButton.LeftButton
            QApplication.sendEvent(strip, QMouseEvent(kind, at, strip.mapToGlobal(at), Qt.MouseButton.LeftButton, held,
                                                      Qt.KeyboardModifier.NoModifier))
        settle()
    assert handles.lit() == (None,)
    press(('face', 'happy'))
    assert session.act()['expression'] == 'happy' and handles.lit() == ('happy',) and page.undo_stack.count() == 1
    look = strip.look()
    press(('face', 'sad'))
    assert handles.lit() == ('sad',) and len(session.acts()) == 1 and strip.look() != look
    press(('face', None))
    assert handles.lit() == (None,) and value(handles, 'head_y') == 0
    monkeypatch.setattr(puppet_speech, 'toggle', lambda page: talked.append(page) or True)
    press(('say', None))
    assert talked == [page]


@pytest.mark.parametrize('room', [600, 330, 260, 190, 120])
def test_the_strip_fits_the_picture(handles, room):
    strip, document = handles.strip, handles.session.document()
    document = dict(document, expressions=[{'id': f'e{k}', 'name': f'表情 {k}', 'params': {}} for k in range(6)])
    _width, height = strip.fit(document, room)
    assert strip.plan.faces[:2] == [None, 'e0'] and len(strip.plan.faces) <= 5
    assert height - faces.SHADOW[1] - faces.SHADOW[3] <= max(room, 130)
    strip.fit(handles.session.document(), 600)


def test_every_word_is_translated():
    words = [*(entry[index] for entry in faces.NAMES.values() for index in (1, 2)), faces.POSED, faces.BACK, faces.HINT,
             faces.PLAIN, faces.TALK, *faces.TIPS.values()]
    for language in ('en', 'ja'):
        table = json.loads((ROOT / 'twobyteasr' / 'locales' / f'{language}.json').read_text(encoding='utf-8'))
        assert [text for text in words if not table.get(text)] == []
    assert acts.FACE_MS > 0
