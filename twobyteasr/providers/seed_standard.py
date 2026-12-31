"""BytePlus overseas standard AUC only. The same resource in China is a different contract.

https://docs.byteplus.com/en/docs/byteplusvoice/asraudiofile
"""
from __future__ import annotations

import json
import re
import uuid
from urllib.parse import urlsplit

from .dashscope_service import ServiceProblem
from .recorded_job import RecordedJob, Rejected, timed, clean_terms
from .temp_audio_storage import OssTemporaryStorage

MODEL = "volc.seedasr.auc"
BASE = "https://voice.ap-southeast-1.bytepluses.com/api/v3/auc/bigmodel"
URL = BASE + "/submit"
# Checked 2026-12-31. The Submit Task page takes one X-Api-Key from this page of the new Speech Console.
# The old console has no such key: its App ID and Access Token go in two other headers
# (https://docs.byteplus.com/en/docs/byteplusvoice/legacyconsoleauth).
KEYS_PAGE = "https://console.byteplus.com/voice/new/setting/apikeys?projectName=default"
CONSOLE = "https://console.byteplus.com/voice/new/overview?projectName=default"
# The December 25 Submit Task table takes ISO-style codes, not regional locales.
LANGUAGES = frozenset((
    "en zh yue ja id es pt de fr ko fil ms th ar it bn el nl ru tr vi pl ro uk az bg cs da fi hi hu kk km "
    "my no pa sv sw ur sk sl hr sr lt lv et fa af is sq ca ceb ga jv uz am hy as ast be bs ny gl ka gu ha "
    "he ig kea kam kn ky lo ln lg luo lb mk ml mt mr mn mi ne fuv oc ory om ps nso sn sd so ckb tg ta te "
    "umb cy wo xh yo zu"
).split())


def parameters(language, terms, speakers, *, context="", enable_punc=True, enable_itn=False):
    """DDC removes repetitions, fillers and false starts. Keep it off for game speech."""
    language = language or "auto"
    audio = dict(format="wav", rate=16000, bits=16, channel=1)
    request = dict(model_name="bigmodel", show_utterances=True, enable_ddc=False,
                   enable_punc=bool(enable_punc), enable_itn=bool(enable_itn),
                   enable_speaker_info=bool(speakers))
    if language != "auto":
        if language not in LANGUAGES:
            raise ValueError("该语言不在 BytePlus Seed 录音文件识别支持列表中。")
        audio["language"] = language
    terms = clean_terms(terms, 5000)
    if terms or context:
        if language != "zh":
            raise ValueError("Seed 热词和上下文仅适用于中文混英，请选择中文并关闭自动检测。")
        hints = {}
        if terms:
            hints["hotwords"] = [{"word": term} for term in terms]
        if context:
            hints.update(context_type="dialog_ctx", context_data=[dict(text=context)])
        request["corpus"] = {"context": json.dumps(hints, ensure_ascii=False)}
    else:
        request["enable_auto_lang"] = language == "auto"
    return dict(audio=audio, request=request)


def parse(raw):
    results = raw.get("result")
    if isinstance(results, dict):
        results = [results]
    if not isinstance(results, list) or not results:
        raise ValueError("Seed 未返回识别结果。")
    words, texts, sentences = [], [], []
    for result in results:
        text = result.get("text")
        if not isinstance(text, str) or (text.strip() and not result.get("utterances")):
            raise ValueError("Seed 缺少文本或分句信息。")
        texts.append(text)
        for sentence in result.get("utterances", []):
            extra = sentence.get("additions") or {}
            if isinstance(extra, list):
                extra = next((v for v in extra if isinstance(v, dict) and "speaker" in v), {})
            speaker = extra.get("speaker")
            sentences.append(timed(sentence, speaker, milliseconds=True))
            for item in sentence.get("words", []):
                # The official example uses -1 to mark untimed whitespace.
                if item["text"].strip():
                    words.append(timed(item, speaker, milliseconds=True))
    return dict(text="".join(texts), words=words, sentences=sentences, events=[], raw=raw)


def headers_for(key, app_id, request_id):
    login = {"X-Api-App-Key": app_id, "X-Api-Access-Key": key} if app_id else {"X-Api-Key": key}
    return {**login, "X-Api-Request-Id": request_id, "X-Api-Resource-Id": MODEL, "X-Api-Sequence": "-1"}


def clean_app_id(value):
    value = str(value or "").strip()
    if value and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise ValueError("App ID 只有字母、数字和 -、_，请重新复制旧版控制台里的 App ID。")
    return value


def problem(status, code, message, *, app_id=""):
    """What a refusal means and which page fixes it. None when the service's words say all there is."""
    said = "：".join(v for v in (code, message) if v)
    said = f"（{'HTTP ' + str(status) + ' ' if status != 200 else ''}{said}）" if said else f"（HTTP {status}）"
    lowered = message.lower()
    if "resource" in lowered and "not granted" in lowered:
        return ServiceProblem("not_activated", f"BytePlus 认得这把密钥，但账号还没有开通 Seed ASR 的录音文件识别{said}。",
                              "请到 BytePlus 语音控制台点“Service Activation”开通（需要先绑定信用卡），再重试。", CONSOLE, code)
    if status in (401, 403) or code == "45000010":
        if app_id:
            return ServiceProblem("key", f"BytePlus 没有接受这组 App ID 和 Access Token{said}。",
                                  "请确认两项来自旧版语音控制台的同一个应用。新版控制台的 API Key 不需要 App ID，请把 App ID 清空。",
                                  "https://console.byteplus.com/voice/app", code)
        return ServiceProblem("key", f"BytePlus 没有接受这把 API Key{said}。",
                              "请到新版语音控制台（Speech Console）的 API Keys 页复制完整的 Key。ModelArk 的 Key、账号的 AccessKey 都不能用；"
                              "旧版控制台的 Access Token 要同时在“更多设置”填 App ID。", KEYS_PAGE, code)
    if status == 429 or code in ("45000131", "55000031"):
        return ServiceProblem("rate_limit", f"BytePlus 暂时不接受更多任务{said}。", "过几分钟再试；这一段没有被受理。", CONSOLE, code)
    if code == "45000006":
        return ServiceProblem("file_access", f"BytePlus 没能读取你私有 OSS 里的临时音频{said}。",
                              "请检查 OSS 的地域和网络限制后重试。", "", code)
    return None


