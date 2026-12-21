"""Click through the full Studio export page on an isolated Windows desktop.

Usage: python scripts/verify_long_shape_export.py --seconds 169 --name long --control
Uses a new directory under tmp/long-shape-export/ for each run.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def fixture(out, seconds, plain):
    from twobyteasr.projects.studio_project import (SubtitleProject, StudioMedia, StudioCue, VideoClip,
                                                    VideoTrack, save_project, hydrate_media_contract)
    from twobyteasr.timeline.media_generators import GeneratorSpec
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.timeline import content_shapes as shapes

    src = out / 'source.mp4'
    total = seconds*1000
    project = SubtitleProject(media=StudioMedia(str(src), duration_ms=total, width=1920, height=1080),
                              cues=[StudioCue(f'c{i}', i, min(i+2400, total), f'画面与字幕同步测试 · {i//1000} 秒')
                                    for i in range(0, total-500, 3000)])
    hydrate_media_contract(project, probe_media_identity(str(src)))
    project.validate()
    project.render_settings.update(_cue_domain='timeline', play_res_x=1920, play_res_y=1080)
    project.style_recipes['default'] = {'name': 'Static', 'engine': 'remotion', 'motion': {'mode': 'none'}}
    if not plain:
        length = 2000 if seconds < 30 else 6000
        asset = GeneratorSpec('shape', shape='ellipse', duration_ms=length).asset(out / 'generator')
        project.media_pool.append(asset)
        track = VideoTrack('shape-track', '形状', z_index=max(t.z_index for t in project.video_tracks)+1)
        project.video_tracks.append(track)
        for name, start in [('still', 1000), ('slide', (total-length)//2), ('morph', total-length-1000)]:
            content = shapes.new_layer(1920, 1080, 'ellipse')
            effects = {'contentLayer': content}
            if name == 'slide':
                effects['video_keyframes'] = {'position_x': [[0, .3, 'linear'], [length, .7, 'linear']]}
            if name == 'morph':
                item = content['doc']['items'][0]
                begin = shapes.source_to_path(item['paths'][0])
                end = shapes.source_to_path(shapes.clean_source(shapes.rect_source(1920, 1080)))
                path = shapes.set_path_key(dict(begin, type='path'), 0, begin)
                item['paths'] = [shapes.set_path_key(path, length, end)]
                assert shapes.is_animated(content)
            clip = VideoClip(name, asset.asset_id, 0, length, start, start+length, audio_enabled=False, effects=effects)
            clip.transform.opacity = .75
            track.clips.append(clip)
    project.validate()
    return save_project(project, out / ('plain.2byteproj' if plain else 'shapes.2byteproj'))


def start(window, out):
    from PySide6.QtCore import Qt, QTimer, QEventLoop
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from dataclasses import asdict
    app = QApplication.instance()
    result = dict(platform=app.platformName(), hwnd=window.winId(), stages=[], exports=[])

    def save():
        (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf8')

    def wait(predicate, title, limit=20):
        result['stages'].append(title)
        save()
        loop = QEventLoop()
        timer = QTimer()
        deadline = time.monotonic() + limit
        timer.timeout.connect(lambda: loop.quit() if predicate() or time.monotonic() > deadline else None)
        timer.start(40)
        loop.exec()
        timer.stop()
        if not predicate():
            raise TimeoutError(title)

    def click(button):
        assert button.isVisible() and button.isEnabled(), button.text()
        QTest.mouseClick(button, Qt.LeftButton, pos=button.rect().center())

    def run():
        try:
            window.showMaximized()
            assert app.platformName() == 'windows' and window.windowHandle().isExposed()
            for name in os.environ['SHAPE_CASES'].split(','):
                page = window.studio_page
                prior = page.project
                window.open_studio_project(str(out / f'{name}.2byteproj'), mode='edit', source='shape-export-test')
                wait(lambda: page.project is not None and page.project is not prior and page.isVisible()
                     and getattr(page._readiness, 'ready', False), name + ' ready')
                page.video.set_paused(True)
                QTest.qWait(600)
                window.grab().save(str(out / f'{name}-studio.png'))
                click(page.studio_render_button)
                wait(lambda: page.export_workspace is not None and page.export_workspace.isVisible(), 'open panel')
                ui = page.export_workspace
                wait(lambda: ui.encoder.findData('h264_nvenc') >= 0, 'NVENC available')
                ui.directory.setText(str(out))
                ui.filename.setText(name)
                ui.filename_prefix.setText('')
                ui.filename_suffix.setText('')
                for field, data in ((ui.extension, 'mp4'), (ui.encoder, 'h264_nvenc'), (ui.fps, 60.0)):
                    index = field.findData(data)
                    assert index >= 0
                    field.setCurrentIndex(index)
                ui.preview_scroll.ensureWidgetVisible(ui.export_button)
                QTest.qWait(400)
                window.grab().save(str(out / f'{name}-settings.png'))
                started = time.monotonic()
                click(ui.export_button)
                wait(lambda: not ui._running, 'encoding ' + name, 110)
                duration = time.monotonic() - started
                QTest.qWait(350)
                window.grab().save(str(out / f'{name}-complete.png'))
                job = ui._last_job
                result['exports'].append(dict(name=name, seconds=duration, status=ui._last_failure,
                    speed=job.duration_seconds/duration if job else None, output=job.output_path if job else None,
                    settings=asdict(job.settings) if job else None, receipt=job.completion_metadata if job else {}))
                save()
                assert job and Path(job.output_path).is_file() and ui.pages.currentWidget() is ui.success_page
                page._close_export_workspace()
                QTest.qWait(250)
        except Exception:
            result['error'] = traceback.format_exc()
            window.grab().save(str(out / 'failure.png'))
        save()
        window.close()
        QTimer.singleShot(650, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()
    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(1800, run)


def main():
    from isolated_windows_desktop import run_on_desktop
    parser = argparse.ArgumentParser()
    parser.add_argument('--seconds', type=int, choices=[9, 169], default=169)
    parser.add_argument('--name', required=True)
    parser.add_argument('--control', action='store_true')
    args = parser.parse_args()
    root = ROOT/'tmp'/'long-shape-export'
    out = (root / args.name).resolve()
    if out.parent != root or out.exists():
        raise ValueError('Choose a new run name')
    out.mkdir(parents=True)
    seconds = args.seconds
    binary = ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'
    src = out / 'source.mp4'
    previous = root / 'full' / 'source.mp4'
    if seconds == 169 and previous.is_file():
        src.hardlink_to(previous)
    else:
        subprocess.run([str(binary), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=60',
                    '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=48000', '-t', str(seconds),
                    '-c:v', 'h264_nvenc', '-preset', 'p1', '-g', '60', '-bf', '0',
                    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                    '-color_range', 'tv', '-c:a', 'aac', str(src)], check=True, timeout=45)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'profile')
    from twobyteasr.test_isolation import install
    install()
    path = fixture(out, seconds, False)
    if args.control:
        fixture(out, seconds, True)
    env = dict(os.environ, TWOBYTEASR_ACCEPTANCE_SCENARIO='export-page', TWOBYTEASR_ACCEPTANCE_DIR=str(out),
               TWOBYTEASR_STARTUP_PROJECT=str(path), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_INVOKER_CWD=str(ROOT), QT_QPA_PLATFORM='windows', PYTHONUTF8='1',
               SHAPE_CASES='shapes,plain' if args.control else 'shapes')
    code = run_on_desktop([sys.executable, '-B', __file__, '--worker'], cwd=ROOT, env=env,
                          output=out/'process', timeout=155 if seconds > 9 else 55)
    result = json.loads((out/'result.json').read_text('utf8'))
    print(code, result['stages'], result.get('error'), result.get('gui_shutdown'))
    for row in result['exports']:
        print(row['name'], row['seconds'], row['speed'], row['status'],
              row['receipt'].get('caption_route'), row['receipt'].get('effects_route'))
    assert not code and result.get('gui_shutdown') and not result.get('error')


if __name__ == '__main__':
    if sys.argv[1:] == ['--worker']:
        import quick_start
        from twobyteasr.acceptance import export_page_audit
        export_page_audit.start = start  # Only replace the test scenario. No product callbacks are stubbed.
        sys.argv[:] = [str(ROOT/'quick_start.py')]
        raise SystemExit(quick_start.main())
    main()
