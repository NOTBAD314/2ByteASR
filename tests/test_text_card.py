"""2026-12-11 (motion workbench M2): the 「文字」 card.

Every control on a real Studio page: it writes the field it stands for, as one undo step, and nothing on a
locked track; showing the layer writes nothing. Then what decides what they change (the chosen characters),
keyframes, the looks and one-click animations, paths, fonts, the words box and its undo, and 转成形状图层.
"""
import logging
import threading

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest

from tests.text_page import doc, settle, shot, text_page
from twobyteasr.playback import content_kinds, content_layer, text_fonts
from twobyteasr.studio import text_card as tc
from twobyteasr.studio import text_paths
from twobyteasr.timeline import content_shapes as cs
from twobyteasr.timeline import content_text as ct
from twobyteasr.timeline import text_presets as tp


@pytest.fixture
def studio(tmp_path, monkeypatch):
    with text_page(tmp_path, monkeypatch) as made:
        yield made


def _all_on(page, card):
    """A layer with every part there is: strokes, a path, an animator with a wiggle."""
    layer = card.stored_layer()
    layer = tp.apply_look(layer, 'variety')
    layer = ct.deep(layer)
    for part in ('shadow', 'glow', 'plate'):
        layer['doc']['paint'][part]['on'] = True
    layer['doc']['path'] = dict(source=text_paths.new_source('arc', (100, 100, 200, 40), 30, (480, 270)))
    layer['doc']['animators'] = [dict(name='一', wiggle={}, props=dict(opacity=.5))]
    card._write(*card.target(), ct.clean(layer), 'x')
    page.undo_stack.clear()
    settle()


def _type(spin, value):
    """A number typed into its box: the previews, then the write when it is left."""
    spin.setValue(value)
    spin.editingFinished.emit()


def _steps(page):
    return page.undo_stack.index()


# ---------------------------------------------------------------- numbers
def test_every_number_writes_its_field_in_one_step(studio):
    page, card, _kernel = studio
    _all_on(page, card)
    for name in sorted(tc.NUMBERS, key=lambda name: name == 'frame.w'):
        page.undo_stack.clear()
        _number(page, card, name)


def _number(page, card, name):
    if name == 'frame.w':
        card.set_path('line')
        page.undo_stack.clear()
    if name.endswith('.angle'):
        card.set_gradient(name.split('.')[0], True)
        page.undo_stack.clear()
    section = name.split('.')[0]
    if name not in card.spins:
        card.open_popover(section, card.card)
        settle()
    spin = card.spins[name]
    close = 10 ** -spin.decimals() * .51
    assert spin.isEnabled() and abs(spin.value() - card.value(name)) <= close, name
    low, high = spin.minimum(), spin.maximum()
    wanted = next(value for value in (37., 7., 60., 2., .8) if low <= value <= high and abs(value - spin.value()) > .05)
    stored = doc(card)
    spin.setValue(wanted)                                       # dragging: seen, not written
    assert _steps(page) == 0 and doc(card) is stored
    assert page._video_effects_preview_overrides[card._clip_id][ct.KEY] is card.layer()
    assert abs(card.value(name) - wanted) < .05
    spin.editingFinished.emit()
    assert _steps(page) == 1, name
    assert abs(card.value(name) - wanted) < .05 and card._clip_id not in page._video_effects_preview_overrides
    spin.editingFinished.emit()                                 # left again without a change
    assert _steps(page) == 1
    page.undo_stack.undo()
    settle()
    assert doc(card) == stored and abs(spin.value() - card.value(name)) <= close, name
    for popover in card.popovers.values():
        popover.hide()
    if name.endswith('.angle'):
        card.set_gradient(section, False)


