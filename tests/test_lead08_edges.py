"""Independent P4-lead-08 oracles. Synthetic time only; no renderer or player."""
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction
import pytest
from tests.test_clip_speed import film
from twobyteasr.projects.studio_project import load_project,save_project,sync_linked_av_contract
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
from twobyteasr.timeline.studio_transitions import set_transition,transition_windows
from twobyteasr.timeline.audio_keyframes import KEY as CURVES
from twobyteasr.recognition.cue_word_alignment import cue_words


def state(f):
    # No serialization/validation before checking a refusal: it can auto-heal links.
    p=f.project
    return deepcopy((p.media_pool,p.audio_tracks,p.video_tracks,p.av_track_groups,p.cues,p.asr_evidence,
                     p.studio_state,p.edit_sequence,p.render_settings,p.generation_metadata,f.stack.count(),f.stack.index()))


def reject(f,make):
    previous=state(f)
    try:
        with pytest.raises(ValueError):
            make()
    finally:
        assert state(f)==previous


def commit(f,make):
    old=state(f)
    cmd=make()
    assert state(f)==old
    f.stack.push(cmd)
    after=state(f)
    assert after[-1]==old[-1]+1
    f.stack.undo()
    assert state(f)[:-2]==old[:-2] and f.stack.index()==old[-1]
    f.stack.redo()
    assert state(f)==after


def video(p,*indices):
    return [('V1',p.video_tracks[0].clips[i].id) for i in indices]


def sound(f,a,b,name='click'):
    key=f.put('音乐.mp3',a,b,name)
    c=f.find(key)
    assert (c.timeline_in_ms,c.timeline_out_ms)==(a,b)
    c.gain_db=-7.75
    c.effects['extension']={'f':[11,False]}
    return key


def voices(p):
    p.media_pool[0].audio_metadata['streams']=[
        dict(ordinal=i,index=3+i,channels=2,sample_rate=48000,default=i==0)
        for i in range(3)]
    sync_linked_av_contract(p)
    lanes=[t for t in p.audio_tracks if t.linked_video_track_id=='V1']
    assert len(lanes)==3
    for n,t in enumerate(lanes):
        t.muted=(n==1)
        for a in t.clips:
            assert a.stream_index==n
            a.gain_db=-(2.5+6*n)
            a.enabled=n!=2
            a.effects['ext9']={'id':n,'p':[n+1,None]}
    return lanes


@pytest.mark.parametrize('start,size',[(3999,1),(3999,2),(4000,1),(7998,2),(7999,1),(7999,2),(8000,1),(8001,3)])
@pytest.mark.parametrize('speed,ripple',[(2,True),(1.25,False),(.8,True)])
def test_boundary(film,start,size,speed,ripple):
    p=film.project
    key=sound(film,start,start+size)
    before=deepcopy(film.find(key))
    commit(film,lambda:clip_timing_command(p,video(p,1),rate=speed,ripple=ripple))
    delta=round(Fraction(4000)/Fraction(str(speed)))-4000 if ripple and start>=8000 else 0
    before.timeline_in_ms+=delta
    before.timeline_out_ms+=delta
    assert film.find(key)==before
    assert p.video_tracks[0].clips[1].timeline_out_ms==4000+round(Fraction(4000)/Fraction(str(speed)))


@pytest.mark.parametrize('mode',['overtake','overlap','mixed','fixed-envelope','locked-effect','locked-stream','locked-cut','key-collapse','tiny-audio'])
def test_seam_refusal_is_atomic(film,mode):
    p=film.project
    if mode=='tiny-audio':
        key=sound(film,8000,8001)
        track=next(t for t in p.audio_tracks if t.name=='click')
        return reject(film,lambda:clip_timing_command(p,[(track.id,key)],rate=8))
    first=sound(film,7999,8000)
    lanes=voices(p)
    track=next(t for t in p.audio_tracks if t.name=='click')
    selections=video(p,1)
    if mode=='overtake':sound(film,8000,8001)
    elif mode=='overlap':sound(film,9999,10002)
    elif mode=='mixed':selections.append((track.id,first))
    elif mode=='fixed-envelope':
        sound(film,11020,11023)
        p.studio_state[CURVES]={track.id:{'manual':[[7999,-2.,'linear'],[11020,-8.,'linear']]}}
    elif mode=='locked-effect':track.locked=True
    elif mode=='locked-stream':
        lanes[-1].locked=True
        assert p.audio_tracks[p.audio_tracks.index(lanes[-1])].locked
    elif mode=='locked-cut':
        lanes[-1].locked=True
        return reject(film,lambda:playhead_edit_command(p,'split',5313))
    elif mode=='key-collapse':
        p.studio_state[CURVES]={lanes[1].id:{'manual':[[5000,-4.,'linear'],[5001,-12.,'linear']]}}
    reject(film,lambda:clip_timing_command(p,selections,rate=2))


