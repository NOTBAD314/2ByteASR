"""Run the real W8 Studio preview on a private Windows desktop, with generated media only."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]


def run(output):
    import ctypes
    from ctypes import wintypes
    from PySide6.QtCore import Qt, QTimer, QPoint
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from twobyteasr.acceptance.blank_project_audit import _capture
    from twobyteasr.acceptance.unified_render import SIZE, fixture_project, frame_numbers, make_source, rgb
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.playback import gpu_engine
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.system.platform_media import ffmpeg_tool

    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'windows'
    apply_application_theme(app, 'grape')
    source = make_source(ffmpeg_tool(), output)
    project = fixture_project(source)
    project.studio_state.update(project_name='W8 画面校验', playhead_ms=400)
    path = save_project(project, output/'fixture.2byteproj')
    page = SubtitleStudioPage()
    page.resize(1520, 960)
    page.show()
    result = dict(passed=False, pause=[], platform=app.platformName(), module=gpu_engine.module().__file__)

    def state():
        scene = page.video_compositor
        worker = scene._async_compositor
        return dict(ready=page._readiness.ready, project=page.project is not None,
                    playhead=page.timeline.playhead_ms, stamp=scene._project_ms,
                    route=getattr(scene, '_unified_route', None), video=scene.isVisible(),
                    size=scene.raster_size().toTuple(), base=scene._composes_base,
                    frame=bool(scene._rendered_frames), layers=len(scene._layers),
                    followers=[(row.get('source_ms'), getattr(scene._players.get(row.get('clip_id')), 'pts_ms', None))
                               for row in scene._layers],
                    worker=getattr(worker, '_unified_route', None),
                    captions=bool(scene._caption_track), ass=bool(getattr(page, '_preview_path', None)),
                    caption_scene=getattr(getattr(page, '_caption_scene', None), 'active', False),
                    pending=bool(getattr(scene, '_caption_pending', None)),
                    prepared=bool(getattr(scene, '_prepared_captions', None)),
                    advanced_hidden=bool(getattr(page, '_advanced_ass_hidden', None)),
                    reason_key=bool(getattr(scene, '_caption_key', None)),
                    mode=getattr(page, '_playback_mode', ''), owner=page._visual_ownership.current.owner.value)

    def capture(name):
        target = output/(name+'-window.png')
        _capture(page, target)
        scene = page.video_compositor
        picture = scene._rendered_frames[0].copy()
        assert picture.save(str(output/(name+'-raster.png')))
        small = picture.scaled(*SIZE, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        # Check the actual desktop pixels including mpv and overlays, not
        # just the Qt raster handed to the publisher. Do not promote the
        # hit-test widget to a native window by asking for its winId().
        client = wintypes.POINT(0, 0)
        outer = wintypes.RECT()
        hwnd = wintypes.HWND(int(page.winId()))
        user = ctypes.windll.user32
        if not user.ClientToScreen(hwnd, ctypes.byref(client)) or not user.GetWindowRect(hwnd, ctypes.byref(outer)):
            raise RuntimeError('window geometry unavailable')
        at = scene.mapTo(page, QPoint(0, 0))
        scale = page.devicePixelRatioF()
        shown = QImage(str(target)).copy(client.x-outer.left+round(at.x()*scale),
            client.y-outer.top+round(at.y()*scale), round(scene.width()*scale), round(scene.height()*scale))
        assert shown.save(str(output/(name+'-display.png')))
        display = rgb(shown.scaled(*SIZE, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        ink = int((display[152:176, 95:225].min(2) > 215).sum())
        frame = getattr(scene, '_unified_frame', None)
        return dict(state(), frame_id=frame_numbers(rgb(small)[None])[0],
                    displayed_id=frame_numbers(display[None])[0], white_pixels=ink,
                    input_kinds=[layer.kind for layer in frame.layers] if frame is not None else [])

    def steps():
        page.open_project(path, skip_dirty_guard=True)
        yield lambda: page.project and page._readiness.ready and not page._readiness.active
        page.volume_slider.setValue(0)
        page.video.set_paused(True)
        yield .3
        scene = page.video_compositor
        for ms, number in ((400, 12), (733, 22), (1300, 39), (33, 1)):
            page._seek(ms/1000)
            yield lambda: (scene.isVisible() and scene._project_ms == ms and
                           getattr(scene, '_unified_route', None) == ('pause', 'wgpu') and
                           scene._rendered_frames and not scene._rendered_frames[0].isNull())
            yield .35
            sample = capture(f'pause-{number}')
            result['pause'].append(sample)
            if sample['frame_id'] != number or sample['displayed_id'] != number:
                raise AssertionError((number, sample))
        result['adapter'] = gpu_engine.shared().adapter()
        page._seek(.2)
        yield .25
        page.video.set_paused(False)
        yield lambda: scene._async_compositor is not None and any(
            row.get('unified_wgpu') for row in scene._async_compositor.samples)
        yield .6
        worker = scene._async_compositor
        samples = [row['project_ms'] for row in worker.samples if row.get('unified_wgpu')]
        result['playing'] = dict(state(), samples=samples, submitted=worker.submitted_count,
                                 pair_waits=worker.pair_waits, pair_timeouts=worker.pair_timeouts)
        _capture(page, output/'playing-window.png')
        page.video.set_paused(True)
        yield .3
        if len(set(samples)) < 2:
            raise AssertionError('no consecutive unified playback pictures')
        for sample in result['pause']:
            visible = 300 <= sample['stamp'] < 1200
            if (sample['input_kinds'].count('caption') != int(visible)
                    or sample['owner'] != ('composed' if visible else 'none') or sample['caption_scene']
                    or (sample['white_pixels'] >= 5) != visible):
                raise AssertionError(('duplicate, missing or stale static caption', sample))
        for switch, ms in (('0', 400), ('1', 733)):
            os.environ['TWOBYTEASR_UNIFIED_WGPU'] = switch
            page._seek(ms/1000)
            yield lambda: scene._project_ms == ms and bool(scene._caption_track) == (switch == '1')
            yield .5
            sample = capture(f'switch-{switch}')
            result['switch-'+switch] = sample
            if (sample['displayed_id'] != round(ms*30/1000) or sample['white_pixels'] < 5
                    or sample['route'] != ('pause', 'wgpu' if switch == '1' else 'legacy: off')
                    or (sample['owner'] == 'composed') != (switch == '1')):
                raise AssertionError(('caption owner handoff', switch, sample))
        if gpu_engine.shared().take_driver_errors():
            raise AssertionError('driver error')
        result['passed'] = True

    sequence = steps()
    waiting = 0.
    deadline = time.monotonic()+45
    busy = False

    def tick():
        nonlocal waiting, deadline, busy
        if busy:
            return
        busy = True
        try:
            if time.monotonic() > deadline:
                raise TimeoutError('Studio preview did not converge')
            if not (waiting() if callable(waiting) else time.monotonic() >= waiting):
                return
            step = next(sequence)
            waiting = step if callable(step) else time.monotonic()+step
            deadline = time.monotonic()+35
            print('wait', str(step)[:110], flush=True)
        except StopIteration:
            finish()
        except Exception:
            result.update(error=traceback.format_exc(), last_state=state())
            _capture(page, output/'failed.png')
            finish()
        finally:
            busy = False

    def finish():
        timer.stop()
        print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
        page.undo_stack.setClean()
        page.close_page()
        page.close()
        QTimer.singleShot(500, app.quit)

    timer = QTimer(page)
    timer.timeout.connect(tick)
    timer.start(40)
    app.exec()
    result['shutdown'] = True
    (output/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf8', newline='\n')
    return 0 if result['passed'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.out.resolve()
    sys.path.insert(0, str(ROOT))
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output/'data'), TWOBYTEASR_UNIFIED_WGPU='1',
                      TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1',
                      QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    if args.child:
        from twobyteasr.test_isolation import install
        install()
        return run(output)
    output.mkdir(parents=True, exist_ok=False)
    from isolated_windows_desktop import run_on_desktop
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--child', '--out', str(output)]
    code = run_on_desktop(command, cwd=ROOT, env=dict(os.environ), output=output/'process', timeout=180)
    if (output/'result.json').is_file():
        print((output/'result.json').read_text('utf8'))
    else:
        print((output/'process'/'stderr.log').read_text('utf8', errors='replace')[-3000:])
    return code


if __name__ == '__main__':
    sys.exit(main())
