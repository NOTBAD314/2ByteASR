"""P4 constant speed and linked timeline transactions."""
import copy
from fractions import Fraction

import pytest
from tests.test_clip_speed import film
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command


def selection(film, *indices):
    return [('V1', film.main[i].id) for i in indices]


def test_batch_one_step_and_evidence(film):
    p = film.project
    evidence = copy.deepcopy(p.asr_evidence)
    before = film.everything()
    cmd = clip_timing_command(p, selection(film, 1, 0), rate=Fraction(2), pitch_cents=200, formant=True)
    assert film.everything() == before
    film.stack.push(cmd)
    assert [film.when(c.id) for c in film.main] == [(0, 2000), (2000, 4000), (4000, 8000)]
    assert film.cues()[2] == (2000, 2750)
    assert p.asr_evidence == evidence
    assert [c.playback_rate for c in p.audio_tracks[0].clips] == [2, 2, 1]
    film.stack.undo()
    assert film.everything() == before
    film.stack.redo()
    saved = load_project(save_project(p, film.folder/'batch.2byteproj'))
    assert saved.asr_evidence == evidence
    for clip in saved.video_tracks[0].clips[:2]:
        assert clip.effects['playbackPitchV1'] == dict(mode='custom', cents=200, formant=True)


def test_duration_and_no_follow(film):
    old = film.cues()
    film.stack.push(clip_timing_command(film.project, selection(film, 1), duration_ms=3001,
                                        ripple=False, follow_captions=False, preserve_pitch=False))
    assert film.when(film.main[1].id) == (4000, 7001)
    assert film.main[1].playback_rate == 4000/3001
    assert film.when(film.main[2].id) == (8000, 12000)
    assert film.cues() == old
    assert film.main[1].effects['playbackPitchV1']['mode'] == 'natural'


def test_pitch_only_and_clear(film):
    keys = selection(film, 0)
    film.stack.push(clip_timing_command(film.project, keys, pitch_cents=-1200))
    assert film.when(film.main[0].id) == (0, 4000)
    film.stack.push(clip_timing_command(film.project, keys))
    assert 'playbackPitchV1' not in film.main[0].effects


@pytest.mark.parametrize('options', [dict(rate=.124),dict(rate=8.01),dict(rate=float('nan')),
    dict(rate=2,duration_ms=1000),dict(duration_ms=499),dict(duration_ms=0),dict(pitch_cents=1201),
    dict(pitch_cents=1.5),dict(rate=.5,ripple=False)])
def test_reject(film, options):
    old = film.everything()
    with pytest.raises(ValueError):
        clip_timing_command(film.project, selection(film, 0, 1), **options)
    assert film.everything() == old


def test_invalid_second_is_atomic(film):
    old = film.everything()
    with pytest.raises(ValueError):
        clip_timing_command(film.project, selection(film, 0)+[('V1','gone')], rate=2)
    assert film.everything() == old


def test_locked(film):
    p = film.project
    p.audio_tracks[0].locked = True
    old = film.everything()
    with pytest.raises(ValueError):
        clip_timing_command(p, selection(film, 1), rate=2)
    assert film.everything() == old


@pytest.mark.parametrize('action', ['split','ripple_start','ripple_end'])
def test_cut_after_speed(film, action):
    p = film.project
    film.stack.push(clip_timing_command(p, selection(film, 1), rate=2, pitch_cents=400))
    before = film.everything()
    film.stack.push(playhead_edit_command(p, action, 5000))
    pieces = [c for c in film.main if c.playback_rate == 2]
    assert len(pieces) == (2 if action == 'split' else 1)
    assert all(c.effects['playbackPitchV1']['cents'] == 400 for c in pieces)
    assert all(c.source_out_ms-c.source_in_ms == 2*(c.timeline_out_ms-c.timeline_in_ms) for c in pieces)
    film.stack.undo()
    assert film.everything() == before


def test_word_clock_and_source_archive(film):
    from twobyteasr.timeline.studio_caption_timeline import _remember, _words
    p = film.project
    p.asr_evidence = {'raw': [{'id': 'origin', 'start_ms': 4300, 'end_ms': 4600}]}
    old = copy.deepcopy(p.asr_evidence)
    cue = p.cues[2]
    _remember(p, cue, cue, [dict(text=cue.text[0], char_start=0, char_end=1,
                                 start_ms=4300, end_ms=4600, evidence_ref='')], 'exact_token_text')
    film.stack.push(clip_timing_command(p, selection(film, 1), rate=Fraction(3, 2)))
    assert film.when(film.main[1].id) == (4000, 6667)
    assert film.cues()[2] == (4000, 5000)
    words, _ = _words(p, p.cues[2])
    assert (words[0]['start_ms'], words[0]['end_ms']) == (4200, 4400)
    assert p.asr_evidence == old
    film.stack.undo()
    assert p.asr_evidence == old and film.cues()[2] == (4000, 5500)


