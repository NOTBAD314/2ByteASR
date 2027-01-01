"""Count process-owned resources after real engine destruction, in one process."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import psutil
from dxgi_usage import dxgi_usage


def run(out, media):
    out.mkdir(exist_ok=False)
    os.environ["TWOBYTEASR_TEST_ROOT"] = str(out)
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from twobyteasr.playback.native_engine import create_engine

    proc = psutil.Process()
    log = []

    def inspect(kind, seconds):
        gpu = dxgi_usage()
        children = []
        for p in proc.children(recursive=True):
            try:
                children.append([p.name(), p.pid])
            except psutil.Error:
                pass
        r = {
            "kind": kind,
            "elapsed": seconds,
            "threads": proc.num_threads(),
            "handles": proc.num_handles(),
            "rss": proc.memory_info().rss,
            "local": gpu["local"],
            "nonlocal_bytes": gpu["nonlocal"],
            "children": children,
        }
        log.append(r)
        print(kind, r["handles"], r["threads"], r["local"], children, flush=True)
        (out / "counts.json").write_text(json.dumps(log, indent=1), encoding="utf8")
        return r

    inspect("startup", 0.0)
    for i in range(7):
        engine = create_engine()
        try:
            item = {
                "path": str(media),
                "timeline_in_ms": 0,
                "timeline_out_ms": 2000,
                "source_in_ms": 0,
                "source_out_ms": 2000,
            }
            engine.load_plan(json.dumps({"duration_ms": 2000, "fps": [60, 1], "video": [item]}))
            epoch = engine.seek_ms(500.0)
            end = time.perf_counter() + 6
            while time.perf_counter() < end:
                s = engine.poll_state()
                if s["error"]:
                    raise RuntimeError(s["error"])
                if s["presented_epoch"] == epoch and s["ready"]:
                    break
                time.sleep(0.002)
            else:
                raise TimeoutError("missing presentation")
            assert engine.grab_frame()[0] == s["width"]
            engine.play()
            time.sleep(0.12)
            inspect("live-" + s["backend"], 0.0)
            for x in (1500, 0, 1050, 1250):
                engine.seek_ms(x)
        finally:
            begin = time.perf_counter()
            engine.close()
        close_time = time.perf_counter() - begin
        assert engine.poll_state()["closed"]
        del engine
        time.sleep(0.35)
        state = inspect("closed", close_time)
        assert state["children"] == []
    time.sleep(1.0)
    inspect("settled", 0.0)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
