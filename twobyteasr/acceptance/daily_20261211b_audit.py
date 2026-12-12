"""Real-window check of the second 12-11 daily: the branch since the 01:14 daily (684bc975).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261211b`` (isolated data, offline, from
``scripts/verify_daily_20261211b_headed.py``; source or frozen) on the 3D demo scene of
``daily-20261210``. Pointer and keyboard are never used. New since the 01:14 daily: shape layers
step 2 (presets, one-click animations, pen), 兔白's purr / sound styles / pointer games, and puppet
fixes that stay dormant.

* Z: nothing of the puppet engine is loaded and no optional component is offered (zero burden).
* imports: every ``twobyteasr`` module changed or added since that daily imports.
* engine: the 3D engine loads (from inside the package when frozen) and opens an adapter.
* S: whichever way this build goes — with the media pool's 「新建 → 形状图层」 entry: the shape
  kernel (``twobyte_gpu.render_shapes``) is in the package and 「矩形」 adds a layer that mpv draws;
  without it: neither the menu nor the type filter offers shapes.
* B1–B3: 兔白's sounds (``bunny_sound_audit``): the packaged sound bank, her audio process opening
  the device on its own and taking purr breaths in two styles and a fade, the 「兔白声音风格」 setting.
* P4: playing 2 s moves the picture.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = (
    'app.application_settings_ui', 'app.bunny_chat', 'app.bunny_errands', 'app.bunny_permissions',
    'app.bunny_pointer_games', 'app.bunny_puck', 'app.bunny_sfx', 'app.bunny_sound_recipes', 'app.bunny_touch',
    'app.mascot_audio', 'app.tour_mascot', 'design.bunny_mascot', 'design.bunny_moves',
    'studio.picture_editor_keys', 'studio.shape_canvas_geometry', 'studio.shape_canvas_tools', 'studio.shape_card',
    'studio.shape_card_widgets', 'studio.shape_pen_editor', 'studio.shape_preset_widgets',
    'studio.shape_select_tool', 'studio.shape_style_popover', 'studio.studio_ui', 'studio.studio_workspace',
    'timeline.content_shapes', 'timeline.shape_presets',
)


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    hook = sys.excepthook
    began_all = time.monotonic()
    puppet_at_start = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def inside_bundle(path) -> bool:
        if not result['frozen']:
            return True
        bundle = str(getattr(sys, '_MEIPASS', '') or '')
        return bool(bundle and path) and Path(path).resolve().is_relative_to(Path(bundle).resolve())

    def seek(page, ms):
        page.video.set_paused(True)
        page._seek(ms / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        if abs(int(page.timeline.playhead_ms) - ms) > 40:
            page.timeline.set_playhead(ms)
        settle(300)

    def preview(page, name):
        """What mpv shows (the picture alone), saved as ``name``.png; None when no file came."""
        settle(900)
        path = output / f'{name}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        settle(4000, until=path.is_file)
        if path.is_file():
            result['shots'].append(path.name)
            return path
        return None

    # ------------------------------------------------------------------ Z: zero burden
    def z_zero_burden(_page):
        from ..local_models import optional_components
        offered = list(optional_components.downloadable())
        loaded = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))
        check('Z: 木偶引擎模块没有载入，也没有可下载的扩展组件（木偶入口不出现）',
              not puppet_at_start and not loaded and not offered,
              dict(at_start=puppet_at_start, now=loaded, offered=[str(item) for item in offered][:5]))

    # ------------------------------------------------------------------ imports
    def imports(_page):
        failed = {}
        began = time.monotonic()
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        result['metrics']['imports_s'] = round(time.monotonic() - began, 2)
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    # ------------------------------------------------------------------ engine
    def engine(_page):
        import threading
        from ..playback import gpu_engine
        done = threading.Event()
        threading.Thread(target=lambda: (gpu_engine.shared(), done.set()), name='acceptance-engine', daemon=True).start()
        settle(30000, until=done.is_set)
        status = gpu_engine.status()
        result['metrics']['engine'] = status
        module = str(status.get('module') or '')
        check('engine: 3D 内核能载入（冻结时从包内）并打开图形适配器',
              status.get('loaded') and status.get('engine') and inside_bundle(module) and status.get('adapter'),
              dict(module=module, adapter=status.get('adapter'), error=status.get('error')))

    # ------------------------------------------------------------------ S: shape layers, either way
    def s_shapes(page):
        from ..i18n import tr
        panel = page.media_pool_panel
        menu = panel.build_context_menu()
        new = next((a.menu() for a in menu.actions() if a.menu() is not None and a.menu().title() == tr('新建')), None)
        shapes = None if new is None else next(
            (a.menu() for a in new.actions() if a.menu() is not None and a.menu().title() == tr('形状图层')), None)
        kinds = [key for key, _label in type(panel)._KINDS]
        released = shapes is not None
        result['metrics']['shape_entry_released'] = released
        if not released:
            menu.deleteLater()
            check('S: 这版不放「形状图层」：素材池「新建」和类型筛选里都没有', 'shape' not in kinds, dict(kinds=kinds))
            return
        from ..playback import content_layer
        from ..timeline import content_shapes as cs
        loaded = content_layer.module()
        kernel = dict(identity=content_layer.identity(), file=getattr(loaded, '__file__', None))
        check('S: 放出「形状图层」：动效内核有 render_shapes（冻结时在包内），类型筛选也有形状',
              loaded is not None and inside_bundle(kernel['file']) and 'shape' in kinds, dict(kinds=kinds, **kernel))
        seek(page, 2000)
        plain = preview(page, 's-plain-2000')
        before = {clip.id for track in page.project.video_tracks for clip in track.clips}
        steps = page.undo_stack.index()
        seek(page, 1000)
        rect = next((a for a in shapes.actions() if a.text() == tr('矩形')), None)
        labels = [a.text() for a in shapes.actions()]
        if rect is not None:
            rect.trigger()
        menu.deleteLater()
        settle(1500)
        added = [clip for track in page.project.video_tracks for clip in track.clips if clip.id not in before]
        doc = ((added[0].effects or {}).get(cs.KEY) or {}).get('doc', {}) if len(added) == 1 else {}
        seek(page, 2000)
        page.timeline.setFocus()
        drawn = preview(page, 's-rect-2000')
        changed = dict(changed_share=None, red=None)
        if plain is not None and drawn is not None:
            import numpy as np
            from PySide6.QtGui import QImage

            def pixels(path):
                image = QImage(str(path)).convertToFormat(QImage.Format.Format_RGB888)
                row = image.bytesPerLine()
                data = np.frombuffer(image.constBits(), np.uint8)[:row * image.height()]
                return data.reshape(image.height(), row)[:, :image.width() * 3].reshape(image.height(), image.width(), 3)
            a, b = pixels(plain).astype(int), pixels(drawn).astype(int)
            if a.shape == b.shape:
                moved = np.abs(a - b).sum(axis=2) > 60
                changed['changed_share'] = round(float(moved.mean()), 4)
                if moved.any():
                    mean = b[moved].mean(axis=0)
                    changed['red'] = [round(float(v)) for v in mean]
        result['metrics']['shape_rect'] = dict(menu=labels, added=len(added), items=len(doc.get('items', ())), **changed)
        red = changed['red']
        check('S: 「新建 → 形状图层 → 矩形」加一层，播放器里画出红色矩形',
              len(added) == 1 and len(doc.get('items', ())) == 1 and (changed['changed_share'] or 0) > .005
              and red is not None and red[0] > red[1] + 40 and red[0] > red[2] + 40,
              result['metrics']['shape_rect'])
        while page.undo_stack.index() > steps:
            page.undo_stack.undo()
        settle(600)

    # ------------------------------------------------------------------ B: 兔白's sounds
    def bunny_sounds(_page):
        from .bunny_sound_audit import run
        run(window, output, check, settle, result)

    # ------------------------------------------------------------------ P4: playback
    def p4_playback(page):
        canvas = page.video
        if hasattr(page, 'volume_slider'):
            page.volume_slider.setValue(0)
        seek(page, 3000)
        clock = lambda: float(canvas._playback_clock.presentation_position_ms())  # noqa: E731
        before = clock()
        page._toggle_playback()
        started = settle(8000, until=lambda: not canvas._paused and clock() > before + 100)
        settle(2000)
        after = clock()
        if not canvas._paused:
            page._toggle_playback()
        settle(800)
        detail = dict(started=started, played_ms=round(after - before))
        result['metrics']['p4'] = detail
        check('P4: 播放 2 秒画面照常前进', started and detail['played_ms'] >= 1500, detail)

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            result['metrics']['opened_s'] = round(time.monotonic() - began_all, 1)
            check('工程在工作台里打开', opened)
            if opened:
                page = studio()
                settle(3000)
                for step in (z_zero_burden, imports, engine, s_shapes, bunny_sounds, p4_playback):
                    step_began = time.monotonic()
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - step_began, 1)
                    save()
                window.grab().save(str(output / 'studio.png'))
                result['shots'].append('studio.png')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
