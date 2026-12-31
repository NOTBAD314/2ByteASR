"""The workbench's player in the 「AI 剪辑」 window, and what an edit looked like before (2026-12-23).

There is one player. While 「改了什么」 is shown it stands in that window (``Loan``: the same native window, moved, as the
export page does it) and the workbench says where it is; it goes back whenever that window has no use for it, and
``bring_home(page)`` is what the workbench calls when it needs it itself. Giving back twice, or after the page is gone,
does nothing.

``Before`` draws one frame of the film without the edits of a moment, in a worker, on a copy of the project.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel

from ..app.dialog_workers import DialogWorker
from ..i18n import tr
from . import project_canvas


def _alive(widget) -> bool:
    from shiboken6 import isValid
    return widget is not None and isValid(widget)


def bring_home(page) -> None:
    """The workbench takes its picture back: before the export page, another project, home and the end of the page."""
    loan = page.__dict__.get('_picture_loan')
    if loan is not None:
        loan.give_back()


def close_desk(page) -> None:
    """The page closes: so does the window that shows its picture and its edits."""
    desk = page.__dict__.get('_review_desk')
    if _alive(desk):
        desk.window().close()
    bring_home(page)


class Loan(QObject):
    """The player of ``page`` on ``stage`` (a ``VideoViewportHost``) for as long as ``lent``."""

    came_back = Signal()                    # also when the workbench took it itself

    def __init__(self, page, stage):
        super().__init__(stage)
        self.page, self.stage, self.lent, self.sign, self._handles = page, stage, False, None, True

    def refusal(self) -> str:
        """Why the picture cannot come now, '' when it can."""
        page = self.page
        if not _alive(page) or page.project is None:
            return tr('没有打开的工程')
        if getattr(page, 'export_workspace', None) is not None:
            return tr('导出页正在用这个画面，关掉它再点这里')
        if not page.isVisible():
            return tr('先回到工作台，再点这里看画面')
        if not _alive(getattr(page, 'video', None)) or page.video.isHidden():
            return tr('这个工程没有画面')
        if page.video.parentWidget() is not page.video_overlay_host:
            return tr('画面正在别的窗口里')
        return ''

    def take(self) -> str:
        """Bring the player here; why not, or ''."""
        if self.lent:
            return ''
        said = self.refusal()
        if said:
            return said
        page, video, home = self.page, self.page.video, self.page.video_overlay_host
        self._handles = page.video_compositor._interaction_enabled
        page.video_compositor.set_interaction_enabled(False)
        for editor in self._editors():
            editor.lent = True
            editor.hide()
        if hasattr(home, 'suspend_canvas'):
            home.suspend_canvas(video)
        video.hide()
        self.stage.set_canvas(video)
        self.stage.set_video_size(*self.shape())
        self.lent, page._picture_loan = True, self
        self._masks()
        self.sign = QLabel(tr('画面在「AI 剪辑」窗口里'), home)
        self.sign.setObjectName('pictureElsewhere')
        self.sign.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sign.setWordWrap(True)
        self.sign.setStyleSheet('QLabel#pictureElsewhere { background: #000000; color: #d8ccd3; font-size: 16px; font-weight: 800;'
                                ' padding: 20px; }')
        if home.layout() is not None:
            home.layout().addWidget(self.sign, 0, 0)
        else:
            self.sign.setGeometry(home.rect())
        self.sign.show()
        return ''

    def shape(self) -> tuple:
        """The film's width and height."""
        return project_canvas.canvas_size(self.page.project) or (1920, 1080)

    def fit(self) -> None:
        """The stage in the film's shape, which an undo or another first film can change while the player is here: the
        workbench gives it only to its own place."""
        if self.lent:
            self.stage.set_video_size(*self.shape())

    def give_back(self) -> None:
        if not self.lent:
            return
        self.lent = False
        page = self.page
        if not _alive(page):
            return
        page._picture_loan = None
        if _alive(self.stage):
            self.stage.suspend_canvas(page.video)
        if _alive(self.sign):
            self.sign.hide()
            self.sign.deleteLater()
        self.came_back.emit()               # what lies over the picture goes first
        if _alive(getattr(page, 'video', None)):
            page.video.hide()
            page._restore_studio_video()
            for editor in self._editors():
                editor.lent = False
            page.video_compositor.set_interaction_enabled(self._handles)
            if page.project is not None:
                project_canvas.refresh(page)
                page._sync_video_empty_state()
                page.video_compositor.set_selected_clip(page.timeline.selected_video_clip_id)
                page._sync_canvas_selection()
                if getattr(page, '_redaction', None) is not None:
                    page._redaction.refresh(sync=False)
                if getattr(page, 'canvas_guides', None) is not None:
                    page.canvas_guides._sync_geometry()
                self._masks()

    def _editors(self) -> list:
        """What a person works with on the workbench's picture. Here the picture is looked at: a press on it is a ring, and a
        mosaic must not move under it."""
        page = self.page
        found = page.position_overlay, getattr(getattr(page, '_redaction', None), 'canvas', None), getattr(page, 'canvas_guides', None)
        return [editor for editor in found if _alive(editor)]

    def _masks(self) -> None:
        """The outlines and tools of the mask page go from the picture, or come back; what is cut out stays in it."""
        masks = getattr(self.page.video, 'object_masks', None)
        if masks is not None:
            masks.defer_paint()


