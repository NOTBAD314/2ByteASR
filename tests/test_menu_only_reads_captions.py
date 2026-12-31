"""Looking at the menu of the timeline must not take the whole caption list out of the document (QA, 2026-12-26).

The menu asked project.cues whether a stretch can be recognised again. That hands the captions out as a list anybody may
change: until the window is at rest again each edit compares and copies all of them."""
import pytest
from PySide6.QtWidgets import QMenu

from tests import translation_layers as walk


@pytest.mark.parametrize('points', [None, (1000, 9000)])
def test_the_menu_of_the_timeline_only_reads_the_captions(tmp_path, monkeypatch, points):
    from twobyteasr.studio.studio_range_recognition import add_range_action
    lines = {f'c{n}': f'line {n}' for n in range(80)}           # from 64 captions on the project keeps them as one document
    with walk.opened(walk.film(tmp_path, lines), monkeypatch) as page:
        if points:
            monkeypatch.setattr('twobyteasr.recognition.range_recognition.requested_range', lambda project: points)
        assert 'cues' not in vars(page.project)
        menu = QMenu(page)
        action = add_range_action(page, menu)
        assert action.isEnabled() is bool(points)
        assert any(a.objectName() == 'languageReviewAction' for a in menu.actions())
        assert 'cues' not in vars(page.project)
        menu.deleteLater()
