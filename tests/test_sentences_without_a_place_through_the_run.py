"""A sentence that cannot be placed keeps its words, reason and range through requests, caches, shifts and local engines."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import requests

import moss_firered_pipeline as pipeline
import subtitle_core as core
from twobyteasr.recognition import asr, held_sentences as held
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

NAN = float("nan")


def reply(*sentences, text=None):
    rows = [dict(id=index, text=words, start=start, end=end) for index, (words, start, end) in enumerate(sentences)]
    return dict(text=text or "".join(row["text"] for row in rows), segments=rows, words=[])


GOOD = ("今天天气真的很好", 1.0, 2.6)


@pytest.fixture
def announced(monkeypatch):
    """The sentences a cloud transcription hands over, in the order of its runs."""
    calls = []
    real = held.announce
    monkeypatch.setattr(held, "announce", lambda rows: (calls.append(copy.deepcopy(rows)), real(rows))[1])
    return calls


def service(monkeypatch, answers):
    """Answers each request by the length of its audio in seconds; keeps what was asked."""
    asked = []

    def post(*_args, **kwargs):
        wav = kwargs["files"]["file"][1]
        seconds = round((len(wav) - 44) / 32000, 1)
        asked.append(seconds)
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(answers(seconds), ensure_ascii=False).encode()
        response.encoding = "utf-8"
        return response
    from twobyteasr.providers import cloud_http_post
    monkeypatch.setattr(cloud_http_post, "post", post)
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *_args, **_kwargs: None)
    return asked


def pieces(*spans):
    return [dict(start=start, end=end, audio=(np.zeros(round((end - start) * 16000), np.float32), 16000)) for start, end in spans]


def endpoint(tmp_path):
    return dict(provider="groq", protocol="openai_transcription", model="synthetic", api_key="synthetic",
                url="https://example.invalid/v1/audio/transcriptions", audit_root=str(tmp_path / "audit"))


def transcribe(tmp_path, chunks, **changes):
    with activate_runtime_context(RuntimeContext(requested_language="zh")):
        return asr._transcribe_qwen_api("absent.wav", chunks, _endpoint={**endpoint(tmp_path), **changes}, _context="")


def test_each_request_of_a_batch_keeps_its_own_sentence_and_clock(tmp_path, monkeypatch, announced):
    """Three requests; the first and the last each lose one, and the same words come back in both."""
    answers = {10.0: reply(GOOD, ("最后那句在外面", 14.0, 15.0)), 8.0: reply(GOOD), 9.0: reply(GOOD, ("最后那句在外面", NAN, 40.0),
                                                                                          ("我们再见", 2.7, 8.9))}
    asked = service(monkeypatch, lambda seconds: answers[seconds])
    rows = transcribe(tmp_path, pieces((0, 10), (10, 18), (18, 27)))
    assert sorted(asked) == [8.0, 9.0, 10.0]
    assert [(row["text"], row["start"]) for row in rows] == [(GOOD[0], 1.0), (GOOD[0], 11.0), (GOOD[0], 19.0), ("我们再见", 20.7)]
    (first, last), = announced
    assert (first["text"], first["reason"], first["request"], first["sent"]) == ("最后那句在外面", held.OUTSIDE, [0.0, 10.0], [[14.0, 15.0]])
    assert (first["start"], first["end"], first["exact"]) == (2.6, 10.0, held.BETWEEN)
    assert (last["text"], last["reason"], last["request"], last["sent"]) == ("最后那句在外面", held.NO_ROOM, [18.0, 27.0], [["NaN", 40.0]])
    assert 19.0 <= last["start"] < last["end"] <= 27.0 and last["exact"] == held.AROUND
    assert (last["before"], last["after"], last["position"], last["count"]) == (GOOD[0], "我们再见", 2, 3)
    assert first["id"] != last["id"], "the same words of two requests are two sentences"
    assert json.dumps(announced[0], allow_nan=False), "what was sent can be stored even when it was NaN"


def test_a_paid_reply_read_again_gives_the_same_sentences_without_asking(tmp_path, monkeypatch, announced):
    asked = service(monkeypatch, lambda seconds: reply(GOOD, ("最后那句在外面", 14.0, 15.0)))
    first = transcribe(tmp_path, pieces((0, 10)))
    again = transcribe(tmp_path, pieces((0, 10)))
    assert asked == [10.0]
    assert [row["text"] for row in first] == [row["text"] for row in again] == [GOOD[0]]
    assert announced[0] == announced[1] and announced[0][0]["text"] == "最后那句在外面"


def test_a_request_cut_in_two_after_time_outs_keeps_the_ranges_of_its_halves(tmp_path, monkeypatch, announced):
    formats = []
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *_args, **_kwargs: None)

    def post(url, json, **kwargs):
        formats.append(json["input_audio"]["format"])
        if len(formats) <= 2:
            raise requests.ReadTimeout("read timed out")
        return SimpleNamespace(status_code=200, json=lambda: reply(GOOD, ("那句在外面", 200.0 + len(formats), 230.0)))
    monkeypatch.setattr(requests, "post", post)
    rows = asr._transcribe_qwen_api("absent.wav", [dict(start=45, end=345, audio=(np.zeros(300 * 16000, np.float32), 16000))],
                                    _context="", _endpoint=dict(protocol="openrouter_verbose_json", model="microsoft/mai-transcribe-2.5",
                                                                provider="openrouter_word", api_key="synthetic", audit_root=str(tmp_path),
                                                                url="https://openrouter.ai/api/v1/audio/transcriptions"))
    assert [row["start"] for row in rows] == [46.0, 196.0]
    assert [row["request"] for row in announced[0]] == [[45.0, 195.0], [195.0, 345.0]]
    assert [row["start"] for row in announced[0]] == [47.6, 197.6]


def test_nothing_placeable_stops_with_the_words_and_the_reason(tmp_path, monkeypatch, announced):
    service(monkeypatch, lambda seconds: reply(("最后那句在外面", 14.0, 15.0), ("还有这一句", 16.0, 17.0)))
    with pytest.raises(RuntimeError, match="没有一句能放进字幕（共 2 句）.*最后那句在外面.*没有替它们编造时间"):
        transcribe(tmp_path, pieces((0, 10)))
    assert [row["text"] for row in announced[0]] == ["最后那句在外面", "还有这一句"]


@pytest.mark.parametrize("text", ["วันนี้อากาศดีมาก", "الطقس جميل اليوم", "आज मौसम बहुत अच्छा है"])
def test_a_whole_answer_in_a_script_without_captions_is_listed(tmp_path, monkeypatch, announced, text):
    """A reply that is only text: it used to become an empty piece without a word."""
    service(monkeypatch, lambda seconds: reply(GOOD) if seconds == 8.0 else dict(text=text))
    rows = transcribe(tmp_path, pieces((0, 8), (8, 18)))
    assert [row["text"] for row in rows] == [GOOD[0]]
    row, = announced[0]
    assert (row["text"], row["reason"], row["start"], row["end"]) == (text, held.UNSUPPORTED, 8.0, 18.0)


def test_an_answer_that_is_a_bare_text_is_listed_also_when_it_came_at_the_second_try(tmp_path, monkeypatch, announced):
    """The chat form of a service gives no list of sentences at all, only a string."""
    asked = []

    def heard(audio, *_args, **_kwargs):
        seconds = len(audio) // 16000
        asked.append(seconds)
        if seconds == 9 and asked.count(9) == 1:
            raise RuntimeError("HTTP 500")
        return {7: "今天天气很好", 8: "วันนี้อากาศดีมาก", 9: "الطقس جميل اليوم"}[seconds]
    monkeypatch.setattr(asr, "call_qwen_asr_api", heard)
    rows = transcribe(tmp_path, pieces((0, 7), (7, 15), (15, 24)))
    assert [row["text"] for row in rows] == ["今天天气很好"] and asked.count(9) == 2
    assert [(row["text"], row["reason"], row["start"], row["end"]) for row in announced[0]] == [
        ("วันนี้อากาศดีมาก", held.UNSUPPORTED, 7.0, 15.0), ("الطقس جميل اليوم", held.UNSUPPORTED, 15.0, 24.0)]


def test_a_piece_that_never_came_does_not_silence_the_sentences_of_the_others(tmp_path, monkeypatch, announced):
    """The long pieces of MAI: one is refused also after it was cut, and the run stops as unfinished."""
    real = reply(GOOD, ("那句在外面", 400.0, 410.0))

    def heard(audio, *_args, **_kwargs):
        if len(audio) == 100 * 16000:
            raise asr._MaiTransient("HTTP 504")
        return dict(text=real["text"], segments=copy.deepcopy(real["segments"]), words=[])
    monkeypatch.setattr(asr, "call_qwen_asr_api", heard)
    with pytest.raises(RuntimeError, match="分片 2/2 拆分后仍失败"):
        transcribe(tmp_path, pieces((0, 60), (60, 160)), protocol="openrouter_verbose_json", provider="openrouter_word",
                   model="microsoft/mai-transcribe-2.5", url="https://openrouter.ai/api/v1/audio/transcriptions")
    assert [(row["text"], row["request"]) for row in announced[0]] == [("那句在外面", [0.0, 60.0])]


def test_a_whole_file_sent_through_the_storage_lists_its_sentences_with_the_times_of_the_service(tmp_path, monkeypatch):
    from tests.test_round40_oss_filetrans import FakeFiletransRequests, FakeStorage, _run_filetrans
    sentences = [dict(sentence_id=0, begin_time=500, end_time=2000, text="今天天气真的很好", speaker_id=0),
                 dict(sentence_id=1, begin_time=5000, end_time=3000, text="这句的时间是倒的", speaker_id=1),
                 dict(sentence_id=2, begin_time=2100, end_time=7900, text="我们明天再说", speaker_id=0),
                 dict(sentence_id=3, begin_time=90000, end_time=91000, text="那句在外面", speaker_id=1)]
    media = tmp_path / "a.mp4"
    media.write_bytes(b"\0" * 32)
    answer = dict(transcripts=[dict(channel_id=0, text="，".join(row["text"] for row in sentences), sentences=sentences)])
    with held.collecting() as ledger:
        rows = _run_filetrans(monkeypatch, media, FakeFiletransRequests(result_payload=answer), FakeStorage())
    assert [row["text"] for row in rows] == ["今天天气真的很好", "我们明天再说"]
    lost = {row["text"]: (row["reason"], row["sent"], row["start"], row["end"]) for row in ledger.rows()}
    assert lost == {"这句的时间是倒的": (held.NO_ROOM, [[5.0, 3.0]], .5, 7.9), "那句在外面": (held.OUTSIDE, [[90.0, 91.0]], 2.1, 8.0)}
    assert {row["provider"] for row in ledger.rows()} == {"qwen_filetrans"}


def test_two_sentences_that_share_one_place_keep_the_times_of_both(tmp_path, monkeypatch, announced):
    service(monkeypatch, lambda _seconds: reply(("今天天气真的很好", .5, 2.0), ("这句的时间是倒的", 5.0, 3.0), ("这句也是倒的", 6.0, 4.0),
                                                ("我们明天再说", 2.1, 7.9)))
    assert [row["text"] for row in transcribe(tmp_path, pieces((0, 8)))] == ["今天天气真的很好", "我们明天再说"]
    row, = announced[0]
    assert held.content(row["text"]) == "这句的时间是倒的这句也是倒的" and row["sent"] == [[5.0, 3.0], [6.0, 4.0]]


def test_a_reply_whose_only_sentence_is_held_is_not_read_a_second_time_from_its_words(tmp_path, monkeypatch, announced):
    words = [dict(word=letter, start=2 + index * .2, end=2.2 + index * .2) for index, letter in enumerate("那句在外面")]
    service(monkeypatch, lambda seconds: reply(GOOD) if seconds == 8.0 else {**reply(("那句在外面", 43.0, 44.5)), "words": words})
    assert [row["text"] for row in transcribe(tmp_path, pieces((0, 8), (8, 18)))] == [GOOD[0]]
    row, = announced[0]
    assert (row["reason"], row["start"], row["end"], row["exact"]) == (held.OUTSIDE, 10.0, 11.0, held.MEASURED)
    assert row["sent"] == [[43.0, 44.5]], "both times are kept; a person decides"


def test_the_part_another_person_says_after_the_end_of_the_audio_is_listed():
    ledger = held.Ledger()
    words = [dict(word=letter, start=8 + index * .2, end=8.2 + index * .2, speaker="A") for index, letter in enumerate("今天天气很好")]
    words += [dict(word=letter, start=10.4 + index * .2, end=10.6 + index * .2, speaker="B") for index, letter in enumerate("我们出去玩")]
    rows = asr._api_transcription_rows(dict(text="", words=words, segments=[dict(start=8.0, end=11.6, text="今天天气很好我们出去玩")]),
                                       dict(start=100.0, end=110.0), ledger)
    row, = ledger.rows()
    assert [item["text"] for item in rows] == ["今天天气很好"] and (row["text"], row["reason"]) == ("我们出去玩", held.OUTSIDE)
    assert row["sent"] == [[10.4, 11.4]] and row["speaker"] == "B"
    assert (row["start"], row["end"], row["exact"]) == (108.0, 110.0, held.AROUND)       # no room behind the first person's words


def test_mosi_requests_run_side_by_side_and_each_names_its_own_range(tmp_path, monkeypatch, announced):
    from tests.test_mosi_parallel_requests import small_requests
    from tests.test_mosi_segment_timing import SEGMENTS, Mosi, run
    rows, _ = run(tmp_path, Mosi(SEGMENTS), monkeypatch=monkeypatch)
    assert [row["text"] for row in rows] == ["one", "two"]
    lost = {row["text"]: row for row in announced[0]}
    assert {text: row["reason"] for text, row in lost.items()} == dict(three=held.OUTSIDE, four=held.NO_TIME, five=held.NO_TIME)
    assert lost["three"]["sent"] == [[3.0, 3.5]] and lost["four"]["sent"] == [[1.6, 1.1]] and lost["five"]["sent"] == [[None, 1.9]]
    assert lost["four"]["speaker"] == "S02" and lost["four"]["provider"] == "mosi_moss_pro"
    small_requests(monkeypatch)
    audio = np.random.default_rng(5).standard_normal(int(16000 * 2.4)).astype(np.float32) * 0.1
    run(tmp_path / "two", Mosi(lambda seconds: [dict(speaker="S01", text="good", start=.1, end=.6),
                                                dict(speaker="S01", text="far away", start=50, end=51)]), audio, monkeypatch)
    first, second = announced[1]
    assert first["text"] == second["text"] == "far away" and first["id"] != second["id"]
    assert first["request"][0] == 0.0 and first["request"][1] == second["request"][0] and second["request"][1] == 2.4


def test_a_run_that_stops_still_hands_over_what_it_had_collected(tmp_path, monkeypatch, announced):
    """One MOSI answer lies wholly outside its audio, which stops the run; one refused key stops the other kind."""
    from tests.test_mosi_parallel_requests import small_requests
    from tests.test_mosi_segment_timing import Mosi, run
    from twobyteasr.providers.qwen31_asr import ASRProtocolError
    small_requests(monkeypatch)
    audio = np.random.default_rng(5).standard_normal(int(16000 * 2.4)).astype(np.float32) * 0.1
    answers = [[dict(speaker="S01", text="good", start=.1, end=.6), dict(speaker="S01", text="far away", start=50, end=51)],
               [dict(speaker="S01", text="nothing here", start=70, end=71), dict(speaker="S01", text="nor here", start=72, end=73)]]
    with pytest.raises(ASRProtocolError, match="没有落在这段音频里"):
        run(tmp_path / "mosi", Mosi(lambda _seconds: answers.pop()), audio, monkeypatch)
    assert len(announced) == 1 and sorted(row["text"] for row in announced[0])[-2:] == ["nor here", "nothing here"]

    from twobyteasr.recognition.asr_request_budget import AccountRefused
    real, asked = asr.call_qwen_asr_api, []

    def refused(audio, *args, **kwargs):
        asked.append(len(audio))
        if len(audio) < 9 * 16000:
            while not any(row["text"] == "最后那句在外面" for row in collected()):
                pass                                       # the other request is read first
            raise AccountRefused("balance", "余额不足")
        return real(audio, *args, **kwargs)
    ledgers, ledger = [], held.Ledger
    monkeypatch.setattr(held, "Ledger", lambda **source: ledgers.append(ledger(**source)) or ledgers[-1])

    def collected():
        return [row for one in ledgers for row in one.rows()]
    service(monkeypatch, lambda _seconds: reply(GOOD, ("最后那句在外面", 14.0, 15.0)))
    monkeypatch.setattr(asr, "call_qwen_asr_api", refused)
    with pytest.raises(AccountRefused):
        transcribe(tmp_path, pieces((0, 10), (10, 18)))
    assert len(announced) == 2 and [row["text"] for row in announced[1]] == ["最后那句在外面"]


def test_pieces_and_whole_files_of_the_other_services_name_theirs_also_when_one_piece_fails(tmp_path, monkeypatch, announced):
    """Pieces answered one by one, a failed one and its later repetition, and a file the service reads as a whole."""
    from tests.test_native_asr_backends import FILETRANS, Response, Storage
    from twobyteasr.providers import cloud_asr_jobs as jobs
    from twobyteasr.providers.spark_asr import MODEL, URL
    where = dict(model=MODEL, provider="spark_asr_v2", protocol="spark_wss", url=URL, api_key="synthetic", speaker_source="single")
    heard = []

    def piece(audio, *_args, **_kwargs):
        heard.append(len(audio))
        if len(heard) == 2:
            raise RuntimeError("网络断开")
        return dict(text="", segments=[dict(start=.1, end=.9, text="听到的话"), dict(start=88.0, end=89.0, text="这句在外面")])
    audio = np.ones(121 * 16000, np.float32) * .1
    with pytest.raises(RuntimeError, match="网络断开"):
        jobs.transcribe_chunks(audio, where, tmp_path / "pieces", caller=piece)
    rows = jobs.transcribe_chunks(audio, where, tmp_path / "pieces", caller=piece)
    assert len(rows) == 3 and [len(sentences) for sentences in announced] == [1, 3], "what came before the failure is not lost"
    assert [row["request"][0] for row in announced[1]] == [0.0, 55.0, 110.0] and {row["text"] for row in announced[1]} == {"这句在外面"}

    from twobyteasr.providers import qwen31_asr
    late = [dict(sentence_id=number, begin_time=start, end_time=end, sentence_end=True, words=[], text=text)
            for number, (start, end, text) in enumerate([(100, 900, "听到的话"), (88000, 89000, "这句在外面")])]
    flash = dict(model=qwen31_asr.FLASH, provider="qwen31_flash", protocol="dashscope_sse", url="synthetic", api_key="synthetic")

    def live(audio, _endpoint, **_kwargs):
        whole = qwen31_asr.SentenceRevisions(True)
        whole.consume(dict(output=dict(sentences=late if len(audio) < 480000 else late[:1])))
        return whole.result(len(audio) / 16000)
    with pytest.raises(jobs.ASRProtocolError, match="越出本请求范围"):
        jobs.transcribe_chunks(np.ones(297 * 16000, np.float32) * .1, flash, tmp_path / "live", caller=live)
    row, = announced[2]
    assert (row["text"], row["reason"], row["sent"], row["request"]) == ("这句在外面", held.OUTSIDE, [[88.0, 89.0]], [295.0, 297.0])
    assert (row["start"], row["end"]) == (295.9, 297.0), "on the clock of the recording, not of its last piece"

    class Client:
        sentences = [dict(begin_time=100, end_time=900, text="听到的话")]

        def post(self, *_args, **_kwargs):
            return Response(dict(output=dict(task_id="synthetic")))

        def get(self, url, **_kwargs):
            if "/tasks/" in url:
                return Response(dict(output=dict(task_status="SUCCEEDED", results=[dict(
                    subtask_status="SUCCEEDED", transcription_url="https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/r")])))
            return Response(dict(transcripts=[dict(text="听到的话这句只在全文里", sentences=self.sentences)]))
    from twobyteasr.glossary import glossary_skill
    monkeypatch.setattr(glossary_skill, "is_safe_web_url", lambda _url: (True, ""))      # it looks the name up on the internet
    file = dict(model=FILETRANS, protocol="dashscope_filetrans", provider="qwen31_filetrans", api_key="synthetic",
                url="https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription")
    rows = jobs.filetrans(np.zeros(32000), file, tmp_path / "file", Storage(), client=Client(), sleep=lambda _seconds: None)
    assert [row["text"] for row in rows] == ["听到的话"]
    row, = announced[3]
    assert (row["text"], row["reason"], row["request"]) == ("这句只在全文里", held.ONLY_IN_FULL_TEXT, [0.0, 2.0])

    # An impossible sentence time makes the whole paid result unusable; the report says which sentence it was.
    impossible = [(88000, 89000, held.OUTSIDE, [88.0, 89.0]), (900, 300, held.NO_TIME, [.9, .3]), (None, 1500, held.NO_TIME, [None, 1.5])]
    for number, (start, end, reason, sent) in enumerate(impossible):
        client = Client()
        client.sentences = [*Client.sentences, dict(begin_time=start, end_time=end, text="这句坏了")]
        for _ in range(2):                                              # fetched anew, and read again by its task number
            with pytest.raises(jobs.ASRProtocolError):
                jobs.filetrans(np.zeros(32000), file, tmp_path / f"file{number}", Storage(), client=client, sleep=lambda _seconds: None)
        first, again = announced[-2:]
        row, = first
        assert first == again and (row["text"], row["reason"], row["sent"]) == ("这句坏了", reason, [sent])
        assert (row["start"], row["end"], row["exact"]) == (.9, 2.0, held.BETWEEN)
        next((tmp_path / f"file{number}").rglob("task.json")).unlink()     # only the downloaded result is left
        with pytest.raises(jobs.ASRProtocolError):
            jobs.filetrans(np.zeros(32000), file, tmp_path / f"file{number}", Storage(), client=None)
        assert announced[-3:] == [first] * 3


def test_the_two_channels_of_one_file_are_not_mistaken_for_missing_words():
    """Each channel has its own full text; the sentences are sorted by time."""
    channels = [[("你好", 1.0, 1.6), ("我先说", 5.0, 5.8)], [("喂听得到吗", 2.0, 3.0), ("那我说了", 7.0, 8.0)]]
    payload = dict(transcripts=[dict(channel_id=index, text="".join(text for text, *_ in sentences), sentences=[
        dict(begin_time=round(start * 1000), end_time=round(end * 1000), text=text, sentence_id=number)
        for number, (text, start, end) in enumerate(sentences)]) for index, sentences in enumerate(channels)])
    ledger = held.Ledger()
    rows = asr._api_transcription_rows(asr._filetrans_task_rows(payload, 20.0), dict(start=0.0, end=20.0), ledger)
    assert sorted(row["text"] for row in rows) == sorted(text for channel in channels for text, *_ in channel)
    assert ledger.rows() == []


@pytest.mark.parametrize("full, sentences", [
    ("一共十二个人", ["一共12个人"]), ("他昨天来了", ["她昨天来了"]), ("Hello, world!", ["hello world"]), ("對,是這樣", ["對", "是這樣"]),
    ("カフェに行く", ["ｶﾌｪに行く"]), ("", ["只有逐句结果"])])
def test_another_spelling_is_no_missing_sentence(full, sentences):
    assert held.missing_from_sentences(full, sentences) == []


def test_a_word_said_again_and_again_is_followed_in_order():
    sentences = ["对", "对", "你说得对", "对"]
    assert held.missing_from_sentences("对对你说得对对", sentences) == []
    part, = held.missing_from_sentences("对对你说得对后来他走了对", sentences)
    assert (part["text"], part["after"], part["instead_of"]) == ("后来他走了", 2, [])


# --- listening again, joined pieces, checkpoints ------------------------------

def owner():
    return SimpleNamespace(media_identity=dict(fingerprint="media"), asr_endpoint_snapshot=dict(model="model"), requested_language="zh",
                           asr_settings_snapshot={})


@pytest.mark.parametrize("backend", ["firered", "api"])
def test_a_gap_heard_again_reports_on_the_clock_of_the_recording_also_from_its_cache(backend, tmp_path, monkeypatch):
    from twobyteasr.recognition.speech_coverage import transcribe_recovery_window
    asked, answer = [], reply(("补到的话", .2, .9), ("这句在外面", 3.0, 3.5))

    def recognize(backend, path, regions, audio, seconds):
        asked.append(len(audio))
        ledger = held.Ledger(provider="synthetic")
        rows = asr._api_transcription_rows(answer, dict(start=0., end=seconds), ledger)
        held.deliver(ledger.rows())
        return rows
    monkeypatch.setattr(asr, "call_qwen_asr_api", lambda audio, *_args, **_kwargs: (asked.append(len(audio)), copy.deepcopy(answer))[1])
    mai = dict(protocol="openrouter_verbose_json", provider="openrouter_word", model="microsoft/mai-transcribe-2.5")
    person = owner()
    if backend == "api":
        person.speaker_source = "auto"
        person.asr_endpoint_snapshot = mai                     # asks the service itself, without the primary recognizer
    legacy = SimpleNamespace(transcribe_primary_reference=recognize, build_qwen_asr_context=lambda _: "", record_run_event=lambda *a, **k: None)
    samples, seen = np.zeros(160000, np.float32), []
    for _ in range(2):
        with held.collecting() as outer:
            rows = transcribe_recovery_window(backend, "video", samples, 4, 6, dict(cache_dir=str(tmp_path)), person, legacy)
        seen.append(([row["start"] for row in rows], outer.rows()))
    assert asked == [32000], "the second time comes from the cache"
    assert seen[0] == seen[1] and seen[0][0] == [4.2]
    row, = seen[0][1]
    assert (row["text"], row["request"], row["start"], row["end"], row["sent"]) == ("这句在外面", [4.0, 6.0], 4.9, 6.0, [[3.0, 3.5]])


def none_has_a_place(backend, path, regions, audio, seconds):
    ledger = held.Ledger(provider="synthetic")
    asr._api_transcription_rows(reply(("这句在外面", 93.0, 93.5)), dict(start=regions[0]["start"], end=regions[0]["end"]), ledger)
    held.deliver(ledger.rows())
    raise asr.NoRecognizedTextError("没有可用文字")


@pytest.mark.parametrize("ending", ["nothing_usable", "said_so_itself", "broke_off"])
def test_a_failed_online_run_carries_the_sentences_its_process_had_sent(ending, tmp_path, monkeypatch):
    """The process that asks the service reports them while it runs; whichever way it ends, its error has them."""
    from tests.test_no_cuda_cloud_asr import mosi_endpoint
    from twobyteasr.providers import asr_api_process, cloud_api_worker
    from twobyteasr.recognition.streaming_input import LiveInput
    ledger = held.Ledger(provider="synthetic")
    row = ledger.hold("这句在外面", held.OUTSIDE, 0, 1, request=(0, 1), sent=[[12, 13]])

    def process(*args, event_handler, **kwargs):
        event_handler(dict(kind=held.EVENT, payload=dict(sentences=[copy.deepcopy(row)])))
        if ending == "nothing_usable":
            return dict(results=[])
        raise RuntimeError("在线识别没有完成：服务商拒绝了请求或连接出错，原因见下方。\nPRIMARY_API worker failed (exit 1):\n"
                           + (held.explain([row]) if ending == "said_so_itself" else "第 2 段超时"))
    monkeypatch.setattr(asr, "_run_isolated_asr_worker", process)
    monkeypatch.setattr(asr, "build_qwen_asr_context", lambda _: "")
    monkeypatch.setattr(cloud_api_worker, "cloud_worker_command", lambda root: ["worker"])
    context = RuntimeContext(requested_language="zh", asr_endpoint_snapshot=mosi_endpoint(), asr_settings_snapshot=dict(models={}))
    audio = [dict(audio=(np.zeros(16000, np.float32), 16000), start=0., end=1.)]
    with activate_runtime_context(context), pytest.raises(RuntimeError) as failure:
        held.primary(asr_api_process.transcribe)("a.wav", audio, publish_primary=True)
    assert held.of_failure(failure.value) == [row] and context.review_items == []
    assert ("拒绝了请求" in str(failure.value)) == (ending == "broke_off")
    assert ("这句在外面" in str(failure.value)) == (ending != "broke_off")

    live = LiveInput.__new__(LiveInput)                       # MOSI hears a long recording while it is still being read
    live.context, live.legacy, live.media, live.held = context, core, "a.wav", []
    live.producer = SimpleNamespace(error=None, total=1, spec=None)
    real = asr_api_process.transcribe
    monkeypatch.setattr(asr_api_process, "transcribe", lambda media, chunks, prepared_source=None, **kw: real(media, audio, **kw))
    with activate_runtime_context(context), pytest.raises(RuntimeError) as failure:
        live._asr()
    assert held.of_failure(failure.value) == [row]


def test_a_second_hearing_that_fails_does_not_take_its_sentences_with_it(tmp_path):
    """The run goes on without this window or this gap, so nothing else would name what came back."""
    from twobyteasr.recognition.speech_coverage import transcribe_recovery_window
    legacy = SimpleNamespace(transcribe_primary_reference=held.primary(none_has_a_place), build_qwen_asr_context=lambda _: "",
                             record_run_event=lambda *a, **k: None, AUDIO_SAMPLE_RATE=16000, add_review_item=lambda *a, **k: None,
                             run_timed_stage=lambda index, total, label, model, runner, **kwargs: runner(),
                             run_cached_stage=lambda stage, context, runner, **kwargs: runner())
    with core.capture_review_items() as items, pytest.raises(asr.NoRecognizedTextError):
        transcribe_recovery_window("firered", "video", np.zeros(160000, np.float32), 4, 6, dict(cache_dir=str(tmp_path)), owner(), legacy)
    row, = held.noted(items)
    assert (row["text"], row["request"], row["sent"]) == ("这句在外面", [4.0, 6.0], [[93.0, 93.5]])

    from tests.test_cloud_gap_fill import payload
    from twobyteasr.recognition import cloud_gap_fill
    data = payload("前面的话", "后面的话")                         # nothing between 2 and 4 s
    with core.capture_review_items() as items, pytest.MonkeyPatch.context() as patch:
        patch.setattr(cloud_gap_fill, "choose_backend", lambda _language: ("firered", "FireRed"))
        cloud_gap_fill.fill_cloud_gaps(legacy, data, media_path="a.mp4", shared_audio=np.zeros(8 * 16000, np.float32),
                                       speech_regions=[dict(start=2.5, end=3.5, speech_verified=True)], audio_seconds=8.0,
                                       cache_context={}, requested_language="zh", stage_total=8, moss_runner=None)
    row, = held.noted(items)
    assert (row["text"], row["request"], row["sent"]) == ("这句在外面", [2.5, 3.5], [[93.0, 93.5]])
    assert [part["text"] for part in data["segments"]] == ["前面的话", "后面的话"]


def test_finished_pieces_remember_theirs_and_a_damaged_store_does_no_harm(tmp_path):
    ledger = held.Ledger()
    row = ledger.hold("这句在外面", held.OUTSIDE, 1, 2, request=(0, 10), sent=[[12, 13]])
    path = tmp_path / "cache" / "held.json"
    held.remember(path, held.moved([row], 0))
    held.remember(path, held.moved([row], 10))
    assert [(item["start"], item["request"]) for item in held.remember(path, ())] == [(1.0, [0.0, 10.0]), (11.0, [10.0, 20.0])]
    path.write_text('{"broken"', "utf-8")
    assert held.remember(path, ()) == []


def test_the_task_notes_each_sentence_once_and_a_new_project_gets_them(announced):
    context = RuntimeContext(requested_language="zh")
    ledger = held.Ledger(provider="synthetic")
    ledger.hold("这句在外面", held.OUTSIDE, 1, 2, request=(0, 10), sent=[[12, 13]])
    ledger.hold("谢谢观看", held.NO_VOICE, 5, 6, exact=held.MEASURED, sent=[[5, 6]])
    with activate_runtime_context(context):
        held.deliver(ledger.rows())
        held.deliver(ledger.rows())                      # a replayed stage notes them again
        state = held.project_state(context, 30.0)[held.KEY]
    items = [item for item in context.review_items if item["category"] == held.CATEGORY]
    assert {item["severity"] for item in items if item["text"] == "谢谢观看"} == {"info"}
    assert {item["severity"] for item in items if item["text"] == "这句在外面"} == {"review"}
    run, = state["runs"]
    assert [row["text"] for row in run["sentences"]] == ["这句在外面", "谢谢观看"] and state["decisions"] == {}
    assert (run["duration"], run["input_offset_ms"]) == (30.0, 0)
    assert held.project_state(RuntimeContext(), 30.0) == {}, "a run without any adds nothing to the project"


def test_the_report_of_a_failed_task_names_every_sentence_with_its_reason_and_range():
    ledger = held.Ledger()
    ledger.hold("第一句", held.OUTSIDE, 3601.5, 3605, request=(3600, 3612), sent=[[43.0, 44.5]], position=1)
    ledger.hold("第二句", held.NO_TIME, 3601.5, 3605, request=(3600, 3612), sent=[[None, "NaN"]], position=2)
    ledger.hold("第三句", held.ONLY_IN_FULL_TEXT, 3605, 3612, position=3)
    lines = held.report_lines(held.review_items(ledger.rows()))
    assert "3 句" in lines[1] and len(lines) == 5
    assert "01:00:01.500 – 01:00:05.000 之间：「第一句」" in lines[2] and "43.0 到 44.5" in lines[2] and "01:00:00.000 – 01:00:12.000" in lines[2]
    assert "没有给 到 NaN" in lines[3] and "是" not in lines[4].partition("」。")[2].replace(held.REASONS[held.ONLY_IN_FULL_TEXT], "")
    assert held.report_lines([]) == held.report_lines(None) == []


def test_a_collected_sentence_is_delivered_once_and_also_when_the_run_stops():
    ledger = held.Ledger()
    row = ledger.hold("这句在外面", held.OUTSIDE, 1, 2)

    @held.primary
    def transcribe():
        held.deliver([row])
        raise core.NoRecognizedTextError("没有识别到文字") if hasattr(core, "NoRecognizedTextError") else asr.NoRecognizedTextError("没有")
    with held.collecting() as outer, pytest.raises(asr.NoRecognizedTextError, match="这句在外面"):
        transcribe()
    assert [item["text"] for item in outer.rows()] == ["这句在外面"]
    # Nothing around it: another model may still take over, so its error carries them and no list is written.
    with core.capture_review_items() as items, pytest.raises(asr.NoRecognizedTextError) as failure:
        transcribe()
    assert items == [] and held.of_failure(failure.value) == [row]
    try:
        try:
            raise failure.value
        except RuntimeError as exc:
            raise ValueError("识别失败") from exc
    except ValueError as wrapped:
        assert held.of_failure(wrapped) == [row] and held.of_failure(ValueError("别的")) == []


# --- local engines ------------------------------------------------------------

def test_the_local_moss_window_keeps_what_its_worker_had_to_leave_out():
    """The worker's own output is stored beside the rows it could use; a line that listening again found is not held."""
    chunk = dict(offset=60.0, duration=20.0, segments=[dict(start=1.0, end=2.0, text="第一句", speaker="S01"),
                                                       dict(start=6.0, end=7.0, text="后来听到了", speaker="S01")],
                 raw_text="[1.0][S01]第一句[2.0] [31.0][S02]这句在外面[32.0] [9.0][S01]倒着的时间[8.0] [40.0][S01]后来听到了[41.0]")
    rows = held.from_native_windows([chunk])
    assert {row["text"]: (row["reason"], row["sent"], row["speaker"]) for row in rows} == {
        "这句在外面": (held.OUTSIDE, [[31.0, 32.0]], "S02"), "倒着的时间": (held.NO_TIME, [[9.0, 8.0]], "S01")}
    assert all(row["request"] == [60.0, 80.0] and 60 <= row["start"] < row["end"] <= 80 for row in rows)
    assert held.from_native_windows([dict(offset=0, duration=20, raw_text="", segments=[])]) == held.from_native_windows(None) == []


