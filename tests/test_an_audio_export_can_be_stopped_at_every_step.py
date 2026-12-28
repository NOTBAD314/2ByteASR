"""匯出聲音時，不管在哪一次檢查「有沒有按取消」時按下去，都要停下來：原本的檔案不動、沒有暫存、沒有還在跑的程序。

不靠進度訊息決定何時按取消，所以電腦快慢、ffmpeg 版本都不影響結果。
"""
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from tests.test_audio_export_delivers_or_leaves_nothing import heard, leftovers, running, tone
from twobyteasr.exports import audio_delivery
from twobyteasr.exports.audio_delivery import run_audio_job
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.system.platform_media import ffmpeg_tool


FFMPEG = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
OLD = b"the previous version"


@pytest.fixture
def job(tmp_path):
    source = tone(tmp_path / "素材.wav", 440, 3)
    (tmp_path / "成品").mkdir()
    layer = dict(source_path=source, timeline_in_ms=0, timeline_out_ms=1000, source_in_ms=0, source_out_ms=1000, playback_rate=1, gain_db=0, stream_index=0)
    job = RenderJob(source, "", str(tmp_path / "成品" / "聲音.wav"), settings=RenderSettings(output_kind="audio", container="wav", audio_bit_depth=16), start_seconds=0, duration_seconds=1, audio_graph={"segments": [layer]})
    Path(job.output_path).write_bytes(OLD)
    job.overwrite_existing = True
    return job


class PressedAt:
    """第幾次檢查時，使用者已經按了取消。"""

    def __init__(self, number):
        self.left = number

    def __call__(self):
        self.left -= 1
        return self.left < 0


def test_stopping_at_any_moment_keeps_the_previous_file(job):
    target, stopped = Path(job.output_path), 0
    for number in range(400):
        pressed = PressedAt(number)
        try:
            run_audio_job(FFMPEG, job, cancelled=pressed)
        except InterruptedError:
            stopped += 1
            assert target.read_bytes() == OLD and leftovers(job) == [] and running() == [] and "output_path" not in job.completion_metadata, number
            continue
        break                                                       # 檢查次數已經用完：這一次完整做完
    assert pressed.left >= 0 and stopped >= 5 and leftovers(job) == []
    assert abs(heard(target, .1, .9)[0] - 440) < 2


@pytest.mark.parametrize("step", ["encode", "verify"])
def test_stopping_does_not_wait_for_the_running_program(job, monkeypatch, step):
    """編碼或驗證跑很久時按取消：馬上停，那個程序也結束。"""
    long = replace(job, start_seconds=0, duration_seconds=1)
    start, seen = audio_delivery.popen_hidden_subprocess, []

    def slow(command, **options):
        process = start([*command[:1], "-hide_banner", "-loglevel", "error", "-re", "-f", "lavfi", "-i", "anullsrc", "-t", "60", "-f", "null", "-"] if ("null" in command) == (step == "verify") else command, **options)
        seen.append((("null" in command) == (step == "verify"), process))
        return process
    monkeypatch.setattr(audio_delivery, "popen_hidden_subprocess", slow)

    def pressed():
        return any(held and process.poll() is None for held, process in seen)
    with pytest.raises(InterruptedError):
        run_audio_job(FFMPEG, long, cancelled=pressed)
    assert seen[-1][0] and seen[-1][1].poll() is not None and running() == [] and leftovers(job) == [] and Path(job.output_path).read_bytes() == OLD
