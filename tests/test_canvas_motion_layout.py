"""Shot boundaries, real mask keys, manual placement and composition ownership."""
from dataclasses import replace, asdict

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    StudioMedia, StudioCue, SubtitleProject, SubtitleStyle, VideoTrack, save_project, load_project)
from twobyteasr.caption_style.canvas_flow import _source, _track_view, protected_boxes, safe_area
from twobyteasr.caption_style.collision_layout import (
    canvas_layout, project_layout_schedule, shifted_snapshot, visual_bounds)
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.studio.project_canvas import apply_layout, _layout_state
from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
from twobyteasr.timeline.video_keyframes import MOTION
from PySide6.QtCore import QRectF
from types import SimpleNamespace


@pytest.fixture
def editor():
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(media=StudioMedia('synthetic.mp4',width=1920,height=1080,duration_ms=4000),
        styles=[SubtitleStyle('default','Base',font_size=48)],
        cues=[StudioCue('a',0,1800,'山路回聲'),StudioCue('b',1900,3000,'風聲漸近')],
        render_settings={'_cue_domain':'timeline'})
    p.validate()
    yield SimpleNamespace(project=p,undo_stack=QUndoStack(),_changed=lambda:None,app=app)


def tracked():
    return ObjectMask('face',tuple(
        Key(ms,Shape.box('ellipse',(x,.69,x+.11,.95)),ms==0)
        for ms,x in [(0,.29),(400,.292),(800,.288),(1200,.29),(1600,.35),(2000,.40),
                     (2400,.46),(2800,.48),(3200,.55),(3600,.57),(3999,.59)]),end_ms=4000)


def test_follow_save_and_sweep(editor,tmp_path):
    p=editor.project
    clip=p.video_tracks[0].clips[0]
    face=tracked()
    clip.effects['object_masks']=[face.to_dict()]
    apply_layout(editor,'9:16','follow')
    curve=clip.effects[MOTION]['position_x']
    assert len(set(row[1] for row in curve[:3]))==1
    assert curve[-1][1] < curve[0][1]
    frame=_source(p,clip)
    canvas=QRectF(0,0,1080,1920)
    from twobyteasr.caption_style.portrait_layout import from_masks
    for ms in range(0,4000,100):
        view=_track_view(frame,canvas,clip,ms)
        area=from_masks([('face',face)],ms,(480,270))[0].box
        mapped=view.map(QRectF(*(n*4 for n in area.getRect())))
        assert canvas.contains(mapped), (ms,mapped)
    shifted=[]
    for c in p.cues:
        plan=canvas_layout(p)
        s=build_visual_cue_snapshot(p,c.id)
        box=visual_bounds(shifted_snapshot(s,plan.offsets[c.id]))
        assert safe_area(s.playres_x,s.playres_y).contains(box)
        assert not any(box.intersects(b) for b in protected_boxes(p,c.start_ms,c.end_ms,s.playres_x,s.playres_y))
        shifted.append(box.bottom())
    assert shifted[0]==pytest.approx(shifted[1])
    save_project(p,tmp_path/'follow.2byteproj')
    q=load_project(tmp_path/'follow.2byteproj')
    assert project_layout_schedule(q)==project_layout_schedule(p)
    assert q.video_tracks[0].clips[0].effects[MOTION]['position_x']==curve
    editor.project=q
    apply_layout(editor,'1:1','fit')
    assert MOTION not in q.video_tracks[0].clips[0].effects
    print('40 mask samples retained, two adjacent subtitle bottoms',shifted)


def test_split_and_revert(editor):
    p=editor.project
    first=p.video_tracks[0].clips[0]
    p.video_tracks.append(VideoTrack('V2','主播',[replace(first,id='host',effects={})],z_index=2))
    original=_layout_state(p)
    apply_layout(editor,'9:16','split')
    rects=[_track_view(_source(p,t.clips[0]),QRectF(0,0,1080,1920),t.clips[0],0).target for t in p.video_tracks]
    assert rects[0].bottom()<=rects[1].top()
    assert rects[0].center().y()==pytest.approx(576)
    editor.undo_stack.undo()
    assert _layout_state(p)==original


def test_preserve_unowned_motion(editor):
    p=editor.project
    clip=p.video_tracks[0].clips[0]
    clip.effects['object_masks']=[tracked().to_dict()]
    clip.effects[MOTION]={'position_x':[[100,.2,'linear']]}
    before=_layout_state(p)
    with pytest.raises(ValueError,match='画面变换'):
        apply_layout(editor,'9:16','follow')
    assert _layout_state(p)==before


def test_ordinary_lock_survives(editor):
    p=editor.project
    p.cues[0].transform.update(position_y=380,position_locked=True)
    apply_layout(editor,'4:5','fit')
    assert canvas_layout(p).offsets['a']==0
    assert p.cues[0].transform['position_y']==380


def test_far_people_and_hud(editor):
    p=editor.project
    clip=p.video_tracks[0].clips[0]
    clip.effects['object_masks']=[
        ObjectMask.new(0,Shape.box('rect',rect),4000).to_dict()
        for rect in ((0,.3,.1,.65),(.85,.25,1,.58),(0,0,.8,.13),(.1,.8,.87,.98))]
    apply_layout(editor,'9:16','follow')
    assert MOTION not in clip.effects
    assert len(list(protected_boxes(p,0,1800,608,1080)))==4
    assert not canvas_layout(p).warnings
