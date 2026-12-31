"""Two unrelated listeners (FireRed, SenseVoice): a word both miss goes anywhere in a line; one alone only lists it."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

import subtitle_core  # noqa: F401 - import order of the recognition package
from twobyteasr.recognition import recording_foreground, sound_evidence as evidence, tail_evidence as tails

STEP = .2
SECONDS = 40.


def spoken(text, start, *, step=STEP):
    return [dict(text=c, start=round(start+i*step, 3), end=round(start+(i+1)*step, 3)) for i, c in enumerate(text)]


def measured(*parts):
    words = sorted((w for part in parts for w in part), key=lambda w: w['start'])
    return [dict(w, timing_basis='firered_ctc_measured') for w in words]


def sound(seconds=SECONDS, level=.1):
    """Somebody speaks all the time: there is no silence to prove anything with."""
    return np.random.default_rng(3).standard_normal(round(seconds*16000)).astype(np.float32)*level


def online(text, start, *, words=None, **fields):
    words = spoken(text, start) if words is None else words
    return dict(dict(start=words[0]['start'], end=words[-1]['end'], text=text, speaker='S00', source='api-primary',
                     native_timing_owner=True, timestamp_source='qwen31_native_words', tokens=words, confidence=.78,
                     provider_source=dict(raw_sentence_text=text+'。', valid_word_times=words)), **fields)


def kept_sound(words, *, shift, seconds=SECONDS, offset=0., other=None):
    """One clear frame per word, blanks elsewhere. ``other``: (time, text) of a sound nobody wrote down."""
    names = ['', *sorted({c for w in words for c in w['text']} | ({other[1]} if other else set()))]
    count = round(seconds/shift)
    scores = np.full((count, evidence.CHOICES), -20., np.float32)
    tokens = np.zeros((count, evidence.CHOICES), np.int64)
    tokens[:] = np.arange(evidence.CHOICES)+len(names)
    tokens[:, 0], scores[:, 0] = 0, -.001
    for text, at in [(w['text'][0], w['start']) for w in words]+([(other[1], other[0])] if other else []):
        frame = int((at-offset+.04)/shift)
        if 0 <= frame < count:
            tokens[frame, 0], scores[frame, 0] = names.index(text), -.001
            tokens[frame, 1], scores[frame, 1] = 0, -7.
    return evidence.pack(scores, tokens, lambda number: names[number] if number < len(names) else '<unk>', shift=shift)


def frames(words, *, shift=evidence.SHIFT, low=0., high=SECONDS, other=None):
    return evidence.SoundFrames([(low, high-low, kept_sound(words, shift=shift, seconds=high-low, offset=low, other=other))],
                                tails._sound)


def judge(rows, first, second, *, kept=True, other=None, events=None, **options):
    """``first``: what FireRed heard; ``second``: what SenseVoice heard (None: not installed, 'fails': it breaks)."""
    payload = dict(segments=list(rows), references=list(rows))
    asked = dict(second=[], windows=[])

    def listener(_pcm, spans):
        asked['second'].append(spans)
        if second == 'fails':
            raise RuntimeError('no model')
        return frames(second, shift=.06, other=other)

    def recognize(_pcm, windows):
        asked['windows'].extend(windows)
        return [([w for w in first if low <= w['start'] <= high], frames([w for w in first if low <= w['start'] <= high],
                                                                           low=low, high=high, other=other))
                for low, high in windows]

    found = tails.review(payload, measured(first), sound(), speech=[(0., SECONDS)], recognize=recognize,
                         frames=frames(first, other=other) if kept else None,
                         second=None if second is None else listener,
                         record=(lambda name, **k: events.append((name, k))) if events is not None else (lambda *a, **k: None),
                         **options)
    tails.apply(payload, found, tails._measured(measured(first)))
    assert [r['text'] for r in payload['segments']] == [r['text'] for r in payload['references']]
    return [r['text'] for r in payload['segments']], found, asked


def only(found, action=None):
    rows = [x for x in found if action is None or x['action'] == action]
    assert len(rows) == 1, [(x['suffix'], x['action'], x.get('reason')) for x in found]
    return rows[0]


NEXT = online('后面还有一句话', 14.)
AFTER = spoken('后面还有一句话', 14.)


@pytest.mark.parametrize('text,said', [
    ('我觉得这个他很好看', '我觉得这个很好看'),         # inside the line
    ('保密协议我', '保密协议'),                         # at its end, with a voice all over the place
    ('这一定很漂亮', '一定很漂亮'),                     # at its start
])
def test_a_word_both_listeners_miss_goes_wherever_it_stands(text, said):
    extra = next(i for i, c in enumerate(text) if i >= len(said) or said[i] != c)
    words = spoken(text, 10.)
    heard = [w for i, w in enumerate(words) if i != extra]+AFTER
    lines, found, asked = judge([online(text, 10., words=words), NEXT], heard, heard)
    assert lines == [said, NEXT['text']]
    item = only(found, 'remove')
    assert tails.verdict(item) == 'REMOVE' and item['reason'] == 'absent_both' and item['suffix'] == text[extra]
    receipt = tails._receipt(item)
    assert receipt['listeners'] == ['FireRedASR2-AED', 'SenseVoiceSmall'] and receipt['auto'] is True
    assert receipt['sound']['gain'] <= tails.BOTH_GAIN and receipt['second']['gain'] <= tails.BOTH_GAIN
    assert len(asked['second']) == 1 and asked['second'][0] is not None, 'only around the doubted word'
    assert not asked['windows'], 'FireRed is not started again'


def test_one_listener_alone_changes_nothing_inside_a_line():
    text, words = '我觉得这个他很好看', spoken('我觉得这个他很好看', 10.)
    without = [w for i, w in enumerate(words) if i != 5]+AFTER
    # The second listener has the word: it was said softly and FireRed dropped it.
    lines, found, _ = judge([online(text, 10., words=words), NEXT], without, words+AFTER)
    assert lines[0] == text and all(x['action'] in ('keep', 'review') for x in found)
    # No second listener installed: the rules of the second round stand, and they never touch the inside of a line.
    lines, found, asked = judge([online(text, 10., words=words), NEXT], without, None)
    assert lines[0] == text and not asked['second']
    # It breaks: recorded, and the same answer as without it.
    events = []
    lines, found, _ = judge([online(text, 10., words=words), NEXT], without, 'fails', events=events)
    assert lines[0] == text and events[0][0] == 'tail_words_no_second_listener'


def test_a_word_written_at_a_line_end_and_again_at_the_next_start_loses_the_first_copy():
    """银行刚才收到的预告信就 | 就和之前的一样: said once, and it opens the second sentence."""
    first, second = '银行刚才收到的预告信就', '就和之前的一样'
    a, b = spoken(first, 10.), spoken(second, 12.4)
    heard = a[:-1]+b
    lines, found, _ = judge([online(first, 10., words=a), online(second, 12.4, words=b)], heard, heard)
    assert lines == [first[:-1], second]
    item = only(found, 'remove')
    assert tails.verdict(item) == 'DEDUPE' and item['reason'] == 'said_once' and item['last']
    assert '重复' in tails.note(item)[0]


def test_a_stutter_both_listeners_hear_twice_stays():
    text, words = '我我不知道', spoken('我我不知道', 10.)
    lines, found, _ = judge([online(text, 10., words=words), NEXT], words+AFTER, words+AFTER)
    assert lines[0] == text and not [x for x in found if x['action'] != 'keep']
    # Written twice, heard once by both: one of the two goes, never both.
    once = words[1:]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], once, once)
    assert lines[0] == '我不知道' and tails.verdict(only(found, 'remove')) == 'DEDUPE'


def test_another_sound_in_its_place_is_a_wrong_word_and_only_listed():
    """备用小型反应炉 where 堆 was said: both listeners miss 炉, and both hear something else there."""
    text, words = '备用小型反应炉', spoken('备用小型反应炉', 10.)
    heard = words[:-1]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard, other=(words[-1]['start'], '堆'))
    assert lines[0] == text
    item = only(found, 'review')
    assert item['reason'] == 'another_sound' and tails.verdict(item) == 'REVIEW' and '别的音' in tails.note(item)[1]


def test_an_invented_short_word_goes_as_one():
    text, words = '十字路口露营对不对', spoken('十字路口露营对不对', 10.)
    heard = words[:6]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard)
    assert lines[0] == '十字路口露营'
    item = only(found, 'remove')
    assert item['suffix'] == '对不对' and item['parts'] == 3 and item['indexes'] == [6, 7, 8]


def test_a_line_of_one_word_written_seconds_late_goes_back_to_its_sentence():
    """发光 | 了 | 就它了: the 了 sounds right after 光; the aligner put it 2.4 s later, as a line of its own."""
    first, late, third = spoken('发光', 10.), [dict(text='了', start=12.8, end=12.84)], spoken('就它了', 13.4)
    heard = first+[dict(text='了', start=10.4, end=10.6)]+third
    rows = [online('发光', 10., words=first), online('了', 12.8, words=late), online('就它了', 13.4, words=third)]
    lines, found, _ = judge(rows, heard, heard)
    assert lines == ['发光了', '就它了']
    item = only(found, 'move')
    assert tails.verdict(item) == 'MOVE_LEFT' and '上一句' in tails.note(item)[1]


@pytest.mark.parametrize('text,reason', [('他说得很好啊', 'interjection'), ('这个事情确实', 'part_of_word')])
def test_a_breath_of_a_word_and_half_a_word_are_only_listed(text, reason):
    words = spoken(text, 10.)
    drop = len(text)-1 if reason == 'interjection' else text.index('确')
    heard = [w for i, w in enumerate(words) if i != drop]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard)
    assert lines[0] == text and only(found, 'review')['reason'] == reason


def test_a_row_without_a_word_clock_is_asked_at_its_edges_and_only_listed():
    """MOSS Pro sends sentences without word times: both listeners can still miss its last syllable."""
    said = spoken('保密协议', 10.)+AFTER
    row = dict(start=10., end=11., text='保密协议我', speaker='S00', source='api-primary',
               timestamp_source='mosi_native_sentence', provider_source=dict(raw_sentence_text='保密协议我。'))
    lines, found, _ = judge([row, NEXT], said, said)
    assert lines[0] == '保密协议我'
    item = only(found, 'review')
    assert item['suffix'] == '我' and item['reason'] == 'no_word_clock' and item['spread']
    # Rows no online recognizer wrote are nobody's business here: FireRed cannot be asked about its own words.
    lines, found, _ = judge([dict(row, source='firered-gap-fill'), NEXT], said, said)
    assert not found


def test_with_gaps_only_the_second_listener_scouts_and_firered_confirms_in_one_window():
    text, words = '保密协议我', spoken('保密协议我', 10.)
    heard = words[:-1]+AFTER
    lines, found, asked = judge([online(text, 10., words=words), NEXT], heard, heard, kept=False)
    assert lines[0] == '保密协议'
    assert asked['second'] == [None], 'the whole recording, once'
    assert len(asked['windows']) == 1 and asked['windows'][0][1]-asked['windows'][0][0] < 10
    # The second listener alone never changes the text.
    payload = dict(segments=[online(text, 10., words=words), NEXT])
    found = tails.review(payload, [], sound(), speech=[(0., SECONDS)], frames=None, recognize=None,
                         second=lambda _p, _s: frames(heard, shift=.06))
    assert only([x for x in found if x['action'] != 'keep'])['reason'] == 'one_listener'
    assert not tails.apply(payload, found, [])


def test_words_that_share_a_window_cost_one():
    rows = [online('保密协议我', 10.), online('他懒懒的不', 11.2), NEXT]
    heard = spoken('保密协议', 10.)+spoken('他懒懒的', 11.2)+AFTER
    lines, _found, asked = judge(rows, heard, heard, kept=False)
    assert lines[:2] == ['保密协议', '他懒懒的'] and len(asked['windows']) == 1


def test_second_windows_overlap_and_cover_what_was_asked():
    whole = tails._second_windows(None, 100.)
    assert whole[0] == (0., 15.) and whole[-1][1] == 100. and all(b[0] < a[1] for a, b in zip(whole, whole[1:]))
    near = tails._second_windows([(10., 24.), (20., 30.), (80., 90.)], 100.)
    assert near == [(10., 25.), (21., 30.), (80., 90.)]
    assert tails._second_windows([(99.9, 120.)], 100.) == []


def told_apart(rows, written, first, second):
    """FireRed's text (``written``) and its frame scores (``first``) given separately."""
    payload = dict(segments=list(rows), references=list(rows))
    found = tails.review(payload, measured(written), sound(), speech=[(0., SECONDS)], frames=frames(first),
                         second=lambda _pcm, _spans: frames(second, shift=.06))
    tails.apply(payload, found, tails._measured(measured(written)))
    return [r['text'] for r in payload['segments']], found


