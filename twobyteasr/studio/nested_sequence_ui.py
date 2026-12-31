"""嵌套 / 预合成 in the Studio (2026-12-09): the timeline menu, and the window a nest is edited in.

Selected clips (and the captions selected with them) become one nest in one undo step; the captions
stay on the main timeline and follow the nest. Double-clicking a nest opens it in a window of its own:
a second Studio page on the nest as a project, with the full timeline, panels and undo. Closing that
window (or 「完成，回到主序列」) takes the edits back into the main sequence as one undo step there,
and the nest is drawn again.

A nest whose picture file is gone (deleted, cleaned up, another computer) is drawn again from its
record on a worker thread when the media check finds it offline (``NestedPictures``); old pictures
nothing uses are cleaned up in the background (``schedule_cleanup``), and old puppet documents with
them (``schedule_puppet_cleanup``), and films of code clips (``schedule_code_cleanup``).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from ..timeline import nested_sequences as nests


CAPTION_NOTICE = '嵌套序列不保存字幕，请回到主序列添加或导入字幕。'


def captions_belong_to_parent(page):
    if getattr(page, '_nested_work_path', None) is None:
        return False
    bind_text(page.save_state, CAPTION_NOTICE)
    return True


def selection_for(page, clip_id=""):
    """(video clip ids, caption ids) to nest: the selection, or the clip that was right-clicked outside it."""
    selection = page.timeline.clip_selection()
    ids = set(selection.video_ids)
    if clip_id and clip_id not in ids:
        ids = {clip_id}
    return ids, set(selection.cue_ids)


def _renderer(page, text):
    """A render with a progress dialog; cancelling it stops the nest without changing the project."""
    from ..app.busy_dialog import BusyDialog
    from ..exports.nested_render import render_record
    dialog = {}

    def render(project, record):
        box = dialog.setdefault("box", BusyDialog(tr(text), tr("取消"), 0, 100, page))
        box.setWindowTitle(tr("嵌套序列"))
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.setMinimumDuration(400)

        def progress(done, count):
            box.setValue(round(done * 100 / max(1, count)))
            QApplication.processEvents()
        try:
            return render_record(project, record, cancelled=box.wasCanceled, progress=progress)
        finally:
            box.close()
    return render


def nest_selection(page, clip_ids, cue_ids=(), *, name=""):
    """Turn the clips into a nest (one undo step); the captions follow it. Returns the nest's ids or None."""
    from ..caption_style import caption_parents
    project, stack = page.project, page.undo_stack
    stamp = int(page.timeline.playhead_ms)
    try:
        from ..timeline.nested_instances import caption_lock_reason
        protected = caption_lock_reason(project, clip_ids, cue_ids, page=page)
        if protected:
            raise ValueError(protected)
        if cue_ids:
            caption_parents._captions(project, cue_ids)
        cursor = stack.index()
        command, info = nests.nest_command(project, clip_ids, name=name, playhead_ms=stamp,
                                           render=_renderer(page, "正在生成嵌套画面…"))
    except InterruptedError:
        return None
    except (KeyError, ValueError, RuntimeError, OSError) as error:
        bind_text(page.save_state, str(error))
        return None
    if page.project is not project or stack.index() != cursor:
        bind_text(page.save_state, '生成画面时工程已改变，请重新选择要嵌套的片段')
        return None
    if cue_ids:
        from .rehearsal import one_step
        with one_step(stack, project, tr(nests.LABEL)) as step:
            step.push(command)
            step.push(caption_parents.bind_command(step.project, sorted(cue_ids), info["clip_id"], stamp,
                                                   changed=page._changed, text=tr(nests.LABEL)))
    else:
        command.setText(tr(nests.LABEL))
        stack.push(command)
    if hasattr(page, "_ensure_timeline_lane_space"):
        page._ensure_timeline_lane_space()
    from ..timeline.studio_selection import ClipSelection
    page.timeline._publish_clip_selection(ClipSelection({info["clip_id"]}, set(), set()))   # not the clips that left
    page._video_clip_selected(info["track_id"], info["clip_id"])
    page._refresh_video_transform_panel()
    page._sync_video_compositor(stamp)
    bind_text(page.save_state, '已嵌套画面。原声、配乐与字幕留在父序列，双击可继续编辑。')
    return info


