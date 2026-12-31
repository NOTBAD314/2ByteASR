"""Take the managed captions back once the user pauses (projects/caption_reclaim)."""
from __future__ import annotations

import time
from threading import Thread
from weakref import ref

from PySide6.QtCore import QObject, QTimer, Signal

from ..projects import caption_reclaim
from ..projects.document_read import read_cues, root_of

REST_MS = 900
LONGEST_REST_MS = 60_000
THRASH_SECONDS, THRASH_LIMIT = 20, 4


class CaptionOwnership(QObject):
    """One per Studio page. A failed attempt waits twice as long before the next."""
    retired = Signal()
    prepared = Signal(object, object)

    def __init__(self, page):
        super().__init__(page)
        self.page, self.rest = page, REST_MS
        self.working = self.owner = None
        self.taken_at, self.quick_losses = 0., 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._start)
        self.retired.connect(self._lost)
        self.prepared.connect(self._take)

    def bind(self, project):
        self.timer.stop()
        self.quick_losses, self.taken_at = 0, 0.
        if self.owner is not None:
            self.owner.on_retire = None
        owner = self.owner = vars(project).get('_formal_owner') if project is not None else None
        if owner is None:
            return
        target = ref(self)

        def lost():
            live = target()
            if live is not None:
                try:
                    live.retired.emit()         # any thread may have borrowed the captions
                except RuntimeError:
                    pass                        # the page is gone
        owner.on_retire = lost
        if owner.legacy:
            self._lost()

    def edited(self, _delta=None):
        """An edit of the ordinary document: wait for the next pause."""
        self.rest = REST_MS
        if self.timer.isActive() or self._legacy():
            self.timer.start(self.rest)

    def _legacy(self):
        project = self.page.project
        owner = vars(project).get('_formal_owner') if project is not None else None
        return owner is not None and owner.legacy and owner.studio_bound

    def _lost(self):
        if self.taken_at and time.monotonic()-self.taken_at < THRASH_SECONDS:
            self.quick_losses += 1
        if self.quick_losses < THRASH_LIMIT and self._legacy():
            self.rest = REST_MS
            self.timer.start(self.rest)

    def _busy(self):
        page = self.page
        return (any(getattr(page, name, None) for name in ('_caption_draft', '_canvas_editor', '_caption_split_session',
                                                           '_text_input_in_progress', '_style_application_busy', '_presentation_hidden'))
                or getattr(getattr(page, '_cue_timing_preview', None), 'active', False)
                or bool(getattr(page.timeline, '_timing_preview', None))
                or getattr(getattr(page, 'position_overlay', None), '_dragging', False))

    def _later(self):
        self.rest = min(LONGEST_REST_MS, self.rest*2)
        self.timer.start(self.rest)

    def _start(self):
        page, project = self.page, self.page.project
        if project is None or getattr(page, '_close_requested', False) or not self._legacy():
            return
        if self._busy():
            # Typing or a drag ends when the user ends it. Waiting twice as long each time
            # left the slow path on for up to a minute after the last key (2026-12-23).
            self.timer.start(REST_MS)
            return
        if self.working is not None or page._revision_store is None or not caption_reclaim.wanted(project):
            self._later()
            return
        revision = page.session.runtime.revision
        self.working = project

        def run():
            result = caption_reclaim.prepare(project, revision)
            try:
                self.prepared.emit(project, result)
            except RuntimeError:
                pass
        Thread(target=run, name='caption-reclaim', daemon=True).start()

    def _take(self, project, result):
        self.working = None
        page = self.page
        if project is not page.project or getattr(page, '_close_requested', False) or not self._legacy():
            return
        outcome = 'unsupported' if result is None else 'busy' if self._busy() else None
        started = time.perf_counter()
        if outcome is None:
            outcome = caption_reclaim.take(project, result, page._revision_store,
                                           lambda runtime: self._rebind(runtime, result.same_order))
        owner = vars(project)['_formal_owner']
        page._studio_trace('CAPTIONS_TAKEN_BACK', outcome=outcome, held=len(owner.watched),
                           ms=round((time.perf_counter()-started)*1000, 1))
        if outcome == 'taken':
            self.taken_at = time.monotonic()
            Thread(target=caption_reclaim.discard, args=(result,), name='caption-discard', daemon=True).start()
        else:
            self._later()

    def _rebind(self, runtime, same_order):
        """The same captions in a new container: no row moves, so no view is reset."""
        page, model = self.page, self.page.cue_model
        page.session._cue_lookup = runtime.read_by_id
        page._cue_jump_order, page._cue_jump_cache_key = read_cues(page.project), None
        if model.project is page.project:
            if same_order or root_of(page.project) is None:
                model._rebuild_rows()
            else:
                model.refresh()
        page.timeline._visible_cue_window_key = None
        if not page.timeline.publish_caption_view(runtime):
            page.timeline.refresh_media_graph(runtime=runtime)
        page._cue_summary_pending = True
