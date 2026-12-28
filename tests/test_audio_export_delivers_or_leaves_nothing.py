"""匯出聲音：成功就是完整、正確的檔案；取消或失敗時，原本的檔案原封不動，也不留下暫存或還在跑的程序。

用真的 ffmpeg。先找產品附帶的 Windows 版，再找系統裡的，所以 Linux 與 CI 也會真的執行。
"""
import os
import shutil
import wave
from pathlib import Path

import numpy as np
import psutil
import pytest

from twobyteasr.exports import audio_delivery
from twobyteasr.exports.audio_delivery import probe_audio, run_audio_job
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
FFMPEG = str(BUNDLED) if BUNDLED.is_file() and os.name == "nt" else shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
RATE = 48000


def tone(path, frequency, seconds, level=.5):
    samples = (np.sin(2 * np.pi * frequency * np.arange(int(RATE * seconds)) / RATE) * level * 32767).astype("<i2")
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(RATE)
        file.writeframes(samples.tobytes())
    return str(path)


@pytest.fixture
def job(tmp_path):
    """0–1 秒 440 Hz；1–1.5 秒沒有聲音；1.5–3 秒 880 Hz，小聲 6 dB。"""
    low, high = tone(tmp_path / "低音 素材.wav", 440, 20), tone(tmp_path / "高音 素材.wav", 880, 20)

    def layer(source, start, end, source_start, gain=0):
        return dict(source_path=source, timeline_in_ms=start, timeline_out_ms=end, source_in_ms=source_start,
                    source_out_ms=source_start + end - start, playback_rate=1, gain_db=gain, stream_index=0)
    (tmp_path / "成品").mkdir()
    return RenderJob(low, "", str(tmp_path / "成品" / "我的 聲音.wav"), settings=RenderSettings(output_kind="audio", container="wav", audio_bit_depth=16),
                     start_seconds=0, duration_seconds=3,
                     audio_graph={"segments": [layer(low, 0, 1000, 5000), layer(high, 1500, 3000, 700, -6)]})


def heard(path, start, end):
    """這一段最主要的頻率與音量。"""
    with wave.open(str(path)) as file:
        assert file.getframerate() == RATE and file.getnchannels() == 1
        data = np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(float) / 32768
    part = data[round(start * RATE):round(end * RATE)]
    return float(np.fft.rfftfreq(len(part), 1 / RATE)[np.argmax(abs(np.fft.rfft(part)))]), float(np.sqrt(np.mean(part ** 2)))


def leftovers(job):
    return [p.name for p in Path(job.output_path).parent.iterdir() if p != Path(job.output_path)]


def running():
    return [p.name() for p in psutil.Process().children(recursive=True) if "ffmpeg" in p.name().lower() or "ffprobe" in p.name().lower()]


def test_the_delivered_file_is_what_the_timeline_says(job):
    reported, traced = [], []
    output = run_audio_job(FFMPEG, job, cancelled=lambda: False, progress=reported.append, trace=lambda name, value: traced.append(name))
    assert output == Path(job.output_path).resolve() and output.is_file() and leftovers(job) == []
    seconds = float(probe_audio(FFMPEG, output)["streams"][0]["duration"])
    assert abs(seconds - 3) < .001
    frequency, level = heard(output, .1, .9)
    assert abs(frequency - 440) < 2 and abs(level - .5 / 2 ** .5) < .01
    assert heard(output, 1.02, 1.48)[1] < 1e-4, "空白處不可以漏出聲音"
    frequency, quiet = heard(output, 1.6, 2.9)
    assert abs(frequency - 880) < 2 and abs(quiet / level - 10 ** (-6 / 20)) < .01
    # 切點準確：邊界前後 5 毫秒就要分得出有聲無聲
    assert heard(output, .99, .999)[1] > .1 and heard(output, 1.001, 1.01)[1] < .01
    assert heard(output, 1.49, 1.499)[1] < .01 and heard(output, 1.501, 1.511)[1] > .05
    assert float(reported[-1]["percent"]) == 100 and traced[-1] == "audio_completed"
    assert job.completion_metadata["output_path"] == str(output)


