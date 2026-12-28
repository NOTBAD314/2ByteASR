"""The Studio's client of the search program: what it sends, and what happens when something goes wrong.

The tests that need no words understood run twice: with a stand-in, always, and with the built program where there is one.
"""
import random
import threading
import time
from types import SimpleNamespace

import pytest

from tests.subtitle_search_stand_in import install
from twobyteasr.studio import caption_search, smart_search_job
from twobyteasr.studio.caption_search import CaptionSearch, SearchCancelled, SearchFailed, Texts
from twobyteasr.studio.subtitle_text_targets import TextEntry, TextTarget

TYPED = {'kind': 'text', 'text': '迪莫', 'match': ['exact']}
SMART = {'kind': 'text', 'text': '迪莫', 'match': 'smart', 'across_captions': False}


def entry(key, text, start=0):
    return TextEntry(TextTarget(key, 'original', '', ''), text, start, start + 900, 'S01')


def texts(rows, view='find', project='p', stamp=None):
    return Texts(view, project, stamp if stamp is not None else object(), {row.key: row for row in rows})


def found(answer):
    return [caption['key'] for result in answer['results'] for caption in result['captions']]


@pytest.fixture(params=['stand-in', 'program'])
def engine(request, monkeypatch):
    if request.param == 'stand-in':
        engine, _started = install(monkeypatch)
    elif caption_search.program() is None:
        pytest.skip('subsearch is not built (scripts/build_subtitle_search.py)')
    else:
        engine = CaptionSearch()
    yield engine
    engine.close()


@pytest.fixture
def stand_in(monkeypatch):
    return install(monkeypatch)


# ---------------------------------------------------------------- answers describe the texts they were asked about

def test_every_answer_follows_the_edits_before_it(engine):
    dice = random.Random(7)
    rows = {f'c{i}': entry(f'c{i}', dice.choice(('迪莫来了', '没有人', '打迪莫，迪莫赢了')), i * 1000) for i in range(40)}
    for step in range(25):
        for _ in range(dice.randrange(4)):
            key = f'c{dice.randrange(50)}'
            if key in rows and dice.random() < .4:
                del rows[key]
            else:
                rows[key] = entry(key, dice.choice(('迪莫走了', '一二三', '')), dice.randrange(60) * 1000)
        if step == 12:          # the whole film moves
            rows = {key: entry(key, row.text, row.start_ms + 500) for key, row in rows.items()}
        answer = engine.find(texts(rows.values()), TYPED)
        assert sorted(found(answer)) == sorted(key for key, row in rows.items() if '迪莫' in row.text)
        assert all(result['start_ms'] == rows[result['captions'][0]['key']].start_ms for result in answer['results'])


def test_views_and_projects_do_not_see_each_other(engine):
    find, palette = texts([entry('a', '迪莫')]), texts([entry('b', '迪莫')], view='palette')
    assert found(engine.find(find, TYPED)) == ['a'] and found(engine.find(palette, TYPED)) == ['b']
    assert found(engine.find(find, TYPED)) == ['a']
    assert found(engine.find(texts([entry('c', '迪莫')], project='another'), TYPED)) == ['c']


def test_all_pages_arrive_and_a_limit_ends_early(engine, monkeypatch):
    monkeypatch.setattr(caption_search, 'PAGE', 3)
    asked = texts([entry(f'c{i}', '迪莫', i * 1000) for i in range(10)])
    assert found(engine.find(asked, TYPED)) == [f'c{i}' for i in range(10)]
    assert found(engine.find(asked, TYPED, limit=4)) == ['c0', 'c1', 'c2', 'c3']
    assert found(engine.find(asked, TYPED, keys=['c7', 'c2'])) == ['c2', 'c7']


