"""The model workshop is in its final state from the first frame the user sees (2026-12-21).

User: entering the workshop and the workshop once loaded are not the same; a lot of numbers change
at once - installed count, model descriptions, positions and sizes.
"""
import os
import re
import shutil
import time
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from tests.first_paint_window import (
    Frames, changed, close, install_models, main_window, prepare, spin,
)
from twobyteasr.app import idle_prepare
from twobyteasr.local_models import model_registry, model_status_cache


@pytest.fixture(scope='module')
def home():
    QApplication.instance() or QApplication([])
    scan = model_registry._scan_model_record

    def slow(*args, **kwargs):                # files on a network share or a sleeping disk: the
        time.sleep(.1)                        # check is still reading when the page has arrived
        return scan(*args, **kwargs)
    model_registry._scan_model_record = slow
    root, specs = install_models()
    window = main_window()
    yield SimpleNamespace(window=window, models=root, specs=specs)
    model_registry._scan_model_record = scan
    close(window)


def _texts(frame):
    return [value for _name, value, _rect in frame.values()]


def _forget_recent_check():
    with model_status_cache._lock:
        for entry in model_status_cache._entries.values():
            entry['updated'] = -1e9


def _button_middle(card):
    """How far the main button is from the middle of its column."""
    return card.action.geometry().center().y() - card.action_controls.rect().center().y()


def _health(frame):
    return next(text for text in _texts(frame) if re.match(r'已安装 \d|正在检查模型文件', text))


def test_first_visit_moves_and_changes_nothing(home, monkeypatch):
    prepare(idle_prepare._workshop_steps(home.window))
    page = home.window.built_page('workshop')
    assert spin(15, lambda: not page.background_busy())
    spin(.3)
    frames = Frames(monkeypatch).visit(page, home.window._open_model_workshop)
    assert re.match('已安装 [1-9]', _health(frames[0]))
    assert changed(frames) == []
    rows = [card for card in (getattr(row, '_card', None) for row in page._cards.values())
            if card is not None and card.isVisible() and card.uninstall.isHidden() and card.configure.isHidden()]
    assert rows and {abs(_button_middle(card)) <= 1 for card in rows} == {True}    # nothing below it: centred


def test_role_tabs_change_once(home, monkeypatch):
    page = home.window.built_page('workshop')
    seen = Frames(monkeypatch)
    for role in ('timeline', 'review', 'api', 'primary'):
        frames = seen.visit(page, lambda: page._set_role(role), .5)
        assert changed(frames) == [], role


def test_coming_back_keeps_the_last_state_during_the_new_check(home, monkeypatch):
    page = home.window.built_page('workshop')
    home.window._return_to_settings()
    spin(.8)
    _forget_recent_check()
    scans = model_status_cache.registry_metrics(page.root)['scan_count']
    frames = Frames(monkeypatch).visit(page, home.window._open_model_workshop, 2.5)
    assert model_status_cache.registry_metrics(page.root)['scan_count'] > scans   # it did check
    assert changed(frames) == []


def test_a_model_removed_meanwhile_is_one_change_in_place(home, monkeypatch):
    page = home.window.built_page('workshop')
    home.window._return_to_settings()
    spin(.8)
    shutil.rmtree(home.models / os.path.basename(home.specs['sensevoice']['path']))
    _forget_recent_check()
    frames = Frames(monkeypatch).visit(page, home.window._open_model_workshop, 2.5)
    counts = [int(re.search(r'\d+', _health(frame)).group()) for frame in frames]
    assert [count for count, previous in zip(counts, [None, *counts]) if count != previous] == [
        counts[0], counts[0] - 1]
    moved = [item for item in changed(frames) if item[1] and item[2] and item[1][1] != item[2][1]]
    assert moved == []


def test_a_visit_before_the_first_check_does_not_count_unread_models_as_missing(home, monkeypatch):
    """No finished check yet: the page says so, in the same places and sizes."""
    page = home.window.built_page('workshop')
    home.window._return_to_settings()
    spin(.8)
    known = page._registry
    reading = model_registry.ModelRegistry(
        known.install_root, known.model_root, {}, known.lock_path, pending_keys=frozenset(home.specs))
    reading.alignment_readiness = {}
    monkeypatch.setattr(model_status_cache, 'request_registry', lambda *_args, **_kwargs: None)
    page.refresh(reading, check_status=False)
    texts = [label.text() for label in page.findChildren(QLabel)]
    assert '正在检查模型文件…' in texts and '正在检查…' in texts
    assert not [text for text in texts if text.startswith('已安装 0') or text == '0 个模型可用']
    page._cards['moss'].materialize()
    card = page._cards['moss']._card
    assert card.state_badge.text() == '检查中'
    room = card.state_badge.sizeHint().width(), page.available_badge.minimumWidth()
    card.action_controls.setFixedHeight(90)
    card.action_controls.layout().activate()
    middle = _button_middle(card)
    page._present_registry(known)
    card.action_controls.layout().activate()
    assert not card.uninstall.isHidden() and _button_middle(card) == middle     # 卸载 had its place
    assert card.state_badge.text() in ('当前使用', '已就绪')
    assert (card.state_badge.sizeHint().width(), page.available_badge.minimumWidth()) == room
    assert page.available_badge.sizeHint().width() <= room[1]
