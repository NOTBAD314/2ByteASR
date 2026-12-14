"""An export tells how many frames of a puppet were written as its plain picture (2026-12-13).

Until now such frames went into the general count 「有 N 帧使用了替代画面」 or nowhere the user looked. A frame in which the
core pack should have drawn a puppet and did not (starting, failed, resting, too slow, or it answered "use the
picture") is counted apart, on every film route, and the completion page and the export queue say
「木偶有 N 帧没画出来，用了原图。重新导出一次通常就好。」. Without the core pack the plain picture is what the app shows
everywhere, so those frames stay in the general count. A fake painter stands in for the engine.
"""
from __future__ import annotations

import os
import threading
from contextlib import closing
from copy import deepcopy
from fractions import Fraction
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import FPS, SIZE, clip, graph_of, write_movie, write_picture  # noqa: E402
from tests.puppet_fakes import Mirror, Raising, binding, installed, quiet_hooks  # noqa: E402,F401

FRAMES = 4
END = round(FRAMES*1000/FPS)
HALF = dict(scale_x=.5, scale_y=.5)


class Missing:
    """``inner``'s picture, but "use the picture" for the puppet frames in ``frames``."""
    identity = 'fake-missing:1'

    def __init__(self, inner, frames):
        self.inner, self.frames = inner, set(frames)

    def render(self, request):
        return None if request.frame in self.frames else self.inner.render(request)

    def close(self):
        self.inner.close()


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('puppet-fallback')
    return write_movie(folder/'film.mkv', frames=FRAMES), write_picture(folder/'picture.png')


def graph(media, effects):
    from twobyteasr.exports.video_export import export_tracks
    movie, picture = media
    spans = dict(source_out_ms=END, timeline_out_ms=END)
    made = graph_of(movie, [clip('v', **spans), clip('p', effects, HALF, asset_id='p', **spans)], pictures={'p': picture},
                    duration_ms=END)
    made['video_tracks'] = export_tracks(deepcopy(made['video_tracks']), made['media_pool'])
    return made


def counted(made, *, puppet=True):
    """How many output frames called each of the painter's fallback callbacks, and on which threads."""
    from twobyteasr.exports.effect_frames import keyed_frames
    from twobyteasr.exports.export_media import probe_media
    calls = dict(picture=[], puppet=[])
    assets = {asset['asset_id']: asset for asset in made['media_pool']}
    clips = [dict(item, track_id=track['id']) for track in made['video_tracks'] for item in track['clips']]
    plan = dict(width=SIZE[0], height=SIZE[1], fps=Fraction(FPS), start=Fraction(0), clips=clips, assets=assets, indexes={},
                picture_fallback=lambda: calls['picture'].append(threading.get_ident()))
    if puppet:
        plan['puppet_fallback'] = lambda: calls['puppet'].append(threading.get_ident())
    plan['indexes'][str(Path(assets['p']['canonical_source']).resolve())] = probe_media(None, assets['p']['canonical_source'])
    with closing(keyed_frames(plan, made, False, None, range(FRAMES))) as frames:
        assert len(list(frames)) == FRAMES
    return calls


def test_frames_the_painter_left_plain_are_counted_apart(media):
    # Puppet frames 1 and 4 (30 fps) are at 40 and 120 ms: two output frames of four.
    with installed(lambda purpose: Missing(Mirror(), {1, 4})):
        calls = counted(graph(media, binding()))
    assert len(calls['puppet']) == 2 and calls['picture'] == []
    assert set(calls['puppet']) == {threading.get_ident()}, 'in their turn, on the consumer thread'


def test_a_drawn_puppet_counts_nothing(media):
    with installed(lambda purpose: Mirror()):
        assert counted(graph(media, binding())) == dict(picture=[], puppet=[])


def test_a_route_that_counts_no_puppets_counts_them_with_the_rest(media):
    with installed(lambda purpose: Missing(Mirror(), {1, 4})):
        calls = counted(graph(media, binding()), puppet=False)
    assert len(calls['picture']) == 2 and calls['puppet'] == []


