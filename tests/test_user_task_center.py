import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import tracemalloc
import wave

import pytest

from twobyteasr.system.task_center import Center, Limited, Partial, Task, fingerprint, MODES
from twobyteasr.app.task_workflows import HANDLERS, workflow


def until(c, predicate, timeout=10):
    end = time.monotonic() + timeout
    while True:
        c.tick()
        if predicate():
            return
        assert time.monotonic() < end
        time.sleep(.003)


def state(c, key):
    return c.get(key)["state"]


def test_bulk(tmp_path):
    seen = []
    tracemalloc.start()
    start = time.monotonic()
    c = Center(tmp_path, {"job": lambda ctx: seen.append(ctx.task.id)}, limits=lambda: {"cpu": 4})
    c.set_mode(MODES[2])
    tasks = [Task(str(i), "job") for i in range(100)]
    c.submit(tasks)
    c.submit(tasks)
    until(c, lambda: len(seen) == 100 and not c.running, 30)
    assert len(set(seen)) == 100 and not +c.used
    assert len(c.changes(0)) == 100 and not c.changes(c.serial)
    print("100 tasks seconds, peak Python bytes", time.monotonic()-start, tracemalloc.get_traced_memory()[1])
    tracemalloc.stop()
    c.close()


def test_dag_and_fixed_answers(tmp_path):
    seen = []
    def fixed(ctx):
        seen.append(ctx.task.id)
        if ctx.task.id == "proof" and seen.count("proof") == 1:
            raise Partial("第 1 批已保留")
        ctx.target.write_text("固定答复", encoding="utf8")
    c = Center(tmp_path, {"fixed": fixed})
    edges = {"audio": [], "asr": ["audio"], "proof": ["asr"], "punct": ["proof"],
             "split": ["punct"], "translate": ["split"], "other": ["asr"],
             "asrB": [], "srtB": ["asrB"], "proxyC": [], "indexC": ["proxyC"], "exportD": []}
    c.submit(Task(k, "fixed", deps=deps, output=str(tmp_path/k)) for k, deps in edges.items())
    until(c, lambda: all(state(c, k) == "Completed" for k in ("exportD","indexC","srtB","other"))
          and state(c,"proof") == "PartiallyCompleted")
    assert "translate" not in seen
    c.command("proof","retry")
    until(c, lambda: state(c,"translate") == "Completed")
    assert len(seen) == len(edges)+1
    with pytest.raises(KeyError):
        c.submit([Task("a","fixed"), Task("b","fixed",deps=["missing"])])
    with pytest.raises(KeyError):
        c.get("a")
    c.close()


def test_cancel_project_pause(tmp_path):
    versions = {"A":"1","B":"1"}
    def worker(ctx):
        while not ctx.stop.wait(.01):
            ctx.report("识别",.2)
        ctx.report("识别")
    c = Center(tmp_path, {"j":worker}, revision=versions.get)
    c.submit(Task(k,"j",project=k,revision="1",recovery="checkpoint") for k in versions)
    c.tick()
    c.command("A","pause")
    until(c,lambda: state(c,"A")=="Paused")
    c.command("A","resume")
    c.tick()
    for k in versions:
        c.close_project(k)
        for _ in range(10):
            c.command(k,"cancel")
    until(c,lambda: not c.running)
    assert all(state(c,k)=="Cancelled" for k in versions)
    c.handlers["j"] = lambda ctx: None
    c.command("A","retry")
    until(c,lambda: state(c,"A")=="Completed")
    assert not +c.used
    c.close()


