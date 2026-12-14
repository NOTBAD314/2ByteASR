"""Handles on the character herself: whoever chooses her sees at once what can be dragged, without picking a tool.

``FaceHandles`` is there while the film is paused, the chosen clip is a character (``puppet_rig_card.rigged``) that may
be edited and the tool is 图层. Unlike the tools (``puppet_canvas``) it does not stand in the place of the transform box:
the compositor asks it first (``scene.face_editor``) and paints it over the box; a press that is on none of its handles
moves, scales and turns the layer as ever.

* **Handles** (``_Figure`` has where they are at rest). The ring on the face turns the head, the dot on the arc over it
  tilts it, the dots on the lids and the mouth open and shut them, the dots on the hands bring the hands along. What
  ``anatomy`` does not find on her has none. They go with her: a place is carried by the layer it is on, at the pose of
  the moment, without the blinking and without what the handle's own parameters do to that layer.
* **A drag** is shown at most once per display frame, always from the record at the press (``session.show_pose``), and is
  one undo step when let go (``session.pose``): the act under the playhead says so, or a new one does. A press that does
  not move only chooses the place (``session.select_place``), so the card shows its sliders. A double click puts the
  place back (``acts.without``). Esc and Ctrl+Z during a drag put it back; the rest of what may come in between is dealt
  with as in ``puppet_canvas``.
* **The strip** (``FaceStrip``) stands where the tool column does: the plain face, up to four of her expressions as real
  pictures, and 「说话」. A click is ``session.face``.

Nothing of ``twobyteasr.puppet`` is imported before a clip with a puppet is chosen.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF

from ..i18n import tr
from ..playback import transform_gizmo
from .paint_input import frame_ms
from .puppet_canvas import MOVED, canvas_space, paint_dot
from .puppet_canvas_tools import ICONS, PART_COLOURS, PuppetHintBar
from .shape_canvas_tools import SHADOW, WHITE, OnPicture, draw_glyph, soft_shadow, ui_font

log = logging.getLogger(__name__)
INK = QColor('#17131a')                 # the edge of the dots
PLATE, PLATE_EDGE = QColor(20, 16, 23, 240), QColor('#5c5362')      # the strip
TAG = QColor(15, 12, 17, 240)           # the names
FACE_PLATE, SAID, QUIET = QColor('#574a64'), QColor('#ded8d4'), QColor('#f4eee9')
GREEN = QColor(PART_COLOURS[5])         # the hands
GRAB = 12.                              # widget px from the middle of a dot that take it
RING = 15., 46.                         # least and largest radius of the ring, widget px
ARC = 36.                               # degrees the arc goes to either side
TRAVEL = 28.                            # widget px of way, at least, from shut to open
SLACK = .06                             # of the whole way: an axis of a handle with two stays until then
CENTRE = .05                            # and this near the middle it is the middle
SMALL, ROOMY = 44., 120.                # widget px the face is wide: under it only the head's handles; names for all from here
TAUGHT = 2                              # poses made by hand, after which the hint is not needed any more

FEATURES = 'eye_open', 'mouth_open', 'mouth_form'
HEAD = 'head_x', 'head_y', 'head_tilt'
# handle: (its place, the words beside it, its name in the undo step)
NAMES = {'face': ('head', '拖着转头', '转头'), 'tilt': ('head', '歪头', '歪头'), 'eyes': ('eyes', '睁眼', '睁眼'),
         'mouth': ('mouth', '张嘴', '张嘴'), 'hand': ('hands', '手', '手')}
POSED, BACK = '摆「{name}」', '「{name}」回到原样'
HINT = '拖她的脸转头 · 松手记录 · 双击放回去'
PLAIN, TALK = '平常', '说话'
TIPS = {'face': '在播放头使用这个表情', 'plain': '回到平常的脸', 'say': '跟着字幕说话，再点一下就停'}
ICONS.update(say='fa5s.comment', plain_face='fa5s.smile')


def pink() -> QColor:
    """The chosen thing's colour: the theme's accent as it is written on a dark ground."""
    from ..design.studio_theme import _active_theme
    theme = _active_theme(None)
    return QColor(theme.accent if theme.is_light else theme.accent_text)


def gold() -> QColor:
    from .shape_card_widgets import look
    return QColor(look().key)


def _gap(a, b) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


# ---------------------------------------------------------------- where her handles are
def _without(document, params) -> dict:
    """The document in which these parameters move nothing."""
    return dict(document, keyforms=[form for form in document.get('keyforms') or () if form.get('param') not in params])


def _warped(part, warp, at) -> tuple[float, float]:
    """Where a part's warp takes a place of it; its offsets are bilinear between the points of the grid."""
    from ..puppet.document import warp_grid
    (cols, rows), (left, top, width, height) = warp_grid(part), part['rect']
    across = min(max((at[0] - left) / max(1e-9, width), 0.), 1.) * cols
    down = min(max((at[1] - top) / max(1e-9, height), 0.), 1.) * rows
    i, j = min(int(across), cols - 1), min(int(down), rows - 1)
    u, v = across - i, down - j
    x, y = at
    for a, b, share in ((i, j, (1 - u) * (1 - v)), (i + 1, j, u * (1 - v)), (i, j + 1, (1 - u) * v), (i + 1, j + 1, u * v)):
        k = 2 * (b * (cols + 1) + a)
        x, y = x + share * float(warp[k]), y + share * float(warp[k + 1])
    return x, y