@pytest.mark.parametrize('fault',['wrong-stream','missing-stream','reused-stream','orphan-child','wrong-time'])
@pytest.mark.parametrize('action',['speed','split','slower-split','trim-start','trim-end','clip-split','clip-trim','range'])
def test_stale_stream_is_not_repaired_by_retime(film,fault,action):
    p=film.project
    lanes=voices(p)
    if action=='slower-split':
        commit(film,lambda:clip_timing_command(p,video(p,1),rate=.8))
        lanes=[t for t in p.audio_tracks if t.linked_video_track_id=='V1']
    child=lanes[2].clips[1]
    if fault=='wrong-stream':child.stream_index=1
    elif fault=='missing-stream':p.media_pool[0].audio_metadata['streams'].pop()
    elif fault=='reused-stream':lanes[0].clips[1].stream_index=2
    elif fault=='orphan-child':child.linked_video_clip_id='missing'
    else:child.timeline_out_ms-=1
    if action=='speed':
        make=lambda:clip_timing_command(p,video(p,1),rate=2)
    elif action.startswith('clip-'):
        from twobyteasr.timeline.studio_clip_edit import clip_edit_command
        args={'time_ms':5747} if action=='clip-split' else {'start':4471,'end':7711}
        make=lambda:clip_edit_command(p,'V1',action[5:],clip_id=p.video_tracks[0].clips[1].id,**args)
    elif action=='range':
        from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
        make=lambda:ripple_ranges_command(p,[(5100,5700)])
    else:
        op={'split':'split','slower-split':'split','trim-start':'ripple_start','trim-end':'ripple_end'}[action]
        make=lambda:playhead_edit_command(p,op,5747)
    reject(film,make)


def markers(p):
    # Six non-uniform pairs; all cuts lie in a real silence between two cues.
    rows=p.studio_state.setdefault('caption_timeline',dict(version=1,instances={}))['instances']
    for i,c in enumerate(p.cues):
        key='raw-'+str(i)
        base=2000*i+330+i
        c.text=c.original_text='聲源'
        c.start_ms,c.end_ms=base,base+412
        c.evidence_refs=[key]
        words=[dict(text=c.text[j],char_start=j,char_end=j+1,start_ms=base+a,end_ms=base+b,evidence_ref=key)
               for j,(a,b) in enumerate(((0,116),(215,412)))]
        p.asr_evidence[key]=dict(start_ms=base,end_ms=base+412,words=deepcopy(words))
        rows[c.id]=dict(text=c.text,words=words,word_alignment='exact_token_text',
                        word_base_interval=[base,base+412],word_base_words=deepcopy(words),
                        word_base_alignment='exact_token_text',word_clock_offset_ms=0)
    return deepcopy(p.asr_evidence)


def check(p,raw,segments,expected_words,cut):
    assert p.asr_evidence==raw
    items=p.video_tracks[0].clips
    rows=lambda c:(c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms,c.playback_rate)
    assert [rows(c) for c in items]==segments
    assert len(p.cues)==6 and {c.evidence_refs[0] for c in p.cues}==set(raw)
    for c in p.cues:
        ref,=c.evidence_refs
        words,why=cue_words(p,c)
        expected=[(s['text'],ref,expected_words(s['start_ms']),expected_words(s['end_ms'])) for s in raw[ref]['words']]
        assert [(w.text,w.evidence_ref,w.start_ms,w.end_ms) for w in words]==expected,(ref,why,expected)
        assert (c.start_ms,c.end_ms)==(expected[0][2],expected[1][3])
    lanes=[t for t in p.audio_tracks if t.linked_video_track_id=='V1']
    assert len(lanes)==3
    windows=transition_windows(p,'audio')
    for n,t in enumerate(lanes):
        assert t.muted==(n==1)
        assert [rows(a) for a in t.clips]==segments
        assert [a.linked_video_clip_id for a in t.clips]==[v.id for v in items]
        for a in t.clips:
            assert (a.stream_index,a.gain_db,a.enabled)==(n,-(2.5+6*n),n!=2)
            assert a.effects['ext9']=={'id':n,'p':[n+1,None]}
        for j,edge in [(1,'in'),(2 if cut else 1,'out')]:
            clip=t.clips[j]
            entries=windows[clip.id]['envelopes']
            row=next(r for r in entries if r['role']==edge)
            assert row['end_ms']-row['start_ms']==(80+n*13 if edge=='in' else 97+n*11)
            assert (row['start_ms']==clip.timeline_in_ms if edge=='in' else row['end_ms']==clip.timeline_out_ms)
        points=p.studio_state[CURVES][t.id]['manual']
        for at,db in [(4800,-10.-n),(6400,-15.-n),(7200,-6.-n)]:
            assert any(tick==expected_words(at) and value==db for tick,value,*_ in points),(n,at,points)


