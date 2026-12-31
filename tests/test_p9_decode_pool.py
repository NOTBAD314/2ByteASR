"""The shared reader gets one existing decoder budget and honors explicit settings."""
from types import SimpleNamespace

import pytest

from twobyteasr.exports import static_caption_fallback as fallback
from twobyteasr.exports.export_filtergraph import _shared_decode_options


@pytest.mark.parametrize("cores,workers,backend,threads,acceleration", [
    (16, 1, None, 8, []),
    (16, 2, None, 4, []),
    (16, 4, None, 2, ["-hwaccel", "auto"]),
    (6, 1, None, 3, ["-hwaccel", "auto"]),
    (16, 1, "cuda", 8, ["-hwaccel", "cuda"]),
    (16, 1, "auto", 8, ["-hwaccel", "auto"]),
    (16, 1, "software", 8, []),
])
def test_shared_decode_options(monkeypatch, cores, workers, backend, threads, acceleration):
    monkeypatch.setattr(fallback, "physical_cores", lambda: cores)
    job = SimpleNamespace(settings=SimpleNamespace(encoder="h264_nvenc"),
                          composition_resolved=False,
                          export_context={"decode_backend": backend} if backend else {})
    assert _shared_decode_options(job, workers) == ["-threads", str(threads), *acceleration]
    assert job.settings.encoder == "h264_nvenc"
