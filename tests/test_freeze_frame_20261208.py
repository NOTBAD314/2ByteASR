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
from twobyteasr.timeline.freeze_frame import FREEZE_ASSET_MS, freeze_asset, freeze_at, is_freeze, source_clip_at
from twobyteasr.timeline.still_length import DEFAULT_STILL_MS as FREEZE_CLIP_MS       # one rule for every still (2026-12-23)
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
def test_freezing_lays_a_clip_above_the_source_as_one_undo_step(tmp_path):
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
    assert cutout.use == 'cutout' and layer.asset_id != clip.asset_id and cutout.active_at(600_000)
    assert (layer.timeline_in_ms, layer.timeline_out_ms) == (300, 300 + FREEZE_CLIP_MS)     # it was one frame until 2026-12-23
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


@needs_ffmpeg
def test_selected_object_stays_clear_over_film_through_extension_reload_and_export(tmp_path):
    import av
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project_controller import load_project, save_project
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.timeline.freeze_frame import selection_picture
    from twobyteasr.timeline.object_masks import EFFECT_KEY, ObjectMask, Shape, extract_command
    from twobyteasr.playback.masked_picture import masked_picture
    from twobyteasr.exports.frame_export import decode_frame
    project, track, blue = _project(tmp_path)
    project.media_pool[0].video_metadata['fps'] = 30000/1001
    asset = next(a for a in project.media_pool if a.asset_id == blue.asset_id)
    blue.timeline_in_ms, blue.timeline_out_ms = 100, 900
    blue.source_in_ms, blue.source_out_ms, blue.playback_rate = 400, 2000, 2.
    blue.transform.rotation = 15
    blue.effects.update(crop={'left': 5}, video_keyframes={'position_x': [[400,.5,'linear'], [2000,.9,'linear']]})
    mask = ObjectMask.new(1200, Shape.box('rect', (.25, .25, .75, .75)), 1300)
    blue.effects[EFFECT_KEY] = [mask.to_dict()]
    still = selection_picture(asset, blue.effects, 1200, mask, 1200, directory=tmp_path/'generated')
    cmd, lane, cid = extract_command(project, track.id, blue.id, mask.id, still=still, position_ms=500)
    stack = QUndoStack()
    stack.push(cmd)
    clip = _freeze_clip(project)[1]
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.playback_rate) == (500, 3500, 1.)
    assert clip.transform.position_x == pytest.approx(.7) and clip.transform.rotation == 15
    assert clip.effects['crop']['left'] == 5
    assert still[0].video_metadata['generator']['source_ms'] == 1200
    stack.undo()
    assert blue.effects[EFFECT_KEY] and still[0] not in project.media_pool
    stack.redo()
    track.enabled = False
    for duration in (5000, 30000, 600000):
        trim_video_clip(project, lane, cid, source_in_ms=0, source_out_ms=duration)
        reopened = load_project(save_project(project, tmp_path/f'held-{duration}.2byteproj'))
        held = _freeze_clip(reopened)[1]
        assert held.timeline_out_ms == 500 + duration
        matte = ObjectMask.from_dict(held.effects[EFFECT_KEY][0])
        for ms in (0, duration//2, duration-1):
            frame = decode_frame(still[0].canonical_source, Fraction(ms,1000))[0]
            pixels = masked_picture(frame, [matte], ms)
            assert pixels.pixelColor(160,90).alpha() == 255 and pixels.pixelColor(25,50).alpha() == 0
    ass = tmp_path/'empty.ass'
    ass.write_text(compile_ass(reopened), encoding='utf-8-sig')
    job = RenderJob(str(reopened.media.path), str(ass), str(tmp_path/'alpha.mkv'),
                    RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none',
                                   fps=10, quality=0, pixel_format='yuv444p'),
                    start_seconds=1.1, duration_seconds=.4, video_graph=capture_video_graph(reopened))
    with av.open(str(run_render_job(FFMPEG, job))) as movie:
        frames = [frame.to_ndarray(format='rgb24') for frame in movie.decode(video=0)]
    assert len(frames) == 4
    for rgb in frames:
        assert rgb[54,224,2] > 200 and rgb[54,224,0] < 55
        assert rgb[54,164,0] > 200 and rgb[54,164,2] < 55
    from dataclasses import replace
    from twobyteasr.timeline.freeze_frame import bake_command, bake_picture
    baked = bake_picture(still[0], matte, 0, directory=tmp_path/'generated')
    bake_command(reopened, lane, cid, matte, baked).redo()
    job = replace(job, output_path=str(tmp_path/'baked.mkv'), video_graph=capture_video_graph(reopened))
    with av.open(str(run_render_job(FFMPEG, job))) as movie:
        baked_frames = [frame.to_ndarray(format='rgb24') for frame in movie.decode(video=0)]
    assert len(baked_frames) == len(frames)
    for before, after in zip(frames, baked_frames):
        assert after[54,224,2] > 200 and after[54,164,0] > 200
        assert np.mean(np.abs(after.astype(np.int16)-before)) < 1


