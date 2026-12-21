"""SAM box -> default track -> control / cutout -> real sticker -> MP4 position checks."""
import json
import os
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / 'tmp' / 'sam-follow-window'
OUT.mkdir(parents=True, exist_ok=True)
DATA = OUT / f'data-{os.getpid()}'
os.environ.update(QT_QPA_PLATFORM='windows', LOCALAPPDATA=str(DATA), TWOBYTEASR_HANG_DUMP='0',
                  **{'2BYTEASR_USER_DATA_ROOT': str(DATA)})

import av
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.media import sam2_engine as engine
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline import parenting
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.video_keyframes import MOTION
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from tests.test_w2e_object_mask_and_tracking import await_gui, drag
from tests.test_parenting import corners, find

DURATION = 2400
SOURCE = OUT / 'source.mp4'
SIZE = 1920, 1080


def capture(page, name):
    QTest.qWait(110)
    assert page.windowHandle().isExposed()
    if not page.isActiveWindow():
        page.raise_()
        page.activateWindow()
        QTest.qWait(150)
    assert page.isActiveWindow()
    # Window DCs miss the native video child. Capture the foreground client only.
    origin = page.mapToGlobal(QPoint()) - page.screen().geometry().topLeft()
    screen = page.screen().grabWindow(0, origin.x(), origin.y(), page.width(), page.height())
    scaled = screen.scaledToWidth(1400)
    if name.endswith(('-playing', '-later', '-bound')):
        image = scaled.toImage().convertToFormat(QImage.Format_RGBA8888)
        rgba = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4)
        view = rgba[35:int(image.height()*.47), 280:1090]
        y, x = np.nonzero((view[:, :, 0]>215) & (view[:, :, 1]<45) & (view[:, :, 2]>215))
        print(name, 'preview marker', len(x), (float(np.median(x)), float(np.median(y))) if len(x) else None)
    assert scaled.save(str(OUT / (name+'.png')))
    if name.endswith(('-playing', '-later')):
        assert len(x) > 20
        return np.array([np.median(x), np.median(y)])


def setup(page):
    project = SubtitleProject(media=StudioMedia(str(SOURCE), SOURCE.name, DURATION, 'sam-follow',
                                                width=1920, height=1080))
    project.render_settings.update(play_res_x=1920, play_res_y=1080)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=1920, height=1080, fps=60)
    path = save_project(project, OUT / f'test-{os.getpid()}.2byteproj')
    page.resize(1520, 900)
    page.setWindowFlag(Qt.WindowStaysOnTopHint)
    page.show()
    page.raise_()
    page.activateWindow()
    ready = []
    page.open_project(path, on_ready=lambda: ready.append(True))
    await_gui(lambda: ready and page.object_mask_button.isVisible(), seconds=15)
    p = page.project
    owner = p.video_tracks[0]
    owner_id, source_id = owner.id, owner.clips[0].id
    page._video_clip_selected(owner_id, source_id)
    page._seek(0.)
    page.timeline.set_playhead(0)
    page.object_mask_button.setChecked(True)
    tool = page.video.object_masks
    await_gui(lambda: tool.frame is not None and tool.frame.ms == 0 and tool.canvas.isVisible(),
              lambda: tool.panel.status.text(), seconds=10)
    print('first', tool.frame.ms, tool.target[1].source_out_ms, engine.status(), flush=True)
    assert tool.model_selects(), engine.status()
    tool.set_tool('box')
    drag(tool, (54, 39.6), (82, 80))
    await_gui(lambda: tool.current() is not None and not tool.seg_job, lambda: tool.panel.status.text(), seconds=28)
    print('selection', tool.panel.status.text(), tool.panel.status.toolTip(), flush=True)
    assert engine.loaded() and 'SAM' in tool.panel.status.text()
    print('stream_supported', getattr(engine.shared(), 'stream_supported', False), flush=True)
    capture(page, 'selected')
    print('track profile', tool.track_profile, tool.target[1].source_out_ms)
    assert tool.track_profile == 'standard' and tool.target[1].source_out_ms == DURATION
    tool.track('both')
    assert tool.tracking
    await_gui(lambda: not tool.tracking, lambda: tool.panel.status.text(), seconds=26)
    metrics = getattr(engine.shared(), 'stream_metrics', [])
    print('stream_metrics', metrics, flush=True)
    (OUT / 'stream-metrics.json').write_text(json.dumps(metrics, indent=2))
    assert any(m.get('anchors') and m.get('flows') for m in metrics), metrics
    mask = tool.current()
    print('tracked', len(mask.keys), mask.keys[-1].ms, tool.panel.status.text(), tool.panel.status.toolTip())
    assert len(mask.keys) > 10 and mask.keys[-1].ms > DURATION-90 and '基础追踪' not in tool.panel.status.text()
    (OUT / 'tracked-mask.json').write_text(json.dumps(mask.to_dict()))
    capture(page, 'tracked')
    panel = tool.panel
    panel.controls['follow_jump'].click()
    QTest.qWait(160)
    assert panel.motion_box.isVisible()
    panel.controls['motion_copy'].click()
    panel.controls['motion_control'].click()
    QTest.qWait(120)
    control = page._selected_video_clip()[1]
    assert control.effects[MOTION] == page._motion_key_clipboard
    return owner_id, source_id, control.id, mask.id