def test_music_bed_is_not_stretched_or_truncated(film):
    music = film.put('音乐.mp3', 0, 12000)
    old = copy.deepcopy(film.find(music))
    film.stack.push(clip_timing_command(film.project, selection(film, 0, 1), rate=2))
    assert film.find(music) == old
    film.stack.undo()
    assert film.find(music) == old


def test_local_caption_mapping_and_ripple_without_captions(film):
    old = film.cues()
    film.stack.push(clip_timing_command(film.project, selection(film, 1), rate=2, ripple=False))
    assert film.cues()[2:5] == [(4000, 4750), (5000, 5750), old[4]]
    film.stack.undo()
    film.stack.push(clip_timing_command(film.project, selection(film, 1), rate=2, follow_captions=False))
    assert film.cues() == old and film.when(film.main[2].id) == (6000, 10000)


def test_locked_cue_or_unsupported_overlap_rejects_whole_group(film):
    p = film.project
    p.studio_state['locked_cue_ids'] = ['4']
    before = film.everything()
    with pytest.raises(ValueError):
        clip_timing_command(p, selection(film, 0, 1), rate=2)
    assert film.everything() == before
    del p.studio_state['locked_cue_ids']
    film.put('短片.mp4', 5200, 5750)
    before = film.everything()
    with pytest.raises(ValueError):
        clip_timing_command(p, selection(film, 0, 1), rate=2)
    assert film.everything() == before


def _off_grid(p):
    from twobyteasr.timeline.studio_caption_timeline import _remember
    cue = p.cues[2]
    cue.text = '甲'
    cue.evidence_refs = ['src:2']
    cue.start_ms, cue.end_ms = 4003, 5503
    words = [dict(text=cue.text[0], char_start=0, char_end=1,
                  start_ms=4003, end_ms=4163, evidence_ref='src:2')]
    p.asr_evidence['src:2'] = dict(start_ms=4003, end_ms=5503, words=copy.deepcopy(words))
    _remember(p, cue, cue, words, 'exact_token_text')
    p.studio_state['term_word_overrides'] = {'2': dict(text=cue.text, words=copy.deepcopy(words))}


def _clocks(p):
    from twobyteasr.timeline.studio_caption_timeline import KEY
    cue = p.cues[2]
    word = p.studio_state[KEY]['instances']['2']['words'][0]
    term = p.studio_state['term_word_overrides']['2']['words'][0]
    return (cue.start_ms, cue.end_ms, word['start_ms'], word['end_ms'], term['start_ms'], term['end_ms'])


@pytest.mark.parametrize('legacy', [True, False])
def test_fractional_ticks_survive_save_and_repeated_absolute_changes(film, legacy):
    from twobyteasr.timeline.clip_speed import clip_speed_command
    p, key = film.project, film.main[1].id
    _off_grid(p)
    original = _clocks(p)
    evidence = copy.deepcopy(p.asr_evidence)

    def command(target, rate):
        if legacy:
            return clip_speed_command(target, 'V1', key, rate)
        return clip_timing_command(target, [('V1', key)], rate=rate)

    film.stack.push(command(p, 8))
    compressed = _clocks(p)
    assert compressed == (4000, 4188, 4000, 4020, 4000, 4020)
    reopened = load_project(save_project(p, film.folder/'fractional.2byteproj'))
    assert _clocks(reopened) == compressed
    for rate in (1.25, 3, .5, 8, 1):
        film.stack.push(command(reopened, rate))
        assert reopened.asr_evidence == evidence
    assert _clocks(reopened) == original
    film.stack.undo()
    assert _clocks(reopened) == compressed
    film.stack.redo()
    assert _clocks(reopened) == original


def test_manual_timing_wins_but_untouched_word_keeps_its_fraction(film):
    from twobyteasr.timeline.studio_caption_timeline import KEY
    p = film.project
    _off_grid(p)
    film.stack.push(clip_timing_command(p, selection(film, 1), rate=8))
    cue = p.cues[2]
    cue.end_ms = 4200
    row = p.studio_state[KEY]['instances']['2']
    for name in ('words', 'word_base_words'):
        row[name][0]['end_ms'] = 4025
    p.studio_state['term_word_overrides']['2']['words'][0]['end_ms'] = 4025
    film.stack.push(clip_timing_command(p, selection(film, 1), rate=1))
    assert _clocks(p) == (4003, 5600, 4003, 4200, 4003, 4200)
    assert p.asr_evidence['src:2']['words'][0]['end_ms'] == 4163