def _call(job, action, data):
    headers = headers_for(job.key, job.app_id, job.state["request_id"])
    status, body = job.http("POST", BASE + "/" + action, headers=headers, json=data)
    if status not in {"20000000", "20000001", "20000002", "20000003"}:
        # 45…: the request itself was turned down, so no task exists that a later run could ask for.
        turned_down = action == "submit" and status.startswith("45")
        raise job.refused(Rejected if turned_down else RuntimeError,
                          f"Seed {action} 没有成功" + ("" if turned_down else "，请核查已有任务"), 200, *job.said)
    return status, body


def check_key(endpoint, *, client=None):
    """Free: ask for a task that does not exist. (accepted, words); accepted is None when the reply proves nothing.

    A refused key answers HTTP 401 with 45000010 before anything else is looked at (seen 2026-12-31)."""
    import requests
    from .recorded_job import refusal
    client = client or requests
    key, app_id = endpoint["api_key"], clean_app_id(endpoint.get("recording_app_id"))
    try:
        reply = client.post(BASE + "/query", headers=headers_for(key, app_id, str(uuid.uuid4())), json={},
                            timeout=(10, 30), allow_redirects=False)
    except requests.RequestException as exc:
        return None, f"连不上 BytePlus（{type(exc).__name__}）。"
    code, message, _trace = refusal(reply.headers, reply.content[:16384], key)
    found = problem(reply.status_code, code, message, app_id=app_id)
    if found is not None and found.category in ("key", "not_activated"):
        return False, found.text()
    if reply.status_code >= 500 or not code or code.startswith("55") or found is not None:
        return None, f"BytePlus 的回应不能说明 Key 是否有效（HTTP {reply.status_code}）。"
    return True, "BytePlus 没有拒绝这把 Key。是否开通了识别、能否计费，以实际短音频识别为准。"


def _delete(storage, name):
    try:
        storage.delete_object(name, strict=True)
        return True
    except Exception:
        return False  # No signed URLs in diagnostics. Existing OSS housekeeping will retry.


def _submit(job, storage, params):
    job.check()
    try:
        stored = storage.upload_audio(job.audio, "wav")
    except Exception:
        raise RuntimeError("Seed 私有 OSS 临时上传失败。") from None
    try:
        try:
            url = storage.create_download_url(stored.key, ttl_seconds=3600)
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.hostname or not parts.query:
                raise ValueError()
            storage.verify_download_url(url)
        except Exception:
            raise RuntimeError("Seed 私有 OSS 签名地址验证失败。") from None
        job.check()
        # Persist the UUID *before* POST. After an ambiguous timeout only query this UUID.
        task = str(uuid.uuid4())
        job.save(request_id=task, rejected=False, object_key=stored.key, bucket=storage.bucket)
        payload = dict(params, user={"uid": task}, audio=dict(params["audio"], url=url))
        try:
            return _call(job, "submit", payload)[0]
        except Rejected:
            job.save(request_id=None, rejected=True)
            raise
    finally:
        if not job.state.get("request_id"):
            _delete(storage, stored.key)


def _cleanup(job, storage):
    name = job.state.get("object_key", "")
    if (not job.state.get("object_deleted") and storage.bucket == job.state.get("bucket")
            and re.fullmatch(re.escape(storage.prefix) + r"[0-9]{8}/[a-f0-9]{32}\.wav", name)):
        job.save(object_deleted=_delete(storage, name))


def transcribe(*, wav, key, language, terms, speakers, checkpoint, cancel, storage=None,
               context="", app_id="", enable_punc=True, enable_itn=False, timeout=1800, **options):
    if options.get("model", MODEL) != MODEL or options.get("url", URL) != URL:
        raise ValueError("Seed 只允许海外标准版官方地址和资源 ID。")
    params = parameters(language, terms, speakers, context=context,
                        enable_punc=enable_punc, enable_itn=enable_itn)
    if not isinstance(storage, OssTemporaryStorage):
        raise ValueError("Seed 标准版需要已授权的自有私有 OSS 和短期签名地址。")
    app_id = clean_app_id(app_id)
    job = RecordedJob(MODEL, wav, key, params, checkpoint, cancel, timeout,
                      explain=lambda *reply: problem(*reply, app_id=app_id))
    job.app_id = app_id
    with job:
        if job.done:
            _cleanup(job, storage)
            return job.done
        if not job.state or job.state.get("rejected"):
            status = _submit(job, storage, params)
        else:
            uuid.UUID(job.state["request_id"])
            status = "20000001"
        delay = 0
        while status != "20000003":
            job.pause(delay)
            status, raw = _call(job, "query", {})
            if status == "20000000":
                result = parse(raw)
                break
            delay = min(10, delay + 2)
        else:
            result = dict(text="", words=[], events=[], raw={"status_code": "20000003"})
        result["request_id"] = job.state["request_id"]
        job.save(done=result)
        # Only clean up our own random object. A local cancellation may leave the
        # remote fetch pending, so defer removal until resume/normal stale cleanup.
        _cleanup(job, storage)
        return result