def sticker(page):
    image = QImage(*SIZE, QImage.Format_ARGB32)
    image.fill(QColor('#ff00ff'))
    path = OUT / 'tag.png'
    assert image.save(str(path))
    from twobyteasr.media.animated_gif import prepare_gif, sampling_fps
    _, info = prepare_gif(path)
    ids = []
    def insert(p):
        asset = add_media_asset(p, path, duration_ms=info['duration_ms'],
                                video_metadata=dict(has_video=True, width=info['width'], height=info['height'],
                                                    fps=sampling_fps(info)))
        lane = create_video_track(p)
        item = add_video_clip(p, lane.id, asset.asset_id, timeline_in_ms=0,
                              source_out_ms=DURATION, audio_enabled=False)
        ids.extend([lane.id, item.id])
    page.undo_stack.push(media_graph_command(page.project, '测试贴图', insert))
    return ids


def verify(page, route, parent_id):
    p = page.project
    page._seek(0.)
    page.timeline.set_playhead(0)
    lane, key = sticker(page)
    page._video_clip_selected(lane, key)
    page._refresh_video_transform_panel()
    page._video_transform_committed(lane, key, dict(position_x=.47, position_y=.42, scale_x=.04, scale_y=.05))
    def centre(ms):
        return np.mean(corners(p, key, ms, SIZE), axis=0)
    init = centre(0)
    assert page.parent_card.bind(parent_id)
    ref = find(p, key).effects[parenting.KEY]
    print(route, 'link', ref['kind'], 'child', key, 'parent', parent_id)
    assert ref['clip_id'] == parent_id and (ref['kind'] == 'mask_anchor') == (route == 'cutout')
    assert np.linalg.norm(init - centre(0)) < 1
    page._video_transform_committed(lane, key, dict(position_x=.49, position_y=.365, scale_x=.042, scale_y=.052,
                                                  rotation=10.))
    assert np.linalg.norm(init-centre(0)) > 12
    assert find(p, key).effects[parenting.KEY]['clip_id'] == parent_id
    capture(page, route+'-bound')
    page._toggle_playback()
    await_gui(lambda: page.timeline.playhead_ms > 450, lambda: page.timeline.playhead_ms, seconds=5)
    first = capture(page, route+'-playing')
    await_gui(lambda: page.timeline.playhead_ms > 1400, lambda: page.timeline.playhead_ms, seconds=4)
    last = capture(page, route+'-later')
    assert np.linalg.norm(first-last) > 2, (first, last)
    page.video.set_paused(True)
    print(route, 'played', page.timeline.playhead_ms)
    QTest.qWait(120)
    target = OUT / (route+'.mp4')
    settings = RenderSettings(encoder='h264_nvenc', preset='fast', quality=18, width=1920,
                              height=1080, fps=60, audio_codec='none')
    graph = capture_video_graph(p)
    job = RenderJob(str(SOURCE), '', str(target), settings, start_seconds=0, duration_seconds=DURATION/1000,
                    overwrite_existing=True, video_graph=graph)
    started = monotonic()
    run_render_job(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe', job, cancelled=lambda: monotonic()-started > 22)
    print(route, 'export seconds', monotonic()-started)
    samples = []
    with av.open(str(target)) as film:
        for i, frame in enumerate(film.decode(video=0)):
            if i % 12 and i != 143:
                continue
            ms = round(frame.time * 1000)
            expected = centre(ms)
            rgb = frame.to_ndarray(format='rgb24')
            y, x = np.nonzero((rgb[:,:,0]>215) & (rgb[:,:,1]<45) & (rgb[:,:,2]>215))
            assert len(x) > 150, (route, i, len(x))
            seen = np.array([np.median(x), np.median(y)])
            samples.append(dict(ms=ms, expected=expected.tolist(), seen=seen.tolist(),
                                error=float(np.linalg.norm(expected-seen))))
            if i in (0, 72, 143):
                frame.to_image().save(OUT / f'{route}-{i}.png')
    print(route, 'frames', i+1, 'samples', len(samples), 'max drift', max(s['error'] for s in samples),
          'movement', np.ptp([s['seen'] for s in samples], axis=0))
    (OUT / f'{route}.json').write_text(json.dumps(samples, indent=2))
    assert i+1 == 144 and max(s['error'] for s in samples) < 4
    assert max(np.ptp([s['seen'] for s in samples], axis=0)) > 8


def run():
    engine.model_path = lambda: Path(sys.argv[1]).resolve()
    engine.worker_script = lambda: ROOT / 'scripts/sam2_mask_worker.py'
    engine.runtime_python = lambda: sys.executable
    if not SOURCE.exists():
        import subprocess
        subprocess.run([ROOT/'tools/ffmpeg/bin/ffmpeg.exe', '-nostdin', '-v', 'error',
                        '-itsoffset', '-0.027018', '-i', ROOT/'tmp/nv-follow/motion.mp4',
                        '-an', '-c:v', 'copy', SOURCE], check=True, timeout=12)
    app = QApplication([])
    assert app.platformName() == 'windows'
    page = SubtitleStudioPage()
    try:
        owner, source, control, mask = setup(page)
        head = page.undo_stack.index()
        verify(page, 'control', control)
        page.undo_stack.setIndex(head)
        page._seek(0.)
        page.timeline.set_playhead(0)
        page._video_clip_selected(owner, source)
        page.object_mask_button.setChecked(True)
        tool = page.video.object_masks
        await_gui(lambda: tool.target and tool.target[1].id == source and tool.frame is not None,
                  lambda: tool.panel.status.text(), seconds=5)
        tool.select(mask)
        tool.extract()
        cut = page._selected_video_clip()[1]
        assert cut.id != source and cut.effects['object_masks'][0]['use'] == 'cutout'
        capture(page, 'extracted')
        tool.set_solo(False)
        page.object_mask_button.setChecked(False)
        verify(page, 'cutout', cut.id)
    finally:
        page.close_page()
        page.hide()
        app.processEvents()
        engine.shutdown()


if __name__ == '__main__':
    run()
