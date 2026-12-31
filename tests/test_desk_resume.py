"""Library choices must work through the controller without saving a position in the file."""
import hashlib
import json
import os
from pathlib import Path
from shutil import copyfile

import pytest
from PySide6.QtWidgets import QApplication, QMenu

from twobyteasr.projects.studio_project import SubtitleProject, StudioCue, StudioMedia, save_project
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio import library_resume as resume


def _project():
    return SubtitleProject(media=StudioMedia(path="", duration_ms=90000),
                           cues=[StudioCue(id=key, start_ms=start, end_ms=start+1800, text=key)
                                 for key, start in [("a", 0), ("b", 23000), ("c", 86000)]])


def test_reopen_twice_from_card_and_independent_copy(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(resume, "_store", lambda: tmp_path / "positions.json")
    warnings = []
    monkeypatch.setattr(resume, "notice", lambda page, text: warnings.append(text))
    p = _project()
    first = save_project(p, tmp_path / "A.2byteproj")
    second = copyfile(first, tmp_path / "B.2byteproj")
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    before = digest(first)
    # Keep unrelated background QC and its child processes out of this UI test.
    monkeypatch.setattr(SubtitleStudioPage, "_refresh_review_risks", lambda *args, **kwargs: None)
    sink = tmp_path / "private-sink"
    sink.touch()
    monkeypatch.setattr(os, "devnull", str(sink))
    page = SubtitleStudioPage()
    events = []

    def choose(path, index):
        menu = QMenu()
        actions = page._recent_actions(menu)
        page._run_recent_action(str(path), actions[index], actions)

    def capture():
        data = page._live_view_fields()
        events.append([page.project_path.name, data["playhead_ms"], data["last_selected_cue"],
                       data["timeline_view"]["duration_ms"], data["scroll_ms"], page.video._paused,
                       page.undo_stack.count(), page.undo_stack.isClean()])
        return events[-1]

    try:
        page.open_project(first)
        page._select_cue_observation("b")
        page.timeline.set_playhead(23800)
        page.timeline.set_visible_window(15500, 12000)
        page.timeline._view_mode = "manual"
        expected = capture()
        assert expected == [first.name, 23800, "b", 12000, 15500, True, 0, True]
        for i in range(2):
            page.show_project_hub(skip_dirty_guard=True)
            if i == 1:
                choose(second, 6)
                assert capture()[1] == 0
                page.show_project_hub(skip_dirty_guard=True)
            choose(first, 6)
            assert capture() == expected
        page.show_project_hub(skip_dirty_guard=True)
        choose(first, 7)
        assert capture()[1:3] == [0, "a"]
        assert digest(first) == digest(second) == before
        assert not page.project.edit_history
        if root := os.getenv("DESK_PROBE"):
            (Path(root) / "resume.json").write_text(json.dumps(dict(events=events, before=before,
                after=digest(first), copy=digest(second), warnings=warnings), ensure_ascii=False), "utf8")
    finally:
        page.close_page()
        page.close()
        page.deleteLater()


def test_external_change_duplicate_identity_deleted_cue_and_forget(tmp_path, monkeypatch):
    monkeypatch.setattr(resume, "_store", lambda: tmp_path / "positions.json")
    path = tmp_path / "a.2byteproj"
    p = _project()
    row = dict(last_selected_cue="b", playhead_ms=23500, scroll_ms=10000, project_id=p.project_id,
               updated_at="old", timeline_view=dict(mode="manual", duration_ms=20000))
    resume.update(snapshot=(resume._key(path), row))
    action = resume.LibraryView(None, path, False)
    value = action.prepare(p, path, {}, p.cues[::-1])
    assert value["last_selected_cue"] == "b" and "ID" in action.reason
    for cues in ([p.cues[0], p.cues[2]], p.cues + [p.cues[1]]):
        action = resume.LibraryView(None, path, False)
        assert action.prepare(p, path, {}, cues)["playhead_ms"] == 0
        assert action.reason
    p.project_id = "different"
    assert action.prepare(p, path, {}, p.cues)["playhead_ms"] == 0
    resume.update(forget=path)
    assert not resume._read()["copies"]
    resume.update(recording=False)
    resume.update(snapshot=(resume._key(path), row))
    assert not resume._read()["copies"]
    resume._store().write_text("{", "utf8")
    action = resume.LibraryView(None, path, False)
    assert action.prepare(p, path, {}, p.cues)["playhead_ms"] == 0 and action.reason
    assert resume._store().read_text("utf8") == "{"


def test_output_panel_reuses_active_film_without_writing_on_reopen(tmp_path):
    from twobyteasr.exports.output_collection import Collection
    from twobyteasr.exports.output_collection_ui import OutputPanel

    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(StudioMedia(str(tmp_path / "fixture.mp4"), duration_ms=45000,
                                         width=320, height=180))
    sidecar = tmp_path / "A.2byteproj.outputs.json"
    book = Collection(project, sidecar)
    first = book.accept_ranges([(500, 1500)])
    second = book.accept_ranges([(2000, 3100)])
    book.switch(first)
    before = sidecar.read_bytes()
    for i in range(2):
        loaded = Collection(project, sidecar)
        panel = OutputPanel(loaded, "ffmpeg", tmp_path, None)
        assert first != second and loaded.active == first
        assert loaded.ids[panel.films.currentRow()] == first
        assert sidecar.read_bytes() == before
        panel.close()
        panel.deleteLater()
    app.processEvents()
