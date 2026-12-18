"""A fading blade should cover the same preview pixels as the 1080p export."""
from io import BytesIO

from PIL import Image

from twobyteasr.caption_design.theme_direction_preview import render_motion_preview


def test_downsample_after_render_keeps_last_sparse_alpha(tmp_path, monkeypatch):
    from twobyteasr.system import processes
    from twobyteasr.playback import audio_engine
    monkeypatch.setattr(processes, "run_hidden_subprocess", lambda *args, **kwargs: None)
    monkeypatch.setattr(audio_engine, "studio_ffmpeg_path", lambda: "ffmpeg")
    source = Image.new("RGBA", (1920, 1080))
    source.paste((123, 63, 19, 255), (684, 502, 1626, 772))
    source.putpixel((1819, 440), (235, 160, 90, 128))
    png = BytesIO()
    source.save(png, "PNG")

    class Renderer:
        def live_set(self, html, *, width, height):
            assert (width, height) == source.size

        def live_pause(self, **kwargs):
            return png.getvalue()

    info = render_motion_preview(Renderer(), "", tmp_path, "test", duration_ms=100)
    assert info["context"]["viewport"] == [960, 540]
    with Image.open(tmp_path / "test-transparent/0002.png") as got:
        expected = source.resize((960, 540), Image.Resampling.BOX)
        assert got.size == expected.size and got.tobytes() == expected.tobytes()
        assert got.getpixel((909, 220))[3] == 32