def test_nothing_is_written_by_showing_or_on_a_locked_track(studio):
    page, card, _kernel = studio
    _all_on(page, card)
    for index in range(3):
        card.tabs[index].click()
        card.more_bar.setChecked(True)
        card.keys_bar.setChecked(True)
        card.refresh()
        settle()
    assert _steps(page) == 0
    stored = doc(card)
    track, _clip = card.target()
    track.locked = True
    for tab in card.tabs:                           # a page is brought up to date when it is shown
        tab.click()
    settle()
    for spin in (spin for spins in card.fields.values() for spin in spins):
        assert not spin.isEnabled()
        _type(spin, spin.value() + 1)
    for button in (card.import_button, card.add_stroke_button, card.add_animator_button, card.animator_on, card.remove_animator_button,
                   card.random, card.squeeze, card.convert_button, *card.look_tiles.values(), *card.anim_tiles.values(), *card.path_tiles.values(),
                   *card.eyes.values(), *card.add_buttons.values(), *(key for keys in card.diamonds.values() for key in keys)):
        assert not button.isEnabled()
        button.click()
    for slider in card.sliders.values():
        assert not slider.isEnabled()
        slider.setValue(slider.value() + 3)
    assert card.words.isReadOnly()
    card.set_part('fill', dict(color='#ff0000'))
    card.type_text('不行')
    assert not card.convert_to_shapes() and not card.editor.start()
    assert _steps(page) == 0 and doc(card) == stored
    track.locked = False


# ---------------------------------------------------------------- switches, choices, tiles
def _pick(card, name, value):
    made = getattr(card, name)
    made.chosen.emit(value)


SIMPLE = [
    ('align', lambda card: _pick(card, 'align', 'end'), lambda d: d['para']['align'] == 'end'),
    ('valign', lambda card: _pick(card, 'valign', 'bottom'), lambda d: d['frame']['valign'] == 'bottom'),
    ('kinsoku', lambda card: _pick(card, 'kinsoku', 'loose'), lambda d: d['para']['kinsoku'] == 'loose'),
    ('squeeze', lambda card: card.squeeze.click(), lambda d: d['para']['squeeze'] is False),
    ('reverse', lambda card: card.path_switches['reverse'].click(), lambda d: d['path']['reverse'] is True),
    ('perpendicular', lambda card: card.path_switches['perpendicular'].click(), lambda d: d['path']['perpendicular'] is False),
    ('force', lambda card: card.path_switches['force'].click(), lambda d: d['path']['force'] is True),
    ('circle', lambda card: card.path_tiles['circle'].click(), lambda d: d['path']['source']['type'] == 'ellipse'),
    ('wave', lambda card: card.path_tiles['wave'].click(), lambda d: len(d['path']['source']['pts']) == 3),
    ('line', lambda card: card.path_tiles['line'].click(), lambda d: d['path'] is None),
    ('fill eye', lambda card: card.eyes['fill'].click(), lambda d: d['paint']['fill']['on'] is False),
    ('shadow eye', lambda card: card.eyes['shadow'].click(), lambda d: d['paint']['shadow']['on'] is False),
    ('glow eye', lambda card: card.eyes['glow'].click(), lambda d: d['paint']['glow']['on'] is False),
    ('plate eye', lambda card: card.eyes['plate'].click(), lambda d: d['paint']['plate']['on'] is False),
    ('stroke eye', lambda card: card.eyes['stroke.1'].click(), lambda d: d['paint']['strokes'][1]['on'] is False),
    ('add stroke', lambda card: card.add_stroke_button.click(), lambda d: len(d['paint']['strokes']) == 3),
    ('remove stroke', lambda card: card.remove_stroke(0), lambda d: len(d['paint']['strokes']) == 1),
    ('based on', lambda card: _pick(card, 'based_on', 'words'), lambda d: d['animators'][0]['range']['based_on'] == 'words'),
    ('cover shape', lambda card: _pick(card, 'cover_shape', 'triangle'), lambda d: d['animators'][0]['range']['shape'] == 'triangle'),
    ('random', lambda card: card.random.click(), lambda d: d['animators'][0]['range']['random'] is True),
    ('animator eye', lambda card: card.animator_on.click(), lambda d: d['animators'][0]['on'] is False),
    ('remove animator', lambda card: card.remove_animator_button.click(), lambda d: d['animators'] == []),
    ('add animator', lambda card: card.add_animator_button.click(), lambda d: len(d['animators']) == 2),
    ('cover colour', lambda card: card.set_part('cover', dict(color='#00ff00')), lambda d: d['animators'][0]['props']['color'] == '#00ff00'),
    ('fill colour', lambda card: card.set_part('fill', dict(color='#00ff00')), lambda d: d['paint']['fill']['color'] == '#00ff00'),
]


