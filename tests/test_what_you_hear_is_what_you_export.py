"""同一個工程：播放時聽到的、匯出檔案裡的，都要等於「照時間軸把每一段聲音放到它的位置」算出來的，逐個取樣比對。

素材是雜訊，任何一段拿錯位置、拿錯檔案、音量或淡入淡出不對，都會明顯不同。
"""
import os
import random
import shutil
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.exports.audio_delivery import run_audio_job
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.playback import project_edl
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.playback.av_audio_decoder import AvSourceCache
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.playback.project_pcm import ProjectPcm
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject,
                                                VideoClip, VideoTrack)
from twobyteasr.timeline.studio_transitions import set_transition

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
FFMPEG = str(BUNDLED) if BUNDLED.is_file() and os.name == "nt" else shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
RATE, SECONDS, STOP = 48000, 12, 6000


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    """有畫面的影片（mov；mkv 的時間只記到 1 毫秒，沒辦法逐個取樣比對）與兩個純聲音檔；聲音都是不同的雜訊。"""
    folder, sounds = tmp_path_factory.mktemp("sound"), {}
    for seed, name in enumerate(("game", "music", "voice")):
        samples = (np.random.default_rng(seed).uniform(-.2, .2, RATE * SECONDS) * 32767).astype("<i2")
        with wave.open(str(folder / f"{name}.wav"), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", ""))
            out.writeframes(samples.tobytes())
        sounds[name] = samples.astype(float) / 32768
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", f"color=s=64x36:r=30:d={SECONDS}", "-i", str(folder / "game.wav"),
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "pcm_s16le", str(folder / "game.mov")], check=True, timeout=60)
    return SimpleNamespace(folder=folder, sounds=sounds, files=dict(game="game.mov", music="music.wav", voice="voice.wav"))


def cut_up(pick, first, maker, name):
    """一條軌上隨機的幾段：有的緊接著，有的留空白。"""
    clips, at = [], first
    while at < STOP - 400:
        length, source = min(STOP - at, pick.randrange(230, 1400)), pick.choice([0, pick.randrange(0, 240), pick.randrange(300, 9000)])
        clips.append(maker(f"{name}{len(clips)}", name, source, source + length, at, at + length))
        at += length + pick.choice([0, 0, pick.randrange(20, 500)])
    return clips


def build(media, seed):
    pick = random.Random(seed)
    assets = [MediaAsset(name, str(media.folder / file), duration_ms=SECONDS * 1000, audio_metadata=dict(has_audio=True, sample_rate=RATE),
                         video_metadata=dict(has_video=name == "game", width=64, height=36, fps=30)) for name, file in media.files.items()]
    video = VideoTrack("V1", "V1", clips=cut_up(pick, 0, VideoClip, "game"))
    sounds = [AudioTrack("M", "音樂", clips=cut_up(pick, 150, AudioClip, "music")), AudioTrack("N", "旁白", clips=cut_up(pick, 40, AudioClip, "voice"))]
    project = SubtitleProject(media=StudioMedia(path=assets[0].canonical_source, duration_ms=STOP, width=64, height=36), media_pool=assets,
                              video_tracks=[video], audio_tracks=sounds)
    project.validate()
    own = next(track for track in project.audio_tracks if track.id not in ("M", "N"))
    project.studio_state["audio_master_mode"] = "mix_all"
    gains = {track.id: round(pick.uniform(-12, 3), 1) for track in project.audio_tracks}
    project.studio_state["audio_track_gain_db"] = gains
    project.studio_state["project_gain_db"] = pick.choice([0., -4.5])
    for track in project.audio_tracks[1:]:
        for clip in track.clips:
            clip.gain_db, clip.enabled = pick.choice([0., 0., -6., 3.]), pick.random() > .12
    fades = {}
    for track in (one for one in project.audio_tracks if one.id in ("M", "N")):
        joined = [(a, b) for a, b in zip(track.clips, track.clips[1:]) if a.timeline_out_ms == b.timeline_in_ms and b.source_in_ms > 300]
        for a, b in joined[::2]:
            length = pick.randrange(60, 200, 2)
            made = set_transition(project, "audio", track.id, a.id, b.id, duration_ms=length)
            assert made["duration_ms"] == length and (made["start_ms"] + made["end_ms"]) == 2 * a.timeline_out_ms
            fades.setdefault(a.id, []).append(("out", made["start_ms"], made["end_ms"]))
            fades.setdefault(b.id, []).append(("in", made["start_ms"], made["end_ms"]))
    return project, own, fades


