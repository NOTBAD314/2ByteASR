"""Invented final words are removed on evidence; spoken ones never are."""
import sys
from types import SimpleNamespace as NS

import numpy as np
import pytest

import subtitle_core  # noqa: F401 - import order of the recognition package
from twobyteasr.recognition import recording_foreground, sound_evidence as evidence, tail_evidence as tails

STEP = .2


def spoken(text, start, *, step=STEP):
    return [dict(text=c, start=round(start+i*step, 3), end=round(start+(i+1)*step, 3)) for i, c in enumerate(text)]


def measured(*parts):
    """FireRed words; ctc.py ends each one where the next begins, at most 1.5 average lengths later."""
    words = sorted((w for part in parts for w in part), key=lambda w: w['start'])
    ends = [b['start'] for b in words[1:]]+[words[-1]['end']]
    mean = sum(e-w['start'] for w, e in zip(words, ends))/len(words)
    return [dict(w, end=round(min(e, w['start']+max(1.5*mean, .04)) if e-w['start'] > 2*mean else e, 3),
                 timing_basis='firered_ctc_measured') for w, e in zip(words, ends)]


def sound(*voices, seconds=40, level=.1, floor=.002):
    """Noise at speaking level inside the given ranges and a quiet room elsewhere."""
    rng = np.random.default_rng(3)
    pcm = rng.standard_normal(round(seconds*16000)).astype(np.float32)*floor
    for low, high in voices:
        low, high = round(low*16000), round(high*16000)
        pcm[low:high] = rng.standard_normal(high-low).astype(np.float32)*level
    return pcm


def online(text, start, *, last=None, raw=None):
    words = spoken(text, start)
    if last:
        words[-1] = dict(words[-1], start=last[0], end=last[1])
    return dict(start=start, end=words[-1]['end'], text=text, speaker='S00', source='api-primary',
                native_timing_owner=True, timestamp_source='qwen31_native_words', tokens=words, confidence=.78,
                provider_source=dict(raw_sentence_text=raw or text+'。', valid_word_times=words))


def kept_sound(words, seconds=40., offset=0.):
    """What the encoder keeps of these words: one clear frame each, blanks everywhere else."""
    names = ['', *sorted({c for w in words for c in w['text']})]
    count = round(seconds/evidence.SHIFT)
    scores = np.full((count, evidence.CHOICES), -20., np.float32)
    tokens = np.zeros((count, evidence.CHOICES), np.int64)
    tokens[:] = np.arange(evidence.CHOICES)+len(names)       # never seen: they only fill the ten places
    tokens[:, 0], scores[:, 0] = 0, -.001
    for word in words:
        frame = int((word['start']-offset+.04)/evidence.SHIFT)
        if 0 <= frame < count:
            tokens[frame, 0], scores[frame, 0] = names.index(word['text'][0]), -.001
            tokens[frame, 1], scores[frame, 1] = 0, -7.
    return evidence.pack(scores, tokens, lambda number: names[number] if number < len(names) else '<unk>')


def heard_frames(words, seconds=40.):
    return evidence.SoundFrames([(0., seconds, kept_sound(words, seconds))], tails._sound)


def judge(rows, grid, *, again=None, speech=((0., 40.),), pcm=None, kept=True, **options):
    """``again``: what the sound itself holds when that is not what FireRed wrote; ``kept``: an older result has none."""
    payload = dict(segments=list(rows), references=list(rows))
    pcm = sound(*((a+.08, b-.08) for a, b in speech)) if pcm is None else pcm
    windows = []

    def recognize(_pcm, asked):
        windows.extend(asked)
        return inside(grid if again is None else again, asked)

    found = tails.review(payload, grid, pcm, speech=speech, recognize=recognize,
                         frames=heard_frames(grid if again is None else again) if kept else None, **options)
    tails.apply(payload, found, tails._measured(grid))
    assert [r['text'] for r in payload['segments']] == [r['text'] for r in payload['references']]
    return [r['text'] for r in payload['segments']], {x['suffix']: x['action'] for x in found}, windows


def inside(words, windows):
    """The answer of the short windows: words and the sound of each window."""
    answers = []
    for low, high in windows:
        mine = [w for w in words if low <= w['start'] and w['end'] <= high+.3]
        answers.append((mine, evidence.SoundFrames([(low, high-low, kept_sound(mine, high-low, low))], tails._sound)))
    return answers


LATER = measured(spoken('后面还有一句话', 14.))
NEXT = online('后面还有一句话', 14.)