@dataclass(frozen=True)
class _Lid:
    layer: str | None
    x: float
    open: float                         # y of the lid, canvas pixels at rest
    shut: float


class _Figure:
    """What there is to drag on a document's character and where it is at rest, canvas pixels."""

    def __init__(self, document):
        from ..puppet import anatomy
        from ..puppet.parameters import limits
        self.document = document
        self.limits = {item['id']: limits(item) for item in document.get('parameters') or ()}
        self.parts = {part['id']: part for part in document['parts']}
        self.weighted = {mesh['part']: mesh['id'] for mesh in document['meshes'] if mesh.get('weights')}
        # What carries a dot on the eyes or the mouth, and the arc, which the tilting head leaves behind.
        self.featureless, self.upright = _without(document, FEATURES), _without(document, (*FEATURES, *HEAD))
        self.head_bone = next((bone['id'] for bone in document.get('bones') or () if 'head' in (bone.get('tags') or ())), None)
        found = {place.kind: place for place in anatomy.places(document)}
        self.places = tuple(found)
        head, eyes, mouth, hair = (found.get(kind) for kind in ('head', 'eyes', 'mouth', 'hair'))
        self.lids = self._lids(eyes) if eyes is not None else []
        self.mouth = None
        if mouth is not None and mouth.boxes:
            left, top, right, bottom = mouth.boxes[0]
            self.mouth = self._layer(mouth, mouth.boxes[0]), (left + right) / 2, (top + bottom) / 2, right - left, bottom - top
        self.face = head.boxes[0] if head is not None and head.boxes else None
        self.face_layer, self.apex = None, None
        if self.face is not None:
            left, top, right, bottom = self.face
            wide = right - left
            self.face_layer = self._layer(head, self.face)
            self.middle = sum(lid.x for lid in self.lids) / len(self.lids) if self.lids else (left + right) / 2
            crown = min([top, *(box[1] for box in (hair.boxes if hair is not None else ()))])
            self.apex, self.radius = (self.middle, crown - .12 * wide), .93 * wide
        self.hands = tuple(bone for bone in anatomy.hands(document))
        self.bones = {bone['id']: bone for bone in document.get('bones') or ()}

    def _layer(self, place, box):
        """The layer that carries what is in the box."""
        for name in place.layers:
            x, y, width, height = self.parts[name]['rect']
            if self.parts[name].get('visible') is not False and box[0] <= x + width / 2 <= box[2] and box[1] <= y + height / 2 <= box[3]:
                return name
        return None

    def _lids(self, eyes):
        out = []
        for box in eyes.boxes:
            left, top, right, bottom = box
            high, layer = bottom - top, self._layer(eyes, box)
            both = len(eyes.boxes) == 1 and right - left > 2.4 * high           # one layer with the two eyes in it
            for share in (.2, .8) if both else (.5,):
                out.append(_Lid(layer, left + share * (right - left), top + .24 * high, top + .76 * high))
        return out

    def has(self, *params) -> bool:
        return any(name in self.limits for name in params)

    def names(self) -> list[str]:
        """The handles she has."""
        out = []
        if self.face is not None and self.has('head_x', 'head_y'):
            out.append('face')
        if self.apex is not None and self.has('head_tilt'):
            out.append('tilt')
        if self.lids and self.has('eye_open'):
            out.append('eyes')
        if self.mouth is not None and self.has('mouth_open', 'mouth_form'):
            out.append('mouth')
        return out + [f'hand:{bone}' for bone in self.hands]

    def carried(self, document, state, layer, at):
        """(where a place of this layer is on the canvas now, the matrix that took it there)."""
        from ..puppet import pose, skeleton
        m, found = None, state.parts.get(layer)
        if found is not None and found[2] is not None:
            at = _warped(self.parts[layer], found[2], at)
        if layer in self.weighted:
            m = pose.place_matrix(document, state, self.weighted[layer], at)
        elif found is not None:
            m = found[0]
        elif layer is None and self.head_bone is not None and state.skins:
            m = state.skins[skeleton.of(document).index[self.head_bone]]
        root = pose.root_matrix(document, state.root)
        m = root if m is None else skeleton.product(root, m)
        return skeleton.moved(m, at), m


class _Stance:
    """The character at a moment: her handles' own values, and what carries each handle."""
    made = 0

    def __init__(self, figure, record, ms):
        from ..puppet import acts, pose, skeleton
        _Stance.made += 1
        self.number = _Stance.made
        self.figure, document = figure, figure.document
        names = [name for name in (*HEAD, *FEATURES) if name in figure.limits]
        self.own = {name: acts.own_value(document, record, f'param:{name}', ms) for name in names}
        self.featureless = pose.state_at(figure.featureless, record, ms)
        self.upright = pose.state_at(figure.upright, record, ms)
        self.hands = {}
        if figure.hands:
            now = skeleton.bone_handles(document, record, ms)
            self.hands = {bone: now[bone]['tail'] for bone in figure.hands}

    def share(self, name) -> float:
        """-1..1: how far the parameter is from rest towards its ends."""
        low, high, rest = self.figure.limits.get(name, (-1., 1., 0.))
        value = self.own.get(name, rest)
        span = high - rest if value >= rest else rest - low
        return 0. if span <= 0 else (value - rest) / span

    def opened(self, name) -> float:
        """0..1 between the parameter's ends."""
        low, high, _rest = self.figure.limits.get(name, (0., 1., 0.))
        return 0. if high <= low else (self.own.get(name, low) - low) / (high - low)


