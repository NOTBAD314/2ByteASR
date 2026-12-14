"""Local daily motion checks. Runs only with a fresh, isolated acceptance profile."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

CORE = 'puppet-core-pack'


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook, opened_studio = sys.excepthook, []
    began_all = time.monotonic()

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        """In the application's own loop: threads that import and draw need the interpreter too."""
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    settle = wait

    def in_thread(work, seconds):
        failed, done = [], threading.Event()

        def run():
            try:
                work()
            except Exception:  # noqa: BLE001
                failed.append(traceback.format_exc()[-1500:])
            done.set()
        threading.Thread(target=run, name='acceptance-work', daemon=True).start()
        if not wait(seconds * 1000, done.is_set):
            failed.append(f'not done after {seconds} s')
        return failed or None

    def shot(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def studio():
        window.showMaximized()
        window.open_studio_project(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        page = lambda: window.built_page('studio')  # noqa: E731
        ready = wait(120000, lambda: page() is not None and page().project is not None and page().isVisible()
                     and not window._studio_loading_session.active and page()._readiness.ready)
        if check('工程在工作台里打开', ready):
            opened_studio.append(page())
            page().volume_slider.setValue(0)
            app.setActiveWindow(window)
            settle(2000)

    def seek(page, ms):
        page.video.set_paused(True)
        page._seek(ms / 1000)
        wait(8000, lambda: not page.video._playback_clock.exact_seek_pending)
        settle(900)

    def setup():
        from ..local_models import optional_components as packs
        from ..puppet import engine_process
        from ..studio import puppet_entry
        pack = packs.component(CORE)
        old = packs.status(CORE)
        if old not in ('missing', 'outdated'):
            raise RuntimeError(f'Expected isolated profile, saw {old}')
        failed = in_thread(lambda: packs.install(CORE), 60)
        puppet_entry.forget_entry_visibility()
        check('Install local puppet core', not failed and packs.status(CORE) == 'ready' and pack.version == '0.5.0',
              dict(version=pack.version, before=old, status=packs.status(CORE), failed=failed))
        with engine_process.start() as core:
            info = core.info
            check('Engine capabilities', info.get('videoUV') and info.get('chainKeys') and info.get('engine') == '0.5.0', info)

    def motion():
        from .mp13_motion import run
        run(opened_studio[-1], output, check, wait, shot, seek)

    def alpha():
        from .mp13_alpha import run
        run(opened_studio[-1], output, check, wait, shot, seek)

    def puppet():
        from ..studio import puppet_import
        from ..timeline.studio_selection import ClipSelection
        page = opened_studio[-1]
        seek(page, 0)
        placed = []
        puppet_import.import_file(page, Path(os.environ['TWOBYTEASR_STARTUP_PROJECT']).parent / 'bunny.psd', done=placed.append)
        came = wait(120000, lambda: bool(placed)) and placed[0] is not None
        if not check('P: 分层 PSD 导进来，自动绑好骨骼和表情', came, page.save_state.text()):
            return
        find = lambda: next((t, c) for t in page.project.video_tracks for c in t.clips if c.id == placed[0])  # noqa: E731
        track, clip = find()
        page.timeline._publish_clip_selection(ClipSelection(video_ids={clip.id}))
        page._video_clip_selected(track.id, clip.id)
        card = page.puppet_card
        drawn = wait(40000, lambda: card.ready and card.stage.widget.isVisible() and card.stage.portrait.picture is not None
                     and all(tile.image is not None for tile in card.stage.tiles if tile.isVisible()))
        check('P: 选中她，「木偶」卡片画出她的样子和表情小图', drawn and len([t for t in card.stage.tiles if t.isVisible()]) >= 5,
              dict(tiles=len(card.stage.tiles)))

    def wind():
        from .mp13_wind import run
        run(opened_studio[-1], output, check, wait, shot, seek)

    def layers():
        from .mp13_layers import run
        run(opened_studio[-1], output, check, wait, shot, seek)

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            settle(2000)
            for step in (setup, studio, motion, alpha, puppet, wind, layers):
                if step not in (setup, studio) and not opened_studio:
                    break
                began = time.monotonic()
                try:
                    step()
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        page = opened_studio[-1] if opened_studio else None
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
