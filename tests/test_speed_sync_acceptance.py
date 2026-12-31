"""Black-box Studio speed acceptance: source observations never use the display clock."""
from copy import deepcopy
from fractions import Fraction

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline import clip_speed
from twobyteasr.timeline.caption_source_receipts import initialize_recognition_receipts
from twobyteasr.timeline.studio_clip_edit import clip_edit_command


RATES = (.125, .5, .75, 1.25, 1.5, 2, 4, 8)
WIDTH = 4800


@pytest.fixture
def stack():
    app = QApplication.instance() or QApplication([])
    history = QUndoStack()
    yield history
    history.clear()
    assert app is QApplication.instance()


@pytest.fixture(params=['legacy', 'v1'])
def command(request):
    if request.param == 'legacy':
        return lambda project, key, rate, **kw: clip_speed.clip_speed_command(
            project, 'V1', key, rate, **kw)
    if not hasattr(clip_speed, 'clip_timing_command'):
        pytest.skip('clip_timing_command not in this checkout')
    return lambda project, key, rate, **kw: clip_speed.clip_timing_command(
        project, [('V1', key)], rate=rate, **kw)


def film(tmp_path, stack, start=WIDTH):
    # Fixed source ticks, including both seams, two overlapping sentences,
    # and one off-grid word which exposes compounding millisecond rounding.
    marks = {'before': (-800, 0), 'left': (-240, 960), 'middle': (3, 2403),
             'overlap': (1200, 3600), 'right': (4200, 5040), 'after': (4800, 5760)}
    cues = [StudioCue(k, start+a, start+b, '甲乙', evidence_refs=['src:'+k])
            for k, (a,b) in marks.items()]
    project = SubtitleProject(StudioMedia(str(tmp_path/'ticks.mp4'), duration_ms=start+6000,
                                         width=320, height=180), cues=cues)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=320, height=180, fps=25)
    project.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    for c in project.cues:
        project.asr_evidence['src:'+c.id] = dict(start_ms=c.start_ms, end_ms=c.end_ms,
                                                 primary_source='moss', moss_text=c.text)
    initialize_recognition_receipts(project, deepcopy(project))
    project.render_settings['_cue_domain'] = 'timeline'
    bank = project.studio_state['caption_timeline']['instances']
    for c in project.cues:
        a,b = c.start_ms,c.end_ms
        words = [dict(text=c.text[i], char_start=i, char_end=i+1, start_ms=x, end_ms=y,
                      evidence_ref='src:'+c.id)
                 for i,(x,y) in enumerate(((a,a+160),(b-160,b)))]
        bank[c.id].update(text=c.text, words=words, word_alignment='exact_token_text',
                          word_base_words=deepcopy(words), word_base_interval=[a,b],
                          word_base_alignment='exact_token_text', word_clock_offset_ms=0)
    for cut in (start, start+WIDTH):
        clip = next(c for c in project.video_tracks[0].clips
                    if c.timeline_in_ms < cut < c.timeline_out_ms)
        stack.push(clip_edit_command(project,'V1','split',clip_id=clip.id,time_ms=cut))
    assert len(project.video_tracks[0].clips)==3
    assert {c.id:(c.start_ms,c.end_ms) for c in project.cues} == {
        k:(start+a,start+b) for k,(a,b) in marks.items()}
    return project, project.video_tracks[0].clips[1].id


def evidence(p):
    timeline = p.studio_state['caption_timeline']
    return deepcopy((p.asr_evidence, timeline['source_archive'],
                     {k:(v.get('source_cue_ids'), v.get('source_spans'))
                      for k,v in timeline['instances'].items()},
                     {c.id:(c.text,c.evidence_refs) for c in p.cues}))


def clocks(p):
    result = {}
    for c in p.cues:
        result[c.id] = c.start_ms,c.end_ms
        words, reason = cue_words(p,c)
        assert len(words)==2, (c.id,reason)
        for i,w in enumerate(words):
            assert (w.text,w.char_start,w.char_end,w.evidence_ref)==(c.text[i],i,i+1,'src:'+c.id)
            result[f'{c.id}/{i}'] = w.start_ms,w.end_ms
    return result


@pytest.mark.parametrize('rate',RATES)
def test_source_to_project_and_history(tmp_path, stack, command, rate):
    start=WIDTH
    p,key=film(tmp_path,stack,start)
    source, original = evidence(p), clocks(p)
    scale=Fraction(str(rate))

    def display(ms):
        # The source outside the clip plays at 1x.
        inside = min(max(ms-start,0),WIDTH)
        return ms-inside+round(inside/scale)

    expected = {k:(display(a),display(b)) for k,(a,b) in original.items()}
    before=stack.index()
    stack.push(command(p,key,rate))
    assert stack.index()==before+1
    assert evidence(p)==source
    assert clocks(p)==expected
    clip=p.video_tracks[0].clips[1]
    assert (clip.source_in_ms,clip.source_out_ms)==(start,start+WIDTH)
    assert (clip.timeline_in_ms,clip.timeline_out_ms)==(start,display(start+WIDTH))
    stack.undo()
    assert clocks(p)==original and evidence(p)==source
    stack.redo()
    assert clocks(p)==expected and evidence(p)==source


@pytest.mark.parametrize('rate,locked',[(.124,False),(8.001,False),(2,True)])
def test_rejection_is_atomic(tmp_path,stack,command,rate,locked):
    p,key=film(tmp_path,stack)
    before=deepcopy(p.to_dict())
    pos=stack.index()
    with pytest.raises(ValueError):
        command(p,key,rate,locked_speakers={p.cues[0].speaker_id} if locked else ())
    assert stack.index()==pos
    assert p.to_dict()==before


def test_six_hour_tail_after_split(tmp_path,stack,command):
    start=6*3600000-6000
    p,key=film(tmp_path,stack,start)
    source, original=evidence(p),clocks(p)
    stack.push(command(p,key,8))
    expected=clocks(p)
    assert expected['after/1']==(start+1400,start+1560)
    stack.push(clip_edit_command(p,'V1','split',clip_id=key,time_ms=start+300))
    assert [(c.source_in_ms,c.source_out_ms) for c in p.video_tracks[0].clips[1:3]]==[
        (start,start+2400),(start+2400,start+4800)]
    assert evidence(p)==source and clocks(p)==expected
    stack.undo()
    stack.undo()
    assert clocks(p)==original and evidence(p)==source


def test_absolute_rate_roundtrip_does_not_requantize_words(tmp_path,stack,command):
    p,key=film(tmp_path,stack)
    source, original=evidence(p),clocks(p)
    for rate in (8,1):
        stack.push(command(p,key,rate))
        assert evidence(p)==source
    restored=clocks(p)
    assert restored['middle/0']==original['middle/0']
    assert restored==original
