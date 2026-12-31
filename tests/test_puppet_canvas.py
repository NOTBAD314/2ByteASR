"""The puppet tools on the picture (``studio/puppet_canvas.py``, ``studio/puppet_canvas_tools.py``): the tool column, adding
pins and sway chains, posing them by their handles, the keys, and what interrupts a gesture.

A real Studio page with its real compositor, offscreen, the same for every test (``page`` puts it back); the engine is
faked. The clip is 480 x 270 and shows a puppet of 1000 x 1000, so a canvas pixel is wider than high on the picture:
places are checked through the layer's own matrix.
"""
from __future__ import annotations

import copy
import io
import json
import math
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from tests.puppet_fakes import Mirror, installed, quiet_hooks  # noqa: F401
from tests.studio_layers import select, studio, write
from tests.test_puppet_project import _png, data_root  # noqa: F401
from tests.test_puppet_session import bound_clip, effects_now
from tests.test_w2e_object_mask_and_tracking import await_gui
from tests.text_page import click, double, key, mouse, settle
from twobyteasr.puppet import rig, store
from twobyteasr.puppet.clip_binding import KEY
from twobyteasr.puppet.document import new_document
from twobyteasr.studio import puppet_canvas, puppet_session
from twobyteasr.studio import puppet_canvas_tools as pieces

ROOT = Path(__file__).resolve().parents[1]
DOWN, MOVE, UP = QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease
CONTROL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
HEAD, HAIR = 'pin:q0', 'chain:c1'


def png(alpha):
    """A picture with this alpha, as a file."""
    pixels = np.full((*alpha.shape, 4), 200, np.uint8)
    pixels[..., 3] = alpha
    out = io.BytesIO()
    Image.fromarray(pixels, 'RGBA').save(out, 'PNG')
    return out.getvalue()


@pytest.fixture(scope='module')
def studio_page(tmp_path_factory):
    """A page on the film with the film again on a track above, where the puppet goes."""
    from twobyteasr.projects.studio_project import VideoTrack
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    with pytest.MonkeyPatch.context() as patch, studio(tmp_path_factory.mktemp('puppet-canvas'), patch) as page:
        def above(working):
            working.video_tracks.append(VideoTrack('V2', 'V2', [], z_index=1))
            add_video_clip(working, 'V2', working.media_pool[0].asset_id, timeline_in_ms=0, audio_enabled=False)
        page.undo_stack.push(media_graph_command(page.project, '上层', above))
        yield page


@pytest.fixture
def page(studio_page):
    """That page with a clip above that has no puppet, its film read."""
    page, track = studio_page, studio_page.project.video_tracks[1]
    if page.video_compositor.puppet_editor is not None:
        page.video_compositor.puppet_editor.stop()
    def bare(project):
        lane = project.video_tracks[1]
        clip = lane.clips[0]
        clip.effects = {name: value for name, value in clip.effects.items() if name != KEY}
        clip.transform, lane.locked = type(clip.transform)(), False
    write(page, bare)
    page.timeline.playhead_ms = 0
    track = page.project.video_tracks[1]
    clip = track.clips[0]
    select(page, track, clip)
    page._sync_video_compositor(0)
    await_gui(lambda: page.video_compositor._layer_frames.get(clip.id), seconds=20)
    return page


def bare_clip(page, texture):
    """The upper clip with a puppet that has no part yet, selected."""
    from twobyteasr.studio.puppet_commands import set_puppet_command
    document = new_document(puppet_id='pup-1', name='兔白', width=1000, height=1000, texture_sha=store.put_texture(texture))
    track = page.project.video_tracks[1]
    page.undo_stack.push(set_puppet_command(page.project, track.id, track.clips[0].id,
                                            {'id': 'pup-1', 'doc': store.put_document(document), 'fps': 25.}, '做成木偶'))
    page.undo_stack.clear()
    track = page.project.video_tracks[1]
    select(page, track, track.clips[0])


def editor_of(page):
    """The page's one editor: its card's, which makes it when a puppet is first chosen."""
    puppet_session.of(page).refresh()
    card = getattr(page, 'puppet_card', None)
    if card is not None:
        card.refresh()
        await_gui(lambda: card.ready, seconds=20)
    return page.video_compositor.puppet_editor or puppet_canvas.PuppetCanvasEditor(puppet_session.of(page))


def made(page, monkeypatch):
    """The editor of the page's puppet; ``said`` collects what the user was told, ``seen`` the previews."""
    session, found = puppet_session.of(page), editor_of(page)
    found.said, found.seen, preview = [], [], session.preview
    monkeypatch.setattr(page, '_show_studio_hint', lambda words: found.said.append(str(words)))
    monkeypatch.setattr(session, 'preview', lambda record: (found.seen.append(record), preview(record)))
    page._sync_video_compositor(0)
    settle()
    page.undo_stack.clear()
    return found


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    monkeypatch.setattr(puppet_canvas._Alpha, 'kept', {})
    with installed(lambda _purpose: Mirror()):
        yield


