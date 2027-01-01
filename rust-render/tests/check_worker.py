"""CPU-only black-box checks. Run with the Studio venv, WORKER and scratch parent arguments."""
import array
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import sys
import tempfile
import threading
import time

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

W, H, FPS = 160, 96, 60
ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 160
PlayResY: 96
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: D,Arial,28,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.25,0:00:00.75,D,,0,0,0,,ABC
"""


def ff(*args):
    return sp.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args], timeout=30)


def source(path, base):
    # Luma identifies the exact source frame. The right stripe tests zoom cropping.
    video = (f"nullsrc=s={W}x{H}:r={FPS}:d=2,"
             f"geq=lum='if(gt(X,135),230,{base}+3*mod(N,60))':cb=128:cr=128")
    ff("-f", "lavfi", "-i", video, "-f", "lavfi", "-i", "sine=f=400:r=48000:d=2",
       "-c:v", "libx264", "-threads", "2", "-bf", "3", "-crf", "10", "-c:a", "aac", path)


def asset(path):
    stat = path.stat()
    data = dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns)
    from snapshot import sample_id
    data["sample"] = sample_id(path)
    return data


def job(path, stress):
    video, track = [], []
    span = 37 if stress else 1000
    for i in range(501 if stress else 1):
        src = 421 if i % 2 else 20
        clip = dict(asset=0, start=i*span, end=(i+1)*span, source=src if stress else 0)
        scale = 1 if stress else 2
        video.append(dict(**clip, sx=scale, sy=scale, x=.5, y=.5))
        track.append(dict(**clip, gain_db=0, fade_in=0, fade_out=0))
    return dict(version=1, duration_ms=video[-1]["end"], width=W, height=H, fps=FPS,
                encoder="libx264", bitrate_k=900, maxrate_k=1600, ass="" if stress else ASS,
                assets=[asset(path)], video=video, audio=[track])


def render(folder, worker, name, plan, action="export"):
    out = folder / (name + ".mp4")
    request = out.with_suffix(".json")
    request.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf8")
    sentinel = b"reserved"
    if action == "existing":
        out.write_bytes(sentinel)
    before = time.monotonic()
    events, children, metrics = [], {}, {}
    with out.with_suffix(".err").open("wb") as err, out.with_suffix(".events").open("wb") as log:
        proc = sp.Popen([worker, request, out], stdin=sp.PIPE, stdout=sp.PIPE, stderr=err)
        watchdog = threading.Timer(90, proc.kill)
        watchdog.start()
        try:
            requested = None
            for raw in proc.stdout:
                elapsed = time.monotonic() - before
                log.write(f"{elapsed:.5f} ".encode() + raw)
                event = json.loads(raw)
                if event["event"] == "done":
                    metrics["staging_bytes"] = event["staging_bytes"]
                if event["event"] == "ready":
                    metrics["ready_s"] = elapsed
                if event["event"] != "progress":
                    continue
                events.append(event)
                if event["status"] == "started":
                    try:
                        children[event["pid"]] = psutil.Process(event["pid"])
                    except psutil.NoSuchProcess:
                        pass
                if event["frames"]:
                    metrics.setdefault("first_progress_s", elapsed)
                if event["stage"] == "encode" and requested is None:
                    requested = elapsed
                    if action == "cancel":
                        proc.stdin.write(b'{"command":"cancel"}\n')
                        proc.stdin.flush()
                    elif action == "race":
                        with out.open("xb") as writer:
                            writer.write(sentinel)
                    elif action == "crash":
                        proc.kill()
            code = proc.wait(timeout=10)
        finally:
            watchdog.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            proc.stdin.close()
            proc.stdout.close()
    metrics["wall_s"] = time.monotonic() - before
    metrics["max_cmd"] = max((e["command_utf16"] for e in events), default=0)
    metrics["groups"] = len({e["id"] for e in events if e["stage"] == "encode"})
    metrics["frames"] = events[-1]["frames"] if events else 0
    metrics["observed_pids"] = len(children)
    if action in ("cancel", "crash"):
        assert requested and children
        metrics["stop_s"] = metrics["wall_s"] - requested
        assert metrics["stop_s"] < 5
    deadline = time.monotonic() + 3
    # PID numbers are reused quickly while other export workers are busy.
    # Match the observed child (PID and creation time), including on crash.
    while (alive := {pid for pid, child in children.items() if child.is_running()}) and time.monotonic() < deadline:
        time.sleep(.02)
    assert not alive, alive
    failure = out.with_suffix(".err").read_text(encoding="utf8")
    print(name, code, json.dumps(metrics), failure[:350], flush=True)
    if action != "crash":
        assert not list(folder.glob(".twobyte-render-*"))
    if action == "export":
        assert code == 0 and out.is_file(), failure
        frames = [e["frames"] for e in events]
        assert sorted(frames) == frames and frames[-1] == events[-1]["total_frames"]
        assert metrics["max_cmd"] < 32768
    elif action in ("existing", "race"):
        assert code and out.read_bytes() == sentinel
    else:
        assert code and not out.exists()
        if action != "crash":
            assert {"cancel": "cancelled", "stale": "asset sample changed"}[action] in failure
    return out


def pixels(path):
    raw = ff("-i", path, "-map", "0:v:0", "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-")
    step = W * H * 3 // 2
    assert len(raw) % step == 0
    return [raw[i:i+W*H] for i in range(0, len(raw), step)]


def audio(path, ms):
    buf = array.array("h")
    buf.frombytes(ff("-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"))
    assert abs(len(buf) - ms * 48) < 1024
    return buf


def amplitude(buf, hz, ms):
    samples = buf[ms*48:(ms+50)*48]
    return math.hypot(*(sum(x*f(2*math.pi*i*hz/48000) for i,x in enumerate(samples))
                        for f in (math.sin, math.cos))) * 2 / len(samples)


def verify_stress(out, plan):
    frames = pixels(out)
    assert len(frames) == 1113
    errors = []
    for i, pix in enumerate(frames):
        clip = plan["video"][i * 1000 // (FPS*37)]
        src = i + (clip["source"] - clip["start"]) * FPS // 1000
        expected = 25 + 3 * (src % FPS)
        if abs(pix[10*W+10] - expected) > 1:
            errors.append((i, pix[10*W+10], expected))
    print("cut errors", len(errors), errors[:10])
    assert not errors
    samples = audio(out, plan["duration_ms"])
    assert all(amplitude(samples, 400, t) > 1200 for t in (0, 9000, 18400))


def main():
    parent = Path(sys.argv[2]).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="測試 [x] & ' # ", dir=parent))
    worker = shutil.copy2(sys.argv[1], folder / "worker.exe")
    print(folder, hashlib.sha256(worker.read_bytes()).hexdigest(), flush=True)
    src, alt = folder / "片 段 ' [a] & 1.mp4", folder / "new.mp4"
    source(src, 25)
    source(alt, 45)
    size = max(src.stat().st_size, alt.stat().st_size) + 8
    for path in (src, alt):
        pad = size - path.stat().st_size
        with path.open("ab") as f:
            f.write(struct.pack(">I4s", pad, b"free") + bytes(pad-8))
    bgm = folder / "音 樂.wav"
    ff("-f", "lavfi", "-i", "sine=f=800:r=44100:d=1", bgm)
    simple, stress = job(src, False), job(src, True)
    simple["assets"].append(asset(bgm))
    simple["audio"].append([dict(asset=1, start=200, end=800, source=100,
                                 gain_db=-6, fade_in=100, fade_out=100)])
    out = render(folder, worker, "簡 單", simple)
    frames = pixels(out)
    assert len(frames) == 60 and frames[0][150] < 40
    assert [i for i, p in enumerate(frames) if max(p) > 220] == list(range(15,45))
    buf = audio(out, 1000)
    levels = [round(amplitude(buf, 800, t)) for t in (50, 200, 400, 750, 900)]
    print("BGM amplitudes", levels)
    assert levels[0] < 100 and levels[4] < 100 and 100 < levels[1] < levels[2] and 100 < levels[3] < levels[2]
    assert .4 < levels[2] / amplitude(buf, 400, 400) < .6
    for action in ("existing", "race", "cancel"):
        render(folder, worker, action, stress if action == "cancel" else simple, action)
    out = render(folder, worker, "stress", stress)
    verify_stress(out, stress)
    stat = src.stat()
    alt.replace(src)
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert src.stat().st_mtime_ns == stat.st_mtime_ns and src.stat().st_size == stat.st_size
    simple2 = dict(simple, assets=[asset(src), asset(bgm)])
    assert pixels(render(folder, worker, "fresh", simple2))[0][0] > 40
    render(folder, worker, "stale", simple, "stale")
    render(folder, worker, "crash", job(src, True), "crash")
    render(folder, worker, "reopened", simple2)
    src.rename(folder / "unlocked.mp4")
    print("PASS")


if __name__ == "__main__":
    main()
