"""雲端辨識按量收費：每一段聲音只送一次；中斷後只補沒完成的；不確定對方收到沒有時，不自動再送。"""
import json
import random
import threading

import numpy as np
import pytest

from twobyteasr.providers import cloud_asr_jobs as jobs
from twobyteasr.providers.qwen31_asr import ASRProtocolError

RATE = 16000
MINUTES = 11  # 每段最長 295 秒 → 3 段
SOUND = (0.1 + 0.5 * np.arange(MINUTES * 60 * RATE) / (MINUTES * 60 * RATE)).astype("float32")
ENDPOINT = dict(provider="qwen", model="qwen-audio-3.1-asr-flash", url="https://dashscope.aliyuncs.com/x", api_key="sk-secret-one", protocol="p")


class Provider:
    """假的服務商：從聲音內容認出這是第幾秒開始的一段，回傳帶逐字時間的結果。"""

    def __init__(self, **failures):
        self.asked, self.failures, self.lock = [], failures, threading.Lock()

    def __call__(self, audio, endpoint, check):
        begin = round((float(audio[0]) - 0.1) / 0.5 * MINUTES * 60)
        with self.lock:
            self.asked.append(begin)
        failure = self.failures.get(f"at{begin}")
        if failure:
            raise failure
        length = len(audio) / RATE
        return {"text": f"第{begin}秒", "words": [{"text": f"第{begin}秒", "start": 1.0, "end": 2.0}], "segments": [
            {"text": f"第{begin}秒", "start": 1.0, "end": min(2.0, length)}]}


def run(tmp_path, provider, sound=SOUND, endpoint=ENDPOINT, **options):
    rows = jobs.transcribe_chunks(sound, endpoint, tmp_path, caller=provider, **options)
    return [(row["text"], row["start"], row["end"]) for row in rows]


ALL = [("第0秒", 1.0, 2.0), ("第295秒", 296.0, 297.0), ("第590秒", 591.0, 592.0)]


@pytest.mark.parametrize("workers", [1, 3, 9])
def test_every_part_is_sent_once_and_put_back_at_its_own_time(tmp_path, workers):
    provider = Provider()
    assert run(tmp_path, provider, workers=workers) == ALL and sorted(provider.asked) == [0, 295, 590]
    again = Provider()
    assert run(tmp_path, again, workers=workers) == ALL and again.asked == [], "已付費的結果直接沿用"


def test_after_a_refusal_only_the_missing_part_is_sent(tmp_path):
    refused = ASRProtocolError("餘額不足", "authentication")
    first = Provider(at295=refused)
    with pytest.raises(ASRProtocolError, match="餘額不足"):
        run(tmp_path, first)
    failure = json.loads(next(tmp_path.rglob("failure.json")).read_text("utf-8"))
    assert failure["chunk"] == 1 and failure["failed_chunks"] == [1] and failure["completed_chunks"] == len(first.asked) - 1
    second = Provider()
    assert run(tmp_path, second) == ALL and sorted(first.asked + second.asked) == [0, 295, 295, 590]


def test_when_nobody_knows_whether_it_arrived_it_is_not_sent_again(tmp_path):
    lost = ASRProtocolError("連線中斷", "submission_uncertain")
    with pytest.raises(ASRProtocolError):
        run(tmp_path, Provider(at295=lost))
    blocked = Provider()
    with pytest.raises(ASRProtocolError) as problem:
        run(tmp_path, blocked)
    assert problem.value.category == "submission_uncertain" and blocked.asked == []
    allowed = Provider()
    assert run(tmp_path, allowed, restart_terminal=True) == ALL, "使用者核對帳號後明確要求重送"
    assert 295 in allowed.asked and 0 not in allowed.asked
    assert not list(tmp_path.rglob("*.pending"))


def test_silence_reported_by_the_provider_is_a_result_not_a_failure(tmp_path):
    nothing = ASRProtocolError("ASR_RESPONSE_HAVE_NO_WORDS", "CLIENT_ERROR")
    provider = Provider(at295=nothing)
    rows = jobs.transcribe_chunks(SOUND, ENDPOINT, tmp_path, caller=provider)
    gap = rows[1]
    assert [row["text"] for row in rows] == ["第0秒", "", "第590秒"]
    assert (gap["start"], gap["end"], gap["cloud_gap"]["reason"]) == (295, 590, "provider_no_words")
    again = Provider()
    assert [row["text"] for row in jobs.transcribe_chunks(SOUND, ENDPOINT, tmp_path, caller=again)] == ["第0秒", "", "第590秒"] and again.asked == []