@pytest.mark.parametrize('text,heard,raw', [
    ('啊这', '啊', '啊这。'),
    ('他懒懒的不', '他蓝蓝的', '他懒懒的，不。'),
    ('保密协议我', '保密协议', '保密协议我。'),
    ('银行刚才收到的预告信就', '银行刚才收到的预告信', '银行刚才收到的预告信就。'),
])
def test_a_word_two_decodings_miss_where_nobody_speaks_is_removed(text, heard, raw):
    body = len(text)-1
    end = 10+body*STEP
    row = online(text, 10., last=(end+.05, end+.45), raw=raw)
    lines, actions, windows = judge([row, NEXT], measured(spoken(heard, 10.), LATER), speech=[(9.9, end+.08), (13.9, 16.)])
    assert lines == [text[:-1], NEXT['text']] and actions == {text[-1]: 'remove'}
    assert not windows, 'the pass over the recording already holds the answer; no model is started again'
    # Gaps only, or a result saved by an older version: one short window with scores of its own.
    lines, actions, windows = judge([row, NEXT], measured(spoken(heard, 10.), LATER), kept=False,
                                    speech=[(9.9, end+.08), (13.9, 16.)])
    assert lines == [text[:-1], NEXT['text']] and actions == {text[-1]: 'remove'}
    assert len(windows) == 1 and windows[0][1]-windows[0][0] < 10


@pytest.mark.parametrize('text', ['啊这', '他懒懒的不', '保密协议我', '银行刚才收到的预告信就', '我就知道他'])
def test_the_same_word_stays_when_either_decoding_has_it(text):
    body = 10+(len(text)-1)*STEP
    row = online(text, 10., last=(body+.05, body+.45), raw=text[:-1]+'，'+text[-1]+'。')
    silent = measured(spoken(text[:-1], 10.), LATER)
    full = measured(spoken(text, 10.), LATER)
    quiet = [(9.9, body+.08), (13.9, 16.)]
    for grid, again in ((full, silent), (silent, full)):
        lines, actions, _ = judge([row, NEXT], grid, again=again, speech=quiet)
        assert lines[0] == text and 'remove' not in actions.values()


@pytest.mark.parametrize('length', [.04, .2, .3, .45, 2.2])
@pytest.mark.parametrize('pause', [0., .6, 2.])
def test_missing_from_the_recognizer_alone_is_only_listed(length, pause):
    """Two silent decodings, but a voice is there. FireRed's word in front then
    stretches over the hole by itself (ctc.py), which says nothing about the sound."""
    row = online('保密协议我', 10., last=(10.8, 10.8+length), raw='保密协议，我。')
    after = online('后面还有一句话', 10.8+length+pause)
    heard = measured(spoken('保密协议', 10.), spoken('后面还有一句话', 10.8+length+pause))
    voice = [(9.9, 10.8+min(length, .35)+.1), (10.7+length+pause, 16.)]
    lines, actions, _ = judge([row, after], heard, speech=voice)
    assert lines[0] == '保密协议我' and actions == {'我': 'review'}


def test_a_loud_place_can_hide_a_voice_and_is_only_listed():
    """The voice detector heard nobody, but an effect there is as loud as the sentence."""
    row = online('保密协议我', 10., last=(10.85, 11.25), raw='保密协议，我。')
    grid, quiet = measured(spoken('保密协议', 10.), LATER), [(9.9, 10.88), (13.9, 16.)]
    assert judge([row, NEXT], grid, speech=quiet)[1] == {'我': 'remove'}
    lines, actions, _ = judge([row, NEXT], grid, speech=quiet, pcm=sound((10., 12.), (14., 16.)))
    assert lines[0] == '保密协议我' and actions == {'我': 'review'}


def test_an_answer_of_one_word_needs_every_sign_against_it():
    """A line of its own is mostly an answer. It goes only where no detector, no level and no score has anything."""
    for text in '不好对行谁来去啊':
        rows = [online('你真的要去吗', 8.), online(text, 10.), NEXT]
        silent = measured(spoken('你真的要去吗', 8.), LATER)
        quiet = [(7.9, 9.3), (13.9, 16.)]
        for grid, more in ((measured(spoken('你真的要去吗', 8.), spoken(text, 10.), LATER), {}), (silent, dict(
                again=measured(spoken('你真的要去吗', 8.), spoken(text, 10.), LATER))),
                (silent, dict(speech=[(7.9, 9.3), (9.9, 10.3), (13.9, 16.)])),
                (silent, dict(pcm=sound((8., 9.2), (10.02, 10.2), (14., 16.))))):
            lines, actions, _ = judge(rows, grid, **dict(dict(speech=quiet), **more))
            assert lines[1] == text and 'remove' not in actions.values()
        assert judge(rows, silent, speech=quiet)[0] == ['你真的要去吗', NEXT['text']]


@pytest.mark.parametrize('syllable', ['哦', '啊', '的', '那'])
def test_another_syllable_heard_there_is_no_silence(syllable):
    """FireRed wrote something else in front of the provider's time: somebody spoke."""
    row = online('保密协议我', 10., last=(11.02, 11.3), raw='保密协议，我。')
    grid = measured(spoken('保密协议'+syllable, 10.), LATER)
    lines, actions, _ = judge([row, NEXT], grid, speech=[(9.9, 11.), (13.9, 16.)])
    assert lines[0] == '保密协议我' and actions == {'我': 'review'}


