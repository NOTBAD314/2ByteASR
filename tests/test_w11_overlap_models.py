"""Opt-in local CPU round trip; specify TWOBYTEASR_W11_MODEL_ROOT to run."""
import os
from pathlib import Path
import sys
import time
import wave

import numpy as np
import pytest


@pytest.mark.skipif(not os.getenv("TWOBYTEASR_W11_MODEL_ROOT"), reason="requires three local model directories")
def test_local_speech_models(tmp_path, monkeypatch):
    from twobyteasr.recognition import asr
    from twobyteasr.recognition.overlap_separation import Activity, PrimaryASR, SepFormer, resolve_episode
    from twobyteasr.recognition.speaker_vault import EcapaEmbedder

    models = Path(os.environ["TWOBYTEASR_W11_MODEL_ROOT"]).resolve()
    tree = Path(__file__).resolve().parents[1]
    assert (models / "SenseVoiceSmall" / "configuration.json").is_file()
    for key, value in {
        "TWOBYTEASR_ASR_NEXTGEN": "1",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "CUDA_VISIBLE_DEVICES": "",
        "MODELSCOPE_CACHE": str(tmp_path / "model-cache"),
        "2BYTEASR_SENSEVOICE_DIR": str(models / "SenseVoiceSmall"),
    }.items():
        monkeypatch.setenv(key, value)

    def sample(language):
        path = tree / "assets" / "diagnostics" / f"speech_{language}.wav"
        with wave.open(str(path), "rb") as f:
            assert f.getframerate() == 16000 and f.getnchannels() == 1
            pcm = np.frombuffer(f.readframes(48000), "<i2").astype("float32")
        return pcm / pcm.std() * .05

    zh, en = sample("zh"), sample("en")
    audio = np.concatenate([zh, en, zh + en])
    timeline = [Activity(0, 3, "A"), Activity(3, 6, "B"), Activity(6, 9, "A"), Activity(6, 9, "B")]
    ecapa = EcapaEmbedder(sys.executable, str(tree / "speaker_embed_worker.py"),
                          str(models / "spkrec-ecapa-voxceleb"))
    worker = SepFormer(sys.executable, models / "sepformer-whamr16k", embedder=ecapa)
    asr.begin_local_asr_session()
    start = time.perf_counter()
    try:
        episode = resolve_episode(audio, 16000, [], activities=timeline, backend=worker,
                                  transcribe=PrimaryASR("sensevoice"), evidence_dir=tmp_path / "evidence")
    finally:
        asr.end_local_asr_session(force=True)
    duration = time.perf_counter() - start
    record, = episode.evidence
    assert record.status == "merged", record.reason
    rows = {s.speaker: s for s in episode.segments}
    assert len(rows) == 2
    assert "你好" in rows["A"].text and "天气" in rows["A"].text
    assert "speech recognition" in rows["B"].text.casefold()
    assert all(s.start == 6. and s.end == 9. for s in rows.values())
    print("W11 CPU", round(duration, 3), record.speakers, [s.text for s in episode.segments])
