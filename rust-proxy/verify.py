"""Windows integration tests. Arguments: worker, document exe, bench.py game.mp4."""
import sys, json, tempfile, subprocess as sp, time, math, bisect, hashlib
from pathlib import Path
import av
import numpy as np
from studio_adapter import worker, overlay, picture, save_links
exe, doc, game = map(Path, sys.argv[1:])
def call(op, **kw):
    return worker(exe, op=op, **kw)
def fails(op, **kw):
    try:
        call(op, **kw)
    except RuntimeError as e:
        return str(e)
    raise AssertionError('unexpected success '+op)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def fixture(path, rate, vf, offset):
    sp.run(['ffmpeg','-v','error','-nostdin','-filter_threads','1','-f','lavfi','-i',
            f'testsrc2=size=320x180:duration=3.3:rate={rate}','-f','lavfi','-i','sine=f=440:d=3',
            '-itsoffset','0.36','-f','lavfi','-i','sine=f=780:d=3','-map','0:v','-map','1:a','-map','2:a',
            '-vf',vf,'-c:v','libx264','-bf','3','-g','60','-threads','2','-fps_mode','passthrough',
            '-c:a','aac','-output_ts_offset',str(offset),path], check=True,timeout=20)
def gray(f):
    return f.to_ndarray(format='gray').astype(float)
def correctness(root,rate,vf,offset):
    file=root/(rate.replace('/','-')+'.mp4')
    fixture(file,rate,vf,offset)
    before=sha(file)
    info=call('plan',source=str(file),mode='fast',segment_us=1000000)
    b=info['binding']
    cache=str(root/'small')
    opts=dict(binding=b,cache=cache)
    assert call('build',**opts,source_us=1200000,limit=1)['created']==1
    def at(t):
        return call('preview',**opts,row=dict(source_us=t))
    assert at(999999)['kind']=='original'
    assert at(1000000)['kind']=='proxy'
    call('build',**opts)
    assert call('build',**opts)['created']==0
    with av.open(str(file)) as a:
        assert len(a.streams.audio)==2
        assert a.start_time==b['origin_us']
        if offset: assert a.start_time>0
        v=a.streams.video[0]
        assert v.codec_context.has_b_frames
        frames={math.ceil(f.pts*f.time_base*1000000)-a.start_time:gray(f) for f in a.decode(v)}
        if offset:
            times=[s.start_time*s.time_base for s in a.streams.audio]
            assert times[0]<v.start_time*v.time_base<times[1]
    keys=list(frames)
    if 'select' in vf: assert set(np.diff(keys))=={20000,40000}
    tests=[999999,1000000,1000001,1999999,2000000,2000001,keys[-1],keys[2]-1,keys[2],keys[9]-1,keys[9]]
    errors=[]
    for t in tests:
        q=at(t)
        expected=keys[bisect.bisect_right(keys,t)-1]
        assert q['source_us']==t and q['source_pts_us']==expected and Path(q['audio']).samefile(file),(q,expected)
        f=picture(q)
        errors.append(float(np.mean(np.abs(frames[expected]-gray(f)))))
    assert max(errors)<10
    for ent in call('list',cache=cache):
        if not file.samefile(ent['source']): continue
        m=json.loads(Path(ent['video']).with_suffix('.json').read_bytes().split(b'\n',1)[1])
        assert [x for x in m['pts'] if x>=ent['start']]==[x for x in keys if ent['start']<=x<ent['end']]
    print(rate,len(keys),'origin',b['origin_us'],'max sampled luma MAE',round(max(errors),3))
    assert sha(file)==before and Path(call('export',binding=b)['source']).samefile(file)
    if offset:
        project=root/'demo.2byteproj'
        def clip(key,start,source):
            return dict(id=key,asset_id='m',timeline_in_ms=start,timeline_out_ms=start+800,
                        source_in_ms=source,source_out_ms=source+600,playback_rate=.75)
        project.write_text(json.dumps(dict(schema_version=1,media=dict(path=str(file)),
            media_pool=[dict(asset_id='m',canonical_source=str(file))],
            video_tracks=[dict(id='V1',clips=[clip('a',0,600),clip('b',800,1800)])],
            audio_tracks=[dict(id='A1',clips=[clip('c',0,600),clip('d',800,1800)])])))
        side=root/'demo.proxy-links.json'
        save_links(side,dict(m=b))
        times=[799,800,801,1599]
        req=''.join(json.dumps(dict(op='playback',at=t))+'\n' for t in times)
        rows=sp.run([doc,project],input=req.encode(),capture_output=True,timeout=10,check=True).stdout.splitlines()
        assert len(rows)==len(times)
        for t,line in zip(times,rows):
            plan=json.loads(line)['result']
            saved=json.dumps(plan)
            q=overlay(exe,cache,plan,dict(m=file),side)
            r=next(iter(q['requests'].values()))
            assert plan['audio'][0]['source_us']==r['source_us']==(600 if t<800 else 1800)*1000+t%800*750
            assert picture(r) and json.dumps(plan)==saved
        print('document seam / rate / audio OK')
    moved=file.with_suffix('.old')
    file.rename(moved)
    assert 'missing' in fails('export',binding=b)
    file.write_bytes(b'replaced')
    assert at(1200000)['kind']=='original' and 'replaced' in fails('export',binding=b)
    moved.replace(file)
