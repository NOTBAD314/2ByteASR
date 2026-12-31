"""Windowless Q/W regression with a manual caption inside the cut. Run in unified_sandbox."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from unified_sandbox import ROOT
from verify_document_matched import fixture


def run():
    home = Path(os.environ["TWOBYTE_UNIFIED_HOME"])
    assert (home / f"roots-{os.getpid()}.json").is_file()
    os.environ.update(TWOBYTE_UNIFIED_STUDIO="1", TUBAI_JOURNAL_MODE="native")
    from PySide6.QtCore import QCoreApplication, QObject
    from twobyteasr.projects.document_read import read_cue_by_id, read_value
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.timeline.studio_selection import ClipSelection
    from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    app = QCoreApplication([])
    data = fixture(ROOT / "tmp/rust7/matched-barcode-v1/movie.mp4", 50, 3)
    for i, cue in enumerate(data["cues"][:4]):
        cue.update(start_ms=i*1000, end_ms=i*1000+950)
    page = QObject()
    page.project = project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    page.timeline = SimpleNamespace(playhead_ms=2000, clip_selection=ClipSelection,
        selected_segment_ids=set(), selected_segment_id="", selected_video_clip_id="",
        selected_audio_clip_ids=set(), locked_speakers=set(),
        refresh_media_graph=lambda: None, set_playhead=lambda pos: None)
    page._seek = lambda t: None
    page.save_state = SimpleNamespace(setText=print)
    page.undo_stack = stack = HistoryStack(page)
    core = bind(project)
    try:
        stack.push(SetCueFieldsCommand(project, "c0", {"text": "qwqw中"}, "编辑字幕"))
        print("manual", read_value(project, "studio_state", "manual_caption_text"), flush=True)
        assert read_cue_by_id(project, "c0").text == "qwqw中"
        if "--direct" not in sys.argv:
            push_playhead_edit(stack, project, "ripple_end", 2105, page=page)
            assert stack.index() == 2
            stack.undo()
            assert stack.index() == 1
        before = core.head
        push_playhead_edit(stack, project, "ripple_start", 2000, page=page)
        assert stack.index() == 2
        assert project.video_tracks[0].clips[0].source_in_ms == 2000
        assert project.audio_tracks[0].clips[0].source_in_ms == 2000
        snapshot = core.client.request("studio_snapshot")
        assert snapshot["cues"][0]["id"] == "c2"
        print("after", snapshot["studio_state"].get("manual_caption_text"), flush=True)
        stack.undo()
        assert core.head == before and read_cue_by_id(project, "c0").text == "qwqw中"
        assert read_value(project, "studio_state", "manual_caption_text")["c0"] == "qwqw中"
        stack.redo()
        assert core.client.request("studio_snapshot") == snapshot
        print("PASS", core.client.request("studio_status"))
    finally:
        release(project)
        app.processEvents()


if __name__ == "__main__":
    run()
