"""Model workshop role hand-off, 175% screen and local artwork regression checks."""
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.local_models import model_workshop as workshop

ROOT = Path(__file__).parents[1]


@pytest.fixture
def page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'workshop.ini'), QSettings.Format.IniFormat)
    monkeypatch.setattr(workshop, 'QSettings', lambda *_: settings)
    cls = workshop.ModelWorkshopPage
    monkeypatch.setattr(cls, '_check_registry_in_background', lambda *a, **kw: None)
    monkeypatch.setattr(cls, '_periodic_temp_cleanup', lambda *_: None)
    page = cls(ROOT, {'models': {}}, defer_ui=True)
    page.resize(2194, 1038)
    page.ensure_ui()
    page.show()
    try:
        for _ in range(120):
            if page.page_settled():
                break
            QTest.qWait(10)
        assert page.page_settled()
        yield app, page
    finally:
        page.close()
        page.deleteLater()
        app.processEvents()


def test_no_stale_rows_after_rapid_reverse_resize_and_async_status(page, monkeypatch):
    app, page = page
    from twobyteasr.design import transitions
    monkeypatch.setattr(transitions, 'capture_region', lambda *a, **kw: pytest.fail('list capture'))
    buttons = {b.property('role'): b for b in page.tab_group.buttons()}
    for index, role in enumerate(('timeline', 'primary', 'api', 'review', 'timeline', 'review', 'api', 'primary') * 3):
        if index in (7, 14):
            page.resize(1440 if index == 7 else 2194, 1038)
            QTest.qWait(20)
        if index % 4 == 0:
            QTimer.singleShot(0, page, lambda: page._state_changed({'reason': 'task_phase'}))
        buttons[role].click()
        assert page.browser_role == role and page.tab_group.checkedButton() is buttons[role]
        running = [b for b in buttons.values() if b.indicator.state() == b.indicator.State.Running]
        assert not running or running == [buttons[role]]
        rows = [card for card in page._cards.values() if card.isVisible()]
        assert {card.model.key for card in rows} == {
            m.key for m in workshop.MODELS if workshop.model_platform_available(m)
            and role in workshop._browser_groups(m)
        }
        assert page._cards[page.detail_model_key] in rows
        assert all(row._card is not None and row._card.isVisible() for row in rows)
        rects = [row.geometry() for row in rows]
        assert rects[0].top() == page.list_header.geometry().bottom() + 1 + page.card_layout.spacing()
        assert all(a.bottom() < b.top() for a, b in zip(rects, rects[1:]))
        for _ in range(3):
            app.processEvents()
        assert rects == [row.geometry() for row in rows], (index, role)
    page.hide()
    assert all(b.indicator.state() == b.indicator.State.Stopped for b in buttons.values())
    page.show()
    QTest.qWait(20)
    assert page.page_settled() and not page._card_viewport.veil.isVisible()


def test_role_views_restore_search_chips_selection_sort_and_offset(page):
    app, page = page
    bar = page._drag_scroll.scroll.verticalScrollBar()
    bar.setValue(245)
    page._view_model('firered')
    page._set_role('api')
    assert bar.value() == 0
    page.search.setText('MOSS')
    assert page.detail_model_key == 'mosi_moss_pro'
    page._filter_buttons['online'].click()
    next(b for b in page._sort_group.buttons() if b.property('sort') == 'size').click()
    page._set_role('primary')
    assert page.search.text() == '' and page._filter_chips == set()
    assert page.detail_model_key == 'firered' and bar.value() == 245
    assert page._sort_mode == 'recommended'
    page._set_role('api')
    app.processEvents()
    assert page.search.text() == 'MOSS' and page._filter_chips == {'online'}
    assert page._filter_buttons['online'].isChecked() and not page._filter_buttons['__all__'].isChecked()
    assert page._sort_mode == 'size' and page._sort_group.checkedButton().property('sort') == 'size'
    assert page.detail_model_key == 'mosi_moss_pro'
    page.search.setText('no-match-12345')
    assert page.empty_label.isVisible() and not page.detail.isVisible()
    page.search.clear()
    assert page.detail.isVisible() and page._cards[page.detail_model_key].isVisible()


