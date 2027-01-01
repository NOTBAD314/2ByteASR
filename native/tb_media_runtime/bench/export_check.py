"""Full-size, real Studio export. Independent verification runs after timing.

python native/tb_media_runtime/bench/export_check.py SCENE_DIR NEW_DIR
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
import json
import os
from pathlib import Path
import sys
import time

from scene_media import digest, run, save
from studio_metrics import distribution

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def validate_movie(movie, ffmpeg, out, scene, rows):
    import numpy as np

    probe = ffmpeg.with_name("ffprobe.exe")
    parsed = json.loads(
        run(
            [
                probe,
                "-v",
                "error",
                "-show_packets",
                "-show_streams",
                "-show_format",
                "-show_entries",
                "packet=stream_index,pts,dts,duration,flags,size",
                "-of",
                "json",
                movie,
            ],
            40,
        )
    )
    save(out / "probe.json", parsed)
    video, audio = parsed["streams"]
    assert (
        video["codec_name"],
        video["width"],
        video["height"],
        video["avg_frame_rate"],
        video["pix_fmt"],
        video["nb_frames"],
    ) == ("h264", 3840, 2160, "60/1", "yuv420p", "600")
    assert (video["color_space"], video["color_range"]) == ("bt709", "tv")
    assert audio["codec_name"] == "aac" and audio["channels"] == 2 and int(audio["sample_rate"]) == 48000
    assert abs(float(audio["duration"]) - 10) < 1 / 48000
    packets = [p for p in parsed["packets"] if p["stream_index"] == video["index"]]
    assert len(packets) == 600 and all(p["pts"] == p["dts"] for p in packets)
    clock = Fraction(video["time_base"])
    assert all(
        clock * p["pts"] == Fraction(i, 60) and clock * p["duration"] == Fraction(1, 60)
        for i, p in enumerate(packets)
    )
    # This independent CPU decode samples the final file only. No such
    # command appears in the production encoder or its throughput counters.
    args = [ffmpeg, "-nostdin", "-v", "error", "-threads", "4", "-filter_threads", "2", "-i", movie]
    raw = run(
        [
            *args,
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            "crop=3840:16:0:128,scale=12:1:flags=area,format=gray",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        120,
    )
    codes = [
        sum(int(v > 128) << j for j, v in enumerate(sample))
        for sample in np.frombuffer(raw, np.uint8).reshape(-1, 12)
    ]
    assert len(codes) == len(rows) == 600
    expected = json.loads((scene / "frames.json").read_text("utf-8"))
    cues = json.loads((scene / "captions.json").read_text("utf-8"))["cues"]
    bad = []
    for i, (row, code) in enumerate(zip(rows, codes)):
        stamp = row["stamp"]
        assert not row["presented"] and not row["video_uploads"]
        assert stamp["frame"] == i and stamp["project_time"] == dict(ticks=i, scale=60)
        layers = expected[i]["inputs"]
        assert len(layers) == len(stamp["sources"])
        t = (i * 1_000_000 + 30) // 60
        times = [
            (c["id"], t - c["start_us"] + c["offset_us"], c["offset_us"])
            for c in cues
            if c["start_us"] <= t < c["end_us"]
        ]
        assert times == [(c["id"], c["local_us"], c["cut_phase_us"]) for c in stamp["captions"]]
        for layer, src in zip(layers, stamp["sources"]):
            assert src["level"] in ("Z1", "Z2") and src["color"]["spec"] == layer["color"]
            assert [src["track"], src["clip"]] == json.loads(layer["layer_id"])
            assert src["request_us"] == layer["source_us"]
            assert abs(src["pts_us"] - ((layer["source_us"] + 1) * 60 // 1_000_000) * 1_000_000 / 60) <= 1
        wanted = 0 if not layers else 2048 + ((layers[0]["source_us"] + 1) * 60 // 1_000_000)
        if code != wanted:
            bad.append((i, code, wanted))
    save(out / "decoded-codes.json", dict(codes=codes, mismatches=bad))
    assert not bad, bad[:8]
    pcm = np.frombuffer(
        run([*args, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "48000", "-f", "f32le", "pipe:1"], 45), "<f4"
    )
    assert 480000 <= len(pcm) < 481024
    levels = {}
    for at in (1.0, 4.9, 8.1):
        block = pcm[round(at * 48000) : round((at + 0.5) * 48000)]
        bins = abs(np.fft.rfft(block * np.hanning(len(block)))) * 4 / len(block)
        levels[str(at)] = {str(hz): float(max(bins[max(0, hz // 2 - 2) : hz // 2 + 4])) for hz in (997, 1601)}
    # Center of the black gap, away from codec ringing at both boundaries.
    silence = float(abs(pcm[round(7.05 * 48000) : round(7.2 * 48000)]).max())
    save(out / "sound.json", dict(at=levels, gap_peak=silence, samples=len(pcm)))
    assert silence < 0.0002 and all(min(x.values()) > 0.0005 for x in levels.values()), (levels, silence)
    return dict(
        frames=len(packets),
        source_codes=len(codes),
        gap_peak=silence,
        audio_samples=len(pcm),
        levels=levels,
        sha256=digest(movie),
        chroma=video.get("chroma_location"),
    )


def main(scene, out, mode="cbr"):
    if "tmp" not in out.parts or not __debug__:
        raise SystemExit("Use an isolated directory below tmp with assertions enabled")
    out.mkdir(exist_ok=False, parents=True)
    os.environ.update(
        TWOBYTEASR_TEST_ROOT=str(out / "isolated"),
        TWOBYTEASR_MEDIA_RUNTIME="1",
        QT_QPA_PLATFORM="offscreen",
        **{"2BYTEASR_USER_DATA_ROOT": str(out / "local")},
    )
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.exports.smart_render import render_studio_job
    from twobyteasr.exports.export_validation import capture_source_versions
    from twobyteasr.exports.export_timeline import output_canvas, write_snapshot_ass
    from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
    from twobyteasr.system.platform_media import ffmpeg_tool

    ffmpeg = ffmpeg_tool()
    assert ffmpeg.is_file()
    identity = json.loads((scene / "manifest.json").read_text("utf-8"))
    assert digest(scene / "project.json") == identity["sha256"]["project.json"]
    project = SubtitleProject.from_dict(json.loads((scene / "project.json").read_text("utf-8")))
    settings = RenderSettings(
        width=3840,
        height=2160,
        fps=60,
        quality_mode=mode,
        bitrate_kbps=60000,
        max_bitrate_kbps=60000,
        preset="p4",
        encoder="h264_nvenc",
        audio_codec="aac",
        audio_sample_rate=48000,
        audio_channels=2,
    )
    ass = out / "snapshot.ass"
    movie = out / "film.mp4"
    frames, events, progress = [], [], []

    def log(action, data):
        if action == "media_runtime_frame":
            frames.append(data)
        elif action in (
            "command_created",
            "studio_route",
            "media_runtime",
            "unified_wgpu",
            "validated_output",
        ):
            events.append([action, data])

    clock = time.perf_counter()
    output_canvas(project, 3840, 2160)
    write_snapshot_ass(project, ass, fps=60, start_ms=0, skip_empty=True, require_layout_fit=True)
    graph = capture_video_graph(project)
    source_versions = capture_source_versions(
        [a["canonical_source"] for a in graph["media_pool"]], lambda: None
    )
    revision = "sha256:" + identity["sha256"]["project.json"]
    job = RenderJob(
        project.media.path,
        str(ass),
        str(movie),
        settings,
        video_graph=graph,
        duration_seconds=10,
        export_project_data=project.to_dict(),
        export_context=dict(
            delivery_mode="full",
            studio_engine_v2=True,
            advanced_display=True,
            project_revision=revision,
            ass_sha256=digest(ass),
            source_versions=source_versions,
            validation_mode="quick",
        ),
    )
    prepared = time.perf_counter()

    def runner(ffmpeg, job, **kw):
        return AdvancedRendererBackend().render(project, ffmpeg, job, **kw)

    try:
        result = render_studio_job(ffmpeg, job, runner, advanced=True, trace=log, progress=progress.append)
        finished = time.perf_counter()
    finally:
        for name, values in [("frames", frames), ("events", events), ("progress", progress)]:
            with (out / f"{name}.jsonl").open("w", encoding="utf-8") as fp:
                for value in values:
                    fp.write(json.dumps(value, ensure_ascii=False, default=str) + "\n")
        (out / "metadata.json").write_text(
            json.dumps(job.completion_metadata, default=str, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    receipt = job.completion_metadata["media_runtime"]
    assert Path(result) == movie and receipt["route"] == "D3D12-NVENC" and receipt["revision_key"] == revision
    assert receipt["process"] != os.getpid() and receipt["frames"] == receipt["packets"] == 600
    assert receipt["output_fence"] >= 600 and receipt["plane_inputs"] == 1206
    assert receipt["direct_slices"] + receipt["gpu_copies"] == 1206 and receipt["black_intervals"] == [
        [420, 435]
    ]
    assert receipt["video_uploads"] == receipt["diagnostic_readbacks"] == receipt["diagnostic_bytes"] == 0
    assert len(frames) == 600 and all(f["stamp"]["revision"] == receipt["revision"] for f in frames)
    assert Counter(len(f["stamp"]["sources"]) for f in frames) == {0: 15, 2: 549, 3: 36}
    assert all(f["level"] in ("Z1", "Z2") for f in frames if f["stamp"]["sources"])
    assert all(f["level"] is None for f in frames[420:435])
    assert all(
        f["caption_drawn"]
        or not f["stamp"]["captions"]
        or min(c["local_us"] for c in f["stamp"]["captions"]) == 0
        for f in frames
    )
    coverage = job.completion_metadata["render_coverage"]
    assert coverage["engine"] == "tb_media_runtime" and coverage["gpu_encode"] and coverage["gpu_composition"]
    commands = [v for event, v in events if event == "command_created"]
    assert any("copy" in c and "h264" in c for c in commands)
    assert not any("rawvideo" in c or "pipe:0" in c for c in commands)
    assert not list(out.glob(".media-runtime-*")) and not list(out.glob("*.partial.mp4"))
    stats = {k: distribution(f["stages_us"][k] for f in frames) for k in frames[0]["stages_us"]}
    report = dict(
        whole_seconds=finished - clock,
        router_seconds=finished - prepared,
        speed=10 / (finished - clock),
        staged_seconds=prepared - clock,
        receipt=receipt,
        stages_us=stats,
        inputs=identity["assets"],
        project_sha256=digest(scene / "project.json"),
    )
    save(out / "timing.json", report)
    report["verification"] = validate_movie(movie, ffmpeg, out, scene, frames)
    save(out / "accepted.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), *sys.argv[3:])
