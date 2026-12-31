"""Source drags over the timeline: where it will land, then one undoable insert.

2026-11-18 (user: adding GIFs, pictures and clips should be as easy as in
Premiere / 剪映): a drop is never refused because the spot is taken or the
pointer is not on a matching track. The start snaps to the playhead and to clip
edges.

2026-12-10 (user: moving up or down should make a track above, put one in between or
add one below, with a preview): drags from 本工程素材 and the source monitor
(``SOURCE_MIME``) and from 本机素材库 -- its grid, the source monitor showing a
library file, a screen pin (``VAULT_MIME`` / ``PIN_MIME``) -- land by the same rule
and show the same pictures as a moved clip or a file from Explorer
(``timeline_lane_target.drop_target``): the lane under the pointer when that time is
free there, a new track on the side of the lane the pointer is on when it is taken,
a new track above the top lane, between two lanes or under the bottom one, or the red
bar and why. Sound alone goes to a free A lane of its own, or a new one. Above the
lanes (subtitle rows, ruler) a drop still lands on the lowest free track.

Library drags were taken by ``asset_vault_ui.VaultDrop`` (a line and a tinted lane,
then the first free track); this filter is moved in front of it once the page is
built, so they come here.
"""
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer

from ..i18n import tr
from ..timeline.source_selection import (SOURCE_MIME, SourceInsertCommand, _lane_free, plan_source_insert,
                                         resolve_insert_targets)
from ..timeline.studio_media_pool import audio_lane_is_free
from . import timeline_file_drop as file_drop
from . import timeline_lane_target as lanes
from .studio_helpers import short_timeline_timecode
from .studio_source_monitor import selection_from_mime

SNAP_PX = 8.0


def __getattr__(name):
    """``VAULT_MIME`` (``asset_vault_ui``'s) is still read from here by
    scripts/verify_source_monitor_layout_headed.py; imported when asked, as in ``library_drag``."""
    if name == 'VAULT_MIME':
        from .asset_vault_ui import VAULT_MIME
        return VAULT_MIME
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def snapped_start(timeline, project, start, duration, *, enabled=True):
    """Start moved so either edge meets the playhead, 0 or a clip edge within 8 px."""
    if not enabled or not getattr(timeline, 'snap_enabled', True):
        return start
    width = max(1, timeline._content_right() - timeline.TRACK_HEADER_WIDTH)
    threshold = SNAP_PX * timeline.visible_duration_ms / width
    targets = {0, int(timeline.playhead_ms)}
    for track in (*project.video_tracks, *project.audio_tracks):
        for clip in track.clips:
            targets.update((int(clip.timeline_in_ms), int(clip.timeline_out_ms)))
    best = None
    for target in targets:
        for candidate in (target, target - duration):
            if candidate >= 0 and abs(candidate - start) <= threshold and (
                    best is None or abs(candidate - start) < abs(best - start)):
                best = candidate
    return start if best is None else best


def insert_placement(page, selection, position_ms):
    """The validated landing for a selection; raises ValueError with the reason."""
    project = page.project
    video, audio = resolve_insert_targets(project, selection, position_ms)
    return plan_source_insert(project, selection, position_ms, video, audio)


def placement_label(placement):
    """「新建视频轨 · 00:02.000 → 00:06.000」 for the ghost and the status line."""
    mode = placement['mode']
    video, audio = placement['video_track_id'], placement['audio_track_id']
    if mode == 'audio':
        where = tr('新建音频轨') if audio == 'new' else audio
    else:
        where = tr('新建视频轨') if video == 'new' else video
    start, end = short_timeline_timecode(placement['start_ms']), short_timeline_timecode(placement['end_ms'])
    return f'{where} · {start} → {end}'


def push_insert(page, selection, placement):
    """Insert as one undo step, keep the new lane in view; returns the command.

    ``placement['new_index']`` (a drop between or under lanes): where in ``video_tracks`` a new
    video track goes; without it a new track goes on top."""
    from .studio_media_drop import put_new_track_at
    command = SourceInsertCommand(page.project, selection, placement['start_ms'],
                                  placement['video_track_id'], placement['audio_track_id'])
    if selection.mode != 'audio' and placement['video_track_id'] == 'new':
        put_new_track_at(command, page.project, placement.get('new_index'))
    page.undo_stack.push(command)
    created = 'new' in (placement['video_track_id'] if selection.mode != 'audio' else '',
                        placement['audio_track_id'] if selection.mode == 'audio' else '')
    if created and hasattr(page, '_ensure_timeline_lane_space'):
        page._ensure_timeline_lane_space()
    return command


