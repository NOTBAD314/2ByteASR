"""The page of daily use on a character's 「木偶」 card (``studio/puppet_stage_card.py``, ``studio/puppet_stage_widgets.py``):
her portrait, the sliders of a place, the faces, what she does now, and the way to 「骨架和图层」 and back. On a real Studio
page, offscreen, the engine and the small pictures faked."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtWidgets import QWidget

from twobyteasr.local_models import optional_components
from twobyteasr.puppet import document as documents
from twobyteasr.puppet import acts, rig, store
from twobyteasr.studio import puppet_pictures

from .puppet_fakes import quiet_hooks  # noqa: F401
from .test_puppet_canvas import DOWN, engine, made, page, png, studio_page  # noqa: F401
from .test_puppet_card import RELEASE, drag, pointer
from .test_puppet_project import data_root  # noqa: F401
from .test_puppet_rig_ui import bind
from .test_w2e_object_mask_and_tracking import await_gui
from .text_page import settle

ROOT = Path(__file__).resolve().parents[1]
BOXES = {'body': (400, 700, 200, 250, 'body'), 'face': (250, 200, 500, 500, 'face'), 'left': (330, 420, 120, 100, 'eye_l'),
         'right': (550, 420, 120, 100, 'eye_r'), 'mouth': (460, 590, 80, 40, 'mouth'), 'hair': (200, 120, 600, 560, 'hair_front')}


def bunny():
    """A head with two eyes, a mouth and two locks of hair, a hand, the agreed parameters, two expressions; 1000 x 1000."""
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
    document = documents.validate({
        'format': documents.FORMAT, 'version': documents.VERSION, 'id': 'pup-stage', 'name': '兔白',
        'canvas': {'width': 1000, 'height': 1000}, 'stage': {'x': -250, 'y': -250, 'width': 1500, 'height': 1500},
        'textures': textures, 'parts': parts, 'meshes': [], 'pins': [], 'chains': [], 'provenance': {'source': 'test'},
        'bones': [bone('spine', '脊柱', None, (500, 950), (500, 700), ['spine']), bone('head', '头', 'spine', (500, 700), (500, 200), ['head']),
                  bone('upper', '上臂', 'spine', (600, 750), (740, 750), ['arm_l']), bone('hand', '左手', 'upper', (740, 750), (880, 780), ['hand_l'])],
        'parameters': [param('head_x', '左右转头'), param('head_y', '上下点头'), param('head_tilt', '歪头'), param('eye_x', '眼珠'),
                       param('eye_open', '睁眼', 0., 1., {'kind': 'blink', 'period_s': 4., 'amount': 1., 'seed': 1}),
                       param('brow_y', '眉'), param('mouth_open', '张嘴', 0.), param('mouth_form', '嘴形'), param('tail_up', '翘尾巴')],
        'keyforms': [{'param': 'head_x', 'target': 'bone:head', 'at': [{'value': -1, 'x': -40}, {'value': 1, 'x': 40}]}],
        'expressions': [{'id': 'happy', 'name': '开心', 'params': {'eye_open': .4, 'mouth_form': .8}},
                        {'id': 'sad', 'name': '难过', 'params': {'head_y': .5}}], 'animations': []})
    for number, x in enumerate((300, 700), 1):
        document, _chain = rig.add_chain(document, [(x, 160), (x, 600)], name=f'发{number}', preset='breeze', layer='hair')
    return documents.validate(document)


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    """Every picture is there at once, and so is the pack; what was asked for."""
    asked, picture = [], QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(Qt.GlobalColor.red)
    monkeypatch.setattr(puppet_pictures.PuppetPictures, 'face', lambda self, expression, height, values=None, **_more: picture)
    monkeypatch.setattr(optional_components, 'status', lambda _component: 'ready')
    monkeypatch.setattr(puppet_pictures.PuppetPictures, 'now', lambda self, height: (asked.append(height) or picture, True))
    return asked


@pytest.fixture
def stage(page, monkeypatch):  # noqa: F811
    """The page of daily use of that character, 480 ms in (she does not blink there), as wide as the drawer is."""
    bind(page, bunny(), monkeypatch)
    card = page.puppet_card
    await_gui(lambda: card.ready and card.stage.ready, seconds=20)
    page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
    page.resize(1520, 1000)
    seek(page, 480)
    if card.stage.portrait.kind != 'head':                          # the test before chose another place of the same clip
        card.stage.choose('head')
    page.undo_stack.clear()
    yield card.stage
    card.auto_key.setChecked(True)


def seek(page, ms):  # noqa: F811
    page.timeline.playhead_ms = ms
    page._sync_video_compositor(ms)
    page.puppet_card.session.refresh()
    settle()


def steps(page):  # noqa: F811
    return page.undo_stack.count()


def shown(stage):
    """The lines of the place: their names."""
    return [line.row.name for line in stage.lines if not line.isHidden()]


def line(stage, name):
    return next(line for line in stage.lines if not line.isHidden() and line.row.name == name)


def point(stage, kind):
    """A place's label clicked in the portrait."""
    press(stage.portrait, next(spot for spot in stage.portrait.spots if spot.kind == kind).box.center())


