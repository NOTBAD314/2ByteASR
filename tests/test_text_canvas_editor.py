"""2026-12-11 (motion workbench M2): typing on the picture.

Synthetic mouse, key and input-method events on the compositor of a real Studio page: where a click puts the
caret, choosing characters, every key, an input method's unfinished letters and its commit, the frame's side
handles, the dot that moves text along a path, the same on a turned and scaled layer, the app's shortcuts kept
out, undo steps, a new text layer, and how long a key takes to be on the picture.
"""
import json
import statistics
import time

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from tests.text_page import at, between, click, compose, doc, double, drag, key, letters, mouse, settle, shot, text_page
from twobyteasr.studio.picture_editor_keys import picture_editor_owns
from twobyteasr.studio.text_layout_map import LayoutMap, Track
from twobyteasr.timeline import content_text as ct
from tests.studio_layers import planted

CONTROL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def studio(tmp_path, monkeypatch):
    with text_page(tmp_path, monkeypatch) as made:
        yield made


def _text(card):
    return card.layer()['doc']['text']


def _set(page, card, change):
    layer = ct.deep(card.stored_layer())
    change(layer['doc'])
    card._write(*card.target(), ct.clean(layer), 'x')
    page.undo_stack.clear()
    settle()


# ---------------------------------------------------------------- the map (no window)
def _answer(text, wide=10., line=20., starts=None):
    """A layout of one-character clusters ``wide`` wide, wrapped at ``starts``."""
    lines, clusters, at_line = [], [], 0
    starts = starts or [0]
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(text)
        stop = end - 1 if text[end - 1:end] == '\n' else end
        lines.append(dict(start=start, end=stop, x=0., y=index * line, w=(stop - start) * wide, h=line, baseline=index * line + 15))
        clusters += [dict(start=i, end=i + 1, line=index, x=(i - start) * wide, w=wide, rtl=False) for i in range(start, stop)]
    return dict(block=[0, 0, max(row['w'] for row in lines), line * len(lines)], ink=None, lines=lines, clusters=clusters, missing=[])


def _layer(text, **doc_fields):
    return ct.clean(dict(kind='text', doc=dict(size=[200, 100], text=text, **doc_fields)))


def test_carets_hits_and_lines():
    placed = LayoutMap(json.dumps(_answer('abcd\nef', starts=[0, 5])), _layer('abcd\nef'))
    assert placed.caret(2) == ((20, 0), (20, 20)) and placed.caret(5) == ((0, 20), (0, 40))
    assert placed.hit(24, 5) == (2, False) and placed.hit(26, 5) == (3, False) and placed.hit(500, 5) == (4, False)
    assert placed.hit(500, 500) == (7, False) and placed.hit(-5, -50) == (0, False)
    assert placed.vertical(1, 1) == (6, False, 10) and placed.vertical(4, 1) == (7, False, 40)
    assert placed.vertical(7, 1)[0] == 7 and placed.vertical(1, -1)[0] == 0
    assert placed.line_ends(6) == (5, 7, False)
    boxes = placed.boxes(3, 6)
    assert len(boxes) == 2 and boxes[0][0] == (30, 0) and boxes[0][2] == (40, 20) and boxes[1][2] == (10, 40)


def test_the_end_of_a_wrapped_line_is_not_the_start_of_the_next():
    placed = LayoutMap(_answer('abcdef', starts=[0, 4]), _layer('abcdef'))
    assert placed.caret(4) == ((0, 20), (0, 40)) and placed.caret(4, lean=True) == ((40, 0), (40, 20))
    assert placed.hit(50, 5) == (4, True) and placed.hit(-3, 25) == (4, False)
    assert placed.line_ends(1) == (0, 4, True) and placed.line_ends(4) == (4, 6, False) and placed.line_ends(4, True) == (0, 4, True)
    assert placed.vertical(6, -1) == (2, False, 20)


def _columns(text, starts):
    """The same in vertical text: columns 20 wide from the right edge at 100, characters 10 high from y = 5."""
    flat = _answer(text, starts=starts)
    lines = [dict(start=line['start'], end=line['end'], x=100 - line['y'] - 20., y=5., w=20., h=line['w'], baseline=90. - line['y'])
             for line in flat['lines']]
    clusters = [dict(start=c['start'], end=c['end'], line=c['line'], y=5. + c['x'], h=10., rtl=False, sits='upright') for c in flat['clusters']]
    return dict(flat, dir='vertical', block=[100 - 20 * len(lines), 5, 20 * len(lines), max(line['h'] for line in lines)], lines=lines, clusters=clusters)


