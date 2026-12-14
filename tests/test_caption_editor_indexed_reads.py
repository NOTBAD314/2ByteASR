"""Opening either language in the editor must keep the managed document."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import published_root
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio.caption_editor import CaptionEditorMixin
from twobyteasr.timeline.studio_edit_sequence import CUE_DERIVATION_MARK


@pytest.mark.parametrize('layer, expected', [('original', '今天我们来看这个游戏真的'), ('translation', 'line 12')])
def test_resolving_and_reading_the_draft_keeps_the_same_revision(tmp_path, layer, expected):
    app = QApplication.instance() or QApplication([])
    project = opened(save_project(recognised(7), tmp_path/'draft.2byteproj'))
    before = published_root(project)
    assert before is not None
    page = SimpleNamespace(project=project, timeline=SimpleNamespace())
    for key in ('c12', 'c12' + CUE_DERIVATION_MARK + 'cut'):
        target = CaptionEditorMixin._resolve_caption_edit_target(page, key, layer)
        assert (target.cue_id, target.track_id, target.layer) == ('c12', 'S00', layer)
        assert target.read(project) == expected
        assert published_root(project) is before
    assert CaptionEditorMixin._resolve_caption_edit_target(page, 'missing', layer) is None
