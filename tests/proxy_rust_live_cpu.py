"""Run under devq light, python -I -B tests/proxy_rust_live_cpu.py NEW_OUTPUT."""
from pathlib import Path
from fractions import Fraction
import hashlib, json, os, subprocess, sys, threading
import psutil
import av
from PIL import Image, ImageDraw

EXE_SHA = "c921d140a351455b0973c3d681080b19d0d58da3e5e8ccf91b1c2cac598e94bd"
tree = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(tree))
from twobyteasr.studio import proxy_decode, proxy_engine


def guard():
    d = Path(os.environ["P4_PROXY_MANAGEMENT"])
    if any((d / name).exists() for name in ("STOP", "PAUSE", "monitor.stop", "night.stop")):
        raise SystemExit("stop")


def pixels(i):
    im = Image.new("RGB", (128, 80), "black")
    d = ImageDraw.Draw(im)
    d.text((5, 5), str(i), fill="white")
    for k in range(8):
        if (i >> k) & 1:
            d.rectangle((16*k, 32, 16*k+15, 79), fill="white")
    return im.tobytes()


def number(rgb):
    return sum((rgb[(52*128+16*k+8)*3] > 128) << k for k in range(8))


def fixture(path, times, bank=0):
    expr = str(times[-1])
    for i in reversed(range(len(times)-1)):
        expr = f"if(eq(N\\,{i})\\,{times[i]}\\,{expr})"
    subprocess.run([str(Path(os.environ["P4_PROXY_FFMPEG_BIN"])/"ffmpeg.exe"),
        "-n","-nostdin","-v","error","-threads","1","-filter_threads","1",
        "-f","rawvideo","-pix_fmt","rgb24","-s","128x80","-r","25","-i","pipe:0",
        "-vf","settb=AVTB,setpts="+expr,"-fps_mode","passthrough","-enc_time_base","1:1000000",
        "-video_track_timescale","1000000","-c:v","libx264rgb","-crf","0","-threads","1",
        "-output_ts_offset","2",str(path)], input=b"".join(pixels(i+bank) for i in range(8)),
        check=True,timeout=12)


def decoded(path):
    with av.open(str(path)) as f:
        s=f.streams.video[0]
        s.codec_context.thread_count=1
        assert s.time_base==Fraction(1,1000000)
        return {frame.pts:frame.to_ndarray(format="rgb24").tobytes() for frame in f.decode(s)}


def invoke(**job):
    guard()
    p=subprocess.run([exe],input=json.dumps(job).encode(),capture_output=True,timeout=18)
    assert not p.returncode,p.stderr
    return json.loads(p.stdout)


