"""Routing cannot make an unsupported picture disappear or turn cancellation into a retry."""
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtGui import QImage

from twobyteasr.exports import studio_render, unified_export
from twobyteasr.playback import gpu_engine, unified_render as render
from twobyteasr.playback.render_frame_ir import ColorSpec, evaluate_frame
from twobyteasr.playback.unified_captions import CaptionTrack


def candidate():
    graph = dict(width=1920, height=1080, duration_ms=2000, fps=60,
                 video_tracks=[dict(id='v', clips=[dict(id='a', effects={'blendMode': 'screen'})])])
    return studio_render.RenderJob('source.mp4', '', 'result.mp4', video_graph=graph, duration_seconds=2.)


@pytest.mark.parametrize('feature', ('object_masks', 'looksV1', 'contentLayer', 'trackMatte',
                                     'newerFX', 'redactions', 'puppet', 'fxStack'))
def test_whole_graph_denied_before_opening_device(monkeypatch, feature):
    job = candidate()
    monkeypatch.setenv(render.SWITCH, '1')
    monkeypatch.setattr(render, 'export_engine', lambda: pytest.fail('opened the adapter'))
    job.video_graph['video_tracks'][0]['clips'].append(dict(id='later', timeline_in_ms=1900, effects={feature: [1]}))
    assert unified_export.attempt('ffmpeg', job, job.video_graph) is None
    assert job.completion_metadata['unified_wgpu'] == dict(route='legacy', reason=feature)


@pytest.mark.parametrize('switch', ('', '0', 'false', 'no', 'unknown'))
def test_off_imports_no_engine_and_uses_no_driver(monkeypatch, switch):
    monkeypatch.setenv(render.SWITCH, switch)
    monkeypatch.setattr(gpu_engine, 'module', lambda: pytest.fail('attempted to load an extension'))
    job = candidate()
    assert unified_export.reason(job, job.video_graph) == 'off'
    assert render.preview(None, 'pause', (8, 8), 0, [], []) is None


def test_true_picture_boundaries_and_generation_guards(monkeypatch):
    monkeypatch.setenv(render.SWITCH, '1')
    frame = SimpleNamespace(pts_ms=0, frame_end_ms=0)
    assert render.matches({'fps': 60}, frame, 16)
    assert not render.matches({'fps': 60}, frame, 17)
    frame.render_info = dict(pts=100/3, end=200/3)
    assert render.matches({}, frame, 33.373) and not render.matches({}, frame, 33)
    assert not render.matches({}, frame, 200/3)
    layer = dict(clip_id='a', source_ms=100, fps=60)
    worker = SimpleNamespace()
    assert render.playing(worker, dict(base=True, layers=[layer], project_ms=100), [(layer, frame)], 100) is None
    assert 'PTS' in worker._unified_route[1]
    newer = dict(layer, render_interval=(105, 140))
    state = dict(base=True, layers=[newer], project_ms=110, unified_stack=True)
    assert render.playing(worker, state, [(newer, frame)], 100) is render.WAIT_FOR_LAYERS
    assert render.preview(worker, 'pause', (8, 8), 0, [dict(layer, render_edit=True)], [None]) is None
    assert 'legacy' in worker._unified_route[1]
    row = dict(layer, transition_fx=dict(color_pass=True, prior=dict(catalog={'stack': ['new']})))
    assert render.preview(worker, 'pause', (8, 8), 0, [row], [None]) is None
    assert 'catalog' in worker._unified_route[1]


def test_unsupported_look_and_damaged_video_never_take_unified_path(monkeypatch):
    monkeypatch.setenv(render.SWITCH, 'auto')
    job = candidate()
    assert not unified_export.reason(job, job.video_graph)
    assert unified_export.reason(replace(job, duration_seconds=.5), job.video_graph) == 'short clip'
    job.video_graph['clip_transitions'] = [dict(media='video', look=dict(id='glitch'))]
    assert 'transition' in unified_export.reason(job, job.video_graph)
    job.export_context['damage_recovery'] = True
    assert 'reserved' in unified_export.reason(job, job.video_graph)
    job.completion_metadata['hdr_sources'] = ['hdr']
    assert 'HDR' in unified_export.reason(job, job.video_graph)


