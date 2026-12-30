"""模型清單只屬於給出它的那個位址；CLI 的「預設模型」不沿用之前的名稱；排隊中的請求也能馬上取消。"""
import copy
import threading
import time

import pytest

from tests.two_ai_ports import MODEL, TwoPorts, role
from twobyteasr.providers import llm_config, model_discovery, provider_service
from twobyteasr.providers.ai_providers import provider_for_stage
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot

QUESTION = [{'role': 'user', 'content': '這是一句占位的話'}]


@pytest.fixture
def ports(monkeypatch):
    """The two services, and a request broker of the test's own with room for two requests at a time."""
    llm_config._discovered_service_models.clear()
    model_discovery._cache.clear()
    broker = provider_service.ProviderService(workers=2)
    monkeypatch.setattr(provider_service, 'GLOBAL_PROVIDER_SERVICE', broker)
    ports = TwoPorts()
    yield ports
    ports.gate.set()
    broker.shutdown()
    ports.close()
    llm_config._discovered_service_models.clear()
    model_discovery._cache.clear()


@pytest.fixture
def save(ports):
    """The settings page of a new installation: saves both roles and returns the settings the next task gets."""
    import subtitle_core
    from twobyteasr.app.ui import persist_ai_configuration
    from twobyteasr.storage.settings import DEFAULT_SETTINGS, save_runtime_settings
    before = subtitle_core.RUNTIME_SETTINGS
    subtitle_core.RUNTIME_SETTINGS = copy.deepcopy(DEFAULT_SETTINGS)
    def save(polish=None, group=None, **switches):
        persist_ai_configuration(subtitle_core, polish or role(ports.base('B')), group or role(ports.base('A')),
                                 unified=False, share_key=False, require_ready=False, **switches)
        return copy.deepcopy(subtitle_core.RUNTIME_SETTINGS)
    yield save
    save_runtime_settings(before)
    subtitle_core.RUNTIME_SETTINGS = before


@pytest.mark.parametrize('asked', [('polish', 'group'), ('group', 'polish')], ids='-'.join)
def test_each_service_is_asked_for_a_model_of_its_own_list(ports, save, asked):
    """Correction is off and has no model chosen. AI clean-up uses its service all the same, with the first model
    of the list; the list of the other port is not its list."""
    ports.models = {'A': ['only-on-A', MODEL], 'B': ['only-on-B', MODEL]}
    settings = save(polish=role(ports.base('B'), model=''), enable_ai_polish=False)
    for stage in asked:
        provider_service.GLOBAL_PROVIDER_SERVICE.discover_models(copy.deepcopy(settings), stage, refresh=True)
    provider_for_stage(settings, 'polish').complete(QUESTION, max_tokens=50, timeout=20)
    assert {(post.port, post.model) for post in ports.posts} == {('B', 'only-on-B')}


@pytest.mark.parametrize('stage', ['polish', 'group'])
def test_the_default_model_of_a_cli_is_not_the_name_used_before(save, stage):
    """Nothing is asked here: the CLI account is only chosen, never started."""
    def model(**changed):
        return resolve_provider_snapshot(save(**changed), stage=stage).model
    assert model() == MODEL
    assert model(**{stage: role(service='claude_code_cli', model='sonnet')}) == 'sonnet'
    assert model(**{stage: role(service='claude_code_cli', model='')}) == ''
    assert model() == MODEL


@pytest.mark.parametrize('call', ['complete', 'structured_complete'])
def test_a_cancel_is_seen_while_the_request_waits_for_its_turn(ports, save, call):
    settings = save()
    def ask(cancelled=None):
        client = provider_for_stage(settings, 'polish')
        try:
            if call == 'complete':
                return client.complete(QUESTION, max_tokens=50, timeout=30, cancel_check=cancelled)
            return client.structured_complete(QUESTION, {'type': 'object'}, max_tokens=50, timeout=30, cancel_check=cancelled)
        except Exception as error:
            return error
    ask()                                                       # the first use also checks the connection
    before = len(ports.posts)
    ports.gate.clear()                                          # both places are taken, and stay so until the end
    crowd = [threading.Thread(target=ask, daemon=True) for _ in range(2)]
    for thread in crowd:
        thread.start()
    until = time.monotonic() + 20
    while len(ports.posts) < before + 2:
        assert time.monotonic() < until, 'the first two requests did not arrive'
        time.sleep(.01)
    stop, answer = threading.Event(), []
    waiting = threading.Thread(target=lambda: answer.append(ask(stop.is_set)), daemon=True)
    waiting.start()
    time.sleep(.3)
    assert not answer and len(ports.posts) == before + 2, 'the third request did not have to wait'
    stop.set()
    waiting.join(10)
    in_time = list(answer)
    ports.gate.set()
    for thread in (*crowd, waiting):
        thread.join(30)
    assert in_time, 'the cancel was not seen before the requests in front of it had ended'
    assert getattr(in_time[0], 'category', '') == 'cancelled'
    assert len(ports.posts) == before + 2, 'a cancelled request was sent all the same'
