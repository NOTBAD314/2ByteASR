"""Fault injection through the actual MAI dispatch and HTTP adaptation."""
import threading
from types import SimpleNamespace
import numpy as np
import pytest
import requests
from twobyteasr.recognition import asr


def endpoint(tmp_path):
    return dict(protocol="openrouter_verbose_json", model="microsoft/mai-transcribe-2.5",
                provider="openrouter_word", api_key="fixture", audit_root=str(tmp_path),
                url="https://openrouter.ai/api/v1/audio/transcriptions")


def chunk(start, length):
    wave = np.broadcast_to(np.float32(0), (length * 16000,))
    return dict(start=start, end=start+length, audio=(wave, 16000))


def test_timeouts_split_range_once_with_separate_speaker_scopes(tmp_path, monkeypatch):
    formats = []
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda: None)
    def post(url, json, **kwargs):
        formats.append(json["input_audio"]["format"])
        if len(formats) <= 2:
            raise requests.ReadTimeout("read timed out")
        return SimpleNamespace(status_code=200, json=lambda: {
            "text":"你好", "segments":[{"text":"你好", "start":1., "end":2., "speaker":"0"}],
            "words":[{"word":"你好","start":1.,"end":2.,"speaker":"0"}]})
    monkeypatch.setattr(requests, "post", post)
    rows = asr._transcribe_qwen_api("fixture", [chunk(45, 300)], _context="", _endpoint=endpoint(tmp_path))
    assert formats == ["mp3","wav","mp3","mp3"]
    assert [(r["start"], r["end"]) for r in rows] == [(46,47),(196,197)]
    assert rows[0]["speaker"] != rows[1]["speaker"]


def test_batch_502_stops_dispatch_no_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "CLOUD_BATCH_WORKERS", 6)
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda: None)
    barrier = threading.Barrier(6)
    calls = []
    def post(url, json, **kwargs):
        fmt = json["input_audio"]["format"]
        calls.append(fmt)
        if fmt == "mp3":
            barrier.wait(timeout=3)
        return SimpleNamespace(status_code=502, reason="Bad Gateway",
            json=lambda: {"error":{"code":502,"message":"Provider returned 500"}})
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(RuntimeError, match="(HTTP 502.*Provider returned 500|Provider returned 500)"):
        asr._transcribe_qwen_api("fixture", [chunk(i, 1) for i in range(20)],
                                _context="", _endpoint=endpoint(tmp_path))
    assert calls.count("mp3") == 6
    assert len(calls) <= 12



HOLD = {"error": {"code": 402, "message": "This request would exceed your available credits given your "
                  "current in-flight requests. Retry after in-flight requests settle, or add credits."}}
SPOKEN = {"text": "你好", "segments": [{"text": "你好", "start": 0., "end": 1., "speaker": "0"}],
          "words": [{"word": "你好", "start": 0., "end": 1., "speaker": "0"}]}


def test_in_flight_credit_hold_resends_alone_instead_of_failing(tmp_path, monkeypatch, capsys):
    """2026-12-08: OpenRouter answered 402 to the second of two parallel requests of an account
    that could pay for both; the run failed in 10 s with a 「余额不足」 window."""
    monkeypatch.setattr(asr, "CLOUD_BATCH_WORKERS", 6)
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda: None)
    lock, both = threading.Lock(), threading.Barrier(2)
    state = dict(flying=0, held=0, calls=0)
    def post(url, json, **kwargs):
        with lock:
            state["calls"] += 1
            first_round = state["calls"] <= 2
        if first_round:
            both.wait(timeout=3)
        with lock:
            state["flying"] += 1
            refused = state["flying"] > 1
            state["held"] += refused
            if refused:
                state["flying"] -= 1
        if refused:
            return SimpleNamespace(status_code=402, reason="Payment Required", json=lambda: HOLD)
        threading.Event().wait(.2)
        with lock:
            state["flying"] -= 1
        return SimpleNamespace(status_code=200, json=lambda: SPOKEN)
    monkeypatch.setattr(requests, "post", post)
    rows = asr._transcribe_qwen_api("fixture", [chunk(0, 2), chunk(2, 2)],
                                    _context="", _endpoint=endpoint(tmp_path))
    assert [row["start"] for row in rows] == [0, 2]
    assert state["held"] == 1 and state["calls"] == 3          # the resend waited for the other one
    assert "逐个发送" in capsys.readouterr().out


def test_credit_hold_that_never_clears_says_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda: None)
    monkeypatch.setattr(asr, "_CREDIT_HOLD_RETRY_SECONDS", (0, 0, 0))
    calls = []
    monkeypatch.setattr(requests, "post", lambda url, json, **kw: calls.append(1) or SimpleNamespace(
        status_code=402, reason="Payment Required", json=lambda: HOLD))
    with pytest.raises(RuntimeError, match="HTTP 402.*单独重发.*API Key") as caught:
        asr._transcribe_qwen_api("fixture", [chunk(0, 2)], _context="", _endpoint=endpoint(tmp_path))
    assert len(calls) == 4 and "in-flight" in str(caught.value)


