"""Flat Studio effects browser, timeline drop contract and undoable edits."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from uuid import uuid4

from PySide6.QtCore import QEvent, QMimeData, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QDrag, QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
    QStyle, QStyledItemDelegate, QTabBar, QVBoxLayout, QWidget)

from ..i18n import tr
from ..playback.video_effects_catalog import CATALOG, search, sample_parameters
from ..timeline.studio_transitions import KEY, set_transition
from .studio_transition_ui import _push, push_transitions, targets

MIME = 'application/x-2byteasr-video-fx'
CARD_FRAME_MS = 80          # the cards' loops: about 12 pictures a second
CARD_BUDGET_S = .018        # rendering new loops per timer turn


def card_phases(kind):
    """A card's loop: an effect runs its cycle; a transition holds each side a moment around the cut."""
    steps = [index / 19 for index in range(20)]
    return steps if kind == 'effect' else [0.0] * 5 + steps + [1.0] * 5
ROLE = Qt.ItemDataRole.UserRole
NAME_ROLE = Qt.ItemDataRole.UserRole + 1     # the card's name (Chinese; the bar shows the English too)


def _clock(milliseconds):
    minutes, rest = divmod(max(0, int(milliseconds)), 60_000)
    return f'{minutes:02d}:{rest // 1000:02d}.{rest % 1000:03d}'


def bind_render_routes(page):
    if getattr(page, '_fx_routes_bound', False):
        return
    from ..playback.video_effects_engine import decorate_preview
    original_layers = page._multitrack_preview_layers
    page._multitrack_preview_layers = lambda milliseconds: decorate_preview(page, original_layers(milliseconds), milliseconds)
    page._fx_routes_bound = True


@dataclass(frozen=True)
class Target:
    track: str
    clip: str
    right: str = ''
    edge: str = ''


def clip_for(project, target):
    track = next((track for track in project.video_tracks if track.id == target.track), None)
    clip = next((clip for clip in track.clips if clip.id == target.clip), None) if track else None
    if not clip:
        raise ValueError('找不到目标片段')
    return track, clip


def editable(project, target):
    track, clip = clip_for(project, target)
    if track.locked or not track.enabled or not clip.enabled:
        raise ValueError('目标已锁定或停用')
    return track, clip


def selected_target(page, kind='effect', adjustment=False):
    timeline = page.timeline
    if kind == 'transition':
        saved = next((row for row in page.project.studio_state.get(KEY, []) if
            row['id'] == timeline.selected_transition_id and row['media'] == 'video' and row['edge'] == 'seam'), None)
        if saved:
            return Target(saved['track_id'], saved['left_clip_id'], saved['right_clip_id'])
        seams = targets(page, 'video', 'seam')
        if len(seams) == 1:
            return Target(*seams[0][:3])
        raise ValueError('请选择一个视频剪接点')
    selected = set(timeline.selected_segment_ids) | {timeline.selected_video_clip_id}
    matches = [Target(track.id, clip.id) for track in page.project.video_tracks for clip in track.clips
               if clip.id in selected and (not adjustment or clip.effects.get('fxLayer') == 'adjustment')]
    if len(matches) != 1:
        raise ValueError('请选择一个调整图层' if adjustment else '请选择一个视频片段或调整图层')
    return matches[0]


def at_point(timeline, point, kind):
    track_id = timeline._video_track_at(point)
    track = next((track for track in timeline.project.video_tracks if track.id == track_id), None) if timeline.project else None
    if not track or track.locked or not track.enabled or not timeline.TRACK_HEADER_WIDTH <= point.x() <= timeline._content_right():
        return None
    if kind == 'effect':
        clip = timeline._video_clip_at(track_id, timeline._x_to_time(point.x()))
        return Target(track.id, clip.id) if clip and clip.enabled else None
    clips = sorted(track.clips, key=lambda clip: (clip.timeline_in_ms, clip.id))
    edges = []
    for index, clip in enumerate(clips):
        if not clip.enabled:
            continue
        previous = clips[index - 1] if index else None
        following = clips[index + 1] if index + 1 < len(clips) else None
        if not previous or previous.timeline_out_ms != clip.timeline_in_ms:
            edges.append((clip.timeline_in_ms, Target(track.id, clip.id, edge='in')))
        if not following or clip.timeline_out_ms != following.timeline_in_ms:
            edges.append((clip.timeline_out_ms, Target(track.id, clip.id, edge='out')))
        elif following.enabled:
            edges.append((clip.timeline_out_ms, Target(track.id, clip.id, following.id)))
    distance, target = min(((abs(timeline._time_to_x(stamp) - point.x()), target) for stamp, target in edges),
                           key=lambda pair: (pair[0], not pair[1].right), default=(99, None))
    return target if distance <= 20 else None


def entries(project, target):
    if not project or not target:
        return []
    if target.right:
        return [dict(row['look'], instance=row['id']) for row in project.studio_state.get(KEY, []) if
                row.get('track_id') == target.track and row.get('left_clip_id') == target.clip and
                row.get('right_clip_id') == target.right and (row.get('look') or {}).get('id') in CATALOG]
    try:
        return clip_for(project, target)[1].effects.get('fxStack', [])
    except ValueError:
        return []


def _push_effect(page,target,mutate,label):
    if target is None or target.right or target.edge:
        return _push(page,mutate,label)
    from ..timeline.clip_composition_edit import edited_clips
    try:
        command=edited_clips(page.project,[target.clip],label,mutate)
    except (ValueError,KeyError) as exc:
        page.save_state.setText(tr(str(exc)))
        return False
    if command is not None:
        page.undo_stack.push(command)
        page._sync_multitrack_preview_at(page.timeline.playhead_ms)
        page.timeline.update()
    return True


def apply_preset(page, preset, target, params=None, duration_ms=None):
    if page.project is None or not target or (preset.kind == 'transition') != bool(target.right or target.edge):
        raise ValueError('效果需要片段或调整图层；过渡需要同轨相邻的剪接点')
    values = {field.key: field.clean((params or {}).get(field.key, field.default)) for field in preset.parameters}
    if set(params or {}) - values.keys():
        raise ValueError('效果参数名无效')
    identity = uuid4().hex
    notices = []
    def mutate(working):
        nonlocal identity
        track, clip = editable(working, target)
        entry = dict(id=preset.id, params=values, keyframes={})
        if target.right or target.edge:
            if target.right:
                editable(working, Target(target.track, target.right))
            left = '' if target.edge == 'in' else clip.id
            right = clip.id if target.edge == 'in' else target.right
            duration = int(working.studio_state.get('default_video_transition_ms', 500))
            existing = next((row for row in working.studio_state.get(KEY, []) if row.get('track_id') == track.id and
                             row.get('left_clip_id') == left and row.get('right_clip_id') == right), {})
            record = set_transition(working, 'video', track.id, left, right, target.edge or 'seam',
                                    int(duration_ms or existing.get('duration_ms', duration)), notices=notices)
            record['look'] = entry
            identity = record['id']
        else:
            clip.effects = dict(clip.effects, fxStack=[*clip.effects.get('fxStack', []), dict(entry, instance=identity)])
    if not _push_effect(page,target,mutate,'应用 ' + preset.title):
        raise ValueError(page.save_state.text())
    if notices:
        page.save_state.setText(notices[0])
    if target.right or target.edge:
        page.timeline.selected_transition_id = identity
    if not target.edge:
        focus_target(page, target, identity)
    return identity


# A parameter may also have keys in the clip's own time (``source_keys``): the fades of the AI's effects and the
# keyframe rows of the timeline write them, and the picture is drawn by them instead of ``params`` and ``keyframes``.

def _moment(clip, phase):
    """The clip's own time at a phase of it, as the keyframe rows count it."""
    length = clip.source_out_ms - clip.source_in_ms
    return min(clip.source_out_ms - 1, clip.source_in_ms + round(min(1., max(0., phase)) * length))


def _strongest(keys):
    return max((key[1] for key in keys), key=abs)


def _set_source_keys(clip, entry, field, value, at):
    """The slider moves the strongest point and everything else with it, so that a fade keeps its times and shape;
    a key at the playhead is one more point."""
    keys = [list(key) for key in entry['source_keys'][field.key]]
    if at is not None:
        stamp = _moment(clip, at)
        keys = [key for key in keys if abs(key[0] - stamp) > 1]
        if value is not None:
            keys = sorted([*keys, [stamp, field.clean(value), 'linear']], key=lambda key: key[0])
    else:
        entry['params'][field.key] = value
        if field.control in ('slider', 'integer'):
            top, aim = _strongest(keys), value or 1e-12     # draws nothing, and the fade can still be brought back from it
            keys = [[ms, field.clean(float(f'{old * aim / top:.9g}') if top else value), curve] for ms, old, curve in keys]
    curves = {name: curve for name, curve in entry['source_keys'].items() if name != field.key}
    entry['source_keys'] = {**curves, **({field.key: keys} if keys else {})}


