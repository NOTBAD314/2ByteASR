"""「做成木偶」: a still picture on an overlay track becomes a puppet clip, in one undo step, and looks as before.

``start(page, clip_id)`` is what the menu entry does once the core pack is installed. A thread checks that
the engine starts, reads the picture as the app shows it, and files the puppet's document and its still
(the picture with the document's margins, ``puppet/still.py``). Back on the GUI thread ``make_command``
puts the still under the clip and rewrites what the clip, and whatever hangs on it, know about the picture.
The picture's own pool entry stays.

Nothing of the project changes before that command, which waits until the user lets go of what is being dragged.
A making that is cancelled, or whose page was closed or shows another project by then, ends without a trace in it.
What it filed stays on the disk: another making of the same picture takes its texture and its still again.
``store.prune`` is there for the library's files; nothing deletes a still from ``generated-media`` yet.
"""
from __future__ import annotations

import copy
import io
import logging
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

from ..i18n import tr
from ..timeline import parenting, picture_padding
from ..timeline.studio_media_commands import media_graph_command
from ..timeline.studio_media_pool import add_media_asset
from ..timeline.studio_transitions import transition_records
from . import puppet_entry

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Made:
    """A puppet that is filed and not yet in a project."""
    puppet_id: str
    document: str                       # its sha
    still: Path | None
    identity: dict                      # the still as the app's own probe describes it
    pad: picture_padding.Padding


def prepare(source, name, stopped=lambda: False) -> Made:
    """File the document and the still of the picture ``source``. Seconds for a large one: for a thread."""
    from PIL import Image
    from ..media.animated_gif import GifFrames
    from ..projects.studio_project import studio_data_root
    from ..puppet import document, still, store
    from .studio_helpers import probe_media_identity
    if isinstance(source, tuple):
        from .puppet_video import read_frame
        pixels = read_frame(source, stopped)
        height, width = pixels.shape[:2]
        encoded = io.BytesIO()
        Image.fromarray(pixels).save(encoded, 'PNG', compress_level=1)
        made = document.new_document(puppet_id=uuid.uuid4().hex, name=name, width=width, height=height,
                                     texture_sha=store.put_texture(encoded.getvalue()))
        return Made(made['id'], store.put_document(made), None, {}, still.sheet(made))
    try:
        frames = GifFrames(source, cancelled=stopped)
        try:
            (width, height, pixels), *_rest = frames.frame_at(0)
        finally:
            frames.close()
    except InterruptedError:
        raise
    except Exception as exc:            # a file that is gone, locked, damaged or no picture
        raise PictureUnreadable(str(exc)) from exc
    encoded = io.BytesIO()
    Image.frombuffer('RGBA', (width, height), pixels, 'raw', 'BGRA', 0, 1).save(encoded, 'PNG', compress_level=1)
    made = document.new_document(puppet_id=uuid.uuid4().hex, name=name, width=width, height=height,
                                 texture_sha=store.put_texture(encoded.getvalue()))
    if stopped():
        raise InterruptedError
    path = still.write_still(made, studio_data_root()/'generated-media')
    return Made(made['id'], store.put_document(made), path, probe_media_identity(path), still.sheet(made))


class PictureUnreadable(ValueError):
    pass


