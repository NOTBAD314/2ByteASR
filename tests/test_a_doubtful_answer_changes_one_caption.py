"""An answer of the proofreading service that contradicts itself is not taken as a success.

JSON may name one key twice; Python's reader silently keeps the last value. An
answer that listed corrections and then an empty list for the same batch was
reported as "checked, nothing to change" and never asked again. Now only the
captions in doubt stay as they are and are marked for another try; the others
of the same answer are kept, so nothing that is already paid for is asked again.
"""
import json

import pytest

import subtitle_core  # noqa: F401  (loads the modules in the app's order)
from tests import proofreading_service
from tests.proofreading_service import edit, reply
from twobyteasr.providers.ai_providers import AIProviderError, _extract_json_object
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import polishing

HEARD = {1: "今天天汽很高啊", 2: "他说的对吧", 3: "谢谢大架"}
RIGHT = {1: "今天天气很高啊", 2: "他说的对吧", 3: "谢谢大家"}
GOOD = reply((1, 2, 3), [(1, [edit("天汽", "天气", HEARD[1])]), (3, [edit("大架", "大家", HEARD[3])])])


@pytest.fixture(scope="module")
def service():
    with proofreading_service.running() as running:
        yield running


def proofread(service, *answers, heard=None, right=None):
    heard, right = heard or HEARD, right or RIGHT
    service.answer(*answers)
    settings = service.settings()
    rows = [SpeechSegment(key, key * 2.0, key * 2.0 + 1.5, text, .9, [], speaker="S01", firered_text=right[key],
                          qwen_asr_text=right[key]) for key, text in heard.items()]
    context = RuntimeContext(provider_snapshots={"polish": resolve_provider_snapshot(settings, stage="polish")},
                             asr_settings_snapshot=settings)
    with activate_runtime_context(context):
        result = polishing.call_correction_api(rows, [], "", "", "synthetic", {}, [], [], [])
    return dict(result), set(result.succeeded), dict(result.failures), len(service.requests)


def test_a_clear_answer_is_used(service):
    assert proofread(service, GOOD) == (RIGHT, {1, 2, 3}, {}, 1)


@pytest.mark.parametrize("answer", [
    GOOD[:-1] + ', "cues": []}',                                   # the corrections, then none
    '{"cues": [], ' + GOOD[1:],                                    # none, then the corrections
    GOOD.replace('"id": 3,', '"id": 3, "id": 2,'),                 # whose correction is it?
    GOOD.replace('"id": 3,', '"cue_id": 3, "cue_id": 2,'),
    GOOD.replace('"id": 3,', '"id": 3, "id": 2, "cue_id": 3,'),    # the other name does not settle it
    GOOD.replace('"id": 3,', '"id": 2, "id": 3, "cue_id": 3,'),
])
def test_a_batch_that_answers_twice_is_not_called_checked(service, answer):
    texts, succeeded, failures, requests = proofread(service, answer)
    assert texts == HEARD, "nothing is written from an answer that cannot be told apart"
    assert not succeeded and set(failures) == {1, 2, 3}
    assert requests > 1, "it is asked again"


@pytest.mark.parametrize("answer", [
    GOOD.replace('"id": 3, "edits": [', '"id": 3, "edits": [], "edits": ['),
    GOOD.replace("}]}]}", '}], "edits": []}]}'),
    GOOD.replace('"to": "大家"', '"to": "大家", "to": "了"'),
    GOOD.replace('"id": 3,', '"id": 3, "cue_id": 2,'),             # two names, two captions
    GOOD.replace('"id": 3,', '"cue_id": 1, "id": 3,'),
    GOOD.replace('"id": 3,', '"id": 3, "cue_id": 3, "cue_id": 2,'),
    GOOD.replace('"id": 3,', '"id": 3, "cue_id": 2, "cue_id": 3,'),
])
def test_only_the_caption_in_doubt_is_set_aside(service, answer):
    assert answer != GOOD
    texts, succeeded, failures, requests = proofread(service, answer)
    assert texts == {**RIGHT, 3: HEARD[3]}
    assert succeeded == {1, 2} and set(failures) == {3}
    assert requests == 1, "the good part of a paid answer is not asked again"


SECOND = {   # where a key is written a second time, and with what
    "checked_ids": ((), [[1]]), "cues": ((), [[]]),
    "id": (("cues", 1), [2, True]), "cue_id": (("cues", 1), [2, None]),
    "edits": (("cues", 1), [[], None, [{"from": "谢谢", "to": "写写"}]]),
    **{key: (("cues", 1, "edits", 0), values) for key, values in {
        "from": ["谢谢", "大", None, ""], "to": ["了", "大架", None, "", 1], "type": ["x", None], "evidence": ["y", None],
        "basis": ["z", None, "context"], "start": [0, 1, None, 99, 2.5, True], "end": [1, 3, None, 99]}.items()},
}


def with_second(value, place, key, second, first, path=()):
    """``value`` as JSON in which the object at ``place`` has ``key`` once more, before or after its own."""
    if isinstance(value, dict):
        items = [f"{json.dumps(name)}: {with_second(item, place, key, second, first, path + (name,))}" for name, item in value.items()]
        if path == place:
            items.insert(0 if first else len(items), f"{json.dumps(key)}: {json.dumps(second, ensure_ascii=False)}")
        return "{" + ", ".join(items) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(with_second(item, place, key, second, first, path + (index,)) for index, item in enumerate(value)) + "]"
    return json.dumps(value, ensure_ascii=False)