def _drawn(preset, entry, phase, clip=None):
    """The parameters the picture is drawn with at a phase of the clip or transition."""
    if clip is not None and entry.get('source_keys'):
        from ..timeline.video_keyframes import FX, sampled_effects
        whole = {name: value for name, value in entry.items() if name not in ('start_ms', 'end_ms')}
        entry, = sampled_effects({FX: [whole]}, _moment(clip, phase))[FX]
    return sample_parameters(preset, entry['params'], entry['keyframes'], round(phase, 6))


def _numbers(preset, entry, phase, clip=None):
    """``_drawn``, but a number with keys in the clip's own time as strong as it gets: that is what its slider moves."""
    keys = entry.get('source_keys') or {}
    return {**_drawn(preset, entry, phase, clip), **{
        field.key: round(_strongest(keys[field.key]), 6) for field in preset.parameters
        if keys.get(field.key) and field.control in ('slider', 'integer')}}


def _keyed(entry, key, phase, clip=None):
    keys = (entry.get('source_keys') or {}).get(key)
    if keys and clip is not None:
        return any(abs(point[0] - _moment(clip, phase)) <= 1 for point in keys)
    return any(abs(stamp - round(phase, 6)) < .000001 for stamp, _ in entry['keyframes'].get(key, []))


def edit_entry(page, target, identity, key=None, value=None, *, at=None, remove=False):
    def mutate(working):
        track, clip = editable(working, target)
        existing = next((entry for entry in entries(working, target) if entry.get('instance') == identity), None)
        if not existing:
            raise ValueError('已应用的效果不存在')
        entry = deepcopy(existing)
        if not remove:
            field = next((field for field in CATALOG[entry['id']].parameters if field.key == key), None)
            if not field:
                raise ValueError('效果参数名无效')
            value_clean = field.clean(value) if value is not None or at is None else None
            if (entry.get('source_keys') or {}).get(key):
                _set_source_keys(clip, entry, field, value_clean, at)
            elif at is None:
                entry['params'][key] = value_clean
            else:
                stamp = round(min(1., max(0., at)), 6)
                keys = entry['keyframes'].get(key, [])
                points = [point for point in keys if abs(point[0]-stamp) > .000001]
                if value is not None:
                    points.append([stamp, value_clean])
                entry['keyframes'][key] = sorted(points)
        if target.right:
            records = working.studio_state[KEY]
            if remove:
                working.studio_state[KEY] = [row for row in records if row['id'] != identity]
            else:
                entry.pop('instance')
                next(row for row in records if row['id'] == identity)['look'] = entry
        else:
            clip.effects = dict(clip.effects, fxStack=[entry if row.get('instance') == identity else row
                for row in clip.effects.get('fxStack', []) if not (remove and row.get('instance') == identity)])
    return _push_effect(page,target,mutate,'移除效果' if remove else '调整效果参数')


def new_adjustment(page):
    from ..projects.studio_project import VideoTrack, VideoTransform
    target = selected_target(page)
    used = {track.id for track in page.project.video_tracks}
    track_number = next(number for number in range(1, len(used) + 2) if f'V{number}' not in used)
    created = Target(f'V{track_number}', 'fx-layer-' + uuid4().hex[:12])
    def mutate(working):
        _, source = editable(working, target)
        carrier = replace(source, id=created.clip, transform=VideoTransform(), audio_enabled=False,
                          effects={'fxLayer': 'adjustment', 'fxStack': []})
        working.video_tracks.append(VideoTrack(created.track, '调整图层', [carrier],
                z_index=1 + max(track.z_index for track in working.video_tracks)))
    if not _push(page, mutate, '新建调整图层'):
        raise ValueError(page.save_state.text())
    timeline = page.timeline
    timeline.selected_video_track_id, timeline.selected_video_clip_id = created.track, created.clip
    timeline.selected_segment_ids = {created.clip}
    timeline.video_clip_selected.emit(created.track, created.clip)
    focus_target(page, created)
    return created


def toggle_entry(page, target, identity, enabled):
    """Switch one clip effect off or back on without removing it (the stack keeps its place)."""
    def mutate(working):
        _, clip = editable(working, target)
        stack = []
        for row in clip.effects.get('fxStack', []):
            if row.get('instance') == identity:
                row = {key: value for key, value in row.items() if key != 'enabled'}
                if not enabled:
                    row['enabled'] = False
            stack.append(row)
        clip.effects = dict(clip.effects, fxStack=stack)
    return _push_effect(page,target,mutate,'打开效果' if enabled else '关掉效果')


def move_entry(page, target, identity, index):
    """Move one clip effect to another place in the stack (earlier rows are computed first)."""
    def mutate(working):
        _, clip = editable(working, target)
        stack = list(clip.effects.get('fxStack', []))
        row = next((row for row in stack if row.get('instance') == identity), None)
        if row is None:
            raise ValueError('已应用的效果不存在')
        stack.remove(row)
        stack.insert(max(0, min(len(stack), int(index))), row)
        clip.effects = dict(clip.effects, fxStack=stack)
    return _push_effect(page,target,mutate,'调整效果顺序')


def copy_stack(page, target):
    """Give every other clip on the same track this clip's effects; returns how many clips changed."""
    count = 0
    def mutate(working):
        nonlocal count
        track, clip = editable(working, target)
        stack = clip.effects.get('fxStack', [])
        layer = clip.effects.get('fxLayer')
        for other in track.clips:
            if other.id != clip.id and other.enabled and other.effects.get('fxLayer') == layer:
                other.effects = dict(other.effects, fxStack=[dict(deepcopy(row), instance=uuid4().hex) for row in stack])
                count += 1
        if not count:
            raise ValueError('这条轨道上没有别的片段')
    return count if _push(page, mutate, '复制效果到同轨片段') else 0


def seam_targets(project):
    """Every cut point of the unlocked video tracks, in time order."""
    found = []
    for track in (project.video_tracks if project else ()):
        if track.locked or not track.enabled:
            continue
        clips = sorted(track.clips, key=lambda clip: (clip.timeline_in_ms, clip.id))
        for left, right in zip(clips, clips[1:]):
            if left.enabled and right.enabled and left.timeline_out_ms == right.timeline_in_ms:
                found.append((left.timeline_out_ms, Target(track.id, left.id, right.id)))
    return [target for _, target in sorted(found, key=lambda row: (row[0], row[1].track))]


def default_seam(page, last=None):
    """The cut point to work on: the transition chosen on the timeline, ``last``, else the nearest to the playhead."""
    project, timeline = page.project, page.timeline
    if project is None:
        return None
    for row in project.studio_state.get(KEY, []):
        if row.get('id') == timeline.selected_transition_id and row.get('media') == 'video' and row.get('edge') == 'seam':
            return Target(row['track_id'], row['left_clip_id'], row['right_clip_id'])
    seams = seam_targets(project)
    if last in seams:
        return last
    playhead = int(timeline.playhead_ms)
    return min(seams, key=lambda seam: abs(clip_for(project, seam)[1].timeline_out_ms - playhead), default=None)


def go_to_seam(page, target, step):
    """Move the playhead to the cut point ``step`` after ``target`` (around the ends); answers it."""
    seams = seam_targets(page.project)
    if not seams:
        return None
    found = seams[(seams.index(target) + step) % len(seams)] if target in seams else seams[0]
    record = seam_record(page.project, found)
    timeline = page.timeline
    timeline.selected_transition_id = record['id'] if record else ''
    stamp = clip_for(page.project, found)[1].timeline_out_ms
    try:
        page._seek(stamp / 1000.)
    except Exception:  # noqa: BLE001 - a page without a player still moves the playhead
        timeline.set_playhead(stamp)
    timeline.update()
    return found


def seam_record(project, target):
    return next((row for row in (project.studio_state.get(KEY, []) if project else []) if
                 row.get('media') == 'video' and row.get('edge') == 'seam' and row.get('track_id') == target.track
                 and row.get('left_clip_id') == target.clip and row.get('right_clip_id') == target.right), None)


def set_seam_duration(page, target, milliseconds):
    def mutate(working):
        editable(working, target)
        set_transition(working, 'video', target.track, target.clip, target.right, 'seam', int(milliseconds))
    return push_transitions(page, mutate, '调整过渡时长')


def apply_to_all_seams(page, target):
    """Put this cut point's transition (look, values and length) on every other cut point."""
    record = seam_record(page.project, target)
    if not record or not record.get('look'):
        raise ValueError('这个剪接点还没有过渡')
    count = 0
    def mutate(working):
        nonlocal count
        for seam in seam_targets(working):
            if seam == target:
                continue
            item = set_transition(working, 'video', seam.track, seam.clip, seam.right, 'seam', record['duration_ms'])
            item['look'] = deepcopy(record['look'])
            count += 1
        if not count:
            raise ValueError('没有别的剪接点')
    return count if push_transitions(page, mutate, '过渡加到全部剪接点') else 0


