"""Bounded no-media regression gate for long-recording document operations."""
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def exercise(size, hours):
    from twobyteasr.projects.studio_project import (
        AudioTrack, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoTrack)
    from twobyteasr.timeline.caption_revision import CaptionRevision
    from twobyteasr.timeline.managed_caption_fields import with_rows
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
    from twobyteasr.projects.document_read import read_cue_by_id
    from twobyteasr.projects.studio_runtime_state import state_for
    limit = hours * 3600000
    step = limit // size
    rows = [StudioCue(str(i), i*step, i*step+step//2, f"直播第{i}句", f"S{i%3}")
            for i in range(size)]
    project = SubtitleProject(
        StudioMedia("fixture.mp4", duration_ms=limit), cues=rows,
        speakers=[StudioSpeaker(f"S{i}", f"主播{i}") for i in range(3)],
        video_tracks=[VideoTrack("V1","主轨"), VideoTrack("V2","叠加")],
        audio_tracks=[AudioTrack("A1","讲话"), AudioTrack("A2","音乐")])
    project.render_settings["_cue_domain"] = "timeline"
    project.generation_metadata["translations"] = {row.id: f"Line {row.id}" for row in rows}
    history = {"head": "249", "nodes": {str(i): {
        "parent": str(i-1) if i else "root", "delta": [[["cues", i%size, "text"], ["旧"*300], ["新"*300]]]
    } for i in range(250)}}
    project.studio_state[EDIT_JOURNAL_KEY] = history
    start = perf_counter()
    root = CaptionRevision.capture(project)
    root.install(project)
    state_for(project)
    build = (perf_counter()-start)*1000
    samples = {k: [] for k in ("lookup", "edit_root", "cut_root")}
    for i in range(20):
        index = (i * (size-1)) // 19
        start = perf_counter()
        cue = read_cue_by_id(project, str(index))
        samples["lookup"].append((perf_counter()-start)*1000)
        assert cue.text == rows[index].text
        cue.text += "改"
        start = perf_counter()
        edited = with_rows(root, [cue])
        edited.render_state()
        samples["edit_root"].append((perf_counter()-start)*1000)
        assert root.tree.get_by_id(cue.id).text == rows[index].text
        assert edited.tree.get_by_id(cue.id).text == cue.text
        assert edited.tree.get_by_id(str((index+1)%size)).text == rows[(index+1)%size].text
        start = perf_counter()
        cut = root.cut(cue.start_ms, cue.end_ms, set())
        samples["cut_root"].append((perf_counter()-start)*1000)
        assert len(cut.tree) == size-1 and cut.tree.get_by_id(cue.id) is None
        if index+1 < size:
            assert cut.tree.get_by_id(str(index+1)).start_ms == rows[index+1].start_ms - step//2
        assert cut.light is root.light and edited.evidence is root.evidence
    def stats(a):
        return [round(v, 3) for v in (statistics.median(a), sorted(a)[math.ceil(.95*len(a))-1], max(a))]
    print(json.dumps(dict(size=size, hours=hours, build_ms=round(build, 2), light_bytes=len(root.light),
                          **{k: stats(v) for k, v in samples.items()})), flush=True)
    assert len(root.light) < 4096, "undo history leaked into interactive state"
    assert stats(samples["edit_root"])[1] <= 30, "single edit core exceeds the whole interaction budget"


def main():
    sys.path.insert(0, str(ROOT))
    scratch = next((p / "tmp" for p in ROOT.parents if (p / "sources" / "CURRENT.json").is_file()), ROOT / "tmp")
    scratch.mkdir(exist_ok=True)
    if (scratch.parent / "tools/ffmpeg/bin/ffprobe.exe").is_file():
        os.environ.setdefault("2BYTEASR_INSTALL_ROOT", str(scratch.parent))
    with tempfile.TemporaryDirectory(prefix="recording-quality-", dir=scratch) as folder:
        os.environ.update(QT_QPA_PLATFORM="offscreen", TWOBYTEASR_TEST_ROOT=folder,
                          **{"2BYTEASR_USER_DATA_ROOT": folder})
        if "--tests" in sys.argv:
            for name in ("recording_interactions", "recording_phase_two", "recording_number_boundaries", "recording_foreground",
                         "recording_export_handoff", "speech_coverage", "diagnostic_hot_imports"):
                subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", f"tests/test_{name}.py"],
                               cwd=ROOT, check=True, timeout=90)
        for size, hours in ((100,1), (1000,1), (1500,1), (3000,3), (5000,3), (10000,6)):
            exercise(size, hours)


if __name__ == "__main__":
    main()
