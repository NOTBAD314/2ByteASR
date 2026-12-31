from types import SimpleNamespace
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
from twobyteasr.playback.secondary_video_process import SecondaryVideoSource
from twobyteasr.playback.video_compositor import VideoCompositionScene


def test_paused_edit_can_move_source_time_back_without_a_clock_seek():
    app = QApplication.instance() or QApplication([])
    player = SecondaryVideoSource()
    player._suspended = False
    player._epoch, player._published_epoch = 4, 3
    player._image_generation = player.generation
    player.pts_ms = 600
    frame = SimpleNamespace(epoch=4, generation=player.generation, path="", width=2, height=2,
                            pixels=bytes(16), pts_ms=100, requested_ms=100, raw_pts=0, raw_dts=0,
                            time_base=1, decoded_at=0, received_at=0)
    player._pipe = SimpleNamespace(watchdog=lambda: None, take_frame=lambda: frame)
    player._poll()
    player._pipe = None
    assert player.pts_ms == 100 and player._published_epoch == 4


def test_overlay_never_published_on_black_while_base_is_pending():
    app = QApplication.instance() or QApplication([])
    scene = VideoCompositionScene()
    scene.resize(160, 90)
    scene._paused = scene._composes_base = True
    scene._layers = [dict(clip_id=k, track_id=k, source_w=160, source_h=90, transform={}, effects={})
                     for k in ("base", "top")]
    def runtime(color):
        image = QImage(160, 90, QImage.Format.Format_ARGB32)
        image.fill(QColor(color))
        return SimpleNamespace(image=image, pts_ms=0, generation=1, _image_generation=1, frame_end_ms=40)
    scene._players = {"base":runtime("red"), "top":runtime("transparent")}
    scene._render_composition()
    assert scene._native_frames[0].pixelColor(1,1) == QColor("red")
    scene._players["base"].image = QImage()
    scene._render_composition()
    assert scene._native_frames[0].pixelColor(1,1) == QColor("red")
    scene._project_ms = 500
    scene._render_composition()
    assert scene._native_frames[0].isNull()
    scene._players.clear()
    scene.deleteLater()


def test_real_paused_retime(tmp_path):
    import shutil
    import time
    import pytest
    from twobyteasr.system.processes import run_hidden_subprocess
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required for the two-colour fixture")
    path = str(tmp_path / "retime.mkv")
    run_hidden_subprocess([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x90:r=30:d=1",
                           "-f", "lavfi", "-i", "color=blue:s=160x90:r=30:d=1", "-filter_complex",
                           "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", path],
                          purpose="paused edit fixture", check=True, timeout=10)
    app = QApplication.instance() or QApplication([])
    player = SecondaryVideoSource()
    try:
        player.prepare(path)
        for target in (1500, 200, 167):
            player.request_frame(target, paused=True, seek_token=7)
            deadline = time.monotonic()+5
            while time.monotonic() < deadline and abs(player.pts_ms-target) > 20:
                app.processEvents()
                time.sleep(.005)
            assert abs(player.pts_ms-target) <= 20
            color = player.image.pixelColor(40,40)
            assert (color.red() if target < 1000 else color.blue()) > 240
    finally:
        player.close()
