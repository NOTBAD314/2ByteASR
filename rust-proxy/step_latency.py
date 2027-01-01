"""Separate IPC acknowledgement, pause flag and changed video PTS."""

import json
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path


def measure(path):
    pipe = r"\\.\pipe\tubai-trial-" + uuid.uuid4().hex
    with subprocess.Popen(
        [
            "mpv.exe",
            "--no-config",
            "--vo=null",
            "--ao=null",
            "--hwdec=no",
            "--idle",
            "--pause",
            "--keep-open",
            "--no-terminal",
            "--vd-lavc-threads=2",
            "--input-ipc-server=" + pipe,
        ],
        creationflags=subprocess.CREATE_NO_WINDOW
        | subprocess.BELOW_NORMAL_PRIORITY_CLASS,
    ) as p:
        timer = threading.Timer(36, p.kill)
        timer.start()
        try:
            for i in range(100):
                try:
                    f = open(pipe, "r+b", buffering=0)  # noqa: SIM115 - managed immediately after retry
                    break
                except OSError:
                    if i == 99:
                        raise
                    time.sleep(0.02)
            with f:

                def cmd(*argv):
                    f.write(
                        (json.dumps({"command": argv, "request_id": 1}) + "\n").encode()
                    )
                    while True:
                        line = json.loads(f.readline())
                        if line.get("request_id") == 1:
                            if line["error"] != "success":
                                raise RuntimeError(line)
                            return line.get("data")

                def prop(k):
                    return cmd("get_property", k)

                cmd("loadfile", str(path.resolve()))
                while json.loads(f.readline()).get("event") != "playback-restart":
                    pass

                def position():
                    return (prop("video-frame-info") or {}).get("pts", prop("time-pos"))

                print("observation", prop("video-frame-info"), flush=True)
                for direction in ("frame-step", "frame-back-step"):
                    samples = []
                    for _ in range(10):
                        old = position()
                        start = time.perf_counter()
                        cmd(direction)
                        ack = time.perf_counter()
                        paused = None
                        while time.perf_counter() - start < 2:
                            if prop("pause"):
                                paused = paused or time.perf_counter()
                                if position() != old:
                                    break
                            time.sleep(0.001)
                        else:
                            raise TimeoutError(direction)
                        samples.append(
                            [
                                (t - start) * 1000
                                for t in (ack, paused, time.perf_counter())
                            ]
                        )
                    print(
                        path.name,
                        direction,
                        "ack,pause,changed",
                        *[round(statistics.median(col), 3) for col in zip(*samples)],
                        flush=True,
                    )
        finally:
            timer.cancel()
            if p.poll() is None:
                p.kill()
            p.wait(3)


if __name__ == "__main__":
    for file in sys.argv[1:]:
        measure(Path(file))
