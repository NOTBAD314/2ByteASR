"""The puppet on the picture: the tools that add and pose its parts, and their marks.

``PuppetCanvasEditor`` is the canvas side of the 「木偶」 card, with the compositor's contract of the 形状 pen
(``shape_pen_editor``, ``scene.puppet_editor``): with any tool but 图层 on, the compositor paints it in place of the
transform box and hands it the mouse and the keys. It works while the film is paused. What it does to the puppet goes
through ``puppet_session`` (one undo step per gesture, previews, refusals in words); what a change is, is
``puppet/rig.py``'s business.

* **Places.** The clip's picture shows the document's stage, whatever size the picture has: ``canvas_space`` maps
  canvas pixels of the document to widget pixels and back. Handles are where ``rig.handles`` has them: the keys
  sampled, following and the whole puppet's root applied, not the swaying. A new part is stored where the picture at
  rest has what is under the pointer (``resting``), so it stands where it was aimed also while the puppet is posed.
* **Adding.** A click adds a pin, a stroke from the root to the tip a chain; the new part is chosen and the tool
  stays. ``rig`` wants to know where the picture is visible: its alpha is read on a thread when the first tool is
  picked. A click that comes sooner waits for it without stopping anything, ``PATIENCE_MS`` at most; only the first
  part of a puppet waits as long as it takes, because the mesh is made after the alpha then. Picking another tool,
  Esc, or another press drops a waiting one.
* **Posing.** A press on a handle chooses its part, and a drag moves it: shown at most once per display frame, at the
  latest place, and one undo step when let go. A chain's root or its line moves the whole chain, another node only
  itself; round a chosen bend pin the dot turns and the square scales, and so for the whole puppet with 整体 on. The
  turn is added up from event to event, so it goes on past half a turn. The key is made at the moment the press
  found. A press that does not move writes nothing.
* **Interruptions.** Esc and Ctrl+Z during a gesture put everything back; so do another clip, a step of the undo
  history and a change of the tool. When the film starts to play, or the window goes away under the pointer, a drag is
  kept as it stands, because its release may never come, and a stroke is dropped.
* **Bones and weights.** ``puppet_canvas_bones.Bones`` has them; this editor only asks it (``bones``).
* **A character** has handles of her own while the tool is 图层 (``face``, ``puppet_canvas_face``), and a strip of her
  faces in the tool column's place. The column comes with ``show_tools``, which 「改骨架」 calls, and with any tool.

Nothing of ``twobyteasr.puppet`` is imported before a tool is picked on a clip that has a puppet.
"""
from __future__ import annotations

import math
import threading
from collections import namedtuple
from dataclasses import dataclass, field
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen, QTransform

from ..i18n import tr
from ..playback import transform_gizmo
from .crop_shape_editor import GRAB, LINE_GRAB
from .paint_input import frame_ms
from .puppet_canvas_bones import DONE as BONE_HITS, Bones
from .puppet_canvas_tools import BOUND, HINTS, KEYS, NAMES, PART_COLOURS, PARTS, PuppetTools, tool_name
from .shape_canvas_geometry import Space
from .shape_canvas_tools import TEXT, draw_glyph, soft_shadow, ui_font

PATIENCE_MS = 300                       # how long a click waits for the picture's alpha before it says so or goes on
LOOK_MS = 15                            # how often a waiting click looks whether it is there
MOVED = 3.                              # widget px a press travels before it is a drag
STEP = 1.5                              # widget px between two points kept of a stroke
TURN_STEP = 15.                         # degrees, with Shift
LEAST_REACH = 4.                        # widget px from the middle under which a direction means nothing
RING, WHOLE_RING = 40., 64.             # radius of the ring at its own scale 1, widget px; of the whole puppet's
RINGS = .6, 2.5                         # the ring grows and shrinks with the scale within these
SCALES = .1, 4.                         # what the square scales to; one that is already beyond goes no farther
INK = QColor('#1b1a17')                 # the edge of pins and roots, the words in a tag
HALO = QColor(0, 0, 0, 140)
WHITE = QColor('#ffffff')
FAINT = .38                             # opacity of a part that is switched off
QUIET = .35                             # of a chain while the puppet has bones, unless it is meant (``_seen``)
KEPT = 2                                # pictures whose alpha is kept

ADDED = {'chain': '加摆动链', 'position': '加位置钉', 'bend': '加弯曲钉', 'fixed': '加固定钉'}
NUMBERED = {'chain': '摆动 {number}', 'position': '位置 {number}', 'bend': '弯曲 {number}', 'fixed': '固定 {number}'}
DONE = {'move': '移动「{name}」', 'line': '移动「{name}」', 'turn': '转动「{name}」', 'size': '缩放「{name}」'}
BAKED = '已经烘焙成关键帧，先点「恢复摆动」'
FIXED = '固定钉不会动，放错了就删掉重放'
OFF = '这个部位关掉了，打开后才能拖'
NOTHING = '那里没有画面，点在看得见的地方'       # as ``puppet_session.REFUSALS`` says it
UNREADABLE = '这张图片读不出来，文件可能移动过或已损坏'

CONTROL, SHIFT, ALT, META = (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier,
                             Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.MetaModifier)

# What is under the pointer. ``what``: 'move' (a pin, or the whole puppet's cross), 'line' (a chain's), 'turn', 'size'.
# ``part``: a part's id, None for the whole puppet; ``pin``: the pin's id, None for the whole puppet.
Hit = namedtuple('Hit', 'what part pin')


