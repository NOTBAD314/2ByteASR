"""匯出設定選了 10 位元，就算改用系統內建的硬體編碼器也要是 10 位元，不能悄悄變成 8 位元。"""
import pytest

from twobyteasr.exports import studio_render
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, build_render_command


def pixel_format(command):
    return command[len(command) - 1 - command[::-1].index("-pix_fmt") + 1]


@pytest.mark.parametrize("encoder", ["libx265", "hevc_nvenc", "hevc_qsv", "hevc_amf", "hevc_mf"])
def test_chosen_depth_reaches_the_encoder(tmp_path, monkeypatch, encoder):
    media, ass, out = tmp_path / "source.mp4", tmp_path / "subtitle.ass", tmp_path / "out.mp4"
    media.write_bytes(b"0")
    ass.write_text("[Script Info]\n", "utf-8")
    monkeypatch.setattr(studio_render, "select_encoder", lambda *_a, **_k: encoder)
    for chosen, sent in (("yuv420p10le", "yuv420p10le"), ("yuv420p", "nv12" if encoder == "hevc_mf" else "yuv420p")):
        settings = RenderSettings(codec="hevc", encoder=encoder, pixel_format=chosen, audio_codec="none")
        assert pixel_format(build_render_command(tmp_path / "ffmpeg.exe", RenderJob(str(media), str(ass), str(out), settings))) == sent
