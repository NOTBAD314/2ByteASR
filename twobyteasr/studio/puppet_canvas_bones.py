"""Bones on the picture: drawing them, posing with them, and the brush for the weights.

``Bones`` is the half of ``PuppetCanvasEditor`` that has to do with bones; the editor asks it what is under the
pointer, hands it the gestures that begin there, and lets it paint. One gesture (``_Gesture``) is under way at a time;
like the editor's own it is shown at most once per display frame and is one undo step when it is let go.

* **选择.** A bone's body turns it, its tip is brought somewhere, its parent bending along (``skeleton.bone_reached``),
  and the end a bone does not share with its parent moves it. A bone a constraint holds is moved by what it reaches for.
* **骨骼.** A stroke is a new bone. From a bone's tip it is that bone's next one, from its body its child. What is seen
  is posed; the bone is stored where the picture at rest has what is under the pointer. With Alt an end is moved, and
  what is joined to it, in the picture at rest. In a picture that is one piece a new bone takes hold of it at once
  (``weights.auto_weights`` in the same undo step) unless its weights were painted by hand.
* **权重.** The chosen layer's mesh is tinted by how much it goes with the chosen bone; the brush adds, with Alt takes
  away. The dabs of a stroke go into a document of the gesture's own and are written when it is let go; the tint shows
  them at once, the picture afterwards. The brush's radius is the user's, in widget pixels.
"""
from __future__ import annotations

import math
from collections import namedtuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen, QPolygonF, QTransform

from ..i18n import tr
from ..playback import transform_gizmo
from .crop_shape_editor import GRAB
from .puppet_canvas_tools import PART_COLOURS

ALT, SHIFT, CONTROL = Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier
MOVED = 3.                              # widget px a press travels before it is a drag
SHORTEST = 8.                           # and a stroke, before it is a bone
TURN_STEP = 15.                         # degrees, with Shift
LEAST_REACH = 4.                        # widget px from a bone's head under which a direction means nothing
BODY = 6.                               # widget px beside a bone that still grab it
RADII = 8., 240.                        # of the brush, widget px
STRENGTH = .16                          # of one dab
DABS = 4                                # at most, per display frame: each works the layer's weights out anew
LEVELS = 10                             # shades of the tint
DIM = .5                                # opacity of the bones while another tool is on
HALO, WHITE = QColor(0, 0, 0, 150), QColor('#ffffff')

Hit = namedtuple('Hit', 'what part pin')    # as the editor's; ``what``: 'bone' (its body), 'tip', 'head'
ADDED, NUMBERED = '加骨骼', '骨骼 {number}'
DONE = {'bone': '转动「{name}」', 'tip': '拖动「{name}」', 'head': '移动「{name}」'}
MOVED_REST, PAINTED = '改「{name}」的位置', '刷「{name}」的权重'
NO_BONE, NO_WEIGHTS = '先选一根骨骼，再刷权重', '这一层还没有权重，先点卡片里的「自动权重」'
UNWEIGHTED = '骨骼加好了，但这张图算不出权重，它还带不动画面'


def _gap(a, b) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def _beside(spot, a, b) -> tuple[float, float]:
    """(how far ``spot`` is from the line a-b, where along it, 0..1)."""
    along = b - a
    length = along.x() ** 2 + along.y() ** 2
    share = 0. if length < 1e-9 else min(1., max(0., QPointF.dotProduct(spot - a, along) / length))
    return _gap(spot, a + along * share), share


def painted_by_hand(document, part_id) -> bool:
    return any(mesh['part'] == part_id and (mesh.get('weights') or {}).get('by_hand') for mesh in document['meshes'])


def weighted_mesh(document, part_id):
    return next((mesh for mesh in document['meshes'] if mesh['part'] == part_id and mesh.get('weights')), None)


