"""2026-12-25: what crosses between the window and the writer is checked on arrival.

A cut through a caption with measured or rewritten words is worked out in Python and taken by Rust after checks of
its own. Every answer says which question it belongs to. A worker that dies is replaced without a trace."""
import copy
import json
import queue
from types import SimpleNamespace

import pytest

from tests.test_writer_matches_editor import do, film
from tests.writer_desk import Desk, needs_writer, same
from twobyteasr.studio.document_client import DocumentClient, WorkerLost, _transport

WRONG = {
    'an older text': lambda p: p['was'].__setitem__(2, 'stale'),
    'an older start': lambda p: p['was'].__setitem__(0, 1),
    'new words': lambda p: p['pieces'][0].__setitem__('text', 'HACK'),
    'outside its time': lambda p: p['pieces'][0].__setitem__('end_ms', 10**7),
    'before its time': lambda p: p['pieces'][0].__setitem__('start_ms', 0),
    'empty': lambda p: p['pieces'][0].__setitem__('text', ' '),
    'a time that is no whole number': lambda p: p['pieces'][0].__setitem__('start_ms', 1000.5),
    'a foreign id': lambda p: p['pieces'][0].__setitem__('id', 'b'),
    'no pieces': lambda p: p.__setitem__('pieces', []),
    'words of the text before': lambda p: p['pieces'][0].update(text=p['pieces'][0]['text'][:1], review=False),
    'a receipt of another text': lambda p: (p['pieces'][0]['receipt'].__setitem__('text', 'HACK'),
                                            p['pieces'][0].__setitem__('review', False)),
    'a word outside the text': lambda p: p['pieces'][0]['receipt'].__setitem__(
        'words', [dict(text='x', char_start=50, char_end=99, start_ms=1, end_ms=2)]),
}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    made = []

    def make(kind, name='p'):
        (tmp_path/name).mkdir()
        made.append(Desk(film(tmp_path/'film.mp4', kind), tmp_path/name/'t.2byteproj', rust=True))
        made[-1].save()
        return made[-1]
    yield make
    for one in made:
        one.close()


@pytest.mark.parametrize('what', WRONG)
def test_a_caption_worked_out_wrongly_is_refused(desk, what):
    from twobyteasr.timeline.native_projection import cut_captions
    d = desk('two voices')
    reason, said = cut_captions(d.project, 2500, 3500)
    assert not reason and said['settled']
    said = copy.deepcopy(said)
    WRONG[what](next(plan for plan in said['settled'].values() if len(plan['pieces'][0]['receipt']['text']) > 1))
    before = d.writer()
    with pytest.raises(RuntimeError):
        d.session.client.request('studio_native', parent=d.head, target='f'*32,
                                 command=dict(op='ripple', start=2500, end=3500, **said))
    same(before, d.writer())


ROUTE = [('range', 2000, 2000), ('retype', 1, 'New words'), ('split', 9000), ('undo',), ('redo',), ('undo',), ('undo',),
         ('translate', 0, 'New words'), ('range', 900, 5000), ('undo',), ('redo',), ('divide', 0), ('save',), ('undo',), ('save',)]
CHANGING = ('studio_native', 'studio_edit', 'studio_checkout', 'studio_freeze')


@pytest.mark.parametrize('kind', ['translated', 'two voices'])
@pytest.mark.parametrize('heard', ['before it did the work', 'after it did, unheard'])
def test_the_writer_may_die_at_any_request(desk, monkeypatch, kind, heard):
    calm, wanted = desk(kind, 'calm'), []
    for step in ROUTE:
        wanted.append((do(calm, step), calm.meaning()))
    at, total = 0, 1
    while at < total:
        at += 1
        one, count, real = desk(kind, f'k{at}'), [0], DocumentClient.request

        def request(self, op, *, count=count, at=at, real=real, **data):
            count[0] += op in CHANGING
            if op in CHANGING and count[0] == at:
                if heard.startswith('after'):
                    real(self, op, **data)
                self.proc.kill()
                self.proc.wait(5)
                self._failed = True
                raise WorkerLost('killed')
            return real(self, op, **data)
        with monkeypatch.context() as patch:
            patch.setattr(DocumentClient, 'request', request)
            for (refused, meaning), step in zip(wanted, ROUTE):
                assert do(one, step) == refused, (at, step)
                same(meaning, one.meaning(), f'death {at}, {step}')
                same(one.writer(), one.meaning(), f'death {at}, {step}: the writer')
        total = count[0]
        one.close()


def _answers(*lines):
    """What the caller of each question gets when the worker says these lines."""
    said = iter([json.dumps(line).encode() + b'\n' for line in lines])
    proc = SimpleNamespace(stdin=SimpleNamespace(write=lambda raw: None, flush=lambda: None),
                           stdout=SimpleNamespace(readline=lambda: next(said, b'')))
    asked, replies = queue.SimpleQueue(), queue.SimpleQueue()
    for number in (1, 2):
        asked.put((number, b'{}'))
    asked.put(None)
    _transport(proc, asked, replies)
    found = []
    while not replies.empty():
        found.append(replies.get())
    return found


def test_an_answer_said_twice_is_not_taken_for_the_next_one():
    first, second = _answers(dict(ask=1, ok=True, result='one'), dict(ask=1, ok=True, result='one'), dict(ask=2, ok=True, result='two'))
    assert (first[0], first[1]['result'], second[0], second[1]['result']) == (1, 'one', 2, 'two')


@pytest.mark.parametrize('ask', [3, None, 'x'])
def test_an_answer_to_a_question_nobody_asked_ends_the_worker(ask):
    found = _answers(dict(ask=ask, ok=True, result='?'))
    assert len(found) == 1 and isinstance(found[0], ValueError)
