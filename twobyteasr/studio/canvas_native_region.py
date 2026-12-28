"""The player's native window: which controller owns it, its visible region and presentation blocks.

Part of ``MpvCanvas`` (see ``studio_video_canvas.py``).
"""

from __future__ import annotations

import sys
from contextlib import contextmanager

from PySide6.QtCore import QRect, QThread, QTimer
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QApplication


class _ChildWindowApi:
    """The few user32 calls that size mpv's child window (typed for 64-bit handles)."""

    SIZE_ONLY_ASYNC = 0x0002 | 0x0004 | 0x0010 | 0x0200 | 0x4000  # NOMOVE NOZORDER NOACTIVATE NOOWNERZORDER ASYNCWINDOWPOS

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self._ctypes, self._w = ctypes, wintypes
        user = self.user = ctypes.WinDLL('user32', use_last_error=True)
        user.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        user.FindWindowExW.restype = wintypes.HWND
        user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user.GetClientRect.restype = wintypes.BOOL
        user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user.SetWindowPos.restype = wintypes.BOOL

    def find(self, parent: int) -> int:
        return int(self.user.FindWindowExW(parent, None, 'mpv', None) or 0)

    def client_size(self, hwnd: int) -> tuple[int, int]:
        box = self._w.RECT()
        if not self.user.GetClientRect(hwnd, self._ctypes.byref(box)):
            return (0, 0)
        return (box.right - box.left, box.bottom - box.top)

    def resize_async(self, hwnd: int, width: int, height: int) -> bool:
        return bool(self.user.SetWindowPos(hwnd, None, 0, 0, int(width), int(height), self.SIZE_ONLY_ASYNC))


_CHILD_WINDOW_API = None


def _child_window_api():
    global _CHILD_WINDOW_API
    if _CHILD_WINDOW_API is None:
        _CHILD_WINDOW_API = _ChildWindowApi()
    return _CHILD_WINDOW_API


