"""An unbound project no longer shows an empty scheme named after another video (2026-11-30)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QLabel

from twobyteasr.projects.series_store import CastMember, SeriesStore, last_useful_series, series_has_assets

APP = QApplication.instance() or QApplication([])


def _store(tmp_path, monkeypatch):
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    return SeriesStore()


def test_empty_last_scheme_is_not_borrowed(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    empty = store.create('【熟肉】某支旧视频的标题')
    assert not series_has_assets(empty)
    assert store.last_selected_id() == empty.id
    assert last_useful_series(store) is None

    useful = store.create('实况方案', glossary_ids=['g1'], cast=[CastMember(cast_id='c1', name='小K')])
    assert last_useful_series(store).id == useful.id


def test_finish_flow_active_series_and_borrowed_flag(tmp_path, monkeypatch):
    from twobyteasr.studio.studio_finish_flow import _active_series, _series_is_borrowed
    store = _store(tmp_path, monkeypatch)
    store.create('【熟肉】某支旧视频的标题')
    page = SimpleNamespace(project=SimpleNamespace(studio_state={}))
    assert _active_series(page)[1:] == ('', '')

    useful = store.create('实况方案', visual={'subtitle_style_preset': 'game'})
    _store_, sid, name = _active_series(page)
    assert (sid, name) == (useful.id, '实况方案')
    assert _series_is_borrowed(page, sid)
    page.project.studio_state = {'series_binding': {'series_id': useful.id}}
    assert not _series_is_borrowed(page, sid)


def _labels(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def test_card_without_scheme_explains_instead_of_zero_stamps():
    from twobyteasr.projects.mission_plan import build_mission_plan
    from twobyteasr.studio.mission_strip_ui import FinishChecklistPanel
    panel = FinishChecklistPanel()
    plan = build_mission_plan(term_candidates=[], review_issues=[], series_id='', series_name='',
                              series_delta_count=0, previous_state=None)
    panel.set_plan(plan, scheme_counts={'glossary': 0, 'cast': 0, 'style': 0})
    texts = _labels(panel)
    assert '这个工程还没有方案' in texts
    assert not any('现在套用到本片' in b.text() for b in panel.findChildren(type(panel.pipeline_btn)))

    plan = build_mission_plan(term_candidates=[], review_issues=[], series_id='s1', series_name='实况方案',
                              series_delta_count=0, previous_state=None)
    panel.set_plan(plan, scheme_counts={'glossary': 1, 'cast': 0, 'style': 0}, scheme_borrowed=True)
    assert '上次用的方案' in _labels(panel)
    panel.set_plan(plan, scheme_counts={'glossary': 1, 'cast': 0, 'style': 0}, scheme_borrowed=False)
    assert '常用方案' in _labels(panel)
    panel.close()