def test_a_range_in_the_middle_starts_at_the_right_sound(job):
    job.start_seconds, job.duration_seconds = .75, 1
    output = run_audio_job(FFMPEG, job)
    with wave.open(str(output)) as file:
        assert abs(file.getnframes() - RATE) <= 1
    assert abs(heard(output, .01, .24)[0] - 440) < 5 and heard(output, .26, .74)[1] < 1e-4 and abs(heard(output, .76, .99)[0] - 880) < 5


class StopAt:
    """在使用者看到某個階段的訊息那一刻按取消。"""

    def __init__(self, stage):
        self.stage, self.now = stage, stage == "before anything"

    def progress(self, value):
        self.now = self.now or self.stage in value.get("message", "")

    def __call__(self):
        return self.now


def at_playing_speed(monkeypatch):
    """讓 ffmpeg 讀得和播放一樣快：不然快的電腦在顯示進度之前就做完了，沒有機會按取消。"""
    start = audio_delivery.popen_hidden_subprocess

    def slower(command, **options):
        if "-i" in command:  # ffprobe 只看檔案資訊，照舊
            first = command.index("-i")
            command = [*command[:first], "-re", *command[first:]]
        return start(command, **options)
    monkeypatch.setattr(audio_delivery, "popen_hidden_subprocess", slower)


@pytest.mark.parametrize("stage", ["before anything", "准备", "正在处理工程音轨", "正在验证完整音频", "正在校验完整音频"])
@pytest.mark.parametrize("previous", [None, b"the previous version"], ids=["new file", "replacing"])
def test_cancelling_keeps_the_previous_file(job, stage, previous, monkeypatch):
    at_playing_speed(monkeypatch)
    target = Path(job.output_path)
    if previous is not None:
        target.write_bytes(previous)
        job.overwrite_existing = True
    if "处理工程" in stage:  # 夠長，才會在編碼途中看到進度
        job.duration_seconds = 600
        job.audio_graph["segments"][0].update(timeline_out_ms=600_000, source_in_ms=0, source_out_ms=600_000)
    stop = StopAt(stage)
    with pytest.raises(InterruptedError):
        run_audio_job(FFMPEG, job, cancelled=stop, progress=stop.progress)
    assert stop.now and running() == []
    assert (target.read_bytes() if target.exists() else None) == previous
    assert leftovers(job) == [] and "output_path" not in job.completion_metadata


def test_an_existing_file_is_only_replaced_on_request(job):
    target = Path(job.output_path)
    target.write_bytes(b"the previous version")
    with pytest.raises(FileExistsError):
        run_audio_job(FFMPEG, job)
    assert target.read_bytes() == b"the previous version"
    job.overwrite_existing = True
    run_audio_job(FFMPEG, job)
    assert abs(heard(target, .1, .9)[0] - 440) < 2


@pytest.mark.parametrize("problem", ["missing sound", "not a sound", "wrong name", "nothing in range", "no length"])
def test_a_failed_export_leaves_the_previous_file(job, tmp_path, problem):
    target = Path(job.output_path)
    target.write_bytes(b"the previous version")
    job.overwrite_existing = True
    if problem == "missing sound":
        job.audio_graph["segments"][1]["source_path"] = str(tmp_path / "不見了.wav")
    elif problem == "not a sound":
        (tmp_path / "壞檔.wav").write_bytes(b"not audio at all" * 100)
        job.audio_graph["segments"][1]["source_path"] = str(tmp_path / "壞檔.wav")
    elif problem == "wrong name":
        job.settings.container = "flac"
    elif problem == "nothing in range":
        job.start_seconds = 100
    else:
        job.duration_seconds = 0
    with pytest.raises(Exception) as caught:
        run_audio_job(FFMPEG, job)
    assert str(caught.value) and not isinstance(caught.value, InterruptedError)
    assert target.read_bytes() == b"the previous version" and leftovers(job) == [] and running() == []