@pytest.mark.parametrize('edge',[3400,3401,3402,3403])
def test_three_streams_through_cut_reopen_reset(film,edge):
    p=film.project
    lanes=voices(p)
    raw=markers(p)
    p.studio_state[CURVES]={}
    for i,t in enumerate(lanes):
        a=t.clips[1]
        set_transition(p,'audio',t.id,right_clip_id=a.id,edge='in',duration_ms=80+i*13)
        set_transition(p,'audio',t.id,left_clip_id=a.id,edge='out',duration_ms=97+i*11)
        p.studio_state[CURVES][t.id]={'manual':[[4800,-10.-i,'linear'],[6400,-15.-i,'linear'],[7200,-6.-i,'linear']]}
    commit(film,lambda:clip_timing_command(p,video(p,1,2),rate=1.25))
    commit(film,lambda:clip_timing_command(p,video(p,0),rate=2))
    fast=lambda x:round(Fraction(x,2)) if x<4000 else 2000+round(Fraction(x-4000)*4/5)
    first=(0,4000,0,2000,2)
    last=(8000,12000,5200,8400,1.25)
    check(p,raw,[first,(4000,8000,2000,5200,1.25),last],fast,False)
    commit(film,lambda:playhead_edit_command(p,'split',edge))
    split_at=4000+round(Fraction(edge-2000)*5/4)
    pieces=[first,(4000,split_at,2000,edge,1.25),(split_at,8000,edge,5200,1.25),last]
    check(p,raw,pieces,fast,True)
    saved=save_project(p,film.folder/'independent.2byteproj')
    p=film.project=load_project(saved)
    check(p,raw,pieces,fast,True)
    commit(film,lambda:clip_timing_command(p,video(p,0,1,2,3),rate=1))
    reset=[(a,b,a,b,1) for a,b,*_ in pieces]
    check(p,raw,reset,int,True)
    p=load_project(save_project(p,film.folder/'reset.2byteproj'))
    check(p,raw,reset,int,True)


def test_nonzero_primary_is_a_valid_selection(film):
    p=film.project
    for c in p.audio_tracks[0].clips:
        c.stream_index=1
    p.media_pool[0].audio_metadata['streams']=[
        dict(ordinal=i,index=k,channels=2,sample_rate=48000,default=i==1)
        for i,k in enumerate((2,5,9))]
    sync_linked_av_contract(p)
    for i,lane in enumerate(p.audio_tracks):
        for c in lane.clips:
            c.gain_db=-(i+1)
    before={t.id:(t.clips[1].stream_index,t.clips[1].gain_db) for t in p.audio_tracks if t.linked_video_track_id=='V1'}
    assert len(before)==3 and p.audio_tracks[0].clips[0].stream_index==1
    commit(film,lambda:clip_timing_command(p,video(p,1),rate=1.6))
    commit(film,lambda:playhead_edit_command(p,'split',5421))
    loaded=load_project(save_project(p,film.folder/'nonzero.2byteproj'))
    assert all([(a.stream_index,a.gain_db) for a in t.clips]==[before[t.id]]*4 for t in loaded.audio_tracks if t.linked_video_track_id=='V1')


@pytest.mark.parametrize('action',['split','ripple_start','ripple_end'])
def test_pending_metadata_stays_unpublished(film,action):
    p=film.project
    p.media_pool[0].audio_metadata['streams']=[
        dict(ordinal=i,index=i+1,channels=2,sample_rate=48000,default=i==0)
        for i in range(3)]
    reject(film,lambda:playhead_edit_command(p,action,5400))
