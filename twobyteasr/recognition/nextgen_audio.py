"""Read the actual edit mix in timeline time, through the primary ASR renderer."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import wave

import numpy as np

from .nextgen_delivery import enabled
from .recognition_input import capture_recognition_snapshot, prepare_recognition_input
from .service import CancellationToken


@contextmanager
def timeline_audio(project, *, token=None, ffmpeg=None):
    """Yield a seekable mono PCM16 WAV reader. Neither the source nor the project is touched."""
    if not enabled():
        raise RuntimeError("next-generation ASR is disabled")
    from ..system.platform_media import ffmpeg_tool

    token = token or CancellationToken()
    token.raise_if_cancelled()
    snapshot = capture_recognition_snapshot(project)
    with TemporaryDirectory(prefix="nextgen-mix-") as root:
        path = prepare_recognition_input(snapshot, root, ffmpeg or ffmpeg_tool(), token=token)
        with wave.open(path, "rb") as reader:
            if (reader.getnchannels(), reader.getframerate(), reader.getsampwidth()) != (1, 16000, 2):
                raise ValueError("unexpected mix format")
            yield reader


def read_floats(reader, count):
    return np.frombuffer(reader.readframes(count), dtype="<i2").astype(np.float32) / 32768.


@contextmanager
def timeline_pcm(project, *, token=None, ffmpeg=None):
    """Disk-backed random access for the separation detector. No full-length Python copy."""
    token = token or CancellationToken()
    with TemporaryDirectory(prefix="nextgen-samples-") as root:
        path = Path(root) / "mix.f32"
        with timeline_audio(project, token=token, ffmpeg=ffmpeg) as reader, path.open("wb") as out:
            while reader.tell() < reader.getnframes():
                token.raise_if_cancelled()
                block = read_floats(reader, 16000 * 20)
                if not len(block):
                    raise EOFError("short timeline mix")
                out.write(block.tobytes())
        signal = np.memmap(path, dtype="<f4", mode="r")
        try:
            yield signal
        finally:
            signal._mmap.close()