def test_animated_ass_and_published_outputs_are_not_replayed(tmp_path, monkeypatch):
    monkeypatch.setenv(render.SWITCH, '1')
    job = candidate()
    ass = tmp_path/'animated.ass'
    ass.write_text(r'Dialogue: 0,0:00:00.30,0:00:01.80,Default,,0,0,0,,{\move(0,0,20,0)}Hello', 'utf8')
    job.ass_path = str(ass)
    assert unified_export.reason(job, job.video_graph) == 'timed ASS'
    job.ass_path = ''
    job.output_path = str(tmp_path/'published.mp4')
    job.completion_metadata['published_monotonic'] = 1.
    from twobyteasr.exports import video_export

    def fail(*args, **kwargs):
        raise render.Unavailable('late failure')
    monkeypatch.setattr(video_export, 'prepared_video_job', fail)
    with pytest.raises(render.Unavailable):
        unified_export.attempt('ffmpeg', job, job.video_graph)


def test_unpremultiplied_decoder_bytes_have_an_owner_and_are_converted_once():
    source = bytes([40, 80, 180, 128, 10, 20, 30, 0])
    _, _, data = unified_export._premultiplied(((2, 1, source), {'source_opaque': False}))
    assert data == bytes([20, 40, 90, 128, 0, 0, 0, 0])
    assert unified_export._premultiplied(((2, 1, source), {'source_opaque': True}))[2] is source


def test_static_caption_fallback_and_half_open_timing():
    rgba = np.array([[[120, 0, 0, 128]]], 'u1')
    track = CaptionTrack((8, 8), Fraction(30), (None, ((3, 4), rgba), None))
    assert not track.at(32) and track.at(33) and track.at(66) and not track.at(67)
    image = QImage(8, 8, QImage.Format_ARGB32_Premultiplied)
    image.fill(0xff000000)
    track.paint(image, 33)
    assert image.pixelColor(3, 4).getRgb() == (120, 0, 0, 255)
    assert image.pixelColor(4, 4).getRgb() == (0, 0, 0, 255)


def test_switch_cannot_turn_an_old_engine_into_a_capable_one():
    with pytest.raises(render.Unavailable, match='incompatible'):
        render._engine(SimpleNamespace(IR_VERSION=1), object())


def test_per_source_colours_and_shared_clock():
    row = dict(id='a', track_id='v', effects=dict(colorGradeV1={'keyframes': {'exposure': [[0, 0], [200, 1]]}}))
    clip = SimpleNamespace(timeline_in_ms=733, timeline_out_ms=1500, source_in_ms=400, source_out_ms=1167)
    window = dict(timeline_in_ms=583, source_in_ms=250)
    source = render.source_for_preview(clip, window, {}, row['effects'], 1.)
    preview = render.source_colour(dict(row, render_source=source), dict(matrix=5, full=True))
    export = dict(row, **vars(clip), grade_origin_ms=733, color_spec=ColorSpec('bt601', 'full'))
    export.update(window)
    a = evaluate_frame((16, 9), 733, [preview])
    b = evaluate_frame((16, 9), 733, [export])
    assert a == b and dict(a.layers[0].grade)['exposure'] == 0
    assert a.layers[0].color == ColorSpec('bt601', 'full')


