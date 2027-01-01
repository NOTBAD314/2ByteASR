"""Small bounded comparison. Run only in a dedicated scratch folder."""

import json
import math
import os
import statistics
import subprocess as sp
import sys
import time
from pathlib import Path

import av
import numpy as np
import psutil
from studio_adapter import worker

root = Path(os.environ["PROXY_OUT"])
real = Path(os.environ["PROXY_SOURCE"])
exe = Path(os.environ["PROXY_EXE"])
clock = time.perf_counter


def quant(values):
    return round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 3)


def ff(path, *args):
    if path.exists():
        return
    sp.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-filter_threads",
            "1",
            "-threads",
            "2",
            *map(str, args),
            "-threads",
            "2",
            str(path),
        ],
        check=True,
        timeout=75,
        creationflags=sp.CREATE_NO_WINDOW | sp.BELOW_NORMAL_PRIORITY_CLASS,
    )


def frame(f, s, t):
    tick = int((t + (f.start_time or 0)) / 1000000 / s.time_base)
    f.seek(tick, stream=s, backward=True)
    for v in f.decode(s):
        if v.pts >= tick:
            return v
    raise ValueError(t)


def seeks(path, ts):
    times = []
    with av.open(str(path)) as f:
        s = f.streams.video[0]
        s.codec_context.thread_count = 2
        for t in ts:
            start = clock()
            frame(f, s, t)
            times.append((clock() - start) * 1000)
    return [round(statistics.median(times), 3), quant(times)]


def cost():
    for h in (1080, 1440, 2160):
        source = root / f"long{h}.mp4"
        ff(
            source,
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=s={h * 16 // 9}x{h}:r=60:d=2",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-g",
            120,
            "-crf",
            18,
        )
        ts = [i * 100000 for i in (16, 4, 12, 10, 15, 3, 9, 7, 1, 18, 11, 8)]

        def refs(path, h=h, ts=ts):
            with av.open(str(path)) as f:
                s = f.streams.video[0]
                s.codec_context.thread_count = 2
                return [
                    frame(f, s, t)
                    .to_ndarray(width=h * 16 // 9, height=h, format="gray")
                    .astype("f")
                    for t in ts[:3]
                ]

        ref = refs(source)
        for label, height, codec in [
            ("original", h, []),
            ("short", 540, ["libx264", "-preset", "veryfast", "-g", 12, "-crf", 24]),
            ("intra", 540, ["libx264", "-preset", "veryfast", "-g", 1, "-crf", 24]),
            ("short", 900, ["libx264", "-preset", "veryfast", "-g", 12, "-crf", 24]),
            ("prores", 540, ["prores_ks", "-profile:v", 0, "-pix_fmt", "yuv422p10le"]),
        ]:
            p = source
            t = clock()
            if codec:
                p = root / f"{h}-{label}{height}.mov"
                ff(
                    p,
                    "-i",
                    source,
                    "-vf",
                    f"scale=-2:{height}:flags=bicubic",
                    "-an",
                    "-c:v",
                    *codec,
                )
            elapsed = round(clock() - t, 3)
            mae = np.mean([np.mean((x - y) ** 2) for x, y in zip(refs(p), ref)])
            print(
                json.dumps(
                    {
                        "h": h,
                        "profile": label,
                        "size": height,
                        "GBh": round(p.stat().st_size * 1800 / 1e9, 3),
                        "first_s": elapsed,
                        "seek_ms": seeks(p, ts),
                        "psnr": round(10 * math.log10(65025 / mae), 2) if mae else None,
                    }
                ),
                flush=True,
            )


def long():
    cache = str(root / "realcache")
    start = clock()
    b = worker(exe, op="plan", source=str(real), mode="fast", segment_us=2000000)[
        "binding"
    ]
    opts = {"binding": b, "cache": cache}
    ts = [122, 1572, 3684, 5736, 6448, 9032, 11462, 12556]
    shots = []
    for i, sec in enumerate(ts):
        t = start if not i else clock()
        j = dict(op="build", source_us=sec * 1000000, **opts, limit=1)
        p = psutil.Popen([exe], stdin=sp.PIPE, stderr=sp.PIPE, stdout=sp.PIPE)
        p.stdin.write(json.dumps(j).encode())
        p.stdin.close()
        samples = []
        try:
            while p.poll() is None:
                if clock() - t > 25:
                    raise TimeoutError
                try:
                    ch = p.children()
                    if ch:
                        c = ch[0]
                        io = c.io_counters()
                        cpu = c.cpu_times()
                        samples.append(
                            [
                                cpu.user + cpu.system,
                                c.memory_info().rss / 2**20,
                                io.read_bytes / 2**20,
                                io.write_bytes / 2**20,
                            ]
                        )
                except psutil.Error:
                    pass
                time.sleep(0.04)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(3)
        print(
            "build",
            sec,
            round(clock() - t, 3),
            p.stdout.read(),
            p.stderr.read()[-250:],
            np.round(np.max(samples, axis=0), 2) if samples else [],
            flush=True,
        )
        assert p.returncode == 0
        shots.extend([sec * 1000000 + u for u in (377000, 1299000)])
    print("real seek p50/p95", seeks(real, shots), flush=True)
    with sp.Popen([exe, "--serve"], stdin=sp.PIPE, stdout=sp.PIPE) as p:
        p.stdin.write((json.dumps(opts) + "\n").encode())
        samples = []
        for t in shots:
            start = clock()
            p.stdin.write((json.dumps({"source_us": t}) + "\n").encode())
            p.stdin.flush()
            r = json.loads(p.stdout.readline())
            assert r["kind"] == "proxy"
            with av.open(r["video"]) as f:
                s = f.streams.video[0]
                s.codec_context.thread_count = 2
                v = frame(f, s, r["seek_us"])
                assert round(v.pts * v.time_base * 1e6) == r["seek_us"]
                v.to_ndarray(format="rgb24")
            samples.append((clock() - start) * 1000)
        print(
            "real proxy p50/p95", statistics.median(samples), quant(samples), flush=True
        )


if __name__ == "__main__":
    if sys.argv[1] == "cost":
        cost()
    elif sys.argv[1] == "long":
        long()
    else:
        ff(
            root / "game.mp4",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=960x540:r=60:d=30",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=d=30:r=48000",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-g",
            12,
            "-c:a",
            "aac",
        )
