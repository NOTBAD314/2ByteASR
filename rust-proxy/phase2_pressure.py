"""Bounded competing CPU encode while a prepared segment is read."""

import os
import statistics
import subprocess as sp
import tempfile
import time
from pathlib import Path

import psutil

from twobyteasr.studio.proxy_engine import SEG, Reader, invoke

clock = time.perf_counter
root = Path(os.environ["PROXY_OUT"])
exe = os.environ["PROXY_EXE"]
path = os.environ["PROXY_SOURCE"]


def gpu():
    return (
        sp.check_output(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used",
                "--format=csv,noheader,nounits",
            ],
            timeout=4,
        )
        .decode()
        .strip()
    )


def read(reader):
    times = []
    for i in range(20):
        t = clock()
        assert reader.decode(122000000 + (i * 133333) % 1900000, 0, 12734000000)
        times.append((clock() - t) * 1000)
        time.sleep(0.018)
    return round(statistics.median(times), 2), round(sorted(times)[18], 2)


def main():
    import json

    b = invoke(exe, op="plan", source=path, segment_us=SEG, mode="fast")["binding"]
    r = Reader(exe, root / "realcache", b)
    try:
        assert r.decode(122000000, 0, 12734000000)
        read(r)  # warm both comparisons with the identical set
        print("baseline GPU", gpu(), "reads", read(r))
        with tempfile.TemporaryDirectory(dir=root) as cache:
            job = {
                "op": "build",
                "binding": b,
                "source_us": 3684000000,
                "limit": 1,
                "cache": cache,
            }
            with psutil.Popen(
                [exe], stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE
            ) as p:
                try:
                    p.stdin.write(json.dumps(job).encode())
                    p.stdin.close()
                    time.sleep(0.25)
                    assert p.is_running()
                    c = p.children()[0]
                    c.cpu_percent()
                    print("competing GPU", gpu(), "reads", read(r))
                    print(
                        "cpu % of one core",
                        c.cpu_percent(),
                        "ram MiB",
                        round(c.memory_info().rss / 2**20, 2),
                        "read/write MiB",
                        *[
                            round(v / 2**20, 2)
                            for v in (
                                c.io_counters().read_bytes,
                                c.io_counters().write_bytes,
                            )
                        ],
                    )
                    assert p.wait(30) == 0
                finally:
                    if p.poll() is None:
                        p.kill()
                        p.wait(3)
    finally:
        r.close()


if __name__ == "__main__":
    main()
