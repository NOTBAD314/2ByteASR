"""Offline H.264 / VFR fixtures with known source-time edges."""
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pytest

from twobyteasr.subtitle_rules.multimodal_context import (
    CaptionSpan, VisualContext, analyze_video, recommend_layout,
)


def encode(path, images, *, pts=None, fps=25):
    with av.open(str(path), "w") as mux:
        stream = mux.add_stream("libx264", rate=fps)
        stream.width, stream.height = 640, 360
        stream.pix_fmt = "yuv420p"
        stream.options = {"crf": "16", "preset": "veryfast", "threads": "2"}
        stream.time_base = stream.codec_context.time_base = Fraction(1, 1000)
        for i, image in enumerate(images):
            frame = av.VideoFrame.from_image(image)
            frame.pts = pts[i] if pts else round(i*1000/fps)
            frame.time_base = stream.codec_context.time_base
            mux.mux(stream.encode(frame))
        mux.mux(stream.encode())
    return path


def scene(color, name="", *, bar=False):
    image = Image.new("RGB", (640, 360), color)
    draw = ImageDraw.Draw(image)
    if name:
        font = Path("C:/Windows/Fonts/msyh.ttc")
        if font.exists():
            face = ImageFont.truetype(str(font), size=33)
        else:
            name = "Moon Blade" if "装备" in name else "Snow Harbor"
            face = ImageFont.load_default(size=30)
        draw.rectangle((40, 34, 390, 105), fill="#101010")
        draw.text((60, 43), name, font=face, fill="white")
    if bar:
        draw.rectangle((80, 270, 535, 300), fill="#fffef0")
        draw.rectangle((85, 275, 530, 295), fill="#111111")
        draw.rectangle((85, 275, 446, 295), fill="#dd3333")
    return image


def make_clip(path):
    return encode(path,
                  [scene("#163C70")]*10
                  + [scene("#163C70", "装备：月影剑", bar=True)]*15
                  + [scene("#b53525", "地点：白雪港")]*25
                  + [scene("#128326")]*25)


def test_real_pixels_and_local_popup(tmp_path):
    captured = []
    ctx = analyze_video(make_clip(tmp_path/"连麦.mp4"),
                        on_keyframe=lambda k, f: captured.append((k.at_ms, f.width, f.height)))
    assert ctx.frame_count == 75 and ctx.duration_ms == 3000
    assert ctx.cuts_ms == (1000, 2000)
    assert [k.at_ms for k in ctx.keyframes] == [t for t, w, h in captured if (w, h) == (640, 360)]
    assert {0, 400, 1000, 2000} <= {k.at_ms for k in ctx.keyframes}
    assert all(k.summary and 0 <= min(k.motion, k.sharpness, k.luma)
               <= max(k.motion, k.sharpness, k.luma) <= 1 for k in ctx.keyframes)
    assert all(k.transition for k in ctx.keyframes if k.at_ms in ctx.cuts_ms)
    assert len(ctx.safe_zones) == 1 and .26 <= ctx.safe_zones[0].bottom_ratio <= .32
    assert 400 <= ctx.safe_zones[0].start_ms <= 520
    assert ctx.safe_zones[0].end_ms <= 1000
    cues = [CaptionSpan("a", 0, 920), CaptionSpan("b", 920, 1880),
            CaptionSpan("c", 1040, 2160, "guest"), CaptionSpan("d", 960, 2040, "locked", True)]
    a, b, c, d = recommend_layout(ctx, cues)
    assert [(x.start_ms, x.end_ms) for x in (a, b, c, d)] == [
        (0, 1000), (1000, 2000), (1000, 2160), (960, 2040)]
    assert a.bottom_ratio > 0 and not any(x.bottom_ratio for x in (b, c, d))
    assert cues[0].end_ms == 920
    assert recommend_layout(ctx, cues, frames=1)[0].end_ms == 920


@pytest.mark.parametrize("flash", (1, 2, 3))
def test_no_double_cut_on_brief_flash_or_letterbox(tmp_path, flash):
    letterbox = scene("#3163AA")
    ImageDraw.Draw(letterbox).rectangle((0, 290, 639, 359), fill="black")
    path = encode(tmp_path/"flash.mkv", [letterbox]*10+[scene("white")]*flash+[letterbox]*12)
    ctx = analyze_video(path)
    assert ctx.cuts_ms == () and ctx.flashes == ((400, (10+flash)*40),)
    assert ctx.safe_zones == ()