@dataclass
class _Mark:
    """A handle on the picture, widget pixels."""
    name: str
    spots: list                         # of its dots; of the ring its knob
    matrix: tuple                       # what carried it
    ring: tuple | None = None           # (middle, radius)
    arc: tuple | None = None            # (its points, its middle on the canvas)

    @property
    def kind(self):
        return self.name.partition(':')[0]

    @property
    def place(self):
        return NAMES[self.kind][0]


@dataclass
class _Drag:
    """A handle under the pointer and what everything was when it was pressed."""
    mark: _Mark
    stance: _Stance
    title: str
    document: dict
    record: dict
    ms: int
    start: QPointF
    spot: QPointF
    moved: bool = False


# ---------------------------------------------------------------- the strip and the hint
@dataclass
class _Layout:
    """What the strip draws from: it may be painted once more when the clip it is for has gone."""
    tile: tuple = (62., 42.)
    words: float = 16.                  # px of a name's line; 0: no names
    faces: list = field(default_factory=list)       # expressions' ids, None for the plain face
    names: dict = field(default_factory=dict)       # theirs, of the expressions
    middle: float = .5                  # how far down her square picture the eyes and the mouth are


class FaceStrip(OnPicture):
    """Her faces and 「说话」, upright at the picture's edge."""
    SLOT = 19
    TILES = ((62., 42.), 16.), ((54., 36.), 14.), ((46., 30.), 13.), ((46., 30.), 0.)       # the first that fits
    PAD, GAP, LINE, MOST = 9., 6., 9., 4

    def __init__(self, scene, handles):
        super().__init__(scene, handles)
        self.setObjectName('puppetFaceStrip')
        self.plan = _Layout()

    # ---- what is in it
    def _height(self, tile, words, count):
        return 2 * self.PAD + count * (tile[1] + words + self.GAP) + self.LINE + self._talk(words) - (0. if count else self.LINE)

    @staticmethod
    def _talk(words):
        return 24. + words

    def fit(self, document, room) -> tuple[int, int]:
        """(width, height) with the shadow's margin for a box at most ``room`` px high."""
        faces = [item['id'] for item in (document.get('expressions') or ())[:self.MOST]]
        faces = [None, *faces] if faces else []
        for tile, words in self.TILES:
            if self._height(tile, words, len(faces)) <= room:
                break
        while len(faces) > 2 and self._height(tile, words, len(faces)) > room:
            faces.pop()
        names = {item['id']: item.get('name') or '' for item in document.get('expressions') or () if item['id'] in faces}
        self.plan = _Layout(tile, words, faces, names, self.tools.looks_at(document))
        left, top, right, bottom = SHADOW
        return round(tile[0] + 2 * self.PAD + left + right), round(self._height(tile, words, len(faces)) + top + bottom)

    def cells(self):
        box, (wide, high), words = self.box(), self.plan.tile, self.plan.words
        x, y, out = box.left() + self.PAD, box.top() + self.PAD, []
        for face in self.plan.faces:
            out.append((('face', face), QRectF(x, y, wide, high + words)))
            y += high + words + self.GAP
        out.append((('say', None), QRectF(x, y + (self.LINE if out else 0.), wide, self._talk(words))))
        return out

    def look(self):
        pictures = [self.tools.picture(face, self.plan.tile[0]) for face in self.plan.faces]
        return (self.hot, self.down, self.plan.tile, self.plan.words, tuple(self.plan.faces), self.tools.lit(), self.tools.speaks(),
                tuple(self.plan.names.values()), tuple(None if image is None else image.cacheKey() for image in pictures), pink().rgb(), tr(PLAIN))

    def enterEvent(self, event):
        self.tools._point_at(None)                  # the scene is not told that the pointer is over a child of it now
        super().enterEvent(event)

    def tip(self, key):
        return TIPS['say' if key[0] == 'say' else 'plain' if key[1] is None else 'face']

    def clicked(self, key):
        self.tools.strip_clicked(key)

    # ---- painting
    def draw(self, painter):
        box, accent, lit = self.box(), pink(), self.tools.lit()
        soft_shadow(painter, box, 14.)
        painter.setPen(QPen(PLATE_EDGE, 1.))
        painter.setBrush(PLATE)
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 13.5, 13.5)
        for (what, face), rect in self.cells():
            hot = (what, face) in (self.hot, self.down)
            if what == 'face':
                self._face(painter, face, rect, accent if lit == (face,) else None, hot)
                continue
            if self.plan.faces:
                y = rect.top() - self.LINE / 2 - 1.
                painter.setPen(QPen(PLATE_EDGE, 1.))
                painter.drawLine(QPointF(rect.left() + 4, y), QPointF(rect.right() - 4, y))
            on = self.tools.speaks()
            if hot or on:
                painter.setPen(QPen(accent, 1.5) if on else Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 255, 255, 26 if hot else 12))
                painter.drawRoundedRect(rect, 8., 8.)
            draw_glyph(painter, 'say', QRectF(rect.left(), rect.top() + 2., rect.width(), 22.), accent if on else QUIET, 17)
            if self.plan.words:
                self._words(painter, tr(TALK), QRectF(rect.left(), rect.bottom() - self.plan.words, rect.width(), self.plan.words),
                            accent if on else SAID)

    def _face(self, painter, face, rect, accent, hot):
        (wide, high), image = self.plan.tile, self.tools.picture(face, self.plan.tile[0])
        tile, shape = QRectF(rect.left(), rect.top(), wide, high), QPainterPath()
        shape.addRoundedRect(tile, 8., 8.)
        painter.fillPath(shape, FACE_PLATE)
        if image is None:
            draw_glyph(painter, 'plain_face', tile, QColor(255, 255, 255, 70), 16)
        else:
            painter.save()
            painter.setClipPath(shape)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            side = float(image.width())
            band = side * high / wide
            top = min(max(0., self.plan.middle * image.height() - band / 2), max(0., image.height() - band))
            painter.drawImage(tile, image, QRectF(0., top, side, band))
            painter.restore()
        if hot:
            painter.fillPath(shape, QColor(255, 255, 255, 34))
        if accent is not None:
            painter.setPen(QPen(accent, 2.))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(tile.adjusted(-1., -1., 1., 1.), 9., 9.)
        if self.plan.words:
            self._words(painter, tr(PLAIN) if face is None else self.plan.names[face], QRectF(rect.left() - self.PAD + 2, rect.top() + high, wide + 2 * self.PAD - 4,
                                                                self.plan.words), accent or SAID)

    def _words(self, painter, words, rect, colour):
        for size in (11, 10, 9):
            font = ui_font(size, True)
            if QFontMetricsF(font).horizontalAdvance(words) <= rect.width():
                break
        painter.setFont(font)
        painter.setPen(colour)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, QFontMetricsF(font).elidedText(words, Qt.TextElideMode.ElideRight, rect.width()))


