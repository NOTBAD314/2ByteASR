"""Hidden compatibility labels must be retired even with a surviving wrapper."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox
from shiboken6 import isValid


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _destroy(owner):
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(owner, QEvent.Type.DeferredDelete)
    assert not isValid(owner)


def test_motion_explanation_released_with_inspector(app, monkeypatch, tmp_path):
    from twobyteasr.caption_style import motion_card_prefs, motion_inspector_ui

    prefs = motion_card_prefs.CardPrefs(tmp_path)
    monkeypatch.setattr(motion_card_prefs, "prefs", lambda: prefs)
    page = SimpleNamespace(
        effect_preset=QComboBox(), effect_exit=QComboBox(), effect_loop=QComboBox(),
        effect_strength=QComboBox(), effect_duration=QSpinBox(), effect_out_duration=QSpinBox(),
        motion_word_color=QComboBox(), motion_word_mode=QComboBox(),
    )
    workflow = SimpleNamespace(page=page, begin_gesture=lambda: None, end_gesture=lambda: None,
                               stop_trying=lambda: None)
    inspector = motion_inspector_ui.MotionInspector(workflow)
    label = inspector.explanation
    assert label.isHidden() and label.wordWrap()
    _destroy(inspector)
    assert not isValid(label)


def test_workshop_text_released_with_detail_even_if_page_is_still_alive(app, tmp_path):
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage

    page = ModelWorkshopPage(tmp_path, {"models": {}}, defer_ui=True)
    try:
        detail = page._build_detail()
        label = page.detail_workflow
        assert label.isHidden()
        _destroy(detail)
        assert isValid(page) and not isValid(label)
    finally:
        _destroy(page)
