"""The 3D handle on the monitor: where it stands, what a click grabs, what a drag asks for and writes."""
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import gpu_scene, space_gizmo
from twobyteasr.playback.space_gizmo import MOVE, TURN, Hit
from twobyteasr.studio import space_ui
from twobyteasr.timeline import layer3d, space_commands, space_math

from .studio_layers import planted, studio

SIZE = (640, 360)


@pytest.fixture(autouse=True)
def application():
    return QApplication.instance() or QApplication([])


def default_view():
    """The default camera's matrix for a 640 x 360 frame, as the engine reports it."""
    from twobyteasr.playback import gpu_engine
    scene = gpu_scene.Scene(*SIZE)
    return gpu_engine.module().describe_scene(scene.to_json() if hasattr(scene, 'to_json') else scene)['view_projection']


@pytest.fixture(scope='module')
def view():
    try:
        return default_view()
    except Exception as error:      # noqa: BLE001 - no adapter on this machine
        pytest.skip(f'no GPU engine: {error}')


def test_the_handle_stands_where_the_layer_is_seen(view):
    middle = space_gizmo.shape(view, (320., 180., 0.), SIZE)
    assert middle.centre == pytest.approx((320., 180.), abs=.01)
    (x_dir, x_scale), (y_dir, y_scale), (z_dir, z_scale) = middle.arrows
    assert x_dir == pytest.approx((1., 0.), abs=1e-6) and y_dir == pytest.approx((0., 1.), abs=1e-6)
    assert x_scale == pytest.approx(1., rel=1e-3) and y_scale == pytest.approx(1., rel=1e-3)
    assert z_dir == space_gizmo.AWAY and z_scale == pytest.approx(.5, rel=1e-3)     # Z seen end on: drawn slanting away
    nearer = space_gizmo.shape(view, (320., 180., -180.), SIZE)
    assert nearer.arrows[0][1] > 1.2                                                # nearer is bigger on screen
    side = space_gizmo.shape(view, (80., 180., 0.), SIZE)
    assert side.centre[0] == pytest.approx(80., abs=.01)
    assert side.arrows[2][0][0] > .9                                                # further away: towards the middle
    assert space_gizmo.shape(view, (320., 180., -5000.), SIZE) is None              # behind the camera


def test_a_camera_has_a_plain_handle():
    handle = space_gizmo.shape(None, (320., 180.), SIZE)
    assert handle.centre == (320., 180.) and [scale for _direction, scale in handle.arrows] == [1., 1., 1.]


def test_what_a_click_grabs():
    handle = space_gizmo.shape(None, (300., 200.), SIZE)
    at = lambda x, y: space_gizmo.hit_test(handle, QPointF(300+x, 200+y))        # noqa: E731
    assert at(70, 1) == Hit(MOVE, 'x') and at(-2, 60) == Hit(MOVE, 'y') and at(45, -45) == Hit(MOVE, 'z')
    assert at(-space_gizmo.RING*space_gizmo.ROUND, 0) == Hit(TURN, 'z')           # the round ring, away from the arrows
    assert at(-space_gizmo.RING, 0) == Hit(TURN, 'y') and at(0, space_gizmo.RING+2) == Hit(MOVE, 'y')
    assert at(-space_gizmo.RING*space_gizmo.FLAT, 0) == Hit(TURN, 'x')            # the tall ring's side
    assert at(0, -space_gizmo.RING*space_gizmo.FLAT) == Hit(TURN, 'y')            # the flat ring's top
    assert at(0, 0) is None and at(-150, -90) is None and at(-30, -25) is None
    assert space_gizmo.cursor_for(None) is None and space_gizmo.cursor_for(Hit(MOVE, 'x')) is not None


