"""What the GPU compositing engine draws for one frame, as plain data.

These classes mirror the scene description of ``native/twobyte_engine/crates/tb-scene``
(``src/ir.rs``) field for field; ``tests/test_gpu_engine.py`` checks that every value written
here is read back by the engine unchanged. The scene holds no time-varying values: keyframes,
easing, wiggle and parent rigs are evaluated in Python first (``timeline.video_keyframes``,
``timeline.parenting``), so the engine never has its own idea of how a curve is sampled.

Conventions, the same as the 2D compositor's: lengths are composition pixels, the origin is the
top-left corner, X points right and Y down. Z points into the screen, so a larger Z is farther
from the default camera. Angles are degrees; a positive Z rotation turns a layer clockwise.
Pixels are premultiplied BGRA, the layout of ``QImage.Format_ARGB32_Premultiplied``.

Nothing here imports Qt or the engine, so scenes can be built and tested anywhere.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

# Every mode Studio offers (2026-12-10); engines built before then read only the legacy six.
from .blend_modes import LEGACY as LEGACY_BLEND_MODES, MODES as BLEND_MODES

IR_VERSION = 1
LENS_PRESETS_MM = (15.0, 24.0, 35.0, 50.0, 85.0, 135.0)
DEFAULT_FOCAL_LENGTH_MM = 50.0
DEFAULT_FILM_WIDTH_MM = 36.0


def _triple(value=(0.0, 0.0, 0.0)):
    return field(default_factory=lambda: [float(item) for item in value])


@dataclass
class Transform:
    """Where a layer is. ``rotation`` may exceed a full turn; ``orientation`` is a quaternion (x, y, z, w)."""

    anchor: list = _triple()
    position: list = _triple()
    scale: list = _triple((1.0, 1.0, 1.0))
    orientation: list = field(default_factory=lambda: [0.0, 0.0, 0.0, 1.0])
    rotation: list = _triple()


@dataclass
class Card:
    """A picture on a flat rectangle. ``rect`` is x, y, width, height in the layer's own space."""

    texture: str
    rect: list
    uv: list = field(default_factory=lambda: [0.0, 0.0, 1.0, 1.0])
    kind: str = field(default='card', init=False)


@dataclass
class Null:
    """Draws nothing; other layers can be parented to it."""

    kind: str = field(default='null', init=False)


@dataclass
class Adjustment:
    """Draws nothing itself but ends a run of 3D layers, like a 2D layer does."""

    kind: str = field(default='adjustment', init=False)


@dataclass
class Camera:
    """A camera layer. ``two_node`` looks at ``point_of_interest``; ``one_node`` looks where it is turned.

    ``point_of_interest`` is in the same space as the layer's position: the composition for a
    camera with no parent, the parent's own space for a camera on a rig (so a camera that should
    keep looking at its rig's centre has a point of interest of 0, 0, 0).
    """

    mode: str = 'one_node'
    point_of_interest: list = _triple()
    focal_length_mm: float = DEFAULT_FOCAL_LENGTH_MM
    film_width_mm: float = DEFAULT_FILM_WIDTH_MM
    near: float | None = None
    far: float | None = None
    dof_enabled: bool = False
    focus_distance: float = 0.0
    aperture: float = 0.0
    blur_level: float = 0.0
    kind: str = field(default='camera', init=False)


@dataclass
class Layer:
    id: str
    content: Card | Null | Adjustment | Camera
    parent_id: str | None = None
    is_3d: bool = False
    visible: bool = True
    opacity: float = 1.0
    blend: str = 'normal'
    transform: Transform = field(default_factory=Transform)
    # A movement added after the layer's own transform: 16 numbers, column by column. The project's
    # parents (``timeline.parenting``) arrive here already solved.
    carry: list | None = None


@dataclass
class View:
    """Looks at the scene from somewhere other than its camera layer: the Top, Front and Custom views.

    ``world`` is the viewer's 4x4 world matrix, column-major. ``projection`` is either
    ``{'kind': 'perspective', 'horizontal_fov_degrees': ..., 'near': ..., 'far': ...}`` or
    ``{'kind': 'orthographic', 'width': ..., 'near': ..., 'far': ...}``.
    """

    world: list
    projection: dict


@dataclass
class Scene:
    """One frame: layers from the bottom of the stack to the top."""

    width: int
    height: int
    layers: list = field(default_factory=list)
    time_seconds: float = 0.0
    background: list = field(default_factory=lambda: [0.0, 0.0, 0.0, 0.0])
    color: str = 'srgb8'
    active_camera: str | None = None
    view: View | None = None
    ir_version: int = field(default=IR_VERSION, init=False)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        # NaN and infinities are not JSON; a scene holding one is a bug upstream, reported here
        # with a Python traceback rather than as a parse error from the engine.
        # ``_plain``, not ``to_dict``: the same text, without asdict's deep copy (1 ms a frame of a dragged handle).
        return json.dumps(_plain(self), ensure_ascii=False, allow_nan=False, separators=(',', ':'))


_FIELDS: dict = {}


def _plain(value):
    """``value`` as JSON-ready data: what ``asdict`` gives for these classes, minus its copying."""
    kind = type(value)
    if kind is float or kind is str or kind is int or kind is bool or value is None:
        return value
    names = _FIELDS.get(kind)
    if names is None:
        from dataclasses import fields, is_dataclass
        names = _FIELDS[kind] = tuple(item.name for item in fields(value)) if is_dataclass(kind) else False
    if names is not False:
        return {name: _plain(getattr(value, name)) for name in names}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def flat_card(layer_id, texture, x, y, width, height, *, opacity=1.0, blend='normal'):
    """A 2D layer showing ``texture`` in the given composition rectangle, with no transform."""
    return Layer(id=layer_id, content=Card(texture, [float(x), float(y), float(width), float(height)]),
                 opacity=float(opacity), blend=blend)
