"""The sound of one recording-file request, small enough to upload quickly.

2026-12-31: a 10 h 46 min recording went out as 1183 MB of WAV. As 64 kbps MP3 it is 296 MB and takes under a
minute to encode. MP3 has a trap: the encoder and decoder add 1105 samples of silence in front, and only a decoder
that reads the LAME header takes them away again; any other one would put every caption 69 ms late. Without that
header no decoder can take anything away, so leaving out the first 1105 samples lines the sound up in all of them.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

SAMPLE_RATE = 16000
MP3_BYTES_PER_SECOND = 8000
MP3_DELAY_SAMPLES = 1105
# Below this a WAV is under 4 MB: nothing to gain.
SHORTEST_SECONDS = 120
BLOCK = SAMPLE_RATE * 60


def encoder():
    """The bundled ffmpeg, or one on PATH, or nothing."""
    from shutil import which
    from ..system.platform_media import ffmpeg_tool
    tool = ffmpeg_tool()
    return str(tool) if tool.is_file() else which('ffmpeg')


def upload_bytes(samples, *, compressed):
    """About how large the upload of this many samples is."""
    if compressed and samples >= SHORTEST_SECONDS * SAMPLE_RATE:
        return samples * MP3_BYTES_PER_SECOND // SAMPLE_RATE + 4096
    return samples * 2 + 44


def _pcm16(block):
    import numpy as np
    return np.rint(np.clip(np.asarray(block), -1., 1.) * 32767.).astype('<i2', copy=False).tobytes()


def mp3(audio, *, check=lambda: None):
    """``audio`` as MP3 whose decoded clock is the recording's own, or None when it cannot be made."""
    from ..system.processes import popen_hidden_subprocess
    binary = encoder()
    if not binary or len(audio) < SHORTEST_SECONDS * SAMPLE_RATE:
        return None
    with tempfile.TemporaryDirectory(prefix='2byte-upload-') as folder:
        target = Path(folder) / 'sound.mp3'
        try:
            process = popen_hidden_subprocess(
                [binary, '-nostdin', '-v', 'error', '-f', 's16le', '-ar', str(SAMPLE_RATE), '-ac', '1', '-i', 'pipe:0',
                 '-c:a', 'libmp3lame', '-b:a', '64k', '-compression_level', '7', '-write_xing', '0', str(target)],
                purpose='compress sound for upload', stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
        except OSError:
            return None
        try:
            for start in range(MP3_DELAY_SAMPLES, len(audio), BLOCK):
                check()
                process.stdin.write(_pcm16(audio[start:start + BLOCK]))
            process.stdin.close()
            code = process.wait(timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            return None  # The encoder went away: the WAV still works.
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if not process.stdin.closed:
                try:
                    process.stdin.close()
                except OSError:
                    pass
        if code or not target.is_file():
            return None
        data = target.read_bytes()
        # A cut-short file would be paid for and miss the end of the recording.
        return data if len(data) >= (len(audio) / SAMPLE_RATE - 1) * MP3_BYTES_PER_SECOND else None


def prepare(audio, *, check=lambda: None):
    """(bytes, file extension) to upload: MP3, or WAV for a short sound or when there is no encoder."""
    import time
    from ..recognition.asr import _pcm16_wav_bytes
    started = time.perf_counter()
    data = mp3(audio, check=check)
    if data is None:
        return _pcm16_wav_bytes(audio), 'wav'
    print(f'   [压缩上传] WAV {len(audio) * 2 / 1048576:.1f} MB → MP3 {len(data) / 1048576:.1f} MB'
          f'（{time.perf_counter() - started:.1f}s）', flush=True)
    return data, 'mp3'