def add_nest_actions(page, menu, track_id, clip_id, chosen=None):
    """The timeline's right-click menu on a video clip: 嵌套 / 预合成, and 打开嵌套序列 on a nest."""
    import qtawesome as qta
    ids, cues = chosen or selection_for(page, clip_id)
    from ..timeline.nested_instances import caption_lock_reason
    reason = nests.refusal(page.project, ids) or caption_lock_reason(page.project, ids, cues, page=page)
    action = menu.addAction(qta.icon("fa5s.layer-group"),
                            tr("嵌套 / 预合成（{reason}）", reason=tr(reason)) if reason else tr("嵌套 / 预合成"))
    action.setToolTip(tr("嵌套所选画面，双击继续剪。原声和配乐留在父序列，选中的字幕跟随嵌套。"))
    action.setEnabled(not reason)
    action.triggered.connect(lambda: nest_selection(page, ids, cues))
    clip = next((item for track in page.project.video_tracks if track.id == track_id
                 for item in track.clips if item.id == clip_id), None)
    if nests.host_id(page.project, clip):
        menu.addAction(qta.icon("fa5s.folder-open"), tr("打开嵌套序列"),
                       lambda: open_nested_sequence(page, track_id, clip_id))
        from .nested_navigation_ui import add_actions
        add_actions(page, menu, track_id, clip_id)


def open_nested_sequence(page, track_id, clip_id):
    """The nest under a double-click, in its own window (the same one again if it is already open)."""
    clip = next((item for track in page.project.video_tracks if track.id == track_id
                 for item in track.clips if item.id == clip_id), None)
    sequence_id = nests.host_id(page.project, clip)
    if not sequence_id or nests.record_of(page.project, sequence_id) is None:
        bind_text(page.save_state, "这个嵌套序列的内容找不到了")
        return None
    editors = page.__dict__.setdefault("_nested_editors", {})
    window = editors.get(sequence_id)
    if window is None or window.finished:
        try:
            from ..timeline.nested_graph import check
            from .nested_navigation_ui import remember
            current = page.project.studio_state.get('nestedEditor') or {}
            check(page.project, sequence_id, forbidden=(*current.get('ancestors', ()), current.get('sequence_id')))
            saved = remember(page, clip)
            window = NestedSequenceWindow(page, sequence_id, return_state=saved)
        except (KeyError, ValueError, OSError) as exc:
            page.save_state.setText(str(exc))
            return None
        editors[sequence_id] = window
        window.destroyed.connect(lambda *_args: editors.pop(sequence_id, None)
                                 if editors.get(sequence_id) is window else None)
    window.show()
    window.raise_()
    window.activateWindow()
    return window


