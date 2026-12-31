"""Apply reading time on the spoken language, retaining native timing evidence."""
from copy import deepcopy
import math

import pytest
import subtitle_core as core
from twobyteasr.recognition.speech_coverage import _recovery_clock
from twobyteasr.subtitle_rules.english_text import RULES, display_length
from twobyteasr.subtitle_rules.language_rules import language_scope

EN = "Open the door and check the map."


@pytest.mark.parametrize("language", ["zh", "ja"])
@pytest.mark.parametrize("fps", [30000/1001, 60.])
def test_embedded_english_sentence_has_the_existing_english_reading_floor(language, fps):
    onset = 4.62
    cue = core.SubtitleCue(1, onset, 6.12, EN)
    with language_scope(language):
        core.normalize_cue_times([cue], fps, 22.)
    assert cue.text == EN and cue.start == pytest.approx(math.ceil(onset*fps)/fps)
    # Use visible English characters (including spaces), keeping source end and lock.
    floor = max(RULES.min_seconds, display_length(EN)/RULES.warning_cps)
    assert cue.end >= 6.12
    assert cue.end - cue.start == pytest.approx(floor, abs=1/fps)


def test_foreign_reading_budget_never_pushes_another_voice_or_rewrites_a_lock():
    cues = [core.SubtitleCue(1, 1., 1.50, EN, speaker="A"),
            core.SubtitleCue(2, 1.75, 2.30, "听我说", speaker="B"),
            core.SubtitleCue(3, 4., 4.25, EN, timing_locked=True, speaker="A"),
            core.SubtitleCue(4, 5., 8., EN, speaker="A")]
    with language_scope("zh"):
        core.normalize_cue_times(cues, 60., 10.)
        core.extend_cue_tails_by_speaker(cues, 10., 60.)
    assert cues[0].end <= cues[1].start == 1.75
    assert (cues[2].start, cues[2].end) == (4., 4.25)
    assert cues[3].end >= 8.


@pytest.mark.parametrize("text", ["把左边的地图打开再回来", "去拿 SuperMegaBossKey", "Press A"])
def test_short_labels_and_same_line_gaming_terms_do_not_change_cjk_budget(text):
    cue = core.SubtitleCue(1, 1., 1.15, text)
    with language_scope("zh"):
        core.normalize_cue_times([cue], 60., 20.)
    frames = max(round(60 * core.MIN_SUBTITLE_SECONDS),
                 round(60 * core.display_length(text)/core.NORMALIZE_MAX_CHARS_PER_SECOND))
    assert cue.end == pytest.approx(1. + frames/60.)


def test_recovery_keeps_opaque_decoder_token_ids_local():
    # A word may carry raw tokenizer IDs as evidence as well as its timestamps.
    token = dict(text="Boss", start=.2, end=.7, tokens=[151, 220, 79], words=["raw"], extra={"start":.1})
    raw = dict(start=.2, end=.7, text="Boss", tokens=[token])
    old = deepcopy(raw)
    result = _recovery_clock(raw, 16000)
    assert result["tokens"] == [dict(token, start=1.2, end=1.7)] and old == raw