class FaceHint(PuppetHintBar):
    """One line that says what to do, until it was done. The mouse goes through it."""
    SLOT = 20

    def __init__(self, scene, handles):
        super().__init__(scene, handles)
        self.setObjectName('puppetFaceHint')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


# ---------------------------------------------------------------- the handles
class FaceHandles(QObject):
    """``session`` is the page's ``puppet_session.PuppetSession``, ``editor`` its ``PuppetCanvasEditor``."""

    def __init__(self, session, editor):
        super().__init__(session)
        self.session, self.page, self.editor = session, session.page, editor
        self.drag = self.over = None                # the _Drag; the name of the handle under the pointer
        self.version = 0
        self._figures = []                          # [(document, its _Figure)], the last two
        self._stance = self._painted = self._hinted = None
        self.strip = self.hint = self.pictures = None
        self.right = False                          # the strip stands at the right edge
        self.made = 0                               # poses made by hand
        self._drawn_at, self._frame = 0., 1000. / 60.
        self.pace = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self.pace.timeout.connect(self._show_drag)
        scene = self.scene()
        if scene is not None:
            scene.face_editor = self
            scene.installEventFilter(self)
        told = getattr(getattr(self.page, 'video', None), 'playback_state_changed', None)
        if told is not None:
            told.connect(lambda paused: None if paused else self._played())
        session.changed.connect(self._session_changed)

    def scene(self):
        return getattr(self.page, 'video_compositor', None)

    # ---- the compositor's side
    @property
    def busy(self):
        return self.drag is not None

    def wants(self, clip_id) -> bool:
        """Whether there is something to show on this clip."""
        clip = self.session.clip()
        if clip is None or clip.id != clip_id or self.editor.active or self.editor.with_tools or self.editor.blocked():
            return False                            # the tools have her
        document = self.session.document()
        if document is None or not self.session.editable():
            return False
        from .puppet_rig_card import rigged
        return rigged(document) and bool(self._figure(document).names() or document.get('expressions'))

    def signature(self):
        stance = self._now()
        return (self.version, None if stance is None else stance.number, self.over, self.drag is not None and self.drag.mark.name, self.session.place, pink().rgb(),
                self.right)

    def _figure(self, document):
        found = next((figure for known, figure in self._figures if known is document), None)
        if found is None:
            found = _Figure(document)
            self._figures = [(document, found), *self._figures[:1]]
        return found

    def _now(self):
        """The ``_Stance`` the picture shows; the very object until it is another."""
        session = self.session
        key = session.document(), session.shown(), session.source_ms()
        known = self._stance
        if known is None or known[0][0] is not key[0] or known[0][1] is not key[1] or known[0][2] != key[2]:
            self._stance = known = key, None if key[0] is None else _Stance(self._figure(key[0]), key[1], key[2])
        return known[1]

    def _space(self):
        scene, document = self.scene(), self.session.document()
        found = scene.crop_space() if scene is not None and document is not None else None
        return None if found is None else canvas_space(*found, document)

    def marks(self, space) -> list[_Mark]:
        """The handles as they stand now, for a ``Space`` of the picture."""
        stance = self._now()
        if stance is None or space is None:
            return []
        figure, scale, out = stance.figure, space.scale(), []
        names = figure.names()
        wide = math.inf if figure.face is None else (figure.face[2] - figure.face[0]) * scale
        if wide < SMALL:                            # the eyes and the mouth would be under each other's dots
            names = [name for name in names if name in ('face', 'tilt')]
        for name in names:
            kind, _colon, bone = name.partition(':')
            if kind == 'face':
                out.append(self._ring(stance, space, wide))
            elif kind == 'tilt':
                out.append(self._arc(stance, space))
            elif kind == 'eyes':
                spots, opened = [], stance.opened('eye_open')
                for lid in figure.lids:
                    at, m = figure.carried(figure.featureless, stance.featureless, lid.layer, (lid.x, lid.shut + (lid.open - lid.shut) * opened))
                    spots.append(space.point(*at))
                out.append(_Mark(name, spots, m))
            elif kind == 'mouth':
                layer, x, y, across, high = figure.mouth
                at, m = figure.carried(figure.featureless, stance.featureless, layer,
                                       (x + .4 * across * stance.share('mouth_form'), y + .5 * high * stance.opened('mouth_open')))
                out.append(_Mark(name, [space.point(*at)], m))
            else:
                out.append(_Mark(name, [space.point(*stance.hands[bone])], (1., 0., 0., 1., 0., 0.)))
        return out

    def _ring(self, stance, space, wide):
        figure, scale = stance.figure, space.scale()
        radius = min(max(.165 * wide, RING[0]), RING[1])
        left, top, right, bottom = figure.face
        y = (top + bottom) / 2
        if figure.lids:                             # over the eyes, so that they can be seen and had
            y = max(top + .1 * (bottom - top), min(lid.open for lid in figure.lids) - (radius + 6.) / scale)
        at, m = figure.carried(figure.featureless, stance.featureless, figure.face_layer, (figure.middle, y))
        middle = space.point(*at)
        knob = middle + QPointF(stance.share('head_x'), stance.share('head_y')) * (.7 * radius)
        return _Mark('face', [knob], m, ring=(middle, radius))

    def _arc(self, stance, space):
        figure, upright = stance.figure, stance.figure.upright
        (x, y), radius = figure.apex, figure.radius

        def at(degrees):
            turn = math.radians(degrees)
            spot = x + radius * math.sin(turn), y + radius - radius * math.cos(turn)
            return space.point(*figure.carried(upright, stance.upright, figure.face_layer, spot)[0])
        centre, m = figure.carried(upright, stance.upright, figure.face_layer, (x, y + radius))
        line = [at(degrees) for degrees in range(-int(ARC), int(ARC) + 1, 4)]
        dot = at(ARC * stance.share('head_tilt'))
        lift = max(0., 16. - min(spot.y() for spot in line))                    # her crown is above the picture
        if lift:
            line, dot = [spot + QPointF(0., lift) for spot in line], dot + QPointF(0., lift)
        return _Mark('tilt', [dot], m, arc=(line, centre))

    # ---- the pointer
    def hit(self, spot) -> _Mark | None:
        """The handle under a widget point. The corners of the transform box are the box's."""
        scene, space = self.scene(), self._space()
        if space is None:
            return None
        _layer, frame = scene._selected_frame()
        if frame is not None:
            box = transform_gizmo.hit_test(*frame, spot)
            if box is not None and box.kind == 'corner':
                return None
        marks = self.marks(space)
        near = [(_gap(spot, at), k) for k, mark in enumerate(marks) if mark.ring is None for at in mark.spots]
        if near and min(near)[0] <= GRAB:
            return marks[min(near)[1]]
        for mark in marks:
            if mark.ring is not None:
                away, reach = spot - mark.ring[0], mark.ring[1]
                if math.hypot(away.x(), away.y()) <= reach + 4. or (
                        math.hypot(away.x(), away.y()) <= reach + 20. and min(abs(away.x()), abs(away.y())) <= 9.):
                    return mark
        return None

    def press(self, event) -> bool:
        if self.busy:
            return True
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        mark = self.hit(event.position())
        if mark is None:
            return False
        scene, session = self.scene(), self.session
        scene.setFocus(Qt.FocusReason.MouseFocusReason)
        session.select_place(mark.place)
        document, record, spot = session.document(), session.record(), event.position()
        if document is None or record is None:
            return True
        self.drag = _Drag(mark, self._now(), self._title(mark), document, record, session.source_ms(), spot, spot)
        self._frame = frame_ms(scene)
        self._redraw()
        return True

    def move(self, event) -> bool:
        """Whether the pointer is this editor's."""
        if self.busy:
            self._follow(event.position())
            return True
        mark = self.hit(event.position())
        self._point_at(None if mark is None else mark.name)
        return mark is not None

    def release(self, event) -> bool:
        if not self.busy:
            return False
        if event.button() == Qt.MouseButton.LeftButton:
            self._follow(event.position())
            self._let_go()
            self.move(event)
        return True

    def double_click(self, event) -> bool:
        """The place goes back to what it is without the act."""
        if self.busy:
            return True
        mark = self.hit(event.position()) if event.button() == Qt.MouseButton.LeftButton else None
        if mark is None:
            return False
        self._put_back(mark)
        return True

    def claims_key(self, event) -> bool:
        key, modifiers = event.key(), event.modifiers()
        return self.busy and (key == Qt.Key.Key_Escape or key == Qt.Key.Key_Z and modifiers == Qt.KeyboardModifier.ControlModifier)

    def key(self, event) -> bool:
        if not self.claims_key(event):
            return False
        self._drop()
        return True

    def _point_at(self, name):
        if name == self.over:
            return
        scene, self.over = self.scene(), name
        if name is not None:                        # the box takes it away again as it does its own
            scene.setCursor(Qt.CursorShape.PointingHandCursor if name != 'face' else Qt.CursorShape.SizeAllCursor)
            scene._gizmo_cursor = True
        self._redraw()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide) and self.busy:
            QTimer.singleShot(0, self._let_go)      # the release may never come
        elif kind == QEvent.Type.Leave and not self.busy:
            self._point_at(None)
        elif kind == QEvent.Type.Resize and self.strip is not None and self.strip.isVisible():
            QTimer.singleShot(0, self.editor.tools.follow)
        return False

    # ---- a drag
    def _title(self, mark) -> str:
        """The handle's name in an undo step, translated."""
        kind, _colon, bone = mark.name.partition(':')
        own = self._figure(self.session.document()).bones[bone].get('name') if bone else ''
        return own or str(tr(NAMES[kind][2]))

    def _follow(self, spot):
        drag = self.drag
        drag.spot = spot
        if not drag.moved and _gap(spot, drag.start) < MOVED:
            return
        drag.moved = True
        if not self.pace.isActive():
            self.pace.start(max(0, math.ceil(self._frame - (perf_counter() * 1000. - self._drawn_at))))

    def _values(self, drag) -> dict[str, float]:
        """{channel: what it has to be for the handle to be where the pointer has it}: those that are no longer what
        they were at the press."""
        space, figure = self._space(), drag.stance.figure
        if space is None:
            return {}
        kind, _colon, bone = drag.mark.name.partition(':')
        was, now = (space.layer(spot.x(), spot.y()) for spot in (drag.start, drag.spot))
        if kind == 'hand':
            x, y = drag.stance.hands[bone]
            return self._reached(drag.document, drag.record, bone, drag.ms, (x + now[0] - was[0], y + now[1] - was[1]))
        if kind == 'tilt':
            cx, cy = drag.mark.arc[1]
            turn = math.degrees(math.atan2(now[1] - cy, now[0] - cx) - math.atan2(was[1] - cy, was[0] - cx))
            return self._set(drag, {'head_tilt': ((turn + 180.) % 360. - 180.) / ARC})
        a, b, c, d = drag.mark.matrix[:4]           # the way the hand went, as her own head sees it
        x, y, size = now[0] - was[0], now[1] - was[1], a * d - b * c
        if abs(size) > 1e-9:
            x, y = (d * x - c * y) / size, (a * y - b * x) / size
        least = TRAVEL / space.scale()
        if kind == 'face':
            left, top, right, bottom = figure.face
            return self._set(drag, {'head_x': x / max(least, (right - left) / 2), 'head_y': y / max(least, (bottom - top) / 2)})
        if kind == 'eyes':
            way = max(least, max(lid.shut - lid.open for lid in figure.lids))
            return self._set(drag, {'eye_open': -2. * y / way})
        return self._set(drag, {'mouth_open': 2. * y / max(least, figure.mouth[4]), 'mouth_form': x / max(least, figure.mouth[3])})

    @staticmethod
    def _set(drag, ways) -> dict[str, float]:
        """``ways``: {parameter: how far it went, 2 from one end to the other}."""
        out, limits = {}, drag.stance.figure.limits
        for name, way in ways.items():
            if name not in limits:
                continue
            if len(ways) > 1:                       # a hand that goes down a cheek does not mean to turn the head as well
                way = math.copysign(max(0., abs(way) - SLACK) / (1. - SLACK), way)
            low, high, rest = limits[name]
            before, half = drag.stance.own[name], (high - low) / 2
            value = min(max(before + way * half, low), high)
            if low < rest < high and abs(value - rest) < CENTRE * half:
                value = rest
            if abs(value - before) > 1e-4:
                out[f'param:{name}'] = value
        return out

    @staticmethod
    def _reached(document, record, bone, ms, to) -> dict[str, float]:
        """What the bones' own channels have to be for this one's end to come to ``to``."""
        from ..puppet import skeleton
        from ..puppet.parameters import channels, rows, whole_ms
        before, after = channels(record), channels(skeleton.bone_reached(document, record, bone, ms, to))
        at, out = whole_ms(ms), {}
        for channel, keys in after.items():
            if channel not in before or rows(keys) != rows(before[channel]):
                found = next((row for row in rows(keys) if row[0] == at), None)
                if found is not None:
                    out[channel] = float(found[1])
        return out

    def _show_drag(self):
        self._drawn_at = perf_counter() * 1000.
        self.session.refresh()                      # what it finds out now may end the drag
        drag = self.drag
        if drag is None:
            return
        values = self._values(drag)
        if values:
            self.session.show_pose(values, drag.record)
        else:
            self.session.drop_preview()
        self._redraw()

    def _let_go(self):
        """The drag ends where it is: one undo step."""
        drag = self.drag
        if drag is None:
            return
        self.pace.stop()
        values = self._values(drag) if drag.moved and self.session.record() is drag.record else {}
        self.drag = None
        if not values or not self.session.pose(values, tr(POSED, name=drag.title)):
            self.session.drop_preview()
        else:
            self.made += 1
            if self.made == TAUGHT and self.hint is not None:
                self.hint.hide()
        self._redraw()

    def _drop(self):
        """Everything as it was before the press."""
        self.pace.stop()
        if self.drag is not None:
            self.drag = None
            self.session.drop_preview()
            self._redraw()

    def _put_back(self, mark):
        from ..puppet import acts
        session, (kind, _colon, bone) = self.session, mark.name.partition(':')
        ms = session.source_ms()
        if kind == 'hand':
            stance = self._now()
            gone = set(self._reached(session.document(), {key: value for key, value in session.record().items() if key != 'keys'},
                                     bone, ms, stance.hands[bone]))
        else:
            gone = {f'param:{name}' for name in {'face': HEAD[:2], 'tilt': HEAD[2:], 'eyes': FEATURES[:1], 'mouth': FEATURES[1:]}[kind]}
        if session.auto_key:
            session.toggle_keys(gone, tr(BACK, name=self._title(mark)), remove_only=True)
            return
        session.edit(tr(BACK, name=self._title(mark)),
                     lambda document, record: (document, acts.without(document, record, ms, gone)))

    # ---- what happens elsewhere
    def _played(self):
        self._let_go()
        self.over = None
        self._hide()

    def _session_changed(self):
        drag, session = self.drag, self.session
        if drag is not None:
            clip = session.clip()
            if clip is None or not session.editable() or session.record() is not drag.record:
                self._drop()                        # another clip, or a step of the undo history
            elif session.source_ms() != drag.ms:
                self._let_go()
        if self.strip is not None and self.strip.isVisible():
            if not self.wants(str(getattr(self.scene(), '_selected_clip_id', ''))):
                self._hide()
                return
            self.strip.show_look()
            if self._painted is not None and self._painted != self.signature():
                self._redraw()

    def _redraw(self):
        self.version += 1
        scene = self.scene()
        if scene is not None and getattr(scene, '_paused', True):
            getattr(scene, '_redraw_now', scene.update)()

    # ---- the strip
    def follow(self, clip_id) -> bool:
        """Show and place the strip and the hint for the clip whose tools may stand on the picture (None: there is none),
        or take them away. Whether they stand there, in the place of the tool column."""
        scene = self.scene()
        if clip_id is None or not self.wants(clip_id):
            self._hide()
            return False
        if self.strip is None:
            from . import puppet_pictures
            self.pictures = puppet_pictures.of(self.page)
            self.strip, self.hint = FaceStrip(scene, self), FaceHint(scene, self)
            self.pictures.drawn.connect(self.strip.show_look)
        strip, hint = self.strip, self.hint
        width, height = strip.fit(self.session.document(), scene.height() - 16.)
        if not self.busy and scene._drag is None:
            self.right = self._better_right(width, height)
        left, top, right, bottom = SHADOW
        place = round(scene.width() - 14. + right) - width if self.right else round(14. - left), round((scene.height() - height) / 2)
        if strip.geometry().getRect() != (*place, width, height):
            strip.setGeometry(*place, width, height)
        if strip.isHidden():
            strip.show()
            strip.raise_()
        strip.show_look(force=strip.lost())
        if self.made >= TAUGHT or 'face' not in self._figure(self.session.document()).names():
            hint.hide()
            return True
        hinted = scene.width(), scene.height(), tr(HINT), strip.width()
        if hinted != self._hinted:
            self._hinted = hinted
            width, height = hint.set_content('', HINT, False, max(160., scene.width() - 2 * strip.width()))
            hint.setGeometry(round((scene.width() - width) / 2), round(10. - top), width, height)
        if not self.busy:                           # over her head, where the other tools' are; subtitles are at the foot
            tilt = next((mark.spots[0] for mark in self.marks(self._space()) if mark.arc is not None), None)
            high = tilt is not None and tilt.y() < hint.height() + 8.
            hint.move(hint.x(), round(scene.height() - 10. + bottom) - hint.height() if high else round(10. - top))
        if hint.isHidden():
            hint.show()
            hint.raise_()
        hint.show_look(force=hint.lost())
        return True

    def _better_right(self, width, height) -> bool:
        """Whether what has to be had with the mouse lies under the strip at the left, and less of it at the right."""
        scene = self.scene()
        _layer, frame = scene._selected_frame()
        spots = [spot for mark in self.marks(self._space()) for spot in mark.spots]
        if frame is not None:
            spots += [frame[1].map(corner) for corner in transform_gizmo.corners(frame[0])]
        left = QRectF(0., (scene.height() - height) / 2, width, height)
        under = [sum(box.contains(spot) for spot in spots) for box in (left, left.translated(scene.width() - width, 0.))]
        return under[1] < under[0]

    def _hide(self):
        for piece in (self.strip, self.hint):
            if piece is not None:
                piece.hide()

    def strip_clicked(self, key):
        what, face = key
        if what == 'face':
            self.session.face(face)
        else:
            from .puppet_speech import toggle
            toggle(self.page)
        self.strip.show_look()
        self.scene().setFocus(Qt.FocusReason.OtherFocusReason)

    def picture(self, face, wide):
        """Her square face for a tile this wide, or None while it is being drawn."""
        return self.pictures.face(face, math.ceil(wide * self.strip.devicePixelRatioF()))

    def lit(self) -> tuple:
        """(the face she has at the playhead,)."""
        return (self.session.keyed_expression(),)

    def speaks(self) -> bool:
        return bool((self.session.record() or {}).get('speech'))

    def looks_at(self, document) -> float:
        """How far down her square face the eyes and the mouth are, 0..1."""
        from ..puppet import anatomy
        figure, square = self._figure(document), anatomy.face_box(document)
        rows = [y for lid in figure.lids for y in (lid.open, lid.shut)] + ([figure.mouth[2]] if figure.mouth is not None else [])
        return .5 if square is None or not rows else ((min(rows) + max(rows)) / 2 - square[1]) / max(1., square[3] - square[1])

    # ---- painting
    def paint(self, painter, local, matrix):
        self._painted, document = self.signature(), self.session.document()
        if document is None:
            return
        painter.save()
        try:
            self._paint(painter, canvas_space(local, matrix, document))
        except Exception:       # let out of here it would leave the compositor's painter open, and Qt ends the program then
            log.exception('the handles on a character were not painted')
        painter.restore()

    def _paint(self, painter, space):
        marks, accent, figure = self.marks(space), pink(), self._figure(self.session.document())
        roomy = figure.face is None or (figure.face[2] - figure.face[0]) * space.scale() >= ROOMY
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        held = self.drag.mark.name if self.drag is not None else None
        live = held or self.over
        for mark in marks:                          # what is under a dot first
            if mark.arc is not None:
                paint_arc(painter, mark.arc[0])
            if mark.ring is not None:
                paint_ring(painter, accent, *mark.ring, live == mark.name)
        for mark in marks:
            fill = {'face': accent, 'tilt': gold(), 'hand': GREEN}.get(mark.kind, WHITE)
            radius = {'face': min(11., max(6., .24 * (mark.ring[1] if mark.ring else 0.))), 'tilt': 9., 'hand': 7.}.get(mark.kind, 7.5)
            if not roomy and mark.ring is None:
                radius *= .75
            for spot in mark.spots:
                if live == mark.name and mark.ring is None:
                    paint_dot(painter, spot, radius + 5., Qt.BrushStyle.NoBrush, accent, 2.)
                paint_dot(painter, spot, radius, fill, INK, 2.5)
        self._paint_names(painter, marks, live, accent, roomy)

    def _paint_names(self, painter, marks, live, accent, roomy):
        """A name beside each where there is room for it; the one under the pointer or the hand always has its."""
        window, letters = QRectF(painter.window()), QFontMetricsF(ui_font(12, True))
        hands = [mark.spots[0].x() for mark in marks if mark.kind == 'hand']
        taken = [QRectF(spot.x() - 9., spot.y() - 9., 18., 18.) for mark in marks for spot in mark.spots if mark.ring is None]
        taken += [QRectF(mark.ring[0].x() - mark.ring[1] - 16., mark.ring[0].y() - mark.ring[1] - 16.,
                         2 * mark.ring[1] + 32., 2 * mark.ring[1] + 32.) for mark in marks if mark.ring is not None]
        taken += [piece.box().translated(QPointF(piece.pos())) for piece in (self.strip, self.hint) if piece is not None and piece.isVisible()]
        for mark in sorted(marks, key=lambda mark: mark.name != live):
            if mark.name != live and not roomy:
                continue
            words = self._title(mark) if mark.kind == 'hand' else str(tr(NAMES[mark.kind][1]))
            width, height = letters.horizontalAdvance(words) + 22., 27.
            outward = mark.kind != 'hand' or mark.spots[0].x() >= sum(hands) / len(hands)
            boxes = [box for box in self._beside(mark, width, height, outward) if window.adjusted(4., 4., -4., -4.).contains(box)]
            found = next((box for box in boxes if not any(box.intersects(other) for other in taken)), None)
            if found is None and mark.name == live:
                found = next(iter(boxes), None)
            if found is not None:
                taken.append(found)
                paint_name(painter, words, found, accent if mark.name == live else None)

    @staticmethod
    def _beside(mark, width, height, rightward):
        """Where its name may stand, the best first."""
        if mark.ring is not None:
            middle, reach = mark.ring[0], mark.ring[1] + 22.
            spots = [(middle.x() + reach, middle.y() - height / 2), (middle.x() - reach - width, middle.y() - height / 2)]
        else:
            spot = max(mark.spots, key=QPointF.x)
            x, y = spot.x(), spot.y()
            right, left = x + 15., x - 15. - width
            over, beside, under = y - height - 4., y - height / 2, y + 4.
            spots = {'tilt': [(right, over), (left, over), (right, beside), (left, beside)],
                     'eyes': [(right, over), (right, beside), (right, under)],
                     'mouth': [(right, under), (right, beside), (left, beside), (left, under), (right, over), (left, over)]}.get(
                         mark.kind, [(side, where) for side in ((right, left) if rightward else (left, right)) for where in (under, beside)])
        return [QRectF(x, y, width, height) for x, y in spots]


