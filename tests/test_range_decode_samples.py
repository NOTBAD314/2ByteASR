import subprocess
import wave

import pytest

from twobyteasr.exports.audio_export import MIX_SAMPLE_RATE, compile_audio_mix
from twobyteasr.recognition.recognition_input import _clip_sample_count_ok


@pytest.mark.parametrize('ms, samples, rate, accepted', [
    (405047, 19441552, 48000, True),  # kejiep13_1080.json, 14.67 ms short
    (405047, 19442256 - 24000, 48000, False),
    (1000, 43439, 44100, True), (1000, 22050, 44100, False),
    (20, 1, 48000, False), (405047, 0, 48000, False),
])
def test_measured_clip(ms, samples, rate, accepted):
    assert _clip_sample_count_ok(samples, ms, rate) is accepted


def test_aac_44100_is_measured_after_resampling(tmp_path):
    from pathlib import Path
    from types import SimpleNamespace
    from twobyteasr.system.platform_media import executable_name
    ffmpeg = Path(__file__).resolve().parents[1]/'tools/ffmpeg/bin'/executable_name('ffmpeg')
    aac = tmp_path/'source.m4a'
    subprocess.run([str(ffmpeg), '-loglevel','error','-f','lavfi','-i','sine=sample_rate=44100:duration=2',
                    '-c:a','aac',str(aac)], check=True, timeout=10)
    clip = dict(source_path=str(aac), source_in_ms=300, timeline_in_ms=0, timeline_out_ms=1000,
                gain_db=0, playback_rate=1)
    job = SimpleNamespace(start_seconds=0, duration_seconds=1, video_graph={})
    args, filters, label = compile_audio_mix(str(ffmpeg), job, [clip], input_offset=0,
                                              audio_only=True, audio_verified=True, measure_clips=True)
    graph = ';'.join(filters)
    assert graph.index(f'aresample={MIX_SAMPLE_RATE}') < graph.index('astats@asrclip0')
    target = tmp_path/'mix.wav'
    proc = subprocess.run([str(ffmpeg),*args,'-filter_complex',graph,'-map',label,'-ar','16000',
                           '-ac','1',str(target)], capture_output=True, timeout=10, check=True)
    import re
    count = int(re.search(rb'astats@asrclip0[^\n]+Number of samples: (\d+)', proc.stderr)[1])
    assert _clip_sample_count_ok(count,1000,MIX_SAMPLE_RATE) and count > 44100
    with wave.open(str(target)) as wav:
        assert wav.getframerate() == wav.getnframes() == 16000


def _bundled_ffmpeg():
    from pathlib import Path
    from twobyteasr.system.platform_media import executable_name
    here = Path(__file__).resolve()
    for parent in (here.parents[1], here.parents[3]):
        candidate = parent / 'tools/ffmpeg/bin' / executable_name('ffmpeg')
        if candidate.is_file():
            return candidate
    return here.parents[1] / 'tools/ffmpeg/bin' / executable_name('ffmpeg')


def test_mp4_pts_gap_and_shorter_audio_tail_prepare_cleanly(tmp_path):
    """Live-recording MP4 with internal audio PTS gap and audio ending slightly
    before video must pad the gap with silence (no A/V drift) and pass validation."""
    import numpy as np
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
    from twobyteasr.recognition.recognition_input import (
        capture_recognition_snapshot, prepare_recognition_input,
    )
    ffmpeg = _bundled_ffmpeg()
    # Create an MP4 with 3.0s video, and audio that has tone at [0..1s], a 0.6s PTS gap,
    # then tone at [1.6..2.6s] — total audio ends 400ms before video, and has a 600ms PTS gap.
    gap_only_mp4 = tmp_path / 'pts_gap.mp4'
    subprocess.run([
        str(ffmpeg), '-loglevel', 'error', '-y',
        '-f', 'lavfi', '-i', 'color=c=black:s=160x90:r=25:d=3.0',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=2.0',
        '-filter_complex',
        "[1:a]asetpts='if(gte(T,1.0),PTS+0.6/TB,PTS)'[agap]",
        '-map', '0:v', '-map', '[agap]',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '128k',
        '-fps_mode', 'cfr',
        str(gap_only_mp4),
    ], check=True, timeout=20)
    project = SubtitleProject(media=StudioMedia(path=str(gap_only_mp4), duration_ms=3000, width=160, height=90))
    project.validate()
    snapshot = capture_recognition_snapshot(project)
    wav_path = prepare_recognition_input(snapshot, tmp_path / 'cache', ffmpeg)
    with wave.open(wav_path, 'rb') as wav:
        assert wav.getframerate() == 16000
        assert wav.getnframes() == 48000
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float32) / 32768.0
    # Tone present in [0.1..0.9s], silence in the [1.1..1.5s] gap, tone back in [1.7..2.5s].
    assert np.sqrt(np.mean(pcm[1600:14400] ** 2)) > 0.05
    assert np.sqrt(np.mean(pcm[17600:24000] ** 2)) < 0.01
    assert np.sqrt(np.mean(pcm[27200:40000] ** 2)) > 0.05
