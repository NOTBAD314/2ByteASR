"""3D in the 变换 card: the 3D switch beside the card's title and the rows a 3D layer adds.

位置 Z goes under 位置 and 方向 (three angles, X Y Z on one line) under 锚点. They are rows of the
card's own list (``video_motion_list``) with their own ‹ ◆ › and lanes, shown only while the
selected clip is a 3D layer or a camera. 2026-12-10 (user): a 3D layer turns with 方向 alone; the
X 旋转 / Y 旋转 rows and the flat 旋转 row are shown for it only while one of them is not 0 or has
keys (older projects), and go once it is cleared (× / 恢复默认值) or set to 0. A flat layer keeps
its one 旋转 row. Numbers are what the picture shows at the playhead; a change is previewed while
it is dragged and is one undo step when let go (``space_commands.edit_layer`` with the playhead: a
value that has keys gets its key there).
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QToolButton

from ..i18n_widgets import bind_text
from ..timeline import camera3d, layer3d, space_commands, space_math
from ..timeline.clip_time_mapper import source_to_project
from ..timeline.studio_clip_edit import video_track_locked
from ..timeline.video_keyframes import sample
from . import space_ui
from .video_property_keys import PropertyKeys, playhead_source_ms

WASH = '#3FB8AC'            # the faint ground the 3D rows share
# (row, title, the layer3d value, icon and colour, the row it goes under)
ROWS = (('position_z', '位置 Z', 'position_z', 'position', 'position'),
        ('orientation', '方向', layer3d.ORIENTATION, 'orientation', 'anchor'),
        ('rotation_x', 'X 旋转', 'rotation_x', 'rotation', 'orientation'),
        ('rotation_y', 'Y 旋转', 'rotation_y', 'rotation', 'rotation_x'))


def _points(clip, name):
    # VideoClip.validate and the edit command normalize this stored array on write.
    stored = (clip.effects or {}).get(layer3d.KEY) if clip is not None else None
    return ((stored.get('keys') or {}).get(name) or ()) if isinstance(stored,dict) and stored.get('enabled') else ()


def _times(clip, name):
    return sorted(point[0] for point in _points(clip, name) if clip.source_in_ms <= point[0] < clip.source_out_ms)


ALWAYS = ('position_z', 'orientation')         # the rows every 3D layer shows


def still_turned(clip, name):
    """An old turn a 3D layer still uses: X / Y 旋转 (``rotation_x`` / ``rotation_y``) or the flat
    旋转 not 0, or with keys. Its row stays until it is cleared or set to 0."""
    if clip is None:
        return False
    if name == 'rotation':
        from .video_property_keys import _curves
        angle = float(getattr(clip.transform, 'rotation', 0.) or 0.) % 360.
        return min(angle, 360.-angle) > 1e-6 or bool(_curves(clip, ('rotation',))['rotation'])
    stored = layer3d.cleaned((clip.effects or {}).get(layer3d.KEY)) or {}
    return abs(float(stored.get(name, 0.) or 0.)) > 1e-6 or bool(_points(clip, name))


def stance(clip, source_ms):
    """dict(z, rx, ry, q) of a 3D clip at ``source_ms`` (flat values for anything else)."""
    return layer3d.sampled(clip.effects or {}, source_ms, sample) or dict(layer3d.FLAT)


class SpaceLane:
    """What a 3D row's lane draws (the protocol of ``video_motion_list.KeyTrack``)."""

    def __init__(self, name):
        self.name = name

    def times(self, clip):
        return _times(clip, self.name)

    def points(self, clip):
        # 方向 is a turn, not a number: its lane shows the keys on a flat line.
        return [] if self.name == layer3d.ORIENTATION else _points(clip, self.name)

    def value_at(self, clip, ms):
        found = stance(clip, ms)
        return float({'position_z': found['z'], 'rotation_x': found['rx'], 'rotation_y': found['ry']}.get(self.name, 0.))


class SpaceKeys(PropertyKeys):
    """‹ ◆ › of one 3D value: its keys live in ``effects['layer3d']['keys']``."""

    def __init__(self, page, name, title, rows):
        self.value_name, self.rows = name, rows
        super().__init__(page, (name,), title)

    def times(self, clip):
        return _times(clip, self.value_name) if clip is not None else []

    def refresh(self, force=False):
        super().refresh(force)
        self.rows.follow()

    def drop_keys(self):
        from .video_property_keys import clear_keys
        done = clear_keys(self.page, (), (self.value_name,), self.title)
        self.refresh(force=True)
        return done

    def toggle(self):
        _track, clip, stamp = self.target()
        if clip is None or stamp is None:
            return False
        on = stamp in self.times(clip)
        value = None if on else self.rows.shown(clip, stamp)[self.value_name]
        done = space_ui.push(self.page, lambda: space_commands.key_layer(self.page.project, clip.id, self.value_name, stamp, value))
        self.refresh(force=True)
        return done

    def jump(self, direction):
        _track, clip, stamp = self.target()
        times = self.times(clip)
        if direction < 0:
            times.reverse()
        dest = next((ms for ms in times if stamp is None or direction*(ms-stamp) > 0), None)
        project_ms = source_to_project(clip, dest) if dest is not None else None
        if project_ms is None:
            return False
        project_ms = min(clip.timeline_out_ms-1, project_ms)
        self.page._seek(project_ms/1000., cut_jump=True)
        self.page.timeline.set_playhead(project_ms)
        self.refresh(force=True)
        return True


