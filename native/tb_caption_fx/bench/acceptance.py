"""Reproduce real 4K frame equality checks and the Windows widget capture.

    python native/tb_caption_fx/bench/acceptance.py ABSOLUTE_OUTPUT_UNDER_TMP [--mixed-only]
"""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def scenes():
    from twobyteasr.caption_design.caption_kits import compose
    from twobyteasr.rendering.caption_fx_compiler import compile_caption_fx_scene
    style = dict(name="Nightfall", engine="remotion",
                 typography=dict(fontFamily="Source Han Sans SC Heavy", fontSize=76, spacing=2),
                 layout=dict(alignment=2, marginV=154),
                 colors=dict(fill=dict(type="linear", angle=90, stops=[
                     dict(color="#B9F8FF", pos=0), dict(color="#FFFFFF", pos=.75)])),
                 outline=dict(layers=[dict(width=6, color="#10203B"), dict(width=2, color="#213759")],
                              shadow=dict(offset_x=2, offset_y=6, blur=10, color="#99000000")),
                 effects=dict(glow=dict(color="#32BBCB", radius=20, opacity=.57)))
    plain = dict(style, colors=dict(fill="#FEFEF5"),
                 typography=dict(fontFamily="Source Han Sans SC Medium", fontSize=76, spacing=2))

    def case(raw, **kw):
        return compile_caption_fx_scene(raw, width=3840, height=2160, fps=60, duration_ms=800, **kw)

    yield "short", case(style, text="赶在日落之前", motion=dict(
        entry=dict(type="char_wave", duration=285), exit=dict(type="char_pop_out", duration=170)))
    yield "bilingual", case(style, text="海边的风停了", translation="The wind has died down.",
        motion=dict(entry=dict(type="char_pop", duration=300), loop=dict(type="loop_wave", duration=500)))
    yield "marks", case(plain, text="别让昨天决定明天", marks=[dict(start=2, end=4, strike=True),
        dict(start=6, end=8, highlight=True, bold=True)])
    yield "karaoke", case(plain, text=r"{\k10}一{\k10}起{\k10}去{\k10}看{\k10}海{\k10}上{\k10}日{\k10}出",
                           karaoke=True)
    yield "emoji", case(plain, text="😀𠮷野家")
    yield "scripts", case(plain, text="字幕 · 繁體 · Tokyo · ひかり · 서울")
    yield "aurora", case(dict(plain,
        background=dict(type="cut", enabled=True, color="#DA0C192F", radius=18, padding=[18, 44],
                        border=dict(width=2, color="#AA88E9FF"), marks=["scan_sweep"]),
        effects=dict(atmosphere=dict(mode="embers", color="#FFEEBD", accent="#FFD480",
                                     count=64, seed=71, wind=.38))), text="晚风带来第一颗星")
    yield "radial", case(dict(plain, colors=dict(fill=dict(type="radial", radius=.9, stops=[
        dict(color="#FFFFFF", pos=0), dict(color="#FFC44C", pos=.6), dict(color="#FF6C4F", pos=1)])),
        background=dict(type="round", enabled=True, color="#CF132039", padding=[24, 52], radius=42)),
        text="黄昏落在窗台")
    token = dict(name="碎光", palette=dict(primary="#1090FF", text="#FAC960"),
                 cueHtml='<div class="title">{{words}}</div>',
                 cueCss=".title{font-family:var(--wt-font);color:var(--wt-color)}",
                 motionSpec=dict(version=4, runtime="gsap", timingProfile="natural",
                    atmosphere=dict(mode="snow", color="#FFFFFF", accent="#FFD360", count=48, seed=52, wind=.08),
                    tracks=[dict(selector=".title", phase=phase, ease="none",
                        pixels=dict(mode="mineral", seed=81, blockSize=18, intensity=1.45),
                        **{"from": {"--pixel-progress": 0}, "to": {"--pixel-progress": 1}})
                        for phase in ("build", "resolve")]))
    yield "blocks", case(dict(name="Blocks", webTheme=token,
        layout=dict(webPlacement=dict(x=.5, y=.42, originX=.5, originY=.5))), text="细雪落在掌心")
    for kit in ("neon", "pixel", "hud", "sticker", "variety"):
        theme = dict(compose(dict(version=11, kit=kit, emphasis=["春天"])), name=kit)
        # Leave space for the decorative flourishes at the bottom of frame.
        yield kit, case(dict(name=kit, webTheme=theme, layout=dict(webPlacement=dict(
            x=.5, y=.44, originX=.5, originY=.5))), text="在海边等春天")