def press(widget, at):
    for what, held in ((DOWN, Qt.MouseButton.LeftButton), (RELEASE, Qt.MouseButton.NoButton)):
        widget.event(QMouseEvent(what, at, widget.mapToGlobal(at), Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier))
    settle()


def act(stage):
    return stage.session.act()


# ---------------------------------------------------------------- the portrait and the sliders
def test_the_portrait_has_a_spot_for_each_place_and_a_click_gives_its_sliders(page, stage):  # noqa: F811
    portrait = stage.portrait
    assert [spot.kind for spot in portrait.spots] == ['hair', 'hands', 'head', 'eyes', 'mouth'] and portrait.kind == 'head'
    boxes = [spot.box for spot in portrait.spots]
    assert all(not a.intersects(b) for k, a in enumerate(boxes) for b in boxes[:k])
    assert all(portrait.rect().contains(box.toAlignedRect()) for box in boxes)
    assert stage.name.words == '头' and shown(stage) == ['转头', '点头', '歪头']
    point(stage, 'mouth')
    assert stage.session.place == 'mouth' and stage.name.words == '嘴' and shown(stage) == ['张嘴', '嘴形'] and portrait.kind == 'mouth'
    point(stage, 'eyes')
    assert shown(stage) == ['睁眼', '眉毛'] and not stage.switch_row.isHidden() and stage.switch.isChecked()
    stage.unfold.click()
    assert shown(stage) == ['睁眼', '眉毛', '眼珠左右']
    point(stage, 'hands')
    assert shown(stage) == ['左手'] and not stage.words.isHidden()
    stage.unfold.click()
    assert shown(stage) == ['左手', '左手 X', '左手 Y']
    line(stage, '左手 X').key.click()
    assert 'bone:hand.x' in stage.session.record()['keys']
    page.undo_stack.undo()
    press(portrait, portrait._point((390, 470)))            # her eye itself
    assert stage.name.words == '眼睛'
    stage.other.click()
    assert shown(stage) == ['翘尾巴'] and portrait.kind == 'other' and stage.other.lit


def test_stage_uses_formal_keys_by_default(page, stage):
    session = stage.session
    assert page.puppet_card.auto_key.isChecked() and session.auto_key
    slider = line(stage, '转头')
    drag(slider.bar, .8)
    assert not session.acts() and slider.key.state == 'on' and stage.strip.key.state == 'on'
    assert session.record()['keys']['param:head_x'][0][0] == session.source_ms()
    slider.key.click()
    assert 'keys' not in session.record()
    session.pose({'param:head_y': .37}, 'head')
    stage.tiles[1].click()
    assert session.record()['keys']['param:head_y'][0][1] == .37
    assert not session.acts() and session.record()['keys'] and lit(stage) == ['开心']
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert 'keys' not in session.record()


def test_a_slider_makes_an_act_then_changes_it(page, stage):  # noqa: F811
    page.puppet_card.auto_key.setChecked(False)
    bar = line(stage, '转头').bar
    drag(bar, .8, release=False)
    assert steps(page) == 0 and act(stage) is None
    await_gui(lambda: stage.session.own_value('param:head_x') > .5, seconds=3)
    pointer(bar, RELEASE, bar._x(bar.value()))
    settle()
    assert steps(page) == 1 and page.undo_stack.undoText() == '调「转头」'
    assert act(stage)['values'] == {'param:head_x': pytest.approx(.6, abs=.02)} and stage.strip.key.state == 'on'
    assert line(stage, '转头').value() == pytest.approx(60, abs=2) and stage.now.currentWidget() is stage.act
    drag(line(stage, '歪头').bar, .25)
    assert steps(page) == 2 and len(stage.session.acts()) == 1 and set(act(stage)['values']) == {'param:head_x', 'param:head_tilt'}
    assert not stage.session.record().get('keys')
    page.undo_stack.undo()
    page.undo_stack.undo()
    settle()
    assert act(stage) is None and line(stage, '转头').value() == 0 and stage.now.currentWidget() is stage.hint


