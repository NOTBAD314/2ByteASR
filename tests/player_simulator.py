"""A player whose slowness, losses and deaths are chosen by the test.

``World`` owns one virtual clock. ``SimPlayer`` answers mpv's JSON IPC the way
the bundled build does: every connection has its own thread, which answers
``get_time_us`` alone and needs the core for everything else. The product's
player thread runs here step by step, and the UI's timers fire at their virtual
times, also while the player thread is waiting for a reply.
"""
from __future__ import annotations

import heapq
import itertools
import json
import sys
import threading
import time as real_time
from types import SimpleNamespace

FRAME = 1 / 30


class World:
    def __init__(self, monkeypatch):
        self.now = 1000.0
        self.events = []
        self.order = itertools.count()
        self.actors = []
        self.player = None
        self.players = []
        self.in_ui = False
        self.ui_waits = []
        self.make = lambda: SimPlayer(self)
        from twobyteasr.playback import card_pressure
        self.card = card_pressure.UNKNOWN         # what the product can know about the card
        monkeypatch.setattr(card_pressure, 'current', lambda **_: self.card)
        from twobyteasr.playback import media_sources, process_activity
        monkeypatch.setattr(process_activity, 'ProcessActivity', SimActivity)
        self.drive_answers = False                # what somebody else reads from a film that hangs
        monkeypatch.setattr(media_sources.FileCheck, '_start',
                            lambda check: setattr(check, 'readable', self.drive_answers))
        self._patch(monkeypatch)

    # ---- clock
    def at(self, when, callback):
        heapq.heappush(self.events, (when, next(self.order), callback))

    def after(self, delay, callback):
        self.at(self.now + delay, callback)

    def user(self, delay, callback, *args, **kwargs):
        """Something the user does at its own time, whatever the player thread is waiting for."""
        self.after(delay, lambda: self.ui(callback)(*args, **kwargs))

    def wait(self, timeout, ready=lambda: False):
        end = self.now + max(0.0, timeout)
        while not ready():
            if not self.events or self.events[0][0] > end:
                self.now = max(self.now, end)
                return
            when, _, callback = heapq.heappop(self.events)
            self.now = max(self.now, when)
            callback()

    def sleep(self, seconds):
        self.wait(seconds)

    def clock(self):
        return self.now

    def ui(self, callback):
        """Run as the UI thread would: a synchronous player call is a defect."""
        def run(*args, **kwargs):
            before, self.in_ui = self.in_ui, True
            try:
                return callback(*args, **kwargs)
            finally:
                self.in_ui = before
        return run

    def run(self, seconds, *, until=None):
        end = self.now + seconds
        while self.now < end and not (until is not None and until()):
            actor = self.actors[-1] if self.actors else None
            if actor is None or not actor.simulated_alive:
                self.wait(min(.01, end - self.now))
                continue
            before = self.now
            if not actor._step():
                actor.simulated_alive = False
                actor._drop_pipe()
            if self.now == before:
                self.now += 1e-5  # no turn is free, and none may stop the clock
        return until is None or bool(until())

    # ---- product seams
    def _patch(self, monkeypatch):
        from twobyteasr.playback import studio_mpv
        originals = {real_time.monotonic: self.clock, real_time.perf_counter: self.clock,
                     real_time.sleep: self.sleep}
        clock = SimpleNamespace(monotonic=self.clock, perf_counter=self.clock, sleep=self.sleep,
                                time=real_time.time, perf_counter_ns=lambda: int(self.now * 1e9),
                                monotonic_ns=lambda: int(self.now * 1e9), strftime=real_time.strftime)
        for name, module in list(sys.modules.items()):
            if not name.startswith(('twobyteasr.playback.', 'twobyteasr.studio.canvas_',
                                    'twobyteasr.studio.studio_video_canvas')):
                continue
            for key, value in list(vars(module).items()):
                if value is real_time:
                    monkeypatch.setattr(module, key, clock)
                elif callable(value) and getattr(value, '__hash__', None) and value in originals:
                    monkeypatch.setattr(module, key, originals[value])
        actor_type = studio_mpv._MpvCommandActor
        world = self

        def start_thread(actor):
            actor._thread = SimpleNamespace(is_alive=lambda: actor.simulated_alive, join=lambda timeout=None: None)
            actor.simulated_alive = True
            world.actors.append(actor)

        def call(actor, callback, timeout):
            if world.in_ui:
                world.ui_waits.append(world.now)
                raise RuntimeError('the UI thread waited for the player')
            return callback()

        idle_wait = actor_type._idle_wait

        def idle(actor, pipe, timeout):
            if pipe is None:                      # nothing to listen to yet
                world.wait(min(.075, timeout), lambda: actor._requests)
            else:
                idle_wait(actor, pipe, timeout)

        wake = actor_type._wake_actor_locked

        def woken(actor):
            actor.simulated_wake = True
            wake(actor)

        monkeypatch.setattr(actor_type, '_wake_actor_locked', woken)
        monkeypatch.setattr(actor_type, '_idle_wait', idle)
        monkeypatch.setattr(actor_type, '_start_thread', start_thread)
        monkeypatch.setattr(actor_type, 'is_actor_thread', lambda actor: not world.in_ui)
        monkeypatch.setattr(actor_type, 'call', call)
        monkeypatch.setattr(studio_mpv, 'open_mpv_ipc', lambda path, timeout=1.: world.player.connect())
        monkeypatch.setattr(studio_mpv.os, 'name', studio_mpv.os.name)

    def controller(self, tmp_path):
        from twobyteasr.playback.studio_mpv import MpvController
        exe = tmp_path / 'mpv.exe'
        exe.touch()
        controller = MpvController(exe)
        self.launch(controller)
        return controller

    def launch(self, controller, *_args, **_kwargs):
        from twobyteasr.playback.studio_mpv import _MpvCommandActor
        self.player = self.make()
        self.players.append(self.player)
        controller._pipe_path = 'simulated'
        controller._process = self.player
        controller._actor = _MpvCommandActor(controller)


