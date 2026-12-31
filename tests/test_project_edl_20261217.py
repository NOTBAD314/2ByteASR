"""Real EDL bytes, source-time ownership and sample boundaries for project playback."""
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.playback import project_edl
from twobyteasr.playback.av_audio_decoder import AvSourceCache
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.playback.project_pcm import ProjectPcm
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
from twobyteasr.timeline.studio_transitions import set_transition
from tests.test_cut_preview import project_for


def test_windows_edl_and_project_clock(tmp_path):
    project = project_for(tmp_path/'句,子;一.mp4', [(0, 500), (500, 1000), (1500, 2000)])
    set_transition(project, 'video', 'V1', 'clip-1', 'clip-2', duration_ms=300)
    plan = playback_plan(project)
    spec = project_edl.describe(project, plan)
    assert len(spec.runs) == 2
    assert spec.duration_ms == 1500
    path = project_edl.prepare(spec, tmp_path)
    raw = path.read_bytes()
    assert raw.startswith(b'# mpv EDL v0\n') and b'\r' not in raw
    first, second = raw.splitlines()[1:]
    path_bytes = (tmp_path/'句,子;一.mp4').as_posix().encode()
    assert first == b'%' + str(len(path_bytes)).encode() + b'%' + path_bytes + b',-0.000600,1.000000'
    assert second.endswith(b',1.499400,0.500000')
    owner = SimpleNamespace(project=project)
    for at, ident in [(999, 'clip-1'), (1000, 'clip-2'), (1100, 'clip-2')]:
        layers = [dict(track_id=t.id, clip_id=c.id, transition_active=True) for t,c in plan.video_at(at)]
        target = StudioVideoFlowMixin._multitrack_preview_target(owner, at, layers=layers)
        assert target['clip_id'] == ident
        assert target['timeline_in_ms'] == (500 if at < 1000 else 1000)
    other = project_edl.prepare(spec, tmp_path, retain=[str(path)])
    assert path.exists()
    project_edl.prepare(spec, tmp_path, retain=[str(other)])
    assert not path.exists() and not path.with_suffix('.pcm.json').exists() and other.exists()


def test_4k_long_many_cuts_no_duration_cap(tmp_path):
    project = project_for(tmp_path/'long.mp4', [(i*2000, i*2000+1800) for i in range(40)])
    project.media_pool[0].duration_ms = project.media.duration_ms = 80000
    project.media_pool[0].video_metadata.update(width=3840,height=2160)
    plan = playback_plan(project)
    spec = project_edl.describe(project, plan)
    assert len(spec.runs) == 40 and spec.duration_ms == 72000


def test_spans_per_lane_in_mix_and_unrelated_transition(tmp_path):
    p = project_for(tmp_path/'a.mp4', [(0, 500), (500, 900), (1100, 1550)])
    plan = playback_plan(p)
    a, b, c = plan.audio_graph['segments']
    extra = [dict(row, track_id='V2', audio_track_id='A2', asset_id='bgm',
                  source_in_ms=row['source_in_ms']*2, source_out_ms=row['source_out_ms']*2,
                  playback_rate=2.) for row in (a,b,c)]
    c['audio_envelopes'] = [dict(role='in')]
    plan.audio_graph.update(segments=[a, extra[0], b, extra[1], c, extra[2]],
                            mix_order=['V1', 'V2'], clip_transitions=[{}])
    spans = plan._build_audio_runs()
    assert spans[id(a)] == spans[id(b)] and spans[id(a)][3] == 900
    assert spans[id(extra[0])] == spans[id(extra[1])] and spans[id(extra[0])][3] == 1800
    assert id(c) not in spans and spans[id(extra[2])] != spans[id(extra[1])]
    extra[1]['gain_db'] = -3
    spans = plan._build_audio_runs()
    assert spans[id(extra[0])] != spans[id(extra[1])]


@pytest.mark.parametrize('rate', [44100,48000])
@pytest.mark.parametrize('start', [0, 14, 52])
def test_project_pcm_seams_mixed_gap_and_seek(tmp_path, rate, start):
    source = tmp_path/'speech.wav'
    samples = np.arange(rate,dtype='<i2') % 12000
    with wave.open(str(source),'wb') as f:
        f.setparams((1,2,rate,0,'NONE',''))
        f.writeframes(samples.tobytes())
    rows = [(0, 31, 0, 'A1', str(source), 0, 0., []),
            (31, 81, 400, 'A1', str(source), 0, 0., []),
            (40, 60, 200, 'A2', str(source), 0, 0., []),
            (90, 120, 600, 'A1', str(source), 0, 0., [])]
    spec = project_edl.EditList('V1', (), 120, rows)
    edl = project_edl.prepare(spec, tmp_path)
    cache = AvSourceCache()
    pcm = ProjectPcm(edl, cache, SimpleNamespace(sample_rate=rate, channels=1), start, 120)
    expected = np.zeros(pcm.stop)
    for a,b,src,*_ in rows:
        i,j,k = map(pcm.samples, (a,b,src))
        # Each edit owns [round(in), round(out)) samples.
        offset = pcm.samples(src+start-a) - pcm.samples(start) if a<start<b else k-i
        if b>start:
            left = max(i,pcm.samples(start))
            expected[left:j] += samples[left+offset:j+offset]/32768.
    blocks = []
    try:
        while len(block := pcm.read(1001)):
            blocks.append(block)
        np.testing.assert_allclose(np.concatenate(blocks)[:,0],expected[pcm.samples(start):],atol=1e-6)
        assert not pcm.active
    finally:
        pcm.close()
        cache.close_all()