def test_a_listener_that_lost_the_line_cannot_say_a_word_is_missing():
    """Music from the third syllable on: the second listener hears nothing there, so its "nothing" proves nothing."""
    text, words = '我觉得这个他很好看', spoken('我觉得这个他很好看', 10.)
    without = [w for i, w in enumerate(words) if i != 5]+AFTER
    deaf = [w for w in without if not 10.3 <= w['start'] < 12.]
    lines, found = told_apart([online(text, 10., words=words), NEXT], without, without, deaf)
    assert lines[0] == text
    item = only(found, 'review')
    assert item['suffix'] == '他' and item['reason'] == 'line_not_followed' and tails.verdict(item) == 'REVIEW'
    # The same word with a second listener that followed the line goes.
    assert told_apart([online(text, 10., words=words), NEXT], without, without, without)[0][0] == '我觉得这个很好看'


def test_a_word_fire_red_wrote_differently_is_a_wrong_word_not_an_extra_one():
    """就由我拿下 / 请由我拿下: neither listener's frames hold a syllable there, but FireRed's sentence does."""
    text, words = '我觉得这个他很好看', spoken('我觉得这个他很好看', 10.)
    without = [w for i, w in enumerate(words) if i != 5]+AFTER
    written = sorted(without+[dict(text='可', start=11., end=11.2)], key=lambda w: w['start'])
    lines, found = told_apart([online(text, 10., words=words), NEXT], written, without, without)
    assert lines[0] == text
    item = only(found, 'review')
    assert item['reason'] == 'another_sound' and tails._receipt(item)['main']['state'] == 'other'


