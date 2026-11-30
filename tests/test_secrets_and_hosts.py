import subtitle_core


def test_secret_loader_prefers_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test-env")
    monkeypatch.delenv("2BYTEASR_DASHSCOPE_API_KEY", raising=False)
    value = subtitle_core._load_secret_value("DASHSCOPE_API_KEY", "2BYTEASR_DASHSCOPE_API_KEY")
    assert value == "sk-test-env"


def test_require_runtime_secrets_raises_when_missing(monkeypatch):
    monkeypatch.setattr(subtitle_core, "get_dashscope_api_key", lambda: "")
    try:
        subtitle_core.require_runtime_secrets(require_dashscope=True, require_hf=False)
        assert False, "expected RuntimeError"
    except RuntimeError as exc:
        assert "DASHSCOPE_API_KEY" in str(exc)


def test_host_registry_loader_handles_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(subtitle_core, "HOST_VOICEPRINT_REGISTRY_PATH", str(tmp_path / "missing.json"))
    payload = subtitle_core.load_host_voiceprint_registry()
    assert payload["hosts"] == []


def test_describe_secret_source_reports_source_without_leaking_key(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-ws-ABCDEFGHxxxxYYYY")
    source = subtitle_core.describe_secret_source()
    assert source.startswith("env:")
    assert "ABCDEFGH" not in source and "YYYY" not in source
    # 明文只能通过专门的读取函数拿到，并必须经过掩码展示。
    masked = subtitle_core.mask_api_key(subtitle_core._load_secret_value("DASHSCOPE_API_KEY"))
    assert "ABCD" in masked or "sk-ws-" in masked
    assert "YYYY" in masked
def test_provider_fallback_search_reads_one_store_snapshot_per_call(monkeypatch):
    from twobyteasr.providers import llm_config
    calls=[]
    def fixture_store():
        calls.append(1)
        return {'GROUP_LLM_API_KEY':'fixture-'+str(len(calls))}
    monkeypatch.setattr(llm_config,'_read_secrets',fixture_store)
    for name in ('QWEN_ASR_API_KEY','DASHSCOPE_API_KEY','2BYTEASR_DASHSCOPE_API_KEY','POLISH_LLM_API_KEY'):
        monkeypatch.delenv(name,raising=False)
    assert llm_config.read_api_key('dashscope','https://example.invalid')[0]=='fixture-1'
    assert llm_config.read_api_key('dashscope','https://example.invalid')[0]=='fixture-2'
    assert len(calls)==2