def test_the_strip_takes_a_place_in_and_out_and_goes_to_where_it_moves(page, stage):  # noqa: F811
    page.puppet_card.auto_key.setChecked(False)
    at = []
    page.timeline.seek_requested.connect(lambda seconds: (at.append(round(seconds * 1000)), seek(page, round(seconds * 1000))))
    assert stage.strip.key.state == 'none' and not stage.strip.before.isEnabled()
    stage.strip.key.click()
    assert stage.strip.key.state == 'on' and set(act(stage)['values']) == {'param:head_x', 'param:head_y', 'param:head_tilt'}
    point(stage, 'mouth')
    assert stage.strip.key.state == 'none'
    stage.strip.key.click()
    assert steps(page) == 2 and len(act(stage)['values']) == 5
    seek(page, 0)
    assert stage.strip.key.state == 'anim' and not stage.strip.before.isEnabled() and stage.strip.after.isEnabled()
    stage.strip.after.click()
    assert at and at[0] >= 480 and act(stage) is not None and stage.strip.key.state == 'on'
    assert not stage.strip.before.isEnabled() and not stage.strip.after.isEnabled()         # it stands on the only one
    stage.strip.key.click()
    assert set(act(stage)['values']) == {'param:head_x', 'param:head_y', 'param:head_tilt'} and stage.strip.key.state == 'none'
    point(stage, 'head')
    assert stage.back.isEnabled()
    stage.back.click()
    assert stage.session.acts() == [] and not stage.back.isEnabled()


def test_old_keys_of_a_place_are_seen_and_can_be_cleared(page, stage):  # noqa: F811
    from twobyteasr.puppet import parameters
    stage.session.edit('摆', lambda document, record: (document, parameters.param_keyed(document, record, 'mouth_form', 200, .5)))
    settle()
    assert stage.strip.key.state == 'none'
    point(stage, 'mouth')
    assert stage.strip.key.state == 'anim' and stage.back.isEnabled() and stage.strip.before.isEnabled()
    assert line(stage, '嘴形').value() == 50
    stage.back.click()
    assert not stage.session.record().get('keys') and line(stage, '嘴形').value() == 0


def test_wind_diamond_keys_each_chain_and_keeps_their_own_values(page, stage):
    point(stage, 'hair')
    wind = line(stage, '风')
    ids = [part.id for part in stage.session.parts() if part.kind == 'chain']
    original = stage.session.record()
    assert wind.key.isVisible() and wind.key.state == 'none'
    wind.key.click()
    settle()
    assert wind.key.state == 'on'
    for name in ids:
        assert stage.session.record()['keys'][name+'.wind'][0][1] == rig.feel(stage.session.document(), name)['wind']
    wind.key.click()
    settle()
    assert stage.session.record() == original


def test_hair_is_tuned_whole_or_one_lock_alone(page, stage):  # noqa: F811
    chains = [part.id for part in stage.session.parts() if part.kind == 'chain']
    assert len(chains) == 2
    point(stage, 'hair')
    assert shown(stage) == ['柔软', '回弹', '风'] and stage.strip.isHidden() and stage.together.isHidden() and not stage.blow.isHidden()
    before = [rig.feel(stage.session.document(), chain)['soft'] for chain in chains]
    drag(line(stage, '柔软').bar, .9)
    after = [rig.feel(stage.session.document(), chain)['soft'] for chain in chains]
    assert steps(page) == 1 and before != after and after[0] == after[1] == pytest.approx(.9, abs=.02)
    stage.session.select(chains[0])
    settle()
    assert stage.name.words == '发1' and not stage.together.isHidden() and stage.portrait.kind == 'hair'
    drag(line(stage, '柔软').bar, .2)
    after = [rig.feel(stage.session.document(), chain)['soft'] for chain in chains]
    assert after == [pytest.approx(.2, abs=.02), pytest.approx(.9, abs=.02)]
    stage.together.click()
    settle()
    assert stage.name.words == '头发' and stage.session.selected is None and stage.together.isHidden()
    assert line(stage, '柔软').value() == pytest.approx(55, abs=2)
    menu = stage.blow_menu()
    menu.actions()[1].trigger()
    assert all(rig.feel(stage.session.document(), chain)['wind_left'] for chain in chains) and stage.blow.words == '往左'
    menu.close()
    count = steps(page)
    stage.back.click()
    assert steps(page) == count + 1 and [rig.feel(stage.session.document(), chain)['soft'] for chain in chains] == before


