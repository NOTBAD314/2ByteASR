"""What the preview waits for: whom it tells, and how every wait ends.

The player answers three questions apart from each other: does its core answer
(the actor), did it finish what it was asked (its own events), and is there a
picture that belongs to that (the frame witness). A wait is over when all three
say so. A player that says it is finished while the preview still waits is
asked again from the start, a limited number of times; one that is still
reading a file is waited for, and the user is told.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QTimer

WAITING_FOR = {
    'card': '显卡正忙，画面会自动恢复。剪辑可以继续。',
    'player': '播放器响应很慢，正在等它。剪辑可以继续。',
    'file': '视频文件读取很慢，画面还没出来。剪辑可以继续，也可以打开别的工程。',
}
# Why a player is replaced, as far as the user can tell the reasons apart.
REPLACING = {
    'mpv_process_exited': '播放器意外关闭，正在重新打开。',
    'old_file_never_ended': '播放器卡在上一个视频里，正在换一个新的。',
    'user_retry': '播放器正在重新打开。',
}


class CanvasWaitingMixin:
    _recovery_untold = False                      # a player was replaced, its picture is still to come
    TELL_AFTER_S = 3.0
    # Three of the actor's own questions fit in here; it asks at most 2 s apart.
    SETTLED_S = 6.0
    # mpv leaves a file only after that file's last read. Something else to
    # open does not wait longer than this for it, nor does the same file when
    # it can be read: then the player hangs, not the drive.
    OLD_FILE_S = 3.0
    OLD_FILE_SHORT_CARD_S = 10.0
    # A core that is seen at work is putting the old file away, not hanging in it.
    OLD_FILE_AT_WORK_S = 15.0

    _told_waiting = None
    _answered_late = False                        # at some time in this wait the core was behind
    _watched_at = float('-inf')
    _picture_missing_since = _settled_since = None
    _position_seen = (None, 0.0)

    def _watch_waiting(self, status) -> bool:
        """Once for every look at the player. True when this one was given up for another try."""
        from ..playback import card_pressure
        from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR
        now = time.monotonic()
        if now - self._watched_at > 1.0:
            # Nobody looked meanwhile: a hidden page, a sleeping computer.
            self._picture_missing_since = self._settled_since = None
            self._position_seen = (None, now)
        self._watched_at = now
        card = card_pressure.current()
        GLOBAL_RESOURCE_GOVERNOR.set_card_short(card.short)
        controller = self.controller
        busy = status.get('busy_seconds') or 0.0
        held = controller.old_file_holds()
        patience = self.OLD_FILE_S if card.known and not card.short else self.OLD_FILE_SHORT_CARD_S
        idle = min(held, time.perf_counter() - (status.get('core_ran_at') or float('-inf')))
        if (idle >= patience or held >= self.OLD_FILE_AT_WORK_S) and (
                controller.opens_other_file() or controller.old_file_is_readable()):
            return self._request_player_recovery('old_file_never_ended', confirmed=True)
        missing = self._picture_missing_for(status, now)
        self._answered_late = busy >= 0.5 or self._answered_late and bool(busy or missing)
        if busy >= 2.0:
            self._tell_waiting('card' if card.short else 'file' if held and idle >= busy else 'player')
        elif missing >= self.TELL_AFTER_S:
            self._tell_waiting('card' if card.short else 'player' if self._answered_late else 'file')
        elif not busy and not missing:
            self._tell_waiting(None)
        if self._settled_without_picture(status, missing, now):
            self._settled_since = None
            self._studio_page()._studio_trace('PLAYER_SETTLED_WITHOUT_PICTURE', state=self._startup_state)
            self._retry_current_binding()
            return True
        return False

    def _tell_waiting(self, reason):
        if (reason is None) == (self._told_waiting is None):
            return  # One wait, one sentence, whatever else it turns out to be.
        self._told_waiting = reason
        hint = getattr(self._studio_page(), '_show_studio_hint', None)
        words = WAITING_FOR.get(reason, '画面已恢复。')
        if callable(hint):
            hint(words)
        self.waiting_told.emit(words)

    def _stop_waiting(self):
        """This wait ended without a picture: another file, another player, none at all."""
        self._told_waiting = None
        self._picture_missing_since = self._settled_since = None

    def _leave_card_alone(self):
        """No picture is wanted any more: nobody has to keep the card free for one."""
        from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR
        GLOBAL_RESOURCE_GOVERNOR.set_card_short(False)
        self._stop_waiting()

    def _picture_missing_for(self, status, now) -> float:
        """Seconds without a picture that belongs to what was asked, or without the next one while playing."""
        observed = self.controller.observed_properties()
        position = self.controller.observed_position().get('position')
        stands = (not observed.get('pause', True) and not observed.get('eof-reached')
                  and position == self._position_seen[0])
        if not stands:
            self._position_seen = (position, now)
        proven = (self._startup_state == 'READY'
                  and (not getattr(self, '_media_has_video', True)
                       or self.controller.observed_frame().get('status') == 'ready'))
        if proven:
            self._picture_missing_since = None
            still = now - self._position_seen[1]
            return still if still > 0.5 else 0.0
        if self._picture_missing_since is None:
            self._picture_missing_since = now
        # Someone who drags the playhead asks before the last picture is proven,
        # and still sees one after the other.
        since = max(self._picture_missing_since, status.get('last_restart') or 0.0)
        return max(now - since, 1e-3)

    def _settled_without_picture(self, status, missing, now) -> bool:
        """The player has done all it was asked, and there is still nothing to show for it."""
        proven = self._picture_missing_since is None
        if (proven or status.get('degraded') or status.get('busy_seconds') or status.get('queue_depth')
                or not self._media_attached or not self._media_path
                or not self.controller.at_rest()):
            self._settled_since = None
            return False
        if self._settled_since is None:
            self._settled_since = now
        return now - self._settled_since >= self.SETTLED_S

    def _wait_for_card(self):
        """The one reason to try again unasked: the card that was full is not any more."""
        from ..playback import card_pressure
        token = self._card_wait = object()

        def look():
            if self._card_wait is not token or not self._recovery_blocked or getattr(self, '_closing', False):
                return
            if card_pressure.current().short or not self._navigation_visible:
                QTimer.singleShot(1000, self, look)
                return
            self._card_wait = None
            # Back where the user is now, silent: minutes may have passed.
            self.revive_dead_source(paused=True)
        QTimer.singleShot(1000, self, look)

    def _keep_for_recovery(self, *, clock_seconds=None, speed=None) -> bool:
        """What the user asks for while the next player starts belongs to that player."""
        request = self._recovery_request
        intent = request['intent'] if request is not None else None
        if intent is None:
            return False
        if speed is not None:
            intent['speed'] = float(speed)
        if clock_seconds is not None:
            self._set_interpolation_base(clock_seconds, paused=True, reason='seek_during_recovery')
            kept = {key: intent[key] for key in ('playing', 'speed') if key in intent}
            request['intent'] = dict(self._recovery_load_intent(), **kept)
        return True
