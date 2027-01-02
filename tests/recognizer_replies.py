"""One invented recording, written the way each recognition service answers, with one value of the reply broken.

``PEOPLE_SAID`` is what was really said and when. A test sends it through the
app's own reader for a service twice, once whole and once with a single broken
value, and compares the two: only the sentence with the broken value may differ.
Nothing here calls a service or needs a key; replies are real HTTP response
objects, so NaN, 1e999 and repeated keys reach the reader as they would.
"""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import numpy as np

SECONDS = 20.0
CHUNK = {"start": 100.0, "end": 100.0 + SECONDS}     # the request lies inside a longer recording
# The fourth sentence repeats the second one, and one has characters outside the BMP.
PEOPLE_SAID = (
    ("今天天气真的很好", 1.0, 2.6, 0),
    ("谢谢大家", 3.2, 4.0, 1),
    ("𠮷野家在那边", 5.0, 6.2, 0),
    ("谢谢大家", 8.0, 8.8, 0),
    ("我们下次再见", 10.0, 11.2, 1),
)


def said():
    """The sentences with one time per character."""
    sentences = []
    for text, start, end, speaker in PEOPLE_SAID:
        step = (end - start) / len(text)
        words = [dict(text=char, start=round(start + index * step, 3), end=round(start + (index + 1) * step, 3))
                 for index, char in enumerate(text)]
        sentences.append(dict(text=text, start=start, end=end, speaker=speaker, words=words))
    return sentences


def _milliseconds(value):
    return value if value is None or isinstance(value, (bool, str)) or value != value or value in (float("inf"), float("-inf")) \
        else round(value * 1000)


def openai(sentences):
    return dict(text="".join(s["text"] for s in sentences), language="zh", duration=SECONDS,
                segments=[dict(id=i, start=s["start"], end=s["end"], text=s["text"], speaker=s["speaker"])
                          for i, s in enumerate(sentences)],
                words=[dict(word=w["text"], start=w["start"], end=w["end"], speaker=s["speaker"])
                       for s in sentences for w in s["words"]])


def azure(sentences):
    def span(row):
        start, end = row["start"], row["end"]
        length = end if not all(type(value) in (int, float) for value in (start, end)) else end - start
        return dict(offsetMilliseconds=_milliseconds(start), durationMilliseconds=_milliseconds(length))
    return dict(durationMilliseconds=round(SECONDS * 1000), combinedPhrases=[dict(text="".join(s["text"] for s in sentences))],
                phrases=[dict(span(s), text=s["text"], speaker=s["speaker"], words=[dict(span(w), text=w["text"]) for w in s["words"]])
                         for s in sentences])


def vercel(sentences):
    return dict(text="".join(s["text"] for s in sentences),
                segments=[dict(startSecond=s["start"], endSecond=s["end"], text=s["text"]) for s in sentences],
                words=[dict(startSecond=w["start"], endSecond=w["end"], text=w["text"]) for s in sentences for w in s["words"]])


def filetrans(sentences):
    def span(row):
        return dict(begin_time=_milliseconds(row["start"]), end_time=_milliseconds(row["end"]))
    return dict(transcripts=[dict(channel_id=0, text="".join(s["text"] for s in sentences), sentences=[
        dict(span(s), sentence_id=i, text=s["text"], speaker_id=s["speaker"], words=[dict(span(w), text=w["text"]) for w in s["words"]])
        for i, s in enumerate(sentences)])])


ENDPOINTS = {
    "openai": (openai, dict(provider="custom", protocol="openai_transcription", model="synthetic",
                            url="http://127.0.0.1:9/v1/audio/transcriptions")),
    "azure": (azure, dict(provider="azure_mai", protocol="azure_speech_transcribe", model="mai-transcribe-2.5",
                          url="https://synthetic.cognitiveservices.azure.com/speechtotext/transcriptions:transcribe?api-version=2025-10-15")),
    "vercel": (vercel, dict(provider="vercel", protocol="vercel_gateway_transcription", model="microsoft/mai-transcribe-2.5",
                            url="https://synthetic.invalid/v1/ai/transcription-model")),
    "filetrans": (filetrans, None),
}


def http_answer(body, status=200):
    """A real response object: its JSON is parsed by the same code as a service's."""
    import requests
    response = requests.Response()
    response.status_code = status
    response._content = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode("utf-8")
    response.headers["Content-Type"] = "application/json"
    response.encoding = "utf-8"
    return response


def read_reply(service, body):
    """``body`` (an object or JSON text) through the app's own reader: (rows of the recording, requests sent)."""
    import requests
    from twobyteasr.recognition import asr
    _, endpoint = ENDPOINTS[service]
    if endpoint is None:                                  # an uploaded recording: the answer is a downloaded file
        payload = json.loads(body if isinstance(body, str) else json.dumps(body, ensure_ascii=False))
        return asr._api_transcription_rows(asr._filetrans_task_rows(payload, SECONDS), CHUNK), 1
    sent = []

    def post(*args, **kwargs):
        sent.append(args)
        return http_answer(body)
    module = SimpleNamespace(**{**vars(requests), "post": post})
    audio = np.zeros(int(SECONDS * 16000), dtype=np.float32)
    result = asr.call_qwen_asr_api((audio, 16000) if service == "tuple" else audio, "",
                                   endpoint={**endpoint, "api_key": "synthetic"}, requests_module=module)
    return asr._api_transcription_rows(result, CHUNK), len(sent)


def damaged(index, change, *, words=True):
    """The sentences with number ``index`` changed; ``words=False`` leaves out its character times."""
    sentences = copy.deepcopy(said())
    change(sentences[index])
    if not words:
        sentences[index]["words"] = []
    return sentences


def characters(rows):
    """Every character of the rows in reading order, with the range and the speaker it is shown with."""
    return [(char, row["start"], row["end"], row.get("speaker"), row.get("timing_precision"))
            for row in rows for char in row["text"] if not char.isspace()]


def sentence_slices():
    slices, offset = [], 0
    for text, *_ in PEOPLE_SAID:
        slices.append(slice(offset, offset + len(text)))
        offset += len(text)
    return slices
