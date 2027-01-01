"""Actual export button, encoder, four-range job, live progress and completion on a private desktop."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(movie, out, *, cold=False, cpu_retry=False):
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.exports import studio_render
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.system.platform_media import ffmpeg_tool
    from scripts.verify_w19_many_cut_export import edit

    app = QApplication([])
    apply_application_theme(app)
    assert app.platformName() == 'windows'
    errors, seen, finished = [], [], []
    def failed(kind, value, stack):
        traceback.print_exception(kind, value, stack)
        errors.append(str(value))
    sys.excepthook = failed

    def settle(seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            app.processEvents()
            time.sleep(.005)

    def capture(name):
        assert w.windowHandle().isExposed()
        picture = w.grab()
        assert picture.save(str(out/(name+'.png')))
        assert picture.scaledToWidth(1240, Qt.SmoothTransformation).save(str(out/(name+'-view.png')))

    if cold:
        assert studio_render.load_encoder_capabilities(ffmpeg_tool()) is None
    else:
        available = studio_render.scan_encoder_capabilities(ffmpeg_tool())
        assert 'h264_nvenc' in available['available_by_codec']['h264']
    project = edit(movie, 6, 2000) if cpu_retry else edit(movie, 252, 500)
    w = StudioExportWorkspace(project, '', project_path=out/'demo.2byteproj')
    w.resize(1580, 880)
    w.show()
    w.render_succeeded.connect(finished.append)
    w.render_failed.connect(errors.append)
    try:
        settle(.05 if cold else .4)
        w.directory.setText(str(out))
        w.filename.setText('W19-p2')
        for field, choice in ((w.encoder, 'auto' if cold else 'h264_nvenc'), (w.encoder_preset, 'turbo'), (w.fps, 60.),
                              (w.audio, 'aac'), (w.parallel_segments, 0)):
            index = field.findData(choice)
            assert index >= 0, choice
            field.setCurrentIndex(index)
        w.burn_captions.setChecked(True)
        w.quality_value.setValue(20)
        settle(.05 if cold else .4)
        settings = w._render_settings()
        if not cold:
            assert settings.encoder == 'h264_nvenc' and settings.preset == 'p2'
        assert w.export_button.isEnabled() and w.export_button.isVisible()
        capture('settings')
        if cpu_retry:
            # An injected NVENC failure exercises the real retry button. No
            # driver faults are induced. The second submission actually encodes.
            w._last_job = w._job(out/'not-published.mp4')
            w._last_job.export_context['failure'] = dict(category='nvenc', stage='encode',
                encoder='h264_nvenc', retry_cpu=True)
            w._show_failure('模拟 NVENC 初始化失败')
            settle(.25)
            assert w.cpu_retry_button.isVisible()
            capture('failure')
            QTest.mouseClick(w.cpu_retry_button, Qt.LeftButton)
            settle(.1)
            assert not w._running and w.encoder.currentData() == 'libx264'
            w.filename.setText('W19-cpu')
        pending = w._capabilities is None
        print('pending scan at click', pending, settings.encoder, flush=True)
        start = time.monotonic()
        QTest.mouseClick(w.export_button, Qt.LeftButton)
        assert w._running, w._last_failure
        shown = False
        while not finished and not errors and time.monotonic() - start < 310:
            app.processEvents()
            title = w.processing_title.text()
            if not seen or seen[-1][1] != title:
                seen.append([round(time.monotonic()-start, 3), title])
                print(seen[-1], flush=True)
            if not shown and ('CPU' if cpu_retry else 'NVENC') in title and w.render_percent.text().endswith('%') and w._progress_target >= 12:
                capture('encoding')
                shown = True
            time.sleep(.01)
        assert not errors and finished, errors or w._last_failure
        settle(.3)
        capture('complete')
        job = w._last_job
        meta = job.completion_metadata
        lanes = meta.get('parallel_segments', 1)
        assert shown and Path(finished[0]).is_file()
        if cpu_retry:
            assert meta['actual_encoder'] == 'libx264'
            assert '已改用 CPU' in w.success_meta.text() and '未回退' not in w.success_meta.text()
        else:
            assert meta['actual_encoder'] == 'h264_nvenc'
            assert job.settings.preset == 'p2' and job.settings.quality == (24 if cold else 20)
            assert any(f'{lanes} 路' in title and 'NVENC p2' in title for _, title in seen)
            assert not any('回退' in title or 'CPU' in title for _, title in seen)
            assert '已回退' not in w.success_meta.text()
        (out/'result.json').write_text(json.dumps(dict(titles=seen, lanes=lanes, encoder=meta['actual_encoder'],
            injected_failure=cpu_retry,
            scan_pending_at_click=pending, speed=job.settings.preset, quality=job.settings.quality,
            selection=meta.get('parallel_selection'), completion=w.success_meta.text(), file=finished[0],
            wall_s=time.monotonic()-start), default=str, ensure_ascii=False, indent=2), 'utf8')
    finally:
        if w._running:
            w._cancelled.set()
            end = time.monotonic()+20
            while w._running and time.monotonic() < end:
                settle(.1)
        w.release_preview()
        w.close()
        w.deleteLater()
        app.processEvents()


if __name__ == '__main__':
    media = Path(sys.argv[1]).resolve(strict=True)
    output = Path(sys.argv[2]).resolve()
    if '--child' in sys.argv:
        check(media, output, cold='--cold' in sys.argv, cpu_retry='--cpu-retry' in sys.argv)
    else:
        from isolated_windows_desktop import run_on_desktop
        output.mkdir(parents=True, exist_ok=False)
        env = dict(os.environ, QT_QPA_PLATFORM='windows', TWOBYTEASR_TEST_ROOT=str(output/'data'),
                   LOCALAPPDATA=str(output/'local'), APPDATA=str(output/'roaming'),
                   **{'2BYTEASR_USER_DATA_ROOT': str(output/'user')})
        raise SystemExit(run_on_desktop([sys.executable, '-B', '-X', 'utf8', __file__, media, output, '--child',
                                         *[flag for flag in ('--cold', '--cpu-retry') if flag in sys.argv]],
                                        env=env, cwd=ROOT, output=output, timeout=420))
