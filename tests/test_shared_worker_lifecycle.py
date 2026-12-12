from types import SimpleNamespace


def test_dead_spare_is_released_and_a_fresh_compiler_is_used(monkeypatch):
    from twobyteasr.rendering import ass_compile_actor as actor
    calls=[]
    dead=SimpleNamespace(is_alive=lambda:False,join=lambda timeout:calls.append('join'),close=lambda:calls.append('process'))
    conn=SimpleNamespace(close=lambda:calls.append('pipe'))
    fresh=object(),object()
    monkeypatch.setattr(actor,'_spare',(dead,conn));monkeypatch.setattr(actor,'_requested',False)
    monkeypatch.setattr(actor,'_new_compiler',lambda:fresh)
    host=SimpleNamespace(_process=None,_connection=None,_restart_count=0,_stop_process=lambda **_:None)
    actor.AssCompileActor._start_process(host)
    assert (host._process,host._connection)==fresh and calls==['pipe','join','process'] and actor._spare is None


def test_superseded_qc_discards_reply_without_cancelling_shared_process(monkeypatch):
    from twobyteasr.studio.studio_qc_worker import StudioQCWorker
    from twobyteasr.system import resident_worker
    calls=[]
    page=SimpleNamespace(_closed=False,_serial=1,discarded=0)
    class Worker:
        def call(self,name,packet,*,discard_if):
            assert not discard_if()
            page._serial=2
            assert discard_if()
            calls.append(name)
            return b'unused stale reply'
    monkeypatch.setattr(resident_worker,'shared_worker',lambda:Worker())
    StudioQCWorker._execute(page,None,{},None,None,1,0)
    assert page.discarded==1 and len(calls)==1