def test_every_switch_and_choice_is_one_step(studio):
    page, card, _kernel = studio
    _all_on(page, card)
    card.more_bar.setChecked(True)
    card.keys_bar.setChecked(True)
    for tab in card.tabs:
        tab.click()
    stored = doc(card)
    for what, act, check in SIMPLE:
        page.undo_stack.clear()
        act(card)
        assert _steps(page) == 1, what
        assert check(doc(card)), what
        page.undo_stack.undo()
        assert doc(card) == stored, what


def test_the_looks_are_drawn_in_the_layers_font_and_applied_in_one_step(studio):
    page, card, kernel = studio
    card.tabs[1].click()
    settle(40)
    assert all(tile.image is not None and not tile.image.isNull() for tile in card.look_tiles.values())
    pictures = {bytes(tile.image.constBits()) for tile in card.look_tiles.values()}
    assert len(pictures) >= len(tp.LOOK_ORDER) - (kernel.TEXT_VERSION == 'stand-in'), 'every look has a picture of its own'
    assert card.look_tiles['plain'].lit
    for kind in tp.LOOK_ORDER[1:]:
        card.look_tiles[kind].click()
        assert tp.look_of(card.stored_layer()) == kind and card.look_tiles[kind].lit
    assert _steps(page) == len(tp.LOOK_ORDER) - 1
    assert doc(card)['text'] == '周末爬山记'


def test_an_animation_is_put_on_timed_and_taken_off(studio):
    page, card, _kernel = studio
    card.tabs[2].click()
    settle(40)
    assert all(tile.image is not None for tile in card.anim_tiles.values())
    card.anim_tiles['rise'].click()
    assert _steps(page) == 1 and tp.animator_of(card.stored_layer(), 'rise') is not None
    assert list(card.anim_rows) == ['rise'] and card.anim_tiles['rise'].lit and card.animator()['preset']['kind'] == 'rise'
    row = card.anim_rows['rise']
    row.ease_chosen.emit('rise', 'ease-in')
    assert tp.animator_of(card.stored_layer(), 'rise')['preset']['curve'] == 'ease-in' and _steps(page) == 2
    page.timeline.playhead_ms = 900
    row.end_clicked.emit('rise')
    assert tp.animator_of(card.stored_layer(), 'rise')['preset']['end'] == 900
    _pick(card, 'side', 'out')
    assert not card.anim_tiles['rise'].lit
    card.anim_tiles['rise'].click()
    assert sorted(card.anim_rows) == ['rise', 'rise_out']
    assert tp.animator_of(card.stored_layer(), 'rise', True)['preset']['out'] is True
    card.anim_rows['rise_out'].removed.emit('rise_out')
    assert list(card.anim_rows) == ['rise']
    _pick(card, 'side', 'in')
    card.anim_tiles['rise'].click()                 # a lit tile: off again
    assert doc(card)['animators'] == [] and not card.anim_rows
    card.anim_tiles['shake'].click()
    assert not card.anim_rows['shake'].end.isVisible(), 'a loop has no end to set'


def test_an_animation_plays_only_while_the_pointer_is_on_its_tile(studio):
    _page, card, _kernel = studio
    card.tabs[2].click()
    settle(40)
    tile = card.anim_tiles['type']
    tile.enterEvent(_enter())
    assert tile.timer.isActive()
    seen = set()
    for moment in (0, 300, 600, 900):
        tile.redraw(moment)
        seen.add(bytes(tile.image.constBits()))
    assert len(seen) >= 3
    tile.leaveEvent(QEvent(QEvent.Type.Leave))
    assert not tile.timer.isActive()


def _enter():
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QEnterEvent
    return QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5))


# ---------------------------------------------------------------- keyframes
def test_a_diamond_adds_and_takes_a_key_and_the_number_follows_the_playhead(studio):
    page, card, _kernel = studio
    _all_on(page, card)
    for name in ('style.size', 'para.leading', 'path.offset', 'range.start', 'props.y'):
        page.undo_stack.clear()
        _keyed(page, card, name)