@pytest.mark.parametrize('at', [11.2, 11.5, 11.8])
def test_the_first_word_of_the_next_sentence_moves_there(at):
    """银行刚才收到的预告信就 | 和这个长得一模一样: 就 is heard right in front of the next sentence."""
    row = online('刚才收到的预告信就', 8.4, last=(10.05, 10.45))
    after = online('和这个长得一模一样', at+.2)
    words = spoken('刚才收到的预告信', 8.4), spoken('就和这个长得一模一样', at)
    quiet = [(8.3, 10.05), (at-.1, 15.)]
    lines, actions, _ = judge([row, after], measured(*words), speech=quiet)
    assert lines == ['刚才收到的预告信', '就和这个长得一模一样'] and actions == {'就': 'move'}
    # Heard there by one decoding only: a spoken word with a doubtful clock.
    lines, actions, _ = judge([row, after], measured(*words), again=measured(words[0], words[1][1:]), speech=quiet)
    assert lines[0] == row['text'] and actions == {'就': 'keep'}
    payload = dict(segments=[row, after])
    grid = measured(*words)
    found = tails.review(payload, grid, sound((8.4, 10.), (at, 15.)), speech=quiet, recognize=lambda _p, w: inside(grid, w))
    tails.apply(payload, found, grid)
    moved = payload['segments'][1]
    assert moved['start'] == pytest.approx(at, abs=.05) and moved['tokens'][0]['text'] == '就' and moved['end'] == after['end']
    assert payload['segments'][0]['end'] <= 10.05


def test_neighbouring_windows_are_answered_one_by_one(monkeypatch):
    """Overlapping windows once went through the main grid's rule, which gives each
    overlap to one of them: 我, heard in its own window, was cut away and then removed."""
    import json
    from twobyteasr.recognition import asr
    truth = (spoken('就是这么个故事他', 21.)+spoken('保密协议我', 26.)+spoken('他懒懒的', 28.4)+spoken('后面还有一句话', 33.))

    def worker(command, _output, **_options):
        jobs = json.load(open(command[command.index('--manifest')+1], encoding='utf-8'))['jobs']
        rows = []
        for job in jobs:
            low, high = job['offset'], job['offset']+job['duration']
            words = [w for w in truth if low <= w['start'] and w['end'] <= high]
            rows.append(dict(segment_id=job['segment_id'], text=''.join(w['text'] for w in words), confidence=.9,
                             transcription_status='success', alignment_status='aligned',
                             timestamp_source='ctc_forced_alignment', timestamp_reliability='measured',
                             timestamp_geometry='validated',
                             sound_frames=kept_sound(words, job['duration'], low),
                             timestamp=[[w['text'], w['start']-low, w['end']-low] for w in words]))
        return dict(results=rows)

    monkeypatch.setattr(asr, '_run_isolated_asr_worker', worker)
    monkeypatch.setattr(asr, '_main_worker_python', lambda *_: sys.executable)
    monkeypatch.setattr('twobyteasr.runtime_paths.resolve_model_dir', lambda name: name)
    rows = [online('就是这么个故事他', 21., last=(22.5, 22.7)),
            online('保密协议我', 26., last=(26.8, 27.02), raw='保密协议，我。'),
            online('他懒懒的不', 28.4, last=(29.3, 29.5), raw='他懒懒的，不。'), online('后面还有一句话', 33.)]
    main = measured(spoken('就是这么个故事', 21.), spoken('保密协议', 26.), spoken('他懒懒的', 28.4), spoken('后面还有一句话', 33.))
    voices = [(20.9, 22.4), (25.9, 26.85), (28.3, 29.2), (32.9, 35.)]
    payload = dict(segments=rows)
    failed = []
    found = tails.review(payload, main, sound(*voices), speech=voices, recognize=tails._worker_recognize,
                         record=lambda name, **facts: failed.append(facts.get('error')))
    assert failed == [None]
    assert {x['suffix']+x['row']['text'][0]: x['action'] for x in found} == {'他就': 'keep', '我保': 'keep', '不他': 'remove'}


def test_a_failed_recheck_keeps_the_words_and_their_marks():
    row = online('他懒懒的不', 10., last=(10.9, 11.3), raw='他懒懒的，不。')
    grid, events = measured(spoken('他蓝蓝的', 10.), LATER), []

    def broken(*_):
        raise TimeoutError('75 s')

    found = tails.review(dict(segments=[row, NEXT]), grid, sound((10., 10.8), (14., 16.)), speech=[(9.9, 10.85), (13.9, 16.)],
                         recognize=broken, record=lambda name, **k: events.append(name))
    assert [x['action'] for x in found] == ['review'] and events == ['tail_words_not_rechecked']

    class CancelledError(Exception):
        pass

    def stopped(*_):
        raise CancelledError()

    with pytest.raises(CancelledError):
        tails.review(dict(segments=[row, NEXT]), grid, sound((10., 10.8)), recognize=stopped)


