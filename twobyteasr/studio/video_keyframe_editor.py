"""Source-time keyframe lanes for the Video inspector and composition clock."""
from __future__ import annotations

from dataclasses import dataclass, replace

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QUndoCommand
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from ..playback.video_effects_catalog import CATALOG, Parameter
from ..timeline.video_keyframes import FIELDS, FX, MOTION, sample, sampled_effects, sampled_transform
from ..timeline.clip_time_mapper import project_to_source, source_to_project
# 2026-12-04 merge: sampling lives in timeline.video_keyframes (Codex export work); the
# keyframe tools' easing (bezier / hold) and modifiers (bounce / spring) are sampled there too.
from ..timeline import easing, keyframe_modifiers
from ..timeline.video_keyframes import FIELD_BY_KEY, MODIFIERS
from ..timeline.object_masks import EFFECT_KEY, EASINGS, Key, ObjectMask, Shape, eased, mask_command
from ..timeline.studio_clip_edit import video_track_locked


# The buttons: the four legacy curves and 定格 (hold). Bezier curves have no button;
# they come from the influence sliders, presets and graph handles.
CURVES = dict(zip((*EASINGS, easing.HOLD), ('线性', '缓入', '缓出', '缓入缓出', '定格')))



def sample_layer(layer):
    effects = layer.get('effects') or {}
    stamp = layer['source_ms']
    filtered = sampled_effects(effects, stamp)
    if not effects.get(MOTION) and filtered is effects:
        return layer
    fx = dict(layer.get('transition_fx') or {})
    transform = sampled_transform(layer['transform'], effects, stamp)
    if stage := fx.get('catalog'):
        fx['catalog'] = dict(stage, stack=filtered.get(FX, []),
                             transform=sampled_transform(stage['transform'], effects, stamp))
    if effects.get(MOTION, {}).get('opacity'):
        transform = dict(transform, opacity=transform['opacity']*fx.get('opacity', 1.))
    return dict(layer, keyframe_source=(layer['transform'], effects), effects=filtered, transform=transform, transition_active=bool(layer.get("transition_active") or filtered is not effects), transition_fx=fx)


def bind_video_clock(page):
    if getattr(page, '_source_keyframe_clock', False):
        return
    get_layers = page._multitrack_preview_layers

    def layers(clock):
        result = []
        for layer in get_layers(clock):
            sampled = sample_layer(layer)
            live = page._video_transform_preview_overrides.get(layer.get('clip_id'))
            if live and sampled is not layer:
                # A value being dragged or typed wins over its keyframes until it is committed.
                sampled = dict(sampled, keyframe_source=None, transform=dict(sampled['transform'], **{
                    field.key: layer['transform'][field.key] for field in FIELDS if field.key in live}))
            result.append(sampled)
        return result
    page._multitrack_preview_layers = layers
    page._source_keyframe_clock = True


@dataclass(frozen=True)
class Lane:
    group: str
    identity: str
    title: str
    points: tuple
    field: Parameter | None = None
    base: object = None
    span: tuple | None = None
    mask: ObjectMask | None = None
    partner: 'Lane | None' = None

    @property
    def token(self):
        return self.group, self.identity, self.field.key if self.field else ''


def lanes_for(clip):
    effects = clip.effects or {}
    rows = [Lane('motion', '', field.label, tuple(effects.get(MOTION, {}).get(field.key, ())),
                 field, getattr(clip.transform, field.key)) for field in FIELDS]
    for number, record in enumerate(effects.get(EFFECT_KEY, ()), 1):
        try:
            mask = ObjectMask.from_dict(record)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        rows.append(Lane('mask', mask.id, f'蒙版 {number} · 轮廓', tuple((key.ms, key.shape, key.ease)
            for key in mask.keys), span=(mask.start_ms, mask.end_ms), mask=mask))
    for effect in effects.get(FX, ()):
        preset = CATALOG.get(effect.get('id'))
        if not preset or not effect.get('instance'):
            continue
        identity = effect['instance']
        rows.append(Lane('range', identity, preset.title+' · 区间', (), span=(
            effect.get('start_ms', clip.source_in_ms), effect.get('end_ms', clip.source_out_ms))))
        for field in preset.parameters:
            keys = effect.get('source_keys', {}).get(field.key)
            if keys is None:
                stamps = {min(clip.source_out_ms-1, clip.source_in_ms + round(float(phase)*
                    (clip.source_out_ms-clip.source_in_ms))): field.clean(value)
                    for phase,value in effect.get('keyframes', {}).get(field.key, ())}
                keys = [(ms, val, 'linear') for ms,val in sorted(stamps.items())]
            rows.append(Lane('effect', identity, preset.title+' / '+field.label, tuple(keys), field,
                             field.clean(effect.get('params', {}).get(field.key, field.default))))
    return rows


