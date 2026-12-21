from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard, DirtyGuardChoice
from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.studio import nested_sequence_ui as ui
from twobyteasr.timeline import nested_sequences as nests


@pytest.mark.parametrize("error", [InterruptedError(), ValueError("画面失败"), OSError(28, "磁盘满")])
def test_close_writes_edits_before_drawing(monkeypatch, error):
    from twobyteasr.exports import nested_render
    app = QApplication.instance() or QApplication([])
    asset = MediaAsset("a", "a.mp4", "a", "", 2000, {}, {})
    project = SubtitleProject(StudioMedia("a.mp4", duration_ms=2000), media_pool=[asset],
        video_tracks=[VideoTrack("V1", "V1", [], z_index=0), VideoTrack("V2", "V2",
            [VideoClip("c", "a", 0, 2000, 0, 2000, audio_enabled=False)], z_index=1)])
    old = dict(path="old.mkv", digest="old", width=320, height=180, fps=30.)
    cmd, info = nests.nest_command(project, ["c"], render=lambda *args: old)
    cmd.redo()
    sid = info["sequence_id"]
    inner = nests.subproject(project, sid)
    inner.video_tracks[0].clips[0].transform.opacity = .4
    def fails(*args, **kwargs):
        raise error
    monkeypatch.setattr(nested_render, "render_record", fails)
    monkeypatch.setattr(nested_render, "render_graph", fails)
    win = ui.NestedSequenceWindow.__new__(ui.NestedSequenceWindow)
    QWidget.__init__(win)
    main = win.main = QWidget()
    main.project, main.undo_stack, main.save_state = project, QUndoStack(), QLabel()
    main._refresh_video_transform_panel = lambda: None
    main._sync_video_compositor = lambda *_: None
    main.timeline = SimpleNamespace(playhead_ms=0)
    win.page = SimpleNamespace(project=inner, close_page=lambda: None, save_state=QLabel(), session=SimpleNamespace(generation=1),
                               project_path="copy", _nested_work_path="copy")
    win._parent_project, win._parent_generation = project, None      # what the window checks before it writes back
    win._child_project, win._child_generation, win._child_id = inner, 1, inner.project_id
    win.sequence_id, win.finished, win.ready = sid, False, True
    main._nested_editors = {sid: win}
    win.show()
    asked = []
    assert not ProjectDirtyGuard(main).confirm("退出应用", choice_provider=lambda _: asked.append(1) or DirtyGuardChoice.CANCEL)
    assert asked and win.finished
    opacity = lambda: nests.record_of(project, sid)["video_tracks"][0]["clips"][0]["transform"]["opacity"]
    assert opacity() == .4 and main.undo_stack.count() == 1
    import time
    deadline = time.monotonic() + 3
    while ui._drawings().running and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.002)
    assert not ui._drawings().running
    if not isinstance(error, InterruptedError):
        assert str(error) in main.save_state.text()
    main.undo_stack.undo()
    assert opacity() == 1
    app.processEvents()
