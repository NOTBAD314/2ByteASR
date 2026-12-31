"""Full Studio desktop pixels on a private eight-second silent movie.

Run via scripts/unified_sandbox.py scripts/verify_unified_effects.py --worker PATH.
The foreground desktop must be available for the duration of the check.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
import traceback
from unittest.mock import patch


TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]


def make_project(folder):
    from verify_document_matched import fixture

    movie = folder / "silent.mp4"
    subprocess.run([
        "ffmpeg", "-nostdin", "-n", "-loglevel", "error", "-f", "lavfi", "-i",
        "color=c=0x263951:s=960x540:r=25:d=8", "-f", "lavfi", "-i", "anullsrc=d=8:r=48000",
        "-vf", "drawbox=96:54:96:54:0xff9320:fill", "-c:v", "libx264", "-preset", "ultrafast",
        "-g", "25", "-c:a", "aac", str(movie)
    ], check=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
    data = fixture(movie, 3, 2)
    data["speakers"][0]["name_color"] = "#FFFF00"
    data["media"].update(duration_ms=8000, width=960, height=540)
    data["media_pool"][0].update(duration_ms=8000)
    data["media_pool"][0]["video_metadata"].update(width=960, height=540)
    data["edit_sequence"]["source_duration_ms"] = 8000
    data["studio_state"]["bilingual"] = {"mode": "bilingual", "layout": "ink_v1"}
    translations = {}
    for cue, (start, end, en, zh) in zip(data["cues"], [
        (160, 1760, "First light", "第一缕晨光"),
        (2680, 4560, "The tide turns", "潮水转向了"),
        (5600, 7480, "Back home", "回家吧"),
    ]):
        cue.update(start_ms=start, end_ms=end, text=en)
        translations[cue["id"]] = zh
    data["generation_metadata"] = {"translations": translations}
    path = folder / "effects.2byteproj"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    return path


def measure(image):
    """Distinctive colors with slack for antialiasing and YUV conversion."""
    import numpy as np
    from PySide6.QtGui import QImage

    rgba = image.convertToFormat(QImage.Format_RGBA8888)
    h, w = rgba.height(), rgba.width()
    r, g, b, _ = np.frombuffer(rgba.constBits(), np.uint8).reshape(h, w, 4).transpose(2, 0, 1)
    masks = {
        "marker": (r > 200) & (g > 100) & (g < 186) & (b < 76),
        "original": (r > 186) & (g < 105) & (b > 165),
        "translation": (r < 92) & (g > 180) & (b > 180),
        "override": (r < 104) & (g > 185) & (b < 108),
        "speaker": (r > 200) & (g > 205) & (b < 95),
    }
    result = {}
    for key, mask in masks.items():
        if key != "marker":
            mask[:h//3] = False
        y, x = np.nonzero(mask)
        result[key] = dict(count=len(x))
        if len(x):
            result[key].update(x=round(float(x.mean())/w, 4), y=round(float(y.mean())/h, 4))
    return result


def decode(out, report):
    """Exercise the same follower decoder without taking over the desktop."""
    import psutil
    from twobyteasr.playback.video_decode_pipe import VideoDecodePipe

    pipe = VideoDecodePipe(max_size=(960, 540))
    try:
        pipe.request(str(out/"silent.mp4"), 840, 1, True, 1.)
        stop = monotonic()+6
        while monotonic() < stop and not pipe.failed():
            if (frame := pipe.take_frame()) is not None:
                report["pts"] = frame.pts_ms
                break
            sleep(.025)
        status = report["decoder"] = pipe.snapshot()
        print(status["stderr"][-3:], status["error"], flush=True)
        # A Windows venv launcher can be the parent of the actual interpreter.
        pids = [status["pid"]] if status.get("pid") else []
        if pids:
            pids.extend(child.pid for child in psutil.Process(pids[0]).children(recursive=True))
        guarded = [pid for pid in pids if (out.parent/f"roots-{pid}.json").is_file()]
        report["guarded_pids"] = guarded
        report["checks"].append(dict(name="isolated decoder frame",
                                     ok=report.get("pts") == 840 and bool(guarded)))
    finally:
        report["checks"].append(dict(name="decoder exit", ok=pipe.close(3)))


def run(out, project, report):
    import PySide6.QtCore as core
    from PySide6.QtCore import QPoint, QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow, QMenu

    class Settings(QSettings):
        def __init__(self, *args, **kwargs):
            super().__init__(str(out/"preferences.ini"), QSettings.IniFormat)

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(out))
    core.QSettings = Settings
    from twobyteasr.caption_style.style_recipe import FillSpec
    from twobyteasr.playback import gpu_engine
    from twobyteasr.studio.speaker_name_controls import add_action
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.tool_panel_pages import page_index

    app = QApplication([])
    if app.platformName() != "windows":
        raise RuntimeError("A headed Windows desktop is required")
    window = QMainWindow()
    window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    page = SubtitleStudioPage()
    window.setCentralWidget(page)
    player = page.video
    owner = None

    def wait(predicate, label, seconds=5):
        stop = monotonic()+seconds
        while not predicate():
            if monotonic() > stop:
                raise TimeoutError(label)
            QTest.qWait(25)

    def check(label, ok, detail=None):
        report["checks"].append(dict(name=label, ok=bool(ok), detail=detail))
        print("PASS" if ok else "FAIL", label, flush=True)

    def desktop(widget):
        screen = widget.screen()
        pos = widget.mapToGlobal(QPoint())-screen.geometry().topLeft()
        shot = screen.grabWindow(0, pos.x(), pos.y(), widget.width(), widget.height())
        if shot.isNull():
            raise RuntimeError("No desktop pixels")
        return shot.toImage()

    def frame(label, *expected, live=False):
        stop = monotonic() + (0 if live else 2)
        while True:
            image = desktop(player)
            colors = measure(image)
            actual = {k for k, v in colors.items() if k != "marker" and v["count"] >= 20}
            ok = actual == set(expected) and colors["marker"]["count"] > 100
            if ok or monotonic() >= stop:
                break
            QTest.qWait(40)
        if not image.save(str(out/(label+".png"))):
            raise OSError(label)
        report["frames"][label] = dict(colors=colors, ms=page.timeline.playhead_ms,
                                       active=sorted(page.session.active_cue_ids))
        check(label, ok, sorted(actual))
        return colors

    def state(label):
        snap = owner.client.request("studio_snapshot")
        info = owner.client.request("studio_status")
        report["rust"][label] = info
        check(label+" Rust owner", not owner.broken and info["head"] == owner.head
              and info["authority"] == "rust-studio")
        return snap

    def select(combo, key):
        index = combo.findData(key)
        if index < 0:
            raise ValueError(key)
        combo.setCurrentIndex(index)
        QTest.qWait(90)

    def enter(field, number):
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, str(number))
        QTest.keyClick(field, Qt.Key_Return)
        QTest.qWait(320)

    def seek(ms):
        page._seek(ms/1000)
        QTest.qWait(350)

    def choice():
        return (page.session.selected_cue_id, sorted(page.selected_cue_ids()),
                page.context_drawer.currentIndex(), page.undo_stack.index())

    def scene_status(label):
        from dataclasses import asdict
        scene = page.video_compositor
        base = scene._base_layer or {}
        report[label] = dict(ms=scene._project_ms, paused=scene._paused,
                            transform=base.get("transform"), composes_base=scene._composes_base,
                            slots=list(scene._published_slots), samples=[asdict(s) for s in list(scene._samples)[-3:]],
                            predicted=[v["transform"] for v in page._multitrack_preview_layers(page.timeline.playhead_ms)])
        if scene._rendered_frames and not scene._rendered_frames[0].isNull():
            rendered = scene._rendered_frames[0]
            report[label]["rendered"] = measure(rendered)
            rendered.save(str(out/(label+"-compositor.png")))

    def transform_clip(baseline, *colors):
        page.show_tool_panel("video")
        page._video_clip_selected("V1", "v0")
        QTest.qWait(300)
        enter(page.video_scale_x, 70)
        # Position is the centre. The source mark at 15% moves to 60% - 35% * .7.
        enter(page.video_position_x, 60)
        QTest.qWait(500)
        if owner:
            transform = state("transform")["video_tracks"][0]["clips"][0]["transform"]
        else:
            transform = vars(page.project.video_tracks[0].clips[0].transform).copy()
        check("scale and position", transform["scale_x"] == transform["scale_y"] == .7
              and transform["position_x"] == .6, transform)
        report["gpu"] = gpu_engine.status()
        if os.getenv("TWOBYTEASR_GPU_ENGINE"):
            # Flat 2D frames can be composed with QPainter without opening a 3D adapter.
            check("requested GPU module loaded", report["gpu"]["loaded"] and
                  Path(report["gpu"]["module"]).samefile(os.environ["TWOBYTEASR_GPU_ENGINE"]))
        stop = monotonic()+2
        while monotonic() < stop and measure(desktop(player))["marker"].get("x", 0) < .32:
            QTest.qWait(100)
        moved = frame("transformed", *colors)["marker"]
        old = baseline["marker"]
        check("changed marker scale and position", abs(moved.get("x", 0)-.355) < .025
              and .42 < moved["count"]/max(1, old["count"]) < .57, [old, moved])
        desktop(window).save(str(out/"video-tools.png"))
        scene_status("after-transform")

    try:
        page.open_project(project)
        area = window.screen().availableGeometry()
        window.resize(min(area.width()-20, 1560), min(area.height()-55, 980))
        window.move(area.topLeft()+QPoint(8, 28))
        window.show()
        window.activateWindow()
        wait(lambda: page.project and player.controller and player.controller.running, "mpv startup", 18)
        QTest.qWait(900)
        player.set_paused(True)
        player.controller.set_paused(True)
        wait(lambda: player.controller.get_property("pause"), "pause")
        owner = attached(page.project)
        if bool(owner) != (report["mode"] != "probe-python"):
            raise RuntimeError("Studio has no Rust document")
        if report["mode"].startswith("probe"):
            seek(840)
            transform_clip(frame("before"))
            seek(1120)
            frame("post-seek")
            scene_status("after-seek")
            seek(6250)
            menu = QMenu(page)
            add_action(page, menu).trigger()
            QTest.qWait(700)
            frame("names", "speaker", live=True)
            seek(6600)
            frame("names-reseek", "speaker", live=True)
            if owner:
                check("names transaction", state("names")["studio_state"].get("show_speaker_names"))
            return
        initial = state("open")
        check("mpv", Path(player.controller.executable).samefile(os.environ["TWOBYTEASR_MPV"]))
        page._timeline_cue_clicked("c0")
        page.show_tool_panel("style")
        seek(840)
        select(page.style_scope, "all")
        select(page.style_layer, "original")
        page.style_font_size.setValue(78)
        QTest.qWait(550)
        page.style_spacing.setValue(5)
        QTest.qWait(550)
        page.style_outline_width.setValue(6)
        QTest.qWait(550)
        page.style_shadow_blur.setValue(7)
        QTest.qWait(550)
        page._apply_fill_spec(FillSpec.solid("#FFFF22FF"))
        QTest.qWait(300)
        select(page.style_layer, "translation")
        page._apply_fill_spec(FillSpec.solid("#FF00FFFF"))
        QTest.qWait(400)
        baseline = frame("both", "original", "translation")
        desktop(window).save(str(out/"studio.png"))
        check("separate lines", baseline["translation"].get("y", 1) < baseline["original"].get("y", 0))
        saved = state("global-style")
        check("global edits", all(a != b for a, b in zip(initial["cues"], saved["cues"])))
        report["global_style"] = saved["cues"][0]
        check("global size spacing outline", all(
            all(cue["appearance_override"].get(k) == v for k, v in
                dict(font_size=78, spacing=5, outline_width=6).items()) for cue in saved["cues"]))
        report["recipe"] = saved["style_recipes"].get(saved["cues"][0]["style_id"])
        for mode in ("original", "translation", "bilingual"):
            page.bilingual_mode_actions[mode].trigger()
            QTest.qWait(320)
            check(mode+" mode", state(mode)["studio_state"]["bilingual"]["mode"] == mode)
            frame("only-"+mode, *(("original", "translation") if mode == "bilingual" else (mode,)))

        seek(3400)
        page._timeline_cue_clicked("c1")
        select(page.style_scope, "current")
        select(page.style_layer, "original")
        page._apply_fill_spec(FillSpec.solid("#FF11FF22"))
        QTest.qWait(300)
        frame("single", "override", "translation")
        current = state("single-style")
        check("single stable cue", [a["id"] for a, b in zip(saved["cues"], current["cues"])
                                    if a != b] == ["c1"])
        page.undo_stack.undo()
        QTest.qWait(300)
        frame("undo-style", "original", "translation")
        page.undo_stack.redo()
        QTest.qWait(300)
        frame("redo-style", "override", "translation")
        page._timeline_cue_clicked("c2")
        page.show_tool_panel("style")
        seek(400)
        before = choice()
        check("distant manual selection", before[:3] == ("c2", ["c2"], page_index("style")), before)
        controller_type = type(page.cue_controller)
        with patch.object(controller_type, "_select_cue_ui", autospec=True,
                          side_effect=controller_type._select_cue_ui) as selections:
            page._toggle_playback()
            for label, ms, active, colors in (
                ("play-first", 940, ["c0"], ("original", "translation")),
                ("play-gap", 2180, [], ()),
                ("play-next", 3380, ["c1"], ("override", "translation")),
            ):
                wait(lambda: page.timeline.playhead_ms >= ms, label)
                frame(label, *colors, live=True)
                check(label+" highlighter", all(sorted(ids) == active for ids in (
                    page.session.active_cue_ids, page.cue_model.active_cue_ids, page.timeline.active_cue_ids)))
                check(label+" selection and panel", before == choice(), choice())
            page._toggle_playback()
            wait(lambda: player.controller.get_property("pause"), "pause after playback")
            for ms in (6400, 2200, 920, 3340):
                page._seek(ms/1000)
                QTest.qWait(25)
            QTest.qWait(300)
            frame("rapid-seek", "override", "translation")
            check("no manual selection callback", not selections.call_count, selections.call_count)
            check("seek keeps choices", before == choice(), choice())

        page.cue_controller.cancel_selection()
        seek(2140)
        page.timeline.setFocus()
        QTest.keyClick(page.timeline, Qt.Key_K, Qt.ControlModifier)
        QTest.qWait(450)
        check("split", len(state("cut")["video_tracks"][0]["clips"]) == 3)
        seek(3360)
        frame("after-cut", "override", "translation")
        page.undo_stack.undo()
        QTest.qWait(400)
        check("undo split", state("uncut")["video_tracks"] == initial["video_tracks"])
        seek(840)
        frame("after-undo", "original", "translation")
        transform_clip(baseline, "original", "translation")
        page.timeline.setFocus()
        page._command_callbacks["track_gain"]()
        wait(lambda: app.activePopupWidget() is not None, "clip gain popup")
        popup = app.activePopupWidget()
        if popup.objectName() != "clipGainPopup":
            raise RuntimeError(popup.objectName())
        popup.spin.setValue(-6.)
        QTest.qWait(180)
        desktop(popup).save(str(out/"gain.png"))
        QTest.keyClick(popup.spin, Qt.Key_Return)
        QTest.qWait(400)
        final = state("gain")
        gains = [clip.get("gain_db", 0) for clip in final["audio_tracks"][0]["clips"]]
        check("only first clip gain", gains == [-6, 0], gains)
        check("translation text intact", final["generation_metadata"]["translations"]
              == initial["generation_metadata"]["translations"])
        seek(3340)
        frame("transform-reseek", "override", "translation")
        scene_status("after-seek")
        page._timeline_cue_clicked("c1")
        page.show_tool_panel("video")
        QTest.qWait(280)
        panel = page.caption_transform_panel
        select(panel.language, "original")
        enter(panel.controls["position_x"], 35)
        position = frame("position", "override", "translation")
        check("independent caption movement", abs(position["override"].get("x", 0)-.35) < .06
              and abs(position["translation"].get("x", 0)-.5) < .06)
        check("caption movement transaction", state("position")["cues"][1]["transform"]
              != final["cues"][1]["transform"])
        menu = QMenu(page)
        add_action(page, menu).trigger()
        QTest.qWait(510)
        frame("names", "override", "translation", "speaker")
        names = state("names")
        check("names without text mutation", names["studio_state"].get("show_speaker_names")
              and [c["text"] for c in names["cues"]] == [c["text"] for c in initial["cues"]])
        page.show_tool_panel("motion")
        QTest.qWait(260)
        page.motion_inspector.choose("entry", "whip_in")
        QTest.qWait(500)
        motion = state("motion")
        effect = motion["effects"].get(motion["cues"][1]["effect_id"], {})
        check("entry motion transaction", effect.get("entry", {}).get("type") == "whip_in", effect)
        desktop(window).save(str(out/"motion.png"))
    finally:
        window.hide()
        page.close_page()
        if owner:
            owner.close()
            check("worker exit", owner.client.proc.poll() == 0)
        window.deleteLater()
        QTest.qWait(120)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", required=True, type=Path)
    parser.add_argument("--mode", choices=("full", "probe-python", "probe-rust", "decode"), default="full")
    args = parser.parse_args()
    worker = args.worker.resolve(strict=True)
    home = Path(os.environ["TWOBYTE_UNIFIED_HOME"]).resolve(strict=True)
    if not home.is_relative_to(ROOT/"tmp/rust7/runs") or not (home/f"roots-{os.getpid()}.json").is_file():
        raise RuntimeError("Launch through unified_sandbox.py")
    out = home/"effects"
    out.mkdir()
    # Child processes need an absolute __main__ path after chdir under runpy.
    sys.modules["__main__"].__file__ = str(Path(__file__).resolve())
    os.chdir(out)
    os.environ.update(TWOBYTE_UNIFIED_STUDIO="0" if args.mode=="probe-python" else "1", TWOBYTE_DOCUMENT_EXE=str(worker),
                      QT_QPA_PLATFORM="windows", TWOBYTEASR_MPV=str(ROOT/"tools/mpv/mpv.exe"),
                      **{"2BYTEASR_DISABLE_DRIVE_SCAN": "1", "2BYTEASR_INSTALL_ROOT": str(TREE)})
    report = dict(mode=args.mode, worker_sha256=hashlib.sha256(worker.read_bytes()).hexdigest(),
                  checks=[], frames={}, rust={}, passed=False)
    try:
        project = make_project(out)
        if args.mode == "decode":
            decode(out, report)
        else:
            run(out, project, report)
        report["passed"] = all(row["ok"] for row in report["checks"])
    except BaseException:
        report["exception"] = traceback.format_exc()
        raise
    finally:
        (out/"result.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
