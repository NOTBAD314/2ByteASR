"""Production segment, packet join and diagnostic journal on real synthetic MP4 media."""
from fractions import Fraction
import json
from pathlib import Path

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_w2_cuda_intervals import card, ffmpeg, mixed_speed
from twobyteasr.exports.effect_stream import prepared_effect_job
from twobyteasr.exports.studio_render import run_render_job, RenderJob, RenderSettings
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoClip
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract
from twobyteasr.timeline.studio_transitions import set_transition


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def pictures(path):
    with av.open(str(path)) as film:
        frames = [(frame.pts*frame.time_base, frame.to_ndarray()) for frame in film.decode(video=0)]
    with av.open(str(path)) as film:
        audio = [(frame.pts*frame.time_base, frame.to_ndarray().tobytes()) for frame in film.decode(audio=0)]
    return frames, audio


@pytest.mark.parametrize('speed', [1, 2])
def test_push_and_retimed_neighbor_share_clock_and_single_audio_track(tmp_path, ffmpeg, card, speed, monkeypatch):
    source = tmp_path/'seam.mp4'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
        'testsrc2=size=640x360:rate=30:duration=6', '-f', 'lavfi', '-i',
        'sine=frequency=941:sample_rate=48000:duration=6', '-c:v', 'libx264', '-threads', '1',
        '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-ac', '2', '-b:a', '192k', str(source)],
        purpose='W2 untagged transition fixture', check=True, capture_output=True, timeout=25)
    project = SubtitleProject(StudioMedia(str(source), width=640, height=360, duration_ms=6000))
    project.validate()
    asset = project.media_pool[0]
    asset.video_metadata.update(has_video=True, fps=30.)
    asset.audio_metadata.update(has_audio=True, channels=2, sample_rate=48000)
    lane = project.video_tracks[0]
    lane.clips = [VideoClip('a', asset.asset_id, 500, 1500, 0, 1000),
                  VideoClip('b', asset.asset_id, 1700, 1700+speed*1000, 1000, 2000, playback_rate=speed),
                  VideoClip('c', asset.asset_id, 4200, 5200, 2000, 3000)]
    lane.locked = sequence_of(project).video_track_locked = False
    sync_linked_av_contract(project)
    set_transition(project, 'video', lane.id, 'a', 'b', duration_ms=400, look=dict(id='push', direction='left'))
    graph = capture_video_graph(project)
    settings = RenderSettings(encoder='h264_nvenc', preset='p4', quality_mode='cq', quality=14,
                              audio_codec='aac', width=640, height=360, fps=30.)

    def export(active):
        monkeypatch.setenv('TWOBYTEASR_TRANSITION_CUDA', str(active))
        target = tmp_path/f'export-{active}.mp4'
        job = RenderJob(str(source), '', str(target), settings, duration_seconds=3., video_graph=graph,
                        export_context=dict(delivery_mode='full', parallel_segments=2))
        with prepared_effect_job(ffmpeg, job, cancelled=None, progress=None, ranged=graph,
                                 resolve_clean=True, include_seam=True) as ready:
            assert ready.export_context['effect_stream']['spans'] == [(24, 36)]
            run_render_job(ffmpeg, ready)
        if active:
            info = job.completion_metadata['transition_intervals']
            assert info['standard'] == ([(24, 60)] if speed == 2 else [])
            manifest = Path(job.completion_metadata['diagnostics_path'])/'manifest.json'
            snapshot = json.loads(manifest.read_text('utf8'))
            assert '_sample_clocks' not in snapshot['effect_stream']
        return pictures(target)

    (reference, old_audio), (actual, audio) = export(0), export(1)
    assert old_audio and old_audio == audio
    assert [f[0] for f in actual] == [f[0] for f in reference] == [Fraction(i, 30) for i in range(90)]
    # A restarted lossy encoder changes rate allocation at each IDR. Double
    # exposure, an omitted transition or a colour shift is far larger.
    assert max(np.abs(a.astype('int16')-b).mean() for (_, a), (_, b) in zip(actual, reference)) < 1


def test_high_resolution_single_lane_is_not_divided_by_the_area_ratio(tmp_path, ffmpeg, card, monkeypatch):
    from twobyteasr.exports import transition_cuda, parallel_video_export
    job = mixed_speed(tmp_path, ffmpeg, Fraction(30), 'bt709', size=(2560, 1440), frames=4)
    job.export_context['parallel_segments'] = 1
    monkeypatch.setenv('TWOBYTEASR_TRANSITION_CUDA', '1')
    monkeypatch.setattr('twobyteasr.exports.lane_budget.settled', lambda *a: dict(
        free_vram_bytes=12*1024**3, gpu_percent=0, decoder_percent=0, encoder_percent=0))
    monkeypatch.setattr('psutil.virtual_memory', lambda: type('Memory', (), dict(available=16*1024**3))())
    seen = []
    def planned(binary, prepared, **kwargs):
        seen.append(prepared.export_context['parallel_decision']['segments'])
        return Path(prepared.output_path)
    monkeypatch.setattr(parallel_video_export, 'render_parallel_native', planned)
    assert transition_cuda.attempt(ffmpeg, job) and seen == [1]