def test_what_a_drag_asks_for(view):
    handle = space_gizmo.shape(view, (320., 180., -180.), SIZE)
    start = QPointF(400, 180)
    scale = handle.arrows[0][1]
    assert space_gizmo.drag(Hit(MOVE, 'x'), handle, start, QPointF(400+50*scale, 230)) == pytest.approx(50.)
    assert space_gizmo.drag(Hit(MOVE, 'y'), handle, start, QPointF(450, 180-20*scale)) == pytest.approx(-20.)
    assert space_gizmo.drag(Hit(MOVE, 'z'), handle, start, QPointF(410, 170)) > 0          # along the arrow: further away
    assert space_gizmo.drag(Hit(TURN, 'z'), handle, QPointF(380, 180), QPointF(320, 240)) == pytest.approx(90.)       # clockwise
    assert space_gizmo.drag(Hit(TURN, 'z'), handle, QPointF(380, 180), QPointF(321, 239), shift=True) == 90.
    # The near side of the ring follows the hand: dragged right, the right edge goes further away.
    right = space_gizmo.drag(Hit(TURN, 'y'), handle, start, QPointF(440, 180))
    assert right == pytest.approx(-20.) and space_math.point(space_math.rotation_y(right), 1, 0, 0)[2] > 0
    up = space_gizmo.drag(Hit(TURN, 'x'), handle, start, QPointF(400, 150))
    assert up == pytest.approx(-15.) and space_math.point(space_math.rotation_x(up), 0, -1, 0)[2] > 0


