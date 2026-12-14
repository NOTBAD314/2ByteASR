"""Keyframe buttons beside each transform value of the 视频 tool page.

2026-12-04 (user): like Premiere's effect controls, every animatable value has
its own "add keyframe" diamond with previous / next beside it, the position is
shown as canvas pixels (960 540), and once a value has keyframes every later
move or resize of the clip lands in a keyframe at the playhead instead of
being lost behind the animation.

Nothing here owns data: keys live in ``clip.effects['video_keyframes']`` (see
``video_keyframe_editor``), written through the same undoable commands.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QToolButton, QWidget

from ..timeline.clip_time_mapper import project_to_source, source_to_project
from ..timeline.studio_clip_edit import video_track_locked
from .video_keyframe_editor import FIELDS, MOTION, property_command, sample, sampled_transform

FIELD_BY_KEY = {field.key: field for field in FIELDS}
EPSILON = {'rotation': .0051}
PAIRS = {'position_x': 'position_y', 'position_y': 'position_x', 'scale_x': 'scale_y', 'scale_y': 'scale_x'}


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def playhead_source_ms(page, clip):
    """Source time of the playhead inside ``clip`` (None outside it)."""
    if clip is None or not hasattr(page, 'timeline'):
        return None
    return project_to_source(clip, int(page.timeline.playhead_ms))


def shown_transform(page, clip):
    """What the picture shows now: the stored transform with keyed values sampled at the playhead."""
    values = dict(vars(clip.transform))
    stamp = playhead_source_ms(page, clip)
    if stamp is not None and (clip.effects or {}).get(MOTION):
        # The keyed values, without 回弹 / 弹跳: number boxes and new keys never bake the physics in.
        values = sampled_transform(values, clip.effects, stamp, modifiers=False)
    return values


def split_keyed(page, clip, values):
    """Split an edited transform into (plain values, new curves or None).

    A value whose property already has keyframes becomes a key at the playhead;
    the rest stays an ordinary transform edit. Outside the clip nothing is keyed.
    """
    curves = (clip.effects or {}).get(MOTION) or {}
    stamp = playhead_source_ms(page, clip)
    if not curves or stamp is None:
        return dict(values), None
    plain, updated, shown = dict(values), None, shown_transform(page, clip)

    def moved(key):
        return key in values and abs(float(values[key]) - float(shown.get(key, values[key]))) > EPSILON.get(key, .000051)
    for field in FIELDS:
        points = curves.get(field.key) or ()
        partner = PAIRS.get(field.key)
        # 位置 and 缩放 are one value with two numbers: a key on either axis keys both.
        animated = bool(points) or bool(partner and curves.get(partner))
        if not animated or field.key not in values:
            continue
        value = field.clean(values[field.key])
        if points:
            plain[field.key] = getattr(clip.transform, field.key)
        if not (moved(field.key) or partner and moved(partner)):
            continue
        if not points:
            plain[field.key] = getattr(clip.transform, field.key)
        old = next((point for point in points if point[0] == stamp), None)
        ease = old[2] if old else 'linear'
        updated = dict(curves) if updated is None else updated
        updated[field.key] = sorted([[int(ms), val, curve] for ms, val, curve in points if ms != stamp]
                                    + [[int(stamp), value, ease]], key=lambda point: point[0])
    return plain, updated


class _KeyDiamond(QToolButton):
    """Draw key state and press feedback on the next paint, like the key strip."""
    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self._pointer_press = True
        self.setDown(True)
        self.pressed.emit()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or not getattr(self, '_pointer_press', False):
            return super().mouseReleaseEvent(event)
        self._pointer_press = False
        activate = self.rect().contains(event.position().toPoint())
        self.setDown(False)
        self.released.emit()
        if activate:
            self.clicked.emit()
        event.accept()

    def paintEvent(self, event):
        from PySide6.QtGui import QColor, QPainter
        from PySide6.QtCore import QRectF
        theme = _theme()
        on, keyed = self.isChecked(), bool(self.property('keyed'))
        fg = theme.surface if on else theme.warning if keyed or self.underMouse() else theme.text_secondary
        bg = theme.warning if on else theme.input_surface
        border = theme.warning if keyed or self.underMouse() else theme.border
        if not self.isEnabled():
            fg, bg, border = theme.disabled, theme.surface, theme.border
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(border))
        p.setBrush(QColor(bg))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),9,9)
        p.setPen(QColor(fg))
        font = self.font()
        font.setPixelSize(16)
        p.setFont(font)
        p.drawText(self.rect(), Qt.AlignCenter, self.text())


class PropertyKeys(QWidget):
    """‹ ◆ › for one transform row (one or two keyed values, e.g. 位置 X and Y)."""

    def __init__(self, page, keys, title, parent=None):
        super().__init__(parent)
        self.page, self.keys, self.title = page, tuple(keys), title
        self._state = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.prev = self._button('‹', lambda: self.jump(-1))
        self.diamond = self._button('◇', self.toggle)
        self.next = self._button('›', lambda: self.jump(1))
        self.drop = None                        # the 变换 card's rows add one (``add_drop``)
        self.diamond.setObjectName('propertyKeyDiamond')
        self.diamond.setFixedSize(30, 30)
        self.diamond.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.timer = QTimer(self, interval=90)
        self.timer.timeout.connect(self.refresh)
        if hasattr(page, 'undo_stack'):
            getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(
                lambda *_: self.isVisible() and self.refresh())
        self.restyle()
        self.refresh(force=True)

    def add_drop(self):
        """2026-12-10 (user): × after ‹ ◇ ›: this value's keys go, its value at the playhead stays.
        Shown only while it has keys; its place is kept so every row's ‹ ◇ › stays in one column."""
        if self.drop is None:
            self.drop = self._button('×', self.drop_keys)
            self.drop.setObjectName('propertyKeyDrop')
            held = self.drop.sizePolicy()
            held.setRetainSizeWhenHidden(True)
            self.drop.setSizePolicy(held)
            self.restyle()
            self.refresh(force=True)
        return self.drop

    def _button(self, text, callback):
        button = _KeyDiamond(self) if text == "◇" else QToolButton(self)
        button.setObjectName('propertyKeyStep')
        button.setText(text)
        button.setAutoRaise(True)
        button.setFixedSize(20, 30)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        self.layout().addWidget(button)
        return button

    def restyle(self):
        theme = _theme()
        self.setStyleSheet(f'''
            QToolButton#propertyKeyStep {{ background: transparent; border: 0; border-radius: 6px;
                color: {theme.text}; font-size: 17px; font-weight: 700; padding: 0 0 2px 0; }}
            QToolButton#propertyKeyStep:hover {{ background: {theme.surface_elevated}; }}
            QToolButton#propertyKeyStep:disabled {{ color: {theme.disabled}; }}
            QToolButton#propertyKeyDrop {{ background: transparent; border: 0; border-radius: 6px;
                color: {theme.text_secondary}; font-size: 13px; font-weight: 700; padding: 0 0 1px 0; }}
            QToolButton#propertyKeyDrop:hover {{ background: {theme.surface_elevated}; color: {theme.warning}; }}
        ''')

    refresh_theme_palette = restyle

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh(force=True)
        if not getattr(self, 'clock_owner', None):
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    # ---- model
    def target(self):
        return _target(self.page)

    def curves(self, clip):
        return _curves(clip, self.keys)

    def times(self, clip):
        return key_times(clip, self.keys)

    def refresh(self, force=False):
        if self.keys[0] == 'position_x':
            follow_playhead(self.page)  # one of the rows keeps the boxes on the playhead's value
        track, clip, stamp = self.target()
        times = self.times(clip)
        locked = bool(track is not None and video_track_locked(self.page.project, track))
        state = (clip.id if clip else None, stamp is not None, stamp in times, bool(times),
                 bool(times and stamp is not None and times[0] < stamp),
                 bool(times and stamp is not None and times[-1] > stamp), locked)
        if state == self._state and not force:
            return
        self._state = state
        on = stamp is not None and stamp in times
        usable = clip is not None and stamp is not None and not locked
        self.diamond.setEnabled(usable)
        self.diamond.setText('◆' if on else '◇')
        self.diamond.setChecked(bool(on))
        for name, value in (('keyed', bool(times)), ('on', bool(on))):
            if self.diamond.property(name) != value:
                self.diamond.setProperty(name, value)
        self.diamond.update()
        if clip is None:
            tip = '先在时间线上选中一个视频片段'
        elif locked:
            tip = '轨道已锁定，请先解锁'
        elif stamp is None:
            tip = '播放头不在这个片段上，先把播放头移到片段里'
        elif on:
            tip = f'删除「{self.title}」在这一帧的关键帧'
        else:
            tip = f'在播放头给「{self.title}」打关键帧'
            if times:
                tip += '（已有关键帧：之后改这个值会自动记入）'
        self.diamond.setToolTip(tip)
        self.diamond.setAccessibleName(f'{self.title}关键帧')
        self.prev.setEnabled(bool(times) and (stamp is None or times[0] < stamp))
        self.next.setEnabled(bool(times) and (stamp is None or times[-1] > stamp))
        self.prev.setToolTip(f'跳到「{self.title}」的上一个关键帧')
        self.next.setToolTip(f'跳到「{self.title}」的下一个关键帧')
        if self.drop is not None:
            self.drop.setVisible(bool(times) and clip is not None and not locked)
            from ..i18n import tr
            self.drop.setToolTip(tr('清除「{title}」的全部关键帧，保留播放头处的值', title=tr(self.title)))
            self.drop.setAccessibleName(tr('清除{title}关键帧', title=tr(self.title)))

    # ---- actions
    def toggle(self):
        done = toggle_keys(self.page, self.keys, self.title)
        self.refresh()
        return done

    def drop_keys(self):
        done = clear_keys(self.page, self.keys, (), self.title)
        self.refresh(force=True)
        return done

    def jump(self, direction):
        done = jump_to_key(self.page, self.keys, direction)
        self.refresh()
        return done


