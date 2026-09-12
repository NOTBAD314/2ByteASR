"""Real image readiness, stale revisions and cancellation at the handoff boundary."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import threading
import time
from types import SimpleNamespace
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from twobyteasr.caption_pixel_cache import CaptionPixelCache
from twobyteasr.playback_clock import PlaybackClock

APP=QApplication.instance() or QApplication([])


def pump_until(predicate):
    deadline=time.monotonic()+3
    while not predicate() and time.monotonic()<deadline:
        APP.processEvents();time.sleep(.002)
    assert predicate()


def test_pixels_are_prepared_off_gui_and_revision_keys_never_alias(monkeypatch):
    gui=threading.get_ident();threads=[]
    def render(snapshot,**kwargs):
        threads.append(threading.get_ident())
        image=QImage(20,10,QImage.Format_ARGB32);image.fill(snapshot.color)
        return image
    monkeypatch.setattr('twobyteasr.advanced_live_renderer.render_live_snapshot',render)
    cache=CaptionPixelCache(budget_bytes=1200)
    old=('project',1,'A');new=('project',2,'A');ready=[]
    cache.ready.connect(ready.append)
    try:
        cache.request(old,SimpleNamespace(cue_id='A',color=0xffff0000),None,20,10,1)
        pump_until(lambda:old in ready)
        assert cache.get(old).image.pixel(0,0)==0xffff0000
        cache.request(new,SimpleNamespace(cue_id='A',color=0xff00ff00),None,20,10,1)
        pump_until(lambda:new in ready)
        assert cache.get(new).image.pixel(0,0)==0xff00ff00
        assert cache.get(old) is None  # byte budget evicts the old frame
        assert all(thread!=gui for thread in threads)
    finally:cache.close();cache._thread.join(3)


def test_close_discards_an_inflight_frame(monkeypatch):
    entered=threading.Event();release=threading.Event()
    def render(*args,**kwargs):
        entered.set();release.wait(2)
        image=QImage(2,2,QImage.Format_ARGB32);image.fill(0xffffffff);return image
    monkeypatch.setattr('twobyteasr.advanced_live_renderer.render_live_snapshot',render)
    cache=CaptionPixelCache();ready=[];cache.ready.connect(ready.append)
    cache.request('old',SimpleNamespace(cue_id='A'),None,2,2,1)
    assert entered.wait(2)
    cache.close();release.set();cache._thread.join(3);APP.processEvents()
    assert not ready and cache.get('old') is None


def test_fresh_frame_anchor_crosses_boundary_without_filling_a_real_gap():
    clock=PlaybackClock(now=0)
    clock.force_position(970,paused=False,now=1,reason='fixture')
    snapshot,accepted,reason=clock.observe(1000,source_generation=0,actor_sequence=1,
        observed_monotonic_ts=1.001,playback_rate=1,paused=False,seeking=False,now=1.001,align_forward=True)
    assert accepted and reason=='forward_frame_anchor' and snapshot.presentation_media_ms==1000
    cues=[('A',0,1000),('B',1001,2000)]
    assert not [name for name,start,end in cues if start<=snapshot.presentation_media_ms<end]
    snapshot,accepted,_=clock.observe(1001,source_generation=0,actor_sequence=2,
        observed_monotonic_ts=1.002,playback_rate=1,paused=False,seeking=False,now=1.002,align_forward=True)
    assert accepted
    assert [name for name,start,end in cues if start<=snapshot.presentation_media_ms<end]==['B']
