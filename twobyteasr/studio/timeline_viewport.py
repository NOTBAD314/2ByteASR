"""Timeline viewport: scrollbars, the visible window and following the playhead.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from time import perf_counter
from PySide6.QtWidgets import QWidget


class TimelineViewportMixin:
    def _sync_scrollbars(self) -> None:
        duration = self._duration_ms()
        maximum = self._scroll_maximum()
        minimum = self._scroll_minimum()
        self.visible_start_ms = min(maximum, max(minimum, self.visible_start_ms))
        self.horizontal_scrollbar.blockSignals(True)
        self.horizontal_scrollbar.setRange(minimum, maximum)
        self.horizontal_scrollbar.setPageStep(min(duration, self.visible_duration_ms))
        self.horizontal_scrollbar.setSingleStep(max(50, self.visible_duration_ms // 20))
        self.horizontal_scrollbar.setValue(min(maximum, self.visible_start_ms))
        self.horizontal_scrollbar.setVisible(maximum > minimum)
        self.horizontal_scrollbar.blockSignals(False)
        self._announce_view(duration)

        # A published edit updates the horizontal view immediately. The pending
        # layout already sizes the vertical tracks before their next paint.
        if getattr(self, '_caption_layout_pending', False):
            return
        previous_cache = self.__dict__.get('_paint_geometry_cache')
        if previous_cache is None:
            self._paint_geometry_cache = {}
        try:
            track_height = self._subtitle_content_height()
            viewport_height = round(self._track_viewport().height())
        finally:
            self._paint_geometry_cache = previous_cache
        track_maximum = max(0, track_height - viewport_height)
        self.vertical_scrollbar.setRange(0, track_maximum)
        self.vertical_scrollbar.setPageStep(max(1, viewport_height))
        # 2026-09-19 P1：无纵向溢出（单轨）时滚动条也保持可见。2026-12-10:
        # the track-height grips no longer live in this column (lane edges and
        # the 轨道高度 button do it); the column keeps its place.
        self.vertical_scrollbar.setVisible(True)
        scrollbar_height = self.horizontal_scrollbar.sizeHint().height()
        scrollbar_width = self.vertical_scrollbar.sizeHint().width()
        self.horizontal_scrollbar.setGeometry(
            self.TRACK_HEADER_WIDTH,
            self.height() - scrollbar_height,
            max(0, self.width() - self.TRACK_HEADER_WIDTH - scrollbar_width),
            scrollbar_height,
        )
        self.vertical_scrollbar.setGeometry(
            self.width() - scrollbar_width,
            self.RULER_HEIGHT,
            scrollbar_width,
            max(0, viewport_height),
        )

    def _horizontal_scrolled(self, value: int) -> None:
        self.hold_manual_view()
        self.visible_start_ms = int(value)
        self._sync_scrollbars()
        self._refresh_pointer_feedback()
        self._update_view_moved(False)

    def _announce_view(self, duration):
        view=(duration,self.visible_start_ms,self.visible_duration_ms,self.width(),self.vertical_scrollbar.width())
        if view!=getattr(self,'_announced_view',None):
            self._announced_view=view
            self.view_changed.emit()

    def set_visible_window(self, start_ms: int, duration_ms: int) -> None:
        self._locate_follow_center = False
        duration = self._duration_ms()
        visible_duration = min(max(1000, int(duration_ms)), max(18_000_000, duration * 2))
        maximum = self._scroll_maximum(visible_duration)
        visible_start = min(maximum, max(self._scroll_minimum(visible_duration), int(start_ms)))
        zoomed = visible_duration != self.visible_duration_ms
        changed = zoomed or visible_start != self.visible_start_ms
        self.visible_duration_ms = visible_duration
        self.visible_start_ms = visible_start
        self._view_mode = 'manual'
        self._sync_scrollbars()
        if changed:
            if self._clip_drag and self._clip_drag.get('pointer') is not None:
                self._update_clip_drag(self._clip_drag['pointer'], self._clip_drag['modifiers'])
            self._refresh_pointer_feedback()
            # 2026-12-07: a pan at the same zoom scrolls the static picture.
            self._update_view_moved(zoomed)

    def reveal_playhead(self, milliseconds: int, *, force: bool = False) -> bool:
        if not force and (self._viewport_manipulated() or getattr(self, '_manual_view_hold', False)):
            return False
        left = self.visible_start_ms
        right = left + self.visible_duration_ms
        # 2026-09-02 修复（倍速跳变风暴）：旧参数把跳变后的播头放在窗口 72%
        # 处，而触发阈值是 76%——只剩 4% 余量，4x/缩放窗口下每零点几秒就
        # 跳一次（真机实测 10s 内 35 次视窗跳变=「一跳一跳的闪烁」）。
        # 阈值后移到 85%、落位 30%，跳一次留 55% 窗口的跑道。
        threshold = left + round(self.visible_duration_ms * 0.85)
        if not force and left <= milliseconds <= threshold:
            return False
        target = milliseconds - round(self.visible_duration_ms * (0.18 if milliseconds < left else 0.30))
        self.set_visible_window(target, self.visible_duration_ms)
        return True

    def set_center_playhead_mode(self, enabled):
        self.center_playhead_mode = bool(enabled)
        self._sync_scrollbars()
        self.update()

    def locate_subtitle_start(self, milliseconds):
        """One horizontal transaction over the real drawable content width.

        Time/x conversion reads _content_right() at paint/hit time, so resizing
        or DPI/panel changes do not require a guessed pixel scale. No row,
        vertical scrollbar or document geometry is touched here.
        """
        target = self._bounded_time_ms(milliseconds)
        self._manual_view_hold = True
        self._follow_suspended_until = 0
        left = min(max(0, self._duration_ms() - 15000), max(0, target - 7500))
        self.set_visible_window(left, 15000)
        self._locate_follow_center = True
        if getattr(self, 'center_playhead_mode', False):
            self.center_playhead(target, force=True)

    def center_playhead(self, milliseconds, *, force=False):
        # Ignore a past manual-browse timeout on an explicit navigation, but
        # never change geometry under a live pointer/editor transaction.
        if self._pointer_owns_view():
            return False
        if (self._view_mode == 'fit' and self.visible_start_ms <= 0
                and self.visible_start_ms + self.visible_duration_ms >= self._project_duration_ms):
            return False    # the whole film was asked for and is shown; centring would hide half of it
        if not force and (self._manual_view_hold if hasattr(self, '_manual_view_hold') else False):
            return False
        if not force and perf_counter() < getattr(self, '_follow_suspended_until', 0):
            return False
        if force:
            self._manual_view_hold = False
            self._follow_suspended_until = 0
        return self._follow_scroll(self._bounded_time_ms(milliseconds) - round(self.visible_duration_ms / 2))

    def _pointer_owns_view(self):
        editor = getattr(self, '_inline_editor', None)
        return bool(getattr(self, '_scrub_drag', False) or getattr(self, '_pan_drag', None)
            or self.waveform_timing.gesture is not None
            or getattr(self, '_marquee_origin', None) is not None
            or any(getattr(self, attr, None) for attr in ('_drag', '_clip_drag', '_segment_drag',
                '_track_reorder_drag', '_speaker_reorder_drag', '_track_resize_drag', '_razor_drag', '_merge_drag',
                '_range_drag', '_group_drag', '_transition_drag'))
            or self.puppet_rows is not None and self.puppet_rows.drag is not None
            or self.horizontal_scrollbar.isSliderDown()
            or editor is not None and editor.isVisible())

    def _viewport_manipulated(self) -> bool:
        return self._pointer_owns_view() or perf_counter() < getattr(self, '_follow_suspended_until', 0)

    def page_playhead(self, milliseconds: int) -> bool:
        """Reveal only on overflow, anchored to the actual content left edge."""
        if self._viewport_manipulated() or getattr(self, '_manual_view_hold', False):
            return False
        x = self._time_to_x(milliseconds)
        if self.TRACK_HEADER_WIDTH - .5 <= x < self._content_right():
            return False
        target = max(0, min(int(milliseconds), self._duration_ms()))
        self._page_tail_start_ms = target
        before = self.visible_start_ms
        self.set_visible_window(target, self.visible_duration_ms)
        return self.visible_start_ms != before

    def follow_playing_playhead(self, milliseconds: int) -> bool:
        """播放态连续跟随：播头锚定视口 ~35%，按 tick 微滚视口。

        2026-09-18 III：翻页跟随（85% 阈值/30% 落位）在放大的视口（约
        10-12s 宽）下每 ~6s 跳一页——用户感知为"时间轴每 6 秒才更新一次，
        没有实时跟随"。播放期间视口与播头一起平推（每 tick 一步 tick 步长，
        复用字幕布局、文本及波形缓存）。暂停/seek 仍走 reveal 翻页
        （单次跳转），用户抓取滚动条/平移时不抢回。
        """
        if self._viewport_manipulated():
            return False
        located = getattr(self, '_locate_follow_center', False)
        anchor = round(self.visible_duration_ms * (0.5 if located else 0.35))
        target_left = int(milliseconds) - anchor
        if located:
            target_left = min(max(0,self._duration_ms()-self.visible_duration_ms), max(0,target_left))
        # 0.4% was ~5 pixels on a typical viewport, not a subpixel. It caused
        # seconds of stalled scrolling when zoomed out. Let Qt coalesce paints.
        if target_left == self.visible_start_ms:
            return False
        # Preserve subpixel follow while reusing the overscanned static picture.
        return self._follow_scroll(target_left)

    def _follow_scroll(self, start_ms: int) -> bool:
        """Move the view with playback without invalidating the static picture.

        2026-10-22 (user report, 24-minute bilingual episode at 175%): every
        followed frame went through set_visible_window -> update(), which
        redrew the whole timeline from Python: 4,528 redraws in 140 s of
        playback, 11 ms typical, up to 228 ms. _paint_timeline now shifts
        the picture it drew FOLLOW_OVERSCAN wider and redraws only when that
        runs out or the content changes.
        """
        duration = self._duration_ms()
        maximum = self._scroll_maximum()
        minimum = self._scroll_minimum()
        start = min(maximum, max(minimum, int(start_ms)))
        self._follow_active_until = perf_counter() + 0.5
        if start == self.visible_start_ms:
            return False
        self.visible_start_ms = start
        bar=self.horizontal_scrollbar
        if bar.minimum()!=minimum or bar.maximum()!=maximum:
            self._sync_scrollbars()
        else:
            # Continuous horizontal pan changes no track height, zoom, or
            # scrollbar geometry. Keep the handle and overview in step.
            blocked=bar.blockSignals(True)
            try:
                bar.setValue(start)
            finally:
                bar.blockSignals(blocked)
            self._announce_view(duration)
        QWidget.update(self)
        return True

    def reveal_cue(self, cue_id: str) -> None:
        """Expose the actual owner row without changing content or visibility."""
        cue = self._timeline_cue_by_id.get(str(cue_id))
        if cue is None:
            return
        if cue.speaker_id in self._group_members and not self._group_expanded:
            return  # selection, E and review navigation never expand the group
        # The row layout already resolves the viewport and all pinned lane
        # heights. Reuse those values only until the scrollbar can change.
        with self._in_picture(None):
            rect = self._track_layout()[0].get(cue.speaker_id)
            if rect is None:
                return
            viewport = self._track_viewport()
        delta = (rect.top()-viewport.top() if rect.top() < viewport.top() else
                 rect.bottom()-viewport.bottom() if rect.bottom() > viewport.bottom() else 0)
        if delta:
            self.vertical_scrollbar.setValue(self.vertical_scrollbar.value()+round(delta))

    def _following(self) -> bool:
        """Playback is running and the view moved with it in the last 0.5 s.
        The filmstrip cache is told ``paused`` while playback runs."""
        return (perf_counter() < getattr(self, '_follow_active_until', 0.0)
                and bool(getattr(self._thumbnails, 'paused', False)))
