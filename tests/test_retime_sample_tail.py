"""The last output sample is exclusive on the 48 kHz mix clock, also after NTSC edits."""
from fractions import Fraction
from types import SimpleNamespace
import shutil
import subprocess
import wave

import numpy as np
import pytest

from twobyteasr.exports.audio_export import compile_audio_mix


@pytest.mark.parametrize('speed,ms', [(1.5,4004),(.75,8008),(1.,6006),(8.,751),(2.,3003)])
def test_ntsc_mix_does_not_leak_one_extra_pcm_frame(speed, ms, tmp_path):
    src = tmp_path / 'source.wav'
    frames = round(Fraction(6006 * 48000, 1000))
    tone = .2 * np.sin(np.arange(frames) * (2 * np.pi * 440 / 48000))
    with wave.open(str(src), 'wb') as out:
        out.setparams((2, 2, 48000, 0, 'NONE', ''))
        out.writeframes(np.repeat(np.round(tone * 32767).astype('<i2'), 2).tobytes())
    row = dict(source_path=str(src), source_in_ms=0, source_out_ms=6006, timeline_in_ms=0,
               timeline_out_ms=ms, playback_rate=speed, stream_index=0, gain_db=0.)
    settings = SimpleNamespace(start_seconds=0, duration_seconds=ms/1000, export_context={})
    ffmpeg = shutil.which('ffmpeg')
    assert ffmpeg
    args, filters, label = compile_audio_mix(ffmpeg, settings, [row], audio_only=True, audio_verified=True, input_offset=0)
    pcm = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-threads', '1', *args,
                          '-filter_complex_threads', '1', '-filter_complex', ';'.join(filters),
                          '-map', label, '-ar', '48000', '-ac', '2', '-f', 's16le', '-'],
                         check=True, capture_output=True, timeout=12,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
    assert len(pcm) == ms * 48 * 4
    assert max(np.frombuffer(pcm, '<i2')) > 1000
