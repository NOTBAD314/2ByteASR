"""The fitted export command sees stretched PCM, never a second tempo filter."""
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from tests.test_transport_delivery import sample_files
from twobyteasr.exports.audio_export import compile_audio_mix
from twobyteasr.exports.command_budget import fitted_command
from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.playback.audio_engine import studio_ffmpeg_path
from twobyteasr.system.processes import run_hidden_subprocess


def render_pcm(job, layers, cancelled=None):
    ffmpeg = studio_ffmpeg_path()
    def build(staged):
        inputs, filters, tag = compile_audio_mix(ffmpeg, job, staged, input_offset=0,
                                               audio_verified=True, audio_only=True)
        return [str(ffmpeg), '-nostdin','-loglevel','error',*inputs,'-filter_complex_threads','1',
                '-filter_complex',';'.join(filters),'-map',tag,'-f','f32le','pipe:1']
    before = deepcopy(layers)
    with fitted_command(ffmpeg, job, build, layers, cancelled=cancelled) as command:
        result = run_hidden_subprocess(command,purpose='isolated test mix',check=True,
                                       capture_output=True,timeout=20)
        assert layers == before
        files = [Path(command[i+1]) for i,v in enumerate(command) if v == '-i']
        assert all(f.exists() for f in files)
        assert not any('atempo=' in item or 'rubberband=' in item for item in command)
    assert all(not p.exists() for p in files if p.name.startswith('tempo-'))
    return np.frombuffer(result.stdout,'<f4').reshape(-1,2)


@pytest.mark.parametrize('speed',[.25,.5,1.,1.25,2.,4.,8.])
def test_original_attack_strength_in_a_real_encoded_mix(tmp_path, speed):
    row, = sample_files(tmp_path,streams=1)
    row.update(playback_rate=speed,timeline_out_ms=round(2400/speed),clip_id='first',track_id='A1')
    job = RenderJob(row['source_path'],'',str(tmp_path/'mix.mp4'),duration_seconds=2.4/speed)
    mix = render_pcm(job, [row])
    assert len(mix)==round(115200/speed)
    for mark in (173,470,798,1221,1704,2125):
        center = mark*48/speed
        radius = int(min(2500,4000/speed))
        lo,hi = round(center)-radius,round(center)+radius
        energy = mix[lo:hi,0].astype(float)**2
        assert energy.sum()*speed>1.5
        assert abs(np.arange(lo,hi)@energy/energy.sum()-center)<96


def test_cancel_before_audio_processing_does_not_create_a_file(tmp_path):
    row, = sample_files(tmp_path,streams=1)
    row.update(playback_rate=2.,timeline_out_ms=1200)
    job = RenderJob(row['source_path'],'',str(tmp_path/'mix.mp4'),duration_seconds=1.2)
    with pytest.raises(InterruptedError):
        render_pcm(job,[row],cancelled=lambda:True)
    assert not list(tmp_path.glob('.export-audio-*'))


def test_cross_polarity_mix_in_selected_range(tmp_path):
    a, _, b = sample_files(tmp_path)
    for layer in (a,b):
        layer.update(playback_rate=2.,timeline_out_ms=1200,gain_db=-3.)
    job = RenderJob(a['source_path'],'',str(tmp_path/'mixed.mp4'),duration_seconds=.63,start_seconds=.246)
    pcm = render_pcm(job,[a,b])
    assert len(pcm)==30240 and abs(pcm).max()<1e-6

def test_short_range_does_not_stage_a_whole_clip_or_change_gain(tmp_path):
    from twobyteasr.exports.tempo_delivery import prepared_mix
    rows = sample_files(tmp_path)
    row = dict(rows[0], playback_rate=1.25, timeline_in_ms=400, timeline_out_ms=2320,
               gain_db=-6., project_gain_db=-4.)
    job = RenderJob(row['source_path'],'',str(tmp_path/'mix.mp4'),duration_seconds=.21,start_seconds=1.027)
    with prepared_mix(studio_ffmpeg_path(),job,[row]) as mixed:
        take, = mixed
        assert take['gain_db']==-6. and take['project_gain_db']==-4.
        assert take['source_in_ms']==0 and 450 <= take['source_out_ms'] <=451
        assert take['timeline_in_ms']==907 and take['timeline_out_ms'] in (1357,1358)
        assert take['playback_rate']==1.
    pcm = render_pcm(job,[row])
    assert len(pcm)==10080
    e = pcm[:,0].astype(float)**2
    assert abs(np.arange(len(e))@e/e.sum()/48 - (400 + 1221/1.25 - 1027)) > 10  # later attack outside
    # The 798 ms attack lands at 11.4 ms in the selected range.
    assert abs(np.arange(len(e))@e/e.sum()/48 - (400 + 798/1.25 - 1027)) < 2.