# ---------------------------------------------------------------- painting (widget pixels)
def paint_ring(painter, accent, middle, radius, live):
    """The ring on the face, with an arrow at each side of it."""
    paint_dot(painter, middle, radius, Qt.BrushStyle.NoBrush, QColor(23, 19, 26, 140), 5.5)
    ground = QColor(accent)
    ground.setAlpha(70 if live else 36)
    paint_dot(painter, middle, radius, ground, accent, 2.5)
    painter.setPen(QPen(INK, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(accent)
    high = min(12., max(7., .26 * radius))
    for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        tip, foot = middle + QPointF(x, y) * (radius + 6. + high), middle + QPointF(x, y) * (radius + 6.)
        side = QPointF(-y, x) * (.68 * high)
        painter.drawPolygon(QPolygonF([tip, foot + side, foot - side]))


def paint_arc(painter, line):
    path = QPainterPath(line[0])
    for spot in line[1:]:
        path.lineTo(spot)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for ink, width in ((QColor(23, 19, 26, 120), 4.5), (WHITE, 2.5)):
        pen = QPen(ink, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        pen.setDashPattern([.1, 8. / width])
        painter.setPen(pen)
        painter.drawPath(path)


def paint_name(painter, words, box, accent):
    soft_shadow(painter, box, 8., 1., 3., .35)
    painter.setPen(QPen(PLATE_EDGE if accent is None else accent, 1. if accent is None else 1.5))
    painter.setBrush(TAG)
    painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 8., 8.)
    painter.setFont(ui_font(12, True))
    painter.setPen(QUIET)
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, words)