def lifecycle(root):
    cache=str(root/'cache')
    assert call('plan',source=str(game),seek_ms=20,decode_x=3,gop_ms=5000)['decision']=='original'
    b=call('plan',source=str(game),seek_ms=603,gop_ms=5000)['binding']
    opts=dict(cache=cache,binding=b)
    job=dict(op='build',**opts,source_us=12000000,edits_us=[25000000])
    p=sp.Popen([exe],stdin=sp.PIPE,stderr=sp.PIPE,stdout=sp.PIPE)
    try:
        p.stdin.write(json.dumps(job).encode())
        p.stdin.close()
        for _ in range(200):
            if list(Path(cache).glob('*/partial-*')): break
            time.sleep(.02)
        assert 'busy' in fails('build',**opts)
        call('cancel',cache=cache)
        assert p.wait(10)!=0 and b'cancelled' in p.stderr.read()
    finally:
        if p.poll() is None: p.kill()
    start=time.perf_counter()
    res=sp.run([exe],input=json.dumps(job).encode(),capture_output=True,timeout=90,check=True)
    elapsed=time.perf_counter()-start
    assert [json.loads(s)['ready'] for s in res.stderr.splitlines()][:2]==[10000000,20000000]
    print('first ready ms',json.loads(res.stderr.splitlines()[0])['elapsed_ms'])
    items=call('list',cache=cache)
    t0=time.perf_counter()
    ts=[11900000+i*73000 for i in range(16)]
    lines=[opts]+[dict(source_us=t) for t in ts]
    proc=sp.run([exe,'--serve'],input=(''.join(json.dumps(j)+'\n' for j in lines)).encode(),
                capture_output=True,timeout=15,check=True)
    selections=[json.loads(line) for line in proc.stdout.splitlines()]
    assert [r['source_us'] for r in selections]==ts
    print('16 selections incl launch ms',round((time.perf_counter()-t0)*1000,2))
    for r in selections: assert picture(r) is not None
    print('16 selections + reopened frames ms',round((time.perf_counter()-t0)*1000,2))
    print('segments',len(items),round(elapsed,2),sum(e['bytes'] for e in items))
    start=time.perf_counter()
    assert call('build',**opts)['created']==0
    print('reuse',round(time.perf_counter()-start,3))
    dest=str(root/'moved')
    call('move',cache=cache,to=dest)
    assert not call('list',cache=cache)
    files=call('list',cache=dest)
    assert len(files)==len(items)
    stray=Path(files[0]['video']).parent/'private.mov'
    stray.write_bytes(b'unowned')
    call('trim',cache=dest,cap_bytes=0)
    assert not call('list',cache=dest) and stray.read_bytes()==b'unowned'
    whole=call('plan',source=str(game),mode='custom',profile=b['profile'],segment_us=0)['binding']
    start=time.perf_counter()
    call('build',cache=cache,binding=whole)
    item=call('list',cache=cache)[0]
    print('whole',round(time.perf_counter()-start,2),item['bytes'])
    q=dict(cache=cache,binding=whole,row=dict(source_us=11400000))
    assert call('preview',**q)['kind']=='proxy'
    video=Path(item['video'])
    assert 'outside' in fails('plan',source=str(video))
    video.write_bytes(b'corrupt')
    assert call('preview',**q)['kind']=='original'
    video.unlink()
    assert call('preview',**q)['kind']=='original'
with tempfile.TemporaryDirectory(dir=game.parent) as d:
    root=Path(d)
    for args in [('24000/1001','null',0),('60000/1001','null',0),('30000/1001','null',0),('60','null',0),
                 ('50',r"select=not(eq(mod(n\,5)\,2)),setpts=PTS+0.18/TB",2)]:
        correctness(root,*args)
    gap=root/'gap.mp4'
    fixture(gap,'30',r"setpts=PTS+gte(N\,30)*0.8/TB",0)
    b=call('plan',source=str(gap),mode='small',segment_us=0)['binding']
    opts=dict(cache=str(root/'gap-cache'),binding=b)
    assert 'discontinuous' in fails('build',**opts)
    assert call('preview',**opts,row=dict(source_us=1300000))['kind']=='original'
    print('discontinuity rejected')
    lifecycle(root)
print('PASS: timing, playback plan and cache lifecycle')