# 2026-12-05 (user, like Premiere): Alt+K keys the chosen property, Ctrl+Alt+K all four,
# [ / ] jump between keys. They work from the module so the keys act before the
# 视频 page has ever been built.
GROUPS = {'position': ('position_x', 'position_y'), 'scale': ('scale_x', 'scale_y'),
          'rotation': ('rotation',), 'opacity': ('opacity',)}
GROUP_TITLES = {'position': '位置', 'scale': '缩放', 'rotation': '旋转', 'opacity': '不透明度'}
ALL_KEYS = tuple(key for keys in GROUPS.values() for key in keys)


def _target(page):
    if getattr(page, 'project', None) is None or not hasattr(page, '_selected_video_clip'):
        return None, None, None
    track, clip = page._selected_video_clip()
    return track, clip, playhead_source_ms(page, clip)


def _curves(clip, keys):
    stored = ((clip.effects or {}).get(MOTION) or {}) if clip is not None else {}
    return {key: list(stored.get(key) or ()) for key in keys}


def key_times(clip, keys=ALL_KEYS):
    if clip is None:
        return []
    return sorted({point[0] for points in _curves(clip, keys).values() for point in points
                   if clip.source_in_ms <= point[0] < clip.source_out_ms})


def toggle_keys(page, keys, title, *, fill=False):
    """Key ``keys`` at the playhead, or remove their keys there; one undo step.

    ``fill`` (Ctrl+Alt+K): add the values still missing a key at this frame and
    remove only when every one of them is already keyed here.
    """
    track, clip, stamp = _target(page)
    if clip is None or stamp is None or video_track_locked(page.project, track):
        return False
    before = (clip.effects or {}).get(MOTION)
    updated = dict(before or {})
    mine = _curves(clip, keys)
    here = {key for key, points in mine.items() if any(point[0] == stamp for point in points)}
    remove = (len(here) == len(mine)) if fill else bool(here)
    if remove:
        for key, points in mine.items():
            kept = [list(point) for point in points if point[0] != stamp]
            if kept:
                updated[key] = kept
            else:
                updated.pop(key, None)
        label = f'删除{title}关键帧'
    else:
        shown = shown_transform(page, clip)
        overrides = getattr(page, '_video_transform_preview_overrides', {}).get(clip.id, {})
        for key, points in mine.items():
            if key in here:
                continue
            field = FIELD_BY_KEY[key]
            value = field.clean(overrides.get(key, shown.get(key, field.default)))
            updated[key] = sorted([list(point) for point in points] + [[int(stamp), value, 'linear']],
                                  key=lambda point: point[0])
        label = f'添加{title}关键帧'
    if updated == (before or {}):
        return False
    command = property_command(page.project, track.id, clip.id, MOTION, before, updated, label)
    page.undo_stack.push(command)
    return True


