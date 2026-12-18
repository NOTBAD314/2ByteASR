"""2026-12-18: the timeline waveform, playback and export put each sound at the same source time.

Source time is the packet timestamp minus the container start (mpv, FFmpeg input seeks, the audio
endpoint and export). The waveform drew its first sample at the stream's absolute start: an MP3 25 ms
late, a transport stream 1.4 s late. A first audio stream that starts after its picture played and
exported early, and an input seek on an M4A started up to one AAC frame (23 ms) early.
"""
import json
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.playback import waveform_cache as wc

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = ROOT / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"
pytestmark = pytest.mark.skipif(not FFMPEG.is_file(), reason="bundled FFmpeg missing")
RATE = 48000


def _ff(*args):
    subprocess.run([str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


def _clicks(path, rate=44100, seconds=4):
    """An 8 ms 1 kHz burst at every whole second of audio content."""
    pcm = np.zeros(rate * seconds, dtype=np.float32)
    burst = int(rate * 0.008)
    tone = 0.8 * np.sin(2 * np.pi * 1000 * np.arange(burst) / rate)
    for second in range(1, seconds):
        pcm[second * rate:second * rate + burst] = tone
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes((pcm * 32767).astype("<i2").tobytes())
    return path


def _onsets_ms(pcm, rate):
    found, last = [], -10 ** 12
    for index in np.flatnonzero(np.abs(pcm) > 0.15):
        if index - last > rate // 2:
            found.append(index * 1000.0 / rate)
        last = index
    return found


def _waveform_clicks(media, tmp_path, mapping=None):
    """Source ms of each click as the timeline draws it: cache origin + the cache decode's own sample."""
    folder = wc.generate_waveform_cache(media, FFMPEG, cache_root=tmp_path / "wave", time_mapping=mapping)
    metadata = wc.WaveformCache(folder).metadata
    samples = []
    wc._decode_audio_buckets(Path(media), FFMPEG, window_samples=1, on_pairs=lambda pairs: samples.append(pairs[:, 1]))
    origin = metadata.sample_timeline_origin_ms
    return folder, metadata, [origin + value for value in _onsets_ms(np.concatenate(samples), wc.SAMPLE_RATE)]


def _played_clicks(media, source_ms, stream_start_ms=0.0):
    from twobyteasr.playback.audio_engine import build_audio_decode_command
    command = build_audio_decode_command(FFMPEG, media, source_ms=source_ms, rate=1.0, sample_rate=RATE, channels=2,
                                         source_out_ms=source_ms + 3000, stream_start_ms=stream_start_ms)
    raw = subprocess.run(command, capture_output=True, check=True).stdout
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32).reshape(-1, 2)[:, 0] / 32768.0
    return [source_ms + value for value in _onsets_ms(pcm, RATE)]


def _exported_clicks(clips):
    from twobyteasr.exports.audio_export import compile_audio_mix
    end = max(clip["timeline_out_ms"] for clip in clips) / 1000 + 0.3
    job = SimpleNamespace(start_seconds=0.0, duration_seconds=end, video_graph={"duration_ms": end * 1000}, export_context={})
    inputs, filters, label = compile_audio_mix(FFMPEG, job, clips, input_offset=0, audio_only=True, audio_verified=True)
    raw = subprocess.run([str(FFMPEG), "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters),
                          "-map", label, "-f", "s16le", "-ac", "2", "-ar", str(RATE), "pipe:1"], capture_output=True, check=True).stdout
    return _onsets_ms(np.frombuffer(raw, dtype="<i2").astype(np.float32).reshape(-1, 2)[:, 0] / 32768.0, RATE)


def _clip(media, source_in, source_out, timeline_in, stream_start_ms=0.0):
    return dict(source_path=str(media), timeline_in_ms=timeline_in, timeline_out_ms=timeline_in + source_out - source_in,
                source_in_ms=source_in, source_out_ms=source_out, playback_rate=1.0, gain_db=0.0, project_gain_db=0.0,
                stream_index=0, stream_start_ms=stream_start_ms, audio_envelopes=[])


def _first_after(times, at):
    return next(value for value in times if value >= at - 1.0)


@pytest.mark.parametrize("suffix,extra", [(".mp3", ["-c:a", "libmp3lame", "-b:a", "128k"]),
                                          (".ts", ["-c:a", "aac", "-b:a", "128k", "-f", "mpegts"])])
def test_waveform_origin_is_measured_from_the_container_start(tmp_path, suffix, extra):
    media = tmp_path / f"clicks{suffix}"
    _ff("-i", _clicks(tmp_path / "clicks.wav"), *extra, media)
    # The project's mapping keeps the stream's absolute start (25 ms for an MP3, 1.4 s for a TS).
    _, metadata, drawn = _waveform_clicks(media, tmp_path, {"sample_timeline_origin_ms": 1400.0, "audio_start_ms": 1400.0})
    assert metadata.origin_basis == wc.ORIGIN_BASIS
    assert metadata.sample_timeline_origin_ms == pytest.approx(0.0, abs=0.5)
    heard = _played_clicks(media, 1500)
    assert _first_after(drawn, heard[0]) == pytest.approx(heard[0], abs=2.0)
    exported = _exported_clicks([_clip(media, 1300, 3500, 500)])
    assert exported[0] == pytest.approx(500 + _first_after(drawn, 1300) - 1300, abs=2.0)


def test_an_older_cache_gets_its_origin_corrected_without_decoding_again(tmp_path):
    media = tmp_path / "clicks.mp3"
    _ff("-i", _clicks(tmp_path / "clicks.wav"), "-c:a", "libmp3lame", media)
    folder, _, _ = _waveform_clicks(media, tmp_path)
    record = folder / "metadata.json"
    payload = json.loads(record.read_text(encoding="utf-8"))
    payload.pop("origin_basis")
    payload["sample_timeline_origin_ms"] = payload["stream_start_ms"] = 25.057
    record.write_text(json.dumps(payload), encoding="utf-8")
    level0 = folder / "lod0.f32"
    before = (level0.stat().st_mtime_ns, level0.read_bytes())

    assert wc.generate_waveform_cache(media, FFMPEG, cache_root=tmp_path / "wave") == folder
    metadata = wc.WaveformCache(folder).metadata
    assert metadata.origin_basis == wc.ORIGIN_BASIS
    assert metadata.sample_timeline_origin_ms == pytest.approx(0.0, abs=0.5)
    assert (level0.stat().st_mtime_ns, level0.read_bytes()) == before


def test_an_older_coarse_picture_is_corrected_when_it_is_shown(tmp_path):
    """The coarse first picture is read only while the full cache is missing; then it is corrected too."""
    import shutil
    media = tmp_path / "clicks.mp3"
    _ff("-i", _clicks(tmp_path / "clicks.wav"), "-c:a", "libmp3lame", media)
    root = tmp_path / "wave"
    full = wc.generate_progressive_waveform_cache(media, FFMPEG, cache_root=root)
    coarse = root / f"{wc.media_cache_key(media)}-coarse-v1"
    record = coarse / "metadata.json"
    payload = json.loads(record.read_text(encoding="utf-8"))
    payload.pop("origin_basis")
    payload["sample_timeline_origin_ms"] = 25.057
    record.write_text(json.dumps(payload), encoding="utf-8")
    shutil.rmtree(full)
    shown = []
    wc.generate_progressive_waveform_cache(media, FFMPEG, cache_root=root,
                                           on_ready=lambda stage, folder: shown.append((stage, Path(folder))))
    assert ("coarse", coarse) in shown
    metadata = wc.WaveformCache(coarse).metadata
    assert metadata.origin_basis == wc.ORIGIN_BASIS
    assert metadata.sample_timeline_origin_ms == pytest.approx(0.0, abs=0.5)


def test_a_second_source_does_not_borrow_the_first_media_origin(tmp_path):
    media = tmp_path / "music.mp3"
    _ff("-i", _clicks(tmp_path / "clicks.wav"), "-c:a", "libmp3lame", media)
    # The project's single mapping belongs to its first video, whose sound starts 4.86 s in.
    mapping = {"container_start_ms": -4775.0, "audio_start_ms": 4859.887, "sample_timeline_origin_ms": 4859.887}
    folder = wc.generate_progressive_waveform_cache(media, FFMPEG, cache_root=tmp_path / "wave", time_mapping=mapping)
    assert wc.WaveformCache(folder).metadata.sample_timeline_origin_ms == pytest.approx(0.0, abs=0.5)


def test_without_a_probe_the_project_origin_is_made_container_relative(tmp_path, monkeypatch):
    monkeypatch.setattr(wc, "probe_stream_origin_ms", lambda *args, **kwargs: None)
    mapping = wc.container_time_mapping("x.flv", FFMPEG, {"container_start_ms": 21.0, "sample_timeline_origin_ms": 21.0})
    assert mapping["sample_timeline_origin_ms"] == 0.0 and mapping["origin_basis"] == "mapping"


def test_a_first_stream_that_starts_after_the_picture_plays_and_exports_in_place(tmp_path):
    from twobyteasr.media.audio_streams import probe_audio_streams
    from twobyteasr.playback.audio_graph import _stream_start_ms
    from twobyteasr.playback.av_audio_decoder import AvLane, AvSource
    media = tmp_path / "late.mp4"
    _ff("-f", "lavfi", "-i", "color=c=black:s=64x36:r=30:d=4", "-itsoffset", "0.3", "-i", _clicks(tmp_path / "c.wav", 48000),
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", media)
    probe = json.loads(subprocess.run([str(FFMPEG.with_name("ffprobe.exe")), "-v", "error", "-show_entries",
                                       "format=start_time:stream=codec_type,start_time", "-of", "json", str(media)],
                                      capture_output=True, text=True, check=True).stdout)
    streams = probe_audio_streams(probe["streams"], float(probe["format"]["start_time"]) * 1000)
    lead = _stream_start_ms(SimpleNamespace(audio_metadata={"streams": list(streams)}), 0)
    assert lead == pytest.approx(278.667, abs=1.0)
    _, _, drawn = _waveform_clicks(media, tmp_path)
    assert drawn[0] == pytest.approx(1300.0, abs=2.0)
    for start in (0, 120, 260):
        assert _played_clicks(media, start, lead)[0] == pytest.approx(drawn[0], abs=2.0)
    exported = _exported_clicks([_clip(media, 0, 2000, 1000, lead), _clip(media, 100, 2000, 4000, lead)])
    assert exported[:2] == [pytest.approx(1000 + drawn[0], abs=2.0), pytest.approx(3900 + drawn[0], abs=2.0)]
    # The in-process decoder counts a head read from where the stream starts, not from the container.
    source = AvSource(str(media), 0)
    try:
        lane = AvLane(source, source_ms=300, seek_ms=None, duration_ms=2000, sample_rate=RATE, channels=2,
                      stream_start_ms=lead)
        pcm = np.concatenate([lane.read(4096) for _ in range(30)])[:, 0]
    finally:
        source.close()
    assert 300 + _onsets_ms(pcm, RATE)[0] == pytest.approx(drawn[0], abs=2.0)


def test_a_seek_into_an_m4a_starts_on_the_requested_sample(tmp_path):
    from twobyteasr.playback.av_audio_decoder import AvLane, AvSource
    media = tmp_path / "clicks.m4a"
    _ff("-i", _clicks(tmp_path / "clicks.wav"), "-c:a", "aac", media)
    _, _, drawn = _waveform_clicks(media, tmp_path)
    for start in (400, 1500):
        assert _played_clicks(media, start)[0] == pytest.approx(_first_after(drawn, start), abs=2.0)
        source = AvSource(str(media), 0)
        try:
            lane = AvLane(source, source_ms=start, seek_ms=start, duration_ms=1500, sample_rate=RATE, channels=2)
            pcm = np.concatenate([lane.read(4096) for _ in range(20)])[:, 0]
        finally:
            source.close()
        assert start + _onsets_ms(pcm, RATE)[0] == pytest.approx(_first_after(drawn, start), abs=2.0)
    exported = _exported_clicks([_clip(media, 1234, 3500, 2000)])
    assert exported[0] == pytest.approx(2000 + _first_after(drawn, 1234) - 1234, abs=2.0)


def test_each_bucket_is_drawn_at_its_own_time(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.studio.waveform_tiles import build_envelope
    QApplication.instance() or QApplication([])
    pairs = np.full((400, 2), (-0.001, 0.001), dtype=np.float32)
    pairs[63] = (-0.9, 0.9)                               # bucket 63 covers 1008-1024 ms
    pairs.tofile(tmp_path / "lod0.f32")
    (tmp_path / "metadata.json").write_text(json.dumps(dict(
        schema_version=1, source_path="x.wav", source_size=1, source_mtime_ns=1, sample_rate=16000, window_samples=256,
        duration_ms=6400, sample_timeline_origin_ms=0.0, origin_basis=wc.ORIGIN_BASIS,
        levels=[dict(level=0, frames=400, milliseconds_per_frame=16.0, file="lod0.f32")])), encoding="utf-8")
    cache = wc.WaveformCache(tmp_path)
    page = SimpleNamespace(_trace_waveform_lod=lambda *_: None)
    for path in (build_envelope(cache, 1005, 1105, 100, 100)[0],
                 WaveformTimeline._build_waveform_envelope(page, cache, 1005, 1105, 100, 100, 60, amplitude=1.0)[0]):
        points = [path.elementAt(index) for index in range(path.elementCount())]
        peak = min(points, key=lambda point: point.y)       # the highest point of the upper edge
        assert 1005 + peak.x == pytest.approx(1016.0, abs=1.0)
