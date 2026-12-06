import gc
from types import SimpleNamespace

import numpy as np
import pytest

import moss_firered_pipeline as pipeline
from moss_worker import read_task_pcm
from twobyteasr.recognition.time_window_index import TimeWindowIndex


def test_closed_intervals_preserve_input_order_and_long_overlaps():
    rows = [dict(start=i, end=i + 1) for i in reversed(range(200))]
    rows.append(dict(start=0, end=199))
    idx = TimeWindowIndex(rows)
    for start, end in [(9, 9), (5.01, 70.1), (197.5, 198), (0, 199)]:
        assert list(idx.candidates(start, end)) == [r for r in rows if r["end"] >= start and r["start"] <= end]


def test_moss_reuses_only_contiguous_readonly_npy(tmp_path):
    samples = np.arange(400, dtype="float32")
    path = tmp_path / "shared.npy"
    np.save(path, samples)
    mapped = np.load(path, mmap_mode="r")
    legacy = SimpleNamespace(AUDIO_SAMPLE_RATE=16000)
    for view, reuse in [(mapped, True), (mapped[37:125], True), (mapped[::2], False), (samples, False)]:
        job, = pipeline._chunk_moss_audio(view, tmp_path, legacy)
        assert (str(path) == job["audio"]) == reuse
        pcm = read_task_pcm(job["audio"], job["sample_offset"], job["sample_count"])
        assert not pcm.flags.writeable
        np.testing.assert_array_equal(pcm, view)
        del pcm
    with pytest.raises(ValueError):
        read_task_pcm(path, 399, 8)
    del mapped, view
    gc.collect()
    path.unlink()
