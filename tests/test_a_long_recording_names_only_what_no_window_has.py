"""A recording heard in two windows, through the whole run into a project file.

Three sentences come back with a time that is none. The other window has the first one, so it is a caption
and nothing is reported; the other two are nowhere else and are listed, with the person who said them.
Everything but the model itself runs. Tones and invented sentences only: no account, model or network.
"""
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import moss_firered_pipeline as pipeline
import moss_worker
import subtitle_core as core
from tests import test_a_short_clip_keeps_every_sentence as short
from tests.test_a_short_clip_keeps_every_sentence import FFMPEG, FFPROBE, make, proofreader  # noqa: F401
from twobyteasr.projects.studio_project import load_project
from twobyteasr.recognition import held_sentences as held

pytestmark = pytest.mark.skipif(not (FFMPEG.is_file() and FFPROBE.is_file()), reason="needs the FFmpeg that comes with the app")
SECONDS, WINDOWS = 50, ((0., 35.), (15., 35.))              # (from, length); neighbours share 20 s
ONE, TWO = "S01", "S02"
SAID = [(2.0, "今天先去北边那座城", ONE), (7.0, "我刚才打了三个小时", TWO), (12.0, "左边那条路走到底", ONE), (17.0, "你先不要开大招", TWO),
        (22.0, "右边的门已经开了", ONE), (27.0, "把钥匙放在桌子上", TWO), (32.0, "等我把小怪清完", ONE), (38.0, "这条路走到底有宝箱", TWO),
        (43.0, "下一关换我当坦克", ONE)]
IN_THE_OTHER, IN_NEITHER, ONLY_HERE = "你先不要开大招", "把钥匙放在桌子上", "这条路走到底有宝箱"


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path, rate = tmp_path_factory.mktemp("long") / "长片.mp4", 16000
    sound = np.zeros(SECONDS * rate)
    for number, (start, _text, _who) in enumerate(SAID):
        when = np.arange(int(1.8 * rate)) / rate
        sound[int(start * rate):int(start * rate) + len(when)] = .4 * np.sin(2 * np.pi * (300 + 90 * number) * when)
    subprocess.run([str(FFMPEG), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=160x90:r=10:d={SECONDS}", "-f", "s16le", "-ar", str(rate),
                    "-ac", "1", "-i", "pipe:0", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                   input=(sound * 32767).astype("<i2").tobytes(), check=True)
    return path


def windows():
    """What the model wrote: the second window calls the two people the other way round."""
    chunks = []
    for number, (begin, length) in enumerate(WINDOWS):
        usable, wrote = [], []
        for start, text, who in SAID:
            low = round(start - begin, 2)
            if not 0 <= low < length - 1.8:
                continue
            label = who if not number else {ONE: TWO, TWO: ONE}[who]
            broken = (text == IN_NEITHER or text == ONLY_HERE or text == IN_THE_OTHER and not number)
            times = (low + 40, low + 41.8) if broken else (low, low + 1.8)
            if not broken:
                usable.append(dict(start=low, end=round(low + 1.8, 2), text=text, speaker=label))
            wrote.append(f"[{times[0]:.2f}][{label}]{text}[{times[1]:.2f}]")
        chunks.append(dict(chunk_id=number + 1, offset=begin, duration=length, segments=usable, raw_text="".join(wrote)))
    return chunks


def test_only_what_no_window_has_is_listed(make, monkeypatch):
    run = short.run_media_queue

    def queue(paths, options, **kwargs):
        settings = json.loads(options.settings_snapshot_json)
        for models in (settings["models"], core.RUNTIME_SETTINGS["models"]):
            models.update(primary_asr_backend="moss", speaker_source="auto")
        monkeypatch.setattr(core, "PRIMARY_ASR_BACKEND", "moss")
        return run(paths, replace(options, settings_snapshot_json=json.dumps(settings, ensure_ascii=False)), **kwargs)

    def moss(command, *_args, **_kwargs):
        options = dict(zip(command, command[1:]))
        first = int(options["--sample-offset"])
        audio = np.load(options["--audio"])[first:first + int(options["--sample-count"])]
        whole = len(audio) > 45 * 16000
        chunks = windows() if whole else [dict(chunk_id=1, offset=0., duration=len(audio) / 16000, segments=[], raw_text="")]
        Path(options["--output"]).write_text(json.dumps(dict(
            inference_mode=moss_worker.INFERENCE_MODE, cache_version=moss_worker.CACHE_VERSION, chunks=chunks,
            execution=dict(sample_count=len(audio), sample_rate=16000, complete=True, worker_count=1, generation_attempts=len(chunks),
                           application_chunk_count=len(chunks), task_audio_fingerprint=moss_worker.audio_fingerprint(audio, 16000),
                           **(dict(window_mode="context_windows") if whole else {})))), "utf8")
        return 0, []
    monkeypatch.setattr(short, "run_media_queue", queue)
    monkeypatch.setattr(pipeline, "check_runtime", lambda *_args: None)
    monkeypatch.setattr(pipeline, "_run_audited_model_stage", lambda *_args, runner, **_kwargs: runner())
    monkeypatch.setattr(pipeline, "_run_streaming_worker", moss)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True)))
    voices = {ONE: np.eye(2, dtype=np.float32)[0], TWO: np.eye(2, dtype=np.float32)[1]}
    monkeypatch.setattr(pipeline, "_compute_chunk_speaker_embeddings", lambda *_args, **_kwargs: {
        (0, ONE): voices[ONE], (0, TWO): voices[TWO], (1, TWO): voices[ONE], (1, ONE): voices[TWO]})
    monkeypatch.setattr(pipeline, "detect_firered_vad", lambda *_args, **_kwargs: [
        dict(start=start, end=start + 1.8, speech_verified=True, confidence=.99) for start, text, _who in SAID if text not in (IN_NEITHER, ONLY_HERE)])
    _, _, path, _ = make(None, proofreader())
    project = load_project(path)
    assert [cue.text for cue in project.cues] == [text for _start, text, _who in SAID if text not in (IN_NEITHER, ONLY_HERE)]
    who = {cue.text: cue.speaker_id for cue in project.cues}
    assert len(set(who.values())) == 2 and who[IN_THE_OTHER] == who["我刚才打了三个小时"]
    rows = {row["text"]: row for row in held.view(project)}
    assert len(held.view(project)) == len(rows) and set(rows) == {IN_NEITHER, ONLY_HERE}
    assert {(row["status"], row["reason"], row["speaker"]) for row in rows.values()} == {("open", held.OUTSIDE, who[IN_THE_OTHER])}
    # Where it can be: between the captions before and after it.
    assert 23700 <= rows[IN_NEITHER]["start_ms"] <= 27000 and 28800 <= rows[IN_NEITHER]["end_ms"] <= 32100
    assert 33700 <= rows[ONLY_HERE]["start_ms"] <= 38000 and 39800 <= rows[ONLY_HERE]["end_ms"] <= 43100
