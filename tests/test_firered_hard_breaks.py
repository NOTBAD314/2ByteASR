"""A stretched FireRed token is not silence before its initial consonant."""
from types import SimpleNamespace

import pytest
import subtitle_core  # noqa: F401  # initialize segmentation exports
from twobyteasr.subtitle_rules import segmentation_alignment as alignment


@pytest.mark.parametrize("text, long_index, duration", [
    ("我将于此击落神明", 3, 1.56),
    ("想用手去接吗", 5, 1.912),
    ("哇直接炸了天空岛", 7, 1.912),
    ("天理吗", 2, 1.985),
    ("要对波了吗", 4, 1.914),
    ("这么大", 2, 1.914),
    ("弑神的剑石已在我手", 8, 1.6),
])
def test_stretched_word_does_not_create_pause_or_protected_cut(text, long_index, duration):
    end = 0.
    tokens = []
    for index, char in enumerate(text):
        start = end
        end += duration if index == long_index else .2
        tokens.append(dict(text=char, start=start, end=end, timing_basis="firered_ctc_measured"))
    segment = SimpleNamespace(segment_id=1, text=text, start=0., end=end)
    assert alignment.firered_pause_character_boundaries([segment], tokens) == {}
    assert alignment.hard_break_character_offsets([segment], tokens) == set()


@pytest.mark.parametrize("gap, required", [(.4, False), (3.2, True)])
def test_real_gap_before_long_word_is_measured_without_trimming(gap, required):
    segment = SimpleNamespace(segment_id=1, text="再见你好", start=0., end=gap+2.6)
    tokens = [dict(text="再见", start=0., end=.5),
              dict(text="你", start=.5+gap, end=2.4+gap),
              dict(text="好", start=2.4+gap, end=2.6+gap)]
    detail = alignment.firered_pause_character_boundaries([segment], tokens)[2]
    assert detail["gap"] == pytest.approx(gap)
    assert detail["right_start"] == pytest.approx(.5+gap)
    assert (2 in alignment.hard_break_character_offsets([segment], tokens)) == required
