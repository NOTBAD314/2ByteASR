"""Exercise the exact Studio pointer-release route with the offline Rust worker."""
import json
import os
from types import SimpleNamespace

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import load_project, save_project_revision
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.timeline import studio_clip_edit
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.studio_edit_sequence import runtime_of, sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection


@pytest.fixture
def editor(monkeypatch, tmp_path):
    if not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"):
        pytest.skip("requires unified_sandbox and a native worker")
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin

    class Page(QWidget, StudioVideoFlowMixin):
        pass

    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    app = QApplication.instance() or QApplication([])
    page = Page()
    source = tmp_path / "original.2byteproj"
    data = fixture("movie.mp4", 50, 3)
    data["audio_tracks"][0]["clips"][0]["gain_db"] = -7.0
    data["video_tracks"][0]["clips"][0]["transform"] = {"opacity": 0.75}
    source.write_text(json.dumps(data), encoding="utf8")
    project = page.project = load_project(source, apply_annotations=False)
    bind_studio_reader(project)
    page.timeline = SimpleNamespace(playhead_ms=1234, clip_selection=ClipSelection, selected_segment_ids={"v0"},
                                    refresh_media_graph=lambda: None, set_playhead=lambda pos: None)
    page.seeks, page.errors = [], []
    page._seek = page.seeks.append
    page.save_state = SimpleNamespace(setText=page.errors.append, setToolTip=lambda text: None)
    page.undo_stack = HistoryStack(page)
    session = bind(project)
    try:
        yield page, session
    finally:
        release(project)
        page.close()


def check(project, session, geometry):
    owner = vars(project)["_formal_owner"]
    revision = session.pin(owner.pin(project))
    expected = dict(zip(("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms"), geometry))
    video = next(row for row in project.video_tracks[0].clips if row.id == "v0")
    audio = next(row for row in project.audio_tracks[0].clips if row.linked_video_clip_id == video.id)
    segment = runtime_of(project).segment_at(geometry[0])
    assert segment.id == video.id and audio.id == "a0"
    assert video.transform.opacity == .75 and audio.gain_db == -7
    for row in (segment, video, audio):
        assert {key: getattr(row, key) for key in expected} == expected
    assert [s.id for s in sequence_of(project).segments] == [c.id for c in project.video_tracks[0].clips]
    return revision


def test_clip_gestures_native_history_and_save(editor, monkeypatch, tmp_path):
    page, session = editor
    project, stack = page.project, page.undo_stack
    base = current(project)
    legacy = load_project(tmp_path / "original.2byteproj", apply_annotations=False)
    bind_studio_reader(legacy)
    baseline = studio_clip_edit.clip_edit_command
    def no_legacy(*args, **kwargs):
        pytest.fail("native gesture entered the legacy command")
    monkeypatch.setattr(studio_clip_edit, "clip_edit_command", no_legacy)
    gestures = [
        ("trim_start", dict(start=1000, end=4000), (1000, 4000, 1000, 4000)),
        ("trim_end", dict(start=1000, end=3500), (1000, 3500, 1000, 3500)),
        ("timing", dict(start=1100, end=3200), (1100, 3200, 1100, 3200)),
        ("move", dict(start=500), (500, 2600, 1100, 3200)),
        ("move", dict(start=100500, clip_ids={"v0", "v1"}), (100500, 102600, 1100, 3200)),
    ]
    heads = [session.head]
    geometry = [(0, 4000, 0, 4000)]
    for index, (name, values, expected) in enumerate(gestures, 1):
        action = "move" if name == "move" else "trim"
        baseline(legacy, "V1", action, clip_id="v0", **values).redo()
        assert page._commit_clip_edit("V1", action, clip_id="v0", **values), page.errors
        assert stack.count() == index and session.head not in heads
        assert session.last_receipt["intent"] == name
        assert current(project) is base
        assert project.video_tracks == legacy.video_tracks and project.audio_tracks == legacy.audio_tracks
        assert project.av_track_groups == legacy.av_track_groups
        assert sequence_of(project) == sequence_of(legacy)
        assert page.seeks[-1] == 1.234
        heads.append(session.head)
        geometry.append(expected)
        check(project, session, expected)
    assert runtime_of(project).segment_at(104000).id == "v1"
    for i in reversed(range(len(gestures))):
        stack.undo()
        assert session.head == heads[i], page.errors
        check(project, session, geometry[i])
    for i in range(1, len(heads)):
        stack.redo()
        assert session.head == heads[i], page.errors
        revision = check(project, session, geometry[i])
    assert not page.errors
    path, _ = save_project_revision(revision, tmp_path / "saved.2byteproj")
    reopened = load_project(path, apply_annotations=False)
    bind_studio_reader(reopened)
    restored = bind(reopened)
    try:
        assert restored.head == heads[-1]
        check(reopened, restored, geometry[-1])
    finally:
        release(reopened)


def test_clip_gestures_keep_compatibility_cases(editor, monkeypatch):
    page, session = editor
    project = page.project
    initial = session.head
    calls = []
    def legacy(project, track, action, **values):
        calls.append(action)
        raise ValueError("compatibility")
    monkeypatch.setattr(studio_clip_edit, "clip_edit_command", legacy)
    def stays(action="trim", **values):
        assert not page._commit_clip_edit("V1", action, clip_id="v0", **(values or dict(start=1, end=4000)))
        assert calls.pop() == action and page.errors.pop() == "compatibility"
        assert session.head == initial and not page.undo_stack.count()
    stays("move", start=3000)
    stays("move", start=-1)
    stays(start=0, end=4300)
    stays(start=1500, end=1500)
    stays("move", start=100000, clip_ids={"other"})
    for row, key, changed in (
        (project.audio_tracks[0], "locked", True),
        (project.video_tracks[0], "locked", True),
        (project.audio_tracks[0].clips[0], "source_in_ms", 1),
        (project.av_track_groups[0], "linked", False),
        (project.video_tracks[0].clips[0], "playback_rate", 2),
        (project.video_tracks[0].clips[0], "effects", {"keyframes": [{"time_ms": 1000}]}),
        (sequence_of(project), "out_point_ms", project.video_tracks[0].clips[-1].timeline_out_ms + 1),
    ):
        with monkeypatch.context() as context:
            context.setattr(row, key, changed)
            stays()
            stays("move", start=100000)
    for key in ("clip_transitions", "audio_keyframes", "link_imports"):
        project.studio_state[key] = {"A1": [1]}
        stays()
        stays("move", start=100000)
        del project.studio_state[key]


def test_partial_gesture_cannot_desynchronize_audio(editor):
    from twobyteasr.timeline.native_projection import apply_patch
    page, session = editor
    project = page.project
    row = dict(session.client.request("studio_snapshot")["video_tracks"][0]["clips"][0], _track="V1")
    changed = dict(row, timeline_in_ms=100000, timeline_out_ms=104000)
    with pytest.raises(ValueError, match="incomplete native clip gesture"):
        apply_patch(project, dict(op="move", rows=[["video:v0", row, changed]]))
    check(project, session, (0, 4000, 0, 4000))
