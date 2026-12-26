"""取消匯出後，背景不可以留下還在跑的編碼或解碼程序（歷史問題：取消匯出後程序殘留）。

用一個「怎樣都不自己結束」的替身程序代替 FFmpeg，所以沒有裝 FFmpeg 的電腦也能檢查。
"""
import subprocess
import sys

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import export_validation, video_export
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

STUCK = [sys.executable, "-c", "import sys, time; sys.stdin.read(); time.sleep(120)"]


@pytest.fixture
def started(monkeypatch):
    """把每個啟動的子程序換成卡住的替身並記下來；測試結束後一定收掉。"""
    app = QApplication.instance() or QApplication([])
    children = []

    def start(_command, *, purpose, **options):
        child = subprocess.Popen(STUCK, **{"stdin": subprocess.DEVNULL, **options})
        children.append(child)
        return child

    monkeypatch.setattr(video_export, "popen_hidden_subprocess", start)
    monkeypatch.setattr(export_validation, "popen_hidden_subprocess", start)
    yield children
    for child in children:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
    del app


def test_cancelling_the_picture_export_ends_its_encoder(started, tmp_path):
    graph = dict(media_pool=[], video_tracks=[dict(id="V1", clips=[])], width=64, height=36, fps=10, duration_ms=2000)
    job = RenderJob("", "", str(tmp_path / "out.mkv"), RenderSettings(width=64, height=36, fps=10, audio_codec="none"),
                    duration_seconds=2, video_graph=graph)
    with pytest.raises(InterruptedError):
        video_export.compose_video("ffmpeg", job, tmp_path / "out.mkv", cancelled=lambda: bool(started))
    assert len(started) == 1
    assert started[0].poll() is not None


def test_cancelling_the_film_check_ends_its_decoder(started, tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(b"film")
    with pytest.raises(InterruptedError):
        export_validation._checked_decode(["ffmpeg"], film, cancelled=lambda: bool(started), timeout=30, purpose="check")
    assert len(started) == 1
    assert started[0].poll() is not None
    assert [path.name for path in tmp_path.iterdir()] == ["film.mp4"]


def test_a_check_that_takes_too_long_ends_its_decoder(started, tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(b"film")
    with pytest.raises(RuntimeError):
        export_validation._checked_decode(["ffmpeg"], film, cancelled=None, timeout=0.1, purpose="check")
    assert started[0].poll() is not None
