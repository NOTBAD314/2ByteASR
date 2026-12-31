"""Real old -> portable -> edit -> reopen -> export test (new destinations only)."""
from pathlib import Path
import sys
import json
from time import perf_counter as clock, sleep
import hashlib


def run(source, root):
    from twobyteasr.studio.document_client import DocumentClient
    root.mkdir(parents=True, exist_ok=False)
    target = root/'migrated.2byteproj'
    log = []
    def measure(name, fn, *args, **kwargs):
        t = clock()
        result = fn(*args, **kwargs)
        log.append(dict(op=name, ms=round((clock()-t)*1000, 3)))
        if 'save' in name:
            log[-1].update(result)
        print(log[-1], flush=True)
        return result
    def state(c):
        return {k:c.request('range',kind=k,start=0,end=86400000) for k in ('video','audio','cue')}
    def blocked(c, op, **fields):
        before = c.revision
        try:
            c.edit(op=op, **fields)
        except RuntimeError:
            assert c.revision == before
            return
        raise AssertionError('expected refusal')
    with measure('legacy-open',DocumentClient,source) as c:
        original=state(c)
        measure('migration-save', c.save, target)
        cue=original['cue'][0]
        key='cue:'+cue['id']
        text=cue['text']+'字'
        measure('text',c.edit,op='text',id=key,text=text)
        measure('text-save',c.save)
        stable=state(c)
        c.edit(op='lock', id='cue:'+cue['track'],locked=True)
        blocked(c,'text',id=key,text='blocked')
        c.undo()
        assert state(c)==stable
        video=original['video'][0]
        c.edit(op='lock',id='audio:A1',locked=True)
        blocked(c,'q',id='video:'+video['id'],at=video['start']+80)
        c.undo()
        c.save()
        for op in ('q','w'):
            video=c.request('page',kind='video',limit=1)[0]
            at=video['start']+80 if op=='q' else video['end']-80
            measure(op,c.edit,op=op,id='video:'+video['id'],at=at)
            measure(op+'-save',c.save)
        final=state(c)
        c.start_save()
        c.undo()
        while c.poll_save() is None:
            sleep(.002)
        assert c.revision!=c.saved_revision
        c.redo()
        assert state(c)==final
        measure('redo-save',c.save)
    with measure('native-open',DocumentClient,target) as c:
        assert state(c)==final
        c.undo()
        c.undo()
        assert state(c)==stable
        c.undo()
        assert state(c)==original
        c.redo()
        c.redo()
        c.redo()
        assert state(c)==final
        measure('legacy-export',c.request,'legacy',path=root/'roundtrip.2byteproj')
        measure('render',c.request,'render',path=root/'render.json')
        snap=json.loads((root/'render.json').read_bytes())
        assert 'editor_branch_journal_v1' not in snap['studio_state']
        assert snap['cues'][0]['text']==text
        print(c.request('stats'))
    with DocumentClient(root/'roundtrip.2byteproj') as c:
        assert state(c)==final
    (root/'timing.json').write_text(json.dumps(log,indent=2))
    print('PASS', flush=True)


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    run(*map(Path, sys.argv[1:]))