def test_carets_hits_and_boxes_in_columns():
    placed = LayoutMap(_columns('床前明月', [0, 3]), _layer('床前明月', para=dict(dir='vertical'), frame=dict(x=100, y=5, w=None, h=30)))
    assert placed.box() == (60, 5., 40, 30.)
    assert placed.caret(1) == ((100., 15.), (80., 15.)), 'across the column, its right end first'
    assert placed.caret(3) == ((80., 5.), (60., 5.)) and placed.caret(3, True) == ((100., 35.), (80., 35.))
    assert placed.hit(90, 16) == (1, False) and placed.hit(70, 14) == (4, False) and placed.hit(99, 90) == (3, True)
    assert placed.boxes(1, 4) == [[(100., 15.), (100., 35.), (80., 35.), (80., 15.)], [(80., 5.), (80., 15.), (60., 15.), (60., 5.)]]
    assert placed.vertical(1, 1) == (4, False, 15.), 'the next column is the one on the left'
    assert placed.vertical(4, -1, 15.) == (1, False, 15.) and placed.line_ends(1) == (0, 3, True)
    assert placed.contains(65, 10) and not placed.contains(40, 10)
    assert placed.line_boxes() == [(80., 5., 20., 30.), (60., 5., 20., 10.)]


def test_between_the_digits_of_one_cell_the_caret_stands_upright():
    answer = _columns('一12日', [0])
    answer['clusters'][1:3] = [dict(start=1, end=3, line=0, y=15., h=10., rtl=False, sits='combined', stops=[84., 90., 96.])]
    answer['clusters'][2].update(y=25.)
    placed = LayoutMap(answer, _layer('一12日', para=dict(dir='vertical')))
    assert placed.caret(1) == ((100., 15.), (80., 15.)) and placed.caret(3) == ((100., 25.), (80., 25.))
    assert placed.caret(2) == ((90., 15.), (90., 25.))
    assert [placed.hit(x, 20)[0] for x in (82, 91, 99)] == [1, 2, 3]
    assert placed.boxes(1, 2) == [[(84., 15.), (90., 15.), (90., 25.), (84., 25.)]]


def test_a_path_is_measured_both_ways():
    straight = dict(type='path', closed=False, pts=[[0, 0, 0, 0, 0, 0], [100, 0, 100, 0, 100, 0]])
    layer = _layer('ab', path=dict(source=straight))
    track = Track(layer['doc']['path'])
    assert track.length == pytest.approx(100) and track.at(25) == pytest.approx((25, 0, 0))
    assert track.at(120)[0] == pytest.approx(120), 'beyond the end it goes straight on'
    assert track.nearest(30, 8) == pytest.approx((30, 8))
    back = Track(dict(layer['doc']['path'], reverse=True))
    assert back.at(25)[:2] == pytest.approx((75, 0)) and abs(back.at(25)[2]) == pytest.approx(3.14159, abs=1e-4)
    assert back.nearest(75, 0)[0] == pytest.approx(25)


# ---------------------------------------------------------------- the pointer
def test_a_double_click_with_the_ordinary_box_edits_there(studio):
    page, card, _kernel = studio
    editor = card.editor
    assert not editor.active
    click(page, between(card, 2))
    assert not editor.active, 'one click is the box'
    double(page, between(card, 2))
    assert editor.active and card.caret == 2 and editor.tool == 'text'
    click(page, between(card, 4))
    assert card.selection() == (4, 4)
    scene = page.video_compositor
    assert scene.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled) and scene.hasFocus()
    click(page, QPointF(4, 4))                          # beside the title: done
    assert not editor.active and not scene.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
    assert page.undo_stack.index() == 0


