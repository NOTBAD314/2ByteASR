"""Real-window check of the source monitor's transport, preview size and audio drag (2026-12-10).

User, 12-10: the I / play / O buttons under the source picture were not centred and the I and O
were a circle inside a rounded frame; put 音视频 / 仅视频 / 仅音频 centred under the transport too;
let the picture or the waveform be made taller / shorter, wider / narrower (the default was a little
large); and let sound be dragged from the monitor straight onto an audio track.

A Studio page from this source tree on a private desktop (the user's desktop and mouse are never
touched) opens a project with a main video, a short clip with sound and a song (sound only). Steps:
the clip and the song in the monitor (whole-window captures cropped to the monitor: mpv's picture is
a native window that ``widget.grab`` cannot see); then (``--phase after``) the preview made smaller
and larger with the grip under it, the width narrowed, the size read back from the preferences;
sound dragged from the waveform (mouse events sent to the waveform, ``QDrag`` replaced by a recorder,
the recorded payload sent to the timeline as drag events) onto the A lane under the pointer and
onto empty room (a new A lane), one undo step each; the song dragged from the media pool and from
the 本机素材库 lands on an A lane too. The time one waveform paint takes is measured in both phases.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_source_monitor_layout_headed.py \
      --output <a tmp folder> --phase before|after [--shots <folder for the screenshots>]
"""
from pathlib import Path
import argparse
import json
import os
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def make_media(folder):
    from twobyteasr.system.processes import run_hidden_subprocess
    ffmpeg = ROOT/'tools/ffmpeg/bin/ffmpeg.exe'
    folder.mkdir(parents=True, exist_ok=True)

    def encode(name, options):
        target = folder/name
        if not target.is_file():
            run_hidden_subprocess([str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', *options, str(target)],
                                  purpose='source monitor layout fixture', check=True, timeout=180)
        return target
    main = encode('main.mp4', ['-f', 'lavfi', '-i', 'color=c=0x283040:s=1280x720:r=25:d=30',
                               '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=48000:duration=30',
                               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac'])
    clip = encode('clip.mp4', ['-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=25:d=8',
                               '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=8',
                               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac'])
    # A song whose loudness swells and falls, so the waveform has a shape.
    song = encode('song.wav', ['-f', 'lavfi', '-i',
                               "aevalsrc='(0.25+0.7*abs(sin(2*PI*t/3)))*sin(2*PI*330*t)*(0.6+0.4*sin(2*PI*7*t))'"
                               ':s=48000:d=12', '-c:a', 'pcm_s16le'])
    return main, clip, song


def run_window(output, shots, phase, media):
    import time
    from PIL import Image
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.acceptance.blank_project_audit import _capture
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio import studio_source_monitor
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SOURCE_MIME, SourceInsertCommand, SourceSelection

    app = QApplication.instance() or QApplication([])
    result = dict(phase=phase, passed=False, checks=[], screenshots=[], measurements={}, scope=(
        'Standalone Studio page from source on a private desktop, real window and real mpv; mouse events are sent '
        'to the widgets (the real pointer never moves); QDrag is replaced by a recorder whose payload is sent to '
        'the timeline as drag-enter / move / drop events.'))

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def wait(predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(20)
        return bool(predicate())

    def capture(name, widget):
        """The whole window through PrintWindow (mpv included), cropped to ``widget``."""
        import ctypes
        from ctypes import wintypes as W
        app.processEvents(); QTest.qWait(250); app.processEvents()
        window = page.window()
        whole = output/f'{phase}-{name}-window.png'
        _capture(window, whole)
        rect = W.RECT()
        ctypes.windll.user32.GetWindowRect(W.HWND(int(window.winId())), ctypes.byref(rect))
        origin = window.mapToGlobal(QPoint(0, 0))
        corner = widget.mapTo(window, QPoint(0, 0))
        left, top = origin.x() - rect.left + corner.x(), origin.y() - rect.top + corner.y()
        image = Image.open(whole)
        crop = image.crop((left, top, left + widget.width(), top + widget.height()))
        target = output/f'{phase}-{name}.png'
        crop.save(target)
        result['screenshots'].append(str(target))
        if shots is not None:
            shutil.copy2(target, shots/target.name)

    def mouse(widget, kind, point, buttons):
        point = QPointF(point)
        button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
        QApplication.sendEvent(widget, QMouseEvent(kind, point, QPointF(widget.mapToGlobal(point.toPoint())),
                                                   button, buttons, Qt.KeyboardModifier.NoModifier))
        app.processEvents()

    def drag_by(widget, start, dx, dy, steps=6):
        """A press at ``start`` moved by ``dx``, ``dy`` on the screen: the grip moves with the preview
        it resizes, so each event is placed from the press's screen point, as a real pointer is."""
        origin = QPointF(widget.mapToGlobal(QPointF(start).toPoint()))

        def send(kind, step, buttons):
            spot = origin + QPointF(dx * step / steps, dy * step / steps)
            button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
            QApplication.sendEvent(widget, QMouseEvent(kind, widget.mapFromGlobal(spot), spot, button, buttons,
                                                       Qt.KeyboardModifier.NoModifier))
            app.processEvents()
        send(QEvent.Type.MouseButtonPress, 0, Qt.MouseButton.LeftButton)
        for step in range(1, steps + 1):
            send(QEvent.Type.MouseMove, step, Qt.MouseButton.LeftButton)
        send(QEvent.Type.MouseButtonRelease, steps, Qt.MouseButton.NoButton)

    main, clip, song = media
    project = SubtitleProject(media=StudioMedia(str(main), main.name, 30_000, 'main', width=1280, height=720),
                              cues=[StudioCue('cue', 0, 1500, '源素材监视器')])
    project.validate()
    project.media_pool[0].audio_metadata['has_audio'] = True
    clip_asset = pool.add_media_asset(project, clip, fingerprint='clip', duration_ms=8_000,
                                      video_metadata=dict(has_video=True, width=1280, height=720, fps=25.),
                                      audio_metadata=dict(has_audio=True))
    # Only in the pool (not also laid on a lane from 0 s), so the lanes below are the ones set here.
    song_asset = pool.add_media_asset(project, song, fingerprint='song', duration_ms=12_000,
                                      video_metadata=dict(has_video=False), audio_metadata=dict(has_audio=True),
                                      materialize_audio=False)
    # A sound-only lane with one clip late on it, so a drop early on that lane has room.
    SourceInsertCommand(project, SourceSelection(song_asset.asset_id, 0, 3_000, 'audio'), 24_000, 'new', 'new').redo()
    project.validate()
    path = save_project(project, output/'source-layout.2byteproj')
    page = SubtitleStudioPage()
    page.resize(1600, 1000)
    page.show()
    ready = []
    page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
    if not wait(lambda: ready and page.project is not None, 40):
        raise RuntimeError('the project did not open')
    page.video.set_paused(True)
    page.undo_stack.clear()
    QTest.qWait(600)
    monitor = page.source_monitor
    lane = next(t.id for t in page.project.audio_tracks
                if any(c.asset_id == song_asset.asset_id and c.timeline_in_ms == 24_000 for c in t.clips))

    # ---- the clip and the song -------------------------------------------------------------------
    def open_source(asset, *, picture):
        studio_source_monitor.open_source_monitor(page, asset.asset_id)
        loaded = wait(lambda: monitor.asset is not None and monitor.controller is not None
                      and monitor.controller.running and not monitor.loading, 25)
        if picture:
            monitor.seek(3000); QTest.qWait(700)
        else:
            wait(lambda: monitor.peaks is not None, 20)
        monitor.set_boundary('in_ms', 1000); monitor.set_boundary('out_ms', 5000)
        QTest.qWait(300)
        return loaded

    loaded = open_source(clip_asset, picture=True)
    check('the clip plays in the monitor', loaded, dict(loading=monitor.loading))
    capture('video', monitor)
    geometry = {}

    def boxes():
        def box(widget):
            corner = widget.mapTo(monitor, QPoint(0, 0))
            return [corner.x(), corner.y(), widget.width(), widget.height()]
        found = dict(monitor=[0, 0, monitor.width(), monitor.height()], play=box(monitor.play_button),
                     i=box(monitor.point_buttons['in_ms']), o=box(monitor.point_buttons['out_ms']),
                     visual=box(monitor.visual), row=box(monitor.picture_row),
                     modes=[box(monitor.mode_buttons[key]) for key in ('av', 'video', 'audio')])
        parent = monitor.visual.parentWidget()
        found['visual_in'] = [type(parent).__name__, parent.objectName(), monitor.visual.x(), monitor.visual.y()]
        return found
    geometry['video'] = boxes()

    def centred(found):
        middle = found['monitor'][2] / 2
        play = found['play'][0] + found['play'][2] / 2
        group = (found['i'][0] + found['o'][0] + found['o'][2]) / 2
        modes = (found['modes'][0][0] + found['modes'][2][0] + found['modes'][2][2]) / 2
        picture = found['visual'][0] + found['visual'][2] / 2
        return dict(play=play - middle, points=group - middle, modes=modes - middle, picture=picture - middle)

    loaded = open_source(song_asset, picture=False)
    check('the song plays in the monitor and its waveform is drawn', loaded and monitor.peaks is not None)
    capture('audio', monitor)
    geometry['audio'] = boxes()
    # One waveform paint (the 12-10 report: 0.71 s stalled in _paint_wave).
    wave = monitor.waveform
    timings = []
    try:
        import psutil      # how busy the machine was (other sessions share it); QPainter draws on the CPU
        result['measurements']['cpu_percent_while_measuring'] = psutil.cpu_percent(interval=.5)
    except ImportError:
        pass
    for _ in range(3):
        wave.repaint()
    for _ in range(20):
        began = time.perf_counter(); wave.repaint(); timings.append((time.perf_counter() - began) * 1000)
    result['measurements']['wave_paint_ms'] = dict(median=sorted(timings)[len(timings)//2], max=max(timings),
                                                   size=[wave.width(), wave.height()],
                                                   peaks=0 if monitor.peaks is None else len(monitor.peaks))
    if phase == 'after':
        # At the before run's waveform height too: warm (the kept picture) and cold (drawn again each time).
        monitor.view_sizes['audio'] = {'height': 276, 'fill': 1}
        monitor.picture_row.updateGeometry(); monitor.layout().activate(); monitor._fit_picture(); QTest.qWait(300)
        for label, cold in (('wave_paint_ms_before_height', False), ('wave_paint_ms_before_height_redrawn', True)):
            timings = []
            for _ in range(20):
                if cold:
                    wave._wave_key = None
                began = time.perf_counter(); wave.repaint(); timings.append((time.perf_counter() - began) * 1000)
            result['measurements'][label] = dict(median=sorted(timings)[len(timings)//2], max=max(timings),
                                                 size=[wave.width(), wave.height()])
        monitor.view_sizes.pop('audio', None)
        monitor.picture_row.updateGeometry(); monitor.layout().activate(); monitor._fit_picture(); QTest.qWait(300)
    result['measurements']['geometry'] = geometry
    if phase == 'before':
        result['passed'] = all(item['passed'] for item in result['checks'])
        return result

    # ---- after: centring, no frame in a frame -----------------------------------------------------
    for kind in ('video', 'audio'):
        offsets = centred(geometry[kind])
        check(f'{kind}: I / play / O and the three ways of adding are centred under the picture (within 2 px)',
              all(abs(value) <= 2 for value in offsets.values()), offsets)
        found = geometry[kind]
        below = all(found['modes'][k][1] >= found['play'][1] + found['play'][3] for k in range(3))
        check(f'{kind}: 音视频 / 仅视频 / 仅音频 sit under the transport', below, found['modes'])
    point = monitor.point_buttons['in_ms']
    check('I and O are single round buttons (nothing framed inside them)',
          not point.findChildren(type(monitor.title)) and point.width() == point.height()
          and point.width() <= monitor.play_button.width(), dict(size=[point.width(), point.height()]))

    # ---- after: the preview size ------------------------------------------------------------------
    from twobyteasr.studio import source_view_size
    grip = monitor.size_grip
    studio_source_monitor.open_source_monitor(page, clip_asset.asset_id)
    wait(lambda: not monitor.loading, 15); monitor.seek(3000); QTest.qWait(500)
    start_h = monitor.visual.height()
    # 2026-12-17: by default the preview uses the panel up to the message line under the controls.
    bezel = 2 * studio_source_monitor.SourcePictureRow.BEZEL
    row = monitor.picture_row
    check('the preview fills the panel by default',
          (monitor.visual.width() >= row.width() - bezel - 1 or monitor.visual.height() >= row.height() - bezel - 1)
          and monitor.height() - monitor.status.geometry().bottom() <= 5
          and (monitor.sound_lane.isVisible() or not monitor.tail.isVisible()),
          dict(visual=[monitor.visual.width(), monitor.visual.height()], row=[row.width(), row.height()],
               lane=[monitor.sound_lane.isVisible(), monitor.sound_lane.height()], panel=[monitor.width(), monitor.height()]))
    page.resize(1600, 1300); QTest.qWait(700)
    wait(lambda: monitor.peaks is not None or not monitor.sound_lane.isVisible(), 15)
    capture('video-tall-panel', monitor)
    result['measurements']['tall'] = dict(lane=monitor.sound_lane.isVisible(), lane_height=monitor.sound_lane.height(),
                                          visual=[monitor.visual.width(), monitor.visual.height()])
    page.resize(1600, 1000); QTest.qWait(500)
    centre = QPointF(grip.width() / 2, grip.height() / 2)
    drag_by(grip, centre, 0, -90)
    QTest.qWait(300)
    smaller = monitor.visual.height()
    capture('video-smaller', monitor)
    drag_by(grip, centre, 0, 60)
    QTest.qWait(300)
    larger = monitor.visual.height()
    capture('video-larger', monitor)
    saved = source_view_size.saved_sizes()
    check('dragging the grip makes the picture shorter, then taller, and keeps its shape',
          smaller < start_h - 60 and larger > smaller + 40
          and abs(monitor.visual.width() / max(1, monitor.visual.height()) - 16 / 9) < .03,
          dict(start=start_h, smaller=smaller, larger=larger, width=monitor.visual.width()))
    check('the picture height is kept in the preferences', saved.get('video', {}).get('height') == larger,
          dict(saved=saved))
    # The width: the right end of the grip narrows the picture (and so its height).
    before_w = monitor.visual.width()
    drag_by(grip, QPointF(grip.corner_rects()[1].center()), -80, 0)
    QTest.qWait(300)
    check('the right end of the grip narrows the picture', monitor.visual.width() < before_w - 100,
          dict(before=before_w, after=monitor.visual.width()))
    capture('video-narrow', monitor)
    studio_source_monitor.open_source_monitor(page, song_asset.asset_id)
    wait(lambda: monitor.peaks is not None, 15); QTest.qWait(300)
    wave_before = [monitor.visual.width(), monitor.visual.height()]
    drag_by(grip, centre, 0, -60)
    drag_by(grip, QPointF(grip.corner_rects()[1].center()), -70, 0)
    QTest.qWait(300)
    wave_after = [monitor.visual.width(), monitor.visual.height()]
    capture('audio-resized', monitor)
    saved = source_view_size.saved_sizes()
    check('the waveform gets its own height and width, kept apart from the picture\'s',
          wave_after[1] < wave_before[1] - 40 and wave_after[0] < wave_before[0] - 100
          and saved.get('audio', {}).get('height') == wave_after[1] and saved.get('audio', {}).get('width') == wave_after[0],
          dict(before=wave_before, after=wave_after, saved=saved))
    # Double-click resets this kind to its default size.
    mouse(grip, QEvent.Type.MouseButtonPress, centre, Qt.MouseButton.LeftButton)
    mouse(grip, QEvent.Type.MouseButtonRelease, centre, Qt.MouseButton.NoButton)
    mouse(grip, QEvent.Type.MouseButtonDblClick, centre, Qt.MouseButton.LeftButton)
    mouse(grip, QEvent.Type.MouseButtonRelease, centre, Qt.MouseButton.NoButton)
    QTest.qWait(300)
    reset = [monitor.visual.width(), monitor.visual.height()]
    check('a double-click on the grip puts the waveform back to its default size', reset == wave_before
          and 'audio' not in source_view_size.saved_sizes(), dict(reset=reset, default=wave_before))
    drag_by(grip, centre, 0, -50)              # leave a size for the next steps' pictures
    QTest.qWait(200)

    # ---- after: sound dragged from the waveform onto an A lane -----------------------------------
    class Recorder:
        made = []

        def __init__(self, owner):
            self.owner, self.mime = owner, None
            Recorder.made.append(self)

        def setMimeData(self, mime):
            self.mime = mime

        def exec(self, *_args):
            return Qt.DropAction.CopyAction
    real_drag = studio_source_monitor.QDrag
    studio_source_monitor.QDrag = Recorder
    try:
        monitor.set_boundary('in_ms', 2000); monitor.set_boundary('out_ms', 6000)
        wave = monitor.waveform
        start = QPointF(wave.width() * .55, wave.height() * .5)
        mouse(wave, QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton)
        for step in range(1, 7):
            mouse(wave, QEvent.Type.MouseMove, QPointF(start.x() + step, start.y() + 7 * step), Qt.MouseButton.LeftButton)
        mouse(wave, QEvent.Type.MouseButtonRelease, QPointF(start.x() + 6, start.y() + 42), Qt.MouseButton.NoButton)
    finally:
        studio_source_monitor.QDrag = real_drag
    payload = json.loads(bytes(Recorder.made[-1].mime.data(SOURCE_MIME))) if Recorder.made else {}
    check('pressing on the waveform and pulling down starts a drag of the sound and its I-O range',
          len(Recorder.made) == 1 and payload.get('mode') == 'audio'
          and (payload.get('source_in_ms'), payload.get('source_out_ms')) == (2000, 6000), payload)

    timeline = page.timeline

    def lane_point(track_id, ms, kind='audio'):
        rects = timeline._audio_track_rects() if kind == 'audio' else timeline._video_track_rects()
        row = rects[track_id]
        return QPoint(round(timeline._time_to_x(ms)) + 2, round(row.center().y()))

    def drop(mime, point, name):
        options = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        enter, move = QDragEnterEvent(point, *options), QDragMoveEvent(point, *options)
        QApplication.sendEvent(timeline, enter); QApplication.sendEvent(timeline, move)
        app.processEvents(); timeline.repaint()
        capture(name, timeline)
        preview = getattr(timeline, '_file_drop_preview', None) or getattr(timeline, '_media_drop_preview', None)
        event = QDropEvent(QPointF(point), *options)
        QApplication.sendEvent(timeline, event)
        app.processEvents()
        return move.isAccepted() and event.isAccepted(), preview

    def song_clips():
        return {(t.id, c.timeline_in_ms, c.timeline_out_ms - c.timeline_in_ms, c.source_in_ms)
                for t in page.project.audio_tracks for c in t.clips if c.asset_id == song_asset.asset_id}
    if Recorder.made:
        mime = Recorder.made[-1].mime
        before, undo = song_clips(), page.undo_stack.index()
        accepted, _preview = drop(mime, lane_point(lane, 9_000), 'drop-audio-onto-lane')
        added = song_clips() - before
        check('dropped on the A lane under the pointer: lands there, at the pointer, 4 s from the range, one undo step',
              accepted and len(added) == 1 and next(iter(added))[0] == lane
              and abs(next(iter(added))[1] - 9_000) <= 400 and next(iter(added))[2:] == (4000, 2000)
              and page.undo_stack.index() == undo + 1, dict(added=sorted(added), lane=lane))
        page.undo_stack.undo(); app.processEvents()
        check('undo takes it away again', song_clips() == before, sorted(song_clips()))
        # Over a spot that is taken on that lane: a new A lane, shown before letting go.
        tracks_before = len(page.project.audio_tracks)
        accepted, _preview = drop(mime, lane_point(lane, 24_500), 'drop-audio-new-lane')
        added = song_clips() - before
        check('over a taken spot it goes to a new A lane', accepted and len(added) == 1
              and len(page.project.audio_tracks) == tracks_before + 1 and next(iter(added))[0] != lane,
              dict(added=sorted(added), tracks=[t.id for t in page.project.audio_tracks]))
        page.undo_stack.undo(); app.processEvents()
        check('undo removes the new lane with the clip', len(page.project.audio_tracks) == tracks_before)

    # The media pool's and the 本机素材库's drags of the song go to an A lane as well.
    from twobyteasr.studio.studio_source_monitor import source_mime
    before, undo = song_clips(), page.undo_stack.index()
    pool_mime = source_mime(page.project, SourceSelection.capture(page.project, song_asset.asset_id))
    accepted, _ = drop(pool_mime, lane_point(lane, 13_000), 'drop-pool-song')
    added = song_clips() - before
    check('the song from 素材 (media pool) lands on the A lane under the pointer', accepted and len(added) == 1
          and next(iter(added))[0] == lane, sorted(added))
    page.undo_stack.undo(); app.processEvents()
    from PySide6.QtCore import QMimeData
    from twobyteasr.studio.source_timeline_drop import VAULT_MIME
    vault = QMimeData(); vault.setData(VAULT_MIME, str(song).encode('utf8'))
    audio_before = {(t.id, c.id) for t in page.project.audio_tracks for c in t.clips}
    video_before = {(t.id, c.id) for t in page.project.video_tracks for c in t.clips}
    accepted, _ = drop(vault, lane_point(lane, 15_000), 'drop-library-song')
    wait(lambda: {(t.id, c.id) for t in page.project.audio_tracks for c in t.clips} != audio_before, 8)
    new_audio = {(t.id, c.id) for t in page.project.audio_tracks for c in t.clips} - audio_before
    new_video = {(t.id, c.id) for t in page.project.video_tracks for c in t.clips} - video_before
    check('the song from 素材库 (library) lands on an A lane, nothing on a picture track', accepted and len(new_audio) == 1
          and not new_video, dict(audio=sorted(new_audio), video=sorted(new_video)))
    result['passed'] = all(item['passed'] for item in result['checks'])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--phase', choices=('before', 'after'), required=True)
    parser.add_argument('--shots', type=Path)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts:
        raise ValueError('Output must be under a tmp/ folder')
    output.mkdir(parents=True, exist_ok=True)
    shots = args.shots.resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output/'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                      TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0, str(ROOT))
    if args.child:
        import faulthandler
        fault = open(output/'fault.log', 'w', encoding='utf-8')
        faulthandler.enable(fault, all_threads=True)
        from twobyteasr.test_isolation import install
        install()
        try:
            result = run_window(output, shots, args.phase, make_media(output.parent/'media'))
        except Exception as error:
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        import ctypes
        from ctypes import wintypes
        code = 0 if result.get('passed') else 1
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
        os._exit(code)
    sys.path.insert(0, str(ROOT/'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(output),
               '--phase', args.phase, '--child']
    if shots is not None:
        command += ['--shots', str(shots)]
    code = run_on_desktop(command, cwd=ROOT, env=env, output=output/'process', timeout=420)
    path = output/'result.json'
    print(path.read_text('utf-8') if path.exists() else 'No result')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
