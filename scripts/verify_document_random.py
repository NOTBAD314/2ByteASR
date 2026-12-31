"""Seeded Rust resident-process differential and bounded/growing history workloads."""
import argparse
from collections import Counter
import gc
import json
from pathlib import Path
import random
import sys
import tempfile
import threading
import time
import traceback
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twobyteasr.studio.document_client import DocumentClient

KINDS = ("cue","audio","video")
SEED = 24122026


def fixture(size):
    video, audio, cues = [], [], []
    for i in range(size):
        t = i*2000
        fields = dict(asset_id="src",source_in_ms=t,source_out_ms=t+1500,
                      timeline_in_ms=t,timeline_out_ms=t+1500)
        video.append(dict(id=f"v{i}",effects={},transform={},**fields))
        audio.append(dict(id=f"a{i}",linked_video_clip_id=f"v{i}",link_group_id="group",**fields))
        cues.append(dict(id=f"c{i}",start_ms=t+100,end_ms=t+1400,text=f"第{i}句測試",
                         speaker_id="S1",opaque={"unknown":[False,"🐇"]}))
    return dict(schema_version=1,project_id="seeded",studio_state={},media=dict(path="fixture.mp4"),
        media_pool=[dict(asset_id="src",canonical_source="fixture.mp4",duration_ms=size*2000)],
        speakers=[dict(id="S1"),dict(id="S2")],cues=cues,
        av_track_groups=[dict(id="group",video_track_id="V1",audio_track_id="A1",linked=True)],
        video_tracks=[dict(id="V1",clips=video,locked=False)],
        audio_tracks=[dict(id="A1",clips=audio)],unknown_root={"preserve":1234})


def view(c):
    rows = {}
    for kind in KINDS:
        for r in c.request("range", kind=kind, start=0, end=2**63-1):
            key = f"{r['kind']}:{r['id']}"
            if key in rows:
                raise AssertionError(f"duplicate row {key}")
            rows[key] = {k: r[k] for k in
                         ("track", "start", "end", "source", "text", "link", "gain", "asset")}
    return rows


def reference(base, command):
    d={k:r.copy() for k,r in base.items()}
    op=command['op']
    key=command.get("id")
    r=d.get(key)
    if op in ("q","w","ripple"):
        a,b=(command['start'],command['end']) if op=="ripple" else (
            (r['start'],command['at']) if op=="q" else (command['at'],r['end']))
        def close(t):
            return t if t<=a else max(a,t-(b-a))
        for k,row in list(d.items()):
            x,y=row['start'],row['end']
            if y<=a:
                continue
            if x>=a and y<=b:
                del d[k]
                continue
            if x<a and b<y and not k.startswith("cue:"):
                tail=row.copy()
                tail['start']=a
                tail['end']=close(y)
                tail['source']+=b-x
                if tail['link']:
                    tail['link']+=f'-r{a}-{b}'
                d[k+f'-r{a}-{b}']=tail
                row['end']=a
                continue
            if not k.startswith("cue:") and a<=x<b:
                row['source']+=b-x
            row.update(start=close(x),end=close(y))
    if op in ("move","delete","trim_start","trim_end","split"):
        ids=set(command.get('ids',[key]))
        for k,row in d.items():
            if row['link'] and 'video:'+row['link'] in ids:
                ids.add(k)
        for k in ids:
            row=d[k]
            if op=="delete":
                del d[k]
            elif op=="move":
                row['start']+=command["by"]
                row['end']+=command["by"]
                if 'target_track' in command:
                    row['track']=command['target_track']
            elif op=="trim_end":
                row['end']=command['at']
            elif op=="trim_start":
                row['source']+=command['at']-row['start']
                row['start']=command['at']
            else:
                x=command['at']
                tail=row.copy()
                tail['start']=row['end']=x
                new=command['new_id']
                if k.startswith("cue:"):
                    i=command['offset']
                    row['text'],tail['text']=row['text'][:i],row['text'][i:]
                else:
                    tail['source']+=x-row['start']
                    if row['link']:
                        tail['link']=new
                        new+='-'+k.split(':')[1]
                d[k.split(':')[0]+':'+new]=tail
    if op=='text':
        r['text']=command['text']
    if op=='gain':
        r['gain']=command['gain']
    if op=='merge':
        other=d.pop(command['other'])
        r['end']=other['end']
        r['text']+=other['text']
    return d