AXES = (('position_x', 'position_y', '位置'), ('scale_x', 'scale_y', '缩放'))


def merge_axes(rows):
    """One row for 位置 and one for 缩放: X carries the row, Y rides along as ``partner``.

    Both axes get the same key times (a time only one axis had is filled with the other's
    value there), so a diamond always means "this property is keyed here".
    """
    motion = {lane.field.key: lane for lane in rows if lane.group == 'motion' and lane.field}
    merged, skipped = [], set()
    for lane in rows:
        if lane.group != 'motion' or not lane.field:
            merged.append(lane); continue
        pair = next((axes for axes in AXES if lane.field.key in axes[:2]), None)
        if pair is None or pair[0] not in motion or pair[1] not in motion:
            merged.append(lane); continue
        if lane.field.key in skipped:
            continue
        first, second = motion[pair[0]], motion[pair[1]]
        skipped.update(pair[:2])
        ease = {ms: curve for ms, _, curve in second.points}
        ease.update({ms: curve for ms, _, curve in first.points})
        def filled(axis):
            return tuple((ms, sample(axis.points, ms, axis.base), ease[ms]) for ms in sorted(ease))
        merged.append(replace(first, title=pair[2], points=filled(first),
                              partner=replace(second, points=filled(second))))
    return merged


def _partner_points(lane, points, values):
    """The other axis after the same edit: same times and easing, its own values."""
    other = lane.partner
    old = {ms: value for ms, value, _ in other.points}
    before, after = {point[0] for point in lane.points}, {point[0] for point in points}
    gone, new = sorted(before-after), sorted(after-before)
    moved = dict(zip(new, gone)) if len(gone) == len(new) else {}
    def value(ms):
        if values and ms in values: return values[ms]
        if ms in old: return old[ms]
        if ms in moved: return old[moved[ms]]
        return sample(other.points, ms, other.base)
    return [[ms, other.field.clean(value(ms)), curve] for ms, _, curve in points]


MERGE_ID = 0x4B46  # 'KF': consecutive edits of one drag gesture merge into one undo step


def property_command(project, track_id, clip_id, name, before, after, label, merge=None):
    """Undoable write of ``clip.effects[name]``.

    ``merge`` (any hashable) lets a drag commit throttled live updates that collapse into
    one undo step: a pushed command with the same key replaces the previous one's result.
    """
    from ..projects.studio_runtime_state import DirtyDomain, media_state_for

    class Edit(QUndoCommand):
        def journal_delta(self, project, changes):
            track, clip = self.location
            result = []
            changes({name: self.old} if self.old_present else {}, {name: after} if after else {},
                    ['video_tracks', track, 'clips', clip, 'effects'], result)
            return result

        def id(self):
            return MERGE_ID if merge is not None else -1

        def mergeWith(self, other):
            if (merge is None or getattr(other, 'merge_key', None) != merge or other.name != name
                    or getattr(other, 'clip_key', None) != self.clip_key):
                return False
            self.after = other.after
            return True

        def write(self, value):
            found = next(((ti, ci, clip) for ti, track in enumerate(project.video_tracks) if track.id == track_id
                          for ci, clip in enumerate(track.clips) if clip.id == clip_id), None)
            if found is None:
                raise ValueError('关键帧目标片段已不存在')
            ti, ci, target = found
            self.location = ti, ci
            if not hasattr(self, 'old_present'):
                self.old_present, self.old = name in target.effects, target.effects.get(name)
            dirty = (DirtyDomain.VIDEO_KEYFRAMES if name == MOTION else DirtyDomain.VIDEO_COMPOSITION) | DirtyDomain.AUTOSAVE
            with media_state_for(project).transaction(project, action_id='video_keyframe', dirty=dirty, snapshot_cues=False,
                                                affected_sequence_ids=(clip_id,)) as txn:
                txn.keyframe_change = target, target.effects
                effects = dict(target.effects)
                if value or self.restoring and self.old_present:
                    effects[name] = self.old if self.restoring else value
                else:
                    effects.pop(name, None)
                target.effects = effects

        def redo(self):
            self.restoring = False
            self.write(self.after)

        def undo(self):
            self.restoring = True
            self.write(self.before)

    command = Edit(label)
    command.name, command.before, command.after, command.merge_key = name, before, after, merge
    command.clip_key = (track_id, clip_id)
    return command