class SpaceRows(QObject):
    def __init__(self, page, card):
        super().__init__(page)
        from .studio_widgets import ScrubDoubleSpinBox
        from .video_motion_list import style_number
        self.page, self.card, self.list = page, card, page.video_motion_list
        self._updating, self._shown, self._given = False, None, {}      # box -> the number the card put into it

        self.switch = QToolButton(card.header)
        self.switch.setObjectName('video3dSwitch')
        self.switch.setCheckable(True)
        self.switch.setText('3D')
        self.switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bind_text(self.switch, '3D 图层：打开后图层有深度，可以绕 X、Y 转，透过摄像机看；关闭回到平面，深度和倾斜丢掉',
                  property='toolTip')
        self.switch.clicked.connect(self._switched)
        card.header.layout().insertWidget(2, self.switch)          # right after the title

        def number(name, kind, low, high, decimals, suffix):
            box = ScrubDoubleSpinBox()
            box.setObjectName(name)
            box.setRange(low, high)
            box.setDecimals(decimals)
            box.setSingleStep(1.)
            box.setSuffix(suffix)
            style_number(box, kind)
            box.valueChanged.connect(lambda *_: self._preview())
            box.editingFinished.connect(self._commit)
            box.scrubFinished.connect(self._commit)
            return box
        self.depth = number('video_position_z', 'position', -1e6, 1e6, 0, '')
        self.turn_x = number('video_rotation_x', 'rotation', -36000., 36000., 1, '°')
        self.turn_y = number('video_rotation_y', 'rotation', -36000., 36000., 1, '°')
        self.facing = [number(f'video_orientation_{axis}', 'orientation', -360., 360., 0, '°') for axis in 'xyz']
        for box, name in ((self.depth, '位置 Z'), (self.turn_x, 'X 旋转'), (self.turn_y, 'Y 旋转'),
                          *zip(self.facing, ('方向 X', '方向 Y', '方向 Z'))):
            bind_text(box, name, property='accessibleName')
        bind_text(self.depth, '深度，单位是画布像素：正值更远，负值更近', property='toolTip')
        for box in self.facing:
            bind_text(box, '方向：图层朝哪边，三个角度依次绕 X、Y、Z 转；画面上拖转盘改的也是它',
                      property='toolTip')
        boxes = dict(position_z=(self.depth,), orientation=tuple(self.facing), rotation_x=(self.turn_x,),
                     rotation_y=(self.turn_y,))
        self.keys = {}
        for row, title, name, kind, under in ROWS:
            self.keys[row] = SpaceKeys(page, name, title, self)
            self.list.add_row(row, title, boxes[row], self.keys[row], kind=kind, data=SpaceLane(name), wash=QColor(WASH),
                              after=under)
            self.list.rows[row].hide()
        self.list._close_band()
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(self._inspector_changed)
        self.restyle()
        self.refresh()

    def restyle(self):
        from .video_motion_list import _theme
        theme = _theme()
        self.switch.setStyleSheet(
            f"QToolButton#video3dSwitch {{ background: transparent; border: 1px dashed {theme.text_secondary};"
            f" border-radius: 10px; color: {theme.text_secondary}; font-size: 11px; font-weight: 800; padding: 1px 8px;"
            f" min-height: 18px; max-height: 18px; }}"
            f" QToolButton#video3dSwitch:hover {{ color: {theme.text}; border-color: {theme.text}; }}"
            f" QToolButton#video3dSwitch:checked {{ background: #3F9D6B; border: 1px solid #3F9D6B; color: #0E1A13; }}"
            f" QToolButton#video3dSwitch:disabled {{ color: {theme.disabled}; border-color: {theme.disabled}; }}"
            f" QToolButton#video3dSwitch:checked:disabled {{ background: #2E6B4B; border-color: #2E6B4B; color: #0E1A13; }}")

    refresh_theme_palette = restyle

    # ---- what is selected
    def target(self):
        if self.page.project is None:
            return None, None
        return self.page._selected_video_clip()

    def _height(self):
        return float(self.page.project.media.height or 1080)

    def shown(self, clip, source_ms):
        """The stored names -> values the rows show for ``clip`` at ``source_ms``."""
        found = stance(clip, source_ms)
        return {'position_z': found['z'], 'rotation_x': found['rx'], 'rotation_y': found['ry'],
                layer3d.ORIENTATION: list(found['q'])}

    def _busy(self):
        return any(box.hasFocus() or getattr(box, '_scrubbing', False) for box in (self.depth, self.turn_x, self.turn_y, *self.facing))

    def _inspector_changed(self, *_args):
        # The stack signal arrives before the media refresh has populated the
        # transform boxes. Update availability now; let that same revision's
        # panel pass read the final numbers and refresh all six cards once.
        page = self.page
        owner = getattr(page, '_after_caption_paint', None)
        pending = getattr(owner, 'pending', None)
        panel_due = (pending and pending[0] is page.project and owner.media
                     and pending[1] == page.session.runtime.revision and hasattr(page, 'video_audio_enabled'))
        self.refresh(summaries=not panel_due)

    def refresh(self, *_args, summaries=True):
        track, clip = self.target()
        spatial = clip is not None and layer3d.enabled(clip.effects)
        camera = clip is not None and camera3d.enabled(clip.effects)
        usable = clip is not None and not video_track_locked(self.page.project, track)
        self.switch.setVisible(clip is not None)
        self.switch.setChecked(spatial)
        self.switch.setEnabled(usable and not camera)          # a camera is always in space
        for row in self.keys:
            self.list.set_row_visible(row, spatial and (row in ALWAYS or still_turned(clip, row)))
        self.list.set_row_visible('rotation', not spatial or still_turned(clip, 'rotation'))
        for box in (self.depth, self.turn_x, self.turn_y, *self.facing):
            box.setEnabled(usable)
        self._shown = None
        if spatial:
            self.follow(force=True, summaries=summaries)
        elif summaries:
            refresh = getattr(self.page, '_refresh_video_summaries', None)
            if callable(refresh):
                refresh()

    def follow(self, force=False, *, summaries=True):
        """Keep the numbers on what the playhead shows (a keyed value moves as it plays)."""
        _track, clip = self.target()
        if clip is None or not layer3d.enabled(clip.effects) or (self._busy() and not force):
            return
        if clip.id in self.page._video_effects_preview_overrides:
            return
        stamp = playhead_source_ms(self.page, clip)
        moment = space_ui.source_ms(self.page, clip) if stamp is None else stamp
        state = (id(clip), moment)
        if state == self._shown and not force:
            return
        self._shown = state
        found = stance(clip, moment)
        angles = space_math.to_euler(found['q'])
        self._updating = True
        try:
            for box, value in ((self.depth, found['z']*self._height()), (self.turn_x, found['rx']), (self.turn_y, found['ry']),
                               *zip(self.facing, angles)):
                value = round(value, box.decimals())+0.         # no "-0"
                if abs(box.value()-value) > 10**-(box.decimals()+1):
                    box.setValue(value)
                self._given[box] = box.value()
        finally:
            self._updating = False
        refresh = getattr(self.page, '_refresh_video_summaries', None)
        if summaries and callable(refresh):             # the card's header shows 方向 for a 3D layer
            refresh()

    # ---- edits
    def _switched(self, checked):
        if not space_ui.set_layer_3d(self.page, bool(checked)):
            self.refresh()                                      # refused: the switch goes back

    def _changes(self, clip):
        """The rows whose number was changed by the user, as layer3d values. A box that still shows what was put
        into it is no edit: the playhead may have moved on while the caret stood in it."""
        moment = space_ui.source_ms(self.page, clip)
        found = stance(clip, moment)
        changes = {}
        for name, box, now in (('position_z', self.depth, found['z']*self._height()), ('rotation_x', self.turn_x, found['rx']),
                               ('rotation_y', self.turn_y, found['ry'])):
            if box.value() != self._given.get(box) and abs(box.value()-now) > 10**-(box.decimals()+1):
                changes[name] = box.value()/self._height() if name == 'position_z' else box.value()
        angles = space_math.to_euler(found['q'])
        facing = [angle if box.value() == self._given.get(box) else box.value() for box, angle in zip(self.facing, angles)]
        if any(abs(value-angle) > .05 for value, angle in zip(facing, angles)):
            changes[layer3d.ORIENTATION] = list(space_math.from_euler(*facing))
        return changes

    def _preview(self):
        track, clip = self.target()
        if self._updating or clip is None or not layer3d.enabled(clip.effects):
            return
        changes = self._changes(clip)
        if changes:
            space_ui.preview_space(self.page, track.id, clip.id, changes)

    def _commit(self):
        track, clip = self.target()
        if self._updating or clip is None or not layer3d.enabled(clip.effects):
            return
        changes = self._changes(clip)
        if changes:
            space_ui.commit_space(self.page, track.id, clip.id, changes)
        elif clip.id in self.page._video_effects_preview_overrides:
            self.page._video_effects_preview_overrides.pop(clip.id, None)
            space_ui.redraw(self.page)
        self._shown = None
        self.follow(force=True)


def install(page, card):
    page.space_rows = SpaceRows(page, card)
    return page.space_rows
