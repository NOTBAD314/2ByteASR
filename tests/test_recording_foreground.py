"""Regression cases for music-only gaps and weak isolated word anchors."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

from twobyteasr.recognition import speech_coverage as sc
from twobyteasr.recognition.recording_foreground import audit_recording, delivery_lines, inspect_rows


def test_confirmed_non_speech_cannot_return_through_neighbor_hole():
    state = sc.make_state([dict(start=1, end=3), dict(start=4, end=6)], [], duration=8, identity='pcm')
    first, second = state['gaps']
    state['decisions'] = {first['id']: dict(status='non_speech', source_identity='pcm', start=1, end=3)}
    tokens = [dict(start=t, end=t+.2, text=ch) for t, ch in zip([1, 1.4, 1.8, 4, 4.4, 4.8], '背景歌说话人')]
    sc.corroborate(state, tokens)
    rows = sc.fill_from_independent(state, [], tokens, duration=8)
    assert ''.join(r['text'] for r in rows) == '说话人'
    assert first['status'] == 'non_speech'
    assert not sc.pending(state)



def bed():
    t = np.arange(160000)/16000.
    frequency = np.repeat(np.resize(np.arange(180, 460, 30), 50), 3200)
    audio = .01*np.sin(np.cumsum(2*np.pi*frequency/16000))
    audio += .005*np.sin(2*np.pi*640*t) + .005*np.sin(2*np.pi*920*t)
    audio[:32000] += .4*np.sin(2*np.pi*240*t[:32000])
    return audio.astype(np.float32)


def song():
    return dict(start=4., end=6., text='珍惜彼此', speaker='RECOVERY_1_UNKNOWN')


def words():
    return [dict(text=c, start=4+i*.45, end=4.4+i*.45) for i, c in enumerate('珍惜彼此')]


@pytest.mark.parametrize('gain', [.25, 1.])
def test_background_admission_is_local_reversible_and_does_not_take_mixed_cues(gain):
    from twobyteasr.recognition import background_lyrics as bl
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    reviews = []
    legacy = NS(record_run_event=lambda *a, **kw: None, add_review_item=lambda *a, **kw: reviews.append(a))
    ctx = NS(speech_coverage={}, asr_settings_snapshot={})
    row = song()
    audit_recording(dict(segments=[row]), words(), gain*bed(), ctx, legacy, single_lane=True, cancel=lambda: None)
    assert row == song()
    cue = NS(start=4, end=6, text=row['text'])
    lines = delivery_lines([cue, NS(start=4, end=6, text='我说珍惜彼此'),
                            NS(start=8, end=10, text=cue.text)], ctx.speech_coverage)
    assert [r['text'] for r in lines] == [cue.text]
    project = SubtitleProject(media=StudioMedia(path='x.mp4'), speakers=[StudioSpeaker('S00')],
                              cues=[StudioCue('id', 4000, 6000, cue.text, speaker_id='S00')])
    project.generation_metadata[bl.METADATA_KEY] = dict(lines=lines, local_policy='foreground-v1')
    assert bl.apply_to_project(project) == 1
    assert bl.adopt(project, dict(status='completed', lines=[])) == 0
    assert project.generation_metadata[bl.METADATA_KEY]['lines'] == lines
    assert project.cues[0].speaker_id in project.hidden_speaker_ids()
    project.validate()
    audit_recording(dict(segments=[row]), words(), gain*bed(), ctx, legacy, single_lane=False, cancel=lambda: None)
    assert not delivery_lines([cue], ctx.speech_coverage)
    assert reviews[-1][1] == '疑似背景歌声'


@pytest.mark.parametrize('case', ['whisper', 'overlap', 'loud', 'tone', 'foreground', 'disabled',
                                  'no_evidence', 'primary', 'known_conflict'])
def test_dialogue_and_inconclusive_music_are_not_hidden(case):
    pcm = bed()
    row = song()
    if case == 'whisper':
        pcm[64000:96000] = np.random.default_rng(8).normal(scale=.003, size=32000)
    elif case in ('overlap', 'loud', 'foreground'):
        pcm[67000:69000] += {'loud': .9, 'overlap': .06, 'foreground': .3}[case]
    elif case == 'tone':
        pcm[64000:96000] = .01*np.sin(2*np.pi*300*np.arange(32000)/16000)
    elif case == 'primary':
        row['speaker'] = 'S00'
    elif case == 'known_conflict':
        row['overlapping_speaker_conflict'] = True
    found = inspect_rows([row], [] if case == 'no_evidence' else words(), pcm, lyrics=case != 'disabled')
    assert not any(r['action'] == 'lyrics_lane' for r in found)


def tail(text):
    return dict(start=.1, end=2.6, text=text, provider_source=dict(raw_sentence_text=text[:-1]+'，'+text[-1]+'。',
                valid_word_times=[{}, {}, dict(start=2.2, end=2.6, text=text[-1]+'。')]))


def test_tail_requires_native_word_pause_and_conflicting_audio_and_remains_reversible():
    row = tail('这个出奇异血脉可')
    found, = inspect_rows([row], words(), bed())
    assert found['alternative'] == '这个出奇异血脉'
    assert found['action'] == 'review' and row['text'].endswith('可')
    assert not inspect_rows([row], [dict(text='可', start=2.25, end=2.4)], bed())
    assert not inspect_rows([row, dict(start=2.7, end=3., text='可以')], words(), bed())
    for text in ('好啊', '我知道啊', '当然可以', '你看它', '抓一把', '这里有光', '行，那就……',
                 '我我我我我', '我们等等等', '好好好好好'):
        original = tail(text)
        pcm = bed()
        pcm[36000:39000] += .2
        assert not inspect_rows([original], words(), pcm)
        assert original['text'] == text


def test_same_fire_red_result_is_not_independent_and_missing_pcm_is_safe():
    row = dict(song(), source='firered-gap-fill')
    found, = inspect_rows([row], words(), bed())
    assert found['action'] == 'review'
    for pcm in (None, np.array([]), np.full(160000, np.nan), np.zeros((20, 2))):
        assert inspect_rows([row], words(), pcm) == []


@pytest.mark.parametrize("heard", [True, False])
def test_missing_grid_uses_one_bounded_tail_check_and_requires_measured_words(monkeypatch, heard):
    from tests.test_recording_phase_two import _tail_case
    from twobyteasr.recognition import asr, recording_foreground
    payload, _, tokens = _tail_case()
    calls = []
    def worker(audio, duration, model, **kwargs):
        calls.append((len(audio), duration, kwargs))
        return dict(segments=tokens if heard else [])
    monkeypatch.setattr(asr, "_transcribe_firered_worker", worker)
    monkeypatch.setattr(recording_foreground, "_evidence", lambda *a, **k: {"contrast_db": 28})
    legacy = NS(FIRERED_ASR_BACKEND="local", USE_FIRERED_BOUNDARY_REFINEMENT=True,
                record_run_event=lambda *a, **k: None, add_review_item=lambda *a, **k: None)
    context = NS(speech_coverage={}, recognition_purpose="final")
    for _ in range(2):
        audit_recording(payload, [], np.zeros(30*16000, np.float32), context, legacy,
                        single_lane=True, cancel=lambda: None)
    assert calls == [(22*16000, 22, {"local_check": True})]
    assert payload["segments"][0]["text"] == ("活动到此结束" if heard else "活动到此结束落")
    assert payload["segments"] == payload["references"]


def test_decisions_are_bound_to_source_and_do_not_reserve_request_budget():
    state = sc.make_state([dict(start=1, end=3, speech_verified=True),
                           dict(start=5, end=7, speech_verified=True)], [], duration=9, identity='new')
    first, second = state['gaps']
    state['decisions'] = {first['id']: dict(status='non_speech', source_identity='new'),
                          second['id']: dict(status='non_speech', source_identity='old')}
    requests = []

    def runner(a, b):
        requests.append((a, b))
        return [dict(start=5, end=7, text='真的有人说话')]

    runner.parallel_gaps = True
    result = sc.recover(state, [], runner, source='api', context_seconds=0, max_requests=1)
    assert requests == [(5, 7)]
    assert result[0]['text'] == '真的有人说话'
    assert not sc.pending(state)


def test_ambiguous_or_changed_delivery_is_reviewed_instead_of_hidden():
    reviews = []
    legacy = NS(add_review_item=lambda *a, **kw: reviews.append(a))
    coverage = dict(foreground_evidence=[dict(song(), action='lyrics_lane', origin='api_gap')])
    first = NS(start=4, end=6, text='珍惜彼此', speaker='A')
    second = NS(start=4, end=6, text='珍惜彼此', speaker='B')
    assert not delivery_lines([first, second], coverage, legacy=legacy)
    assert not delivery_lines([NS(start=4, end=6, text='珍惜彼此这句话')], coverage, legacy=legacy)
    assert len(reviews) == 2