# ---------------------------------------------------------------- the picture's alpha
class _Alpha:
    """The alphas of a document's textures, read on a thread: ``pixels``, (H, W) uint8, of the first layer, the only one
    of most puppets, and ``layers``, {layer id: its}, once ``ready``; None, or not there, for one that cannot be read."""
    kept: dict[tuple, _Alpha] = {}      # by the textures' shas, the last ones asked for

    def __init__(self, shas, document):
        self.pixels, self.layers, self._done = None, {}, threading.Event()
        threading.Thread(target=self._read, args=(shas, document), name='puppet-alpha', daemon=True).start()

    @property
    def ready(self):
        return self._done.is_set()

    def _read(self, shas, document):
        found = {}
        try:
            for sha, part in zip(shas, document['parts']):
                try:
                    if sha not in found:
                        found[sha] = read_alpha(sha)
                    self.layers[part['id']] = found[sha]
                except Exception:           # gone, damaged, or no picture: the caller says so
                    continue
            pixels = self.layers.get(document['parts'][0]['id'])
            if pixels is not None and not document['meshes'] and len(shas) == 1:
                self._look_over(document, pixels)   # the first part chooses the mesh by it: up to a second if ragged
            self.pixels = pixels
        finally:
            self._done.set()

    @staticmethod
    def _look_over(document, pixels):
        """Let ``rig`` look at the whole picture here; it keeps what it found for this very array."""
        from ..puppet import rig
        try:
            rig.check_spot(document, 'fixed', (0., 0.), pixels)
        except rig.RigError:
            pass

    @classmethod
    def of(cls, document, again=False):
        """The document's; ``again``: read once more one that could not be read."""
        textures = {item['id']: item['sha256'] for item in document['textures']}
        shas = tuple(textures[part['texture']] for part in document['parts'])
        found = cls.kept.pop(shas, None)
        if found is None or again and found.ready and len(found.layers) < len(shas):
            found = cls(shas, document)
        cls.kept[shas] = found
        while len(cls.kept) > KEPT:
            del cls.kept[next(iter(cls.kept))]
        return found


def read_alpha(sha):
    """The alpha channel of a stored texture at its own size, which is the canvas's. Seconds for a large one."""
    import numpy as np
    from PIL import Image
    from ..puppet import store
    with Image.open(store.texture_path(sha)) as picture:
        return np.array(picture.convert('RGBA').getchannel('A'))


# ---------------------------------------------------------------- places
def canvas_space(local, matrix, document) -> Space:
    """Canvas pixels of ``document`` <-> widget pixels, for a picture of its stage that fills ``local``."""
    stage = document['stage']
    kx, ky = local.width() / stage['width'], local.height() / stage['height']
    return Space(QRectF(local.x() - stage['x'] * kx, local.y() - stage['y'] * ky, local.width(), local.height()), matrix,
                 (stage['width'], stage['height']))


def resting(document, record, ms, kind, aimed, unrooted=None):
    """The function that turns a canvas place seen at ``ms`` into the one the picture at rest has there, for a new
    part of this kind first aimed at ``aimed``. The whole puppet's root is turned back, and for a chain or a position
    pin also the bend pin it will go with: ``rig`` takes the one nearest at rest when no fixed pin is nearer.
    ``unrooted``: what turns back the root and whatever else moves the layer the part goes on."""
    from ..puppet import rig
    from ..puppet.pose import pose_at, uncarried
    if unrooted is None:
        def unrooted(place):
            return rig.unrooted(document, record, ms, place)
    if kind not in ('chain', 'position'):
        return unrooted
    drawn = rig.drawn_document(document)
    pose, rest = pose_at(drawn, record, ms)['pins'], {pin['id']: pin['position'] for pin in drawn['pins']}
    anchors = [part.pins[0] for part in rig.parts(drawn, record) if part.kind in ('bend', 'fixed')]
    bends = {part.pins[0] for part in rig.parts(drawn, record) if part.kind == 'bend'}
    at = unrooted(aimed)

    def away(pin):
        now = pose.get(pin) if pin in bends else None
        return math.dist(at, rest[pin] if now is None else (now['x'], now['y']))

    def without(pin, place):
        return uncarried(pose[pin], rest[pin], place) if pin in bends and pin in pose else place
    anchors.sort(key=away)
    goes_with = next((pin for pin in anchors                # the pose bends the distances: one that holds at rest too
                      if min(anchors, key=lambda other: math.dist(without(pin, at), rest[other])) == pin),
                     anchors[0] if anchors else None)
    return lambda place: without(goes_with, unrooted(place))


def smooth(points) -> QPainterPath:
    """A soft line through ``points`` (QPointF): a chain."""
    path = QPainterPath(points[0])
    for k in range(len(points) - 1):
        before, a, b = points[max(0, k - 1)], points[k], points[k + 1]
        after = points[min(len(points) - 1, k + 2)]
        path.cubicTo(a + (b - before) / 6, b - (after - a) / 6, b)
    return path


def _gap(a, b) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def _wrapped(degrees) -> float:
    return (degrees + 180.) % 360. - 180.


# ---------------------------------------------------------------- gestures
@dataclass
class _Drag:
    """A handle under the pointer, and what it was when it was pressed."""
    hit: Hit
    name: str                           # the part's, for the undo step
    still: str | None                   # why it does not move, for the user
    document: dict
    record: dict
    ms: int
    at: tuple                           # ``rig.handles``'s x, y, rotation and scale of the pin, or of the root
    own: tuple                          # the rotation and the scale of its own keys
    start: QPointF                      # the press, in widget pixels
    pressed: tuple                      # and in canvas pixels
    spot: QPointF                       # the latest place of the pointer
    angle: float = 0.                   # degrees from the handle's middle to the pointer, on the canvas
    turned: float = 0.                  # since the press
    snap: bool = False
    moved: bool = False