def focus_target(page, target, identity=None):
    browser = getattr(page, 'effects_library', None)
    if browser is not None:
        browser.focus(target, identity)


def handle_drop(timeline, event, *, commit=False, entering=False):
    from .palette_drop import caption_drop, highlight
    if caption_drop(timeline, event, commit=commit, entering=entering):
        return True
    highlight(timeline)
    if not event.mimeData().hasFormat(MIME):
        return False
    event.ignore()
    preset = CATALOG.get(bytes(event.mimeData().data(MIME)).decode('ascii', 'replace'))
    page = getattr(timeline, '_fx_page', None)
    if page and preset:
        if entering and timeline.project:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return True
        target = at_point(timeline, event.position().toPoint(), preset.kind)
        if target:
            try:
                if commit:
                    apply_preset(page, preset, target)
                else:
                    rect = timeline._media_clip_rect('video', target.track, target.clip)
                    if rect and (target.right or target.edge):
                        x = rect.left() if target.edge == 'in' else rect.right()
                        rect.setLeft(x - 10)
                        rect.setRight(x + 10)
                    highlight(timeline, rect)
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
            except ValueError as error:
                page.save_state.setText(str(error))
    return True


class Cards(QListWidget):
    def mimeData(self, items):
        mime = QMimeData()
        if items:
            mime.setData(MIME, items[0].data(ROLE).encode('ascii'))
        return mime

    def startDrag(self, actions):
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(self.selectedItems()))
        from ..system.qt_threads import native_action
        native_action(self, lambda: drag.exec(Qt.DropAction.CopyAction))


def _picture_rect(view, rect):
    """Where a card's picture sits in its cell ``rect`` (the delegate draws it there)."""
    from ..design import card_grid
    size = view.iconSize() if view is not None else QSize(120, 68)
    return QRectF(rect.x() + (rect.width() - size.width()) / 2, rect.y() + card_grid.PICTURE_TOP,
                  size.width(), size.height())


def _card_key(preset_id):
    from ..caption_style.motion_card_prefs import card_key
    preset = CATALOG.get(preset_id)
    return card_key(preset.kind, preset.id) if preset is not None else ''


class _CardPainter(QStyledItemDelegate):
    """2026-12-04 (user's pick C): the card is its picture and its Chinese name, drawn as the
    字幕动效 cards are (``card_grid.paint_card``); what it does is the bar's above the grid.
    2026-12-09: the favourite star in the picture's corner."""

    def paint(self, painter, option, index):
        from ..caption_style.motion_card_prefs import prefs
        from ..design import card_grid
        view = self.parent()
        rect = option.rect
        picture = _picture_rect(view, rect)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        state = option.state
        card_grid.paint_card(painter, picture, index.data(NAME_ROLE) or index.data(Qt.ItemDataRole.DisplayRole),
                             hovered=bool(state & QStyle.StateFlag.State_MouseOver),
                             selected=bool(state & QStyle.StateFlag.State_Selected),
                             font=card_grid.name_font(option.font), icon=icon, room=rect.width() - 4,
                             favourite=prefs().is_favourite(_card_key(index.data(ROLE))),
                             star_hot=index.row() == getattr(view, 'star_hot', -1))

    def sizeHint(self, option, index):
        view = self.parent()
        grid = view.gridSize() if view is not None else QSize()
        return grid if grid.isValid() else super().sizeHint(option, index)


class _FormSlot:
    """Where the chosen entry's value editors are; callers reach them as ``scroll.widget()``."""

    def __init__(self):
        self.form = None

    def widget(self):
        return self.form