def test_choosing_with_the_mouse(studio):
    page, card, _kernel = studio
    _set(page, card, lambda d: d.update(text='hello big world\n第二行'))
    assert card.editor.start()
    drag(page, between(card, 1), between(card, 4))
    assert card.selection() == (1, 4) and card.words.selection() == (1, 4) and card.scope.what == '「ell」'
    click(page, between(card, 8), SHIFT)
    assert card.selection() == (1, 8)
    double(page, between(card, 7))
    assert card.chosen_words() == 'big'
    click(page, between(card, 7))                       # the third click: the line
    assert card.selection() == (0, 15)
    card.editor._doubled = (0., QPointF())
    shot(page.video_compositor, 'choosing')
    click(page, between(card, 17))
    assert card.selection() == (17, 17)


# ---------------------------------------------------------------- the keys
def test_typing_and_every_key(studio):
    page, card, _kernel = studio
    assert card.editor.start(select_all=True)
    letters(page, 'Hi ')
    assert _text(card) == 'Hi ' and doc(card)['text'] == '周末爬山记'
    key(page, Qt.Key.Key_Return)
    letters(page, 'yes no')
    assert _text(card) == 'Hi \nyes no' and card.caret == 10
    key(page, Qt.Key.Key_Left)
    assert card.caret == 9
    key(page, Qt.Key.Key_Left, CONTROL)
    assert card.caret == 8
    key(page, Qt.Key.Key_Home)
    assert card.caret == 4
    key(page, Qt.Key.Key_End, SHIFT)
    assert card.selection() == (4, 10) and card.chosen_words() == 'yes no'
    key(page, Qt.Key.Key_C, CONTROL)
    assert QGuiApplication.clipboard().text() == 'yes no'
    key(page, Qt.Key.Key_Right)
    assert card.selection() == (10, 10)
    key(page, Qt.Key.Key_V, CONTROL)
    assert _text(card) == 'Hi \nyes noyes no'
    key(page, Qt.Key.Key_Backspace)
    key(page, Qt.Key.Key_Backspace, CONTROL)
    assert _text(card) == 'Hi \nyes noyes '
    key(page, Qt.Key.Key_Home, CONTROL)
    assert card.caret == 0
    key(page, Qt.Key.Key_Delete)
    assert _text(card) == 'i \nyes noyes '
    key(page, Qt.Key.Key_Down)
    assert card.caret >= 3
    key(page, Qt.Key.Key_Up)
    assert card.caret == 0
    key(page, Qt.Key.Key_A, CONTROL)
    key(page, Qt.Key.Key_X, CONTROL)
    assert _text(card) == '' and QGuiApplication.clipboard().text().startswith('i ')
    letters(page, '好')
    key(page, Qt.Key.Key_Escape)
    assert not card.editor.active and doc(card)['text'] == '好'
    page.undo_stack.undo()
    for _ in range(20):
        page.undo_stack.undo()
    assert doc(card)['text'] == '周末爬山记'


def test_keys_go_to_the_title_and_not_to_the_shortcuts(studio):
    page, card, _kernel = studio
    assert not picture_editor_owns(page, 'P')
    assert card.editor.start()
    for sequence in ('P', 'V', 'Space', 'Return', 'Escape', 'Backspace', 'Delete', 'Left', 'Shift+L', 'M', '1', ',', 'Ctrl+A', 'Ctrl+C', 'Tab'):
        assert picture_editor_owns(page, sequence), sequence
    for sequence in ('Ctrl+Z', 'Ctrl+S', 'F5', 'Alt+1', 'Ctrl+Shift+Z'):
        assert not picture_editor_owns(page, sequence), sequence
    playing = page.video_compositor._paused
    assert key(page, Qt.Key.Key_Space, text=' ') and page.video_compositor._paused == playing
    assert _text(card) == '周末爬山记'[:card.caret - 1] + ' ' + '周末爬山记'[card.caret - 1:]
    assert page.undo_stack.index() == 0
    picture_editor_owns(page, 'Ctrl+Z')                 # asked about undo: what was typed is a step now, so undo takes it
    assert page.undo_stack.index() == 1
    page.undo_stack.undo()
    settle()
    assert _text(card) == '周末爬山记' and card.editor.active


def test_steps_follow_pauses_and_the_caret(studio):
    page, card, _kernel = studio
    card.editor.start()
    key(page, Qt.Key.Key_End)
    letters(page, 'ab')
    key(page, Qt.Key.Key_Left)                          # the caret moves: a step
    letters(page, 'c')
    card.pause.timeout.emit()                           # a pause: a step
    letters(page, 'd')
    key(page, Qt.Key.Key_Escape)
    assert _text(card) == '周末爬山记acdb' and page.undo_stack.index() == 3
    seen = []
    for _ in range(3):
        page.undo_stack.undo()
        seen.append(_text(card))
    assert seen == ['周末爬山记acb', '周末爬山记ab', '周末爬山记']