def test_a_line_where_no_voice_was_found_is_listed_and_a_noise_label_is_not():
    context = RuntimeContext(requested_language="zh")
    payload = dict(segments=[dict(start=1.0, end=2.0, text="今天天气很好", speaker="S00", confidence=.9),
                             dict(start=8.0, end=9.0, text="谢谢观看", speaker="S00", confidence=.9),
                             dict(start=3.0, end=3.8, text="听不太清楚", speaker="S00", confidence=.1),
                             dict(start=2.2, end=2.8, text="สวัสดีครับ", speaker="S00", confidence=.9),
                             dict(start=11.0, end=12.0, text="[音乐]", speaker="S00", confidence=.9)])
    with activate_runtime_context(context):
        segments = pipeline.build_moss_host_primary_segments(payload, [], [dict(start=.5, end=4.0)], 20.0, core)
    assert [segment.text for segment in segments] == ["今天天气很好"]
    rows = held.noted(context.review_items)
    assert [(row["text"], row["reason"], row["start"], row["exact"]) for row in rows] == [
        ("สวัสดีครับ", held.UNSUPPORTED, 2.2, held.MEASURED),
        ("听不太清楚", held.LOW_CONFIDENCE, 3.0, held.MEASURED), ("谢谢观看", held.NO_VOICE, 8.0, held.MEASURED)]