def test_opt_in_videotoolbox_needs_real_probe_and_has_no_x264_preset(monkeypatch):
    monkeypatch.setenv(render.SWITCH, '1')
    monkeypatch.setattr(studio_render.sys, 'platform', 'darwin')
    encoder = 'h264_videotoolbox'
    settings = studio_render.RenderSettings(encoder=encoder)
    monkeypatch.setattr(studio_render, 'available_encoders', lambda path: {encoder})
    monkeypatch.setattr(studio_render, 'probe_encoder', lambda path, name: False)
    with pytest.raises(RuntimeError):
        studio_render.select_encoder('ffmpeg', settings)
    monkeypatch.setattr(studio_render, 'probe_encoder', lambda path, name: name == encoder)
    assert studio_render.select_encoder('ffmpeg', settings) == encoder
    assert studio_render.encoder_device_arguments(encoder) == ['-allow_sw', '0']
    assert studio_render.encoder_pixel_format(encoder, 'yuv420p') == 'nv12'
    assert studio_render.encoder_preset(encoder, 'medium') == ''
    assert studio_render._quality_arguments(encoder, settings)[0] == '-q:v'


def test_scope_uses_same_graded_frame_without_writing_the_source(monkeypatch):
    monkeypatch.setenv(render.SWITCH, '1')
    from twobyteasr.studio import color_grading_ui as ui
    from twobyteasr.exports import frame_export
    if not getattr(gpu_engine.module(), 'RENDER_FRAME_VERSION', None):
        pytest.skip('requires W8 extension')
    image = QImage(480, 270, QImage.Format_RGB32)
    image.fill(0xff204060)
    monkeypatch.setattr(frame_export, 'decode_frame', lambda *args, **kwargs: (image, {}))
    monkeypatch.setattr(ui, '_paint_layers', lambda *args: pytest.fail('scope fell back'))
    row = dict(clip_id='one', source_path='movie', source_ms=10, timeline_in_ms=0, effects={})
    canvas, (wave, histogram, picture) = ui.preview_snapshot([row], 'one', dict(exposure=1.), 10, 16/9)
    assert canvas.pixelColor(10, 10).getRgb() == (64, 128, 192, 255)
    assert image.pixelColor(10, 10).red() == 32 and row['effects'] == {}
    assert wave.size > 0 and histogram[0, 64] == 480*270 and picture is not None


def test_razor_splice_invalidates_first_take_and_undo_rebinds():
    from copy import copy
    plan = SimpleNamespace(revision=4, _render_fps=30)
    asset = SimpleNamespace(canonical_source='numbered.mp4', video_metadata={'fps': 30})

    def clip(name, begin, end):
        return SimpleNamespace(id=name, asset_id='movie', source_in_ms=begin, source_out_ms=end,
                               timeline_in_ms=begin, timeline_out_ms=end, playback_rate=1)

    first = clip('kept', 0, 1000)
    track = SimpleNamespace(id='V1', clips=[first])
    before = render.preview_clock(plan, track, first, asset, {})
    after = copy(plan)
    after.revision = 5
    track.clips = [clip('kept', 0, 333), clip('new', 333, 1000)]
    new = render.preview_clock(after, track, track.clips[1], asset, {})
    assert new.stamp(10) == before.stamp(10)
    assert render.preview_clock(after, track, track.clips[0], asset, {}).window['source_out_ms'] == 333
    track.clips = [first]
    assert render.preview_clock(plan, track, first, asset, {}).window['source_out_ms'] == 1000


def test_colour_siting_reaches_ir_and_unknown_is_declined():
    from twobyteasr.playback.unified_planes import location
    for value in ('left', 'center', 'topleft'):
        row = render.source_colour(dict(id='source'), dict(matrix=1, chroma_location=value))
        assert evaluate_frame((60, 40), 0, [row]).layers[0].color.chroma_location == value
    assert location({}) is None
    assert location(dict(pix_fmt='yuv420p')) is None
    with pytest.raises(ValueError):
        render.source_colour({}, dict(matrix=1, chroma_location='bottom'))
    held = SimpleNamespace(pts_ms=40, render_info=dict(first=True, pts=40, end=80))
    assert render.matches({}, held, .04) and not render.matches({}, held, 80)


