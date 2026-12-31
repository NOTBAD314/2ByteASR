"""Production Studio job and queue over the same packet fixture."""
import shutil
import time
from pathlib import Path

import pytest
from tests.test_packet_merge import sample, hashes
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.studio_render_queue import StudioRenderQueue, RenderQueueStore


def job_for(path, target, spans, mode='auto', gain=0):
    media, clips, layers = [], [], []
    cursor = 0
    for i, (p, a, b) in enumerate(spans):
        media.append(dict(asset_id=str(i), canonical_source=str(p), video_metadata=dict(width=320, height=180)))
        common = dict(timeline_in_ms=cursor, timeline_out_ms=cursor+b-a,
                      source_in_ms=a, source_out_ms=b, playback_rate=1.)
        clips.append(dict(id=str(i), asset_id=str(i), **common))
        layers.append(dict(source_path=str(p), stream_index=0, gain_db=0, project_gain_db=gain, **common))
        cursor += b-a
    graph = dict(width=320, height=180, fps=30, duration_ms=cursor, media_pool=media,
                 video_tracks=[dict(id='v', clips=clips)], audio_mix=layers)
    return RenderJob(str(path), '', str(target), RenderSettings(encoder='libx264'),
                     start_seconds=0, duration_seconds=cursor/1000, video_graph=graph,
                     export_context=dict(delivery_mode=mode, parallel_segments=1))


def test_real_routes(sample, tmp_path):
    import av
    import numpy as np
    another = tmp_path / "蓝 ' # 2.mp4"
    shutil.copyfile(sample, another)
    for name, mode, spans, gain, expected in [
        ('whole', 'lossless', [(sample, 0, 6400)], 0, 'DIRECT_REMUX'),
        ('concat', 'auto', [(sample, 0, 6400), (another, 0, 6400)], 0, 'VIDEO_COPY_AUDIO_ENCODE'),
        ('gain', 'auto', [(sample, 0, 6400)], -6, 'VIDEO_COPY_AUDIO_ENCODE'),
        ('smart', 'smart', [(sample, 200, 2500), (sample, 3200, 6400)], 0, 'SMART_RENDER'),
        ('full', 'full', [(sample, 0, 6400)], 0, None),
    ]:
        job = job_for(sample, tmp_path / (name+'.mp4'), spans, mode, gain)
        events = []
        start = time.perf_counter()
        result = run_render_job(shutil.which('ffmpeg'), job, progress=events.append)
        stats = job.completion_metadata.get('packet_export', {})
        print(name, round(time.perf_counter()-start, 3), result.stat().st_size, stats, [x for x in events if x.get('notice')])
        assert stats.get('strategy') == expected, events
        if name in ('whole', 'concat', 'gain'):
            assert hashes(result) == hashes(sample)*len(spans)
        if name in ('whole', 'full'):
            assert hashes(result, 'audio') == hashes(sample, 'audio')
        with av.open(str(result)) as src:
            audio = np.concatenate([f.to_ndarray()[0] for f in src.decode(audio=0)])
            hz = src.streams.audio[0].rate
            pulses = np.flatnonzero(abs(audio) > .12)
            times = pulses[np.r_[True, np.diff(pulses) > hz*.2]]/hz
            wanted = ([.8, 1.8, 3.1, 4.1, 5.1] if name == 'smart' else
                      [i+offset for offset in ([0, 6.4] if name == 'concat' else [0]) for i in range(7)])
            print(name, 'pulse_ms', np.round(1000*(times-wanted), 2))
            assert max(abs(times-wanted)) <= .020


def test_queue_and_cancel(sample, tmp_path):
    jobs = [job_for(sample, tmp_path / f'{i}.mp4', [(sample, 0, 6400)], 'lossless') for i in range(2)]
    cancel = []
    def watch(payload):
        if '合并' in payload.get('message', ''):
            cancel.append(True)
    with pytest.raises(InterruptedError):
        run_render_job(shutil.which('ffmpeg'), jobs[0], progress=watch, cancelled=lambda: bool(cancel))
    assert not list(tmp_path.glob('*.mp4'))
    queue = StudioRenderQueue(shutil.which('ffmpeg'), store=RenderQueueStore(tmp_path/'queue.json'))
    try:
        for job in jobs:
            queue.enqueue(job)
        until = time.monotonic()+30
        while queue.unfinished_count() and time.monotonic() < until:
            time.sleep(.05)
        assert [j.status for j in queue.jobs()] == ['Completed']*2, [j.error for j in queue.jobs()]
    finally:
        queue.stop(cancel_current=True)
    assert all(hashes(j.output_path) == hashes(sample) for j in jobs)