def make_command(project, clip_id, made: Made):
    """The undo step that puts ``made`` in place of the clip's picture. Raises ``picture_padding.CannotPad``."""
    from ..caption_style import caption_parents
    from ..playback.playback_plan import project_fps
    from ..projects.studio_project import film_size
    from ..puppet.clip_binding import KEY, bound
    from .studio_media_pool_ui import StudioMediaPoolPanel
    from .timeline_file_drop import canvas_size

    from ..timeline.studio_media_pool import primary_video_track_id
    track, clip, _ = puppet_entry.located(project, clip_id)
    if track.id == primary_video_track_id(project) and 'nestedEditor' not in project.studio_state:
        from ..timeline.studio_clip_edit import reassign_clips_command, _working_copy
        from ..timeline.studio_edit_sequence import replace_runtime_sequence
        from ..timeline.studio_media_commands import CompositeMediaCommand
        move = reassign_clips_command(project, track.id, None, [clip_id], start=clip.timeline_in_ms, new_track_index=1)
        draft = _working_copy(project)
        draft.video_tracks, draft.audio_tracks, draft.av_track_groups, sequence = move.after
        replace_runtime_sequence(draft, sequence)
        # Preflight both edits before publishing either. The graph command undoes back to the promoted track.
        bind = make_command(draft, clip_id, made)
        bind.project = project
        return CompositeMediaCommand(tr('做成木偶'), [move, bind])

    def change(working):
        family = parenting.Family.of(working)
        clip, children = family.clips[clip_id], family.children_of(clip_id)
        before, canvas = (clip.transform, clip.effects), canvas_size(working)
        transform, effects = picture_padding.padded(*before, made.pad, canvas)

        for child in map(family.clips.get, children):
            child.effects = picture_padding.padded_child(child.effects, clip_id, made.pad, canvas, *before, leads_to=clip_id)
        captions = (working.studio_state.get(caption_parents.TIMELINE) or {}).get('instances') or {}
        for cue_id, receipt in captions.items():
            link = family.find(receipt.get(parenting.KEY))
            if link is not None and any(one['clip_id'] == clip_id for one in parenting.each_of(link)):
                captions[cue_id] = picture_padding.padded_child(
                    receipt, clip_id, made.pad, (caption_parents.canvas_aspect(working), 1.), *before, leads_to=clip_id)

        if made.still is None:
            # Cutout masks are drawn on unpadded decoded pixels before the video is deformed.
            # Keep their original SAM keys, just as for masks drawn after attaching a puppet.
            cutouts = {mask['id']: mask for mask in before[1].get('object_masks') or () if mask.get('use') == 'cutout'}
            if cutouts:
                effects['object_masks'] = [cutouts.get(mask['id'], mask) for mask in effects['object_masks']]
            transform.validate()
            fps = project_fps(working)
            clip.transform = transform
            record = bound(effects, puppet_id=made.puppet_id, doc_sha=made.document,
                           fps=fps if 1 <= fps <= 240 else None)
            clip.effects = {**effects, KEY: dict(record, video=True)}
            return

        known, picture = {asset.asset_id for asset in working.media_pool}, family.media[clip.asset_id]
        video, audio = StudioMediaPoolPanel._metadata_dicts(made.identity)
        still = add_media_asset(working, made.still, fingerprint=str(made.identity['fingerprint']),
                                duration_ms=int(made.identity['duration_ms']), video_metadata=video,
                                audio_metadata=audio, materialize_audio=False)
        if still.asset_id not in known:
            still.display_name = picture.display_name
            # Next to its picture: a project without a film goes by the first picture in use.
            pool = working.media_pool
            pool.insert(next(at for at, asset in enumerate(pool) if asset is picture)+1, pool.pop())
        else:       # another clip was made from the same picture: if the file was gone, it has been drawn again
            if still.offline:
                still.canonical_source = str(made.still.resolve())
            still.fingerprint, still.offline = str(made.identity['fingerprint']), False
            if still.relink_state == 'offline':
                still.relink_state = 'linked'
        still.video_metadata.setdefault(KEY, {'id': made.puppet_id, 'format': 1, 'picture': [*film_size(picture.video_metadata)]})

        fps = project_fps(working)
        transform.validate()
        clip.asset_id, clip.transform = still.asset_id, transform
        clip.effects = {**effects, KEY: bound(effects, puppet_id=made.puppet_id, doc_sha=made.document,
                                              fps=fps if 1 <= fps <= 240 else None)}

    return media_graph_command(project, tr('做成木偶'), change)


# ---------------------------------------------------------------- from the page

def start(page, clip_id) -> None:
    """Make the clip a puppet; ``puppet_entry`` has seen that it can be one."""
    found = puppet_entry.located(page.project, clip_id)
    if found is not None:
        _Making(page, *found)


def _seen(asset, clip):
    """What a making goes by: it is dropped when any of this is another by the time it is ready."""
    return copy.deepcopy((asset.canonical_source, clip.asset_id, clip.timeline_in_ms, clip.timeline_out_ms,
                          clip.source_in_ms, clip.source_out_ms, clip.playback_rate, clip.transform, clip.effects))


def _work(source, name, stopped, outcome):
    """The thread. ``outcome`` gets 'made', or 'notice': the heading and the text the user has to read."""
    nothing_made = tr('没有做成木偶')
    try:
        from ..puppet import engine_process
        cannot_start = tr('木偶动画核心包不能启动')
        try:
            engine = engine_process.start()
            try:
                if isinstance(source, tuple) and not engine.info.get('videoUV'):
                    outcome['notice'] = nothing_made, tr('请先更新木偶核心包以支持动态视频')
                    return
            finally:
                engine.close()
        except engine_process.EngineUnavailable as exc:
            outcome['notice'] = cannot_start, str(exc)          # already a translated sentence
            return
        except Exception:
            _log.exception('puppet engine check failed')
            outcome['notice'] = cannot_start, tr('检查引擎时出了意外的问题，详细情况已写进程序日志')
            return
        outcome['made'] = prepare(source, name, stopped.is_set)
    except InterruptedError:
        pass
    except PictureUnreadable as exc:
        _log.warning('the picture for a puppet cannot be read: %s', exc)
        outcome['notice'] = nothing_made, tr('这张图片读不出来，文件可能移动过或已损坏')
    except OSError as exc:
        _log.warning('a puppet cannot be filed: %s', exc)
        outcome['notice'] = nothing_made, tr('读写文件失败，请检查磁盘空间和文件权限')
    except Exception:
        _log.exception('making a puppet failed')
        outcome['notice'] = nothing_made, tr('出了意外的问题，详细情况已写进程序日志')


