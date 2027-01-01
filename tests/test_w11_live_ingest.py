"""Real containers are appended while a local, repeatable ASR reads the new PCM."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time
import wave

import numpy as np
import pytest

from twobyteasr.projects.studio_project import load_project
from twobyteasr.recognition.live_acoustics import acoustic_curve, quiet_cut
from twobyteasr.recognition.live_ingest import LiveIngest, LiveSettings, Phase, session_info
from twobyteasr.recognition.live_media import RATE, writer_closed
from twobyteasr.recognition.speaker_vault import SpeakerVault, VoiceProfile
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.timeline.studio_edit_sequence import projected_cues, sequence_of

SETTINGS = LiveSettings(window_s=2, holdback_s=.2, silence_search_s=.32, stable_s=1.5)


@pytest.fixture(autouse=True)
def live_opt_in(monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")


def movie(root, suffix=".mkv", seconds=8):
    """Four frequency-coded lines with a rest near each boundary. Real H.264 + AAC."""
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "FFmpeg is required for the Growing File test"
    t = np.arange(seconds * RATE) / RATE
    hz = np.where((t // 2) % 2, 810, 240)
    core = np.where((t % 2) > 1.79, 0., np.where((t % 2) < .58, .027, .52))
    pcm = core * np.sin(2 * np.pi * t * hz)
    root.mkdir(parents=True, exist_ok=True)
    audio = root / "audio.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, RATE, len(t), "NONE", ""))
        wav.writeframes((pcm * 32767).astype("<i2").tobytes())
    out = root / ("fixture" + suffix)
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "lavfi",
                    "-i", f"testsrc2=s=160x90:r=25:d={seconds}", "-i", str(audio),
                    "-c:v", "libx264", "-threads", "1", "-g", "25", "-bf", "0", "-preset", "ultrafast",
                    "-c:a", "aac", "-b:a", "48k", str(out)], timeout=30, check=True)
    return out


def recognize(pcm, rate):
    assert rate == RATE
    assert np.isfinite(pcm).all()
    # The stub must hear the right slice. It does not know the call index.
    peak = np.argmax(np.abs(np.fft.rfft(pcm))) * rate / len(pcm)
    text = "到桥上集合" if peak < 500 else "快躲开"
    end = len(pcm) / rate
    return [SpeechSegment(1, 0, end, text, .95, [WordUnit(.01, end, text, .95)], primary_source="tone")]


def drain(job, now=20., **kwargs):
    for step in range(20):
        p = job.poll(now=now + step * 2., **kwargs)
        if p.phase in {Phase.COMPLETE, Phase.BLOCKED}:
            return p
    raise AssertionError(p)


@pytest.mark.parametrize("suffix", [".mkv", ".flv", ".ts"])
def test_append_while_writer_open_then_auto_finish_across_restart(tmp_path, suffix):
    source = movie(tmp_path / "original", suffix)
    raw = source.read_bytes()
    path = tmp_path / ("OBS 正在录制" + suffix)
    folder = tmp_path / "capture"
    heard = []

    def asr(samples, rate):
        heard.append(len(samples))
        return recognize(samples, rate)

    def open_job():
        return LiveIngest(path, folder, asr, settings=SETTINGS,
                          closed=lambda p: writer_closed(p) if os.name == "nt" else writer.closed)

    job = open_job()
    assert job.poll(now=0).phase == Phase.WAITING
    started = time.perf_counter()
    with path.open("wb", buffering=0) as writer:
        writer.write(raw[:13])
        assert job.poll(now=1).phase == Phase.WAITING
        pos = 13
        for index, fraction in enumerate((.36, .64, .87, 1.)):
            end = int(len(raw) * fraction)
            writer.write(raw[pos:end])
            pos = end
            p = job.poll(now=2 + 4 * index)
            # Last 2.07–2.15 seconds are still inside the 200 ms safety tail.
            assert p.phase == (Phase.WAITING if index == 3 else Phase.RECORDING), p
            assert p.chunks == min(3, index + 1) and not p.project
            draft = load_project(p.draft)
            assert not draft.generation_metadata["live_ingest"]["complete"]
            assert len(draft.cues) == p.chunks
            if not index:
                first = time.perf_counter() - started
                assert 1750 < p.duration_ms < 2000  # silence edge, not arbitrary 2.0 s
                job = open_job()
            assert job.poll(now=5 + 4 * index).phase == Phase.WAITING
        assert not job.project.exists()
    done = drain(job)
    assert done.phase == Phase.COMPLETE, done
    assert done.draft != done.project
    info = session_info(folder)
    assert info["complete"] and info["project"] == done.project and not info["pending"]
    assert info["draft"] == done.draft and info["captions"] == done.captions
    assert load_project(done.draft).project_id != load_project(done.project).project_id
    assert 7.99 <= sum(heard) / RATE <= 8.14
    assert len(heard) == done.chunks
    project = load_project(done.project)
    assert project.generation_metadata["live_ingest"]["complete"]
    assert project.media.width == 160 and project.media.height == 90
    assert [c.text for c in project.cues[:4]] == ["到桥上集合", "快躲开"] * 2
    assert all(a.end_ms == b.start_ms for a, b in zip(project.cues, project.cues[1:]))
    assert sum(c.end_ms - c.start_ms for c in project.cues) == project.cues[-1].end_ms
    for cue in project.cues:
        evidence = project.asr_evidence[cue.evidence_refs[0]]
        assert evidence["text"] == cue.text and evidence["words"][0]["start_ms"] == cue.start_ms + 10
    markers = sequence_of(project).markers
    assert {"live-surge", "live-scream"} <= {m.kind for m in markers}
    assert len({m.id for m in markers}) == len(markers)
    assert len(list(projected_cues(project))) == len(project.cues)
    assert open_job().poll().phase == Phase.COMPLETE
    assert len(heard) == done.chunks
    assert raw == path.read_bytes()
    print(suffix, "first_ms", round(first * 1000), "chunks", done.chunks,
          "duration_ms", done.duration_ms, "samples", sum(heard), "markers", len(markers))


def test_segmented_folder_asset_mapping_matches_vault_without_storing_voice_data(tmp_path):
    root = tmp_path / "parts"
    root.mkdir()
    a = movie(tmp_path, ".mkv", 2)
    shutil.copy(a, root / "part10.mkv")
    shutil.copy(a, root / "part2.mkv")
    (root / "ignore.txt").write_text("x")
    vault = SpeakerVault(tmp_path / "store.sqlite")
    profile = VoiceProfile("player", "主持", color="#193de1", role="host", notes="不应外带")
    vault.enroll(profile, [[1., 0.]])
    job = LiveIngest(root, tmp_path / "session", recognize, settings=SETTINGS,
                     vault=vault, embedder=lambda audio, sr: [1., 0.])
    status = drain(job)
    assert status.phase == Phase.COMPLETE
    project = load_project(status.project)
    assert [Path(a.canonical_source).name for a in project.media_pool] == ["part2.mkv", "part10.mkv"]
    assert len(project.audio_tracks[0].clips) == len(project.video_tracks[0].clips) == 2
    clips = project.video_tracks[0].clips
    assert clips[0].timeline_out_ms == clips[1].timeline_in_ms == project.cues[1].start_ms
    assert sequence_of(project).timeline_duration_ms == status.duration_ms
    assert len(project.speakers) == 1 and project.speakers[0].name == "主持"
    assert project.speakers[0].color == "#193de1"
    assert "_sample" not in status.project.read_text("utf8") and "不应外带" not in status.project.read_text("utf8")


def test_failed_recognition_holds_only_uncommitted_window_across_restart(tmp_path):
    path, calls = movie(tmp_path, seconds=5), []
    folder = tmp_path / "session"

    def broken(pcm, sr):
        calls.append(pcm.copy())
        if len(calls) == 2:
            raise TimeoutError("do not retry blindly")
        return recognize(pcm, sr)

    job = LiveIngest(path, folder, broken, settings=SETTINGS)
    assert job.poll(now=0).chunks == 1
    assert job.poll(now=1).phase == Phase.BLOCKED
    job = LiveIngest(path, folder, broken, settings=SETTINGS)
    assert job.poll(now=15).reason == "recognition_unconfirmed"
    assert session_info(folder)["pending"] is True
    assert len(calls) == 2
    assert job.poll(now=16, retry=True).chunks == 2
    assert np.array_equal(calls[1], calls[2])
    done = drain(job)
    assert done.phase == Phase.COMPLETE and done.chunks == len(calls) - 1
    with sqlite3.connect(job.db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM windows").fetchone()[0] == done.chunks
        assert json.loads(db.execute("SELECT data FROM session").fetchone()[0])["pending"] is None
    with pytest.raises(ValueError, match="changed"):
        LiveIngest(path, folder, broken, backend="other", settings=SETTINGS).poll()


@pytest.mark.parametrize("mode", ["truncate", "replace", "rewrite", "edit_draft", "deleted"])
def test_replacement_and_manual_changes_are_never_overwritten(tmp_path, mode):
    path = movie(tmp_path, seconds=5)
    job = LiveIngest(path, tmp_path / "out", recognize, settings=SETTINGS)
    draft = job.poll(now=0).draft
    if mode == "truncate":
        path.write_bytes(path.read_bytes()[:9000])
    elif mode == "replace":
        new = shutil.copy(path, tmp_path / "different.mkv")
        new.replace(path)
    elif mode == "rewrite":
        with path.open("r+b") as stream:
            stream.seek(5000)
            stream.write(bytes(100))
    elif mode == "deleted":
        path.unlink()
    else:
        draft.write_bytes(b"operator edit")
    before = draft.read_bytes()
    assert job.poll(now=3).phase == Phase.BLOCKED
    assert draft.read_bytes() == before and not job.project.exists()


def test_locks_cancel_incomplete_tail_and_missing_stream(tmp_path, monkeypatch):
    from twobyteasr.recognition import live_ingest as live
    raw = movie(tmp_path, seconds=6).read_bytes()
    path = tmp_path / "cut.mkv"
    path.write_bytes(raw[:len(raw) // 2])
    job = LiveIngest(path, tmp_path / "out", recognize, settings=SETTINGS)
    with monkeypatch.context() as ctx:
        def busy(*args, **kwargs):
            raise PermissionError
        ctx.setattr(live, "read_window", busy)
        assert job.poll(now=0).phase == Phase.LOCKED
    assert job.poll(now=1).chunks == 1
    assert job.poll(now=4).reason == "incomplete"
    with path.open("ab") as stream:
        stream.write(raw[len(raw) // 2:])
    job.cancelled = lambda: True
    assert job.poll(now=5).phase == Phase.PAUSED
    job.cancelled = lambda: False
    assert drain(job).phase == Phase.COMPLETE
    missing = LiveIngest(path, tmp_path / "other", recognize, settings=LiveSettings(audio_index=1))
    assert missing.poll(finish=True).reason == "incomplete"


def test_laughter_rate_surge_and_silence_edge():
    t = np.arange(2 * RATE) / RATE
    voice = np.where((t > .41) & (t % .2 < .11), .45 * np.sin(2 * np.pi * t * 210), 0.)
    segment = SpeechSegment(1, .5, 1.5, "不好了怎么全都跑出来了", .9, [])
    curve = acoustic_curve(voice, [segment], offset_ms=7000, previous_db=-56)
    assert {"laugh", "rapid", "surge"} <= {e for p in curve for e in p.events}
    assert curve[0].at_ms == 7000 and all(0 <= p.score <= 1 for p in curve)
    assert not any(p.events for p in acoustic_curve(np.zeros(RATE)))
    assert quiet_cut(np.ones(RATE), RATE, RATE // 2) == RATE
    with pytest.raises(ValueError):
        acoustic_curve(np.array([np.nan]))
    with pytest.raises(ValueError):
        LiveSettings(window_s=0)

def test_no_output_when_disabled_or_session_missing(tmp_path, monkeypatch):
    target = tmp_path / "new"
    monkeypatch.delenv("TWOBYTEASR_ASR_NEXTGEN")
    job = LiveIngest(tmp_path / "live.ts", target, recognize)
    assert job.poll().reason == "disabled"
    with pytest.raises(ValueError):
        session_info(target)
    assert not target.exists()


def test_multistream_obs_reads_selected_audio_and_plays_same_lane(tmp_path):
    """A quiet commentary track, a different loud game track, one physical source."""
    path = movie(tmp_path, seconds=3)
    out = tmp_path / "alternate.mkv"
    subprocess.run([shutil.which("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-i", str(path), "-f", "lavfi", "-i", "sine=850:sample_rate=16000:duration=3",
                    "-map", "0:v", "-map", "0:a", "-map", "1:a", "-c", "copy", str(out)],
                   timeout=30, check=True)
    settings = LiveSettings(window_s=2, silence_search_s=.3, audio_index=1, series="id-xyz")
    result = drain(LiveIngest(out, tmp_path / "out", recognize, settings=settings), finish=True)
    assert result.phase == Phase.COMPLETE
    project = load_project(result.project)
    assert project.studio_state["series_binding"]["series_id"] == "id-xyz"
    assert project.cues[0].text == "快躲开"
    from twobyteasr.playback.audio_graph import capture_audio_graph
    assert {s["stream_index"] for s in capture_audio_graph(project)["segments"]} == {1}

@pytest.mark.parametrize("final", [False, True])
def test_process_ends_after_atomic_publish_before_receipt(tmp_path, monkeypatch, final):
    from twobyteasr.recognition import live_ingest as live
    path = movie(tmp_path, seconds=2)
    folder = tmp_path / "session"
    job = LiveIngest(path, folder, recognize, settings=SETTINGS)
    save = live._save

    def crash_after_save(db, state, record=None):
        if state["complete"] == final and state["draft_at"] and "publishing" not in state:
            raise SystemExit("power loss")
        return save(db, state, record)

    monkeypatch.setattr(live, "_save", crash_after_save)
    with pytest.raises(SystemExit):
        drain(job, finish=True)
    original = job.project if final else job.draft
    before = original.read_bytes()
    monkeypatch.setattr(live, "_save", save)
    job = LiveIngest(path, folder, lambda *_: pytest.fail("replayed ASR"), settings=SETTINGS)
    assert drain(job, finish=True).phase == Phase.COMPLETE
    assert original.read_bytes() == before


def test_optional_voice_failure_is_not_an_asr_retry(tmp_path):
    class NoModel:
        def identify(self, *args, **kwargs):
            raise OSError("missing ECAPA")

    path = movie(tmp_path, seconds=2)
    result = drain(LiveIngest(path, tmp_path / "out", recognize, settings=SETTINGS, vault=NoModel()),
                   finish=True)
    assert result.phase == Phase.COMPLETE and result.chunks == 1
    project = load_project(result.project)
    assert project.cues[0].text == "到桥上集合"
    assert project.generation_metadata["live_ingest"]["voice_warning"] == "OSError"

@pytest.mark.parametrize("fmt", [".ts", ".flv", ".mkv"])
def test_torn_final_packet_cannot_be_published_even_at_ffmpeg_eof(tmp_path, fmt):
    from twobyteasr.recognition.live_media import complete_envelope
    source = movie(tmp_path, suffix=fmt, seconds=4)
    size = source.stat().st_size
    assert complete_envelope(source, size)
    assert not complete_envelope(source, size - 1)
    with source.open("r+b") as out:
        out.truncate(size - 1)
    job = LiveIngest(source, tmp_path / "session", recognize)
    progress = drain(job, finish=True)
    assert progress.phase == Phase.BLOCKED and not job.project.exists()


def test_sqlite_leads_compact_snapshot_without_losing_the_latest_window(tmp_path):
    from twobyteasr.recognition.speaker_vault import VoiceMatch

    class MissingGuest:
        def identify(self, *args, **kwargs):
            return {"S00": VoiceMatch("unknown")}

    source = movie(tmp_path, seconds=8)
    settings = LiveSettings(window_s=.9, silence_search_s=0, holdback_s=.1)
    job = LiveIngest(source, tmp_path / "recording", recognize, settings=settings, vault=MissingGuest())
    for _ in range(7):
        progress = job.poll(now=0)
    assert progress.chunks == session_info(job.folder)["count"] == 7
    draft = load_project(job.draft)
    assert len(draft.cues) == 6 and not draft.asr_evidence
    done = drain(job, finish=True)
    result = load_project(done.project)
    assert len(result.speakers) == 1
    assert len(result.cues) == len(result.asr_evidence) == done.chunks == 9

def test_manual_retry_of_a_failed_short_tail_after_restart_bypasses_new_holdback(tmp_path):
    source = movie(tmp_path, ".ts", seconds=2)
    folder = tmp_path / "capture"
    heard = []

    def decoder(samples, rate):
        heard.append(samples.copy())
        if len(heard) == 1:
            raise TimeoutError
        return recognize(samples, rate)

    job = LiveIngest(source, folder, decoder)
    assert job.poll(finish=True).phase == Phase.BLOCKED
    job = LiveIngest(source, folder, decoder)
    assert job.poll(now=0, retry=True).chunks == 1
    assert drain(job).phase == Phase.COMPLETE
    assert len(heard) == 2 and np.array_equal(*heard)

def test_live_muxer_rewrites_header_and_finishes_while_observed(tmp_path):
    """Also cover an encoder, not only bytewise appends of an already-closed recording."""
    source = tmp_path / "recording.mkv"
    job = LiveIngest(source, tmp_path / "out", recognize, settings=SETTINGS)
    command = [shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin",
               "-re", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=7",
               "-f", "lavfi", "-i", "sine=240:sample_rate=16000:duration=7",
               "-c:v", "libx264", "-g", "12", "-bf", "0", "-threads", "1", "-preset", "ultrafast",
               "-c:a", "pcm_s16le", "-cluster_time_limit", "360", "-flush_packets", "1", str(source)]
    started = time.monotonic()
    first, live = None, 0
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as writer:
        try:
            while writer.poll() is None:
                assert time.monotonic() - started < 24
                progress = job.poll()
                if writer.poll() is None:
                    assert not progress.project and progress.phase not in {Phase.BLOCKED, Phase.COMPLETE}, progress
                    live = progress.chunks
                    if live and first is None:
                        first = time.monotonic() - started
                time.sleep(.16)
            assert writer.returncode == 0, writer.stderr.read()
        finally:
            if writer.poll() is None:
                writer.kill()
                writer.wait(timeout=5)
    assert live >= 1 and first is not None
    result = drain(job, now=time.monotonic()+3)
    assert result.phase == Phase.COMPLETE and result.chunks == 4, result
    assert result.duration_ms == 7000
    assert len(load_project(result.project).cues) == 4
    print("active muxer", live, "windows before close, first", round(first, 3), "seconds")
