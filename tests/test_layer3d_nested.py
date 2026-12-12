"""A 3D layer (and a camera) inside a nested sequence: the nest's picture has the same perspective."""
import numpy as np

from twobyteasr.timeline import space_commands

from .test_nested_sequences import add_matte, boxes, clips, nest, painted          # noqa: F401 - boxes is a fixture
from .test_space_composer import engine                                             # noqa: F401 - fixture


def push(page, command):
    assert command is not None
    page.undo_stack.push(command)


def test_a_3d_layer_keeps_its_perspective_inside_a_nest(boxes, engine):
    page, red, green = boxes
    project = page.project
    flat = painted(project, 400)
    push(page, space_commands.set_layer_3d(project, red, True))
    push(page, space_commands.edit_layer(project, red, dict(rotation_y=55., position_z=.3)))
    tilted = painted(project, 400)
    assert np.abs(tilted-flat).mean() > 1.5                     # the tilt is really drawn
    nest(page, [red, green])
    assert np.abs(painted(project, 400)-tilted).mean() < .8     # and the nest shows the same picture


def test_a_camera_nested_with_its_layer_still_looks_at_it(boxes, engine, tmp_path):
    page, red, green = boxes
    project = page.project
    push(page, space_commands.set_layer_3d(project, red, True))
    plain = painted(project, 400)
    _track, camera = space_commands.new_camera(page.undo_stack, project, 0, 1000, focal_length=24, directory=tmp_path)
    wide = painted(project, 400)
    assert np.abs(wide-plain).mean() < .8                       # a new camera of another lens frames the canvas the same
    push(page, space_commands.edit_layer(project, camera, dict(position_z=-.4)))
    close = painted(project, 400)
    assert np.abs(close-plain).mean() > 1.5                     # moved in: the 3D layer is larger
    nest(page, [red, green, camera])
    assert np.abs(painted(project, 400)-close).mean() < .8
