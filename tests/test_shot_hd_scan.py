"""Exercise the same H.264 frame-threaded path as a 1080p recording."""
import av
import numpy as np
import pytest

from twobyteasr.media import shot_detection


def test_hd_shot_events_and_abort(tmp_path):
    path = tmp_path / "1080.mp4"
    if "libx264" not in av.codecs_available:
        pytest.skip("Fixture requires an H.264 encoder")
    red, blue, black, white = (215, 55, 25), (23, 110, 220), (0, 0, 0), (255, 255, 255)
    with av.open(str(path), "w") as output:
        stream = output.add_stream("libx264", rate=60)
        stream.width, stream.height, stream.pix_fmt = 1920, 1080, "yuv420p"
        stream.options = {"preset": "veryfast"}
        for color, count in ((red, 12), (blue, 12), (white, 1), (blue, 11), (black, 6), (red, 18)):
            pixels = np.full((1080, 1920, 3), color, dtype=np.uint8)
            for _ in range(count):
                output.mux(stream.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")))
        output.mux(stream.encode(None))
    cache = tmp_path / "cache"
    polls = iter(range(1000))
    with pytest.raises(InterruptedError):
        shot_detection.scan_source(path, cancelled=lambda: next(polls) > 30, cache_root=cache)
    assert not list(cache.rglob("*.pts"))
    result = shot_detection.scan_source(path, cache_root=cache)
    assert result.pts_ms == tuple(round(i * 1000 / 60) for i in range(61))
    assert [(event.kind, event.start_ms, event.frame_count) for event in result.events] == [
        ("cut", 200, 1), ("flash", 400, 1), ("black", 600, 6)]
    assert shot_detection.scan_source(path, cache_root=cache).cache_hit


def test_deep_decode_queue_has_resource_limits(monkeypatch):
    import psutil
    from types import SimpleNamespace
    from twobyteasr.media.shot_detection import _decode_threads

    monkeypatch.setattr("os.cpu_count", lambda: 32)
    memory = SimpleNamespace(available=8 * 1024**3)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: memory)
    codec = SimpleNamespace(name="h264", pix_fmt="yuv420p")
    stream = SimpleNamespace(width=1920, height=1080, frames=7202, codec_context=codec)
    assert _decode_threads(stream) == 64
    memory.available = 1024**3
    assert _decode_threads(stream) == 28
    memory.available = 8 * 1024**3
    stream.width, stream.height = 3840, 2160
    assert _decode_threads(stream) == 7
    stream.width, stream.height, stream.frames = 1920, 1080, 90
    assert _decode_threads(stream) == 28
    stream.frames, stream.duration, stream.time_base = 0, 48000, 1 / 60
    assert _decode_threads(stream) == 64