def test_a_word_fire_red_wrote_itself_stays():
    text, words = '我觉得这个他很好看', spoken('我觉得这个他很好看', 10.)
    without = [w for i, w in enumerate(words) if i != 5]+AFTER
    lines, found = told_apart([online(text, 10., words=words), NEXT], words+AFTER, without, without)
    assert lines[0] == text and all(x['action'] == 'keep' for x in found)


def test_half_a_word_goes_when_the_rest_still_reads_and_fire_red_reads_it_so():
    """啊 | 第一个问题: the three other recognizers wrote 一个问题. 第一 is a word, but 一个 is one too."""
    text, words = '第一个问题很难', spoken('第一个问题很难', 10.)
    opening = online('我们先看', 8.8)
    heard = spoken('我们先看', 8.8)+words[1:]+AFTER
    lines, found = told_apart([opening, online(text, 10., words=words), NEXT], heard, heard, heard)
    assert lines[1] == '一个问题很难' and only(found, 'remove')['reason'] == 'absent_both'
    # FireRed's sentence lost the line there: two frame readings alone do not split a word.
    lost = [w for w in heard if w['start'] >= 14.]
    lines, found = told_apart([opening, online(text, 10., words=words), NEXT], lost, heard, heard)
    assert lines[1] == text and only(found, 'review')['reason'] == 'part_of_word'