class SimPipe:
    def __init__(self, player):
        self.player = player
        self.world = player.world
        self.inbox = b''
        self.closed = False
        self.queue = []
        self.pumping = False
        self.observed = {}
        self.events = True

    def _check(self):
        if self.closed or self.player.code is not None:
            raise BrokenPipeError('simulated pipe closed')

    def write(self, data):
        self._check()
        for line in bytes(data).splitlines():
            message = json.loads(line)
            self.player.received.append((self.world.now, message['command']))
            self.queue.append(message)
        self.pump()
        return len(data)

    def read_ready(self, timeout):
        self.world.wait(timeout, lambda: self.inbox or self.closed or self.player.code is not None)
        data, self.inbox = self.inbox, b''
        if not data:
            self._check()
        return data or None

    def wait_activity(self, _event, timeout):
        actor = self.world.actors[-1]
        self.world.wait(timeout, lambda: self.inbox or self.closed or self.player.code is not None
                        or getattr(actor, 'simulated_wake', False))
        actor.simulated_wake = False

    def close(self):
        self.closed = True

    def say(self, payload):
        if not self.closed and self.player.code is None:
            self.inbox += json.dumps(payload).encode() + b'\n'

    def pump(self):
        """This connection's own thread: one command after the other."""
        player = self.player
        while self.queue and not self.pumping and not self.closed and player.code is None:
            message = self.queue[0]
            free = player.frozen_until
            if message['command'][0] not in player.LOCAL:
                free = max(free, player.busy_until)
            if self.world.now < free:
                self.pumping = True

                def again():
                    self.pumping = False
                    self.pump()
                self.world.at(free, again)
                return
            self.queue.pop(0)
            reply = dict(player.execute(self, message['command']), request_id=message['request_id'])
            fault = player.fault(message['command']) if player.fault else 0
            if fault is None:
                continue
            self.world.after(player.latency + fault, lambda reply=reply: self.say(reply))


class SimActivity:
    """The cycle counts of a simulated process."""

    def __init__(self, player):
        self.player = player

    def ran(self):
        player = self.player
        if player.code is not None or player.world.now < player.frozen_until:
            return False, False
        core = player.crowded or player.computing and player.world.now < player.busy_until
        return core, core

    def close(self):
        pass


