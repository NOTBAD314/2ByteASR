"""Studio 打码 card: draw, correct on a frame, effect change, undo/redo (2026-11-30)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_project_controller import save_project
from twobyteasr.studio import studio_video_canvas
from twobyteasr.studio.studio_ui import SubtitleStudioPage


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def settle():
    for _ in range(10):
        QApplication.processEvents()


@pytest.fixture
def page(tmp_path, monkeypatch):
    (tmp_path / "game.mp4").write_bytes(b"x")
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "game.mp4"), display_name="game.mp4",
                                                duration_ms=20_000, fingerprint="game", width=1280, height=720),
                              cues=[StudioCue("cue", 0, 1_000, "你好")])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720, fps=30)
    path = save_project(project, tmp_path / "redact.2byteproj")
    monkeypatch.setattr(studio_video_canvas.MpvCanvas, "load", lambda self, media_path, *_a, **_k: None)
    studio = SubtitleStudioPage()
    monkeypatch.setattr(studio, "_generate_waveform", lambda *_args, **_kwargs: None)
    studio.resize(1600, 1000)
    studio.show()
    studio.open_project(path)
    settle()
    yield studio
    studio.close_page()
    studio.deleteLater()


def _boxes(page):
    return page.project.video_tracks[0].clips[0].effects.get("redactions", [])


def test_draw_correct_change_and_undo(page):
    control = page._redaction
    canvas = control.canvas
    canvas._sync_geometry()
    w, h = canvas.width(), canvas.height()
    assert w > 100 and abs(w / h - 16 / 9) < 0.01
    page.timeline.playhead_ms = 2_000
    track, clip, asset = control.target()
    assert clip is not None and asset is not None    # the base clip under the playhead
    before = page.undo_stack.count()
    page.redaction_draw.setChecked(True)
    assert control.draw_mode
    control._drawn(QRectF(w * .1, h * .1, w * .2, h * .2))
    settle()
    boxes = _boxes(page)
    assert len(boxes) == 1 and not control.draw_mode and not page.redaction_draw.isChecked()
    frame = boxes[0]["keyframes"][0]
    assert frame["t"] == 2_000
    assert (round(frame["x"], 3), round(frame["y"], 3), round(frame["w"], 3), round(frame["h"], 3)) == (.1, .1, .2, .2)
    assert boxes[0]["end_ms"] == 20_000               # until the clip's end until tracked
    # Correct the position on a later frame: one more keyframe there.
    page.timeline.playhead_ms = 4_000
    control._edited(boxes[0]["id"], QRectF(w * .5, h * .5, w * .2, h * .2))
    settle()
    frames = _boxes(page)[0]["keyframes"]
    assert [f["t"] for f in frames] == [2_000, 4_000] and round(frames[1]["x"], 3) == .5
    # Effect: kind + strength in one undo step each.
    page.redaction_kind.setCurrentIndex(page.redaction_kind.findData("blur"))
    control.effect_changed()
    assert _boxes(page)[0]["kind"] == "blur"
    # The blend panel commit keeps the boxes.
    page.video_blend_mode.setCurrentIndex(page.video_blend_mode.findData("screen"))
    page.timeline.selected_video_track_id = track.id
    page.timeline.selected_video_clip_id = clip.id
    page._video_effects_control_committed()
    assert len(_boxes(page)) == 1
    assert page.undo_stack.count() == before + 4
    for _ in range(4):
        page.undo_stack.undo()
    settle()
    assert _boxes(page) == []
    page.undo_stack.redo()
    settle()
    assert len(_boxes(page)) == 1 and len(_boxes(page)[0]["keyframes"]) == 1
    # The export graph carries the boxes on the clip.
    from twobyteasr.exports.video_export import capture_video_graph
    graph = capture_video_graph(page.project)
    assert graph["video_tracks"][0]["clips"][0]["effects"]["redactions"][0]["kind"] == "pixelate"


def test_mpv_filter_follows_the_bound_clip(page):
    control = page._redaction
    control.canvas._sync_geometry()
    page.timeline.playhead_ms = 1_000
    control._drawn(QRectF(0, 0, control.canvas.width() / 10, control.canvas.height() / 10))
    settle()
    clip = page.project.video_tracks[0].clips[0]
    layer = dict(track_id=page.project.video_tracks[0].id, clip_id=clip.id, primary_media=True,
                 source_w=1280, source_h=720, effects=dict(clip.effects))
    vf = control._mpv_filter([layer], None)
    assert vf.startswith("format=fmt=nv12,lavfi=[sendcmd=") and "pixelize=w=" in vf
    assert control._mpv_filter([], None) == ""


def test_the_mask_of_a_cut_preview_follows_every_edit(page):
    """Which clips have a mask is looked up once per film; an edit, an undo and a redo are another film."""
    control = page._redaction
    control.canvas._sync_geometry()
    page.timeline.playhead_ms = 1_000
    track = page.project.video_tracks[0]
    layer = dict(track_id=track.id, clip_id=track.clips[0].id, primary_media=True, source_w=1280, source_h=720)
    shown = lambda: control._mpv_filter([layer], ('plan', 'film', 'path'))
    assert shown() == "" == shown()
    control._drawn(QRectF(0, 0, control.canvas.width() / 10, control.canvas.height() / 10))
    settle()
    masked = shown()
    assert "pixelize=w=" in masked and shown() == masked
    page.redaction_kind.setCurrentIndex(page.redaction_kind.findData("blur"))
    control.effect_changed()
    assert shown() not in ("", masked)
    page.undo_stack.undo()
    assert shown() == masked
    page.undo_stack.undo()
    assert shown() == ""
    page.undo_stack.redo()
    assert shown() == masked


def test_a_caption_edit_does_not_compose_the_picture_again(page, monkeypatch):
    """The card asked for the whole composition after every edit and undo, whatever they had changed."""
    asked = []
    real = page._sync_video_compositor
    monkeypatch.setattr(page, "_sync_video_compositor", lambda ms, **kw: (asked.append(int(ms)), real(ms, **kw))[1])
    settle()
    page._sync_video_compositor(int(page.timeline.playhead_ms))
    from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
    asked.clear()
    for domain, keys, expected in ((DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_STYLE | DirtyDomain.QC, None, []),
                                   (DirtyDomain.PROJECT_METADATA, ("manual_caption_text",), []),
                                   (DirtyDomain.PROJECT_METADATA, ("manual_caption_text", "canvas_background"), [0]),
                                   (DirtyDomain.PROJECT_METADATA, None, [0])):      # that may be a gain or a route
        asked.clear()
        with state_for(page.project).transaction(page.project, action_id="edit", dirty=domain, studio_state_keys=keys):
            page.project.cues[0].text += "吗"
        page._redaction.follow_edit()
        assert asked == expected
    # A box is part of the picture: drawn, taken back, drawn again.
    canvas = page._redaction.canvas
    canvas._sync_geometry()
    page.timeline.playhead_ms = 2_000
    for step in (lambda: page._redaction._drawn(QRectF(20, 20, 60, 60)), page.undo_stack.undo, page.undo_stack.redo):
        asked.clear()
        step()
        settle()
        assert asked and asked[-1] == 2_000
        assert page._composition_asked == page._composition_now(2_000)
    # Moved without an edit: the next edit still finds the picture of the other time.
    page.timeline.playhead_ms = 3_000
    asked.clear()
    page._redaction.follow_edit()
    assert asked == [3_000]