class EffectsLibrary(QWidget):
    """动效 › 画面效果 / 过渡 (2026-12-04, user's pick D: A's stage plus C's stack).

    Top to bottom: a stage that test-plays whatever the pointer is over; what the selection
    already carries -- a clip's effects, one row each (drag to reorder, the main value on the
    row, switch off, remove), or a cut point and its transition; then the shelf, where one
    click adds an effect to the clip or changes the cut point's transition. ``kind`` picks
    the half ('effect', 'transition', or None for a shelf with both).
    """
    THUMB = (160, 90)
    _thumbs: dict = {}          # preset id -> QPixmap, shared by every library
    _samples = None

    def __init__(self, page):
        super().__init__(getattr(page, 'motion_page', None) or page.context_stack)
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import blend_hex, theme_definition
        from . import effects_stack_ui as parts
        theme = theme_definition(theme_key())
        self.setObjectName('fxLibrary')
        self.setStyleSheet(f'''QWidget#fxLibrary, QWidget#fxParameters, QWidget#fxBodyHost {{background:{theme.panel};}}
            QWidget#fxLibrary QLabel {{color:{theme.text_secondary}; background:transparent;}}
            QLabel#fxSection {{color:{theme.text}; font-weight:700; font-size:14px;}}
            QLabel#fxNote, QLabel#fxValue {{color:{theme.text_muted}; font-size:12px;}}
            QLabel#fxValue {{color:{theme.text_secondary};}}
            QTabBar#fxCategories::tab {{background:{theme.surface}; color:{theme.text_secondary}; padding:4px 11px;
                margin-right:5px; border-radius:12px; border:1px solid transparent;}}
            QTabBar#fxCategories::tab:selected {{background:{theme.accent_soft}; color:{theme.accent_text};
                border-color:{theme.accent};}}
            QTabBar#fxCategories QToolButton {{background:{theme.panel}; border:0; border-radius:6px;}}
            QTabBar#fxCategories QToolButton:hover {{background:{theme.surface};}}
            QListWidget#fxCards {{background:transparent; border:0; outline:0; min-height:216px; font-size:13px;}}
            QFrame#fxRow {{background:{theme.surface}; border:1.5px solid transparent; border-radius:10px;}}
            QFrame#fxRow[on="true"], QFrame#fxEdit {{background:{theme.accent_soft}; border:1.5px solid {theme.accent};
                border-radius:10px;}}
            QLabel#fxRowTitle {{color:{theme.text}; font-weight:700; font-size:13px;}}
            QFrame#fxRow[on="true"] QLabel#fxRowTitle, QLabel#fxEditTitle {{color:{theme.accent_text}; font-weight:700;
                font-size:13px;}}
            QFrame#fxRow[off="true"] QLabel#fxRowTitle {{color:{theme.text_muted}; font-weight:400;}}
            QFrame#fxShelfLine {{background:{theme.border}; border:0; max-height:1px; min-height:1px;}}
            QToolButton#fxIcon {{background:transparent; border:0; border-radius:8px;}}
            QToolButton#fxIcon:hover {{background:{blend_hex(theme.surface_elevated, theme.text, .12)};}}
            QPushButton#fxQuiet {{background:{theme.surface}; color:{theme.text_secondary}; border:0;
                border-radius:9px; padding:0 11px;}}
            QPushButton#fxQuiet:hover {{color:{theme.text}; background:{theme.surface_elevated};}}
            QPushButton#fxQuiet:disabled {{color:{theme.text_muted};}}
            QPushButton#fxQuiet:checked {{background:{theme.accent_soft}; color:{theme.accent_text};
                border:1px solid {theme.accent};}}
            QPushButton#fxLink {{background:transparent; border:0; color:{theme.accent_text}; padding:0 2px;}}
            QPushButton#fxLink:hover {{color:{theme.text};}}
            QPushButton#fxLink:disabled {{color:{theme.text_muted};}}
            QPushButton[fxPin="true"] {{padding:0px; min-width:22px; background:transparent; border:0;
                color:{theme.text_muted};}}
            QPushButton[fxPin="true"][keyed="true"] {{color:{theme.warning};}}
            QPushButton[fxPin="true"]:hover {{color:{theme.text};}}''')
        self.page, self.target, self.identity = page, None, None
        self.preview_id, self.tick, self.preview_values = '', 0, {}
        self.samples = None
        self.kind = None
        self._trying = False
        self._seam = None                    # the cut point the 过渡 half last worked on
        from .effects_stage_frames import StageFrames
        self.footage = StageFrames(page, self)
        self.footage.arrived.connect(self._frames_arrived)
        self._last_click = ('', 0.)
        # 2026-12-04 (user): every card keeps playing, on the source video's current picture.
        self._card_frames = {}               # preset id -> (key, [QPixmap per phase])
        self._card_tick = 0
        self.card_timer = QTimer(self, interval=CARD_FRAME_MS)
        self.card_timer.timeout.connect(self._advance_cards)
        self.scroll = _FormSlot()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(4)
        # The stage stays put: whatever part of the page is scrolled to, the pointer's card plays on it.
        self.stage = parts.FxStage()
        self.stage.replay.connect(self.replay)
        top = QVBoxLayout()
        top.setContentsMargins(14, 4, 14, 4)
        top.addWidget(self.stage)
        layout.addLayout(top)
        self.body = QScrollArea(widgetResizable=True)
        self.body.setObjectName('fxBody')
        self.body.setFrameShape(QScrollArea.Shape.NoFrame)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName('fxBodyHost')
        self.body.setWidget(body)
        layout.addWidget(self.body, 1)
        content = QVBoxLayout(body)
        content.setContentsMargins(14, 0, 14, 4)
        content.setSpacing(8)
        # ---- what the selection carries
        # 2026-12-04 (user): no title rows. The cut point's ‹ › sit beside its strip, 调整图层 and
        # search moved to the foot and the category row; where it is shows in the stage's corner.
        self.adjustment_button = parts.link_button('调整图层', '新建调整图层：加在它上面的效果会处理它下方的所有画面')
        self.adjustment_button.clicked.connect(self.adjustment)
        self.seam_back = parts.icon_button('fa5s.chevron-left', '上一个剪接点')
        self.seam_next = parts.icon_button('fa5s.chevron-right', '下一个剪接点')
        self.seam_count = QLabel(self)               # the stage says 「剪接点 2 / 3」; kept for callers
        self.seam_count.hide()
        self.seam_back.clicked.connect(lambda: self.step_seam(-1))
        self.seam_next.clicked.connect(lambda: self.step_seam(1))
        self.cut_row = QWidget()
        cut_line = QHBoxLayout(self.cut_row)
        cut_line.setContentsMargins(0, 0, 0, 0)
        cut_line.setSpacing(2)
        self.cut = parts.CutStrip()
        cut_line.addWidget(self.seam_back)
        cut_line.addWidget(self.cut, 1)
        cut_line.addWidget(self.seam_next)
        content.addWidget(self.cut_row)
        self.edit = QFrame()
        self.edit.setObjectName('fxEdit')
        self.edit_column = QVBoxLayout(self.edit)
        self.edit_column.setContentsMargins(10, 8, 10, 9)
        self.edit_column.setSpacing(8)
        self.seam_length = None         # the cut under a magnifier, made for the first transition shown
        content.addWidget(self.edit)
        self.stack = parts.StackHost()
        self.stack.moved.connect(lambda identity, index: move_entry(self.page, self.target, identity, index))
        content.addWidget(self.stack)
        self.empty = QLabel()
        self.empty.setObjectName('fxNote')
        self.empty.setWordWrap(True)
        content.addWidget(self.empty)
        # ---- shelf
        line = QFrame()
        line.setObjectName('fxShelfLine')
        content.addSpacing(2)
        content.addWidget(line)
        self.find_button = parts.icon_button('fa5s.search', '按名称、拼音或用途找', checkable=True)
        self.query = QLineEdit(placeholderText='搜索效果名称、拼音或用途')
        self.query.setClearButtonEnabled(True)
        self.query.hide()
        # 2026-12-16: the 动效 page's own box searches both halves and fills this one.
        self._own_search = getattr(page, 'motion_page', None) is None
        self.find_button.setVisible(self._own_search)
        self.find_button.toggled.connect(self._show_search)
        content.addWidget(self.query)
        self.category = QTabBar()
        self.category.setObjectName('fxCategories')
        self.category.setExpanding(False)
        self.category.setDrawBase(False)
        self.category.setUsesScrollButtons(True)
        self.category.setElideMode(Qt.TextElideMode.ElideNone)
        self._fill_categories()
        categories = QHBoxLayout()
        categories.setContentsMargins(0, 0, 0, 0)
        categories.setSpacing(4)
        categories.addWidget(self.category, 1)
        # 2026-12-09 (user): only the starred cards; works with the search and the categories.
        self.favourite_button = QPushButton(tr('★ 收藏'))
        self.favourite_button.setObjectName('fxQuiet')
        self.favourite_button.setCheckable(True)
        self.favourite_button.setFixedHeight(26)
        self.favourite_button.setToolTip(tr('只显示收藏的卡片（点卡片右上角的星标收藏）'))
        self.favourite_button.toggled.connect(self.refresh_cards)
        categories.addWidget(self.favourite_button)
        categories.addWidget(self.find_button)
        content.addLayout(categories)
        # 2026-12-04 (user's pick C): the bar that tells the pointer's card (or the chosen one).
        from ..design.card_info import CardInfo
        self.info = CardInfo()
        content.addWidget(self.info)
        self.cards = Cards()
        self.cards.setObjectName('fxCards')
        self.cards.setViewMode(QListView.ViewMode.IconMode)
        self.cards.setMovement(QListView.Movement.Static)
        self.cards.setResizeMode(QListView.ResizeMode.Adjust)
        self.cards.setWrapping(True)
        self.cards.setWordWrap(False)
        self.cards.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.cards.setUniformItemSizes(True)
        self.cards.setIconSize(QSize(120, 68))
        self.cards.setSpacing(0)
        self.cards.setDragEnabled(True)
        self.cards.setMouseTracking(True)
        self.cards.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.cards.setItemDelegate(_CardPainter(self.cards))
        self.cards.setMinimumWidth(65)
        # 2026-12-06 (user): one scroll bar for the page. The cards are as tall as their rows and
        # scroll with the categories and the bar above them; only the stage stays put.
        self.cards.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cards.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.cards.installEventFilter(self)
        self.cards.viewport().installEventFilter(self)
        self.cards.star_hot = -1
        self._star_press = -1
        self.cards.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.cards.customContextMenuRequested.connect(self._card_menu)
        content.addWidget(self.cards)
        content.addStretch(1)
        # Kept for callers: the playing picture is the stage's, mirrored on this label.
        self.preview = QLabel(self)
        self.preview.hide()
        self.applied = QComboBox(self)               # keeps the selection API; the rows show it
        self.applied.hide()
        # ---- foot
        foot = QHBoxLayout()
        foot.setContentsMargins(14, 2, 14, 0)
        foot.setSpacing(8)
        self.hint = QLabel('效果拖到片段，过渡拖到剪接点。')
        self.hint.setObjectName('fxNote')
        self.hint.setWordWrap(True)
        foot.addWidget(self.hint, 1)
        foot.addWidget(self.adjustment_button)
        self.copy_button = parts.link_button('复制到同轨其他片段', '同轨其他片段的效果会换成和这个片段一样（可以撤销）')
        self.copy_button.clicked.connect(self.copy_to_track)
        foot.addWidget(self.copy_button)
        layout.addLayout(foot)
        self.timer = QTimer(self, interval=90)
        self.timer.timeout.connect(self.preview_frame)
        self.query.textChanged.connect(self.refresh_cards)
        self.category.currentChanged.connect(self.refresh_cards)
        self.cards.itemEntered.connect(self.hover)
        self.cards.currentItemChanged.connect(lambda item, previous: self.hover(item))
        self.cards.itemClicked.connect(self._clicked)
        self.applied.currentIndexChanged.connect(self.refresh_form)
        page.timeline.video_clip_selected.connect(lambda track, clip: self.inspect(Target(track, clip)))
        page.timeline.segment_selected.connect(lambda *_: self.inspect_selection())
        page.timeline.transition_selected.connect(self.inspect_seam)
        getattr(page.undo_stack, 'documentIndexChanged', page.undo_stack.indexChanged).connect(self.after_edit)
        from ..caption_style.motion_card_prefs import prefs
        prefs().changed.connect(self._prefs_changed)
        self.refresh_cards()
        self._arrange()

    # ---- shelf
    def _show_search(self, on):
        self.query.setVisible(bool(on) or bool(self.query.text()))
        if on:
            self.query.setFocus()
        elif not self.query.text():
            self.query.hide()

    def eventFilter(self, watched, event):
        if watched is self.cards and event.type() == QEvent.Type.Resize:
            self._fit_grid()
        elif watched is self.cards.viewport():
            kind = event.type()
            if kind == QEvent.Type.Leave:
                self._set_star_hot(-1)
                self.rest()
            elif kind == QEvent.Type.MouseMove:
                self._set_star_hot(self._star_row(event.position().toPoint()))
            elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) \
                    and event.button() == Qt.MouseButton.LeftButton:
                row = self._star_row(event.position().toPoint())
                if row >= 0:
                    # The star is a button of its own: no adding the effect, no drag.
                    if kind == QEvent.Type.MouseButtonPress:
                        self._star_press = row
                        self.toggle_favourite(self.cards.item(row))
                    return True
            elif kind == QEvent.Type.MouseButtonRelease and self._star_press >= 0:
                self._star_press = -1
                return True
        return super().eventFilter(watched, event)

    # ---- favourites and custom cards (2026-12-09)
    def _star_row(self, point):
        item = self.cards.itemAt(point)
        if item is None:
            return -1
        from ..design.card_grid import star_rect
        box = star_rect(_picture_rect(self.cards, self.cards.visualItemRect(item))).adjusted(-2, -2, 2, 2)
        return self.cards.row(item) if box.contains(QPointF(point)) else -1

    def _set_star_hot(self, row):
        if self.cards.star_hot != row:
            self.cards.star_hot = row
            self.cards.viewport().update()

    def toggle_favourite(self, item):
        from ..caption_style.motion_card_prefs import prefs
        key = _card_key(item.data(ROLE)) if item is not None else ''
        if key:
            prefs().toggle_favourite(key)

    def _card_menu(self, point):
        item = self.cards.itemAt(point)
        preset = CATALOG.get(item.data(ROLE)) if item is not None else None
        if preset is None:
            return
        from ..caption_style.motion_card_prefs import add_menu_items
        from ..design.card_grid import split_title
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.cards, theme_on_show=True)
        add_menu_items(menu, _card_key(preset.id), split_title(preset.title)[0], parent=self)
        menu.exec(self.cards.viewport().mapToGlobal(point))

    def _prefs_changed(self, key):
        from ..caption_style.motion_card_prefs import EVERY_CARD
        if key == EVERY_CARD or key.startswith(('effect/', 'transition/')):
            self.refresh_cards()
            self.tell()

    def _fit_grid(self):
        # The scroll bar's room is always kept, so the columns do not jump when the bar comes and goes.
        # 2026-12-04: columns, picture and the name's room are the 动效 pages' shared grid
        # (``design/card_grid``), the same as the 字幕动效 cards.
        from ..design import card_grid
        width = self.cards.width() - card_grid.scrollbar_room(self.cards.verticalScrollBar())
        if width <= 40:
            return
        columns = card_grid.columns_for(width)
        cell_width = max(60, (width - 2) // columns)
        picture = QSize(*card_grid.picture_size(cell_width))
        # 2026-12-04 (user: the names were covered by the pictures): the item's margin, padding
        # and border take 14 px on top of the picture and the text line; the cell holds all.
        cell = QSize(cell_width, picture.height() + card_grid.NAME_ROOM)
        self.cards.setIconSize(picture)
        self.cards.setGridSize(cell)
        for row in range(self.cards.count()):
            self.cards.item(row).setSizeHint(QSize(cell.width() - 4, cell.height() - 4))
        shown = sum(not self.cards.item(row).isHidden() for row in range(self.cards.count()))
        rows = max(1, -(-shown // columns))
        self.cards.setFixedHeight(rows * cell.height() + 2 * self.cards.frameWidth() + 4)
        self._card_frames.clear()

    @classmethod
    def frames(cls):
        if cls._samples is None:
            from ..playback import video_effects_engine as engine
            from ..playback.transition_looks import sample_frames
            cls._samples = tuple(engine.from_qimage(frame) for frame in sample_frames(*cls.THUMB))
        return cls._samples

    @classmethod
    def picture(cls, preset, phase=.5, values=None):
        """The preset on the sample frame; the resting picture (phase .5) is kept."""
        from ..playback import video_effects_engine as engine
        resting = phase == .5 and not values
        if resting and preset.id in cls._thumbs:
            return cls._thumbs[preset.id]
        first, second = cls.frames()
        try:
            frame = (engine.render_effect(preset.id, first, phase, values or {}, previous=second)
                     if preset.kind == 'effect' else engine.render_transition(preset.id, first, second, phase, values or {}))
            pixmap = QPixmap.fromImage(engine.to_qimage(frame))
        except Exception:  # noqa: BLE001 - one effect that cannot draw must not empty the grid
            pixmap = QPixmap()
        if resting:
            cls._thumbs[preset.id] = pixmap
        return pixmap

    def set_kind(self, kind):
        """Show effects ('effect'), transitions ('transition') or both (None)."""
        if kind != self.kind:
            self.kind = kind
            self._fill_categories()
            self.refresh_cards()
            self.inspect_selection()

    def _fill_categories(self):
        """Only the categories of what the grid shows (效果 and 过渡 have their own)."""
        bar = self.category
        blocked = bar.blockSignals(True)
        while bar.count():
            bar.removeTab(0)
        bar.addTab('全部')
        for category in dict.fromkeys(preset.category for preset in CATALOG.values()
                                      if self.kind is None or preset.kind == self.kind):
            bar.setTabData(bar.addTab(category), category)
        bar.setCurrentIndex(0)
        bar.blockSignals(blocked)

    def refresh_cards(self, *_):
        from PySide6.QtGui import QIcon
        from ..design.card_grid import rounded, split_title
        from ..playback.video_effects_hints import hint
        from ..caption_style.motion_card_prefs import card_key, prefs
        store = prefs()
        if self._own_search and self.query.text() and self.query.isHidden():
            self.query.show()
        self.cards.clear()
        category = self.category.tabData(self.category.currentIndex())
        found = search(self.query.text(), kind=self.kind, category=category)
        if self.query.text().strip():
            # 2026-12-09: a name of the user's own is found too (the effect's id never changes).
            seen = {preset.id for preset in found}
            found += [preset for preset in CATALOG.values()
                      if preset.id not in seen and (self.kind is None or preset.kind == self.kind)
                      and (category is None or preset.category == category)
                      and store.matches(card_key(preset.kind, preset.id), self.query.text())]
        favourites_only = getattr(self, 'favourite_button', None) is not None and self.favourite_button.isChecked()
        if favourites_only:
            found = [preset for preset in found if store.is_favourite(card_key(preset.kind, preset.id))]
        for preset in found:
            item = QListWidgetItem(QIcon(rounded(self.picture(preset))), preset.title)
            item.setData(ROLE, preset.id)
            item.setData(NAME_ROLE, store.shown_name(card_key(preset.kind, preset.id), split_title(preset.title)[0]))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
            # 2026-12-04 (pick C): the bar above tells what it does; no tooltip over the cards.
            item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, hint(preset.id))
            self.cards.addItem(item)
        self._fit_grid()
        blocked = self.cards.blockSignals(True)
        self.cards.setCurrentRow(-1)
        self.cards.blockSignals(blocked)
        self._mark_current()
        if not self.cards.count():
            self.hint.setText(tr('还没有收藏：点卡片右上角的星标收藏，或右键选「收藏」。') if favourites_only
                              else tr('没有匹配的效果，换个词或分类试试。'))
        if self._trying or self.preview_id not in CATALOG:
            self._trying = False
            self.rest()

    def _mark_current(self):
        """On the 过渡 half the ringed card is the one this cut point uses."""
        if not (self.target and self.target.right):
            return
        look = (seam_record(self.page.project, self.target) or {}).get('look') or {}
        for row in range(self.cards.count()):
            if self.cards.item(row).data(ROLE) == look.get('id'):
                blocked = self.cards.blockSignals(True)
                self.cards.setCurrentRow(row)
                self.cards.blockSignals(blocked)
                return

    # ---- stage
    def hover(self, item):
        if item:
            self.preview_id, self.tick, self.preview_values, self._trying = item.data(ROLE), 0, {}, True
            self.tell(CATALOG.get(item.data(ROLE)))
            self.preview_frame()

    def tell(self, preset=None):
        """The bar above the cards: ``preset``, else the chosen card, else an invitation to point."""
        if preset is None:
            current = self.cards.currentItem()
            preset = CATALOG.get(self.preview_id) or (CATALOG.get(current.data(ROLE)) if current else None)
        if preset is None:
            self.info.invite()
            return
        from ..design.card_grid import split_title
        from ..playback.video_effects_hints import hint
        name, english = split_title(preset.title)
        from ..caption_style.motion_card_prefs import prefs
        alias = prefs().alias(_card_key(preset.id))
        if alias:
            name, english = alias, ' '.join(part for part in (tr(name), english) if part)
        kind = tr('过渡') if preset.kind == 'transition' else tr('效果')
        self.info.show_card(tr(name), english, tr(hint(preset.id)), f'{kind} · {tr(preset.category)}', key=preset.id)

    def rest(self):
        """Nothing is being tried: the stage goes back to the chosen row (or the cut point's transition)."""
        entry = next((entry for entry in entries(self.page.project, self.target)
                      if entry.get('instance') == self.identity), None) if self.target else None
        if entry and entry.get('id') in CATALOG:
            preset = CATALOG[entry['id']]
            try:
                values = _drawn(preset, entry, self.phase(), self._clip_of(self.target))
            except (ValueError, KeyError, StopIteration):
                values = dict(entry.get('params') or {})
            self.preview_id, self.preview_values, self._trying = preset.id, values, False
        else:
            self.preview_id, self.preview_values, self._trying = '', {}, False
        self.tell()
        self.preview_frame()

    def replay(self):
        self.tick = 0
        self.preview_frame()

    def stage_pair(self):
        return self.footage.pair()

    def _stage_hint(self):
        target, project = self.target, self.page.project
        if project is None or target is None:
            return tr('指向下面任何一个，就在这里试播')
        if target.right:
            seams = seam_targets(project)
            try:
                stamp = clip_for(project, target)[1].timeline_out_ms
            except ValueError:
                return ''
            if target in seams:
                return tr('剪接点 {index} / {count} · {time}', index=seams.index(target) + 1, count=len(seams),
                          time=_clock(int(stamp)))
            return _clock(int(stamp))
        if self.footage.real is None:
            still = self._still()
            return tr('当前画面') if still is not None and still.image is not None else tr('示例画面')
        if not self.footage.at_playhead:
            return tr('这个片段开头的画面')
        return tr('当前画面 {time}', time=_clock(int(self.page.timeline.playhead_ms)))

    def preview_frame(self):
        if not self.isVisible():
            return
        from ..playback import video_effects_engine as engine
        if self.tick % 11 == 0:
            self.footage.request()
        preset = CATALOG.get(self.preview_id)
        first, second = self.stage_pair()
        self.samples = (first, second)
        phase = self.tick % 24 / 23
        self.tick += 1
        try:
            if preset is None:
                frame = first
            elif preset.kind == 'effect':
                frame = engine.render_effect(preset.id, first, phase, self.preview_values or {}, previous=second)
            else:
                frame = engine.render_transition(preset.id, first, second, phase, self.preview_values or {})
            pixmap = QPixmap.fromImage(engine.to_qimage(frame))
        except Exception:  # noqa: BLE001 - one effect that cannot draw must not stop the stage
            pixmap = QPixmap()
        self.preview.setPixmap(pixmap)
        self.stage.show_frame(pixmap, preset.title if preset else '', self._stage_hint(), self._trying)

    def _frames_arrived(self):
        if self.target and self.target.right:
            self._show_cut()
        self.preview_frame()

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()
        self.card_timer.start()
        still = self._still()
        if still is not None:
            if not getattr(self, '_still_connected', False):
                still.changed.connect(self._still_changed)
                self._still_connected = True
            still.attach(self)
        if self.target is None:
            self.inspect_selection()
        elif getattr(self,'_refresh_on_show',False):
            self.inspect(self.target,self.identity)
        self._refresh_on_show = False

    def hideEvent(self, event):
        self.timer.stop()
        self.card_timer.stop()
        still = self._still()
        if still is not None:
            still.detach(self)
        super().hideEvent(event)

    # ---- the cards keep playing (2026-12-04)
    def _still(self):
        from ..caption_style.motion_backdrop import still_for
        return still_for(self.page)

    def _still_changed(self):
        self._card_frames.clear()
        self.preview_frame()

    def _card_sources(self, size, key=None):
        """The two pictures the cards play on, at ``size``: the source video's current picture and
        one a few seconds later (a transition's other side); the sample pictures without a video.
        2026-12-09: a card (``key``) or every card may play on a picture or a colour of its own."""
        from ..playback import video_effects_engine as engine
        if key:
            from ..caption_style.motion_card_prefs import mirrored, prefs
            store = prefs()
            token = store.background_token(key)
            own = store.background_picture(key) if token is not None else None
            if own is not None:
                own_key = (size.width(), size.height(), token)
                cache = self.__dict__.setdefault('_card_source_cache', {})
                if own_key not in cache:
                    from ..caption_style.motion_backdrop import fitted
                    if len(cache) > 8:
                        cache.clear()
                    cache[own_key] = tuple(engine.from_qimage(fitted(image, size.width(), size.height()).convertToFormat(
                        QImage.Format.Format_RGB888)) for image in (own, mirrored(own)))
                return own_key, cache[own_key]
        still = self._still()
        key = (size.width(), size.height(), getattr(still, 'generation', None))
        cache = self.__dict__.setdefault('_card_source_cache', {})
        if key in cache:
            return key, cache[key]
        if still is not None and still.image is not None:
            from ..caption_style.motion_backdrop import fitted
            pair = tuple(engine.from_qimage(fitted(image, size.width(), size.height()).convertToFormat(
                QImage.Format.Format_RGB888)) for image in (still.image, still.alternate or still.image))
        else:
            from ..playback.transition_looks import sample_frames
            pair = tuple(engine.from_qimage(frame) for frame in sample_frames(size.width(), size.height()))
        if len(cache) > 4:
            cache.clear()
        cache[key] = pair
        return key, pair

    def _visible_items(self):
        # The cards no longer scroll themselves: what shows is the part inside the page's scroll view.
        body = self.body.viewport()
        corner = self.cards.viewport().mapFrom(body, body.rect().topLeft())
        viewport = self.cards.viewport().rect().intersected(QRect(corner, body.size()))
        for row in range(self.cards.count()):
            item = self.cards.item(row)
            if self.cards.visualItemRect(item).intersects(viewport):
                yield item

    def _advance_cards(self):
        """Each card in view shows this moment's picture; missing loops render within a budget."""
        if not self.isVisible() or not self.cards.count():
            return
        from time import perf_counter
        from PySide6.QtGui import QIcon
        from ..design.card_grid import rounded
        from ..playback import video_effects_engine as engine
        size = self.cards.iconSize()
        if size.width() < 20:
            return
        began = perf_counter()
        self._card_tick += 1
        for item in self._visible_items():
            preset = CATALOG.get(item.data(ROLE))
            if preset is None:
                continue
            source_key, (first, second) = self._card_sources(size, _card_key(preset.id))
            frames = self._card_frames.get(preset.id)
            if frames is None or frames[0] != source_key:
                if perf_counter() - began > CARD_BUDGET_S:
                    continue
                pictures = []
                for phase in card_phases(preset.kind):
                    try:
                        frame = (engine.render_effect(preset.id, first, phase, {}, previous=second)
                                 if preset.kind == 'effect' else engine.render_transition(preset.id, first, second, phase, {}))
                        pictures.append(rounded(QPixmap.fromImage(engine.to_qimage(frame))))
                    except Exception:  # noqa: BLE001 - one effect that cannot draw keeps its still card
                        pictures = []
                        break
                frames = self._card_frames[preset.id] = (source_key, pictures)
            pictures = frames[1]
            if pictures:
                item.setIcon(QIcon(pictures[self._card_tick % len(pictures)]))

    # ---- adding
    def _clicked(self, item):
        """One click adds the effect to the clip, or makes it this cut point's transition."""
        from time import monotonic
        from PySide6.QtWidgets import QApplication
        key, now = item.data(ROLE), monotonic()
        if self._last_click[0] == key and now - self._last_click[1] < QApplication.doubleClickInterval() / 1000:
            return                                   # the second half of a double click
        self._last_click = (key, now)
        self.apply_item(item)

    def apply_item(self, item):
        preset = CATALOG[item.data(ROLE)]
        seam = preset.kind == 'transition'
        try:
            target = self.target if self.target and bool(self.target.right) == seam else selected_target(self.page, preset.kind)
            replaced = seam and bool(entries(self.page.project, target))
            apply_preset(self.page, preset, target)
            self.hint.setText(tr('已换成：{name}' if replaced else '已加上：{name}', name=preset.title))
        except ValueError as error:
            self.hint.setText(str(error))

    def apply_selected(self):
        item = self.cards.currentItem()
        if item:
            self.apply_item(item)

    def adjustment(self):
        try:
            new_adjustment(self.page)
            self.hint.setText('调整图层已就位，加在它上面的效果会处理下方画面。')
        except ValueError as error:
            self.hint.setText(str(error))

    def copy_to_track(self):
        if not (self.target and not self.target.right):
            return
        try:
            count = copy_stack(self.page, self.target)
        except ValueError as error:
            self.hint.setText(str(error))
            return
        if count:
            self.hint.setText(tr('已复制到同轨 {count} 个片段。', count=count))

    def all_seams(self):
        try:
            count = apply_to_all_seams(self.page, self.target)
        except ValueError as error:
            self.hint.setText(str(error))
            return
        if count:
            self.hint.setText(tr('已加到另外 {count} 个剪接点。', count=count))

    # ---- what is inspected
    def _default_seam(self):
        return default_seam(self.page, self._seam)

    def inspect_selection(self):
        if self.kind == 'transition':
            self.inspect(self._default_seam())
            return
        try:
            self.inspect(selected_target(self.page))
        except (ValueError, AttributeError):
            self.inspect(None)

    def inspect_seam(self, identity):
        if self.page.project:
            for row in self.page.project.studio_state.get(KEY, []):
                if row['id'] == identity and row['media'] == 'video' and row['edge'] == 'seam':
                    self.focus(Target(row['track_id'], row['left_clip_id'], row['right_clip_id']), identity)
                    QTimer.singleShot(0, self, self._show_length)
                    return

    def _show_length(self):
        """In a short window the length of the clicked transition would be below the fold."""
        if self.seam_length is not None and self.seam_length.isVisible():
            self.body.widget().layout().activate()
            self.body.ensureWidgetVisible(self.seam_length, 0, 4)

    def focus(self, target, identity=None):
        """Show this clip or cut point, on the half of the page that edits it."""
        kind = 'transition' if target is not None and target.right else 'effect'
        host = getattr(self.page, 'motion_page', None)
        if target is not None and self.kind is not None and kind != self.kind and host is not None and self.isVisible():
            host.show_segment(host.KINDS.index(kind))
        self.inspect(target, identity)

    def after_edit(self, *_):
        if not self.isVisible():
            self._refresh_on_show = True
            return
        self.inspect(self.target, self.identity)

    def shown(self):
        """How many cards are listed."""
        return self.cards.count()

    def step_seam(self, step):
        target = go_to_seam(self.page, self.target, step)
        if target is not None:
            record = seam_record(self.page.project, target)
            self.inspect(target, record['id'] if record else None)

    def inspect(self, target, identity=None):
        if self.kind == 'transition' and target is not None and not target.right:
            target, identity = self._default_seam(), None      # a clip was selected; this half stays on its cut point
        elif self.kind == 'effect' and target is not None and target.right:
            target, identity = None, None
        if target is not None and target.right:
            self._seam = target
        self.footage.follow(target)
        self.target = target
        self.applied.blockSignals(True)
        self.applied.clear()
        for entry in entries(self.page.project, target):
            if entry.get('id') in CATALOG:
                self.applied.addItem(CATALOG[entry['id']].title, entry['instance'])
        index = self.applied.findData(identity) if identity else -1
        self.applied.setCurrentIndex(index if index >= 0 else self.applied.count() - 1)
        self.applied.blockSignals(False)
        self.identity = self.applied.currentData()
        self._arrange()
        self.refresh_form()
        self._mark_current()
        host = getattr(self.page, 'motion_page', None)
        if host is not None and hasattr(host, 'refresh_counts'):
            host.refresh_counts()
        if self.isVisible():
            self.footage.request()

    def _clip_number(self, clip_id):
        track, _ = clip_for(self.page.project, Target(self.target.track, clip_id))
        ordered = sorted(track.clips, key=lambda clip: (clip.timeline_in_ms, clip.id))
        return 1 + next(index for index, clip in enumerate(ordered) if clip.id == clip_id)

    def _arrange(self):
        """Put the page in the shape its target needs: an effect stack, or a cut point."""
        target, project = self.target, self.page.project
        seam = bool(target and target.right) or (target is None and self.kind == 'transition')
        self.query.setPlaceholderText(tr('搜索过渡名称、拼音或用途' if seam else '搜索效果名称、拼音或用途'))
        self.cut_row.setVisible(seam)
        self.adjustment_button.setVisible(not seam)
        self.copy_button.setVisible(not seam)
        self.stack.setVisible(not seam)
        rows=() if seam else entries(project,target)
        from ..i18n import current_language
        signature=(target, current_language(), self.palette().cacheKey(), self.devicePixelRatioF(),
                   id(self.footage.real),tuple((r.get('id'),r.get('instance'),r.get('enabled',True),
                         deepcopy((r.get('params'),r.get('keyframes'),r.get('source_keys')))) for r in rows))
        rebuild=signature!=getattr(self,'_stack_rows_signature',None)
        if rebuild:
            self.stack.clear()
            self._stack_rows_signature=signature
        self.edit.setVisible(False)
        count = self.applied.count()
        if seam:
            seams = seam_targets(project) if project else []
            if target is None:
                self.seam_count.setText('')
                self.cut_row.hide()
                self.empty.setText(tr('先在时间线上点两个片段之间的剪接点。' if seams else '时间线上还没有相接的两个片段。'))
                self.empty.show()
                self.seam_back.setEnabled(bool(seams)); self.seam_next.setEnabled(bool(seams))
                return
            index = seams.index(target) + 1 if target in seams else 0
            self.seam_count.setText(f'{index} / {len(seams)}' if index else '')
            self.seam_back.setEnabled(len(seams) > 1); self.seam_next.setEnabled(len(seams) > 1)
            self._show_cut()
            # 2026-12-06 (user): no "nothing here yet, click below" line; the cards say it.
            self.empty.hide()
            return
        self.adjustment_button.setEnabled(target is not None)
        self.copy_button.setEnabled(bool(count))
        self.empty.setText(tr('先在时间线上选中一个片段。'))
        self.empty.setVisible(target is None)
        if not count or not rebuild:
            return
        from . import effects_stack_ui as parts
        for entry in rows:
            preset = CATALOG.get(entry.get('id'))
            if preset is None:
                continue
            row = parts.FxRow(entry['instance'], preset.title, self.picture(preset), enabled=entry.get('enabled', True))
            row.chosen.connect(self._choose_row)
            row.toggled.connect(lambda identity, on: toggle_entry(self.page, self.target, identity, on))
            row.removed.connect(lambda identity: edit_entry(self.page, self.target, identity, remove=True))
            self._row_value(row, entry, preset)
            self.stack.add(row)

    def _choose_row(self, identity):
        index = self.applied.findData(identity)
        if index >= 0 and index != self.applied.currentIndex():
            self.applied.setCurrentIndex(index)

    def _show_cut(self):
        target, project = self.target, self.page.project
        if not (target and target.right and project):
            return
        record = seam_record(project, target)
        look = CATALOG.get(((record or {}).get('look') or {}).get('id'))
        try:
            left, right = self._clip_number(target.clip), self._clip_number(target.right)
        except ValueError:
            return
        if record and look:
            middle = tr('◆ {name} {seconds} 秒', name=look.title, seconds=f"{record['duration_ms'] / 1000:.2f}")
        elif record:
            middle = tr('◆ 交叉溶解 {seconds} 秒', seconds=f"{record['duration_ms'] / 1000:.2f}")
        else:
            middle = tr('直接切')
        self.cut.show_cut((tr('片段 {number}', number=left), self.footage.cut_pictures[0]),
                          (tr('片段 {number}', number=right), self.footage.cut_pictures[1]), middle, bool(record))
        self.cut.show()

    @staticmethod
    def _main_field(preset):
        numeric = [field for field in preset.parameters if field.control in ('slider', 'integer')]
        return next((field for field in numeric if field.key == 'amount'), numeric[0] if numeric else None)

    def _slider(self, field, value):
        from .video_inspector_widgets import _WheelSafeSlider
        slider = _WheelSafeSlider(Qt.Orientation.Horizontal)
        slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        slider.setRange(0, 1000)
        span = max(1e-9, field.maximum - field.minimum)
        slider.setValue(round((float(value) - field.minimum) / span * 1000))
        slider.setAccessibleName(field.label)
        return slider, lambda position: field.clean(field.minimum + position / 1000 * span)

    @staticmethod
    def _shown(field, value):
        return str(int(value)) if field.control == 'integer' else f'{float(value):.2f}'

    def _row_value(self, row, entry, preset):
        """The row's own slider: the effect's main value, changed without opening the row."""
        field = self._main_field(preset)
        if field is None:
            row.middle.addStretch(1)
            return
        bound, clip = (self.target, entry['instance']), self._clip_of(self.target)
        try:
            values = _numbers(preset, entry, self._phase_of(bound), clip)
        except (ValueError, KeyError, StopIteration):
            values = dict(entry['params'])
        slider, read = self._slider(field, values[field.key])
        slider.setToolTip(field.label)
        number = QLabel(self._shown(field, values[field.key]))
        number.setObjectName('fxValue')
        number.setFixedWidth(34)
        number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def moved(position):
            number.setText(self._shown(field, read(position)))
            self._trying = False
            self.live_value(preset.id, values, field.key, read(position))
        slider.valueChanged.connect(moved)
        slider.sliderReleased.connect(lambda: self._commit(bound, field.key, read(slider.value()), values[field.key]))
        row.middle.addWidget(slider, 1)
        row.middle.addWidget(number)
        keyed = _keyed(entry, field.key, self._phase_of(bound), clip)
        pin = QPushButton('◆' if keyed else '◇')
        pin.setProperty('fxPin', True)
        pin.setProperty('keyed', keyed)
        pin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pin.setFixedSize(22, 26)
        pin.setAccessibleName(tr(field.label) + tr('关键帧'))
        pin.setToolTip(tr('在播放头这里给「{name}」打关键帧；右键删除', name=tr(field.label)))
        untouched = slider.value() if (entry.get('source_keys') or {}).get(field.key) else None
        pin.clicked.connect(lambda: edit_entry(
            self.page, bound[0], bound[1], field.key, self._seen_now(bound, field.key) if slider.value() == untouched else
            read(slider.value()), at=self._phase_of(bound)) if bound[0] == self.target else None)
        pin.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        pin.customContextMenuRequested.connect(lambda _: edit_entry(self.page, bound[0], bound[1], field.key, None,
                                                                    at=self._phase_of(bound)) if bound[0] == self.target else None)
        row.tail.addWidget(pin)

    def _clip_of(self, target):
        """The clip an effect is on; None for a transition."""
        return clip_for(self.page.project, target)[1] if target and not (target.right or target.edge) else None

    def _seen_now(self, bound, key):
        """A parameter as it is at the playhead: the key button holds it there when no other number was given."""
        entry = next(entry for entry in entries(self.page.project, bound[0]) if entry.get('instance') == bound[1])
        return _drawn(CATALOG[entry['id']], entry, self._phase_of(bound), self._clip_of(bound[0]))[key]

    def _commit(self, bound, key, value, initial):
        if value != initial and bound[0] == self.target:
            edit_entry(self.page, bound[0], bound[1], key, value)

    def _phase_of(self, bound):
        target, identity = bound
        if target.right:
            row = next(row for row in self.page.project.studio_state[KEY] if row['id'] == identity)
            start, end = row['start_ms'], row['end_ms']
        else:
            clip = clip_for(self.page.project, target)[1]
            start, end = clip.timeline_in_ms, clip.timeline_out_ms
        return min(1., max(0., (self.page.timeline.playhead_ms-start)/max(1, end-start)))

    def phase(self):
        return self._phase_of((self.target, self.identity))

    def refresh_form(self, *_):
        """The chosen entry's values: under its row, or in the cut point's box."""
        self.identity = self.applied.currentData()
        project, target = self.page.project, self.target
        entry = next((entry for entry in entries(project, target) if entry.get('instance') == self.identity), None)
        holder = QWidget()
        holder.setObjectName('fxForm')
        form = QVBoxLayout(holder)
        form.setContentsMargins(4, 0, 2, 2)
        form.setSpacing(7)
        self.scroll.form = holder
        seam = bool(target and target.right)
        while self.edit_column.count():
            item = self.edit_column.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                if widget is not self.seam_length:      # kept: the wheel may still be turning over it
                    widget.deleteLater()
        record = seam_record(project, target) if seam else None
        self.edit.setVisible(bool(seam and record))
        for row in self.stack.rows:
            row.set_on(row.identity == self.identity)
            row.more.setVisible(False)
        if seam and record:
            self._seam_head(record, CATALOG.get((record.get('look') or {}).get('id')))
        if not entry or entry.get('id') not in CATALOG:
            if not self._trying:
                self.rest()
            return
        preset = CATALOG[entry['id']]
        phase, clip = self.phase(), self._clip_of(target)
        values = _numbers(preset, entry, phase, clip)
        bound = (self.target, self.identity)
        for field in preset.parameters:
            key = field.key
            line = QHBoxLayout()
            line.setSpacing(8)
            label = QLabel(tr(field.label))
            label.setObjectName('softLabel')
            label.setFixedWidth(58)
            line.addWidget(label)
            if field.control in ('text', 'color'):
                editor = QLineEdit(str(values[key]))
                read = editor.text
                editor.textEdited.connect(lambda value, key=key: self.live_value(preset.id, values, key, value))
                line.addWidget(editor, 1)
            else:
                editor = QDoubleSpinBox()
                editor.setRange(field.minimum, field.maximum)
                editor.setDecimals(0 if field.control == 'integer' else 3)
                editor.setSingleStep(field.step)
                editor.setValue(values[key])
                editor.setFixedWidth(86)
                read = editor.value
                slider, position_value = self._slider(field, values[key])
                span = max(1e-9, field.maximum - field.minimum)
                slider.valueChanged.connect(lambda position, editor=editor, convert=position_value:
                                            editor.setValue(convert(position)))
                editor.valueChanged.connect(lambda value, slider=slider, field=field, span=span: (
                    slider.blockSignals(True), slider.setValue(round((value - field.minimum) / span * 1000)),
                    slider.blockSignals(False)))
                editor.valueChanged.connect(lambda value, key=key: self.live_value(preset.id, values, key, value))
                slider.sliderReleased.connect(lambda key=key, read=read, initial=values[key], bound=bound:
                                              self.change(bound, key, read()) if read() != initial else None)
                line.addWidget(slider, 1)
                line.addWidget(editor)
            editor.setObjectName('fxParam_' + key)
            editor.editingFinished.connect(lambda key=key, read=read, initial=values[key], bound=bound:
                self.change(bound, key, read()) if read() != initial else None)
            keyed = _keyed(entry, key, phase, clip)
            button = QPushButton('◆' if keyed else '◇')
            button.setProperty('fxPin', True)
            button.setProperty('keyed', keyed)
            button.setObjectName('fxKey_' + key)
            button.setAccessibleName(tr(field.label) + tr('关键帧'))
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setFixedWidth(26)
            button.setToolTip(tr('添加或替换播放头位置的关键帧；右键删除'))
            untouched = read() if (entry.get('source_keys') or {}).get(key) else None
            button.clicked.connect(lambda _, key=key, read=read, bound=bound, untouched=untouched: self.change(
                bound, key, self._seen_now(bound, key) if read() == untouched else read(), keyed=True))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(lambda _, key=key, bound=bound: self.change(bound, key, None, keyed=True))
            line.addWidget(button)
            form.addLayout(line)
        if seam:
            self.edit_column.insertWidget(2, holder)
        else:
            row = next((row for row in self.stack.rows if row.identity == self.identity), None)
            if row is not None:
                slot = row.more.layout() or QVBoxLayout(row.more)
                slot.setContentsMargins(0, 0, 0, 2)
                while slot.count():
                    old = slot.takeAt(0).widget()
                    if old is not None:
                        old.deleteLater()
                slot.addWidget(holder)
                row.more.setVisible(bool(preset.parameters))
        if not self._trying:
            self.rest()

    def _seam_head(self, record, look):
        """Length, remove and 「加到全部」 of the transition on this cut point."""
        from . import effects_stack_ui as parts
        head = QWidget()
        line = QHBoxLayout(head)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        thumb = QLabel()
        thumb.setFixedSize(60, 36)
        thumb.setPixmap(parts.rounded(self.picture(look), QSize(60, 36)) if look else QPixmap())
        line.addWidget(thumb)
        title = QLabel(look.title if look else tr('交叉溶解'))
        title.setObjectName('fxEditTitle')
        line.addWidget(title, 1)
        close = parts.icon_button('fa5s.times', '拿掉这个过渡，回到直接切')
        close.clicked.connect(lambda: self.remove_seam(record['id']))
        line.addWidget(close)
        self.edit_column.addWidget(head)
        if self.seam_length is None:
            from .transition_seam_strip import TransitionLength
            self.seam_length = TransitionLength(self)
            self.seam_length.committed.connect(self._seam_length_kept)
        self.seam_length.show_item(self.page, record)
        self.edit_column.addWidget(self.seam_length)
        self.seam_length.show()
        others = max(0, len(seam_targets(self.page.project)) - 1)
        everywhere = parts.quiet_button('同样加到全部剪接点', '其他剪接点都换成这个过渡、这个时长（可以撤销）')
        everywhere.setObjectName('fxQuiet')
        everywhere.setText(tr('同样加到另外 {count} 个剪接点', count=others))
        everywhere.setEnabled(bool(others and look))
        everywhere.clicked.connect(self.all_seams)
        self.edit_column.addWidget(everywhere)
        self.seam_all_button = everywhere

    def _seam_length_kept(self, milliseconds):
        record = seam_record(self.page.project, self.target) if self.target and self.target.right else None
        if record and record['id'] == self.seam_length.strip.item['id'] and milliseconds != record['duration_ms']:
            set_seam_duration(self.page, self.target, milliseconds)

    def remove_seam(self, identity):
        target = self.target
        if not (target and target.right):
            return
        if entries(self.page.project, target):
            edit_entry(self.page, target, identity, remove=True)
            return
        def mutate(working):
            editable(working, target)
            working.studio_state[KEY] = [row for row in working.studio_state.get(KEY, []) if row.get('id') != identity]
        push_transitions(self.page, mutate, '移除过渡')

    def live_value(self, name, values, key, value):
        self.preview_id = name
        self.preview_values = dict(values, **{key: value})
        self.preview_frame()

    @staticmethod
    def _back(page):
        host = getattr(page, 'motion_page', None)
        if host is not None:
            host.show_segment(0)
        else:
            page.context_stack.setCurrentWidget(page.context_drawer)

    def change(self, bound, key, value, *, keyed=False):
        if bound == (self.target, self.identity) and self.identity:
            edit_entry(self.page, *bound, key, value, at=self.phase() if keyed else None)

    def remove(self):
        if self.identity:
            edit_entry(self.page, self.target, self.identity, remove=True)


def open_library(page, query=None):
    if getattr(page, 'motion_page', None) is not None:
        # 2026-12-03 (user, design ③): the library is the 动效 page's
        # 「画面效果与过渡」 half instead of a page covering the whole panel.
        from .tool_panel_pages import show_effects_library
        hits = search(query) if query else []
        browser = show_effects_library(page, hits[0].kind if hits else 'effect')
        if query is not None:
            page.motion_page.search.setText(query)
        if page.motion_page.listing:
            return browser
    else:
        page._show_context_panel_now(True)
        if getattr(page, 'effects_library', None) is None:
            page.effects_library = EffectsLibrary(page)
            page.context_stack.addWidget(page.effects_library)
        browser = page.effects_library
        page.context_stack.setCurrentWidget(browser)
    if query is not None:
        browser.category.setCurrentIndex(0)
        browser.query.setText(query)
    browser.inspect_selection()
    if page.timeline.selected_transition_id:
        browser.inspect_seam(page.timeline.selected_transition_id)
    return browser