@pytest.fixture
def editor(page, monkeypatch):
    """On a puppet with a head (a bend pin) and hair (a chain)."""
    bound_clip(page)
    return made(page, monkeypatch)


def ready(editor):
    """Wait until the picture's alpha was read (or was found unreadable)."""
    await_gui(lambda: puppet_canvas._Alpha.of(editor.session.document()).ready, seconds=10)


def on(editor, x, y):
    """Where the picture has this place of the canvas, in the scene's pixels."""
    return editor._space().point(x, y)


def handle(editor, pin):
    return on(editor, *editor._handles()[pin][:2])


def drag(page, start, end, steps=4, modifiers=Qt.KeyboardModifier.NoModifier, lift=True):
    mouse(page, DOWN, start, modifiers)
    for step in range(1, steps + 1):
        mouse(page, MOVE, start + (end - start) * (step / steps), modifiers)
    if lift:
        mouse(page, UP, end, modifiers)
    settle()


def near(a, b, within=.1):
    return math.hypot(a.x() - b.x(), a.y() - b.y()) <= within


def pin_of(editor, part):
    return editor._part(part).pins[0]


def pose(editor, part, **change):
    session = editor.session
    assert session.edit('摆好', lambda document, record: (document, rig.dragged(document, record, part, session.source_ms(), **change)))
    editor.page.undo_stack.clear()
    settle()


def whole(editor, **change):
    session = editor.session
    assert session.edit('整体', lambda document, record: (document, rig.root_dragged(record, session.source_ms(), **change)))
    editor.page.undo_stack.clear()
    settle()


def pixels(image):
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width() * 4].copy()


# ---------------------------------------------------------------- tools
def test_there_is_a_colour_for_every_part():
    assert len(pieces.PART_COLOURS) == rig.COLOURS == len({QColor(colour).rgb() for colour in pieces.PART_COLOURS})


def test_importing_it_imports_nothing_of_the_puppets():
    code = ('import sys, twobyteasr.studio.puppet_canvas; '
            'print([name for name in sys.modules if name.startswith("twobyteasr.puppet")])')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert done.stdout.strip() == '[]', done.stdout + done.stderr


def test_picking_a_tool(page, editor):
    told, scene = [], page.video_compositor
    listen = editor.changed.connect(lambda: told.append(editor.tool))
    assert editor.tool == 'layer' and not editor.active and scene._crop_editing() is None
    assert editor.set_tool('chain') and editor.active and editor.tool == 'chain' and scene._crop_editing() is editor
    assert editor.set_tool('select') and editor.set_tool('select') and not editor.set_tool('nothing') and editor.tool == 'select'
    editor.stop()
    editor.stop()
    assert not editor.active and editor.tool == 'layer' and told == ['chain', 'select', 'layer']
    assert scene._crop_editing() is None
    editor.changed.disconnect(listen)


def test_the_tools_stand_on_the_picture_while_it_is_paused(page, editor):
    tools = editor.tools
    await_gui(lambda: tools.column.isVisible(), seconds=3)
    assert tools.hint.isHidden()
    assert [name for name, _cell in tools.column.cells()] == list(pieces.NAMES)
    tools.choose('select')
    assert editor.tool == 'select' and tools.hint.isVisible()
    assert tools.hint.text == '点部位选中 · 拖动摆姿势 · 双击改名 · Delete 删掉' and tools.hint.title == '选择'
    tools.choose('chain')
    assert tools.hint.text == '从根往梢拖一笔'
    tools.choose('whole')
    assert tools.hint.title == '整体'
    scene = page.video_compositor
    page.video.playback_state_changed.emit(False)
    scene._paused = False
    assert tools.column.isHidden() and tools.hint.isHidden() and scene._crop_editing() is None
    scene._paused = True
    page.video.playback_state_changed.emit(True)
    assert tools.column.isVisible() and tools.hint.isVisible() and scene._crop_editing() is editor
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    await_gui(lambda: tools.column.isHidden() and not editor.active, seconds=3)


def test_the_marks_take_the_boxs_place_and_stay_off_the_picture(page, editor):
    scene = page.video_compositor
    def rendered():
        scene._render_composition()
        picture, marks = scene._rendered_frames
        return pixels(picture), pixels(marks)
    before, box = rendered()
    assert editor.set_tool('select')
    after, marks = rendered()
    assert np.array_equal(before, after) and not np.array_equal(box, marks)
    root = handle(editor, 'c1_0')
    colour = QColor(pieces.PART_COLOURS[editor._part(HAIR).colour])
    assert scene._rendered_frames[1].pixelColor(root.toPoint()).rgb() == colour.rgb()
    editor.stop()
    assert np.array_equal(rendered()[1], box)