def _keyed(page, card, name):
    card.tabs[2 if name.startswith(('range', 'props')) else 0].click()
    start = card.value(name)
    page.timeline.playhead_ms = 0
    card.refresh()
    diamond = card.diamonds[name][0]
    diamond.click()
    assert _steps(page) == 1 and diamond.state == 'on'
    page.timeline.playhead_ms = 1000
    card.refresh()
    assert diamond.state == 'anim'
    _type(card.spins[name], start + 2)
    assert _steps(page) == 2 and diamond.state == 'on'
    owner, key = tc.KEYED[name]
    keys = doc(card)['keys'] if owner == 'doc' else doc(card)['animators'][0]['keys']
    assert [row[0] for row in keys[key]] == [0, 1000]
    card.ease.setCurrentIndex(card.ease.findData('hold'))
    card.ease.activated.emit(card.ease.currentIndex())
    page.timeline.playhead_ms = 500
    card.refresh()
    assert start <= card.value(name) <= start + 2
    page.timeline.playhead_ms = 1000
    card.refresh()
    diamond.click()
    page.timeline.playhead_ms = 0
    card.refresh()
    diamond.click()                                 # the last key: the value it had stays
    owner_doc = doc(card)
    assert key not in (owner_doc['keys'] if owner == 'doc' else owner_doc['animators'][0]['keys'])
    assert abs(card.value(name) - start) < .05


# ---------------------------------------------------------------- what is changed
def test_layout_tracks_without_an_animator(studio):
    page, card, _ = studio
    card.more_bar.setChecked(True)
    card.card.setFixedWidth(372)
    for name in ('style.baseline', 'style.scale_x', 'style.scale_y', 'para.space', 'para.indent', 'frame.w'):
        page.timeline.playhead_ms = 0
        card.refresh()
        card.diamonds[name][0].click()
        page.timeline.playhead_ms = 1000
        card.refresh()
        card._edited(lambda layer: card._with_value(layer, name, 120), 'x')
        assert card.value(name) == pytest.approx(120)
    page.timeline.playhead_ms = 500
    card.refresh()
    assert card.value('frame.w') == 60
    assert card.value('para.indent') == 60
    shot(card.card, 'layout-fields')
    card.tabs[2].click()
    settle(50)
    shot(card.card, 'layout-tracks')
    assert len(card.tracks.extra) == 6 and not card.ease.isHidden()
    card._move_key('para.indent', 1000, 800)
    assert doc(card)['keys']['para.indent'][1][0] == 800


def test_the_chosen_characters_decide_what_is_changed(studio):
    page, card, _kernel = studio
    assert card.scope.what == '整段'
    card.select(2, 4)
    assert card.chosen_words() == '爬山' and card.scope.text() == '改：「爬山」'
    _type(card.spins['style.size'], 55)
    card.set_part('fill', dict(color='#ffd25a'))
    d = doc(card)
    assert d['style']['size'] != 55 and d['paint']['fill']['color'] != '#ffd25a'
    assert ct.style_at(card.stored_layer(), 2)['size'] == 55 and ct.style_at(card.stored_layer(), 3)['color'] == '#ffd25a'
    assert ct.style_at(card.stored_layer(), 4)['size'] != 55
    assert card.spins['style.size'].value() == 55 and card.ink.colour == '#ffd25a'
    card.select(0, 0)
    assert card.spins['style.size'].value() == d['style']['size'] and card.scope.what == '整段'
    _type(card.spins['style.size'], 60)             # the whole text: the characters' own size goes
    assert ct.style_at(card.stored_layer(), 2)['size'] == 60
    card.set_part('fill', dict(color='#112233'))
    assert ct.style_at(card.stored_layer(), 2)['color'] == '#112233'
    card.select(0, 5)
    assert card.chosen_words() == '', 'all of it is the whole text'


def test_the_slider_beside_a_number_is_one_step_and_follows(studio):
    page, card, _kernel = studio
    _all_on(page, card)
    card.tabs[1].click()
    slider, spin = card.sliders['shadow.blur'], card.spins['shadow.blur']
    QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=slider.rect().center())
    assert _steps(page) == 0 and spin.value() == slider.value() > 5         # shown, not yet written
    QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=slider.rect().center())
    assert _steps(page) == 1 and doc(card)['paint']['shadow']['blur'] == slider.value()
    _type(spin, 400)                                # past the slider's reach
    assert doc(card)['paint']['shadow']['blur'] == 400 and slider.value() == slider.maximum() and _steps(page) == 2
    card.eyes['shadow'].click()
    assert not doc(card)['paint']['shadow']['on'] and card.style_rows['shadow'].isHidden()
    card.add_buttons['shadow'].click()
    assert doc(card)['paint']['shadow']['on'] and doc(card)['paint']['shadow']['blur'] == 400


