"""The indexed raster uses the same layer lifetimes/PTS as the production compositor."""
from fractions import Fraction
from types import SimpleNamespace

import pytest

from tests.test_export8_raster import raster
from twobyteasr.exports import static_caption_cuda, video_export, native_frame_windows
from twobyteasr.exports.cuda_effect_route import Unsupported
from twobyteasr.exports.cut_frames import GUARD, HALF
from twobyteasr.exports.static_caption_raster import raster_windows, PaintedLayer


@pytest.fixture
def indexed(raster):
    job, graph, clips = raster
    _, plan = video_export.composed_stream_feeder(job).raster_plan
    plan.update(assets={'v': {'canonical_source': next(iter(plan['indexes']))}},
                frame_clock=dict(frame_range=[0, 60], requested_start_seconds=1.,
                                 requested_duration_seconds=1., duration_seconds=1.),
                frame_count=60)
    clips[:] = [dict(clips[0], timeline_in_ms=1150, timeline_out_ms=1500),
                dict(clips[-1], timeline_in_ms=1650, timeline_out_ms=1750)]
    return job, graph, plan


@pytest.mark.parametrize('audio', [None, 1850, 2000, 2059, 3500])
def test_gaps_are_decided_by_picture_lifetimes_even_with_muted_or_trimmed_audio(indexed, audio):
    job, graph, plan = indexed
    graph['duration_ms'] = 3500
    if audio:
        graph['audio_mix'] = [dict(timeline_in_ms=0, timeline_out_ms=audio,
                                   audio_envelopes=[dict(start_ms=1650, end_ms=1850)])]
    else:
        job.settings.audio_codec = 'none'
    cuts = raster_windows(job, Fraction(60))
    assert [(c.first, c.last, c.black) for c in cuts] == [
        (0,9,True), (9,30,False), (30,39,True), (39,45,False), (45,60,True)]
    assert all(not hasattr(c, 'stamp') for c in cuts if c.black)


def test_gpu_context_for_an_empty_lane_uses_an_actual_picture(indexed, monkeypatch):
    job, _, _ = indexed
    cuts = raster_windows(job, Fraction(60))
    opened = []
    def decoder(path, stamp, halted):
        opened.append(stamp)
        return SimpleNamespace(at=opened.append)
    monkeypatch.setattr('twobyteasr.exports.cuda_effect_route._Decoder', decoder)
    lane = object.__new__(static_caption_cuda.StaticLane)
    lane.pump = SimpleNamespace(spec={'source_windows':cuts})
    lane.failure = []
    for start, end, seed in ((0,5,1),(35,38,3),(48,60,1)):
        lane.first, lane.last = start, end
        lane.open_decoder(lambda:False)
        assert not lane.failure
        assert opened[-2:] == [cuts[seed].stamp(cuts[seed].first)] * 2


@pytest.mark.parametrize('fps', [29.97, 59.94, 30000/1001, 60000/1001])
def test_vfr_nonzero_origin_lookup_and_fractional_boundaries_match_preflight(indexed, fps, monkeypatch):
    job, _, plan = indexed
    rate = Fraction(str(fps))
    count = round(fps)
    plan.update(fps=fps, frame_count=count)
    plan['frame_clock'].update(frame_range=[0,count], duration_seconds=float(count / rate))
    monkeypatch.setattr(native_frame_windows, '_stream_shape',
        lambda *a, **k:(1920,1080,5,1,24,False,(1,1,1,1),None))
    cuts = raster_windows(job, rate.limit_denominator(100100))
    for n in range(count):
        c, = [w for w in cuts if w.first <= n < w.last]
        ms = (1+n/rate)*1000
        active = [clip for clip in plan['clips'] if clip['timeline_in_ms'] <= ms < clip['timeline_out_ms']]
        assert c.black == (not active)
        if active:
            target = c.media.target(c.source(n))
            assert c.stamp(n) == max(t*c.media.time_base-c.media.origin for t in c.media.pts
                                     if t*c.media.time_base-c.media.origin <= target)