def test_every_word_is_translated():
    words = [entry[index] for entry in pieces.TOOLS if entry for index in (1, 3)] + [text for text in pieces.HINTS.values() if text]
    words += [*puppet_canvas.ADDED.values(), *puppet_canvas.NUMBERED.values(), *puppet_canvas.DONE.values(),
              puppet_canvas.BAKED, puppet_canvas.FIXED, puppet_canvas.OFF, puppet_canvas.UNREADABLE, pieces.WHOLE]
    for language in ('en', 'ja'):
        table = json.loads((ROOT / 'twobyteasr' / 'locales' / f'{language}.json').read_text(encoding='utf-8'))
        assert [text for text in words if not table.get(text)] == []


def test_names_under_the_glyphs_fit_their_tiles_in_every_language(page, editor, monkeypatch):
    from PySide6.QtGui import QFontMetricsF
    from twobyteasr.studio.shape_canvas_tools import ui_font
    for language in ('zh', 'en', 'ja', 'zh-Hant'):
        monkeypatch.setattr('twobyteasr.i18n.current_language', lambda language=language: language)
        letters = QFontMetricsF(ui_font(8))
        assert [name for name in pieces.NAMES if letters.horizontalAdvance(pieces.tool_name(name)) > pieces.PuppetToolColumn.WORDS] == []


# ---------------------------------------------------------------- adding
PLACES = {'plain': {}, 'moved, scaled and turned': dict(position_x=.6, position_y=.42, scale_x=1.5, scale_y=.8, rotation=35.)}


@pytest.mark.parametrize('placing', [*PLACES, 'flipped'])
def test_each_tool_adds_its_part_where_it_was_aimed(page, editor, monkeypatch, placing):
    session, scene = editor.session, page.video_compositor
    if placing == 'flipped':
        crop_space = scene.crop_space
        monkeypatch.setattr(scene, 'crop_space', lambda: (crop_space()[0], QTransform.fromScale(-1., 1.) * crop_space()[1]))
    else:
        write(page, lambda project: vars(project.video_tracks[1].clips[0].transform).update(PLACES[placing]))
        page._sync_video_compositor(0)
        settle()
    local, matrix = scene.crop_space()
    wanted = {'position': (250, 450), 'bend': (300, 800), 'fixed': (880, 880)}
    for count, (kind, (x, y)) in enumerate(wanted.items(), 1):
        share = QPointF(local.x() + (x + 250) / 1500 * local.width(), local.y() + (y + 250) / 1500 * local.height())
        assert editor.set_tool(kind)
        ready(editor)
        click(page, matrix.map(share))
        settle()
        part = session.parts()[-1]
        assert (part.kind, part.name, editor.tool) == (kind, {'position': '位置 1', 'bend': '弯曲 2', 'fixed': '固定 1'}[kind], kind)
        assert session.document()['pins'][-1]['position'] == pytest.approx([x, y], abs=.05)
        assert session.selected == part.id and page.undo_stack.count() == count
        assert page.undo_stack.undoText() == puppet_canvas.ADDED[kind]
    assert editor.said == []


def test_a_stroke_adds_a_chain_from_its_root(page, editor):
    session = editor.session
    assert editor.set_tool('chain')
    ready(editor)
    start, end = on(editor, 150, 200), on(editor, 150, 800)
    drag(page, start, end, steps=12, lift=False)
    assert editor.busy and editor.stroke is not None and page.undo_stack.count() == 0 and len(session.parts()) == 2
    settle()
    page.video_compositor._render_composition()                             # the nodes it will get are drawn
    mouse(page, UP, end)
    settle()
    chain = session.parts()[-1]
    spots = [next(pin['position'] for pin in session.document()['pins'] if pin['id'] == name) for name in chain.pins]
    assert chain.kind == 'chain' and chain.name == '摆动 2' and session.selected == chain.id and editor.tool == 'chain'
    assert spots[0] == pytest.approx([150, 200], abs=.1) and spots[-1] == pytest.approx([150, 800], abs=.1)
    assert len(spots) >= 3 and [y for _x, y in spots] == sorted(y for _x, y in spots)
    assert (page.undo_stack.count(), page.undo_stack.undoText()) == (1, '加摆动链')
    page.undo_stack.undo()
    settle()
    assert len(session.parts()) == 2 and editor.active                      # the tool stays, the step is gone
    drag(page, start, start + QPointF(4, 2))
    assert page.undo_stack.index() == 0 and editor.said == [puppet_session.REFUSALS['too_short']]


