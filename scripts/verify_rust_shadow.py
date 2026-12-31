"""Reproduce the S6-v2 static-shadow comparison in a fresh directory.

This fixture is deliberately narrow. The ASS experiments are never used for
production exports. A is Studio's caption scene raster at export resolution.
B is a native production still. C is decoded from the archived Worker MP4.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "rust-render")]
MS = 800
SIZE = (1920, 1080)
ROI = (270, 0, 1650, 180)


def variants(script, snap):
    # First S6 cue only. Use the compiler's own face size, baseline correction,
    # text, weight and spacing. Shadow follows the glyph, excluding its outline.
    header, first, *_ = script.split("Dialogue: ")
    first = "Dialogue: " + first.splitlines()[0]
    match = re.search(r"\\pos\(([\d.]+),([\d.]+)\)", first)
    x, y = map(float, match.groups())
    shadow = snap.shadow
    assert first.endswith(snap.text) and shadow["color"] == "#FF000000"
    assert not shadow["spread"] and (snap.playres_x, snap.playres_y) == SIZE
    assert snap.letter_spacing == 0 and snap.font_weight == 900
    alpha = round(255 * (1 - shadow["opacity"]))
    dx, dy = shadow["offset_x"], shadow["offset_y"]
    blur = shadow["blur_radius"]
    yield "legacy", header + first + "\n"
    single = rf"\xshad{dx:g}\yshad{dy:g}\4a&H{alpha:02X}&"
    yield "shadow", header + first.replace(r"\q2", r"\q2" + single) + "\n"
    face = first.replace("Dialogue: 0,", "Dialogue: 1,").replace(r"\q2", r"\q2\shad0")
    for name, effect in [("be", r"\be15"), ("blur15", rf"\blur{blur:g}"),
                         ("blur30", rf"\blur{blur*2:g}")]:
        tags = rf"\pos({x+dx:g},{y+dy:g})\bord0\shad0\1c&H000000&\1a&H{alpha:02X}&"
        mask = first.replace(match[0], tags + effect)
        yield name, header + mask + "\n" + face + "\n"


def compare(image, reference, roi=ROI):
    diff = np.abs(np.asarray(image.crop(roi), dtype=np.int16) -
                  np.asarray(reference.crop(roi), dtype=np.int16))
    peaks = diff.max(axis=2)
    return dict(rgb_mae=round(float(diff.mean()), 4), max=int(peaks.max()),
                pixels_gt16=int((peaks > 16).sum()), pixels=int(peaks.size))


def render(args, app):
    from PySide6.QtGui import QImage, QPainter
    from snapshot import load
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.static_caption_contract import shared_static_cue
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from twobyteasr.caption_style.style_resolution import recipe_for_cue
    from twobyteasr.caption_style.style_recipe import route_recipe
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    from twobyteasr.rendering.caption_scene import SceneRasterizer

    out, archive = args.output.resolve(), args.archive.resolve()
    job = json.loads((archive / "evidence/second.job").read_bytes())
    p = SubtitleProject.from_dict(load(args.project, archive / "twobyte-render-worker.exe"), owned=True)
    c = p.cues[0]
    assert str(c.id) == "195" and c.start_ms <= MS < c.end_ms and shared_static_cue(p, c)
    snap = build_visual_cue_snapshot(p, c.id, width=1920, height=1080, fps=30.)
    route = route_recipe(recipe_for_cue(p.style_recipes, c))
    prepared = PreparedCaption(snap, snap.stable_hash(), route)
    overlay, evidence = SceneRasterizer().frame([(c.id, prepared)], MS, *SIZE)
    assert evidence[0]["status"] == "rendered" and evidence[0]["alpha_nonzero"]
    frozen, graph = export_project_snapshot(p), capture_video_graph(p)

    def still(name, subtitles):
        return save_project_frame(frozen, graph, MS, out, name, subtitles=subtitles,
                                  ffmpeg="ffmpeg", require_video_frame=True)

    base = still("base", False)
    native = still("B", True)
    assert base["decode"] == native["decode"]
    preview = QImage(base["path"])
    painter = QPainter(preview)
    painter.drawImage(0, 0, overlay)
    painter.end()
    assert preview.save(str(out / "A.png"))
    images = {"A": Image.open(out / "A.png").convert("RGB"),
              "B": Image.open(native["path"]).convert("RGB")}

    window = None
    if args.window:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QLabel
        from PySide6.QtTest import QTest
        from twobyteasr.rendering.studio_live_canvas import AdvancedLiveCanvas
        assert app.platformName() == "windows"
        widget = QLabel()
        widget.setWindowTitle("Studio · S6 00:00:00.800 · Caption QA")
        widget.setAttribute(Qt.WA_ShowWithoutActivating)
        widget.setFixedSize(960, 540)
        widget.setPixmap(QPixmap(base["path"]))
        widget.setScaledContents(True)
        canvas = AdvancedLiveCanvas(widget)
        canvas.set_base_geometry(widget.rect())
        canvas.set_visual(QPixmap.fromImage(overlay), snap)
        canvas.sync_time(MS, paused=True)
        widget.show()
        try:
            assert QTest.qWaitForWindowExposed(widget, 2000)
            QTest.qWait(150)
            pixels = widget.grab()
            assert pixels.save(str(out / "A-window.png"))
            window = dict(width=pixels.width(), height=pixels.height(),
                          dpr=pixels.devicePixelRatio(), visible=canvas.isVisible())
            assert window["visible"]
        finally:
            widget.close()

    def ffmpeg(name, inputs):
        command = ["ffmpeg", "-nostdin", "-loglevel", "info", *inputs,
                   "-frames:v", "1", "-n", name + ".png"]
        result = subprocess.run(command, cwd=out, capture_output=True, timeout=20,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace")[-1200:])
        images[name] = Image.open(out / (name + ".png")).convert("RGB")
        return [line for line in result.stderr.decode(errors="replace").splitlines()
                if "fontselect" in line]

    ffmpeg("C", ["-ss", "0.800", "-i", str(archive / "S6-v2.mp4")])
    fonts = {}
    for name, script in variants(job["ass"], snap):
        (out / (name + ".ass")).write_text(script, "utf-8-sig")
        # All experimental renders use one pristine source frame. Keep the
        # YUV conversion and compression difference out of the ASS comparison.
        fonts[name] = ffmpeg(name, ["-ss", str(base["decode"][0]["frame_seconds"]),
                                     "-i", base["decode"][0]["path"], "-vf",
                                     f"settb=1/60,setpts=48,ass={name}.ass"])
    # Render the real first second, retaining both audio layers, original
    # encoder, bitrate and source offsets. This is a fixture-only style revision.
    assert all(t[0]["start"] == 0 and t[0]["end"] >= 1000
               for t in [job["video"], *job["audio"]])
    trial = dict(job, duration_ms=1000, video=[dict(job["video"][0], end=1000)],
                 audio=[[dict(track[0], end=1000)] for track in job["audio"]],
                 ass=(out / "blur15.ass").read_text("utf-8-sig"))
    wire = out / "layers-v2.job"
    wire.write_text(json.dumps(trial, ensure_ascii=False), "utf8")
    worker = archive / "twobyte-render-worker.exe"
    movie = out / "layers-v2.mp4"
    result = subprocess.run([str(worker), str(wire), str(movie)], stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=35,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[-1200:])
    (out / "worker.log").write_bytes(result.stdout)
    ffmpeg("D", ["-ss", "0.800", "-i", str(movie)])
    data = dict(window=window, style_trial="layers-v2", ms=MS, frame=48, source=base["decode"][0]["frame_seconds"],
                roi=ROI, preview=evidence, shadow=snap.shadow, fonts=fonts,
                versus_B={k: compare(im, images["B"]) for k, im in images.items()},
                control_C_vs_replay=compare(images["C"], images["legacy"]))
    (out / "metrics.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
    print(data["versus_B"], fonts["legacy"])
    sheet = Image.new("RGB", (1380, 214 * len(images)), "#121921")
    pen = ImageDraw.Draw(sheet)
    font = ImageFont.truetype("consola.ttf", 20)
    for i, (key, im) in enumerate(images.items()):
        metric = data["versus_B"][key]
        label = {"A": "Studio scene", "B": "Native still", "C": "Worker MP4", "D": "Worker layers-v2 MP4"}.get(key, "ASS trial")
        pen.text((12, i * 214 + 4), f"{key}  {label}     MAE {metric['rgb_mae']:.4f}    "
                 f"pixels >16  {metric['pixels_gt16']}", font=font, fill="#eef5fc")
        sheet.paste(im.crop(ROI), (0, i * 214 + 34))
    sheet.save(out / "comparison.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", action="store_true")
    for name in ("project", "archive", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    os.environ["2BYTEASR_USER_DATA_ROOT"] = str(args.output.resolve() / "profile")
    os.environ["QT_QPA_PLATFORM"] = "windows" if args.window else "offscreen"
    from PySide6.QtWidgets import QApplication
    render(args, QApplication([]))


if __name__ == "__main__":
    main()
