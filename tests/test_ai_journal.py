"""A paid request is written down before it leaves, its answer before it is used, and the same question is asked once."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from scripts.fault_ai_service import FaultAIService
from twobyteasr.providers import ai_journal
from twobyteasr.providers.provider_service import ProviderService

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def service(monkeypatch, tmp_path):
    made = FaultAIService()
    for name, value in made.environment().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(ai_journal, 'path', lambda: tmp_path/'answers.sqlite3')
    yield made
    made.close()


@pytest.fixture
def client(service):
    broker = ProviderService()
    yield broker.client_for_stage(service.settings(), 'polish')
    broker.shutdown(timeout=1)


def ask(client, words, run, *, check=json.loads, fresh=False, **options):
    with ai_journal.keeping('test', run=run, fresh=fresh):
        return check(client.complete([dict(role='user', content=words)], timeout=20, response_format={'type': 'json_object'}, **options))


def until(what, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not what():
        time.sleep(.02)
    return bool(what())


def counts(job=None):
    return {name: count for name, count in ai_journal.journal().summary(job)['states'].items() if count}


def test_the_same_question_is_paid_for_once(service, client):
    first = ask(client, 'one', 'a')
    assert ask(client, 'one', 'b') == first and service.came == 1
    assert ask(client, 'two', 'b') != first and service.came == 2
    assert ask(client, 'one', 'c') == first and service.came == 2
    assert counts() == dict(accepted=2) and ai_journal.journal().summary()['reused'] == 2


@pytest.mark.parametrize('change, asked_again', [
    (dict(batch_index=7), False), (dict(timeout=9), False), (dict(stage='polished'), False), (dict(operation_kind='polish'), False),
    (dict(temperature=.7), True), (dict(max_tokens=99), True), (dict(enable_thinking=True), True)])
def test_what_belongs_to_a_question(service, client, change, asked_again):
    ask(client, 'one', 'a')
    with ai_journal.keeping('test', run='b'):
        client.complete([dict(role='user', content='one')], **{'timeout': 20, 'response_format': {'type': 'json_object'}, **change})
    assert service.came == 1 + asked_again


def test_another_model_is_another_question_and_another_key_is_not(service, client, monkeypatch):
    ask(client, 'one', 'a')
    broker = ProviderService()
    settings = service.settings()
    settings['models'].update(polish_model='another-model')
    settings['models']['provider_profiles']['custom']['model'] = 'another-model'
    ask(broker.client_for_stage(settings, 'polish'), 'one', 'b')
    assert service.came == 2
    for name, value in service.environment('a-new-key').items():
        monkeypatch.setenv(name, value)
    ask(ProviderService().client_for_stage(service.settings(), 'polish'), 'one', 'c')
    assert service.came == 2


def test_two_votes_stay_two_votes(service, client):
    turn = iter(range(100))
    service.answer = lambda _messages, _name: json.dumps(dict(vote=next(turn)))
    votes = [ask(client, 'one', 'a')['vote'] for _ in range(2)]
    assert votes == [0, 1]
    assert [ask(client, 'one', 'b')['vote'] for _ in range(3)] == [0, 1, 2] and service.came == 3


def test_an_answer_that_could_not_be_used_is_never_given_again(service, client):
    service.plan = ['garbage']
    with pytest.raises(ValueError):
        ask(client, 'one', 'a')
    assert ask(client, 'one', 'a')['question'] and service.came == 2         # its own retry
    assert ask(client, 'one', 'b')['question'] and service.came == 2         # gets the good one at once
    assert counts() == dict(accepted=1, rejected=1)


def test_a_stop_ends_the_wait_and_keeps_the_answer(service, client):
    service.gate.clear()
    stop, seen = threading.Event(), []

    def run():
        try:
            ask(client, 'one', 'a', cancel_check=stop.is_set)
        except Exception as error:
            seen.append((getattr(error, 'category', ''), time.monotonic()))
    beside = threading.Thread(target=run)
    beside.start()
    assert until(lambda: service.came)
    asked_at = time.monotonic()
    stop.set()
    beside.join(3)
    assert seen and seen[0][0] == 'cancelled' and seen[0][1] - asked_at < 1
    waiting = []
    after = threading.Thread(target=lambda: waiting.append(ask(client, 'one', 'b')))
    after.start()
    time.sleep(.4)
    assert service.came == 1 and not waiting                    # started again: it waits for the one on its way
    service.gate.set()
    after.join(10)
    assert waiting[0]['question'] and service.came == 1


def test_one_refused_batch_costs_the_others_nothing(service, client):
    service.weather = lambda name, _turn: 'status:402' if name == refused else 'slow:0.4'
    from scripts.fault_ai_service import digest
    refused = digest([dict(role='user', content='batch 0')])
    abort, results = threading.Event(), {}

    def run(index, name):
        try:
            results[name, index] = ask(client, f'batch {index}', name, cancel_check=abort.is_set)
        except Exception as error:
            results[name, index] = getattr(error, 'category', '')
            abort.set()
    threads = [threading.Thread(target=run, args=(index, 'a')) for index in range(4)]
    for thread in threads[1:]:
        thread.start()
    assert until(lambda: service.came == 3)
    threads[0].start()
    for thread in threads:
        thread.join(10)
    assert results['a', 0] == 'quota_exhausted' and until(lambda: counts().get('received', 0) + counts().get('accepted', 0) == 3)
    abort.clear()
    service.weather = lambda *_: 'ok'
    for index in range(4):
        run(index, 'b')
    assert all(isinstance(results['b', index], dict) for index in range(4)) and service.came == 5
    assert counts().get('refused') == 1


def test_asked_again_on_purpose_replaces_what_is_on_record(service, client):
    turn = iter(range(100))
    service.answer = lambda _messages, _name: json.dumps(dict(turn=next(turn)))
    assert ask(client, 'one', 'a')['turn'] == 0
    service.plan = ['status:400']
    with pytest.raises(Exception):
        ask(client, 'one', 'b', fresh=True)
    assert ask(client, 'one', 'c')['turn'] == 0                 # nothing new came: the old one is still good
    assert ask(client, 'one', 'd', fresh=True)['turn'] == 1
    assert ask(client, 'one', 'e')['turn'] == 1


def test_a_feature_that_does_not_take_part_works_as_before(service, client):
    for _ in range(2):
        client.complete([dict(role='user', content='one')], timeout=20)
    assert service.came == 2 and not ai_journal.path().exists()


def test_the_file_holds_no_question_and_no_key(service, client):
    ask(client, '秘密的原文 secret words', 'a')
    said = b''.join(path.read_bytes() for path in ai_journal.path().parent.glob('answers.sqlite3*'))
    assert '秘密的原文'.encode() not in said and b'secret words' not in said and b'local-not-a-secret' not in said


@pytest.mark.parametrize('trouble', ['damaged', 'no folder', 'newer'])
def test_without_a_usable_file_the_program_still_asks(service, client, monkeypatch, tmp_path, trouble):
    if trouble == 'damaged':
        ai_journal.path().write_bytes(b'not a database at all' * 100)
    elif trouble == 'no folder':
        (tmp_path/'a file').write_text('x')
        monkeypatch.setattr(ai_journal, 'path', lambda: tmp_path/'a file'/'answers.sqlite3')
    else:
        import sqlite3
        base = sqlite3.connect(ai_journal.path())
        base.execute('PRAGMA user_version=99')
        base.close()
    assert ask(client, 'one', 'a')['question']
    if trouble == 'damaged':
        assert ask(client, 'one', 'b')['question'] and service.came == 1
        assert [path.name for path in tmp_path.glob('*.damaged-*')]


@pytest.mark.parametrize('kind', ['half_emoji', 'ok'])
def test_any_letters_can_be_kept(service, client, kind):
    service.plan = [kind]
    with ai_journal.keeping('test', run='a'):
        first = client.complete([dict(role='user', content='one')], timeout=20)
    with ai_journal.keeping('test', run='b'):
        assert client.complete([dict(role='user', content='one')], timeout=20) == first and service.came == 1


CHILD = '''
import sys, json
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from twobyteasr.providers import ai_journal
from twobyteasr.providers.provider_service import ProviderService
ai_journal.path = lambda: Path(sys.argv[2])
client = ProviderService().client_for_stage(json.loads(sys.argv[3]), 'polish')
with ai_journal.keeping('test', run=sys.argv[4]):
    print(client.complete([dict(role='user', content='one')], timeout=20, response_format={'type': 'json_object'}), flush=True)
'''


def child(service, run):
    return subprocess.Popen([sys.executable, '-X', 'utf8', '-c', CHILD, str(ROOT), str(ai_journal.path()), json.dumps(service.settings()), run],
                            env={**os.environ, **service.environment()}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def test_another_program_uses_the_answer(service, client):
    first = child(service, 'a')
    said = json.loads(first.communicate(timeout=60)[0].decode().splitlines()[-1])
    assert ask(client, 'one', 'b') == said and service.came == 1


def test_a_program_killed_while_the_request_was_out(service, client):
    """Nobody can tell whether that one was billed: it is said so, and asked again."""
    service.gate.clear()
    first = child(service, 'a')
    assert until(lambda: service.came, 60)
    first.kill()
    first.wait(10)
    service.gate.set()
    assert ai_journal.journal().summary()['states']['unknown'] == 1
    assert ask(client, 'one', 'b')['question'] and service.came == 2
    assert counts() == dict(unknown=1, accepted=1)


def test_old_answers_go(service, client):
    for index in range(6):
        ask(client, f'question {index}', 'a')
    book = ai_journal.journal()
    assert book.tidy() == 0
    assert book.tidy(most=1200) > 0 and 0 < sum(counts().values()) < 6
    assert book.tidy(now=time.time() + 100 * 86400) > 0 and counts() == {}


def test_a_number_used_again_by_another_program_is_not_that_program():
    import psutil
    here = psutil.Process(os.getppid())
    began = round(here.create_time() * 1000)
    assert ai_journal.alive(f'{here.pid}-{began}') and not ai_journal.alive(f'{here.pid}-{began - 60000}')


def test_an_answer_that_came_too_late_is_there_when_the_same_run_asks_again(service, client):
    """A busy computer: the wait ended, the answer came after it. Its own second try does not pay for another."""
    service.plan = ['slow:2.5']
    with pytest.raises(Exception) as told:
        with ai_journal.keeping('test', run='a'):
            client.complete([dict(role='user', content='one')], timeout=1, response_format={'type': 'json_object'})
    assert 'timeout' in ai_journal._said(told.value).lower()
    assert ask(client, 'one', 'a')['question']
    came = service.came
    assert ask(client, 'one', 'b')['question'] and service.came == came


def test_an_answer_from_the_record_that_reached_nobody_was_not_given(service, client):
    ask(client, 'one', 'a')
    book = ai_journal.journal()
    keep = ai_journal._Keep('test', False, 'b', 'b')
    broker = client._service
    runtime = broker._runtime_for(service.settings(), 'polish', None)
    options = dict(response_format={'type': 'json_object'}, max_tokens=3500, temperature=.2)
    first = ai_journal.take(keep, [dict(role='user', content='one')], None, options, runtime.adapter, runtime.transport, seconds=5)
    assert first.reused
    first.give_back('b')
    assert ask(client, 'one', 'b')['question'] and service.came == 1 and book.summary()['reused'] == 1


def test_a_run_that_stopped_waiting_finds_its_own_request(service, client):
    service.gate.clear()
    stop, ended = threading.Event(), []

    def run():
        try:
            ask(client, 'one', 'a', cancel_check=stop.is_set)
        except Exception as error:
            ended.append(error.category)
    first = threading.Thread(target=run)
    first.start()
    assert until(lambda: service.came)
    stop.set()
    first.join(5)
    threading.Timer(.5, service.gate.set).start()
    assert ended == ['cancelled'] and ask(client, 'one', 'a')['question'] and service.came == 1


@pytest.mark.parametrize('kind, state', [('status:401', 'refused'), ('status:403', 'refused'), ('status:402', 'refused'), ('status:429:30', 'refused'),
                                         ('status:500', 'failed'), ('hang_up', 'unknown'), ('half', 'failed'), ('cut', 'failed'), ('empty', 'failed'),
                                         ('garbage', 'rejected'), ('silent:4', 'unknown'), ('twice', 'rejected'), ('wrong_id', 'rejected')])
def test_what_is_written_down_about_each_kind_of_failure(service, client, kind, state):
    """Refused at the door, failed, unusable and "nobody can tell" are four things, not one."""
    from scripts.fault_ai_service import digest
    service.weather = lambda *_: kind
    asked = [dict(role='user', content='one')]
    with pytest.raises(Exception):
        with ai_journal.keeping('test', run='a'):
            said = json.loads(client.complete(asked, timeout=2, response_format={'type': 'json_object'}))
            assert said['question'] == digest(asked)
    assert until(lambda: 'submitted' not in counts()) and set(counts()) == {state}, counts()
    service.weather = lambda *_: 'ok'
    assert ask(ProviderService().client_for_stage(service.settings(), 'polish'), 'one', 'b')['question']


# -- faults an independent review found, 2026-12-26 ------------------------------------------------------------------

def test_after_waiting_for_another_run_a_request_has_all_of_its_own_time(service, client):
    service.plan = ['silent:4']
    stop = threading.Event()

    def run():
        with pytest.raises(Exception):
            ask(client, 'one', 'a', cancel_check=stop.is_set)
    first = threading.Thread(target=run)
    first.start()
    assert until(lambda: service.came)
    stop.set()
    first.join(5)
    service.weather = lambda *_: 'slow:3'
    with ai_journal.keeping('test', run='b'):
        said = client.concurrent_client().complete([dict(role='user', content='one')], timeout=6, response_format={'type': 'json_object'})
    assert json.loads(said)['question'] and service.came == 2


def test_stopped_requests_leave_the_places_to_others(service, monkeypatch):
    broker = ProviderService(workers=2)
    client = broker.client_for_stage(service.settings(), 'polish')
    ask(client, 'warm', 'z')
    service.weather = lambda *_: 'slow:6'
    stop = threading.Event()

    def run(number):
        with pytest.raises(Exception):
            ask(client.concurrent_client(), f'question {number}', 'a', cancel_check=stop.is_set)
    threads = [threading.Thread(target=run, args=(number,)) for number in range(2)]
    for thread in threads:
        thread.start()
    assert until(lambda: service.came == 3)
    stop.set()
    for thread in threads:
        thread.join(5)
    service.weather = lambda *_: 'ok'
    began = time.monotonic()
    assert client.concurrent_client().complete([dict(role='user', content='another feature')], timeout=10)
    assert time.monotonic() - began < 3
    assert until(lambda: counts().get('received') == 2, 15)       # and both were seen to their end
    broker.shutdown(timeout=1)


def test_a_check_that_raises_instead_of_answering_is_a_stop_too(service, client):
    from twobyteasr.recognition.service import CancelledError
    service.gate.clear()
    stop, ended = threading.Event(), []

    def check():
        if stop.is_set():
            raise CancelledError('stopped')

    def run():
        try:
            ask(client, 'one', 'a', cancel_check=check)
        except Exception as error:
            ended.append(error)
    first = threading.Thread(target=run)
    first.start()
    assert until(lambda: service.came)
    stop.set()
    first.join(5)
    service.gate.set()
    assert ended and until(lambda: counts() == dict(received=1))
    assert ask(client, 'one', 'b')['question'] and service.came == 1


def test_a_busy_file_holds_up_neither_the_answer_nor_the_next_run(service, client):
    import sqlite3
    ask(client, 'warm', 'z')
    service.weather = lambda *_: 'slow:1'
    free = threading.Event()

    def hold():
        until(lambda: service.came == 2)
        time.sleep(.3)
        base = sqlite3.connect(ai_journal.path(), isolation_level=None)
        base.execute('BEGIN IMMEDIATE')
        free.wait(30)
        base.execute('ROLLBACK')
        base.close()
    beside = threading.Thread(target=hold)
    beside.start()
    began = time.monotonic()
    assert ask(client, 'one', 'a')['question'] and time.monotonic() - began < 14
    free.set()
    beside.join()
    assert ask(client, 'one', 'b')['question'] and service.came == 2


def test_a_file_that_may_only_be_read_is_not_a_damaged_one(service, client, tmp_path):
    import sqlite3
    import stat
    ask(client, 'one', 'a')
    base = sqlite3.connect(ai_journal.path())
    base.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    base.close()
    ai_journal._books.clear()
    os.chmod(ai_journal.path(), stat.S_IREAD)
    try:
        assert ask(client, 'one', 'b')['question']
        assert not list(tmp_path.glob('*damaged*'))
    finally:
        for path in tmp_path.iterdir():
            os.chmod(path, stat.S_IWRITE)


def test_a_refresh_that_brought_nothing_usable_loses_nothing(service, client):
    ask(client, 'one', 'a')
    service.plan = ['garbage']
    with pytest.raises(ValueError):
        ask(client, 'one', 'b', fresh=True)
    came = service.came
    assert ask(client, 'one', 'c')['question'] and service.came == came


def test_two_votes_of_a_refresh_keep_their_order(service, client):
    turn = iter(range(100))
    service.answer = lambda _messages, _name: json.dumps(dict(vote=next(turn)))
    for run, fresh in (('a', False), ('b', True)):
        for _ in range(2):
            ask(client, 'one', run, fresh=fresh)
    assert [ask(client, 'one', 'c')['vote'] for _ in range(2)] == [2, 3] and service.came == 4


def test_a_button_pressed_again_and_again_gets_another_answer(service, client):
    turn = iter(range(100))
    service.answer = lambda _messages, _name: json.dumps(dict(turn=next(turn)))

    def press(again=False):
        with ai_journal.of_a_window(again), ai_journal.asking('test'):
            return json.loads(client.complete([dict(role='user', content='one')], timeout=20))['turn']
    assert [press() for _ in range(5)] == [0, 0, 1, 1, 2]
    assert press(again=True) == 3 and press() == 3


def test_old_answers_are_tidied_without_being_asked(service, client, monkeypatch):
    calls = []
    monkeypatch.setattr(ai_journal.Journal, '_housekeeping', lambda self: calls.append(self.path))
    ask(client, 'one', 'a')
    assert until(lambda: calls == [ai_journal.path()])


def test_what_never_left_the_program_is_not_a_failure_of_the_service(service, client, monkeypatch):
    service.close()                                             # nobody answers there any more: the question before the question fails
    with pytest.raises(Exception):
        ask(client, 'one', 'a')
    assert set(counts()) <= {'cancelled', 'failed'} and 'refused' not in counts() and service.came == 0


def test_the_wait_that_ended_while_the_answer_was_being_written(service, client):
    """The long experiment found it: the answer said "handed over" after the one who asked had gone."""
    book = ai_journal.journal()
    ticket = book.ask('key', {}, ai_journal._Keep('test', False, 'a', 'a'), seconds=5)
    ticket.leaves()
    ticket.left('a')
    ticket.received(dict(said=1), handed=True)              # decided a moment before
    again = book.ask('key', {}, ai_journal._Keep('test', False, 'a', 'a'), seconds=5)
    assert again.reused and again.answer == dict(said=1)


# -- the second review, of the repairs --------------------------------------------------------------------------------

def test_an_answer_that_comes_after_the_file_was_replaced_lands_in_no_other_row(service, client):
    book, keep = ai_journal.journal(), ai_journal._Keep('test', False, 'a', 'a')
    late = book.ask('A', {}, keep, seconds=5)
    late.leaves()
    book._ready = False
    book._set_aside()                                           # it was damaged meanwhile
    other = book.ask('C', {}, keep, seconds=5)
    late.received(dict(said='A'))
    other.received(dict(said='C'))
    assert book.ask('C', {}, ai_journal._Keep('test', False, 'b', 'b'), seconds=5).answer == dict(said='C')


def test_a_sound_file_is_not_put_aside_by_the_second_who_noticed(service, client, tmp_path):
    ask(client, 'one', 'a')
    ai_journal.journal().renew()
    assert not list(tmp_path.glob('*damaged*')) and ask(client, 'one', 'b')['question'] and service.came == 1


def test_a_file_that_was_deleted_is_made_again(service, client, tmp_path):
    ask(client, 'one', 'a')
    for path in tmp_path.glob('answers.sqlite3*'):
        path.unlink()
    ask(client, 'one', 'b')
    assert ask(client, 'one', 'c')['question'] and service.came == 2


def test_a_press_that_was_stopped_does_not_count(service, client):
    """Pressed and stopped twice, then to the end: nothing is paid for twice."""
    def press(questions, stop_after=99):
        with ai_journal.of_a_window():
            for number in range(questions):
                with ai_journal.asking('test'):
                    client.complete([dict(role='user', content=f'part {number}')], timeout=20, cancel_check=lambda number=number: number >= stop_after)
    for stop_after in (2, 3):
        with pytest.raises(Exception):
            press(5, stop_after)
    press(5)
    assert service.came == 5


def test_a_new_answer_that_was_asked_for_and_stopped_is_the_one_shown_next(service, client):
    turn = iter(range(100))
    service.answer = lambda _messages, _name: json.dumps(dict(turn=next(turn)))

    def press(again=False, **options):
        with ai_journal.of_a_window(again), ai_journal.asking('test'):
            return json.loads(client.complete([dict(role='user', content='one')], timeout=20, **options))['turn']
    assert press() == 0
    service.gate.clear()
    stop, ended = threading.Event(), []

    def beside():
        with pytest.raises(Exception):
            press(again=True, cancel_check=stop.is_set)
        ended.append(1)
    thread = threading.Thread(target=beside)
    thread.start()
    assert until(lambda: service.came == 2)
    stop.set()
    thread.join(5)
    threading.Timer(.5, service.gate.set).start()
    assert ended and press() == 1 and service.came == 2


def test_requests_that_go_on_alone_still_count_against_the_limit_the_service_named():
    from twobyteasr.providers.fair_request_queue import FairRequestQueue
    queue = FairRequestQueue(8)
    queue.accounts['a'] = dict(active=1, limit=8, ceiling=8, cooldown=0., successes=0, timeouts=0)
    queue.goes_on('a', 1)
    queue.goes_on('a', 1)
    queue.local.account = 'a'
    refused = RuntimeError('too many')
    refused.category = 'rate_limited'
    queue.task_done(error=refused)
    assert queue.accounts['a']['server_limit'] == 1             # three at once were too many
    for _ in range(3):
        queue.goes_on('a', -1)
    assert queue.accounts['a']['going_on'] == 0


def test_closing_waits_a_moment_for_a_request_that_goes_on_alone(service):
    broker = ProviderService(workers=2)
    client = broker.client_for_stage(service.settings(), 'polish')
    ask(client, 'warm', 'z')
    service.weather = lambda *_: 'slow:1.5'
    stop = threading.Event()

    def run():
        with pytest.raises(Exception):
            ask(client, 'one', 'a', cancel_check=stop.is_set)
    thread = threading.Thread(target=run)
    thread.start()
    assert until(lambda: service.came == 2)
    stop.set()
    thread.join(5)
    assert until(lambda: broker._alone) and broker.shutdown(timeout=4) and not broker._alone


def test_the_size_is_counted_in_bytes(service, client):
    book = ai_journal.journal()
    for number in range(6):
        ticket = book.ask(f'key {number}', {}, ai_journal._Keep('test', False, 'a', 'a'), seconds=5)
        ticket.received('字' * 1000)
    assert book.tidy(most=10_000) == 3                          # 3,302 bytes each: three fit
