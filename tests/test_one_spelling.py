"""One name, one spelling (2027-01-01: 冰狐宝, 冰虎宝 and 冰狐堡 in one recording, each needed its own search)."""
import wave
from uuid import uuid4

import pytest

from tests.test_moss_recovery_pipeline import run_fixture
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules import one_spelling as spelling

HEARD = ['可以，冰虎宝毕业了。', '这里边都是冰狐宝。', '邪恶冰狐宝。', '整一只邪恶冰狐宝吧，感觉也可以抓一下。',
         '啊，冰虎宝啊，我给它整出来了。', '你说的是在冰狐堡身上 是S4的赛季球。']


def _glossary(*terms):
    return GlossarySnapshot((GlossaryLibrary('l', 'l', '1', terms),))


def _rows(texts):
    return [SpeechSegment(number, number, number + .9, text, .9,
                          [WordUnit(number + i * .05, number + (i + 1) * .05, char, .9) for i, char in enumerate(text)])
            for number, text in enumerate(texts, 1)]


def test_the_spelling_used_most_replaces_the_others():
    assert spelling.find(HEARD) == {'冰虎宝': '冰狐宝', '冰狐堡': '冰狐宝'}


def test_the_glossary_decides_which_spelling_it_is():
    assert spelling.find(HEARD, {'冰虎宝'}) == {'冰狐宝': '冰虎宝', '冰狐堡': '冰虎宝'}
    never_right = [text.replace('冰虎宝', '冰狐宝') for text in HEARD]
    assert spelling.find(never_right, {'冰虎宝'}) == {'冰狐宝': '冰虎宝', '冰狐堡': '冰虎宝'}
    assert spelling.find(HEARD, {'冰虎宝', '冰狐宝'}) == {}                       # two creatures, says the user
    assert spelling.find(HEARD, aliases={'冰狐堡': '雪狐'}) == {}                  # the glossary has its own plan
    assert spelling.find(HEARD, {'冰虎宝'}, {'冰狐堡': '冰虎宝'})['冰狐宝'] == '冰虎宝'


@pytest.mark.parametrize('texts', [
    ['我有这个权利', '这是权力的问题', '权利和权力不一样', '他的权利'],                    # words
    ['他是对的', '她是对的', '他是谁', '她是谁'],
    ['这个是什么', '这个事什么时候说', '这个是我的', '这个事我知道'],
    ['明天再说', '明天在说什么', '再说一次', '在说什么'],
    ['一共十九个', '一共时久个', '十九个人'],
    ['冰狐宝来了', '冰虎宝来了', '冰狐堡来了'],                                       # once each: nothing to go by
    ['冰狐宝冰虎宝冰狐宝'],                                                         # one sentence only
    ['有權利', '有權力', '有權利嗎', '沒有權力'],                                     # the dictionary is simplified
    ['哈密瓜', '哈蜜瓜好吃', '哈密瓜好吃'],
])
def test_ordinary_speech_that_sounds_alike_stays_as_it_was_heard(texts):
    assert spelling.find(texts) == {}


def test_word_times_and_the_record_follow_the_new_spelling():
    rows, events = _rows(HEARD), []
    done = spelling.unify_segments(rows, GlossarySnapshot(), language='zh',
                                   record=lambda name, **values: events.append((name, values)))
    assert [row.text for row in rows] == HEARD                                # the recognized rows are not touched
    assert [row.text for row in done] == [text.replace('冰虎宝', '冰狐宝').replace('冰狐堡', '冰狐宝') for text in HEARD]
    for before, after in zip(rows, done):
        assert ''.join(word.text for word in after.words) == after.text.replace(' ', '')
        assert (after.words[0].start, after.words[-1].end) == (before.words[0].start, before.words[-1].end)
    receipt = done[0].caption_arbitration['terminology_normalization'][0]
    assert receipt['source'] == HEARD[0] and receipt['hits'][0]['source'] == '冰虎宝'
    assert done[1] is rows[1]
    assert events == [('one_spelling', dict(spellings={'冰虎宝': '冰狐宝', '冰狐堡': '冰狐宝'}, changed_segments=[1, 5, 6]))]


def test_only_chinese_is_touched():
    rows = _rows(HEARD)
    assert spelling.unify_segments(rows, GlossarySnapshot(), language='ja') is rows
    assert spelling.unify_segments(rows[1:4], GlossarySnapshot(), language='zh')[0] is rows[1]


def test_the_pieces_of_a_long_film_agree():
    settled = set()
    first = spelling.unify_segments(_rows(HEARD[1:4] + HEARD[5:]), GlossarySnapshot(), language='zh', settled=settled)
    assert settled == {'冰狐宝'} and '冰狐宝' in first[-1].text
    later = ['冰虎宝又来了', '抓到冰虎宝', '冰虎宝冰虎宝', '冰虎宝真可爱']                    # more often than in the first piece
    second = spelling.unify_segments(_rows(later), GlossarySnapshot(), language='zh', heard=HEARD[:4], settled=settled)
    assert all('冰狐宝' in row.text and '冰虎宝' not in row.text for row in second)


def test_the_delivered_captions_have_one_spelling(tmp_path, monkeypatch):
    spoken = [(1., 4., HEARD[1][:-1]), (10., 13., HEARD[2][:-1]), (20., 23., HEARD[0][3:-1]), (30., 34., HEARD[5][:8])]
    monkeypatch.setattr('tests.test_moss_recovery_pipeline.raw_rows', lambda **_kw: [
        dict(start=a, end=b, text=text, speaker='S01') for a, b, text in spoken])
    source = tmp_path / 'spoken.wav'         # its own content: nothing of another test is reused
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((1, 2, 16000, 0, 'NONE', ''))
        stream.writeframes(uuid4().bytes * 2 + bytes(round(370.361 * 16000) * 2 - 32))
    project, report, _context = run_fixture(tmp_path, monkeypatch, '', language='zh', source_path=source)
    said = ' '.join(cue.text for cue in project.cues)
    assert said.count('冰狐宝') == 4 and '冰虎宝' not in said and '冰狐堡' not in said
    assert [row for row in report['events'] if row['event'] == 'one_spelling'][0]['spellings'] == {
        '冰虎宝': '冰狐宝', '冰狐堡': '冰狐宝'}