def latency(a):
    import math
    v=sorted(a)
    return {**{f'p{n}':round(v[math.ceil(len(v)*n/100)-1],4) for n in (50,95,99)},
            'max':round(max(v),4),'n':len(v)}


def steps(size, count, seed, growing):
    """Record random decisions explicitly so removing a step never shifts the RNG."""
    rng = random.Random(seed)
    choices=['text','split','cue_split','trim_start','trim_end','q','w','delete','batch_delete',
             'move','cross','ripple','merge','gain','lock','visibility','transform','keyframe','select']
    for i in range(1, count+1):
        n=rng.randrange(size-1)
        t=n*2000
        v,a,u=f'video:v{n}',f'audio:a{n}',f'cue:c{n}'
        op="grow" if growing else rng.choice(choices)
        cmd={
          'grow':dict(op='split',id=f'cue:tail{i-1}' if i>1 else 'cue:c0',at=100+i,new_id=f'tail{i}',offset=1),
          'text':dict(op='text',id=u,text=f'改字{i}'),
          'split':dict(op='split',id=v,at=t+500,new_id=f's{i}'),
          'cue_split':dict(op='split',id=u,at=t+700,offset=2,new_id=f's{i}'),
          'trim_start':dict(op='trim_start',id=v,at=t+100),
          'trim_end':dict(op='trim_end',id=v,at=t+1200),
          'q':dict(op='q',id=v,at=t+80),
          'w':dict(op='w',id=v,at=t+1420),
          'delete':dict(op='delete',ids=[v]),
          'batch_delete':dict(op='delete',ids=[v,f'video:v{n+1}',u]),
          'move':dict(op='move',ids=[v,u],by=25),
          'cross':dict(op='move',ids=[u],by=20,target_track='S2'),
          'ripple':dict(op='ripple',start=t+400,end=t+1100),
          'merge':dict(op='merge',id=u,other=f'cue:c{n+1}'),
          'gain':dict(op='gain',id=a,gain=-9),
          'lock':dict(op='lock',id='audio:A1',locked=True),
          'visibility':dict(op='visibility',id='video:V1',enabled=False),
          'transform':dict(op='transform',id=v,transform={'scale_x':1.25}),
          'keyframe':dict(op='keyframe',id=v,field='scale_x',source_ms=t+60,value=1.55,curve='linear'),
          'select':dict(op='select',id=u)
        }[op]
        item = dict(step=i, label=op, command=cmd)
        if op == "visibility":
            item["video"] = v
        if op == "lock":
            item["probe"] = dict(op="q", id=v, at=t+80)
        if not growing and op != "select":
            item["redo"] = rng.randrange(3) == 0
            if i % 20 == 0:
                item["branch"] = dict(op="text", id=u, text=f"branch-{i}")
        yield item


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def read_steps(path):
    with path.open(encoding="utf8") as f:
        return [json.loads(line) for line in f]