def test_physical_view_and_transport():
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    from twobyteasr.playback.video_decode_pipe import bounded_size
    view=SimpleNamespace(width=lambda:1500,height=lambda:900,devicePixelRatioF=lambda:1.75,_preview_scale=1.)
    assert VideoCompositionScene.raster_size(view).toTuple()==(2625,1575)
    assert bounded_size(3840,2160)==(3840,2160)
    w,h=bounded_size(7680,4320)
    assert w*h*4<=64*1024**2
    view._preview_scale=.5
    assert VideoCompositionScene.raster_size(view).toTuple()==(1312,788)


def test_aac_priming_across_edit(tmp_path):
    import av
    with av.open(str(tmp_path/'tone.m4a'), 'w') as out:
        stream = out.add_stream('aac',rate=48000)
        stream.layout='mono'
        t = np.arange(48000)
        tone = np.sin(2*np.pi*440*t/48000).astype('float32')*.2
        frame = av.AudioFrame.from_ndarray(tone.reshape(1,-1),format='fltp',layout='mono')
        frame.sample_rate=48000
        for packet in stream.encode(frame):
            out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    from twobyteasr.playback.av_audio_decoder import AvLane
    cache = AvSourceCache()
    path = str(tmp_path/'tone.m4a')
    source = cache.acquire(path,0)
    reference = AvLane(source, source_ms=0, seek_ms=None, duration_ms=None,
                       sample_rate=48000, channels=1).read(48000)
    cache.release(source)
    rows = [[0,300,0,'A1',path,0,0.,[]], [300,600,600,'A1',path,0,0.,[]]]
    edl = project_edl.prepare(project_edl.EditList('V1', (), 600, rows), tmp_path)
    pcm = ProjectPcm(edl, cache, SimpleNamespace(sample_rate=48000,channels=1),0,600)
    try:
        actual = pcm.read(28800)
        for start, src in [(0,0), (14400,28800)]:
            rms = np.mean((actual[start:start+960]-reference[src:src+960])**2)**.5
            assert rms < .001
    finally:
        pcm.close()
        cache.close_all()


def test_obsolete_eof_never_uses_new_mapping():
    from twobyteasr.studio.canvas_reconcile import CanvasReconcileMixin
    def unexpected(*args):
        pytest.fail('old time/EOF interpreted in the new file')
    owner = SimpleNamespace(_studio_page=lambda:None, _clock_only=False, _paused=False,
        _external_clock_active=lambda:False, _playback_clock=SimpleNamespace(generation=2),
        _offer_project_eof=unexpected, _source_position_to_project_ms=unexpected,
        controller=SimpleNamespace(observed_position=lambda:dict(position=40.,source_generation=1),
                                   observed_properties=lambda:{'eof-reached':True}))
    CanvasReconcileMixin._observe_cached_video_clock(owner)


def test_project_pcm_failure_resubmits_graph_once():
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    calls = []
    cut = SimpleNamespace(bound=(None,None,'edit.edl'))
    owner = SimpleNamespace(_cut_preview=cut, timeline=SimpleNamespace(playhead_ms=1250),
                            _sync_video_compositor=calls.append)
    for path in ('stale.edl','edit.edl'):
        StudioPlaybackFlowMixin._audio_output_state_changed(
            owner, dict(state='PROJECT_PCM_REFUSED', source_path=path))
    assert calls == [1250] and cut.refused_audio_path == 'edit.edl'


@pytest.mark.parametrize('changed', [False, True])
def test_immediate_play_follows_only_owned_edit_list(tmp_path, changed):
    from threading import Event
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.studio.studio_cut_preview import StudioCutPreview
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    page.project = project_for(tmp_path/'two.mp4', [(0, 1000), (1500, 2000)])
    page._close_requested = False
    page._studio_trace = lambda *a,**kw: None
    resumes = []
    page._toggle_playback = lambda: resumes.append(True)
    page.video = SimpleNamespace(_paused=True, _navigation_visible=True, _play_intent_owner=lambda:1)
    cut = StudioCutPreview(page,automatic=True)
    plan = playback_plan(page.project)
    cut.requested = cut.worker = (plan,project_edl.describe(page.project,plan))
    cut.cancel = Event()
    assert cut.wait_for_edit_list()
    if changed:
        page.video._play_intent_owner = lambda: 2
    cut._completed((cut.worker,str(tmp_path/'ready.edl'),''))
    assert resumes == ([] if changed else [True])
    cut.close()
    page.close()
    app.processEvents()


def test_a_file_whose_clock_starts_late_is_named_by_its_own_timestamps(tmp_path):
    import av
    from twobyteasr.playback.cut_preview import CutRun
    path = tmp_path/'late.mkv'
    with av.open(str(path), 'w') as mux:
        stream = mux.add_stream('mpeg4', rate=25)
        stream.width, stream.height, stream.pix_fmt = 64, 36, 'yuv420p'
        for index in range(50):
            frame = av.VideoFrame.from_ndarray(np.zeros((54, 64), np.uint8), format='yuv420p')
            frame.pts = index + 175                      # 7 s
            mux.mux(stream.encode(frame))
        mux.mux(stream.encode())
    spec = project_edl.EditList('V1', (CutRun(str(path), 200, 700, None, 0.), CutRun(str(path), 1000, 1500, None, 0.)),
                                1000, None)
    lines = project_edl.prepare(spec, tmp_path).read_text('utf8').splitlines()[1:]
    assert [line.rsplit(',', 2)[1:] for line in lines] == [['7.199400', '0.500000'], ['7.999400', '0.500000']]