# ---------------------------------------------------------------- the input method
def test_an_input_method_composes_in_place_and_commits_once(studio):
    page, card, _kernel = studio
    scene = page.video_compositor
    assert not scene.inputMethodQuery(Qt.InputMethodQuery.ImEnabled)
    card.editor.start()
    key(page, Qt.Key.Key_End)
    place = scene.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    compose(page, 'ni', caret=2)
    assert page._studio_ime_composing and _text(card) == '周末爬山记' and card.seen_layer()['doc']['text'] == '周末爬山记ni'
    shown = page._video_effects_preview_overrides[card._clip_id][ct.KEY]
    assert shown['doc']['text'] == '周末爬山记ni', 'the unfinished letters are in the title'
    moved = scene.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    assert moved.x() > place.x() and scene.rect().contains(moved)
    shot(scene, 'composing')
    compose(page, 'nihao', caret=5)
    compose(page, commit='你好')
    assert _text(card) == '周末爬山记你好' and card.caret == 7 and not page._studio_ime_composing and card.preedit == ('', 0)
    assert scene.inputMethodQuery(Qt.InputMethodQuery.ImSurroundingText) == '周末爬山记你好'
    assert scene.inputMethodQuery(Qt.InputMethodQuery.ImCursorPosition) == 7
    card.pause.timeout.emit()
    assert page.undo_stack.index() == 1 and doc(card)['text'] == '周末爬山记你好'
    compose(page, 'x')
    compose(page)                                       # given up
    assert card.seen_layer()['doc']['text'] == '周末爬山记你好' and page.undo_stack.index() == 1
    card.select(0, 2)
    compose(page, 'a')
    assert card.seen_layer()['doc']['text'] == 'a爬山记你好', 'it takes the place of what is chosen'
    compose(page, commit='😀')
    assert _text(card) == '😀爬山记你好' and card.caret == 1
    assert scene.inputMethodQuery(Qt.InputMethodQuery.ImCursorPosition) == 2, 'Qt counts UTF-16 units'
    card.editor.stop()
    assert not scene.inputMethodQuery(Qt.InputMethodQuery.ImEnabled)


# ---------------------------------------------------------------- handles and paths
def test_the_side_handles_set_a_width_and_a_double_click_takes_it_away(studio):
    page, card, _kernel = studio
    card.editor.start()
    _left, right = card.editor.handles()
    before = card.map().box()
    target = at(card, before[0] + before[2] * .62, before[1] + before[3] / 2)
    drag(page, right, target)
    frame = doc(card)['frame']
    assert frame['w'] == pytest.approx(before[2] * .62, abs=1) and frame['x'] == pytest.approx(before[0], abs=.5)
    assert len(card.map().lines) == 2 and page.undo_stack.index() == 1
    shot(page.video_compositor, 'wrapped')
    left, _right = card.editor.handles()
    box = card.map().box()
    drag(page, left, left + QPointF(-30, 0))
    assert card.map().box()[0] + card.map().box()[2] == pytest.approx(box[0] + box[2], abs=.5), 'the right edge stays'
    double(page, card.editor.handles()[1])
    assert doc(card)['frame']['w'] is None and len(card.map().lines) == 1 and page.undo_stack.index() == 3


def _upright(page, card, text):
    _set(page, card, lambda doc: doc.update(text=text))
    card.direction.buttons['vertical'].click()
    settle()
    if card.map() is None:
        pytest.skip('the engine module is from before vertical text')
    page.undo_stack.clear()
    return card.map()