def verify(out):
    import hashlib
    from PIL import Image
    from twobyteasr.rendering.native_caption_fx import NativeCaptionFxRenderer
    result = {}
    preview = export = None
    for name, scene in scenes():
        assert not scene.reason, (name, scene.reason)
        if preview is None:
            preview, export = NativeCaptionFxRenderer(scene), NativeCaptionFxRenderer(scene)
        else:
            preview.set_scene(scene)
            export.set_scene(scene)
        hashes = set()
        samples = {}
        frames = 0
        for n, data in enumerate(export.frames()):
            single = preview.preview_ms(n*1000/60)
            if single != data:
                first = next((i for i, (a, b) in enumerate(zip(single, data)) if a != b), -1)
                raise RuntimeError((name, n, first, "preview/stream mismatch"))
            frames += 1
            hashes.add(hashlib.blake2s(data[1::128], digest_size=12).digest())
            if n in (8, 24, 40):
                image = Image.frombytes("RGBA", (scene.width, scene.height), data)
                alpha = image.getchannel("A")
                box = alpha.getbbox()
                hist = alpha.histogram()
                samples[n] = dict(bbox=box, partially_covered=sum(hist[1:255]),
                                  sha256=hashlib.sha256(data).hexdigest())
                if n == 24:
                    assert box and box[0] >= 192 and box[2] <= 3648 and box[1] >= 108 and box[3] <= 2052, (name, box)
                    assert hist[0] and hist[255] and sum(hist[1:255])
                    image.save(out/(name+".png"))
                    x, y, r, b = box
                    crop = image.crop((x-30, y-30, r+30, b+30))
                    for label, color in [("dark", "#142237"), ("light", "#FFFDF7")]:
                        comp = Image.new("RGBA", crop.size, color)
                        comp.alpha_composite(crop)
                        comp.convert("RGB").save(out/(name+"-"+label+".png"))
                elif name in ("short", "karaoke", "aurora", "blocks"):
                    image.save(out/f"{name}-{n}.png")
        assert frames == 48
        if name not in ("marks", "emoji", "scripts", "radial"):
            assert len(hashes) > 1, (name, "stationary")
        result[name] = dict(adapter=export.adapter, compared=frames, different_bytes=0,
                            sampled_states=len(hashes), samples=samples)
        print(name, frames, len(hashes), samples[24]["bbox"], flush=True)
        (out/"pixels.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")


def mixed_project():
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    p = SubtitleProject(media=StudioMedia("fixture.mp4", duration_ms=800, width=3840, height=2160),
        cues=[StudioCue("sample", 0, 800, "繁體与简体 日本語 한글  👩🏽‍💻 🇨🇳 ❤️\nABC مرحبا  😀 👍🏽",
                        style_id="fx", effect_id="pop")])
    p.style_recipes["fx"] = dict(name="Mixed", engine="remotion",
        typography=dict(fontFamily="Source Han Sans SC Medium", fontSize=56),
        layout=dict(alignment=2, marginV=160),
        colors=dict(fill="#FFFFFF"),
        outline=dict(layers=[dict(width=3, color="#FF071528")],
                     shadow=dict(offset_x=3, offset_y=5, blur=8, color="#A0000000")),
        effects=dict(glow=dict(color="#5596ED", radius=15, opacity=.52)))
    p.effects["pop"] = dict(entry=dict(type="char_pop", duration=340),
                            exit=dict(type="char_drop_out", duration=210),
                            loop=dict(type="loop_wave", duration=480))
    return p


