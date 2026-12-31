"""Opt-in measurements for the background-export Windows acceptance scenario."""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


def _gpu():
    # Total device memory includes the desktop and other applications.
    nv = ctypes.WinDLL("nvml.dll", winmode=0x800)
    device = ctypes.c_void_p()
    if nv.nvmlInit_v2() or nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(device)):
        raise OSError("NVML initialization failed")

    def read():
        memory = (ctypes.c_ulonglong * 3)()
        util = (ctypes.c_uint * 2)()
        if not nv.nvmlDeviceGetMemoryInfo(device, memory) and not nv.nvmlDeviceGetUtilizationRates(device, util):
            return dict(device_mib=round(memory[2]/2**20), gpu_pct=util[0])
        return {}

    return read, nv.nvmlShutdown


class LoadProbe(QObject):
    def __init__(self, metrics, *, label='load'):
        super().__init__()
        self.main = threading.get_ident()
        self.data = metrics[label] = dict(resources=[], marks={}, events={}, stacks={},
                                         mpv=[], notifications=[], refreshes=[])
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.sample, daemon=True)
        self.begin = time.perf_counter()
        self.data['monotonic_origin'] = time.monotonic()
        self.worker.start()

    def ms(self):
        return round((time.perf_counter() - self.begin)*1000, 2)

    def mark(self, stage):
        self.data['marks'][stage] = [self.ms(), round(time.thread_time()*1000, 2)]

    def sample(self):
        import psutil
        root = psutil.Process()
        try:
            read, close = _gpu()
        except (OSError, AttributeError):
            read, close = dict, lambda: None
        last = 0
        from ..exports.studio_render_queue import existing_render_queue
        psutil.cpu_percent()
        try:
            while not self.stop.wait(.01):
                marks = self.data['marks']
                if ('click' in marks and 'interactive' not in marks or
                        'ruler_start' in marks and 'paused' not in marks):
                    frame = sys._current_frames().get(self.main)
                    stack = []
                    while frame and len(stack) < 6:
                        stack.append(f'{Path(frame.f_code.co_filename).name}:{frame.f_lineno}:{frame.f_code.co_name}')
                        frame = frame.f_back
                    self.data['stacks'][self.ms()] = stack
                now = self.ms()
                if now - last < 110:
                    continue
                row = dict(ms=now, cpu_pct=psutil.cpu_percent(), **read())
                queue = existing_render_queue()
                if queue is not None:
                    row['lock_busy'] = not queue._condition.acquire(blocking=False)
                    if not row['lock_busy']:
                        queue._condition.release()
                row.update(rss_mib=round(root.memory_info().rss/2**20),
                           sample_cpu_ms=round(time.thread_time()*1000, 2))
                last = now
                self.data['resources'].append(row)
        finally:
            close()

    def start_panel(self):
        self.events = Counter()
        QApplication.instance().installEventFilter(self)
        self.mark('click')

    def eventFilter(self, obj, event):
        kind = event.type()
        self.events[kind.name] += 1
        if kind == QEvent.Paint and obj.objectName() == 'backgroundExportPanel' and 'paint' not in self.data['marks']:
            self.mark('paint')
        return False

    def end_panel(self):
        self.mark('interactive')
        QApplication.instance().removeEventFilter(self)
        self.data['events'] = self.events.most_common(12)

    def finish(self):
        if self.stop.is_set():
            return
        self.mark('finished')
        self.stop.set()
        self.worker.join(1)

    @contextmanager
    def _observe_transport(self, page):
        # A GUI readback can be much later than the reply to the pause command.
        # Preserve the actual actor and its ordering, including alignment seeks.
        actor = page.video.controller._actor
        overridden = 'exchange' in vars(actor)
        exchange = actor.exchange
        watch = page.background_export_button.watch
        queue = watch.queue

        def observe(command, **kwargs):
            values = list(command)
            if values[:1] != ['seek'] and values[1:2] != ['pause']:
                return exchange(values, **kwargs)
            start = self.ms()
            reply = exchange(values, **kwargs)
            self.data['mpv'].append([start, self.ms(), values, reply.get('data')])
            return reply

        def notify():
            self.data['notifications'].append(self.ms())

        def refresh():
            self.data['refreshes'].append(self.ms())

        watch.changed.connect(refresh)
        queue.add_listener(notify)
        actor.exchange = observe
        try:
            yield
        finally:
            if overridden:
                actor.exchange = exchange
            else:
                del actor.exchange
            queue.remove_listener(notify)
            watch.changed.disconnect(refresh)

    def interaction(self, page, settle, rows):
        with self._observe_transport(page):
            self._interact(page, settle)
        self.data['overlap'] = any(row['status'] == 'Rendering' for row in rows())

    def _interact(self, page, settle):
        t = page.timeline
        controller = page.video.controller

        def mouse(kind, ms):
            pt = QPointF(t._time_to_x(ms), 15)
            QApplication.sendEvent(t, QMouseEvent(kind, pt, QPointF(t.mapToGlobal(pt.toPoint())),
                                   Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton,
                                   Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton, Qt.NoModifier))

        def playing():
            return controller._send(['get_property', 'pause']).get('data') is False

        drag = self.data['ruler'] = []
        self.mark('ruler_start')
        for target in (1000, 1500, 2000, 2500):
            started = self.ms()
            mouse(QEvent.MouseButtonPress, target-400)
            mouse(QEvent.MouseMove, target)
            mouse(QEvent.MouseButtonRelease, target)
            handler = self.ms() - started
            moved = settle(180, until=lambda: abs(t.playhead_ms-target) < 100)
            drag.append([target, t.playhead_ms, round(handler, 2), round(self.ms()-started, 2), moved])
        settle(1200, until=lambda: not page.video._playback_clock.exact_seek_pending)
        self.mark('play')
        page._toggle_playback()
        self.mark('play_handler')
        self.data['play_ack'] = settle(1500, until=lambda: not page.video._paused and playing())
        self.mark('playing')
        initial = t.playhead_ms
        self.data['advanced'] = settle(1200, until=lambda: t.playhead_ms > initial+50)
        self.mark('pause')
        page._toggle_playback()
        self.mark('pause_handler')
        self.data['pause_ack'] = settle(1500, until=lambda: page.video._paused and
                                        controller._send(['get_property', 'pause']).get('data') is True)
        self.mark('paused')