def test_a_removal_never_leaves_a_particle_as_a_line():
    """奇了怪了 | 完了 | …: without 完 the line would read 了. The whole line is in doubt, so it is listed."""
    before, line = online('奇了怪了', 8.), online('完了', 10.)
    heard = spoken('奇了怪了', 8.)+spoken('完了', 10.)[1:]+AFTER
    lines, found = told_apart([before, line, NEXT], heard, heard, heard)
    assert lines == ['奇了怪了', '完了', NEXT['text']]
    item = only(found, 'review')
    assert item['suffix'] == '完' and item['reason'] == 'part_of_word'


def test_a_mood_word_at_the_end_is_listed_not_removed():
    """真有那种感觉呢: spoken softly, both listeners lose a real 呢; it costs one listen, not a word."""
    text, words = '真有那种感觉呢', spoken('真有那种感觉呢', 10.)
    heard = words[:-1]+AFTER
    lines, found = told_apart([online(text, 10., words=words), NEXT], heard, heard, heard)
    assert lines[0] == text
    item = only(found, 'review')
    assert item['suffix'] == '呢' and item['reason'] == 'interjection'


def test_frames_keep_their_own_clock():
    words = spoken('保密协议', 10.)
    for shift in (evidence.SHIFT, .06):
        kept = frames(words, shift=shift)
        assert kept.best(tails._sound('密'), 10.1, 10.4) > .9 and kept.best(tails._sound('密'), 11.5, 12.) < .01
    assert kept_sound(words, shift=.06)['version'] != kept_sound(words, shift=evidence.SHIFT)['version']


