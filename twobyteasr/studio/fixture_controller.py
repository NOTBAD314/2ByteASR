"""Opt-in private fixture surface. Never starts mpv, a Qt player or an audio sink."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QImage

from ..playback.fixture_media import Transport, decode, permit
from .studio_qt_preview import QtEmbeddedVideoController


class FixtureController(QtEmbeddedVideoController):
    backend = 'diagnostic-video-memory'
    _prepared = Signal(object)

    def _create_source(self):
        self._transport = Transport()
        self.destroyed.connect(lambda *_: self._cancel.set())
        self._pulse = QTimer(self)
        self._pulse.setTimerType(Qt.PreciseTimer)
        self._pulse.setInterval(8)
        self._pulse.timeout.connect(self._sample)
        self._prepared.connect(self._accept, Qt.QueuedConnection)
        self._decoding = False
        self._waiting = None
        self._cancel = threading.Event()
        self._shown = None

    def _load(self, media_path, seconds, generation):
        self._require_gui()
        if generation < self.source_epoch:
            return
        paused = self._desired_paused
        self.clear_media()
        ticket = permit(media_path)
        if ticket is None:
            self._fail('Unapproved test fixture')
            return
        self._advance_source_epoch(generation)
        serial = self._transport.load(self.source_epoch, seconds)
        self._transport.set_transport(paused=paused)
        self._desired_paused = paused
        self._seek_target = seconds
        self._seek_pending = True
        self._properties.update(path=str(ticket[0]), seeking=True)
        self._waiting = (serial, ticket)
        self._begin()

    def _begin(self):
        if not self.running or self._decoding or self._waiting is None:
            return
        serial, ticket = self._waiting
        self._waiting = None
        self._decoding = True
        cancel = self._cancel = threading.Event()
        ready = self._prepared

        def work():
            try:
                result = (serial, decode(ticket, cancel.is_set), '')
            except Exception as exc:
                result = (serial, None, type(exc).__name__)
            try:
                ready.emit(result)
            except RuntimeError:
                pass  # canvas has already been destroyed

        threading.Thread(target=work, name='fixture-video', daemon=True).start()

    @Slot(object)
    def _accept(self, result):
        self._decoding = False
        serial, film, error = result
        if not self.running:
            return
        if serial != self._transport.serial:
            self._begin()
            return
        if error or not self._transport.accept(serial, film):
            self._fail(error or 'No video sample')
            return
        self._loaded = True
        self._properties.update(duration=float(film.end))
        self._properties['video-out-params'] = dict(w=film.width, h=film.height, dw=film.width, dh=film.height)
        self._sample()

    def _fail(self, detail):
        # The canvas stops its own clock on a dead source. The decoder owns
        # a separate timer which must stop before the error is announced.
        self._pulse.stop()
        self._transport.set_transport(paused=True)
        self._desired_paused = True
        self._seek_applied = {}
        self._last_error = detail
        self._seek_pending = False
        self._properties.update(seeking=False, pause=True)
        self.parent().error.emit('诊断视频未载入：' + detail)

    def _sample(self):
        clock = self._transport
        film = clock.film
        if not self.running or film is None or self._last_error:
            return
        position, index, pts, until = clock.sample()
        eof = position >= film.end
        changed = self._shown != index
        if changed:
            image = QImage(film.pixels[index], film.width, film.height, film.width*3, QImage.Format_RGB888)
            self.surface.frame = image.copy()
        # A playback tick may have queued this image without painting it.
        # A cut can then seek into the same PTS interval in this GUI turn.
        if (self._seek_pending and clock.paused and self.surface.isVisible()
                and self.surface.painted_frame_key != self.surface.frame.cacheKey()
                and not getattr(getattr(self.parent(), '_studio_page', lambda: None)(),
                                '_timeline_scrub_active', False)):
            self.surface.repaint()
        elif changed:
            self.surface.update()
        if changed:
            self._first_frame = True
            self._shown = index
            self._frame_sequence += 1
        if eof:
            clock.set_transport(paused=True)
            self._desired_paused = True
        self._properties['video-frame-info'] = dict(
            pts=float(pts), end=float(until), number=index,
            generation=clock.epoch, load_serial=self._load_serial)
        self._properties.update({'pause': clock.paused, 'eof-reached': eof, 'idle-active': False, 'seeking': False})
        applied = self._seek_pending
        if applied:
            self._seek_applied = dict(generation=clock.epoch, target=self._seek_target, load_serial=self._load_serial,
                                      perf_counter=time.perf_counter(), frame_pts=float(pts))
            self._seek_pending = False
        if clock.paused:
            self._pulse.stop()
        elif not self._pulse.isActive():
            self._pulse.start()
        # A rate or pause command can follow seek before the next clock poll.
        # Keep the decoded confirmation for this epoch, distinct from a paint.
        completed = (self._seek_applied.get('generation') == clock.epoch
                     and (pts <= position < until or (eof and index == len(film.starts)-1)))
        self._publish_position(position*1000, 'diagnostic-source',
                               exact_position=True, completed=completed)

    def final_sample_start(self, path, end_ms):
        """PTS of the last decoded picture before a half-open source out-point."""
        from bisect import bisect_left
        from fractions import Fraction
        film = self._transport.film
        if film is None or not self.owns_video_picture(path):
            return None
        end = Fraction(end_ms, 1000)
        if not 0 < end <= film.end:
            return None
        k = bisect_left(film.starts, end) - 1
        return float(film.starts[k]) if k >= 0 else None

    def post_seek(self, seconds, *, accurate=True, generation=0):
        # Paused, decoded pictures need no round trip. Keep queued pause,
        # rate and seek jobs ordered: a cut can submit them in the same turn.
        accepted = super().post_seek(seconds, accurate=accurate, generation=generation)
        from ..design.widget_teardown import thread_of
        if (not accepted or not accurate or QThread.currentThread() != thread_of(self)
                or self._transport.film is None or getattr(self, '_presenting_seek', False)):
            return accepted
        canvas = self.parent()
        page = getattr(canvas, '_studio_page', lambda: None)()
        if (not getattr(canvas, '_paused', self._transport.paused)
                or getattr(page, '_timeline_scrub_active', False)):
            return accepted
        with self._lock:
            if 'loadfile' in self._jobs or 'close' in self._jobs:
                return accepted
        self._presenting_seek = True
        try:
            self._drain()
        finally:
            self._presenting_seek = False
        return accepted

    def _seek(self, seconds, generation):
        self._require_gui()
        if not self._transport.seek(seconds, generation):
            return
        self._advance_source_epoch(generation)
        self._seek_target = seconds
        self._seek_pending = True
        self._seek_applied = {}
        self._properties.update(seeking=True)
        self._sample()

    def set_paused(self, paused):
        self._require_gui()
        if self._last_error and not paused:
            return
        if not paused and self._properties.get('eof-reached'):
            self._transport.seek(0, self.source_epoch)
        self._desired_paused = bool(paused)
        self._transport.set_transport(paused=paused)
        self._properties['pause'] = bool(paused)
        self._sample()

    def set_speed(self, value):
        self._require_gui()
        self._transport.set_transport(rate=value)
        self._properties['speed'] = float(value)
        self._sample()

    def post_frame_step(self, backwards=False, *, intent):
        if (not self.running or self._seek_pending or intent.get('cancelled')
                or intent.get('source_epoch') != self.source_epoch):
            return False
        intent['started'] = True
        return self.frame_step(backwards)

    def frame_step(self, backwards=False):
        self._require_gui()
        self._desired_paused = True
        moved = self._transport.step(backwards)
        self._sample()
        return moved

    def set_audio_enabled(self, _enabled):
        self._properties['aid'] = 'no'

    def actor_status(self):
        return dict(backend=self.backend, degraded=bool(self._last_error), last_error=self._last_error,
                    thread_alive=self.running, pipe_open=False, gui_thread=True,
                    frame_sequence=self._frame_sequence, painted_frames=self.surface.painted_frames,
                    audio_output_attached=False)

    def clear_media(self):
        self._require_gui()
        self._pulse.stop()
        self._cancel.set()
        self._waiting = None
        self._load_serial += 1
        self._transport.load(self.source_epoch, 0)
        self._desired_paused = True
        self._shown = self._seek_target = None
        self._first_frame = self._seek_pending = self._loaded = False
        self._last_error = ''
        self._observation = {}
        self._seek_applied = {}
        self._properties.update({'path': '', 'pause': True, 'time-pos': None, 'playback-time': None,
                                 'idle-active': True, 'eof-reached': False, 'duration': 0.,
                                 'seeking': False, 'video-frame-info': {}, 'video-out-params': {}})
        self.surface.frame = QImage()
        self.surface.overlays.clear()
        for slot in tuple(self._visual['overlays']):
            self._record_visual(slot, False)
        self.surface.update()
