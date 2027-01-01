"""Offline W2 comparison on a private Windows desktop, against the checkout in cwd."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter
import traceback

ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT))


def summary(values):
    return dict(samples=values, n=len(values), p50=statistics.median(values),
                p95=sorted(values)[math.ceil(.95 * len(values)) - 1], maximum=max(values))


def load():
    import psutil
    gpu = subprocess.run(['nvidia-smi', '--query-gpu=name,utilization.gpu,utilization.memory,memory.used',
                          '--format=csv,noheader'], capture_output=True, timeout=8, check=True, text=True)
    return dict(cpu_percent=psutil.cpu_percent(interval=.3), gpu=gpu.stdout.strip(),
                memory_percent=psutil.virtual_memory().percent)


def fixture(home, tools):
    from twobyteasr.projects.studio_project import (
        StudioCue, StudioMedia, SubtitleProject, hydrate_media_contract, save_project,
    )
    from twobyteasr.studio.studio_helpers import probe_media_identity

    media = home / 'grid.mp4'
    subprocess.run([str(tools / 'ffmpeg/bin/ffmpeg.exe'), '-nostdin', '-loglevel', 'error', '-f', 'lavfi',
                    '-i', 'smptebars=size=320x180:rate=10:duration=1000', '-an', '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', '-threads', '2', '-preset', 'ultrafast', str(media)],
                   timeout=40, check=True)
    project = SubtitleProject(media=StudioMedia(str(media), duration_ms=1_000_000, width=320, height=180))
    for i in range(10_000):
        # 200 historical ranges were deleted. No surviving cue owns their evidence.
        ref = f'segment:{i}'
        cue = StudioCue(f'w{i}', i * 100, i * 100 + 100, f'万句工程 第 {i+1} 句',
                        evidence_refs=[ref] if i % 50 else [])
        project.cues.append(cue)
        project.asr_evidence[ref] = dict(start_ms=cue.start_ms, end_ms=cue.end_ms, text=cue.text,
                                         caption_arbitration={'processing_identity': {'polish_record_id': str(i)}})
    hydrate_media_contract(project, probe_media_identity(str(media)))
    return save_project(project, home / 'w2.2byteproj'), hashlib.sha256(media.read_bytes()).hexdigest()


def capture(widget, home, name):
    """Capture only the tested native window. Reject an unpainted or uniform frame."""
    import numpy as np
    from PySide6.QtGui import QImage

    shot = widget.screen().grabWindow(int(widget.winId()))
    image = shot.toImage().convertToFormat(QImage.Format_RGBA8888)
    assert widget.isVisible() and not image.isNull()
    rgb = np.frombuffer(image.constBits(), np.uint8).reshape(-1, 4)[:, :3]
    assert rgb.std() > 3, name
    assert image.save(str(home / f'{name}.png'))
    return hashlib.sha256(image.constBits()).hexdigest()


def wait(app, condition, seconds=45):
    from PySide6.QtTest import QTest
    end = perf_counter() + seconds
    while not condition():
        if perf_counter() > end:
            raise TimeoutError([w.windowTitle() for w in app.topLevelWidgets() if w.isVisible()])
        QTest.qWait(3)
    app.processEvents()


def masks(app, home):
    import numpy as np
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QWidget
    from twobyteasr.playback.masked_picture import adjustment_result
    from twobyteasr.timeline.object_masks import Key, Shape, ObjectMask

    class Monitor(QWidget):
        frame = None
        displayed = 0

        def paintEvent(self, _event):
            if self.frame is not None:
                with QPainter(self) as painter:
                    painter.drawImage(self.rect(), self.frame)
                self.displayed += 1

    size = 3840, 2160
    rng = np.random.default_rng(20270101)

    def image():
        array = rng.integers(0, 256, (*size[::-1], 4), np.uint8)
        return QImage(array.data, *size, 4*size[0], QImage.Format_RGBA8888).copy()

    original, graded = image(), image()
    rect = Key(0, Shape.box('rect', (.4, .35, .59, .56)))
    ellipse = Key(0, Shape.box('ellipse', (.48, .45, .63, .65)))
    end = Key(1000, Shape.box('ellipse', (.42, .29, .54, .59)))
    monitor = Monitor()
    monitor.resize(960, 540)
    monitor.show()
    wait(app, lambda: monitor.windowHandle().isExposed())
    results = {}
    for scenario, keys in [('static', (ellipse,)), ('moving', (ellipse, end))]:
        records = [ObjectMask('a', (rect,), use='adjust', feather=8).to_dict(),
                   ObjectMask('b', keys, use='adjust', feather=12).to_dict()]
        display, compose, hashes = [], [], {}
        for frame in range(24):
            paints = monitor.displayed
            start = perf_counter()
            monitor.frame = adjustment_result(original, graded, records, frame*40, 2160)
            compose.append((perf_counter()-start)*1000)
            monitor.repaint()
            app.processEvents()
            display.append((perf_counter()-start)*1000)
            assert monitor.displayed > paints
            if frame in (0, 11, 23):
                hashes[frame] = hashlib.sha256(monitor.frame.constBits()).hexdigest()
        results[scenario] = dict(compose_ms=summary(compose), preview_ms=summary(display),
                                 fps=1000/statistics.mean(display), rgba_sha256=hashes,
                                 screen=capture(monitor, home, f'4k-{scenario}'))
    monitor.close()
    return results


def recovery(app, page, home):
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from unittest.mock import patch
    from twobyteasr.app import stage_retry_ui
    report = dict(job_id='w2', polishing_summary=dict(fallback_ids=[str(i) for i in range(0, 10000, 50)]))
    samples, screenshots, errors = [], [], []
    for index in range(3):
        def inspect():
            dialog = page._stage_retry_dialog
            try:
                assert dialog._retry_tasks.topLevelItemCount() == 200
                assert dialog._retry_tasks.topLevelItem(0).text(1) == '缺少输入'
                dialog.repaint()
                app.processEvents()
                samples.append((perf_counter()-start)*1000)
                screenshots.append(capture(dialog, home, f'recovery-{index}'))
            except Exception:
                errors.append(traceback.format_exc())
            finally:
                dialog.reject()

        with patch.object(stage_retry_ui.StageRetryThread, 'start', side_effect=AssertionError) as forbidden:
            start = perf_counter()
            QTimer.singleShot(0, page, inspect)
            stage_retry_ui.open_failed_stage_review(page, report)
            forbidden.assert_not_called()
        assert not errors, errors
        QTest.qWait(200)
    return dict(ms=summary(samples), screen=screenshots, tasks=200, api_calls=0)


def run(home, tools, result):
    from scripts import unified_sandbox
    unified_sandbox.install(home)
    import subtitle_core
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QPalette, QColor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.app import ui, ui_zoom
    from twobyteasr.design import theme_manager, theme_scopes
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.test_isolation import require_isolated_paths

    require_isolated_paths('W2')
    app = QApplication([])
    assert app.platformName() == 'windows'
    assert Path(QSettings('2ByteASR', '2ByteASR').fileName()).resolve().is_relative_to(home)
    ui._register_bundled_fonts()
    app.setFont(ui._app_font())
    theme_manager.apply_theme('grape', app)
    path, result['media_sha256'] = fixture(home, tools)
    result['platform'] = app.platformName()
    result['load_before'] = load()
    print('measuring 4K masks', flush=True)
    result['mask'] = masks(app, home)
    window = ui.MainWindow([], subtitle_core, object(), None)
    try:
        window._ui_zoom = ui_zoom.install(app, window)
        theme_scopes.refresh(window)
        window.setGeometry(40, 40, 1440, 900)
        window.show()
        QTest.qWait(600)
        result['widgets'] = len(window.findChildren(QWidget))
        result['screens'] = dict(initial=capture(window, home, 'home'))
        for kind, values in [('theme', ('warm', 'slate', 'grape')), ('zoom', (110, 120, 100))]:
            elapsed, gaps = [], []
            for value in values:
                start = perf_counter()
                if kind == 'theme':
                    theme_manager.request_theme(value, app)
                    wait(app, lambda: app._applied_theme_key == value and not app._theme_update_pending)
                    theme = theme_manager.theme_definition(value)
                    assert app.palette().color(QPalette.Window) == QColor(theme.app_background)
                else:
                    window._ui_zoom.request(value)
                    wait(app, lambda: ui_zoom.zoom_percent() == value and window.property('_uiZoomApplied') == value)
                window.repaint()
                app.processEvents()
                elapsed.append((perf_counter()-start)*1000)
                assert window._theme_component_key[0] == app._applied_theme_key
                assert window._theme_component_key[2] == ui_zoom.zoom_percent()
                result['screens'][value] = capture(window, home, f'{kind}-{value}')
                until = perf_counter() + .55
                pauses = []
                while perf_counter() < until:
                    tick = perf_counter()
                    QTest.qWait(5)
                    pauses.append((perf_counter()-tick)*1000)
                gaps.append(max(pauses))
            result[kind] = dict(ms=summary(elapsed), post_paint_gap_ms=summary(gaps))
        print('opening 10k project', flush=True)
        start = perf_counter()
        window.open_studio_project(str(path), mode='edit', source='w2')
        wait(app, lambda: window.built_page('studio') is not None)
        page = window.studio_page
        wait(app, lambda: page.project is not None and page._readiness.ready and page.isVisible())
        assert attached(page.project) and len(page.project.cues) == 10_000
        window.repaint()
        app.processEvents()
        result['open_ms'] = (perf_counter()-start)*1000
        result['screens']['studio'] = capture(window, home, 'studio')
        QTest.qWait(500)
        print('opening recovery panel', flush=True)
        result['recovery'] = recovery(app, page, home)
        result['load_after'] = load()
    finally:
        window.close()
        QTest.qWait(300)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, required=True)
    parser.add_argument('--worker', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    from scripts.unified_sandbox import BASE
    home = BASE / 'opt-w2-ui' / output.stem
    if 'tmp' not in {p.lower() for p in output.parts} or home.resolve() != home or output.suffix != '.json':
        raise ValueError('Use a fresh JSON path below tmp')
    worker = args.worker.resolve(strict=True)
    tools = args.tools.resolve(strict=True)
    if not args.child:
        from scripts.isolated_windows_desktop import run_on_desktop
        if output.exists():
            raise FileExistsError(output)
        home.mkdir(parents=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('TWOBYTE', '2BYTEASR_'))}
        env.update(TWOBYTEASR_TEST_ROOT=str(home), TWOBYTE_UNIFIED_HOME=str(home),
                   TWOBYTE_DOCUMENT_EXE=str(worker), TWOBYTE_UNIFIED_STUDIO='1', TUBAI_JOURNAL_MODE='native',
                   TWOBYTEASR_MPV=str(tools / 'mpv/mpv.exe'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                   TWOBYTEASR_DISABLE_UPDATE_CHECK='1', LOCALAPPDATA=str(home / 'local'),
                   QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONPATH=str(ROOT),
                   PATH=str(tools / 'ffmpeg/bin') + os.pathsep + env['PATH'],
                   **{'2BYTEASR_USER_DATA_ROOT': str(home / 'local')})
        command = [sys.executable, '-B', '-X', 'utf8', Path(__file__).resolve(), *sys.argv[1:], '--child']
        started = perf_counter()
        code = run_on_desktop(command, cwd=ROOT, env=env, output=home, timeout=180)
        print('exit', code, 'elapsed', round(perf_counter()-started, 2), 's', flush=True)
        if (home / 'result.json').is_file():
            output.write_bytes((home / 'result.json').read_bytes())
        return code
    assert os.environ['TWOBYTEASR_TEST_ROOT'] == str(home)
    result = dict(root=str(ROOT), evidence=str(home), worker_sha256=hashlib.sha256(worker.read_bytes()).hexdigest())
    try:
        run(home, tools, result)
        result['ok'] = True
    except Exception:
        result['error'] = traceback.format_exc()
        raise
    finally:
        (home / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')


if __name__ == '__main__':
    raise SystemExit(main())
