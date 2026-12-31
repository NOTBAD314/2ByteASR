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


def test_pre_dispatch_timeouts_split_range_once_with_separate_speaker_scopes(tmp_path, monkeypatch):
    formats = []
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
    def post(url, json, **kwargs):
        formats.append(json["input_audio"]["format"])
        if len(formats) <= 2:
            raise requests.ConnectTimeout("connection not established")
        return SimpleNamespace(status_code=200, json=lambda: {
            "text":"你好", "segments":[{"text":"你好", "start":1., "end":2., "speaker":"0"}],
            "words":[{"word":"你好","start":1.,"end":2.,"speaker":"0"}]})
    monkeypatch.setattr(requests, "post", post)
    rows = asr._transcribe_qwen_api("fixture", [chunk(45, 300)], _context="", _endpoint=endpoint(tmp_path))
    assert formats == ["mp3","wav","mp3","mp3"]
    assert [(r["start"], r["end"]) for r in rows] == [(46,47),(196,197)]
    assert rows[0]["speaker"] != rows[1]["speaker"]


@pytest.mark.parametrize("failure", [
    requests.ReadTimeout("read timed out"), requests.ConnectionError("write operation timed out"),
    requests.exceptions.ChunkedEncodingError("truncated response"), 408, 504, 200])
def test_mai_uncertain_delivery_never_resends_or_splits(tmp_path, monkeypatch, failure):
    sent = []
    monkeypatch.setattr(asr, "_pcm16_wav_bytes", lambda _: b"wav")
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda _: b"mp3")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
    def post(url, json, **kwargs):
        sent.append(json["input_audio"]["format"])
        if len(sent) > 1:
            return SimpleNamespace(status_code=200, json=lambda: SPOKEN)
        if isinstance(failure, Exception):
            raise failure
        def invalid():
            raise ValueError("invalid response")
        return SimpleNamespace(status_code=failure, json=invalid)
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(RuntimeError, match="不自动重发"):
        asr._transcribe_qwen_api("fixture", [chunk(45, 900)], _context="", _endpoint=endpoint(tmp_path))
    assert sent == ["mp3"]


def test_batch_502_stops_dispatch_no_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "CLOUD_BATCH_WORKERS", 6)
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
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


def test_mai_refusal_and_split_share_the_original_post_budget(tmp_path, monkeypatch):
    from twobyteasr.recognition.asr_request_budget import RequestBudget
    monkeypatch.setattr(RequestBudget, "mai", classmethod(lambda cls: cls(seconds=10, posts=2)))
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda _: b"mp3")
    monkeypatch.setattr(asr, "_pcm16_wav_bytes", lambda _: b"wav")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
    sent = []
    def post(url, json, **kwargs):
        sent.append(kwargs["timeout"])
        if len(sent) == 1:
            return SimpleNamespace(status_code=413, reason="too long", json=lambda: {})
        return SimpleNamespace(status_code=200, json=lambda: SPOKEN)
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(RuntimeError, match="请求上限"):
        asr._transcribe_qwen_api("fixture", [chunk(0, 900)], _context="", _endpoint=endpoint(tmp_path))
    assert len(sent) == 2 and all(0 < sum(timeout) <= 10 for timeout in sent)



HOLD = {"error": {"code": 402, "message": "This request would exceed your available credits given your "
                  "current in-flight requests. Retry after in-flight requests settle, or add credits."}}
SPOKEN = {"text": "你好", "segments": [{"text": "你好", "start": 0., "end": 1., "speaker": "0"}],
          "words": [{"word": "你好", "start": 0., "end": 1., "speaker": "0"}]}


def test_in_flight_credit_hold_resends_alone_instead_of_failing(tmp_path, monkeypatch, capsys):
    """2026-12-08: OpenRouter answered 402 to the second of two parallel requests of an account
    that could pay for both; the run failed in 10 s with a 「余额不足」 window."""
    monkeypatch.setattr(asr, "CLOUD_BATCH_WORKERS", 6)
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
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
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
    monkeypatch.setattr(asr, "_CREDIT_HOLD_RETRY_SECONDS", (0, 0, 0))
    calls = []
    monkeypatch.setattr(requests, "post", lambda url, json, **kw: calls.append(1) or SimpleNamespace(
        status_code=402, reason="Payment Required", json=lambda: HOLD))
    with pytest.raises(RuntimeError, match="HTTP 402.*单独重发.*API Key") as caught:
        asr._transcribe_qwen_api("fixture", [chunk(0, 2)], _context="", _endpoint=endpoint(tmp_path))
    assert len(calls) == 4 and "in-flight" in str(caught.value)