def test_real_variable_pts_do_not_guess_nominal_frame_step(tmp_path):
    stamps = [0, 40, 100, 190, 260, 330, 420, 500, 570, 600, 660, 710, 800, 860]
    ctx = analyze_video(encode(tmp_path/"vfr.mkv", [scene("#246")] * 7 + [scene("#ba3")] * 7,
                               pts=stamps))
    assert ctx.pts_ms == tuple(stamps) and ctx.cuts_ms == (500,)
    assert recommend_layout(ctx, [CaptionSpan("a", 0, 260)])[0].end_ms == 500
    assert recommend_layout(ctx, [CaptionSpan("b", 0, 259)])[0].end_ms == 259
    assert recommend_layout(ctx, [CaptionSpan("c", 660, 860)])[0].start_ms == 500


def test_lock_short_cues_and_preexisting_overlap_keep_lanes():
    ctx = VisualContext(2000, (1000,), pts_ms=tuple(range(0, 2000, 40)))
    cues = [CaptionSpan("a", 0, 960), CaptionSpan("b", 960, 1600, protected=True),
            CaptionSpan("c", 960, 1040, lane="other")]
    assert [(x.start_ms, x.end_ms) for x in recommend_layout(ctx, cues)] == [(0, 960), (960, 1600), (960, 1040)]
    with pytest.raises(ValueError):
        recommend_layout(ctx, cues, frames=4)
    with pytest.raises(ValueError):
        recommend_layout(ctx, [CaptionSpan("invalid", 80, 80)])


def test_range_cancel_and_changing_source(tmp_path):
    path = make_clip(tmp_path/"sample.mp4")
    ctx = analyze_video(path, start_ms=520, end_ms=1980)
    assert ctx.pts_ms[0] == 520 and ctx.duration_ms == 1980
    assert ctx.cuts_ms == (1000,)
    with pytest.raises(InterruptedError):
        analyze_video(path, cancelled=lambda: True)
    with pytest.raises(ValueError):
        analyze_video(path, start_ms=2000, end_ms=2000)
    with pytest.raises(ValueError):
        analyze_video(path, start_ms=5000)


def test_no_cut_during_fast_pan(tmp_path):
    textured = np.random.default_rng(4).integers(0, 256, size=(90, 160, 3), dtype=np.uint8)
    def frames():
        for i in range(20):
            yield Image.fromarray(np.roll(textured, 5*i, axis=1)).resize((640, 360), Image.Resampling.NEAREST)
    ctx = analyze_video(encode(tmp_path/"pan.mp4", frames()))
    assert not ctx.cuts_ms
    assert not ctx.safe_zones


def test_nested_speech_cannot_be_extended_under_a_longer_cue():
    ctx = VisualContext(2000, (1000, 1200), pts_ms=tuple(range(0, 2000, 40)))
    cues = [CaptionSpan("a", 1008, 1726), CaptionSpan("b", 1045, 1540),
            CaptionSpan("c", 1054, 1101), CaptionSpan("d", 1515, 1889)]
    assert [(c.start_ms, c.end_ms) for c in recommend_layout(ctx, cues)] == [
        (c.start_ms, c.end_ms) for c in cues]


def test_text_dialogue_band_without_a_box(tmp_path):
    image = scene("#123456")
    draw = ImageDraw.Draw(image)
    draw.text((99, 278), "The city gates are closing.", fill="white", font=ImageFont.load_default(size=32))
    ctx = analyze_video(encode(tmp_path/"subtitles.mkv", [image]*25))
    assert len(ctx.safe_zones) == 1 and .20 <= ctx.safe_zones[0].bottom_ratio <= .30


def test_media_changed_during_scan_is_not_publishable(tmp_path):
    import os
    path = make_clip(tmp_path/"stale.mp4")

    def touch(info, frame):
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns+2_000_000_000))

    with pytest.raises(RuntimeError, match="changed"):
        analyze_video(path, on_keyframe=touch)
