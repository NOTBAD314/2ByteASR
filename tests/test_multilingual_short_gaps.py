"""Display handoffs preserve acoustic receipts, reading caps and true pauses."""
import copy
from types import SimpleNamespace

import pytest

from twobyteasr.subtitle_rules import timing
from twobyteasr.subtitle_rules.language_rules import language_scope

LANGUAGES = ("zh", "ja", "en", "ko", "es", "fr", "de", "pt", "it", "ru")


def cue(key, start, end, text="a complete sentence", speaker="S1"):
    return SimpleNamespace(cue_id=key, start=start, end=end, text=text, speaker=speaker,
                           forced_alignment={"segments": [{"start": start+.1, "end": end-.1, "text": text}]})


@pytest.mark.parametrize("language", LANGUAGES)
def test_handoff_respects_continuity_and_duration_in_all_languages(language, monkeypatch):
    monkeypatch.setattr(timing, "record_run_event", lambda *args, **kwargs: None)
    rows = [cue(170, 634.0416667, 640.0833333), cue(171, 640.3333333, 644.625),
            cue(172, 645.5, 649.542)]
    evidence = [copy.deepcopy(c.forced_alignment) for c in rows]
    starts = [c.start for c in rows]
    with language_scope(language):
        timing.bridge_short_display_gaps(rows, 1000, 24)
    assert rows[0].end == 640.0833333  # a 250 ms gap without continuity evidence
    assert [c.start for c in rows] == starts
    assert rows[1].end == 644.625  # long silence remains
    assert [c.forced_alignment for c in rows] == evidence

    continuous = [cue(173, 0, 2), cue(174, 2.25, 4)]
    for index, item in enumerate(continuous):
        item.source_spans = [dict(source_id="one-phrase", char_start=index * len(item.text),
                                  char_end=(index + 1) * len(item.text))]
    with language_scope(language):
        timing.bridge_short_display_gaps(continuous, 10, 24)
    assert continuous[0].end == continuous[1].start == 2.25
    assert continuous[0].forced_alignment["segments"][0]["end"] == 1.9


@pytest.mark.parametrize("language", ("en", "ko", "es", "fr", "de", "pt", "it", "ru"))
def test_word_language_finalizer_defers_display_handoffs_until_delivery(language, monkeypatch):
    from twobyteasr.recognition.pipeline_runtime import finalize_english_cues
    from twobyteasr.subtitle_rules import display_timing
    events = []
    def protect(rows, segments):
        rows[0].end = 5.875
        return []
    monkeypatch.setattr(display_timing, "protect_runtime_display_tails", protect)
    monkeypatch.setattr(timing, "record_run_event", lambda name, **values: events.append((name, values)))
    legacy = SimpleNamespace(
        snap_cue_starts_to_vad_onsets=lambda rows, *args: rows,
        extend_cue_tails_by_speaker=lambda rows, *args: rows,
        bridge_short_display_gaps=timing.bridge_short_display_gaps,
        relock_display_timing=timing.relock_display_timing,
        record_run_event=lambda *args, **kwargs: None,
    )
    rows = [cue(1, 0, 6), cue(2, 6.25, 7.25), cue(3, 8.25, 9.25)]
    texts = [c.text for c in rows]
    with language_scope(language):
        result = finalize_english_cues(rows, [], [], 10, 24, legacy)
    assert result[0].end == 5.875 and result[1].start == 6.25
    evidence = copy.deepcopy([c.forced_alignment for c in result])
    timing.finish_display_handoffs(result, stage="delivery")
    assert result[0].end == result[1].start == 6.25
    assert result[2].start-result[1].end == 1
    assert [c.text for c in result] == texts
    assert [c.forced_alignment for c in result] == evidence
    assert events[-1][1]["stage"] == "delivery"
    assert events[-1][1]["short_gaps_after"] == 0


def test_closing_late_tail_keeps_real_overlap_and_media_end(monkeypatch):
    monkeypatch.setattr(timing, "record_run_event", lambda *args, **kwargs: None)
    rows = [cue(1, 0, 5.25), cue(2, 5, 6, speaker="S2"), cue(3, 6.25, 7)]
    timing.bridge_short_display_gaps(rows, 6.1, 24)
    assert rows[0].end == 5.25  # genuine overlap is untouched
    assert rows[1].end == 6     # no extension beyond media end


@pytest.mark.parametrize("fps", [24, 25, 30000/1001, 30, 50, 60000/1001, 60, 120, 24000/1001])
def test_display_continues_across_acoustic_pause_on_every_grid(fps, monkeypatch):
    monkeypatch.setattr(timing, "record_run_event", lambda *args, **kwargs: None)
    rows = [cue(1, 0, 5), cue(2, 5.125, 6.5)]
    rows[0].display_timing_receipt = {"measured_pause_after_ms": 125}
    timing.relock_display_timing(rows, 10, fps)
    boundary = round(rows[1].start*fps)
    assert rows[0].end == rows[1].start
    assert rows[0].display_timing_receipt["measured_pause_after_ms"] == 125
    assert all(sum(c.start <= frame/fps < c.end for c in rows) == 1
               for frame in range(boundary-2, boundary+3))


@pytest.mark.parametrize("gap_ms", [0, 1, 16, 33, 50, 100, 199, 200, 201, 250, 300, 400, 450, 499, 500, 501, 600, 1000])
def test_final_display_handoff_uses_integer_milliseconds(gap_ms):
    rows = [cue(1, .2, 1.0013), cue(2, (1001+gap_ms)/1000, 3, speaker="S2")]
    start = rows[1].start
    timing.finish_display_handoffs(rows)
    after = rows[0].end
    assert after == (start if 0 < gap_ms <= 500 else 1.0013)
    assert rows[1].start == start
    for _ in range(100):
        timing.finish_display_handoffs(rows)
        assert rows[0].end == after


def test_final_display_protects_manual_cuts_and_independent_tracks(monkeypatch):
    events = []
    monkeypatch.setattr(timing, "record_run_event", lambda name, **values: events.append((name, values)))
    rows = [cue(1, 0, 1), cue(2, 1.25, 2), cue(3, 2.25, 3), cue(4, 3.3, 4)]
    rows[0].timing_locked = True
    rows[3].continuity_track = "independent"
    timing.finish_display_handoffs(rows, protected_boundaries=(2200,))
    assert [row.end for row in rows] == [1, 2, 3, 4]
    decisions = events[-1][1]["bridge_decisions"]
    assert [decision["reason"] for decision in decisions] == ["manual_timing", "protected_clip_boundary"]
