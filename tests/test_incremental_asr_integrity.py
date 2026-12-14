"""Regressions at the local decoder/recognizer hand-off."""
import errno
import json
from pathlib import Path
import shutil
import subprocess
import wave

import pytest
from twobyteasr.recognition import incremental_asr as inc


def pipeline(tmp_path, **options):
    source = tmp_path / "訪談 [A] #1 & '聲音'.wav"
    with wave.open(str(source), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(b"\x01\x01" * 16000)
    return inc.IncrementalASRPipeline(
        source, duration_ms=1000, backend="sensevoice", model_revision="fixture", settings={},
        ffmpeg_path=options.pop("ffmpeg_path", source), cache_root=tmp_path / "cache",
        recognize_chunk=options.pop("recognize_chunk", lambda *_: []), **options)


def ffmpeg():
    bundled = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
    exe = str(bundled) if bundled.is_file() else shutil.which("ffmpeg")
    if not exe:
        pytest.skip("FFmpeg unavailable")
    return exe


def test_chunk_does_not_borrow_time_from_the_next_chunk(tmp_path):
    job = pipeline(tmp_path)
    rows = job._normalize_rows(inc.ASRChunkSpec(0, 0, 45000), [
        dict(start=44.99, end=45.1, text="尾字")])
    assert (rows[0]["start_ms"], rows[0]["end_ms"]) == (44990, 45000)


def test_short_turn_at_seam_keeps_both_rows_positive_and_ordered():
    rows = [dict(start_ms=44990, end_ms=45000, text="嗯"),
            dict(start_ms=44995, end_ms=45015, text="好")]
    result, count = inc.split_chunk_overlaps(rows)
    assert count == 1 and [r["text"] for r in result] == ["嗯", "好"]
    assert 44990 < result[0]["end_ms"] == result[1]["start_ms"] < 45015
    assert rows[0]["end_ms"] == 45000


def test_short_row_with_valid_bounds_does_not_force_the_next_row_forward(tmp_path):
    rows = pipeline(tmp_path)._normalize_rows(inc.ASRChunkSpec(0, 0, 45000), [
        dict(start=2, end=2.01, text="嗯"), dict(start=2.01, end=3, text="好")])
    assert rows[0]["end_ms"] == rows[1]["start_ms"] == 2010


def test_seconds_fallback_also_keeps_dense_rows_positive():
    result, _ = inc.split_chunk_overlaps([
        dict(start=2.0, end=2.012, text="啊"), dict(start=2.007, end=2.015, text="哦")],
        keys=("start", "end"), margin=.02)
    assert 2.0 < result[0]["end"] == result[1]["start"] < 2.015


def test_nested_end_at_seam_never_turns_negative():
    result, count = inc.split_chunk_overlaps([
        dict(start_ms=44800, end_ms=45000, text="甲"),
        dict(start_ms=44500, end_ms=44700, text="乙"),
        dict(start_ms=45000, end_ms=46000, text="丙")])
    assert count and [row["text"] for row in result] == ["甲", "乙", "丙"]
    assert all(r["start_ms"] < r["end_ms"] for r in result)
    assert all(a["end_ms"] <= b["start_ms"] for a, b in zip(result, result[1:]))
    assert result[1]["end_ms"] <= 45000


def test_cancel_during_last_asr_response_saves_work_but_does_not_deliver(tmp_path):
    calls = []
    cancelled = False

    def recognize(path, spec):
        nonlocal cancelled
        calls.append(spec.index)
        cancelled = True
        return [dict(start=.1, end=.9, text="已完成")]

    events = []
    job = pipeline(tmp_path, recognize_chunk=recognize, cancelled=lambda: cancelled, event_sink=events.append)
    job._extract_chunk = lambda *_: None
    with pytest.raises(InterruptedError):
        job.run()
    assert not events
    cancelled = False
    assert [row["text"] for row in job.run()] == ["已完成"]
    assert calls == [0] and events[0].reused


def test_full_disk_on_manifest_publish_leaves_only_the_last_complete_manifest(tmp_path, monkeypatch):
    job = pipeline(tmp_path)
    job.root.mkdir(parents=True)
    first = inc.ASRChunkRecord(0, 0, 500, status="COMPLETE")
    job._save_manifest({0: first})
    original = job.manifest_path.read_bytes()
    replace = inc.os.replace

    def full(src, dst):
        if Path(dst) == job.manifest_path:
            raise OSError(errno.ENOSPC, "disk full")
        return replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(inc.os, "replace", full)
        with pytest.raises(OSError, match="disk full"):
            job._save_manifest({0: first, 1: inc.ASRChunkRecord(1, 500, 1000)})
    assert job.manifest_path.read_bytes() == original
    assert not list(job.root.glob("*.tmp"))
    job._save_manifest({0: first, 1: inc.ASRChunkRecord(1, 500, 1000)})
    assert len(json.loads(job.manifest_path.read_text("utf8"))["chunks"]) == 2


def test_cancel_reaps_the_actual_decoder_before_return(tmp_path, monkeypatch):
    job = pipeline(tmp_path, ffmpeg_path=ffmpeg(), cancelled=lambda: True)
    started = []
    launch = inc.popen_hidden_subprocess

    def capture(cmd, **kwargs):
        proc = launch(cmd, **kwargs)
        started.append(proc)
        return proc

    monkeypatch.setattr(inc, "popen_hidden_subprocess", capture)
    try:
        with pytest.raises(InterruptedError):
            job._extract_chunk(inc.ASRChunkSpec(0, 0, 1000), tmp_path / "piece.wav")
        assert all(p.returncode is not None for p in started)
        assert not list(tmp_path.glob("*piece*.wav"))
    finally:
        for proc in started:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)


def test_late_stream_silence_does_not_push_sound_into_the_next_piece(tmp_path):
    exe = ffmpeg()
    job = pipeline(tmp_path, ffmpeg_path=exe, audio_stream=dict(ordinal=1, offset_ms=2000, lead_ms=0))
    media = tmp_path / "雙軌 [A] #1 & '例'.mkv"
    subprocess.run([exe, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:d=8",
                    "-itsoffset", "2", "-f", "lavfi", "-i", "sine=frequency=1234:sample_rate=16000:duration=6",
                    "-map", "0:a", "-map", "1:a", "-c:a", "pcm_s16le", str(media)], timeout=10, check=True)
    job.source = media
    target = tmp_path / "late.wav"
    job._extract_chunk(inc.ASRChunkSpec(0, 0, 5000), target)
    with wave.open(str(target)) as stream:
        assert stream.getnframes() == 5 * 16000
        assert not any(stream.readframes(2 * 16000))
        assert any(stream.readframes(16000))