def verify_mixed(out):
    """Check the Python live adapter against the two-slot standalone export."""
    from PySide6.QtWidgets import QApplication
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from twobyteasr.rendering.advanced_live_renderer import render_live_snapshot
    from twobyteasr.rendering.caption_fx_compiler import compile_caption_fx_project
    from twobyteasr.rendering.native_caption_fx import NativeCaptionFxRenderer
    import hashlib
    import numpy as np

    app = QApplication.instance() or QApplication([])
    p = mixed_project()
    snapshot = build_visual_cue_snapshot(p, "sample", width=3840, height=2160, fps=60)
    scene = compile_caption_fx_project(p, width=3840, height=2160, fps=60, advanced_only=True)
    assert not scene.reason, scene.reason
    export = NativeCaptionFxRenderer(scene)
    states = []
    color_count = 0
    compared = 0
    for n, data in enumerate(export.frames()):
        diagnostics = {}
        live = render_live_snapshot(snapshot, width=3840, height=2160,
                                    word_time_ms=n*1000/60, diagnostics=diagnostics)
        assert diagnostics.get("renderer") == "native-caption-fx", diagnostics
        assert diagnostics["time_us"] == scene.frame_time_us(n)
        assert len(data) == 3840*2160*4 and memoryview(live.constBits()) == data, n
        compared += len(data)
        states.append(hashlib.sha256(data).hexdigest())
        if n == 24:
            r, g, b, a = np.frombuffer(data, np.uint8).reshape(-1, 4).T
            color_count = int(np.count_nonzero((r > 220) & (g > 150) & (b < 95) & (a > 240)))
            assert color_count > 500, "expected yellow pixels in the emoji"
            assert live.save(str(out/"mixed-live.png"))
    assert len(states) == 48 and len(set(states)) > 24
    assert not any(export.preview_frame(48))
    summary = dict(adapter=export.adapter, frames=len(states), different_bytes=0,
                   compared_bytes=compared, different_images=len(set(states)), yellow_pixels=color_count,
                   platform=app.platformName(), sha256=states)
    (out/"mixed-live.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
    print("mixed", len(states), compared, export.adapter, color_count, flush=True)


def widget(out, mixed=False):
    from PySide6.QtWidgets import QApplication, QWidget
    from PySide6.QtGui import QPixmap, QImage
    from PySide6.QtTest import QTest
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from twobyteasr.rendering.advanced_live_renderer import render_live_snapshot
    from twobyteasr.rendering.studio_live_canvas import AdvancedLiveCanvas
    import hashlib
    app = QApplication([])
    assert app.platformName() == "windows"
    p = SubtitleProject(media=StudioMedia("fixture.mp4", duration_ms=800, width=1280, height=720),
        cues=[StudioCue("sample", 0, 800, "春天来了 😀𠮷野家", style_id="fx", effect_id="pop")])
    p.style_recipes["fx"] = dict(name="Sky", engine="remotion",
        typography=dict(fontFamily="Source Han Sans SC Heavy"),
        colors=dict(fill="#FFFFFF"), outline=dict(color="#223854", width=3),
        effects=dict(glow=dict(color="#22DDFF", radius=14)))
    p.effects["pop"] = dict(entry=dict(type="char_pop", duration=360), exit=dict(type="char_drop_out", duration=230))
    if mixed:
        p = mixed_project()
    s = build_visual_cue_snapshot(p, "sample", width=1280, height=720, fps=60)
    owner = QWidget()
    owner.setStyleSheet("background-color:#15233B")
    owner.resize(1280, 720)
    canvas = AdvancedLiveCanvas(owner)
    canvas.set_base_geometry(owner.rect())
    owner.show()
    canvas.show()
    assert QTest.qWaitForWindowExposed(owner, 5000)
    captures = []
    for t in (130, 400, 670, 400):
        metrics = {}
        image = render_live_snapshot(s, width=1280, height=720, word_time_ms=t, diagnostics=metrics)
        assert metrics.get("renderer") == "native-caption-fx", metrics
        canvas.set_visual(QPixmap.fromImage(image), s, animate_graph=False)
        canvas.sync_time(t, paused=True)
        owner.repaint()
        app.processEvents()
        QTest.qWait(70)
        painted = owner.screen().grabWindow(owner.winId()).toImage().convertToFormat(QImage.Format_RGBA8888)
        assert not painted.isNull() and painted.width() >= 1280
        assert painted.save(str(out/f"canvas-{t}.png"))
        captures.append(dict(ms=t, sha256=hashlib.sha256(painted.constBits()).hexdigest(),
                             size=[painted.width(), painted.height()], **metrics))
    assert len({c["sha256"] for c in captures}) == 3 and captures[1]["sha256"] == captures[-1]["sha256"]
    (out/"window.json").write_text(json.dumps(captures, ensure_ascii=False, indent=2), encoding="utf8")
    owner.close()
    app.processEvents()


if __name__ == "__main__":
    output = Path(sys.argv[1]).resolve()
    if "tmp" not in output.parts:
        raise SystemExit("Choose an output under tmp for isolated verification")
    output.mkdir(parents=True, exist_ok=True)
    os.environ["TWOBYTEASR_NATIVE_CAPTION_FX"] = "1"
    os.environ["TWOBYTEASR_TEST_ROOT"] = str(output/"user")
    mixed = "--mixed-only" in sys.argv
    if "--widget" in sys.argv:
        widget(output, mixed=mixed)
    else:
        if mixed:
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            verify_mixed(output)
        else:
            verify(output)
        if os.name == "nt":
            from scripts.isolated_windows_desktop import run_on_desktop
            env = dict(os.environ, QT_QPA_PLATFORM="windows", QT_SCALE_FACTOR="1")
            args = [sys.executable, "-X", "utf8", Path(__file__).resolve(), output, "--widget"]
            if mixed:
                args.append("--mixed-only")
            code = run_on_desktop(args,
                                  cwd=ROOT, env=env, output=output/"headed", timeout=90)
            if code:
                raise SystemExit(f"headed verification failed {code}, see {output/'headed'}")
