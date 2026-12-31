import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from twobyteasr.exports import smart_render as smart
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local'))
    monkeypatch.setenv('TWOBYTE_RENDER_WORKER', sys.executable)
    monkeypatch.delenv('TWOBYTE_DISABLE_RUST_RENDER', raising=False)
    media = tmp_path / '短片.mp4'
    media.write_bytes(b'fixture')
    transform = dict(scale_x=1.2, scale_y=1.2, position_x=.5, position_y=.5, opacity=1,
                     anchor_x=.5, anchor_y=.5, rotation=0)
    clip = dict(asset_id='main', enabled=True, transform=transform, playback_rate=1,
                source_in_ms=500, source_out_ms=1500, timeline_in_ms=0, timeline_out_ms=1000)
    graph = dict(width=1920, height=1080, fps=60, duration_ms=1000, audio_mix=[],
                 media_pool=[dict(asset_id='main', offline=False, canonical_source=str(media),
                                  video_metadata=dict(width=1920, height=1080, fps=60))],
                 video_tracks=[dict(enabled=True, clips=[clip])])
    settings = RenderSettings(encoder='h264_nvenc', preset='p4', quality_mode='vbr', bitrate_kbps=11000,
                              max_bitrate_kbps=13000, audio_codec='aac')
    return RenderJob(str(media), '', str(tmp_path / 'new.mp4'), settings, duration_seconds=1,
        video_graph=graph, export_project_data=dict(schema_version=1, video_tracks=graph['video_tracks']),
        export_context=dict(delivery_mode='auto'))


def test_detach_never_visits_history():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    class Poison:
        def __deepcopy__(self, memo):
            raise AssertionError('read history')
    p = SubtitleProject(media=StudioMedia('video.mp4', duration_ms=1000), cues=[StudioCue('a', 0, 900, 'NEW')])
    p.validate()
    p.studio_state['editor_branch_journal_v1'] = Poison()
    p.edit_history = [Poison()]
    snapshot = export_project_snapshot(p, render_only=True)
    p.cues[0].text = 'AFTER'
    assert snapshot.cues[0].text == 'NEW'
    assert snapshot.edit_history == [] and 'editor_branch_journal_v1' not in snapshot.studio_state
    assert not export_project_snapshot(p, render_only=True, burn=False).cues


def test_v1_preserves_requested_cut_transform_and_settings(job):
    result = smart.plan(job)
    assert result['video'][0]['source'] == 500 and result['video'][0]['sx'] == 1.2
    assert (result['bitrate_k'], result['maxrate_k']) == (11000, 13000)
    assert result['encoder'] == 'h264_nvenc'


@pytest.mark.parametrize('change', [dict(fps=29.97), dict(width=640,height=360), dict(audio_codec='copy'),
    dict(quality_mode='cq'), dict(encoder='hevc_nvenc'), dict(audio_bitrate_kbps=128), dict(gop=60)])
def test_never_reset_settings(job, change):
    with pytest.raises(smart.Incompatible):
        smart.plan(replace(job, settings=replace(job.settings, **change)))


@pytest.mark.parametrize('effect', [dict(effects={'newMask':1}), dict(playback_rate=2),
    dict(unknown=True), dict(effects={'blendMode':'screen'}), dict(effects={'keyframes':[1]})])
def test_unknown_or_unsupported_effects(job, effect):
    job.video_graph['video_tracks'][0]['clips'][0].update(effect)
    with pytest.raises(smart.Incompatible):
        smart.plan(job)


def test_route_fallback_once_and_force_refusal(job, monkeypatch):
    calls = []
    def native(*args, **kwargs):
        calls.append(1)
        raise RuntimeError('offline native')
    route = smart.render_studio_job.__wrapped__
    with pytest.raises(RuntimeError, match='offline native'):
        route(sys.executable, job, native, advanced=True)
    assert job.export_context['studio_route']['status'] == 'visible_difference'
    job.export_context['delivery_mode'] = 'rust'
    with pytest.raises(ValueError, match='快速导出不可用'):
        route(sys.executable, job, native, advanced=True)
    assert len(calls) == 1


@pytest.mark.parametrize('message,kind', [('NVENC unavailable','encoder'), ('no space left','disk_full'),
    ('invalid data','input_media'), ('worker dead','worker_exit'), ('WinError 206','command_length')])
def test_terminal_worker_failure_never_restarts(job, monkeypatch, message, kind):
    def fail(*args):
        raise RuntimeError(message)
    monkeypatch.setattr(smart, '_probe_origins', lambda *args: None)
    monkeypatch.setattr(smart, '_render_worker', fail)
    with pytest.raises(RuntimeError, match=message):
        smart.render_studio_job.__wrapped__(sys.executable, job, lambda *a, **kw: pytest.fail('restarted'))
    assert job.export_context['studio_route']['status'] == kind


def test_cancellation_and_no_clobber(job):
    with pytest.raises(InterruptedError):
        smart.render_studio_job.__wrapped__(sys.executable, job, None, cancelled=lambda: True)
    Path(job.output_path).write_bytes(b'keep')
    with pytest.raises(FileExistsError):
        smart.render_studio_job.__wrapped__(sys.executable, job, None)
    assert Path(job.output_path).read_bytes() == b'keep'