class SimPlayer:
    """One mpv process: a core, a file, a decoder and any number of connections."""

    LOCAL = frozenset({'get_time_us', 'disable_event', 'client_name'})

    def __init__(self, world, *, latency=.0005, open_time=.05, decode_time=.03):
        self.world = world
        self.latency, self.open_time, self.decode_time = latency, open_time, decode_time
        self.code = None
        self.pid = 1
        self.busy_until = self.frozen_until = self.frameless_until = 0.0
        self.demuxer_until = 0.0
        self.crowded = self.computing = False      # what its silence costs in cycles
        self.no_new_connections = False
        self.entry = self.open_entry = 0
        self.film_seconds = 600.0
        self.fault = None
        self.pipes = []
        self.received = []
        self.executed = []
        self.work = 0
        from twobyteasr.playback.studio_mpv import mpv_startup_arguments
        paused = '--pause=yes' in mpv_startup_arguments('mpv.exe', 1, 'simulated')
        self.properties = {'pause': paused, 'speed': 1.0, 'eof-reached': False, 'idle-active': True,
                           'seeking': False, 'time-pos': None, 'path': None, 'video-frame-info': None,
                           'duration': None, 'container-fps': 30.0}
        self.ticking = False

    # ---- process
    def poll(self):
        return self.code

    def terminate(self):
        if self.code is None:
            self.code = 1

    kill = terminate

    def wait(self, timeout=None):
        return self.code

    def exit(self, code=1):
        self.code = code

    # ---- faults
    def busy(self, seconds):
        """The core stands still: a driver call, eviction, a decoder being made."""
        self.busy_until = max(self.busy_until, self.world.now + seconds)

    def freeze(self, seconds):
        """The whole process stands still, its connections too."""
        self.frozen_until = max(self.frozen_until, self.world.now + seconds)

    def hang_demuxer(self, seconds):
        """A read of the film that does not return, a dead network drive: the core itself goes on."""
        self.demuxer_until = max(self.demuxer_until, self.world.now + seconds)

    def no_frames(self, seconds):
        self.frameless_until = self.world.now + seconds

    # ---- IPC
    def connect(self):
        if self.code is not None or self.no_new_connections:
            raise FileNotFoundError('simulated pipe missing')
        pipe = SimPipe(self)
        self.pipes.append(pipe)
        return pipe

    def event(self, name, **values):
        for pipe in self.pipes:
            if pipe.events:
                pipe.say(dict(event=name, **values))

    def change(self, name, value):
        if self.properties.get(name) == value:
            return
        self.properties[name] = value
        for pipe in self.pipes:
            if name in pipe.observed:
                pipe.say(dict(event='property-change', id=pipe.observed[name], name=name, data=value))

    def core(self, delay, callback):
        """Finish work on the core, which waits while the core is busy."""
        work = self.work

        def run():
            if work != self.work or self.code is not None:
                return
            free = max(self.busy_until, self.frozen_until)
            if self.world.now < free:
                self.world.at(free, run)
            else:
                callback()
        self.world.after(delay, run)

    def execute(self, pipe, command):
        name = command[0]
        if name == 'disable_event':
            pipe.events = False
            return dict(error='success')
        if name in self.LOCAL:
            return dict(error='success', data=int(self.world.now * 1e6))
        if name == 'observe_property':
            pipe.observed[command[2]] = command[1]
            if self.properties.get(command[2]) is not None:
                self.world.after(self.latency, lambda: pipe.say(dict(event='property-change', id=command[1],
                    name=command[2], data=self.properties.get(command[2]))))
            return dict(error='success')
        if name == 'get_property':
            value = self.properties.get(command[1])
            return dict(error='property unavailable') if value is None else dict(error='success', data=value)
        self.executed.append((self.world.now, command))
        if name == 'set_property':
            self.change(command[1], command[2])
            self.tick_later()
        elif name == 'loadfile':
            self.entry += 1
            self.load(command[1], float((command[4] if len(command) > 4 else {}).get('start', 0)),
                      (command[4] if len(command) > 4 else {}).get('pause'))
            return dict(error='success', data=dict(playlist_entry_id=self.entry))
        elif name == 'stop':
            self.work += 1
            self.leave(lambda: self.change('idle-active', True))
        elif name == 'seek':
            if self.properties['path'] is None:
                return dict(error='error running command')
            self.seek(float(command[1]))
        return dict(error='success')

    def load(self, path, start, pause):
        self.work += 1
        entry = self.entry
        if pause is not None:
            self.change('pause', pause == 'yes')

        def begin():
            self.open_entry = entry
            self.event('start-file', playlist_entry_id=entry)
            self.change('idle-active', False)
            self.change('path', path)
            self.core(self.open_time, opened)

        def opened():
            self.change('duration', self.film_seconds)
            self.event('file-loaded')
            self.event('seek')
            self.change('seeking', True)
            self.core(self.decode_time, lambda: self.picture(start))
        self.leave(begin)

    def leave(self, then):
        """mpv ends a file only when that file's last read has returned."""
        for key in ('path', 'time-pos', 'video-frame-info', 'paused-for-cache'):
            self.change(key, None)
        self.properties['seeking'] = False

        def left():
            if self.open_entry:
                self.event('end-file', reason='stop', playlist_entry_id=self.open_entry)
                self.open_entry = 0
            then()
        self.core(max(0.0, self.demuxer_until - self.world.now), left)

    def seek(self, target):
        self.work += 1
        self.event('seek')
        self.change('seeking', True)
        self.core(self.decode_time, lambda: self.picture(target))

    def picture(self, position):
        if self.world.now < self.demuxer_until:
            self.core(self.demuxer_until - self.world.now, lambda: self.picture(position))
            return
        position = min(position, self.last_picture())
        self.change('eof-reached', False)
        self.change('seeking', False)
        self.change('time-pos', position)
        self.change('video-frame-info', {'picture-type': 'I', 'at': position})
        self.event('playback-restart')
        self.tick_later()

    def tick_later(self):
        if not self.ticking:
            self.ticking = True
            self.world.after(FRAME, self.tick)

    def tick(self):
        self.ticking = False
        p = self.properties
        if self.code is not None or p['pause'] or p['path'] is None or p['time-pos'] is None or p['seeking']:
            return
        self.ticking = True
        self.world.after(FRAME, self.tick)
        self.change('paused-for-cache', self.world.now < self.demuxer_until)
        if self.world.now >= max(self.busy_until, self.frozen_until, self.frameless_until, self.demuxer_until):
            after = round(p['time-pos'] + FRAME * p['speed'], 6)
            if after > self.last_picture():
                self.change('eof-reached', True)
                self.change('pause', True)        # --keep-open
                self.ticking = False
                return
            self.change('time-pos', after)

    def last_picture(self):
        return self.film_seconds - FRAME

    # ---- what a test asks
    def ran(self, name):
        return [command for _, command in self.executed if command[0] == name]