def test_plain_402_still_fails_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "_mp3_upload_bytes", lambda wav: b"fixture")
    monkeypatch.setattr(asr._ASR_API_THROTTLE, "acquire", lambda *args: None)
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
    hour = np.ones(3600 * 16000 + 1600, dtype=np.int8)
    hour[1812*16000:1813*16000] = 0
    long = np.ones(7200 * 16000, dtype=np.int8)
    for seam in (1790,3612,5385):
        long[seam*16000:(seam+1)*16000] = 0
    calls = []
    monkeypatch.setattr(asr, '_transcribe_api_owned',
                        lambda path,chunks,**kw:calls.append(chunks) or [])
    def ranges(selected, audio):
        with activate_runtime_context(RuntimeContext(asr_endpoint_snapshot=selected)):
            asr.transcribe_qwen_reference('fixture', [], audio, backend_override='api')
        chunks = calls[-1]
        assert [row['start'] for row in chunks] == [0] + [row['end'] for row in chunks[:-1]]
        assert all(len(row['audio'][0]) == round((row['end']-row['start'])*16000) for row in chunks)
        assert sum(len(row['audio'][0]) for row in chunks) == len(audio)
        return [row['end'] for row in chunks]
    # 2026-12-12: whole recordings where the channel can take them.
    assert ranges(azure, hour) == pytest.approx([3600.1])
    assert ranges(azure, long) == pytest.approx([3612.5,7200],abs=.101)
    assert ranges(gateway, hour[:35*60*16000]) == [35*60]
    assert ranges(gateway, hour) == pytest.approx([1812.5,3600.1],abs=.101)
    assert ranges(gateway, long) == pytest.approx([1790.5,3612.5,5385.5,7200],abs=.101)


def test_largest_requests_stay_inside_each_channels_limits():
    from twobyteasr.providers import mai_transcribe as mai
    search = mai.SEAM_SEARCH_SECONDS
    # OpenRouter: base64 JSON past 25 MB is rejected; 64 kbps MP3 is 8,000 bytes/s.
    assert (mai.GATEWAY_SINGLE_SECONDS + search) * 8000 * 4 / 3 < 24_000_000
    # Azure REST 2025-10-15: under 2 hours and 250 MB, also when it has to be WAV.
    assert mai.AZURE_SINGLE_SECONDS + search < 2 * 3600
    assert (mai.AZURE_SINGLE_SECONDS + search) * 32000 < 250_000_000


def azure_endpoint(tmp_path):
    return dict(protocol='azure_speech_transcribe', model='MAI-Transcribe-2.5', provider='azure_speech_mai',
                api_key='fixture', audit_root=str(tmp_path), azure_phrases=['鸣潮'],
                url='https://eastus.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe?api-version=2025-10-15')


AZURE_SPOKEN = {'combinedPhrases':[{'text':'你好'}], 'phrases':[
    {'offsetMilliseconds':1000,'durationMilliseconds':1000,'text':'你好','speaker':1,
     'words':[{'text':'你好','offsetMilliseconds':1000,'durationMilliseconds':1000}]}]}


@pytest.mark.parametrize('encoded, refused, sent', [
    (True, None, ['audio/mpeg']), (False, None, ['audio/wav']), (True, 415, ['audio/mpeg','audio/wav'])])
def test_azure_uploads_mp3_and_falls_back_to_wav(tmp_path, monkeypatch, encoded, refused, sent):
    monkeypatch.setattr(asr,'_pcm16_wav_bytes',lambda pcm: b'RIFF')
    monkeypatch.setattr(asr,'_mp3_upload_bytes',lambda wav: b'mp3' if encoded else None)
    monkeypatch.setattr(asr._ASR_API_THROTTLE,'acquire',lambda *args: None)
    files = []
    def post(url, **kwargs):
        files.append(kwargs['files']['audio'])
        if refused and files[-1][2] == 'audio/mpeg':
            return SimpleNamespace(status_code=refused,reason='fixture',json=lambda: {})
        return SimpleNamespace(status_code=200,json=lambda: AZURE_SPOKEN)
    monkeypatch.setattr(requests,'post',post)
    rows = asr._transcribe_qwen_api('fixture',[chunk(0,600)],_context='',_endpoint=azure_endpoint(tmp_path))
    assert [f[2] for f in files] == sent
    assert all(f[:2] == (('chunk.mp3',b'mp3') if f[2] == 'audio/mpeg' else ('chunk.wav',b'RIFF')) for f in files)
    assert [(r['start'],r['end']) for r in rows] == [(1,2)]