def test_windows_command_counts_utf16_and_quoting():
    with pytest.raises(smart.ExportFailure, match='Windows'):
        smart.check_command_length(['ffmpeg', '🙂' * 16380])
    smart.check_command_length(['ffmpeg', '短' * 16380])


def test_unknown_track_and_mix_refuse_fast_path(job):
    with pytest.raises(smart.Incompatible, match='限制'):
        smart.plan(replace(job, settings=replace(job.settings, max_bitrate_kbps=500001)))
    track = job.video_graph['video_tracks'][0]
    track['newOverlayEffect'] = True
    with pytest.raises(smart.Incompatible, match='轨道'):
        smart.plan(job)
    del track['newOverlayEffect']
    job.video_graph['audio_mix'] = [{'futureFilter': True}]
    with pytest.raises(smart.Incompatible, match='混音'):
        smart.plan(job)


def test_overwrite_never_targets_media(job):
    job = replace(job, output_path=job.media_path, overwrite_existing=True)
    with pytest.raises(ValueError, match='不能覆盖'):
        smart.render_studio_job.__wrapped__(sys.executable, job, None)
    assert Path(job.media_path).read_bytes() == b'fixture'


@pytest.mark.skipif(os.name != 'nt', reason='CreateProcessW')
def test_large_filter_lifetime():
    graph = 'anull,' * 6000 + 'anull'
    with smart.bounded_command(['ffmpeg', '-filter_complex', graph]) as compact:
        assert compact[1] == '-/filter_complex'
        path = Path(compact[2])
        assert path.read_text(encoding='utf8') == graph
    assert not path.exists()


def test_native_grouping_not_blocked_before_command_build(tmp_path, job):
    job.video_graph['audio_mix'] = [
        dict(source_path='x' * 220, source_in_ms=i, source_out_ms=i+1,
             timeline_in_ms=i, timeline_out_ms=i+1) for i in range(300)]
    smart.check_native_fallback(sys.executable, job)


@pytest.mark.parametrize('video,audio,source,valid', [
    (.05, 0, 1000, True), (.05, 0, 49, False), (.051, 0, 1000, False), (.05, .05, 1000, False)])
def test_frame_aligned_source_origin(job, monkeypatch, video, audio, source, valid):
    import json
    from types import SimpleNamespace
    streams = [dict(codec_type='video', start_time=video), dict(codec_type='audio', start_time=audio)]
    result = SimpleNamespace(returncode=0, stdout=json.dumps(dict(
        format=dict(format_name='mp4', start_time=0), streams=streams)))
    monkeypatch.setattr(smart, '_run_probe', lambda *args, **kwargs: result)
    payload = smart.plan(job)
    payload['video'][0]['source'] = source
    if valid:
        smart._probe_origins(sys.executable, payload, None)
    else:
        with pytest.raises(smart.Incompatible):
            smart._probe_origins(sys.executable, payload, None)


def test_accept_shadow_is_scoped_to_auto_and_exact_recipe(job, tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import detached_snapshot_payload
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(media=StudioMedia(job.media_path, duration_ms=1000), cues=[StudioCue('a', 0, 900, 'A')])
    p.validate()
    recipe = dict(name='A', outline=dict(shadow=dict(enabled=True, blur=15, blur_radius=15,
                  color='#FF000000', offset_x=10, offset_y=10, opacity=.78, spread=0, strength=10)))
    p.style_recipes[p.cues[0].style_id] = recipe
    ass = tmp_path / 'test.ass'
    ass.write_text('Dialogue: fixture', encoding='utf8')
    job = replace(job, ass_path=str(ass), export_project_data=detached_snapshot_payload(p))
    job.export_context.update(advanced_display=True)
    with pytest.raises(smart.Incompatible):
        smart.plan(job)
    job.export_context.update(accept_soft_shadow_ass=True)
    assert smart.plan(job)['ass'] == 'Dialogue: fixture'
    ass.write_text('', encoding='utf8')
    with pytest.raises(smart.ExportFailure, match='缺少正文'):
        smart.plan(job)
    ass.write_text('Dialogue: fixture', encoding='utf8')
    job.export_context['ass_sha256'] = '0'*64
    with pytest.raises(smart.ExportFailure, match='已改变'):
        smart.plan(job)
    job.export_context['delivery_mode'] = 'full'
    with pytest.raises(smart.ExportFailure, match='已改变'):
        smart.render_studio_job.__wrapped__(sys.executable, job, None, advanced=True)
    job.export_context['delivery_mode'] = 'auto'
    del job.export_context['ass_sha256']
    job.export_context['delivery_mode'] = 'rust'
    with pytest.raises(smart.Incompatible):
        smart.plan(job)
    job.export_context['delivery_mode'] = 'auto'
    saved = job.export_project_data['style_recipes'][p.cues[0].style_id]
    saved['outline']['shadow']['futureFilter'] = 4
    with pytest.raises(smart.Incompatible, match='附加效果'):
        smart.plan(job)
    del saved['outline']['shadow']['futureFilter']
    saved['engine'] = 'remotion'
    with pytest.raises(smart.Incompatible, match='其他高级效果'):
        smart.plan(job)
