from types import SimpleNamespace as NS
from twobyteasr.studio import studio_ui
from twobyteasr.projects import save_ownership, persistence_queue


def test_recovery_marker_uses_the_same_view_as_the_snapshot(monkeypatch):
    calls=[]
    page=NS(project=NS(studio_state={}),_studio_preferences=lambda:{},_autosave_worker_running=False,
            _autosave_deadline=NS(delay_seconds=lambda t:0,dirty_since=None,mark_started=lambda:None),
            undo_stack=NS(isClean=lambda:False),save_state=NS(setToolTip=lambda s:None),
            _live_view_fields=lambda:dict(playhead_ms=len(calls),layout={}),
            _autosave_generation=8,_start_autosave_worker=lambda g:calls.append(g))
    cls=studio_ui.SubtitleStudioPage
    page._capture_studio_state=lambda:cls._capture_studio_state(page)
    page._capture_studio_view_fields=lambda:cls._capture_studio_view_fields(page)
    monkeypatch.setattr(persistence_queue,'queue_for',lambda p:NS(busy=False))
    monkeypatch.setattr(studio_ui,'bind_text',lambda *args:None)
    original=save_ownership.capture_view_fields
    def capture(project,values):
        calls.append('capture')
        original(project,values)
    monkeypatch.setattr(save_ownership,'capture_view_fields',capture)
    cls._autosave(page)
    assert calls==['capture',8]
    assert page._last_autosave_view==(id(page.project),page.project.studio_state)
    page.project.studio_state['layout']['mutated']=True
    assert not page._last_autosave_view[1]['layout']