def test_only_what_differs_is_sent(stand_in, monkeypatch):
    engine, started = stand_in
    monkeypatch.setattr(caption_search, 'CHUNK', 40)
    rows = [entry(f'c{i}', '迪莫', i * 1000) for i in range(100)]
    engine.find(texts(rows, stamp='one'), TYPED)
    sent = lambda: [len(fields['update'].get('changes', ())) for do, fields in started[0].asked if do == 'update']
    assert sent() == [0, 0, 40, 40, 20]
    engine.find(texts(rows, stamp='one'), TYPED)
    engine.find(texts([entry(row.key, row.text, row.start_ms) for row in rows], stamp='two'), TYPED)
    assert sent() == [0, 0, 40, 40, 20]         # the same stamp, then equal texts
    engine.find(texts([entry('c5', '改了'), *rows[6:]], stamp='three'), TYPED)
    assert sent()[5:] == [6] and len(started) == 1


def test_glossary_names_are_sent_once(stand_in):
    engine, started = stand_in
    terms = (('迪莫', '角色', ('Dimo',), ('底墨',)),)
    for _ in range(2):
        engine.find(texts([entry('a', '迪莫')]), TYPED, terms=terms)
    assert [do for do, _fields in started[0].asked].count('glossary') == 1
    assert started[0].terms == [{'canonical': '迪莫', 'category': '角色', 'aliases': [{'text': 'Dimo', 'kind': 'alias'}, '底墨']}]


def test_glossary_terms_are_the_confirmed_names_with_something_to_say(monkeypatch):
    from twobyteasr.glossary import terminology
    term = lambda name, aliases=(), legal=(), category='其他', confirmed=True: SimpleNamespace(
        canonical=name, aliases=aliases, legal_aliases=legal, category=category, confirmed=confirmed)
    library = SimpleNamespace(terms=[term('迪莫', ['底墨']), term('兔白'), term('火花', category='技能'), term('猫又', ['没有'], confirmed=False)])
    monkeypatch.setattr(terminology, 'snapshot_glossaries', lambda _legacy, ids: SimpleNamespace(libraries=[library] if ids else []))
    assert caption_search.glossary_terms(('g',)) == (('迪莫', '其他', (), ('底墨',)), ('火花', '技能', (), ()))
    assert caption_search.glossary_terms(()) == ()


# ---------------------------------------------------------------- when something goes wrong

def test_a_program_that_ended_is_started_again(engine):
    asked = texts([entry('a', '迪莫')])
    assert found(engine.find(asked, TYPED)) == ['a']
    first = engine._client
    if hasattr(first, '_process'):
        first._process.kill()
        first._process.wait()
    else:
        first.dead = True
    assert found(engine.find(asked, TYPED)) == ['a'] and engine._client is not first


def test_a_program_that_holds_something_else_is_started_again(engine):
    asked = texts([entry('a', '迪莫')])
    engine.find(asked, TYPED)
    first, held = engine._client, engine._held['find']
    # Somebody else moved it on: this client's next change, and its next question, do not fit any more.
    first.send('update', update={'op': 'apply', 'project_id': 'find', 'epoch': held.epoch, 'base_revision': held.revision,
                                 'revision': held.revision + 1, 'changes': [{'op': 'remove', 'key': 'a'}]}).result(5)
    assert found(engine.find(asked, TYPED)) == ['a'] and engine._client is not first


def test_nobody_waits_for_a_cancelled_question(engine):
    asked = texts([entry('a', '迪莫')])
    with pytest.raises(SearchCancelled):
        engine.find(asked, TYPED, cancelled=lambda: True)
    assert found(engine.find(asked, TYPED)) == ['a']


def test_cancelling_reaches_a_question_on_its_way(stand_in):
    engine, started = stand_in
    asked, stop = texts([entry('a', '迪莫')]), threading.Event()
    engine.find(asked, TYPED)
    started[0].silent = True
    threading.Timer(.1, stop.set).start()
    with pytest.raises(SearchCancelled):
        engine.find(asked, TYPED, cancelled=stop.is_set)
    started[0].silent = False
    assert found(engine.find(asked, TYPED)) == ['a'] and len(started) == 1


