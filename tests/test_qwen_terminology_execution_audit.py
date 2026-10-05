"""Execute the source Qwen branch with an owned model double, without weights."""
from types import SimpleNamespace

import numpy as np


def test_source_qwen_context_audit_does_not_shadow_runtime_recorder(monkeypatch, tmp_path):
    from twobyteasr import asr, cache

    events = []
    requests = []
    context = "用户已确认的专名写法：autumn、DB CHICHOO。"
    chunk = dict(start=0.0, end=1.0, audio=(np.zeros(16000, dtype=np.float32), 16000))

    class Model:
        def transcribe(self, **kwargs):
            requests.append(kwargs)
            return [SimpleNamespace(text="autumn在这个位置", confidence=0.8)]

    monkeypatch.setattr(asr, "_legacy_runtime_value", lambda name, default: {"USE_QWEN_ASR_REFERENCE": True, "QWEN_ASR_BACKEND": "local"}.get(name, default))
    monkeypatch.setattr(asr, "build_qwen_asr_chunks", lambda *a, **k: [chunk])
    monkeypatch.setattr(asr, "build_qwen_asr_context", lambda path: context)
    monkeypatch.setattr(asr, "load_qwen_asr_model", Model)
    monkeypatch.setattr(asr, "resolve_qwen_asr_local_source", lambda: str(tmp_path))
    monkeypatch.setattr(asr, "_qwen_model_is_session_owned", lambda model: True)
    monkeypatch.setattr(asr, "_raise_if_queue_cancelled", lambda: None)
    monkeypatch.setattr(asr.sys, "frozen", False, raising=False)
    monkeypatch.setattr(cache, "record_run_event", lambda event, **payload: events.append((event, payload)))

    rows = asr.transcribe_qwen_reference(str(tmp_path/"source.wav"), [dict(start=0.0, end=1.0)], chunk["audio"][0])

    assert rows and rows[0]["text"] == "autumn在这个位置"
    assert requests[0]["context"] == [context]
    assert events[0][0] == "asr_terminology_input"
    assert events[0][1]["context_sent"] is True
    assert events[-1][0] == "QWEN_RUNTIME"
    assert events[-1][1]["QWEN_PARSED_RESULT_COUNT"] == 1


def test_moss_audit_observes_actual_processor_audio_without_second_decode():
    from moss_worker import AudioInputAudit

    waveform = np.zeros(1082453, dtype=np.float32)
    calls = []
    observations = []

    class Processor:
        feature_extractor = SimpleNamespace(sampling_rate=16000)
        def apply_chat_template(self, *args, **kwargs): return "original-template"
        def __call__(self, **kwargs):
            calls.append(kwargs)
            return "original-features"

    audit = AudioInputAudit(Processor(), observations.append)
    assert audit.apply_chat_template([]) == "original-template"
    assert audit(text="original", audio=[waveform]) == "original-features"
    assert audit(text="original", audio=[waveform]) == "original-features"
    assert calls[0]["audio"][0] is waveform
    assert len(observations) == 1
    assert observations[0]["sample_counts"] == [1082453]
    assert observations[0]["audio_seconds"] == [67.6533125]
    assert observations[0]["clock"] == "decoded_pcm_samples"
