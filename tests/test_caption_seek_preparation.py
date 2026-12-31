import threading
import time
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import QObject, QRect
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.studio.caption_seek_preparation import CaptionSeekPreparation, COVER_ID, coordinate_caption_seek

APP=QApplication.instance() or QApplication([])


def test_pause_while_dispatching_does_not_resolve_old_clock_in_new_graph():
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    pending = dict(phase='dispatch', transport_first=True, target=2105)
    calls = []
    page = NS(video=NS(_seek_hold_entering=True),
              timeline=NS(set_playhead=calls.append),
              _caption_seek_preparation=NS(pending=pending))
    StudioPlaybackFlowMixin._position_changed(page, 2.522)
    assert not calls
    pending['phase'] = 'prepare'
    StudioPlaybackFlowMixin._position_changed(page, 2.522)
    assert calls == [2105]


def test_coarse_scrub_cancels_caption_cover_without_starting_another(monkeypatch):
    page, owner, *_ = fixture(monkeypatch)
    page._caption_seek_preparation = owner
    assert owner.request(1.0, True)
    assert not coordinate_caption_seek(page, 2.0, False)
    assert owner.pending is None
    assert page.calls == []


def test_exact_seek_only_needs_cover_when_a_caption_changes(monkeypatch):
    import twobyteasr.studio.caption_seek_preparation as module
    page, owner, *_ = fixture(monkeypatch)
    monkeypatch.setattr(module, 'active_cues', lambda page, target: [object()] if target == 2000 else ())
    assert not owner.request(1.0, True)
    assert owner.pending is None
    assert owner.request(2.0, True)
    owner.cancel()


def fixture(monkeypatch):
    import twobyteasr.studio.caption_seek_preparation as module
    import twobyteasr.studio.studio_readiness as readiness
    class Project:
        cues=[object()]
        def __eq__(self,other):raise AssertionError('project data must not be deeply compared on a seek tick')
    page=QObject();page.project=Project();page._readiness=NS(generation=1)
    page.session=NS(generation=1,runtime=NS(revision=1))
    page._close_requested=False;page.save_state=QLabel('已保存');page.calls=[];page.positions=[]
    page._studio_trace=lambda *a,**k:None
    page.timeline=NS(set_playhead=page.positions.append)
    applied={};scene=NS(active=True,closed=False,lock=threading.RLock(),token=('scene',),
        _last_published_sample_ms=42,_priority_warm_time=None,_seek_reserved_frame=None)
    page._caption_scene=scene
    video=NS(_startup_state='READY',_media_has_video=True,_clock_only=False,_seek_hold_active=False,
        _playback_clock=NS(generation=1),playback_intended=False,
        _seek_hold_token=1,_resume_after_seek_hold=lambda token:page.calls.append(('lift',token)),
        controller=NS(instance_id='player',_subtitle_binding_epoch=1,screenshot_to_file=lambda *a,**k:None,
            post_raw_overlay=lambda *a,**k:True,applied_visual_state=lambda:{'overlays':applied}),
        visual_position=lambda:0.,begin_caption_seek_hold=lambda:None,rect=lambda:QRect(0,0,640,360),
        _prepared_caption_publications=[],remove_compositor_overlay=lambda *a,**k:page.calls.append('remove-cover'),
        set_paused=lambda value:page.calls.append(('paused',value)))
    page.video=video
    def commit(seconds,**kwargs):
        page.calls.append(seconds);video._playback_clock.generation+=1
    page._seek_immediate=commit;page._present_caption_scene=lambda:None
    page._caption_sample_ms=lambda:42
    page._playback_buffers_ready=lambda **kwargs:True
    owner=CaptionSeekPreparation(page)
    monkeypatch.setattr(owner,'_capture',lambda:None)
    prepared=set();covered=[False];decoded=[False];caption=[False]
    monkeypatch.setattr(owner,'_prepare_caption',lambda r:r['target'] in prepared)
    monkeypatch.setattr(owner,'_publish_cover',lambda:covered[0])
    monkeypatch.setattr(readiness,'player_surface_ready',lambda p:decoded[0])
    monkeypatch.setattr(module,'active_cues',lambda p,t:[NS(id='a')])
    monkeypatch.setattr(module,'complete_scene_for_seek',lambda *a:caption[0])
    return page,owner,prepared,covered,decoded,caption,applied


