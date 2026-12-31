"""A still cut out of a film, pulled out at both ends and reopened, in the real Studio page.

    python scripts/verify_still_length_headed.py --prepare OUT      the film and a project of the version before
    python scripts/verify_still_length_headed.py OUT [seconds]      the run, on a private desktop

OUT is a new folder on a local drive. The page is the program's own in a window of its own (no home page, no
recognition); the mouse is the timeline's real event path, the desktop's pointer is never moved. Pictures and
``result.json`` are left in OUT/shots. The project already holds a still one frame long, as they were made before.
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
OLD_AT = 14_000


def isolate(out):
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'profile')
    from twobyteasr.test_isolation import install
    install()


def prepare(out):
    import subprocess
    import numpy as np
    isolate(out)
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack, save_project
    from twobyteasr.timeline.freeze_frame import FREEZE_ASSET_MS, freeze_asset
    from twobyteasr.timeline.object_masks import EFFECT_KEY, ObjectMask, Shape
    film = out / 'film.mp4'
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=30',
                    '-f', 'lavfi', '-i', 'sine=f=330:d=30', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-g', '30',
                    '-c:a', 'aac', '-shortest', str(film)], check=True, timeout=30)
    project = SubtitleProject(media=StudioMedia(str(film), film.name, 30_000, 'still', width=640, height=360),
                              cues=[StudioCue('one', 500, 3_000, '抠出来的图片'), StudioCue('two', 15_000, 18_000, '以前抠的只有一帧')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=640, height=360, fps=30)
    pixels = np.zeros((360, 640, 4), np.uint8)
    pixels[...] = 60, 170, 240, 255
    old = freeze_asset(pixels, source_asset_id=project.media_pool[0].asset_id, source_name=film.name, source_ms=OLD_AT)
    mask = ObjectMask.new(0, Shape.box('ellipse', (.55, .2, .85, .7)), FREEZE_ASSET_MS)
    project.media_pool.append(old)
    project.video_tracks.append(VideoTrack('V2', 'V1 · 透明前景', [VideoClip(
        'old', old.asset_id, 0, 33, OLD_AT, OLD_AT + 33, audio_enabled=False,
        effects={EFFECT_KEY: [dict(mask.to_dict(), use='cutout')]})], z_index=1))
    project.validate()
    print(save_project(project, out / 'still.2byteproj'))


class Run:
    def __init__(self, out):
        self.shots, self.result, self.began = out / 'shots', {}, time.perf_counter()
        self.shots.mkdir(exist_ok=True)

    def note(self, **values):
        self.result.update(values, seconds=round(time.perf_counter() - self.began, 2))
        (self.shots / 'result.json').write_text(json.dumps(self.result, ensure_ascii=False, indent=1), 'utf-8')

    def until(self, ready, seconds, what):
        from PySide6.QtTest import QTest
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            QTest.qWait(15)
            if ready():
                return
        raise TimeoutError(what)

    def shot(self, name, page):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QPainter
        from PySide6.QtWidgets import QApplication
        picture, origin = page.grab(), page.mapToGlobal(QPoint(0, 0))
        with QPainter(picture) as painter:
            for top in QApplication.topLevelWidgets():
                if top is not page.window() and top.isVisible() and top.width() > 8:
                    painter.drawPixmap(top.mapToGlobal(QPoint(0, 0)) - origin, top.grab())
        picture.save(str(self.shots / f'{name}.png'))


def pull(timeline, lane, x, by):
    """Press on the lane at ``x``, pull ``by`` pixels, let go; what was taken hold of."""
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    y = round(timeline._video_track_rect(lane).center().y())
    QTest.mousePress(timeline, Qt.LeftButton, Qt.NoModifier, QPoint(round(x), y))
    mode = timeline._clip_drag and timeline._clip_drag['mode']
    for part in range(1, 9):
        at = QPointF(round(x + by * part / 8), y)
        QApplication.sendEvent(timeline, QMouseEvent(QEvent.MouseMove, at, QPointF(timeline.mapToGlobal(at.toPoint())),
                                                     Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.qWait(12)
    QTest.mouseRelease(timeline, Qt.LeftButton, Qt.NoModifier, QPoint(round(x + by), y))
    QTest.qWait(40)
    return mode


def clip_of(project, clip_id):
    return next((track, clip) for track in project.video_tracks for clip in track.clips if clip.id == clip_id)


def times(project, clip_id):
    clip = clip_of(project, clip_id)[1]
    return [clip.timeline_in_ms, clip.timeline_out_ms]


def walk(out, run):
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    page.resize(1680, 980)
    page.show()
    ready = []
    page.open_project(out / 'still.2byteproj', on_ready=lambda: ready.append(1))
    run.until(lambda: ready and page.object_mask_button.isVisible(), 12, 'the project did not open')
    timeline, project = page.timeline, page.project
    lanes, sounds = [track.id for track in project.video_tracks], len(project.audio_tracks)
    timeline.set_visible_window(0, 30_000)
    run.note(opened=times(project, 'old'), old_width_px=round(33 * (timeline._content_right() - timeline.TRACK_HEADER_WIDTH) / 30_000, 2))
    run.shot('1-opened-old-still-one-frame', page)
    # the still of the version before: one and a half pixels wide, its end pulled out by 150 px
    mode = pull(timeline, 'V2', timeline._time_to_x(OLD_AT + 33) + 4, 150)
    run.note(old_edge=mode, old_after=times(project, 'old'))

    page._seek(2.)
    timeline.set_playhead(2_000)
    film = next(track for track in project.video_tracks if track.id != 'V2')
    page._video_clip_selected(film.id, film.clips[0].id)
    page.object_mask_button.click()
    masks = page.video.object_masks
    run.until(lambda: masks.frame is not None and masks.canvas.isVisible() and abs(masks.frame.ms - 2_000) < 60, 6,
              f'no frame to select on: {masks.frame and masks.frame.ms}')
    from twobyteasr.timeline.object_masks import Shape
    masks.commit_shape(Shape.box('ellipse', (.12, .15, .5, .8)))
    known = {clip.id for track in project.video_tracks for clip in track.clips}
    button = masks.canvas.dock.buttons['static']
    QTest.qWait(150)
    run.note(static_button_visible=button.isVisible())
    QTest.mouseClick(button, Qt.LeftButton)

    def made():
        return [clip.id for track in project.video_tracks for clip in track.clips if clip.id not in known]
    run.until(made, 6, 'no still was made: ' + str(masks.panel.status.text()))
    new = made()[0]
    QTest.qWait(200)
    run.note(cut_out=times(project, new), lane=clip_of(project, new)[0].id, lanes=[lanes, [t.id for t in project.video_tracks]],
             sound_lanes=[sounds, len(project.audio_tracks)], said=masks.panel.status.text())
    run.shot('2-cut-out-three-seconds', page)
    lane, scale = clip_of(project, new)[0].id, (timeline._content_right() - timeline.TRACK_HEADER_WIDTH) / timeline.visible_duration_ms
    timeline.set_snap_enabled(False)
    right = pull(timeline, lane, timeline._time_to_x(times(project, new)[1]) - 3, 6_000 * scale)
    left = pull(timeline, lane, timeline._time_to_x(times(project, new)[0]) + 3, -1_000 * scale)
    pulled = times(project, new)
    run.note(edges=[left, right], pulled=pulled, film=times(project, film.clips[0].id))
    run.shot('3-both-edges-pulled', page)

    def menu_shot():
        menu = app.activePopupWidget()
        action = next(action for action in menu.actions() if action.menu() and '持续时间' in action.text())
        action.menu().popup(menu.mapToGlobal(menu.actionGeometry(action).topRight()))
        run.note(menu=[entry.text() for entry in action.menu().actions() if entry.text()])
        run.shot('4-menu', page)
        action.menu().close()
        menu.close()
    at = QPoint(round(timeline._time_to_x(5_000)), round(timeline._video_track_rect(lane).center().y()))
    QTimer.singleShot(200, menu_shot)
    app.sendEvent(timeline, QContextMenuEvent(QContextMenuEvent.Mouse, at, timeline.mapToGlobal(at)))
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio.clip_length_menu import length_dialog
    dialog = length_dialog(page, *clip_of(project, new))
    dialog.show()
    dialog.field.setText('12.5')
    QTest.qWait(60)
    dialog.grab().save(str(run.shots / '5-length.png'))
    dialog.close()

    saved = save_project(project, out / 'pulled.2byteproj')
    ready.clear()
    page.open_project(saved, on_ready=lambda: ready.append(1))
    run.until(lambda: ready and page.project is not project, 8, 'the saved project did not open')
    project = page.project
    run.note(reopened=[times(project, new), times(project, 'old')], same=times(project, new) == pulled)
    timeline.set_visible_window(0, 30_000)
    QTest.qWait(100)
    run.shot('6-reopened', page)
    run.note(done=True)


def child(out):
    isolate(out)
    run, code = Run(out), 0
    try:
        walk(out, run)
    except BaseException:
        import traceback
        run.note(error=traceback.format_exc()[-1500:])
        code = 1
    import ctypes
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.TerminateProcess(kernel.GetCurrentProcess(), code)


if __name__ == '__main__':
    if '--prepare' in sys.argv:
        folder = Path(sys.argv[-1]).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        prepare(folder)
    elif '--child' in sys.argv:
        child(Path(sys.argv[-1]))
    else:
        folder, limit = Path(sys.argv[1]).resolve(), float(sys.argv[2]) if len(sys.argv) > 2 else 60
        from isolated_windows_desktop import run_on_desktop
        tools = ROOT / 'tools'
        env = {key: value for key, value in os.environ.items() if not key.startswith('TWOBYTEASR_') and key != 'QT_QPA_PLATFORM'}
        env.update(QT_QPA_PLATFORM='windows', PYTHONUTF8='1', HF_HUB_OFFLINE='1', TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                   LOCALAPPDATA=str(folder / 'local'), APPDATA=str(folder / 'roaming'), PYTHONDONTWRITEBYTECODE='1',
                   PATH=os.pathsep.join([str(tools / 'mpv'), str(tools / 'ffmpeg/bin'), os.environ['PATH']]))
        code = run_on_desktop([sys.executable, '-B', str(Path(__file__).resolve()), '--child', str(folder)], cwd=ROOT, env=env,
                              output=folder / 'process', timeout=limit)
        print('exit', code, (folder / 'shots/result.json').read_text('utf-8') if (folder / 'shots/result.json').is_file() else 'no result')
        raise SystemExit(code)