def test_plain_402_still_fails_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda: None)
    calls = []
    monkeypatch.setattr(requests, "post", lambda url, json, **kw: calls.append(1) or SimpleNamespace(
        status_code=402, reason="Payment Required",
        json=lambda: {"error": {"code": 402, "message": "Insufficient credits"}}))
    with pytest.raises(RuntimeError, match="HTTP 402.*Insufficient credits"):
        asr._transcribe_qwen_api("fixture", [chunk(0, 2)], _context="", _endpoint=endpoint(tmp_path))
    assert len(calls) == 1


def test_mai_primary_uses_bounded_quiet_ranges(monkeypatch):
    from twobyteasr.providers.mai_transcribe import DEFAULT_MODEL, AZURE_SPEECH, AZURE_PROTOCOL
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    azure = dict(protocol=AZURE_PROTOCOL, model=DEFAULT_MODEL[AZURE_SPEECH],
                 provider=AZURE_SPEECH, api_key='test',
                 url='https://eastus.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe?api-version=2025-10-15')
    gateway = endpoint("")
    audio = np.ones(3600 * 16000 + 1600, dtype=np.int8)
    for seam in (910,1812,2715,1214,2417):
        audio[seam*16000:(seam+1)*16000] = 0
    calls = []
    monkeypatch.setattr(asr, '_transcribe_api_owned',
                        lambda path,chunks,**kw:calls.append((chunks,kw)) or [])
    for selected in (azure,gateway):
        with activate_runtime_context(RuntimeContext(asr_endpoint_snapshot=selected)):
            asr.transcribe_qwen_reference('fixture', [], audio, backend_override='api')
    azure_chunks, gateway_chunks = (row[0] for row in calls)
    assert [row['end'] for row in azure_chunks] == pytest.approx([1214.5,2417.5,3600.1],abs=.101)
    assert [row['end'] for row in gateway_chunks] == pytest.approx([910.5,1812.5,2715.5,3600.1],abs=.101)
    for chunks, limit in ((azure_chunks,1350),(gateway_chunks,960)):
        assert [row['start'] for row in chunks] == [0] + [row['end'] for row in chunks[:-1]]
        assert all(len(row['audio'][0]) == round((row['end']-row['start'])*16000) <= limit*16000 for row in chunks)
        assert sum(len(row['audio'][0]) for row in chunks) == len(audio)
    with activate_runtime_context(RuntimeContext(asr_endpoint_snapshot=azure)):
        asr.transcribe_qwen_reference('fixture', [], audio[:1500*16000], backend_override='api')
    assert len(calls[-1][0]) == 1


@pytest.mark.parametrize("protocol", ['openrouter_verbose_json','vercel_gateway_transcription'])
@pytest.mark.parametrize("failure", [413,503,'timeout'])
def test_long_gateway_failure_splits_at_quiet_seam_without_poisoning_batch(tmp_path, monkeypatch,
                                                                         protocol, failure):
    import base64
    from twobyteasr.providers.mai_transcribe import VERCEL_URL

    selected = endpoint(tmp_path)
    if protocol == 'vercel_gateway_transcription':
        selected.update(protocol=protocol,provider='vercel_ai_gateway',url=VERCEL_URL)
    audio = np.ones(900*16000,dtype=np.int8)
    audio[463*16000:464*16000] = 0
    monkeypatch.setattr(asr,'CLOUD_BATCH_WORKERS',3)
    monkeypatch.setattr(asr,'_pcm16_wav_bytes',lambda pcm: str(len(pcm)).encode())
    monkeypatch.setattr(asr,'_mp3_upload_bytes',lambda wav: wav)
    monkeypatch.setattr(asr._ASR_API_THROTTLE,'acquire',lambda: None)
    seen = []
    def post(url, json, **kwargs):
        if protocol == 'openrouter_verbose_json':
            assert json['input_audio']['format'] == 'mp3'
            data = json['input_audio']['data']
        else:
            assert json['mediaType'] == 'audio/mpeg'
            data = json['audio']
        samples = int(base64.b64decode(data))
        seen.append(samples)
        if samples == len(audio):
            if failure == 'timeout':
                raise requests.ReadTimeout('fixture upstream timeout')
            return SimpleNamespace(status_code=failure,reason='fixture',json=lambda: {})
        return SimpleNamespace(status_code=200,json=lambda: {
            'text':'你好', 'segments':[{'text':'你好','start':1.,'end':2.,'speaker':'1'}],
            'words':[{'word':'你好','start':1.,'end':2.,'speaker':'1'}],
            'providerMetadata': {'azure': {'phrases': [
                {'offsetMilliseconds':1000,'durationMilliseconds':1000,'text':'你好','speaker':1}]}}})
    monkeypatch.setattr(requests,'post',post)
    inputs = [dict(start=45+i*900,end=945+i*900,audio=(audio,16000)) for i in range(3)]
    rows = asr._transcribe_qwen_api('fixture', inputs, _context='', _endpoint=selected)
    sizes = sorted(set(seen))
    assert len(sizes) == 3 and seen.count(len(audio)) == 3
    assert sizes[0]+sizes[1] == len(audio)
    seam = sizes[1] / 16000
    assert seam == pytest.approx(463.5,abs=.101)
    assert [row['start'] for row in rows] == pytest.approx(
        [46,46+seam,946,946+seam,1846,1846+seam])
    assert len({row['speaker'] for row in rows}) == 6
