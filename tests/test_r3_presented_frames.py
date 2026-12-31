from types import SimpleNamespace as Bag

import pytest

from scripts.verify_studio_presented_frames import audit, times
from twobyteasr.playback.owned_frames import Frames, Gate
from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin


def test_restart_belongs_to_the_armed_generation_even_if_superseded():
    gate = Gate()
    gate.marker = 1
    gate.event(6)
    assert not gate.allowed(1,False)
    gate.marker = 2
    gate.event(21)
    assert not gate.allowed(1,False)
    assert not gate.allowed(2,False)
    gate.event(20)
    assert not gate.allowed(2,False)
    gate.event(21)
    assert gate.allowed(2,False)
    assert not gate.allowed(2,True)
    assert not gate.allowed(3,False)
    gate.event(21)
    assert not gate.allowed(3,False)


@pytest.mark.parametrize('fps, end, expected', [(24000/1001,24233,581), (24000/1001,24232,580),
                                                (60,24200,1451), (25,24000,599), (60000/1001,20020,1199)])
def test_last_visible_pts_is_strictly_before_the_cut(fps, end, expected):
    page = StudioPlaybackFlowMixin()
    page.video = Bag(controller=None)
    page.project = Bag(media_pool=[])
    page._source_frame_ms = lambda piece: 1000 / fps
    piece = Bag(timeline_out_ms=10000, source_in_ms=1000, source_out_ms=end, source_path='test.mp4')
    runtime = Bag(segment_at=lambda _: piece)
    target = page._recording_seek_target(runtime, piece, piece.source_path, (end-1)/1000)
    assert target == pytest.approx(expected/fps)
    assert target * 1000 < end


def test_live_cursor_uses_current_clock_without_advancing_a_paused_or_pending_edit():
    clock = Bag(precise_presentation_ms=lambda: 7971.49, waiting_for_video=False, exact_seek_pending=False)
    canvas = Bag(_playback_clock=clock,_paused=False,playback_intended=True)
    page = Bag(_playback_mode='cut_preview',video=canvas,timeline=Bag(_bounded_time_ms=int))
    assert Frames.cut_point(page,7948)==7971
    clock.exact_seek_pending=True
    assert Frames.cut_point(page,7948)==7948
    clock.exact_seek_pending=False
    canvas._paused=True
    assert Frames.cut_point(page,7948)==7948


def test_mapped_edit_uses_the_same_source_segment_at_speed(monkeypatch):
    from twobyteasr.timeline import studio_edit_sequence
    piece=Bag(id='v',source_path='movie',source_in_ms=5000,source_out_ms=7000,
              timeline_in_ms=200,timeline_out_ms=1200,duration_ms=1000,source_duration_ms=2000)
    clock=Bag(precise_presentation_ms=lambda: 6000, waiting_for_video=False, exact_seek_pending=False)
    monkeypatch.setattr(studio_edit_sequence,'sequence_of',lambda p: Bag(segments=[piece]))
    page=Bag(project=object(),_mapped_sequence_segment=lambda:piece,_playback_mode='mapped',
             video=Bag(_paused=False,playback_intended=True,_playback_clock=clock),
             timeline=Bag(_bounded_time_ms=int))
    assert Frames.cut_point(page,675)==700
    clock.precise_presentation_ms=lambda: 7100
    assert Frames.cut_point(page,675)==675


def test_validator_retains_unreadable_and_backwards_frames_and_reports_deleted_picture():
    pts = times(dict(time_base='1/1000', pts=[2000,2040,2080,2120,2160,2200,2240],start='2'))
    before = [[0,120,0,1,'film'],[120,200,160,1,'film']]
    after = [[0,80,0,1,'film'],[80,160,160,1,'film']]
    inputs = [dict(at=1.),dict(eof=False)]
    observed = [(0.99,1),(1.01,2),(1.02,None),(1.03,1),(1.04,4)]
    result,=audit(pts,observed,inputs,[dict(before=before,after=after)])
    assert result['removed']==[(10.,2)] and result['unreadable']==[20.]
    assert result['backwards']==[(30.,2,1)] and result['first_ms']==40.
    with pytest.raises(ValueError):
        audit(pts,observed,inputs,[dict(before=before,after=before)])


def test_music_beyond_video_never_qualifies_as_a_verified_tail_picture():
    pts = times(dict(time_base='1/1000',pts=[0,40,80,120,160,200]))
    before = [[0,160,0,1,'film']]
    after = [[0,80,0,1,'film']]
    result, = audit(pts,[(.98,1),(1.05,None)],[dict(at=1.),dict(eof=False,head=80)],
                    [dict(before=before,after=after)])
    assert result['picture_gap_unverified']
    assert result['first_ms'] is None and result['unreadable']==[50.]
