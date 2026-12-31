"""References must disclose their current users even before a replacement is available."""
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_project_references import pair
from twobyteasr.studio import project_references as links
from twobyteasr.studio.reference_browser_ui import ProjectReferenceDialog
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection


@pytest.mark.parametrize('missing', ['movie', 'project'])
def test_missing_before_candidate_displays_existing_placements(tmp_path, monkeypatch, missing):
    project, here, other, there = pair(tmp_path, monkeypatch)
    key = other.media_pool[0].asset_id
    proposal = links.preview(links.read_shelf(there), 'asset', key)
    step, uid = links.command(project, proposal, current_path=here)
    step.redo()
    SourceInsertCommand(project, SourceSelection(uid, 120, 920, 'av'), 300).redo()
    project.video_tracks[-1].locked = True
    path = there if missing == 'project' else Path(other.media.path)
    path.rename(tmp_path / ('moved' + path.suffix))
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    page.project, page.session = project, SimpleNamespace(generation=1)
    dialog = ProjectReferenceDialog(page, uid)
    try:
        dialog.load(there)
        end = time.monotonic() + 5
        while dialog.stop and time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)
        assert dialog.stop is None and not dialog.choice
        assert '失联' in dialog.note.text() and not dialog.apply.isEnabled()
        detail = dialog.summary.toPlainText()
        assert '2 个时间线片段' in detail and '300–1100 ms' in detail, detail
        assert '已锁定' in detail and str(there) in detail and str(other.media.path) in detail
        assert dialog.choose_button.isEnabled()
        assert dialog.relocate.isEnabled() == (missing == 'movie')
    finally:
        dialog.close()
        page.close()
        page.deleteLater()
        app.processEvents()


def test_selecting_the_imported_child_directly_cannot_hide_a_project_back_edge(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    plan = links.preview(links.read_shelf(there), 'sequence', '')
    def render(working, record):
        picture = tmp_path / 'nested.mkv'
        picture.write_bytes(b'picture')
        return dict(path=str(picture), digest='model', width=160, height=90, fps=25)
    step, uid = links.command(project, plan, current_path=here, render=render)
    step.redo()
    sid = next(a for a in project.media_pool if a.asset_id == uid).video_metadata[nests.CLIP_KEY]
    saved = tmp_path / 'new-output.2byteproj'
    from twobyteasr.projects.studio_project import save_project
    donor = links.read_shelf(save_project(project, saved))
    # The imported record is selected directly, without any enclosing main-sequence clip.
    direct = links.preview(donor, 'sequence', sid)
    with pytest.raises(ValueError, match='循环'):
        links.command(other, direct, current_path=there,
                      render=lambda *_: pytest.fail('render attempted before checking ancestry'))
    assert len(other.media_pool) == 1 and not nests.records(other)
