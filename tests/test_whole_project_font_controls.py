"""Manual whole-project typography must publish and survive undo and reopen."""

import pytest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from tests.test_presentation_scope_contract import page
from tests.test_studio_interaction_bulk import enlarge, settled
from twobyteasr.caption_style.scoped_style import effective_layer_style
from twobyteasr.projects.studio_project import load_project, save_project


def _faces(project, layer):
    return [(s.font_family, s.font_size) for cue in project.cues
            for s in [effective_layer_style(project, cue, layer)]]


def test_whole_project_font_controls_and_reopen(page, monkeypatch, tmp_path):
    enlarge(page, monkeypatch)
    project = page.project
    translation = _faces(project, "translation")
    spin = page.style_font_size
    edit = spin.lineEdit()
    QTest.mouseDClick(edit, Qt.LeftButton)
    edit.selectAll()
    QTest.keyClicks(edit, "74")
    QTest.keyClick(edit, Qt.Key_Return)
    settled(page)
    assert all(size == 74 for _, size in _faces(project, "original"))

    point = QPoint(8, 6)
    QTest.mousePress(edit, Qt.LeftButton, pos=point)
    QTest.mouseMove(edit, point + QPoint(20, 0))
    QTest.mouseRelease(edit, Qt.LeftButton, pos=point + QPoint(20, 0))
    settled(page)
    dragged = spin.value()
    assert dragged > 74
    assert all(size == dragged for _, size in _faces(project, "original"))

    before_font = _faces(project, "original")
    picker = page.style_font
    picker.addItem("Arial")
    picker.activated.emit(picker.findText("Arial"))
    settled(page)
    assert _faces(project, "original") == [("Arial", dragged)] * len(project.cues)
    assert _faces(project, "translation") == translation
    page.undo_stack.undo()
    assert _faces(project, "original") == before_font
    page.undo_stack.redo()
    target = tmp_path / "full-style.2byteproj"
    save_project(project, target)
    reopened = load_project(target)
    assert _faces(reopened, "original") == [("Arial", dragged)] * len(project.cues)
    assert _faces(reopened, "translation") == translation



@pytest.mark.parametrize("count", [127, 128, 945])
def test_reported_batch_boundary(page, monkeypatch, count):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.app.bunny_readback import style as assistant_style
    from twobyteasr.system import resident_worker

    project = page.project
    monkeypatch.setattr(resident_worker, "shared_worker", lambda: None)
    for i in range(len(project.cues), count):
        project.cues.append(StudioCue(f"extra-{i}", i*3000, i*3000+2400, "test", speaker_id="A"))
    page._cue_lookup = {c.id: c for c in project.cues}
    page._revision_store = StudioRevisionStore(project)
    page.cue_model.set_project(project)
    page.timeline.set_project(project)
    page.style_scope.setCurrentIndex(page.style_scope.findData("all"))
    page.undo_stack.clear()
    # Independent assistant entry point: explicitly restores saved generations.
    before = [cue.appearance_generation for cue in project.cues]
    assistant_style(page, {"scope": "all"}, {"font_size": 67.})
    page.undo_stack.undo()
    assert [cue.appearance_generation for cue in project.cues] == before
    page.style_font_size.setValue(81)
    page._commit_style_now()
    assert bool(getattr(page, "_style_application_busy", False)) == (count >= 128)
    if count >= 128:
        settled(page)
    assert all(size == 81 for _, size in _faces(project, "original"))
    assert all(cue.appearance_generation > old for cue, old in zip(project.cues, before))