def jump_to_key(page, keys, direction):
    track, clip, stamp = _target(page)
    times = key_times(clip, keys)
    if direction < 0:
        times.reverse()
    dest = next((ms for ms in times if stamp is None or direction * (ms - stamp) > 0), None)
    if dest is None:
        return False
    project_ms = source_to_project(clip, dest)
    if project_ms is None:
        return False
    project_ms = min(clip.timeline_out_ms - 1, project_ms)
    page._seek(project_ms / 1000., cut_jump=True)
    page.timeline.set_playhead(project_ms)
    return True


def active_group(page):
    name = getattr(page, '_active_key_group', 'position')
    return name if name in GROUPS else 'position'


def key_active(page):
    name = active_group(page)
    return toggle_keys(page, GROUPS[name], GROUP_TITLES[name])


def key_all(page):
    return toggle_keys(page, ALL_KEYS, '全部变换', fill=True)


# 2026-12-10 (user): every value can drop its own keys and keep what the playhead shows, the
# whole card can drop them all, and 恢复默认值 puts the picture back as it came in. Each is one
# undo step. 3D values (位置 Z, 方向, X / Y 旋转) keep their keys in effects['layer3d'].
SPACE_NAMES = ('position_z', 'orientation', 'rotation_x', 'rotation_y')
DEFAULTS = dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1., anchor_x=.5, anchor_y=.5)


