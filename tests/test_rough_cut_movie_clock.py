"""Check the actual rough-cut command, frozen render graph and bare subtitle file together."""
import shutil
from fractions import Fraction

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_packet_merge import hashes
from tests.test_precise_clock import frame_ids
from tests.test_precise_delivery import job_for
from tests.test_srt_timeline_roundtrip import export, legacy, rows
from twobyteasr.exports.precise_export import probe_streams
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.media.audio_streams import probe_audio_streams
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.projects.subtitle_import import prepare_import, read_subtitles
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.timeline.studio_edit_sequence import projected_cues, sequence_of
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def _bare_roundtrip(project, expected, tmp_path):
    # Remove the sidecar, as when a colleague receives just the SRT.
    bare = tmp_path / "received.srt"
    bare.write_bytes(export(project, tmp_path / "sent").read_bytes())
    assert rows(read_subtitles(bare).rows) == expected
    plan = prepare_import(project, [bare])
    command = ImportSubtitlesCommand(project, plan)
    ids = {c.id for c in plan.cues}
    command.redo()
    assert rows(c for c in projected_cues(project) if c.id in ids) == expected
    command.undo()
    assert rows(projected_cues(project)) == expected
    return bare


def test_twenty_minutes_removed_with_timeline_gap(tmp_path):
    project = legacy([("a.mp4", 1_200_000, 2_400_000), ("a.mp4", 2_400_000, 3_600_000)])
    # Preserve the project gap when projecting source times and importing again.
    sequence = sequence_of(project)
    second = sequence.segments[1]
    second.timeline_in_ms += 3000
    second.timeline_out_ms += 3000
    project.edit_sequence = sequence.to_dict()
    project.cues = [StudioCue(str(i), t, t + 200, str(i), speaker_id="s")
                    for i, t in enumerate((1_200_200, 2_400_500, 3_317_500, 3_599_700))]
    expected = [(t, t + 200, str(i)) for i, t in enumerate((200, 1_203_500, 2_120_500, 2_402_700))]
    _bare_roundtrip(project, expected, tmp_path)


@pytest.fixture(scope="module")
def numbered_movie(tmp_path_factory):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg required")
    source = tmp_path_factory.mktemp("clock") / "source.mp4"
    # Ten cells across each frame encode its source index. The audio independently
    # marks each whole source second, including moments after the removed spans.
    bits = (np.arange(360)[:, None] >> np.arange(10) & 1).astype("uint8")
    raw = np.repeat(np.repeat((bits * 220 + 16)[:, None, :], 32, axis=2), 180, axis=1)
    run_hidden_subprocess([
        ffmpeg, "-v", "error", "-f", "rawvideo", "-pixel_format", "gray",
        "-s", "320x180", "-framerate", "30", "-i", "-", "-f", "lavfi", "-i",
        r"aevalsrc=if(lt(mod(t\,1)\,0.03)\,sin(440*2*PI*t)\,0):s=48000:d=12",
        "-vf", "setsar=1,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
        "-g", "30", "-sc_threshold", "0", "-c:a", "aac", str(source),
    ], input=raw.tobytes(), check=True, timeout=12, purpose="rough cut frame IDs and audio pulses")
    return source


def _derive(source, target, *options):
    run_hidden_subprocess([shutil.which("ffmpeg"), "-v", "error", "-i", str(source),
                           *options, str(target)], check=True, timeout=12, purpose="clock test variant")
    return target


def _render(job):
    notices = []
    target = run_render_job(shutil.which("ffmpeg"), job, progress=notices.append)
    stats = job.completion_metadata.get("packet_export", {})
    warnings = [n.get("notice") for n in notices if n.get("fallback")]
    print(target.name, stats, warnings)
    return target, stats, warnings


def _check_pulses(target, expected_ms):
    with av.open(str(target)) as movie:
        samples = np.concatenate([frame.to_ndarray()[0] for frame in movie.decode(audio=0)])
        hz = movie.streams.audio[0].rate
        peaks = np.flatnonzero(abs(samples) > .12)
        pulses = peaks[np.r_[True, np.diff(peaks) > hz * .2]] * 1000 / hz
        assert len(pulses) == len(expected_ms)
        errors = pulses - expected_ms
        print("pulse errors (ms)", errors)
        assert max(abs(errors)) < 2


def _check_blank_project(target, duration_ms, bare, expected, tmp_path):
    blank = SubtitleProject(StudioMedia(str(target), duration_ms=duration_ms, width=320, height=180))
    blank.validate()
    ImportSubtitlesCommand(blank, prepare_import(blank, [bare])).redo()
    assert rows(projected_cues(blank)) == expected
    assert export(blank, tmp_path / "returned").read_bytes() == bare.read_bytes()