def test_bake_and_png_preserve_alpha_and_transform_without_source(tmp_path):
    from copy import deepcopy
    from dataclasses import replace
    from PIL import Image
    from twobyteasr.projects.studio_project_controller import save_project, load_project
    from twobyteasr.timeline.freeze_frame import (selection_picture, bake_command, bake_picture, transparent_object,
                                                 save_object_png)
    from twobyteasr.timeline.object_masks import ObjectMask, Shape, EFFECT_KEY, extract_command
    from twobyteasr.exports.frame_export import decode_frame
    rgba = np.zeros((120, 200, 4), np.uint8)
    rgba[8:-8, 5:-5] = [40, 100, 250, 155]
    path = tmp_path/'source.png'
    Image.fromarray(rgba).save(path)
    project = SubtitleProject(media=StudioMedia(path=str(path), duration_ms=2000, width=200, height=120))
    project.validate()
    track = project.video_tracks[0]
    source = track.clips[0]
    asset = project.media_pool[0]
    mask = replace(ObjectMask.new(0, Shape.box('ellipse', (.22,.24,.65,.72)), 2000), feather=3)
    source.effects[EFFECT_KEY] = [mask.to_dict()]
    for _ in range(4):
        picture, held, preview = selection_picture(asset, source.effects, 0, mask, 0, directory=tmp_path, preview=True)
    assert len(list(tmp_path.glob('*.mkv'))) == 1 and preview[1].pixelColor(90, 60).alpha() == 155
    stack = QUndoStack()
    cmd, lane, cid = extract_command(project, track.id, source.id, mask.id, still=(picture,held), position_ms=0)
    stack.push(cmd)
    trim_video_clip(project, lane, cid, source_in_ms=0, source_out_ms=600000)
    top, clip = _freeze_clip(project)
    clip.transform = VideoTransform(scale_x=.75, scale_y=.8, position_x=.62, position_y=.44, rotation=22, opacity=.6)
    twin = deepcopy(clip)
    twin.id = 'copy'
    twin.timeline_in_ms, twin.timeline_out_ms = 600000, 1200000
    top.clips.append(twin)
    path.unlink()  # The original decoder is no longer available.
    isolated = transparent_object(picture, {}, 0, held, 0)
    layer = {'clip_id': cid, 'effects': clip.effects, 'transform': vars(clip.transform)}
    for crop in (False, True):
        save_object_png(tmp_path/f'{crop}.png', isolated, layer, (400, 240), crop=crop)
    with Image.open(tmp_path/'False.png') as full, Image.open(tmp_path/'True.png') as cropped:
        bounds = full.getchannel('A').getbbox()
        assert full.size == (400, 240) and cropped.info['CanvasSize'] == '400,240'
        assert cropped.info['CanvasOrigin'] == f'{bounds[0]},{bounds[1]}'
        assert full.crop(bounds).tobytes() == cropped.tobytes()
        alpha = np.array(full)[:, :, 3]
        assert 91 <= alpha.max() <= 94 and len(np.unique(alpha)) > 20
    baked = bake_picture(picture, held, 0, directory=tmp_path)
    stack.push(bake_command(project, lane, cid, held, baked))
    assert clip.asset_id == baked.asset_id and EFFECT_KEY not in clip.effects
    assert twin.asset_id == picture.asset_id and EFFECT_KEY in twin.effects
    stack.undo()
    assert clip.asset_id == picture.asset_id and EFFECT_KEY in clip.effects and baked not in project.media_pool
    stack.redo()
    reopened = load_project(save_project(project, tmp_path/'baked.2byteproj'))
    final = next(item for t in reopened.video_tracks for item in t.clips if item.id == cid)
    assert final.transform == clip.transform and final.timeline_out_ms == 600000 and EFFECT_KEY not in final.effects
    assert len(list(tmp_path.glob('*.mkv'))) == 2
    for ms in (0, 599999):
        result = decode_frame(baked.canonical_source, Fraction(ms, 1000))[0]
        assert result == isolated


def test_ui_extract_bake_export_and_undo(studio_masks, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from PIL import Image
    from twobyteasr.timeline.object_masks import EFFECT_KEY
    page, c = studio_masks
    c.set_tool('rect')
    drag(c, (26,23), (51,54))
    assert c.freeze_selection()
    await_gui(lambda: c.on_still() and c.frame is not None and c.current(), c.panel.status.text)
    c.paint_layers()
    original = c.target[1].asset_id
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(tmp_path/'object.png'), '裁剪到对象边界 (*.png)'))
    c.canvas.dock.buttons['png'].click()
    await_gui(lambda: c._png_job is None, c.panel.status.text)
    with Image.open(tmp_path/'object.png') as png:
        assert 'CanvasOrigin' in png.info and png.width < 144
    c.canvas.dock.buttons['bake'].click()
    await_gui(lambda: c.target and c.target[1].asset_id != original and c.frame is not None, c.panel.status.text)
    assert EFFECT_KEY not in c.target[1].effects
    page.undo_stack.undo()
    await_gui(lambda: c.target and c.target[1].asset_id == original and c.masks(), c.panel.status.text)
