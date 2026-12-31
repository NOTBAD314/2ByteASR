"""Bounded caption edits and cached motion preview inputs."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage, QUndoStack
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPlainTextEdit, QWidget

from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.caption_style.motion_controls_ui import MotionSample, MotionWorkflow
from twobyteasr.caption_style.motion_inspector_ui import MotionEffectTile, _TilePreviewQueue, demo_project, stage_effect
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.projects.document_read import read_cue_by_id, read_lookup, root_of
from twobyteasr.projects.studio_project import StudioCue, save_project
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.studio.caption_text_tools import CaptionTextTools
from twobyteasr.studio.studio_bilingual import set_manual_translation
from twobyteasr.studio.studio_cue_controller import _caption_delete_plan
from twobyteasr.studio.studio_translation_edit import TranslationTextEdit
from twobyteasr.timeline.caption_interval_tree import CaptionTree


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.mark.parametrize("reordered", [False, True])
def test_delete_plan_preserves_document_order_and_does_not_enumerate_a_small_selection(monkeypatch, reordered):
    rows = [StudioCue(str(i), i * 1000, i * 1000 + 500, "行", speaker_id=str(i % 3))
            for i in range(90)]
    if reordered:
        rows[2], rows[87] = rows[87], rows[2]
    tree = CaptionTree.capture(rows)
    selections = [set(), {"0"}, {"89"}, {"88", "89"}, {"1", "2", "4", "87", "missing"},
                  {str(i) for i in range(16, 68)}, {row.id for row in rows}]
    for locked in (set(), {"1"}):
        for selected in selections:
            targets = [row.id for row in rows if row.id in selected and row.speaker_id not in locked]
            left = [row.id for row in rows if row.id not in targets]
            first = next((i for i, row in enumerate(rows) if row.id in targets), 0)
            fallback = left[min(first, len(left) - 1)] if left and targets else ""
            assert _caption_delete_plan(rows, selected, locked) == (targets, fallback)
            with monkeypatch.context() as patch:
                if len(selected) <= 32:
                    patch.setattr(CaptionTree, "__iter__", lambda _: pytest.fail("full scan"))
                assert _caption_delete_plan(tree, selected, locked) == (targets, fallback)


def test_plain_text_does_not_submit_an_empty_style_and_translation_keeps_its_bound_owner(tmp_path):
    page = QWidget()
    project = page.project = opened(save_project(recognised(2), tmp_path / "transcript.2byteproj"))
    assert root_of(project) is not None
    vars(project)["_formal_owner"].on_retire = lambda: pytest.fail("managed editor borrowed mutable rows")
    stack = page.undo_stack = QUndoStack(page)
    page.selected_cue_id = "c3"
    page.session = SimpleNamespace(project=project, undo_stack=stack, _cue_lookup=read_lookup(project))
    page.cue_controller = SimpleNamespace(
        set_translation=lambda key, text, **kw: set_manual_translation(page, key, text, **kw),
        observe_learnable_text=lambda *_: None, cue_changed=lambda *_args, **_kwargs: None,
    )
    page._manual_text_baselines = {}
    page._manual_learning_timer = QTimer(page)
    page._manual_learning_timer.setSingleShot(True)
    page.save_state = QLabel(page)
    page._text_input_in_progress = False
    original = QPlainTextEdit(page)
    tools = CaptionTextTools(page, original, "original")
    deltas = []
    def publish(delta):
        deltas.append(delta)
        page.session._cue_lookup = read_lookup(project)

    state_for(project).subscribe(publish)
    before = read_cue_by_id(project, "c3").text
    for value in ("修", "修改", "修改后"):
        original.setPlainText(value)
        tools.commit()
        assert read_cue_by_id(project, "c3").text == value
    assert stack.count() == 1 and len(deltas) == 3
    assert all(not delta.dirty & DirtyDomain.CUE_STYLE for delta in deltas)
    stack.undo()
    assert read_cue_by_id(project, "c3").text == before
    stack.redo()
    assert read_cue_by_id(project, "c3").text == "修改后"
    tools.apply("修改后", [{"start": 0, "end": 2, "bold": True}])
    tools.apply("修改后", [])
    assert read_cue_by_id(project, "c3").appearance_override["text_marks"] == []
    stack.undo()
    assert read_cue_by_id(project, "c3").appearance_override["text_marks"][0]["bold"]
    stack.clear()
    editor = TranslationTextEdit(page, page)
    CaptionTextTools(page, editor, "translation")
    editor.bind(project, "c3", "line 3")
    editor.setPlainText("译文")
    page.selected_cue_id = "c4"
    deltas.clear()
    editor.bind(project, "c4", "line 4")
    assert not vars(project)["_formal_owner"].legacy
    assert stack.count() == len(deltas) == 1
    assert root_of(project).translation_at("c3") == "译文"
    assert root_of(project).translation_at("c4") == "line 4"
    stack.undo()
    assert root_of(project).translation_at("c3") == "line 3"
    stack.redo()
    assert root_of(project).translation_at("c3") == "译文"
    page.close()


def test_motion_scope_counts_and_style_preview_avoid_expanding_timing_receipts(tmp_path, monkeypatch):
    from twobyteasr.caption_style.studio_style_controller import StudioStyleController
    from twobyteasr.timeline import caption_revision
    project = opened(save_project(recognised(3), tmp_path / "scope.2byteproj"))
    current = read_cue_by_id(project, "c3")
    session = SimpleNamespace(project=project, _cue_lookup={"c3": current})
    page = SimpleNamespace(project=project, selected_cue_id="c3", session=session,
                           selected_cue_ids=lambda: ["c3", "c5"])
    owner = SimpleNamespace(page=page, session=session)
    monkeypatch.setattr(caption_revision, "editable", lambda _: pytest.fail("unnecessary thaw"))
    assert StudioStyleController._preview_cue_text(owner) == current.text
    for scope in ("all", "speaker", "selected"):
        page.motion_scope = SimpleNamespace(currentData=lambda: scope)
        rows = MotionWorkflow.targets(owner, records_only=True)
        expected = [cue.id for cue in root_of(project).tree
                    if scope == "all" or (scope == "speaker" and cue.speaker_id == current.speaker_id)
                    or (scope == "selected" and cue.id in ("c3", "c5"))]
        assert [cue.id for cue in rows] == expected


def test_motion_measurement_is_local_and_invalidates_on_size_recipe_or_backdrop_changes():
    sample = MotionSample(None)
    project = demo_project(stage_effect("entry", "none"))
    snap = build_visual_cue_snapshot(project, "card")
    first = sample._prepare_frame(snap, 256, 256, 144, 1)
    assert sample._prepare_frame(snap, 256, 256, 144, 1) is first
    scaled = sample._prepare_frame(snap, 256, 512, 288, 2)
    assert scaled.snapshot.font_size == 2 * first.snapshot.font_size
    snap.style_recipe["colors"] = {"fill": "#FFFF0000"}
    assert sample._prepare_frame(snap, 256, 512, 288, 2).snapshot_hash != scaled.snapshot_hash
    image = QImage(80, 45, QImage.Format_RGB32)
    image.fill(QColor("blue"))
    sample.set_backdrop(image)
    blue = sample._fitted_backdrop(80, 45)
    sample.set_backdrop(image)
    assert sample._fitted_backdrop(80, 45) is blue
    image.fill(QColor("red"))
    sample.set_backdrop(image)
    assert sample._fitted_backdrop(80, 45) != blue
    sample.close()


def test_motion_tile_clipped_out_of_view_can_render_again_when_exposed(app):
    host = QWidget()
    host.resize(160, 140)
    tile = MotionEffectTile("entry", "none", "无", host)
    tile.fit_width(150)
    tile.move(0, 200)
    host.show()
    queue = _TilePreviewQueue()
    try:
        app.processEvents()
        assert tile.isVisible() and tile.visibleRegion().isEmpty()
        queue.add(tile)
        queue._run()
        assert not queue._jobs and not tile._built
        tile.move(0, 0)
        app.processEvents()
        queue.add(tile)
        queue._run()
        queue._run()
        assert tile.frames_ready() and not tile.preview.pixmap().isNull()
        tile.set_selected(True)
        tile.set_selected(False)
        assert not tile.isChecked() and tile.caption.property("selected") is False
    finally:
        queue._timer.stop()
        queue.deleteLater()
        host.close()


def test_transform_panel_uses_one_scope_and_does_not_toggle_bulk_opacity(monkeypatch):
    from PySide6.QtCore import QEvent, QObject
    from twobyteasr.caption_style import caption_transform_panel as panel_module
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject

    class Changes(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.EnabledChange:
                changes.append(obj.isEnabled())
            return False

    project = SubtitleProject(StudioMedia("", duration_ms=6000),
                              cues=[StudioCue("a", 0, 1000, "A"), StudioCue("b", 1100, 2100, "B")])
    project.validate()
    scope_control = QComboBox()
    scope_control.addItem("全部", "all")
    scope_control.addItem("当前", "current")
    page = SimpleNamespace(project=project, style_scope=scope_control, selected_cue_id="a",
                           timeline=SimpleNamespace(locked_speakers=set(), playhead_ms=0),
                           _cue_lookup={cue.id: cue for cue in project.cues})
    panel = panel_module.CaptionTransformPanel(page)
    try:
        changes = []
        observer = Changes(panel)
        opacity = panel.controls["opacity"]
        opacity.installEventFilter(observer)
        assert not opacity.isEnabled()
        calls = []
        original = panel_module.capture_scope
        monkeypatch.setattr(panel_module, "capture_scope", lambda p: calls.append(1) or original(p))
        page.selected_cue_id = "b"
        panel.refresh()
        assert calls == [1] and not changes and panel.motion_list.cue.id == "b"
        scope_control.setCurrentIndex(1)
        panel.refresh()
        assert opacity.isEnabled() and changes == [True]
    finally:
        panel.close()