def test_basic_look_is_lowered_but_a_second_tool_is_not_reordered():
    fx = dict(looksV1={'tools': {'primary': {'grade': {'exposure': .7}}}})
    row = dict(id='a', effects=fx)
    frame = evaluate_frame((60, 40), 0, [row])
    assert not frame.layers[0].deferred and dict(frame.layers[0].grade) == {'exposure': .7}
    fx['looksV1']['tools']['grade'] = {'grade': {'contrast': -.1}}
    assert evaluate_frame((60, 40), 0, [row]).layers[0].deferred == ('looksV1',)


def test_advanced_independent_caption_never_becomes_static():
    from twobyteasr.playback.unified_captions import static_revision
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    project = SubtitleProject(StudioMedia('fixture.mp4', duration_ms=1000, width=320, height=180),
                              cues=[StudioCue('cue', 0, 500, 'styled')])
    project.validate()
    gradient = dict(type='linear-gradient', angle=0,
                    stops=[dict(position=0, color='#FFFF0000'), dict(position=1, color='#FF00FF00')])
    project.style_recipes[project.cues[0].style_id] = dict(name='gradient', engine='remotion',
        motion=dict(mode='none'), colors=dict(fill=gradient))
    rev = StudioRevisionStore(project).render
    view = replace(rev, cues=(), timeline_cues=rev.timeline_cues or rev.cues)
    assert static_revision(view) is None


def test_stale_caption_completion_and_pending_submission_do_not_take_ownership(monkeypatch):
    from twobyteasr.playback import unified_captions as caps
    key = (1, 22, 'v.ass', (8, 8), 2, 4)
    post = SimpleNamespace(_caption_pending=(key, None))
    caps.accept(post, ((1, 21, 'earlier'), object()))
    assert post._caption_pending[0] == key
    post._caption_track = CaptionTrack((8, 8), Fraction(30), (None,), key)
    post._caption_posted = None
    post.isVisible = lambda: True
    monkeypatch.setattr(caps, '_key', lambda *args: key)
    page = SimpleNamespace(video_compositor=post)
    assert caps.owns(page, (), 0) is None
    assert caps.owns(page, [object()], 0) is False
    monkeypatch.setattr(caps, '_key', lambda *args: None)
    assert caps.owns(page, (), 0) is False


def test_offset_followers_cannot_present_a_mixed_pair(monkeypatch):
    from threading import Event
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    monkeypatch.setenv(render.SWITCH, '1')
    rows = [dict(clip_id=key, path=key, decode_epoch=1, generation=1, source_ms=0, fps=30,
                 effects={}, transform={}, render_source={'timeline_in_ms': 0, 'timeline_out_ms': 500})
            for key in ('base', 'top')]
    shown, done = [], Event()

    def publish(image, rect, receipt):
        shown.append([row['pts_ms'] for row in receipt['layers']])
        done.set()

    def frame(key, pts):
        return PipeFrame(1, 1, key, pts, pts, 8, 8, memoryview(bytes([50, 70, 100, 255])*64), opaque=True)
    # The test concerns the worker mailbox. A ready picture avoids charging
    # driver startup to the interval between the two controlled deliveries.
    monkeypatch.setattr(render, 'preview', lambda *a, **kw: QImage(8, 8, QImage.Format_RGB32))
    worker = VideoCompositionWorker(publish)
    try:
        worker.configure(dict(size=(8, 8), display_rect=(0, 0, 8, 8), base=True, project_ms=0,
                              layers=rows, render_fps=30, unified_stack=True))
        for row in rows:
            worker.receive(row['clip_id'], frame(row['clip_id'], 0))
        assert done.wait(2) and shown == [[0, 0]]
        done.clear()
        worker.receive('top', frame('top', 33))
        assert not done.wait(.012)
        worker.receive('base', frame('base', 33))
        assert done.wait(2) and shown == [[0, 0], [33, 33]]
        # A missing peer cannot trap the worker on close.
        worker.receive('top', frame('top', 67))
        worker.configure(None)
    finally:
        worker.close()
        worker.thread.join(2)
    assert not worker.thread.is_alive()
