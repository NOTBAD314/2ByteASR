# SPDX-License-Identifier: GPL-3.0-only
"""Mac Studio video-only Qt backend, embedded in the existing canvas.

QVideoSink supplies decoded frames, not screenshots or a second media clock.
The existing PlaybackClock and PCM/QAudioSink engine remain authoritative.
All player/widget operations run on the Qt GUI thread; immutable overlay
pixels may arrive from the existing publisher threads. No QAudioOutput is
constructed or attached, so this backend cannot become another audio owner.
"""
from __future__ import annotations

from ..design.widget_teardown import thread_of

from collections import OrderedDict
from pathlib import Path
import threading
import time

from PySide6.QtCore import QObject, QEvent, QRectF, QThread, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtMultimedia import QMediaPlayer, QMediaMetaData, QVideoSink
from PySide6.QtWidgets import QApplication, QWidget


class _FrameGrid:
    """Index paused Qt targets on actual source presentations, with an exclusive end."""
    def __init__(self, scale, ticks):
        self.scale = scale
        self.ticks = ticks

    def index(self, seconds):
        if seconds is None or not 0 <= seconds <= self.ticks[-1] / self.scale:
            return None
        # Undo only the representation error of ticks expressed in seconds.
        # Rounding the original time to milliseconds can cross an edit.
        value = seconds * self.scale
        nearest = round(value)
        if abs(nearest-value) <= max(1.e-8, abs(value) * 4.e-16):
            value = nearest
        # Integer PTS allow an integer search key. NumPy can otherwise
        # convert the entire table to floating point on every video frame.
        return min(len(self.ticks)-2, max(0, int(self.ticks.searchsorted(int(value), side='right'))-1))

    def start(self, index):
        return int(self.ticks[index]) / self.scale

    def identify(self, seconds):
        """Qt stamps are in integer microseconds and may round either way."""
        if seconds is None:
            return None
        i = self.index(seconds+1.e-6)
        if i is not None and abs(self.start(i)-seconds) <= 1.01e-6:
            return i
        return None

    def parked_ms(self, seconds):
        """Qt accepts an exposure ending exactly at the requested millisecond.

        Ask inside the selected frame, never at its right edge. In VFR the
        reported duration may stop before the next PTS. Park near the actual
        start and retain the requested instant for the transport on resume.
        """
        i = self.index(seconds)
        if i is None or seconds == 0:
            return round(seconds*1000)
        first = int(self.ticks[i])*1000 // self.scale + 1
        if first*self.scale >= int(self.ticks[i+1])*1000:
            return round(seconds*1000)
        return first



