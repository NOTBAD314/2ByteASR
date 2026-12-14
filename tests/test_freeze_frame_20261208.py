"""2026-12-08 (user): 静止帧 — hold the picture under the playhead as a clip of its own, to cut one
frame out and keep it for as long as wanted.

The picture is a generated asset (one FFV1 frame that lasts an hour), its clip sits on a track above
the source. No new field in the project file.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtGui import QImage, QUndoStack

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoTransform
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.timeline.freeze_frame import (FREEZE_ASSET_MS, FREEZE_CLIP_MS, freeze_asset, freeze_at, is_freeze,
                                               source_clip_at)
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track, trim_video_clip

from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, studio_masks  # noqa: F401

FFMPEG = ffmpeg_tool()
needs_ffmpeg = pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled ffmpeg required')


def _source(folder, name, color):
    path = folder / f'{name}.mkv'
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color={color}:s=320x180:r=10:d=2',
                           '-c:v', 'ffv1', str(path)], purpose='freeze frame fixture', check=True, timeout=20)
    return path


def _project(tmp_path):
    """Red on V1, a smaller blue picture on V2, both two seconds."""
    project = SubtitleProject(media=StudioMedia(path=str(_source(tmp_path, 'base', 'red')), duration_ms=2000, width=320, height=180))
    project.validate()
    asset = add_media_asset(project, _source(tmp_path, 'layer', 'blue'), duration_ms=2000,
                            video_metadata={'width': 320, 'height': 180, 'has_video': True}, audio_metadata={'has_audio': False})
    track = create_video_track(project, 'V2')
    clip = add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=0)
    clip.transform = VideoTransform(scale_x=.5, scale_y=.5, position_x=.7, position_y=.3)
    return project, track, clip


def _freeze_clip(project):
    return next((track, clip) for track in project.video_tracks for clip in track.clips
                if is_freeze(next(asset for asset in project.media_pool if asset.asset_id == clip.asset_id)))


def test_the_picture_is_one_frame_that_lasts_an_hour_and_is_written_once(tmp_path):
    from twobyteasr.exports.frame_export import decode_frame
    rows, cols = np.indices((36, 64))
    pixels = np.dstack([cols*4, rows*7, (rows+cols) % 256, np.full_like(rows, 255)]).astype(np.uint8)
    asset = freeze_asset(pixels, source_asset_id='a1', source_name='实况.mp4', source_ms=83_456, directory=tmp_path)
    again = freeze_asset(pixels, source_asset_id='a1', source_name='实况.mp4', source_ms=83_456, directory=tmp_path)
    assert is_freeze(asset) and asset.duration_ms == FREEZE_ASSET_MS == 3_600_000
    assert asset.display_name == '静止帧 · 实况 01:23.456'
    assert again.canonical_source == asset.canonical_source and again.asset_id != asset.asset_id
    assert [path.suffix for path in tmp_path.iterdir()] == ['.mkv']                 # one file, no leftovers
    assert asset.video_metadata['generator']['source_ms'] == 83_456 and not asset.audio_metadata['has_audio']
    other = freeze_asset(pixels, source_asset_id='a1', source_name='实况.mp4', source_ms=83_500, directory=tmp_path)
    assert other.canonical_source != asset.canonical_source
    for seconds in (0, 3, 1800, 3599):                                               # the same picture all the way
        image, _ = decode_frame(asset.canonical_source, Fraction(seconds))
        assert (image.width(), image.height()) == (64, 36)
        colour = image.pixelColor(40, 20)
        assert (colour.blue(), colour.green(), colour.red()) == tuple(int(v) for v in pixels[20, 40, :3]), seconds
    with pytest.raises(ValueError):
        freeze_asset(np.zeros((4, 4, 3), np.uint8), directory=tmp_path)


@needs_ffmpeg
def test_freezing_lays_a_five_second_clip_above_the_source_as_one_undo_step(tmp_path):
    from twobyteasr.exports.frame_export import decode_frame
    from twobyteasr.projects.studio_project_controller import load_project, save_project
    project, blue_track, blue = _project(tmp_path)
    before = [(track.id, [clip.id for clip in track.clips]) for track in project.video_tracks]
    pool = [asset.asset_id for asset in project.media_pool]
    assert source_clip_at(project, 500)[1].id == blue.id                             # the topmost picture
    assert source_clip_at(project, 500, project.video_tracks[0].clips[0].id)[0].id == project.video_tracks[0].id
    stack = QUndoStack()
    command = freeze_at(project, 500, blue.id, directory=tmp_path/'generated')
    stack.push(command)
    track, clip = _freeze_clip(project)
    assert (track.id, clip.id) == (command.track_id, command.clip_id) and stack.count() == 1
    assert track.z_index > blue_track.z_index                                        # above what it was taken from
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) == (500, 500+FREEZE_CLIP_MS, 0, FREEZE_CLIP_MS)
    assert vars(clip.transform) == vars(blue.transform) and clip.transform is not blue.transform    # where its source sits
    asset = next(item for item in project.media_pool if item.asset_id == clip.asset_id)
    assert asset.display_name.startswith('静止帧 · layer 00:00.5') and asset.video_metadata['generator']['source_asset_id'] == blue.asset_id
    colour = decode_frame(asset.canonical_source, Fraction(0))[0].pixelColor(100, 100)
    assert colour.blue() > 200 and colour.red() < 40
    # Its length is the clip's: the right edge pulls out to as long as wanted.
    trim_video_clip(project, track.id, clip.id, source_in_ms=0, source_out_ms=40_000)
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (500, 40_500)
    path = save_project(project, tmp_path/'frozen.2byteproj')
    reopened = load_project(path)
    again_track, again = _freeze_clip(reopened)
    assert (again.timeline_out_ms, again.source_out_ms) == (40_500, 40_000) and again_track.id == track.id
    trim_video_clip(project, track.id, clip.id, source_in_ms=0, source_out_ms=FREEZE_CLIP_MS)
    stack.undo()
    assert [(track.id, [clip.id for clip in track.clips]) for track in project.video_tracks if track.clips] == before
    assert [asset.asset_id for asset in project.media_pool] == pool
    stack.redo()
    assert _freeze_clip(project)[1].id == command.clip_id and len(project.media_pool) == len(pool) + 1
    # A freeze of a freeze is the same picture; nothing under the playhead says so in words.
    second = freeze_at(project, 1500, command.clip_id, directory=tmp_path/'generated')
    again = decode_frame(second.asset.canonical_source, Fraction(0))[0]
    assert again.size() == decode_frame(asset.canonical_source, Fraction(0))[0].size() and again.pixelColor(100, 100) == colour
    assert second.asset.video_metadata['generator']['source_ms'] == 0
    with pytest.raises(ValueError, match='没有视频画面'):
        freeze_at(project, 90_000, directory=tmp_path/'generated')


@needs_ffmpeg
def test_a_long_freeze_exports_its_picture_on_both_routes(tmp_path, monkeypatch):
    """The asset is one frame: asking FFmpeg to seek into it returned nothing (so the direct route
    reads generated pictures from their start)."""
    from twobyteasr.exports import export_filtergraph, export_run_log
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.rendering.ass_compiler import compile_ass
    project, _blue_track, blue = _project(tmp_path)
    command = freeze_at(project, 500, blue.id, directory=tmp_path/'generated')
    command.redo()
    trim_video_clip(project, command.track_id, command.clip_id, source_in_ms=0, source_out_ms=40_000)
    ass = tmp_path/'empty.ass'
    ass.write_text(compile_ass(project), encoding='utf-8-sig')

    def job(name):
        return RenderJob(str(project.media.path), str(ass), str(tmp_path/f'{name}.mkv'),
                         RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none',
                                        fps=10, quality=0, pixel_format='yuv444p'),
                         start_seconds=30, duration_seconds=.4, video_graph=capture_video_graph(project))

    def frame(path):
        target = tmp_path/(Path(path).stem + '.png')
        run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-i', str(path), '-frames:v', '1', str(target)],
                              purpose='freeze export pixels', check=True, timeout=20)
        return QImage(str(target))
    routes, original = [], export_run_log.note_export
    monkeypatch.setattr(export_run_log, 'note_export',
                        lambda key, value: (routes.append(value.get('route')) if key == 'export_route' else None, original(key, value))[1])
    pictures = [frame(run_render_job(FFMPEG, job('direct')))]
    if 'direct_filtergraph' in routes:
        monkeypatch.setattr(export_filtergraph, 'simple_video_clips', lambda graph: None)
        pictures.append(frame(run_render_job(FFMPEG, job('raster'))))
    for index, picture in enumerate(pictures):
        routes.append(index)
        assert (picture.width(), picture.height()) == (320, 180)
        inside, outside = picture.pixelColor(224, 54), picture.pixelColor(30, 150)
        # Thirty seconds in, long after the two-second sources ended: the held blue picture, where it was.
        assert inside.blue() > 200 and inside.red() < 50, (routes, inside.getRgb())
        assert outside.blue() < 50, (routes, outside.getRgb())


def test_the_shortcut_and_the_command_exist():
    from twobyteasr.studio.shortcut_registry import current_values
    assert current_values()['freeze_frame'] == 'Ctrl+Shift+K'


def test_a_frozen_frame_is_cut_out_without_tracking(studio_masks):
    """The whole point (user): freeze, drag a box on that one picture, and the cut-out holds for the
    whole clip — nothing to track, no "one frame only?" question."""
    from PySide6.QtWidgets import QMessageBox
    from twobyteasr.timeline.object_masks import EFFECT_KEY, ObjectMask
    page, control = studio_masks
    panel, dock = control.panel, control.canvas.dock
    source = control.target[1]
    assert not control.on_still() and not dock.buttons['freeze'].isHidden()
    page._seek(.3)
    page.timeline.set_playhead(300)
    index = page.undo_stack.index()
    assert page._freeze_frame_at_playhead()
    assert page.undo_stack.index() == index + 1 and '静止帧' in page.save_state.text()
    track, clip = _freeze_clip(page.project)
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms) == (300, 300 + FREEZE_CLIP_MS, 0)
    assert track.id != page.project.video_tracks[0].id and clip.id != source.id
    await_gui(lambda: control.on_still() and control.frame is not None and control.target[1].id == clip.id,
              lambda: (control.target and control.target[1].id, clip.id, source.id, control.opened,
                       page.object_mask_button.isChecked(), control.panel.status.text()), seconds=8)
    control.set_tool('rect')
    drag(control, (30, 20), (90, 60))
    mask = control.current()
    assert mask is not None and len(mask.keys) == 1
    assert (mask.start_ms, mask.end_ms) == (0, FREEZE_ASSET_MS)                      # however long the clip is pulled
    assert mask.active_at(0) and mask.active_at(1_800_000)
    await_gui(lambda: panel.actions.isVisible())
    assert panel.tabs['track'].isHidden() and panel.tab == 'use' and '静止帧' in panel.use_note.text()
    control.reflect()
    dock.reflect(mask, control.tool, False)
    assert dock.buttons['track'].isHidden() and dock.buttons['freeze'].isHidden() and dock.chip.text() == '静止帧'
    keys = len(mask.keys)
    control.track('both')
    assert control.tracking is None and len(control.current().keys) == keys and '不用追踪' in panel.status.text()
    tracks = len(page.project.video_tracks)
    panel.controls['extract'].click()
    assert panel.findChild(QMessageBox) is None                                      # nothing to ask
    await_gui(lambda: len(page.project.video_tracks) == tracks + 1, lambda: panel.status.text())
    layer = page.project.video_tracks[-1].clips[0]
    cutout = ObjectMask.from_dict(layer.effects[EFFECT_KEY][0])
    assert cutout.use == 'cutout' and layer.asset_id == clip.asset_id
    assert (layer.timeline_in_ms, layer.timeline_out_ms) == (clip.timeline_in_ms, clip.timeline_out_ms)
    page.undo_stack.undo()                                                           # the cut-out
    page.undo_stack.undo()                                                           # the box
    page.undo_stack.undo()                                                           # the freeze
    assert not any(is_freeze(asset) for asset in page.project.media_pool)
    assert [len(track.clips) for track in page.project.video_tracks if track.clips] == [1]


def test_a_frozen_puppet_is_the_drawn_frame_and_keeps_its_clear_margins(tmp_path):
    """2026-12-12: it was the picture at rest in the middle of a black sheet."""
    from PIL import Image
    from twobyteasr.exports.frame_export import decode_frame
    from .puppet_fakes import binding, installed
    sheet = np.zeros((180, 240, 4), np.uint8)
    sheet[30:150, 40:200] = 200, 60, 60, 255
    Image.fromarray(sheet).save(tmp_path/'still.png')

    class Drawn:
        identity = 'fake-drawn:1'

        def render(self, request):
            picture = np.array(request.pixels)
            picture[60:120, 40:120] = 10, 240, 20, 255             # BGRA: what only the engine draws
            picture[0:10, 0:10] = 10, 240, 20, 128
            return picture

        def close(self):
            pass
    project, track, clip = _project(tmp_path)
    asset = add_media_asset(project, tmp_path/'still.png', duration_ms=5000,
                            video_metadata={'width': 240, 'height': 180, 'has_video': True}, audio_metadata={'has_audio': False})
    clip.asset_id = asset.asset_id
    clip.effects = binding()
    with installed(lambda purpose: Drawn()):
        command = freeze_at(project, 500, clip.id, directory=tmp_path/'generated')
    picture = decode_frame(command.asset.canonical_source, 0)[0]
    assert (picture.width(), picture.height()) == (240, 180)
    inside = picture.pixelColor(80, 90)
    assert inside.green() > 220 and inside.red() < 40 and inside.alpha() == 255
    assert picture.pixelColor(5, 100).alpha() == 0
    assert 120 < picture.pixelColor(5, 5).alpha() < 136
    command.redo()
    frozen = freeze_at(project, 600, command.clip_id, directory=tmp_path/'generated')       # of the frozen one
    assert decode_frame(frozen.asset.canonical_source, 0)[0].pixelColor(5, 100).alpha() == 0


def test_a_frozen_picture_keeps_its_clear_parts(tmp_path):
    from PIL import Image
    from twobyteasr.exports.frame_export import decode_frame
    sheet = np.zeros((180, 320, 4), np.uint8)
    sheet[30:150, 40:200] = 200, 60, 60, 255
    Image.fromarray(sheet).save(tmp_path/'sticker.png')
    project, _track, clip = _project(tmp_path)
    asset = add_media_asset(project, tmp_path/'sticker.png', duration_ms=5000,
                            video_metadata={'width': 320, 'height': 180, 'has_video': True}, audio_metadata={'has_audio': False})
    clip.asset_id = asset.asset_id
    command = freeze_at(project, 500, clip.id, directory=tmp_path/'generated')
    picture = decode_frame(command.asset.canonical_source, 0)[0]
    assert picture.pixelColor(300, 90).alpha() == 0 and picture.pixelColor(100, 90).alpha() == 255