def test_cancelling_keeps_what_already_came_back(tmp_path):
    provider = Provider()
    came_back = threading.Event()

    class Stop(Exception):
        pass

    def check():
        if came_back.is_set():
            raise Stop

    def slow(audio, endpoint, check):
        answer = provider(audio, endpoint, check)
        came_back.set()
        return answer
    with pytest.raises(Stop):
        jobs.transcribe_chunks(SOUND, ENDPOINT, tmp_path, caller=slow, check=check, workers=1)
    for thread in threading.enumerate():
        if thread.name.startswith("cloud-asr"):
            thread.join(10)
    paid = set(provider.asked)
    after = Provider()
    assert run(tmp_path, after) == ALL and paid and not paid & set(after.asked)


@pytest.mark.parametrize("change", [dict(api_key="sk-secret-two"), dict(model="qwen-audio-3.0-asr-flash"), dict(requested_language="ja"),
                                    dict(vocabulary={"洛克王国": 5}), dict(speaker_source="native")], ids=lambda c: next(iter(c)))
def test_another_account_model_or_wording_is_another_job(tmp_path, change):
    run(tmp_path, Provider())
    other = Provider()
    run(tmp_path, other, endpoint={**ENDPOINT, **change})
    assert len(other.asked) == 3


def test_another_sound_is_another_job_and_no_key_is_written_down(tmp_path):
    run(tmp_path, Provider())
    changed = SOUND.copy()
    changed[-1] = 0
    other = Provider()
    run(tmp_path, other, sound=changed)
    assert len(other.asked) == 3
    assert not [path for path in tmp_path.rglob("*") if path.is_file() and b"sk-secret" in path.read_bytes()]


def test_progress_and_partial_text_arrive_in_a_usable_order(tmp_path):
    seen, partial = [], {}
    run(tmp_path, Provider(), progress=lambda name, done, total: seen.append((name, done, total)),
        on_rows=lambda index, total, rows: partial.update({index: [row["text"] for row in rows]}))
    assert [done for name, done, _ in seen if name == "completed"] == [1, 2, 3] and {total for *_, total in seen} == {3}
    assert partial == {0: ["第0秒"], 1: ["第295秒"], 2: ["第590秒"]}


# ---- 切段 -----------------------------------------------------------------------

def test_parts_cover_every_sample_once_and_prefer_quiet_places():
    pick, noise = random.Random(2), np.random.default_rng(2)
    for _ in range(12):
        sound = noise.uniform(-.5, .5, pick.randint(1, 200 * RATE)).astype("float32")
        quiet = sorted(pick.sample(range(200), 12))
        for second in quiet:
            sound[second * RATE:second * RATE + RATE] = 0
        limit = pick.choice([7, 20, 55])
        parts = list(jobs.chunk_ranges(sound, limit))
        assert parts[0][0] == 0 and parts[-1][1] == len(sound) and all(a[1] == b[0] for a, b in zip(parts, parts[1:]))
        assert all(0 < end - start <= limit * RATE for start, end in parts)
        for start, end in parts[:-1]:
            window = sound[start + (limit - 4) * RATE:start + limit * RATE]
            has_quiet = any(not window[i:i + 3200].any() for i in range(0, len(window) - 3199, 3200))
            assert (end == start + limit * RATE) is not has_quiet and (not has_quiet or not sound[end - 1600:end + 1600].any())
    assert list(jobs.chunk_ranges(np.zeros(0))) == [] and list(jobs.chunk_ranges(np.zeros(55 * RATE))) == [(0, 55 * RATE)]


# ---- 整檔辨識的結果 --------------------------------------------------------------

def sentence(begin, end, *words):
    return {"begin_time": begin, "end_time": end, "text": "句", "words": [{"begin_time": a, "end_time": b, "text": "字"} for a, b in words]}


def test_slightly_wrong_word_times_are_repaired_instead_of_paying_again():
    payload = {"transcripts": [{"sentences": [sentence(1000, 2000, (900, 1200), (1200, 1200), (1900, 2100), (2100, 2300), (1400, 1500))]}]}
    assert jobs.validate_filetrans_result(payload, 2.0) == {"clipped": 2, "discarded": 1}
    assert [(w["begin_time"], w["end_time"]) for w in payload["transcripts"][0]["sentences"][0]["words"]] == [
        (1000, 1200), (1200, 1200), (1900, 2000), (1400, 1500)]