def test_a_column_is_edited_where_it_stands(studio):
    page, card, _kernel = studio
    placed = _upright(page, card, '第12回\n风雪山')
    assert placed.columns and [cluster['sits'] for cluster in placed.clusters[:3]] == ['upright', 'combined', 'upright']
    card.editor.start()
    editor, (x, y, width, height) = card.editor, placed.box()
    click(page, at(card, x + width * .75, y + 1))                   # the right column is the first
    assert card.caret == 0
    for code, caret in ((Qt.Key.Key_Down, 1), (Qt.Key.Key_Down, 2), (Qt.Key.Key_Down, 3), (Qt.Key.Key_Up, 2), (Qt.Key.Key_Up, 1),
                        (Qt.Key.Key_Left, 6), (Qt.Key.Key_Right, 1), (Qt.Key.Key_End, 4), (Qt.Key.Key_Home, 0)):
        key(page, code)
        assert card.caret == caret, code
    key(page, Qt.Key.Key_Down, SHIFT)
    key(page, Qt.Key.Key_Left, SHIFT)
    assert card.selection() == (0, 6)
    shot(page.video_compositor, 'column-choosing')
    key(page, Qt.Key.Key_Home, CONTROL)
    assert editor.claims_key(_press(Qt.Key.Key_Down, CONTROL))
    key(page, Qt.Key.Key_Down, CONTROL)
    assert card.caret == 1, 'by word'
    key(page, Qt.Key.Key_End)
    letters(page, '。')
    assert _text(card) == '第12回。\n风雪山'
    query = editor.input_query(Qt.InputMethodQuery.ImCursorRectangle)
    top, foot = editor._caret_line()
    assert query.left() >= max(top.x(), foot.x()) and abs(query.bottom() - top.y()) < 4, 'the candidates stand beside the column'
    compose(page, 'shan', caret=4)
    shot(page.video_compositor, 'column-composing')
    compose(page, commit='山')
    assert _text(card) == '第12回。山\n风雪山'
    card.editor.stop()


def _press(code, modifiers):
    from PySide6.QtGui import QKeyEvent
    return QKeyEvent(QEvent.Type.KeyPress, code, modifiers)


def test_the_upper_and_lower_handle_set_the_length_of_the_columns(studio):
    page, card, _kernel = studio
    _upright(page, card, '风雪山神庙')
    card.editor.start()
    upper, lower = card.editor.handles()
    assert upper.y() < lower.y() and abs(upper.x() - lower.x()) < .5
    before = card.map().box()
    drag(page, lower, QPointF(lower.x(), upper.y() + (lower.y() - upper.y()) * .5))
    placed, frame = card.map(), doc(card)['frame']
    assert frame['w'] is None and frame['h'] == pytest.approx(before[3] / 2, abs=2.) and len(placed.lines) >= 2
    assert placed.box()[1] == pytest.approx(before[1], abs=.6), 'the other end stays'
    assert page.undo_stack.count() == 1
    shot(page.video_compositor, 'column-wrapped')
    double(page, card.editor.handles()[1])
    assert doc(card)['frame']['h'] is None and len(card.map().lines) == 1
    card.editor.stop()


def test_the_yellow_dot_moves_the_text_along_its_path(studio):
    page, card, _kernel = studio
    for kind, change in (('arc', lambda: card.path_tiles['arc'].click()), ('circle', lambda: card.path_tiles['circle'].click()),
                         ('reversed', lambda: card.path_switches['reverse'].click())):
        change()
        card.editor.start()
        page.undo_stack.clear()
        assert card.editor.handles() == ()
        dot = card.editor.start_dot()
        start, track = card.value('path.offset'), card.map().track
        x, y, _angle = track.at(card.map().lines[0]['x'] + 25)
        drag(page, dot, at(card, x, y), steps=6)
        assert card.value('path.offset') == pytest.approx(start + 25, abs=1.5), kind
        assert page.undo_stack.index() == 1, kind
        shot(page.video_compositor, f'path-{kind}')
        low, high = between(card, 1), between(card, 3)
        click(page, low)
        assert card.caret == 1, kind
        drag(page, low, high)
        assert card.selection() == (1, 3), kind