def test_rough_cut_audio_picture_and_srt(numbered_movie, tmp_path):
    project = SubtitleProject(StudioMedia(str(numbered_movie), duration_ms=12000, width=320, height=180),
                              speakers=[StudioSpeaker("s", "甲")],
                              cues=[StudioCue(str(t), t, t+100, str(t), speaker_id="s")
                                    for t in range(1000, 12000, 1000)])
    project.validate()
    project.media_pool[0].video_metadata["fps"] = 30
    command = rough_cut_apply_command(project, [(0, 200), (4200, 4500), (7900, 8200)])
    command.redo()
    expected = [(t-shift, t-shift+100, str(t)) for t in range(1000, 12000, 1000) if t != 8000
                for shift in [200 if t < 4200 else 500 if t < 7900 else 800]]
    assert rows(projected_cues(project)) == expected
    project = load_project(save_project(project, tmp_path / "cut.2byteproj"))
    bare = _bare_roundtrip(project, expected, tmp_path)
    graph = capture_video_graph(project)
    assert graph["duration_ms"] == 11200
    target = tmp_path / "cut.mp4"
    job = RenderJob(str(numbered_movie), "", str(target), RenderSettings(encoder="libx264"),
                    start_seconds=0, duration_seconds=11.2, video_graph=graph,
                    export_context=dict(delivery_mode="auto", parallel_segments=1))
    target, stats, warnings = _render(job)
    assert stats.get("strategy") == "SMART_RENDER", warnings
    assert (stats["copied_packets"], stats["encoded_frames"]) == (240, 96)
    assert frame_ids(target) == [*range(6, 126), *range(135, 237), *range(246, 360)]
    with av.open(str(target)) as movie:
        assert all(f.pts * f.time_base == Fraction(i, 30) for i, f in enumerate(movie.decode(video=0)))
    _check_pulses(target, [start for start, _, _ in expected])
    _check_blank_project(target, 11200, bare, expected, tmp_path)


@pytest.mark.parametrize("container", ["mp4", "mkv"])
def test_two_different_pictures_copy_every_packet(numbered_movie, tmp_path, container):
    first = numbered_movie
    options = ["-c:v", "libx264", "-g", "30", "-sc_threshold", "0", "-preset", "veryfast", "-an"]
    if container == "mkv":
        # Matroska preserves the range tag. Set it explicitly on both clips since
        # FFmpeg may infer a range only after filtering the negative picture.
        options += ["-color_range", "tv"]
        first = _derive(numbered_movie, tmp_path / "first.mkv", *options)
    second = _derive(numbered_movie, tmp_path / f"negative.{container}", "-vf", "negate", *options)
    job = job_for(first, tmp_path / "concat.mp4", [(first, 0, 12000), (second, 0, 12000)], "lossless")
    job.video_graph["audio_mix"] = []
    job.settings.audio_codec = "none"
    target, stats, _ = _render(job)
    assert stats["strategy"] == "CONCAT_STREAM_COPY"
    assert hashes(target) == hashes(first) + hashes(second)
    assert frame_ids(target) == list(range(360)) + [1023-n for n in range(360)]


def test_idr_cut_keeps_picture_and_audio_aligned(numbered_movie, tmp_path):
    job = job_for(numbered_movie, tmp_path / "idr.mp4", [(numbered_movie, 1000, 11000)], "lossless")
    target, stats, _ = _render(job)
    assert stats["encoded_frames"] == 0
    assert hashes(target) == hashes(numbered_movie)[30:330]
    assert frame_ids(target) == list(range(30, 330))
    _check_pulses(target, np.arange(10) * 1000)


def test_strict_copy_rejects_non_idr(numbered_movie, tmp_path):
    target = tmp_path / "reject.mp4"
    job = job_for(numbered_movie, target, [(numbered_movie, 200, 11500)], "lossless")
    with pytest.raises(ValueError, match="IDR"):
        _render(job)
    assert not target.exists()
    assert job.export_context["inward_range"] == (800, 10800, 800, -500)