def batch_command(parts, label):
    """Several ``property_command`` writes as one undo step (multi-property key edits)."""
    if len(parts) == 1:
        return parts[0]

    class Batch(QUndoCommand):
        def journal_delta(self, project, changes):
            return [record for part in parts for record in part.journal_delta(project, changes)]

        def redo(self):
            for part in parts:
                part.redo()

        def undo(self):
            for part in reversed(parts):
                part.undo()

    return Batch(label)


def edited_property(clip, lane, *, points=None, span=None, partner_values=None):
    """(effects name, its value now, its value with the edit) of a motion / effect row.

    ``edit_command`` writes it; a drag shows it first without writing (``keyframe_live_preview``).
    """
    if points is not None:
        points = [[int(ms), lane.field.clean(value), curve] for ms,value,curve in points]
    if lane.group == 'motion':
        name = MOTION
        updated = dict(clip.effects.get(name, {}))
        if points:
            updated[lane.field.key] = points
        else:
            updated.pop(lane.field.key, None)
        if lane.partner is not None:
            if points:
                updated[lane.partner.field.key] = _partner_points(lane, points, partner_values)
            else:
                updated.pop(lane.partner.field.key, None)
    else:
        name = FX
        updated = []
        for item in clip.effects.get(name, ()):
            if item.get('instance') == lane.identity:
                if span is not None:
                    item = dict(item, start_ms=span[0], end_ms=span[1])
                else:
                    key = lane.field.key
                    values = dict(item.get('source_keys', {}))
                    if points:
                        values[key] = points
                    else:
                        values.pop(key, None)
                    item = dict(item, source_keys=values, keyframes={name: curve for name,curve in
                                item.get('keyframes', {}).items() if name != key})
            updated.append(item)
    return name, clip.effects.get(name), updated


def edit_command(project, track, clip, lane, *, points=None, span=None, label, partner_values=None,
                 merge=None):
    if video_track_locked(project, track):
        return None
    if span is not None and not clip.source_in_ms <= span[0] < span[1] <= clip.source_out_ms:
        return None
    if points is not None:
        points = sorted(points, key=lambda point: point[0])
        mask = lane.group == 'mask'
        if len({point[0] for point in points}) != len(points) or not all(
                easing.is_valid(point[2], mask=mask) for point in points):
            return None
    if lane.group == 'mask':
        mask = lane.mask
        if span:
            updated = replace(mask, start_ms=span[0], end_ms=span[1], range_locked=True)
        elif points:
            old = {key.ms: key for key in mask.keys}
            keys = tuple(Key(ms, shape, old[ms].manual if ms in old and old[ms].shape == shape else True, curve)
                         for ms,shape,curve in points)
            updated = replace(mask, keys=keys)
            if not mask.range_locked:
                updated = replace(updated, start_ms=min(mask.start_ms, keys[0].ms), end_ms=max(mask.end_ms,keys[-1].ms+1))
        else:
            return None
        return mask_command(project, track.id, clip.id, mask.id, updated, label)
    name, before, updated = edited_property(clip, lane, points=points, span=span, partner_values=partner_values)
    if updated == before:
        return None
    return property_command(project, track.id, clip.id, name, before, updated, label, merge=merge)


