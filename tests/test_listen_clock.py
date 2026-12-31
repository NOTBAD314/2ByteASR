"""The listen check plays the sound the recogniser heard at that time, also when the sound of a file
starts late or its timestamps jump: a word's time is a count of samples, not a timestamp."""
import hashlib
import os
import subprocess
import threading
import wave
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from twobyteasr.test_isolation import install  # noqa: E402

install()

from twobyteasr.playback import listen_clip, listen_clock  # noqa: E402
from twobyteasr.playback.cue_audio_preview import preview_command  # noqa: E402
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject,  # noqa: E402
                                                hydrate_media_contract)
from twobyteasr.studio.studio_helpers import probe_media_identity  # noqa: E402
from twobyteasr.system.platform_media import ffmpeg_tool  # noqa: E402

FFMPEG = ffmpeg_tool()
pytestmark = pytest.mark.skipif(not FFMPEG.is_file(), reason="bundled ffmpeg missing")
RATE = 16000
MARKS = (2.0, 9.0, 21.0, 38.0)
HOLES = "if(gte({0}*TB,12),5/TB,0)+if(gte({0}*TB,30),3/TB,0)"


def _run(*args):
    subprocess.run([str(FFMPEG), "-v", "error", "-y", *map(str, args)], check=True, capture_output=True)


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    """40 s with a short 3 kHz tone at every mark: plain, sound 2.345 s late, holes of 5 s and 3 s, two streams."""
    folder = tmp_path_factory.mktemp("clock")
    samples = np.zeros(40 * RATE)
    for mark in MARKS:
        at = np.arange(int(.2 * RATE))
        samples[int(mark * RATE):int(mark * RATE) + len(at)] = np.sin(2 * np.pi * 3000 * at / RATE) * 14000
    with wave.open(str(folder / "sound.wav"), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(samples.astype("<i2").tobytes())
    _run("-f", "lavfi", "-i", "testsrc2=s=64x64:r=10:d=40", "-i", folder / "sound.wav", "-c:v", "mpeg4", "-c:a", "aac",
         "-ar", "48000", folder / "plain.mkv")
    _run("-i", folder / "plain.mkv", "-itsoffset", "2.345", "-i", folder / "plain.mkv", "-map", "0:v", "-map", "1:a",
         "-c", "copy", folder / "late.mkv")
    shift = f"setts=pts='PTS+{HOLES.format('PTS')}':dts='DTS+{HOLES.format('DTS')}'"
    _run("-i", folder / "plain.mkv", "-c", "copy", "-bsf:v", shift, "-bsf:a", shift, folder / "holes.mkv")
    _run("-i", folder / "plain.mkv", "-itsoffset", "1.5", "-i", folder / "plain.mkv", "-map", "0:v", "-map", "0:a",
         "-map", "1:a", "-c", "copy", folder / "two.mkv")
    return folder


def _burst(samples, rate):
    """Centre (s) of the 3 kHz tone."""
    size = int(rate * .02)
    steps = range(0, len(samples) - size, size // 8)
    wave3 = np.exp(-2j * np.pi * 3000 * np.arange(size) / rate)
    loud = [at for at in steps if abs(np.dot(samples[at:at + size], wave3)) / size * 2 > .12]
    return None if not loud else (loud[0] + loud[-1] + size) / 2 / rate


def _recognised(path, ordinal=None):
    """The project a home-page recognition leaves, and what its recogniser was given."""
    from twobyteasr.recognition import cache
    project = SubtitleProject(StudioMedia(str(path)))
    hydrate_media_contract(project, probe_media_identity(str(path)))
    project.validate()
    stat = os.stat(path)
    identity = dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                    sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                    selection={} if ordinal is None else dict(audio_stream=ordinal, audio_stream_index=ordinal + 1))
    project.generation_metadata["media_identity"] = identity
    return project, identity, cache.decode_audio_to_array(str(path))


def _item(low, high, identity, **extra):
    return dict(id=f"listen:extra_tail:c:{round(low * 1000)}:x", kind="extra_tail", cue_id=None, text="", clock="source",
                source_range=[low, high], media=dict(identity=identity, lane=None), **extra)


def _heard(plan):
    command, _receipts = preview_command(plan, FFMPEG)
    raw = subprocess.run(command, check=True, capture_output=True).stdout
    return np.frombuffer(raw, "<i2").reshape(-1, 2).mean(1) / 32768


@pytest.mark.parametrize("name", ["plain.mkv", "late.mkv", "holes.mkv"])
@pytest.mark.parametrize("rate", [1.0, 0.5])
def test_the_clip_holds_the_sound_the_recogniser_had_at_that_time(media, name, rate):
    project, identity, given = _recognised(media / name)
    for mark in MARKS:
        near = given[int((mark - 1) * RATE):int((mark + 1.3) * RATE)]
        at = mark - 1 + _burst(near, RATE)                      # where recognition says the word is
        assert abs(at - mark - .1) < .05
        plan = listen_clip.plan_clip(project, _item(round(at - .1, 3), round(at + .1, 3), identity), rate=rate)
        start = plan.layers[0]["source_in_ms"] / 1000            # still the recogniser's time
        found = _burst(_heard(plan), 48000)
        assert found is not None, f"{name}: the mark at {mark} s is not in the clip"
        assert abs(start + found * rate - at) < .03, f"{name} at {mark} s"


def test_a_chosen_second_stream_that_starts_later(media):
    from twobyteasr.recognition import audio_stream_choice, cache
    path = media / "two.mkv"
    project, identity, _given = _recognised(path, ordinal=1)
    info = probe_media_identity(str(path))
    choice = audio_stream_choice.make_choice(str(path), info["audio_streams"], 1)
    raw = subprocess.run([str(FFMPEG), "-v", "error", "-i", str(path), *audio_stream_choice.ffmpeg_map(choice), "-ac", "1",
                          "-ar", str(RATE), "-f", "f32le", "-"], check=True, capture_output=True).stdout
    given = audio_stream_choice.align_samples(np.frombuffer(raw, "<f4"), choice, RATE)
    for mark in MARKS:
        at = mark + .5 + _burst(given[int((mark + .5) * RATE):int((mark + 2.7) * RATE)], RATE)
        assert abs(at - mark - 1.6) < .05
        plan = listen_clip.plan_clip(project, _item(round(at - .1, 3), round(at + .1, 3), identity))
        start = plan.layers[0]["source_in_ms"] / 1000
        found = _burst(_heard(plan), 48000)
        assert plan.layers[0]["stream_index"] == 1 and found is not None
        assert abs(start + found - at) < .03


def test_a_clip_over_a_hole_is_as_long_as_what_was_heard(media):
    project, identity, _given = _recognised(media / "holes.mkv")
    plan = listen_clip.plan_clip(project, _item(11.9, 12.1, identity))
    sound = _heard(plan)
    assert abs(len(sound) / 48000 - 1.6) < .02                  # not 5 s of nothing in the middle
    clock = listen_clock.known(str(media / "holes.mkv"))
    assert [round(piece[1] - piece[0], -1) for piece in clock.pieces] == [0, 5000, 8000]
    for content in (1000.0, 11000.0, 13000.0, 35000.0):
        assert abs(clock.to_content(clock.to_file(content)) - content) < 1


def test_the_known_length_saves_reading_the_whole_file_and_never_hides_a_hole(media, monkeypatch):
    asked = []
    real = listen_clock._packets
    monkeypatch.setattr(listen_clock, "_packets", lambda *a, **k: asked.append(k.get("interval", "")) or real(*a, **k))
    assert listen_clock.measure(str(media / "late.mkv"), 0, FFMPEG, heard_s=40.0).pieces == [[0.0, 2345.0]]
    assert len(asked) == 1 and asked[0]                         # the end of the file only
    asked.clear()
    assert len(listen_clock.measure(str(media / "holes.mkv"), 0, FFMPEG, heard_s=40.0).pieces) == 3
    assert asked[-1] == ""


def test_one_measurement_is_shared_kept_and_not_restarted_by_the_next_item(media, tmp_path, monkeypatch):
    path = tmp_path / "again.mkv"
    path.write_bytes((media / "late.mkv").read_bytes())
    runs, go = [], threading.Event()
    real = listen_clock.measure

    def slow(*args, **kwargs):
        runs.append(1)
        assert go.wait(10)
        return real(*args, **kwargs)
    monkeypatch.setattr(listen_clock, "measure", slow)
    with pytest.raises(InterruptedError):
        listen_clock.clock_of(str(path), 0, FFMPEG, cancelled=lambda: True)     # the user went on
    assert listen_clock.known(str(path)) is None
    go.set()
    assert listen_clock.clock_of(str(path), 0, FFMPEG).lead_ms == 2345.0 and len(runs) == 1
    listen_clock._KNOWN.clear()                                 # the next start of the program: from the receipt
    assert listen_clock.known(str(path)).lead_ms == 2345.0 and len(runs) == 1
    os.utime(path, ns=(1, 1))
    assert listen_clock.known(str(path)) is None                # the file was touched: measured again


def test_separated_vocals_of_a_late_file_wait_until_the_place_is_known(media, tmp_path):
    path = tmp_path / "vocals.mkv"
    path.write_bytes((media / "late.mkv").read_bytes())
    project, identity, _given = _recognised(path)
    stem = tmp_path / "vocal.wav"
    stem.write_bytes((media / "sound.wav").read_bytes())
    project.media_pool.append(MediaAsset("stem", str(stem), "人声.wav", duration_ms=40000, video_metadata={"has_video": False},
                                         audio_metadata={"has_audio": True, "stem_role": "vocal"}))
    project.audio_tracks.append(AudioTrack("A-stem", "人声", [AudioClip("s", "stem", 0, 40000, 0, 40000)]))
    item = _item(9.0, 9.2, identity)
    assert listen_clip.source_window(project, item, vocals=True)["vocals"] is False    # the original, never a guess
    _heard(listen_clip.plan_clip(project, item))
    window = listen_clip.source_window(project, item, vocals=True)
    assert window["vocals"] is True and abs(window["suspect"][0] - 11.345) < .002      # the stem lies on the timeline


def test_the_decoder_leaves_the_plan_of_the_player_as_it_was(media):
    """The sound is remembered under the key of what was asked for; the waveform asks with that plan."""
    from twobyteasr.playback import cue_player
    from twobyteasr.playback.cue_audio_preview import preview_cache_key
    project, identity, _given = _recognised(media / "late.mkv")
    plan = listen_clip.plan_clip(project, _item(9.0, 9.2, identity))
    asked, sound = preview_cache_key(plan), []
    thread = cue_player._PreviewThread("one", plan)
    thread.decoded.connect(lambda _request, pcm: sound.append(pcm))
    thread.run()
    assert sound and preview_cache_key(plan) == asked


@pytest.mark.parametrize("name, ordinal", [("plain.mkv", None), ("late.mkv", None), ("holes.mkv", None), ("two.mkv", 1)])
def test_the_chunks_of_a_local_model_lie_on_the_clock_of_the_rest_of_the_run(media, tmp_path, name, ordinal):
    """2026-12-24: a 70 minute file whose sound starts 2.3 s late ended with 主力转写候选时间超出输入音频."""
    from twobyteasr.recognition import audio_stream_choice, cache
    from twobyteasr.recognition.incremental_asr import IncrementalASRPipeline
    path = media / name
    info = probe_media_identity(str(path))
    choice = audio_stream_choice.make_choice(str(path), info["audio_streams"], ordinal) if ordinal is not None else None
    if choice is None:
        given = cache.decode_audio_to_array(str(path))
    else:
        raw = subprocess.run([str(FFMPEG), "-v", "error", "-i", str(path), *audio_stream_choice.ffmpeg_map(choice), "-ac", "1",
                              "-ar", str(RATE), "-f", "f32le", "-"], check=True, capture_output=True).stdout
        given = audio_stream_choice.align_samples(np.frombuffer(raw, "<f4"), choice, RATE)

    def hear(chunk, spec):
        with wave.open(str(chunk)) as reader:
            pcm = np.frombuffer(reader.readframes(reader.getnframes()), "<i2") / 32768
        size = RATE // 10
        loud = [at for at in range(0, len(pcm) - size, size) if np.abs(pcm[at:at + size]).max() > .1]
        first = [at for at in loud if at - size not in loud]
        found = [at / RATE + _burst(pcm[at:at + 4 * size], RATE) for at in first]
        return [dict(text="响", start=at - .05, end=at + .05) for at in found]

    pipeline = IncrementalASRPipeline(path, duration_ms=int(info["duration_ms"]), backend="whisper_turbo", model_revision="t",
                                      settings={}, ffmpeg_path=FFMPEG, cache_root=tmp_path, recognize_chunk=hear, chunk_ms=8000,
                                      overlap_ms=0, audio_stream=choice)
    rows = pipeline.run()
    marks = [mark + (1.5 if ordinal else 0) for mark in MARKS]
    assert len(rows) >= len(MARKS)
    for mark in marks:
        at = mark - 1 + _burst(given[int((mark - 1) * RATE):int((mark + 1.3) * RATE)], RATE)
        assert min(abs((row["start_ms"] + row["end_ms"]) / 2000 - at) for row in rows) < .06, (mark, rows)
    assert abs(pipeline.duration_ms / 1000 - len(given) / RATE) < .1
    # An ordinary file: the command and the cache key of before.
    assert name in ("late.mkv", "holes.mkv") or getattr(pipeline, "audio_clock", None) is None
