"""「导入分层角色…」: a layered character becomes a puppet clip above the film, at the playhead.

``start(page)`` is what the menu entry does once the core pack is installed: it asks for the file and a thread reads it
(``puppet/psd.py``, or ``puppet/spine_import.py`` for Spine and DragonBones), rigs a PSD (``puppet/auto_rig.py``) and
files the document, its textures and its still. Back on the GUI thread the clip is one undo step and the rig another,
so that 撤销 first gives the plain layers back.

Others bring their own character. ``place(page, imported, name)`` takes an ``Imported`` (``puppet/layers.py``) the same
way; ``placed_command(project, imported, name, track_id, at_ms, length_ms)`` only makes the undo step, without a page or a
thread. Filing is the slow half of both (``filed``); its result can be given in place of the ``Imported``.

Nothing of the project changes before the command, and one that is cancelled, or whose page shows another project by
then, leaves nothing in it. What was filed stays on the disk like any other document of the library.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog

from ..i18n import tr
from ..projects.studio_project import VideoTransform
from ..timeline import picture_padding
from ..timeline.ai_review import Locked
from ..timeline.studio_media_commands import media_graph_command
from ..timeline.studio_media_pool import (add_media_asset, add_video_clip, create_video_track, primary_video_track_id,
                                          track_by_id)
from . import puppet_entry

_log = logging.getLogger(__name__)
_STILL = 1              # goes up when ``layers.flattened`` would draw the same document differently


@dataclass(frozen=True)
class Filed:
    """A character that is in the library and not yet in a project."""
    puppet_id: str
    document: str                       # its sha
    rigged: str | None                  # the sha of the rigged one, when it was rigged here
    still: Path
    identity: dict                      # the still as the app's own probe describes it
    pad: picture_padding.Padding
    animation: str | None               # the one it plays from the start
    notes: list[str] = field(default_factory=list)


def filed(imported, stopped=lambda: False, rig=False) -> Filed:
    """File the character: the document (with ``rig`` also as ``auto_rig`` rigs it), its textures and its still.
    Seconds for a large one: for a thread. Raises ``OSError`` when the disk takes nothing."""
    from ..projects.studio_project import studio_data_root
    from ..puppet import document as documents, layers, still, store
    from .studio_helpers import probe_media_identity
    document, notes, rigged = documents.validate(imported.document), list(imported.notes), None
    if rig:
        from ..puppet import auto_rig
        try:
            rigged = documents.validate(auto_rig.rigged(document, layers.alphas(document, imported.textures)))
        except Exception:               # the layers are good; a rig can be made by hand
            _log.exception('a layered character could not be rigged')
            notes.append(tr('没能自动绑好骨骼，角色先按图层导入'))
    for texture in document['textures']:
        if stopped():
            raise InterruptedError
        sha = store.put_texture(imported.textures[texture['id']])
        if sha != texture['sha256']:
            raise ValueError(f'texture {texture["id"]} is not the one the document names')
    shown = document if rigged is None else rigged
    drawn = [_STILL, shown['canvas'], shown['stage'], shown['textures'], shown['parts'], shown.get('keyforms'),
             [mesh for mesh in shown['meshes'] if mesh['vertices']]]
    name = hashlib.sha256(documents.canonical_bytes({'drawn': drawn})).hexdigest()
    pad = still.sheet(shown)
    path = studio_data_root()/'generated-media'/f'{name}.png'
    if not still._whole(path, pad.shown):
        _write_picture(path, layers.flattened(shown, imported.textures))
    if stopped():
        raise InterruptedError
    return Filed(document['id'], store.put_document(document), rigged and store.put_document(rigged), path,
                 probe_media_identity(path), pad, _first_animation(shown), notes)


def _write_picture(path, rgba) -> None:
    import io
    from PIL import Image
    from ..storage.atomic_files import write_bytes_atomic
    encoded = io.BytesIO()
    Image.frombuffer('RGBA', (rgba.shape[1], rgba.shape[0]), rgba.tobytes(), 'raw', 'RGBA', 0, 1).save(
        encoded, 'PNG', compress_level=1)
    write_bytes_atomic(path, encoded.getvalue())


def _first_animation(document) -> str | None:
    """The animation an imported character starts with, the first that moves something; None without any."""
    return next((item['id'] for item in document.get('animations') or () if item.get('tracks')), None)


def placed_command(project, imported, name, track_id, at_ms, length_ms=None):
    """The undo step that puts the character (an ``Imported``, filed here, or a ``Filed``) at ``at_ms`` of the timeline,
    as large as a picture of its canvas would come in, ``length_ms`` long (default: as long as a picture comes in). On
    ``track_id`` when that is an upper track with room there, else on the top one, else on a new track on top. Its
    ``clip_id``, ``track_id`` and ``made_track`` say where it went."""
    from ..playback.playback_plan import project_fps
    from ..puppet.clip_binding import KEY, bound
    from ..puppet.parameters import with_animation
    from .studio_media_pool_ui import StudioMediaPoolPanel
    from .timeline_file_drop import canvas_size
    made = imported if isinstance(imported, Filed) else filed(imported)
    start, where = max(0, int(at_ms)), {}

    def change(working):
        known = {asset.asset_id for asset in working.media_pool}
        video, audio = StudioMediaPoolPanel._metadata_dicts(made.identity)
        length = int(made.identity['duration_ms'])
        still = add_media_asset(working, made.still, fingerprint=str(made.identity['fingerprint']), duration_ms=length,
                                video_metadata=video, audio_metadata=audio, materialize_audio=False)
        if still.asset_id not in known:
            still.display_name = str(name)
        elif still.offline:             # the same character was here before and its still was gone: it is drawn again
            still.canonical_source, still.offline = str(made.still.resolve()), False
            if still.relink_state == 'offline':
                still.relink_state = 'linked'
        # The film takes its size from the character's canvas, not from the still with its margins.
        still.video_metadata.setdefault(KEY, {'id': made.puppet_id, 'format': 1,
                                              'picture': [made.pad.width, made.pad.height]})
        span = length if length_ms is None else max(1, int(length_ms))     # a picture holds for as long as its clip
        track = _track_for(working, track_id, start, start+span)
        where['made_track'] = track is None
        if track is None:
            track = create_video_track(working, synchronize=False)      # on top; pictures need no sound lane
        where['track_id'] = track.id
        clip_id = where['clip_id'] = add_video_clip(working, track.id, still.asset_id, timeline_in_ms=start,
                                                    source_out_ms=span,
                                                    audio_enabled=False).id
        clip = next(clip for clip in track_by_id(working, track.id).clips if clip.id == clip_id)
        fps = project_fps(working)
        clip.transform, clip.effects = picture_padding.padded(VideoTransform(), clip.effects, made.pad, canvas_size(working))
        clip.transform.validate()
        record = bound(None, puppet_id=made.puppet_id, doc_sha=made.document, fps=fps if 1 <= fps <= 240 else None)
        clip.effects = {**clip.effects, KEY: with_animation(record, made.animation)}

    command = media_graph_command(project, tr('导入分层角色'), change)
    command.clip_id, command.track_id, command.made_track = where['clip_id'], where['track_id'], where['made_track']
    return command


def _track_for(project, wanted, start, end):
    """The upper track the character goes on, or None for a new one: never under what is there at that time."""
    primary, above = primary_video_track_id(project), project.video_tracks
    for track in [track for track in above if track.id == wanted] + above[-1:]:
        if track.id != primary and not track.locked and track.enabled and not any(
                clip.timeline_in_ms < end and start < clip.timeline_out_ms for clip in track.clips):
            return track
    return None


# ---------------------------------------------------------------- from the page

def place(page, imported, name, *, rig=False, done=None) -> bool:
    """Put the character on the page's timeline at the playhead, select it and say what its ``notes`` have to say.
    Filing it runs in a thread; ``done(clip_id)`` is called once it is there. False when another is being made."""
    return _run(page, lambda stopped: (filed(imported, stopped, rig), name), done)


def start(page) -> None:
    """Ask for a file and bring it in; ``puppet_entry`` has seen that the core pack is installed."""
    path, _filter = QFileDialog.getOpenFileName(page, tr('导入分层角色'), '',
                                                f'{tr("分层角色")} (*.psd *.psb *.json *.skel *.skel.bytes *.skel.txt)')
    if path and page.project is not None:
        import_file(page, path)


def import_file(page, path, *, done=None, write=nullcontext) -> bool:
    """Read the file in a thread and place it, a PSD rigged. ``write``: what the placing runs in; an AI's raises ``Locked``
    when the user locked what the character would cover, and then ``done('')`` is called."""
    path = Path(path)

    def work(stopped):
        _check_engine()
        imported, rig = read(path)
        if stopped():
            raise InterruptedError
        return filed(imported, stopped, rig), imported.name
    return _run(page, work, done, write)


def read(path):
    """(the ``Imported`` in the file, whether it wants a rig). ``layers.CannotImport`` says what is wrong with it."""
    if Path(path).suffix.lower() in ('.psd', '.psb'):
        from ..puppet import psd
        return psd.load(path), True
    from ..puppet import spine_import
    from ..puppet.layers import CannotImport
    if spine_import.kind_of(path) is None:
        raise CannotImport(tr('认不出这种文件。可以导入分图层的 PSD、Spine 工程和 DragonBones 工程'))
    return spine_import.load_any(path), False


def _check_engine() -> None:
    """``CannotImport`` with the engine's own reason when it does not start: the clip would never move."""
    from ..puppet import engine_process
    from ..puppet.layers import CannotImport
    try:
        engine_process.start().close()
    except engine_process.EngineUnavailable as exc:
        raise CannotImport(str(exc)) from exc           # already a translated sentence