def test_gradients_stops_and_strokes_through_the_popovers(studio):
    page, card, _kernel = studio
    card.tabs[1].click()
    popover = card.open_popover('fill', card.swatches['fill'])
    settle()
    popover.ink.chosen.emit('gradient')
    gradient = doc(card)['paint']['fill']['gradient']
    assert gradient is not None and len(gradient['stops']) == 2 and _steps(page) == 1
    popover.space.chosen.emit('char')
    assert doc(card)['paint']['fill']['gradient']['space'] == 'char' and _steps(page) == 2
    bar = popover.bar
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.rect().center())
    assert len(doc(card)['paint']['fill']['gradient']['stops']) == 3 and _steps(page) == 3
    popover.colours[4].click()
    assert doc(card)['paint']['fill']['gradient']['stops'][1][1] == popover.colours[4].colour.lower() and _steps(page) == 4
    QTest.keyClick(bar, Qt.Key.Key_Delete)
    assert len(doc(card)['paint']['fill']['gradient']['stops']) == 2 and _steps(page) == 5
    popover.ink.chosen.emit('solid')
    assert doc(card)['paint']['fill']['gradient'] is None
    shot(popover, 'popover-fill')
    popover.hide()
    card.add_stroke_button.click()
    card.add_stroke_button.click()
    first, second = doc(card)['paint']['strokes']
    stroke = card.open_popover('stroke.0', card.swatches['stroke.0'])
    settle()
    shot(stroke, 'popover-stroke')
    assert not stroke.inward.isEnabled()
    stroke.outward.click()
    assert doc(card)['paint']['strokes'] == [second, first] and card.stroke_index == 1
    _type(card.spins['stroke.width'], 9)
    assert doc(card)['paint']['strokes'][1]['width'] == 9
    stroke.join.chosen.emit('miter')
    assert doc(card)['paint']['strokes'][1]['join'] == 'miter'
    stroke.remove.click()
    assert len(doc(card)['paint']['strokes']) == 1 and not stroke.isVisible()
    card.tabs[1].click()
    for section in ('shadow', 'glow', 'plate'):
        assert card.style_rows[section].isHidden()
        card.add_buttons[section].click()
        assert not card.style_rows[section].isHidden() and card.add_buttons[section].isHidden()
        made = card.open_popover(section, card.swatches[section])
        settle()
        shot(made, f'popover-{section}')
        made.hide()


