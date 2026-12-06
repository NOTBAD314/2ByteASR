"""打码真窗口检查（2026-11-30）：合成影片 + 真 mpv，人工或自动化在画面上拖框、跟踪、撤销。

打开一个只含合成影片的临时工程，选中 V1 片段并展开「打码」卡片，停在 5 秒。
每秒把状态写到 ``<out>/state.json``（框数、关键帧数、撤销步数、mpv 的 vf），
出现 ``<out>/quit`` 或到时限后退出并写最终状态。

用法：python scripts/verify_redaction_headed.py --video <合成影片> --out <tmp 目录> [--seconds 600]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--seconds", type=float, default=600.0)
    parser.add_argument("--draw", action="store_true", help="turn on box drawing after opening")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "quit").unlink(missing_ok=True)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    video = Path(args.video).resolve()
    project = SubtitleProject(media=StudioMedia(path=str(video), display_name=video.name, duration_ms=40_000,
                                                fingerprint="synthetic-redaction", width=1280, height=720),
                              cues=[StudioCue("cue", 1_000, 3_000, "打码测试")])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720, fps=30)
    path = save_project(project, out / "redaction-check.2byteproj")
    page = SubtitleStudioPage()
    page.resize(1600, 980)
    page.showMaximized()
    ready = {"done": False}
    page.open_project(str(path), on_ready=lambda: ready.__setitem__("done", True))
    started = time.monotonic()

    def state() -> dict:
        project = page.project
        clip = project.video_tracks[0].clips[0] if project and project.video_tracks and project.video_tracks[0].clips else None
        boxes = (clip.effects or {}).get("redactions", []) if clip else []
        controller = getattr(page.video, "controller", None)
        vf = ""
        try:
            vf = str(controller.get_property("vf", "") if controller else "")
        except Exception as error:  # noqa: BLE001
            vf = f"<{error}>"
        return dict(ready=ready["done"], seconds=round(time.monotonic() - started, 1),
                    playhead_ms=int(page.timeline.playhead_ms), undo_count=page.undo_stack.count(),
                    undo_index=page.undo_stack.index(),
                    undo_texts=[page.undo_stack.text(i) for i in range(page.undo_stack.count())],
                    boxes=[dict(id=b.get("id"), kind=b.get("kind"), start_ms=b.get("start_ms"), end_ms=b.get("end_ms"),
                                keyframes=len(b.get("keyframes", [])), first=b.get("keyframes", [{}])[0])
                           for b in boxes],
                    status=page.redaction_status.text() if hasattr(page, "redaction_status") else "",
                    mpv_vf_has_redaction="sendcmd" in vf, mpv_vf_chars=len(vf),
                    canvas=canvas_state())

    def canvas_state() -> dict:
        control = getattr(page, "_redaction", None)
        if control is None:
            return {}
        canvas = control.canvas
        from PySide6.QtWidgets import QWidget
        siblings = [w for w in canvas.parentWidget().children() if isinstance(w, QWidget)]
        return dict(visible=canvas.isVisible(), geometry=list(canvas.geometry().getRect()),
                    draw_mode=control.draw_mode, mask_empty=canvas.mask().isEmpty(),
                    native=canvas.testAttribute(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.WidgetAttribute.WA_NativeWindow),
                    parent=type(canvas.parentWidget()).__name__,
                    stack=[f"{type(w).__name__}:{w.objectName()}:{int(w.isVisible())}" for w in siblings])

    prepared = {"done": False}

    def tick() -> None:
        if ready["done"] and not prepared["done"]:
            prepared["done"] = True
            track = page.project.video_tracks[0]
            page.timeline.selected_video_track_id = track.id
            page.timeline.selected_video_clip_id = track.clips[0].id
            page.selected_cue_id = ""
            page._refresh_video_transform_panel()
            tabs = getattr(page, "inspector_tabs", None) or getattr(page, "right_tabs", None)
            page._seek(5.0)
            page.redaction_card.set_expanded(True)
            if "--draw" in sys.argv:
                QTimer.singleShot(3000, lambda: page.redaction_draw.setChecked(True))
        (out / "state.json").write_text(json.dumps(state(), ensure_ascii=False, indent=2), encoding="utf-8")
        if (out / "quit").exists() or time.monotonic() - started > args.seconds:
            timer.stop()
            page.close_page()
            app.quit()

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(1000)
    app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