def _moment(page, clip):
    """Source ms of the playhead in ``clip``; outside it, the nearest end of the clip."""
    stamp = playhead_source_ms(page, clip)
    if stamp is None:
        now = min(max(int(page.timeline.playhead_ms), clip.timeline_in_ms), max(clip.timeline_in_ms, clip.timeline_out_ms - 1))
        stamp = project_to_source(clip, now)
    return clip.source_in_ms if stamp is None else stamp


def _space(clip):
    from ..timeline import layer3d
    return layer3d.cleaned((clip.effects or {}).get(layer3d.KEY)) if clip is not None else None


def space_keyed(clip, name):
    stored = _space(clip)
    return bool(((stored or {}).get('keys') or {}).get(name))


def keyed_anything(clip):
    """Any transform or 3D value of ``clip`` has keys (the card's 清除全部关键帧 shows then)."""
    if clip is None:
        return False
    effects = clip.effects or {}
    curves = effects.get(MOTION) or {}
    if any(curves.get(key) for key in ALL_KEYS):
        return True
    from ..timeline import layer3d
    space = effects.get(layer3d.KEY) or {}
    keys = (space.get('keys') or {}) if isinstance(space,dict) and space.get('enabled') else {}
    return isinstance(keys,dict) and any(keys.get(name) for name in SPACE_NAMES)


