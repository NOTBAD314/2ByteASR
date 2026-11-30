"""Long DeepSeek answers get a wider timeout without invalidating cached results (2026-11-30)."""
from dataclasses import replace

from twobyteasr.providers.asr_provider_snapshot import ProviderSnapshot, TimeoutPolicy, output_scaled_timeout


def test_budget_grows_with_output_tokens_up_to_ceiling():
    assert output_scaled_timeout(1000).total == 120
    assert output_scaled_timeout(4000).total == 160
    big = output_scaled_timeout(10000)
    assert big.total == 300 and big.queue == 300
    assert big.connect == 10 and big.read_idle == 120
    assert output_scaled_timeout(None).total == 120
    assert output_scaled_timeout('bad').total == 120


def _snapshot(**extra):
    return ProviderSnapshot(provider='deepseek', profile_id='deepseek', profile_revision='r', model='deepseek-chat',
                            kind='http', transport='openai_compatible', endpoint_identity='https://api.deepseek.com/v1',
                            protocol='chat_completions', capabilities=('text',), **extra)


def test_scaled_policy_keeps_the_cache_identity():
    before = _snapshot()                                       # what older versions resolved
    after = _snapshot(timeout_policy=output_scaled_timeout(10000), identity_timeout_policy=TimeoutPolicy())
    assert after.timeout_policy.total == 300
    assert after.fingerprint == before.fingerprint
    explicit = _snapshot(timeout_policy=TimeoutPolicy(total=60))
    assert explicit.fingerprint != before.fingerprint         # an explicit policy still counts


def test_resolved_snapshot_uses_scaled_budget():
    import subtitle_core as core
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    settings = {'models': {'group_provider': 'deepseek', 'group_model': 'deepseek-chat',
                           'group_transport': 'openai_compatible', 'group_base_url': 'https://api.deepseek.com/v1',
                           'group_max_output_tokens': 10000}}
    snapshot = resolve_provider_snapshot({**core.RUNTIME_SETTINGS, **settings}, stage='group')
    assert snapshot.timeout_policy.total == output_scaled_timeout(snapshot.max_output_tokens).total
    assert replace(snapshot, timeout_policy=TimeoutPolicy()).fingerprint == snapshot.fingerprint


def test_bunny_explains_timeout_with_balance():
    from twobyteasr.app import bunny_troubleshoot as bt
    entry = next(item for item in bt.TROUBLE if 'ai_timeout_with_balance' in str(item))
    text = str(entry)
    assert '连接超时' in text and '请求超时' in text and 'stream' in text