def test_a_recheck_that_stopped_early_is_no_answer():
    row = online('他懒懒的不', 10., last=(10.9, 11.3), raw='他懒懒的，不。')
    after = online('你等一下我', 11.9)
    grid = measured(spoken('他蓝蓝的', 10.), spoken('你等一下我', 11.9))
    quiet = [(9.9, 10.85), (11.8, 13.)]
    assert judge([row, after], grid, speech=quiet)[1]['不'] == 'remove'
    assert judge([row, after], grid, again=measured(spoken('他蓝蓝的', 10.)), speech=quiet)[1]['不'] == 'review'


def test_a_quiet_place_alone_is_not_enough():
    """No voice detected, but the local recognizer never followed the sentence there."""
    row = online('保密协议我', 10., raw='保密协议，我。')
    lines, actions, _ = judge([row, NEXT], LATER, speech=[(13.9, 16.)])
    assert lines[0] == '保密协议我' and 'remove' not in actions.values()


def test_without_a_second_decoding_nothing_is_removed():
    row = online('他懒懒的不', 10., last=(10.9, 11.3), raw='他懒懒的，不。')
    payload = dict(segments=[row, NEXT])
    found = tails.review(payload, measured(spoken('他蓝蓝的', 10.), LATER), np.zeros(16000*20, np.float32),
                         speech=[(9.9, 10.85), (13.9, 16.)], recognize=None)
    assert [x['action'] for x in found] == ['review']


@pytest.mark.parametrize('text', [
    '我知道啊', '好了', '你说的吗', '真的吧', '我我', '不不', '他他', '抓你', '原来是你', '不是我', '他会保护我', '送给你',
    '很适合他', '配不上他', '谢谢你', '除了我', '只有我', '跟着我', '别管我', '这样子', '没关系', '一共二十五', '走不走'])
def test_ordinary_endings_are_not_even_questioned(text):
    row = online(text, 10.)
    lines, actions, windows = judge([row, NEXT], LATER, speech=[(13.9, 16.)])
    assert lines[0] == text and set(actions.values()) <= {'keep'} and not windows
    lines, actions, windows = judge([row, NEXT], LATER, speech=[(13.9, 16.)], kept=False)
    assert lines[0] == text and not actions and not windows


@pytest.mark.parametrize('first,second', [('我', '我不知道'), ('就', '就是这样'), ('这', '这样吗'), ('不', '不是的')])
def test_a_stutter_stays(first, second):
    """The recognizer collapsed the stutter; the voice is there, so both words are kept."""
    rows = [online(first, 10.), online(second, 10.6), NEXT]
    lines, actions, _ = judge(rows, measured(spoken(second, 10.6), LATER), speech=[(9.9, 12.), (13.9, 16.)])
    assert lines[:2] == [first, second] and 'remove' not in actions.values()


def test_short_answers_and_a_real_trailing_word_stay():
    for text in ('不', '好', '对', '谁', '来'):
        row = online(text, 10.)
        lines, actions, _ = judge([row, NEXT], measured(spoken(text, 10.), LATER))
        assert lines[0] == text and 'remove' not in actions.values()
    row = online('可是这', 10., raw='可是这……')
    assert judge([row, NEXT], measured(spoken('可是这', 10.), LATER))[0][0] == '可是这'


def test_the_same_sound_written_differently_counts_as_heard():
    row = online('保密协议我', 10., last=(10.85, 11.2), raw='保密协议，我。')
    lines, actions, _ = judge([row, NEXT], measured(spoken('保密协议窝', 10.), LATER), speech=[(9.9, 10.9), (13.9, 16.)])
    assert lines[0] == '保密协议我' and set(actions.values()) <= {'keep'}


def test_another_voice_cut_down_to_one_word_gets_its_own_row():
    row = online('一定很漂亮这', 10., last=(11.05, 13.25))
    clerk = '这件衣服跟你真是太搭了'
    grid = measured(spoken('一定很漂亮', 10.), spoken(clerk, 11.05, step=.17), spoken('侦探阁下', 14.))
    after = online('侦探阁下', 14.)
    payload = dict(segments=[row, after], references=[row, after])
    found = tails.review(payload, grid, sound((10., 16.)), speech=[(9.9, 16.)], recognize=lambda _p, w: inside(grid, w))
    tails.apply(payload, found, tails._measured(grid))
    assert [r['text'] for r in payload['segments']] == ['一定很漂亮', clerk, '侦探阁下']
    voice = payload['segments'][1]
    assert voice['source'] == 'firered-gap-fill' and 11. <= voice['start'] < voice['end'] <= 13.3
    assert payload['segments'][0]['end'] <= voice['start']
    assert '试听' in tails.note(found[0])[1]


