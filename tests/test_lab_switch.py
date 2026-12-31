from pathlib import Path
from types import SimpleNamespace as NS
import os
import pytest
from PySide6.QtCore import QRect
from twobyteasr.studio.studio_hub import StudioHubMixin
from twobyteasr.projects.studio_project_controller import StudioProjectController


def test_hub_one_required_read(tmp_path,monkeypatch):
    target=tmp_path/'project.2byteproj'
    target.touch()
    calls=[]
    real=Path.is_file
    check=os.access
    monkeypatch.setattr(Path,'is_file',lambda p: (calls.append('exists') if p==target else None) or real(p))
    monkeypatch.setattr(os,'access',lambda p,m: (calls.append('access') if p==target else None) or check(p,m))
    host=NS(open_studio_project=lambda *a,**kw:calls.append('open'))
    page=NS(window=lambda:host,_studio_trace=lambda *a,**kw:None)
    StudioHubMixin._open_recent_project_card(page,str(target),origin=QRect(0,0,3,2))
    assert calls==['exists','open']


def test_preloaded_transition_does_not_probe_disk_for_tracing(monkeypatch,tmp_path):
    from twobyteasr.projects import studio_save
    monkeypatch.setattr(studio_save,'defer_navigation_until_saved',lambda *_:False)
    target=tmp_path/'example.2byteproj'
    class Reached(Exception):
        pass
    def start(**kw):
        raise Reached
    page=NS(timeline=NS(),_project_view_state='hub',_cancel_media_ingest=lambda:None,
            _studio_trace=lambda *a,**kw:None,_studio_startup_begin=start)
    ctrl=NS(page=page,session=NS(project=None,project_path=None),_nested_navigation_blocked=lambda _:False)
    counts=[]
    for name in ['resolve','is_file']:
        original=getattr(Path,name)
        def spy(p,*args,orig=original,attr=name,**kw):
            if p==target:
                counts.append(attr)
            return orig(p,*args,**kw)
        monkeypatch.setattr(Path,name,spy)
    with pytest.raises(Reached):
        next(StudioProjectController._open_project_steps(ctrl,target,single_shot_fn=None,loaded_project=object()))
    assert counts==['resolve']
