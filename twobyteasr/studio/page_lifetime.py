"""Release a retired Studio's Python view links after both owners have finished.

Qt owns the widgets, but it does not clear the Python attributes of an invalid
wrapper. In particular the page, the inspector tools and their bound callbacks
form cycles. Waiting for a full collection keeps native resources in those
cycles across many successive windows.
"""
from __future__ import annotations

from types import FunctionType, MethodType
from weakref import ref

from PySide6.QtCore import QCoreApplication, QObject, QTimer
from shiboken6 import isValid


def _points_back(value, retired, depth=1):
    """A direct link or a UI callback closed over a retired owner."""
    if id(value) in retired:
        return True
    if type(value) is MethodType:
        return id(value.__self__) in retired
    if type(value) is not FunctionType:
        return False
    if any(id(v) in retired for v in value.__defaults__ or ()):
        return True
    if any(id(v) in retired for v in (value.__kwdefaults__ or {}).values()):
        return True
    for cell in value.__closure__ or ():
        try:
            captured = cell.cell_contents
        except ValueError:  # a free variable that was never assigned
            continue
        if id(captured) in retired or (depth and _points_back(captured, retired, depth - 1)):
            return True
    return False


def _release_view(page, widgets):
    # The native page and cleanup thread have already finished here. Its
    # standalone teardown guard would otherwise retain the dead page until GC.
    vars(page).pop('_history_page_lifetime', None)
    # An interrupted warm-up may own an unfinished branch, never an edit.
    vars(page).pop('_artwork_steps', None)
    # Only private adapters created for this page. Other views, the document,
    # the undo history and background jobs are not ours to dismantle.
    for helper in (page.project_controller, page.cue_controller, page.style_controller,
                   getattr(page.style_controller, '_motion_workflow', None),
                   page.video_motion_list.gestures, page.layer_cards.editor,
                   getattr(vars(page).get('shape_card'), 'editor', None), page.video_pixel_position,
                   page.video_key_preview, page.editor_shuttle):
        if getattr(helper, 'page', None) is page:
            helper.page = None
    page._interaction_runtime_audit.owner = None
    page._command_callbacks = {}
    page.canvas_guides._owners = []
    page.panel_layout.drag._headers = {}
    page.timeline.waveform_timing = None
    page.timeline.waveform_caches = {}
    page.source_monitor._control_steps = None
    page.ai_actions_page._status_rows = []
    page.style_controller._control_baseline = None
    page.style_controller._edit_draft = None

    # The session, ruler and rough-cut panel can each keep the closed
    # document (and its exited worker's process handle) independently.
    document = page.session.project
    page.session.project = page.session.runtime = None

    # Release Python references to this dead page and its resource owners only.
    # Never edit closures themselves or walk the process-wide object graph.
    retired = {id(o) for o in (
        page, page.video, page.timeline, page.audio_engine, page.timeline._thumbnails,
        page.source_monitor.wave_cache, page.source_monitor.resolver,
        page.panel_layout, page.canvas_guides, page.video_compositor,
        getattr(getattr(page.paint_card, 'editor', None), 'clone', None),
        getattr(page.video_compositor, 'mask_editor', None),
        getattr(page, '_caption_scene', None), page.source_monitor, page.media_pool_panel,
        getattr(page, '_caption_ownership', None), page._project_heap, page._playback_gc_budget,
        getattr(page, '_persistence_queue', None), getattr(page, '_cue_timing_preview', None),
    ) if o is not None and not isValid(o)}
    if document is not None:
        retired.add(id(document))
    for weak in widgets:
        widget = weak()
        if widget is None or isValid(widget):
            continue
        attributes = vars(widget)
        for name, value in tuple(attributes.items()):
            if _points_back(value, retired) or (type(value) is QTimer and not isValid(value)):
                attributes[name] = None


class PageRetirement:
    """One-shot rendezvous for QObject destruction and the close-cleanup thread."""

    def __init__(self, page):
        self.app = QCoreApplication.instance()
        self.page = ref(page)
        self.window = ref(page.window())
        self.widgets = [self.page] + [ref(obj) for obj in page.findChildren(QObject)
                                      if type(obj).__module__.startswith('twobyteasr.')]
        # On Windows the floating hint is parented to the main window.
        drop = getattr(page, 'canvas_file_drop', None)
        if drop is not None and drop.hint.floating:
            self.widgets.append(ref(drop.hint))
            page.destroyed.connect(drop.hint.deleteLater)
        self.gone = self.done = False
        # PySide stores a bound receiver weakly. Keep this small barrier alive
        # until destruction, even if cleanup already returned.
        page.destroyed.connect(lambda: self._destroyed())

    def _destroyed(self):
        self.gone = True
        if self.done:
            self._queue()

    def cleanup_finished(self):
        self.done = True
        if self.gone:
            self._queue()

    def _queue(self):
        # destroyed is delivered *before* Qt deletes the children. Always
        # cross an event-loop boundary and finish on the application's thread.
        if isValid(self.app):
            QTimer.singleShot(0, self.app, lambda: self._finish())

    def _finish(self):
        page = self.page()
        if not self.widgets or page is None or isValid(page):
            return
        widgets, self.widgets = self.widgets, ()
        window = self.window()
        if window is not None:
            if vars(window).get('_studio_page_instance') is page:
                window._studio_page_instance = None
            loading = vars(window).get('_studio_loading_session')
            if loading is not None and vars(loading).get('origin_widget') is page:
                loading.origin_widget = None
        status = page.last_close_profile
        if (status.get('analysis_workers_alive') or status.get('caption_threads_alive')
                or status.get('waveform_threads_alive') or status.get('advanced_thread_alive')
                or not status.get('audio_idle', True) or status.get('mpv_status')):
            return
        _release_view(page, widgets)