def _rewrite(page, track, clip, label, transform, effects):
    """One undo step that sets some transform values and some ``clip.effects`` keys (None removes)."""
    from ..timeline.studio_media_commands import media_graph_command
    from ..timeline.studio_media_pool import set_clip_effect_keys, update_video_clip_transform

    def mutate(working):
        if transform:
            update_video_clip_transform(working, track.id, clip.id, transform)
        if effects:
            set_clip_effect_keys(working, track.id, clip.id, effects)
    for name in ('_video_transform_preview_overrides', '_video_effects_preview_overrides'):
        getattr(page, name, {}).pop(clip.id, None)
    page.undo_stack.push(media_graph_command(page.project, label, mutate))
    for name in ('_refresh_video_transform_panel', '_refresh_video_summaries'):
        refresh = getattr(page, name, None)
        if callable(refresh):
            refresh()
    sync = getattr(page, '_sync_video_compositor', None)
    if callable(sync):
        sync(int(page.timeline.playhead_ms))
    return True


def clear_keys(page, keys=(), space=(), title=''):
    """Remove the keys of transform ``keys`` and 3D values ``space``; each keeps the value the
    playhead shows (the picture does not jump). One undo step; False when nothing is keyed."""
    from ..timeline import layer3d
    from .space_rows import stance
    track, clip, _stamp = _target(page)
    if clip is None or video_track_locked(page.project, track):
        return False
    moment = _moment(page, clip)
    motion = dict((clip.effects or {}).get(MOTION) or {})
    held = {}
    shown = sampled_transform(dict(vars(clip.transform)), clip.effects, moment, modifiers=False) if motion else {}
    for key in keys:
        if motion.pop(key, None):
            held[key] = FIELD_BY_KEY[key].clean(shown.get(key, getattr(clip.transform, key)))
    effects = {}
    if held:
        effects[MOTION] = motion or None
    stored = _space(clip)
    if stored is not None:
        found = stance(clip, moment)
        resting = {'position_z': found['z'], 'rotation_x': found['rx'], 'rotation_y': found['ry'],
                   layer3d.ORIENTATION: list(found['q'])}
        rows = dict(stored.get('keys') or {})
        dropped = [name for name in space if rows.pop(name, None)]
        if dropped:
            effects[layer3d.KEY] = layer3d.cleaned({**stored, **{name: resting[name] for name in dropped}, 'keys': rows})
    if not effects:
        return False
    from ..i18n import tr
    label = (tr('清除全部关键帧') if title == '全部' else tr('清除{title}关键帧', title=tr(title)) if title
             else tr('清除关键帧'))
    return _rewrite(page, track, clip, label, held, effects)


def clear_all_keys(page):
    return clear_keys(page, ALL_KEYS, SPACE_NAMES, '全部')


def resting_transform(page, clip, fit_mode):
    """``DEFAULTS`` as this clip needs them. A puppet's clip shows a sheet with margins around its picture: 100 % in
    the middle means the picture, so the stored numbers are the sheet's (150 % for a square picture)."""
    from ..playback import puppet_layer
    effects = getattr(clip, 'effects', None)
    if not puppet_layer.has_puppet(effects):
        return dict(DEFAULTS)
    from ..timeline.picture_padding import Padding, at_rest
    from .anchor_compensation import canvas_and_source
    canvas, (wide, high) = canvas_and_source(page, clip)
    left, top, width, height = puppet_layer.picture_part(wide, high)
    pad = Padding(width, height, left, top, wide-left-width, high-top-height)
    return dict(DEFAULTS, **at_rest(fit_mode, effects.get('crop'), pad, canvas))


