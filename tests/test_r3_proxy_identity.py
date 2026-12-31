"""Only a current, complete media identification may supply a proxy plan."""
from types import SimpleNamespace
from pathlib import Path
import threading
import pytest

from twobyteasr.studio import index_backend, proxy_engine


def test_service_never_launches_a_decoder_for_an_identity_miss(monkeypatch):
    monkeypatch.setattr(index_backend,'enabled',lambda: True)
    lock=threading.Lock()
    miss = SimpleNamespace(lock=lock,closed=False,current=None)
    monkeypatch.setattr(index_backend,'_service',miss)
    monkeypatch.setattr(index_backend.threading,'main_thread',lambda: None)
    assert index_backend.verified_identity('a') is None
    assert not lock.locked()
    miss.current=True
    with lock:
        assert index_backend.verified_identity('a') is None
    miss.exchange=lambda q: dict(digest='session')
    assert index_backend.verified_identity('a') is None


@pytest.mark.parametrize('retired',[False, True])
def test_proxy_binds_verified_hash_and_rechecks_after_planning(monkeypatch,tmp_path,retired):
    path=tmp_path/'source'
    path.write_bytes(b'a')
    monkeypatch.setenv('TWOBYTE_MEDIA_INDEX','1')
    desc=dict(digest='c'*64,stamp=[1,2,3],info=dict(duration_us=6_000_000, origin_us=1000,
              streams=[dict(type='video',codec='h264',height=1080,time_base='1/90000',start_pts=90)]))
    events=[]
    monkeypatch.setattr(index_backend,'verified_identity',lambda _:dict(desc,stamp=[0]) if retired and events else desc)
    engine=object.__new__(proxy_engine.Engine)
    engine.readers={}
    engine.plans={}
    engine.thresholds={}
    engine.cap=8<<30
    engine.exe='fake'
    def plan(exe,**fields):
        events.append(fields['live_index'])
        return dict(binding=dict(source=str(path),segment_us=2_000_000,duration_us=6_000_000),
                    media=fields['live_index']['probe'])
    monkeypatch.setattr(proxy_engine,'invoke',plan)
    if retired:
        with pytest.raises(OSError,match='retired'):
            engine.source_plan(str(path))
        assert not engine.plans
    else:
        assert Path(engine.source_plan(str(path))['source'])==path
    assert len(events)==1 and events[0]['sha256']==desc['digest']
    assert events[0]['probe']['streams'][0]['start_time']=='0.001'