def test_revision_and_collision(tmp_path):
    versions = {"A":"1"}
    def write(ctx):
        ctx.target.write_bytes(b"ok")
        if ctx.task.id == "stale":
            versions["A"] = "2"
    c = Center(tmp_path, {"j":write}, revision=versions.get)
    out = tmp_path/"output"
    c.submit([Task("a","j",project="A",revision="1",output=str(out))])
    until(c,lambda: state(c,"a")=="Completed")
    assert c.result_for("a","A","1") == str(out)
    with pytest.raises(ValueError):
        c.result_for("a","B","1")
    c.submit([Task("b","j",output=str(out)),Task("stale","j",project="A",revision="1",output=str(tmp_path/"bad"))])
    until(c,lambda: state(c,"stale")=="Failed")
    assert state(c,"b")=="Failed" and not (tmp_path/"bad").exists()
    with pytest.raises(ValueError):
        c.result_for("a","A","1")
    c.close()


def test_resource_and_journal(tmp_path):
    class Journal:
        def known(self,keys):
            return {k:k for k in keys}
    called=[]
    def handler(ctx):
        called.append(ctx.task.id)
        if len(called)==1:
            raise Limited(1)
    limits={"gpu":0,"api":1,"cpu":1}
    c=Center(tmp_path,{"j":handler},limits=lambda:limits,journal=Journal())
    c.set_mode(MODES[3])
    c.busy=True
    c.submit([Task("safe","j",request_keys=["reuse"],needs={"gpu":1,"api":1}),
              *(Task(k,"j",request_keys=[k]) for k in ("new","out","unknown"))])
    c.tick()
    assert not c.running
    c.busy=False
    c.tick()
    assert state(c,"safe")=="WaitingForResource"
    limits["gpu"]=1
    until(c,lambda: state(c,"safe")=="Completed")
    assert called==["safe","safe"] and not +c.used
    assert all(state(c,k)=="Failed" for k in ("new","out","unknown"))
    c.close()


def test_crash_and_ownership(tmp_path):
    program = """
import os,sys
from twobyteasr.system.task_center import *
c=Center(sys.argv[1],{"j":lambda ctx:os._exit(31)})
c.submit([Task("lost","j"),Task("queued","j",deps=["lost"])])
c.tick()
"""
    assert subprocess.run([sys.executable,"-c",program,str(tmp_path)],timeout=10).returncode==31
    c=Center(tmp_path,{"j":lambda ctx:None})
    assert state(c,"lost")=="Recoverable"
    with pytest.raises(sqlite3.OperationalError):
        Center(tmp_path,{})
    c.command("lost","retry")
    until(c,lambda: state(c,"queued")=="Completed")
    c.close()
    c=Center(tmp_path,{})
    assert all(state(c,k)=="Completed" for k in ("lost","queued"))
    c.close()


def test_commit_gap(tmp_path):
    c=Center(tmp_path,{"j":None})
    temp=tmp_path/".tb-work-abc"
    temp.write_bytes(b"abc")
    out=tmp_path/"out"
    c.submit([Task("a","j",output=str(out))])
    stat=temp.stat()
    c.change("a",state="Running",temp=str(temp),digest=fingerprint(temp),file_id=f"{stat.st_dev}/{stat.st_ino}")
    c.db.commit()
    (os.rename if os.name=="nt" else os.link)(temp,out)
    c.db.close()
    c=Center(tmp_path,{})
    assert state(c,"a")=="Completed" and out.read_bytes()==b"abc" and not temp.exists()
    c.close()


def test_media(tmp_path):
    source=tmp_path/"test.wav"
    with wave.open(str(source),"wb") as w:
        w.setparams((1,2,16000,0,"NONE",""))
        w.writeframes(b"\x01\x00"*32000)
    jobs=list(workflow(source,["audio","wave"]))
    c=Center(tmp_path,HANDLERS)
    c.submit(jobs)
    until(c,lambda: not c.running)
    for j in jobs:
        assert state(c,j.id)=="Completed",c.get(j.id)["error"]
    assert json.loads(Path(jobs[-1].output).read_text())["peaks"]==[1]*20
    c.close()


