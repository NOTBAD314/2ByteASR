"""Age per-adapter driver choices independently from immediate display recovery."""
import os
import threading
import time
from types import SimpleNamespace as S


from .test_player_recovery_gui import canvas, until
from twobyteasr.playback import mpv_graphics as gfx
from twobyteasr.playback.studio_mpv import MpvController

CARD=('fixture card','1')
AV=-1073741819


def wire(canvas, monkeypatch, tmp_path, initial=0):
    video,first=canvas
    monkeypatch.setattr(gfx,'route_path',lambda identity: tmp_path/(identity[-1]+'.level'))
    first.graphics_level=initial
    first.graphics_adapter=CARD
    first._process=S(poll=lambda:AV)
    started=[]
    def start(player, *args, **kwargs):
        if player.graphics_level is None: player.graphics_level=gfx.remembered(CARD)
        started.append(player.graphics_level)
        player.graphics_adapter=CARD
        player._process=S(poll=lambda:None)
    monkeypatch.setattr(MpvController,'start',start)
    monkeypatch.setattr(MpvController,'close',lambda self:setattr(self,'_process',None))
    monkeypatch.setattr(video,'load',lambda *a,**kw:None)
    video._media_path='movie.mp4'
    return video,started


def test_one_crash_temporarily_falls_back_but_does_not_change_next_start(canvas,monkeypatch,tmp_path):
    video,started=wire(canvas,monkeypatch,tmp_path)
    assert video._request_player_recovery('mpv_process_exited')
    until(lambda:video._recovery_request is None)
    assert started==[1]
    done=threading.Event()
    original=gfx.remember
    def observed(*a,**kw):
        try: return original(*a,**kw)
        finally: done.set()
    monkeypatch.setattr(gfx,'remember',observed)
    video._graphics_picture_ready()
    assert done.wait(1)
    assert gfx.remembered(CARD)==0


def test_legacy_level_retries_one_step_after_seven_days(monkeypatch,tmp_path):
    file=tmp_path/'card.level'
    monkeypatch.setattr(gfx,'route_path', lambda card:file)
    file.write_text('3','ascii')
    now=time.time()
    os.utime(file,(now-7*86400+10,now-7*86400+10))
    assert gfx.remembered(CARD)==3
    os.utime(file,(now-7*86400-1,now-7*86400-1))
    assert gfx.remembered(CARD)==2
    gfx.remember(CARD,2)
    assert gfx.remembered(CARD)==2


def test_user_retry_starts_at_highest_even_with_recent_cached_software_route(canvas,monkeypatch,tmp_path):
    video,started=wire(canvas,monkeypatch,tmp_path,3)
    gfx.route_path(CARD).write_text('3','ascii')
    video._preview_edit_only=video._playback_source_dead=True
    assert video.revive_dead_source(paused=True)
    until(lambda:video._recovery_request is None)
    assert started==[0]


def test_rare_crashes_and_failures_on_different_modes_do_not_accumulate(monkeypatch,tmp_path):
    monkeypatch.setattr(gfx,'route_path', lambda card:tmp_path/(card[-1]+'.level'))
    assert not gfx.record_crash(CARD,0, now=100)
    assert not gfx.record_crash(CARD,0, now=100+2*86400)
    assert not gfx.record_crash(CARD,1, now=105+2*86400)
    assert gfx.record_crash(CARD,0, now=110+2*86400)
    assert not gfx.record_crash(('fixture card','2'),0, now=111+2*86400)


def test_first_picture_confirms_upgrade_or_renews_failed_weekly_trial(monkeypatch,tmp_path):
    monkeypatch.setattr(gfx,'route_path', lambda card:tmp_path/'route')
    week=7*86400
    gfx.remember(CARD,2,(CARD,1,True),now=100)
    assert gfx.remembered(CARD,now=101)==2
    gfx.remember(CARD,2,now=week+90)  # an ordinary healthy run must not renew it
    assert gfx.remembered(CARD,now=week+101)==1
    gfx.remember(CARD,2,(CARD,1,False),now=week+102)
    assert gfx.remembered(CARD,now=week+103)==2  # failed trial; wait a week before trying again
    assert gfx.remembered(CARD,now=2*week+103)==1
    gfx.remember(CARD,1,now=2*week+104)
    assert gfx.remembered(CARD,now=3*week+103)==1
    assert gfx.remembered(CARD,now=3*week+105)==0
    gfx.remember(CARD,0,manual=True,now=3*week+106)
    assert gfx.remembered(CARD,now=3*week+107)==0


def test_long_running_fallback_rechecks_a_higher_mode_when_it_next_needs_recovery(canvas,monkeypatch,tmp_path):
    video,started=wire(canvas,monkeypatch,tmp_path,2)
    video.controller.graphics_proven_at=time.monotonic()-7*86400-1
    assert video._request_player_recovery('mpv_process_exited')
    until(lambda:video._recovery_request is None)
    assert started==[1]
