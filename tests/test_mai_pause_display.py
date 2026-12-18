"""Offline MAI grouping replay and delivery. No cloud recognition."""
from copy import deepcopy


import numpy as np
import pytest
import subtitle_core as core

from twobyteasr.recognition import mai_boundaries as mai
from twobyteasr.recognition.transcript_data import SubtitleCue, SpeechSegment
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules.language_rules import language_scope


def test_display_only_once_across_cache_and_cut():
    rows = [SubtitleCue(i, a, b, '回来了 衣服也不一样', speaker=str(i))
            for i, (a,b) in enumerate([(0,1.5),(3,4),(4.2,5),(6,7),(8,9)],1)]
    for cue in rows:
        cue.end_timing_basis = 'provider_words'
    rows[3].timing_locked = True
    for i in range(2):
        mai.reading_tails(rows, [], 9.15, {5130})
        rows = core.deserialize_cues(core.serialize_cues(rows))
        assert [c.end for c in rows] == [2.,4.2,5.13,7.,9.15]
        assert rows[0].display_handoff['base_display_interval_ms'] == [0,1500]
        assert rows[0].end_timing_basis == 'provider_words'


def test_already_added_tail_and_unshown_speaker():
    row = SubtitleCue(1, 0, 1.7, '回来了')
    row.display_timing_receipt = dict(adjustments=[dict(phase='speaker_reading_tail',
        before_ms=[0,1500], after_ms=[0,1700])])
    mai.reading_tails([row], [], 10, set())
    assert row.end == 2
    row = SubtitleCue(1, 0, 1.5, '回来了')
    mai.reading_tails([row], [SpeechSegment(1,1.6,3,'嗯',1,[],speaker='B')], 10, set())
    assert row.end == 1.6


def grouped(words):
    text = ' '.join(w[0] for w in words)
    source = SpeechSegment(1,0,words[-1][2],text,1,[])
    source.caption_arbitration = dict(word_timing=dict(basis='provider_words',measured_words=[
        dict(text=t,start_ms=round(a*1000),end_ms=round(b*1000)) for t,a,b in words]))
    row = SubtitleCue(1,0,source.end,text)
    row.grouping_origin='unresolved'
    row.source_spans=[dict(source_id=1,char_start=0,char_end=len(text),raw_text=text,source_time=[0,source.end])]
    return core.deserialize_cues(core.serialize_cues([row])),source


def test_replay_grouped_pause_through_real_finalizer():
    from twobyteasr.recognition.pipeline_runtime import finalize_cues
    rows, source = grouped([('好有力气',0,1.5),('等一下',4.2,5.6),('不对',7,8)])
    before=deepcopy(source)
    with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language='zh'),legacy=core):
        mai.repair_pauses(rows,[source],None,core)
        assert [c.text for c in rows] == ['好有力气','等一下','不对']
        assert source==before
        assert [c.source_spans[0]['raw_text'] for c in rows] == [c.text for c in rows]
        result=finalize_cues(rows,[source],[],[],10.,30,core)
        mai.reading_tails(result, [source], 10, set())
        assert [(c.start,c.end) for c in result]==[(0,2.),(4.2,6.1),(7.,8.5)]


def test_long_word_cut_only_with_audio_evidence():
    rows, source = grouped([('喔',0,16),('再再把这个档再给读一下吧',16,19.5)])
    pcm = np.zeros(20*16000,dtype='float32')
    pcm[:8000] = np.sin(np.arange(8000)*.3)
    pcm[16*16000:] = np.sin(np.arange(4*16000)*.3)
    before=deepcopy(source)
    mai.repair_pauses(rows,[source],pcm,core)
    assert [c.text for c in rows]==['喔','再再把这个档再给读一下吧']
    assert .45 <= rows[0].end <= .56
    assert rows[1].start == 16.
    assert source==before


@pytest.mark.parametrize('lock,pcm',[(True,None),(False,None),(False,np.zeros(20*16000))])
def test_no_fabricated_boundary(lock,pcm):
    rows,source=grouped([('喔',0,16),('再试试',16,19)])
    rows[0].timing_locked=lock
    mai.repair_pauses(rows,[source],pcm,core)
    assert len(rows)==1 and rows[0].text==source.text and rows[0].end==19



