"""``storage/durable.py``: whatever happens to the disk or the process, the user's words are still somewhere."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tests.fault_injection import Faults, each_stop
from twobyteasr.storage import durable, kept_copy
from twobyteasr.storage.durable import CannotSave, Durable, PaidResults, Together

BROKEN = [b'', b'\0' * 900, b'{"schema_version": 1, "words": ["a', b'[1, 2]', b'null', b'\xff\xfe\x00']


def store(folder):
    return Durable(Path(folder) / 'words.json', schema=2, empty=lambda: {'schema_version': 2, 'words': []})


def add(folder, *words):
    with store(folder).edit() as edit:
        edit.value['words'] += words
    return edit


def words(folder):
    return store(folder).read().value['words']


# ---- used by each_stop in child processes: names, not closures
def make(folder):
    add(folder, *'abcdef')
    add(folder, 'g')


def act(folder):
    add(folder, 'h')


def look(folder):
    found = words(folder)
    return ''.join(found), json.loads((Path(folder) / 'words.json').read_text('utf-8'))['words'] == found


def make_two(folder):
    for name in ('one', 'two'):
        (Path(folder) / f'{name}.json').write_text('"old"')


def act_two(folder):
    with Together(folder, 'step') as step:
        step.put(Path(folder) / 'one.json', b'"new"')
        step.put(Path(folder) / 'two.json', b'"new"')


def look_two(folder):
    Together.finish(folder)
    return tuple(json.loads((Path(folder) / f'{n}.json').read_text()) for n in ('one', 'two')), len(list(Path(folder).glob('.*.journal')))


def make_paid(folder):
    PaidResults(folder).ask('question', project='p')


def act_paid(folder):
    PaidResults(folder).ask('question', project='p').answered({'text': '花了钱'})


def look_paid(folder):
    answer = PaidResults(folder).ask('question', project='p').answer
    return answer and answer['text']


@pytest.mark.parametrize('broken', BROKEN)
def test_a_damaged_file_comes_back_whole_and_the_next_save_keeps_everything(tmp_path, broken):
    add(tmp_path, 'mine')
    path = store(tmp_path).path
    path.write_bytes(broken)
    assert store(tmp_path).read().state == 'restored' and words(tmp_path) == ['mine']
    path.write_bytes(broken)
    assert add(tmp_path, 'more').state == 'restored'
    assert words(tmp_path) == ['mine', 'more']
    assert [p.read_bytes() for p in tmp_path.glob('words.json.damaged-*')] == [broken]       # the same bytes once


@pytest.mark.parametrize('broken', BROKEN)
def test_without_a_copy_the_damaged_bytes_stay_and_reading_writes_nothing(tmp_path, broken):
    path = store(tmp_path).path
    path.write_bytes(broken)
    reading = store(tmp_path).read()
    assert reading.state == 'damaged' and reading.value['words'] == [] and path.read_bytes() == broken
    assert add(tmp_path, 'new').state == 'started over'
    aside, = tmp_path.glob('words.json.damaged-*')
    assert aside.read_bytes() == broken and words(tmp_path) == ['new']
    assert kept_copy.take_notice(path) == (aside, False)


def test_a_file_from_a_newer_program_is_shown_and_never_written(tmp_path):
    path = store(tmp_path).path
    path.write_text(json.dumps({'schema_version': 3, 'words': ['later'], 'shape': 'unknown'}))
    before = path.read_bytes()
    assert store(tmp_path).read().state == 'newer' and words(tmp_path) == ['later']
    with pytest.raises(CannotSave) as caught:
        add(tmp_path, 'x')
    assert caught.value.reason == 'newer' and path.read_bytes() == before


def test_what_this_program_does_not_know_stays_in_the_file(tmp_path):
    path = store(tmp_path).path
    path.write_text(json.dumps({'schema_version': 2, 'words': [], 'from_elsewhere': {'a': 1}}))
    add(tmp_path, 'x')
    assert json.loads(path.read_text('utf-8'))['from_elsewhere'] == {'a': 1}


def test_a_held_file_is_not_a_damaged_one(tmp_path, monkeypatch):
    add(tmp_path, 'mine')
    path, real = store(tmp_path).path, Path.read_bytes
    kept_copy.good_path(path).unlink()
    def held(self):
        if self == path:
            raise PermissionError(13, 'sharing violation')
        return real(self)
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', held)
        patch.setattr('time.sleep', lambda _s: None)
        assert store(tmp_path).read().state in ('busy', 'restored')
        with pytest.raises(CannotSave) as caught:
            add(tmp_path, 'x')
    assert caught.value.reason == 'busy' and words(tmp_path) == ['mine']


@pytest.mark.parametrize('power', [False, True], ids=['killed', 'power'])
def test_stopped_before_any_file_operation_one_whole_version_is_left(tmp_path, power):
    rows = each_stop('make', 'act', 'look', base=tmp_path, power=power, script=__file__)
    assert len(rows) > 8 and rows[0][2] == ('abcdefgh', True)
    assert all(row[2] in [('abcdefg', True), ('abcdefgh', True)] for row in rows), rows


@pytest.mark.parametrize('power', [False, True], ids=['killed', 'power'])
def test_two_files_change_together_or_not_at_all(tmp_path, power):
    rows = each_stop('make_two', 'act_two', 'look_two', base=tmp_path, power=power, script=__file__)
    assert len(rows) > 10 and rows[0][2] == (('new', 'new'), 0)
    assert all(row[2] in [(('old', 'old'), 0), (('new', 'new'), 0)] for row in rows), rows


@pytest.mark.parametrize('room', [0, 1, 40, 200])
def test_a_full_disk_leaves_the_old_content_and_no_litter(tmp_path, room):
    add(tmp_path, *'abc')
    before, files = store(tmp_path).path.read_bytes(), {p.name for p in tmp_path.iterdir()}
    with Faults(tmp_path, full_after=room), pytest.raises(CannotSave) as caught:
        add(tmp_path, 'x' * 500)
    assert caught.value.reason == 'full' and store(tmp_path).path.read_bytes() == before
    assert {p.name for p in tmp_path.iterdir()} - files <= {'words.json.kept'}
    assert add(tmp_path, 'd').receipt and words(tmp_path) == list('abcd')                     # and it goes on afterwards


def test_a_refused_rename_is_said_and_changes_nothing(tmp_path, monkeypatch):
    add(tmp_path, 'mine')
    monkeypatch.setattr('time.sleep', lambda _s: None)
    with Faults(tmp_path, deny=lambda op, path: op == 'replace' and path.endswith('words.json')), pytest.raises(CannotSave) as caught:
        add(tmp_path, 'x')
    assert caught.value.reason == 'refused' and words(tmp_path) == ['mine']


WRITER = '''
import sys
from pathlib import Path
from tests.test_durable import add
for n in range(25): add(Path(sys.argv[1]), f"{sys.argv[2]}{n}")
'''


def test_two_programs_adding_at_the_same_time_lose_nothing(tmp_path):
    add(tmp_path, 'first')
    running = [subprocess.Popen([sys.executable, '-X', 'utf8', '-c', WRITER, str(tmp_path), who], cwd=Path(__file__).parents[1])
               for who in 'xy']
    assert [p.wait(120) for p in running] == [0, 0]
    assert sorted(words(tmp_path)) == sorted(['first', *(f'{w}{n}' for w in 'xy' for n in range(25))])


def test_an_accident_that_empties_the_file_in_good_order_can_be_undone(tmp_path):
    """The newest copy follows every save, so it holds the emptied list too. The shelf does not."""
    add(tmp_path, *(f'w{n}' for n in range(30)))
    with store(tmp_path).edit() as edit:
        edit.value['words'] = []
    for n in range(12):
        add(tmp_path, f'later{n}')
    lost, = (p for p in (tmp_path / 'words.json.kept').iterdir() if '-shrunk-' in p.name)
    assert len(json.loads(lost.read_text('utf-8'))['words']) == 30
    assert len(list((tmp_path / 'words.json.kept').iterdir())) <= durable.KEEP_NEWEST + 1 + durable.KEEP_DAYS


def test_a_copy_that_rotted_is_passed_over(tmp_path):
    add(tmp_path, 'a'), add(tmp_path, 'b'), add(tmp_path, 'c')
    path = store(tmp_path).path
    path.write_bytes(b'')
    kept_copy.good_path(path).write_bytes(b'\0')
    newest = max((tmp_path / 'words.json.kept').iterdir())
    newest.write_bytes(newest.read_bytes().replace(b'"b"', b'"B"'))
    assert words(tmp_path) == ['a']


def test_a_file_that_vanished_is_put_back(tmp_path):
    add(tmp_path, 'mine')
    store(tmp_path).path.unlink()
    assert store(tmp_path).read().state == 'restored' and words(tmp_path) == ['mine']


def test_half_an_emoji_does_not_stop_the_save(tmp_path):
    add(tmp_path, '好耶\ud83d', '\ud83d\ude00')
    assert words(tmp_path) == ['好耶\ufffd', '😀']


def test_a_value_that_could_not_be_read_again_is_refused(tmp_path):
    add(tmp_path, 'mine')
    for wrong in ([], {'words': {1, 2}}, {'words': float('nan')}):
        with pytest.raises((ValueError, TypeError)):
            store(tmp_path).replace(wrong)
    assert words(tmp_path) == ['mine']


def test_paid_answers_wait_until_a_saved_project_has_them(tmp_path):
    box = PaidResults(tmp_path / 'paid')
    job = box.ask('question', what='翻译', project='p1')
    assert job.answer is None and not job.asked_elsewhere
    assert job.answered({'text': '好'}) == {'text': '好'}
    assert PaidResults(tmp_path / 'paid').ask('question').answer == {'text': '好'}             # the next start does not pay
    assert [r['about']['what'] for r in box.waiting(project='p1')] == ['翻译'] and not box.waiting(project='p2')
    assert box.tidy(days=-1) == 0                                                              # not in a project yet: stays
    job.delivered(durable.put(tmp_path / 'project.json', b'{}'))
    assert not box.waiting() and box.ask('question').answer == {'text': '好'}
    assert box.tidy(days=-1) == 1 and box.ask('question').answer is None


def test_a_request_that_was_never_answered_leaves_a_trace(tmp_path):
    code = f'from twobyteasr.storage.durable import PaidResults; PaidResults({str(tmp_path)!r}).ask("q", what="识别")'
    subprocess.run([sys.executable, '-c', code], check=True, cwd=Path(__file__).parents[1])
    assert [r['about']['what'] for r in PaidResults(tmp_path).maybe_paid()] == ['识别']


@pytest.mark.parametrize('power', [False, True], ids=['killed', 'power'])
def test_a_paid_answer_is_never_half_there(tmp_path, power):
    rows = each_stop('make_paid', 'act_paid', 'look_paid', base=tmp_path, power=power, script=__file__)
    assert rows[0][2] == '花了钱' and all(row[2] in (None, '花了钱') for row in rows), rows
    assert rows[-1][2] == '花了钱' or not power


def test_a_full_disk_does_not_take_the_answer_out_of_memory(tmp_path):
    job = PaidResults(tmp_path).ask('q')
    with Faults(tmp_path, full_after=0):
        assert job.answered('好') == '好'