def test_the_first_word_of_the_next_sentence_is_not_taken_for_another_voice():
    row = online('神探阁下我', 10., last=(10.85, 12.))
    after = online('我还是在外面等您吧', 12.4)
    grid = measured(spoken('神探阁下', 10.), spoken('我还是在外面等您吧', 12.3))
    lines, actions, _ = judge([row, after], grid)
    assert lines == ['神探阁下我', '我还是在外面等您吧'] and 'voice' not in actions.values()


def test_a_term_a_foreign_row_and_an_overlap_are_left_alone():
    row = online('他懒懒的不', 10., last=(10.9, 11.3), raw='他懒懒的，不。')
    grid, quiet = measured(spoken('他蓝蓝的', 10.), LATER), [(9.9, 10.85), (13.9, 16.)]
    assert judge([row, NEXT], grid, speech=quiet, protected={'懒懒的不'})[0][0] == row['text']
    assert judge([row, NEXT], grid, speech=quiet, conflicts=[dict(start=10.5, end=12.)])[0][0] == row['text']
    for change in (dict(source='firered-gap-fill'), dict(overlapping_speaker_conflict=True), dict(timestamp_source='aligner')):
        assert judge([dict(row, **change), NEXT], grid, speech=quiet)[0][0] == row['text']


def test_rechecks_are_bounded_and_a_removed_word_is_no_text_loss():
    from twobyteasr.recognition import speech_coverage as coverage
    rows, grid, speech = [], [], []
    for n in range(20):
        start = 5.+n*8
        rows.append(online('保密协议我', start, last=(start+.85, start+1.25), raw='保密协议，我。'))
        grid += spoken('保密协议', start)
        speech.append([start-.1, start+.86])
    rows.append(online('后面还有一句话', 170.))
    grid = measured(grid, spoken('后面还有一句话', 170.))
    context = NS(speech_coverage=coverage.make_state([dict(start=a, end=b, detector='firered_vad') for a, b in speech],
                                                     rows, duration=180.), recognition_purpose='final')
    coverage.checkpoint(context.speech_coverage, 'primary', rows)
    asked, notes, events = [], [], []
    legacy = NS(FIRERED_ASR_BACKEND='local', USE_FIRERED_BOUNDARY_REFINEMENT=True,
                add_review_item=lambda *a, **k: notes.append(a), record_run_event=lambda name, **k: events.append(name))

    def recognize(_pcm, windows):
        asked.extend(windows)
        return inside(grid, windows)

    original, tails._worker_recognize = tails._worker_recognize, recognize
    try:
        payload = dict(segments=list(rows), references=list(rows))
        recording_foreground.audit_recording(payload, grid, sound(*((a+.1, b-.06) for a, b in speech), seconds=180), context, legacy,
                                             single_lane=True, cancel=lambda: None)
    finally:
        tails._worker_recognize = original
    texts = [r['text'] for r in payload['segments']]
    assert len(asked) == tails.MAX_WINDOWS == texts.count('保密协议')
    assert sum(b-a for a, b in asked) < 120
    for stage in ('language_acceptance', 'proofread'):
        coverage.checkpoint(context.speech_coverage, stage, payload['segments'])
    assert not [g for g in context.speech_coverage['gaps'] if g.get('reason') == 'downstream_text_loss']
    assert len(context.speech_coverage['final_words']) == 20 and 'final_word_evidence' in events
    assert sum(n[1] == '句尾已校正' for n in notes) == tails.MAX_WINDOWS
    edit = next(r for r in payload['segments'] if r['text'] == '保密协议')['recording_edit']
    assert edit['before'] == '保密协议我' and edit['evidence']['recheck']['state'] == 'silent'
    # The provider's own answer is never rewritten.
    assert payload['segments'][0]['provider_source']['raw_sentence_text'] == '保密协议，我。'


def test_the_long_recording_gets_more_rechecks_but_never_unbounded():
    items = [dict(start=20.+n*30, end=20.4+n*30, signs=['mark_before'], facts={}) for n in range(200)]
    for duration, limit in ((600., 12), (3600., 30), (36000., 48)):
        fresh = [dict(x) for x in items]
        windows = tails._windows(fresh, duration)
        assert len(windows) == min(limit, sum(x['start']+BEFORE_END < duration for x in items))
        assert sum(x['window'][1]-x['window'][0] for x in windows) <= max(110., .08*duration)
        assert windows == sorted(windows, key=lambda x: x['window'])


BEFORE_END = .4