def run(root, scenario, items, deadline, *, quiet=False):
    start = time.perf_counter()
    size, count, growing = scenario["size"], scenario["count"], scenario["growing"]
    target = root / "portable.2byteproj"
    c = None
    i, cmd, stage = 0, None, "initial"
    failure = {}
    # A stalled pipe read must not defeat the budget. Track only the child
    # launched by this run, including the initial handshake and each reopen.
    worker = None

    class Client(DocumentClient):
        def request(self, *args, **kwargs):
            nonlocal worker
            worker = self.proc
            if time.perf_counter() >= deadline:
                raise TimeoutError("stress budget")
            return super().request(*args, **kwargs)

    def expire():
        proc = worker
        if proc is not None and proc.poll() is None:
            proc.kill()

    timer = threading.Timer(max(0, deadline-start), expire)
    timer.daemon = True
    timer.start()
    series=[]
    actions=Counter()
    times={}
    pauses=[]
    def gc_event(mode,info):
        if mode=='start':
            gc_event.started=time.perf_counter()
        elif hasattr(gc_event,'started'):
            pauses.append((info['generation'],1000*(time.perf_counter()-gc_event.started)))
    gc.callbacks.append(gc_event)
    def record(step):
        stat=c.request('stats')
        series.append(dict(step=step,**stat,python_rss=psutil.Process().memory_info().rss,
            worker_rss=psutil.Process(c.proc.pid).memory_info().rss,
            tracked=len(gc.get_objects()),gc_count=len(pauses),gc_max=max((t for _,t in pauses),default=0),
            bytes=target.stat().st_size,wall_s=time.perf_counter()-start))
    def call(name,fn,*args,**kwargs):
        t=time.perf_counter()
        result=fn(*args,**kwargs)
        times.setdefault(name,[]).append(1000*(time.perf_counter()-t))
        actions[name]+=1
        return result
    def check(field, expected, actual):
        if expected != actual:
            failure.update(field=field, expected=expected, actual=actual)
            raise AssertionError(field)

    def verify(expected):
        actual = view(c)
        if actual != expected:
            for key in sorted(expected.keys() | actual.keys()):
                check(key, expected.get(key), actual.get(key))
        for key, row in actual.items():
            check(key + ".interval", True, 0 <= row["start"] < row["end"])
            if row["link"]:
                video = actual.get("video:" + row["link"], {})
                for field in ("start", "end", "source", "asset"):
                    check(key + "." + field, row[field], video.get(field))

    try:
        c = Client(root / "initial.2byteproj")
        c.save(target)
        base = view(c)
        check("initial rows", 3*size, len(base))
        saved_size = target.stat().st_size
        record(0)
        strict = scenario.get("check_each", False)
        with (root / "sequence.jsonl").open("w", encoding="utf8", buffering=1) as trace, \
             (root / "steps.jsonl").open("w", encoding="utf8", buffering=1) as log:
            executed = 0
            for item in items:
                executed += 1
                i, op, cmd = item["step"], item["label"], item["command"]
                stage = op
                log.write(json.dumps(item, ensure_ascii=False) + "\n")
                trace.write(json.dumps([i,cmd], ensure_ascii=False) + "\n")
                if op == "select":
                    key = cmd["id"]
                    check(key, base[key]["text"], call(op,c.request,"get",id=key)["text"])
                    continue
                expected = reference(base,cmd)
                prev = c.revision
                try:
                    call(op,c.edit,**cmd)
                except RuntimeError as exc:
                    changed = sorted(k for k in base.keys() | expected.keys()
                                     if base.get(k) != expected.get(k))
                    if changed:
                        first = changed[0]
                        failure.update(field=first, expected=expected.get(first),
                                       actual={"error": str(exc), "before": base.get(first)})
                    raise
                check("revision", prev+1, c.revision)
                if op == "lock":
                    stage = "locked Q"
                    cmd = item["probe"]
                    try:
                        c.edit(**cmd)
                    except RuntimeError as exc:
                        check("rejection", True, "locked" in str(exc))
                        check("revision", prev+1, c.revision)
                    else:
                        check("lock", "rejected", "accepted")
                    stage = "unlock"
                    cmd = dict(op="lock", id="audio:A1", locked=False)
                    c.edit(**cmd)
                    actions["unlock"] += 1
                    c.undo()
                if op in ("transform", "keyframe", "visibility"):
                    key = cmd["id"] if op != "visibility" else item["video"]
                    video = c.request("playback", at=base[key]["start"]+60)["video"]
                    if op == "visibility":
                        check("video", [], video)
                    else:
                        check("scale_x", 1.25 if op == "transform" else 1.55,
                              video[0]["transform"]["scale_x"] if video else None)
                if strict or i%50 == 0 or i < 20 or growing and i%20 == 0:
                    verify(expected)
                if growing:
                    base = expected
                else:
                    stage = "undo"
                    call("undo",c.undo)
                    if item["redo"]:
                        if strict:
                            verify(base)
                        stage = "redo"
                        call("redo",c.redo)
                        if strict or i%100 == 0:
                            verify(expected)
                        stage = "undo redo"
                        call("undo",c.undo)
                    if strict or i%5 == 0:
                        verify(base)
                    if "branch" in item:
                        stage = "new_branch"
                        cmd = item["branch"]
                        trace.write(json.dumps([i,cmd]) + "\n")
                        call(stage,c.edit,**cmd)
                        base = reference(base,cmd)
                        if strict:
                            verify(base)
                if i%250 == 0 or i == count:
                    stage = "save"
                    call(stage,c.save)
                    if i%1000 == 0:
                        stage = "reopen"
                        c.close()
                        c = call(stage,Client,target)
                        verify(base)
                if i in (1,50,100,200,300,500,1000) or i%500 == 0:
                    record(i)
        stage = "final save"
        c.save()
        c.close()
        stage = "final reopen"
        c = call("reopen",Client,target)
        verify(base)
        record(i)
        if not quiet:
            stats = {name:latency(a) for name,a in times.items()}
            summary = dict(seed=scenario["seed"], steps=executed,
                counts=actions,stats=stats,growth=target.stat().st_size-saved_size,
                snapshots=series,pauses=pauses,distributions=times)
            write_json(root / "result.json", summary)
            print("PASS",summary["steps"],dict(actions),series[-1],flush=True)
    except Exception as exc:
        failure.update(seed=scenario["seed"], step=i, stage=stage, command=cmd,
                       error=repr(exc), traceback=traceback.format_exc())
        failure.setdefault("expected", f"{stage} succeeds")
        failure.setdefault("actual", str(exc))
        write_json(root / "first-failure.json", failure)
        raise
    finally:
        gc.callbacks.remove(gc_event)
        try:
            if c is not None:
                c.close()
        finally:
            timer.cancel()
            timer.join()