def test_all_model_tiles_are_local_cached_and_shared(monkeypatch):
    from twobyteasr.local_models import model_icons
    from twobyteasr.app.ui_recognition import model_tile_pixmap
    app = QApplication.instance() or QApplication([])
    for model in workshop.MODELS:
        if model.logo_asset:
            assert not model_icons._asset(model.logo_asset).isNull()
        tile = model_tile_pixmap(model, 44, 1.75)
        assert tile.cacheKey() == workshop.model_tile_pixmap(model, 44, 1.75).cacheKey()
        assert tile.width() == 77 and tile.devicePixelRatioF() == 1.75
        assert tile.cacheKey() != model_tile_pixmap(model, 44, 1.).cacheKey()
    from twobyteasr.local_models.optional_components import COMPONENT_IDS
    for component_id in COMPONENT_IDS:
        assert not model_icons.component_tile_pixmap(component_id, 44, 1.75).isNull()
    models = {m.key: m for m in workshop.MODELS}
    assert models['custom_asr_api'].logo_asset is None
    assert models['mfa_aligner'].logo_asset == 'mfa.svg'
    first = model_tile_pixmap(models['haas_ja'], 44)
    monkeypatch.setattr('twobyteasr.design.theme_manager.theme_key', lambda: 'another-theme')
    assert first.cacheKey() != model_tile_pixmap(models['haas_ja'], 44).cacheKey()
    app.processEvents()

def test_cold_hold_builds_visible_rows_and_cancels_old_warmup(monkeypatch):
    from twobyteasr.design import transitions
    from twobyteasr.local_models.model_loading_surface import ModelListReveal
    from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

    app = QApplication.instance() or QApplication([])
    resumed = []
    scroll = QScrollArea()
    scroll._after_page_motion = lambda _, callback: resumed.append(callback)
    host = QWidget()
    column = QVBoxLayout(host)
    rows = {}
    for i in range(18):
        card = QWidget(host)
        card.setFixedHeight(100)
        card._card = None
        card.materialize = lambda c=card: setattr(c, '_card', QWidget(c))
        column.addWidget(card)
        rows[i] = card
    scroll.setWidget(host)
    scroll.resize(800, 600)
    reveal = ModelListReveal(scroll, rows, workshop=scroll)
    monkeypatch.setattr(transitions, 'is_held', lambda _: True)
    try:
        scroll.show()
        QTest.qWait(60)
        assert reveal.ready and reveal.warming
        assert all(c._card is not None for c in rows.values() if reveal._in_view(c))
        assert rows[17]._card is None
        old = resumed.pop()
        scroll.hide()
        old()
        assert not reveal.background.isActive()
        scroll.show()
        QTest.qWait(40)
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        QTest.qWait(40)
        assert rows[17]._card is not None and not reveal.veil.isVisible()
    finally:
        scroll.close()
        scroll.deleteLater()
        app.processEvents()

def test_picker_waits_for_flight_then_only_builds_visible_rows(page):
    from PySide6.QtWidgets import QGraphicsOpacityEffect
    app, controller = page
    picker = workshop.ModelPickerPanel(controller, 'primary')
    picker.resize(860, 680)
    effect = QGraphicsOpacityEffect(picker)
    effect.setObjectName('dialogCanvas')
    picker.setGraphicsEffect(effect)
    picker.show()
    reveal = picker._card_viewport
    try:
        QTest.qWait(60)
        assert reveal.building and not any(c._card is not None for c in picker.cards.values())
        picker.setGraphicsEffect(None)
        for _ in range(100):
            if reveal.ready:
                break
            QTest.qWait(10)
        assert reveal.ready
        assert all(c._card is not None for c in picker.cards.values() if reveal._in_view(c))
        assert any(c._card is None for c in picker.cards.values())
        picker.hide()
        assert not reveal.background.isActive()
    finally:
        picker.close()
        picker.deleteLater()
        app.processEvents()


def test_picker_first_view_is_real_cards_and_the_rest_follow(page):
    """2026-12-23: the cards in view were built behind grey placeholders and faded in after the motion."""
    _app, controller = page
    picker = workshop.ModelPickerPanel(controller, 'primary')
    picker.resize(860, 680)
    picker.show()
    reveal = picker._card_viewport
    try:
        picker.settle_first_view()
        shown = [c for c in picker.cards.values() if not c.isHidden() and reveal._in_view(c)]
        assert shown and all(c._card is not None for c in shown)
        assert reveal.ready and not reveal.veil.isVisible()
        assert any(c._card is None for c in picker.cards.values()), 'not every card before the first picture'
        # Nothing has checked the disk in this test: no local model may look ready.
        assert controller._registry is None
        assert all(c._state_badge_state[1] == 'missing' for c in picker.cards.values() if not c.online)
        for _ in range(300):
            if all(c._card is not None for c in picker.cards.values()):
                break
            QTest.qWait(10)
        assert all(c._card is not None for c in picker.cards.values()) and not reveal.veil.isVisible()
    finally:
        picker.close()
        picker.deleteLater()


def test_navigation_does_not_publish_a_fake_inventory_change(page):
    app, page = page
    broadcasts = []
    page.models_refreshed.connect(lambda: broadcasts.append(page.browser_role))
    for role in ('timeline', 'api', 'review', 'primary'):
        page._set_role(role)
        assert page.browser_role == role
        assert page._cards[page.detail_model_key].isVisible()
    assert not broadcasts
    page.refresh(registry=page._registry, check_status=False)
    assert broadcasts == ['primary']