def test_removed_words_do_not_return_through_proofreading_or_delivery():
    """The later stages rebuild lines from the payload rows and their references."""
    row = online('他懒懒的不', 10., last=(10.9, 11.3), raw='他懒懒的，不。')
    payload = dict(segments=[row, NEXT], references=[row, NEXT])
    grid = measured(spoken('他蓝蓝的', 10.), LATER)
    found = tails.review(payload, grid, sound((10., 10.8), (14., 16.)), speech=[(9.9, 10.85), (13.9, 16.)],
                         recognize=lambda _p, w: inside(grid, w))
    tails.apply(payload, found, tails._measured(grid))
    for name in ('segments', 'references'):
        first = payload[name][0]
        assert first['text'] == '他懒懒的' and ''.join(t['text'] for t in first['tokens']) == '他懒懒的'
        assert first['end'] <= 10.9
    # A second pass over the same rows finds nothing more to do.
    again = tails.review(payload, grid, sound((10., 10.8), (14., 16.)), speech=[(9.9, 10.85), (13.9, 16.)],
                         recognize=lambda _p, w: inside(grid, w))
    assert not [x for x in again if x['action'] == 'remove']


def test_an_energy_detector_is_no_witness_and_the_users_memory_is_asked(monkeypatch):
    """Low volume plus one silent model is not enough; a protected ending stays."""
    from twobyteasr.glossary import adaptive_acoustics
    from twobyteasr.recognition import speech_coverage as coverage
    rows = [online('保密协议我', 10., last=(10.85, 11.25)), NEXT]
    grid = measured(spoken('保密协议', 10.), LATER)
    pcm = sound((10., 10.8), (14., 16.))
    legacy = NS(FIRERED_ASR_BACKEND='local', USE_FIRERED_BOUNDARY_REFINEMENT=True,
                add_review_item=lambda *a, **k: None, record_run_event=lambda *a, **k: None)
    monkeypatch.setattr(tails, '_worker_recognize', lambda _p, w: inside(grid, w))

    def run(detector):
        speech = [dict(start=a, end=b, detector=detector) for a, b in ((9.9, 10.88), (13.9, 16.))]
        context = NS(speech_coverage=coverage.make_state(speech, rows, duration=40.), recognition_purpose='final')
        payload = dict(segments=list(rows))
        recording_foreground.audit_recording(payload, grid, pcm, context, legacy, single_lane=True, cancel=lambda: None)
        return payload['segments'][0]['text']

    monkeypatch.setattr(adaptive_acoustics, 'for_recording', lambda context: None)
    assert run('firered_vad') == '保密协议' and run('energy') == '保密协议我'
    asked = []
    memory = NS(protect=lambda finding, pcm: asked.append(finding['suffix']) or True, plan=NS(valid=lambda: True))
    monkeypatch.setattr(adaptive_acoustics, 'for_recording', lambda context: memory)
    assert run('firered_vad') == '保密协议我' and asked == ['我']


def through_the_pipeline(rows, grid, speech, *, voice=None, frames=True, single_lane=True, pcm=None, monkeypatch=None):
    """add_overlap_rows and then audit_recording, in the order the pipeline runs them."""
    from twobyteasr.recognition import speech_coverage as coverage
    from twobyteasr.recognition.overlap_fill import add_overlap_rows
    notes, events = [], []
    legacy = NS(FIRERED_ASR_BACKEND='local', USE_FIRERED_BOUNDARY_REFINEMENT=True,
                add_review_item=lambda *a, **k: notes.append(a[1:3]), record_run_event=lambda name, **k: events.append((name, k)))
    ranges = [dict(start=a, end=b, detector='firered_vad') for a, b in speech]
    context = NS(speech_coverage=coverage.make_state(ranges, rows, duration=40.), recognition_purpose='final')
    payload = dict(segments=list(rows), references=list(rows))
    add_overlap_rows(context.speech_coverage, payload, grid, legacy, insert=not single_lane)
    result = dict(metadata=dict(sound_frames=[dict(kept_sound(grid if voice is None else voice), offset=0., duration=40.)]))
    recording_foreground.audit_recording(payload, grid, sound(*((a+.08, b-.08) for a, b in speech)) if pcm is None else pcm,
                                         context, legacy, single_lane=single_lane, cancel=lambda: None,
                                         sound=result if frames else None)
    return payload, context.speech_coverage, notes, events


def test_a_listed_second_voice_does_not_shield_the_word_it_explains():
    """42:54 of the reported hour. With speakers off the overlap pass only lists the clerk's sentence; it was
    then taken for a conflict, so the 这 cut out of that very sentence was never judged and stayed."""
    clerk = '这件衣服跟你真是太搭了'
    rows = [online('一定很漂亮', 10.), online('这', 11.05, last=(11.05, 13.25)), online('侦探阁下', 14.)]
    grid = measured(spoken('一定很漂亮', 10.), spoken(clerk, 11.05, step=.17), spoken('侦探阁下', 14.))
    payload, state, _notes, _ = through_the_pipeline(rows, grid, [(9.9, 16.)])
    assert [r['text'] for r in payload['segments']] == ['一定很漂亮', clerk, '侦探阁下']
    assert not [r for r in state['overlap_fill']['rows'] if r.get('inserted') is False], 'not listed a second time'


