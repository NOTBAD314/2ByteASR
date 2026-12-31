"""Bounded, ordered cuts and static frame windows use the same export clock."""
from fractions import Fraction
from types import SimpleNamespace
import pytest
from twobyteasr.exports import native_frame_windows as native
from twobyteasr.exports import gpu_caption_layers as layers
from twobyteasr.exports.export_filtergraph import _shared_cut_input
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job


@pytest.mark.parametrize("kind", ["plain","overlap","gap","mixed","reverse","retime","marker","late","fraction",
                                  "speed","unverified","shape","vfr","legacy","beyond","damaged"])
def test_shared_decoder_guards(kind, tmp_path, monkeypatch):
    source = tmp_path / "short.mp4"
    source.write_bytes(b"synthetic probe only")
    assets = {"x": {"canonical_source": str(source)}}
    job = RenderJob(str(source), "", str(tmp_path/"out.mp4"), RenderSettings(encoder="h264_nvenc"),
                    export_context={"delivery_mode": "auto"})
    clips = [dict(asset_id="x", source_in_ms=u, source_out_ms=u+b-a,
                  timeline_in_ms=a, timeline_out_ms=b) for a,b,u in [(0,3000,0),(3000,6000,4000),(6000,10000,8000)]]
    mid = clips[1]
    if kind=="overlap": mid.update(timeline_in_ms=2999)
    if kind=="gap": mid.update(timeline_in_ms=3100, source_in_ms=4100)
    if kind=="mixed": mid.update(asset_id="other")
    if kind=="reverse": mid.update(source_in_ms=0,source_out_ms=3000)
    if kind=="retime": mid.update(playback_rate=.75)
    if kind=="marker": mid.update(effects={"redactions":[1]})
    if kind=="late": clips[-1].update(source_in_ms=60000,source_out_ms=64000)
    if kind=="fraction": mid.update(source_in_ms=4001,source_out_ms=7001)
    if kind=="speed": job.settings.encoder="libx264"
    if kind=="legacy": job.export_context["video_preroll"]="legacy"
    def shape(*args, **kwargs):
        if kind=="damaged": raise ValueError("invalid sample table")
        if kind=="unverified": return None
        return (1280 if kind=="shape" else 1920,1080,9 if kind=="beyond" else 12,1,Fraction(60),kind!="vfr")
    monkeypatch.setattr(native, "_stream_shape", shape)
    got = _shared_cut_input(job,clips,assets,Fraction(1,4),Fraction(60),480,(1920,1080))
    if kind=="plain":
        assert got==(str(source),[(15,180),(240,420),(480,615)])
    else:
        assert got is None


def test_cancel_before_launch_leaves_no_output(tmp_path):
    dst = tmp_path / "never-publish.mp4"
    job = RenderJob("", "", str(dst), RenderSettings(encoder="h264_nvenc"))
    with pytest.raises(InterruptedError):
        run_render_job("ffmpeg",job,cancelled=lambda:True)
    assert not dst.exists()


def test_16s_no_expansion_for_animation_or_override(tmp_path, monkeypatch):
    monkeypatch.delenv(layers.SWITCH, raising=False)
    monkeypatch.delenv("TWOBYTEASR_CAPTION_STRIP", raising=False)
    ass = tmp_path/"captions.ass"
    text = ("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Text\n")
    ass.write_text(text, encoding="utf8")
    job = SimpleNamespace(settings=RenderSettings(encoder="h264_nvenc"), duration_seconds=16,
                          start_seconds=.25,ass_path=ass,export_context={})
    spec = dict(width=1920,height=1080,fps=60,regular=True)
    assert layers._short_static_clip(job,spec)
    job.duration_seconds=16.1
    assert not layers._short_static_clip(job,spec)
    job.duration_seconds=16
    job.export_context["caption_layers"]=True
    assert not layers._short_static_clip(job,spec)
    job.export_context.clear()
    ass.write_text(text.replace(",,Text",r",,{\fad(20,20)}Text"),encoding="utf8")
    assert not layers._short_static_clip(job,spec)
