"""The caller must not wait for diagnostic I/O after an acknowledged transaction."""
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import pytest

from twobyteasr.projects.unified_document import Unified


@pytest.mark.parametrize("op",["studio_native","studio_checkout","studio_freeze","playback"])
def test_ack_not_held_by_log(tmp_path,monkeypatch,op):
    path=tmp_path/'trace.jsonl'
    stream=Path.open
    owner=threading.get_ident()
    entered=threading.Event()
    resume=threading.Event()
    writers=[]
    def slow(self,*args,**kw):
        if self==path and args and args[0]=='a':
            writers.append(threading.get_ident())
            entered.set()
            resume.wait(.35)
        return stream(self,*args,**kw)
    monkeypatch.setattr(Path,'open',slow)
    session=Unified.__new__(Unified)
    session.log=path
    session.broken=False
    session.head='root'
    session._project_ref=lambda:None
    session.client=SimpleNamespace(transport_stats={},revision=1,proc=SimpleNamespace(pid=7),
                                   request=lambda *a,**kw:dict(head='first',core_us=30))
    t=time.perf_counter()
    try:
        assert session._send(op)['core_us']==30
        elapsed=time.perf_counter()-t
        assert entered.wait(1)
        assert owner not in writers and elapsed<.25, (op,elapsed)
        session.client.revision=2
        session._send(op)
        assert session.last_receipt['core_us']==30
    finally:
        resume.set()
    from twobyteasr.diagnostics.document_receipts import drain
    assert drain(2)
    rows=[json.loads(s) for s in path.read_text('utf8').splitlines()]
    assert [x['revision'] for x in rows]==[1,2]
    assert rows[0]['elapsed_ms']<250