@pytest.mark.parametrize('text,heard', [('保密协议我', '保密协我'), ('他懒懒的不', '他蓝蓝不')])
def test_a_word_written_in_the_place_of_a_lost_syllable_was_said(text, heard):
    row = online(text, 10., last=(10.95, 11.35), raw=text[:-1]+'，'+text[-1]+'。')
    grid = measured(spoken(heard[:-1], 10.), [dict(text=heard[-1], start=10.78, end=11.)], LATER)
    for frames in (True, False):
        lines, actions, _ = judge([row, NEXT], grid, speech=[(9.9, 10.98), (13.9, 16.)], kept=frames)
        assert lines[0] == text and 'remove' not in actions.values()


def test_low_volume_is_no_reason_without_a_trained_detector():
    row = online('保密协议我', 10., last=(10.95, 11.35), raw='保密协议，我。')
    grid = measured(spoken('保密协议', 10.), LATER)
    lines, actions, _ = judge([row, NEXT], grid, speech=(), pcm=sound((10., 10.8), (14., 16.)))
    assert lines[0] == '保密协议我' and actions['我'] == 'review'


@pytest.mark.parametrize('level', [.03, .012])
def test_something_starts_there_although_nobody_recognized_it(level):
    """A trailing word far softer than its sentence, missed by the detector and by FireRed, still has an onset."""
    row = online('保密协议我', 10., last=(11.1, 11.4), raw='保密协议，我。')
    pcm = sound((10., 10.8), (14., 16.))
    rng = np.random.default_rng(5)
    pcm[round(11.15*16000):round(11.38*16000)] = rng.standard_normal(round(11.38*16000)-round(11.15*16000)).astype(np.float32)*level
    grid = measured(spoken('保密协议', 10.), LATER)
    faint = grid+[dict(text='沃', start=11.15, end=11.3, timing_basis='firered_ctc_measured')]
    lines, actions, _ = judge([row, NEXT], grid, again=faint, speech=[(9.9, 10.9), (13.9, 16.)], pcm=pcm)
    assert lines[0] == '保密协议我' and actions.get('我') in (None, 'keep')
    if level > .02:
        assert judge([row, NEXT], grid, speech=[(9.9, 10.9), (13.9, 16.)], pcm=pcm)[1] == {'我': 'review'}


def test_invented_words_at_every_edge_go_and_the_rest_of_the_line_stays():
    """First word, a word beside a pause inside a row, and last word: line breaking can no longer hide one."""
    grid = measured(spoken('前面一句说完了', 8.), spoken('保密协议', 12.), spoken('后面还有一句话', 16.))
    speech = [(7.9, 9.45), (11.9, 12.85), (15.9, 18.)]
    first = online('这保密协议', 11.2)
    first['tokens'] = first['provider_source']['valid_word_times'] = [dict(text='这', start=10.6, end=10.9), *spoken('保密协议', 12.)]
    first.update(start=10.6, end=12.8)
    inside_row = [*spoken('保密协议', 12.), dict(text='就', start=13.6, end=13.9), *spoken('后面还有一句话', 16.)]
    middle = dict(online('保密协议就后面还有一句话', 12.), end=17.4, tokens=inside_row,
                  provider_source=dict(raw_sentence_text='保密协议，就，后面还有一句话。', valid_word_times=inside_row))
    lines, actions, _ = judge([online('前面一句说完了', 8.), first, online('后面还有一句话', 16.)], grid, speech=speech)
    assert lines == ['前面一句说完了', '保密协议', '后面还有一句话'] and actions['这'] == 'remove'
    payload = dict(segments=[online('前面一句说完了', 8.), middle])
    found = tails.review(payload, grid, sound(*((a+.08, b-.08) for a, b in speech)), speech=speech, frames=heard_frames(grid))
    tails.apply(payload, found, grid)
    row = payload['segments'][1]
    assert row['text'] == '保密协议后面还有一句话' and ''.join(t['text'] for t in row['tokens']) == row['text']
    assert row['recording_edit']['before'] == '保密协议就后面还有一句话' and row['recording_edit']['words'][0]['text'] == '就'
    assert (row['start'], row['end']) == (12., 17.4)
    # Said, in the same places: nothing is touched.
    said = measured(spoken('前面一句说完了', 8.), [dict(text='这', start=10.6, end=10.9)], spoken('保密协议', 12.),
                    [dict(text='就', start=13.6, end=13.9)], spoken('后面还有一句话', 16.))
    for rows in ([online('前面一句说完了', 8.), first, NEXT], [online('前面一句说完了', 8.), middle]):
        lines, actions, _ = judge(rows, grid, again=said, speech=speech)
        assert lines[1] == rows[1]['text'] and 'remove' not in actions.values()


