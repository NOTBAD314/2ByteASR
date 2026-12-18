"""Local detections become optional timeline edits only after a fresh snapshot check."""
import copy

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.media.shot_detection import ScanResult, ShotEvent
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.timeline.shot_review import snapshot_targets, project_events, build_review_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.fixture(scope='module',autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def project(seam=2000):
    p = SubtitleProject(media=StudioMedia(path='film.mp4',duration_ms=6000))
    p.validate()
    p.media_pool[0].offline=False
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    if seam:
        clip=p.video_tracks[0].clips[0]
        clip_edit_command(p, 'V1','split',clip_id=clip.id,time_ms=seam).redo()
    return p


def scan(*cuts, pts=None, more=()):
    events=tuple(ShotEvent('cut',n,n+40,1,.8) for n in cuts)+tuple(more)
    return ScanResult(events,tuple(pts or range(0,6001,40)))


def detect(p,result):
    targets=snapshot_targets(p)
    return targets,project_events(targets,{targets[0].path:result})


def geometry(p):
    return [(c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms) for c in p.video_tracks[0].clips]


def linked(p):
    assert geometry(p)==[(c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms) for c in p.audio_tracks[0].clips]
    assert geometry(p)==[(c.source_in_ms,c.source_out_ms,c.timeline_in_ms,c.timeline_out_ms) for c in sequence_of(p).segments]


def test_adjacent_rolling_trim_then_multisplit_is_one_undo():
    p=project()
    targets,events=detect(p,scan(800,1920,2000,4200))
    assert [(e.kind,e.time_ms,e.action) for e in events]==[('cut',800,'split'),('residual',1920,'trim'),('cut',4200,'split')]
    assert '对齐' in events[1].label and events[1].frame_count==2 and events[1].edge_ms==2000
    before=geometry(p)
    cmd=build_review_command(p,targets,events)
    assert geometry(p)==before
    stack=QUndoStack()
    stack.push(cmd)
    assert stack.count()==1
    assert geometry(p)==[(0,800,0,800),(800,1920,800,1920),(1920,4200,1920,4200),(4200,6000,4200,6000)]
    linked(p)
    stack.undo()
    assert geometry(p)==before
    linked(p)
    stack.redo()
    linked(p)


@pytest.mark.parametrize('source,edge',[(1920,1920),(3080,2080)])
def test_removes_actual_stray_frames_on_discontinuous_adjacent_clips(source,edge):
    p=project()
    right=p.video_tracks[0].clips[1]
    right.source_in_ms=3000
    right.timeline_out_ms=5000
    p.validate()
    p.media_pool[0].offline=False
    targets,events=detect(p,scan(source))
    e=events[0]
    assert e.action=='trim' and e.frame_count==2 and e.edge_ms==2000
    before=geometry(p)
    cmd=build_review_command(p,targets,[e])
    cmd.redo()
    assert geometry(p)==[(0,edge,0,edge),(edge+1000,6000,edge,5000)]
    linked(p)
    cmd.undo()
    assert geometry(p)==before


def test_vfr_count_by_pts_and_partial_black_event():
    p=project()
    right=p.video_tracks[0].clips[1]
    right.source_in_ms=3000
    right.timeline_out_ms=5000
    pts=[0,200,1000,1800,1805,1810,1999,2000,3000,3400,4000,6000]
    targets,events=detect(p,scan(1805,pts=pts,more=[ShotEvent('black',3000,3400,1,.93),ShotEvent('flash',4000,6000,1,.8)]))
    assert [(e.kind,e.frame_count,e.action) for e in events]==[('residual',3,'trim'),('black',1,'trim'),('flash',1,'')]
    with pytest.raises(ValueError):
        build_review_command(p,targets,events[:2])


@pytest.mark.parametrize('flag',['audio','video','transition','gap','speed'])
def test_locked_or_unsupported_edges_read_only(flag):
    p=project()
    if flag=='audio': p.audio_tracks[0].locked=True
    if flag=='video': p.video_tracks[0].locked=True
    if flag=='transition':
        p.studio_state['clip_transitions']=[dict(media='video',track_id='V1',left_clip_id=p.video_tracks[0].clips[0].id)]
    if flag=='gap':p.video_tracks[0].clips[1].timeline_in_ms+=40
    if flag=='speed':p.video_tracks[0].clips[1].playback_rate=2.
    targets,events=detect(p,scan(1960))
    assert not events[0].action and events[0].reason
    with pytest.raises(ValueError):
        build_review_command(p,targets,events)


def test_snapshot_rejects_stale_geometry_and_wrong_project():
    p=project()
    targets,events=detect(p,scan(800))
    with pytest.raises(ValueError):
        build_review_command(copy.deepcopy(p),targets,events)
    p.video_tracks[0].clips[0].source_out_ms-=80
    with pytest.raises(ValueError):
        build_review_command(p,targets,events)


def test_repeated_ranges_and_scaled_source():
    p=project()
    right=p.video_tracks[0].clips[1]
    right.source_in_ms=0
    right.playback_rate=2
    right.timeline_out_ms=5000
    _,events=detect(p,scan(800))
    assert [(e.kind,e.time_ms) for e in events]==[('cut',800),('cut',2400)]
    assert events[0].clip_id!=events[1].clip_id


def test_source_stamp_rechecked_without_gui_io(monkeypatch):
    from twobyteasr.media import shot_cache
    from dataclasses import replace
    p=project()
    targets,events=detect(p,replace(scan(800),source_stamp=('film.mp4',123)))
    monkeypatch.setattr(shot_cache,'source_stamp',lambda *_:pytest.fail('GUI should not read the source'))
    for values in ({},{'film.mp4':('film.mp4',124)}):
        with pytest.raises(ValueError):
            build_review_command(p,targets,events,checked_stamps=values)
    cmd=build_review_command(p,targets,events,checked_stamps={'film.mp4':('film.mp4',123)})
    cmd.redo()
    assert geometry(p)[0][-1]==800


def test_two_sources_guard_neighbor_and_trim_black_at_head():
    from dataclasses import replace
    p=project()
    other=replace(p.media_pool[0],asset_id='other',canonical_source='other.mp4')
    p.media_pool.append(other)
    right=p.video_tracks[0].clips[1]
    right.asset_id=other.asset_id
    right.source_in_ms=0
    right.source_out_ms=4000
    from twobyteasr.projects.studio_project import sync_linked_av_contract
    sync_linked_av_contract(p)
    targets=snapshot_targets(p)
    results={'film.mp4':replace(scan(),source_stamp=('left',)),
             'other.mp4':replace(scan(more=[ShotEvent('black',0,80,2,.96)]),source_stamp=('right',))}
    events=project_events(targets,results)
    assert len(events)==1 and events[0].action=='trim'
    assert events[0].time_ms==2000 and events[0].trim_ms==2080
    with pytest.raises(ValueError):
        build_review_command(p,targets,events,checked_stamps={'film.mp4':('changed',),'other.mp4':('right',)})
    cmd=build_review_command(p,targets,events,checked_stamps={k:v.source_stamp for k,v in results.items()})
    cmd.redo()
    assert geometry(p)==[(0,2080,0,2080),(80,4000,2080,6000)]
    linked(p)
    cmd.undo()
    assert geometry(p)==[(0,2000,0,2000),(0,4000,2000,6000)]


def test_adjacent_same_source_black_cannot_be_removed_by_rolling():
    p=project()
    _,events=detect(p,scan(more=[ShotEvent('black',1960,2000,1,.92)]))
    assert not events[0].action and '连续' in events[0].reason


def test_real_mkv_cut_discards_last_two_frames_and_survives_reopen(tmp_path):
    from tests.test_shot_detection import A, B, movie
    from twobyteasr.media.shot_detection import scan_source
    from twobyteasr.projects.studio_project import save_project, load_project, sync_linked_av_contract
    from twobyteasr.timeline.clip_time_mapper import project_to_source
    # At 25 fps the first source's last 80 ms show the next shot in error.
    left=movie(tmp_path/'主镜头.mkv',[A]*48+[B]*102,fps=25)
    other=movie(tmp_path/'替换镜头.mkv',[A]*150,fps=25)
    p=project()
    p.media_pool[0].canonical_source=str(left)
    another=copy.deepcopy(p.media_pool[0])
    another.asset_id='camera2'
    another.canonical_source=str(other)
    p.media_pool.append(another)
    p.video_tracks[0].clips[1].asset_id='camera2'
    sync_linked_av_contract(p)
    targets=snapshot_targets(p)
    results={t.path:scan_source(t.path,cache_root=tmp_path/'cache') for t in targets}
    events=project_events(targets,results)
    assert [(e.kind,e.frame_count,e.action) for e in events]==[('residual',2,'trim')]
    assert project_to_source(p.video_tracks[0].clips[0],1960)==1960
    cmd=build_review_command(p,targets,events)
    cmd.redo()
    assert geometry(p)==[(0,1920,0,1920),(1920,6000,1920,6000)]
    assert project_to_source(p.video_tracks[0].clips[0],1960) is None
    assert project_to_source(p.video_tracks[0].clips[1],1960)==1960
    assert p.video_tracks[0].clips[1].asset_id=='camera2'
    linked(p)
    reopened=load_project(save_project(p,tmp_path/'审片.2byteproj'))
    assert geometry(reopened)==geometry(p)
    linked(reopened)
    cmd.undo()
    assert geometry(p)[0][1]==2000
    movie(left,[A]*150,fps=25)
    with pytest.raises(ValueError,match='素材'):
        build_review_command(p,targets,events)


@pytest.mark.parametrize('bad',[
    ShotEvent('black',2920,2960,1,.99),
    ShotEvent('flash',2880,2960,2,.99),
    ShotEvent('cut',3000,3040,1,.8)])
def test_do_not_roll_in_another_bad_frame_or_cross_another_cut(bad):
    p=project()
    r=p.video_tracks[0].clips[1]
    r.source_in_ms=3000
    r.timeline_out_ms=5000
    _,events=detect(p,scan(1920,more=[bad]))
    assert events[0].kind=='residual' and not events[0].action and '相邻' in events[0].reason