# ---------------------------------------------------------------- gestures
class _Gesture:
    """What a press began. ``follow`` hears every place of the pointer, ``show`` is called once per display frame,
    ``let_go`` writes it, ``drop`` puts everything back."""
    what = ''

    def __init__(self, bones, spot, space):
        self.bones, self.editor, self.session = bones, bones.editor, bones.editor.session
        self.document, self.record, self.ms = self.session.document(), self.session.record(), self.session.source_ms()
        self.start = self.spot = spot
        self.pressed = space.layer(spot.x(), spot.y())
        self.moved = False

    def follow(self, spot, modifiers):
        self.spot = spot
        if not self.moved and _gap(spot, self.start) >= MOVED:
            self.moved = True
        return self.moved

    def away(self, space):
        """Canvas pixels the pointer has come since the press."""
        x, y = space.layer(self.spot.x(), self.spot.y())
        return x - self.pressed[0], y - self.pressed[1]

    def show(self):
        pass

    def let_go(self):
        pass

    def drop(self):
        self.session.drop_preview()

    def shown_document(self):
        """The document the marks are drawn from while it is under way."""
        return self.document


class _Pose(_Gesture):
    """A bone turned, brought somewhere by its tip, or moved by its head: keys at the playhead."""

    def __init__(self, bones, hit, spot, space):
        super().__init__(bones, spot, space)
        from ..puppet import skeleton
        self.bone, self.what, self.snap = hit.part.partition(':')[2], hit.what, False
        self.at = skeleton.bone_handles(self.document, self.record, self.ms)[self.bone]
        self.own = skeleton.bone_values(self.document, self.record, self.bone, self.ms)['rotation']
        self.name = bones.name(self.bone)
        held = next((item for item in self.document.get('ik') or () if self.bone in item['bones'] and item['mix'] > 0), None)
        if held is not None and self.what == 'bone':        # turning it would do nothing: the constraint turns it
            self.bone, self.what = held['bones'][-1], 'tip'
            self.at = skeleton.bone_handles(self.document, self.record, self.ms)[self.bone]
        if self.at['head'] == self.at['tail']:
            self.what = 'head'
        self.turned, self.angle, self.sign = 0., self._angle(space), 1
        if self.what == 'bone':             # under a mirrored parent its own turn goes the other way
            further = skeleton.bone_rotated(self.document, self.record, self.bone, self.ms, self.at['rotation'] + 1.)
            if skeleton.bone_values(self.document, further, self.bone, self.ms)['rotation'] < self.own:
                self.sign = -1

    def _angle(self, space):
        if _gap(space.point(*self.at['head']), self.spot) < LEAST_REACH:
            return None
        x, y = space.layer(self.spot.x(), self.spot.y())
        return math.degrees(math.atan2(y - self.at['head'][1], x - self.at['head'][0]))

    def follow(self, spot, modifiers):
        self.spot, self.snap = spot, bool(modifiers & SHIFT)
        space = self.editor._space()
        angle = None if space is None else self._angle(space)
        if angle is not None:               # every event counts, or a quick turn loses its way
            if self.angle is not None:
                self.turned += (angle - self.angle + 180.) % 360. - 180.
            self.angle = angle
        return super().follow(spot, modifiers)

    def posed(self):
        from ..puppet import skeleton
        space = self.editor._space()
        if space is None:
            return None
        if self.what == 'bone':
            own = self.own + self.sign * self.turned
            if self.snap:
                own = round(own / TURN_STEP) * TURN_STEP
            return skeleton.bone_keyed(self.record, self.bone, self.ms, rotation=own)
        dx, dy = self.away(space)
        place = skeleton.bone_reached if self.what == 'tip' else skeleton.bone_placed
        x, y = self.at['tail' if self.what == 'tip' else 'head']
        return place(self.document, self.record, self.bone, self.ms, (x + dx, y + dy))

    def show(self):
        record = self.posed()
        if record is not None:
            self.session.preview(record)

    def let_go(self):
        record = self.posed() if self.moved else None
        if record is None or not self.session.edit(tr(DONE[self.what], name=self.name), lambda document, _record: (document, record)):
            self.session.drop_preview()