def test_the_worker_is_asked_for_scores_and_its_answer_is_read(monkeypatch):
    from twobyteasr.recognition import asr
    calls = []

    def worker(model_key, chunks, *, native=False, sound_frames=False):
        calls.append((model_key, [(c['start'], c['end'], len(c['audio'][0])) for c in chunks], native, sound_frames))
        return [dict(text='', sound_frames=kept_sound(spoken('保密协议', 10.), shift=.06, seconds=c['end']-c['start'],
                                                         offset=c['start'])) for c in chunks]

    monkeypatch.setattr(asr, '_transcribe_funasr_worker', worker)
    kept = tails._worker_second(sound(), [(8., 16.)])
    assert calls == [('sensevoice', [(8., 16., 8*16000)], True, True)]
    assert kept.begin == 8. and kept.best(tails._sound('协'), 10.3, 10.6) > .9
    monkeypatch.setattr(asr, 'resolve_funasr_local_source', lambda key: '')
    assert tails.second_listener() is None
    monkeypatch.setattr(asr, 'resolve_funasr_local_source', lambda key: 'somewhere')
    assert tails.second_listener() is tails._worker_second


def test_the_recording_audit_asks_the_second_listener_and_keeps_every_verdict(monkeypatch):
    from twobyteasr.glossary import adaptive_acoustics
    from twobyteasr.recognition import speech_coverage as coverage
    text, words = '我觉得这个他很好看', spoken('我觉得这个他很好看', 10.)
    rows = [online(text, 10., words=words), NEXT]
    heard = [w for i, w in enumerate(words) if i != 5]+AFTER
    grid = measured(heard)
    events, notes = [], []
    monkeypatch.setattr(adaptive_acoustics, 'for_recording', lambda context: None)
    monkeypatch.setattr(tails, 'second_listener', lambda: (lambda _p, _s: frames(heard, shift=.06)))

    def run(**switches):
        events.clear()
        notes.clear()
        legacy = NS(FIRERED_ASR_BACKEND='local', USE_FIRERED_BOUNDARY_REFINEMENT=True, **switches,
                    add_review_item=lambda *a, **k: notes.append(a[1:3]),
                    record_run_event=lambda name, **k: events.append((name, k)))
        ranges = [dict(start=0., end=SECONDS, detector='firered_vad')]
        context = NS(speech_coverage=coverage.make_state(ranges, rows, duration=SECONDS), recognition_purpose='final')
        payload = dict(segments=list(rows), references=list(rows))
        result = dict(metadata=dict(sound_frames=[dict(kept_sound(heard, shift=evidence.SHIFT), offset=0., duration=SECONDS)]))
        recording_foreground.audit_recording(payload, grid, sound(), context, legacy, single_lane=True,
                                             cancel=lambda: None, sound=result)
        return payload, context.speech_coverage

    payload, state = run()
    assert payload['segments'][0]['text'] == '我觉得这个很好看'
    listed = only(state['final_words'])
    assert listed['verdict'] == 'REMOVE' and listed['reason'] == 'absent_both' and listed['auto'] is True
    assert listed['listeners'] == ['FireRedASR2-AED', 'SenseVoiceSmall']
    edit = payload['segments'][0]['recording_edit']
    assert edit['kind'] == 'remove_verified_words' and edit['before'] == text and edit['words'][0]['text'] == '他'
    assert payload['segments'][0]['provider_source']['raw_sentence_text'] == text+'。', 'the provider text is evidence'
    record = dict(events)['final_word_evidence']
    assert record['policy'] == tails.VERSION and record['second_listener'] and 'seconds' in record
    assert any('多出的字已校正' == title for title, _detail in notes)
    # Switched off for the run: the second round's rules alone, which leave the inside of a line alone.
    payload, state = run(USE_SECOND_SOUND_LISTENER=False)
    assert payload['segments'][0]['text'] == text and not dict(events)['final_word_evidence']['second_listener']

    # The person confirmed this word as spoken after the same words in other recordings: listed, never removed.
    from twobyteasr.glossary import listen_learning

    class Known:
        protect = staticmethod(lambda finding, pcm: False)
        word_history = staticmethod(lambda char: {})
        review_only = staticmethod(lambda item: item['suffix'] == '他')
    monkeypatch.setattr(listen_learning, 'for_recording', lambda context: Known())
    payload, state = run()
    assert payload['segments'][0]['text'] == text
    listed = only(state['final_words'])
    assert listed['verdict'] == 'REVIEW' and listed['reason'] == 'confirmed_elsewhere' and listed['auto'] is False
    assert any('确认过' in detail for _title, detail in notes)