def test_window_job(sample, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports import studio_export_ui as ui
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, 'QSettings', lambda *args: QSettings(str(tmp_path/'settings.ini'), QSettings.IniFormat))
    project = SubtitleProject(StudioMedia(path=str(sample), duration_ms=6400, width=320, height=180),
                              cues=[StudioCue('c', 1000, 2000, 'caption')])
    project.validate()
    window = ui.StudioExportWorkspace(project, str(tmp_path/'preview.ass'))
    try:
        window.resize(1640, 862)
        window.show()
        app.processEvents()
        assert window.delivery_mode.currentData() == 'auto'
        window.preset.setCurrentIndex(window.preset.findData('fast'))
        assert not window._requires_encoding()
        window.audio.setCurrentIndex(window.audio.findData('separate'))
        window.burn_captions.click()
        separate = window._job(tmp_path/'tracks.mp4')
        assert separate.export_context['preserve_audio_streams']
        assert separate.settings.audio_codec == 'copy'
        window.audio.setCurrentIndex(window.audio.findData('copy'))
        app.processEvents()
        import os
        if os.getenv('PRECISE_SCREEN'):
            window.grab().scaledToWidth(1050).save(os.environ['PRECISE_SCREEN'])
        job = window._job(tmp_path/'window.mp4')
        print('controls', [x.currentData() for x in (window.preset, window.quality, window.encoder,
              window.encoder_preset, window.rate_control)], job.settings, job.video_graph['fps'])
        assert not job.ass_path and project.cues
        events = []
        result = run_render_job(shutil.which('ffmpeg'), job, progress=events.append)
        assert job.completion_metadata.get('packet_export'), [e for e in events if e.get('notice')]
        assert hashes(result) == hashes(sample)
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_explicit_copy_never_moves_a_cut(sample, tmp_path):
    output = tmp_path/'trim.mp4'
    job = job_for(sample, output, [(sample, 200, 5500)], 'lossless')
    with pytest.raises(ValueError, match='IDR'):
        run_render_job(shutil.which('ffmpeg'), job)
    assert job.export_context['inward_range'] == (800, 4800, 800, -500)
    assert not output.exists()
    assert job.start_seconds == 0 and job.duration_seconds == 5.3
    job.start_seconds, job.duration_seconds = .8, 4
    result = run_render_job(shutil.which('ffmpeg'), job)
    assert hashes(result) == hashes(sample)[30:150]


def test_failure_and_fallback(sample, tmp_path, monkeypatch):
    from twobyteasr.exports import whole_remux
    def broken(ffmpeg, job, graph, target, *args, **kwargs):
        Path(target).write_bytes(b'bad')
        raise ValueError('unsafe packet')
    monkeypatch.setattr(whole_remux, 'try_whole', broken)
    job = job_for(sample, tmp_path/'fallback.mp4', [(sample, 0, 6400)])
    events = []
    result = run_render_job(shutil.which('ffmpeg'), job, progress=events.append)
    assert sum(bool(e.get('fallback')) and 'unsafe packet' in e.get('notice', '') for e in events) == 1
    assert len(hashes(result)) == 192
    assert not list(tmp_path.glob('*.partial.mp4'))
    job.output_path = str(sample)
    job.overwrite_existing = True
    with pytest.raises(ValueError, match='不能覆盖'):
        run_render_job(shutil.which('ffmpeg'), job)


def test_cut_movie_with_its_plain_srt(sample, tmp_path):
    import av
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue, StudioSpeaker
    from tests.test_srt_timeline_roundtrip import roundtrip
    app = QApplication.instance() or QApplication([])
    target = tmp_path/'movie.mp4'
    job = job_for(sample, target, [(sample, 200, 2500), (sample, 3200, 6400)])
    run_render_job(shutil.which('ffmpeg'), job)
    assert job.completion_metadata['packet_export']['strategy'] == 'SMART_RENDER'
    project = SubtitleProject(StudioMedia(str(target), duration_ms=5500, width=320, height=180),
                              speakers=[StudioSpeaker('s', '甲')], render_settings={'_cue_domain': 'timeline'})
    project.cues = [StudioCue(str(i), i, i+100, str(i), speaker_id='s') for i in (800, 1800, 3100, 4100, 5100)]
    with av.open(str(target)) as mux:
        stamps = {round(frame.time*1000) for frame in mux.decode(video=0)}
    assert all(start in stamps and end in stamps for start, end, _ in roundtrip(project, tmp_path))
    app.processEvents()


@pytest.mark.parametrize('change', ['burn', 'gain', 'scale', 'codec', 'muted', 'effect', 'offgrid'])
def test_plan_guards(sample, tmp_path, change):
    from twobyteasr.exports.precise_export import analyze
    job = job_for(sample, tmp_path/'guard.mp4', [(sample, 0, 6400)])
    graph = job.video_graph
    if change == 'burn':
        job.ass_path = 'captions.ass'
    elif change == 'gain':
        graph['audio_mix'][0]['gain_db'] = -3
    elif change == 'scale':
        job.settings.width, job.settings.height = 640, 360
    elif change == 'codec':
        job.settings.codec = 'hevc'
    elif change == 'muted':
        job.settings.audio_codec = 'none'
    elif change == 'effect':
        graph['video_tracks'][0]['clips'][0]['transform'] = dict(position_x=.3)
    elif change == 'offgrid':
        job.duration_seconds = 6.367
    def plan():
        return analyze(shutil.which('ffmpeg'), job, graph, lambda: False)
    if change == 'offgrid':
        assert plan().parts[0][2] == 191/30     # 6.367 s is the end of picture 191, no 192nd is begun
    elif change in ('gain', 'muted'):
        assert plan().audio == ('mix' if change == 'gain' else 'none')
    else:
        with pytest.raises(ValueError):
            plan()


def test_plan_honors_explicit_full_and_missing_tracks(sample, tmp_path):
    from twobyteasr.exports.precise_export import inspect_plan
    job = job_for(sample, tmp_path/'output.mp4', [(sample, 0, 6400)], 'full')
    assert inspect_plan(shutil.which('ffmpeg'), job, job.video_graph)['strategy'] == 'FULL_RENDER'
    job.export_context.update(delivery_mode='auto', preserve_audio_streams=True)
    job.video_graph['audio_mix'] = []
    with pytest.raises(ValueError, match='独立'):
        run_render_job(shutil.which('ffmpeg'), job)
    assert not Path(job.output_path).exists()