def test_numbers_go_on_where_a_name_is_taken(page, editor):
    session = editor.session
    assert editor.set_tool('fixed')
    ready(editor)
    click(page, on(editor, 100, 900))
    click(page, on(editor, 300, 900))
    assert [part.name for part in session.parts()][2:] == ['固定 1', '固定 2']
    session.select(session.parts()[2].id)
    assert key(page, Qt.Key.Key_Delete)
    click(page, on(editor, 100, 900))
    assert [part.name for part in session.parts()][2:] == ['固定 2', '固定 3']


def test_a_new_part_stands_where_it_was_aimed_on_a_posed_puppet(page, editor):
    session = editor.session
    whole(editor, x=60, y=-30, rotation=25, scale=.8)
    pose(editor, HEAD, to=(430, 350), rotation=70, scale=1.3)
    ready_for = {'position': (330, 260), 'chain': (600, 380), 'bend': (650, 820), 'fixed': (820, 700)}
    for kind, (x, y) in ready_for.items():
        assert editor.set_tool(kind)
        ready(editor)
        aim = on(editor, x, y)
        assert editor.hit(aim) is None
        if kind == 'chain':
            drag(page, aim, on(editor, x + 220, y + 60), steps=10)
        else:
            click(page, aim)
        settle()
        part = session.parts()[-1]
        assert part.kind == kind and near(handle(editor, part.pins[0]), aim), kind
        if kind == 'chain':
            assert near(handle(editor, part.pins[-1]), on(editor, x + 220, y + 60))
    assert [part.follow for part in session.parts()[2:4]] == [HEAD, HEAD] and editor.said == []


def test_a_spot_that_does_not_do_is_said(page, editor):
    assert editor.set_tool('bend')
    ready(editor)
    spot = on(editor, 520, 560)
    click(page, spot)
    assert page.undo_stack.count() == 1
    click(page, spot + QPointF(15, 0))
    assert editor.said == [puppet_session.REFUSALS['too_close']] and page.undo_stack.count() == 1
    click(page, on(editor, 1200, 1200))
    assert editor.said[1:] == [puppet_session.REFUSALS['outside']] and page.undo_stack.count() == 1


# ---------------------------------------------------------------- the picture's alpha
@pytest.fixture
def slow_alpha(monkeypatch):
    """Reading the alpha waits for ``go``; ``go.pixels`` is what it finds."""
    go = threading.Event()
    go.pixels = np.full((1000, 1000), 255, np.uint8)

    def read(_sha):
        assert go.wait(20)
        if go.pixels is None:
            raise OSError('gone')
        return go.pixels
    monkeypatch.setattr(puppet_canvas, 'read_alpha', read)
    yield go
    go.set()


def test_the_alpha_comes_from_the_puppets_picture(page, monkeypatch):
    alpha = np.zeros((1000, 1000), np.uint8)
    alpha[300:700, 300:700] = 255
    bare_clip(page, png(alpha))
    editor = made(page, monkeypatch)
    assert editor.set_tool('position')
    click(page, on(editor, 290, 500))                       # beside it: taken to the edge
    await_gui(lambda: editor.waiting is None, seconds=10)
    assert editor.session.document()['pins'][0]['position'] == pytest.approx([300.5, 500], abs=.6)
    assert editor.session.document()['meshes'][0]['generator']['threshold'] == 1
    click(page, on(editor, 100, 100))
    assert editor.said == [puppet_session.REFUSALS['outside']] and len(editor.session.parts()) == 1


def test_the_first_part_waits_for_the_alpha_and_says_so(page, monkeypatch, slow_alpha):
    bare_clip(page, _png('slow'))
    editor = made(page, monkeypatch)
    assert editor.set_tool('fixed')
    click(page, on(editor, 200, 200))
    click(page, on(editor, 400, 500))                       # the last one counts
    assert editor.waiting is not None and editor.hint() == pieces.HINTS['fixed']
    await_gui(lambda: editor.slow, seconds=5)
    assert editor.tools.hint.text == '正在读图片…' and page.undo_stack.count() == 0
    slow_alpha.set()
    await_gui(lambda: editor.waiting is None, seconds=5)
    assert editor.hint() == pieces.HINTS['fixed'] and page.undo_stack.count() == 1
    assert [pin['position'] for pin in editor.session.document()['pins']] == [pytest.approx([400, 500], abs=.05)]


@pytest.mark.parametrize('leave', ['tool', 'layer', 'escape', 'clip'])
def test_leaving_drops_a_waiting_click(page, monkeypatch, slow_alpha, leave):
    bare_clip(page, _png('slow'))
    editor = made(page, monkeypatch)
    assert editor.set_tool('fixed')
    click(page, on(editor, 400, 500))
    assert editor.waiting is not None
    if leave == 'clip':
        select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    elif leave == 'escape':
        assert key(page, Qt.Key.Key_Escape)
        assert editor.tool == 'fixed'
    else:
        assert editor.set_tool('bend' if leave == 'tool' else 'layer')
    slow_alpha.set()
    time.sleep(.05)
    settle(20)
    assert editor.waiting is None and not editor.look.isActive() and page.undo_stack.count() == 0