@pytest.mark.parametrize("packaged", [False, True])
@pytest.mark.parametrize("engine", ["whisper_turbo", "sensevoice"])
def test_a_model_on_this_computer_lists_words_in_a_script_without_captions(engine, packaged, tmp_path, monkeypatch):
    """In the packaged app the model runs in a process of its own, and what it left out has to come back from there."""
    import contextlib
    import sys
    import sensevoice_worker
    heard = ["今天天气很好", "สวัสดีครับ"]

    class Whisper:
        generation_config = SimpleNamespace(lang_to_id={})
        asked = 0

        def __call__(self, *_args, **_kwargs):
            return SimpleNamespace(input_features=SimpleNamespace(to=lambda **_kwargs: None), attention_mask=None)

        def generate(self, **_kwargs):
            Whisper.asked += 1
            return [heard[Whisper.asked - 1]]

        batch_decode = staticmethod(lambda texts, **_kwargs: texts)
        eval = lambda self: None
        to = lambda self, *_args: self
    loaded = SimpleNamespace(from_pretrained=lambda *_args, **_kwargs: Whisper())
    sound = np.sin(np.arange(70 * 16000) * .1).astype(np.float32)
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(AutoProcessor=loaded, AutoModelForSpeechSeq2Seq=loaded))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        device=lambda _name: SimpleNamespace(type="cpu"), float32=None, inference_mode=contextlib.nullcontext,
        cuda=SimpleNamespace(is_available=lambda: False)))
    monkeypatch.setattr(asr, "decode_audio_to_array", lambda _path: sound)
    monkeypatch.setattr("twobyteasr.model_integrity.verify_model_files", lambda *_args, **_kwargs: None)
    for name in ("resolve_whisper_local_source", "resolve_funasr_local_source"):
        monkeypatch.setattr(asr, name, lambda *_args: str(tmp_path))
    monkeypatch.setattr(asr, "_cuda_runtime_ready", lambda: False)
    monkeypatch.setattr(asr, "_main_worker_python", lambda: sys.executable)
    monkeypatch.setattr(asr, "_load_funasr_model", lambda _key: (None, "cpu"))
    texts = iter(heard)
    monkeypatch.setattr(asr, "_funasr_generate", lambda *_args: [dict(text=next(texts))])

    def process(command, output, **_kwargs):
        if engine == "sensevoice":
            return dict(results=[dict(text=text) for text in heard])
        with pytest.MonkeyPatch.context() as inside:
            inside.setattr(sys, "frozen", False, raising=False)
            inside.setattr(sys, "argv", command[4:])
            token = held._COLLECTING.set(None)                     # another process knows nothing of this one's list
            try:
                sensevoice_worker.main()
            finally:
                held._COLLECTING.reset(token)
        return json.loads(Path(output).read_text("utf8"))
    monkeypatch.setattr(asr, "_run_isolated_asr_worker", process)
    monkeypatch.setattr(sys, "frozen", packaged, raising=False)
    regions = [dict(start=1.0, end=4.0), dict(start=60.0, end=64.0)]
    context = RuntimeContext(requested_language="zh")
    read = asr.transcribe_whisper_reference if engine == "whisper_turbo" else lambda *args: asr.transcribe_funasr_reference(engine, *args)
    with activate_runtime_context(context):
        rows = held.primary(read)("a.wav", regions, sound)
        assert [row["text"] for row in rows] == heard[:1]
        row, = held.noted(context.review_items)
        assert (row["text"], row["reason"]) == (heard[1], held.UNSUPPORTED) and 50 < row["start"] < 60.5 < 63.5 < row["end"]


