"""Real-window check of the 12-14b daily: See-through's runtime, AI 拆层 and 添加标点 import, 「图层」's buttons show.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261214b`` (isolated data, from
``scripts/verify_daily_20261214b_headed.py``; source or frozen). The user's pointer and keyboard are never used.

* imports: every module the puppet and See-through commits since the 12-14 daily (2ca23e45) changed imports.
* R: the package carries See-through's runtime registration: ``dependencies.lock.json`` names it, the file list matches
  its fingerprint, and the installer, setup script and worker are in the package.
* S: with nothing installed, See-through reads as one download that brings the runtime (status 'no-model').
* T: a project open in the studio, the window 1904 wide (maximised on a 1920 screen) and 2400: 文字、形状、画笔、木偶
  stand on the timeline bar, which is one row (2026-12-14, user: they were gone again; they had always folded there).
* I: the first part of that download, run from the package: the runtime installs into this profile (torch from a copy of
  this machine's cached wheel named in ``see-through-seed.json``, the rest from the network: the scenario's dead proxy
  is lifted for this step only), its self-test sees the card, and See-through then finds that Python by itself. Without
  a cached torch wheel the step is not run (never a 2.6 GB download in a check): ``metrics['install']`` says so.
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

CHANGED = ('app.bunny_chat', 'app.bunny_persona', 'app.bunny_puppet_tools', 'app.bunny_tools',
           'exports.background_exports_ui', 'exports.effect_frames', 'exports.effect_stream',
           'exports.parallel_video_export', 'exports.picture_notices', 'exports.roughcut_windows',
           'exports.studio_export_ui', 'exports.studio_render_queue', 'local_mcp.production_puppet',
           'local_mcp.puppet_observer', 'local_mcp.puppet_tools', 'media.sam2_engine', 'puppet.ai_fill', 'puppet.ai_layers',
           'puppet.ai_pose', 'puppet.face_lines', 'puppet.picture', 'puppet.see_through', 'puppet.see_through_runtime',
           'recognition.lama_inpaint', 'studio.puppet_auto_faces', 'studio.puppet_decompose', 'studio.puppet_import',
           'studio.puppet_layer_guide', 'studio.puppet_split_canvas', 'studio.puppet_split_layers',
           'studio.puppet_stage_card',
           # 「添加标点」 (2e5754ea 68d14ab1 3b3f9f6a)
           'caption_style.studio_style_controller', 'exports.studio_subtitle_export', 'studio.caption_editor',
           'studio.caption_split_editor', 'studio.cooperative_find', 'studio.cue_list_inline_edit',
           'studio.studio_cue_controller', 'studio.studio_cue_table', 'studio.studio_find_replace',
           'studio.studio_punctuation', 'studio.studio_speaker_manager', 'studio.subtitle_text_targets',
           'studio.text_edit_submission', 'studio.text_search_snapshot', 'studio.timeline_inline_edit',
           'studio.timeline_paint', 'subtitle_rules.punctuation_style', 'timeline.studio_commands',
           # the timeline bar (2026-12-14)
           'studio.studio_toolbar_layout', 'studio.timeline_new_layer', 'studio.timeline_zoom_slider')
INSTALL_S = 480


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook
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
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(50)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 木偶拆层、See-through、添加标点和工具栏改动的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def registered():
        from ..puppet import see_through, see_through_runtime as rt
        root = rt.install_root()
        lock = json.loads((root / 'dependencies.lock.json').read_text('utf-8'))['environments'].get('see_through', {})
        files = rt.load_lock()['packages']
        check('R: 依赖锁登记了 See-through 的运行环境，文件清单和登记的指纹对得上',
              lock.get('kind') == 'component' and lock.get('python') == rt.PYTHON
              and lock.get('files_sha256', '')[:12] == rt.lock_id() and len(files) >= 60,
              dict(kind=lock.get('kind'), python=lock.get('python'), id=rt.lock_id(), files=len(files)))
        present = {name: (root / name).is_file() for name in (rt.LOCK, rt.INSTALLER, 'scripts/setup_managed_backend.ps1',
                                                               'scripts/see_through_worker.py')}
        check('R: 安装脚本、安装器和 worker 都在包里', all(present.values()) and rt.available()
              and see_through.worker_script().is_file(), present)

    def offered():
        from ..puppet import see_through, see_through_runtime as rt
        state = see_through.status()
        result['metrics']['download_gb'] = round(see_through.download_size() / 1e9, 2)
        check('S: 什么都没装时 See-through 是一次下载（连运行环境）', state == 'no-model' and not rt.runtime_python()
              and see_through.runtime_bytes() > 0, dict(status=state, runtime=see_through.runtime_bytes(),
                                                        size=see_through.download_size()))

    def toolbar():
        from ..studio import puppet_entry
        from ..studio.studio_toolbar_layout import CommandBar
        page = window.studio_page
        window.open_studio_project(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        opened = wait(120000, lambda: page.project is not None and page.isVisible()
                      and not window._studio_loading_session.active and page._readiness.ready)
        if not check('T: 工程在工作台里打开', opened):
            return
        page.volume_slider.setValue(0)
        bar = page.new_layer_button
        while bar is not None and not isinstance(bar, CommandBar):
            bar = bar.parentWidget()
        names = ['new_text_button', 'new_shape_button', 'new_paint_button', 'new_layer_button']
        if puppet_entry.entry_visible():
            names.insert(3, 'puppet_tool_button')

        def rows():
            # Pills of one row are centred on it, so their tops differ by a few pixels: a new row starts below the last.
            count, bottom = 0, -1
            for widget in sorted((item.widget() for item in bar.layout().items if item.widget() is not None
                                  and not item.widget().isHidden()), key=lambda w: w.y()):
                count += widget.y() >= bottom
                bottom = max(bottom, widget.y() + widget.height())
            return count

        # 1904: a maximised window on a 1920 screen, the user's; 2400: a wider screen.
        for width in (1904, 2400):
            window.resize(width, 980)
            wait(1500)
            if window.width() != width and width > 1904:
                # Windows may keep a window from growing past the screen: then there is nothing to look at.
                result['metrics'][f'toolbar_rows_{width}'] = f'not run: the window stays {window.width()} wide'
                continue
            shown = {name: bool(getattr(page, name, None) is not None and getattr(page, name).isVisible())
                     for name in names}
            counted = rows() if bar is not None else None
            result['metrics'][f'toolbar_rows_{width}'] = counted
            if bar is not None:
                top = bar.mapTo(window, bar.rect().topLeft())
                window.grab().copy(0, top.y() - 4, window.width(), bar.height() + 8).save(str(output / f'toolbar-{width}.png'))
                result['shots'].append(f'toolbar-{width}.png')
            check(f'T: 窗口 {width} 宽时文字、形状、画笔、木偶按钮都在时间轴工具栏上，工具栏一行',
                  window.width() == width and all(shown.values()) and counted == 1,
                  dict(width=window.width(), shown=shown, rows=counted, puppet_entry=puppet_entry.entry_visible()))
        page.undo_stack.setClean()

    def installs():
        from ..puppet import see_through, see_through_runtime as rt
        seed = json.loads((output / 'see-through-seed.json').read_text('utf-8'))
        wheel = Path(seed['wheel'])
        torch = rt.load_lock()['packages'].get('torch')
        if not wheel.is_file() or torch is None:
            result['metrics']['install'] = f'not run: no cached torch wheel at {wheel} (never downloaded in a check)'
            return
        target = rt.cache_path(torch)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not (target.is_file() and target.stat().st_size == wheel.stat().st_size):
            shutil.copyfile(wheel, target)
        result['metrics']['to_fetch_mb'] = round(rt.download_bytes() / 1e6, 1)
        for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy', 'ALL_PROXY', 'all_proxy'):
            os.environ.pop(name, None)                        # this step needs the network; the rest stays offline
        steps, done = [], {}

        def told(step, got=0, total=0):
            if not steps or steps[-1] != step:
                steps.append(step)

        def work():
            try:
                rt.install(told, timeout=INSTALL_S)
                done['ok'] = True
            except Exception as error:  # noqa: BLE001
                done['error'] = f'{type(error).__name__}: {" ".join(str(error).split())}'[:600]

        began = time.monotonic()
        threading.Thread(target=work, daemon=True).start()
        wait((INSTALL_S + 30) * 1000, lambda: bool(done))
        result['metrics']['install_s'] = round(time.monotonic() - began, 1)
        folder = rt.runtime_folder()
        marker = {}
        if (folder / rt.MARKER).is_file():
            marker = json.loads((folder / rt.MARKER).read_text('utf-8'))
        check('I: 从包里装好 See-through 的运行环境，自检认到显卡', done.get('ok') and rt.ready(folder)
              and marker.get('torch', '').endswith('+cu128') and bool(marker.get('card')),
              dict(done=done, steps=steps, marker=marker))
        python = see_through.runtime_python()
        check('I: 装好之后 See-through 自己找到这个运行环境', bool(python) and Path(python).is_file()
              and Path(python).is_relative_to(folder) and see_through.status() == 'no-model',
              dict(python=python, status=see_through.status(), size=see_through.download_size()))

    def run_all():
        try:
            window.showNormal()
            window.resize(1400, 900)
            wait(1500)
            for step in (imports, registered, offered, toolbar, installs):
                began = time.monotonic()
                try:
                    step()
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save_result()
            window.grab().save(str(output / 'window.png'))
            result['shots'].append('window.png')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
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
