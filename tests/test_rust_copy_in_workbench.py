"""Studio transaction and direct-write rejection, alongside the legacy API case."""
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog
from tests.test_caption_copy_in_the_real_workbench import bench, click, spot, alt_drag, new, CTRL
from twobyteasr.projects.studio_project import load_project, save_project


@pytest.mark.parametrize("more", [False, True], ids=["one", "scattered"])
def test_copy_and_commit_in_studio(bench, tmp_path, more):
    click(bench, 1500, "S1")
    if more:
        click(bench, 5400, "S1", CTRL)
    alt_drag(bench, spot(bench, 1500, "S1"), spot(bench, 11_500, "S2"))
    copies = new(bench)
    assert [c.speaker_id for c in copies] == ["S2"] * (2 if more else 1), bench.save_state.text()
    if more:
        assert copies[1].start_ms - copies[0].start_ms == 4000
    direct = tmp_path / "direct.2byteproj"
    with pytest.raises(RuntimeError, match="已绑定工程必须通过工作台提交并保存"):
        save_project(bench.project, direct)
    assert not direct.exists()
    source = bench.project_path
    before = Path(source).read_bytes()
    target = tmp_path / "copied.2byteproj"
    result = []
    bench.session.project_path = None
    with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")) as choose:
        bench.save(on_finished=lambda path, error: result.append((path, error)))
    choose.assert_called_once()
    deadline = monotonic() + 30
    while not result and monotonic() < deadline:
        QTest.qWait(20)
    assert len(result) == 1 and result[0][1] is None, result
    assert Path(result[0][0]) == target == bench.project_path
    assert Path(source).read_bytes() == before
    assert target.read_bytes()[:8] == b"2BYTES01"
    saved = load_project(target)
    assert [(c.id, c.text, c.start_ms, c.end_ms) for c in saved.cues] == [
        (c.id, c.text, c.start_ms, c.end_ms) for c in bench.project.cues]
    assert {c.id: c.speaker_id for c in saved.cues} == {c.id: c.speaker_id for c in bench.project.cues}
    bench.undo_stack.undo()
    assert not new(bench)
    bench.undo_stack.redo()
    assert [c.id for c in new(bench)] == [c.id for c in copies]
