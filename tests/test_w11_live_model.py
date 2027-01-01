"""Optional CPU smoke. Real recording window, real local ASR, no user media or cloud."""
from dataclasses import asdict
from pathlib import Path
from queue import Queue
from threading import Thread
import os
import shutil
import subprocess
import time
import wave

import pytest


@pytest.mark.skipif(not os.getenv("TWOBYTEASR_W11_MODEL_ROOT"), reason="requires local SenseVoiceSmall")
def test_local_model_keeps_one_session_for_a_growing_recording(tmp_path, monkeypatch):
    from twobyteasr.app.live_ingest_ui import Recording, _Run
    from twobyteasr.recognition.live_ingest import LiveSettings, Phase
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.recognition import asr
    models = Path(os.environ["TWOBYTEASR_W11_MODEL_ROOT"]).resolve()
    for key, value in {
        "TWOBYTEASR_ASR_NEXTGEN": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "CUDA_VISIBLE_DEVICES": "", "MODELSCOPE_CACHE": str(tmp_path / "model-cache"),
        "2BYTEASR_SENSEVOICE_DIR": str(models / "SenseVoiceSmall"),
    }.items():
        monkeypatch.setenv(key, value)
    original, source = tmp_path / "source.mkv", tmp_path / "OBS.mkv"
    pcm = bytearray()
    for language in ("zh", "en"):
        with wave.open(str(Path(__file__).parents[1] / "assets" / "diagnostics" / f"speech_{language}.wav")) as wav:
            assert wav.getframerate() == 16000 and wav.getnchannels() == 1
            pcm.extend(wav.readframes(48000))
    subprocess.run([shutil.which("ffmpeg"), "-loglevel", "error", "-f", "s16le", "-ar", "16000",
                    "-ac", "1", "-i", "-", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=6",
                    "-c:v", "libx264", "-g", "25", "-threads", "1", "-c:a", "pcm_s16le", str(original)],
                   check=True, input=bytes(pcm), timeout=25)
    raw = original.read_bytes()
    edge = int(.65 * len(raw))
    run, messages = _Run(), Queue()
    capture = Recording(source, tmp_path / "out", "sensevoice",
                        asdict(LiveSettings(window_s=3, holdback_s=.2, silence_search_s=0)))
    thread = Thread(target=run.poll, args=(capture, messages, False), daemon=True)
    begin = time.monotonic()
    try:
        with source.open("wb", buffering=0) as writer:
            writer.write(raw[:edge])
            thread.start()
            event, first = messages.get(timeout=90)
            first_time = time.monotonic() - begin
            assert event == "progress" and first.chunks == 1, first
            assert "你好" in first.last_text and not first.project
            writer.write(raw[edge:])
        closed = time.monotonic()
        run.finish.set()
        run.wake.set()
        while True:
            event, done = messages.get(timeout=60)
            if event == "done":
                break
        elapsed = time.monotonic() - closed
        assert done.phase == Phase.COMPLETE and done.chunks == 2, done
        project = load_project(done.project)
        assert "speech recognition" in project.cues[1].text.lower()
        assert project.cues[0].end_ms == project.cues[1].start_ms == 3000
        session = asr.local_asr_session_state()
        assert not session["enabled"]
        assert session["cold_loads"]["sensevoice"] == session["warm_reuses"]["sensevoice"] == 1
        print("live CPU first", round(first_time, 3), "after close", round(elapsed, 3),
              [cue.text for cue in project.cues])
    finally:
        run.stop.set()
        run.wake.set()
        if run.token:
            run.token.cancel()
        thread.join(10)
        assert not thread.is_alive()