def fits(project, track, start, end, with_sound):
    """The picture fits on ``track`` from ``start`` to ``end`` (and its sound on the track's A lane)."""
    if not _lane_free(track, start, end):
        return False
    if not with_sound:
        return True
    group = next((g for g in project.av_track_groups if g.video_track_id == track.id), None)
    if group is None:
        return True
    lane = next((a for a in project.audio_tracks if a.id == group.audio_track_id), None)
    return bool(group.linked and lane is not None and _lane_free(lane, start, end))


def sound_lane(project, start, end, pointer_audio=''):
    """A free A lane of its own for sound alone (the one under the pointer first), or 'new'
    (as ``resolve_insert_targets`` for sound)."""
    paired = {g.audio_track_id for g in project.av_track_groups if g.video_track_id}
    lanes_by_id = {a.id: a for a in project.audio_tracks}
    for lane in [lanes_by_id.get(pointer_audio)] + [a for a in project.audio_tracks if a.id not in paired]:
        if lane is not None and audio_lane_is_free(project, lane.id, start, end):
            return lane.id
    return 'new'


def drop_start(timeline, project, point, length, modifiers):
    """The time at the pointer, snapped (Alt: not); on a track name, the playhead."""
    if point.x() < timeline.TRACK_HEADER_WIDTH:
        return int(timeline.playhead_ms)
    return snapped_start(timeline, project, max(0, int(timeline._x_to_time(point.x()))), length,
                         enabled=not bool(modifiers & Qt.KeyboardModifier.AltModifier))


def lane_preview(timeline, project, point, start, end, name, mode, pointer_audio=''):
    """(target, preview): where a source of ``mode`` from ``start`` to ``end`` goes at ``point``.

    target: ('audio', lane id or 'new') or ('video', track id or 'new', new index), or None when it
    cannot go there; preview: what the timeline paints (``set_file_drop_preview``)."""
    when = f'{short_timeline_timecode(start)} → {short_timeline_timecode(end)}'
    if mode == 'audio':
        lane = sound_lane(project, start, end, pointer_audio)
        if lane == 'new':
            return ('audio', 'new'), dict(lane=lanes.LaneTarget('note'), label=f"{tr('松手新建音轨')} · {when}")
        shown = lanes.LaneTarget('track', track_id=lane)
        return ('audio', lane), dict(lane=shown, ghosts=[(start, end, name)],
                                     label=f"{lanes.label_for(project, shown)} · {when}")
    lane = lanes.drop_target(timeline, point, lambda track: fits(project, track, start, end, mode == 'av'))
    if lane.kind not in ('track', 'new'):
        return None, lanes.refused(timeline, point, lane)
    target = ('video', lane.track_id, None) if lane.kind == 'track' else ('video', 'new', lane.index)
    return target, dict(lane=lane, ghosts=[(start, end, name)], label=f'{lanes.label_for(project, lane)} · {when}')


class _Placement:
    """What the last source drag over the timeline showed, read by tests and audits:
    ``placement`` (``plan_source_insert``'s, with ``new_index``) and ``message`` (why not)."""

    def __init__(self):
        self.placement = None
        self.message = ''


def library_drag(mime):
    """(path, marks or None, as a picture-in-picture) of a 本机素材库 drag, or None."""
    from .asset_vault_ui import PIN_MIME, VAULT_MIME, range_of
    for fmt in (VAULT_MIME, PIN_MIME):
        if mime.hasFormat(fmt):
            return bytes(mime.data(fmt)).decode('utf8', errors='replace'), range_of(mime), fmt == PIN_MIME
    return None


def library_shape(path, identity, marks, pip):
    """(length ms, mode) of a library file: probed, or guessed from its name while probing."""
    from ..timeline.still_length import default_still_ms, placed_file_ms
    if identity is not None:
        from .asset_vault_ui import vault_metadata
        duration, video, audio = vault_metadata(path, identity)
        duration = placed_file_ms(path, duration, video.get('fps'))
        visual, sound = bool(video.get('has_video')), bool(audio.get('has_audio'))
    else:
        from .asset_vault_ui import is_library_still
        sounds = Path(path).suffix.lower() in file_drop.SOUND_SUFFIXES
        duration, visual, sound = (default_still_ms() if is_library_still(path) else 5000), not sounds, sounds
    marks = marks or {}
    start = int(marks.get('in_ms') or 0)
    end = int(marks.get('out_ms') or duration or start + 1)
    mode = 'video' if pip else str(marks.get('mode') or 'auto')
    if mode == 'auto':
        mode = 'av' if visual and sound else 'video' if visual else 'audio'
    elif mode == 'av' and not sound:
        mode = 'video'
    return max(1, end - start), mode


