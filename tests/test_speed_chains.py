"""Synthetic P4 chain acceptance. Frame ticks are inputs, not decoded video."""
from copy import deepcopy
from fractions import Fraction

import pytest

from tests.test_clip_speed import film
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command


CADENCES = ('24000/1001', '30000/1001', '60', 'VFR')
# (source start, exclusive end, rate). No production rounding helpers.
CHAIN = [(0, 4000, 1.25), (4000, 8000, 2), (8000, 12000, .5)]
EDITS = {
    'split': [(4000, 6000, 2), (6000, 8000, 2)],
    'ripple_start': [(6000, 8000, 2)],
    'ripple_end': [(4000, 6000, 2)],
    'range': [(4000, 5600, 2), (6400, 8000, 2)],
}


def build(film, cadence):
    p = film.project
    music = film.put('音乐.mp3', 0, 12000)
    raw_music = deepcopy(film.find(music))
    fps = Fraction(cadence) if cadence != 'VFR' else None
    p.media_pool[0].video_metadata.update(fps=float(fps or 30), vfr=fps is None)
    bank = p.studio_state.setdefault('caption_timeline', {'version': 1, 'instances': {}})['instances']
    for i, c in enumerate(p.cues):
        nominal = 2000*i + 600
        # Count frame n from source zero, never sum rounded frame periods.
        if fps:
            n = round(nominal*fps/1000)
            ticks = [round((n+j)*1000/fps) for j in (0, 4, 7, 12)]
        else:
            ticks = [nominal+x for x in (3+i, 127, 263+i, 521)]
        a,b,d,e = ticks
        ref = 'src:'+c.id
        c.start_ms, c.end_ms = a,e
        c.text = c.original_text = '甲乙'
        c.evidence_refs = [ref]
        words = [dict(text=c.text[j], char_start=j, char_end=j+1, start_ms=x, end_ms=y,
                      evidence_ref=ref) for j,(x,y) in enumerate(((a,b),(d,e)))]
        p.asr_evidence[ref] = dict(start_ms=a, end_ms=e, words=deepcopy(words))
        bank[c.id] = dict(text=c.text, words=words, word_alignment='exact_token_text',
                          word_base_interval=[a,e], word_base_words=deepcopy(words),
                          word_base_alignment='exact_token_text', word_clock_offset_ms=0)
    original = deepcopy(p.asr_evidence)
    # Shift an already compressed region, then extend its next neighbour.
    for i in (1,0,2):
        film.stack.push(clip_timing_command(p, [('V1',film.main[i].id)], rate=CHAIN[i][2]))
        assert p.asr_evidence == original
        assert film.find(music) == raw_music
    return original


def verify(p, spans, original, stage):
    assert p.asr_evidence == original, stage
    clips = p.video_tracks[0].clips
    assert len(clips) == len(spans), stage
    target = {}
    t = 0
    for clip,(a,b,rate) in zip(clips,spans):
        def project(x):
            return t + round(Fraction(x-a)/Fraction(str(rate)))
        assert (clip.source_in_ms, clip.source_out_ms, clip.playback_rate,
                clip.timeline_in_ms, clip.timeline_out_ms) == (a,b,rate,t,project(b)), stage
        for ref, observation in original.items():
            if a <= observation['start_ms'] < b:
                assert observation['end_ms'] <= b
                target[ref] = [(project(w['start_ms']),project(w['end_ms'])) for w in observation['words']]
        t = project(b)
    assert sorted(c.evidence_refs[0] for c in p.cues) == sorted(target), stage
    for cue in p.cues:
        ref, = cue.evidence_refs
        expected = target[ref]
        words, reason = cue_words(p,cue)
        assert [(w.text,w.evidence_ref) for w in words] == [('甲',ref),('乙',ref)], (stage,ref,reason)
        actual = [(w.start_ms,w.end_ms) for w in words]
        assert actual == expected, (stage,ref,actual,expected)
        assert (cue.start_ms,cue.end_ms)==(expected[0][0],expected[-1][1]), (stage,ref)


@pytest.mark.parametrize('cadence',CADENCES)
@pytest.mark.parametrize('action',EDITS)
def test_after_mixed_speed_edit_reopen_reset(film,cadence,action):
    original = build(film,cadence)
    p = film.project
    verify(p,CHAIN,original,'chain')
    cut = (ripple_ranges_command(p,[(4000,4400)]) if action=='range'
           else playhead_edit_command(p,action,4200))
    film.stack.push(cut)
    spans = CHAIN[:1]+EDITS[action]+CHAIN[2:]
    verify(p,spans,original,action)
    film.stack.undo()
    verify(p,CHAIN,original,'undo cut')
    film.stack.redo()
    verify(p,spans,original,'redo cut')
    saved = load_project(save_project(p,film.folder/'chain.2byteproj'))
    verify(saved,spans,original,'reopen')
    keys = [('V1',c.id) for c in saved.video_tracks[0].clips]
    film.stack.push(clip_timing_command(saved,keys,rate=1))
    verify(saved,[(a,b,1) for a,b,_ in spans],original,'reset')
    film.stack.undo()
    verify(saved,spans,original,'undo reset')


@pytest.mark.parametrize('kind',['speaker','individual','linked_sound'])
def test_chain_rejects_locked_reset_atomically(film,kind):
    build(film,'VFR')
    p=film.project
    speakers=()
    if kind=='speaker':
        speakers=(p.cues[1].speaker_id,)
    elif kind=='individual':
        p.studio_state['locked_cue_ids']=[p.cues[3].id]
    else:
        p.audio_tracks[0].locked=True
    before=film.everything()
    with pytest.raises(ValueError):
        clip_timing_command(p,[('V1',c.id) for c in film.main],rate=1,locked_speakers=speakers)
    assert film.everything()==before