def test_the_two_models_that_always_have_their_own_process_list_theirs_too(tmp_path, monkeypatch):
    import hashlib
    import io
    import sys
    heard = {1: "今天天气很好", 2: "الطقس جميل اليوم"}
    audio = np.sin(np.arange(20 * 16000) * .1).astype(np.float32)
    parts = [dict(start=start, end=end, audio=(audio[start * 16000:end * 16000], 16000)) for start, end in ((0, 8), (8, 20))]
    monkeypatch.setattr(asr, "_main_worker_python", lambda: sys.executable)
    monkeypatch.setattr(asr, "SCRIPT_DIR", str(Path(asr.__file__).resolve().parents[2]))

    def qwen(command, *_args, **_kwargs):
        manifest = json.loads(Path(command[command.index("--manifest") + 1]).read_text("utf8"))
        return dict(policy=manifest["policy"], results=[
            dict({key: job[key] for key in ("segment_id", "samples", "pcm_sha256", "start", "end")}, text=heard[job["segment_id"]],
                 context_sha256=hashlib.sha256(job["context"].encode()).hexdigest()) for job in manifest["jobs"]])
    monkeypatch.setattr(asr, "_run_isolated_asr_worker", qwen)

    def firered(command, **_kwargs):
        jobs = json.loads(Path(command[command.index("--manifest") + 1]).read_text("utf8"))["jobs"]
        Path(command[command.index("--output") + 1]).write_text(json.dumps(dict(
            results=[dict(segment_id=job["segment_id"], text=heard[job["segment_id"]]) for job in jobs])), "utf8")
        return SimpleNamespace(pid=1, returncode=0, stdout=io.StringIO(""), poll=lambda: 0)
    monkeypatch.setattr(asr, "popen_hidden_subprocess", firered)
    monkeypatch.setattr("twobyteasr.system.runtime_registry.resolve_runtime_python", lambda _role: sys.executable)
    monkeypatch.setattr("twobyteasr.runtime_paths.resolve_model_dir", lambda *_args, **_kwargs: tmp_path)
    for name, read in (("qwen_local", lambda: asr._transcribe_qwen_worker(audio, parts, "model", context="", evidence_root=str(tmp_path))),
                       ("firered_llm", lambda: asr._run_firered_llm_worker(parts))):
        with activate_runtime_context(RuntimeContext(requested_language="zh")), held.collecting() as ledger:
            assert [row["text"] for row in read()] == [heard[1]]
        row, = ledger.rows()
        assert (row["text"], row["reason"], row["start"], row["end"], row["provider"]) == (heard[2], held.UNSUPPORTED, 8.0, 20.0, name)


def test_a_late_reader_without_a_list_still_reads_the_same_rows():
    """Every other caller of the reader (tests, tools, a second opinion) keeps its result."""
    result = reply(GOOD, ("后面一句", 5.0, 6.0))
    chunk = dict(start=100.0, end=110.0)
    assert asr._api_transcription_rows(copy.deepcopy(result), chunk) == asr._api_transcription_rows(result, chunk, held.Ledger())
