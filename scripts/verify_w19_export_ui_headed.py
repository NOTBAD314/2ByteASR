"""Private Windows desktop. Open a synthetic 21-minute edit through the Studio export button."""
from __future__ import annotations

import argparse
import cProfile
import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
clock = time.perf_counter


def run(options):
    sys.path.insert(0, str(options.tree))
    import unified_sandbox
    unified_sandbox.TREE = options.tree
    unified_sandbox.install(options.output)
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtCore import QSettings, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from scripts.verify_document_matched import fixture
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.playback import playback_gc_budget
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.exports import studio_render, studio_export_ui
    from twobyteasr.exports.export_setup_page import ExportSetupPage
    from twobyteasr.exports.export_running_page import PercentLabel
    from twobyteasr.exports.render_lifecycle import join_workers
    from twobyteasr.system.platform_media import ffmpeg_tool
    out = options.output
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(out / 'qsettings'))
    app = QApplication([])
    assert app.platformName() == 'windows'
    app.setQuitOnLastWindowClosed(False)
    playback_gc_budget.install_gui_thread_collector(app)
    apply_application_theme(app)
    errors, samples, paints, beats, first_paint = [], [], [], [], []

    def fail(*args):
        traceback.print_exception(*args)
        errors.append(str(args[1]))

    sys.excepthook = fail
    # No account tools or remote model lookups in an export benchmark.
    SubtitleStudioPage._start_ai_provider_probe = lambda *a, **kw: None
    paint = PercentLabel.paintEvent

    def measured_paint(label, event):
        start = clock()
        paint(label, event)
        paints.append(round(1000 * (clock()-start), 4))

    PercentLabel.paintEvent = measured_paint
    setup_paint = ExportSetupPage.paintEvent

    def paint_setup(widget, event):
        setup_paint(widget, event)
        if not first_paint:
            first_paint.append(clock())

    ExportSetupPage.paintEvent = paint_setup
    pulse = QTimer()
    pulse.setTimerType(Qt.PreciseTimer)
    pulse.timeout.connect(lambda: beats.append(clock()))
    pulse.start(5)

    def pump(condition, seconds=40):
        stop = clock()+seconds
        while True:
            app.processEvents()
            if errors or clock() > stop:
                raise RuntimeError(errors or 'timeout waiting for the window')
            if condition():
                return
            time.sleep(.002)

    def settle(seconds):
        until = clock()+seconds
        pump(lambda: clock() >= until, seconds+10)

    def capture(name):
        assert page.windowHandle().isExposed()
        shot = page.grab()
        assert shot.save(str(out/f'{name}.png'))
        assert shot.scaledToWidth(1250, Qt.SmoothTransformation).save(str(out/f'{name}-view.png'))

    data = fixture(str(options.media), options.rows, 315)
    data['media'].update(width=1920, height=1080)
    data['media_pool'][0]['video_metadata'].update(width=1920, height=1080, fps=60)
    for index, cue in enumerate(data['cues']):
        cue['text'] = f'蓝色天马飞过云层 · 第 {index} 句'
    path = out / 'writer' / 'W19.2byteproj'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), 'utf8')
    if not options.cold:
        studio_render.scan_encoder_capabilities(ffmpeg_tool())
    page = SubtitleStudioPage()
    page.resize(1680, 944)
    page.show()
    page.activateWindow()
    ready = []
    try:
        from twobyteasr.studio.unified_open import isolated_home
        assert path.resolve().is_relative_to(isolated_home())
        def check_modal():
            modal = app.activeModalWidget()
            if modal:
                errors.append(modal.windowTitle() + ' ' + getattr(modal, 'text', lambda: '')())
                modal.reject()
        modal_watch = QTimer(page)
        modal_watch.timeout.connect(check_modal)
        modal_watch.start(400)
        page.open_project(path, on_ready=lambda: ready.append(True))
        pump(lambda: ready, 90)
        assert attached(page.project) is not None
        settle(1.5)
        print('Studio ready', flush=True)
        for i in range(options.repeat):
            w = None
            if options.profile and not i:
                profile = cProfile.Profile()
                profile.enable()
            beats.clear()
            first_paint.clear()
            began = clock()
            beats.append(began)
            assert page.studio_render_button.isEnabled() and page.studio_render_button.isVisible()
            QTest.mouseClick(page.studio_render_button, Qt.LeftButton)
            returned = clock()
            assert page.export_workspace is not None, 'Export failed to open, see studio-open.log'
            pump(lambda: page.export_workspace is not None and page.export_workspace.isVisible())
            w = page.export_workspace
            app.processEvents()
            shown = clock()
            if options.profile and not i:
                profile.disable()
                profile.dump_stats(str(out/'open.pstats'))
            pump(lambda: not w._preflight.pending)
            checked = clock()
            assert not w._preflight.error, w._preflight.error
            assert first_paint and w.export_button.isEnabled() and w.encoder_preset.isVisible()
            settle(.25)
            gaps = [b-a for a, b in zip(beats, beats[1:])]
            sample = dict(click_ms=round(1000*(returned-began), 3),
                          paint_setup_ms=round(1000*(first_paint[0]-began), 3),
                          visible_ms=round(1000*(shown-began), 3),
                          checked_ms=round(1000*(checked-began), 3),
                          pause_ms=round(1000*max(gaps, default=0), 3),
                          setup_ms=w._setup_ms, run_ms=getattr(w, '_run_pages_ms', None))
            print('open', sample, flush=True)
            if i == 0:
                capture('setup')
                w.encoder_preset.showPopup()
                settle(.08)
                assert w.encoder_preset.view().isVisible()
                w.encoder_preset.hidePopup()
                settle(.15)
                for mode in ('subtitles', 'audio', 'video'):
                    switched = clock()
                    w.output_kind.setCurrentIndex(w.output_kind.findData(mode))
                    sample[mode+'_switch_ms'] = round(1000*(clock()-switched), 3)
                    settle(.18)
                    assert w.page.kind == mode
                    if mode == 'subtitles':
                        assert w.page.subtitles.isVisible()
                        pump(lambda: '蓝色天马' in w.page.subtitles.text.toPlainText(), 15)
                        capture('subtitles')
                    if mode == 'audio':
                        assert w.audio_delivery.isVisible()
                        capture('audio')
            w._export_project = w._preflight.checked.source
            start = clock()
            w._prepare_run_pages()
            w.pages.setCurrentWidget(w.exporting_page)
            w.exporting_page.begin_run()
            app.processEvents()
            sample['begin_run_ms'] = round(1000*(clock()-start), 3)
            paints.clear()
            for j in range(32):
                w._progress_target = 40 + j//8
                w._stage_percent = 40 + j//8
                w._paint_progress_copy(dict(stage=studio_export_ui.STAGE_ENCODE,
                    frame=str(30240+j), fps='250', speed='4.16x', out_time_ms=str(504000000+j*16667)))
                w._tick_progress()
                app.processEvents()
                w.render_percent.repaint()
            assert paints and w.render_percent.isVisible() and w.render_percent.text() == '43%'
            sample.update(paint_ms=list(paints))
            if i == 0:
                capture('running')
            samples.append(sample)
            page._close_export_workspace()
            settle(.36)
            (out/'result.json').write_text(json.dumps(dict(tree=str(options.tree), rows=options.rows,
                samples=samples, errors=errors), ensure_ascii=False, indent=2), 'utf8')
            assert not errors
    finally:
        page.close_page()
        page.close()
        join_workers(studio_render.cancel_encoder_scans(), time.monotonic()+5)
        app.processEvents()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tree', type=Path, default=ROOT)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--worker', type=Path, required=True)
    parser.add_argument('--media', type=Path, required=True)
    parser.add_argument('--rows', type=int, default=10000)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--profile', action='store_true')
    parser.add_argument('--cold', action='store_true')
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    if args.child:
        return run(args)
    from isolated_windows_desktop import run_on_desktop
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    tree = args.tree.resolve(strict=True)
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(out/'writer'/'data'), TWOBYTE_UNIFIED_STUDIO='1',
               TWOBYTEASR_MPV=str((ROOT/'tools'/'mpv'/'mpv.exe').resolve(strict=True)),
               TWOBYTE_UNIFIED_HOME=str(out/'writer'), TWOBYTE_DOCUMENT_EXE=str(args.worker.resolve(strict=True)),
               QT_QPA_PLATFORM='windows', PYTHONDONTWRITEBYTECODE='1', LOCALAPPDATA=str(out/'local'),
               APPDATA=str(out/'roaming'), **{'2BYTEASR_USER_DATA_ROOT': str(out/'user')})
    command = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--tree', tree,
               '--output', out, '--worker', args.worker.resolve(), '--media', args.media.resolve(strict=True),
               '--rows', str(args.rows), '--repeat', str(args.repeat)]
    if args.cold:
        command.append('--cold')
    if args.profile:
        command.append('--profile')
    return run_on_desktop(command, cwd=tree, output=out, env=env, timeout=360)


if __name__ == '__main__':
    raise SystemExit(main())
