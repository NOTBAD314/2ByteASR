"""Coverage must follow the publishing job, even when the first engine failed."""
from dataclasses import replace
from types import SimpleNamespace
import json

import pytest

from twobyteasr.exports.export_run_log import note_export
from twobyteasr.exports.export_validation import record_completion, publish_output
from twobyteasr.exports.render_coverage import published_coverage
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


def job(tmp_path):
    return RenderJob('source.mp4','',str(tmp_path/'out.mp4'),RenderSettings(encoder='h264_nvenc'))


def metadata(frames=100):
    return dict(streams=[dict(codec_type='video', nb_frames=str(frames)),
                         dict(codec_type='audio', codec_name='aac', sample_rate='48000')])


def test_interval_union_and_black_are_bounded_to_the_verified_output(tmp_path):
    cut = lambda a,b,**kwargs:SimpleNamespace(first=a,last=b,**kwargs)
    ready = job(tmp_path)
    ready.export_context.update(static_cuda=dict(source_windows=[
        cut(0,10,black=True), cut(10,30), cut(30,50,paint=True), cut(50,60,paint=True), cut(60,100)]))
    details = dict(metadata(), moving_caption_intervals=[(45,70),(90,105)])
    result = published_coverage(ready,details)
    assert result['engine']=='static_cuda' and result['gpu_encode'] and result['gpu_composition']
    assert result['advanced_intervals']==[[30,70],[90,100]]
    assert result['fast_frames']==50 and result['black_frames']==10
    assert result['advanced_ratio']==result['fast_ratio']==.5
    assert result['audio_codec']=='aac'


def test_partial_gop_copy_counts_only_confirmed_source_packets(tmp_path):
    ready=job(tmp_path)
    ready.export_context.update(smart_gop=dict(spans=[
        SimpleNamespace(first=0,stop=87,source=0),SimpleNamespace(first=87,stop=100,source=None)]),
        effect_stream={'spans':[(89,95)]})
    result = published_coverage(ready,metadata())
    assert result['copied_ratio']==.87 and result['advanced_ratio']==.06
    assert result['engine']=='smart_gop'


def test_missing_counts_cannot_be_invented_from_duration(tmp_path):
    ready = job(tmp_path)
    ready.duration_seconds = 1000
    result = published_coverage(ready,metadata('N/A'))
    assert result['fast_ratio'] is result['advanced_ratio'] is result['output_frames'] is None


@pytest.mark.parametrize('failure',[True,False])
def test_log_receipt_is_saved_for_retries_and_failed_jobs(tmp_path,monkeypatch,failure):
    monkeypatch.setenv('TWOBYTEASR_EXPORT_LOG_ROOT',str(tmp_path/'logs'))
    monkeypatch.setattr('twobyteasr.exports.hdr_notice.hdr_sources',lambda *args:[])
    monkeypatch.setattr('twobyteasr.exports.export_bitrate.target_comparison',lambda *args:{})
    monkeypatch.setattr('twobyteasr.exports.export_acceleration.record_outcome',lambda *args:None)
    original = job(tmp_path)
    # A simulated render can finish within one Windows GetTickCount64
    # tick. Supply a real queue start, then still require positive latency.
    import time
    original.completion_metadata['requested_started_monotonic'] = time.monotonic() - .125
    @record_completion
    def render(ffmpeg,job,progress=None):
        progress(dict(stage='compose_video',frame='21'))
        assert 'first_frame_seconds' not in job.completion_metadata
        progress(dict(stage='encode',frame='1'))
        note_export('static_cuda_failure',dict(reason='clock',error='clock: vfr'))
        assert 'first_frame_seconds' not in job.completion_metadata
        note_export('phase_finished',dict(name='prepare_mix',seconds=.11))
        if failure:
            raise RuntimeError('test failure')
        progress(dict(stage='encode',frame='0'))
        assert 'first_frame_seconds' not in job.completion_metadata
        progress(dict(stage='encode',frame='2'))
        staged=tmp_path/'temp.mp4'
        staged.write_bytes(b'movie')
        prepared=replace(job,composition_resolved=True,export_context=dict(job.export_context))
        publish_output(staged,job.output_path,prepared,metadata())
    if failure:
        with pytest.raises(RuntimeError,match='test failure'):
            render(tmp_path/'ffmpeg',original)
        assert not original.completion_metadata
    else:
        render(tmp_path/'ffmpeg',original)
    manifest, = (tmp_path/'logs').glob('*/*/manifest.json')
    info = json.loads(manifest.read_text(encoding='utf8'))['render_coverage']
    assert info['fallback_reasons']==[dict(stage='static_cuda_failure',reason='clock: vfr')]
    assert info['stage_seconds']['prepare_mix']==.11
    if failure:
        assert not info['published'] and info['fast_ratio'] is None
    else:
        assert info==original.completion_metadata['render_coverage']
        assert info['engine']=='raster_ffmpeg' and info['advanced_ratio']==1
        assert not info['gpu_composition'] and info['gpu_encode']
        assert info['first_frame_seconds'] >= .125


@pytest.mark.parametrize('shared', [False, True])
def test_cuda_first_valid_surface_is_observed_even_without_preview(tmp_path, monkeypatch, shared):
    from twobyteasr.exports import static_caption_cuda, static_caption_lanes
    import time
    request = job(tmp_path)
    request.completion_metadata['started_monotonic'] = time.monotonic()-.1
    def pump(*args, dump, **kwargs):
        dump(99,None,None)
        assert 'first_frame_seconds' not in request.completion_metadata
        dump(0,None,None)
    monkeypatch.setattr(static_caption_cuda if shared else static_caption_lanes,'pump_frames',pump)
    static_caption_cuda.encode(request,dict(width=80,height=60,sparse={},shared_loop=shared),[tmp_path/'one.mp4'],None,None)
    assert request.completion_metadata['first_frame_seconds'] >= .099
    assert request.completion_metadata['first_frame_basis']=='synchronized_cuda_output_frame_zero'