class _Rest(_Gesture):
    """An end of a bone, and what is joined to it, somewhere else in the picture at rest."""
    what = 'rest'

    def __init__(self, bones, hit, spot, space):
        super().__init__(bones, spot, space)
        self.bone, self.end = hit.part.partition(':')[2], 'tail' if hit.what == 'tip' else 'head'
        self.name, self.back, self.now = bones.name(self.bone), bones.resting(self.bone), self.document
        bone = next(bone for bone in self.document['bones'] if bone['id'] == self.bone)
        at, aimed = bone[self.end], self.back(self.pressed)
        self.off = at[0] - aimed[0], at[1] - aimed[1]

    def show(self):
        from ..puppet import skeleton
        space = self.editor._space()
        if space is None or not self.moved:
            return
        x, y = self.back(space.layer(self.spot.x(), self.spot.y()))
        try:
            self.now = skeleton.bone_moved(self.document, self.bone, **{self.end: (x + self.off[0], y + self.off[1])})
        except skeleton.RigError:
            pass                            # on top of its other end: it stays where it was last

    def let_go(self):
        self.show()
        if self.now is not self.document:
            self.session.edit(tr(MOVED_REST, name=self.name), lambda _document, record: (self.now, record))

    def shown_document(self):
        return self.now


class _Draw(_Gesture):
    """A new bone. ``parent``: the one it hangs on, or None; ``first``: where it begins in the picture at rest."""
    what = 'draw'

    def __init__(self, bones, hit, spot, space):
        super().__init__(bones, spot, space)
        self.hit, self.parent = hit, None if hit is None else hit.part.partition(':')[2]
        self.back = bones.resting(self.parent)
        self.first, self.start = self.back(self.pressed), spot
        self.begin = spot
        if hit is not None and hit.what != 'bone':
            bone = next(bone for bone in self.document['bones'] if bone['id'] == self.parent)
            self.first = tuple(bone['tail' if hit.what == 'tip' else 'head'])
            self.begin = space.point(*bones.handles()[self.parent]['tail' if hit.what == 'tip' else 'head'])

    def let_go(self):
        space = self.editor._space()
        if space is None or _gap(self.spot, self.begin) < SHORTEST or not self.moved:
            self.session.select(None if self.hit is None else self.hit.part)
            return
        self.bones.add(self, self.back(space.layer(self.spot.x(), self.spot.y())))


class _Paint(_Gesture):
    """A stroke of the brush: dabs on the chosen layer for the chosen bone."""
    what = 'paint'

    def __init__(self, bones, spot, space, take):
        super().__init__(bones, spot, space)
        self.layer, self.bone, self.take = self.session.layer_part(), bones.chosen(), take
        self.now, self.last, self.moved = self.document, None, True
        self.reach = bones.radius / space.scale()
        self.path = [self.pressed]
        self.mesh = bones.posed_mesh(self.document, self.layer['id'])
        self.show()

    def follow(self, spot, modifiers):
        space = self.editor._space()
        if space is not None:
            self.path.append(space.layer(spot.x(), spot.y()))
        return super().follow(spot, modifiers)

    def show(self):
        """Dab along what the pointer went since the last frame."""
        from ..puppet import weights
        if not self.path or self.mesh is None:
            return
        spots, step = [], self.reach * .35
        at = self.last
        for place in self.path:
            if at is None:
                spots.append(place)
                at = place
                continue
            while math.dist(at, place) >= step and len(spots) < 400:
                share = step / math.dist(at, place)
                at = at[0] + (place[0] - at[0]) * share, at[1] + (place[1] - at[1]) * share
                spots.append(at)
        self.path, self.last = [], at
        # A quick stroke: fewer dabs, each as strong as those it stands for.
        every = max(1, math.ceil(len(spots) / DABS))
        for spot in spots[::every]:
            self.now = weights.painted(self.now, self.layer['id'], self.bone, self.bones.rest_of(self.mesh, spot), self.reach,
                                       (-1 if self.take else 1) * min(.9, STRENGTH * every))

    def let_go(self):
        self.show()
        if self.now is self.document:
            return
        part = self.layer['id']
        made = dict(self.now, meshes=[dict(mesh, weights=dict(mesh['weights'], by_hand=True)) if mesh['part'] == part
                                      and mesh.get('weights') else mesh for mesh in self.now['meshes']])
        self.session.edit(tr(PAINTED, name=self.bones.name(self.bone)), lambda _document, record: (made, record))

    def shown_document(self):
        return self.now


