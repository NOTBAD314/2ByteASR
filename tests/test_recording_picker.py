"""New cloud cards expose actual capabilities without changing recommendations."""
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from twobyteasr.local_models.model_languages import language_support, WORKSHOP_LANGUAGES
from twobyteasr.local_models.model_picker_copy import picker_copy, recommended_for
from twobyteasr.providers.recording_catalog import SERVICES
from twobyteasr.recognition.asr_capabilities import CLOUD


def test_recorded_language_and_price_cards():
    for key, model in SERVICES.items():
        info = language_support(key, WORKSHOP_LANGUAGES)
        assert info["request_capability"] == CLOUD[model.model]
        assert all(info["tiers"][code] == "strong" for code in ("zh", "en", "ja", "yue"))
        assert info["tiers"]["dialects"] == ("unknown" if key == "scribe_v3" else "strong")
        card = picker_copy(key)
        assert card.price == model.rate and card.line == model.summary
        assert ("speakers" in card.tags) == model.speakers
        assert "multilingual" in card.tags
    assert not set(SERVICES).intersection(recommended_for("primary"))


def test_recorded_cards_in_home_primary_filters():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.local_models.model_workshop import ModelPickerPanel, ModelWorkshopPage

    app = QApplication.instance() or QApplication([])
    page = ModelWorkshopPage(Path(__file__).resolve().parents[1], {"models": {}})
    panel = ModelPickerPanel(page, "primary")
    try:
        for key, model in SERVICES.items():
            card = panel.cards[key]
            assert card.model.api_preset == key
            assert card.matches("cloud") and card.matches("multilingual")
            assert bool(card.matches("speakers")) == model.speakers
            assert not card.matches("local")
    finally:
        panel.deleteLater()
        page.deleteLater()
        app.processEvents()