# What a second pair of eyes found (2026-12-24): each case below changed the text before and must not again.

def test_a_word_is_not_lost_when_two_words_move_through_a_line_of_one_word():
    a = spoken('我去看看', 10.)+[dict(text='走', start=10.8, end=11.)]
    b = [dict(text='吧', start=12.8, end=12.84)]
    c = spoken('就这样', 14.)
    heard = spoken('我去看看', 10.)+[dict(text='走', start=11.6, end=11.8), dict(text='吧', start=11.8, end=12.)]+c
    rows = [online('我去看看走', 10., words=a), online('吧', 12.8, words=b), online('就这样', 14., words=c)]
    for second in (heard, None):
        lines, _found, _ = judge(rows, heard, second)
        assert ''.join(lines) == '我去看看走吧就这样', lines


@pytest.mark.parametrize('answer', ['好', '不是'])
def test_a_short_answer_between_two_sentences_is_only_listed(answer):
    before, line, after = online('前面说了一句话', 7.5), online(answer, 10.), online('后面还有一句话', 11.2)
    heard = spoken('前面说了一句话', 7.5)+spoken('后面还有一句话', 11.2)
    lines, found, _ = judge([before, line, after], heard, heard)
    assert lines == [before['text'], answer, after['text']], [(x['suffix'], x['action'], x['reason']) for x in found]
    assert {x['reason'] for x in found if x['action'] == 'review'} == {'alone_in_pause'}


def test_a_doubled_word_gets_the_guards_every_word_gets():
    # 看着书 was said, 看看书 written: a wrong word, not a second copy.
    text, words = '我看看书了', spoken('我看看书了', 10.)
    heard = [w for i, w in enumerate(words) if i != 2]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard, other=(words[2]['start'], '着'))
    assert lines[0] == text and 'another_sound' in {x['reason'] for x in found if x['action'] == 'review'}
    # 谢谢 with a light second syllable: half a word is never cut off.
    text, words = '谢谢你们帮忙', spoken('谢谢你们帮忙', 10.)
    heard = words[1:]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard)
    assert lines[0] == text and not [x for x in found if x['action'] == 'remove']
    # 他说得对对吧: two separate words written twice still become one.
    text, words = '他说得对对吧', spoken('他说得对对吧', 10.)
    heard = [w for i, w in enumerate(words) if i != 4]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard)
    assert lines[0] == '他说得对吧' and only(found, 'remove')['reason'] == 'said_once'


