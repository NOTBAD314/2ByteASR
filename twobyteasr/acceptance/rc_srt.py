"""Candidate-only Studio clock audit. The caller supplies an isolated profile."""
import json
from pathlib import Path
import time

from PySide6.QtWidgets import QApplication

from ..projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project, hydrate_media_contract,
)
from ..projects.subtitle_import import read_subtitles, prepare_import
from ..timeline.studio_edit_sequence import identity_sequence, delete_timeline_range, projected_cues
from ..timeline.subtitle_import_command import ImportSubtitlesCommand
from ..exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from ..projects.srt_diagnostics import compare_srt, comparison_summary
from ..studio.studio_helpers import probe_media_identity


def _check(condition, message):
    if not condition:
        raise RuntimeError(message)


def _rows(cues):
    return [(c.start_ms, c.end_ms, c.text) for c in cues]


def _export(project, folder):
    return export_subtitle_artifacts(project, folder, "movie", SubtitleExportOptions())[0].path


def _prepare(source, folder, report):
    identity = probe_media_identity(str(source))
    duration = int(identity["duration_ms"])
    _check(duration > 3_605_000, "Short SRT source")
    media = StudioMedia(str(source), duration_ms=duration)
    cut = delete_timeline_range(identity_sequence(media), 0, 1_200_000)
    report.update(source_ms=duration, cut_ms=cut.timeline_duration_ms)
    _check(cut.timeline_duration_ms == duration - 1_200_000, "Ripple delete failed")
    expected = [(t, t + 2000, f"CLOCK TEST {i}") for i, t in
                enumerate((1000, 1_200_500, 2_120_500, 2_400_700))]
    project = SubtitleProject(media, speakers=[StudioSpeaker("s", "S")], edit_sequence=cut.to_dict())
    project.cues = [StudioCue("removed", 100, 500, "REMOVED", speaker_id="s")] + [
        StudioCue(str(i), a + 1_200_000, b + 1_200_000, label, speaker_id="s")
        for i, (a, b, label) in enumerate(expected)]
    _check(_rows(projected_cues(project)) == expected, "Source projection failed")
    bare = folder / "received.srt"
    bare.write_bytes(_export(project, folder / "sent").read_bytes())
    _check(_rows(read_subtitles(bare).rows) == expected, "Bare SRT timing")
    plan = prepare_import(project, [bare])
    ids = {c.id for c in plan.cues}
    command = ImportSubtitlesCommand(project, plan)
    command.redo()
    report["same_project"] = _rows(c for c in projected_cues(project) if c.id in ids)
    _check(report["same_project"] == expected, "Duplicate clock mapping")
    command.undo()
    _check(_rows(projected_cues(project)) == expected, "Import undo")
    shifted = folder / "shifted.srt"
    shifted.write_bytes(bare.read_bytes().replace(b"00:35:20,500", b"00:15:20,500")
                        .replace(b"00:35:22,500", b"00:15:22,500"))
    diff = report["negative_control"] = compare_srt(bare, shifted)
    report["summary"] = comparison_summary(diff)
    _check(diff["first_time_difference"] == 3 and diff["by_row_changes"][1]["offset_ms"] ==
           [-1_200_000, -1_200_000], "Missed 20-minute shift")
    return bare, expected


def _window(folder, app, report, bare, expected, page=None):
    from PIL import Image
    from ..playback.audio_engine import studio_ffmpeg_path
    from ..system.processes import run_hidden_subprocess
    from ..studio.studio_ui import SubtitleStudioPage

    def wait(seconds, test=None):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if test and test():
                return True
            time.sleep(.01)
        return False

    def open_copy(path):
        ready = []
        page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
        _check(wait(12, lambda: ready and page.video.controller.running), "Studio open " + path.name)

    def pixels(label, ms, visible):
        page.timeline.set_playhead(ms)
        page.timeline.seek_requested.emit(ms / 1000)
        wait(.85)
        path = folder / (label + ".png")
        page.video.controller.screenshot_to_file(str(path), mode="window", fast=True)
        _check(wait(2, path.is_file), "No mpv capture " + label)
        wait(.1)
        with Image.open(path) as image:
            area = image.convert("L").crop((0, int(image.height * .55), image.width, image.height))
            count = sum(area.histogram()[216:])
        report[label] = dict(ms=page.timeline.playhead_ms, white=count)
        _check(abs(page.timeline.playhead_ms - ms) < 300, "Seek " + label)
        _check(count > 80 if visible else count < 20, "mpv " + label)

    # Keep the long clock check above purely structural. Use a separate
    # 20-second transport fixture for the MPV and nonzero-head checks.
    expected = [(ms, ms+2000, label) for ms, (_, _, label) in
                zip((1000, 6000, 12000, 17000), expected)]
    movie = folder / "black.mp4"
    run_hidden_subprocess([str(studio_ffmpeg_path()), "-v", "error", "-nostdin", "-f", "lavfi",
                           "-i", "color=c=black:s=320x180:r=5:d=20",
                           "-c:v", "libx264", "-preset", "ultrafast", str(movie)],
                          purpose="rc-srt-clock", timeout=15, check=True)
    target = SubtitleProject(media=StudioMedia(str(movie), duration_ms=20000, width=320, height=180))
    hydrate_media_contract(target, probe_media_identity(str(movie)))
    target.validate()
    reference = SubtitleProject(media=target.media, speakers=[StudioSpeaker("s", "S")])
    reference.cues = [StudioCue(str(i), a, b, text, speaker_id="s")
                      for i, (a,b,text) in enumerate(expected)]
    bare = folder/"short.srt"
    bare.write_bytes(_export(reference, folder/"reference").read_bytes())
    empty = save_project(target, folder / "empty.2byteproj")
    separate = page is None
    if separate:
        page = SubtitleStudioPage()
        page.resize(1360, 810)
        page.show()
    try:
        open_copy(empty)
        page.video.set_paused(True)
        page.timeline.set_playhead(9_000)
        page.timeline.seek_requested.emit(9.0)
        wait(.85)
        report["import_head_ms"] = page.timeline.playhead_ms
        _check(abs(report["import_head_ms"] - 9_000) < 300, "Nonzero playhead")
        plan = page._import_subtitle_files([bare])
        _check(plan and _rows(page.project.cues) == expected, "Studio import")
        wait(.5)
        saved = save_project(page.project, folder / "saved.2byteproj")
        previous = page.project
        open_copy(saved)
        _check(page.project is not previous and _rows(page.project.cues) == expected, "Reopen")
        again = _export(page.project, folder / "roundtrip")
        report["comparison"] = compare_srt(bare, again, page.project)
        _check(report["comparison"]["pattern"] == "same" and again.read_bytes() == bare.read_bytes(),
               "SRT round trip")
        page.video.set_paused(True)
        pixels("before", 400, False)
        pixels("during", 1800, True)
        pixels("after", 3800, False)
        pixels("late", 12_800, True)
    finally:
        if separate:
            page.close_page()
            page.deleteLater()
        wait(.35)


def run(out: Path, app: QApplication, *, page=None):
    report = {"ok": False, "display_media": "generated black 5 fps"}
    try:
        folder = out / "srt-clock"
        folder.mkdir()
        source = Path(json.loads((out / "inputs.json").read_text("utf-8-sig"))["first"])
        bare, expected = _prepare(source, folder, report)
        _window(folder, app, report, bare, expected, page)
        report["ok"] = True
        return report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (out / "srt-check.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf8")