def test_only_transition_handles_and_stacked_layers_are_painted(indexed):
    job, _, plan = indexed
    a, b = plan['clips']
    a.update(timeline_out_ms=1700, envelopes=[dict(role='out', curve='linear', start_ms=1600,end_ms=1700)])
    b.update(timeline_in_ms=1600, envelopes=[dict(role='in', curve='linear', start_ms=1600,end_ms=1700)])
    top = dict(a, id='overlay', timeline_in_ms=1200, timeline_out_ms=1300, envelopes=[])
    plan['clips'].append(top)
    cuts = raster_windows(job, Fraction(60))
    assert [(c.first,c.last) for c in cuts if c.paint] == [(12,18), (36,42)]
    assert [[l.clip['id'] for l in c.layers] for c in cuts if c.paint] == [
        [a['id'],top['id']], [a['id'],b['id']]]
    assert [c.source(c.first) for c in cuts if c.first==42] == [Fraction(b['source_in_ms']+100,1000)+HALF+GUARD]


@pytest.mark.parametrize('issue',['missing_index', 'wrong_clock', 'unknown_effect', 'no_picture', 'not_sdr'])
def test_ambiguous_inputs_never_become_black(indexed, issue, monkeypatch):
    job, _, plan = indexed
    if issue=='missing_index':
        plan['indexes'].clear()
    if issue=='wrong_clock':
        plan['frame_count'] += 1
    if issue=='unknown_effect':
        plan['clips'][0]['effects'] = {'future_effect':True}
    if issue=='no_picture':
        plan['clips'].clear()
    if issue=='not_sdr':
        monkeypatch.setattr(native_frame_windows, '_stream_shape',
            lambda *a, **k:(1920,1080,5,1,60,True,(1,9,9,16)))
    with pytest.raises(Unsupported):
        raster_windows(job, Fraction(60))


def test_transition_uses_absolute_time_for_both_painters(indexed, monkeypatch):
    job, _, plan = indexed
    a, b = plan['clips']
    a.update(timeline_out_ms=1700, envelopes=[dict(role='out', curve='linear', start_ms=1600,end_ms=1700)])
    b.update(timeline_in_ms=1600, envelopes=[dict(role='in', curve='linear', start_ms=1600,end_ms=1700)])
    cut, = [w for w in raster_windows(job, Fraction(60)) if w.paint]
    calls, closed = [], []
    def decoder(*args, **kwargs):
        return SimpleNamespace(close=lambda:closed.append(True), read=lambda *a,**k:((2,2,b'\xff'*16),{}))
    monkeypatch.setattr(video_export, 'SequentialExportDecoder', decoder)
    monkeypatch.setattr(video_export, 'paint_layer',
        lambda p,w,h,image,clip,fx:calls.append((clip['id'],clip['transform']['opacity'])))
    lane = SimpleNamespace(pump=SimpleNamespace(spec=dict(width=8,height=8)), halted=lambda:False)
    painter = PaintedLayer(lane,cut)
    try:
        assert painter._paint(39).width() == 8
    finally:
        painter.close()
    # Half a millisecond into the frame, where the processor asks as well.
    assert calls == [(a['id'],pytest.approx(.495)),(b['id'],pytest.approx(.505))] and len(closed)==2


def test_direct_idle_windows_preserve_their_own_clock_and_exclude_audio_only_seams(indexed, monkeypatch):
    from twobyteasr.exports.static_caption_clock import windows
    job, graph, plan = indexed
    monkeypatch.setattr('twobyteasr.exports.cuda_effect_route._fixed_disk',lambda p:True)
    job.composition_resolved = False
    job.settings.encoder = 'h264_nvenc'
    job.export_context = {}
    job.duration_seconds = 1.
    clips = plan['clips']
    for clip in clips:
        clip['source_out_ms'] = clip['source_in_ms'] + clip['timeline_out_ms'] - clip['timeline_in_ms']
    graph.update(media_pool=[dict(asset_id='v', **plan['assets']['v'])], audio_mix=[],
                 clip_transitions=[dict(media='audio')])
    graph['video_tracks'][0]['id'] = 'V1'
    job.direct_video_graph = graph
    cuts = windows(job, __file__, Fraction(60))
    assert [(c.first,c.last, getattr(c,'black',False)) for c in cuts] == [
        (0,9,True), (9,30,False), (30,39,True), (39,45,False), (45,60,True)]
    assert cuts[1].stamp(9) == 0
    assert cuts[3].stamp(39) == Fraction(7,60)  # nearest to the authored 117 ms source in
    assert graph['clip_transitions']==[dict(media='audio')]
    with pytest.raises(Unsupported):
        windows(job, __file__, Fraction(60),resample=True)
    clips[0].update(timeline_in_ms=1001,source_out_ms=499)
    with pytest.raises(Unsupported, match='static_cut'):
        windows(job, __file__, Fraction(60))