def test_mai_delivery_project_and_srt(tmp_path,monkeypatch):
    import wave
    from twobyteasr.exports.recognition_subtitles import export_recognition_subtitles
    from twobyteasr.projects.studio_project import create_studio_outputs, load_project
    from twobyteasr.projects.subtitle_import import read_subtitles
    from twobyteasr.providers.mai_transcribe import GATEWAY_25, OPENROUTER_PROTOCOL
    from twobyteasr.recognition.pipeline_runtime import finalize_cues
    from twobyteasr.recognition.delivery_checkpoint import dependency
    from twobyteasr.recognition.grouping_checkpoint import _source_dependency
    ctx = RuntimeContext(task_language='zh', asr_endpoint_snapshot=dict(model=GATEWAY_25,protocol=OPENROUTER_PROTOCOL))
    media = tmp_path / '实测用例.wav'
    pcm = np.zeros(20*16000,dtype='float32')
    pcm[:8000] = np.sin(np.arange(8000)*.3)
    pcm[16*16000:] = np.sin(np.arange(4*16000)*.3)
    with wave.open(str(media),'wb') as stream:
        stream.setparams((1,2,16000,0,'NONE',''))
        stream.writeframes((pcm*12000).astype('<i2').tobytes())
    rows,source=grouped([('喔',0,16),('再再把这个档再给读一下吧',16,19.5)])
    with language_scope('zh'),activate_runtime_context(ctx,legacy=core):
        monkeypatch.setattr(core,'PRIMARY_ASR_BACKEND','moss')
        assert not mai.enabled(ctx,core)
        draft = _source_dependency(ctx)
        old = dependency(ctx)
        monkeypatch.setattr(core,'PRIMARY_ASR_BACKEND','api')
        assert mai.enabled(ctx,core)
        assert dependency(ctx)!=old and _source_dependency(ctx)==draft
        mai.repair_compressed(rows,pcm,20,core,ctx,segments=[source])
        result=finalize_cues(rows,[source],[],[],20.,30,core)
        mai.reading_tails(result,[source],20.,set())
        assert [c.text for c in result]==['喔','再再把这个档再给读一下吧']
        assert .93 <= result[0].end <= 1.09 and result[1].end == 20.
        output = create_studio_outputs(media,result,txt_path='',segments=[source],
            target_project_path=tmp_path/'结果.2byteproj',decoded_audio_seconds=20.)
    project=load_project(output['project'])
    files={a.format:a.path for a in export_recognition_subtitles(output['project'], {'home_export_format':'both'})}
    for layer in [project.cues,read_subtitles(files['srt']).rows]:
        assert [(c.text,c.start_ms,c.end_ms) for c in layer] == [
            (c.text,round(c.start*1000),round(c.end*1000)) for c in result]



def test_invalid_handoff_hidden_protected_neighbor_and_media_mismatch():
    rows = [SubtitleCue(i,2*i,2*i+1,'对白') for i in range(6)]
    rows[0].display_handoff = dict(speech_evidence_changed=False,display_interval_ms=[0,1000])
    rows[1].transform = {'visible':False}
    rows[3].transform = {'protected_start':True}
    rows[3].start = 5.2
    rows[4].display_handoff = dict(speech_evidence_changed=False,display_interval_ms=[8000,9000],
                                   base_display_interval_ms=[7000,8001])
    mai.reading_tails(rows,[],9.8,set())
    # The one-second source pauses no longer get consumed into short gaps.
    assert [c.end for c in rows] == [1,3,5,7,9,11]


def test_review_points_to_the_renumbered_cue(monkeypatch):
    rows,source=grouped([('好有力气',0,1.5),('等一下',4.2,5.6),('不对',7,8)])
    rows.append(SubtitleCue(2,11,21,'需要复核'))
    reviews=[]
    monkeypatch.setattr(core,'add_review_item',lambda *a,**kw:reviews.append(kw))
    mai.repair_pauses(rows,[source],None,core)
    assert reviews[-1]['cue_id']==rows[-1].cue_id==4
