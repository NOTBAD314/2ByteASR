"""How often one question leaves the program when the service has no room, and how long it waits in between."""
import threading
import time

import pytest

from scripts.fault_ai_service import FaultAIService
from twobyteasr.providers.provider_service import ProviderService

QUESTION = [dict(role='user', content='one')]


@pytest.fixture
def service(monkeypatch):
    made = FaultAIService()
    for name, value in made.environment().items():
        monkeypatch.setenv(name, value)
    yield made
    made.close()


@pytest.fixture
def client(service):
    broker = ProviderService()
    yield broker.client_for_stage(service.settings(), 'polish')
    broker.shutdown(timeout=1)


def times(service):
    return sorted(at for row in service.ledger.values() for at in row['at'])


def test_the_wait_the_service_asks_for_is_kept(service, client):
    service.plan = ['status:429:2']
    assert client.complete(QUESTION, timeout=30)
    first, second = times(service)
    assert 2. <= second - first < 4.


def test_a_feature_that_repeats_its_question_is_not_doubled(service, client):
    service.weather = lambda *_: 'status:429:1'
    for _ in range(3):
        with pytest.raises(Exception):
            client.complete(QUESTION, timeout=30)
    assert service.came == 4                    # 2 for the first try, then one for each; it was 6, without a pause


def test_no_time_left_is_no_reason_to_send_at_once(service, client):
    service.weather = lambda *_: 'status:429:20'
    began = time.monotonic()
    with pytest.raises(Exception) as told:
        client.complete(QUESTION, timeout=5)
    assert told.value.category == 'rate_limited' and service.came == 1 and time.monotonic() - began < 3


def test_a_stop_ends_the_pause(service, client):
    from twobyteasr.providers import ai_journal
    service.weather = lambda *_: 'status:429:15'
    stop, ended = threading.Event(), []

    def run():
        try:
            with ai_journal.keeping('test', run='a'):
                client.complete(QUESTION, timeout=60, cancel_check=stop.is_set)
        except Exception as error:
            ended.append((error.category, time.monotonic()))
    beside = threading.Thread(target=run)
    beside.start()
    while service.came < 1:
        time.sleep(.02)
    time.sleep(.3)
    at = time.monotonic()
    stop.set()
    beside.join(5)
    assert ended[0][0] == 'cancelled' and ended[0][1] - at < 1 and service.came == 1


def test_another_question_keeps_its_second_try(service, client):
    service.plan = ['status:429:1', 'status:429:1', 'status:429:1', 'ok']
    with pytest.raises(Exception):
        client.complete(QUESTION, timeout=30)
    assert client.complete([dict(role='user', content='two')], timeout=30) and service.came == 4