# ---------------------------------------------------------------- the editor's half
class Bones:
    def __init__(self, editor):
        self.editor, self.gesture = editor, None
        self.radius = 42.
        self._mesh = self._tint = self._held = None

    # ---- where they are
    def there(self):
        document = self.editor.session.document()
        return bool(document and document.get('bones'))

    def _document(self):
        return self.gesture.shown_document() if self.gesture is not None else self.editor.session.document()

    def handles(self):
        """``skeleton.bone_handles`` of what is shown; without the bones the user has hidden."""
        session, document = self.editor.session, self._document()
        if not document or not document.get('bones'):
            return {}
        state = document, session.shown(), session.source_ms()
        known = self._held
        if known is None or known[0][0] is not state[0] or known[0][1] is not state[1] or known[0][2] != state[2]:
            from ..puppet import skeleton
            known = self._held = state, skeleton.bone_handles(*state)
        return {bone: at for bone, at in known[1].items() if bone not in session.hidden_bones}

    def chosen(self):
        kind, _colon, bone = (self.editor.session.selected or '').partition(':')
        return bone if kind == 'bone' else None

    def name(self, bone):
        found = next((item for item in self.editor.session.document().get('bones') or () if item['id'] == bone), None)
        return '' if found is None else found['name'] or str(tr('骨骼'))

    def colours(self):
        return {part.id.partition(':')[2]: QColor(PART_COLOURS[part.colour]) for part in self.editor.session.parts() if part.kind == 'bone'}

    def _state(self):
        from ..puppet import pose
        session = self.editor.session
        document = session.document()
        return document, pose.state_at(document, session.shown(), session.source_ms())

    def resting(self, bone):
        """The function that turns a canvas place as it is shown into the one the picture at rest has there, for what
        ``bone`` carries (None: no bone)."""
        from ..puppet import pose, skeleton
        document, state = self._state()
        m = pose.root_matrix(document, state.root)
        found = skeleton.of(document)
        if bone is not None and found is not None and state.skins:
            m = skeleton.product(m, state.skins[found.index[bone]] or skeleton.IDENTITY)
        undone = skeleton.inverse(m) or skeleton.IDENTITY
        return lambda place: skeleton.moved(undone, place)

    def unmoved(self, layer):
        """The function that turns a canvas place this layer shows now into the one it has there at rest: the root, its
        bones and what the parameters move undone, not its pins and its warp."""
        from ..puppet import pose, skeleton
        document, state = self._state()
        if weighted_mesh(document, layer) is not None:
            mesh = self.posed_mesh(document, layer)
            return lambda place: self.rest_of(mesh, place)
        m, part = pose.root_matrix(document, state.root), state.parts.get(layer)
        if part is not None and part[0] is not None:
            m = skeleton.product(m, part[0])
        undone = skeleton.inverse(m) or skeleton.IDENTITY
        return lambda place: skeleton.moved(undone, place)

    def hit(self, spot, space):
        """The end of a bone under a widget point, else the body of one; the chosen bone's first. Or None."""
        chosen, ends, bodies = self.chosen(), [], []
        tips = {}
        handles = self.handles()
        posing = self.editor.tool == 'select'
        parents = {bone['id']: bone.get('parent') for bone in (self._document() or {}).get('bones') or ()}
        for bone, at in handles.items():
            head, tail = space.point(*at['head']), space.point(*at['tail'])
            tips[bone] = tail
            part = 'bone:' + bone
            if _gap(spot, tail) <= GRAB and at['head'] != at['tail']:
                ends.append((bone != chosen, 0, _gap(spot, tail), Hit('tip', part, None)))
            joined = parents.get(bone) in handles and math.dist(handles[parents[bone]]['tail'], at['head']) < .5
            if _gap(spot, head) <= GRAB and not (posing and joined):
                ends.append((bone != chosen, 1, _gap(spot, head), Hit('head', part, None)))
            away, _share = _beside(spot, head, tail)
            if away <= BODY:
                bodies.append((bone != chosen, away, Hit('bone', part, None)))
        if ends:
            return min(ends, key=lambda found: found[:3])[3]
        return min(bodies, key=lambda found: found[:2])[2] if bodies else None

    # ---- the pointer
    def press(self, event, spot, space, hit):
        """Begin what a press means with the tool 骨骼 or 权重, or with 选择 on a bone (``hit``: what is there, or None)."""
        tool, session, modifiers = self.editor.tool, self.editor.session, event.modifiers()
        if tool == 'weight':
            if modifiers & CONTROL:
                if hit is not None:
                    session.select(hit.part)
            elif self.can_paint(say=True):
                self.gesture = _Paint(self, spot, space, bool(modifiers & ALT))
        elif tool == 'bone' and not modifiers & ALT:
            self.gesture = _Draw(self, hit, spot, space)
        elif hit is not None and (tool != 'bone' or hit.what != 'bone'):
            if session.selected != hit.part:
                session.select(hit.part)
            self.gesture = (_Rest if tool == 'bone' else _Pose)(self, hit, spot, space)

    def follow(self, spot, modifiers):
        if self.gesture.follow(spot, modifiers):
            self.editor._pace()

    def stale(self):
        """The puppet under the gesture is another one now."""
        session = self.editor.session
        return session.record() is not self.gesture.record or session.document() is not self.gesture.document

    def let_go(self):
        if self.stale():
            self.drop()
            return
        gesture, self.gesture = self.gesture, None
        gesture.let_go()

    def drop(self):
        gesture, self.gesture = self.gesture, None
        if gesture is not None:
            gesture.drop()

    # ---- a new bone
    def add(self, stroke, tail):
        """Hand the bone that was drawn to the editor, which waits for the picture when its alpha is needed."""
        from .puppet_canvas import _Adding
        adding = _Adding('bone', None, [stroke.begin, stroke.spot], [stroke.first, tail])
        adding.parent = stroke.parent
        self.editor._add(adding)

    def holds_at_once(self, document) -> bool:
        """Whether a new bone takes hold of the picture by itself: one piece, and nobody painted its weights."""
        return len(document['parts']) == 1 and not painted_by_hand(document, document['parts'][0]['id'])

    def write(self, adding, alpha):
        from ..puppet import skeleton
        session = self.editor.session
        document = session.document()
        taken, number = {bone['name'] for bone in document.get('bones') or ()}, len(document.get('bones') or ()) + 1
        while tr(NUMBERED, number=number) in taken:
            number += 1
        added, failed = [], []

        def change(document, record):
            made, bone = skeleton.add_bone(document, *adding.places, parent=adding.parent, name=str(tr(NUMBERED, number=number)))
            added.append(bone)
            if self.holds_at_once(document):
                from ..puppet import weights
                try:
                    if alpha is None:
                        raise skeleton.RigError('missing')
                    made = weights.auto_weights(made, document['parts'][0]['id'], [item['id'] for item in made['bones']], alpha)
                except skeleton.RigError:
                    failed.append(bone)
            return made, record
        if session.edit(tr(ADDED), change):
            session.select('bone:' + added[0])
            if failed:
                session.say(UNWEIGHTED)

    # ---- weights
    def can_paint(self, say=False) -> bool:
        session = self.editor.session
        document, layer = session.document(), session.layer_part()
        if layer is None or weighted_mesh(document, layer['id']) is None:
            if say:
                session.say(NO_WEIGHTS)
            return False
        if self.chosen() is None:
            if say:
                session.say(NO_BONE)
            return False
        return True

    def begin_painting(self):
        """权重 is picked: a layer and a bone are chosen when none are, so that the brush works at once."""
        session = self.editor.session
        document, bone = session.document(), self.chosen()
        layer = session.layer_part()
        if layer is None or weighted_mesh(document, layer['id']) is None:
            found = [part for part in session.layers() if weighted_mesh(document, part['id']) is not None]
            found.sort(key=lambda part: bone not in weighted_mesh(document, part['id'])['weights']['bones'])
            if layer is None and found:
                session.select_layer(found[0]['id'])
                layer = found[0]
        if bone is None and layer is not None and weighted_mesh(document, layer['id']) is not None:
            session.select('bone:' + weighted_mesh(document, layer['id'])['weights']['bones'][0])

    def grow(self, steps):
        self.radius = min(max(self.radius * 1.12 ** steps, RADII[0]), RADII[1])
        self.editor._show_cursor()

    def posed_mesh(self, document, part_id):
        """(the vertices at rest, where they are shown, the triangles, what turns each one's surroundings) of a weighted
        layer, canvas pixels."""
        mesh, session = weighted_mesh(document, part_id), self.editor.session
        if mesh is None:
            return None
        state = mesh['vertices'], mesh['weights'].get('data'), session.shown(), session.source_ms()
        known = self._mesh
        if known is None or any(a is not b for a, b in zip(known[0][:3], state[:3])) or known[0][3] != state[3]:
            import numpy as np
            from ..puppet import pose, skeleton, weights
            found = pose.state_at(document, session.shown(), session.source_ms())
            rest = np.asarray(mesh['vertices'], float).reshape(-1, 2)
            held = weights.weights_of(mesh)
            total = held.sum(axis=1, keepdims=True)
            share = np.divide(held, total, out=np.zeros_like(held), where=total > 0)
            index = skeleton.of(document).index
            skins = np.array([found.skins[index[name]] or skeleton.IDENTITY for name in mesh['weights']['bones']])
            m = share @ skins + (1 - share.sum(axis=1, keepdims=True)) * skeleton.IDENTITY     # one matrix a vertex
            whole, part = pose.root_matrix(document, found.root), found.parts.get(part_id)
            if part is not None and part[0] is not None:
                whole = skeleton.product(whole, part[0])
            turned = np.stack([m[:, [0, 2]], m[:, [1, 3]]], axis=1)                             # (n, 2, 2)
            outer = np.array([[whole[0], whole[2]], [whole[1], whole[3]]])
            now = ((turned @ rest[:, :, None])[:, :, 0] + m[:, 4:]) @ outer.T + whole[4:]
            known = self._mesh = state, (rest, now, np.asarray(mesh['triangles'], int).reshape(-1, 3), outer @ turned)
        return known[1]


    @staticmethod
    def rest_of(mesh, place):
        """Where the mesh at rest has what is shown at ``place``: by the vertex that is nearest there."""
        rest, now, _triangles, turned = mesh
        near = int(((now - place) ** 2).sum(axis=1).argmin())
        (a, c), (b, d) = turned[near].tolist()
        dx, dy = (place - now[near]).tolist()
        size = a * d - b * c
        if abs(size) > 1e-6:
            dx, dy = (d * dx - c * dy) / size, (a * dy - b * dx) / size
        return float(rest[near][0]) + dx, float(rest[near][1]) + dy

    # ---- marks
    def cursor(self, hit):
        tool = self.editor.tool
        if tool == 'weight':
            from .paint_tools import brush_cursor
            return brush_cursor(2 * self.radius, self.editor.scene().devicePixelRatioF())
        if tool == 'bone':
            return Qt.CursorShape.CrossCursor
        if hit.what == 'bone':
            return transform_gizmo.cursor_for(transform_gizmo.Hit('rotate'), QRectF(), QTransform())
        return Qt.CursorShape.SizeAllCursor

    def hint(self):
        """The name of the hint of the tool, or of the gesture."""
        if self.gesture is not None and self.gesture.what == 'bone':
            return 'turn'
        if self.editor.tool == 'weight' and not self.can_paint():
            return 'no_weights'
        return self.editor.tool

    def paint(self, painter, space):
        """The tint of the weights or a frame round the chosen layer, then every bone; [(name, colour, spots)] of those
        whose names are to be said."""
        handles, chosen, tool = self.handles(), self.chosen(), self.editor.tool
        if tool == 'weight' and self.can_paint():
            self._paint_tint(painter, space, self.colours().get(chosen, WHITE))
        elif self.editor.session.layer is not None:
            self._paint_frame(painter, space)
        over = self.editor.over.part.partition(':')[2] if self.editor.over is not None and self.editor.over.what in DONE else None
        colours, tags = self.colours(), []
        for bone in sorted(handles, key=lambda bone: (bone == chosen, bone == over)):
            spots = [space.point(*handles[bone]['head']), space.point(*handles[bone]['tail'])]
            colour, lit = colours.get(bone, WHITE), bone in (chosen, over)
            painter.setOpacity(1. if lit or tool in ('bone', 'select') else DIM)
            paint_bone(painter, colour, *spots, bone == chosen)
            if lit:
                tags.append((self.name(bone), colour, spots))
        painter.setOpacity(1.)
        if isinstance(self.gesture, _Draw) and _gap(self.gesture.spot, self.gesture.begin) >= SHORTEST:
            self.paint_waiting(painter, (self.gesture.begin, self.gesture.spot))
        return tags

    def paint_waiting(self, painter, spots):
        """A bone that is being drawn, or waits for the picture, in the colour it will have."""
        count = len((self.editor.session.document() or {}).get('bones') or ())
        paint_bone(painter, QColor(PART_COLOURS[count % len(PART_COLOURS)]), *spots, True)

    def _paint_frame(self, painter, space):
        """A dashed line round the chosen layer, where it is now."""
        from ..puppet import pose, skeleton
        document, state = self._state()
        layer = self.editor.session.layer_part()
        left, top, width, height = layer['rect']
        corners = [(left, top), (left + width, top), (left + width, top + height), (left, top + height)]
        if weighted_mesh(document, layer['id']) is not None:
            now = self.posed_mesh(document, layer['id'])[1]
            (left, top), (right, bottom) = now.min(axis=0).tolist(), now.max(axis=0).tolist()
            corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
        else:
            m, part = pose.root_matrix(document, state.root), state.parts.get(layer['id'])
            if part is not None and part[0] is not None:
                m = skeleton.product(m, part[0])
            corners = [skeleton.moved(m, corner) for corner in corners]
        shape = QPolygonF([space.point(*corner) for corner in corners])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for colour, width, style in ((HALO, 3., Qt.PenStyle.SolidLine), (WHITE, 1.4, Qt.PenStyle.DashLine)):
            painter.setPen(QPen(colour, width, style))
            painter.drawPolygon(shape)

    def _paint_tint(self, painter, space, colour):
        """Each triangle in the bone's colour, the more the more it goes with the bone."""
        document, layer, bone = self._document(), self.editor.session.layer_part()['id'], self.chosen()
        mesh = weighted_mesh(document, layer)
        posed = self.gesture.mesh if isinstance(self.gesture, _Paint) else self.posed_mesh(document, layer)
        state = mesh['weights'], id(posed[1]), bone, space.key()
        if self._tint is None or self._tint[0][0] is not state[0] or self._tint[0][1:] != state[1:]:
            from ..puppet import weights
            names = mesh['weights']['bones']
            now, triangles = posed[1:3]
            held = weights.weights_of(mesh)
            share = held[:, names.index(bone)] / held.sum(axis=1).clip(1e-9) if bone in names else held[:, 0] * 0
            points = [space.point(float(x), float(y)) for x, y in now]
            shades, lines = [QPainterPath() for _level in range(LEVELS + 1)], QPainterPath()
            levels = (share[triangles].mean(axis=1) * LEVELS).round().astype(int).clip(0, LEVELS)
            for corners, level in zip(triangles.tolist(), levels.tolist()):
                piece = QPolygonF([points[k] for k in corners])
                lines.addPolygon(piece)
                if level:
                    shades[level].addPolygon(piece)
                    shades[level].closeSubpath()
            self._tint = state, shades, lines
        _state, shades, lines = self._tint
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing, False)       # no light seams between the triangles
        painter.setPen(Qt.PenStyle.NoPen)
        for level, path in enumerate(shades):
            if level and not path.isEmpty():
                painter.setBrush(QColor(colour.red(), colour.green(), colour.blue(), round(205 * level / LEVELS)))
                path.setFillRule(Qt.FillRule.WindingFill)
                painter.drawPath(path)
        painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 46), 1.))
        painter.drawPath(lines)



def paint_bone(painter, colour, head, tail, chosen):
    """A slim shape from the joint at ``head``, widest a little after it, to the tip."""
    along = tail - head
    length = math.hypot(along.x(), along.y())
    if length >= 2.:
        along, half = along / length, min(6.5 if chosen else 5., max(2., length * .09))
        across = QPointF(-along.y(), along.x()) * half
        broad = head + along * min(length * .22, 18.)
        shape = QPainterPath(head)
        for spot in (broad + across, tail, broad - across):
            shape.lineTo(spot)
        shape.closeSubpath()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(HALO, 4.5 if chosen else 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(shape)
        painter.setPen(QPen(WHITE if chosen else colour.darker(150), 1.4 if chosen else 1., Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QColor(colour.red(), colour.green(), colour.blue(), 255 if chosen else 225))
        painter.drawPath(shape)
    for spot, radius in (*(((tail, 4.),) if length >= 2. and chosen else ()), (head, 5. if chosen else 4.)):
        painter.setPen(QPen(HALO, 4.5))
        painter.setBrush(WHITE)
        painter.drawEllipse(spot, radius, radius)
        painter.setPen(QPen(colour, 2.))
        painter.drawEllipse(spot, radius, radius)