def test_bad_media_changed_input_and_quota(tmp_path):
    bad = tmp_path/"bad.mp4"
    bad.write_bytes(b"corrupt")
    jobs = list(workflow(bad,["audio","thumbnail"]))
    c = Center(tmp_path,HANDLERS,limits=lambda:dict(cpu=4,disk=2,ram=2048))
    c.submit(jobs)
    c.command(jobs[1].id,"pause")
    until(c,lambda:state(c,jobs[0].id)=="Failed")
    assert "FFmpeg" in c.get(jobs[0].id)["error"]
    bad.write_bytes(b"changed")
    c.command(jobs[1].id,"resume")
    until(c,lambda:state(c,jobs[1].id)=="Failed")
    assert "素材已改变" in c.get(jobs[1].id)["error"]
    bad.rename(tmp_path/"moved")
    c.command(jobs[0].id,"retry")
    until(c,lambda:state(c,jobs[0].id)=="Failed")
    assert "FileNotFound" in c.get(jobs[0].id)["error"]
    c.submit([Task("big","audio",output=str(tmp_path/"x"),needs=dict(space=10**10))])
    c.tick()
    assert c.get("big")["stage"]=="磁盘空间不足"
    assert not list(tmp_path.glob(".tb-work-*"))
    c.close()


def test_quit_and_throttle(tmp_path):
    started=[]
    def run(ctx):
        started.append(ctx.task.id)
        while not ctx.stop.wait(.005):
            ctx.report("分段", .25)
    c=Center(tmp_path,{"j":run},workers=1)
    c.set_mode(MODES[0])
    c.submit([Task(k,"j",recovery="checkpoint") for k in ("a","b")])
    c.command("b","up")
    until(c,lambda:started==["b"])
    c.busy=True
    until(c,lambda:"前景" in c.get("b")["stage"])
    c.busy=False
    until(c,lambda:c.get("b")["stage"]=="分段")
    c.close()
    c=Center(tmp_path,{"j":lambda ctx:None})
    assert state(c,"b")=="Recoverable" and state(c,"a")=="WaitingForResource"
    assert c.mode==MODES[0]
    c.close()


def test_failure_classes_and_no_retry(tmp_path):
    def fail(ctx):
        raise {"oom":MemoryError("GPU OOM"),"network":ConnectionError("offline"),
               "denied":PermissionError("403"),"exit":SystemExit(3)}[ctx.task.id]
    c=Center(tmp_path,{"j":fail})
    names=["oom","network","denied","exit"]
    c.submit(Task(k,"j",recovery="none") for k in names)
    until(c,lambda:all(state(c,k)=="Failed" for k in names))
    for k in names:
        c.command(k,"retry")
        assert state(c,k)=="Failed" and c.get(k)["attempt"]==1
    assert not +c.used
    c.close()


def test_video(tmp_path):
    from twobyteasr.system.platform_media import ffmpeg_tool
    source = tmp_path/"sample.mp4"
    subprocess.run([ffmpeg_tool(),"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=24",
                    "-t","2","-c:v","libx264",source],check=True,timeout=10)
    jobs = list(workflow(source,["thumbnail","encode"]))
    c=Center(tmp_path,HANDLERS,limits=lambda:dict(cpu=4,disk=2,ram=2048))
    c.submit(jobs)
    until(c,lambda:not c.running)
    for j in jobs:
        assert state(c,j.id)=="Completed",c.get(j.id)["error"]
        assert Path(j.output).stat().st_size>100
    c.close()


def test_wire(tmp_path):
    from twobyteasr.system.task_protocol import dispatch
    c=Center(tmp_path,{"j":lambda ctx:None})
    def send(**req):
        return json.loads(dispatch(c,json.dumps(dict(version=1,**req)).encode()))
    task=dict(id="片段",kind="j",project="A",revision="1")
    assert send(op="submit",tasks=[task])["ids"]==["片段"]
    page=send(op="changes",after=0)
    assert page["rows"][0]["spec"]["project"]=="A"
    action=dict(op="action",action="pause",id="片段",changed=page["after"])
    assert send(**action)["state"]=="Paused"
    with pytest.raises(ValueError):
        send(**action)
    send(op="close_project",project="A")
    assert send(op="changes",after=page["after"])["rows"][0]["state"]=="Cancelled"
    with pytest.raises(ValueError):
        dispatch(c,b'{"version":2}')
    c.close()


