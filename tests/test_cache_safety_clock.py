"""Use the effective audio samples, including the decoder's pre-roll, as the oracle."""
from hashlib import sha256
import json
from pathlib import Path
import random
import wave

from twobyteasr.playback.audio_engine import build_audio_decode_command
from twobyteasr.playback.avsync import AVSyncMap, TimestampGap
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


def test_seek_with_gap_emits_the_right_sample_even_with_preroll(tmp_path):
    # Reproduce the long time coordinates without allocating a long recording.
    ffmpeg = ffmpeg_tool()
    gap = TimestampGap(5_902_550, 5_903_566, 1016, video=True, audio=True)
    mapping = AVSyncMap([gap])
    long = build_audio_decode_command(ffmpeg, "media.flv", source_ms=5_910_000, rate=1., av_sync_map=mapping)
    assert float(long[long.index("-ss") + 1]) == 5910.916
    assert "atrim=start=0.100000" in long[long.index("-af") + 1]
    path = tmp_path / "clock.wav"
    raw = random.Random(190278).randbytes(48000 * 6 * 2)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 48000, 0, "NONE", ""))
        stream.writeframes(raw)
    # Same 1.016 s jump. Compare the actual first sample, last sample, and every sample in between.
    short = AVSyncMap([TimestampGap(2000, 3016, 1016, video=True, audio=True)])
    rows = []
    for at, clock, expected in ((500, short, 500), (3000, short, 4016), (3000, None, 3000), (130, short, 130)):
        cmd = build_audio_decode_command(ffmpeg, path, source_ms=at, rate=1., av_sync_map=clock,
                                         sample_rate=48000, channels=1)
        pcm = run_hidden_subprocess(cmd, capture_output=True, timeout=12, check=True, purpose="sample clock readback").stdout
        reference = raw[expected * 48 * 2:]
        rows.append(dict(content_ms=at, mapped_ms=expected, first=expected*48, samples=len(pcm)//2,
                         command=cmd, output=sha256(pcm).hexdigest(), wanted=sha256(reference).hexdigest()))
        print("PCM", at, expected, expected*48, len(pcm)//2, pcm == reference, flush=True)
        matched = pcm == reference
        assert matched, rows[-1]
    (tmp_path / "clock.json").write_text(json.dumps(dict(long=long, seed=190278, cases=rows), indent=2), "utf8")


def test_unverified_legacy_is_preserved_and_real_remux_is_reused(tmp_path, monkeypatch):
    from twobyteasr.media.indexed_media import IndexedMediaCache
    source = tmp_path / "one.flv"
    run_hidden_subprocess([str(ffmpeg_tool()), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "testsrc2=s=160x90:r=30:d=1.5", "-f", "lavfi", "-i", "sine=f=670:sample_rate=48000:d=1.5",
        "-c:v", "libx264", "-threads", "1", "-c:a", "aac", str(source)],
        purpose="local FLV clock", capture_output=True, check=True, timeout=15)
    root = tmp_path / "seek"
    first = IndexedMediaCache(root)
    old = source.stat()
    legacy_key = sha256(f"seek-v1|{source}|{old.st_size}|{old.st_mtime_ns}".encode()).hexdigest()[:32]
    legacy = root / legacy_key
    legacy.mkdir(parents=True)
    (legacy / "indexed.mkv").write_bytes(b"legacy")
    (legacy / "ready.json").write_text("{}", "utf8")
    created = Path(first.wait_optimized(str(source), timeout=18))
    assert created != source and created.suffix == ".mp4"
    stamp = created.stat()
    second = IndexedMediaCache(root)
    calls = []
    def reject(*args, **kwargs):
        calls.append(True)
        raise AssertionError("valid copy should have been reused")
    monkeypatch.setattr(second, "_remux", reject)
    assert Path(second._resolve_blocking(str(source))) == created
    assert Path(second.wait_optimized(str(source), timeout=12)) == created
    import time
    deadline = time.monotonic() + 3
    while second._queue.unfinished_tasks and time.monotonic() < deadline:
        time.sleep(.01)
    assert second._queue.unfinished_tasks == 0
    assert not calls and str(source) not in second.errors
    assert created.stat().st_mtime_ns == stamp.st_mtime_ns
    assert (legacy / "indexed.mkv").read_bytes() == b"legacy"
    assert (legacy / "ready.json").read_text("utf8") == "{}"
