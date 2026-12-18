"""Photos, GIFs and made layers have no beginning: both their edges pull out (2026-12-15, user: 「拖入 jpg 或 png
不能往前延伸只能一直往后延伸」). Text, shape and colour layers also stopped at five seconds to the right."""
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtGui import QImage, QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.timeline import held_pictures
from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, media_edit_limit, preview_clip_edit, trim_bounds

from .test_freeze_frame_20261208 import FFMPEG, needs_ffmpeg, run_hidden_subprocess

APP = QApplication.instance() or QApplication([])


def project_with(path, *, duration=5000, at=6000, effects=None, fps=30.):
    project = SubtitleProject(StudioMedia('film.mp4', duration_ms=30_000, width=64, height=48))
    project.validate()
    asset = MediaAsset('still', str(path), Path(path).name, 'first', duration,
                       {'has_video': True, 'width': 64, 'height': 48, 'fps': fps}, {'has_audio': False})
    project.media_pool.append(asset)
    project.video_tracks.append(VideoTrack('V2', 'V2', [VideoClip('p', 'still', 0, 5000, at, at+5000, audio_enabled=False,
                                                                  effects=effects or {})], z_index=1))
    project.validate()
    return project, asset


def found(project, clip_id='p'):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == clip_id)


def span(clip):
    return clip.timeline_in_ms, clip.timeline_out_ms


def pull(project, start, end=None, clip_id='p', track='V2'):
    stack = QUndoStack()
    clip = found(project, clip_id)
    stack.push(clip_edit_command(project, track, 'trim', clip_id=clip_id, start=start, end=end or clip.timeline_out_ms))
    return stack


KEYED = {
    'video_keyframes': {'position_x': [[0, .2, 'linear'], [1000, .8, 'linear']]},
    'layer3d': {'enabled': True, 'keys': {'rotation_x': [[500, 10., 'linear'], [900, 20., 'linear']]}},
    'redactions': [{'id': 'r', 'kind': 'mosaic', 'start_ms': 100, 'end_ms': 800, 'strength': 50, 'color': '#000000', 'enabled': True,
                    'keyframes': [{'t': 100, 'x': 0., 'y': 0., 'w': .5, 'h': .5}]}],
}


def test_a_photo_is_pulled_out_to_the_left_and_what_was_keyed_stays_in_place(tmp_path):
    Image.new('RGB', (64, 48), 'red').save(tmp_path/'p.jpg')
    project, asset = project_with(tmp_path/'p.jpg', effects=KEYED)
    clip = found(project)
    assert trim_bounds(clip, media_edit_limit(asset), asset)[0] == 0
    before = dict(clip.effects)
    drag = dict(track_id='V2', clip_id='p', mode='trim_left', preview_in=2000, preview_out=11000, origin_in=6000)
    preview = preview_clip_edit(project, drag)          # what the timeline draws while the edge is held
    moved = next(c for t in preview[0] for c in t.clips if c.id == 'p')
    assert span(moved) == (2000, 11000) and found(project).effects == before
    stack = pull(project, 2000)
    clip = found(project)
    assert span(clip) == (2000, 11000)
    assert (clip.source_in_ms, clip.source_out_ms) == (0, 9000)
    assert [row[0] for row in clip.effects['video_keyframes']['position_x']] == [4000, 5000]     # still 6 s and 7 s of the film
    assert [row[0] for row in clip.effects['layer3d']['keys']['rotation_x']] == [4500, 4900]
    box = clip.effects['redactions'][0]
    assert (box['start_ms'], box['end_ms'], box['keyframes'][0]['t']) == (4100, 4800, 4100)
    stack.undo()
    assert span(found(project)) == (6000, 11000) and found(project).effects == before
    stack.redo()
    pull(project, 4000)                                 # and back in again: an ordinary trim, nothing moves
    clip = found(project)
    assert span(clip) == (4000, 11000) and clip.source_in_ms == 2000
    assert [row[0] for row in clip.effects['video_keyframes']['position_x']] == [4000, 5000]
    save_project(project, tmp_path/'p.2byteproj')
    assert span(found(load_project(tmp_path/'p.2byteproj'))) == (4000, 11000)


def test_a_gif_keeps_its_phase(tmp_path):
    frames = [Image.new('RGB', (64, 48), colour) for colour in ('red', 'lime', 'blue')]
    frames[0].save(tmp_path/'g.gif', save_all=True, append_images=frames[1:], duration=[100, 100, 100], loop=0)
    project, _asset = project_with(tmp_path/'g.gif', duration=300, fps=10.)
    pull(project, 5950)
    clip = found(project)
    assert (clip.source_in_ms, clip.source_out_ms) == (250, 5300)       # source time 300 is still at 6 s: the first picture