def expected(project, media, own, fades):
    """只用時間軸上的資料，直接把每一段放到它的位置。"""
    at = lambda ms: round(ms * RATE / 1000)
    total, gains = np.zeros(at(STOP)), project.studio_state["audio_track_gain_db"]
    for track in project.audio_tracks:
        for clip in track.clips:
            if not clip.enabled:
                continue
            begin, end, shift = clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms - clip.timeline_in_ms
            for role, first, last in fades.get(clip.id, ()):
                begin, end = (first, end) if role == "in" else (begin, last)
            place = np.arange(at(begin), at(end))
            part = media.sounds[clip.asset_id][place + at(shift)] * 10 ** ((gains[track.id] + clip.gain_db) / 20)
            for role, first, last in fades.get(clip.id, ()):
                along = np.clip((place / RATE * 1000 - first) / (last - first), 0, 1)
                part = part * (np.sin if role == "in" else np.cos)(np.pi / 2 * along)
            total[place] += part
    return total * 10 ** (project.studio_state["project_gain_db"] / 20)


def listen(project, folder, start, stop=STOP, block=1777):
    """播放器實際送去喇叭的聲音，從任意位置開始播。"""
    spec = project_edl.describe(project, playback_plan(project))
    assert spec is not None and spec.sound is not None
    cache = AvSourceCache()
    pcm = ProjectPcm(project_edl.prepare(spec, folder), cache, SimpleNamespace(sample_rate=RATE, channels=1), start, stop)
    pieces = []
    try:
        while len(piece := pcm.read(block)):
            pieces.append(piece)
        assert not pcm.active, "播完後不再佔用素材檔"
        return np.concatenate(pieces)[:, 0] if pieces else np.zeros(0)
    finally:
        pcm.close()
        cache.close_all()


@pytest.mark.parametrize("seed", range(4))
def test_playback_from_any_point_is_exactly_the_timeline(media, tmp_path, seed):
    project, own, fades = build(media, seed)
    truth, pick = expected(project, media, own, fades), random.Random(seed)
    cuts = sorted({clip.timeline_in_ms for track in project.audio_tracks for clip in track.clips})
    for start in (0, pick.choice(cuts), pick.choice(cuts) + 1, pick.randrange(STOP), pick.randrange(STOP), STOP - 3):
        heard = listen(project, tmp_path, start, block=pick.choice([480, 1777, 24000]))
        assert len(heard) == len(truth) - start * 48
        np.testing.assert_allclose(heard, truth[start * 48:], atol=2e-4, err_msg=f"從 {start} ms 開始播")


@pytest.mark.parametrize("seed", range(4))
def test_the_exported_file_is_exactly_the_timeline(media, tmp_path, seed):
    project, own, fades = build(media, seed)
    truth, pick = expected(project, media, own, fades), random.Random(seed + 50)
    for number, (start, length) in enumerate([(0, STOP), (pick.randrange(100, 3000), 2000)]):
        job = RenderJob(project.media.path, "", str(tmp_path / f"{number}.wav"), settings=RenderSettings(output_kind="audio", container="wav", audio_bit_depth=16),
                        start_seconds=start / 1000, duration_seconds=length / 1000, audio_graph=capture_audio_graph(project))
        with wave.open(str(run_audio_job(FFMPEG, job))) as file:
            data = np.frombuffer(file.readframes(file.getnframes()), "<i2").reshape(-1, file.getnchannels()).astype(float) / 32768
        wanted = truth[start * 48:(start + length) * 48]
        assert len(data) == len(wanted)
        for channel in data.T:
            np.testing.assert_allclose(channel, wanted, atol=4e-4, err_msg=f"從 {start} ms 開始匯出")
