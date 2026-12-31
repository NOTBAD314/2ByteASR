"""A generated deletion cannot take a pronoun, the author can edit it directly."""
from tests.test_proofread_retention import page, _issue
from twobyteasr.subtitle_rules.machine_text_policy import protected_deletions


def test_spoken_pronoun_is_protected_and_can_still_be_edited_by_hand(page):
    window, project = page
    window.stutter_toggle.setChecked(True)
    assert window.stutter_toggle.isChecked()
    window._edit_committed("middle", "它它来了")
    row = window._by_id["middle"]
    assert protected_deletions("它它来了", "它来了") == ("它",)
    row["issues"] = [_issue("stutter", (0, 1), "它", "", checked=False)]
    window._apply_filter()
    window._toggle_issue("middle", 0)
    assert row["base"] == project.cues[0].text == "它它来了"
    assert not row["issues"][0]["checked"]
    window._edit_committed("middle", "它来了")
    assert project.cues[0].text == "它来了"
    window._undo()
    assert project.cues[0].text == "它它来了"
