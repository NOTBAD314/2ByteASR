"""Synthetic protocol and crash-recovery tests. No remote transactions."""
import json
from unittest.mock import Mock
import wave

import pytest
import requests

from twobyteasr.providers import recorded_job, scribe_v3 as scribe, seed_standard as seed
from twobyteasr.providers.temp_audio_storage import OssTemporaryStorage


@pytest.fixture
def chunk(tmp_path):
    wav = tmp_path / "game.wav"
    with wave.open(str(wav), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(bytes(32000))
    return dict(wav=wav, key="synthetic-only", language="zh", terms=[], speakers=True,
                checkpoint=tmp_path / "task.json", cancel=lambda: False)


def reply(raw=None, status=200, code=None):
    result = requests.Response()
    result.status_code = status
    if code:
        result.headers["X-Api-Status-Code"] = code
    result._content = b"" if raw is None else json.dumps(raw).encode()
    result._content_consumed = True
    return result


def private():
    storage = Mock(spec=OssTemporaryStorage)
    storage.bucket = "fixture"
    storage.prefix = "tmp/"
    storage.upload_audio.return_value.key = "tmp/20261229/" + "a" * 32 + ".wav"
    storage.create_download_url.return_value = "https://example.invalid/a?signature=fixture"
    return storage


def speech():
    char = dict(text="啊", start=.1, end=.5)
    return dict(words=[dict(**char, type="word", speaker_id="speaker_1", characters=[char]),
                       dict(text=" ", type="spacing"),
                       dict(text="(laughter)", type="audio_event", start=.5, end=.8),
                       dict(text="(music)", type="audio_event", start=.8, end=.9)],
                text="啊 (laughter)(music)")


def test_scribe_dialogue_events_and_cache(monkeypatch, chunk):
    post = Mock(return_value=reply(speech()))
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    chunk.update(terms=["兔白", "S6"], numbers_format="digits", secondary_language_codes=["ja", "en"])
    out = scribe.transcribe(**chunk)
    assert out["text"] == "啊" and out["raw"] == speech()
    assert out["words"] == out["characters"] == [dict(text="啊", start=.1, end=.5, speaker="speaker_1")]
    assert [e["text"] for e in out["events"]] == ["(laughter)", "(music)"]
    data = post.call_args.kwargs["data"]
    assert post.call_args.args[0] == scribe.URL
    assert data["model_id"] == "scribe_v3" and data["diarize"] == "true"
    assert data["secondary_language_codes"] == ["ja", "en"] and data["keyterms"] == ["兔白", "S6"]
    assert data["numbers_format"] == "digits" and data["no_verbatim"] == "false"
    assert "webhook" not in data
    assert scribe.transcribe(**chunk) == out
    chunk["speakers"] = False
    with pytest.raises(RuntimeError):
        scribe.transcribe(**chunk)
    post.assert_called_once()


def test_scribe_webhook_resume(monkeypatch, chunk):
    post = Mock(return_value=reply(dict(request_id="req", transcription_id="tr")))
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    get = Mock(side_effect=[requests.Timeout(), reply(speech())])
    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(RuntimeError):
        scribe.transcribe(**chunk, webhook_id="wh_1")
    assert scribe.transcribe(**chunk, webhook_id="wh_1")["request_id"] == "req"
    assert post.call_args.kwargs["data"]["webhook_id"] == "wh_1"
    assert get.call_args.args[0] == scribe.URL + "/transcripts/tr"
    assert not get.call_args.kwargs["allow_redirects"]
    post.assert_called_once()


@pytest.mark.parametrize("failure", [requests.Timeout("synthetic-only"), reply(status=503),
                                      reply(dict(url="https://invalid/?signature=fixture")),
                                      reply(dict(**speech(), model_id="scribe_v2"))])
def test_scribe_no_ambiguous_resubmit(monkeypatch, chunk, failure):
    post = Mock(side_effect=[failure])
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    for _ in range(2):
        with pytest.raises((RuntimeError, ValueError)) as exc:
            scribe.transcribe(**chunk)
        assert "synthetic-only" not in str(exc.value) + chunk["checkpoint"].read_text()
        assert "signature" not in chunk["checkpoint"].read_text()
    post.assert_called_once()


def test_seed_query_after_uncertain_submission(monkeypatch, chunk):
    word = dict(start_time=110, end_time=290, text="喂")
    sent = dict(**word, additions=dict(speaker=0), words=[word, dict(start_time=-1, end_time=-1, text=" ")])
    raw = dict(result=dict(text="喂", utterances=[sent]))
    post = Mock(side_effect=[requests.Timeout("https://example.invalid/?signature=fixture"),
                             reply(raw, code="20000000")])
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    storage = private()
    chunk.update(storage=storage, context="游戏录播", terms=["兔白"])
    with pytest.raises(RuntimeError) as exc:
        seed.transcribe(**chunk)
    assert "signature" not in str(exc.value)
    assert not storage.delete_object.called
    result = seed.transcribe(**chunk)
    assert result["words"] == [dict(text="喂", start=.11, end=.29, speaker="0")]
    assert seed.transcribe(**chunk) == result
    storage.upload_audio.assert_called_once()
    storage.delete_object.assert_called_once()
    submit, query = post.call_args_list
    assert submit.args[0] == seed.URL and query.args[0] == seed.BASE + "/query"
    assert submit.kwargs["headers"] == query.kwargs["headers"]
    assert submit.kwargs["headers"]["X-Api-Resource-Id"] == "volc.seedasr.auc"
    assert submit.kwargs["headers"]["X-Api-Request-Id"] == result["request_id"]
    assert query.kwargs["json"] == {}
    req = submit.kwargs["json"]["request"]
    assert not req["enable_itn"] and not req["enable_ddc"] and req["enable_speaker_info"]
    assert json.loads(req["corpus"]["context"])["hotwords"] == [{"word": "兔白"}]
    receipt = chunk["checkpoint"].read_text("utf8")
    assert "signature" not in receipt and "synthetic-only" not in receipt


def test_seed_cancel_then_silence(monkeypatch, chunk):
    post = Mock(side_effect=[reply(code="20000000"), reply(code="20000002"), reply(code="20000003")])
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    chunk.update(storage=private(), cancel=lambda: post.call_count == 2)
    with pytest.raises(InterruptedError):
        seed.transcribe(**chunk)
    assert not chunk["storage"].delete_object.called
    chunk["cancel"] = lambda: False
    assert seed.transcribe(**chunk)["text"] == ""
    assert [c.args[0].rsplit("/", 1)[-1] for c in post.call_args_list] == ["submit", "query", "query"]


def test_block_unsafe_or_unsupported_inputs(chunk):
    with pytest.raises(ValueError):
        seed.transcribe(**chunk)
    with pytest.raises(ValueError):
        seed.parameters("auto", ["提示词"], False)
    assert seed.parameters("auto", [], False)["request"]["enable_auto_lang"]
    with pytest.raises(ValueError):
        scribe.parameters("zh", ["x" * 51], False)
    with pytest.raises(ValueError):
        scribe.parameters("auto", [], True, secondary_language_codes=["en"])
    with pytest.raises(TimeoutError):
        scribe.transcribe(**chunk, timeout=0)
    assert not chunk["checkpoint"].exists()


@pytest.mark.parametrize("provider", [seed, scribe])
def test_throttle_does_not_automatically_resubmit(monkeypatch, chunk, provider):
    storage = private()
    post = Mock(return_value=reply(status=429))
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    with pytest.raises(recorded_job.Rejected):
        provider.transcribe(**chunk, storage=storage)
    post.assert_called_once()
    if provider is seed:
        storage.delete_object.assert_called_once()
        post.side_effect = [reply(code="20000000"), reply(code="20000003")]
    else:
        post.return_value = reply(speech())
    assert provider.transcribe(**chunk, storage=storage)["text"] in ("", "啊")


@pytest.mark.parametrize("cancel", [False, True])
def test_failed_oss_preflight_cleanup(monkeypatch, chunk, cancel):
    storage = private()
    if not cancel:
        storage.verify_download_url.side_effect = TimeoutError("https://a.invalid/?signature=hidden")
    else:
        chunk.update(cancel=lambda: bool(storage.verify_download_url.called))
    storage.delete_object.side_effect = TimeoutError("secret from storage")
    post = Mock()
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    with pytest.raises((RuntimeError, InterruptedError)) as exc:
        seed.transcribe(**chunk, storage=storage)
    assert "hidden" not in str(exc.value) and "secret" not in str(exc.value)
    assert not chunk["checkpoint"].exists()
    post.assert_not_called()
    storage.delete_object.assert_called_once()


def test_seed_language_codes():
    assert len(seed.LANGUAGES) == 103
    for lang in ("zh", "yue", "ja", "en", "fil"):
        assert seed.parameters(lang, [], False)["audio"]["language"] == lang
    with pytest.raises(ValueError):
        seed.parameters("zh-CN", [], False)


@pytest.mark.parametrize("sensitive", ["synthetic-only", "https%3A%2F%2Fa.invalid%2Fx%3Fsign%3Dvalue"])
def test_sensitive_reflection(monkeypatch, chunk, sensitive):
    post = Mock(return_value=reply(dict(speech(), metadata=sensitive)))
    monkeypatch.setattr(recorded_job, "post_streaming", post)
    with pytest.raises(RuntimeError):
        scribe.transcribe(**chunk)
    assert sensitive not in chunk["checkpoint"].read_text()