def test_a_turned_and_scaled_layer_is_edited_where_it_is_seen(studio):
    page, card, _kernel = studio
    track, clip = card.target()
    clip.transform.update(rotation=32., scale_x=60., scale_y=60., position_x=.42, position_y=.6) if isinstance(clip.transform, dict) else None
    if not isinstance(clip.transform, dict):
        for name, value in (('rotation', 32.), ('scale_x', .6), ('scale_y', .6), ('position_x', .42), ('position_y', .6)):
            if hasattr(clip.transform, name):
                setattr(clip.transform, name, value)
    page._sync_video_compositor(0)
    settle()
    assert card.editor.start()
    for position in (0, 2, 5):
        click(page, between(card, position))
        assert card.caret == position
    drag(page, between(card, 1), between(card, 4))
    assert card.selection() == (1, 4)
    shot(page.video_compositor, 'turned')
    _left, right = card.editor.handles()
    box = card.map().box()
    drag(page, right, at(card, box[0] + box[2] + 40, box[1] + box[3] / 2))
    assert doc(card)['frame']['w'] == pytest.approx(box[2] + 40, abs=1)
    planted(page)


# ---------------------------------------------------------------- on and off, and a new one
def test_a_new_text_layer_is_ready_to_be_typed_over(studio):
    page, card, _kernel = studio
    count = sum(len(track.clips) for track in page.project.video_tracks)
    page.media_pool_panel._generate('text')
    settle()
    assert sum(len(track.clips) for track in page.project.video_tracks) == count + 1
    _track, clip = card.target()
    assert card.card.isVisible() and card.editor.active and card.editor.clip_id == clip.id
    assert card.selection() == (0, len(doc(card)['text'])) and page.video_compositor.hasFocus()
    letters(page, 'A')
    compose(page, commit='新标题')
    assert _text(card) == 'A新标题'


def test_the_animation_waits_while_the_words_are_edited(studio):
    page, card, _kernel = studio
    card.tabs[2].click()
    card.anim_tiles['rise'].click()
    shown = page._video_effects_preview_overrides
    assert card._clip_id not in shown
    card.editor.start()
    assert shown[card._clip_id][ct.KEY]['doc']['animators'] == [] and doc(card)['animators']
    letters(page, 'a')
    key(page, Qt.Key.Key_Escape)
    assert card._clip_id not in shown and doc(card)['animators'] and 'a' in doc(card)['text']


def test_playing_another_tool_or_a_locked_track_ends_the_edit(studio):
    page, card, _kernel = studio
    editor = card.editor
    assert editor.start()
    letters(page, 'a')
    page.video.playback_state_changed.emit(False)
    assert not editor.active and 'a' in doc(card)['text']
    page.video.playback_state_changed.emit(True)
    assert editor.start()
    track, clip = card.target()
    track.locked = True
    card.refresh()
    assert not editor.active and not editor.start()
    track.locked = False


def test_the_tools_column_of_a_text_layer(studio):
    page, card, _kernel = studio
    tools = card.editor.tools
    tools.follow()
    settle()
    assert tools.wanted and [name for name, _rect in tools.column.cells()] == ['layer', 'text'] and not tools.hint.isVisible()
    assert not page.shape_card.editor.tools.wanted
    tools.choose('text')
    assert card.editor.active and tools.hint.isVisible() and '直接打字' in tools.hint.text
    shot(page.video_compositor, 'tools')
    tools.choose('layer')
    assert not card.editor.active and not tools.hint.isVisible()


def test_a_shape_layers_column_makes_a_text_layer(studio):
    from tests.studio_layers import select
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    page, card, _kernel = studio
    command = CreateGeneratorCommand(page.project, GeneratorSpec('shape', shape='rect', width=480, height=270, duration_ms=4000), 0, '')
    page.undo_stack.push(command)
    select(page, *next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.asset_id == command.asset.asset_id))
    tools = page.shape_card.editor.tools
    tools.follow()
    settle()
    assert tools.wanted and 'text' in dict(tools.column.cells())
    tools.choose('text')
    settle()
    assert card.editor.active and card.card.isVisible()


# ---------------------------------------------------------------- speed
def test_a_key_is_on_the_picture_quickly(studio):
    """The GUI thread's work for one typed character, the picture composed; the project is not touched."""
    page, card, _kernel = studio
    card.editor.start()
    key(page, Qt.Key.Key_End)
    stored, times = card.target()[1].effects, []
    for index in range(40):
        began = time.perf_counter()
        letters(page, 'a' if index % 2 else 'b')
        QApplication.processEvents()
        times.append((time.perf_counter() - began) * 1000)
    assert card.target()[1].effects is stored and page.undo_stack.index() == 0
    print(f'typing: median {statistics.median(times):.1f} ms, worst {max(times):.1f} ms')
    assert statistics.median(times) < 60