@dataclass
class _Adding:
    """A part that is being drawn, or that waits for the picture's alpha."""
    kind: str
    back: object                        # ``resting``'s function
    spots: list                         # widget pixels
    places: list = field(default_factory=list)      # the same in the picture at rest, canvas pixels
    since: float = 0.                   # when it began to wait
    layer: str | None = None            # the document's part it goes on; None: the only one
    parent: str | None = None           # of a bone


class PuppetCanvasEditor(QObject):
    """``session`` is the page's ``puppet_session.PuppetSession``. ``tool`` is one of ``puppet_canvas_tools.NAMES``."""

    changed = Signal()                  # another tool, or none any more
    rename_asked = Signal(str)          # a part's id: it was double-clicked on the picture
    drawing = False                     # the shape pen's: no path being drawn, no 撤一个点 bar

    def __init__(self, session):
        super().__init__(session)
        self.session, self.page = session, session.page
        self.active, self.tool, self.clip_id = False, 'layer', None
        self.drag = self.stroke = self.waiting = None
        self.layer_images, self.layer_hover = {}, None
        self.bones = Bones(self)
        self.slow = False               # a click has waited longer than PATIENCE_MS
        self.over = None                # the Hit under the pointer
        self.version = 0
        self._shown = None              # (document, record, ms), {pin id or 'root': handle}
        self._drawn_at, self._frame = 0., 1000. / 60.
        self.pace = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self.pace.timeout.connect(self._show_gesture)
        self.look = QTimer(self, interval=LOOK_MS)
        self.look.timeout.connect(self._try_waiting)
        self._tools_for = None          # the clip ``show_tools`` was called for
        from .puppet_canvas_face import FaceHandles
        self.tools, scene = None, self.scene()
        self.face = FaceHandles(session, self)
        if scene is not None:
            scene.puppet_editor = self
            scene.installEventFilter(self)
            self.tools = PuppetTools(self, scene)
        told = getattr(getattr(self.page, 'video', None), 'playback_state_changed', None)
        if told is not None:
            told.connect(lambda paused: None if paused else self._interrupted())
        session.changed.connect(self._session_changed)

    # ---- the compositor's side, and the tool pieces'
    def scene(self):
        return getattr(self.page, 'video_compositor', None)

    @property
    def card(self):                     # ``CanvasTools`` asks its editor's card for the clip
        return self

    def target(self):
        return None, self.session.clip()

    def editable(self, _track, _clip):
        return self.session.editable()

    @property
    def busy(self):
        """A button is down and means something."""
        return self.drag is not None or self.stroke is not None or self.bones.gesture is not None

    def boned(self):
        """The puppet has bones: 权重 is among the tools."""
        return self.bones.there()

    def hover_layer(self, part_id):
        if self.layer_hover != part_id:
            self.layer_hover = part_id
            self._redraw()

    def wants(self, clip_id):
        if self.active and self.blocked():
            QTimer.singleShot(0, self.stop)
            return False
        if self.layer_hover and self.with_tools and not self.blocked():
            return self._tools_for == clip_id
        return self.active and clip_id == self.clip_id

    def blocked(self):
        """The 裁剪 card's editor or the object mask tool has the picture."""
        crop, button = getattr(self.scene(), 'crop_editor', None), getattr(self.page, 'object_mask_button', None)
        return bool((crop is not None and getattr(crop, 'active', False)) or (button is not None and button.isChecked()))

    def signature(self):
        self._handles()
        return self.version, self.tool, self.session.selected

    def hint(self):
        if self.slow:
            return HINTS['reading']
        what = self.drag.hit.what if self.drag is not None else None
        return HINTS[what if what in ('turn', 'size') else self.bones.hint()]

    def _redraw(self):
        self.version += 1
        scene = self.scene()
        if scene is not None and getattr(scene, '_paused', True):
            getattr(scene, '_redraw_now', scene.update)()
        if self.tools is not None:
            self.tools.refresh()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide) and self.busy:
            QTimer.singleShot(0, self._interrupted)         # the release may never come
        elif kind == QEvent.Type.Leave and self.over is not None and not self.busy:
            self._point_at(None)
        elif kind == QEvent.Type.Wheel and self.tool == 'weight' and self.wants(self.clip_id) and not event.modifiers() & CONTROL:
            self.bones.grow(event.angleDelta().y() / 120.)
            event.accept()
            return True
        return False

    def _interrupted(self):
        if self.busy:
            self._drop() if self.bones.gesture is not None and self.bones.gesture.what == 'draw' else self._let_go()

    def _session_changed(self):
        if not self.active:
            return
        session, drag = self.session, self.drag
        clip = session.clip()
        if clip is None or clip.id != self.clip_id or not session.editable():
            self.stop()
            return
        if drag is not None and session.record() is not drag.record:
            self._drop()                                    # a step of the undo history
        elif drag is not None and session.source_ms() != drag.ms:
            self._let_go()
        if self.bones.gesture is not None:
            if self.bones.stale():
                self._drop()
            elif session.source_ms() != self.bones.gesture.ms:
                self._interrupted()
        if self.tool == 'weight' and not self.boned():
            self.set_tool('select')
            return
        if self.over is not None and self.over.part is not None and self._part(self.over.part) is None:
            self.over = None
        self._redraw()

    # ---- on and off
    @property
    def with_tools(self):
        """The tool column stands on the chosen clip's picture also while the tool is 图层."""
        clip = self.session.clip() if self._tools_for is not None else None
        return clip is not None and clip.id == self._tools_for

    def show_tools(self, on):
        """The tools instead of a character's own handles and faces, until it is called with False, for the chosen clip.
        Off also puts a tool away."""
        clip = self.session.clip()
        self._tools_for = clip.id if on and clip is not None else None
        if not on:
            self.layer_hover = None
            self.stop()
        self._redraw()
        if self.tools is not None:
            self.tools.follow()

    def set_tool(self, name) -> bool:
        """Pick a tool; False when it cannot be on. 'layer' turns the editor off."""
        if name not in NAMES and not (name == 'weight' and self.boned()):
            return False
        if name == 'layer':
            self.stop()
            return True
        session, scene = self.session, self.scene()
        clip = session.clip()
        if scene is None or clip is None or not session.editable() or self.blocked():
            return False
        document = session.document()
        if document is None:
            from ..puppet import store
            from .puppet_session import LOST
            session.say(LOST, folder=store.PROJECT_FOLDER)
            return False
        self._drop()
        another = not self.active or self.tool != name
        self.active, self.tool, self.clip_id, self.over = True, name, clip.id, None
        _Alpha.of(document, again=True)
        if name == 'weight':
            self.bones.begin_painting()
        scene.setFocus(Qt.FocusReason.OtherFocusReason)
        self._show_cursor()
        self._redraw()
        if self.tools is not None:
            self.tools.follow()
        if another:
            self.changed.emit()
        return True

    def stop(self):
        """Back to 图层. A gesture under way is put back."""
        if not self.active:
            return
        self._drop()
        self.active, self.tool, self.clip_id, self.over = False, 'layer', None, None
        scene = self.scene()
        if scene is not None:
            scene.unsetCursor()
        self._redraw()
        if self.tools is not None:
            self.tools.follow()
        self.changed.emit()

    # ---- where things are
    def _space(self):
        scene, document = self.scene(), self.session.document()
        found = scene.crop_space() if scene is not None and document is not None else None
        return None if found is None else canvas_space(*found, document)

    def _handles(self):
        """``rig.handles`` of what the picture shows, with the parts that are switched off where they would be."""
        document, record, ms = self.session.document(), self.session.shown(), self.session.source_ms()
        known = self._shown
        if known is None or known[0][0] is not document or known[0][1] is not record or known[0][2] != ms:
            found = {}
            if document is not None:
                from ..puppet import rig
                found = rig.handles(document, record, ms)
                if rig.drawn_document(document) is not document:
                    found = {**rig.handles(_all_on(document), record, ms), **found}
            self._shown = (document, record, ms), found
            self.version += 1
        return self._shown[1]

    def _pinned(self):
        """The parts that are pins and chains."""
        return [part for part in self.session.parts() if part.kind not in BOUND]

    def _part(self, part_id):
        return next((part for part in self.session.parts() if part.id == part_id), None)

    def _name(self, part):
        """A part as the user knows it; the whole puppet for None."""
        return tool_name('whole') if part is None else part.name or tool_name(part.kind)

    def _ring(self, space, pin):
        """(middle, radius, dot, square) of the ring round a bend pin, or the whole puppet's (None), in widget pixels.
        Dot and square stand at the turn that is shown."""
        from ..puppet import rig
        x, y, turn, _scale = self._handles()[pin or 'root']
        own = rig.own_values(self.session.document(), self.session.shown(), pin, self.session.source_ms())
        radius = (RING if pin else WHOLE_RING) * min(max(own['scale'], RINGS[0]), RINGS[1])
        middle = space.point(x, y)

        def at(degrees):
            aim = space.point(x + math.cos(math.radians(degrees)), y + math.sin(math.radians(degrees))) - middle
            return middle + aim * (radius / max(1e-9, math.hypot(aim.x(), aim.y())))
        return middle, radius, at(turn - 45.), at(turn)

    def _rings(self):
        """What has a ring now: (the part's id, its pin); (None, None) for the whole puppet."""
        chosen = self._part(self.session.selected)
        found = [(None, None)] if self.tool == 'whole' else []
        return found + ([(chosen.id, chosen.pins[0])] if chosen is not None and chosen.kind == 'bend' and not chosen.off else [])

    def hit(self, spot):
        """The ``Hit`` under a widget point, or None: a ring's dot or square, the whole puppet's cross, the nearest pin
        (the chosen part's first), a bone's end, then a chain's line, a bone's body."""
        space, handles = self._space(), self._handles()
        if space is None or 'root' not in handles:
            return None
        if self.tool in ('bone', 'weight'):
            return self.bones.hit(spot, space)
        for part, pin in self._rings():
            middle, _radius, dot, square = self._ring(space, pin)
            for what, at in (('turn', dot), ('size', square)):
                if _gap(spot, at) <= GRAB:
                    return Hit(what, part, pin)
            if part is None and _gap(spot, middle) <= GRAB + 5:
                return Hit('move', None, None)
        selected, near, lines = self.session.selected, [], []
        for part in self._pinned():
            spots = [space.point(*handles[pin][:2]) for pin in part.pins]
            reach = GRAB if part.kind == 'chain' else GRAB + 3      # a pin is drawn larger than a node
            near += [(part.id != selected, _gap(spot, at), Hit('move', part.id, pin))
                     for pin, at in zip(part.pins, spots) if _gap(spot, at) <= reach]
            if part.kind == 'chain':
                lines.append((part.id != selected, part, spots))
        if near:
            return min(near, key=lambda found: found[:2])[2]
        bone = self.bones.hit(spot, space) if self.tool == 'select' else None
        if bone is not None and bone.what != 'bone':
            return bone
        for _other, part, spots in sorted(lines, key=lambda found: found[0]):
            line = smooth(spots)
            if line.controlPointRect().adjusted(-LINE_GRAB, -LINE_GRAB, LINE_GRAB, LINE_GRAB).contains(spot):
                pen = QPainterPathStroker()
                pen.setWidth(2 * LINE_GRAB)
                if pen.createStroke(line).contains(spot):
                    return Hit('line', part.id, part.pins[0])
        return bone

    # ---- the pointer
    def press(self, event):
        scene, spot = self.scene(), event.position()
        scene.setFocus(Qt.FocusReason.MouseFocusReason)
        if event.button() != Qt.MouseButton.LeftButton or self.busy:
            return True
        self._drop()                                        # one that still waits for the picture
        session, space = self.session, self._space()
        if space is None or not session.editable():
            return True
        if self.tool == 'select' and event.modifiers() & ALT and self._layered():
            from ..puppet import rig
            alpha = _Alpha.of(session.document())
            if alpha.ready:
                layer = rig.layer_at(session.document(), session.shown(), session.source_ms(),
                                     space.layer(spot.x(), spot.y()), alpha.layers)
                session.select_layer(layer)
            return True
        hit = self.hit(spot)
        if self.tool in ('bone', 'weight') or hit is not None and hit.what in BONE_HITS:
            self._frame = frame_ms(scene)
            self.bones.press(event, spot, space, hit)
            self._redraw()
            return True
        if hit is not None:
            self._grab(hit, spot, space)
            return True
        if self.tool in PARTS:
            place = space.layer(spot.x(), spot.y())
            layer, unmoved = None, None
            if self._layered():
                layer = self.layer_at(place)
                if layer is None:
                    session.say(HINTS['reading'] if not _Alpha.of(session.document()).ready else NOTHING)
                    return True
                unmoved = self.bones.unmoved(layer)
            back = resting(session.document(), session.shown(), session.source_ms(), self.tool, place, unmoved)
            adding = _Adding(self.tool, back, [spot], [back(place)], layer=layer)
            if self.tool == 'chain':
                self.stroke, self._frame = adding, frame_ms(scene)
            else:
                self._add(adding)
        else:
            session.select(None)
            if self._layered():
                session.select_layer(self.layer_at(space.layer(spot.x(), spot.y())))
        self._redraw()
        return True

    def _layered(self):
        """The puppet is more than one unmoved picture: what is added goes on one of its layers, which may be moved."""
        document = self.session.document()
        return len(document['parts']) > 1 or bool(document.get('bones') or document.get('keyforms'))

    def layer_at(self, place):
        """The layer that shows something at a canvas place, the chosen one before those that cover it; None: nothing
        is there, or the pictures are still being read."""
        from ..puppet import rig
        session = self.session
        document, alpha = session.document(), _Alpha.of(session.document())
        if not alpha.ready:
            return None
        chosen = session.layer_part()
        for tried in (*(() if chosen is None else (dict(document, parts=[chosen]),)), document):
            found = rig.layer_at(tried, session.shown(), session.source_ms(), place, alpha.layers)
            if found is not None:
                return found
        return None

    def _grab(self, hit, spot, space):
        from ..puppet import rig
        session, part = self.session, self._part(hit.part)
        if part is not None and session.selected != part.id:
            session.select(part.id)
        document, record, ms = session.document(), session.record(), session.source_ms()
        still = None
        if part is not None:
            still = OFF if part.off else FIXED if part.kind == 'fixed' else BAKED if part.baked else None
        own = rig.own_values(document, record, hit.pin, ms)
        self.drag = _Drag(hit, self._name(part), still, document, record, ms, self._handles()[hit.pin or 'root'],
                          (own['rotation'], own['scale']), spot, space.layer(spot.x(), spot.y()), spot)
        self.drag.angle = self._angle(self.drag, space) or 0.
        self._frame = frame_ms(self.scene())
        self._show_cursor(hit)
        self._redraw()

    def _angle(self, drag, space):
        """Degrees, clockwise on the canvas, from the middle of the handle to the pointer; None too near to say."""
        if _gap(space.point(*drag.at[:2]), drag.spot) < LEAST_REACH:
            return None
        x, y = space.layer(drag.spot.x(), drag.spot.y())
        return math.degrees(math.atan2(y - drag.at[1], x - drag.at[0]))

    def move(self, event):
        spot = event.position()
        if self.drag is not None:
            self._follow(spot, bool(event.modifiers() & SHIFT))
        elif self.stroke is not None:
            self._draw_on(spot)
        elif self.bones.gesture is not None:
            self.bones.follow(spot, event.modifiers())
        else:
            self._hover(event)
        return True

    def _hover(self, event):
        """What is under the pointer is marked; the brush marks nothing unless Ctrl picks a bone."""
        brushing = self.tool == 'weight' and not event.modifiers() & CONTROL
        self._point_at(None if brushing else self.hit(event.position()))

    def _follow(self, spot, snap):
        drag, space = self.drag, self._space()
        drag.spot, drag.snap = spot, snap
        if space is not None and drag.hit.what == 'turn':       # every event counts, or a quick turn loses its way
            angle = self._angle(drag, space)
            if angle is not None:
                drag.turned += _wrapped(angle - drag.angle)
                drag.angle = angle
        if not drag.moved:
            if _gap(spot, drag.start) < MOVED:
                return
            drag.moved = True
            if drag.still is not None:
                self.session.say(drag.still)
        if drag.still is None:
            self._pace()

    def _draw_on(self, spot):
        stroke, space = self.stroke, self._space()
        if space is not None and _gap(spot, stroke.spots[-1]) >= STEP:
            stroke.spots.append(spot)
            stroke.places.append(stroke.back(space.layer(spot.x(), spot.y())))
            self._pace()

    def _pace(self):
        """Show the gesture when the next display frame is due, at once after a rest."""
        if not self.pace.isActive():
            self.pace.start(max(0, math.ceil(self._frame - (perf_counter() * 1000. - self._drawn_at))))

    def _show_gesture(self):
        self._drawn_at = perf_counter() * 1000.
        self.session.refresh()                              # what it finds out now may end the gesture
        if self.drag is not None:
            record = self._dragged(self.drag)
            if record is not None:
                self.session.preview(record)
        elif self.bones.gesture is not None and self.bones.gesture.moved:
            self.bones.gesture.show()
        self._redraw()

    def _dragged(self, drag):
        """The record that puts the handle where the pointer has it; None when nothing can be said."""
        from ..puppet import rig
        space = self._space()
        if space is None:
            return None
        x, y, turn, scale = drag.at
        if drag.hit.what == 'turn':
            own = drag.own[0] + drag.turned
            if drag.snap:
                own = round(own / TURN_STEP) * TURN_STEP
            change = {'rotation': turn + own - drag.own[0]}
        elif drag.hit.what == 'size':
            middle, own = space.point(x, y), drag.own[1]
            grown = _gap(drag.spot, middle) / max(LEAST_REACH, _gap(drag.start, middle))
            change = {'scale': scale * min(max(own * grown, min(SCALES[0], own)), max(SCALES[1], own)) / own}
        else:
            px, py = space.layer(drag.spot.x(), drag.spot.y())
            change = {'to': (x + px - drag.pressed[0], y + py - drag.pressed[1])}
        if drag.hit.part is not None:
            return rig.dragged(drag.document, drag.record, drag.hit.part, drag.ms, pin=drag.hit.pin, **change)
        if 'to' in change:
            canvas, (x, y) = drag.document['canvas'], change['to']
            change = {'x': x - canvas['width'] / 2, 'y': y - canvas['height'] / 2}
        return rig.root_dragged(drag.record, drag.ms, **change)

    def release(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return True
        if self.drag is not None:
            self._follow(event.position(), bool(event.modifiers() & SHIFT))
            self._let_go()
        elif self.stroke is not None:
            self._draw_on(event.position())
            self.pace.stop()
            stroke, self.stroke = self.stroke, None
            self._add(stroke)
            self._redraw()
        elif self.bones.gesture is not None:
            self.bones.follow(event.position(), event.modifiers())
            self._let_go()
        if self.active:
            self._hover(event)
        return True

    def _let_go(self):
        """The drag ends where it is, as one undo step; a stroke is dropped."""
        if self.bones.gesture is not None:
            self.pace.stop()
            self.bones.let_go()
            self._redraw()
            return
        drag = self.drag
        if drag is None or self.session.record() is not drag.record:
            self._drop()
            return
        self.pace.stop()
        record = self._dragged(drag) if drag.moved and drag.still is None else None
        self.drag = None
        if record is None:
            self.session.drop_preview()
        else:
            self.session.edit(tr(DONE[drag.hit.what], name=drag.name), lambda document, _record: (document, record))
        self._redraw()

    def _drop(self):
        """Put back what is under way: a drag, a stroke, a part that waits."""
        self.pace.stop()
        self.look.stop()
        held, under_way = self.drag, self.busy or self.waiting is not None
        self.drag = self.stroke = self.waiting = None
        self.slow = False
        self.bones.drop()
        if held is not None:
            self.session.drop_preview()
        if under_way:
            self._redraw()

    def double_click(self, event):
        named = event.button() == Qt.MouseButton.LeftButton and not self.busy and self.tool != 'weight'
        hit = self.hit(event.position()) if named else None
        if hit is None or hit.part is None:
            return self.press(event)
        self.session.select(hit.part)
        self.rename_asked.emit(hit.part)
        return True

    def _point_at(self, hit):
        if hit != self.over:
            before, self.over = self.over, hit
            self._show_cursor(hit)
            if (before and before.part) != (hit and hit.part):      # another name to show
                self._redraw()

    def _show_cursor(self, hit=None):
        if self.tool in ('bone', 'weight') or hit is not None and hit.what in BONE_HITS:
            cursor = self.bones.cursor(hit)
        elif hit is None:
            cursor = Qt.CursorShape.CrossCursor if self.tool in PARTS else Qt.CursorShape.ArrowCursor
        elif hit.what == 'turn':
            cursor = transform_gizmo.cursor_for(transform_gizmo.Hit('rotate'), QRectF(), QTransform())
        elif hit.what == 'size':
            cursor = Qt.CursorShape.PointingHandCursor
        else:
            part = self._part(hit.part)
            rests = part is not None and (part.off or part.baked or part.kind == 'fixed')
            cursor = Qt.CursorShape.PointingHandCursor if rests else Qt.CursorShape.SizeAllCursor
        self.scene().setCursor(cursor)

    # ---- a new part
    def _add(self, adding):
        adding.since = perf_counter()
        self.waiting = adding
        self.look.start()
        self._try_waiting()

    def _try_waiting(self):
        """Add the part that waits, once the picture's alpha is read or it has waited enough."""
        self.session.refresh()                              # another clip chosen meanwhile drops it
        adding, document = self.waiting, self.session.document()
        if adding is None or document is None:
            self._drop()
            return
        bone = adding.kind == 'bone'
        if bone and not self.bones.holds_at_once(document):
            self._drop()
            self.bones.write(adding, None)
            return
        alpha, first = _Alpha.of(document), bone or all(
            mesh['part'] != (adding.layer or document['parts'][0]['id']) for mesh in document['meshes'])
        if not alpha.ready:
            late = (perf_counter() - adding.since) * 1000. >= PATIENCE_MS
            if first or not late:
                if late and not self.slow:
                    self.slow = True
                    self._redraw()
                return
        self._drop()
        if bone:
            self.bones.write(adding, alpha.pixels)
            return
        pixels = None if not alpha.ready else alpha.pixels if adding.layer is None else alpha.layers.get(adding.layer)
        if alpha.ready and pixels is None and first:
            self.session.say(UNREADABLE)
            return
        self._write(adding, pixels)

    def _write(self, adding, alpha):
        from ..puppet import rig
        parts = self.session.parts()
        taken, number = {part.name for part in parts}, sum(part.kind == adding.kind for part in parts) + 1
        while tr(NUMBERED[adding.kind], number=number) in taken:
            number += 1
        name, added = str(tr(NUMBERED[adding.kind], number=number)), []

        def change(document, record):
            if adding.kind == 'chain':
                document, part = rig.add_chain(document, adding.places, name=name, alpha=alpha, layer=adding.layer)
            else:
                document, part = rig.add_pin(document, adding.kind, adding.places[0], name=name, alpha=alpha, layer=adding.layer)
            added.append(part)
            return document, record
        if self.session.edit(tr(ADDED[adding.kind]), change):
            self.session.select(added[0])

    def _remove(self):
        self.session.remove(self.session.selected)

    # ---- keys
    def _does(self, event):
        """What a key does here, or None when it is not this editor's."""
        key, modifiers = event.key(), event.modifiers()
        if modifiers & (ALT | META):
            return None
        under_way = self.busy or self.waiting is not None
        if key == Qt.Key.Key_Escape:
            return self._drop if under_way else self.stop if self.session.selected is None else lambda: self.session.select(None)
        if modifiers & CONTROL:
            return self._drop if under_way and key == Qt.Key.Key_Z and not modifiers & SHIFT else None
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            return self._nothing if self.busy else self._remove     # also with no part chosen: never the clip itself
        if self.tool == 'weight' and key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
            return lambda: self.bones.grow(1 if key == Qt.Key.Key_BracketRight else -1)
        if key in KEYS and not modifiers & SHIFT and (KEYS[key] != 'weight' or self.boned()):
            return self._nothing if self.busy else lambda: self.set_tool(KEYS[key])
        return None

    def _nothing(self):
        pass

    def claims_key(self, event):
        return self._does(event) is not None

    def key(self, event):
        does = self._does(event)
        if does is None:
            return False
        does()
        return True

    # ---- the marks on the picture
    def paint(self, painter, local, matrix):
        document, handles = self.session.document(), self._handles()
        if document is None or 'root' not in handles:
            return
        space = canvas_space(local, matrix, document)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        focus = self.layer_hover or self.session.layer
        if focus in self.layer_images and not self.busy:
            from . import puppet_layer_guide
            puppet_layer_guide.draw(painter, space, self.session, focus, self.layer_images[focus][1])
        selected = self.session.selected
        hovered = self.over.part if self.over is not None else None
        tags = self.bones.paint(painter, space)
        rows = [(part, QColor(PART_COLOURS[part.colour]), [space.point(*handles[pin][:2]) for pin in part.pins])
                for part in self._pinned()]
        rows.sort(key=lambda row: row[0].id == selected)            # the chosen one over the others
        for part, colour, spots in rows:
            seen = self._seen(document, part, part.id in (selected, hovered))
            if seen:
                painter.setOpacity(seen)
                paint_part(painter, part.kind, colour, spots, part.id == selected)
        painter.setOpacity(1.)
        rings = {part_id: self._ring(space, pin) for part_id, pin in self._rings()}
        for part_id, (middle, radius, dot, square) in rings.items():
            part = self._part(part_id)
            paint_ring(painter, TEXT if part is None else QColor(PART_COLOURS[part.colour]), middle, radius, dot, square)
            if part is None:
                paint_pin(painter, 'position', TEXT, middle, 13.)
        middle = space.point(*handles['root'][:2])
        for part, colour, spots in rows:
            if part.id in (selected, hovered):
                paint_tag(painter, self._name(part), colour, spots, rings[part.id][1] + 8 if part.id in rings else 0, middle.x())
        for name, colour, spots in tags:
            paint_tag(painter, name, colour, spots, 0, middle.x())
        for adding in (self.stroke, self.waiting):
            if adding is not None:
                self._paint_adding(painter, space, adding)

    def _seen(self, document, part, marked) -> float:
        """The opacity a part is drawn with. A puppet with bones may have dozens of fixed pins and chains, which would
        hide its face: the pins show only when chosen, under the pointer or while their tool is on, the chains faintly."""
        seen = FAINT if part.off or self.tool in ('bone', 'weight') else 1.
        if not document.get('bones') or marked or self.tool == part.kind:
            return seen
        return 0. if part.kind == 'fixed' else min(seen, QUIET) if part.kind == 'chain' else seen

    def _paint_adding(self, painter, space, adding):
        """The stroke as it was drawn, with the nodes it will get; where it will not fit, the stroke alone."""
        from ..puppet import rig
        document, record, spots = self.session.document(), self.session.shown(), adding.spots
        if adding.kind == 'bone':
            self.bones.paint_waiting(painter, spots)
            return
        colour = QColor(PART_COLOURS[(max((part.colour for part in self._pinned()), default=-1) + 1) % len(PART_COLOURS)])
        if adding.kind != 'chain':
            painter.setOpacity(.6)
            paint_pin(painter, adding.kind, colour, spots[0])
            painter.setOpacity(1.)
            return
        alpha, nodes = _Alpha.of(document), []
        pixels = None if not alpha.ready else alpha.pixels if adding.layer is None else alpha.layers.get(adding.layer)
        try:
            made, part = rig.add_chain(document, adding.places, name='', alpha=pixels, layer=adding.layer)
        except rig.RigError:
            pass
        else:
            found, handles = rig.part_of(made, record, part), rig.handles(made, record, self.session.source_ms())
            colour, nodes = QColor(PART_COLOURS[found.colour]), [space.point(*handles[pin][:2]) for pin in found.pins]
        path = QPainterPath(spots[0])
        for spot in spots[1:]:
            path.lineTo(spot)
        paint_line(painter, path, colour, 3.)
        if nodes:
            paint_nodes(painter, colour, nodes, False)
        else:
            paint_dot(painter, spots[0], 7., colour, INK, 2.)


def _all_on(document):
    """The document with nothing switched off."""
    def on(item):
        return {key: value for key, value in item.items() if key != 'off'}
    return dict(document, pins=[on(pin) for pin in document['pins']], chains=[on(chain) for chain in document['chains']])


# ---------------------------------------------------------------- painting (widget pixels)
def paint_dot(painter, spot, radius, fill, edge, width):
    painter.setPen(QPen(edge, width))
    painter.setBrush(fill)
    painter.drawEllipse(spot, radius, radius)


def paint_line(painter, path, colour, width):
    """A chain's line in its colour over a dark one, so it shows on any picture."""
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for ink, broad in ((HALO, width + 3.5), (colour, width)):
        painter.setPen(QPen(ink, broad, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)


def paint_nodes(painter, colour, spots, chosen):
    """The root in the chain's colour, the other nodes white with an edge of it."""
    for spot in spots[1:]:
        paint_dot(painter, spot, 5.5 if chosen else 4.5, WHITE, HALO, 5.5)
        paint_dot(painter, spot, 5.5 if chosen else 4.5, WHITE, colour, 2.5)
    paint_dot(painter, spots[0], 8. if chosen else 7., colour, INK, 2.)


def paint_sway(painter, colour, spots):
    """Two dotted lines beside a chain: which way it swings, more towards the tip."""
    count, along = len(spots) - 1, spots[-1] - spots[0]
    length = max(1., math.hypot(along.x(), along.y()))
    across, wide = QPointF(along.y(), -along.x()) / length, min(24., length * .18)
    pen = QPen(QColor(colour.red(), colour.green(), colour.blue(), 190), 2.)
    pen.setDashPattern([1.5, 2.5])
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(pen)
    for side in (-1, 1):
        painter.drawPath(smooth([spot + across * (side * wide * (k / count) ** 1.7) - along * (.12 * wide / length * (k / count) ** 2)
                                 for k, spot in enumerate(spots)]))


def paint_pin(painter, kind, colour, spot, radius=10.):
    paint_dot(painter, spot, radius, colour, INK, 2.5)
    draw_glyph(painter, kind, QRectF(spot.x() - radius, spot.y() - radius, 2 * radius, 2 * radius), INK, round(radius))


def paint_part(painter, kind, colour, spots, chosen):
    if kind == 'chain':
        if chosen:
            paint_sway(painter, colour, spots)
        paint_line(painter, smooth(spots), colour, 4.5 if chosen else 3.)
        paint_nodes(painter, colour, spots, chosen)
        return
    if chosen and kind != 'bend':           # a chosen bend pin has its ring
        paint_dot(painter, spots[0], 17., Qt.BrushStyle.NoBrush, HALO, 4.5)
        paint_dot(painter, spots[0], 17., Qt.BrushStyle.NoBrush, colour, 2.)
    paint_pin(painter, kind, colour, spots[0])


def paint_ring(painter, colour, middle, radius, dot, square):
    """The ring with the dot that turns and the square that scales."""
    paint_dot(painter, middle, radius, Qt.BrushStyle.NoBrush, HALO, 5.)
    paint_dot(painter, middle, radius, Qt.BrushStyle.NoBrush, colour, 2.5)
    for edge, width in ((HALO, 5.5), (colour, 2.5)):
        paint_dot(painter, dot, 6., WHITE, edge, width)
        painter.drawRect(QRectF(square.x() - 5., square.y() - 5., 10., 10.))


def paint_tag(painter, name, colour, spots, ring, middle):
    """The part's name beside it, on the side away from the figure's ``middle``, inside the picture."""
    font = ui_font(12, True)
    letters, window = QFontMetricsF(font), painter.window()
    words = letters.elidedText(name, Qt.TextElideMode.ElideRight, 150.)
    width, height = letters.horizontalAdvance(words) + 18., 22.
    room = max(ring, 14. if len(spots) > 1 else 20.)
    xs = [spot.x() for spot in spots]
    left, right = min(xs) - room - width, max(xs) + room
    x = left if sum(xs) / len(xs) < middle - 1 else right
    if x < 4:
        x = right
    elif x + width > window.width() - 4:
        x = left
    box = QRectF(min(max(4., x), max(4., window.width() - width - 4)),
                 min(max(4., spots[len(spots) // 2].y() - height / 2), max(4., window.height() - height - 4)), width, height)
    soft_shadow(painter, box, 9., 1., 4., .4)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawRoundedRect(box, 9., 9.)
    painter.setFont(font)
    painter.setPen(INK)
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, words)
