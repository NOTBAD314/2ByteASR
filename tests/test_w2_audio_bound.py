"""Only the requested audio selection may reach the muxer."""
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.exports.audio_export import compile_audio_mix
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


@pytest.mark.parametrize('rate, duration, length', [(48000, 1., 48000), (44100, .83, 36603),
                                                   (48000, 1.00007290, 48004)])
def test_final_pad_is_finite_even_without_a_consumer_trim(tmp_path, rate, duration, length):
    tool = ffmpeg_tool()
    if not tool.is_file():
        pytest.skip('requires FFmpeg')
    wav = tmp_path/'short.wav'
    run_hidden_subprocess([str(tool), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
        f'sine=sample_rate={rate}:duration=0.125', '-c:a', 'pcm_s16le', str(wav)],
        purpose='W2 bounded pad fixture', timeout=10, check=True, capture_output=True)
    job = SimpleNamespace(start_seconds=0., duration_seconds=duration, export_context={})
    tracks = [dict(timeline_in_ms=0, timeline_out_ms=125, source_path=str(wav),
                   source_in_ms=0, gain_db=0, playback_rate=1)]
    inputs, filters, label = compile_audio_mix(tool, job, tracks, input_offset=0, sample_rate=rate,
                                               audio_only=True, audio_verified=True)
    graph = ';'.join(filters)
    assert ',apad,' not in graph and 'apad=whole_len=' in filters[-1]
    # No output -t or -shortest. A bounded pad must terminate by itself.
    for f in (graph, graph.replace(f',atrim=duration={duration:.6f}', '')):
        result = run_hidden_subprocess([str(tool), '-v', 'error', '-nostdin', *inputs,
            '-filter_complex', f, '-map', label, '-ac', '1', '-f', 's16le', '-'],
            purpose='W2 exact sample count', timeout=8, check=True, capture_output=True)
        samples = np.frombuffer(result.stdout, '<i2')
        assert len(samples) == length
        assert np.max(np.abs(samples[:rate//10])) > 500
        assert not np.count_nonzero(samples[rate//2:])