class EmbeddedVideoSurface(QWidget):
    """One normal child widget: decoded video below existing bitmap slots."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('macEmbeddedVideoSurface')
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.frame = QImage()
        self.overlays = {}
        self.painted_frames = 0
        self.painted_frame_key = None
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)
        self.show()
        self.lower()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() in (QEvent.Resize, QEvent.Show):
            self.setGeometry(watched.rect())
        return False

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.black)
        # A decoded frame can arrive before the compositor publishes slot 0.
        # Never expose its original size while the raster owns the canvas.
        canvas = self.parentWidget()
        show_frame = not self.frame.isNull()
        if show_frame and getattr(canvas, 'VIDEO_OVERLAY_ID', 0) not in self.overlays:
            page = getattr(canvas, '_studio_page', lambda: None)()
            scene = getattr(page, 'video_compositor', None)
            if (getattr(scene, 'has_video_overlays', False)
                    and getattr(scene, '_composes_base', False)):
                show_frame = False
        if show_frame:
            size = self.frame.size().scaled(self.size(), Qt.KeepAspectRatio)
            rect = QRectF((self.width()-size.width())/2, (self.height()-size.height())/2,
                          size.width(), size.height())
            painter.drawImage(rect, self.frame)
            self.painted_frames += 1
        dpr = max(1.0, float(self.devicePixelRatioF()))
        for _slot, (image, geometry) in sorted(self.overlays.items()):
            # Canvas publisher geometry is in physical pixels (mpv contract).
            # QWidget coordinates are logical: apply Retina conversion once.
            x, y, width, height = geometry
            painter.drawImage(QRectF(x/dpr, y/dpr, width/dpr, height/dpr), image)
        painter.end()
        self.painted_frame_key = self.frame.cacheKey() if show_frame else None


class QtEmbeddedVideoController(QObject):
    """MpvCanvas-compatible transport adapter for the Mac Qt video backend."""
    _queued = Signal()
    supports_native_subtitles = False
    backend = 'qt-video-sink'

    def __init__(self, canvas):
        app = QApplication.instance()
        if app is None or QThread.currentThread() != app.thread():
            raise RuntimeError('Embedded video must be created on the QApplication GUI thread.')
        if canvas is None:
            raise ValueError('Embedded video requires the owned Studio canvas.')
        super().__init__(canvas)
        self.surface = EmbeddedVideoSurface(canvas)
        self._lock = threading.RLock()
        self._jobs = OrderedDict()
        self._running = False
        self._closed = False
        self._source_epoch = 0
        self._load_serial = 0
        self._grid = self._grid_request = self._parked_position = None
        self._indexing = False
        self._grid_grace_until = 0.
        self._unverified_frame = None
        self._pending_grid_check = None
        self._seek_target = None
        self._seek_pending = False
        self._seek_applied = {}
        self._desired_paused = True
        self._loaded = False
        self._first_frame = False
        self._last_error = ''
        self._last_activity = time.monotonic()
        self._frame_sequence = 0
        self._observation_sequence = 0
        self._observation = {}
        self._visual_sequence = 0
        self._visual = {'subtitle': {'visible': False, 'sequence': 0}, 'overlays': {}}
        self._subtitle_path = ''
        self._position_observer = None
        self._caption_boundary_publisher = None
        self._properties = {'pause': True, 'speed': 1.0, 'volume': 0.0, 'aid': 'no',
                            'path': '', 'time-pos': None, 'duration': 0.0,
                            'idle-active': True, 'eof-reached': False, 'seeking': False,
                            'video-out-params': {}, 'video-frame-info': {}}
        self._queued.connect(self._drain, Qt.QueuedConnection)
        self._create_source()

    def _index_source(self, source):
        self._grid = None
        self._grid_request = None
        self._parked_position = None
        self._pending_grid_check = self._unverified_frame = None
        self._grid_grace_until = 0.
        if source.suffix.lower() in ('.mp4', '.mov', '.m4v'):
            self._grid_request = self._load_serial, source
            self._grid_grace_until = time.monotonic() + .350
            self._index_latest()

    def _index_latest(self):
        # At most one table read and one queued request per controller.
        if self._indexing or self._grid_request is None or not self.running:
            return
        self._indexing = True
        serial, source = self._grid_request
        self._grid_request = None
        def inspect():
            grid = None
            try:
                from ..exports.mp4_frame_clock import playback_grid
                table = playback_grid(source)
                if table is not None:
                    grid = _FrameGrid(*table)
            except Exception:
                # An unsupported container keeps Qt's normal seek behaviour.
                pass
            try:
                self._post(lambda: self._accept_grid(serial, grid), 'frame-index')
            except RuntimeError:
                pass  # the canvas closed while the file was being read
        threading.Thread(target=inspect, name='qt-frame-index', daemon=True).start()

    def _accept_grid(self, serial, grid):
        self._indexing = False
        if serial != self._load_serial or not self.running:
            self._index_latest()
            return
        self._grid = grid
        pending, self._pending_grid_check = self._pending_grid_check, None
        if self._unverified_frame is not None:
            self._release_candidate(self._unverified_frame[0])
            if not self._seek_pending:
                return
        if grid is None or not self._desired_paused or not self._loaded or not self._seek_target:
            return
        if self._seek_pending:
            self.player.setPosition(self._seek_ms())
        elif (self._first_frame and pending == (serial, self._source_epoch, self._seek_target)
              and grid.index(self._seek_target) is not None):
            # The first picture can beat the sample table. Re-evaluate the
            # still-current pause only. Playing, a new seek and a new source
            # all revoke the old request.
            info = self._properties['video-frame-info']
            index = grid.identify(info.get('pts'))
            if index != grid.index(self._seek_target):
                self._seek(self._seek_target, self._source_epoch)
            else:
                self._properties['video-frame-info'] = dict(info, pts=grid.start(index),
                    end=grid.start(index+1), cursor=self._seek_target,
                    generation=self._source_epoch, load_serial=serial)
                self._publish_position(self.player.position(), 'qt-index-confirmed-frame', completed=True)

    def _seek_ms(self):
        target = self._seek_target or 0.
        if self._desired_paused and self._indexing and self._grid is None:
            self._pending_grid_check = (self._load_serial, self._source_epoch, target)
        if not self._desired_paused or self._grid is None:
            self._parked_position = None
            return round(target*1000)
        parked = self._grid.parked_ms(target)
        self._parked_position = round(target*1000) if parked != round(target*1000) else None
        return parked


    def _create_source(self):
        self.player = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.player.setAudioOutput(None)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.positionChanged.connect(self._position)
        self.player.durationChanged.connect(self._duration)
        self.player.playbackStateChanged.connect(self._state)
        self.player.errorOccurred.connect(self._error)
        self.sink.videoFrameChanged.connect(self._frame)

    @property
    def running(self):
        return self._running and not self._closed

    @property
    def source_epoch(self):
        return self._source_epoch

    def owns_video_picture(self, source):
        """Identify the decoded base independently of mpv's subtitle binding."""
        from ..playback.frame_readiness import same_media_path
        return bool(self.running and self._loaded and self._first_frame
                    and not self.surface.frame.isNull()
                    and same_media_path(self._properties.get('path'), source))

    def _advance_source_epoch(self, generation):
        self._source_epoch = max(self._source_epoch, int(generation))

    def start(self, _window_id=0, *, log_path=''):
        self._require_gui()
        if self._closed:
            raise RuntimeError('Embedded video controller is closed.')
        self._running = True
        self.surface.show()

    def _require_gui(self):
        if QThread.currentThread() != thread_of(self):
            raise RuntimeError('Synchronous video/player operation requires the Qt GUI thread.')

    def _post(self, callback, key, on_discard=None):
        with self._lock:
            if not self.running:
                if on_discard: on_discard()
                return False
            previous = self._jobs.pop(key, None)
            self._jobs[key] = (callback, on_discard)
        if previous and previous[1]: previous[1]()
        self._queued.emit()
        return True

    @Slot()
    def _drain(self):
        self._require_gui()
        while True:
            with self._lock:
                if not self._jobs: return
                _key, (callback, discarded) = self._jobs.popitem(last=False)
            if not self.running:
                if discarded: discarded()
                continue
            try:
                callback()
            except Exception as exc:
                self._last_error = f'{type(exc).__name__}: {exc}'
                if discarded: discarded()

    def _status(self, status):
        if not self.running or not self._properties['path']:
            return
        self._last_activity = time.monotonic()
        if status == QMediaPlayer.InvalidMedia:
            self._error(self.player.error(), self.player.errorString())
        elif status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and not self._loaded:
            self._loaded = True
            self._properties['idle-active'] = False
            if self._seek_target is not None:
                self.player.setPosition(self._seek_ms())
            # Decode the parked picture without running the media clock.
            # Playing until the first signal can consume several later frames
            # while the GUI is processing a seek or opening a project.
            if self._desired_paused:
                serial = self._load_serial
                self.player.pause()
                # Some Qt backends require playback to present any picture.
                # Keep the old muted preroll for them, never for a later load.
                QTimer.singleShot(350, self, lambda: self._finish_preroll(serial))
            else:
                self.player.play()
        elif status == QMediaPlayer.EndOfMedia:
            self._desired_paused = True
            self._properties.update({'eof-reached': True, 'pause': True})
            self._publish_position(self.player.duration(), 'qt-media-end')

    def _finish_preroll(self, serial):
        if (self.running and serial == self._load_serial and self._loaded
                and self._desired_paused and not self._first_frame and not self._last_error
                and self._unverified_frame is None):
            self.player.play()

    def _error(self, _code, text=''):
        self._last_error = str(text or self.player.errorString() or 'Qt media error')
        self._properties['pause'] = True

    def _state(self, _state):
        # During muted first-frame preroll, requested pause remains true.
        self._properties['pause'] = self._desired_paused

    def _duration(self, milliseconds):
        self._properties['duration'] = max(0, milliseconds)/1000.0

    def _position(self, milliseconds):
        if (self._grid is not None or self._indexing) and self._desired_paused and self._seek_pending:
            return  # an integer decoder position does not acknowledge a frame step
        self._publish_position(milliseconds, 'qt-media-position')

    def _publish_position(self, milliseconds, source, *, exact_position=False, completed=False):
        self._last_activity = time.monotonic()
        self._observation_sequence += 1
        # Preserve exact rational milliseconds until the final seconds conversion.
        position = float(max(0, milliseconds)/1000)
        frame_pts = self._properties.get('video-frame-info', {}).get('pts')
        if not exact_position and self._desired_paused and self._first_frame and not self._seek_pending and frame_pts is not None:
            # Queued preroll position signals can advance after the accepted
            # paused image. Observe the frame that still owns the surface.
            position = self._properties['video-frame-info'].get('cursor', frame_pts)
        self._properties['time-pos'] = self._properties['playback-time'] = position
        self._observation = {'source': source, 'source_generation': self._source_epoch,
                             'actor_sequence': self._observation_sequence,
                             'observed_monotonic_ts': time.monotonic(),
                             'observed_perf_counter_ts': time.perf_counter(),
                             'position': position, 'seek_target': self._seek_target,
                             'paused': self._desired_paused,
                             'playback_rate': self._properties['speed'],
                             'seeking': self._seek_pending}
        if completed:
            self._observation['seek_completed'] = True
        boundary = self._caption_boundary_publisher
        if boundary is not None: boundary.observe(dict(self._observation))
        observer = self._position_observer
        if callable(observer):
            try: observer(dict(self._observation))
            except RuntimeError: pass  # Closed Qt recipient cannot revive media.

    def _frame(self, frame):
        self._require_gui()
        if not self.running or not self._loaded or not frame.isValid(): return
        # Qt may have queued later preroll frames while the GUI was busy.
        # Once the requested paused frame is accepted, only a new explicit
        # seek may replace it; pause() cannot withdraw already queued signals.
        if self._desired_paused and self._first_frame and not self._seek_pending:
            return
        image = frame.toImage()
        if image.isNull(): return
        pts = max(0, frame.startTime())/1_000_000.0 if frame.startTime() >= 0 else None
        duration = max(1, frame.endTime()-frame.startTime())/1_000_000.0 if pts is not None else 0.
        if self._desired_paused and self._seek_pending and self._seek_target and self._indexing:
            # Do not flash the preceding CFR picture or the end of a VFR
            # hold while the timing table is still being read. Reuse the
            # finite preroll allowance and never block the event loop.
            remaining = self._grid_grace_until - time.monotonic()
            if remaining > 0:
                if self._unverified_frame is None:
                    token = object()
                    self._unverified_frame = (token, image.copy(), pts, duration)
                    QTimer.singleShot(max(1, int(remaining*1000)+1), self,
                                      lambda: self._release_candidate(token))
                return
        self._present_frame(image, pts, duration)

    def _release_candidate(self, token):
        pending = self._unverified_frame
        if pending is None or token is not pending[0]:
            return
        self._unverified_frame = None
        if self.running and self._loaded and self._desired_paused and self._seek_pending:
            self._present_frame(*pending[1:])

    def _present_frame(self, image, pts, duration):
        cell = self._grid.identify(pts) if self._grid is not None else None
        indexed = self._desired_paused and self._seek_pending and cell is not None
        if indexed and self._grid.index(self._seek_target) is not None:
            if cell != self._grid.index(self._seek_target):
                return
        elif self._seek_pending and pts is not None and self._seek_target is not None:
            # Reject a late pre-seek frame rather than rebadging its epoch.
            if abs(pts-self._seek_target) > max(.05, duration*2): return
        self.surface.frame = image.copy()
        self.surface.update()
        self._first_frame = True
        self._frame_sequence += 1
        self._properties['video-out-params'] = {'w': image.width(), 'h': image.height(),
                                               'dw': image.width(), 'dh': image.height()}
        self._properties['video-frame-info'] = {'pts': pts, 'estimated-frame-number': self._frame_sequence,
                                               'picture-type': 'decoded-qt-video-frame'}
        if cell is not None:
            picture = self._properties['video-frame-info']
            picture.update(pts=self._grid.start(cell), end=self._grid.start(cell+1),
                           generation=self._source_epoch, load_serial=self._load_serial)
            if indexed and self._grid.index(self._seek_target) == cell:
                picture['cursor'] = self._seek_target
        self._properties['idle-active'] = False
        if self._seek_pending:
            self._seek_pending = False
            self._properties['seeking'] = False
            self._seek_applied = {'generation': self._source_epoch, 'target': self._seek_target,
                                  'perf_counter': time.perf_counter(), 'frame_pts': pts}
        if self._desired_paused: self.player.pause()
        self._publish_position(self.player.position(), 'qt-decoded-video-frame')

    def post_load_at(self, media_path, seconds, *, generation):
        return self._post(lambda: self._load(media_path, seconds, generation), 'loadfile')

    def post_load(self, media_path):
        return self.post_load_at(media_path, 0, generation=self._source_epoch)

    def load(self, media_path):
        self._load(media_path, 0, self._source_epoch)

    def _load(self, media_path, seconds, generation):
        self._require_gui()
        source = Path(media_path).resolve()
        if not source.is_file(): raise FileNotFoundError(str(source))
        self.player.stop()
        self._advance_source_epoch(generation)
        self._load_serial += 1
        self._index_source(source)
        self._loaded = self._first_frame = False
        self._last_error = ''
        self._last_activity = time.monotonic()
        self._seek_target = max(0, float(seconds))
        self._seek_pending = True
        self._properties.update({'path': str(source), 'time-pos': None,
                                 'idle-active': True, 'eof-reached': False,
                                 'seeking': True, 'video-frame-info': {}, 'video-out-params': {}})
        self.surface.frame = QImage()
        self.surface.overlays.clear()
        for slot in tuple(self._visual['overlays']):
            self._record_visual(slot, False)
        self.surface.update()
        url = QUrl.fromLocalFile(str(source))
        if self.player.source() == url:
            # QMediaPlayer ignores setSource() with its current URL: no new
            # LoadedMedia, so reopening a project on the same media never left
            # MEDIA_OPENING and Studio timed out at 准备播放器 (macOS CI,
            # 2026-10-14). Clear first so the same file loads again.
            self.player.setSource(QUrl())
        self.player.setSource(url)

    def post_seek(self, seconds, *, accurate=True, generation=0):
        return self._post(lambda: self._seek(seconds, generation), 'seek')

    def seek(self, seconds, *, accurate=True):
        self._seek(seconds, self._source_epoch)

    def _seek(self, seconds, generation):
        self._require_gui()
        if generation and generation < self._source_epoch:
            return
        self._advance_source_epoch(generation)
        self._pending_grid_check = self._unverified_frame = None
        self._seek_target = max(0, float(seconds))
        if (self._grid is not None and self._desired_paused and self._first_frame
                and not self._seek_pending and not self.surface.frame.isNull()
                and self.surface.painted_frame_key == self.surface.frame.cacheKey()):
            frame = self._properties['video-frame-info']
            current = self._grid.identify(frame.get('pts'))
            if current is not None and self._grid.index(self._seek_target) == current:
                # Qt can suppress a second frame signal for the same rounded
                # seek. The already painted interval is its own evidence.
                self._properties['video-frame-info'] = dict(frame, cursor=self._seek_target,
                    end=self._grid.start(current+1), generation=self._source_epoch,
                    load_serial=self._load_serial)
                self._properties['eof-reached'] = False
                self._parked_position = round(self._seek_target*1000)
                self._seek_applied = dict(generation=self._source_epoch, target=self._seek_target,
                    perf_counter=time.perf_counter(), frame_pts=frame.get('pts'))
                self._publish_position(self.player.position(), 'qt-held-video-frame', completed=True)
                return
        self._seek_pending = True
        self._properties.update({'seeking': True, 'eof-reached': False, 'video-frame-info': {}})
        self.player.setPosition(self._seek_ms())
        if self.player.playbackState() == QMediaPlayer.StoppedState:
            self.player.play()  # Muted first target frame restores paused EOF.

    def post_set_paused(self, paused, *, position_seconds=None):
        def perform():
            if position_seconds is not None and paused and not self._seek_pending:
                # An exact stop at a frame boundary must seek with the
                # paused intent already in force. Otherwise Qt may deliver
                # only the preceding frame and never finish the seek.
                if self._grid is not None or self._indexing:
                    self.set_paused(True)
                    self._seek(position_seconds, self._source_epoch)
                    return
                self._seek(position_seconds, self._source_epoch)
            self.set_paused(paused)
        return self._post(perform, 'pause')

    def set_paused(self, paused):
        self._require_gui()
        was_paused = self._desired_paused
        self._desired_paused = bool(paused)
        self._properties['pause'] = bool(paused)
        if not paused:
            self._pending_grid_check = self._unverified_frame = None
        if paused:
            if self._first_frame: self.player.pause()
            if (not was_paused and self._loaded and self._seek_pending
                    and (self._grid is not None or self._indexing)):
                self.player.setPosition(self._seek_ms())
        elif self._loaded:
            if self._properties['eof-reached']:
                self._seek(0, self._source_epoch)
            self._properties['eof-reached'] = False
            if self._parked_position is not None:
                actual, self._parked_position = self._parked_position, None
                self.player.setPosition(actual)
            self.player.play()

    def post_set_speed(self, value):
        return self._post(lambda: self.set_speed(value), 'speed')

    def set_speed(self, value):
        self._require_gui()
        speed = max(.1, min(8.0, float(value)))
        self.player.setPlaybackRate(speed)
        self._properties['speed'] = speed

    def post_set_volume(self, value):
        return self._post(lambda: self.set_volume(value), 'volume')

    def set_volume(self, _value):
        self._properties['volume'] = 0.0  # Existing PCM owner handles volume.

    def post_set_audio_enabled(self, enabled):
        return self._post(lambda: self.set_audio_enabled(enabled), 'audio')

    def set_audio_enabled(self, _enabled):
        self._require_gui()
        self.player.setAudioOutput(None)
        self._properties['aid'] = 'no'

    def frame_step(self, backwards=False):
        self._require_gui()
        self.set_paused(True)
        shown = self._properties.get('video-frame-info', {}).get('pts')
        if self._grid is not None:
            i = self._grid.identify(shown)
            if i is not None:
                j = i + (-1 if backwards else 1)
                if not 0 <= j < len(self._grid.ticks)-1:
                    return False
                self._seek(self._grid.start(j), self._source_epoch)
                return True
        fps = self.player.metaData().value(QMediaMetaData.VideoFrameRate) or 30.0
        origin = self.player.position()/1000.0 if shown is None else shown
        self._seek(origin + (-1 if backwards else 1)/float(fps), self._source_epoch)
        return True

    def post_clear_media(self):
        return self._post(self.clear_media, 'loadfile')

    def clear_media(self):
        self._require_gui()
        self.player.stop()
        self.player.setSource(QUrl())
        self._load_serial += 1
        self._grid = self._grid_request = self._parked_position = None
        self._pending_grid_check = self._unverified_frame = None
        self._loaded = self._first_frame = False
        self._seek_pending = False
        self._properties.update({'path': '', 'time-pos': None, 'pause': True,
                                 'idle-active': True, 'eof-reached': False, 'seeking': False,
                                 'video-frame-info': {}, 'video-out-params': {}})
        self.surface.frame = QImage()
        self.surface.overlays.clear()
        for slot in tuple(self._visual['overlays']):
            self._record_visual(slot, False)
        self.surface.update()

    def post_subtitle_file(self, path):
        return self._post(lambda: self.set_subtitle_file(path), 'subtitle-file')

    def set_subtitle_file(self, path):
        self._require_gui()
        if not Path(path).is_file(): raise FileNotFoundError(str(path))
        self._subtitle_path = str(path)
        # CaptionScene renders ordinary and authored subtitles through the
        # existing raster pipeline. This adapter does not pretend to run libass.

    def post_set_subtitle_visible(self, visible):
        return self._post(lambda: self.set_subtitle_visible(visible), 'subtitle-visible')

    def set_subtitle_visible(self, _visible):
        self._record_visual('subtitle', False)

    def _record_visual(self, target, visible):
        self._visual_sequence += 1
        state = {'visible': bool(visible), 'sequence': self._visual_sequence,
                 'monotonic': time.monotonic(), 'perf_counter': time.perf_counter()}
        if target == 'subtitle': self._visual['subtitle'] = state
        else: self._visual['overlays'][int(target)] = state

    def post_raw_overlay(self, overlay_id, path, *, valid_when=None, on_applied=None,
                         on_started=None, coalesce_key=None, cue_id='', **geometry):
        serial = self._load_serial
        def apply():
            if serial != self._load_serial or (valid_when and not valid_when()):
                if on_applied: on_applied(False)
                return
            if on_started: on_started()
            self.set_raw_overlay(overlay_id, path, **geometry)
            if on_applied: on_applied(True)
        return self._post(apply, coalesce_key or f'overlay:{overlay_id}',
                          (lambda: on_applied(False)) if on_applied else None)

    def set_raw_overlay(self, overlay_id, path, *, x, y, width, height, stride,
                        display_width=None, display_height=None, offset=0, **_unused):
        self._require_gui()
        width, height, stride = int(width), int(height), int(stride)
        if min(width, height) <= 0 or stride < width*4 or stride*height > 128*1024*1024:
            raise ValueError('Invalid or oversized premultiplied BGRA overlay.')
        with Path(path).open('rb') as stream:
            stream.seek(int(offset))
            pixels = stream.read(stride*height)
        if len(pixels) != stride*height: raise ValueError('Truncated overlay pixels.')
        image = QImage(pixels, width, height, stride, QImage.Format_ARGB32_Premultiplied).copy()
        rect = (float(x), float(y), float(display_width or width), float(display_height or height))
        self.surface.overlays[int(overlay_id)] = (image, rect)
        self.surface.update()
        self._record_visual(int(overlay_id), True)

    def post_remove_overlay(self, overlay_id, *, cue_id=None):
        return self._post(lambda: self.remove_overlay(overlay_id), f'overlay:{overlay_id}')

    def remove_overlay(self, overlay_id):
        self._require_gui()
        from ..playback.studio_mpv import VIDEO_OVERLAY_ID
        old = self.surface.overlays.pop(int(overlay_id), None)
        if (old is not None and int(overlay_id) == VIDEO_OVERLAY_ID and self._desired_paused
                and not self.surface.frame.isNull() and self.surface.isVisible()):
            # A paused surface has no playback tick to replace an old
            # full-frame raster. Show its already decoded base before ACK.
            self.surface.repaint()
        else:
            self.surface.update()
        self._record_visual(int(overlay_id), False)

    def observed_properties(self):
        with self._lock: return dict(self._properties)

    def observed_property(self, name, default=None):
        return self.observed_properties().get(name, default)

    def get_property(self, name, default=None):
        return self.observed_property(name, default)

    def observed_position(self):
        with self._lock: return dict(self._observation)

    def applied_seek_state(self):
        with self._lock: return dict(self._seek_applied)

    def applied_visual_state(self):
        return {'sequence': self._visual_sequence, 'subtitle': dict(self._visual['subtitle']),
                'overlays': {key: dict(value) for key, value in self._visual['overlays'].items()}}

    def source_alive(self, *, max_silence_s=5.0):
        return bool(self.running and not self._last_error and
                    (self._desired_paused or time.monotonic()-self._last_activity <= max_silence_s))

    def actor_status(self):
        return {'backend': self.backend, 'degraded': bool(self._last_error),
                'last_error': self._last_error, 'thread_alive': self.running, 'pipe_open': False,
                'gui_thread': True, 'frame_sequence': self._frame_sequence,
                'painted_frames': self.surface.painted_frames,
                'audio_output_attached': self.player.audioOutput() is not None}

    def subtitle_diagnostics(self):
        return {'native_subtitles_supported': False, 'subtitle_file': self._subtitle_path,
                'renderer': 'existing-caption-scene-raster', 'sub-visibility': False, 'sub-text': ''}

    def screenshot_to_file(self, path, *, mode='window'):
        self._require_gui()
        if not self.surface.grab().save(str(path)):
            raise OSError(f'Cannot save embedded widget frame: {path}')

    def close(self):
        # Studio normally retires mpv on a background thread. Queue Qt-owned
        # shutdown onto the GUI thread; never operate QObject media there.
        if self._closed:
            return
        if QThread.currentThread() != thread_of(self):
            self._post(self.close, 'close')
            return
        self._position_observer = None
        if self._caption_boundary_publisher is not None:
            self._caption_boundary_publisher.close()
            self._caption_boundary_publisher = None
        self.clear_media()
        self._running = False
        self._closed = True
        with self._lock:
            jobs = tuple(self._jobs.values())
            self._jobs.clear()
        for _callback, discarded in jobs:
            if discarded: discarded()
        self.surface.hide()
        self.surface.deleteLater()
        self.deleteLater()