@pytest.mark.parametrize("key", SECOND)
def test_the_order_of_two_equal_keys_decides_nothing(service, key):
    """Every field a second time with another value: written first or last, the captions come out the same.

    1.3.3 took the last one. It wrote 谢谢大家架 and 写写大架, and called a caption checked whose correction was gone."""
    place, values = SECOND[key]
    for second in values:
        first, last = (proofread(service, with_second(json.loads(GOOD), place, key, second, at_first)) for at_first in (True, False))
        assert first == last, second
        texts, succeeded, *_ = first
        assert all(texts[number] in (HEARD[number], RIGHT[number]) for number in HEARD), second
        assert all(texts[number] == RIGHT[number] for number in succeeded), second


@pytest.mark.parametrize("answer", [
    GOOD.replace('"to": "大家"', '"to": "大家", "to": "大家"'),     # said twice, but the same
    GOOD.replace('"id": 3,', '"id": 3.0,'),
    GOOD.replace('"id": 3,', '"cue_id": 3,'),
    GOOD.replace('"id": 3,', '"id": 3, "cue_id": 3, "id": 3,'),
    GOOD.replace("[1, 2, 3]", "[1.0, 2, 3.0]"),
])
def test_another_way_to_write_the_same_answer_is_no_doubt(service, answer):
    assert answer != GOOD
    assert proofread(service, answer) == (RIGHT, {1, 2, 3}, {}, 1)


def test_an_inexact_place_is_found_again_when_the_id_is_written_with_a_point(service):
    """1.0 is the number 1. The step that repairs a place skipped the whole answer because of it."""
    shifted = GOOD.replace('"start": 2, "end": 4', '"start": 0, "end": 2')
    assert proofread(service, shifted) == (RIGHT, {1, 2, 3}, {}, 1)
    assert proofread(service, shifted.replace('"id": 1,', '"id": 1.0,')) == (RIGHT, {1, 2, 3}, {}, 1)


def test_a_doubtful_place_is_used_only_when_the_words_stand_there_once(service):
    answer = GOOD.replace('"start": 2, "end": 4}]}]}', '"start": 2, "start": 0, "end": 4}]}]}')
    assert answer != GOOD
    assert proofread(service, answer) == (RIGHT, {1, 2, 3}, {}, 1)
    heard = {**HEARD, 3: "大架说谢谢大架"}
    twice = reply((1, 2, 3), [(1, [edit("天汽", "天气", heard[1])]), (3, [edit("大架", "大家", heard[3])])])
    texts, _, _, _ = proofread(service, twice.replace('"start": 0,', '"start": 0, "start": 5,'), heard=heard,
                               right={**RIGHT, 3: "大家说谢谢大家"})
    assert texts == {**RIGHT, 3: heard[3]}, "which of the two was meant is not guessed"


@pytest.mark.parametrize("answer", [(GOOD[:-9], "length"), GOOD[:-9], GOOD + " 完成", "", "[]"])
def test_a_cut_off_answer_changes_nothing(service, answer):
    texts, succeeded, failures, _ = proofread(service, answer)
    assert texts == HEARD and not succeeded and set(failures) == {1, 2, 3}


def test_a_failed_caption_is_asked_alone(service):
    """After a doubtful caption 3 the next request holds caption 3 and no other."""
    texts, succeeded, failures, _ = proofread(service, GOOD.replace('"to": "大家"', '"to": "大家", "to": "了"'))
    assert set(failures) == {3}
    again = proofread(service, reply((3,), [(3, [edit("大架", "大家", HEARD[3])])]), heard={3: HEARD[3]})
    assert again == ({3: "谢谢大家"}, {3}, {}, 1)


@pytest.mark.parametrize("piece", [1, 2, 3, 5, 4096])
def test_a_stream_cut_inside_a_character_is_read_whole(service, piece):
    heard = {1: "𠮷野家👨‍👩‍👧天汽很高", 2: "谢谢大架", 3: "谢谢大架"}
    right = {1: "𠮷野家👨‍👩‍👧天气很高", 2: "谢谢大架", 3: "谢谢大家"}
    service.piece = piece
    try:
        answer = reply((1, 2, 3), [(1, [edit("天汽", "天气", heard[1])]), (3, [edit("大架", "大家", heard[3])])])
        # The same words twice: the correction belongs to the caption it names, not to the first one that matches.
        assert proofread(service, answer, heard=heard, right=right)[0] == right
    finally:
        service.piece = 11


def test_the_reader_says_which_keys_contradict():
    from twobyteasr.providers.ai_providers import AmbiguousJSONError
    assert _extract_json_object('{"a": 1, "a": 1}') == {"a": 1}
    with pytest.raises(AmbiguousJSONError) as caught:
        _extract_json_object('{"a": 1, "a": 2, "b": [{"c": 1, "c": true}], "d": 3}')
    assert caught.value.value == {"b": [{}], "d": 3}
    assert isinstance(caught.value, AIProviderError) and caught.value.category == "structured_json_parse_error"
