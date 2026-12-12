"""Dragging on the canvas: a child follows the pointer whatever its parent does, children follow a dragged parent."""
import math
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.timeline import parenting

from .layer_parity import SIZE, clip, decoded, graph_of, preview_layers, write_movie
from .studio_layers import add_adjustment, select, studio
from .test_parenting_render import hang, small


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('drag')/'film.mkv')


def scene_of(graph, selected):
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    QApplication.instance() or QApplication([])
    layers = preview_layers(graph, 0)
    scene = VideoCompositionScene()
    scene.resize(*SIZE)
    scene._layers, scene._composes_base, scene._selected_clip_id = layers, True, selected
    scene._players = {layer['clip_id']: SimpleNamespace(image=decoded(graph, layer), pts_ms=0, generation=1, frame_age_ms=0)
                      for layer in layers}
    scene._render_composition()
    return scene


def mouse(scene, kind, point, modifiers=Qt.KeyboardModifier.NoModifier):
    button = Qt.MouseButton.NoButton if kind is QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    event = QMouseEvent(kind, point, scene.mapToGlobal(point), button, Qt.MouseButton.LeftButton, modifiers)
    QApplication.sendEvent(scene, event)


def drag(scene, start, end, **options):
    sent = []
    scene.transform_committed.connect(lambda _track, _clip, values: sent.append(values))
    mouse(scene, QEvent.Type.MouseButtonPress, start)
    for step in (.5, 1.):
        mouse(scene, QEvent.Type.MouseMove, start+(end-start)*step, **options)
    scene._render_composition()
    shown = scene._layer_polygons[scene._selected_clip_id]
    mouse(scene, QEvent.Type.MouseButtonRelease, end)
    return shown, sent


def carried_graph(movie, **parent):
    """A child bound to a parent that has turned and grown since."""
    graph = hang(graph_of(movie, [clip('base'), clip('parent', {}, dict(scale_x=.5, scale_y=.5)), small()]), 'child', 'parent')
    graph['video_tracks'][1]['clips'][0]['transform'].update(parent)
    return graph


TURNED = dict(rotation=90, scale_x=.75, scale_y=.75, position_x=.45)


def test_a_child_stays_under_the_pointer(movie):
    scene = scene_of(carried_graph(movie, **TURNED), 'child')
    before = scene._layer_polygons['child'].boundingRect().center()
    shown, sent = drag(scene, before, before+QPointF(40, -25))
    after = shown.boundingRect().center()
    assert (after.x()-before.x(), after.y()-before.y()) == pytest.approx((40, -25), abs=.01)
    assert len(sent) == 1 and parenting.FOLLOW not in sent[0]
    assert sent[0]['position_x'] != pytest.approx(.7+40/SIZE[0], abs=.01), 'stored in the turned parent, not in the canvas'
    scene._players = {}


def test_a_corner_scales_a_child_about_the_opposite_corner(movie):
    scene = scene_of(carried_graph(movie, **TURNED), 'child')
    corners = [scene._layer_polygons['child'][index] for index in range(4)]
    centre = scene._layer_polygons['child'].boundingRect().center()
    grip = corners[2]
    shown, sent = drag(scene, grip, centre+(grip-centre)*1.5)
    assert math.dist(shown[0].toTuple(), corners[0].toTuple()) < .05, 'the opposite corner holds'
    assert math.dist(shown[2].toTuple(), (centre+(grip-centre)*1.5).toTuple()) < .05, 'the grip is under the pointer'
    assert sent[0]['scale_x'] == pytest.approx(.3*1.25, abs=.002)
    scene._players = {}


def test_the_box_of_a_child_keeps_its_grip_size(movie):
    """The handles are hit in screen pixels, also when the parent enlarges the child four times."""
    from twobyteasr.playback import transform_gizmo
    scene = scene_of(carried_graph(movie, scale_x=2., scale_y=2.), 'child')
    local, matrix = scene._layer_frames['child']
    assert math.hypot(matrix.m11(), matrix.m12()) == pytest.approx(1)
    corner = matrix.map(local.bottomRight())
    inward = matrix.map(local.center())-corner
    inside = corner+inward*(40/math.hypot(inward.x(), inward.y()))
    assert transform_gizmo.hit_test(local, matrix, corner).kind == 'corner'
    assert transform_gizmo.hit_test(local, matrix, inside).kind == 'move'
    scene._players = {}


def test_guides_catch_a_dragged_child_where_it_is_seen(movie):
    from twobyteasr.studio.canvas_rulers_guides import LayerDragSnap
    scene = scene_of(carried_graph(movie, **TURNED), 'child')
    rulers = SimpleNamespace(magnet=True, isHidden=lambda: False, snap=lambda x, y, _w, _h: (.5, y))
    filters = LayerDragSnap(scene, rulers)
    before = scene._layer_polygons['child'].boundingRect().center()
    shown, _sent = drag(scene, before, before+QPointF(13, 9))
    after = shown.boundingRect().center()
    assert after.x() == pytest.approx(SIZE[0]/2, abs=.01) and after.y()-before.y() == pytest.approx(9, abs=.01)
    scene._players = {}
    assert filters


def test_children_move_on_the_canvas_while_the_parent_is_dragged(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        film = page.project.video_tracks[0].clips[0]
        track, null = add_adjustment(page)
        page.layer_cards._write({'affectBelow': False}, 'null')
        from twobyteasr.timeline.studio_media_commands import media_graph_command
        page.undo_stack.push(media_graph_command(page.project, 'bind', lambda working: parenting.bind(working, film.id, null.id, 0)))
        page._sync_video_compositor(0)
        redrawn = []
        monkeypatch.setattr(page.video_compositor, 'retransform', lambda layers: redrawn.append(layers) or True)
        page._video_transform_previewed(track.id, null.id, dict(vars(null.transform), position_x=.7))
        (layers,) = redrawn
        from twobyteasr.playback.video_compositor import layer_geometry
        moved = layer_geometry(*SIZE, layers[0], *SIZE)[1]
        assert moved.map(0., 0.)[0] == pytest.approx(.7*SIZE[0])
        select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
        page._video_transform_previewed(page.project.video_tracks[0].id, film.id, dict(vars(film.transform), position_x=.4))
        assert len(redrawn) == 1, 'a clip without children needs no extra drawing'