class NestedSequenceWindow(QWidget):
    """A nest edited as a project of its own; its edits go back to the main sequence when it closes."""

    def __init__(self, page, sequence_id, *, return_state=None):
        super().__init__(None, Qt.WindowType.Window)
        from ..projects.studio_project import save_project, studio_data_root
        from .studio_ui import SubtitleStudioPage
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.main, self.sequence_id, self.finished = page, sequence_id, False
        self._parent_project = page.project
        self._parent_generation = getattr(getattr(page, 'session', None), 'generation', None)
        record = nests.record_of(page.project, sequence_id)
        self.setWindowTitle(tr("嵌套序列 · {name}", name=record["name"]))
        bar = QHBoxLayout()
        bar.setContentsMargins(12, 8, 12, 8)
        from .nested_navigation_ui import breadcrumb
        self._return_state = return_state
        trail = breadcrumb(self, page, bar, record['name'])
        self.done = QPushButton(tr("完成，回到父序列") if getattr(page, 'nested_trail', '') else tr("完成，回到主序列"))
        self.done.setObjectName("primaryButton")
        self.done.clicked.connect(self.close)
        bar.addWidget(self.done)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(bar)
        self.page = SubtitleStudioPage()
        # Narrow toolbars hide the save label. The breadcrumb always stays in view.
        from PySide6.QtCore import QTimer
        self._impact_hint = self.impact.text()
        self._notice_timer = QTimer(self, singleShot=True, interval=6000)
        self._notice_timer.timeout.connect(self._clear_notice)
        self.page.nested_notice = self._show_notice
        # A working copy, not a project of the user's: not in the recent list, no library cover.
        self.page.working_copy = True
        self.page.nested_trail = trail
        self.page._queue_open_project_cover = lambda *_args, **_kwargs: None
        layout.addWidget(self.page, 1)
        inner = nests.subproject(page.project, sequence_id)
        self._child_id = inner.project_id
        # Different parent projects may contain the same sequence ID and name.
        folder = studio_data_root() / "nested-edit" / inner.project_id
        folder.mkdir(parents=True, exist_ok=True)
        named = re.sub(r'[\\/:*?"<>|]+', "_", record["name"]).strip(" .") or "nest"   # the page shows the file's name
        self.path = save_project(inner, folder / f"{named}.2byteproj")
        self.page._nested_work_path = self.path.resolve()
        for button in (self.page.add_subtitle_button, self.page.add_subtitle_track_button,
                       self.page.cue_import_subtitles_button, self.page.cue_recognize_button):
            button.setEnabled(False)
            bind_text(button, CAPTION_NOTICE, property='toolTip')
        bind_text(self.page.cue_zero_note, CAPTION_NOTICE)
        for button in (self.page.studio_open_button, self.page.studio_library_button,
                       self.page.studio_home_button, self.page.studio_back_button):
            button.setEnabled(False)
            bind_text(button, '请先完成嵌套编辑，再从主序列打开工程', property='toolTip')
        self.ready = False
        self.page.open_project(self.path, skip_dirty_guard=True, on_ready=self._opened)
        # Over the main window, inside the screen it is on.
        main = page.window().frameGeometry()
        room = page.window().screen().availableGeometry()
        width, height = min(max(1100, main.width() - 80), room.width() - 40), min(max(700, main.height() - 80), room.height() - 60)
        self.resize(width, height)
        left = min(max(room.left() + 20, main.center().x() - width // 2), room.right() - width - 20)
        top = min(max(room.top() + 10, main.center().y() - height // 2), room.bottom() - height - 40)
        self.move(left, top)

    def _clear_notice(self):
        self.impact.setText(self._impact_hint)

    def _show_notice(self, message):
        self._notice_timer.stop()
        if message:
            self.impact.setText(str(message))
            self._notice_timer.start()
        else:
            self._clear_notice()

    def _opened(self):
        from copy import deepcopy
        project = self.page.project
        self._child_project = project
        self._child_generation = self.page.session.generation
        # The parent may undo nest creation while this independent window is open.
        self._opening_tracks = [asdict(track) for track in project.video_tracks if track.clips]
        self._opening_transitions = deepcopy(project.studio_state.get(nests.TRANSITIONS) or [])
        self._opening_sound = [[asdict(c) for c in t.clips] for t in project.audio_tracks if t.clips]
        self._opening_paths = {a.asset_id: a.canonical_source for a in project.media_pool
                               if not a.video_metadata.get(nests.CLIP_KEY)}
        location = self.__dict__.get('_return_state')
        if location and location[3]:
            self.page._seek(location[3] / 1000)
        self.ready = True
        self.page.undo_stack.clear()

    def changed(self):
        project = self.page.project
        record = nests.record_of(self.main.project, self.sequence_id)
        if not self.ready or project is None:
            return False
        tracks = self.__dict__.get('_opening_tracks', (record or {}).get("video_tracks"))
        transitions = self.__dict__.get('_opening_transitions', (record or {}).get(nests.TRANSITIONS) or [])
        paths = self.__dict__.get('_opening_paths', {})
        used = {clip.asset_id for lane in project.video_tracks for clip in lane.clips}
        moved = any(a.asset_id in paths and a.asset_id in used and paths[a.asset_id] != a.canonical_source
                    for a in project.media_pool)
        return (moved or [asdict(track) for track in project.video_tracks if track.clips] != tracks
                or bool(project.cues)
                or [[asdict(c) for c in t.clips] for t in project.audio_tracks if t.clips] != getattr(self, '_opening_sound', [])
                or (project.studio_state.get(nests.TRANSITIONS) or []) != transitions
                or bool(nests.changed_inside(project, self.sequence_id)))     # a nest inside it was edited

    def write_back(self):
        """The edits into the main sequence, as one undo step there; False if the window must stay open."""
        if self.finished or not self.ready:
            return True
        main = self.main
        if (main.project is not self._parent_project
                or getattr(getattr(main, 'session', None), 'generation', None) != self._parent_generation
                or self.page.project is not self._child_project
                or self.page.session.generation != self._child_generation
                or self.page.project.project_id != self._child_id
                or self.page.project_path != self.page._nested_work_path
                or (self.page.project.studio_state.get('nestedEditor') or {}).get('sequence_id') != self.sequence_id):
            bind_text(self.page.save_state, '主工程或嵌套工作副本已切换，未写回。请保留当前副本。')
            return False
        if not self.changed():
            return True
        if nests.record_of(main.project, self.sequence_id) is None:
            bind_text(self.page.save_state, "主序列里已没有这个嵌套，无法写回修改。")
            return False
        from ..exports import nested_render
        pending = {}

        def describe(project, record):
            graph = nested_render.nest_graph(project, record)
            path = nested_render.picture_path(graph)
            pending.update(path=str(path), graph=graph)
            return dict(path=str(path), digest=path.stem, width=graph["width"],
                        height=graph["height"], fps=float(graph["fps"]))

        try:
            command = nests.write_back_command(main.project, self.sequence_id, self.page.project,
                                               render=describe)
            from .nested_navigation_ui import confirm_shared
            cursor = main.undo_stack.index()
            if not confirm_shared(self):
                self._shared_cancelled = True
                return False
            if (main.project is not self._parent_project or main.undo_stack.index() != cursor
                    or getattr(getattr(main, 'session', None), 'generation', None) != self._parent_generation):
                raise ValueError('确认期间父工程已变化，请重新检查')
            command.setText(tr(nests.EDIT_LABEL))
            main.undo_stack.push(command)
        except Exception as error:
            bind_text(self.page.save_state, "嵌套编辑未写回：{reason}", reason=str(error))
            return False
        # The undoable document edit is now safe, even if rendering fails or is cancelled.
        try:
            pictures = nested_pictures(main)
            pictures.queue(main.project, self.sequence_id, pending["path"], pending["graph"])
        except Exception as error:
            bind_text(main.save_state, "嵌套画面重画失败：{reason}", reason=str(error))
        main._refresh_video_transform_panel()
        main._sync_video_compositor(int(main.timeline.playhead_ms))
        return True

    def _discard_failed_write(self, reason):
        from PySide6.QtWidgets import QMessageBox
        self.show()
        self.raise_()
        self.activateWindow()
        existing = self.__dict__.get('_discard_question')
        if existing is not None:
            existing.raise_()
            return False
        box = self._discard_question = QMessageBox(self)
        try:
            box.setWindowTitle(tr("嵌套编辑未写回"))
            box.setText(str(reason))
            discard = box.addButton(tr("放弃这些修改并关闭"), QMessageBox.ButtonRole.DestructiveRole)
            keep = box.addButton(tr("继续编辑"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(keep)
            box.setEscapeButton(keep)
            box.exec()
            return box.clickedButton() is discard
        finally:
            self._discard_question = None
            box.deleteLater()

    def closeEvent(self, event):
        if not self.finished:
            for inner in list(self.page.__dict__.get("_nested_editors", {}).values()):
                if not inner.finished and not inner.close():
                    event.ignore()
                    return
            try:
                wrote = self.write_back()
            except Exception as error:
                bind_text(self.page.save_state, "嵌套编辑未写回：{reason}", reason=str(error))
                wrote = False
            if self.__dict__.pop('_shared_cancelled', False):
                event.ignore()
                return
            if not wrote and not self._discard_failed_write(self.page.save_state.text()):
                event.ignore()
                return
            self.finished = True
            self.page.close_page()
            from .nested_navigation_ui import restore
            restore(self)
        super().closeEvent(event)


# ---------------------------------------------------------------- pictures that went missing (2026-12-09)

class _Drawings(QObject):
    """Missing nest pictures being drawn on worker threads: one drawing per file, whichever page asked."""
    progressed = Signal(str)
    finished = Signal(str, object)
    _done = Signal(str, object)

    def __init__(self):
        super().__init__(QApplication.instance())
        self.running = {}                                  # picture path -> {'name', 'done', 'count'}
        self._done.connect(self._settle)

    def start(self, path, name, graph, cancelled):
        from ..exports import nested_render
        from ..media.media_availability import probe_sources
        state = self.running[path] = dict(name=name, done=0, count=0)

        def progress(done, count):
            state.update(done=done, count=count)
            self.progressed.emit(path)

        def work():
            try:
                result = nested_render.render_graph(graph, cancelled=cancelled, progress=progress)
                checked = probe_sources([result["path"]], decode=True, timeout=6.)[result["path"]]
                outcome = dict(result=result, probe=checked)
            except InterruptedError:
                outcome = dict(cancelled=True)
            except Exception as error:                        # told to the user; the nest stays offline
                outcome = dict(error=f"{type(error).__name__}: {error}"[:300])
            self._done.emit(path, outcome)
        threading.Thread(target=work, name="nested-render-restore", daemon=True).start()

    def _settle(self, path, outcome):
        self.running.pop(path, None)
        self.finished.emit(path, outcome)


_DRAWINGS = None


def _drawings():
    global _DRAWINGS
    from shiboken6 import isValid
    if _DRAWINGS is None or not isValid(_DRAWINGS):
        _DRAWINGS = _Drawings()
    return _DRAWINGS


def pictures_of_this_computer(project):
    """Before the writer takes a project over: a nest whose picture is not there names the one this computer draws.
    A project from another computer has the other one's folder in it."""
    try:
        missing = {sid for asset in project.media_pool if (sid := (asset.video_metadata or {}).get(nests.CLIP_KEY))
                   and not Path(asset.canonical_source).is_file()}
        if missing:
            invalidate_relinked_pictures(project, (), missing)
    except Exception as error:                              # drawn again and told when it is there
        import logging
        logging.getLogger(__name__).warning('nested pictures keep their place: %s', error)


def invalidate_relinked_pictures(project, changed, missing=frozenset()):
    """Repoint each affected nest inside the relink undo command, children first."""
    from ..exports import nested_render
    records = nests.records(project)
    if not records:
        return
    assets = {asset.asset_id: asset for asset in project.media_pool}
    sequence_for = {key: (asset.video_metadata or {}).get(nests.CLIP_KEY) for key, asset in assets.items()}
    hosts = {}
    for key, sid in sequence_for.items():
        if sid:
            hosts.setdefault(sid, []).append(key)
    changed = set(changed)
    visited = set()

    def update(sid):
        if sid in visited:
            return
        visited.add(sid)
        record = nests.record_of(project, sid)
        if record is None:
            return
        used = {c.get("asset_id") for t in record.get("video_tracks", ()) for c in t.get("clips", ())}
        for key in used:
            if sequence_for.get(key):
                update(sequence_for[key])
        if not used.intersection(changed) and sid not in missing:
            return
        graph = nested_render.nest_graph(project, record)
        picture = nested_render.picture_path(graph)
        if (record.get("render") or {}).get("path") == str(picture):
            return
        record["render"] = dict(path=str(picture), digest=picture.stem, width=graph["width"],
                                height=graph["height"], fps=float(graph["fps"]))
        for key in hosts.get(sid, ()):
            asset = assets[key]
            asset.canonical_source, asset.fingerprint = str(picture), picture.stem
            asset.offline, asset.relink_state = True, "offline"
            changed.add(key)
    for sid in records:
        update(sid)


def nested_pictures(page):
    """The page's ``NestedPictures`` (made on first use)."""
    pictures = page.__dict__.get("_nested_pictures")
    if pictures is None:
        pictures = page.__dict__["_nested_pictures"] = NestedPictures(page)
    return pictures


class NestedPictures(QObject):
    """One page's nest pictures. The media check calls ``notice`` whenever it refreshes: a nest whose
    picture is offline is drawn again from its record on a worker thread, into the file its digest names
    on this computer, and the media check is told the file is back. Nests inside it and the footage it
    uses come first: while any of them is offline the nest waits."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.project = None                   # the project last seen here, to notice one being opened
        self.waiting = {}                     # picture path -> (project, sequence id)
        self.failed = {}                      # (id(project), picture path) -> why; not tried again
        self._shown = 0.
        self._drawing_cancel = None
        closed = self.closed = threading.Event()
        self.destroyed.connect(lambda *_args: closed.set())
        drawings = _drawings()
        drawings.progressed.connect(self._progressed)
        drawings.finished.connect(self._finished)

    def retire_project(self):
        """Forget this page's requests, never the shared drawing or its file."""
        self.project = None
        self.waiting.clear()
        self.failed.clear()
        if self._drawing_cancel is not None:
            self._drawing_cancel.set()
            self._drawing_cancel = None

    def notice(self):
        page = self.page
        project = getattr(page, "project", None)
        if project is None or getattr(page, "_close_requested", False):
            return
        if project is not self.project:
            self.project = project
            self._opened(project)
        offline = {asset.asset_id for asset in project.media_pool if asset.offline}
        if not offline:
            return
        from ..exports import nested_render
        drawings = _drawings()
        busy = {(id(owner), sequence_id) for owner, sequence_id in self.waiting.values()}
        for asset in project.media_pool:
            sequence_id = (asset.video_metadata or {}).get(nests.CLIP_KEY)
            if asset.asset_id not in offline or not sequence_id or (id(project), sequence_id) in busy:
                continue
            record = nests.record_of(project, sequence_id)
            if record is None:
                continue
            used = {clip.get("asset_id") for track in record["video_tracks"] for clip in track.get("clips") or ()}
            if used & offline:
                continue                                  # its footage first, or the nest inside it
            try:
                graph = nested_render.nest_graph(project, record)
                path = str(nested_render.picture_path(graph))
            except Exception as error:
                self.failed[(id(project), sequence_id)] = str(error)
                continue
            if (id(project), path) in self.failed or (id(project), sequence_id) in self.failed:
                continue
            self.queue(project, sequence_id, path, graph)
            busy.add((id(project), sequence_id))

    def queue(self, project, sequence_id, path, graph):
        self.waiting[path] = (project, sequence_id)
        drawings = _drawings()
        if path not in drawings.running:
            closed, page = self.closed, self.page
            if self._drawing_cancel is None:
                self._drawing_cancel = threading.Event()
            cancelled = self._drawing_cancel
            drawings.start(path, nests.record_of(project, sequence_id)["name"], graph,
                           lambda: closed.is_set() or cancelled.is_set() or page.project is not project)

    def _opened(self, project):
        """A project opened here: its pictures were used today, and old unused ones may be cleaned up."""
        from ..exports import nested_render
        paths = [asset.canonical_source for asset in project.media_pool if (asset.video_metadata or {}).get(nests.CLIP_KEY)]
        if paths:
            threading.Thread(target=nested_render.mark_used, args=(paths,), name="nested-render-used", daemon=True).start()
        schedule_cleanup(self.page)

    def status(self):
        """(text, values) for the media banner while this page's pictures are drawn again, else None."""
        drawings = _drawings()
        mine = [drawings.running[path] for path in self.waiting if path in drawings.running]
        if not mine:
            return None
        done, count = sum(state["done"] for state in mine), sum(state["count"] for state in mine)
        percent = round(done * 100 / count) if count else 0
        if len(mine) == 1:
            return "正在重画嵌套画面 · {name} · {percent}%", dict(name=mine[0]["name"], percent=percent)
        return "正在重画 {count} 个嵌套画面 · {percent}%", dict(count=len(mine), percent=percent)

    def drawing(self, project):
        """Ids of the assets whose pictures are being drawn again now."""
        drawings = _drawings()
        nests_drawn = {sequence_id for path, (owner, sequence_id) in self.waiting.items()
                       if owner is project and path in drawings.running}
        return {asset.asset_id for asset in project.media_pool if (asset.video_metadata or {}).get(nests.CLIP_KEY) in nests_drawn}

    def _refresh(self):
        availability = getattr(self.page, "media_availability", None)
        if availability is not None:
            availability.refresh(update_timeline=False)

    def _progressed(self, path):
        if path in self.waiting and time.monotonic() - self._shown > .25:
            self._shown = time.monotonic()
            self._refresh()

    def _finished(self, path, outcome):
        entry = self.waiting.pop(path, None)
        page = self.page
        if entry is None or page.project is not entry[0] or getattr(page, "_close_requested", False):
            return
        project, sequence_id = entry
        record = nests.record_of(project, sequence_id)
        if not record:
            return
        # Undo or another edit can retire a drawing before its worker finishes.
        if Path(record["render"]["path"]) != Path(path):
            from ..exports import nested_render
            if str(nested_render.picture_path(nested_render.nest_graph(project, record))) != path:
                return
        if outcome.get("cancelled"):
            self._refresh()
            return
        checked = outcome.get("probe") or {}
        if outcome.get("error") or checked.get("status") != "available":
            reason = outcome.get("error") or checked.get("reason") or tr("画面文件读不出来")
            self.failed[(id(project), path)] = reason
            bind_text(page.save_state, "嵌套画面重画失败：{reason}", reason=reason)
            self._refresh()
            return
        result = outcome["result"]
        self._point_at(project, sequence_id, result)
        availability = getattr(page, "media_availability", None)
        if availability is not None:
            availability.apply(project, (result["path"],), {result["path"]: checked})
        record = nests.record_of(project, sequence_id)
        bind_text(page.save_state, "已重画嵌套画面 · {name}", name=record["name"] if record else "")

    def _point_at(self, project, sequence_id, result):
        """The nest's media and record name the picture on this computer. They already do: opening the project and
        relinking the footage inside see to it. What is left goes through the writer like any other change."""
        from ..projects.unified_document import attached
        if attached(project) is not None:
            names = {asset.asset_id for asset in project.media_pool
                     if (asset.video_metadata or {}).get(nests.CLIP_KEY) == sequence_id
                     and (asset.canonical_source, asset.fingerprint) != (result["path"], result["digest"])}
            if not names:
                return False
            from ..timeline.studio_media_commands import media_graph_command

            def point(working):
                for asset in working.media_pool:
                    if asset.asset_id in names:
                        asset.canonical_source, asset.fingerprint = result["path"], result["digest"]
                record = nests.record_of(working, sequence_id)
                if record is not None:
                    record["render"] = dict(record.get("render") or {}, **result)
            self.page.undo_stack.push(media_graph_command(project, tr("嵌套画面"), point))
            return True
        moved = False
        for asset in project.media_pool:
            if ((asset.video_metadata or {}).get(nests.CLIP_KEY) == sequence_id
                    and (asset.canonical_source, asset.fingerprint) != (result["path"], result["digest"])):
                asset.canonical_source, asset.fingerprint = result["path"], result["digest"]
                moved = True
        record = nests.record_of(project, sequence_id)
        render = (record or {}).get("render") or {}
        if record is not None and {key: render.get(key) for key in result} != result:
            record["render"] = dict(render, **result)
            moved = True
        if moved:
            bind_text(self.page.save_state, "未保存")
            if hasattr(self.page, "_schedule_autosave"):
                self.page._schedule_autosave()
        return moved


# ---------------------------------------------------------------- cleaning up old pictures (2026-12-09)

CLEANUP_EVERY = 6 * 3600
_LAST_CLEANUP = [None]


def _asset_picture(item, found):
    metadata = item.get("video_metadata") if isinstance(item, dict) else getattr(item, "video_metadata", None)
    if isinstance(metadata, dict) and metadata.get(nests.CLIP_KEY):
        get = item.get if isinstance(item, dict) else lambda key: getattr(item, key, "")
        found.update((str(get("canonical_source") or ""), str(get("fingerprint") or "")))


def _record_pictures(records, found):
    for record in (records or {}).values() if isinstance(records, dict) else ():
        render = record.get("render") if isinstance(record, dict) else None
        if isinstance(render, dict):
            found.update((str(render.get("path") or ""), str(render.get("digest") or "")))


def _pictures_in(value, found):
    """Nest pictures named in a media pool, nest records, a project, or a snapshot of one in an undo step."""
    if isinstance(value, (list, tuple)):
        for item in value:
            _asset_picture(item, found)
    elif isinstance(value, dict):
        _record_pictures(value.get(nests.KEY), found)
        state = value.get("studio_state")
        _record_pictures(state.get(nests.KEY) if isinstance(state, dict) else None, found)
        _pictures_in(value.get("media_pool") if isinstance(value.get("media_pool"), (list, tuple)) else (), found)
    elif hasattr(value, "media_pool") and hasattr(value, "studio_state"):
        _pictures_in(list(value.media_pool or ()), found)
        _record_pictures((value.studio_state or {}).get(nests.KEY), found)


def _command_pictures(command, found):
    for value in getattr(command, "__dict__", {}).values():
        _pictures_in(value, found)
    for index in range(command.childCount()):
        _command_pictures(command.child(index), found)


def _studio_pages():
    from .studio_ui import SubtitleStudioPage
    pages = []
    for widget in QApplication.topLevelWidgets():
        pages += ([widget] if isinstance(widget, SubtitleStudioPage) else []) + widget.findChildren(SubtitleStudioPage)
    return pages


def _pictures_and_steps():
    """What the open pages show or keep in their undo steps, and the history entries that other steps stand for."""
    from .history_drawer_ui import journal
    found, entries = set(), []
    for page in _studio_pages():
        project = getattr(page, "project", None)
        if project is not None:
            _pictures_in(project, found)
        stack, nodes = getattr(page, "undo_stack", None), None
        for index in range(stack.count() if stack is not None else 0):
            command = stack.command(index)
            _command_pictures(command, found)
            if (key := getattr(command, "target_key", None)) is not None:       # a step of the writer names its entry
                nodes = journal(project)["nodes"] if nodes is None else nodes
                if key in nodes:
                    entries.append(nodes[key])
    found.discard("")
    return found, entries


def _pictures_named(entries):
    """The pictures that history entries name. It writes them out as text: not for the GUI thread."""
    from ..exports.nested_render import renders_root
    return set(re.findall(re.escape(renders_root().name) + r"[\\/]+([0-9a-f]{64})", _history_text(entries)))


def pictures_in_use():
    """Every nest picture an open Studio page shows, or can show again with undo or redo (paths, digests)."""
    found, entries = _pictures_and_steps()
    return found | _pictures_named(entries)


def schedule_cleanup(page, *, force=False):
    """Clean up old nest pictures on a worker thread, at most every few hours, following 存储与缓存:
    nothing when its automatic cleanup is off, and pictures unused for its retention days. Returns the
    thread, or None. ``exports.nested_render.prune`` says what it never deletes."""
    from ..exports import nested_render
    from ..storage.storage_service import StorageService
    if getattr(page, "working_copy", False):
        return None                                       # a nest's own window: the main page does it
    now = time.monotonic()
    if not force and _LAST_CLEANUP[0] is not None and now - _LAST_CLEANUP[0] < CLEANUP_EVERY:
        return None
    try:
        policy = StorageService().policy()
    except Exception:
        return None
    if not policy.get("enabled"):
        return None
    _LAST_CLEANUP[0] = now
    (keep, entries), days = _pictures_and_steps(), int(policy["retention_days"])
    thread = threading.Thread(target=lambda: nested_render.prune(keep | _pictures_named(entries), days=days),
                              name="nested-render-cleanup", daemon=True)
    thread.start()
    for name, clean in (("PUPPET", schedule_puppet_cleanup), ("CODE", schedule_code_cleanup)):
        try:                                              # the same moment; what was unused for a month at least
            clean(max(days, PUPPET_MIN_DAYS))
        except Exception as error:                        # must not keep missing nest pictures from being redrawn
            trace = getattr(page, "_studio_trace", None)
            if trace is not None:
                trace(f"{name}_CLEANUP_FAILED", error=f"{type(error).__name__}: {error}"[:300])
    return thread


# ---------------------------------------------------------------- cleaning up old puppet documents (2026-12-10)

PUPPET_MIN_DAYS = 30   # a document may be the only copy a project has (its folder could not be written)


def _clip_view(project):
    """What ``puppet.clip_binding`` reads of a live project: its clips' effects and its nests."""
    return {"video_tracks": [{"clips": [{"effects": clip.effects} for clip in track.clips]}
                             for track in project.video_tracks],
            "studio_state": {nests.KEY: nests.records(project)}}


def _history_text(nodes):
    """An undo history as JSON text, for the puppet documents it names (``edit_journal.searchable`` of each
    node: a ripple's captions are not written out)."""
    from ..projects.edit_journal import searchable
    return "[" + ", ".join(searchable(node) for node in nodes) + "]"


def _named_elsewhere(named, histories, recovery_folders):
    """What undo histories and recovery points name; ``named`` finds it in a text. On a worker thread."""
    found = set()
    for nodes in histories:
        found |= named(_history_text(nodes))
    for recovery in dict.fromkeys(recovery_folders):
        for path in sorted(recovery.rglob("*")) if recovery.is_dir() else ():
            try:
                if path.is_file():
                    found |= named(path.read_bytes().decode("utf-8", "ignore"))
            except OSError:
                continue
    return found


def schedule_code_cleanup(days):
    """Delete films of code clips unused for ``days``: nobody's page shows them, no undo history and no recovery point
    names them. Their pages stay, so one that is missed is drawn again with a click. Returns the thread, or None."""
    from ..playback import code_store
    from ..projects.studio_project import studio_data_root
    from ..timeline.code_clips import records
    from .history_drawer_ui import journal
    if not code_store.library().is_dir():
        return None
    shown, histories, recovery_folders = set(), [], [studio_data_root() / "autosaves"]
    for page in _studio_pages():
        project = getattr(page, "project", None)
        if project is not None:
            shown |= {(record.get("render") or {}).get("digest") for record in records(project).values()}
            shown |= {Path(asset.canonical_source).stem for asset in project.media_pool}
            histories.append(list(journal(project)["nodes"].values()))
        project_path = getattr(page, "project_path", None)
        if project_path:
            recovery_folders.append(Path(project_path).parent / "autosave")

    def work():
        try:
            code_store.prune(shown | _named_elsewhere(code_store.films_in_text, histories, recovery_folders), days=days)
        except Exception:                                 # a worker thread: nobody to raise to
            import logging
            logging.getLogger(__name__).exception("代码片段的旧画面清理失败")
    thread = threading.Thread(target=work, name="code-clips-cleanup", daemon=True)
    thread.start()
    return thread


def schedule_puppet_cleanup(days):
    """Delete library puppet documents (then textures no document uses) unused for ``days``, on a worker thread.
    Kept: what the open pages' clips show, what their undo histories name, and what any recovery point under
    the studio data folder or in an open project's own ``autosave/`` names (``puppet.store.prune`` also keeps
    documents with a keep marker). Without a library folder nothing is done or imported (a project's puppets are always
    in it). Returns the thread, or None."""
    from ..projects.studio_project import studio_data_root
    data = studio_data_root()
    if not (data / "puppet-docs").is_dir():               # puppet.store.library_root(), without importing it
        return None
    from ..puppet import store
    from ..puppet.clip_binding import referenced_docs
    from .history_drawer_ui import journal
    shown, histories, recovery_folders = set(), [], [data / "autosaves"]
    for page in _studio_pages():                          # here, on the GUI thread, where projects change
        project = getattr(page, "project", None)
        if project is not None:
            shown |= referenced_docs(_clip_view(project))
            histories.append(list(journal(project)["nodes"].values()))     # nodes are only ever added
        project_path = getattr(page, "project_path", None)
        if project_path:
            recovery_folders.append(Path(project_path).parent / "autosave")   # studio_project.autosave_path

    def work():
        try:
            store.prune(shown | _named_elsewhere(store.shas_in_text, histories, recovery_folders), days=days)
        except Exception:                                 # a worker thread: nobody to raise to
            import logging
            logging.getLogger(__name__).exception("木偶文档库清理失败")
    thread = threading.Thread(target=work, name="puppet-docs-cleanup", daemon=True)
    thread.start()
    return thread