def minimize(root, scenario):
    """Bounded delta debugging over whole edits, including their undo/redo decisions."""
    deadline = time.perf_counter() + 30
    initial = (root / "initial.2byteproj").read_bytes()
    best = read_steps(root / "steps.jsonl")
    original = len(best)
    attempts = 0

    def signature(folder):
        f = read_json(folder / "first-failure.json")
        return f["step"], f["stage"], f["command"], f["error"]

    wanted = signature(root)
    def reproduces(items):
        nonlocal attempts
        attempts += 1
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            folder = Path(scratch)
            (folder / "initial.2byteproj").write_bytes(initial)
            try:
                run(folder, scenario, items, deadline, quiet=True)
            except Exception:
                if (folder / "first-failure.json").exists() and signature(folder) == wanted:
                    return True
        return False

    # The last observed failure must stay in the trace. Never count a missing
    # dependency or a different assertion as a successful reduction.
    width = max(0, len(best)-1)
    while width > 0 and attempts < 64 and time.perf_counter() < deadline:
        for start in range(0, len(best)-1, width):
            if attempts >= 64 or time.perf_counter() >= deadline:
                break
            candidate = best[:start] + best[min(start+width,len(best)-1):]
            if reproduces(candidate):
                best = candidate
                break
        else:
            width //= 2
        width = min(width, len(best)-1)
    with (root / "minimal.jsonl").open("w", encoding="utf8") as f:
        for item in best:
            f.write(json.dumps(item, ensure_ascii=False)+"\n")
    write_json(root / "reduction.json", dict(original=original, retained=len(best),
               attempts=attempts, complete=width == 0))


def trial(root, size, count, seed, growing, *, replay=None, check_each=False, shrink=True):
    root.mkdir(parents=True, exist_ok=False)
    path = root / "initial.2byteproj"
    if replay:
        scenario = read_json(replay.parent / "scenario.json")
        path.write_bytes((replay.parent / path.name).read_bytes())
        items = read_steps(replay)
    else:
        if count < 1 or size < 2:
            raise ValueError("need at least one step and two clips")
        scenario = dict(size=size, count=count, seed=seed, growing=growing)
        initial = fixture(size)
        if growing:
            initial["cues"][0]["text"] = "甲"*(count+2)
            initial["cues"][0]["end_ms"] = count+110
        path.write_text(json.dumps(initial,ensure_ascii=False),encoding="utf8")
        items = steps(size, count, seed, growing)
    if check_each:
        scenario["check_each"] = True
    write_json(root / "scenario.json", scenario)
    try:
        run(root, scenario, items, time.perf_counter()+360)
    except Exception as exc:
        if shrink and not isinstance(exc, TimeoutError) and (root / "steps.jsonl").exists():
            try:
                minimize(root, scenario)
            except Exception:
                (root / "reduction-error.txt").write_text(traceback.format_exc(), encoding="utf8")
        raise


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--count", type=int, default=10000)
    p.add_argument("--grow", action="store_true")
    p.add_argument("--replay", type=Path, help="steps.jsonl or minimal.jsonl beside scenario.json and initial.2byteproj")
    p.add_argument("--check-each", action="store_true", help="compare every edit, undo, redo and branch")
    p.add_argument("--no-shrink", action="store_true")
    opt = p.parse_args()
    trial(opt.output.absolute(), 48, opt.count, opt.seed, opt.grow,
          replay=opt.replay, check_each=opt.check_each, shrink=not opt.no_shrink)