class _Making(QObject):
    """One making: the thread, the progress window that shows itself when it takes long, and the result."""

    def __init__(self, page, track, clip, asset):
        super().__init__(page)
        from ..app.busy_dialog import BusyDialog
        self.page, self.project, self.clip_id, self.before = page, page.project, clip.id, _seen(asset, clip)
        setattr(page, puppet_entry.RUNNING, clip.id)
        # The thread holds neither the page nor this object: either may be gone before it ends.
        self.stopped, self.outcome = threading.Event(), {}
        stopped = self.stopped
        page.destroyed.connect(lambda *_: stopped.set())
        self.progress = BusyDialog(tr('正在做成木偶'), tr('取消'), 0, 0, page)
        self.progress.setWindowModality(Qt.WindowModality.NonModal)
        self.progress.setMinimumDuration(500)
        self.progress.canceled.connect(self._end)
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._look)
        from .puppet_video import source_at
        self.worker = threading.Thread(target=_work, name='puppet-making', daemon=True,
                                       args=(source_at(page, clip, asset), puppet_entry.picture_name(asset), self.stopped, self.outcome))
        self.worker.start()
        self.timer.start()

    def _look(self):
        if self.page.project is not self.project or getattr(self.page, '_close_requested', False):
            self._end()
        elif not self.worker.is_alive() and not self._held():
            self._end()
            self._finish()

    def _held(self):
        """Whether the user is in the middle of a change: what is dragged or typed reaches the clip when it is let go."""
        page = self.page
        return (QApplication.mouseButtons() != Qt.MouseButton.NoButton
                or self.clip_id in page._video_transform_preview_overrides or self.clip_id in page._video_effects_preview_overrides)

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
        track, clip, asset = puppet_entry.located(self.project, self.clip_id) or (None, None, None)
        if clip is None or puppet_entry.refusal(self.project, track, asset) or _seen(asset, clip) != self.before:
            puppet_entry.notice(page, tr('没有做成木偶'), tr('片段在这期间改动过，请再做一次'))
            return
        try:
            changed = _titles(picture_padding.changed_look(clip.effects),
                              picture_padding.changed_seams(clip.id, transition_records(self.project, 'video')))
            command = make_command(self.project, self.clip_id, self.outcome['made'])
        except picture_padding.CannotPad:
            puppet_entry.notice(page, tr('没有做成木偶'), tr('图片已经放大到接近上限，请先把它缩小一些'))
            return
        except Exception:
            _log.exception('a puppet could not be put in the project')
            puppet_entry.notice(page, tr('没有做成木偶'), tr('出了意外的问题，详细情况已写进程序日志'))
            return
        page.undo_stack.push(command)
        if hasattr(page, 'puppet_card'):
            from .puppet_toolbar import activate
            page.timeline.refresh_media_graph()
            activate(page, self.clip_id)
        page._show_studio_hint(tr('已做成木偶'))
        if changed:
            puppet_entry.notice(page, tr('已做成木偶'), _changed_text(changed))


def _titles(effects, seams):
    """The names the user knows these effects and transitions by, each once."""
    from ..playback.looks_engine import TOOLS
    from ..playback.video_effects_catalog import CATALOG
    from .studio_transition_ui import LOOK_TEXT
    titles = [CATALOG[name].title if name in CATALOG else TOOLS[name].name if name in TOOLS else '滤镜插件' for name in effects]
    titles += [LOOK_TEXT[name][0] if name in LOOK_TEXT else CATALOG[name].title if name in CATALOG else '转场' for name in seams]
    return list(dict.fromkeys(titles))


def _changed_text(titles):
    """What looks different on the larger picture, at most three by name."""
    names = tr('、').join(tr(title) for title in titles[:3])
    if len(titles) > 3:
        return tr('「{names}」等的样子会有变化，不满意可以撤销。', names=names)
    return tr('「{names}」的样子会有变化，不满意可以撤销。', names=names)
