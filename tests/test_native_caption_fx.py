"""Interactive / exported images from the real opt-in extension, including 4K.

Run after cargo build --release --locked in native/tb_caption_fx. GPU tests
are opt-in so a source checkout with the flag off needs no native extension.
"""
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import os
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

from twobyteasr.caption_design.caption_kits import compose
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
from twobyteasr.rendering import native_caption_fx as fx
from twobyteasr.rendering.advanced_live_renderer import render_live_snapshot
from twobyteasr.rendering.advanced_preview import AdvancedPreviewCache
from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
from twobyteasr.rendering.caption_fx_compiler import compile_caption_fx_project, compile_caption_fx_scene
from twobyteasr.rendering.live_web_preview import prepare_web_configuration
from twobyteasr.rendering.renderer_service import LiveRendererSession
from twobyteasr.exports.studio_render import RenderJob, RenderSettings

gpu = pytest.mark.skipif(not fx.enabled(), reason="opt-in hardware suite")


@pytest.fixture(scope="module", autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def project():
    p = SubtitleProject(media=StudioMedia("none.mp4", width=1920, height=1080, duration_ms=800),
        cues=[StudioCue("a", 0, 800, "😀𠮷野家 一起出发", style_id="fx", effect_id="bounce")])
    p.style_recipes["fx"] = dict(name="FX", engine="remotion",
        typography=dict(fontFamily="Source Han Sans SC Medium", fontSize=64),
        colors=dict(fill=dict(type="linear", angle=90, stops=[
            dict(pos=0, color="#FFE6FBFF"), dict(pos=1, color="#FFFFFFFF")])),
        outline=dict(layers=[dict(color="#FF121B37", width=4), dict(color="#FF193958", width=2)],
                     shadow=dict(color="#A0000000", offset_y=4, blur=6)),
        effects=dict(glow=dict(color="#FF1CC8EC", opacity=.72, radius=14)))
    p.effects["bounce"] = dict(entry=dict(type="char_pop", duration=340),
                               exit=dict(type="char_drop_out", duration=180),
                               loop=dict(type="loop_wave", duration=440))
    return p


def test_disabled_by_default_does_not_load_extension(monkeypatch):
    monkeypatch.delenv("TWOBYTEASR_NATIVE_CAPTION_FX", raising=False)
    monkeypatch.setattr(fx, "_extension", lambda: pytest.fail("attempted to load native library"))
    s = build_visual_cue_snapshot(project(), "a", width=640, height=360)
    assert not fx.enabled()
    assert fx.try_live_snapshot(s, width=640, height=360) is None
    assert not render_live_snapshot(s, width=640, height=360, word_time_ms=200).isNull()
    with pytest.raises(fx.NativeCaptionFxUnavailable):
        fx.NativeCaptionFxRenderer(compile_caption_fx_scene(s))


def test_missing_library_and_unsupported_recipe_keep_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("TWOBYTEASR_NATIVE_CAPTION_FX", "1")
    monkeypatch.setattr(fx, "_preview", lambda: fx._Preview())
    def missing():
        raise ImportError("extension absent")
    monkeypatch.setattr(fx, "_extension", missing)
    snapshot = build_visual_cue_snapshot(project(), "a", width=640, height=360)
    info = {}
    assert not render_live_snapshot(snapshot, width=640, height=360,
                                    diagnostics=info, word_time_ms=300).isNull()
    assert "extension absent" in info["caption_fx_fallback"]
    called = []
    monkeypatch.setattr(AdvancedRendererBackend, "require_available",
                        lambda self: called.append("remotion"))
    monkeypatch.setattr(AdvancedRendererBackend, "_render_prepared",
                        lambda self, *a: called.append("browser-render") or Path(a[2].output_path))
    job = RenderJob("none.mp4", "", str(tmp_path/"out.mp4"), RenderSettings(width=640, height=360, fps=60))
    p = project()
    # Exercise the unwrapped routing boundary. Publication is tested separately.
    import inspect
    render = inspect.unwrap(AdvancedRendererBackend.render)
    notes = []
    render(AdvancedRendererBackend(), p, "ffmpeg", job, trace=lambda k, v: notes.append((k, v)))
    assert called == ["remotion", "browser-render"]
    assert any(k == "native_caption_fx_fallback" and "extension absent" in v["reason"] for k, v in notes)


def test_cancellation_cannot_route_to_remotion(monkeypatch, tmp_path):
    monkeypatch.setenv("TWOBYTEASR_NATIVE_CAPTION_FX", "1")
    with pytest.raises(InterruptedError):
        fx.try_export_overlay(project(), "ffmpeg", object(), tmp_path, cancelled=lambda: True)
    assert not list(tmp_path.iterdir())


def test_clipped_fractional_fps_frame_window_matches_actual_grid():
    scene = compile_caption_fx_scene(dict(name="clock"), text="a", fps="30000/1001", duration_ms=800)
    for n in [0, 1, 2, 17, 21, 180000]:
        at = scene.frame_time_us(n)
        assert fx._first_frame(scene, at) == n
        assert fx._first_frame(scene, at+1) == n+1
    assert fx._windows(scene) == [(0, 23)]


@gpu
def test_all_48_4k_frames_from_distinct_sessions_and_real_live_entry():
    p = project()
    s = build_visual_cue_snapshot(p, "a", width=3840, height=2160, fps=60)
    scene = compile_caption_fx_project(p, width=3840, height=2160, fps=60, advanced_only=True)
    assert not scene.reason
    renderer = fx.NativeCaptionFxRenderer(scene)
    assert not renderer.adapter
    checked = 0
    for n, raw in enumerate(renderer.frames()):
        assert len(raw) == 3840*2160*4
        metrics = {}
        preview = render_live_snapshot(s, width=3840, height=2160, word_time_ms=n*1000/60, diagnostics=metrics)
        assert metrics["renderer"] == "native-caption-fx"
        assert metrics["time_us"] == scene.frame_time_us(n)
        assert memoryview(preview.constBits()) == raw, n
        if n == 24:
            pixels = np.frombuffer(raw, np.uint8).reshape(2160, 3840, 4)
            a = pixels[:, :, 3]
            assert a.max() == 255 and np.count_nonzero(a) > 10000
            assert not a[:30].any() and not a[-30:].any()
            assert not a[:, :60].any() and not a[:, -60:].any()
            assert not pixels[:, :, :3][a == 0].any()
        checked += 1
    assert checked == 48 and renderer.glyph_uploads >= 8
    assert "Cpu" not in renderer.adapter
    assert not any(renderer.preview_frame(48))


@gpu
def test_bilingual_clipping_highlight_strike_sweep_and_nv12_alpha():
    p = project()
    p.generation_metadata["translations"] = {"a": "We are on our way"}
    p.studio_state["bilingual"] = dict(mode="bilingual", order="translation_first")
    full = compile_caption_fx_project(p, width=1280, height=720, fps=60)
    cut = compile_caption_fx_project(p, width=1280, height=720, fps=60, start_ms=300, duration_ms=400)
    assert len(cut.cues) == 2 and {c["offset_us"] for c in cut.cues} == {300000}
    renderer = fx.NativeCaptionFxRenderer(full)
    expected = [renderer.preview_frame(n) for n in (18, 22, 35)]
    renderer.set_scene(cut)
    assert [renderer.preview_frame(n) for n in (0, 4, 17)] == expected
    mark = compile_caption_fx_scene(dict(name="marked"), text="😀𠮷野家 Spring",
        marks=[dict(start=1, end=3, bold=True, highlight=True), dict(start=3, end=4, strike=True)],
        width=1280, height=720, fps=60)
    renderer.set_scene(mark)
    raw = renderer.preview_frame(0)
    pixels = np.frombuffer(raw, np.uint8).reshape(-1, 4)
    assert (pixels == [255, 209, 102, 255]).all(axis=1).sum() > 100
    assert (pixels == [255, 77, 109, 255]).all(axis=1).sum() > 10
    planes = next(renderer.frames(0, 1, format="nv12a"))
    assert len(planes) == 1280*720*5//2
    assert planes[1280*720*3//2:] == raw[3::4]
    sing = compile_caption_fx_scene(dict(name="sing"), text=r"{\k20}风{\k20}从{\k20}海{\k20}来",
        karaoke=True, duration_ms=800, width=1280, height=720, fps=60)
    renderer.set_scene(sing)
    amount = []
    for n, frame in enumerate(renderer.frames(0, 48)):
        if n % 6 == 0:
            rgb = np.frombuffer(frame, np.uint8).reshape(-1, 4)
            amount.append(int((rgb == [255, 209, 102, 255]).all(axis=1).sum()))
    assert all(a < b for a, b in zip(amount, amount[1:]))


@gpu
def test_no_matte_in_partially_transparent_edges_and_transparent_fill_ring():
    scene = compile_caption_fx_scene(dict(name="pink", colors=dict(fill="#EC2A71")),
                                     text="中 H", width=1280, height=720)
    renderer = fx.NativeCaptionFxRenderer(scene)
    rgba = np.frombuffer(renderer.preview_frame(0), np.uint8).reshape(-1, 4)
    visible = rgba[:, 3] > 0
    assert np.count_nonzero(visible & (rgba[:, 3] < 255)) > 20
    assert np.abs(rgba[visible, :3].astype(int)-[236, 42, 113]).max() <= 1
    ring = compile_caption_fx_scene(dict(name="ring", colors=dict(fill="#00FFFFFF"),
        outline=dict(color="#FF001040", width=3)), text="中 H", width=1280, height=720)
    renderer.set_scene(ring)
    outline = np.frombuffer(renderer.preview_frame(0), np.uint8).reshape(-1, 4)
    assert outline[:, 3].max() == 255
    assert not outline[rgba[:, 3] == 255, 3].any()


@gpu
def test_cancel_and_abandon_retire_mapping_before_next_seek():
    renderer = fx.NativeCaptionFxRenderer(compile_caption_fx_scene(dict(name="one"), text="one", width=600, height=300))
    stop = False
    stream = renderer.frames(0, 10, cancelled=lambda: stop)
    head = next(stream)
    stop = True
    with pytest.raises(InterruptedError):
        next(stream)
    assert renderer.preview_frame(0) == head
    stream = renderer.frames(0, 10)
    assert next(stream) == head
    stream.close()
    assert renderer.preview_frame(1) == head


@gpu
def test_fractional_frame_cut_uses_absolute_project_time():
    p = project()
    whole = compile_caption_fx_project(p, width=960, height=540, fps=60)
    clipped = compile_caption_fx_project(p, width=960, height=540, fps=60, start_ms=2000/60)
    assert clipped.phase == 20
    renderer = fx.NativeCaptionFxRenderer(whole)
    expected = []
    for n in range(46):
        assert clipped.frame_time_us(n)+whole.frame_time_us(2) == whole.frame_time_us(n+2)
        assert fx._first_frame(clipped, clipped.frame_time_us(n)) == n
        if n in (2, 5, 30):
            expected.append(renderer.preview_frame(n+2))
    renderer.set_scene(clipped)
    assert [renderer.preview_frame(n) for n in (2, 5, 30)] == expected


@gpu
def test_real_web_session_no_browser_seeks_backwards_and_clears_root():
    from twobyteasr.rendering.renderer_service import RendererService
    for kit in ("hud", "pixel", "neon", "sticker", "variety"):
        raw = dict(compose(dict(version=11, kit=kit, emphasis=["欢迎"])), name="AI")
        config = prepare_web_configuration(raw, "欢迎来到茶山", duration_seconds=.8)
        assert isinstance(config.html, fx.NativeWebDocument)
        session = LiveRendererSession(None)  # this branch must not make a browser request
        session.live_set(config.html, width=960, height=540)
        session.live_text(text=config.text, duration_ms=800, placement=config.placement)
        still = session.live_pause(cue_ms=400, stage_ms=1000)
        assert Image.open(BytesIO(still)).getbbox()
        geometry = session._live_request({"type": "live_selection_geometry"}, timeout=1)["geometry"]
        assert geometry["viewport"] == [960, 540]
        assert not Image.open(BytesIO(session.live_frame(cue_ms=780, stage_ms=1380))).getbbox()
        assert session.live_frame(cue_ms=400, stage_ms=1000) == still
        session.close()
    assert RendererService.warm_live(None) == {}


@gpu
def test_multi_cue_rasterizer_never_reuses_previous_web_frame():
    from twobyteasr.caption_style.style_recipe import RecipeRoute
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    from twobyteasr.rendering.caption_scene import SceneRasterizer
    from twobyteasr.rendering.caption_fx_compiler import compile_caption_fx_snapshots
    from PySide6.QtGui import QImage
    s = build_visual_cue_snapshot(project(), "a", width=960, height=540, fps=60)
    doc = dict(compose(dict(version=11, kit="pixel")), name="Pixel")
    web = replace(s, cue_id="b", word_animation={}, style_recipe={"name":"Web", "engine":"remotion",
                  "webTheme":doc, "layout":{"webPlacement":{"x":.5,"y":.1}}})
    items = [(v.cue_id, PreparedCaption(v, v.stable_hash(), RecipeRoute("remotion", ()),
                web=True if v is web else None, layout_offset=0.)) for v in (s, web)]
    rasterizer = SceneRasterizer()
    renderer = fx.NativeCaptionFxRenderer(compile_caption_fx_snapshots([s, web], width=960, height=540))
    for ms in (400, 740, 150, 400):
        image, rows = rasterizer.frame(items, ms, 960, 540, measure_cue_geometry=True)
        assert [r["route"] for r in rows] == ["native-caption-fx"]*2
        if ms == 400:
            assert all(r["alpha_nonzero"] > 0 for r in rows)
        raw = renderer.preview_ms(ms)
        check = QImage(raw, 960, 540, 960*4, QImage.Format_RGBA8888).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        assert bytes(check.constBits()) == bytes(image.constBits())
    rasterizer.close()


@gpu
def test_midpoint_preflight_checks_first_and_longest_independently():
    scene = compile_caption_fx_scene(dict(compose(dict(version=11, kit="neon")), name="AI"),
                                    text="首句", duration_ms=800, width=960, height=540)
    hidden = dict(scene.cues[0], id="hidden", position=[5000, 5000], text="最长一句")
    hidden["runs"] = [dict(hidden["runs"][0], end=len(hidden["text"]))]
    renderer = fx.NativeCaptionFxRenderer(replace(scene, cues=(*scene.cues, hidden)))
    log = []
    with pytest.raises(fx.NativeCaptionFxUnavailable, match="hidden"):
        fx._preflight(renderer, None, lambda _, r: log.append(r))
    assert log[0]["alpha_bbox"] and log[1]["alpha_bbox"] is None


@gpu
def test_fidelity_cache_is_separate_and_dpr_has_physical_pixel_size(tmp_path, monkeypatch):
    snapshot = build_visual_cue_snapshot(project(), "a", width=960, height=540, fps=60)
    cache = AdvancedPreviewCache(tmp_path)
    key = cache.snapshot_key(snapshot, relative_ms=400)
    assert cache.snapshot_key(snapshot, relative_ms=100) != key
    with monkeypatch.context() as mp:
        mp.delenv("TWOBYTEASR_NATIVE_CAPTION_FX")
        assert cache.snapshot_key(snapshot, relative_ms=400) != key
    monkeypatch.setattr(AdvancedRendererBackend, "require_available", lambda _: pytest.fail("loaded browser"))
    found, path, hit = cache.render_snapshot(snapshot, relative_ms=400)
    assert key == found and not hit
    img = render_live_snapshot(snapshot, width=480, height=270, word_time_ms=400, device_pixel_ratio=2.)
    assert img.devicePixelRatio() == 2. and img.width() == 960 and img.height() == 540
    assert Image.open(path).convert("RGBA").tobytes() == bytes(img.constBits())
    assert cache.render_snapshot(snapshot, relative_ms=400)[2]
    results = cache.render_snapshot_batch([(snapshot, 210, 960, 540), (snapshot, 410, 960, 540)],
                                           batch_group="w12", render_type="still")
    assert all(target.is_file() for _, target, _ in results)
    assert results[0][1].read_bytes() != results[1][1].read_bytes()


@gpu
def test_real_advanced_export_has_both_windows_and_no_stale_alpha(tmp_path, monkeypatch):
    import av
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "FFmpeg is required for the real overlay consumer"
    source = tmp_path/"source.mp4"
    target = tmp_path/"result.mp4"
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
        "color=c=0x142034:s=960x540:r=60:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-an", str(source)], timeout=20, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    p = project()
    p.media.path = str(source)
    p.media.width, p.media.height, p.media.duration_ms = 960, 540, 2000
    p.cues[0].start_ms, p.cues[0].end_ms = 140, 940
    p.cues.append(replace(p.cues[0], id="b", start_ms=1170, end_ms=1970, text="第二段文字"))
    p.studio_state["bilingual"] = dict(mode="bilingual", order="translation_first")
    p.generation_metadata["translations"] = {"a": "Let's go", "b": "Another line"}
    settings = RenderSettings(width=960, height=540, fps=60, encoder="libx264", audio_codec="none")
    job = RenderJob(str(source), "", str(target), settings, duration_seconds=2.)
    monkeypatch.setattr(AdvancedRendererBackend, "require_available", lambda _: pytest.fail("unexpected browser"))
    trace = {}
    assert AdvancedRendererBackend().render(p, ffmpeg, job, trace=trace.__setitem__) == target
    assert trace["native_caption_fx"]["frames"] == 96
    assert trace["advanced_timings"]["browser_processes"] == 0
    assert job.completion_metadata["moving_caption_intervals"] == [(9, 57), (71, 119)]
    assert not list(tmp_path.glob("2byteasr-advanced-*"))
    samples = {}
    with av.open(str(target)) as output:
        for i, frame in enumerate(output.decode(video=0)):
            if i in (0, 32, 63, 87, 119):
                samples[i] = frame.to_ndarray(format="rgb24").var(axis=(0, 1)).max()
    assert i == 119 and all(samples[i] < 1 for i in (0, 63, 119))
    assert all(samples[i] > 30 for i in (32, 87))


def test_failed_native_page_replays_original_html_and_content_once(monkeypatch):
    from twobyteasr.rendering import live_web_preview
    import base64
    monkeypatch.setenv("TWOBYTEASR_NATIVE_CAPTION_FX", "1")
    monkeypatch.setattr(live_web_preview, "_compiled_theme_page", lambda source: "prior original html")
    doc = dict(compose(dict(version=11, kit="neon")), name="AI")
    web = prepare_web_configuration(doc, "春风", duration_seconds=.8)
    requests = []

    class Browser:
        def _live_request(self, message, **options):
            requests.append(message)
            return {"png_base64": base64.b64encode(b"from-browser").decode()}

    class Lost:
        def frame(self, *args):
            raise RuntimeError("device lost")

    monkeypatch.setattr(fx, "_preview", Lost)
    session = LiveRendererSession(Browser())
    session.live_set(web.html, width=960, height=540)
    session.live_text(text=web.text, duration_ms=800, placement=web.placement)
    assert not requests
    assert session.live_frame(cue_ms=403, stage_ms=2440) == b"from-browser"
    assert session.live_frame(cue_ms=613, stage_ms=2650) == b"from-browser"
    session.close()
    assert [r["type"] for r in requests] == ["live_set", "live_text", "live_frame", "live_frame", "live_close"]
    assert requests[0]["html"] == "prior original html"
    assert requests[1]["text"] == "春风" and requests[1]["placement"] == web.placement
    assert requests[2]["cue_ms"] == 403 and requests[3]["stage_ms"] == 2650


@gpu
def test_recovery_png_cannot_be_adopted_as_a_native_cache_hit(tmp_path, monkeypatch):
    class Browser:
        def render(self, jobs, **options):
            for job in jobs:
                Image.new("RGBA", (10, 10), "black").save(job.output)
            return self

        def require_job(self, job):
            assert Path(job.output).is_file()

    cache = AdvancedPreviewCache(tmp_path, renderer_service=Browser())
    s = build_visual_cue_snapshot(project(), "a", width=960, height=540, fps=60)
    with monkeypatch.context() as mp:
        mp.setattr(AdvancedRendererBackend, "require_available", lambda _: None)
        mp.setattr(fx, "try_cached_preview", lambda *a, **kw: False)
        k, recovered, _ = cache.render_snapshot(s, relative_ms=400)
        assert recovered.is_file() and not cache.path_for(k).is_file()
    key, real, hit = cache.render_snapshot(s, relative_ms=400)
    assert key == k and real != recovered and not hit
    assert Image.open(real).size == (960, 540)


@gpu
def test_reusable_qt_and_straight_buffers_clear_old_bounds_and_do_not_mutate_old_images():
    from PySide6.QtGui import QImage
    preview = fx._Preview()
    first = preview.place(([3, 2, 1, 1], b"\xff\x00\x00\x80"), 16, 9)
    kept = QImage(first)
    expected = bytes(first.constBits())
    preview.place(([5, 3, 1, 1], b"\x10\xff\x00\xff"), 16, 9)
    moved = preview.place(([8, 2, 1, 1], b"\x10\xff\x00\xff"), 16, 9)
    assert moved.pixelColor(3, 2).alpha() == 0 and moved.pixelColor(8, 2).alpha() == 255
    assert bytes(kept.constBits()) == expected == bytes(first.constBits())
    blank = preview.place(([0, 0, 0, 0], b""), 16, 9)
    assert not any(blank.constBits())
    scene = compile_caption_fx_scene(dict(name="seek"), text="春天", width=962, height=540, duration_ms=800)
    session = fx.NativeCaptionFxRenderer(scene)
    buf = bytearray([255])*(962*540*4)
    for dtype in (np.uint64, np.float32):
        nonbyte = np.zeros(len(buf)//np.dtype(dtype).itemsize, dtype=dtype)
        with pytest.raises(ValueError):
            session.preview_into(nonbyte, 300000)
        assert not nonbyte.any() and session.adapter is None
    session.preview_into(buf, 300000)
    assert buf == session.preview_us(300000)
    session.preview_into(buf, 800000)
    assert not any(buf)
    with pytest.raises(ValueError):
        session.preview_into(memoryview(buf)[::2], 300000)
    with pytest.raises(ValueError):
        session.preview_into(bytes(buf), 300000)


@gpu
def test_prepared_motion_preserves_unprepared_geometry_and_conservative_invalidation():
    from twobyteasr.caption_style.style_recipe import RecipeRoute
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    from twobyteasr.rendering.caption_fx_compiler import compile_caption_fx_snapshots
    from twobyteasr.caption_style.collision_layout import shifted_snapshot
    from twobyteasr.rendering.caption_motion_process import _Painter
    p = project()
    s = build_visual_cue_snapshot(p, "a", width=1920, height=1080, fps=60)
    item = PreparedCaption(s, s.stable_hash(), RecipeRoute("remotion", ()))
    fx.prepare_playback_caption(s, item.snapshot_hash)
    assert item.snapshot_hash in fx._PREPARED
    for w, h, offset in [(1920, 1080, 0.), (960, 540, 0.), (1280, 720, 57.)]:
        cached = fx._playback_scene([("a", item, offset)], w, h)
        direct = compile_caption_fx_snapshots([shifted_snapshot(s, offset)], width=w, height=h)
        assert cached.to_json() == direct.to_json()
    changed = replace(s, position_y=200)
    # A cached identity copied onto a different object cannot adopt the old pixels.
    shifted = fx._playback_scene([("a", replace(item, snapshot=changed), 0.)], 1920, 1080)
    assert shifted.cues[0]["position"][1] == 200
    worker = _Painter(None, None, None)
    worker.keep(item.snapshot_hash, changed)
    assert fx._PREPARED[item.snapshot_hash][0]() is changed
    worker.forget([item.snapshot_hash])


@gpu
def test_4k_ffmpeg_overlay_roundtrip_and_midstream_cancel(tmp_path):
    import av
    from twobyteasr.exports.export_scratch import scratch_folder
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    scene = compile_caption_fx_project(project(), width=3840, height=2160, fps=60, advanced_only=True)
    renderer = fx.NativeCaptionFxRenderer(scene)
    with scratch_folder("2byteasr-advanced-", tmp_path) as folder:
        target = Path(folder)/"overlay-native-18-23.mov"
        fx._encode_interval(renderer, 18, 23, ffmpeg, target, None, None)
        with av.open(str(target)) as container:
            seen = 0
            for n, frame in enumerate(container.decode(video=0), 18):
                assert frame.to_ndarray(format="rgba").tobytes() == renderer.preview_frame(n)
                seen += 1
        assert seen == 6
        stop = []
        with pytest.raises(InterruptedError):
            fx._encode_interval(renderer, 24, 47, ffmpeg, Path(folder)/"overlay-native-24-47.mov",
                                lambda: bool(stop), stop.append)
        assert stop == [1] and renderer._engine.queued == 0
        assert renderer.preview_frame(18)
    assert not list(tmp_path.glob("2byteasr-advanced-*"))


def test_supported_web_theme_with_separate_word_plan_does_not_reenter_native(monkeypatch):
    from twobyteasr.rendering import live_web_preview
    monkeypatch.setenv("TWOBYTEASR_NATIVE_CAPTION_FX", "1")
    monkeypatch.setattr(live_web_preview, "_compiled_theme_page", lambda _: "fallback")
    doc = dict(compose(dict(version=11, kit="sticker")), name="AI")
    s = build_visual_cue_snapshot(project(), "a", width=960, height=540, fps=60)
    web = replace(s, style_recipe={"name": "Web", "engine": "remotion", "webTheme": doc})
    assert web.word_animation["units"]
    assert prepare_web_configuration(doc, web.text, snapshot=web).html == "fallback"
    plain = replace(web, word_animation={})
    assert isinstance(prepare_web_configuration(doc, web.text, snapshot=plain).html, fx.NativeWebDocument)


@gpu
def test_real_viewport_uses_display_pixels_only_when_whole_scene_supported(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import QRect
    from twobyteasr.caption_style.style_recipe import RecipeRoute
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    from twobyteasr.rendering.caption_scene import scene_raster_geometry
    p = project()
    s = build_visual_cue_snapshot(p, "a", width=960, height=540, fps=60)
    ready = fx.prepare_playback_caption(s, s.stable_hash())
    item = PreparedCaption(s, s.stable_hash(), RecipeRoute("remotion", ()), native_fx_ready=ready)
    page = SimpleNamespace(video=SimpleNamespace(devicePixelRatioF=lambda: 2.))
    def size(*items, dims=(1920, 1080)):
        return scene_raster_geometry(page, QRect(0, 0, *dims), list(enumerate(items)))[:2]
    assert size(item) == (3840, 2160)
    assert size(item, dims=(1080, 1920)) == (2160, 3840)
    assert size(item, dims=(3840, 2160)) == (3840, 2160)
    assert np.prod(size(item, replace(item, native_fx_ready=False))) < 1_260_000
    assert np.prod(size(replace(item, interaction_transform={"position_x": 225}))) < 1_260_000
    monkeypatch.delenv("TWOBYTEASR_NATIVE_CAPTION_FX")
    assert np.prod(size(item)) < 1_260_000


@gpu
def test_oversized_transfer_is_rejected_before_touching_slot():
    from types import SimpleNamespace
    from PySide6.QtGui import QImage
    from twobyteasr.rendering.caption_motion_process import _Painter, MAX_PIXELS
    worker = _Painter(None, None, None)
    image = QImage(3840, 2160, QImage.Format_ARGB32_Premultiplied)
    image.fill(0xFFFFFFFF)
    image._caption_fx_region = (0, 0, 3840, 2160)
    worker.rasterizer = SimpleNamespace(frame=lambda *args, **kwargs: (image, [{"status": "rendered"}]))
    data = bytearray([245])*(MAX_PIXELS*4)
    with pytest.raises(ValueError, match="slot"):
        worker._paint(data, (), 0., (3840, 2160), True)
    assert data.count(245) == len(data)


@gpu
@pytest.mark.skipif(os.name != "nt", reason="Windows caption process")
def test_4k_motion_child_and_studio_agree_on_actual_mapped_bytes(tmp_path, monkeypatch):
    from twobyteasr.rendering import caption_motion_process as motion
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    from twobyteasr.rendering.caption_scene import SceneRasterizer
    from twobyteasr.caption_style.style_recipe import RecipeRoute
    from twobyteasr.rendering.alpha_geometry import alpha_metrics
    import time
    import threading
    monkeypatch.setenv("TWOBYTEASR_CAPTION_PROCESS", "1")
    session = motion.CaptionMotionSession()
    s = build_visual_cue_snapshot(project(), "a", width=960, height=540, fps=60)
    item = PreparedCaption(s, s.stable_hash(), RecipeRoute("remotion", ()), layout_offset=0.,
                           native_fx_ready=fx.prepare_playback_caption(s, s.stable_hash()))
    items, size = (("a", item),), (3840, 2160)
    seen, errors, wake = [], [], threading.Event()

    class Owner:
        def motion_frame(self, frame):
            pixels = np.fromfile(session.path(frame), np.uint8, frame.width*frame.height*4)
            seen.append((frame, pixels))
            session.free(frame, time.perf_counter())
            wake.set()
            return True

        def motion_failed(self, scene, error):
            errors.append(error)
            wake.set()

    try:
        assert session.wait(), session.error
        session.warm(items, size, stacking=True)
        number = session.show(Owner(), tmp_path/"caption-scenes", items, size,
                              stacking=True, fps=60., window=(0, 799))
        assert number
        for sample in (150., 400., 650.):
            wake.clear()
            end = time.monotonic()+8
            while not wake.wait(.01) and time.monotonic() < end:
                session.move(number, sample, time.perf_counter(), 0.)
            assert not errors and wake.is_set(), errors
        session.stop(number)
        assert len(seen) == 3
        studio = SceneRasterizer()
        for frame, pixels in seen:
            image, rows = studio.frame(items, frame.ms, *size, measure_cue_geometry=False)
            assert rows[0]["route"] == "native-caption-fx"
            bounds, count = alpha_metrics(image)
            assert (frame.x, frame.y, frame.width, frame.height) == bounds
            assert count == frame.alpha_nonzero and count > 0
            assert frame.width*frame.height <= motion.MAX_PIXELS
            crop = image.copy(*bounds)
            assert bytes(crop.constBits()) == pixels.tobytes()
        studio.close()
    finally:
        session.close()


@gpu
def test_solo_scene_activation_edits_and_high_resolution_failure(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.caption_style.style_recipe import RecipeRoute
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    from twobyteasr.rendering.caption_scene import CaptionScene, plate_needs_scene
    from collections import OrderedDict
    monkeypatch.setattr(fx, "_PREPARED", OrderedDict())
    monkeypatch.setattr(fx, "_DECLINED_VIEWPORTS", OrderedDict())
    p = project()
    s = build_visual_cue_snapshot(p, "a", width=960, height=540, fps=60)
    assert not plate_needs_scene(p, p.cues)
    stamp = s.stable_hash()
    ready = fx.prepare_playback_caption(s, stamp)
    assert ready and plate_needs_scene(p, p.cues)
    item = PreparedCaption(s, stamp, RecipeRoute("remotion", ()), native_fx_ready=ready)
    group = [("a", item)]
    assert fx.native_viewport(group)
    page = SimpleNamespace(_prepared_caption=lambda _: item, _live_edit_text_overrides={"a": "新文字"})
    edited = CaptionScene.prepare(SimpleNamespace(page=page), p.cues[0])
    assert not edited.native_fx_ready and not fx.native_viewport([("a", edited)])

    def unavailable(*args, **kwargs):
        raise RuntimeError("device lost")

    monkeypatch.setattr(fx, "_preview", unavailable)
    layout = SimpleNamespace(offsets={}, warnings=())
    assert fx.try_scene_frame(group, layout, 400, 3840, 2160, False) is None
    assert not fx.native_viewport(group) and not plate_needs_scene(p, p.cues)
    # A separate generation still has its own opportunity to render.
    assert fx.native_viewport([("a", replace(item, snapshot_hash="new"))])