class SourceTimelineDrop(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page, self.timeline = page, page.timeline
        self.overlay = _Placement()
        self.pending = None                 # (selection, placement) a pool drag would insert if let go now
        self.timer = QTimer(self)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self._probed)
        self.held = None                    # (point, drag, modifiers) of a library drag in progress
        self.timeline.setAcceptDrops(True)
        self.timeline.installEventFilter(self)
        # Files from Explorer, onto the timeline or the picture (2026-12-10).
        file_drop.install(page)
        # In front of asset_vault_ui.VaultDrop, which the page installs after this.
        QTimer.singleShot(0, self.to_front)

    def to_front(self):
        """Re-installed, this filter sees a drag before the ones installed after it."""
        if self.timeline is not None:
            self.timeline.installEventFilter(self)

    def _update(self, event):
        project, timeline = self.page.project, self.timeline
        point = event.position().toPoint()
        selection = selection_from_mime(project, event.mimeData())
        start = drop_start(timeline, project, point, selection.duration_ms, event.modifiers())
        end = start + selection.duration_ms
        asset = next((a for a in project.media_pool if a.asset_id == selection.asset_id), None)
        name = asset.display_name if asset is not None else ''
        self.overlay.placement = dict(start_ms=start, end_ms=end, mode=selection.mode,
                                      video_track_id='', audio_track_id='')
        self.overlay.message = ''
        self.pending = None
        target, preview = lane_preview(timeline, project, point, start, end, name, selection.mode,
                                       timeline._audio_track_at(point))
        if target is not None:
            try:
                if target[0] == 'audio':
                    placement = plan_source_insert(project, selection, start, 'new', target[1])
                else:
                    placement = plan_source_insert(project, selection, start, target[1], 'new')
                    placement['new_index'] = target[2]
                self.overlay.placement = placement
                self.pending = (selection, placement)
            except (ValueError, KeyError) as exc:
                preview = dict(lane=preview.get('lane'), message=str(exc),
                               fallback_track=lanes.nearest_track(timeline, point))
        self.overlay.message = preview.get('message', '')
        timeline.set_file_drop_preview(preview)
        event.setDropAction(Qt.DropAction.IgnoreAction if self.overlay.message else Qt.DropAction.CopyAction)
        # Accept enter/move to keep receiving feedback wherever the pointer is.
        event.accept()

    def _say(self, text):
        monitor = getattr(self.page, 'source_monitor', None)
        if monitor is not None and hasattr(monitor, 'set_status'):
            monitor.set_status(text)
        if hasattr(self.page, 'save_state'):
            self.page.save_state.setText(text)

    # ------------------------------------------------------------ 本机素材库

    def _library(self, point, drag, modifiers):
        """The plan of a library drag at ``point``, shown on the timeline."""
        project, timeline = self.page.project, self.timeline
        path, marks, pip = drag
        future = file_drop.identity_probe(path)
        length, mode = library_shape(path, file_drop.probed_result(future), marks, pip)
        start = drop_start(timeline, project, point, length, modifiers)
        target, preview = lane_preview(timeline, project, point, start, start + length, Path(path).name, mode,
                                       timeline._audio_track_at(point))
        if marks and 'personal_sound' in marks:
            lane = timeline._audio_track_at(point)
            if not lane or target != ('audio', lane):
                target = None
                preview = dict(message=tr('请拖到空闲、未锁定的指定音轨，不会改放其他轨道'))
        self.held = (point, drag, modifiers)
        self.overlay.placement, self.overlay.message = None, preview.get('message', '')
        plan = dict(path=path, marks=marks, pip=pip, start=start, target=target, future=future,
                    message=preview.get('message', ''))
        timeline.set_file_drop_preview(preview)
        if future.done():
            self.timer.stop()
        else:
            self.timer.start()
        return plan

    def _probed(self):
        if self.held is None or self.page.project is None:
            self.timer.stop()
            return
        self._library(*self.held)

    def _commit_library(self, plan):
        from .studio_media_drop import LibraryDropCommand
        page, project, future = self.page, self.page.project, plan['future']

        def finish():
            if page.project is not project:
                return
            if not future.done():
                self._say(tr('读不出这个媒体文件：{name}', name=Path(plan['path']).name))
                return
            try:
                identity = future.result()
            except Exception as exc:  # noqa: BLE001 -- the probe's own words
                self._say(str(exc))
                return
            kind = plan['target'][0]
            try:
                if 'personal_sound' in (plan['marks'] or {}):
                    from .sound_shelf_ui import validate_pick, note_use
                    panel = validate_pick(page, plan['path'], plan['marks'])
                command = LibraryDropCommand(
                    project, plan['path'], identity, plan['start'], pip=plan['pip'], selection=plan['marks'],
                    video_target=plan['target'][1] if kind == 'video' else 'new',
                    new_index=plan['target'][2] if kind == 'video' else None,
                    audio_target=plan['target'][1] if kind == 'audio' else 'new')
            except (ValueError, KeyError, OSError) as exc:
                self._say(str(exc))
                return
            page.undo_stack.push(command)
            if 'personal_sound' in (plan['marks'] or {}):
                panel.say(tr('已加入指定音轨；Ctrl+Z 撤销'))
                note_use(panel, plan['marks']['personal_sound'])
            if command.made_track and hasattr(page, '_ensure_timeline_lane_space'):
                page._ensure_timeline_lane_space()
            self._say(tr('已加入 {value0}；Ctrl+Z 撤销', value0=placement_label(command.insert.placement)))

        file_drop.when_probed(page, [future], finish, say=lambda _page, text: self._say(text))

    def _clear(self):
        self.pending = self.held = None
        self.overlay.placement, self.overlay.message = None, ''
        self.timer.stop()
        self.timeline.set_file_drop_preview(None)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.DragLeave:
            if self.held is not None or self.pending is not None or self.overlay.placement is not None:
                self._clear()
            return False
        if kind not in {QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop}:
            return False
        mime = event.mimeData()
        drag = library_drag(mime) if not mime.hasFormat(SOURCE_MIME) else None
        if drag is not None:
            if 'personal_sound' in (drag[1] or {}):
                from .sound_shelf_ui import validate_pick
                try:
                    if not self.page.project or not self.page.project.video_tracks or drag[2]:
                        raise ValueError(tr('请先打开有时间线的工程'))
                    if kind != QEvent.Type.DragMove or not self.held or self.held[1] != drag:
                        validate_pick(self.page, drag[0], drag[1])
                except (KeyError, ValueError, OSError) as exc:
                    self._say(str(exc))
                    self._clear()
                    event.ignore()
                    return True
            if self.page.project is None or not self.page.project.video_tracks or not Path(drag[0]).is_file():
                return False                # left to VaultDrop, which says why
            plan = self._library(event.position().toPoint(), drag, event.modifiers())
            refused = plan['target'] is None
            if refused:
                self._say(plan['message'])
            if kind == QEvent.Type.Drop:
                self._clear()
                if refused:
                    event.setDropAction(Qt.DropAction.IgnoreAction)
                    event.ignore()
                    return True
                self._commit_library(plan)
            event.setDropAction(Qt.DropAction.IgnoreAction if refused else Qt.DropAction.CopyAction)
            event.accept()
            return True
        if not mime.hasFormat(SOURCE_MIME):
            return False
        if self.page.project is None:
            event.ignore(); return True
        try:
            self._update(event)
            if kind == QEvent.Type.Drop:
                if self.pending is not None:
                    selection, placement = self.pending
                    command = push_insert(self.page, selection, placement)
                    label = placement_label(dict(command.placement, start_ms=placement['start_ms'],
                                                 end_ms=placement['end_ms']))
                    self._say(tr('已加入 {value0}；Ctrl+Z 撤销', value0=label))
                else:
                    self._say(self.overlay.message)
                    event.setDropAction(Qt.DropAction.IgnoreAction)
                    event.ignore()
                self.timeline.set_file_drop_preview(None)
        except (KeyError, ValueError, TypeError) as exc:
            self.overlay.message = str(exc)
            self._say(str(exc)); event.ignore(); self.timeline.set_file_drop_preview(None)
        return True