def test_she_blinks_by_herself_or_not(page, stage):  # noqa: F811
    point(stage, 'eyes')
    stage.switch.click()
    param = next(param for param in stage.session.document()['parameters'] if param['id'] == 'eye_open')
    assert param['auto'] is None and steps(page) == 1 and not stage.switch.isChecked()
    stage.switch.click()
    param = next(param for param in stage.session.document()['parameters'] if param['id'] == 'eye_open')
    assert param['auto']['kind'] == 'blink' and stage.switch.isChecked()


# ---------------------------------------------------------------- the faces, and what she does now
def faces(stage):
    return [tile.words for tile in stage.tiles if not tile.isHidden()]


def lit(stage):
    return [tile.words for tile in stage.tiles if not tile.isHidden() and tile.lit]


def test_a_click_on_a_face_is_an_act_and_its_line_says_how_long(page, stage):  # noqa: F811
    page.puppet_card.auto_key.setChecked(False)
    assert faces(stage) == ['平常', '开心', '难过'] and lit(stage) == ['平常'] and stage.now.currentWidget() is stage.hint
    stage.tiles[1].click()
    assert steps(page) == 1 and act(stage)['expression'] == 'happy' and lit(stage) == ['开心']
    row = stage.act
    left = stage.session.until() - act(stage)['start_ms']           # the clip ends before the act would
    assert row.words == '开心' and row.seconds.value() == pytest.approx(left / 1000, abs=.051) and row.percent.value() == 100
    assert left < acts.FACE_MS and row.after.words == '停着'
    row.seconds.setValue(.3)
    assert act(stage)['end_ms'] - act(stage)['start_ms'] == 300 and steps(page) == 2 and row.after.words == '回到平常'
    row.percent.setValue(60)
    assert act(stage)['strength'] == pytest.approx(.6) and steps(page) == 3
    stage.hold(True)
    assert act(stage)['end_ms'] == stage.session.until() and row.after.words == '停着'
    stage.hold(False)
    assert act(stage)['end_ms'] < stage.session.until() and row.after.words == '回到平常'
    stage.tiles[2].click()
    assert act(stage)['expression'] == 'sad' and len(stage.session.acts()) == 1
    row.bin.click()
    assert stage.session.acts() == [] and lit(stage) == ['平常'] and stage.now.currentWidget() is stage.hint
    assert not stage.session.record().get('keys')


def test_the_present_look_is_kept_as_a_face_renamed_and_deleted(page, stage):  # noqa: F811
    page.puppet_card.auto_key.setChecked(False)
    said = []
    stage.session.page._show_studio_hint = lambda words: said.append(str(words))
    stage.plus.click()
    assert steps(page) == 0 and said
    drag(line(stage, '转头').bar, .8)
    stage.plus.click()
    settle()
    assert faces(stage) == ['平常', '开心', '难过', '表情 1'] and steps(page) == 2
    edit = stage._naming
    assert edit is not None
    edit.setText('探头')
    edit.keep()
    assert faces(stage)[-1] == '探头' and stage._naming is None
    made_ = stage.session.document()['expressions'][-1]
    assert made_['params'] == {'head_x': pytest.approx(.6, abs=.02)}
    stage.act.bin.click()
    stage.tiles[3].click()
    assert act(stage)['expression'] == made_['id'] and lit(stage) == ['探头']
    look = acts.values_of(stage.session.document(), act(stage))
    stage.remove_face(made_['id'])
    assert faces(stage) == ['平常', '开心', '难过']
    assert act(stage).get('expression') is None and acts.values_of(stage.session.document(), act(stage)) == look


def test_more_faces_make_more_rows(page, stage):  # noqa: F811
    from twobyteasr.puppet import parameters

    def change(document, record):
        for number in range(5):
            document, _made = parameters.expression_added(document, f'脸{number}', {'head_x': .1 * number + .1})
        return document, record
    stage.session.edit('加', change)
    settle()
    assert len(faces(stage)) == 8 and stage.grid.getItemPosition(stage.grid.indexOf(stage.plus))[:2] == (1, 5)