def test_half_of_a_word_is_never_cut_off():
    """确实 heard as 是: without 确 the line would read 实."""
    row = online('她很可爱啊确实', 10.)
    lines, actions, _ = judge([row, NEXT], measured(spoken('她很可爱啊确', 10.), LATER), speech=[(9.9, 11.2), (13.9, 16.)])
    assert lines[0] == '她很可爱啊确实' and actions == {'实': 'review'}


PROTECTED = ['我不知道', '他不是', '我就', '可以啊', '好吧', '这就是', '行不行', '你看这', '我我还要', '真的吗', '不', '啊']


@pytest.mark.parametrize('text', PROTECTED+['一定很漂亮这', '那是它', '找到了她', '来过的', '就到这里吧', '灯光', '去了那', '他把', '还是也', '人在', '她还'])
def test_whatever_was_said_stays_when_only_the_sound_has_it(text):
    """FireRed's text may miss the word and the detector may miss the voice: the sound itself still protects it."""
    row = online(text, 10., raw=text[:-1]+'，'+text[-1]+'。' if len(text) > 1 else text)
    silent = measured(spoken(text[:-1], 10.), LATER) if len(text) > 1 else LATER
    end = 10+(len(text)-1)*STEP
    lines, actions, _ = judge([row, NEXT], silent, again=measured(spoken(text, 10.), LATER), speech=[(9.9, max(10.3, end+.05)), (13.9, 16.)])
    assert lines[0] == text and 'remove' not in actions.values()


def test_with_several_speakers_only_undisturbed_lines_are_judged():
    grid = measured(spoken('保密协议', 10.), LATER)
    quiet = [(9.9, 10.88), (13.9, 16.)]
    row = online('保密协议我', 10., last=(10.85, 11.25), raw='保密协议，我。')
    # Nobody is told apart yet (speakers found on this computer come later): only listed.
    payload, state, _notes, _ = through_the_pipeline([row, NEXT], grid, quiet, single_lane=False)
    assert payload['segments'][0]['text'] == '保密协议我' and [x['action'] for x in state['final_words']] == ['review']
    far = dict(online('等一下', 30.), speaker='S01')
    payload, state, _notes, _ = through_the_pipeline([row, NEXT, far], grid, quiet, single_lane=False)
    assert payload['segments'][0]['text'] == '保密协议'
    other = dict(online('等一下', 11.6), speaker='S01')
    payload, state, _notes, _ = through_the_pipeline([row, other, NEXT], grid, quiet, single_lane=False)
    assert payload['segments'][0]['text'] == '保密协议我'


def test_the_kept_sound_survives_the_result_schema_and_stays_small():
    from twobyteasr.recognition import asr_schema
    words = spoken('保密协议', 10.)
    kept = kept_sound(words, 40.)
    row = dict(segment_id=1, text='保密协议', confidence=.9, timestamp=[[w['text'], w['start'], w['end']] for w in words],
               timestamp_reliability='measured', timestamp_geometry='validated', timestamp_source='ctc_forced_alignment',
               alignment_status='aligned', transcription_status='success', sound_frames=kept)
    empty = dict(segment_id=2, text='', timestamp=[], transcription_status='success', sound_frames=kept)
    result = asr_schema.normalize_firered_worker_result(dict(results=[row, empty]), [
        dict(segment_id=1, offset=0., duration=40.), dict(segment_id=2, offset=100., duration=40.)])
    frames = evidence.frames_of(result, tails._sound)
    assert [w[0] for w in frames.windows] == [0., 100.], 'a window without words was listened to as well'
    assert frames.best(tails._sound('密'), 10.1, 10.5) > .9 > .01 > frames.best(tails._sound('我'), 9., 12.)
    assert all('sound_frames' not in s for s in result['segments']) and len(kept['data']) < 40_000
    assert not evidence.frames_of(dict(segments=[], metadata={}), tails._sound)


def test_memory_only_orders_and_protects():
    """word_history decides who is heard first when windows are short; it never removes anything."""
    items = [dict(start=20.+n*30, end=20.4+n*30, signs=['mark_before'], facts={}, suffix='这' if n == 199 else '我') for n in range(200)]
    first = [x['start'] for x in tails._windows([dict(x) for x in items], 600.*12)]
    ranked = [x['start'] for x in tails._windows([dict(x) for x in items], 600.*12, lambda x: 3 if x['suffix'] == '这' else 0)]
    assert items[199]['start'] not in first and items[199]['start'] in ranked and len(first) == len(ranked)


def test_a_voice_in_the_place_is_only_overruled_without_any_doubt():
    item = dict(conflict=False, inside_word=False, body='他说', repeated=False, facts=dict(
        room=.42, voiced=.42, no_onset=True, onset_db=3., quieter_db=9.), measure=dict(gain=-8.7))
    speech = [dict(start=0., end=9.)]
    assert not tails._proved(item, speech)
    assert tails._proved(dict(item, measure=dict(gain=-13.)), speech)
    item['facts']['voiced'] = .10
    assert tails._proved(item, speech)