def run(label,times):
    guard()
    source=out/(label+".mov")
    cache=out/(label+"-cache")
    fixture(source,times)
    originals=decoded(source)
    assert list(originals)==[t+2000000 for t in times]
    for i,t in enumerate(times):
        assert originals[2000000+t]==pixels(i)
    binding=invoke(op="plan",source=str(source),mode="fast",strong=True,segment_us=0)["binding"]
    assert binding["origin_us"]==2000000
    assert binding["content_id"]==hashlib.sha256(source.read_bytes()).hexdigest()
    assert invoke(op="build",cache=str(cache),binding=binding,limit=1)["created"]==1
    end=binding["duration_us"]
    r=proxy_decode.Reader(exe,cache,binding)
    events=[]
    def log(**record):
        events.append(record)
        (out/(label+".json")).write_text(json.dumps(events,indent=2))
    bank=0
    def check(result,i):
        (w,h,stride,data),pts=result
        assert (w,h,pts)==(128,80,times[i])
        rgb=b"".join(data[y*stride:y*stride+384] for y in range(h))
        assert rgb==proxy[times[i]] and number(rgb)==i+bank
        mae=sum(abs(a-b) for a,b in zip(rgb,originals[2000000+pts]))/len(rgb)
        assert mae<6
        return round(mae,4)
    try:
        assert r.proc.poll() is None
        select=r.select
        first=select(times[2])
        assert first["kind"]=="proxy" and Path(first["audio"]).samefile(source)
        movie=Path(first["video"]).resolve()
        assert movie.is_relative_to(cache)
        meta=movie.with_suffix(".json")
        proxy=decoded(movie)
        assert list(proxy)==times
        for i in (0,5,2,2,6,1,4,0):
            t=times[i+1]-1
            row=select(t)
            assert (row["source_pts_us"],row["seek_us"],row["until_us"])==(times[i],times[i],times[i+1])
            log(op="seek",us=t,row=row,frame=i,mae=check(r.decode(t,0,end),i))
        # Withdraw only the generated publication manifest. The real Rust
        # subprocess chooses original on a miss; never fabricate a reply.
        for late in (False,True):
            check(r.decode(times[2],0,end),2)
            parked=meta.with_suffix(".parked")
            calls=[]
            def audit(t):
                if len(calls)==int(late):
                    meta.rename(parked)
                row=select(t)
                calls.append(row["kind"])
                if row["kind"]=="original":
                    assert Path(row["video"]).samefile(source)
                return row
            r.select=audit
            try:
                assert r.decode(times[3 if late else 2],0,end) is None
                assert calls==(["proxy","original"] if late else ["original"])
                retained=bool(r.frames or r.movies)
            finally:
                r.select=select
                if parked.exists():
                    parked.rename(meta)
            retries=[]
            def count(t):
                row=select(t)
                retries.append(row["kind"])
                return row
            r.select=count
            error=check(r.decode(times[2],0,end),2)
            r.select=select
            log(op="late" if late else "early",kinds=calls,retained=retained,
                retry=retries,pts=times[2],mae=error)
        # A real source modification must end this binding, not serve hot RGB.
        source.touch()
        try:
            r.decode(times[2],0,end)
        except OSError:
            log(op="source_changed",exit=r.proc.wait(timeout=4))
        else:
            raise AssertionError("retired source accepted")
    finally:
        r.close()
    # Rebind from the same bytes after the metadata change.
    binding=invoke(op="plan",source=str(source),mode="fast",strong=True,segment_us=0)["binding"]
    assert invoke(op="build",cache=str(cache),binding=binding,limit=1)["created"]==0
    # Same source path and same presentation timestamp, different content.
    # Preserve the previous generated source. Rust must issue a different ID.
    prev_id=binding["id"]
    bank=64
    source.rename(out/(label+"-retired.mov"))
    fixture(source,times,bank)
    originals=decoded(source)
    assert list(originals)==[t+2000000 for t in times]
    assert all(originals[2000000+t]==pixels(i+bank) for i,t in enumerate(times))
    binding=invoke(op="plan",source=str(source),mode="fast",strong=True,segment_us=0)["binding"]
    assert binding["id"]!=prev_id and binding["content_id"]==hashlib.sha256(source.read_bytes()).hexdigest()
    assert invoke(op="build",cache=str(cache),binding=binding,limit=1)["created"]==1
    replacement=proxy_decode.Reader(exe,cache,binding)
    try:
        current=replacement.select(times[2])
        assert current["kind"]=="proxy" and current["source_pts_us"]==times[2]
        refreshed=Path(current["video"]).resolve()
        assert refreshed!=movie and refreshed.is_relative_to(cache)
        proxy=decoded(refreshed)
        assert list(proxy)==times
        error=check(replacement.decode(times[2],0,end),2)
        log(op="new_content",old_id=prev_id,new_id=binding["id"],old_frame=2,new_frame=66,
            pts=times[2],mae=error,route=current["kind"])
    finally:
        replacement.close()
    delivered=[]
    errors=[]
    done=threading.Event()
    def deliver(*args):
        delivered.append((len(reads),*args[:3]))
        if len(reads)==2:
            done.set()
    e=proxy_engine.Engine(exe,cache,deliver,errors.append)
    e.paused=False
    reads=[]
    try:
        # Real five-field shared buffer and real decoder child. Revoke
        # version 0 after its reply and before Engine's publication check.
        reader=proxy_engine.Reader(exe,cache,binding)
        read=reader.decode
        def interrupted(*args):
            reply=read(*args)
            check(reply,2)
            reads.append(e.version)
            if len(reads)==1:
                e.control("rebuild")
            elif len(reads)>2:
                raise AssertionError("unbounded retry")
            return reply
        reader.decode=interrupted
        e.readers[str(source)]=reader
        e.request("same",str(source),times[2],0,end,True)
        assert done.wait(10),errors
        # Signal shutdown only after the current version was delivered.
        with e.cv:
            e.stop=True
            e.cv.notify_all()
    finally:
        e.close()
    assert not any(t.is_alive() for t in e.threads)
    log(op="generation",versions=reads,deliveries=[x[0] for x in delivered],errors=errors)
    print(label,[(x["op"],x.get("retained"),x.get("deliveries")) for x in events if x["op"]!="seek"],flush=True)
    return reads==[0,1] and [x[0] for x in delivered]==[2] and not errors and all(
        not x["retained"] and x["retry"]==["proxy","proxy"] for x in events if "retained" in x)


if __name__=="__main__":
    if not __debug__: raise RuntimeError('assertions required')
    p=psutil.Process()
    p.cpu_affinity([p.cpu_affinity()[-1]])
    exe=os.environ["P4_PROXY_WORKER"]
    assert hashlib.sha256(Path(exe).read_bytes()).hexdigest()==EXE_SHA
    out=Path(sys.argv[1]).resolve()
    out.mkdir(exist_ok=False)
    os.chdir(out)
    outcomes=[run("CFR",list(range(0,320000,40000))),run("VFR",[0,20000,80000,110000,180000,200000,290000,330000])]
    assert all(outcomes), "post-fallback cache or retired delivery"