def test_latest_seek_waits_for_caption_cover_decoder_and_upload_ack(monkeypatch):
    p,o,prepared,covered,decoded,caption,applied=fixture(monkeypatch)
    try:
        assert o.request(1,True);first=o.pending
        assert o.request(2,True)
        prepared.add(1000);covered[0]=True;o.tick()
        assert not p.calls and p.positions==[1000,2000]
        prepared.add(2000);o.cover=NS(started=0.,finished=0.,timings={});o.tick()
        assert p.calls==[2.] and o.pending is not first
        o.tick();assert o.pending['phase']=='seek'
        decoded[0]=caption[0]=True;o.tick()
        assert o.pending['phase']=='seek'  # Pixels queued without mpv ACK are insufficient.
        p.video._prepared_caption_publications.append(dict(applied=True,scene_token=p._caption_scene.token,sample_ms=42))
        o.tick();assert o.pending['phase']=='reveal' and p.calls[-1]=='remove-cover'
        applied[COVER_ID]=dict(visible=True,monotonic=time.perf_counter());o.tick()
        assert o.pending is not None
        applied[COVER_ID]=dict(visible=False,monotonic=time.perf_counter());o.tick()
        assert o.pending is None and o.cover is None and o.samples[-1]['target']==2000
    finally:o.cancel();p.deleteLater()


def test_project_switch_rejects_late_capture_and_never_commits_old_target(monkeypatch):
    p,o,prepared,covered,decoded,caption,applied=fixture(monkeypatch)
    try:
        o.request(1,True);epoch=o.cover_epoch
        p.project=NS(cues=[object()]);p._readiness.generation+=1
        o.tick();o._captured(epoch,object(),'')
        assert o.pending is None and o.cover is None and not p.calls
    finally:o.cancel();p.deleteLater()


def test_caption_seek_timeout_keeps_play_intent_through_the_fallback(monkeypatch):
    page, owner, *_ = fixture(monkeypatch)
    try:
        page.video.playback_intended = True
        page.video._seek_hold_active = True
        assert owner.request(2, True)
        owner.pending["started"] -= 9
        owner.tick()
        assert page.calls == [2., ("paused", False)]
        assert owner.pending is None
    finally:
        owner.cancel()
        page.deleteLater()


def test_caption_seek_timeout_leaves_user_pause_and_replaced_session_alone(monkeypatch):
    page, owner, *_ = fixture(monkeypatch)
    try:
        assert owner.request(2, True)
        owner.pending["started"] -= 9
        owner.tick()
        assert page.calls == [2.]

        seek = page._seek_immediate
        def replace_at_seek(*args, **kwargs):
            seek(*args, **kwargs)
            page.session.generation += 1

        page._seek_immediate = replace_at_seek
        page.video.playback_intended = True
        page.video._seek_hold_active = True
        assert owner.request(3, True)
        owner.pending["started"] -= 9
        owner.tick()
        assert page.calls == [2., 3.]
    finally:
        owner.cancel()
        page.deleteLater()


@pytest.mark.parametrize('after', ('nothing', 'a newer request', 'another project', 'another session', 'closing'))
def test_a_wait_that_is_given_up_names_who_lifts_the_pause(monkeypatch, after):
    """Somebody else sent the player on: this wait ended, kept the pause, and the film stood still for ever."""
    app=QApplication.instance() or QApplication([])
    page,owner,*_=fixture(monkeypatch)
    try:
        page.video.playback_intended=True
        assert owner.request(2,True,transport_first=True)
        page.video._seek_hold_active=True
        page.video._playback_clock.generation+=1
        owner.tick()
        assert owner.pending is None
        if after=='a newer request':assert owner.request(3,True,transport_first=True)
        elif after=='another project':page.project=type(page.project)()
        elif after=='another session':page.session.generation+=1
        elif after=='closing':page._close_requested=True
        app.processEvents()
        assert [row for row in page.calls if isinstance(row,tuple)]==([('lift',1)] if after=='nothing' else [])
    finally:
        page.video._seek_hold_active=False;owner.cancel();page.deleteLater()


