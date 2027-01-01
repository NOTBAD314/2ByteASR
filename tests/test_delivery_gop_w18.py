"""Integration of the export-only W6 runner and the W18 closed-GOP renderer."""
import json
from pathlib import Path
import subprocess

import pytest

from twobyteasr.projects.delivery_graph import DeliveryGraph, DeliveryTarget
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project
from twobyteasr.system.platform_media import ffmpeg_tool


@pytest.fixture(scope="module", autouse=True)
def qt():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def test_w6_to_gop_full_film_dispatch_and_cache(tmp_path):
    from twobyteasr.exports.gop_incremental_render import encode_gop
    source = tmp_path / "clean.mp4"
    subprocess.run([str(ffmpeg_tool()), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=0x062840:s=480x270:r=25:d=6", "-f", "lavfi", "-i",
                    "sine=sample_rate=48000:duration=6", "-c:v", "libx264", "-g", "60", "-threads", "2",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)], check=True, timeout=30)
    p = SubtitleProject(StudioMedia(str(source), width=480, height=270, duration_ms=6000),
                        cues=[StudioCue(f"cue-{i}", 2000 * i + 200, 2000 * i + 1400, "Hello") for i in range(3)])
    p.validate()
    graph = DeliveryGraph(p, [DeliveryTarget("web", width=480, height=270)])
    dispatched = []

    def dispatch(tasks):
        dispatched.append([(t.start, t.stop) for t in tasks])
        for task in tasks:
            encode_gop(task.source, task.recipe, task.output)

    for revision, expected in [("首版", [[0, 60], [60, 120], [120, 150]]), ("再改", [[0, 60]])]:
        p.cues[0].text = revision
        queue = graph.enqueue(p, tmp_path, clean_masters={"web": source})
        report = queue.run(dispatch=dispatch)
        item, = report["items"]
        assert item["state"] == "done", item["error"]
        assert load_project(item["outputs"]["project"]).cues[0].text == revision
        film = Path(item["outputs"]["video"])
        receipt = json.loads(film.with_suffix(".delivery.json").read_text("utf-8"))
        assert receipt["mode"] == "gop" and receipt["gop"]["mux"] == "copy"
        assert receipt["gop"]["encoded"] == expected
        assert dispatched[-1] == [tuple(pair) for pair in expected]
        graph = graph.rebased(p)
    assert receipt["gop"]["reused"] == [[60, 120], [120, 150]]


def test_old_master_rejected_after_mute_crop_and_rebase(tmp_path):
    import shutil
    from tests.automation_fixtures import movie
    source = movie(tmp_path / "source.mp4")
    clean = movie(tmp_path / "approved.mp4", number=2)
    p = SubtitleProject(StudioMedia(str(source), width=480, height=270, duration_ms=2000),
                        cues=[StudioCue("line", 200, 1600, "Original")])
    p.validate()
    graph = DeliveryGraph(p, [DeliveryTarget("web", width=480, height=270)])
    p.cues[0].text = "Corrected"
    first = graph.enqueue(p, tmp_path, clean_masters={"web": clean}).run()["items"][0]
    assert first["state"] == "done", first
    good = Path(first["outputs"]["video"])
    before = good.read_bytes()
    graph = graph.rebased(p)

    def rejected(master):
        item = graph.enqueue(p, tmp_path, clean_masters={"web": master}).run()["items"][0]
        assert item["state"] == "failed" and "Clean master does not match" in item["error"], item
        assert "video" not in item["outputs"]

    p.audio_tracks[0].muted = True
    rejected(source)
    graph = graph.rebased(p)
    p.video_tracks[0].clips[0].transform.opacity = .3
    rejected(clean)
    graph = graph.rebased(p)
    p.cues[0].text = "Correction two"
    assert not graph.analyze_impact(graph.diff(p))["web"].media_changed
    rejected(shutil.copyfile(clean, tmp_path / "renamed.mp4"))
    rejected(shutil.copyfile(source, tmp_path / "not-graded.mp4"))
    assert good.read_bytes() == before
