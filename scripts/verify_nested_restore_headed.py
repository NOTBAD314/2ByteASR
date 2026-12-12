"""Real-window check: a nest whose picture file was deleted is drawn again when the project opens.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_nested_restore_headed.py --output tmp/<new dir>

A Studio page from source on a private desktop (the user's desktop and mouse are not touched). The
first process nests two colour blocks over a generated film, saves the project and exits; the nest's
picture file is deleted; a second process opens the project again. Checked: the media banner shows the redraw with a percentage,
the interface keeps running while it draws (largest event-loop gap), the file comes back at the same
path, the project is not changed, the preview raster and the export still match those from before.
The drawing is slowed to 200 ms a frame so the banner can be photographed. Isolated data under the
output folder; generated media only.
"""
from pathlib import Path
import argparse
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]


def run_window(output, phase):
    import time
    import numpy as np
    from PySide6.QtCore import QElapsedTimer, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.acceptance.blank_project_audit import _capture
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.exports import nested_render
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from tests.test_nested_sequences import painted
    app = QApplication.instance() or QApplication([])
    apply_application_theme(app, 'grape')
    result = dict(passed=False, checks=[], screenshots=[], scope=(
        'Standalone Studio page from source on a private desktop, real window and mpv; generated film and colour '
        'blocks; preview raster = the compositor image published to mpv; export still = the film painter.'))

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def shot(widget, name):
        target = output / f'{name}.png'
        _capture(widget.window(), target)
        result['screenshots'].append(str(target))

    def wait(predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(15)
        return bool(predicate())

    def open_page(path):
        page = SubtitleStudioPage()
        page.resize(1520, 960)
        page.show()
        ready = []
        page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
        if not wait(lambda: ready and hasattr(page, 'layer_cards'), 30):
            raise RuntimeError('the project did not open')
        page.video.set_paused(True)
        page.undo_stack.clear()
        return page

    def raster(page, ms):
        page._seek(ms / 1000)
        wait(lambda: abs(page.timeline.playhead_ms - ms) <= 1, 5)
        scene = page.video_compositor

        def ready():
            if not scene._layers:
                return False
            for layer in scene._layers:
                runtime = scene._players.get(str(layer['clip_id']))
                image = getattr(runtime, 'image', None)
                if image is None or image.isNull() or abs(int(getattr(runtime, 'pts_ms', -999)) - int(layer['source_ms'])) > 40:
                    return False
            return True
        wait(ready, 10)
        QTest.qWait(300)
        scene._render_composition()
        frame = scene._rendered_frames[0] if scene._rendered_frames else None
        if frame is None or frame.isNull():
            return None
        from PySide6.QtGui import QImage
        image = frame.convertToFormat(QImage.Format.Format_RGBA8888)
        pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        return pixels[:, :image.width() * 4].reshape(image.height(), image.width(), 4).astype(np.float32).copy()

    state_path = output / 'state.json'
    if phase == 'make':
        return make(output, state_path, open_page, raster, shot, check, result, app)
    state = json.loads(state_path.read_text('utf-8'))
    before_raster = np.load(output / 'before-raster.npy') if (output / 'before-raster.npy').exists() else None
    before_still = np.load(output / 'before-still.npy')
    picture, saved, sequence_id = Path(state['picture']), Path(state['saved']), state['sequence_id']
    check('the picture file was deleted before opening again', not picture.exists(), str(picture))
    draw = nested_render.render_graph

    def slowed(graph, progress=None, **options):
        def step(done, count):
            time.sleep(.2)
            if progress is not None:
                progress(done, count)
        return draw(graph, progress=step, **options)
    nested_render.render_graph = slowed
    samples, clock, opened = [], QElapsedTimer(), []
    clock.start()
    meter = QTimer()
    meter.setInterval(10)

    def sample():
        page = pages[0] if pages else None
        health = getattr(page, 'media_availability', None)
        text = health.label.text() if health is not None else ''
        shown = bool(health is not None and health.banner.isVisible() and '重画嵌套画面' in text)
        samples.append(dict(ms=clock.elapsed(), shown=shown, text=text, opened=bool(opened)))
    pages = []
    meter.timeout.connect(sample)
    meter.start()
    original_init = SubtitleStudioPage.__init__

    def remember(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        pages.append(self)
    SubtitleStudioPage.__init__ = remember
    again = open_page(saved)
    SubtitleStudioPage.__init__ = original_init
    opened.append(True)
    health = again.media_availability
    asset = next(a for a in again.project.media_pool if a.video_metadata.get('nestedSequence') == sequence_id)
    if wait(lambda: health.banner.isVisible() and '重画嵌套画面' in health.label.text()
            and not health.label.text().endswith(' 0%'), 10):
        shot(again, '02-redrawing')
    back = wait(lambda: picture.is_file() and not asset.offline, 60)
    gone = wait(lambda: not health.banner.isVisible(), 10)
    meter.stop()
    shown = [s for s in samples if s['shown']]
    percents = sorted({int(s['text'].rsplit(' ', 1)[-1].rstrip('%')) for s in shown if s['text'].endswith('%')})
    check('the media banner says the nest is being drawn again, with a percentage',
          bool(shown) and all('%' in s['text'] for s in shown), shown[0]['text'] if shown else samples[-1]['text'])
    check('the percentage moves', len(percents) >= 3, percents)
    check('the picture file is drawn again at the same path', back, dict(file=picture.is_file(), offline=asset.offline))
    # Event-loop gaps while the redraw banner shows, after the project finished opening.
    times = [s['ms'] for s in samples if s['shown'] and s['opened']]
    gaps = [b - a for a, b in zip(times, times[1:])]
    check('the interface keeps running while it draws (largest event-loop gap under 150 ms)',
          bool(gaps) and max(gaps) < 150,
          dict(largest_ms=max(gaps) if gaps else None, ticks=len(times),
               redraw_seconds=round((times[-1] - times[0]) / 1000, 2) if times else None))
    check('the project still names the same file', asset.canonical_source == str(picture), asset.canonical_source)
    check('the banner goes away', gone, health.label.text())
    after_raster, after_still = raster(again, 400), painted(again.project, 400)
    if before_raster is not None and after_raster is not None:
        import cv2   # the preview is a different size when the shortcut hint row shows
        after_raster = cv2.resize(after_raster, before_raster.shape[1::-1], interpolation=cv2.INTER_AREA)
        check('the preview raster matches the one from before (same size)', np.abs(after_raster - before_raster).mean() < 3,
              float(np.abs(after_raster - before_raster).mean()))
    else:
        check('the preview raster matches the one from before', False,
              dict(before=None if before_raster is None else before_raster.shape,
                   after=None if after_raster is None else after_raster.shape))
    check('the export still matches the one from before', np.abs(after_still - before_still).mean() < .6,
          float(np.abs(after_still - before_still).mean()))
    shot(again, '03-drawn-again')
    again.close_page()
    again.close()
    app.processEvents()
    result['passed'] = all(item['passed'] for item in result['checks'])
    return result


def make(output, state_path, open_page, raster, shot, check, result, app):
    import numpy as np
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio.nested_sequence_ui import nest_selection
    from twobyteasr.timeline import nested_sequences as nests
    from tests.layer_parity import FPS, SIZE, write_movie
    from tests.test_nested_sequences import add_matte, painted
    movie = write_movie(output / 'film.mkv')
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, 'nest', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 900, '嵌套画面重画')])
    project.render_settings.update(play_res_x=SIZE[0] * 4, play_res_y=SIZE[1] * 4)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    first = save_project(project, output / 'nest.2byteproj')
    page = open_page(first)
    red = add_matte(page, '#e03030', position_x=.3, position_y=.4, scale_x=.4, scale_y=.4)
    green = add_matte(page, '#30c050', position_x=.55, position_y=.55, scale_x=.3, scale_y=.3, opacity=.7)
    info = nest_selection(page, {red, green})
    check('the two blocks become one nest', info is not None and nests.record_of(page.project, info['sequence_id']) is not None)
    before_raster, before_still = raster(page, 400), painted(page.project, 400)
    if before_raster is not None:
        np.save(output / 'before-raster.npy', before_raster)
    np.save(output / 'before-still.npy', before_still)
    shot(page, '01-nested')
    picture = nests.record_of(page.project, info['sequence_id'])['render']['path']
    saved = save_project(page.project, output / 'nest-saved.2byteproj')
    state_path.write_text(json.dumps(dict(picture=picture, saved=str(saved), sequence_id=info['sequence_id'])), 'utf-8')
    result['passed'] = all(item['passed'] for item in result['checks'])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--child', choices=('make', 'reopen'))
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'tmp'):
        raise ValueError('Output must be under repository tmp/')
    output.mkdir(parents=True, exist_ok=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output / 'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                      TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0, str(ROOT))
    if args.child:
        from twobyteasr.test_isolation import install
        install()
        try:
            result = run_window(output, args.child)
        except Exception as error:
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output / f'result-{args.child}.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        # End the process at once: mpv's threads may still wait for events (os._exit alone logged access violations).
        import ctypes
        from ctypes import wintypes
        code = 0 if result.get('passed') else 1
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
        os._exit(code)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    code = 0
    for phase in ('make', 'reopen'):
        if phase == 'reopen':
            state = json.loads((output / 'state.json').read_text('utf-8'))
            Path(state['picture']).unlink()                       # deleted while the app is closed
            Path(state['picture']).with_suffix('.json').unlink(missing_ok=True)
        command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(output), '--child', phase]
        code = run_on_desktop(command, cwd=ROOT, env=env, output=output / f'process-{phase}', timeout=300) or code
        path = output / f'result-{phase}.json'
        print(path.read_text('utf-8') if path.exists() else f'No result for {phase}')
        if not path.exists() or not json.loads(path.read_text('utf-8')).get('passed'):
            return 1
    return code


if __name__ == '__main__':
    raise SystemExit(main())