# ---------------------------------------------------------------- the pages, and what it costs
def test_the_rig_page_turns_up_and_away(page, stage):  # noqa: F811
    card, sections = page.puppet_card, page.puppet_card.rig_card
    assert card.tabs.button(0).isChecked() and not sections.ready and sections.above.isHidden() and not stage.widget.isHidden()
    assert card.her_name.words == '兔白' and card.card.title.text().startswith('木偶')
    above = card.holder.mapTo(page, card.holder.rect().topLeft()).y()
    assert above < page.video_motion_list.mapTo(page, page.video_motion_list.rect().topLeft()).y()      # over 「变换」
    card.tabs.button(1).click()
    await_gui(lambda: sections.ready and not sections.above.isHidden(), seconds=20)
    assert card.tabs.button(1).isChecked() and stage.widget.isHidden() and card.card.title.text() == '骨架和图层'
    from PySide6.QtWidgets import QLabel
    assert card.card.trailing.parentWidget() is card.card.body
    assert QLabel.text(card.card.summary) == card.card.summary.text() and card.card.summary.text()
    assert not sections.below.isHidden() and sections.bones.rows and sections.heads['图层'].isVisibleTo(card.card)
    card.session.select('chain:' + stage.session.document()['chains'][0]['id'])
    settle()
    assert not card.details.isHidden() and any(not row.isHidden() for row in card.rows)
    card.tabs.button(0).click()
    settle()
    assert not stage.widget.isHidden() and sections.above.isHidden() and card.details.isHidden() and all(row.isHidden() for row in card.rows)
    assert stage.name.words == '发1'                                  # what was chosen there is what is tuned here
    page.video_compositor.puppet_editor.rename_asked.emit('chain:' + stage.session.document()['chains'][0]['id'])
    assert card.rig_open and any(row.naming is not None for row in card.rows)


def test_a_moving_playhead_makes_no_widgets_and_asks_for_no_picture_while_it_plays(page, stage, small_pictures):  # noqa: F811
    stage.tiles[1].click()
    seek(page, 0)
    before, asked = len(page.puppet_card.holder.findChildren(QWidget)), len(small_pictures)
    assert asked
    page.video_compositor._paused = False
    for ms in range(0, 3000, 100):
        page.timeline.playhead_ms = ms
        page.puppet_card.session.refresh()
    assert len(page.puppet_card.holder.findChildren(QWidget)) == before and len(small_pictures) == asked
    page.video_compositor._paused = True
    page.video.playback_state_changed.emit(True)
    assert len(small_pictures) > asked


def test_it_fits_the_drawer_without_scrolling(page, stage):  # noqa: F811
    card = page.puppet_card.card
    for kind in ('head', 'eyes', 'mouth', 'hair', 'hands'):
        point(stage, kind)
        stage.tiles[1].click()
        settle()
        assert card.minimumSizeHint().width() <= 446 and card.sizeHint().height() <= 480, (kind, card.sizeHint())


def test_choosing_her_brings_the_card_into_sight_and_leaving_puts_the_page_back(page, stage):  # noqa: F811
    card = page.puppet_card
    area = card._area(card.card)
    bar, clip_id = area.verticalScrollBar(), card.session.clip().id

    def choose(track):
        page._video_clip_selected(track.id, track.clips[0].id)
        page.puppet_card.refresh()
        settle()

    hers = next(track for track in page.project.video_tracks if any(clip.id == clip_id for clip in track.clips))
    other = next(track for track in page.project.video_tracks if track is not hers and track.clips)
    page.resize(1520, 620)                                          # the card does not fit under what is above it
    choose(other)
    bar.setValue(0)
    choose(hers)
    top = card.card.mapTo(area.viewport(), card.card.rect().topLeft()).y()
    assert bar.value() > 0 and 0 <= top <= 12
    choose(other)
    assert bar.value() == 0
    bar.setValue(40)                                                # the user is looking at something else
    choose(hers)
    assert bar.value() == 40


def test_every_word_is_translated():
    found = set()
    for name in ('puppet_stage_card', 'puppet_stage_widgets'):
        tree = ast.parse((ROOT / 'twobyteasr' / 'studio' / f'{name}.py').read_text(encoding='utf-8'))
        skip = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
        found |= {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and id(node) not in skip
                  and isinstance(node.value, str) and any('一' <= sign <= '鿿' for sign in node.value)}
    for language in ('en', 'ja'):
        words = json.loads((ROOT / 'twobyteasr' / 'locales' / f'{language}.json').read_text(encoding='utf-8'))
        assert found <= set(words), (language, sorted(found - set(words)))