def test_publish_race(tmp_path):
    out = tmp_path/"taken"
    def write(ctx):
        ctx.target.write_bytes(b"candidate")
        out.write_bytes(b"mine")
    c=Center(tmp_path,{"job":write})
    c.submit([Task("race","job",output=str(out))])
    until(c,lambda:state(c,"race")=="Failed")
    assert out.read_bytes()==b"mine" and not list(tmp_path.glob(".tb-work-*"))
    c.close()


def test_expand_existing_workflow(tmp_path):
    src=tmp_path/"a.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:02,000\n你好\n",encoding="utf8")
    c=Center(tmp_path,HANDLERS,limits=lambda:dict(cpu=4,disk=2,ram=2048))
    first=list(workflow(src,["quality"]))
    c.submit(first)
    until(c,lambda:state(c,first[0].id)=="Completed")
    before=Path(first[0].output).stat().st_mtime_ns
    extended=list(workflow(src,["text","quality"]))
    c.submit(extended)
    until(c,lambda:not c.running)
    assert len(c.changes(0))==2
    assert state(c,extended[0].id)=="Completed"
    assert Path(first[0].output).stat().st_mtime_ns==before
    c.close()


def test_shared_vram_lease(tmp_path,monkeypatch):
    from twobyteasr.system import vram_scheduler
    released=[]
    gpu=vram_scheduler.VramScheduler(1000,empty_cache=lambda:released.append(True))
    monkeypatch.setattr(vram_scheduler,"_default",gpu)
    def work(ctx):
        assert gpu.snapshot()["used_mb"]==800
        raise MemoryError("模拟 GPU OOM")
    c=Center(tmp_path,{"gpu":work})
    c.submit([Task("a","gpu",model="test",needs=dict(gpu=1,vram=800))])
    with gpu.lease("other",500):
        until(c,lambda:state(c,"a")=="WaitingForResource")
        assert gpu.snapshot()["used_mb"]==500
    until(c,lambda:state(c,"a")=="Failed")
    assert "OOM" in c.get("a")["error"]
    assert gpu.snapshot()["used_mb"]==0 and len(released)==2 and not +c.used
    c.close()


def test_many_short(tmp_path):
    count=0
    def done(ctx):
        nonlocal count
        count+=1
    c=Center(tmp_path,{"short":done},workers=1,limits=lambda:dict(cpu=4))
    start=time.monotonic()
    c.submit(Task(str(i),"short") for i in range(1000))
    until(c,lambda:count==1000 and not c.running,timeout=70)
    print("1000 serialized tasks seconds",time.monotonic()-start)
    assert not +c.used and len(c.changes(0))==200
    c.close()


def test_resume_waveform(tmp_path):
    from twobyteasr.app.task_workflows import waveform
    from twobyteasr.system.task_center import Context, Interrupted
    audio = tmp_path/"test.wav"
    with wave.open(str(audio),"wb") as w:
        w.setparams((1,2,16000,0,"NONE",""))
        w.writeframes(b"\x02\x00"*16000*61)
    task=Task("wave","wave",params={"audio":"extract"})
    ctx=Context(task,tmp_path/"out",{"extract":(str(audio),fingerprint(audio))})
    ctx.checkpoint=tmp_path/"checkpoint"
    report=ctx.report
    def interrupt(stage,fraction):
        if fraction>0:
            ctx.stop.set()
        report(stage,fraction)
    ctx.report=interrupt
    with pytest.raises(Interrupted):
        waveform(ctx)
    assert len(json.loads(ctx.checkpoint.read_text())["peaks"])==600
    ctx.stop.clear()
    calls=[]
    ctx.report=lambda stage,fraction:calls.append(fraction)
    waveform(ctx)
    assert calls[0]>.98 and json.loads(ctx.target.read_text())["peaks"]==[2]*610
