"""The monitor's Top / Front / Custom views: what the composer leaves for them and what they draw."""
import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback import space_composer
from twobyteasr.studio import space_views
from twobyteasr.timeline import space_commands

from .studio_layers import studio
from .test_space_composer import HEIGHT, WIDTH, composed, engine, layer, picture     # noqa: F401 - engine is a fixture

RECT = QRectF(0, 0, 400, 300)


@pytest.fixture(autouse=True)
def application():
    return QApplication.instance() or QApplication([])      # drawing text without one ends the process


@pytest.fixture
def watching():
    space_composer.watch(True)
    yield
    space_composer.watch(False)


def scene_of(layers):
    composed(layers, composer=space_composer.Composer('preview'))
    found = space_composer.latest()
    assert found is not None
    return found[1]


def drawn(kind, scene, **options):
    image = QImage(400, 300, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    space_views.paint_scene(painter, RECT, kind, scene, size=(WIDTH, HEIGHT), **options)
    painter.end()
    return image


def reddish(image):
    """Where the picture is clearly red: (left, top, right, bottom) of those pixels, or None."""
    found = [(x, y) for y in range(0, image.height(), 2) for x in range(0, image.width(), 2)
             if (colour := image.pixelColor(x, y)).red() > 150 and colour.green() < 90 and colour.blue() < 90]
    if not found:
        return None
    return (min(x for x, _ in found), min(y for _, y in found), max(x for x, _ in found), max(y for _, y in found))


def test_nothing_is_remembered_until_someone_watches(engine):
    space_composer.watch(False)
    composed([layer('a', picture(64, 64, (200, 30, 30)), space=dict(position_z=.2))], composer=space_composer.Composer('preview'))
    assert space_composer.latest() is None


def test_only_the_previews_frames_are_remembered(engine, watching):
    composed([layer('a', picture(64, 64, (200, 30, 30)), space=dict(position_z=.2))], composer=space_composer.Composer('export'))
    assert space_composer.latest() is None
    composed([layer('a', picture(64, 64, (200, 30, 30)), space=dict(position_z=.2))], composer=space_composer.Composer('playback'))
    assert space_composer.latest()[0] == 1


def test_the_scene_holds_each_3d_layer_where_it_stands(engine, watching):
    under = layer('under', picture(WIDTH, HEIGHT, (20, 20, 20)))
    near = layer('near', picture(64, 64, (200, 30, 30)), space=dict(position_z=-.5), position_x=.25)
    far = layer('far', picture(64, 64, (30, 30, 200)), space=dict(position_z=.5, rotation_y=90.))
    scene = scene_of([under, near, far])
    assert scene['size'] == (WIDTH, HEIGHT) and not scene['camera'] and scene['point_of_interest'] is None
    assert scene['base'] is not None and len(scene['view_projection']) == 16
    cards = {identity: (corners, image, opacity) for identity, corners, image, opacity in scene['cards']}
    assert set(cards) == {'near', 'far'}
    corners = cards['near'][0]
    assert all(corner[2] == pytest.approx(-.5*HEIGHT) for corner in corners)
    assert sum(corner[0] for corner in corners)/4 == pytest.approx(.25*WIDTH)
    turned = cards['far'][0]                    # turned a quarter about Y: it has no width left, only depth
    assert max(corner[0] for corner in turned)-min(corner[0] for corner in turned) == pytest.approx(0, abs=1e-6)
    assert max(corner[2] for corner in turned)-min(corner[2] for corner in turned) == pytest.approx(HEIGHT, rel=.01)    # fitted to the canvas
    assert cards['near'][1].width() == 64 and not cards['near'][1].isNull()


def test_the_default_camera_is_drawn_where_it_stands(engine, watching):
    scene = scene_of([layer('a', picture(64, 64, (200, 30, 30)), space=dict(position_z=.2))])
    eye, seen = space_views.camera_shape(scene['view_projection'], scene['size'])
    assert eye == pytest.approx((WIDTH/2, HEIGHT/2, -WIDTH*50/36), rel=1e-4)
    assert seen[0] == pytest.approx((0, 0, 0), abs=.5) and seen[2] == pytest.approx((WIDTH, HEIGHT, 0), abs=.5)
    assert space_views.camera_shape([0.]*16, scene['size']) is None


def test_top_shows_depth_and_front_shows_the_canvas_flat(engine, watching):
    red = picture(96, 96, (220, 20, 20))
    small = dict(scale_x=.3, scale_y=.3)
    left_near = scene_of([layer('a', red, space=dict(position_z=-.4), position_x=.25, **small)])
    right_far = scene_of([layer('a', red, space=dict(position_z=.4), position_x=.75, **small)])
    # Front: no perspective, so depth changes nothing and the side is the layer's side.
    near_box, far_box = reddish(drawn('front', left_near)), reddish(drawn('front', right_far))
    assert near_box[2] < 200 < far_box[0]
    assert near_box[2]-near_box[0] == pytest.approx(far_box[2]-far_box[0], abs=3)
    # Top: the layer is seen edge on (a line), nearer is lower.
    top_near, top_far = drawn('top', left_near), drawn('top', right_far)
    project = space_views.Projection('top', (WIDTH, HEIGHT), RECT)
    assert project((0, 0, -.4*HEIGHT))[1] > project((0, 0, 0))[1] > project((0, 0, .4*HEIGHT))[1]
    assert top_near != top_far and reddish(top_near) is None          # edge on: an outline, not a red picture


def test_custom_turns_and_zooms(engine, watching):
    scene = scene_of([layer('a', picture(96, 96, (220, 20, 20)), space=dict(position_z=-.3))])
    plain = reddish(drawn('custom', scene))
    assert plain is not None
    closer = reddish(drawn('custom', scene, zoom=2.))
    assert closer[2]-closer[0] > 1.6*(plain[2]-plain[0])
    assert drawn('custom', scene, yaw=40.) != drawn('custom', scene, yaw=-40.)
    project = space_views.Projection('custom', (WIDTH, HEIGHT), RECT)
    assert project((WIDTH/2, HEIGHT/2, -10*WIDTH)) is None              # behind the viewer
    assert drawn('custom', None) == drawn('custom', None) and reddish(drawn('custom', None)) is None


def test_the_chosen_layer_is_outlined(engine, watching):
    scene = scene_of([layer('a', picture(96, 96, (220, 20, 20)), space=dict(position_z=-.3))])
    assert drawn('front', scene, selected='a') != drawn('front', scene, selected='')


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        yield page
    space_composer.watch(False)


def test_the_grid_opens_two_and_four_views_and_closes_again(page):
    grid, button = page.space_views, page.space_views_button
    assert grid.count == 1 and not any(view.isVisible() for view in grid.views.values()) and not grid.switch.isVisible()
    assert page.video_overlay_host.parentWidget() is grid
    whole = page.video_overlay_host.width()
    button.click()
    QApplication.processEvents()
    assert grid.count == 2 and button.isChecked() and space_composer._watching
    assert grid.views['top'].isVisible() and not grid.views['front'].isVisible() and grid.switch.isVisible()
    assert page.video_overlay_host.width() < .6*whole
    grid.switch.buttons[4].click()
    QApplication.processEvents()
    assert grid.count == 4 and all(view.isVisible() for view in grid.views.values())
    assert grid.views['custom'].y() > grid.views['top'].y() and grid.views['front'].x() < grid.views['custom'].x()
    grid.switch.buttons[1].click()
    QApplication.processEvents()
    assert grid.count == 1 and not button.isChecked() and not space_composer._watching
    assert page.video_overlay_host.width() == whole
    button.click()
    assert grid.count == 4                                              # back to what was last used


def test_the_views_follow_the_playhead_and_the_selection(page, monkeypatch):
    grid = page.space_views
    clip = page.project.video_tracks[0].clips[0]
    grid.set_count(2)
    assert grid.scene_now() is None                                    # no 3D layer: an empty canvas
    page.undo_stack.push(space_commands.set_layer_3d(page.project, clip.id, True))
    scene = dict(size=(480, 270), cards=[], base=None, view_projection=None, camera=False, point_of_interest=None)
    monkeypatch.setattr(space_composer, 'latest', lambda: (7, scene))
    shown = []
    monkeypatch.setattr(grid.views['top'], 'show_scene', lambda *args: shown.append(args))
    grid.refresh()
    grid.refresh()                                                      # nothing new: nothing repainted
    assert len(shown) == 1 and shown[0][0] is scene
    page._video_clip_selected(page.project.video_tracks[0].id, clip.id)
    grid.refresh()
    assert len(shown) == 2 and shown[1][1] == clip.id
    page.timeline.playhead_ms = clip.timeline_out_ms+500               # past the clip: nothing in space
    grid.refresh()
    assert shown[-1][0] is None


def test_dragging_and_the_wheel_move_a_view():
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    host = QWidget()
    view = space_views.SceneView('custom', host)
    view.resize(300, 200)
    host.show()
    QTest.mousePress(view, Qt.LeftButton, pos=QPoint(100, 100))
    QTest.mouseMove(view, QPoint(160, 120))
    QTest.mouseRelease(view, Qt.LeftButton, pos=QPoint(160, 120))
    assert view.yaw != space_views._START['yaw'] and view.pitch != space_views._START['pitch'] and view.pan == (0., 0.)
    QTest.mouseDClick(view, Qt.LeftButton, pos=QPoint(100, 100))
    assert view.yaw == space_views._START['yaw'] and view.zoom == 1.
    top = space_views.SceneView('top', host)
    top.resize(300, 200)
    top.show()
    QTest.mousePress(top, Qt.LeftButton, pos=QPoint(100, 100))
    QTest.mouseMove(top, QPoint(130, 110))
    QTest.mouseRelease(top, Qt.LeftButton, pos=QPoint(130, 110))
    assert top.pan == (30., 10.) and top.yaw == space_views._START['yaw']
    host.close()
