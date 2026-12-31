"""2026-12-25: the learning memory had no copy; an empty file was a new memory, and a repair threw readable rows away."""
from contextlib import closing
import os
import shutil
import sqlite3

import pytest

from twobyteasr.glossary import memory_copies as copies
from twobyteasr.glossary.adaptive_memory import Store
from twobyteasr.glossary.adaptive_service import Engine

LEFT, RIGHT = '灵云星月雷火冰风山海林雪', '石霄岚弦鸣舞璃影渊澜鸢棠'


def event(n):
    word = LEFT[n % 12] + RIGHT[n // 12 % 12]
    return dict(game='游戏', streamer='主播', model='m', language='zh', project=f'p{n // 40}', media=f'm{n // 40}', cue=f'c{n}',
                node=f'n{n}', origin='explicit', action='text', before=f'拿到{word[0]}误了', after=f'拿到{word}了', kind='name',
                start_ms=1000 * n, end_ms=1000 * n + 900)


@pytest.fixture
def path(tmp_path):
    path = tmp_path / 'memory.sqlite3'
    with Store(path) as store:
        store.configure({'mode': 'auto'})
        for start in range(0, 400, 40):
            store.record([event(n) for n in range(start, start + 40)])
    return path


def ask(path, operation='settings'):
    engine = Engine(path)
    try:
        return engine.submit(operation).result(20)
    finally:
        engine.close(5)


def held(path):
    with closing(sqlite3.connect(path)) as db:
        return tuple(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in ('rules', 'events'))


def spoil(path, name):
    with closing(sqlite3.connect(path)) as db:
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        page, size = db.execute('SELECT rootpage FROM sqlite_master WHERE name=?', (name,)).fetchone()[0], db.execute('PRAGMA page_size').fetchone()[0]
    raw = bytearray(path.read_bytes())
    raw[(page - 1) * size:page * size] = b'\xa5' * size
    path.write_bytes(raw)


@pytest.mark.parametrize('how', ['gone', 'empty'])
def test_a_memory_that_vanished_comes_back(path, how):
    before = held(path)
    ask(path)                                      # the first use of a day leaves a copy
    copy, = copies.copies(path)
    assert held(copy) == before
    path.unlink() if how == 'gone' else path.write_bytes(b'')
    assert ask(path)['mode'] == 'auto' and held(path) == before
    from twobyteasr.storage import kept_copy
    assert kept_copy.take_notice(path) == (None, True)


def test_three_days_are_kept_and_an_empty_memory_makes_no_copy(path, tmp_path):
    for day in (20, 21, 22, 23):
        shutil.copyfile(path, path.with_name(f'{path.name}.copy-202612{day}'))
    ask(path)
    assert len(copies.copies(path)) == copies.COPIES and '20261220' not in str(copies.copies(path))
    fresh = tmp_path / 'other' / 'memory.sqlite3'
    ask(fresh)
    assert not copies.copies(fresh)


def test_a_damaged_index_costs_nothing(path):
    before = held(path)
    spoil(path, 'event_node')
    said = ask(path, 'repair')
    assert held(path) == before and str(before[0] + before[1]) in str(said)
    assert ask(path)['mode'] == 'auto'             # and learning goes on
    kept, = path.parent.glob('damaged-*')
    assert (kept / path.name).is_file() and not list(path.parent.glob('.*'))


def test_a_damaged_table_costs_only_itself(path):
    rules, _events = held(path)
    spoil(path, 'events')
    ask(path, 'repair')
    assert held(path)[0] == rules and ask(path)['mode'] == 'auto'


def test_nothing_readable_falls_back_to_the_copy_then_to_a_new_memory(path):
    before = held(path)
    ask(path)
    path.write_bytes(bytes(path.stat().st_size))
    assert '备份' in str(ask(path, 'repair')) and held(path) == before
    copies.forget(path)
    path.write_bytes(bytes(5000))
    ask(path, 'repair')
    assert held(path) == (0, 0) and ask(path)['mode'] == 'off'


def test_clearing_the_memory_clears_the_copies(path):
    ask(path)
    assert copies.copies(path)
    ask(path, 'clear')
    assert not copies.copies(path) and held(path) == (0, 0)
    path.unlink()
    ask(path)
    assert held(path) == (0, 0)


def test_settings_changed_by_another_program_cost_one_edit_not_all(path):
    engine = Engine(path)
    try:
        engine.ready.result(20)
        with Store(path) as other:
            other.configure({'learn': False}), other.configure({'learn': True})
        got = []
        for n in range(500, 504):
            try:
                engine.capture([event(n)]).result(20)
                got.append(True)
            except Exception:
                got.append(False)
        assert got.count(False) <= 1 and got[-1]
    finally:
        engine.close(5)


def half_gone(path):
    with closing(sqlite3.connect(path)) as db:
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    raw = bytearray(path.read_bytes())
    half = len(raw) // 2 // 4096 * 4096
    raw[half:] = bytes(len(raw) - half)
    path.write_bytes(raw)


def test_a_repair_uses_what_is_readable_and_the_copy_together(path):
    before = held(path)
    ask(path)
    with Store(path) as store:
        store.record([event(900)])                 # newer than the copy
    newer = held(path)
    spoil(path, 'events')
    said = str(ask(path, 'repair'))
    assert held(path)[0] >= newer[0] and held(path)[1] >= before[1] and '备份' in said
    assert ask(path)['mode'] == 'auto'


def test_a_setting_changed_in_a_damaged_memory_leaves_the_copies(path):
    before = held(path)
    ask(path)
    half_gone(path)
    engine = Engine(path)
    try:
        for change in ({'learn': False}, {'mode': 'off'}):
            try:
                engine.submit('configure', change).result(20)
            except Exception:
                pass
    finally:
        engine.close(5)
    assert [held(copy) for copy in copies.copies(path)] == [before]
    ask(path, 'repair')
    assert held(path)[0] >= before[0] and held(path)[1] >= before[1]


@pytest.mark.skipif(os.name != 'nt', reason='Windows: an open file cannot be removed')
def test_a_copy_another_program_reads_does_not_make_a_removal_fail(path):
    ask(path)
    shutil.copyfile(copies.copies(path)[0], path.with_name(path.name + '.copy-20261223'))
    with Store(path) as store, open(copies.copies(path)[0], 'rb'):
        rule = store.db.execute('SELECT id FROM rules').fetchone()[0]
        store.manage([rule], 'delete')
        assert not store.db.execute('SELECT count(*) FROM rules WHERE id=?', (rule,)).fetchone()[0]
    assert len(copies.copies(path)) == 1           # the one nobody holds is gone
