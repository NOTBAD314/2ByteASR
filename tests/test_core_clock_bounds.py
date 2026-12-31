"""Replay delayed decoder samples, including UI ticks between source messages."""
import pytest
from twobyteasr.playback.playback_clock import PlaybackClock

def emit(clock,seq,now,ms,**extra):
    return clock.observe(ms,source_generation=clock.generation,actor_sequence=seq,
        observed_monotonic_ts=now,playback_rate=1.,paused=False,seeking=False,
        align_forward=True,now=now,**extra)

def test_repeated_slow_samples_do_not_create_a_second_clock():
    clock=PlaybackClock(now=0)
    clock.force_position(0,paused=False,now=0)
    last=0
    for i in range(1,2401):
        at=i/60
        before=clock.sample_presentation(now=at)
        ms=i*4
        snap,ok,_=emit(clock,i,at,ms)
        assert ok and last<=before.presentation_media_ms<=snap.presentation_media_ms<=ms+80
        last=snap.presentation_media_ms
    # No new frame during the native wait. Late replies cannot move the bound.
    assert clock.sample_presentation(now=50).presentation_media_ms<=9680
    assert not emit(clock,2399,50,80000)[1]
    assert clock.sample_presentation(now=55).presentation_media_ms<=9680
    assert emit(clock,2401,55,9800)[0].presentation_media_ms==9800

def test_gap_and_explicit_seek_discard_old_ceiling():
    c=PlaybackClock(now=0)
    c.force_position(0,paused=False,now=0)
    emit(c,1,1,1000)
    c.begin_seek(10000,now=2)
    assert emit(c,2,2.01,10000,seek_completed=True)[0].presentation_media_ms==10000
    c.force_position(500,paused=False,now=3,reason='timeline_without_media')
    assert c.presentation_position_ms(now=4)==1500


def test_heartbeat_hold_cannot_buy_more_clock_time_before_next_frame():
    c=PlaybackClock(now=0)
    c.force_position(20300,paused=False,now=0)
    emit(c,1,.01,20300)
    for now in (1.,2.,3.):
        current=c.sample_presentation(now=now).presentation_media_ms
        assert 20300<=current<=20380
        c.force_position(current,paused=True,reason='transport_hold',now=now)
        c.set_local_state(current,paused=False,reason='local_pause_state',now=now+.1)
        assert c.sample_presentation(now=now+.9).presentation_media_ms<=20380
    assert emit(c,2,4.,20500)[0].presentation_media_ms==20500
    c.begin_unattached_position(2000,paused=False)
    assert c.presentation_position_ms(elapsed_ms=1000)==3000


def test_slow_video_holds_pcm_without_rewind_and_releases_on_new_epoch():
    from twobyteasr.playback.audio_engine import wait_for_video_sample
    c=PlaybackClock(now=0)
    c.force_position(0,paused=False,now=0)
    emit(c,1,.03,30)
    assert not c.waiting_for_video
    c.sample_presentation(now=1)
    assert c.waiting_for_video
    args=dict(held=False,limited=True,drift=-120.,previous=None,rate=1.,ready=True,paused=False,restart=False)
    assert not wait_for_video_sample(**args)
    args.update(previous=-99.)
    assert wait_for_video_sample(**args)
    args.update(held=True,limited=False,drift=-41)
    assert wait_for_video_sample(**args)
    assert not wait_for_video_sample(**dict(args,restart=True))
    assert not wait_for_video_sample(**dict(args,paused=True))
    assert not wait_for_video_sample(**dict(args,drift=-15))
    c.begin_seek(5000,now=2)
    assert not c.waiting_for_video

@pytest.mark.parametrize('speed,interval',[(1,.15),(4,.05),(8,.05)])
def test_sparse_lifecycle_samples_never_lag_decoded_pts(speed,interval):
    c=PlaybackClock(now=0)
    c.force_position(0,paused=False,playback_rate=speed,now=0)
    for seq in range(1,101):
        now=seq*interval
        ms=now*1000*speed
        snap,ok,_=c.observe(ms,source_generation=0,actor_sequence=seq,observed_monotonic_ts=now,
            playback_rate=speed,paused=False,seeking=False,decoder_owned=True,now=now)
        assert ok and ms<=snap.presentation_media_ms<=ms+80

@pytest.mark.parametrize('prior',[[],['A','B'],['A','B','C','D'],None])
def test_subtitle_order_uses_visible_ids_and_exact_stored_key(prior):
    from types import SimpleNamespace
    from twobyteasr.timeline.subtitle_track_drag import ReorderSubtitleTracksCommand
    from twobyteasr.studio.field_batches import prepare
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.studio.history_drawer_ui import _replay
    p=SubtitleProject.__new__(SubtitleProject)
    p.studio_state={'speaker_track_order':prior}
    page=SimpleNamespace(project=p,timeline=SimpleNamespace(speaker_ids=lambda:['A','B','C']))
    cmd=ReorderSubtitleTracksCommand(page,['B','A','C'])
    rows,dirty=prepare(p,cmd)
    doc={'studio_state':{'speaker_track_order':prior[:] if prior is not None else None}}
    for row in rows:_replay(doc,row,False)
    assert doc['studio_state']['speaker_track_order']==cmd.after
    for row in reversed(rows):_replay(doc,row,True)
    assert doc['studio_state']['speaker_track_order']==prior
