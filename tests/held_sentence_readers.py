"""The app's own readers behind the interface of ``held_sentence_harness``, one per service.

On a version without a ledger of held sentences the readers answer without
``held``: what such a version loses shows up as lost."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np

from tests.recognizer_replies import ENDPOINTS, http_answer


def _ledger():
    try:
        from twobyteasr.recognition.held_sentences import Ledger
    except ImportError:
        return None
    return Ledger(provider="synthetic", model="synthetic")


def _answer(rows, ledger) -> dict:
    captions = [dict(text=row["text"], start=row["start"], end=row["end"], estimated=row.get("timing_precision") == "request")
                for row in rows if str(row.get("text") or "").strip()]
    return dict(captions=captions, held=ledger.rows() if ledger else [])


def _rows(result, case, ledger):
    from twobyteasr.recognition import asr
    chunk = dict(start=case["start"], end=case["start"] + case["length"])
    return _answer(asr._api_transcription_rows(result, chunk, *([ledger] if ledger else [])), ledger)


def _sentences(case):
    """In the shape ``recognizer_replies`` writes the services' formats from."""
    return [dict(text=row["text"], start=row["start"], end=row["end"], speaker=0,
                 words=[dict(text=word["word"], start=word["start"], end=word["end"]) for word in row["words"]])
            for row in case["reply"]["segments"]]


def _with_full_text(service, body, reply):
    words = [dict(text=word["word"], start=word["start"], end=word["end"], speaker=0, words=[]) for word in reply["extra_words"]]
    if service == "azure":
        body["combinedPhrases"][0]["text"] = reply["text"]
    elif service == "filetrans":
        body["transcripts"][0]["text"] = reply["text"]
    else:
        body["text"] = reply["text"]
        body["words"] += [dict(word=word["text"], start=word["start"], end=word["end"]) if service == "openai"
                          else dict(text=word["text"], startSecond=word["start"], endSecond=word["end"]) for word in words]
    return body


def service_reader(service):
    """The whole way from the HTTP answer to rows of the recording."""
    def read(case):
        import requests
        from twobyteasr.recognition import asr
        shape, endpoint = ENDPOINTS[service]
        body, ledger = _with_full_text(service, shape(_sentences(case)), case["reply"]), _ledger()
        if endpoint is None:
            return _rows(asr._filetrans_task_rows(json.loads(json.dumps(body, ensure_ascii=False)), case["length"]), case, ledger)
        module = SimpleNamespace(**{**vars(requests), "post": lambda *_args, **_kwargs: http_answer(body)})
        audio = np.zeros(int(case["length"] * 16000), dtype=np.float32)
        return _rows(asr.call_qwen_asr_api(audio, "", endpoint={**endpoint, "api_key": "synthetic"}, requests_module=module),
                     case, ledger)
    return read


def mosi(case):
    """MOSI answers with timed sentences only; its reader first leaves out what it cannot time."""
    from twobyteasr.providers import mosi_asr
    payload = dict(text=case["reply"]["text"], segments=[dict(start=row["start"], end=row["end"], text=row["text"], speaker="S01")
                                                         for row in case["reply"]["segments"]])
    ledger = _ledger()
    kept, _repair = mosi_asr.usable_segments(payload, case["length"])
    rows = mosi_asr.result_rows(dict(payload, segments=kept), offset=case["start"], duration=case["length"],
                                **(dict(held=ledger, sent=payload) if ledger else {}))
    return _answer(rows, ledger)


READERS = {**{name: service_reader(name) for name in ENDPOINTS}, "mosi": mosi}
globals().update(READERS)                          # held_sentence_readers:azure on the command line
# Azure and FileTrans write the words inside a sentence, MOSI sends none and refuses an answer that lies wholly outside.
for _name in ("azure", "filetrans"):
    READERS[_name].not_this_format = ("words_no_sentence_has", "words_after_the_audio")
mosi.not_this_format = ("words_no_sentence_has", "words_after_the_audio", "after_the_audio_with_words", "all_after_the_audio")