@pytest.mark.parametrize("payload, category", [
    ([], "parse_failed"), ({}, "parse_failed"), ({"transcripts": [1]}, "parse_failed"), ({"transcripts": [{}]}, "parse_failed"),
    ({"transcripts": [{"sentences": ["x"]}]}, "parse_failed"), ({"transcripts": [{"sentences": [sentence(0, 2101)]}]}, "invalid_timing"),
    ({"transcripts": [{"sentences": [sentence(900, 800)]}]}, "invalid_timing"), ({"transcripts": [{"sentences": [sentence(-1, 800)]}]}, "invalid_response"),
    ({"transcripts": [{"sentences": [{**sentence(0, 800), "words": "x"}]}]}, "parse_failed"),
    ({"transcripts": [{"sentences": [sentence(0, 800, (0, float("nan")))]}]}, "parse_failed"),
    ({"transcripts": [{"sentences": [sentence(0, 800, (None, 5))]}]}, "parse_failed"),
    ({"transcripts": [{"sentences": [sentence(0, 800, (False, True))]}]}, "parse_failed"),
])
def test_a_result_that_cannot_be_trusted_is_refused(payload, category):
    with pytest.raises(ASRProtocolError) as problem:
        jobs.validate_filetrans_result(payload, 2.0)
    assert problem.value.category == category


def test_a_result_that_ends_just_after_the_sound_is_accepted():
    assert jobs.validate_filetrans_result({"transcripts": [{"sentences": [sentence(0, 2100)]}]}, 2.0) == {"clipped": 0, "discarded": 0}


@pytest.mark.parametrize("output, url", [
    ({"result": {"transcription_url": "http://a.oss-cn-beijing.aliyuncs.com/r.json?s=1"}}, "https://a.oss-cn-beijing.aliyuncs.com/r.json?s=1"),
    ({"results": [{"subtask_status": "SUCCEEDED", "transcription_url": "https://a.aliyuncs.com/r"}]}, "https://a.aliyuncs.com/r"),
    ({"result": {"transcription_url": "http://elsewhere.com/r"}}, "http://elsewhere.com/r"),
    ({"result": {"transcription_url": "http://aliyuncs.com.evil.com/r"}}, "http://aliyuncs.com.evil.com/r"),
])
def test_the_result_address(output, url):
    assert jobs.filetrans_result_url(output) == url


@pytest.mark.parametrize("output", [{}, {"results": []}, {"results": [{"subtask_status": "FAILED", "transcription_url": "https://a"}]},
                                    {"results": [{"subtask_status": "SUCCEEDED", "transcription_url": "https://a"}] * 2}])
def test_an_unfinished_file_has_no_result_address(output):
    with pytest.raises(ASRProtocolError):
        jobs.filetrans_result_url(output)


@pytest.mark.parametrize("answer, extra, accepted", [
    (dict(status="OK", target_model="m", vocabulary=[{"text": "甲"}] * 1999), 1, True),
    (dict(status="OK", target_model="m", vocabulary=[{"text": "甲"}] * 2000), 1, False),
    (dict(status="OK", target_model="other", vocabulary=[]), 0, False), (dict(status="UNDEPLOYED", target_model="m", vocabulary=[]), 0, False),
    (dict(status="OK", target_model="m"), 0, False), (dict(status="OK", target_model="m", vocabulary=[{"text": 1}]), 0, False),
])
def test_a_word_list_for_another_model_stops_the_job_before_anything_is_uploaded(tmp_path, answer, extra, accepted):
    class Client:
        def post(self, url, **request):
            assert url == "https://host/api/v1/services/audio/asr/customization" and request["json"]["input"]["vocabulary_id"] == "v1"
            return type("Answer", (), dict(status_code=200, json=lambda self: {"output": answer}))()
    endpoint = dict(vocabulary_id="v1", model="m", url="https://host/api/v1/services/x")
    words = {f"詞{n}": 1 for n in range(extra)}
    if accepted:
        jobs.verify_compiled_vocabulary(endpoint, words, Client(), {}, tmp_path)
        assert json.loads((tmp_path / "vocabulary-binding.json").read_text("utf-8"))["compiled_count"] == 1999
    else:
        with pytest.raises(ASRProtocolError):
            jobs.verify_compiled_vocabulary(endpoint, words, Client(), {}, tmp_path)
        assert not list(tmp_path.iterdir())
    jobs.verify_compiled_vocabulary(dict(endpoint, vocabulary_id=""), words, None, {}, tmp_path)