def test_azure_refusing_a_long_request_splits_it_and_keeps_speakers(tmp_path, monkeypatch):
    """Microsoft: recordings with speakers have a shorter (unpublished) limit. A refusal must
    cut the recording, not resend it without the glossary and the speaker labels."""
    import json as jsonlib
    audio = np.ones(80*60*16000,dtype=np.int8)
    audio[2405*16000:2406*16000] = 0
    monkeypatch.setattr(asr,'_pcm16_wav_bytes',lambda pcm: str(len(pcm)).encode())
    monkeypatch.setattr(asr,'_mp3_upload_bytes',lambda wav: wav)
    monkeypatch.setattr(asr._ASR_API_THROTTLE,'acquire',lambda *args: None)
    seen = []
    def post(url, files, **kwargs):
        definition = jsonlib.loads(files['definition'][1])
        assert definition['diarization']['enabled'] and definition['phraseList']['phrases'] == ['鸣潮']
        seen.append(int(files['audio'][1]))
        if seen[-1] > 60*60*16000:
            return SimpleNamespace(status_code=400,reason='fixture',
                                   json=lambda: {'error':{'code':'InvalidArgument','message':'audio too long'}})
        return SimpleNamespace(status_code=200,json=lambda: AZURE_SPOKEN)
    monkeypatch.setattr(requests,'post',post)
    rows = asr._transcribe_qwen_api('fixture',[dict(start=0,end=4800,audio=(audio,16000))],
                                    _context='',_endpoint=azure_endpoint(tmp_path))
    assert len(seen) == 3 and seen[0] == len(audio) == seen[1]+seen[2]
    assert [r['start'] for r in rows] == pytest.approx([1,2406.5],abs=.101)
    assert len({r['speaker'] for r in rows}) == 2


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
    monkeypatch.setattr(asr._ASR_API_THROTTLE,'acquire',lambda *args: None)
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
                raise requests.ConnectTimeout('fixture connection timeout')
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


def test_a_part_that_was_answered_is_kept_when_the_others_fail(tmp_path, monkeypatch):
    """2026-12-26: three parts fail while the first is still being heard. Its answer comes, and is paid for: the
    next run does not send it again."""
    import threading
    failing, sends, up = threading.Event(), [], [False]

    def post(url, json, **kwargs):
        with lock:
            sends.append(len(json['input_audio']['data']))
            first = len(sends) == 1 and not up[0]
        if first:
            assert failing.wait(20)
        elif not up[0]:
            if len(sends) >= 4:
                threading.Timer(.3, failing.set).start()
            return SimpleNamespace(status_code=502, reason='Bad Gateway', text='upstream', headers={},
                                   json=lambda: {'error': {'message': 'upstream', 'code': 502}})
        return SimpleNamespace(status_code=200, reason='OK', text='', headers={},
                               json=lambda: {'text': 'heard', 'segments': [{'start': 0., 'end': 1., 'text': 'heard'}], 'words': []})
    lock = threading.Lock()
    monkeypatch.setattr(requests, 'post', post)
    monkeypatch.setattr(asr, 'CLOUD_BATCH_WORKERS', 4)
    lengths = [30, 31, 32, 33]                                  # each part can be told by its size
    chunks = [chunk(sum(lengths[:n]), length) for n, length in enumerate(lengths)]
    with pytest.raises(RuntimeError):
        asr._transcribe_qwen_api('none.wav', chunks, _endpoint=endpoint(tmp_path), _context='')
    answered = sends[0]
    up[0] = True
    sends.clear()
    asr._transcribe_qwen_api('none.wav', chunks, _endpoint=endpoint(tmp_path), _context='')
    assert answered not in sends and len(sends) == 3