# ---------------------------------------------------------------- the words
def test_typing_in_the_box_is_one_step_after_a_pause_and_undo_is_the_projects(studio):
    page, card, _kernel = studio
    words = card.words
    words.setFocus()
    card.select(5, 5)
    QTest.keyClicks(words, 'abc')
    assert card.layer()['doc']['text'] == '周末爬山记abc' and doc(card)['text'] == '周末爬山记' and _steps(page) == 0
    assert card.pause.isActive()
    card.pause.timeout.emit()
    assert doc(card)['text'] == '周末爬山记abc' and _steps(page) == 1
    QTest.keyClicks(words, 'd')
    QTest.keyClick(words, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert card.layer()['doc']['text'] == '周末爬山记abc' and words.toPlainText() == '周末爬山记abc'
    QTest.keyClick(words, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert doc(card)['text'] == '周末爬山记'
    QTest.keyClick(words, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert doc(card)['text'] == '周末爬山记abc'


def test_a_style_travels_with_its_characters_and_a_moved_caret_ends_a_step(studio):
    page, card, _kernel = studio
    card.select(2, 4)
    card.set_part('fill', dict(color='#ff0000'))
    card.select(0, 0)
    card.type_text('这个')
    assert [ct.style_at(card.layer(), index)['color'] for index in (0, 4, 5)] == ['#ffffff', '#ff0000', '#ff0000']
    card.select(7, 7)                               # the caret goes elsewhere: the first typing is a step
    assert _steps(page) == 2
    card.type_text('！')
    assert card.flush() and _steps(page) == 3
    _type(card.spins['style.size'], 41)             # typing not yet written goes first, as its own step
    card.type_text('a')
    _type(card.spins['style.size'], 42)
    assert _steps(page) == 6 and doc(card)['text'].endswith('！a')


def test_another_clip_gets_what_was_typed_into_the_first_one(studio):
    page, card, _kernel = studio
    track, clip = card.target()
    card.type_text('新')
    other = next(c for t in page.project.video_tracks for c in t.clips if c.id != clip.id)
    owner = next(t for t in page.project.video_tracks for c in t.clips if c.id == other.id)
    page._video_clip_selected(owner.id, other.id)
    settle()
    assert ct.layer_of(card._find(clip.id)[1].effects)['doc']['text'].startswith('新')
    assert not card.card.isVisible() and ct.KEY not in (card._find(other.id)[1].effects or {})


def test_with_several_clips_selected_only_the_shown_one_is_changed(studio):
    from twobyteasr.timeline.studio_selection import ClipSelection
    page, card, _kernel = studio
    clip = card.target()[1]
    others = {c.id: repr(c.effects) for t in page.project.video_tracks for c in t.clips if c.id != clip.id}
    page.timeline._publish_clip_selection(ClipSelection(video_ids={clip.id, *others}))
    settle()
    shown = card.target()[1]
    if shown is not None and shown.id == clip.id:           # the card follows the main one of the selection
        assert card.card.isVisibleTo(card.card.parentWidget())
        card.set_style(dict(size=77.))
        assert ct.layer_of(card._find(clip.id)[1].effects)['doc']['style']['size'] == 77 and _steps(page) == 1
    else:
        assert not card.card.isVisibleTo(card.card.parentWidget())
    assert {key: repr(card._find(key)[1].effects) for key in others} == others


# ---------------------------------------------------------------- fonts
def test_a_font_picked_is_written_for_the_chosen_characters(studio):
    page, card, _kernel = studio
    card.select(0, 2)
    now = text_fonts.face(doc(card)['style']['font'])
    other = next(face for face in text_fonts.bundled_faces() if face.file != now.file)
    card._family_picked(other.family, None)
    for _ in range(200):
        settle()
        if _steps(page):
            break
        threading.Event().wait(.02)
    assert _steps(page) == 1
    assert text_fonts.face(ct.style_at(card.stored_layer(), 0)['font']).file == other.file
    assert text_fonts.face(ct.style_at(card.stored_layer(), 3)['font']).file == now.file
    missing = dict(family='没有这个字体', style='', file='x.ttf', index=0, sha256='0' * 64)
    card.set_style(dict(font=missing), '换字体')
    text_fonts._read([missing])
    card.refresh()
    assert card.font_note.isVisible() and '没有这个字体' in card.font_note.text()


def test_the_switches_of_a_font_are_the_ones_it_has(studio):
    page, card, _kernel = studio
    card.more_bar.setChecked(True)
    settle()
    assert card.feature_buttons, '思源黑体 has ligatures'
    tag, button = next(iter(card.feature_buttons.items()))
    was = button.isChecked()
    button.click()
    assert doc(card)['style']['features'] == {tag: int(not was)} and _steps(page) == 1
    card.feature_buttons[tag].click()
    assert doc(card)['style']['features'] == {} and _steps(page) == 2


def test_fonts_are_read_on_a_worker_and_the_picture_comes_after(studio, monkeypatch):
    """The GUI thread never reads or registers a font: the layer shows nothing until a worker did."""
    page, card, kernel = studio
    layer = card.stored_layer()
    monkeypatch.setattr(text_fonts, '_ready', set())
    threads, real = [], text_fonts._registered
    monkeypatch.setattr(text_fonts, '_registered', lambda found: (threads.append(threading.get_ident()), real(found))[1])
    assert not text_fonts.ready(layer)
    told = []
    card.fonts_read.connect(lambda: told.append(1))
    with pytest.raises(text_fonts.NotReady):
        content_kinds.kind_of(layer).digest(layer)
    assert threading.get_ident() not in threads
    for _ in range(300):
        settle()
        if told:
            break
        threading.Event().wait(.01)
    assert told and text_fonts.ready(layer) and threads
    warned = []
    monkeypatch.setattr(logging.getLogger(content_layer.__name__), 'warning', lambda *a, **k: warned.append(a))
    content_layer._warn('draw', text_fonts.NotReady('x'))
    assert not warned


# ---------------------------------------------------------------- paths, places
def test_the_words_stay_where_they_are_when_alignment_or_width_changes(studio):
    page, card, _kernel = studio
    before = card.map().box()
    for align in ('start', 'end', 'center'):
        _pick(card, 'align', align)
        assert card.map().box() == pytest.approx(before, abs=.01)
    for valign in ('top', 'bottom', 'middle'):
        _pick(card, 'valign', valign)
        assert card.map().box() == pytest.approx(before, abs=.01)
    _type(card.spins['frame.w'], 200)
    x, y, width, height = card.map().box()
    assert width == 200 and x + width / 2 == pytest.approx(before[0] + before[2] / 2) and (y, height) == pytest.approx((before[1], before[3]))
    _type(card.spins['frame.w'], 0)
    assert doc(card)['frame']['w'] is None and card.map().box() == pytest.approx(before, abs=.01)


def test_lines_become_columns_and_back(studio):
    page, card, _kernel = studio
    card.tabs[0].click()
    card.more_bar.setChecked(True)
    card.type_text('第12回，', until=(0, 0))
    card.flush()
    card._anim_chosen('rise')
    page.undo_stack.clear()
    before, middle = doc(card), _middle(card)
    assert card.digit_row.isHidden() and card.direction.buttons['horizontal'].isChecked()
    card.direction.buttons['vertical'].click()
    if card.map() is None:
        pytest.skip('the engine module is from before vertical text')
    assert _steps(page) == 1 and doc(card)['para']['dir'] == 'vertical' and card.map().columns
    assert _middle(card) == pytest.approx(middle, abs=1.)
    x, y, width, height = card.map().box()
    assert height > width and y >= 0 and y + height <= doc(card)['size'][1]
    assert card.align.buttons['start'].toolTip() == '靠上' and card.width_field.text() == '框高' and not card.digit_row.isHidden()
    shot(card.card, 'card-column')
    card.tabs[2].click()
    settle()
    assert card.anim_tiles['rise'].text() == '逐字移入' == card.anim_rows['rise'].title
    card.tabs[0].click()

    for name, choose in (('align', 'start'), ('valign', 'top'), ('align', 'center')):          # the words stay, their edge is held
        placed = card.map().box()
        getattr(card, name).buttons[choose].click()
        assert card.map().box() == pytest.approx(placed, abs=.01), (name, choose)
    card.changed('frame.w', 60., False)
    assert doc(card)['frame']['h'] == 60. and doc(card)['frame']['w'] is None and len(card.map().lines) > 1
    assert card.value('frame.w') == 60.
    card.digits.buttons[0].click()
    assert doc(card)['para']['tcy'] == 0 and not any(cluster['sits'] == 'combined' for cluster in card.map().clusters)
    card.select(1, 3)
    assert card.digits.isHidden() and not card.together.isHidden()
    card.together.buttons['on'].click()
    assert doc(card)['spans'] == [dict(start=1, end=3, tcy=True)] and any(c['sits'] == 'combined' for c in card.map().clusters)
    card.together.buttons['auto'].click()
    assert doc(card)['spans'] == []
    card.select(0, 0)
    page.undo_stack.setIndex(1)
    card.refresh()
    card.direction.buttons['horizontal'].click()
    after = doc(card)
    assert after['para'] == before['para'] and [item['props'] for item in after['animators']] == [item['props'] for item in before['animators']]
    assert _middle(card) == pytest.approx(middle, abs=1.) and card.width_field.text() == '框宽'
    while page.undo_stack.canUndo():
        page.undo_stack.undo()
    assert doc(card) == before
    card.set_path('arc')
    assert card.direction.isHidden(), 'a path has its own direction'


def _middle(card):
    x, y, width, height = card.map().box()
    return x + width / 2, y + height / 2


def test_paths_are_made_to_fit_and_their_tile_is_lit(studio):
    page, card, _kernel = studio
    for kind in ('arc', 'circle', 'wave'):
        card.path_tiles[kind].click()
        assert card.path_tiles[kind].isChecked() and not card.path_tiles['line'].isChecked()
        assert card.map().track.length > card.map().lines[0]['w']
        assert text_paths.kind_of(doc(card)['path']) == kind
    assert _steps(page) == 3
    card.path_tiles['line'].click()
    assert doc(card)['path'] is None and not card.path_options.isVisible()


def test_the_path_of_a_shape_layer_is_copied(studio):
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    page, card, _kernel = studio
    track, clip = card.target()
    page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('shape', shape='ellipse', width=480, height=270, duration_ms=4000), 0, ''))
    found = text_paths.shape_paths(page.project)
    assert len(found) == 1
    page._video_clip_selected(track.id, clip.id)
    _name, shape_clip, index = found[0]
    card._take_shape_path(shape_clip, index, clip)
    source = doc(card)['path']['source']
    assert source['type'] == 'path' and source['closed'] and len(source['pts']) == 4 and card.path_tiles['shape'].isChecked()
    wanted = cs.source_to_path(cs.layer_of(shape_clip.effects)['doc']['items'][0]['paths'][0])['pts']
    assert [value for row in source['pts'] for value in row] == pytest.approx([value for row in wanted for value in row], abs=.5)


# ---------------------------------------------------------------- becoming shapes
def test_converting_is_one_step_and_says_what_stayed_behind(studio, monkeypatch):
    page, card, _kernel = studio
    card.look_tiles['plate'].click()
    card.anim_tiles['rise'].click()
    steps, said = _steps(page), []
    monkeypatch.setattr(page, '_show_studio_hint', said.append)
    card.convert_button.click()
    assert _steps(page) == steps + 1
    _track, clip = card.target()
    assert cs.has_shapes(clip.effects) and not ct.has_text(clip.effects)
    assert len(cs.layer_of(clip.effects)['doc']['items']) >= 5 and not card.card.isVisible() and page.shape_card.card.isVisible()
    assert said and '没带过来' in said[0]
    page.undo_stack.undo()
    settle()
    assert card.card.isVisible() and doc(card)['text'] == '周末爬山记'


def test_the_card_in_pictures(studio):
    from PySide6.QtWidgets import QWidget

    from twobyteasr.studio.shape_card_parts import Surface
    from twobyteasr.studio.shape_card_widgets import Text
    page, card, _kernel = studio
    _all_on(page, card)
    card.more_bar.setChecked(True)
    card.keys_bar.setChecked(True)
    card.card.setFixedWidth(372)
    for index in range(3):
        card.tabs[index].click()
        settle(40)
        shot(card.card, f'card-{index}')
        for spin in (spin for spins in card.fields.values() for spin in spins):
            if spin.isVisible():
                field = spin.parent()
                assert spin.geometry().right() <= field.width(), spin.objectName()
                assert field.mapTo(card.card, field.rect().topRight()).x() <= card.card.width(), spin.objectName()
        page_shown = card.pages.currentWidget()         # no row leaves a hole at its right (what the user rejected)
        edge = page_shown.rect().right()
        controls = [widget for widget in page_shown.findChildren(QWidget) if widget.isVisible() and type(widget) is not QWidget
                    and type(widget.parentWidget()) in (QWidget, Surface)]
        for widget in controls:
            top = widget.mapTo(page_shown, widget.rect().center()).y()
            if isinstance(widget, Text) and widget.role in ('sec', 'head'):
                continue                                # a heading may stand alone
            reach = max(other.mapTo(page_shown, other.rect().topRight()).x() for other in controls
                        if abs(other.mapTo(page_shown, other.rect().center()).y() - top) < 8)
            assert reach >= edge - 8, (index, widget.objectName(), edge - reach)
    assert _steps(page) == 0


def test_the_painted_words_follow_another_language(tmp_path, monkeypatch):
    from twobyteasr import i18n
    from twobyteasr.studio.shape_card_widgets import Text
    table = i18n.language_table('en')
    for source, english in {'更多排版': 'More typography', '沿路径': 'On a path', '行高': 'Line', '严格': 'Strictest', '不限': 'No limit'}.items():
        monkeypatch.setitem(table, source, english)
    with text_page(tmp_path, monkeypatch) as (_page, card, _kernel):
        strict = card.kinsoku.buttons['strict']
        before = strict.minimumWidth()
        monkeypatch.setattr(i18n, '_CURRENT_LANGUAGE_CACHE', 'en')
        card.card.retranslate_ui()                  # what i18n calls on every widget that has one
        shown = [label.text() for label in card.card.findChildren(Text)]
        assert 'On a path' in shown and '沿路径' not in shown
        assert card.more_bar.text() == 'More typography' and card.number_fields['para.leading'][0].text() == 'Line'
        assert card.width_field.spin.specialValueText() == 'No limit'
        assert strict.minimumWidth() > before       # a word choice grows with its words
        monkeypatch.setattr(i18n, '_CURRENT_LANGUAGE_CACHE', 'zh')
        card.card.retranslate_ui()
        assert strict.minimumWidth() == before and '沿路径' in [label.text() for label in card.card.findChildren(Text)]
