"""Controlled, synthetic Rust checkout plus slow diagnostic stream, no Qt interception."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
from time import perf_counter_ns as clock
from unittest.mock import patch

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))


def experiment(tree,worker,out,production_worker=False):
    out=out.resolve()
    if not out.is_relative_to(SCRIPTS.parents[2]/'tmp/rust7'):
        raise ValueError('use a new directory under tmp/rust7')
    out.mkdir(exist_ok=False,parents=True)
    import unified_sandbox
    unified_sandbox.TREE=tree.resolve(strict=True)
    unified_sandbox.install(out/'profile')
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1',TWOBYTE_DOCUMENT_EXE=str(worker.resolve(strict=True)))
    from verify_document_matched import fixture
    from performance_lab.recorder import Recorder,export
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.projects.unified_document import bind,release
    from twobyteasr.projects.save_ownership import own_loaded_project,bind_studio_reader
    project=SubtitleProject.from_dict(fixture('movie.mp4',50,3))
    own_loaded_project(project)
    bind_studio_reader(project)
    session=bind(project)
    owner=threading.get_ident()
    log=out/'controlled.jsonl'
    entered=threading.Event()
    stalls=[]
    calls=[]
    original=Path.open
    rec=Recorder(out/'gaps',journal=True)
    def slow(path,*a,**kw):
        if path==log:
            calls.append(threading.get_ident()==owner)
            entered.set()
            from time import sleep
            block=clock()
            sleep(1.1)
            finish=clock()
            stalls.append((finish-block)/1e6)
            rec.emit('background',block,finish,context=(trace,session.client.revision,trace))
        return original(path,*a,**kw)
    try:
        root=session.head
        target='d'*32
        session._send('studio_native',parent=root,target=target,publish_token='f'*32,
                      command=dict(op='delete',ids=['video:v1']))
        session._send('studio_checkout',parent=target,target=root)
        assert session.head==root
        session.log=log
        rec.start()
        with patch.object(Path,'open',slow):
            with rec.span('operation',session.client.revision) as trace:
                started=clock()
                request = {} if production_worker else {'_lab':trace}
                result=session._send('studio_checkout',parent=root,target=target,**request)
                ended=clock()
                assert result['head']==session.head==target
                # The normal worker has no native trace hook. Keep the lab
                # protocol strict and explicitly identify dispatch-only runs.
                if not production_worker:
                    identity,spans=result.pop('_lab')
                    assert identity==trace
                    for stage,a,b in spans:
                        assert started<=a<=b<=ended
                        rec.emit(stage,a,b,lane=2)
                rec.emit('dispatch',started,ended)
                rec.beat()
            assert entered.wait(2)
            if not calls[0]:
                from twobyteasr.diagnostics.document_receipts import drain
                assert drain(3)
        assert json.loads(log.read_text('utf8'))['revision']==session.client.revision
        data=dict(case='delete/undo/redo',controlled_wait_ms=1100,observed_wait_ms=stalls[0],log_on_caller=calls[0],
                  native_trace=not production_worker,revision=session.client.revision,core_us=result['core_us'],
                  dispatch_ms=(ended-started)/1e6,roundtrip_ms=session.last_receipt['roundtrip_ms'])
    finally:
        rec.close()
        release(project)
    export(rec.ring,out/'synthetic.zip')
    (out/'result.json').write_text(json.dumps(data),'utf8')
    print(json.dumps(data))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for name in ('tree','worker','out'):
        p.add_argument(name,type=Path)
    p.add_argument('--production-worker',action='store_true',
                   help='measure dispatch with an uninstrumented worker, without native trace spans')
    experiment(**vars(p.parse_args()))
