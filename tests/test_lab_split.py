from types import SimpleNamespace as NS
from tests.test_native_projection import opened
from twobyteasr.projects.save_ownership import access
from twobyteasr.studio import native_intent as intent


def test_playhead_first_split_single_scan(monkeypatch):
    project=opened(monkeypatch,500,250)
    calls=[]
    class Lane(list):
        def __iter__(self):
            calls.append(1)
            return super().__iter__()
    with access(project):
        lane=project.video_tracks[0]
        lane.clips=Lane(lane.clips)
    session=NS(anchor=True,broken=False,note=lambda *a,**kw:None)
    monkeypatch.setattr(intent,'attached',lambda _:session)
    commands=[]
    page=NS(project=project,timeline=NS(project=project),undo_stack=NS(
        recording=False,macro_depth=0,submit_native=lambda _,cmd,*a:commands.append(cmd) or True))
    assert intent.playhead(page,'split',2000)
    assert commands[0]['id']=='video:v0' and commands[0]['at']==2000
    assert len(calls)==1
    assert not intent.playhead(page,'split',4000)
    lane.clips[0].effects={'colorGradeV1':{'keyframes':[1]}}
    assert not intent.playhead(page,'split',2000)
    lane.clips[0].effects={}
    lane.clips.append(lane.clips[0])
    assert not intent.playhead(page,'split',2000)
    assert len(commands)==1
