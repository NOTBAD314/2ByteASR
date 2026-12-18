"""Time the Studio job from snapshot through publication, in an isolated data root.

Pass a saved 60 fps project, an empty output directory and one or more cases.
The project, audio and media files are read only. Each case runs once, in order.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time


def benchmark(args, case):
    from twobyteasr.exports import studio_export_ui, export_run_log
    from twobyteasr.exports.studio_render import RenderSettings, run_render_job
    from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.media.media_availability import export_sources
    from twobyteasr.system.platform_media import ffmpeg_tool

    raw = args.project.read_bytes()
    project = SubtitleProject.from_dict(json.loads(raw.decode("utf-8-sig")), owned=True)
    seq = sequence_of(project)
    start, end = (args.start_ms, args.start_ms + 20000) if "20" in case else (0, seq.timeline_duration_ms)
    if start < 0 or end > seq.timeline_duration_ms:
        raise ValueError("range outside project")
    seq.in_point_ms, seq.out_point_ms = start, end
    state = project.studio_state
    if case.startswith("clean"):
        state["clip_transitions"] = [t for t in state.get("clip_transitions", []) if t["media"] != "video"]
    state["subtitle_track_visibility"] = {} if case.endswith("burned") else {s.id: False for s in project.speakers}
    target = args.output / (case + ".mp4")
    if target.exists():
        raise FileExistsError(target)
    settings = RenderSettings(
        container="mp4",
        codec="h264",
        encoder="h264_nvenc",
        quality_mode="vbr",
        quality=16,
        bitrate_kbps=10000,
        max_bitrate_kbps=12000,
        fps=60.0,
        audio_codec="copy",
        preset="p4",
        pixel_format="yuv420p",
    )
    ffmpeg = ffmpeg_tool()
    ui = studio_export_ui.StudioExportWorkspace(project, str(args.output / "unused-preview.ass"))
    events = []
    original = export_run_log.note_export

    def note(name, data):
        if name in {
            "export_route",
            "effect_windows",
            "transition_cuda_finished",
            "transition_cuda_fallback",
            "parallel_video_finished",
            "parallel_audio_selection",
            "static_caption_timings",
            "native_packet_mux",
            "smart_gop_selection",
            "smart_gop_fallback",
        }:
            events.append((name, data))
        if name == "validation_finished":
            events.append((name, {k: data[k] for k in ("mode", "coverage", "seconds") if k in data}))
        return original(name, data)

    cancel = threading.Event()
    timer = threading.Timer(90 if "20" in case else 540, cancel.set)
    timer.daemon = True
    export_run_log.note_export = note
    timer.start()
    try:
        mark = time.perf_counter()
        if not export_sources(capture_video_graph(project), start, end):
            raise ValueError("no media in range")
        job = ui._job(target, settings=settings)
        job.export_context.update(
            job_id=target.stem, requested_started_monotonic=mark, parallel_segments=args.workers
        )
        job.preview_callback = None
        frozen = ui._export_project
        if bool(frozen.cues) != case.endswith("burned"):
            raise ValueError("unexpected subtitle visibility")
        if project_requires_advanced(frozen):
            path = AdvancedRendererBackend().render(frozen, ffmpeg, job, cancelled=cancel.is_set)
        else:
            path = run_render_job(ffmpeg, job, cancelled=cancel.is_set)
        wall = time.perf_counter() - mark
        if not target.is_file() or not target.samefile(path):
            raise RuntimeError(f"unexpected output {path!r}, expected {target}")
        if raw != args.project.read_bytes():
            raise RuntimeError("source project changed during benchmark")
        print(
            json.dumps(
                dict(
                    case=case,
                    workers=args.workers,
                    seconds=wall,
                    realtime=(end - start) / 1000 / wall,
                    cues=len(frozen.cues),
                    events=events,
                ),
                default=str,
            ),
            flush=True,
        )
    finally:
        timer.cancel()
        export_run_log.note_export = original
        ui.close()


def main():
    cases = [
        f"{kind}{length}-{mode}"
        for length in ("20", "full")
        for kind in ("clean", "seam")
        for mode in ("hidden", "burned")
    ]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cases", choices=cases, nargs="+")
    parser.add_argument("--workers", type=int, choices=range(5), default=0)
    parser.add_argument("--start-ms", type=int, default=19000)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        TWOBYTEASR_TEST_ROOT=str(args.output / "test-app"),
        TWOBYTEASR_EXPORT_LOG_ROOT=str(args.output / "logs"),
        QT_QPA_PLATFORM="offscreen",
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from twobyteasr.test_isolation import install

    install()
    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    for case in args.cases:
        benchmark(args, case)
        app.processEvents()


if __name__ == "__main__":
    main()
