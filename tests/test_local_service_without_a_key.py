"""A service on this computer is ready without a key; one on the internet is not (QA F08, 2026-12-26)."""
import pytest

from twobyteasr.providers import provider_registry


@pytest.mark.parametrize('url, key, ready', [
    ('http://127.0.0.1:11434/v1', '', True),
    ('http://localhost:8080/v1', '', True),
    ('https://api.example.com/v1', '', False),
    ('https://api.example.com/v1', 'sk-test', True),
])
def test_only_a_service_elsewhere_needs_a_key(monkeypatch, url, key, ready):
    monkeypatch.setattr(provider_registry, 'active_service_values', lambda *a, **k: dict(service='custom', provider='custom', transport='openai_compatible'))
    monkeypatch.setattr(provider_registry, 'endpoint_from_settings', lambda *a, **k: dict(provider='custom', base_url=url, api_key=key, model='m'))
    assert provider_registry.GLOBAL_PROVIDER_REGISTRY.selection({}, stage='translation').credential_ready is ready