class _BeforeJob(DialogWorker):
    ready = Signal(object, str)             # QImage or None, why not

    def __init__(self, project, ids, at_ms, width, owner):
        super().__init__(owner)
        self.project, self.ids, self.at_ms, self.width = project, ids, at_ms, width

    def run(self):
        from ..exports.timeline_stills import stills
        from ..timeline.edit_ledger_commands import withdraw_command
        try:
            command, result = withdraw_command(self.project, self.ids, force=True)
            if command is None:
                self.ready.emit(None, str(result['kept'][0][1]) if result['kept'] else '')
                return
            if self.isInterruptionRequested():
                return
            command.redo()
            drawn = stills(self.project, [self.at_ms], width=self.width, captions=True, cancelled=self.isInterruptionRequested)
            self.ready.emit(drawn[0].image, '')
        except InterruptedError:
            pass
        except Exception as error:  # noqa: BLE001 - said on the picture
            self.ready.emit(None, str(error))


class Before(QObject):
    """The picture of a moment without its edits: ``want`` it when the pointer comes to the button or it is pressed. Not at
    every stop: on a long film the copy and the drawing hold up the window for a quarter of a second. One is drawn at a time,
    and only the last one asked for is kept."""

    changed = Signal()
    AGAIN_MS = 220                          # an edit is being written: look again after this

    def __init__(self, page, owner):
        super().__init__(owner)
        self.page, self.owner = page, owner
        self.key, self.image, self.why, self._job, self._leaving = None, None, '', None, None
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.setInterval(self.AGAIN_MS)
        self._again.timeout.connect(self._draw)

    @property
    def drawing(self) -> bool:
        return self.key is not None and self.image is None and not self.why

    def want(self, ids, at_ms, width):
        """``ids``: the edits to leave out; none lets go of the picture."""
        key = (tuple(ids), int(at_ms), self.page.undo_stack.index(), id(self.page.project), int(width)) if ids else None
        if key != self.key:
            self.stop()
            self.key = key
        if self.drawing and self._job is None:
            self._draw()

    def _draw(self):
        from ..projects.project_snapshot import document_snapshot
        if not self.drawing or self._job is not None or self._leaving is not None:
            return
        try:
            copy = document_snapshot(self.page.project)
        except RuntimeError:                # an edit is being written
            self._again.start()
            return
        ids, at_ms, _index, _project, width = self.key
        self._job = job = _BeforeJob(copy, ids, at_ms, width, self.owner)
        job.connect_ui(job.ready, lambda image, why: self._drawn(job, image, why))
        job.start()

    def _drawn(self, job, image, why):
        if job is self._job:
            self._job, self.image, self.why = None, image, why if image is None else ''
            if image is None and not why:
                self.why = tr('这里没有可以比的')
            self.changed.emit()

    def _left(self, job):
        """One nobody wants any more has ended: the next may begin."""
        if job is self._leaving:
            self._leaving = None
            self._draw()

    def stop(self):
        self._again.stop()
        job = self._job
        self.key, self.image, self.why, self._job = None, None, '', None
        if job is not None:
            job.retire()
            self._leaving = job             # asked for its end first: it may end before the next line
            job.finished.connect(lambda: self._left(job), Qt.ConnectionType.QueuedConnection)
            if not job.isRunning():
                self._leaving = None