def test_it_paints_three_colours_and_marks_the_part_in_hand():
    handle = space_gizmo.shape(None, (150., 110.), (300, 220))

    def painted(hot=None):
        image = QImage(300, 220, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        space_gizmo.paint(painter, handle, hot)
        painter.end()
        return image
    plain = painted()
    tip = lambda axis: plain.pixelColor(handle.tip(axis, space_gizmo.ARROW-5).toPoint())   # noqa: E731
    assert tip('x').red() > 200 > tip('x').blue() and tip('y').green() > 180 > tip('y').red() and tip('z').blue() > 200
    assert plain.pixelColor(10, 10).alpha() == 0
    assert painted(Hit(MOVE, 'z')) != plain and painted(Hit(TURN, 'x')) != plain


# ---- on the page

@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        yield page


def stored(page, clip_id):
    return layer3d.cleaned(space_commands.place(page.project, clip_id)[1].effects[layer3d.KEY])


def test_a_dragged_depth_is_previewed_then_written_as_one_step(page):
    clip = page.project.video_tracks[0].clips[0]
    page.undo_stack.push(space_commands.set_layer_3d(page.project, clip.id, True))
    track, count = page.project.video_tracks[0].id, page.undo_stack.count()
    drawn = []
    page.video_compositor.retransform = lambda layers: drawn.append(layers) or True
    space_ui.preview_space(page, track, clip.id, dict(position_z=.25))
    assert page._video_effects_preview_overrides[clip.id][layer3d.KEY]['position_z'] == .25
    assert stored(page, clip.id)['position_z'] == 0. and page.undo_stack.count() == count      # nothing written yet
    shown = next(layer for layer in drawn[-1] if layer['clip_id'] == clip.id)
    assert shown['effects'][layer3d.KEY]['position_z'] == .25
    space_ui.commit_space(page, track, clip.id, dict(position_z=.25))
    assert stored(page, clip.id)['position_z'] == .25 and page.undo_stack.count() == count+1
    assert clip.id not in page._video_effects_preview_overrides
    page.undo_stack.undo()
    assert stored(page, clip.id)['position_z'] == 0.


def test_a_keyed_value_gets_its_key_at_the_playhead(page):
    clip = page.project.video_tracks[0].clips[0]
    page.undo_stack.push(space_commands.set_layer_3d(page.project, clip.id, True))
    page.undo_stack.push(space_commands.key_layer(page.project, clip.id, 'rotation_y', 0., 0.))
    page.timeline.playhead_ms = 600
    track = page.project.video_tracks[0].id
    space_ui.preview_space(page, track, clip.id, dict(rotation_y=30.))
    live = page._video_effects_preview_overrides[clip.id][layer3d.KEY]
    assert live['keys']['rotation_y'] == [[0., 0., 'linear'], [600., 30., 'linear']]
    space_ui.commit_space(page, track, clip.id, dict(rotation_y=30.))
    assert stored(page, clip.id)['keys']['rotation_y'] == [[0., 0., 'linear'], [600., 30., 'linear']]
    assert stored(page, clip.id)['rotation_y'] == 0.


def test_a_locked_track_refuses_and_says_so(page):
    clip = page.project.video_tracks[0].clips[0]
    page.undo_stack.push(space_commands.set_layer_3d(page.project, clip.id, True))
    page.project.video_tracks[0].locked = True
    count = page.undo_stack.count()
    space_ui.commit_space(page, page.project.video_tracks[0].id, clip.id, dict(position_z=.5))
    assert page.undo_stack.count() == count and stored(page, clip.id)['position_z'] == 0.
    assert page.save_state.text()
    planted(page)


def test_the_monitor_shows_the_handle_and_sends_what_was_dragged(page, monkeypatch):
    """The compositor with a handle in place: arrows and rings reach the right signal."""
    scene = page.video_compositor
    scene.resize(640, 360)
    layer = dict(track_id='t', clip_id='c', transform={'position_x': .5, 'position_y': .5, 'rotation': 0.,
                                                       layer3d.SPACE: dict(z=.1, rx=0., ry=5., q=space_math.NO_TURN)})
    monkeypatch.setattr(scene, '_selected_layer', lambda: layer)
    monkeypatch.setattr(scene, 'grabMouse', lambda: None)
    monkeypatch.setattr(scene, 'releaseMouse', lambda: None)
    scene._interaction_enabled, scene._drag = True, None
    scene._space_handle = handle = space_gizmo.shape(None, (320., 180.), (640, 360))
    assert scene._selected_frame() == (None, None)                    # the flat box is not offered for a 3D layer
    previews, commits, flats = [], [], []
    scene.space_preview.connect(lambda *args: previews.append(args))
    scene.space_committed.connect(lambda *args: commits.append(args))
    scene.transform_committed.connect(lambda *args: flats.append(args))

    def pull(start, end):
        scene._space_handle = handle
        assert scene._space_press(QPointF(*start))
        scene._space_move(QPointF(*end), False)
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        scene.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(*end), QPointF(*end),
                                            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

    z = handle.tip('z', 60.)
    pull((z.x(), z.y()), (z.x()+36*space_gizmo.AWAY[0], z.y()+36*space_gizmo.AWAY[1]))      # 36 px along Z: a tenth of the height
    assert commits[-1] == ('t', 'c', {'position_z': pytest.approx(.2)}) and previews[-1][2] == commits[-1][2]
    pull((320, 180-space_gizmo.RING*space_gizmo.FLAT), (340, 180-space_gizmo.RING*space_gizmo.FLAT))    # the flat ring
    # 2026-12-10: a ring turns 方向 (the old Y 旋转 went 5° -> -5°: the same -10° about Y, after 方向).
    assert set(commits[-1][2]) == {'orientation'}
    assert commits[-1][2]['orientation'] == pytest.approx(list(space_math.from_euler(0., -10., 0.)))
    assert not flats
    x = handle.tip('x', 60.)
    pull((x.x(), x.y()), (x.x()+64, x.y()))                                                  # X: an ordinary position
    assert len(commits) == 2 and flats[-1][:2] == ('t', 'c') and flats[-1][2]['position_x'] == pytest.approx(.6)
    assert layer3d.SPACE not in flats[-1][2]
    assert scene._drag is None and scene._space_hot is None
    # The picture itself, away from the handle: slid across like a flat layer; outside it, nothing.
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPolygonF
    scene._selected_clip_id = 'c'
    scene._layer_polygons['c'] = QPolygonF(QRectF(100, 40, 440, 280))
    layer['transform'] = dict(layer['transform'], position_x=.5)
    pull((140, 300), (172, 264))
    assert flats[-1][2]['position_x'] == pytest.approx(.55) and flats[-1][2]['position_y'] == pytest.approx(.4)
    scene._space_handle = handle
    assert not scene._space_press(QPointF(20, 20)) and len(commits) == 2
