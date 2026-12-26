"""Spoken numbers keep their value on the way into the subtitles.

0.7.4 (十连), 0.7.5 (十分感谢), 0.8.3 (a lone 两) and 1.3.2 (100億) each repaired one spelling of this family.
The shared conversion still reads the everyday short form 三千五 as 3005.
"""
import importlib

import pytest


def pick(name, *modules):
    for module in modules:
        try:
            return getattr(importlib.import_module(module), name)
        except (ImportError, AttributeError):
            continue
    pytest.skip(f"HRM: 此版沒有 {name}")


def formatted(text):
    result = pick("format_numbers", "twobyteasr.subtitle_rules.number_fidelity", "twobyteasr.number_fidelity")(text)
    return result[0] if isinstance(result, tuple) else result


# ---- cases a release already repaired ----

@pytest.mark.parametrize("text, wrong", [("十分感谢大家", "10分感谢"), ("感到十分高兴", "10分高兴")])
def test_repaired_adverb_shifen(text, wrong):
    assert wrong not in formatted(text)


# ---- the same family, still open at 1.3.3 ----

@pytest.mark.parametrize("text, wrong", [
    ("一共二百五", "205"), ("三千五", "3005"), ("一万二", "10002"), ("伤害三千五", "3005"), ("加一千八", "1008")])
def test_short_forms_keep_their_value(text, wrong):
    """二百五 is 250 and 三千五 is 3500; leaving the characters alone is just as good."""
    assert wrong not in formatted(text)


@pytest.mark.parametrize("text, wrong", [("十点一刻集合", "10.1刻"), ("三点一刻", "3.1刻"), ("我们八点一刻见", "8.1刻")])
def test_a_quarter_past_is_a_time_and_not_a_fraction(text, wrong):
    assert wrong not in formatted(text)


def test_short_form_survives_the_whole_local_finish():
    """Through the same steps a recording takes without AI: editorial rules, local grouping, final check."""
    legacy = importlib.import_module("subtitle_core")
    WordUnit = pick("WordUnit", "twobyteasr.recognition.transcript_data", "twobyteasr.models", "subtitle_core")
    SpeechSegment = pick("SpeechSegment", "twobyteasr.recognition.transcript_data", "twobyteasr.models", "subtitle_core")
    RuntimeContext = pick("RuntimeContext", "twobyteasr.recognition.run_context", "twobyteasr.runtime")
    activate = pick("activate_runtime_context", "twobyteasr.recognition.run_context", "twobyteasr.runtime")
    finalize_cues = pick("finalize_cues", "twobyteasr.recognition.pipeline_runtime", "twobyteasr.pipeline_runtime")
    source = "这一下伤害三千五 我们十点一刻集合"
    words = [WordUnit(i * .12, (i + 1) * .12, c, .9) for i, c in enumerate(source) if c != " "]
    segment = SpeechSegment(1, 0, len(source) * .12, source, .9, words, speaker="S01")
    context = RuntimeContext(asr_settings_snapshot={"switches": {
        "prefer_arabic_numbers": True, "enable_ai_polish": False, "use_ai_grouping": False}})
    with activate(context, legacy=legacy):
        segments = legacy.apply_editorial_segment_rules([segment])
        cues = finalize_cues(legacy.group_subtitles(segments, use_ai=False), segments, [], [], segment.end, 30, legacy)
    text = "".join(c.text for c in cues).replace(" ", "")
    assert "3005" not in text and "10.1刻" not in text, text