def test_a_silent_program_is_given_up(stand_in, monkeypatch):
    engine, started = stand_in
    asked = texts([entry('a', '迪莫')])
    engine.find(asked, TYPED)
    monkeypatch.setattr(caption_search, 'PATIENCE_S', .1)
    started[0].silent = True
    began = time.monotonic()
    with pytest.raises(SearchFailed):
        engine.find(asked, TYPED)
    assert time.monotonic() - began < 3 and started[0].dead
    assert found(engine.find(asked, TYPED)) == ['a'] and len(started) == 2


def test_without_a_program_a_search_fails_and_nothing_starts(tmp_path, monkeypatch):
    monkeypatch.setenv(caption_search.ENVIRONMENT_PROGRAM, str(tmp_path / 'nothing here'))
    assert caption_search.program() is None
    with pytest.raises(SearchFailed):
        CaptionSearch().find(texts([entry('a', '迪莫')]), TYPED)
    (tmp_path / 'broken').write_text('not a program')
    monkeypatch.setenv(caption_search.ENVIRONMENT_PROGRAM, str(tmp_path / 'broken'))
    with pytest.raises(SearchFailed):
        CaptionSearch().find(texts([entry('a', '迪莫')]), TYPED)


# ---------------------------------------------------------------- 智能查找: the answer as rows of the card

def rows_of(engine, entries, *, needle='迪莫', replacement='', body_only=False, locked=()):
    snapshot = SimpleNamespace(key=object(), lookup={row.key: row for row in entries})
    query = (needle, replacement, 'all', False, False, False, body_only)
    job = smart_search_job.start_smart_job(snapshot, entries, query, set(locked), 'p', (), engine=engine)
    job['thread'].join(20)
    assert not job['thread'].is_alive()
    return job


def test_only_words_written_as_typed_come_ticked(engine):
    job = rows_of(engine, [entry('a', '迪莫来了'), entry('b', '底墨走了，迪莫也走了', 1000), entry('c', '没有人', 2000)])
    assert 'error' not in job
    assert [(hit.cue_id, hit.original, hit.span, hit.reason, hit.default_selected) for hit in sorted(job['hits'], key=lambda hit: (hit.start_ms, hit.span))] == [
        ('a', '迪莫', (0, 2), 'exact', True), ('b', '底墨', (0, 2), 'homophone', False), ('b', '迪莫', (5, 7), 'exact', True)]


def test_words_that_read_like_the_replacement_already_are_not_offered(engine):
    job = rows_of(engine, [entry('a', '迪莫来了'), entry('b', '底墨走了')], replacement='迪莫')
    assert [(hit.original, hit.replacement) for hit in job['hits']] == [('底墨', '迪莫')]


def test_locked_captions_are_not_offered(engine):
    entries = [entry('a', '迪莫来了'), entry('b', '底墨走了')]
    assert [hit.cue_id for hit in rows_of(engine, entries, locked=['b'])['hits']] == ['a']
    assert rows_of(engine, entries, locked=['a', 'b'])['hits'] == []


def test_words_inside_a_style_tag_stay_out_of_the_body():
    lookup = {'a': entry('a', r'{\fn迪莫}迪莫')}
    span = lambda start: {'chars': [start, start + 2], 'level': 'exact'}
    answer = {'results': [{'captions': [{'key': 'a', 'spans': [span(4), span(7)]}, {'key': 'gone', 'spans': [span(0)]}]}]}
    assert [hit.span for hit in smart_search_job.occurrences(answer, lookup, '')] == [(4, 6), (7, 9)]
    assert [hit.span for hit in smart_search_job.occurrences(answer, lookup, '', body_only=True)] == [(7, 9)]


def test_everyday_words_left_out_are_named():
    assert smart_search_job.left_out({'notes': ['fuzzy_skipped: closer results exist', 'everyday_words_left_out: 没有×1242']}) == '没有×1242'
    assert smart_search_job.left_out({'notes': ['fuzzy_skipped: closer results exist']}) == smart_search_job.left_out({}) == ''


def test_a_failure_is_reported_and_not_raised(stand_in, monkeypatch):
    engine, _started = stand_in
    monkeypatch.setattr(caption_search, 'program', lambda: None)
    job = rows_of(engine, [entry('a', '迪莫')])
    assert job['hits'] == [] and job['error']
