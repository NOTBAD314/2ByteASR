"""2026-12-09 (user): the 主力转写 card says the model, MAI 2.5, not OpenRouter.

The card's large title was the service the model is bought through
("OpenRouter") with "mai-transcribe-2.5" in small type under it. Now the
model is the title and the service goes under it, on all three MAI channels.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.app.ui import MainWindow
from twobyteasr.providers.mai_transcribe import display_name


@pytest.fixture
def window():
    import subtitle_core as legacy
    QApplication.instance() or QApplication([])
    win = MainWindow([], legacy, object(), None)
    yield win
    win.close()


@pytest.mark.parametrize("model_id,expected", [
    ("microsoft/mai-transcribe-2.5", "MAI 2.5"),
    ("microsoft/mai-transcribe-2", "MAI 2"),
    ("MAI-Transcribe-2.5", "MAI 2.5"),
    ("qwen-audio-3.1-asr-flash-filetrans", ""),
    ("", ""),
    (None, ""),
])
def test_display_name(model_id, expected):
    assert display_name(model_id) == expected


@pytest.mark.parametrize("provider,model,service", [
    ("openrouter_word", "microsoft/mai-transcribe-2.5", "OpenRouter"),
    ("azure_speech_mai", "MAI-Transcribe-2.5", "Azure Speech"),
    ("vercel_ai_gateway", "microsoft/mai-transcribe-2", "Vercel AI Gateway"),
])
def test_mai_card_title_is_the_model_and_the_service_goes_under_it(window, monkeypatch, provider, model, service):
    models = dict(window.legacy.RUNTIME_SETTINGS.get("models", {}) or {})
    models.update(qwen_asr_api_provider=provider, qwen_asr_api_model=model)
    monkeypatch.setitem(window.legacy.RUNTIME_SETTINGS, "models", models)
    roles = window.recognition_role_state(backends=dict(primary="api", timeline="off", review="off"))
    primary = roles["roles"]["primary"]
    title = display_name(model)
    assert primary["name"] == f"{title} · {service}"
    assert primary["short"] == title          # the Studio sheet's thin row
    card = window.recognition_plan.cards["primary"]
    card.set_state(primary["name"], primary["kind"], primary["status"], primary["tone"], primary["recovery"])
    assert card.model_label.text() == title
    assert card.model_sub_label.text() == service


def test_moss_pro_is_named_like_the_pairings_name_it(window, monkeypatch):
    models = dict(window.legacy.RUNTIME_SETTINGS.get("models", {}) or {})
    models.update(qwen_asr_api_provider="mosi_moss_pro", qwen_asr_api_model="moss-transcribe-diarize-pro")
    monkeypatch.setitem(window.legacy.RUNTIME_SETTINGS, "models", models)
    primary = window.recognition_role_state(backends=dict(primary="api", timeline="off", review="off"))["roles"]["primary"]
    assert primary["name"] == "MOSS Pro · 云端"
    assert primary["short"] == "MOSS Pro"


def test_a_cloud_service_without_a_known_model_keeps_service_and_model(window, monkeypatch):
    models = dict(window.legacy.RUNTIME_SETTINGS.get("models", {}) or {})
    models.update(qwen_asr_api_provider="groq", qwen_asr_api_model="whisper-large-v3-turbo")
    monkeypatch.setitem(window.legacy.RUNTIME_SETTINGS, "models", models)
    primary = window.recognition_role_state(backends=dict(primary="api", timeline="off", review="off"))["roles"]["primary"]
    assert primary["name"] == "Groq · whisper-large-v3-turbo"
    assert primary["short"] == "Groq"
