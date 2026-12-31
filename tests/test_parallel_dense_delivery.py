"""Contracts on the real export entry's timing, dispatch and retry paths."""
from fractions import Fraction
from types import SimpleNamespace as NS

import pytest

from twobyteasr.exports import cut_sessions as cuts
from twobyteasr.exports import parallel_video_export as parallel
from twobyteasr.exports.gpu_caption_tiles import samples
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


def film(folder, lanes=6):
    return RenderJob("clip.mp4", "static.ass", str(folder/"target.mp4"),
                     RenderSettings(encoder="h264_nvenc", quality_mode="cq", preset="p4",
                                    quality=22, fps=60, width=1920, height=1080),
                     duration_seconds=600,
                     export_context={"native_windows":{"cut_parallel":True},
                                     "parallel_segments":lanes, "parallel_decision":{"segments":lanes}})


@pytest.mark.parametrize("lanes", [1, 2, 4, 5, 6])
def test_partition_on_exact_edits(lanes):
    windows = {(i*3000, (i+1)*3000):("native", {}, {"number":i}) for i in range(12)}
    batches = cuts.partitions(windows, lanes)
    assert len(batches) == lanes
    assert [r for b in batches.values() for r in b[1]] == [(a,b,item[2]) for (a,b),item in windows.items()]
    assert all(b<=36000 and 0<=a<b and a%3000==b%3000==0 for a,b in batches)


@pytest.mark.parametrize("cap", [1, 2, 4, 5, 6])
def test_probes_require_actual_streams(monkeypatch,tmp_path,cap):
    seen = []
    def attempt(ffmpeg,job,count,folder,cancelled):
        seen.append(count)
        return 'ok' if count <= cap else 'capacity'
    monkeypatch.setattr(cuts,'_probe',attempt)
    assert cuts.negotiate('ffmpeg',film(tmp_path),6,None)==cap
    assert seen==list(range(6,max(1,cap-1),-1))


def test_real_worker_errors_step_down_only_after_exit(monkeypatch,tmp_path):
    job=film(tmp_path)
    seen=[]
    monkeypatch.setattr(cuts,'negotiate',lambda *a:6)
    def render(ffmpeg,job,**kw):
        n=job.export_context['parallel_decision']['segments']
        seen.append(n)
        if n>1:
            raise RuntimeError('OpenEncodeSessionEx failed: too many concurrent sessions')
        return 'OK'
    monkeypatch.setattr(parallel,'_render_segments',render)
    assert parallel.render_parallel_native('ffmpeg',job)=='OK'
    assert seen==[6,5,4,3,2,1] and job.completion_metadata['cut_backoff']==[5,4,3,2,1]


@pytest.mark.parametrize('failure',[InterruptedError(),RuntimeError('corrupt decoded frame'),
                                    RuntimeError('no space left on device'),OSError('permission denied')])
def test_do_not_hide_faults(monkeypatch,tmp_path,failure):
    seen=[]
    monkeypatch.setattr(cuts,'negotiate',lambda *a:6)
    def fail(*a,**kw):
        seen.append(True)
        raise failure
    monkeypatch.setattr(parallel,'_render_segments',fail)
    with pytest.raises(type(failure)):
        parallel.render_parallel_native('ffmpeg',film(tmp_path))
    assert len(seen)==1


def test_no_probe_on_cancel(tmp_path,monkeypatch):
    monkeypatch.setattr(cuts,'_probe',lambda *a:pytest.fail('probe started after cancellation'))
    with pytest.raises(InterruptedError):
        cuts.negotiate('ffmpeg',film(tmp_path),6,lambda:True)


def test_only_reuse_identical_explicit_static_text(tmp_path):
    ass=tmp_path/'positions.ass'
    header='[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    events=[('A',r'{\pos(10,10)}O'),('A',r'{\pos(10,10)}O'),('B',r'{\pos(10,10)}O'),
            ('A',r'{\pos(11,10)}O'),('A',r'{\pos(10,10)\fad(300,300)}O'),('A',r'{\pos(10,10)}X')]
    ass.write_text(header+''.join(f'Dialogue: 0,0:00:0{i}.00,0:00:0{i+1}.00,{style},,0,0,0,,{text}\n'
                                  for i,(style,text) in enumerate(events)),encoding='utf8')
    state=samples(ass,Fraction(0),Fraction(60),360)
    assert state[0]==state[60]==state[119]
    assert len({state[i] for i in (0,120,180,240,241,300)})==6


