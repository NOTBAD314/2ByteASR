"""Temporary shot hints share the timeline clock, never the document."""
from types import SimpleNamespace
import copy

import pytest
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest

from tests.test_timeline_media_feedback import timeline, point
from tests.test_video_timeline_gestures import drag_state
from twobyteasr.timeline.studio_group_snap import snap_group_delta
from twobyteasr.timeline.studio_selection import forward_selection


def event(ms,kind='cut'):
    return SimpleNamespace(kind=kind,time_ms=ms,frame_count=1,track_id='V2',clip_id='c')


def test_ruler_and_drag_use_exact_shot_without_mutating_project(timeline):
    from twobyteasr.studio import shot_overlay as shots
    t=timeline
    t.set_snap_enabled(True)
    t.set_playhead(21000)
    before=copy.deepcopy(t.project.to_dict())
    shots.set_events(t,(event(12345),))
    assert t._snap_time(12400,'x')==12345
    assert t._snap_video_interval(12400,17400,drag_state(t))==(12345,17345)
    drag=drag_state(t,mode='trim_right')
    assert t._snap_video_interval(5000,12400,drag)==(5000,12345)
    pos=QPoint(round(t._time_to_x(12400)),11)
    seen=[]
    t.scrub_finished.connect(seen.append)
    QTest.mouseClick(t,Qt.LeftButton,Qt.NoModifier,pos)
    assert seen[-1]==12.345
    QTest.mouseClick(t,Qt.LeftButton,Qt.AltModifier,pos)
    assert seen[-1]==t._x_to_time(pos.x())/1000
    QTest.keyRelease(t,Qt.Key_Alt)
    assert t.project.to_dict()==before


def test_razor_hover_click_alt_and_live_disable(timeline):
    from twobyteasr.studio import shot_overlay as shots
    t=timeline
    t.set_snap_enabled(True)
    t.set_tool_mode('razor')
    t.set_playhead(22000)
    pos=point(t,12400)
    raw=t._x_to_time(pos.x())
    shots.set_events(t,(event(12345,'flash'),event(12340,'black')))
    assert shots.marks(t) and not list(shots.near(t,12345,30))
    shots.set_events(t,(event(12345,'residual'),))
    t._update_razor_hover(pos,Qt.NoModifier)
    assert t._media_cut.split_ms==12345
    shots.set_events(t,(event(12345,'residual'),),snap=False)
    assert t._media_cut.split_ms==raw
    shots.set_events(t,(event(12345,'residual'),))
    assert t._media_cut.split_ms==12345
    calls=[]
    t.video_clip_razor_requested.connect(lambda track,clip,ms:calls.append(ms))
    QTest.mouseClick(t,Qt.LeftButton,Qt.AltModifier,pos)
    assert calls==[raw]
    QTest.keyRelease(t,Qt.Key_Alt)


@pytest.mark.parametrize('global_on,visible,snap,alt',[(False,True,True,False),(True,False,True,False),
    (True,True,False,False),(True,True,True,True)])
def test_switches_and_bypass(timeline,global_on,visible,snap,alt):
    from twobyteasr.studio import shot_overlay as shots
    t=timeline
    t.set_snap_enabled(global_on)
    t._snap_bypass=alt
    shots.set_events(t,(event(12345),),visible=visible,snap=snap)
    assert t._snap_time(12400,'x')==12400
    assert t._snap_video_interval(12400,17400,drag_state(t))==(12400,17400)


def test_dense_markers_clip_group_and_still_snap_to_individual_events(timeline):
    from twobyteasr.studio import shot_overlay as shots
    t=timeline
    t.set_snap_enabled(True)
    t.set_visible_window(15000,10000)
    shots.set_events(t,tuple(event(n,'residual' if n==21000 else 'cut') for n in range(50000,-1,-1)))
    points=shots.marks(t)
    assert len(points)<=(t._content_right()-t.TRACK_HEADER_WIDTH)//8+1
    assert min(x for x,k,count in points)>=t.TRACK_HEADER_WIDTH
    assert max(x for x,k,count in points)<=t._content_right()
    assert sum(count for x,k,count in points)==10001
    assert any(k=='residual' for x,k,count in points)
    assert shots.marks(t) is points
    assert (21004,'镜头切点') in shots.near(t,21005,1)
    assert not list(shots.near(t,14900,10))
    shots.set_events(t,())
    assert not shots.marks(t)


def test_group_delta_uses_stationary_shot(timeline):
    from twobyteasr.studio import shot_overlay as shots
    t=timeline
    t.set_snap_enabled(True)
    shots.set_events(t,(event(1234),))
    delta,guide=snap_group_delta(t.project,forward_selection(t.project,0),1250,playhead=0,
        threshold=50,extra_targets=lambda value,radius:shots.near(t,value,radius))
    assert delta==1234 and guide['time']==1234 and guide['label']=='镜头切点'