@pytest.mark.parametrize('ends', ('the film goes on', 'no picture comes', 'given up', 'paused', 'no edit to draw'))
def test_a_playing_film_goes_on_before_the_edited_timeline_is_drawn(monkeypatch, ends):
    """The new picture came while the timeline was drawn: film and sound stood still 45 ms longer (2026-12-25)."""
    class Timeline(QWidget):
        drawn = 0
        def set_playhead(self, _ms): pass
        def draws_an_edit(self): return ends != 'no edit to draw'
        def paintEvent(self, _event): self.drawn += 1
    app = QApplication.instance() or QApplication([])
    page, owner, _prepared, _covered, decoded, caption, _applied = fixture(monkeypatch)
    window = QWidget()                 # Qt never draws a window of its own again after this; the timeline is a part of one
    timeline = page.timeline = Timeline(window)
    timeline.resize(50, 50)
    window.show()
    app.processEvents(); app.processEvents()

    def turn(seconds):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.001)
    try:
        page.video.playback_intended = page.video._seek_hold_active = ends != 'paused'
        before = timeline.drawn
        timeline.update()
        assert owner.request(2, True, transport_first=True)
        turn(.03)
        if ends in ('paused', 'no edit to draw'):
            assert timeline.drawn == before+1 and timeline.updatesEnabled()
            return
        assert timeline.drawn == before
        if ends == 'the film goes on':
            decoded[0] = caption[0] = True
            page.video._prepared_caption_publications[:] = [dict(applied=True, scene_token=('scene',), sample_ms=42)]
            owner.tick()
            assert page.calls[-1] == ('lift', 1) and timeline.drawn == before     # the film first
            turn(.03)
        elif ends == 'given up':
            owner.cancel(preserve_seek_hold=True)
            turn(.01)
        else:
            turn(owner.DRAWS_LATER_MS/1000+.03)
            assert owner.pending is not None
        assert timeline.drawn == before+1 and timeline.updatesEnabled()
    finally:
        page.video._seek_hold_active = False
        owner.cancel()
        page.deleteLater()


def test_seek_cover_is_foreground_and_not_a_caption_boundary_member():
    from twobyteasr.playback.studio_mpv import MpvController
    sent=[];options=[]
    def post(fn,**kwargs):options.append(kwargs);fn();return True
    owner=NS(_caption_boundary_publisher=NS(allows=lambda cue:False),_post=post,
        _send=lambda command:sent.append(command) or {},_record_visual_applied=lambda *a:None,_offer_overlay=lambda n:None,
        _subtitle_binding_epoch=0,_overlay_owed={})
    MpvController.post_raw_overlay(owner,COVER_ID,'cover.rgba',x=0,y=0,width=8,height=8,stride=32,cue_id='cover')
    assert sent and options[-1]['foreground'] and not options[-1]['deferred']
    sent.clear()
    MpvController.post_raw_overlay(owner,1,'caption.rgba',x=0,y=0,width=8,height=8,stride=32,cue_id='stale')
    assert not sent  # The real caption fence remains strict.


def test_fast_capture_restores_compression_even_when_snapshot_fails(tmp_path):
    import pytest
    from twobyteasr.playback.studio_mpv import MpvController
    commands=[]
    def exchange(command,**kwargs):
        commands.append(command)
        if command[0]=='get_property':return {'data':7}
        if command[0]=='screenshot-to-file':raise RuntimeError('controlled')
        return {}
    owner=NS(_actor=NS(exchange=exchange,call=lambda callback,timeout:callback()))
    with pytest.raises(RuntimeError,match='controlled'):
        MpvController.screenshot_to_file(owner,tmp_path/'frame.png',fast=True)
    assert commands[-1]==['set_property','screenshot-png-compression',7]


def test_pending_seek_preserves_caption_clock_but_moves_input_playhead():
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    positions=[]
    page=NS(_caption_seek_preparation=NS(pending=dict(phase='prepare',target=9000000,held_sample_ms=1000)),
            timeline=NS(set_playhead=positions.append))
    assert StudioPlaybackFlowMixin._caption_sample_ms(page)==1000
    StudioPlaybackFlowMixin._position_changed(page,1)
    assert positions==[9000000]