def test_plain_snapshot_skips_legacy_bank_without_dropping_word_motion(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.projects.studio_project import SubtitleProject,StudioCue,StudioMedia
    from twobyteasr.projects.document_read import EDIT_JOURNAL_KEY
    app=QApplication.instance() or QApplication([])
    p=SubtitleProject(StudioMedia(str(tmp_path/'x.mp4'),duration_ms=1000),cues=[StudioCue('a',0,900,'A')])
    p.validate()
    class Bank(dict):
        def __getitem__(self,key):raise AssertionError('legacy read')
        def keys(self):raise AssertionError('legacy scan')
        def items(self):raise AssertionError('legacy scan')
        def __iter__(self):raise AssertionError('legacy iteration')
    p.asr_evidence=Bank(test={'words':[]})
    p.studio_state[EDIT_JOURNAL_KEY]=Bank(test=1)
    p.edit_history=[Bank(test=1)]
    s=export_project_snapshot(p,render_only=True)
    assert not s.asr_evidence and not s.edit_history and EDIT_JOURNAL_KEY not in s.studio_state
    p.asr_evidence={'test':{'words':[]}}
    p.effects['speaking']={'word_highlight':{'type':'word_reveal'}}
    p.cues[0].effect_id='speaking'
    s=export_project_snapshot(p,render_only=True)
    assert 'test' in s.asr_evidence and s.asr_evidence is not p.asr_evidence
    app.processEvents()


def test_smart_caption_coverage_uses_project_clock(tmp_path):
    from twobyteasr.exports import smart_gop
    src = tmp_path / 'events.ass'
    src.write_text('[Script Info]\nTimer: 100.0000\n[Events]\nFormat: Layer, Start, End, Style, Text\n'
                   'Dialogue: 0,0:00:02.20,0:00:02.90,Default,Test\n'
                   'Dialogue: 1,0:00:02.30,0:00:02.50,Default,Overlap\n'
                   'Dialogue: 0,0:00:04.90,0:00:05.20,Default,Cross\n', encoding='utf8')
    job = film(tmp_path)
    job.ass_path = str(src)
    job.start_seconds = .25
    job.duration_seconds = 7.5
    reserve = smart_gop.caption_windows(job, Fraction(60))
    assert reserve == ((117, 159), (279, 297))
    ranges = smart_gop.timeline_runs(list(range(0, 481, 60)), [(0, 450, 15)], reserve)
    assert [(r.first, r.stop, r.source) for r in ranges] == [
        (0, 45, None), (45, 105, 60), (105, 165, None), (165, 225, 180),
        (225, 345, None), (345, 405, 360), (405, 450, None)]
    with pytest.raises(smart_gop.GopUnavailable):
        smart_gop.caption_windows(job, Fraction(30000, 1001))
    src.write_text('[Script Info]\nTimer: 99\n[Events]\n', encoding='utf8')
    with pytest.raises(smart_gop.GopUnavailable):
        smart_gop.caption_windows(job, Fraction(60))


def test_unsupported_ladder_and_forced_encode_do_not_copy(tmp_path, monkeypatch):
    from twobyteasr.exports import smart_gop
    monkeypatch.setattr(smart_gop, 'has_receipts', lambda: True)
    monkeypatch.setattr(smart_gop, 'attempt', lambda *a, **k: pytest.fail('forced encode copied'))
    job = film(tmp_path)
    for mode, force in [('full', False), ('lossless', False), ('auto', True), ('smart', True)]:
        job.export_context.update(delivery_mode=mode, force_video_encode=force)
        assert smart_gop.try_caption_delivery('tool', job, {}, None, None, None) is None


def test_admission_without_packet_evidence_does_not_speculate(monkeypatch, tmp_path):
    from twobyteasr.rendering import advanced_renderer
    def missing(cmd, **kwargs):
        assert cmd.count('-map') == 6 and '-stats_enc_post:v:5' in cmd
        return 0, ''
    monkeypatch.setattr(advanced_renderer, '_run_streaming_process', missing)
    job = film(tmp_path)
    assert cuts.negotiate('tool', job, 6, None) == 1
    assert job.completion_metadata['nvenc_admission'][0]['status'] == 'unverified'


def test_timeline_safety_rejects_holes_rates_and_hdr(tmp_path):
    job = film(tmp_path)
    colour = (1, 1, 1, 1)
    spec = dict(fps=60, width=1920, height=1080, color=colour, windows={
        (i*3000, (i+1)*3000): ('native', {}, dict(regular=True, color_signature=colour, offset=Fraction(0)))
        for i in range(12)})
    assert cuts.eligible(job, spec)
    local = spec['windows'][3000, 6000][2]
    for invalid in ({'regular':False}, {'offset':Fraction(1, 1000)}, {'color_signature':(1, 9, 9, 16)},
                    {'mask':True}, {'geometry':True}, {'shader_gpu':True}):
        cfg = dict(spec['windows'])
        cfg[3000, 6000] = ('native', {}, dict(local, **invalid))
        assert not cuts.eligible(job, dict(spec, windows=cfg))
    assert not cuts.eligible(job, dict(spec, fps=Fraction(60000, 1001)))
    assert not cuts.eligible(job, dict(spec, windows=dict(list(spec['windows'].items())[1:])))

def test_fallback_never_exceeds_resident_session_limit():
    # Two or one concurrent sessions may serve dozens of short clips.
    windows = {(i*120, (i+1)*120): ('native', {}, {'index':i}) for i in range(48)}
    for maximum in (1, 2, 4, 5, 6):
        result = cuts.partitions(windows, maximum, resident=True)
        assert len(result) == maximum
        assert [item['index'] for _, batch, _ in result.values() for _, _, item in batch] == list(range(48))


def test_reuse_requires_exact_script_revision_canvas_and_font_generation(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    import hashlib
    import numpy as np
    from twobyteasr.exports import cut_caption as module
    app = QApplication.instance() or QApplication([])
    src = tmp_path / 'book.ass'
    src.write_bytes(b'one script')
    job = film(tmp_path)
    job.ass_path = str(src)
    job.export_context.update(studio_engine_v2=True, project_revision='A',
                              ass_sha256=hashlib.sha256(src.read_bytes()).hexdigest())
    spec = dict(color=(1,1,2,2), fps=60, width=1920, height=1080, device_key=('test', 1))
    module._invalidate()
    key = module.cache_key(job, spec)
    assert key
    data = dict(pictures={0:np.zeros((6,2), dtype=np.uint8)}, mapping=[0,0,None])
    module.retain(key, data)
    assert module.cached(module.cache_key(job, spec)) is data
    assert not data['pictures'][0].flags.writeable
    for choice in (dict(width=1280),dict(fps=30),dict(color=(1,5,2,2)),dict(device_key=('test',2))):
        assert module.cached(module.cache_key(job, dict(spec, **choice))) is None
    job.export_context.update(project_revision='B')
    assert module.cached(module.cache_key(job, spec)) is None
    job.export_context.update(project_revision='A')
    job.start_seconds = .5
    assert module.cached(module.cache_key(job, spec)) is None
    job.start_seconds = None
    src.write_bytes(b'new script')
    assert module.cache_key(job,spec) is None
    job.export_context.update(ass_sha256=hashlib.sha256(src.read_bytes()).hexdigest())
    assert module.cached(module.cache_key(job,spec)) is None
    module._invalidate()
    assert module.cached(key) is None
    first = module.cache_key(job,spec)
    module.retain(first,data)
    old = module.time.monotonic()
    monkeypatch.setattr(module,'time',NS(monotonic=lambda:old+91))
    assert module.cached(first) is None
    assert app is not None


def test_interleaved_two_background_channels():
    from twobyteasr.exports.cut_caption import _pack
    import numpy as np
    y = np.arange(8).reshape(2,4)
    u, v = np.array([[80,81]]), np.array([[99,102]])
    packed = _pack((y,u,v))
    assert packed.dtype == np.uint8
    assert packed.tolist() == [[0,1,2,3],[4,5,6,7],[80,99,81,102]]


def test_uneven_edits_only_split_at_proved_idrs(tmp_path, monkeypatch):
    job = film(tmp_path)
    job.duration_seconds = 24
    points = [0,60,180,1320,1440]
    windows = {(a,b):('native', {}, dict(offset=Fraction(2))) for a,b in zip(points,points[1:])}
    spec = dict(fps=60,windows=windows)
    monkeypatch.setattr(cuts,'_interior_idr', lambda local, n, delta, fps, cancelled: ())
    cuts.align_windows(job,spec,4,None)
    assert spec['windows']==windows
    def matched(local, n, delta, fps, cancelled):
        assert delta == 120 and fps == 60
        return n-2, n+58
    monkeypatch.setattr(cuts,'_interior_idr',matched)
    cuts.align_windows(job,spec,4,None)
    assert job.completion_metadata['cut_idr_boundaries'] == [358,718,1078]
    assert list(cuts.partitions(spec['windows'],4,resident=True)) == [(0,358),(358,718),(718,1078),(1078,1440)]

def test_restore_square_pixels_after_cuda_padding():
    from twobyteasr.exports import gpu_caption_layers
    plan = dict(box=(200, 950, 400, 100), width=1920, height=1088)
    _, chain = gpu_caption_layers.chain(0, plan, 120, (1, 1, 2, 2), 'setpts=N')
    assert chain.endswith(',setsar=1')
    assert gpu_caption_layers.bitstream_filter('h264_nvenc', plan, 1920, 1080)[1].endswith('crop_bottom=8')


def test_single_source_requires_verified_keyframes_and_no_effects(tmp_path, monkeypatch):
    job = film(tmp_path, 4)
    job.duration_seconds = 24
    local = dict(path='f.mp4', decode_path='f.mp4', identity=(100, 1), regular=True, mask=None,
                 width=1920, height=1080, fps=60, device_key=('ffmpeg',1),
                 color_signature=(1,1,2,2), offset=Fraction(25))
    monkeypatch.setattr(cuts,'_interior_idr',lambda *a: ())
    assert cuts.single_windows(job, {}, local, None) is None
    monkeypatch.setattr(cuts,'_interior_idr',lambda item, n, *a: (n,))
    planned = cuts.single_windows(job, {}, local, None)
    edges = [(0,360), (360,720), (720,1080), (1080,1440)]
    assert list(planned['windows']) == edges
    from twobyteasr.exports.roughcut_windows import prepare_timeline
    from dataclasses import replace
    # Adjacent spans still refer to one source. Never merge the verified points away.
    prepared = prepare_timeline(replace(job, ass_path=''), {'video_tracks':[]}, planned, tmp_path)
    assert list(prepared.export_context['native_windows']['windows']) == edges
    for item in (dict(geometry=True),dict(mask=True),dict(static_grade=True),dict(regular=False)):
        assert cuts.single_windows(job, {}, dict(local, **item), None) is None
    job.export_context['parallel_segments'] = 1
    assert cuts.single_windows(job, {}, local, None) is None

def test_visual_overrides_do_not_enlarge_the_animation_clock(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.recognition.cue_word_alignment import cue_words
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(StudioMedia(str(tmp_path/'x.mp4'), duration_ms=3000), cues=[
        StudioCue('a', 0, 900, 'A', appearance_override={'punctuation_no_end_mark':True}),
        StudioCue('b', 1000, 1900, 'B', transform={'caption_opacity':.75}),
        StudioCue('c', 2000, 2900, 'C', evidence_refs=['used'])])
    p.validate()
    p.asr_evidence = {'unused':{'words':[dict(start_ms=10,end_ms=200,text='A')]},
                      'used':{'words':[dict(start_ms=2100,end_ms=2500,text='C')]}}
    plain = export_project_snapshot(p,render_only=True)
    assert not plain.asr_evidence
    assert plain.cues[0].appearance_override['punctuation_no_end_mark']
    assert plain.cues[1].transform['caption_opacity']==.75
    p.effects['sing'] = {'word_highlight':{'type':'word_reveal'}}
    p.cues[2].effect_id = 'sing'
    frozen = export_project_snapshot(p,render_only=True)
    assert set(frozen.asr_evidence)=={'used'}
    before, _ = cue_words(p,p.cues[2],allow_realign=False)
    after, _ = cue_words(frozen,frozen.cues[2],allow_realign=False)
    assert before==after and [(r.start_ms,r.end_ms) for r in after]==[(2100,2500)]
    assert set(p.asr_evidence)=={'unused','used'} and frozen.asr_evidence['used'] is not p.asr_evidence['used']
    assert app is not None