def test_a_waiting_click_never_lands_on_another_puppet(page, monkeypatch, slow_alpha):
    from twobyteasr.studio.puppet_commands import set_puppet_command
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    bare_clip(page, _png('slow'))
    record = puppet_session.of(page).record()
    page.undo_stack.push(media_graph_command(page.project, '第二段', lambda working: add_video_clip(
        working, 'V2', working.media_pool[0].asset_id, timeline_in_ms=5000, audio_enabled=False)))
    second = page.project.video_tracks[1].clips[1].id
    page.undo_stack.push(set_puppet_command(page.project, 'V2', second, record, '做成木偶'))
    select(page, page.project.video_tracks[1], page.project.video_tracks[1].clips[0])
    editor = editor_of(page)
    assert editor.set_tool('fixed')
    alpha, before = puppet_canvas._Alpha.of(editor.session.document()), page.undo_stack.index()
    click(page, on(editor, 400, 500))
    assert editor.waiting is not None
    with monkeypatch.context() as untold:                   # chosen, and the session does not know yet
        untold.setattr(editor.session, 'refresh', lambda: None)
        page._video_clip_selected('V2', second)
    slow_alpha.set()
    while not alpha.ready:                                  # without a turn of the event loop, where the session looks
        time.sleep(.002)
    editor._try_waiting()
    assert page.undo_stack.index() == before and editor.waiting is None and not editor.active
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert len(page.project.video_tracks[1].clips) == 1


def test_a_later_part_does_not_wait_long(page, editor, slow_alpha):
    assert editor.set_tool('fixed')
    started = time.perf_counter()
    click(page, on(editor, 200, 800))
    assert editor.waiting is not None
    await_gui(lambda: editor.waiting is None, seconds=5)
    assert .25 < time.perf_counter() - started < 3. and page.undo_stack.count() == 1 and not editor.slow


def test_a_picture_that_cannot_be_read(page, monkeypatch, slow_alpha):
    slow_alpha.pixels = None
    slow_alpha.set()
    bare_clip(page, _png('broken'))
    editor = made(page, monkeypatch)
    assert editor.set_tool('fixed')
    click(page, on(editor, 400, 500))
    await_gui(lambda: editor.waiting is None, seconds=5)
    assert editor.said == [puppet_canvas.UNREADABLE] and page.undo_stack.count() == 0


# ---------------------------------------------------------------- posing
@pytest.mark.parametrize('posed', [False, True])
def test_a_dragged_handle_lands_under_the_pointer_in_one_step(page, editor, posed):
    session = editor.session
    assert session.edit('加', lambda document, record: (rig.add_pin(document, 'position', (350, 450), name='手')[0], record))
    hand = session.parts()[-1]
    if posed:
        whole(editor, x=40, y=20, rotation=-30, scale=1.2)
        pose(editor, HEAD, to=(600, 330), rotation=50, scale=.9)
    page.undo_stack.clear()
    assert editor.set_tool('select') and hand.follow == HEAD
    for part, name in ((HEAD, '头'), (hand.id, '手')):
        pin, before = pin_of(editor, part), copy.deepcopy(effects_now(page))
        start = handle(editor, pin)
        end, held = start + QPointF(41, -23), QPointF(3, 2)
        drag(page, start + held, end + held)
        assert near(handle(editor, pin), end) and session.selected == part
        assert (page.undo_stack.count(), page.undo_stack.undoText()) == (1, f'移动「{name}」')
        assert not page._video_effects_preview_overrides
        page.undo_stack.undo()
        settle()
        assert effects_now(page) == before and near(handle(editor, pin), start)
        page.undo_stack.clear()


def test_a_chain_goes_whole_by_its_root_or_line_and_a_node_alone(page, editor):
    pins = editor._part(HAIR).pins
    assert editor.set_tool('select')

    def places():
        return [handle(editor, pin) for pin in pins]
    before, by = places(), QPointF(-30, 17)
    line = (before[0] + before[1]) / 2
    for start in (before[0], line):
        drag(page, start, start + by)
        assert all(near(now, then + by) for now, then in zip(places(), before))
        assert page.undo_stack.undoText() == '移动「头发」'
        page.undo_stack.undo()
        settle()
    drag(page, before[-1], before[-1] + by)
    after = places()
    assert near(after[-1], before[-1] + by) and all(near(now, then) for now, then in zip(after[:-1], before))