def test_ntsc_display_rate_keeps_exact_source_clock(numbered_movie, tmp_path):
    rate = Fraction(30000, 1001)
    source = _derive(numbered_movie, tmp_path / "ntsc.mp4", "-vf", f"fps={rate}", "-an",
                     "-c:v", "libx264", "-g", "30", "-sc_threshold", "0", "-preset", "veryfast")
    job = job_for(source, tmp_path / "ntsc_cut.mp4", [(source, 1001, 11011)], "lossless")
    job.video_graph.update(fps=29.97, audio_mix=[])
    job.settings.audio_codec = "none"
    target, stats, _ = _render(job)
    assert stats["copied_packets"] == 300
    assert hashes(target) == hashes(source)[30:330]
    with av.open(str(target)) as movie:
        assert [f.pts*f.time_base for f in movie.decode(video=0)] == [i/rate for i in range(300)]


def test_burn_appears_only_on_requested_frames(numbered_movie, tmp_path):
    ass = tmp_path / "subtitle.ass"
    ass.write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 320
PlayResY: 180
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,44,&H000000FF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:04.00,0:00:05.00,Default,,0,0,0,,HELLO
""", encoding="utf8")
    job = job_for(numbered_movie, tmp_path / "burn.mp4", [(numbered_movie, 0, 12000)])
    job.ass_path = str(ass)
    target, stats, _ = _render(job)
    assert not stats and hashes(target) != hashes(numbered_movie)
    red = []
    with av.open(str(target)) as movie:
        for i, frame in enumerate(movie.decode(video=0)):
            image = frame.to_ndarray(format="rgb24").astype(int)
            if (image[:, :, 0] - image[:, :, 1] > 100).sum() > 50:
                red.append(i)
    assert red == list(range(120, 150))


def test_incompatible_rates_use_full_encode(numbered_movie, tmp_path):
    second = _derive(numbered_movie, tmp_path / "25.mp4", "-vf", "fps=25,negate", "-c:v", "libx264",
                     "-g", "25", "-sc_threshold", "0", "-preset", "veryfast", "-c:a", "copy")
    job = job_for(numbered_movie, tmp_path / "mixed.mp4", [(numbered_movie, 0, 5000), (second, 0, 5000)])
    target, stats, warnings = _render(job)
    assert not stats and warnings
    frames = frame_ids(target)
    assert len(frames) == 300 and frames[:150] == list(range(150)) and min(frames[150:]) > 800


def test_whole_vfr_keeps_pts_and_subtitle_anchors(numbered_movie, tmp_path):
    source = _derive(numbered_movie, tmp_path / "vfr.mp4", "-vf", r"select=not(eq(mod(n\,3)\,1))",
                     "-fps_mode", "vfr", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "copy")
    job = job_for(source, tmp_path / "vfr_copy.mp4", [(source, 0, 12000)])
    target, stats, _ = _render(job)
    assert stats["strategy"] == "DIRECT_REMUX"

    def pts(path):
        with av.open(str(path)) as movie:
            return [f.pts * f.time_base for f in movie.decode(video=0)]

    stamps = pts(source)
    assert len(set(np.diff(stamps))) > 1
    assert stamps == pts(target) and hashes(target) == hashes(source)
    times = [round(1000 * stamps[i]) for i in (0, len(stamps)//2, -2)]
    project = SubtitleProject(StudioMedia(str(source), duration_ms=12000), speakers=[StudioSpeaker("s", "甲")],
                              cues=[StudioCue(str(t), t, t+20, str(t), speaker_id="s") for t in times])
    project.validate()
    expected = [(t, t+20, str(t)) for t in times]
    bare = _bare_roundtrip(project, expected, tmp_path)
    _check_blank_project(target, 12000, bare, expected, tmp_path)


def test_late_aac_keeps_silence_before_first_pulse(numbered_movie, tmp_path):
    source = _derive(numbered_movie, tmp_path / "late.mp4", "-itsoffset", "0.300", "-i", str(numbered_movie),
                     "-map", "0:v", "-map", "1:a", "-c", "copy", "-t", "12")
    streams, info, _ = probe_streams(shutil.which("ffmpeg"), source, lambda: False)
    project = SubtitleProject(StudioMedia(str(source), duration_ms=12000, width=320, height=180))
    project.validate()
    project.media_pool[0].video_metadata["fps"] = 30
    project.media_pool[0].audio_metadata["streams"] = probe_audio_streams(streams, 1000*float(info["start_time"]))
    job = job_for(source, tmp_path / "aligned.mp4", [(source, 0, 12000)])
    job.video_graph = capture_video_graph(project)
    assert job.video_graph["audio_mix"][0]["stream_start_ms"] > 250
    target, stats, _ = _render(job)
    assert stats["audio"] == "mix" and hashes(target) == hashes(source)
    _check_pulses(target, np.arange(12)*1000 + 300)