def _run(page, work, done=None, write=nullcontext) -> bool:
    if getattr(page, puppet_entry.RUNNING, False):
        page._show_studio_hint(tr('上一个木偶还没做好'))
        return False
    _Importing(page, work, done, write)
    return True


def _work(work, stopped, outcome):
    """The thread. ``outcome`` gets 'made', or 'notice': the heading and the text the user has to read."""
    nothing_made = tr('没有导入角色')
    try:
        from ..puppet.layers import CannotImport
        try:
            outcome['made'] = work(stopped.is_set)
        except CannotImport as exc:
            outcome['notice'] = nothing_made, str(exc)          # already a translated sentence
    except InterruptedError:
        pass
    except MemoryError:
        outcome['notice'] = nothing_made, tr('内存不够，请先在画图软件里把它缩小一些')
    except OSError as exc:
        _log.warning('a character cannot be read or filed: %s', exc)
        outcome['notice'] = nothing_made, tr('读写文件失败，请检查磁盘空间和文件权限')
    except Exception:
        _log.exception('importing a character failed')
        outcome['notice'] = nothing_made, tr('出了意外的问题，详细情况已写进程序日志')


class _Importing(QObject):
    """One import: the thread, the progress window that shows itself when it takes long, and the result."""

    def __init__(self, page, work, done, write=nullcontext):
        super().__init__(page)
        from ..app.busy_dialog import BusyDialog
        self.page, self.project, self.done, self.write = page, page.project, done, write
        setattr(page, puppet_entry.RUNNING, True)
        # The thread holds neither the page nor this object: either may be gone before it ends.
        self.stopped, self.outcome = threading.Event(), {}
        stopped = self.stopped
        page.destroyed.connect(lambda *_: stopped.set())
        self.progress = BusyDialog(tr('正在导入角色'), tr('取消'), 0, 0, page)
        self.progress.setWindowModality(Qt.WindowModality.NonModal)
        self.progress.setMinimumDuration(500)
        self.progress.canceled.connect(self._end)
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._look)
        self.worker = threading.Thread(target=_work, name='puppet-import', daemon=True, args=(work, stopped, self.outcome))
        self.worker.start()
        self.timer.start()

    def _look(self):
        if self.page.project is not self.project or getattr(self.page, '_close_requested', False):
            self._end()
        elif not self.worker.is_alive() and QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self._end()             # not while something is dragged: that reaches the project when it is let go
            self._finish()

    def _end(self):
        self.stopped.set()
        self.timer.stop()
        self.progress.close()                       # gone before any notice
        self.progress.deleteLater()
        self.deleteLater()
        setattr(self.page, puppet_entry.RUNNING, False)

    def _finish(self):
        page, notice = self.page, self.outcome.get('notice')
        if notice is not None:
            puppet_entry.notice(page, *notice)
            return
        made, name = self.outcome['made']
        try:
            with self.write():
                command = _put(page, made, name)
        except Locked:                              # it was shown for a moment
            from .puppet_commands import LOCKED
            page.timeline.refresh_media_graph()
            page._refresh_edit_playback_state()
            page._show_studio_hint(tr(LOCKED))
            if self.done is not None:
                self.done('')
            return
        except Exception:
            _log.exception('a character could not be put in the project')
            puppet_entry.notice(page, tr('没有导入角色'), tr('出了意外的问题，详细情况已写进程序日志'))
            return
        page._show_studio_hint(tr('已导入角色'))
        if self.done is not None:
            self.done(command.clip_id)
        if made.notes:
            puppet_entry.notice(page, tr('已导入角色'), '\n'.join(made.notes))


def _put(page, made, name, *, at_ms=None):
    """The clip, and its rig as a step of its own, pushed and shown."""
    from .puppet_commands import set_puppet_command
    project = page.project
    command = placed_command(project, made, name, project.studio_state.get('selected_video_track_id') or '',
                             int(page.timeline.playhead_ms) if at_ms is None else at_ms)
    page.undo_stack.push(command)
    if made.rigged is not None:
        clip = next(clip for clip in track_by_id(project, command.track_id).clips if clip.id == command.clip_id)
        page.undo_stack.push(set_puppet_command(project, command.track_id, clip.id,
                                                {**clip.effects['puppet'], 'doc': made.rigged}, tr('自动绑定骨骼')))
    if command.made_track:
        page._ensure_timeline_lane_space()
    page._sync_video_empty_state()
    page.timeline.refresh_media_graph()
    page._refresh_edit_playback_state()
    page._video_clip_selected(command.track_id, command.clip_id)
    return command
