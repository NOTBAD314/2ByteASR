"""Local Worker tests, no production paths. PROXY_OUT contains generated fixtures."""

import json
import os
import shutil
import subprocess as sp
import tempfile
import time
from pathlib import Path

import av
import psutil
from studio_adapter import picture, worker

exe = Path(os.environ["PROXY_EXE"])
root = Path(os.environ["PROXY_OUT"])


def check():
    with tempfile.TemporaryDirectory(dir=root) as folder:
        d = Path(folder)
        cache = str(d / "cache")

        def call(op, **kw):
            return worker(exe, op=op, cache=cache, **kw)

        def plan(p, **kwargs):
            return call(
                "plan", source=str(p), mode="fast", segment_us=2000000, **kwargs
            )["binding"]

        def fails(op, **kwargs):
            try:
                call(op, **kwargs)
            except RuntimeError as error:
                return str(error)
            raise AssertionError("should fail " + op)

        path = d / "source.mp4"
        shutil.copyfile(root / "game.mp4", path)
        b = plan(path, strong=True)
        assert "low disk" in fails("build", binding=b, reserve_bytes=2**60, limit=1)
        job = {"op": "build", "cache": cache, "binding": b, "source_us": 0, "limit": 1}
        with psutil.Popen([exe], stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as p:
            p.stdin.write(json.dumps(job).encode())
            p.stdin.close()
            for _ in range(300):
                children = p.children()
                if children:
                    break
                time.sleep(0.005)
            assert children
            p.kill()
            p.wait(4)
            _gone, alive = psutil.wait_procs(children, timeout=4)
            assert not alive and call("list") == []
        assert call("build", binding=b, limit=1)["created"] == 1
        target = path.rename(d / "relinked.mp4")
        b2 = plan(target, strong=True)
        assert b2["content_id"] == b["content_id"]
        assert call("build", binding=b2, limit=1)["created"] == 0
        assert call("preview", binding=b2, row={"source_us": 400000})["kind"] == "proxy"
        stamp = target.stat()
        with target.open("r+b") as f:
            f.seek(300000)
            k = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([k[0] ^ 1]))
        os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert target.stat().st_size == stamp.st_size
        assert (
            call("preview", binding=b2, row={"source_us": 400000})["kind"] == "original"
        )
        assert "replaced" in fails("export", binding=b2)
        print(
            "PASS disk, force-kill, descendants, resume, relink, same-time same-size mutation"
        )
        for ext in ["flv", "mkv"]:
            path = d / ("sample." + ext)
            sp.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    root / "game.mp4",
                    "-t",
                    "5",
                    "-c",
                    "copy",
                    path,
                ],
                check=True,
                timeout=12,
            )
            b = plan(path)
            call("build", binding=b, limit=2)
            with av.open(str(path)) as f:
                frames = {
                    int(v.pts * v.time_base * 1000000) - f.start_time: v.to_ndarray(
                        format="gray"
                    )
                    for v in f.decode(video=0)
                }
            for t in [1999999, 2000000, 2000001, 2700000]:
                q = call("preview", binding=b, row={"source_us": t})
                pts = max(a for a in frames if a <= t)
                assert q["source_pts_us"] == pts and Path(q["audio"]).samefile(path)
                gray = picture(q).to_ndarray(format="gray")
                assert abs(gray.astype(float) - frames[pts]).mean() < 8
            print("PASS", ext, "adjacent segments")
        broken = d / "truncated.mp4"
        with (root / "game.mp4").open("rb") as src:
            broken.write_bytes(src.read(102400))
        assert fails("plan", source=str(broken), mode="fast")
        print("PASS incomplete input")


if __name__ == "__main__":
    check()
