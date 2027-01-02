"""Every sentence a service returned is a caption or is listed with its reason, in every language and every reply format.

Up to 1.3.3 a sentence outside the audio, without a time and without room, or
only in the full text was left out of the project and nothing said so."""
import copy

import pytest

import subtitle_core  # noqa: F401
from tests import held_sentence_harness as harness
from tests.held_sentence_readers import READERS
from twobyteasr.providers.qwen31_asr import ASRProtocolError


@pytest.mark.parametrize("language", harness.LANGUAGES)
@pytest.mark.parametrize("service", READERS)
def test_every_sentence_is_a_caption_or_is_listed(service, language):
    unknown = getattr(READERS[service], "not_this_format", ())
    chosen = [case for case in harness.cases([language]) if case["damage"] not in unknown]
    assert len(chosen) >= 9
    assert harness.run(READERS[service], chosen) == {}


def test_a_mosi_answer_without_any_usable_time_stops_loudly():
    case = next(case for case in harness.cases(["zh"]) if case["damage"] == "all_after_the_audio")
    with pytest.raises(ASRProtocolError, match="5 句都没有落在这段音频里"):
        READERS["mosi"](case)


def perfect(case):
    """A reader that holds everything with full evidence and makes no caption of a broken sentence."""
    reply, low, high = case["reply"], case["start"], case["start"] + case["length"]
    reasons = harness.expected_reasons(case)
    captions, held = [], []
    for index, row in enumerate(reply["segments"]):
        timed = row["start"] is not None and row["start"] < row["end"]
        if index in reasons or not timed:
            held.append(dict(text=row["text"], reason=reasons.get(index, ("no_time",))[0], start=low, end=high, request=[low, high],
                             sent=[[row["start"], row["end"]]], exact="between"))
        else:
            captions.append(dict(text=row["text"], start=low + row["start"], end=min(high, low + row["end"]), estimated=False))
    if "extra" in reasons:
        held.append(dict(text=case.get("extra") or harness.EXTRA[case["language"]], reason=reasons["extra"][0], start=low, end=high,
                         request=[low, high], sent=[], exact="between"))
    return dict(captions=captions, held=held)


def without_the_list(answer):
    answer["held"] = []


def time_of_the_audio(answer):
    """Every held sentence becomes a caption in the middle of the audio."""
    for row in answer["held"]:
        answer["captions"].append(dict(text=row["text"], start=115.0, end=116.0, estimated=False))
    answer["held"] = []


def no_reason(answer):
    for row in answer["held"]:
        row["reason"] = ""


def rounded_evidence(answer):
    for row in answer["held"]:
        row["sent"] = [[0, 20.0]]


def said_to_be_measured(answer):
    for row in answer["held"]:
        row["exact"] = "measured"


def in_both_places(answer):
    answer["captions"] += [dict(text=row["text"], start=113.0, end=114.0, estimated=True) for row in answer["held"]]


def shortened(answer):
    for row in answer["held"]:
        row["text"] = row["text"][:3]


@pytest.mark.parametrize("fault, expected", [
    (without_the_list, "gone without a word"), (time_of_the_audio, "made-up time"), (no_reason, "held without a reason"),
    (rounded_evidence, "the service's own time is not kept"), (said_to_be_measured, "never gave"),
    (in_both_places, "said 2 times instead of 1"), (shortened, "gone without a word")])
def test_the_harness_notices(fault, expected):
    """Otherwise a green run would prove nothing."""
    assert harness.run(perfect) == {}
    case = next(case for case in harness.cases(["zh"]) if case["damage"] == "after_the_audio")

    def read(case):
        answer = copy.deepcopy(perfect(case))
        fault(answer)
        return answer
    assert any(expected in text for text in harness.run(read, [case])["zh/after_the_audio"])


def test_a_time_outside_the_audio_says_nothing_about_the_sentence_beside_it():
    """Two faults in one reply: the untimed sentence still has the room between the two good ones."""
    from twobyteasr.recognition import asr, held_sentences as held
    sent = [("第一句在这里", 1.0, 2.0), ("这句在外面", 43.0, 44.5), ("这句没有时间", None, None), ("第四句在这里", 8.0, 9.0)]
    ledger = held.Ledger()
    rows = asr._api_transcription_rows(dict(text="", words=[], segments=[dict(text=text, start=start, end=end) for text, start, end in sent]),
                                       dict(start=100.0, end=112.0), ledger)
    assert [(row["text"], row["start"], row["end"]) for row in rows] == [
        ("第一句在这里", 101.0, 102.0), ("这句没有时间", 102.0, 108.0), ("第四句在这里", 108.0, 109.0)]
    assert [(row["text"], row["reason"], row["sent"]) for row in ledger.rows()] == [("这句在外面", held.OUTSIDE, [[43.0, 44.5]])]


def test_the_harness_runs_by_itself(tmp_path):
    """It is copied beside another implementation: nothing of this program, and one JSON line in and out."""
    import json
    import shutil
    import subprocess
    import sys
    shutil.copy(harness.__file__, tmp_path / "harness.py")
    reader = tmp_path / "reader.py"
    reader.write_text("import json, sys\nsent = json.loads(sys.stdin.readline())\n"
                      "print(json.dumps({'captions': [{'text': s['text'], 'start': sent['start'] + s['start'], 'end': sent['start'] + s['end']}"
                      " for s in sent['reply']['segments'] if s['start'] is not None and s['end'] <= sent['length']], 'held': []}))\n", "utf-8")
    done = subprocess.run([sys.executable, "-I", "-X", "utf8", str(tmp_path / "harness.py"), "--export", str(tmp_path / "cases.jsonl")],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    sent = [json.loads(line) for line in (tmp_path / "cases.jsonl").read_text("utf-8").splitlines()]
    assert len(sent) == len(list(harness.cases())) and all(set(row) == {"id", "start", "length", "reply"} for row in sent)
    read = harness._command([sys.executable, "-X", "utf8", str(reader)])
    chosen = {case["damage"]: case for case in harness.cases(["ja"])}
    assert set(harness.run(read, [chosen["nothing"], chosen["after_the_audio"]])) == {"ja/after_the_audio"}