def test_previews_come_once_per_frame_with_the_latest_place(page, editor):
    assert editor.set_tool('select')
    start = handle(editor, 'q0')
    mouse(page, DOWN, start)
    for step in range(1, 200):
        mouse(page, MOVE, start + QPointF(step / 4, 0))
    assert len(editor.seen) <= 1
    await_gui(lambda: editor.seen, seconds=3)
    for _turn in range(10):
        settle()
        time.sleep(.005)
    seen = len(editor.seen)
    assert seen <= 4 and near(handle(editor, 'q0'), start + QPointF(199 / 4, 0))
    mouse(page, UP, start + QPointF(199 / 4, 0))
    assert page.undo_stack.count() == 1


def around(middle, radius, degrees):
    return middle + QPointF(math.cos(math.radians(degrees)), math.sin(math.radians(degrees))) * radius


def swing(page, editor, pin, by, modifiers=Qt.KeyboardModifier.NoModifier, hold=False):
    """Take the dot of a ring round its middle by ``by`` canvas degrees, in steps of 10."""
    space = editor._space()
    x, y = editor._handles()[pin or 'root'][:2]
    dot = editor._ring(space, pin)[2]
    at = space.layer(dot.x(), dot.y())
    start, reach = math.degrees(math.atan2(at[1] - y, at[0] - x)), math.dist(at, (x, y))

    def spot(degrees):
        return space.point(x + reach * math.cos(math.radians(start + degrees)), y + reach * math.sin(math.radians(start + degrees)))
    mouse(page, DOWN, dot, modifiers)
    assert editor.drag.hit.what == 'turn'
    steps = math.ceil(abs(by) / 10)
    for step in range(1, steps + 1):
        mouse(page, MOVE, spot(by * step / steps), modifiers)
    if not hold:
        mouse(page, UP, spot(by), modifiers)
        settle()


@pytest.mark.parametrize('by', [30., 250., -400.])
def test_the_dot_turns_and_goes_on_past_half_a_turn(page, editor, by):
    whole(editor, rotation=20)
    assert editor.set_tool('select')
    click(page, handle(editor, 'q0'))
    assert page.undo_stack.count() == 0 and editor.session.selected == HEAD
    own = rig.own_values(editor.session.document(), editor.session.record(), 'q0', 0)['rotation']
    swing(page, editor, 'q0', by)
    now = rig.own_values(editor.session.document(), editor.session.record(), 'q0', 0)
    assert now['rotation'] - own == pytest.approx(by, abs=.01) and now['scale'] == 1.
    assert (page.undo_stack.count(), page.undo_stack.undoText()) == (1, '转动「头」')


def test_shift_turns_in_steps(page, editor):
    whole(editor, rotation=7)
    assert editor.set_tool('select')
    click(page, handle(editor, 'q0'))
    swing(page, editor, 'q0', 52, SHIFT)
    assert rig.own_values(editor.session.document(), editor.session.record(), 'q0', 0)['rotation'] == pytest.approx(45)
    assert editor.tools.hint.isVisible()


def test_the_square_scales(page, editor):
    assert editor.set_tool('select')
    click(page, handle(editor, 'q0'))

    def own():
        return rig.own_values(editor.session.document(), editor.session.record(), 'q0', 0)['scale']
    for grown, total in ((1.5, 1.5), (.5, .75), (40., 4.)):
        middle, radius, _dot, square = editor._ring(editor._space(), 'q0')
        assert radius == pytest.approx(puppet_canvas.RING * own())
        drag(page, square, middle + (square - middle) * grown)
        assert own() == pytest.approx(total, rel=.01) and page.undo_stack.undoText() == '缩放「头」'
    assert page.undo_stack.count() == 3


def test_the_whole_puppet_moves_turns_and_scales(page, editor):
    session = editor.session
    assert editor.set_tool('whole')
    start = handle(editor, 'root')
    assert near(start, on(editor, 500, 500))
    end = start + QPointF(35, -20)
    drag(page, start, end)
    assert near(handle(editor, 'root'), end) and page.undo_stack.undoText() == '移动「整体」'
    moved = editor._handles()['root'][:2]
    swing(page, editor, None, -200)
    assert session.record()['keys']['root.rotation'] == [[0, pytest.approx(-200, abs=.01), 'linear']]
    middle, _radius, _dot, square = editor._ring(editor._space(), None)
    drag(page, square, middle + (square - middle) * 1.25)
    assert session.record()['keys']['root.scale'][0][1] == pytest.approx(1.25, rel=.01)
    assert page.undo_stack.count() == 3 and editor._handles()['root'][:2] == moved
    assert set(session.record()['keys']) == {'pin:q0.rotation', 'root.x', 'root.y', 'root.rotation', 'root.scale'}
    drag(page, handle(editor, 'q0'), handle(editor, 'q0') + QPointF(20, 20))        # parts are still at hand
    assert page.undo_stack.undoText() == '移动「头」'


