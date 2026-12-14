"""Real-window measurement: memory of the app and its decoder processes while a video plays (2026-12-14).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=playback-memory`` (isolated data, started by
``scripts/verify_playback_memory_headed.py``). Opens the project, plays from ``start_ms`` for
``seconds`` and every ``every_s`` seconds writes the private memory of this process and of each child
process, the follower decoders' counters and the playhead. With ``collect`` this process also runs
``gc.collect()`` at each sample and times it (the control group). ``probe`` is a folder put on the
decoder processes' PYTHONPATH (the app strips PYTHONPATH from its children), so a ``sitecustomize.py``
there can report from inside them.
"""
from __future__ import annotations

import gc
import json
import os
import time
import traceback
from pathlib import Path


def children():
    import psutil
    rows = []
    for child in psutil.Process().children(recursive=True):
        try:
            line = child.cmdline()
            memory = child.memory_info()
            parent = child.ppid()
        except psutil.Error:
            continue
        text = ' '.join(line)
        role = ('rolling' if '--rolling-revisions-v1' in text else
                'follower' if 'video_decode_worker' in text else Path(line[0]).stem if line else '?')
        rows.append(dict(pid=child.pid, parent=parent, role=role,
                         private_mb=round(getattr(memory, 'private', 0) / 2**20, 1),
                         rss_mb=round(memory.rss / 2**20, 1)))
    return rows


def probe_decoder_spawns(folder: Path):
    from ..playback import rolling_control, video_decode_pipe
    from ..system.processes import sanitized_child_environment
    for module in (video_decode_pipe, rolling_control):
        def spawn(command, *args, _original=module.popen_hidden_subprocess, **kwargs):
            env = dict(kwargs.get('env') or sanitized_child_environment())
            env['PYTHONPATH'] = str(folder)
            kwargs['env'] = env
            return _original(command, *args, **kwargs)
        module.popen_hidden_subprocess = spawn


def start(window, output: Path):
    import psutil
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    spec = json.loads((output / 'spec.json').read_text('utf-8'))
    if spec.get('probe'):
        probe_decoder_spawns(Path(spec['probe']))
    me = psutil.Process()
    result = dict(samples=[], errors=[], passed=False, pid=os.getpid())
    state = dict(page=None, began=0., timer=None)

    def write():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def settle(ms, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def followers(page):
        rows = []
        for clip_id, runtime in list(page.video_compositor._players.items()):
            pipe = getattr(runtime, '_pipe', None)
            if pipe is not None:
                snap = pipe.snapshot()
                rows.append(dict(clip=clip_id, **{key: snap.get(key) for key in (
                    'pid', 'backend', 'hardware_frame_format', 'hardware_fallback', 'state', 'decoded',
                    'converted', 'skipped', 'seeks', 'opens', 'convert_ms', 'decode_ms', 'error')}))
        return rows

    def sample():
        page = state['page']
        memory = me.memory_info()
        entry = dict(t_s=round(time.perf_counter() - state['began'], 1),
                     playhead_ms=round(float(page.video._playback_clock.presentation_position_ms())),
                     paused=bool(page.video._paused),
                     main_private_mb=round(memory.private / 2**20, 1), main_rss_mb=round(memory.rss / 2**20, 1),
                     gc_counts=gc.get_count(), gc_collections=[row['collections'] for row in gc.get_stats()])
        if spec.get('collect'):
            began = time.perf_counter()
            entry['main_collected'] = gc.collect()
            entry['main_collect_ms'] = round((time.perf_counter() - began) * 1000, 2)
        entry['children'] = children()
        entry['followers'] = followers(page)
        result['samples'].append(entry)
        write()

    def finish():
        state['timer'].stop()
        page = state['page']
        try:
            sample()
            if not page.video._paused:
                page._toggle_playback()
            settle(1000)
            page.undo_stack.setClean()          # a generated project: nothing to keep
            samples = result['samples']
            result['passed'] = (len(samples) >= 3 and not result['errors']
                                and all(any(row.get('converted') for row in s['followers']) for s in samples[1:]))
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        write()
        window.close()
        QTimer.singleShot(500, app.quit)

    def tick():
        try:
            sample()
        except Exception:  # noqa: BLE001 - keep measuring
            result['errors'].append(traceback.format_exc())
        if time.perf_counter() - state['began'] >= spec['seconds']:
            finish()

    def run():
        try:
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                raise RuntimeError('the project did not open')
            page = state['page'] = studio()
            page.volume_slider.setValue(0)
            settle(3000)
            page._seek(spec['start_ms'] / 1000)
            settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
            settle(1500)
            result['canvas'] = [page.video.width(), page.video.height(), page.video.devicePixelRatioF()]
            page._toggle_playback()
            result['started'] = settle(8000, until=lambda: not page.video._paused)
            state['began'] = time.perf_counter()
            sample()
            timer = state['timer'] = QTimer()
            timer.setInterval(round(spec.get('every_s', 5) * 1000))
            timer.timeout.connect(tick)
            timer.start()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
            write()
            window.close()
            QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        write()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run)
