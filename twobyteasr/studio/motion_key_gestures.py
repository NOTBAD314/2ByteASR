"""One selection and one source-time gesture across all rows in the transform card."""
from copy import deepcopy

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QRubberBand

from ..timeline import layer3d
from .keyframe_live_preview import LivePreview
from .video_keyframe_editor import MOTION, batch_command, property_command
from .video_property_keys import GROUPS

FIELDS = {**GROUPS, **{key: (key,) for key in ('position_z', 'orientation', 'rotation_x', 'rotation_y')}}
SPACE = set(FIELDS) - set(GROUPS)


def curves(clip):
    effects = clip.effects or {}
    return {**(effects.get(MOTION) or {}), **((effects.get(layer3d.KEY) or {}).get('keys') or {})}


def edit(clip, remove, insert):
    """Only touch selected axes. Moving onto a different key must not destroy it."""
    before = curves(clip)
    motion = dict(clip.effects.get(MOTION) or {})
    space = dict(clip.effects.get(layer3d.KEY) or {})
    spatial = dict(space.get('keys') or {})
    for name, fields in FIELDS.items():
        times = {ms for row, ms in remove if row == name}
        for field in fields:
            points = {p[0]: p for p in before.get(field, ()) if p[0] not in times}
            for point in insert.get(field, ()):
                if remove and point[0] in points:
                    return {}
                points[point[0]] = point
            dest = spatial if name in SPACE else motion
            if points:
                dest[field] = [points[t] for t in sorted(points)]
            else:
                dest.pop(field, None)
    changes = {}
    if motion != (clip.effects.get(MOTION) or {}):
        changes[MOTION] = motion
    if spatial != (space.get('keys') or {}):
        if spatial:
            space['keys'] = spatial
        else:
            space.pop('keys', None)
        changes[layer3d.KEY] = space
    return changes


def shifted(data, delta):
    return {k: [[ms + delta, *rest] for ms, *rest in points] for k, points in data.items()}