class Page:
    """The few things the canvas asks its page for while it recovers."""

    def __init__(self):
        self.project = None
        self.traces = []
        self._preview_timer = SimpleNamespace(start=lambda _ms: None)

    def _studio_trace(self, name, **values):
        self.traces.append((name, values))

    def _studio_mark_startup_milestone(self, *_args, **_values):
        pass

    def _sync_play_button(self, _paused):
        pass


def simulated_canvas(world, tmp_path, monkeypatch):
    """The real canvas over the simulated player; ``world.run`` fires its timers."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.playback.studio_mpv import MpvController
    from twobyteasr.studio import studio_video_canvas
    from twobyteasr.studio.studio_video_canvas import MpvCanvas

    class Timer(QTimer):
        @staticmethod
        def singleShot(delay, *rest):
            world.after(delay / 1000, world.ui(rest[-1]))

    class Inline:
        def __init__(self, target=None, args=(), kwargs=None, **_):
            self.target, self.args, self.kwargs = target, args, kwargs or {}

        def start(self):
            self.target(*self.args, **self.kwargs)

        def is_alive(self):
            return False

        def join(self, timeout=None):
            pass

    for name, module in list(sys.modules.items()):
        if name.startswith('twobyteasr.studio.canvas_') or module is studio_video_canvas:
            if getattr(module, 'QTimer', None) is QTimer:
                monkeypatch.setattr(module, 'QTimer', Timer)
    threads = SimpleNamespace(**{name: getattr(threading, name) for name in dir(threading) if not name.startswith('__')})
    threads.Thread = Inline
    monkeypatch.setattr(studio_video_canvas, 'threading', threads)
    monkeypatch.setattr(MpvController, 'start', lambda controller, *_a, **_k: world.launch(controller))

    video = MpvCanvas()
    page = Page()
    monkeypatch.setattr(video, '_studio_page', lambda: page)
    monkeypatch.setattr(video, '_hold_media_cache', lambda path: None)
    monkeypatch.setattr(video, '_publish_first_picture', lambda path: None)
    video.messages = []
    video.error.connect(video.messages.append)
    video.controller = world.controller(tmp_path)

    def reconcile():
        world.after(.15, reconcile)
        app.sendPostedEvents()
        if video._sync_timer.isActive():
            world.ui(video._reconcile_position)()
        if video._buffered_play_timer.isActive():
            world.ui(video._advance_buffered_play)()

    def visual():
        world.after(.016, visual)
        if video._timer.isActive():
            world.ui(video._visual_tick)()

    reconcile()
    visual()
    return video, page


def retire_canvas(video):
    from PySide6.QtWidgets import QApplication
    video._timer.stop()
    video._sync_timer.stop()
    video._buffered_play_timer.stop()
    if video.controller is not None:
        video.controller._process = None
    video.controller = None
    video.close_player()
    video.deleteLater()
    QApplication.instance().processEvents()
