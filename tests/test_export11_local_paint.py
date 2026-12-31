"""A source the card cannot take is painted while it is on screen; the rest of the film stays on the card."""
from fractions import Fraction

import pytest

from twobyteasr.exports import static_caption_raster
from twobyteasr.exports.cuda_effect_route import Unsupported
from twobyteasr.exports.static_caption_raster import _indexed_windows as windows_of

GOOD = (640, 360, Fraction(0), Fraction(1), Fraction(60), True, (1, 1, 1, 1), None)


def _indexed_windows(plan, size, rate):
    return windows_of(plan, dict(video_tracks=[dict(id='V1', clips=plan['clips'])]), size, rate)


def film(tmp_path, monkeypatch, odd):
    from types import SimpleNamespace
    monkeypatch.setattr(static_caption_raster, '_fixed_disk', lambda path: 'usb' not in path.name)

    def shape(path, *_, **__):
        if 'broken' in path:
            raise OSError('timed out')
        return None if 'turned' in path else (*GOOD[:6], (1, 2, 2, 2), None) if 'untagged' in path else GOOD
    monkeypatch.setattr('twobyteasr.exports.native_frame_windows._stream_shape', shape)
    media = lambda path: SimpleNamespace(path=str(path), pts=list(range(600)), time_base=Fraction(1, 60), origin=Fraction(0),
                                         corrupt_frames=0, rejected_packets=[], damaged_head=False)
    files = {'good': tmp_path/'good.mp4', 'odd': tmp_path/odd}
    for path in files.values():
        path.write_bytes(b'x')
    clips = [dict(id=str(i), track_id='V1', asset_id='odd' if i == 1 else 'good', timeline_in_ms=i*1000, timeline_out_ms=(i+1)*1000, source_in_ms=0,
                  source_out_ms=1000) for i in range(3)]
    return dict(start=0, frame_count=180, fps=60., clips=clips, assets={k: dict(canonical_source=str(p)) for k, p in files.items()},
                indexes={str(p.resolve()): media(p) for p in files.values()},
                frame_clock=dict(frame_range=[0, 180], duration_seconds=3., requested_start_seconds=0, requested_duration_seconds=3.))


@pytest.mark.parametrize('odd', ['untagged.mp4', 'turned.mp4', 'same.mkv', 'usb.mp4', 'broken.mp4'])
def test_only_the_odd_clip_is_painted(tmp_path, monkeypatch, odd):
    cuts = _indexed_windows(film(tmp_path, monkeypatch, odd), (640, 360), Fraction(60))
    assert [(c.first, c.last, c.paint) for c in cuts] == [(0, 60, False), (60, 120, True), (120, 180, False)]


def test_a_film_without_any_source_for_the_card_is_refused(tmp_path, monkeypatch):
    plan = film(tmp_path, monkeypatch, 'turned.mp4')
    for clip in plan['clips']:
        clip['asset_id'] = 'odd'
    with pytest.raises(Unsupported):
        _indexed_windows(plan, (640, 360), Fraction(60))


def test_a_damaged_source_still_leaves_the_card(tmp_path, monkeypatch):
    plan = film(tmp_path, monkeypatch, 'turned.mp4')
    plan['indexes'][str((tmp_path/'turned.mp4').resolve())].corrupt_frames = 1
    with pytest.raises(Unsupported):
        _indexed_windows(plan, (640, 360), Fraction(60))


def test_a_painted_picture_keeps_the_luma_of_its_source():
    import av
    import numpy as np
    from twobyteasr.playback.video_decode_worker import display_bgra
    rows = np.random.default_rng(5).integers(40, 200, (540, 640), np.uint8)
    rows[360:] = 128
    frame = av.VideoFrame.from_ndarray(rows, format='yuv420p')
    frame.colorspace, frame.color_range = 1, 1

    width, height, pixels = display_bgra(frame, 1., (10000, 10000))
    blue, green, red, _ = np.moveaxis(np.frombuffer(bytes(pixels), np.uint8).reshape(height, width, 4).astype(float), 2, 0)
    # A darker painted interval stands out next to the pictures the card converted.
    assert abs(float(np.mean(16+.858824*(.2126*red+.7152*green+.0722*blue)-rows[:360]))) < .1


@pytest.mark.parametrize('moving,resolves', [(False, True), (True, True), (False, False)])
def test_still_captions_over_a_zoom_do_not_need_the_browser(tmp_path, monkeypatch, moving, resolves):
    from contextlib import contextmanager
    from dataclasses import replace
    from pathlib import Path
    from twobyteasr.exports import export_filtergraph, static_caption_export, timeline_media, video_export
    from twobyteasr.exports.studio_render import RenderJob
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.rendering import advanced_renderer as renderer
    project = SubtitleProject(media=StudioMedia('source.mp4', duration_ms=2000, width=320, height=180), styles=[SubtitleStyle('default', 'Default')],
                              cues=[StudioCue('s', 0, 2000, '静态', style_id='made')])
    project.style_recipes['made'] = dict(name='Made', engine='remotion', motion=dict(mode='explicit', entrance=dict(type='fade', duration=200))
                                         if moving else dict(mode='none'))
    monkeypatch.setattr(renderer, 'project_requires_advanced', lambda p: True)
    monkeypatch.setattr(export_filtergraph, 'simple_video_clips', lambda graph: None)
    monkeypatch.setattr(timeline_media, 'export_range_graph', lambda graph, *_: graph)
    monkeypatch.setattr(timeline_media, 'resolve_video_graph', lambda graph, *_, **__: graph)

    @contextmanager
    def resolved(_ffmpeg, job, **_):
        yield replace(job, video_graph=None, edit_segments=(), composition_resolved=True) if resolves else replace(job, video_graph=None)
    monkeypatch.setattr(video_export, 'prepared_video_job', resolved)
    monkeypatch.setattr(static_caption_export, 'render_static_graph', lambda _project, _ffmpeg, job, **_: Path(job.output_path))
    backend = renderer.AdvancedRendererBackend(tmp_path/'nothing installed')
    job = RenderJob('input.mp4', '', str(tmp_path/'out.mp4'), duration_seconds=2, video_graph={'complex_transform': True},
                    edit_segments=((0., 1.), (3., 4.)))
    if moving or not resolves:
        with pytest.raises(renderer.AdvancedRendererUnavailable):
            backend.render(project, 'ffmpeg', job)
    else:
        assert backend.render(project, 'ffmpeg', job) == Path(job.output_path)
