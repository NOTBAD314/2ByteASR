"""The three model cards at every size (new home page, 2026-12-20): one row, one name size, nothing cut."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from twobyteasr.app.ui_recognition import LEAST_NAME_PX, RecognitionPlanWidget  # noqa: E402

NAMES = {"primary": "MOSS-Transcribe-Diarize", "timeline": "FireRedASR2-AED", "review": "Qwen3-ASR 1.7B"}
ROWS = ("icon_label", "role_label", "description_label")


def _plan(names=NAMES, size=(1200, 180)):
    app = QApplication.instance() or QApplication([])
    plan = RecognitionPlanWidget()
    for role, name in names.items():
        plan.cards[role].set_state(name, "本地", "已就绪", "good")
    plan.resize(*size)
    plan.show()
    app.processEvents()
    return plan


def _top(widget, plan) -> int:
    return widget.mapTo(plan, widget.rect().topLeft()).y()


@pytest.mark.parametrize("size", [(720, 130), (980, 150), (980, 260), (1500, 180), (1900, 320)])
def test_the_cards_share_their_width_their_name_size_and_their_rows(size):
    plan = _plan(size=size)
    try:
        cards = list(plan.cards.values())
        assert max(card.width() for card in cards) - min(card.width() for card in cards) <= 1
        assert len({card.model_label.text_size for card in cards}) == 1
        for name in ROWS:
            assert len({_top(getattr(card, name), plan) for card in cards}) == 1, name
        for card in cards:
            label = card.model_label
            assert label.text_width() <= label.width() or label.text_size <= LEAST_NAME_PX, label.text()
            assert card.rect().contains(card.description_label.geometry())
            assert not card.language_row.isVisible() or card.rect().contains(card.language_row.geometry())
    finally:
        plan.close()
        plan.deleteLater()


def test_a_roomy_card_grows_its_words_and_a_low_one_drops_the_languages():
    plan = _plan()
    try:
        card = plan.cards["primary"]
        small = (card.model_label.text_size, card.icon_label.width())
        plan.resize(1900, 340)
        QApplication.processEvents()
        large = (card.model_label.text_size, card.icon_label.width())
        assert large[0] > small[0] and small[1] < large[1] <= small[1] * 1.6 + 1
        assert card.language_row.isVisible()
        plan.resize(980, 118)
        QApplication.processEvents()
        assert not card.language_row.isVisible() and card.description_label.isVisible()
    finally:
        plan.close()
        plan.deleteLater()


def test_resizing_settles_at_once():
    """2026-10-22: two card profiles once undid each other until the stack ran out. A card now only places
    its own children, so a size needs one pass and the same size gives the same places."""
    plan = _plan()
    depth = deepest = 0
    card = plan.cards["timeline"]
    resize = card.resizeEvent

    def watched(event):
        nonlocal depth, deepest
        depth += 1
        deepest = max(deepest, depth)
        try:
            resize(event)
        finally:
            depth -= 1

    card.resizeEvent = watched
    try:
        def places():
            return [(child.geometry(), getattr(child, "text_size", 0)) for card in plan.cards.values()
                    for child in (card.role_label, card.model_label, card.description_label, card.icon_label)]

        for width in range(700, 904, 12):
            plan.resize(width, 190)
            now = places()
            for _ in range(3):
                QApplication.processEvents()
            assert places() == now, width
        assert deepest == 1
    finally:
        plan.close()
        plan.deleteLater()


def test_names_keep_their_size_through_a_zoom_pass(monkeypatch):
    # 2026-10-21 (user at 120% interface zoom): a second zoom pass scaled the names again, over the next line.
    from twobyteasr.app import ui_zoom
    monkeypatch.setitem(ui_zoom._state, "percent", 120)      # in memory only: set_zoom_percent would save
    monkeypatch.setitem(ui_zoom._state, "touched", True)
    plan = _plan(dict(NAMES, primary="MOSS Pro · moss-transcribe-diarize-pro-long-name"), (760, 200))
    try:
        ui_zoom.apply_to(plan)
        QApplication.processEvents()
        sizes = {role: card.model_label.text_size for role, card in plan.cards.items()}
        for _ in range(2):                                   # e.g. the page switch, then a theme change
            ui_zoom.apply_to(plan)
            QApplication.processEvents()
        assert {role: card.model_label.text_size for role, card in plan.cards.items()} == sizes
    finally:
        plan.close()
        plan.deleteLater()


def test_one_thing_at_the_right_of_the_head():
    """What to fix, the way back to the set, or the state."""
    plan = _plan()
    try:
        card = plan.cards["review"]
        assert card.status_badge.isVisible() and not card.undo.isVisible() and not card.recovery.isVisible()
        card.set_changed(True)
        assert card.undo.isVisible() and not card.status_badge.isVisible()
        card.set_state("Qwen3-ASR 1.7B", "本地", "需要下载", "warn", "下载")
        assert card.recovery.isVisible() and not card.undo.isVisible() and not card.status_badge.isVisible()
        asked = []
        plan.recovery_requested.connect(lambda role, action: asked.append((role, action)))
        plan.restore_requested.connect(asked.append)
        card.recovery.click()
        card.set_state("Qwen3-ASR 1.7B", "本地", "已就绪", "good")
        card.undo.click()
        assert asked == [("review", "下载"), "review"]
    finally:
        plan.close()
        plan.deleteLater()


def test_the_review_switch_tells_what_the_user_did_and_not_what_the_page_shows():
    plan = _plan()
    heard = []
    plan.switched.connect(lambda role, on: heard.append((role, on)))
    try:
        assert [role for role, card in plan.cards.items() if card.switch is not None] == ["review"]
        card = plan.cards["review"]
        card.set_switch(True)
        card.set_switch(False)
        assert heard == []
        card.switch.click()
        assert heard == [("review", True)]
    finally:
        plan.close()
        plan.deleteLater()