def test_a_film_still_stops_at_its_beginning(tmp_path):
    project, asset = project_with(tmp_path/'f.mp4')
    assert trim_bounds(found(project), media_edit_limit(asset), asset)[0] == 6000
    with pytest.raises(ValueError):
        pull(project, 5000)


def test_a_puppet_and_a_paint_layer_say_why_they_stop(tmp_path):
    for effects in ({'puppet': {'id': 'x'}}, {'contentLayer': {'kind': 'paint'}}):
        clip = VideoClip('p', 'still', 0, 5000, 6000, 11000, effects=effects)
        assert held_pictures.fixed_start(clip)
        assert trim_bounds(clip, 5000, MediaAsset('still', 'a.png'))[0] == 6000


def test_the_times_inside_shape_and_text_documents_move():
    document = {'kind': 'text', 'doc': {
        'keys': {'size': [[0, 40., 'linear']]},
        'path': {'source': {'type': 'path', 'keys': [[100, {'closed': False, 'pts': [[0, 0, 0, 0, 0, 0]]}, 'linear']]}},
        'spans': [{'start': 0, 'end': 2}],                 # letters, not milliseconds
        'animators': [{'range': {'start': 0., 'end': 100.}, 'keys': {'start': [[0, 0., 'linear']]},
                       'preset': {'kind': 'fade', 'start': 0, 'end': 600, 'curve': 'linear', 'out': False}}],
        'items': [{'anims': [{'kind': 'draw', 'start': 0, 'end': 800, 'curve': 'linear'}], 'feather': {'width': 2, 'keys': [[7, 1., 'linear']]}}]}}
    moved = held_pictures.later({'contentLayer': document}, 1000)['contentLayer']['doc']
    assert moved['keys']['size'] == [[1000, 40., 'linear']]
    assert moved['path']['source']['keys'][0][0] == 1100 and moved['path']['source']['keys'][0][1]['pts'] == [[0, 0, 0, 0, 0, 0]]
    assert moved['spans'] == [{'start': 0, 'end': 2}]
    assert moved['animators'][0]['range'] == {'start': 0., 'end': 100.}
    assert moved['animators'][0]['keys']['start'][0][0] == 1000
    assert (moved['animators'][0]['preset']['start'], moved['animators'][0]['preset']['end']) == (1000, 1600)
    assert moved['items'][0]['anims'][0]['end'] == 1800 and moved['items'][0]['feather']['keys'][0][0] == 1007
    assert document['doc']['keys']['size'][0][0] == 0


@needs_ffmpeg
def test_a_made_layer_is_as_long_as_its_clip_on_every_export_route(tmp_path, monkeypatch):
    from twobyteasr.exports import export_filtergraph
    from twobyteasr.exports.frame_export import decode_frame
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.rendering.ass_compiler import compile_ass
    from .test_freeze_frame_20261208 import _project
    project, _track, _blue = _project(tmp_path)
    command = CreateGeneratorCommand(project, GeneratorSpec('matte', '#20c040', width=320, height=180), 10_000, 'new',
                                     directory=tmp_path/'generated')
    command.redo()
    track, clip = next((track, clip) for track in project.video_tracks for clip in track.clips
                       if clip.asset_id == command.asset.asset_id)
    pull(project, 4_000, 40_000, clip.id, track.id)
    clip = found(project, clip.id)
    assert span(clip) == (4_000, 40_000) and clip.source_in_ms == 0
    assert clip.source_out_ms == 36_000 > command.asset.duration_ms
    project.validate()
    assert found(project, clip.id).source_out_ms == 36_000
    assert decode_frame(command.asset.canonical_source, Fraction(30))[0].pixelColor(20, 20).green() > 150
    ass = tmp_path/'empty.ass'
    ass.write_text(compile_ass(project), encoding='utf-8-sig')

    def colour(name, at):
        job = RenderJob(str(project.media.path), str(ass), str(tmp_path/f'{name}.mkv'),
                        RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none',
                                       fps=10, quality=0, pixel_format='yuv444p'),
                        start_seconds=at, duration_seconds=.4, video_graph=capture_video_graph(project))
        picture = tmp_path/f'{name}.png'
        run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-i', str(run_render_job(FFMPEG, job)), '-frames:v', '1',
                               str(picture)], purpose='made layer pixels', check=True, timeout=20)
        return QImage(str(picture)).pixelColor(100, 100)
    for at in (4.5, 30):
        seen = colour(f'direct{int(at)}', at)
        assert seen.green() > 150 and seen.red() < 80, (at, seen.name())
    monkeypatch.setattr(export_filtergraph, 'simple_video_clips', lambda graph: None)
    for at in (4.5, 30):
        seen = colour(f'painted{int(at)}', at)
        assert seen.green() > 150 and seen.red() < 80, (at, seen.name())
