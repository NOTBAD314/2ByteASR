"""ElevenLabs recorded Scribe v3. Never substitute Live/v2 or post to unspecified webhooks.

https://elevenlabs.io/docs/api-reference/speech-to-text/convert
https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/batch/webhooks
"""
from __future__ import annotations

import re

from .dashscope_service import ServiceProblem
from .recorded_job import RecordedJob, Rejected, clean_terms, timed

MODEL = "scribe_v3"
URL = "https://api.elevenlabs.io/v1/speech-to-text"


def parameters(language, terms, speakers, *, secondary_language_codes=(),
               numbers_format=None, webhook_id=None):
    # Repeated multipart fields, not a comma-separated prompt. Keyterms incur a 20% surcharge.
    fields = dict(model_id=MODEL, timestamps_granularity="character", tag_audio_events="true",
                  diarize="true" if speakers else "false", no_verbatim="false")
    if language and language != "auto":
        fields["language_code"] = language
    if secondary_language_codes:
        if ("language_code" not in fields or isinstance(secondary_language_codes, str)
                or any(not re.fullmatch("[a-z]{2,3}", v) or v == language for v in secondary_language_codes)):
            raise ValueError("Scribe 辅助语种需指定主语种，并使用不同的 ISO 语种代码。")
        fields["secondary_language_codes"] = list(dict.fromkeys(secondary_language_codes))
    if numbers_format:
        if numbers_format not in ("digits", "words"):
            raise ValueError("Scribe 数字格式只能选择 digits 或 words。")
        fields["numbers_format"] = numbers_format
    words = clean_terms(terms, 1000)
    if words:
        if any(len(v) > 50 or len(v.split()) > 5 or re.search(r"[<>{}\[\]\\]", v) for v in words):
            raise ValueError("Scribe 术语包含不支持的符号、超过 50 字符或超过 5 个单词。")
        fields["keyterms"] = words
    if webhook_id:
        if not re.fullmatch(r"[\w-]{1,200}", webhook_id):
            raise ValueError("请使用已授权的 ElevenLabs Webhook ID。")
        fields.update(webhook="true", webhook_id=webhook_id)
    return fields


def parse(raw):
    if raw.get("model_id", MODEL) != MODEL or not isinstance(raw.get("words"), list):
        raise ValueError("Scribe 未返回目标模型的字词信息。")
    words, events, speech, characters = [], [], [], []
    for item in raw["words"]:
        kind = item.get("type")
        speaker = item.get("speaker_id")
        if kind == "audio_event":
            event = dict(type=kind, text=item["text"], start=None, end=None)
            if item.get("start") is not None and item.get("end") is not None:
                event.update(timed(item, speaker))
            events.append(event)
            continue
        if kind not in ("word", "spacing"):
            raise ValueError("Scribe 返回未知音频类型。")
        if kind == "spacing":
            if item["text"].strip():
                raise ValueError("Scribe 空白标记中包含正文。")
            speech.append(item["text"])
            continue
        word = timed(item, speaker)
        words.append(word)
        speech.append(word["text"])
        # A missing character time must not be fabricated from the surrounding word.
        for char in item.get("characters") or []:
            if char.get("start") is not None and char.get("end") is not None:
                characters.append(timed(char, speaker))
    if not raw["words"] and str(raw.get("text") or "").strip():
        raise ValueError("Scribe 有全文但无时间戳。")
    return dict(text="".join(speech).strip(), words=words, characters=characters, events=events,
                raw=raw, transcription_id=raw.get("transcription_id"))


def problem(status, code, message):
    """ElevenLabs answers 401 for a bad key, a key without this permission and a used-up quota alike."""
    said = f"（HTTP {status} {'：'.join(v for v in (code, message) if v)}）".replace(" ）", "）")
    keys = "https://elevenlabs.io/app/developers/api-keys"
    if code == "quota_exceeded":
        return ServiceProblem("balance", f"ElevenLabs 的额度不够这一段{said}。", "请到 ElevenLabs 补充额度后重试。",
                              "https://elevenlabs.io/app/subscription", code)
    if code == "missing_permissions":
        return ServiceProblem("permission", f"这把 ElevenLabs Key 没有语音转文字的权限{said}。",
                              "请在 API Keys 页给它打开 Speech to Text，或新建一把。", keys, code)
    if status in (401, 403):
        return ServiceProblem("key", f"ElevenLabs 没有接受这把 API Key{said}。", "请到 ElevenLabs 的 API Keys 页重新复制或新建一把。",
                              keys, code)
    if status == 429:
        return ServiceProblem("rate_limit", f"ElevenLabs 暂时不接受更多请求{said}。", "过几分钟再试；这一段没有被受理。", "", code)
    return None


def transcribe(*, wav, key, language, terms, speakers, checkpoint, cancel,
               secondary_language_codes=(), numbers_format=None, webhook_id=None,
               timeout=900, **options):
    if options.get("model", MODEL) != MODEL or options.get("url", URL) != URL:
        raise ValueError("Scribe 只允许 v3 录音文件版官方地址和模型。")
    fields = parameters(language, terms, speakers, secondary_language_codes=secondary_language_codes,
                        numbers_format=numbers_format, webhook_id=webhook_id)
    headers = {"xi-api-key": key}
    job = RecordedJob(MODEL, wav, key, fields, checkpoint, cancel, timeout, explain=problem)
    with job:
        if job.done:
            return job.done
        if not job.state or job.state.get("rejected"):
            # This endpoint has no documented idempotency key. Never resubmit an uncertain request.
            job.save(submitting=True, rejected=False)
            try:
                _, raw = job.http("POST", URL, headers=headers, data=fields,
                                  files={"file": ("chunk.wav", job.audio, "audio/wav")})
            except Rejected:
                job.save(submitting=False, rejected=True)
                raise
            if not webhook_id:
                result = parse(raw)
                job.save(submitting=False, done=result)
                return result
            job.save(submitting=False, request_id=raw.get("request_id"),
                     transcription_id=raw.get("transcription_id"))
        task = job.state.get("transcription_id")
        if not isinstance(task, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", task):
            raise RuntimeError("Scribe 提交状态待确认，请核对平台任务或回调，未自动重提。")
        delay = 0
        while True:
            job.pause(delay)
            _, raw = job.http("GET", URL + "/transcripts/" + task, headers=headers,
                              wait_for_transcript=True)
            if raw is not None:
                if raw.get("transcription_id") not in (None, task):
                    raise ValueError("Scribe 任务编号不匹配。")
                result = parse(raw)
                result["transcription_id"] = task
                result["request_id"] = job.state.get("request_id")
                job.save(done=result)
                return result
            delay = min(15, delay + 3)
