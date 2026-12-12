"""One layer cut by another, in films that are really exported (FFmpeg, every frame) and read back.

What the painters make of the same moments is the measure (``tests/test_clip_matte_paint.py`` checks them
against numpy). The films are 4:4:4 without loss, so only the colour conversion is between the two."""
import shutil
from copy import deepcopy

import av
import numpy as np
import pytest

from tests import layer_parity as lp
from tests.test_clip_matte_paint import BOX, H, W, app, clear, gives, graph, marks, movie, rect, shape, still, uses     # noqa: F401
from tests.test_clip_matte_project import clips, cut, nest, page     # noqa: F401
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.video_export import export_tracks
from twobyteasr.playback import gpu_engine
from twobyteasr.timeline import content_shapes as cs

MOMENTS = (0, 320, 600, 880)


@pytest.fixture(scope='module')
def ffmpeg():
    from twobyteasr.system.platform_media import ffmpeg_tool
    found = ffmpeg_tool() if ffmpeg_tool().is_file() else shutil.which('ffmpeg')
    if not found:
        pytest.skip('requires FFmpeg')
    return str(found)


def film(ffmpeg, scene, source, folder):
    """[RGB picture of every frame] of the film ``scene`` exports to."""
    settings = RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', quality=0, fps=lp.FPS, audio_codec='none',
                              pixel_format='yuv444p')
    job = RenderJob(str(source), '', str(folder/'exported.mkv'), settings, video_graph=scene, start_seconds=0, duration_seconds=1.)
    run_render_job(ffmpeg, job)
    with av.open(job.output_path) as file:
        return [frame.to_ndarray(format='rgb24').astype(int) for frame in file.decode(video=0)]


def moved(**first):
    source = dict(rect(*BOX), type='rect')
    path = cs.source_to_path(source)
    far = dict(path, pts=[[value+(120. if index % 2 == 0 else 0.) for index, value in enumerate(row)] for row in path['pts']])
    return cs.set_path_key(cs.set_path_key(dict(type='path', **path), 0, path), 900, far)


def feathered(width=24.):
    effects = shape(rect(*BOX))
    effects['contentLayer']['doc']['items'][0]['feather'] = dict(width=width, keys=[])
    return {'contentLayer': cs.clean(effects['contentLayer'])}


def scenes():
    from twobyteasr.timeline import content_text
    words = content_text.new_layer(W, H, 'ABC')
    words['doc']['style']['size'] = 120.
    left, right = dict(scale_x=.5, scale_y=.5, position_x=.25), dict(scale_x=.5, scale_y=.5, position_x=.75)

    def pair(use, effects):
        return [lp.clip('film', use), lp.clip('cut', dict(gives('m'), **effects), asset_id='clear')]
    return dict(
        alpha=pair(uses('m'), shape(rect(*BOX))), inverted=pair(uses('m', invert=True), shape(rect(*BOX))),
        luma=pair(uses('m', 'luma'), shape(rect(*BOX), fill='#808080')), keyframed=pair(uses('m'), shape(moved())),
        text=pair(uses('m'), dict(contentLayer=words)), feather=pair(uses('m'), feathered()),
        shared=[lp.clip('one', uses('m'), left), lp.clip('two', uses('m', invert=True), right),
                lp.clip('cut', gives('m', **shape(rect(60, 100, 60, 60), rect(360, 100, 60, 60))), asset_id='clear')])


@pytest.mark.parametrize('name', ['alpha', 'inverted', 'luma', 'keyframed', 'text', 'feather', 'shared'])
def test_the_film_shows_what_the_painters_do(name, movie, clear, ffmpeg, tmp_path):
    if name == 'feather' and not getattr(gpu_engine.module(), 'SHAPE_MAX_FEATHER', None):
        pytest.skip('the kernel has no feather')
    scene = graph(movie, clear, scenes()[name])
    ready = dict(scene, video_tracks=export_tracks(deepcopy(scene['video_tracks']), scene['media_pool']))     # as capture_video_graph does
    frames = film(ffmpeg, ready, movie, tmp_path)
    assert len(frames) == lp.FPS
    for ms in MOMENTS:
        difference = np.abs(frames[round(ms*lp.FPS/1000)]-still(scene, ms))
        assert difference.mean() < 1.2 and (difference.max(axis=2) > 12).mean() < .002, (name, ms, difference.mean())
    seen = still(scene, 320).any(axis=2).mean()
    assert .005 < seen < .995                                   # the matte did cut something away


@pytest.mark.parametrize('inside', ['both', 'matte'])
def test_a_matte_in_a_nest(page, ffmpeg, tmp_path, inside):     # noqa: F811
    from twobyteasr.exports.video_export import capture_video_graph
    project = page.project
    cut(page, page.red, page.box)
    before = film(ffmpeg, capture_video_graph(project), project.media.path, tmp_path)
    nest(page, [page.red, page.box] if inside == 'both' else [page.box])
    folder = tmp_path/'nested'
    folder.mkdir()
    after = film(ffmpeg, capture_video_graph(project), project.media.path, folder)
    assert len(before) == len(after)
    for index in (2, len(before)//2):
        # A nest is its own film: its colours go through half-size chroma once more, so every coloured edge gets a soft
        # fringe, and plain areas move by one level of 255. The same box cut out with 裁剪 and nested, no matte at all,
        # differs by just as much (1.016 and .986); what a matte must keep is where it cuts.
        assert np.abs(before[index]-after[index]).mean() < 1.2, index
        one, two = (np.abs(picture[index]-before[index][100, 100]).max(axis=2) < 60 for picture in (before, after))
        assert .1 < one.mean() < .2 and abs(one.mean()-two.mean()) < .003 and (one != two).mean() < .008, index
    assert clips(page)
