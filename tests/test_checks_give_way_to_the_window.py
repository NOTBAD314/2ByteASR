"""The checks of a document beside the window: same answer in small steps, and none of them outlives its document."""
import io
import math
import pickle
import random
import threading
import time

import pytest

from twobyteasr.playback import playback_gc_budget
from twobyteasr.projects import unified_projection as projection, window_first
from twobyteasr.subtitle_rules import qc_process


def some(rng, depth=0):
    kind = rng.randrange(7 if depth < 4 else 5)
    if kind == 5:
        return {f'{rng.choice(["k", "ß", "名", "Z", "😀"])}{n}': some(rng, depth + 1)
                for n in range(rng.choice([0, 1, 5, 70, 130] if depth < 2 else [0, 2, 5]))}
    if kind == 6:
        return [some(rng, depth + 1) for _ in range(rng.choice([0, 1, 5, 65, 129] if depth < 2 else [0, 3]))]
    return [None, True, rng.random(), rng.randrange(1000), '字"\\n'][kind]


@pytest.mark.parametrize('seed', range(40))
def test_the_digest_in_steps_is_the_digest(seed):
    rng = random.Random(seed)
    value = {'instances': {f'c{n}': some(rng, 1) for n in range(rng.choice([0, 3, 64, 65, 300]))}, 'version': 1,
             'rest': some(rng)}
    assert projection._digest_in_steps(value) == projection._digest(value)
    assert projection._digest_in_steps(value['rest']) == projection._digest(value['rest'])


@pytest.mark.parametrize('bad', [math.nan, math.inf])
def test_a_number_json_has_not_is_still_refused(bad):
    with pytest.raises(ValueError):
        projection._digest_in_steps({'instances': {f'c{n}': {'at': bad if n == 170 else 1.5} for n in range(300)}})


def test_no_step_holds_a_large_document_in_one_piece():
    value = {'version': 1, 'instances': {f'c{n:05}': {'words': [{'text': 'x' * 20, 'start_ms': k} for k in range(12)]}
                                         for n in range(5000)}}
    pieces = list(projection._pieces(value))
    assert max(map(len, pieces)) * 50 < sum(map(len, pieces))


def on_a_thread(action):
    got = []

    def run():
        try:
            got.append(action())
        except BaseException as error:
            got.append(error)
    thread = threading.Thread(target=run)
    thread.start()
    thread.join(20)
    return got[0]


def test_a_check_ends_with_its_document_and_rests_during_an_edit(monkeypatch):
    value = {'instances': {f'c{n}': {'text': str(n)} for n in range(2000)}}
    steps = []

    def stopped():
        steps.append(1)
        return len(steps) > 5

    def check():
        with window_first.after_the_window(stopped):
            return projection._digest_in_steps(value)
    assert isinstance(on_a_thread(check), window_first.Superseded)

    monkeypatch.setattr(playback_gc_budget, '_last_gui_activity', time.monotonic())
    began = time.monotonic()

    def patient():
        with window_first.after_the_window(lambda: False):
            return projection._digest_in_steps(value)
    assert on_a_thread(patient) == projection._digest(value)
    assert time.monotonic() - began >= .15
    # A save does not wait for anybody.
    assert on_a_thread(lambda: projection._digest_in_steps(value)) == projection._digest(value)
    assert window_first._turns.stopped is None


def test_a_packet_written_frame_by_frame_is_read_the_same():
    value = {'rows': [{'text': f'line {n}', 'blob': bytes(300)} for n in range(4000)]}
    out = io.BytesIO()
    qc_process.write_packet(out, value, cooperative=True)
    out.seek(0)
    assert qc_process.read_packet(out) == value
    writes = []

    class Counted(qc_process._Frames):
        def write(self, data):
            writes.append(len(data))
            return super().write(data)
    with Counted() as frames:
        pickle.Pickler(frames, protocol=5).dump(value)
    assert len(writes) > 5


def test_a_check_keeps_the_collector_off_what_it_takes_apart(monkeypatch):
    from twobyteasr.projects import unified_background as background
    seen = []

    class Ticket:
        def read(self):
            seen.append([owner for owner, *_ in playback_gc_budget._interaction_windows.values()])
            raise LookupError
    revision = background.BackgroundRevision(None, Ticket(), None)
    for options in ({}, {'stopped': lambda: False}):
        with pytest.raises(LookupError):
            revision.resolve(**options)
    assert seen == [['document_check'], ['document_check']]
    assert not playback_gc_budget._interaction_windows