class MotionGestures:
    def __init__(self, owner):
        self.owner = owner
        self.page = owner.page
        self.selection = set()
        self.band = QRubberBand(QRubberBand.Rectangle, owner)
        self.live = LivePreview(owner)
        self.start = self.pinned = None
        self.delta = 0

    def select(self, items):
        self.selection = items
        self.pinned = None
        for strip in self.owner.strips():
            strip.update()

    def visible(self):
        for name, row in self.owner.rows.items():
            if name in FIELDS and not row.isHidden():
                for ms in row.track.times():
                    yield name, ms

    def collect(self):
        result = {}
        for field, points in curves(self.owner.clip).items():
            group = next((name for name, names in FIELDS.items() if field in names), None)
            chosen = [p for p in points if (group, p[0]) in self.selection]
            if chosen:
                result[field] = chosen
        return result

    def apply(self, changes, label, chosen):
        track, clip = self.page._selected_video_clip()
        if not changes or clip is None or clip is not self.owner.clip or self.owner._locked(clip):
            return
        parts = [property_command(self.page.project, track.id, clip.id, k, clip.effects.get(k), v, label)
                 for k, v in changes.items()]
        self.page.undo_stack.push(batch_command(parts, label))
        self.owner.refresh(force=True)
        self.select(chosen)

    def shortcut(self, seq):
        clip = self.owner.clip
        if self.start is not None or seq == 'Esc':
            self.cancel()
            self.select(set())
        elif clip is None:
            return
        elif seq == 'Ctrl+A':
            self.select(set(self.visible()))
        elif seq in ('Ctrl+C', 'Ctrl+X'):
            data = self.collect()
            if data:
                first = min(p[0] for points in data.values() for p in points)
                self.page._motion_key_clipboard = deepcopy(shifted(data, -first))
                if seq == 'Ctrl+X':
                    self.shortcut('Del')
        elif seq == 'Ctrl+V':
            source = getattr(self.page, '_motion_key_clipboard', None)
            if not source:
                return
            at = self.owner.stamp if self.owner.stamp is not None else clip.source_in_ms
            data = shifted(source, at)
            if any(not clip.source_in_ms <= p[0] < clip.source_out_ms for pts in data.values() for p in pts):
                return
            if SPACE.intersection(data) and not (clip.effects.get(layer3d.KEY) or {}).get('enabled'):
                return
            picked = {(name, p[0]) for name, fields in FIELDS.items() for f in fields for p in data.get(f, ())}
            self.apply(edit(clip, set(), data), '粘贴变换关键帧', picked)
        elif seq in ('Del', 'Backspace') and self.selection:
            self.apply(edit(clip, self.selection.intersection(self.visible()), {}), '删除变换关键帧', set())

    def cancel(self):
        self.start = self.origin = None
        self.delta = 0
        self.band.hide()
        if self.live.stop():
            self.live.resync()

    def combine(self, hit):
        if self.mods & Qt.ControlModifier:
            return self.original ^ hit
        if self.mods & Qt.ShiftModifier:
            return self.original | hit
        return hit

    def press(self, strip, event):
        self.cancel()
        self.owner.refresh()
        if self.owner.clip is None:
            return
        strip.setFocus(Qt.MouseFocusReason)
        pos = event.position().toPoint()
        self.start = strip.mapTo(self.owner, pos)
        self.origin = self.owner.clip.effects
        self.mods = event.modifiers()
        self.original = self.selection.intersection(self.visible())
        self.selection = self.original
        self.hit = None
        self.moved = False
        self.owner.select(strip.name)
        if strip.name in FIELDS:
            ms = min(strip.times(), key=lambda t: abs(strip.x_of(t) - pos.x()), default=None)
            if ms is not None and abs(strip.x_of(ms) - pos.x()) <= 6 and abs(strip.key_y(ms) - pos.y()) <= 8:
                self.hit = (strip.name, ms)
        if self.hit is None:
            self.select(self.combine(set()))
        elif self.mods & (Qt.ControlModifier | Qt.ShiftModifier) or self.hit not in self.selection:
            self.select(self.combine({self.hit}))

    def move(self, strip, event):
        if self.start is None:
            return
        clip = self.owner.clip
        if clip is None or self.origin is not clip.effects:
            self.cancel()
            return
        point = strip.mapTo(self.owner, event.position().toPoint())
        if not self.moved and (point - self.start).manhattanLength() < 3:
            return
        self.moved = True
        if self.hit is None:
            box = QRect(self.start, point).normalized()
            self.band.setGeometry(box)
            self.band.show()
            picked = set()
            for name, ms in self.visible():
                lane = self.owner.rows[name].track
                center = QPoint(round(lane.x_of(ms)), round(lane.key_y(ms)))
                if box.contains(lane.mapTo(self.owner, center)):
                    picked.add((name, ms))
            self.select(self.combine(picked))
        elif self.hit in self.selection and not self.owner._locked(clip):
            anchor = self.hit[1]
            x = strip.x_of(anchor) + point.x() - self.start.x()
            snap = [clip.source_in_ms, clip.source_out_ms - 1]
            if self.owner.stamp is not None:
                snap.append(self.owner.stamp)
            closest = min(snap, key=lambda t: abs(strip.x_of(t) - x))
            target = closest if abs(strip.x_of(closest) - x) <= 4 else strip.ms_at(x)
            stamps = [ms for _, ms in self.selection]
            self.delta = max(clip.source_in_ms - min(stamps),
                             min(clip.source_out_ms - 1 - max(stamps), target - anchor))
            changes = edit(clip, self.selection, shifted(self.collect(), self.delta))
            if not changes:
                self.delta = 0
            if changes:
                self.live.queue(lambda: changes)
            elif self.live.stop():
                self.live.resync()
            for lane in self.owner.strips():
                lane.update()

    def release(self, strip, event):
        self.move(strip, event)
        if self.start is None:
            return
        delta = self.delta
        self.cancel()
        if delta:
            changes = edit(self.owner.clip, self.selection, shifted(self.collect(), delta))
            self.apply(changes, '移动变换关键帧', {(name, t + delta) for name, t in self.selection})
        elif not self.moved and self.hit in self.selection and self.hit[0] in GROUPS:
            if not self.mods & (Qt.ControlModifier | Qt.ShiftModifier):
                self.select({self.hit})
            self.pinned = self.hit[1]
            self.owner.key_picked.emit(*self.hit)
            if self.owner.ease:
                self.owner.ease.refresh()
        elif not self.selection:
            self.owner.key_cleared.emit()


class KeyLaneInput:
    def owns_shortcut(self, sequence):
        return sequence in {'Ctrl+A', 'Ctrl+C', 'Ctrl+X', 'Ctrl+V', 'Delete', 'Del', 'Backspace', 'Esc'}

    def event(self, event):
        if event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            seq = QKeySequence(event.keyCombination()).toString(QKeySequence.PortableText)
            if self.owns_shortcut(seq):
                event.accept()
                if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
                    self.owner.gestures.shortcut(seq)
                return True
        return super().event(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.owner.gestures.press(self, event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.owner.gestures.move(self, event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.owner.gestures.release(self, event)
