"""Guard the short-window routes without requiring an NVIDIA adapter."""
from types import SimpleNamespace as NS
import pytest
from twobyteasr.exports import gpu_caption_layers as layers
from twobyteasr.exports import precise_clock, video_seek_window as seek
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


def _job():
    return RenderJob("source.mp4", "", "out.mp4", RenderSettings(encoder="h264_nvenc", fps=60),
                     start_seconds=.25, duration_seconds=8,
                     direct_video_graph={"video_tracks": [{"clips": [{}, {}]}]})


def test_short_native_route_keeps_matrix_and_explicit_choices(tmp_path, monkeypatch):
    job = _job()
    for key in (layers.SWITCH, "TWOBYTEASR_CAPTION_STRIP"):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "plain.ass"
    job.ass_path = str(path)
    plain = ("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
             "Dialogue: 0,0:00:00.65,0:00:02.05,Default,,0,0,0,,Test\n")
    path.write_text(plain, encoding="utf8")
    spec = dict(device_key=(str(tmp_path / "ffmpeg"), 0, "cuda"),
                width=1920, height=1080, fps=60, regular=True, color_signature=(0, 1, 2, 2))
    assert layers.planned(job, spec, "ass", tmp_path) is None
    assert job.completion_metadata["caption_route"]["reason"] == "short_native"
    assert spec["native_caption_colour"] == "setparams=colorspace=bt709,"
    for change in (dict(width=3840), dict(height=720), dict(fps=30), dict(regular=False)):
        assert not layers._short_static_clip(job, dict(spec, **change))
    job.duration_seconds = 20
    assert not layers._short_static_clip(job, spec)
    job.duration_seconds = 8
    for key in ("caption_layers", "caption_strip"):
        for choice in (False, True):
            job.export_context[key] = choice
            assert not layers._short_static_clip(job, spec)
        del job.export_context[key]
    monkeypatch.setenv(layers.SWITCH, "1")
    assert not layers._short_static_clip(job, spec)
    monkeypatch.delenv(layers.SWITCH)
    for code in (r"{\fad(90,90)}", r"{\move(0,0,20,20)}", r"{\kf11}", r"{\t(0,80,\fs25)}"):
        path.write_text(plain.replace("Test", code + "Test"), encoding="utf8")
        assert not layers._short_static_clip(job, spec)


@pytest.mark.parametrize("mode", ["verified", "uncertain", "retime", "legacy", "vfr", "gap", "wrong_origin", "single"])
def test_shorter_preroll_requires_both_proofs(monkeypatch, mode):
    job = _job()
    clips = job.direct_video_graph["video_tracks"][0]["clips"]
    if mode == "single":
        clips.pop()
    if mode == "retime":
        clips[1]["playback_rate"] = 2
    if mode == "legacy":
        job.export_context["video_preroll"] = "legacy"
    monkeypatch.setattr(precise_clock, "aligned_stamp", lambda path, t, fps: None if mode == "vfr" else t)
    reader = NS(evidence=lambda *args: None if mode == "uncertain" else (
        "h264", int(mode == "wrong_origin"), 0., [2., 6.] if mode == "gap" else [3.95, 4.02]))
    assert seek.video_seek_window("ffmpeg", job, "source.mp4", 4, reader=reader) == (3 if mode == "verified" else 0)
    assert seek.video_seek_window("ffmpeg", job, "source.flv", 4, reader=reader) == 0


@pytest.mark.parametrize("source,legacy", [("//server/media/input.mp4",False),("local.mp4",True)])
def test_short_cut_skips_index_for_network_or_legacy(monkeypatch, source, legacy):
    job = _job()
    if legacy:
        job.export_context["video_preroll"] = "legacy"
    def no_index(*args):
        pytest.fail("unexpected seek index")
    monkeypatch.setattr(precise_clock, "aligned_stamp", no_index)
    assert seek.video_seek_window("ffmpeg", job, source, 4, reader=NS(evidence=no_index)) == 0