def test_words_missed_together_keep_the_guards_of_each():
    # 得 + the first half of 确实: together they are no invented word.
    text, words = '我觉得确实他很好看', spoken('我觉得确实他很好看', 10.)
    heard = [w for i, w in enumerate(words) if i not in (2, 3)]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard)
    assert lines[0] == text and not [x for x in found if x['action'] == 'remove']
    # Another voice over the first syllable counts as much as over the last.
    text, words = '十字路口露营对不对', spoken('十字路口露营对不对', 10.)
    heard = words[:6]+AFTER
    for k in (6, 8):
        voice = [dict(start=words[k]['start']+.01, end=words[k]['end']-.01)]
        lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard, conflicts=voice)
        assert lines[0] == text and not [x for x in found if x['action'] == 'remove'], k
    # 是吧 at the end of a line is the mood word once more.
    text, words = '这个真的很好看是吧', spoken('这个真的很好看是吧', 10.)
    lines, found, _ = judge([online(text, 10., words=words), NEXT], words[:-2]+AFTER, words[:-2]+AFTER)
    assert lines[0] == text and 'interjection' in {x['reason'] for x in found if x['action'] == 'review'}


def test_a_line_whose_word_clock_does_not_spell_it_is_never_cut_on_silence_alone():
    words = spoken('保密协议', 10.)+[dict(text='哦', start=10.8, end=11.)]
    row = online('保密协议我', 10., words=words)
    heard = spoken('保密协议', 10.)+AFTER
    pcm = sound()
    pcm[round(10.82*16000):round(13.9*16000)] *= .0005
    for second in (None, lambda _p, _s: frames(heard, shift=.06)):
        payload = dict(segments=[dict(row), NEXT])
        found = tails.review(payload, measured(heard), pcm, speech=[(0., 10.85), (13.9, SECONDS)], frames=frames(heard),
                             second=second)
        tails.apply(payload, found, [])
        assert payload['segments'][0]['text'] == '保密协议我'
        assert not [x for x in found if x['action'] in ('remove', 'move')]


def test_the_word_clock_still_spells_the_line_after_several_words_went():
    text, words = '十字路口露营对不对', spoken('十字路口露营对不对', 10.)
    heard = words[:6]+AFTER
    payload = dict(segments=[online(text, 10., words=words), NEXT])
    found = tails.review(payload, measured(heard), sound(), speech=[(0., SECONDS)], frames=frames(heard),
                         second=lambda _p, _s: frames(heard, shift=.06))
    tails.apply(payload, found, [])
    row = payload['segments'][0]
    assert row['text'] == '十字路口露营'
    assert ''.join(w['text'] for w in tails.words_of(row)) == row['text'] == ''.join(t['text'] for t in row['tokens'])
    assert [w['text'] for w in row['recording_edit']['words']] == ['对', '不', '对']
    assert not any(x['spread'] for x in tails.candidates(payload['segments'], everywhere=True) if x['row'] is row)


def test_a_copy_the_user_put_back_or_a_term_is_not_the_one_that_goes():
    first, second = '银行刚才收到的预告信就', '就和之前的一样'
    a, b = spoken(first, 10.), spoken(second, 12.4)
    heard = a[:-1]+b
    rows = [online(first, 10., words=a), online(second, 12.4, words=b)]
    lines, _found, _ = judge(rows, heard, heard)
    assert lines == [first[:-1], second], 'unprotected: the line before gives its copy up'
    kept = lambda item: abs(item['start']-a[-1]['start']) < .01     # noqa: E731
    lines, _found, _ = judge(rows, heard, heard, guarded=kept)
    assert lines[0] == first and ''.join(lines).count('就') >= 1
    lines, _found, _ = judge(rows, heard, heard, protected=['预告信就'])
    assert lines[0] == first


def test_neighbours_both_listeners_miss_are_left_out_when_a_going_word_is_weighed_again():
    # 我 goes; 吗 beside it is missed too but only listed (a mood word): it must not bend the scores of 我.
    text, words = '你看这个我吗很好看', spoken('你看这个我吗很好看', 10.)
    heard = [w for i, w in enumerate(words) if i not in (4, 5)]+AFTER
    lines, found, _ = judge([online(text, 10., words=words), NEXT], heard, heard)
    assert all(x['action'] in ('keep', 'review', 'remove') for x in found)
    assert '很好看' in lines[0] and '你看这个' in lines[0]
