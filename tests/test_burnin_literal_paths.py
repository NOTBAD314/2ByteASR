"""Decode the real libass output. A typed Windows path is one line of ink."""
from pathlib import Path
import time

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
from twobyteasr.projects.subtitle_import import read_subtitles
from twobyteasr.system.processes import run_hidden_subprocess


FFMPEG = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
# The first and last glyphs match the controls so their side bearings match.
PATHS = (r"C:\New", r"C:\notes", r"D:\home", r"D:\Work", r"UNC \\PC\out")


@pytest.fixture(scope="module", params=["", "kf"])
def burned(tmp_path_factory, request):
    if not FFMPEG.is_file():
        pytest.skip("bundled FFmpeg required")
    app = QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp("中 [A], &'字; #1")
    media = folder / "來源 [2]'s.mp4"
    output = folder / "成片 [2]'s.mp4"
    values = [s for path in PATHS for s in (path, path.replace("\\", "/"))]
    duration = len(values) / 2
    run_hidden_subprocess(
        [str(FFMPEG), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
         f"color=black:s=640x360:d={duration}:r=30", "-c:v", "libx264", "-threads", "2", str(media)],
        purpose="literal caption path fixture", check=True, timeout=15)
    project = SubtitleProject(
        media=StudioMedia(str(media), width=640, height=360, duration_ms=int(duration * 1000)),
        styles=[SubtitleStyle("default", "Mono", font_family="JetBrains Mono", font_size=100,
                              position_x=960, position_y=780, outline_width=0, shadow=0)],
        cues=[StudioCue(str(i), 500*i + 100, 500*i + 400, text) for i, text in enumerate(values)])
    project.validate()
    if request.param:
        from twobyteasr.subtitle_rules.karaoke_timing import realign
        for cue in project.cues:
            cue.transform["karaoke"] = realign(project, cue, "char", words=())
    options = SubtitleExportOptions(frozenset({"srt", "ass", "txt"}), karaoke_tag=request.param)
    files = {item.format: item.path for item in export_subtitle_artifacts(project, folder, "字幕 [1]'s", options)}
    assert files["txt"].read_text("utf8").splitlines() == values
    for ext in ("srt", "ass"):
        assert [row.text for row in read_subtitles(files[ext]).rows] == values
    job = RenderJob(str(media), str(files["ass"]), str(output),
                    RenderSettings(encoder="libx264", preset="ultrafast", quality_mode="crf", quality=14,
                                   width=640, height=360, fps=30, audio_codec="none"),
                    duration_seconds=duration)
    deadline = time.monotonic() + 30
    run_render_job(FFMPEG, job, cancelled=lambda: time.monotonic() > deadline)
    boxes = []
    with av.open(str(output)) as result:
        for frame in result.decode(video=0):
            y, x = np.nonzero(frame.to_ndarray(format="gray") > 128)
            boxes.append((int(x.max()-x.min()+1), int(y.max()-y.min()+1), len(x)) if len(x) else None)
    assert len(boxes) == len(values) * 15 and app is not None
    return boxes


@pytest.mark.parametrize("i,path", enumerate(PATHS))
def test_literal_paths_keep_one_glyph_per_character_and_one_line(burned, i, path):
    # Same monospaced face and string, with forward slashes as the control.
    literal, control = burned[30*i + 7], burned[30*i + 22]
    assert literal and control
    assert abs(literal[1] - control[1]) <= 2, (path, literal, control)
    assert abs(literal[0] - control[0]) <= 2, (path, literal, control)
    # A hard space in place of "\h" can have the right width despite losing h.
    assert literal[2] == pytest.approx(control[2], rel=.07), (path, literal, control)


def test_rendered_intervals_match_the_srt_on_every_frame(burned):
    assert [i for i, box in enumerate(burned) if box] == [
        i for i in range(len(burned)) if 3 <= i % 15 < 12]


def test_path_next_to_real_breaks_and_existing_ass_escape_conventions():
    from twobyteasr.exports.studio_subtitle_export import _ass_visible_text
    from twobyteasr.projects.studio_project import parse_ass_dialogue_line
    from twobyteasr.rendering.ass_compiler import escape_ass_text

    text = "UNC \\\\PC\\out\\\nC:\\New\\notes\\home"
    header = "Dialogue: 0,0:00:00.00,0:00:01.00,Default,S00,0,0,0,,"
    for payload in (escape_ass_text(text), r"UNC \\\\PC\\out\\\NC:\\New\\notes\\home"):
        assert _ass_visible_text(payload) == text
        assert parse_ass_dialogue_line(header + payload)[-1] == text.replace("\n", " ")
