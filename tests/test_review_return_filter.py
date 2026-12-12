"""Leaving review gives back the caption list the user had before it.

2026-12-08: starting review from 全部 narrows the list to the open issues. That
narrowed filter was then recorded as the one to restore, so the list stayed
narrowed (and looked empty without flagged captions) after review ended.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.subtitle_rules.current_issues import invalidate
from twobyteasr.subtitle_rules.studio_qc import QCCategory, QCIssue, QCResult, QCSeverity


def _flag(page, *cue_ids):
    page.project._qc_result = QCResult({key: (QCIssue(
        'invalid_time', QCSeverity.CRITICAL, QCCategory.TIMELINE, key, '时间检查', 'test'),) for key in cue_ids})
    invalidate(page.project)
    page._refresh_cue_list_summary()


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [
        StudioCue(f'c{i}', i * 2000, i * 2000 + 1500, f'第{i}条字幕') for i in range(40)])
    monkeypatch.setattr(page, '_seek', lambda seconds: None)
    yield app, page
    page.close_page()
    page.deleteLater()
    app.processEvents()


def _shown(page):
    checked = [key for key, button in page.cue_filter_buttons.items() if button.isChecked()]
    return page.cue_model.filter_status, checked, page.cue_model.rowCount()


@pytest.mark.parametrize('flagged', [(), ('c3',)])
def test_review_started_from_all_returns_to_all(workspace, flagged):
    _app, page = workspace
    _flag(page, *flagged)
    page._set_review_mode(True)
    assert page._review_mode and page.cue_model.filter_status != 'all'
    page._set_review_mode(False)
    assert _shown(page) == ('all', ['all'], 40)
    assert not page.cue_table.isHidden() and page.cue_empty_state.isHidden()


def test_escape_returns_to_all(workspace):
    app, page = workspace
    _flag(page)
    page._set_review_mode(True)
    page.timeline.setFocus()
    QTest.keyClick(page.timeline, Qt.Key.Key_Escape)
    app.processEvents()
    assert not page._review_mode
    assert _shown(page) == ('all', ['all'], 40)


def test_the_caption_under_review_stays_selected_and_visible(workspace):
    app, page = workspace
    _flag(page, 'c3', 'c35')
    page._set_review_mode(True)
    page.select_cue('c35')
    page._set_review_mode(False)
    app.processEvents()
    row = page.cue_model.row_for_cue_id('c35')
    assert page.selected_cue_id == 'c35' and row == 35
    assert page.cue_table.selectionModel().isRowSelected(row)
    box = page.cue_table.visualRect(page.cue_model.index(row, 3))
    assert page.cue_table.viewport().rect().intersects(box)


def test_a_filter_chosen_before_review_is_kept(workspace):
    _app, page = workspace
    _flag(page, 'c3')
    page._activate_filter('critical')
    page._set_review_mode(True)
    page._set_review_mode(False)
    assert _shown(page) == ('critical', ['critical'], 1)


@pytest.mark.parametrize('choice,rows', [('critical', 1), ('all', 40)])
def test_a_filter_clicked_during_review_is_kept(workspace, choice, rows):
    _app, page = workspace
    _flag(page, 'c3')
    page.select_cue('c3')
    page._set_review_mode(True)
    page.cue_filter_buttons[choice].click()
    assert page._review_mode and _shown(page) == (choice, [choice], rows)
    page._set_review_mode(False)
    assert _shown(page) == (choice, [choice], rows)


def test_going_home_during_review_does_not_narrow_the_next_project(workspace):
    app, page = workspace
    _flag(page, 'c3')
    path = page.project_path
    page._set_review_mode(True)
    assert page.project_controller.show_project_hub()
    page.open_project(path)
    app.processEvents()
    assert page.project is not None and not page._review_mode
    assert _shown(page) == ('all', ['all'], 40)


def test_opening_another_project_during_review_shows_all_of_it(workspace, tmp_path):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project
    app, page = workspace
    _flag(page, 'c3')
    other = save_project(SubtitleProject(media=StudioMedia(path=str(tmp_path / 'other.mp4'), duration_ms=20_000),
                                         cues=[StudioCue('x', 1000, 2000, '另一个工程')]), tmp_path / 'other.2byteproj')
    page._set_review_mode(True)
    page.open_project(other)
    app.processEvents()
    assert page.project.cues[0].id == 'x' and not page._review_mode
    assert _shown(page) == ('all', ['all'], 1)