def test_a_press_that_does_not_move_writes_nothing(page, editor):
    assert editor.set_tool('bend')
    for pin in ('q0', 'c1_0', 'c1_1'):
        spot = handle(editor, pin)
        mouse(page, DOWN, spot)
        mouse(page, MOVE, spot + QPointF(1, 1))
        mouse(page, UP, spot + QPointF(1, 1))
    assert page.undo_stack.count() == 0 and editor.session.selected == HAIR and editor.seen == []
    assert editor.set_tool('select')
    click(page, on(editor, 60, 950))                        # nothing there: nothing chosen
    assert editor.session.selected is None and page.undo_stack.count() == 0


def test_a_baked_chain_and_a_part_that_is_off_are_chosen_and_not_moved(page, editor):
    session = editor.session
    assert session.edit('烘焙', lambda document, record: (document, dict(record, baked=['c1'])))
    assert session.edit('关', lambda document, record: (rig.switched(document, HEAD, True), record))
    page.undo_stack.clear()
    assert editor.set_tool('select') and not session.parts()[0].baked and session.parts()[0].off
    for part, pin, why in ((HAIR, 'c1_0', puppet_canvas.BAKED), (HEAD, 'q0', puppet_canvas.OFF)):
        start = handle(editor, pin)
        drag(page, start, start + QPointF(40, 0), steps=8)
        assert session.selected == part and editor.said.pop() == why and editor.said == []
        assert near(handle(editor, pin), start)
    assert page.undo_stack.count() == 0 and editor.seen == [] and editor._rings() == []


def test_a_fixed_pin_does_not_move(page, editor):
    session = editor.session
    assert session.edit('加', lambda document, record: (rig.add_pin(document, 'fixed', (200, 800), name='脚')[0], record))
    assert editor.set_tool('select')
    start = handle(editor, 'q2')
    drag(page, start, start + QPointF(40, 0))
    assert editor.said == [puppet_canvas.FIXED] and page.undo_stack.count() == 1


def test_a_drag_is_keyed_at_the_moment_it_began(page, editor):
    page.timeline.playhead_ms = 400
    editor.session.refresh()
    assert editor.set_tool('select')
    start = handle(editor, 'q0')
    drag(page, start, start + QPointF(30, 0), lift=False)
    page.timeline.playhead_ms = 800                         # the timeline tells nobody: the drag is kept, at its time
    editor.session.refresh()
    assert not editor.busy and page.undo_stack.count() == 1
    assert [row[0] for row in editor.session.record()['keys']['pin:q0.x']] == [400]
    mouse(page, UP, start + QPointF(60, 0))
    assert page.undo_stack.count() == 1


# ---------------------------------------------------------------- what interrupts
@pytest.mark.parametrize('how', ['escape', 'undo', 'tool', 'clip', 'history'])
def test_a_drag_is_put_back(page, editor, how):
    session = editor.session
    pose(editor, HEAD, rotation=10)
    assert session.edit('转', lambda document, record: (document, rig.dragged(document, record, HEAD, 0, rotation=20)))
    before = copy.deepcopy(effects_now(page))
    assert editor.set_tool('select')
    start = handle(editor, 'q0')
    drag(page, start, start + QPointF(50, 10), lift=False)
    await_gui(lambda: page._video_effects_preview_overrides, seconds=3)
    if how == 'escape':
        assert key(page, Qt.Key.Key_Escape)
    elif how == 'undo':
        assert key(page, Qt.Key.Key_Z, CONTROL)
    elif how == 'tool':
        assert editor.set_tool('bend')
    elif how == 'clip':
        select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
        await_gui(lambda: not editor.active, seconds=3)
    else:
        page.undo_stack.undo()
        settle()
        page.undo_stack.redo()
    mouse(page, MOVE, start + QPointF(70, 10))
    mouse(page, UP, start + QPointF(70, 10))
    settle()
    assert effects_now(page) == before and not editor.busy and not page._video_effects_preview_overrides
    assert (page.undo_stack.count(), page.undo_stack.index()) == (1, 1)


def test_a_drag_is_kept_when_the_film_starts_or_the_window_goes(page, editor):
    from PySide6.QtWidgets import QApplication
    scene = page.video_compositor
    assert editor.set_tool('select')
    start = handle(editor, 'q0')
    drag(page, start, start + QPointF(30, 0), lift=False)
    QApplication.sendEvent(scene, QEvent(QEvent.Type.WindowDeactivate))
    settle()
    assert not editor.busy and page.undo_stack.count() == 1 and near(handle(editor, 'q0'), start + QPointF(30, 0))
    start = handle(editor, 'q0')
    drag(page, start, start + QPointF(0, 25), lift=False)
    page.video.playback_state_changed.emit(False)
    assert not editor.busy and page.undo_stack.count() == 2 and near(handle(editor, 'q0'), start + QPointF(0, 25))
    page.video.playback_state_changed.emit(True)
    assert editor.set_tool('chain')
    drag(page, on(editor, 100, 200), on(editor, 100, 800), lift=False)
    page.video.playback_state_changed.emit(False)
    assert not editor.busy and page.undo_stack.count() == 2             # half a stroke is no chain
    page.video.playback_state_changed.emit(True)