class CanvasNativeRegionMixin:
    @property
    def controller(self):
        return getattr(self, '_controller', None)

    def _replace_native_region_gate(self):
        from .native_video_region import NativeVideoRegionGate
        previous = getattr(self, '_native_region_gate', None)
        if previous is not None:
            previous.close()
            try:
                self.destroyed.disconnect(previous.close)
            except (RuntimeError, TypeError):
                pass
        self._native_region_gate = NativeVideoRegionGate(previous.api if previous is not None else None)
        self.destroyed.connect(self._native_region_gate.close)
        self._native_region_token = None
        self._native_region_result = None

    @controller.setter
    def controller(self, value):
        previous = getattr(self, '_controller', None)
        self._controller = value
        if value is not None and previous is not value:
            self._presentation_retired = False
        gate = getattr(self, '_native_region_gate', None)
        if previous is not value and gate is not None:
            self._native_region_timer.stop()
            if gate.closed and value is not None:
                # close_player also serves reusable source-monitor canvases.
                # A new controller gets a fresh owner; an old gate stays retired.
                self._replace_native_region_gate()
            else:
                gate.reset()
            self._native_region_token = None
            self._native_region_result = None
            self._request_native_region_sync()
        elif previous is not value and hasattr(self, '_presentation_block_reasons'):
            # A reusable Qt-only canvas has no native gate to recreate, but
            # its new controller still owns the pending parent-mask intent.
            self._request_native_region_sync()

    @contextmanager
    def defer_presentation_changes(self):
        """Commit final region ownership after a page transition has painted.

        Navigation generations, pause/cancel and reason membership still
        change immediately. Only native/parent regions wait for the outer exit.
        """
        from shiboken6 import isValid
        from ..design.widget_teardown import thread_of
        if not isValid(self):
            raise RuntimeError('video presentation owner was destroyed')
        if QThread.currentThread() != thread_of(self):
            raise RuntimeError('video presentation ownership must change on the GUI thread')
        self._presentation_defer_depth += 1
        try:
            yield self
        finally:
            self._presentation_defer_depth -= 1
            if self._presentation_defer_depth == 0:
                pending = self._presentation_defer_pending
                self._presentation_defer_pending = False
                # Do not call thread(), winId(), mask(), or a retired native
                # timer on a QObject that was deleted inside the scope.
                if pending and not self._presentation_retired and isValid(self):
                    if QThread.currentThread() != thread_of(self):
                        raise RuntimeError('video presentation commit must run on the GUI thread')
                    self._request_native_region_sync(recheck=True)

    def _defer_native_presentation_sync(self):
        if getattr(self, '_presentation_retired', False):
            return True
        if getattr(self, '_presentation_defer_depth', 0):
            self._presentation_defer_pending = True
            return True
        return False

    def _retire_native_presentation(self):
        self._presentation_retired = True
        self._presentation_defer_pending = False
        native_timer = getattr(self, '_native_region_timer', None)
        if native_timer is not None:
            native_timer.stop()
        native_gate = getattr(self, '_native_region_gate', None)
        if native_gate is not None:
            native_gate.close()
        self._native_region_token = self._native_region_result = None

    def _sync_parent_presentation_mask(self):
        if self._defer_native_presentation_sync():
            return
        gate = getattr(self, '_native_region_gate', None)
        taken = False
        if self.presentation_blocked and gate is not None:
            hwnd = int(self.internalWinId() or 0)
            taken = gate.owns_empty(self.controller, hwnd if hwnd == self._embed_hwnd else 0)
        fallback = self.presentation_blocked and not taken
        if fallback == self._presentation_parent_mask_active:
            return
        self._presentation_parent_mask_active = fallback
        if fallback:
            self._presentation_saved_mask = QRegion(self.mask())
            self.setMask(QRegion(QRect(-2, -2, 1, 1)))
        else:
            saved, self._presentation_saved_mask = self._presentation_saved_mask, None
            if saved is None or saved.isEmpty():
                self.clearMask()
            else:
                self.setMask(saved)

    def _request_native_region_sync(self, *, recheck=False):
        if self._defer_native_presentation_sync():
            return
        gate = getattr(self, '_native_region_gate', None)
        if gate is None or gate.closed:
            self._native_region_result = None
            self._sync_parent_presentation_mask()
            return
        controller = self.controller
        process = getattr(controller, '_process', None)
        # This is a read of an existing HWND, never winId()/native promotion.
        hwnd = int(self.internalWinId() or 0)
        host = hwnd if hwnd == self._embed_hwnd else 0
        token = (id(controller), id(process), getattr(process, 'pid', None), host, self.presentation_blocked)
        if not recheck and token == self._native_region_token:
            self._sync_parent_presentation_mask()
            return
        self._native_region_token = token
        self._native_region_result = None
        self._native_region_attempts = 0
        self._native_region_timer.stop()
        self._sync_native_region()

    def _sync_native_region(self):
        if self._defer_native_presentation_sync():
            from shiboken6 import isValid
            if isValid(self) and isValid(self._native_region_timer):
                self._native_region_timer.stop()
            return
        gate = self._native_region_gate
        if gate is None or gate.closed:
            self._native_region_timer.stop()
            self._native_region_result = None
            self._sync_parent_presentation_mask()
            return
        self._native_region_attempts += 1
        hwnd = int(self.internalWinId() or 0)
        result = gate.sync(self.controller, hwnd if hwnd == self._embed_hwnd else 0,
                           self.presentation_blocked)
        retry = result['retry'] and self._native_region_attempts < 120
        if retry:
            self._native_region_timer.start()
        else:
            self._native_region_timer.stop()
        if result['retry'] and not retry:
            result = dict(result, status='binding_timeout', retry=False)
        # Synchronize the child first: a successful retained binding never
        # acquires and immediately removes a temporary parent mask.
        self._sync_parent_presentation_mask()
        result = dict(result, empty_verified=gate.empty_verified,
                      parent_fallback=self._presentation_parent_mask_active)
        if result != self._native_region_result:
            self._native_region_result = result
            from ..diagnostics.event_log import emit
            emit('preview.native_region_gate', module='video_canvas',
                 reasons=sorted(self._presentation_block_reasons), attempts=self._native_region_attempts, **result)

    def _follow_native_child_size(self) -> bool:
        """Give mpv's child window the surface's new size in the same turn (2026-12-08).

        User: while a divider was dragged the picture stayed behind at its old size and place,
        and the uncovered part of the surface showed old pixels. mpv learns the new size of its
        parent from its own process (a window-event hook handled on its window thread) and
        resizes its child there, so a busy player lagged: in a real window the child missed the
        surface for whole drags, up to more than a second while playing. Qt hands the size over
        itself, right after resizing the surface. SWP_ASYNCWINDOWPOS posts the request to the
        player's thread, so a busy or hung player never blocks this GUI thread. True when a
        resize was requested."""
        if sys.platform != 'win32' or QApplication.platformName() != 'windows':
            return False
        hwnd = int(self.internalWinId() or 0)
        if not hwnd or hwnd != getattr(self, '_embed_hwnd', 0) or self.controller is None:
            return False
        CanvasNativeRegionMixin._replace_full_picture(self)
        api = _child_window_api()
        child = api.find(hwnd)
        if not child:
            return False
        width, height = api.client_size(hwnd)
        if width <= 0 or height <= 0 or api.client_size(child) == (width, height):
            return False
        return api.resize_async(child, width, height)

    def _replace_full_picture(self) -> bool:
        """Put the last composed picture at the surface's new size at once (2026-12-10).

        User: while a divider moved, the video showed overlapping copies of the picture (a 3D
        layer, the main picture, a standee). With layers or a look the whole picture is one
        raster that mpv shows over its own video, placed in mpv's window in window pixels. mpv's
        window takes the new size at once; the raster drawn for that size arrives 50-110 ms later
        (drawn, written, sent), and in between mpv drew its own video at the new size under the
        raster of the old size. The raster already queued for the old size goes to mpv again,
        scaled to the new place, through the same publisher (no drawing; the new one replaces it).
        True when it was queued."""
        overlay = int(getattr(self, 'VIDEO_OVERLAY_ID', 0))
        if overlay not in getattr(self, '_active_compositor_overlays', ()):
            return False
        mailbox = getattr(self, '_video_fast_queue', None)
        item = (getattr(mailbox, 'latest', None) or {}).get(overlay)
        if item is None:
            return False
        epoch, slot, image, rect, context = item
        if not (context.get("full_picture") or context.get("caller") == "video_compositor"):
            return False  # a placed overlay is not the entire video viewport
        if (epoch != getattr(self, '_video_overlay_epoch', None) or image is None or image.isNull()
                or rect.width() <= 0 or rect.height() <= 0):
            return False
        ratio = max(1.0, float(self.devicePixelRatioF()))
        width, height = self.width() * ratio, self.height() * ratio
        aspect = rect.width() / rect.height()
        fitted_w = min(width, height * aspect)
        fitted_h = fitted_w / aspect
        target = QRect(round((width - fitted_w) / 2), round((height - fitted_h) / 2),
                       max(1, round(fitted_w)), max(1, round(fitted_h)))
        if all(abs(new - old) <= 1 for new, old in zip(target.getRect(), rect.getRect())):
            return False
        mailbox.put((epoch, slot, image, target, dict(context, replaced_for_size=True)))
        return True

    def _paint_surface_now(self) -> bool:
        """Fill the grown surface with its own colour before the layout pass paints (2026-12-08).

        Until then the new area showed old pixels (see video_viewport.paint_native_background_now);
        mpv's window is a child and stays clipped out. The colour is what the style sheet paints,
        read once per style change."""
        if sys.platform != 'win32' or not self.isVisible():
            return False
        from .video_viewport import paint_native_background_now, styled_background_rgb
        cached = self.__dict__.get('_surface_rgb_cache')
        if cached is None:
            cached = self._surface_rgb_cache = (styled_background_rgb(self),)
        return paint_native_background_now(self, cached[0])

    def changeEvent(self, event):
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.__dict__.pop('_surface_rgb_cache', None)
        super().changeEvent(event)

    def _repaint_vacated(self, old: QRect) -> None:
        """Repaint where this native video window was (2026-11-23).

        User: after opening or closing a side panel, leftover video stayed in the gap. Studio
        fits this window to the letterboxed picture, so a panel toggle moves and resizes it. mpv
        draws from another process; the pixels it left where the window used to be are not in
        Qt's dirty region (nothing Qt drew there changed), so Qt never painted over them and a
        small stale frame stayed on screen (a Qt update() alone did not clear it on the real
        desktop). Sometimes the stale frame sat inside the window's new rectangle, in the video
        window itself, at its old size in the corner. Windows is asked to redraw: the window's
        own pixels at once, and the video window too once mpv has followed the new size."""
        parent = self.parentWidget()
        if parent is None or not old.isValid() or old == self.geometry():
            return
        area = old.adjusted(-1, -1, 1, 1)
        parent.update(area)
        if sys.platform != 'win32' or QApplication.platformName() != 'windows':
            return
        from . import splitter_drag
        if splitter_drag.active():
            # 2026-12-08: while a divider is dragged the host fills its own background at once
            # (VideoViewportHost.resizeEvent), so the synchronous redraw here only painted the
            # same area twice: 4-11 ms of every step. All the passes run once when it rests.
            held = self.__dict__.get('_vacated_while_dragging')
            self._vacated_while_dragging = (parent, area if held is None or held[0] is not parent
                                            else held[1].united(area))
            splitter_drag.defer(('vacated', id(self)),
                                lambda: CanvasNativeRegionMixin._repaint_vacated_after_drag(self))
            CanvasNativeRegionMixin._ask_paused_redraw(self)
            return
        pending = self.__dict__.setdefault('_vacated_window_redraws', {})

        def redraw(key, children: bool):
            region = pending.pop(key)
            from shiboken6 import isValid
            if not isValid(parent):
                return
            window = parent.window()
            if not window.isVisible():
                return
            import ctypes
            from ctypes import wintypes
            ratio = window.devicePixelRatioF() or 1.0
            box = region.united(self.geometry()) if children and self.parentWidget() is parent else region
            corner = parent.mapTo(window, box.topLeft())
            rect = wintypes.RECT(int(corner.x() * ratio), int(corner.y() * ratio),
                                 int((corner.x() + box.width()) * ratio) + 1, int((corner.y() + box.height()) * ratio) + 1)
            # Invalidate and erase in both passes. Clear vacated pixels in
            # the Qt window now, but let Windows deliver paint to the mpv
            # child normally. UPDATENOW with ALLCHILDREN waits on the other
            # process and blocks input during resize.
            flags = 0x0005 | (0x0080 if children else 0x0140)
            ctypes.windll.user32.RedrawWindow(wintypes.HWND(int(window.winId())), ctypes.byref(rect), None, flags)
        # mpv follows the new size from its own process, sometimes well after this frame (under
        # a panel motion's cover later still), so this repeats until it has surely caught up.
        for delay, children in ((0, False), (150, False), (400, True), (900, True)):
            key = parent, delay
            if key in pending:
                pending[key] = pending[key].united(area)
                continue
            pending[key] = area
            QTimer.singleShot(delay, self, lambda key=key, children=children: redraw(key, children))
        CanvasNativeRegionMixin._ask_paused_redraw(self)   # unbound: also used on plain widgets

    def _repaint_vacated_after_drag(self) -> None:
        held = self.__dict__.pop('_vacated_while_dragging', None)
        if held is not None and held[0] is self.parentWidget():
            CanvasNativeRegionMixin._repaint_vacated(self, held[1])

    def _ask_paused_redraw(self) -> None:
        # A paused picture is not drawn again at the new size by itself (it stayed a crop of the
        # old frame): ask once, after the moves of one layout change have settled.
        timer = self.__dict__.get('_redraw_timer')
        if timer is None:
            timer = self._redraw_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(120)
            timer.timeout.connect(self._redraw_paused_picture)
        timer.start()

    def _redraw_paused_picture(self, again: bool = True) -> None:
        controller = self.controller
        if controller is None or not self._paused or not getattr(controller, 'running', False):
            return
        redraw = getattr(controller, 'redraw', None)
        if callable(redraw):
            try:
                redraw()
            except Exception:
                return                         # a busy or exiting player: the next frame draws it
        if again:                              # mpv may not have taken the new size yet: once more
            QTimer.singleShot(450, self, lambda: self._redraw_paused_picture(False))

    @property
    def presentation_blocked(self) -> bool:
        return bool(self._presentation_block_reasons)

    def set_presentation_blocked(self, reason: str, blocked: bool) -> None:
        """Clip the retained video surface without suspending frame preparation.

        Use the verified actual mpv child region on Windows. Keep the parent
        mask as a fallback until that live child has accepted NULLREGION, and
        on unsupported/error/retired bindings. Other backends retain the Qt gate.
        An empty QRegion would REMOVE the mask; the nonempty region below lies
        wholly outside the client area. No player/window is recreated, hidden,
        reparented or paused by this presentation gate.

        Each GUI owner releases only its own reason. The original mask is
        restored after the final owner releases, including a loading/navigation
        handoff where one reason clears while the other still holds the gate.
        """
        from ..design.widget_teardown import thread_of
        if QThread.currentThread() != thread_of(self):
            raise RuntimeError('video presentation ownership must change on the GUI thread')
        reason = str(reason).strip()
        if not reason:
            raise ValueError('a presentation owner reason is required')
        reasons = self._presentation_block_reasons
        if bool(blocked) == (reason in reasons):
            status = (self._native_region_result or {}).get('status')
            self._request_native_region_sync(recheck=status in {'error', 'binding_timeout', 'retired_child'}
                or (status == 'blocked' and not getattr(self._native_region_gate, 'empty_verified', False)))
            return
        if blocked:
            reasons.add(reason)
        else:
            reasons.discard(reason)
        is_blocked = bool(reasons)
        self._request_native_region_sync(recheck=True)
        from ..diagnostics.event_log import emit
        emit('preview.presentation_gate', module='video_canvas', blocked=is_blocked,
             reasons=sorted(reasons), changed_owner=reason,
             deferred=bool(self._presentation_defer_depth),
             mask_bounds=list(self.mask().boundingRect().getRect()),
             hwnd=getattr(self, '_embed_hwnd', 0), parent_fallback=self._presentation_parent_mask_active,
             method='native_child_with_parent_fallback' if self._native_region_gate is not None else 'retained_canvas_region')

    def set_navigation_visible(self, visible: bool) -> None:
        """Suspend an inactive editor while retaining its single controller.

        The presentation mask also fences native child pixels. This method
        retains the existing playback intent and polling policy, including the
        source monitor and the in-page Library switch.
        """
        if getattr(self,'_closing',False):return
        visible = bool(visible)
        self.set_presentation_blocked('navigation', not visible)
        if visible == self._navigation_visible:
            return
        self._submitted_load_position = None
        self._navigation_visible = visible
        self._navigation_generation += 1
        if not visible:
            self._navigation_timers = [timer for timer in (self._timer, self._sync_timer) if timer.isActive()]
            self.set_paused(True)
            self._startup_play_requested = False
            self._buffered_play_pending = False
            self._buffered_play_timer.stop()
            for timer in (self._timer, self._sync_timer):
                timer.stop()
        else:
            timers = getattr(self, '_navigation_timers', None)
            self._navigation_timers = None
            if self._media_attached or self._clock_only:
                for timer in timers or ():
                    timer.start()
                self._defer_media_callback(0, self._emit_initial_video_size, source='surface_resume')
        from ..diagnostics.event_log import emit
        parent = self.parentWidget()
        emit('preview.surface_visibility', module='video_canvas', active=visible, visible=self.isVisible(),
             object_id=id(self), parent_id=id(parent) if parent else None,
             hwnd=self._embed_hwnd, navigation_generation=self._navigation_generation,
             load_generation=getattr(self, '_load_generation', 0), paused=self._paused,
             geometry=list(self.geometry().getRect()))