class MiniTimeline(QWidget):
    label_width, row_height = 86, 26

    def __init__(self, editor):
        super().__init__()
        self.editor, self.gesture = editor, None
        self.setMouseTracking(True)
        self.setAccessibleName('关键帧时间条')
        self.setToolTip('点击跳转；拖动菱形改时间；拖动色带两端改 In / Out')

    def coordinate(self, ms):
        low, high = self.editor.bounds
        return self.label_width + (self.width()-self.label_width-10)*min(1.,max(0.,(ms-low)/max(1, high-low)))

    def stamp(self, x, *, out=False):
        low, high = self.editor.bounds
        value = low+round((high-low)*(x-self.label_width)/max(1,self.width()-self.label_width-10))
        return max(low, min(value, high if out else high-1))

    def paintEvent(self, event):
        editor = self.editor
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(event.rect(), QColor('#18202b'))
        for index,lane in enumerate(editor.rows):
            top = index*self.row_height
            if top+self.row_height < event.rect().top() or top > event.rect().bottom():
                continue
            mid = top+10
            if index == editor.selector.currentIndex():
                painter.fillRect(0,top,self.width(),self.row_height,QColor('#25374b'))
            painter.setPen(QColor('#cedbeb'))
            title = painter.fontMetrics().elidedText(lane.title, Qt.ElideRight, self.label_width-9)
            painter.drawText(QRectF(4,top,self.label_width-8,21),Qt.AlignVCenter,title)
            painter.setPen(QPen(QColor('#47596b'),1))
            painter.drawLine(QPointF(self.label_width,mid),QPointF(self.width()-10,mid))
            token,kind,old,ghost,*_ = self.gesture or (None,None,None,None)
            active = token == lane.token
            if lane.span:
                start,end = lane.span
                if active and kind == 'in': start = ghost
                if active and kind == 'out': end = ghost
                color = QColor('#65ceb7' if lane.group == 'mask' else '#c09df3')
                left,right = self.coordinate(start),self.coordinate(end)
                painter.setPen(QPen(color,3)); painter.drawLine(QPointF(left,top+20),QPointF(right,top+20))
                for pos in (left,right): painter.drawLine(QPointF(pos,top+17),QPointF(pos,top+23))
            for ms,_,_ in lane.points:
                if not editor.bounds[0] <= ms < editor.bounds[1]: continue
                pos = self.coordinate(ghost if active and kind=='key' and old==ms else ms)
                painter.setPen(Qt.NoPen); painter.setBrush(QColor('#ffe09a' if ms==editor.ms else '#80caff'))
                painter.drawPolygon(QPolygonF([QPointF(pos,mid-4.5),QPointF(pos+4.5,mid),
                                               QPointF(pos,mid+4.5),QPointF(pos-4.5,mid)]))
        if editor.ms is not None:
            pos = self.coordinate(editor.ms); painter.setPen(QPen(QColor('#ffa85b'),1))
            painter.drawLine(QPointF(pos,0),QPointF(pos,self.height()))
        painter.end()

    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton: return
        editor = self.editor
        point = event.position(); index = int(point.y()//self.row_height)
        if not 0<=index<len(editor.rows): return
        editor.selector.setCurrentIndex(index)
        if point.x()<self.label_width-4: return
        lane = editor.rows[index]; candidates = []
        if point.y()%self.row_height >=15 and lane.span:
            candidates = list(zip(('in','out'), (max(editor.bounds[0],lane.span[0]),min(editor.bounds[1],lane.span[1]))))
        else:
            candidates = [('key',ms) for ms,_,_ in lane.points if editor.bounds[0]<=ms<editor.bounds[1]]
        kind,ms = min(candidates,key=lambda item: abs(self.coordinate(item[1])-point.x()), default=('',0))
        if kind and abs(self.coordinate(ms)-point.x())<=7:
            self.gesture = (lane.token,kind,ms,ms,point.x(),editor.clip_id)
        else:
            editor.seek(self.stamp(point.x()))

    def mouseMoveEvent(self,event):
        if self.gesture:
            token,kind,ms,_,start,clip_id = self.gesture
            self.gesture = token,kind,ms,self.stamp(event.position().x(),out=kind=='out'),start,clip_id
            self.update()

    def mouseReleaseEvent(self,event):
        if event.button()!=Qt.LeftButton or not self.gesture: return
        token,kind,old,_,start,clip_id = self.gesture
        self.gesture = None
        editor = self.editor; editor.refresh()
        if editor.clip_id != clip_id or not editor.lane or editor.lane.token!=token: return
        if abs(start-event.position().x())<3:
            editor.seek(old)
        else:
            new = self.stamp(event.position().x(),out=kind=='out')
            if editor.move(kind,old,new): editor.seek(new)
        self.update()


class VideoKeyframeEditor(QFrame):
    """Always-open section of the clip inspector, not a separate dialog or disclosure."""

    def __init__(self, page):
        super().__init__(page.video_clip_controls)
        self.page = page
        self.rows, self.clip_id, self.ms = [], None, None
        self.bounds = (0,1); self.signature = self.paint_state = self.effects_ref = None
        self.setObjectName('videoKeyframeEditor')
        self.setStyleSheet('QFrame#videoKeyframeEditor {background:#29242e; border-radius:5px;} '
                           'QFrame#videoKeyframeEditor QLabel {color:#eadce5; background:transparent;}')
        layout = QVBoxLayout(self); layout.setContentsMargins(2,3,2,3); layout.setSpacing(4)
        heading = QLabel('关键帧'); heading.setObjectName('sectionTitle'); layout.addWidget(heading)
        bar = QHBoxLayout(); bar.setSpacing(3); layout.addLayout(bar)
        self.selector = QComboBox(); self.selector.setMinimumWidth(46)
        self.selector.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred); bar.addWidget(self.selector,1)
        def button(text,tip,callback):
            control = QToolButton(); control.setText(text); control.setToolTip(tip); control.setAccessibleName(tip)
            control.clicked.connect(callback); bar.addWidget(control); return control
        self.prev = button('◀','上一个关键帧',lambda: self.jump(-1))
        self.diamond = button('◇','添加 / 删除当前时间关键帧',self.toggle)
        self.next = button('▶','下一个关键帧',lambda: self.jump(1))
        options = QHBoxLayout(); options.setSpacing(4); layout.addLayout(options)
        self.value = QDoubleSpinBox(); self.value.setKeyboardTracking(False); self.value.setAccessibleName('关键帧值')
        self.text = QLineEdit(); self.text.setAccessibleName('效果关键帧值')
        self.ease = QComboBox(); self.ease.setToolTip('该关键帧到下一帧的缓动')
        for key,label in CURVES.items(): self.ease.addItem(label,key)
        for widget in (self.value,self.text,self.ease): options.addWidget(widget)
        ruler = QHBoxLayout(); ruler.setSpacing(0); layout.addLayout(ruler)
        unit = QLabel('素材时间'); unit.setFixedWidth(MiniTimeline.label_width); ruler.addWidget(unit)
        self.ruler_labels = [QLabel() for _ in range(3)]
        for tick,align in zip(self.ruler_labels,(Qt.AlignLeft,Qt.AlignHCenter,Qt.AlignRight)):
            tick.setAlignment(align); ruler.addWidget(tick,1)
        ruler.addSpacing(12)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFixedHeight(157)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip = MiniTimeline(self); self.scroll.setWidget(self.strip); layout.addWidget(self.scroll)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setObjectName('softMeta'); layout.addWidget(self.status)
        self.selector.currentIndexChanged.connect(self.select_lane)
        self.value.editingFinished.connect(self.edit_value); self.text.editingFinished.connect(self.edit_value)
        self.ease.activated.connect(self.change_ease)
        self.timer = QTimer(self, interval=75); self.timer.timeout.connect(self.refresh)
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(self.invalidate)

    def visible_lanes(self, rows):
        """Hook for views that filter lanes (the 关键帧 tool page)."""
        return rows

    @property
    def lane(self):
        index = self.selector.currentIndex()
        return self.rows[index] if 0<=index<len(self.rows) else None

    def invalidate(self, *_):
        self.signature = None
        if self.isVisible(): self.refresh()

    def showEvent(self,event):
        super().showEvent(event); self.refresh(); self.timer.start()

    def hideEvent(self,event):
        self.timer.stop(); self.strip.gesture = None; super().hideEvent(event)

    def refresh(self):
        if not hasattr(self.page, 'timeline') or not hasattr(self.page, 'video'):
            return
        track,clip = self.page._selected_video_clip()
        token = (id(clip),id(clip.effects),clip.source_in_ms,clip.source_out_ms,video_track_locked(self.page.project,track)) if clip else ()
        clock = int(self.page.timeline.playhead_ms)
        ms = project_to_source(clip,clock) if clip else None
        controller = getattr(self.page.video,'object_masks',None)
        trace = controller.track_span if controller and controller.target and controller.target[1] is clip else None
        if token==self.signature and (ms,clock,trace)==self.paint_state: return
        if token == self.signature and getattr(self.page.video, 'playback_intended', False):
            self.ms = ms
            self.paint_state = (ms, clock, trace)
            self.strip.update()
            return
        if token!=self.signature:
            old = self.lane.token if self.lane else None
            self.signature = token; self.effects_ref = clip.effects if clip else None
            self.clip_id = clip.id if clip else None
            self.bounds = (clip.source_in_ms,clip.source_out_ms) if clip else (0,1)
            for tick,time in zip(self.ruler_labels,(self.bounds[0],sum(self.bounds)//2,self.bounds[1])):
                tick.setText(f'{time/1000:.3f}s' if clip else '—')
            self.rows = self.visible_lanes(lanes_for(clip)) if clip else []
            self.selector.blockSignals(True); self.selector.clear(); self.selector.addItems([row.title for row in self.rows])
            self.selector.setCurrentIndex(next((i for i,row in enumerate(self.rows) if row.token==old),0))
            self.selector.blockSignals(False)
            if not hasattr(self.strip, 'relayout'):
                self.strip.setMinimumHeight(self.strip.row_height*len(self.rows))
        self.ms = ms; self.paint_state = (ms,clock,trace)
        self.select_lane()

    def select_lane(self,*_):
        lane = self.lane; field = lane.field if lane else None
        locked = bool(self.signature and self.signature[-1]); stamp = self.ms
        points = lane.points if lane else ()
        exact = next((point for point in points if point[0]==stamp),None)
        self.diamond.setText('◆' if exact else '◇')
        self.diamond.setEnabled(bool(lane and (field or lane.mask) and stamp is not None and not locked))
        times = self.times()
        self.prev.setEnabled(bool(times and (stamp is None or times[0]<stamp)))
        self.next.setEnabled(bool(times and (stamp is None or times[-1]>stamp)))
        editable = bool(field and stamp is not None and not locked)
        text = bool(field and field.control in ('color','text'))
        self.value.setVisible(bool(field and not text)); self.text.setVisible(text)
        self.ease.setEnabled(bool(lane and (lane.mask or field and field.interpolation=='linear') and not locked and stamp is not None))
        if exact: self.ease.setCurrentIndex(self.ease.findData(exact[2]))
        if field:
            val = sample(points,stamp,lane.base,hold=field.interpolation=='hold') if stamp is not None else lane.base
            if text:
                if not self.text.hasFocus(): self.text.setText(str(val))
                self.text.setEnabled(editable)
            else:
                self.value.setDecimals(0 if field.control=='integer' else 3); factor = self.factor()
                self.value.setRange(field.minimum*factor,field.maximum*factor); self.value.setSingleStep(field.step*factor)
                self.value.setSuffix(' %' if factor==100 else ' °' if field.key=='rotation' else '')
                self.value.setValue(val*factor); self.value.setEnabled(editable)
        desc = '选择视频片段' if not lane else '播放头在片段外' if stamp is None else f'素材 {stamp} ms  ·  序列 {self.page.timeline.playhead_ms} ms'
        if lane and lane.span:
            desc+=f'  |  In {max(self.bounds[0],lane.span[0])} / Out {min(self.bounds[1],lane.span[1])}'
        trace = self.paint_state[2] if self.paint_state else None
        if trace: desc+=f'  |  追踪 {trace[0]}–{trace[1]} ms，停点 {trace[2]} ms'
        self.status.setText(desc); self.strip.update()

    def factor(self):
        lane = self.lane
        return 100 if lane and lane.group=='motion' and lane.field.key!='rotation' else 1

    def times(self):
        lane = self.lane
        return sorted(ms for ms in ([p[0] for p in lane.points] if lane and lane.group!='range' else lane.span if lane else ())
                      if self.bounds[0]<=ms<=self.bounds[1])

    def seek(self,source_ms):
        _,clip = self.page._selected_video_clip()
        if clip is None or clip.id!=self.clip_id: return
        stamp = source_to_project(clip,max(self.bounds[0], min(source_ms,self.bounds[1]-1)))
        if stamp is not None:
            stamp = min(clip.timeline_out_ms-1,stamp)
            self.page._seek(stamp/1000.,cut_jump=True); self.page.timeline.set_playhead(stamp); self.refresh()

    def jump(self,direction):
        times = self.times()
        if direction<0: times.reverse()
        dest = next((ms for ms in times if self.ms is None or direction*(ms-self.ms)>0),None)
        if dest is not None: self.seek(dest)

    def apply(self,label,**edit):
        track,clip = self.page._selected_video_clip()
        if not self.lane or not clip or clip.id!=self.clip_id or self.effects_ref is not clip.effects: return False
        if self.lane.partner is None: edit.pop('partner_values', None)
        command = edit_command(self.page.project,track,clip,self.lane,label=label,**edit)
        if command is None: return False
        self.page.undo_stack.push(command); self.invalidate()
        if self.lane and self.lane.group != 'motion':
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        return True

    def current_curve(self):
        """Curve of the key under the playhead (any kind), else the picked button, else linear."""
        lane = self.lane
        exact = next((point for point in (lane.points if lane else ()) if point[0] == self.ms), None)
        if exact is not None:
            return exact[2]
        picked = self.ease.currentData()
        if picked and lane and easing.is_valid(picked, mask=lane.group == 'mask'):
            return picked
        return 'linear'

    def put(self,value,curve,partner=None):
        if self.ms is None or not self.lane: return
        points = [point for point in self.lane.points if point[0]!=self.ms]
        return self.apply('编辑视频关键帧',points=points+[(self.ms,value,curve)],
                          partner_values=None if partner is None else {self.ms: partner})

    def set_curves(self, curves, label, merge=None):
        """Replace the curves of keys of the selected lane: ``{source_ms: curve}`` (one undo step)."""
        lane = self.lane
        if not lane or not curves:
            return False
        points = [(ms, value, curves.get(ms, curve)) for ms, value, curve in lane.points]
        if all(point == old for point, old in zip(points, lane.points)):
            return False
        return self.apply(label, points=points, merge=merge)

    def toggle(self):
        lane = self.lane
        if not lane or self.ms is None or not self.diamond.isEnabled(): return
        points = [point for point in lane.points if point[0]!=self.ms]
        if len(points)!=len(lane.points):
            if lane.mask and not points: self.status.setText('唯一轮廓不能删除；如需移除蒙版，请在蒙版工具中删除。'); return
            self.apply('删除关键帧',points=points); return
        if lane.mask:
            _,clip = self.page._selected_video_clip()
            asset = next((asset for asset in self.page.project.media_pool if asset.asset_id==clip.asset_id),None)
            metadata = (asset.video_metadata or {}) if asset else {}
            media = self.page.project.media
            size = (max(1,int(metadata.get('width') or media.width or 640)),
                    max(1,int(metadata.get('height') or media.height or 360)))
            value = Shape.bitmap(lane.mask.alpha(self.ms,size,styled=False,ignore_range=True))
        else:
            value = sample(lane.points,self.ms,lane.base,hold=lane.field.interpolation=='hold')
        self.put(value,self.current_curve())

    def edit_value(self):
        lane = self.lane
        if not lane or not lane.field or self.ms is None: return
        field = lane.field
        val = field.clean(self.text.text() if field.control in ('text','color') else self.value.value()/self.factor())
        existing = sample(lane.points,self.ms,lane.base,hold=field.interpolation=='hold')
        if val!=existing: self.put(val,self.current_curve())

    def change_ease(self,*_):
        picked = self.ease.currentData()
        if self.lane and self.ms is not None and picked:
            for ms,value,old in self.lane.points:
                if ms==self.ms and picked!=old:
                    self.put(value,picked); return

    def move(self,kind,old,new):
        lane = self.lane
        if not lane or old==new: return False
        if kind=='key':
            if not self.bounds[0]<=new<self.bounds[1] or any(ms==new for ms,_,_ in lane.points):
                self.status.setText('目标时间已有关键帧或不在片段内。'); return False
            return self.apply('移动关键帧',points=[(new if ms==old else ms,value,curve) for ms,value,curve in lane.points])
        low,high = lane.span
        span = (new,min(high,self.bounds[1])) if kind=='in' else (max(low,self.bounds[0]),new)
        return self.apply('修改生效区间',span=span)