def test_a_locked_track_and_a_lost_document(page, editor, monkeypatch):
    session = editor.session
    assert editor.set_tool('select')
    write(page, lambda project: setattr(project.video_tracks[1], 'locked', True))
    session.refresh()
    assert not editor.active and not editor.set_tool('select')
    write(page, lambda project: setattr(project.video_tracks[1], 'locked', False))
    session.refresh()
    monkeypatch.setattr(session, 'document', lambda: None)
    assert not editor.set_tool('select') and not editor.active and store.PROJECT_FOLDER in editor.said[-1]


def test_the_crop_editor_comes_first(page, editor, monkeypatch):
    assert editor.set_tool('select')
    monkeypatch.setattr(type(editor), 'blocked', lambda self: True)
    assert page.video_compositor._crop_editing() is None
    settle()
    assert not editor.active and not editor.set_tool('select')


# ---------------------------------------------------------------- keys
def test_keys_pick_the_tools(page, editor):
    from PySide6.QtGui import QKeyEvent

    def claims(code, modifiers=Qt.KeyboardModifier.NoModifier):
        return editor.claims_key(QKeyEvent(QEvent.Type.KeyPress, code, modifiers))
    assert editor.set_tool('select')
    for code, name in ((Qt.Key.Key_S, 'chain'), (Qt.Key.Key_P, 'position'), (Qt.Key.Key_B, 'bend'), (Qt.Key.Key_F, 'fixed'),
                       (Qt.Key.Key_A, 'whole'), (Qt.Key.Key_V, 'select')):
        assert key(page, code) and editor.tool == name
        assert not claims(code, CONTROL) and not claims(code, SHIFT) and not claims(code, Qt.KeyboardModifier.AltModifier)
    assert not claims(Qt.Key.Key_Space) and not claims(Qt.Key.Key_Z, CONTROL) and not claims(Qt.Key.Key_Return)
    for entry in pieces.TOOLS:
        if entry and entry[2]:
            assert f'（{entry[2]}）' in entry[3]
    editor.session.select(HEAD)
    assert key(page, Qt.Key.Key_Escape) and editor.session.selected is None and editor.active
    assert key(page, Qt.Key.Key_Escape) and not editor.active


def test_delete_takes_the_part_and_never_the_clip(page, editor):
    session, colours = editor.session, {part.id: part.colour for part in editor.session.parts()}
    assert editor.set_tool('select')
    assert key(page, Qt.Key.Key_Delete) and page.undo_stack.count() == 0 and len(page.project.video_tracks[1].clips) == 1
    session.select(HEAD)
    assert key(page, Qt.Key.Key_Backspace)
    assert [part.id for part in session.parts()] == [HAIR] and session.selected is None
    assert (page.undo_stack.count(), page.undo_stack.undoText()) == (1, '删掉「头」')
    assert session.parts()[0].colour == colours[HAIR] and not any('q0' in channel for channel in session.record().get('keys', {}))
    page.undo_stack.undo()
    settle()
    assert {part.id: part.colour for part in session.parts()} == colours


def test_a_double_click_asks_for_a_name(page, editor):
    asked = []
    listen = editor.rename_asked.connect(asked.append)
    assert editor.set_tool('select')
    double(page, handle(editor, 'q0'))
    double(page, (handle(editor, 'c1_0') + handle(editor, 'c1_1')) / 2)
    double(page, on(editor, 60, 950))
    editor.rename_asked.disconnect(listen)
    assert asked == [HEAD, HAIR] and page.undo_stack.count() == 0


def test_a_name_shows_for_the_chosen_part_and_the_one_under_the_pointer(page, editor, monkeypatch):
    named = []
    tag = puppet_canvas.paint_tag
    monkeypatch.setattr(puppet_canvas, 'paint_tag', lambda painter, name, *rest: (named.append(name), tag(painter, name, *rest)))

    def names():
        named.clear()
        page.video_compositor._render_composition()
        return named
    assert editor.set_tool('select') and names() == []
    mouse(page, MOVE, handle(editor, 'q0'))
    assert names() == ['头']
    editor.session.select(HAIR)
    assert names() == ['头', '头发']
    mouse(page, MOVE, on(editor, 60, 950))
    assert names() == ['头发']