def restore_defaults(page):
    """恢复默认值: centred, 100 %, upright (方向 0°), anchor in the middle, opaque, 正常 blend, and
    no keys or keyframe physics on any of these. One undo step; the parent link and crop stay."""
    from ..timeline import layer3d, space_math
    from ..timeline.keyframe_modifiers import KEY as MODIFIERS
    track, clip, _stamp = _target(page)
    if clip is None or video_track_locked(page.project, track):
        return False
    effects = {MOTION: None, MODIFIERS: None, 'blendMode': None}
    stored = _space(clip)
    if stored is not None:
        rows = {name: points for name, points in (stored.get('keys') or {}).items() if name not in SPACE_NAMES}
        effects[layer3d.KEY] = layer3d.cleaned({**stored, 'position_z': 0., 'rotation_x': 0., 'rotation_y': 0.,
                                                layer3d.ORIENTATION: list(space_math.NO_TURN), 'keys': rows})
    current = clip.effects or {}
    rest = resting_transform(page, clip, clip.transform.fit_mode)

    def differs(key, value):
        have = current.get(key)
        if value is None:                       # removed; a stored 正常 blend is the default too
            return bool(have) and not (key == 'blendMode' and have == 'normal')
        return have != value
    if not any(differs(key, value) for key, value in effects.items()) \
            and all(abs(float(getattr(clip.transform, key)) - value) < 1e-9 for key, value in rest.items()):
        return False
    return _rewrite(page, track, clip, '恢复默认值', rest, effects)


class PixelPosition:
    """Two pixel boxes (960 540) that drive the percent position boxes Studio reads."""

    def __init__(self, page, x_percent, y_percent, make_spin):
        self.page = page
        self.percent = (x_percent, y_percent)
        self.pixels = (make_spin('video_position_px_x'), make_spin('video_position_px_y'))
        self._busy = False
        for index, (box, source) in enumerate(zip(self.pixels, self.percent)):
            box.setDecimals(0)
            box.setSingleStep(1.)
            box.valueChanged.connect(lambda value, i=index: self._typed(i, value))
            box.editingFinished.connect(page._video_transform_control_committed)
            box.scrubFinished.connect(page._video_transform_control_committed)
            source.valueChanged.connect(lambda *_: self.sync())
        self.sync()

    def canvas(self):
        media = getattr(getattr(self.page, 'project', None), 'media', None)
        width, height = int(getattr(media, 'width', 0) or 0), int(getattr(media, 'height', 0) or 0)
        return (width or 1920, height or 1080)

    def _typed(self, index, value):
        if self._busy:
            return
        self._busy = True
        try:
            self.percent[index].setValue(value * 100. / self.canvas()[index])
        finally:
            self._busy = False

    def sync(self):
        """Mirror the percent boxes (value, range, empty state, enabled) into the pixel boxes."""
        if self._busy:
            return
        self._busy = True
        try:
            for box, source, size in zip(self.pixels, self.percent, self.canvas()):
                box.blockSignals(True)
                box.setRange(round(source.minimum() * size / 100.), round(source.maximum() * size / 100.))
                empty = source.specialValueText()
                box.setSpecialValueText(empty)
                box.setValue(box.minimum() if empty else round(source.value() * size / 100.))
                box.blockSignals(False)
                box.setEnabled(source.isEnabled())
                box.setToolTip(source.toolTip())
        finally:
            self._busy = False


def follow_playhead(page):
    """While keyed values animate, the boxes show the value at the playhead (not the stored base)."""
    if getattr(page, 'project', None) is None or not hasattr(page, 'video_position_x'):
        return
    track, clip = page._selected_video_clip()
    if clip is None or not (clip.effects or {}).get(MOTION):
        return
    if clip.id in getattr(page, '_video_transform_preview_overrides', {}):
        return
    from PySide6.QtWidgets import QApplication
    focus = QApplication.focusWidget()
    boxes = [*getattr(page, 'video_transform_controls', ()), *getattr(getattr(page, 'video_pixel_position', None), 'pixels', ())]
    if focus is not None and any(focus is box or box.isAncestorOf(focus) for box in boxes):
        return
    state = (clip.id, id(clip.effects), id(clip.transform), playhead_source_ms(page, clip))
    if getattr(page, '_video_keyed_shown', None) == state:
        return
    page._video_keyed_shown = state
    value = shown_transform(page, clip)
    if getattr(page, '_video_keyed_values', None) == (clip.id, value) and state[-1] is not None:
        return
    page._video_keyed_values = clip.id, value
    page._set_video_transform_controls(value)
    for row in getattr(page, '_video_slider_rows', ()):
        row.sync()
    summaries = getattr(page, '_refresh_video_summaries', None)
    if callable(summaries):
        summaries()