def test_without_the_core_pack_the_plain_picture_is_no_puppet_failure(media, monkeypatch):
    from twobyteasr.puppet import picture
    monkeypatch.setattr(picture, 'renderer_identity', lambda: 'none')
    picture.reset()
    try:
        assert not picture.can_draw()
        calls = counted(graph(media, binding()))
    finally:
        picture.reset()
    assert len(calls['picture']) == FRAMES and calls['puppet'] == []


def rendered(media, tmp_path, effects, factory, **context):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    import av
    job = RenderJob(str(media[0]), '', str(tmp_path/'out.mp4'), RenderSettings(fps=FPS, encoder='libx264', audio_codec='none'),
                    duration_seconds=FRAMES/FPS, video_graph=graph(media, effects), export_context=dict(context))
    with installed(factory):
        run_render_job(studio_ffmpeg_path(), job)
    with av.open(job.output_path) as film:
        assert sum(1 for _ in film.decode(video=0)) == FRAMES
    return job


def test_a_film_with_a_failing_painter_says_so(media, tmp_path):
    from twobyteasr.exports.picture_notices import frame_count, warning_lines
    job = rendered(media, tmp_path, binding(), lambda purpose: Raising())
    receipt = job.completion_metadata
    assert receipt['puppet_fallback_frames'] == FRAMES and receipt['picture_fallback_frames'] == 0
    lines = warning_lines(frame_count(receipt['picture_fallback_frames']), receipt.get('hdr_sources'),
                          frame_count(receipt['puppet_fallback_frames']))
    assert lines == [f'木偶有 {FRAMES} 帧没画出来，用了原图。重新导出一次通常就好。']


def test_a_film_whose_puppet_is_drawn_says_nothing_new(media, tmp_path):
    from twobyteasr.exports.picture_notices import progress_fields, warning_lines
    receipt = rendered(media, tmp_path, binding(), lambda purpose: Mirror()).completion_metadata
    assert receipt['puppet_fallback_frames'] == 0 and receipt['picture_fallback_frames'] == 0
    assert progress_fields(receipt) == {} and warning_lines(0, None, 0) == []


def test_parallel_parts_add_their_puppet_frames(media, tmp_path):
    job = rendered(media, tmp_path, binding(), lambda purpose: Missing(Mirror(), {1, 4}), parallel_segments=2)
    assert job.completion_metadata['parallel_segments'] == 2
    assert (job.completion_metadata['puppet_fallback_frames'], job.completion_metadata['picture_fallback_frames']) == (2, 0)


def test_the_queue_keeps_the_count_and_its_panel_says_it(tmp_path):
    from tests.test_background_export_queue import _job, _wait
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue

    def runner(ffmpeg, job, **kwargs):
        job.completion_metadata.update(puppet_fallback_frames=3)
    store = RenderQueueStore(tmp_path/'queue.json')
    queue = StudioRenderQueue('ffmpeg', store=store, runner=runner)
    try:
        queue.enqueue(_job(tmp_path))
        queue.start()
        assert _wait(lambda: all(row['status'] == 'Completed' for row in queue.summaries()))
    finally:
        queue.stop()
    row, = StudioRenderQueue('ffmpeg', store=store, runner=runner).summaries()
    assert row['puppet_fallback_frames'] == 3 and row['picture_fallback_frames'] == 0


def test_the_completion_page_says_how_many_puppet_frames(tmp_path):
    from tests.test_background_export_queue import _job
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    app = QApplication.instance() or QApplication([])
    out = tmp_path/'out.mp4'
    out.write_bytes(b'UI receipt fixture')
    page = StudioExportWorkspace(SubtitleProject(StudioMedia(str(tmp_path/'input.mp4'), duration_ms=1000)), str(tmp_path/'sub.ass'))
    try:
        job = _job(tmp_path)
        job.completion_metadata.update(output_path=str(out.resolve()), puppet_fallback_frames=7, picture_fallback_frames=0)
        page._last_job = job
        page.show()
        page._show_success(str(out))
        app.processEvents()
        text = page.success_meta.text()
        assert '木偶有 7 帧没画出来' in text and '替代画面' not in text and page.success_meta.isVisibleTo(page)
        job.completion_metadata.update(puppet_fallback_frames=0)
        page._show_success(str(out))
        app.processEvents()
        assert '木偶' not in page.success_meta.text()
    finally:
        page.close()
