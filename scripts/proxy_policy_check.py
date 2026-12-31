"""Offline integration with the real Media Index service and scratch-only cache."""

import os
import sys
import tempfile
import time
from pathlib import Path

from twobyteasr.studio.proxy_engine import Engine, invoke
from twobyteasr.system.resource_governor import GLOBAL_RESOURCE_GOVERNOR as governor
from twobyteasr.system.resource_governor import ResourceKind


def main():
    sys.path.insert(0, sys.argv[1])
    from bridge import Client, Media

    exe = os.environ["PROXY_EXE"]
    path = str(Path(sys.argv[2]).resolve())
    received = []
    status = []

    def wait(test):
        start = time.monotonic()
        while not test():
            assert time.monotonic() - start < 12, status
            time.sleep(0.05)

    with tempfile.TemporaryDirectory() as tmp:
        client = Client(tmp)
        engine = Engine(exe, tmp, lambda *args: received.append(args), status.append)
        try:
            media = Media(client, path)
            binding = engine.register_index(media, gop_ms=3200)
            baseline = invoke(
                exe,
                op="plan",
                source=path,
                mode="fast",
                segment_us=2000000,
                strong=True,
            )["binding"]
            assert binding == baseline and binding["content_id"] == media.id
            assert engine.thresholds[path] == 85
            engine.observe(path, 20)
            engine.observe(path, 40)
            assert not engine.eligible(path)
            engine.observe(path, 200)
            engine.observe(path, 220)
            assert engine.eligible(path)
            with governor.lease(ResourceKind.EXPORT, foreground=True):
                engine.request("latest", path, 456000, 0, 30000000, False)
                time.sleep(0.95)
                assert not engine.ready and not engine.job
            wait(lambda: received)
            assert received[0][0] == "latest" and received[0][2] <= 456000
            assert (
                invoke(exe, op="export", binding=binding)["source"] == binding["source"]
            )
            engine.control("off")
            wait(engine.released.is_set)
            engine.control("clear")
            wait(lambda: any("0 段" in line for line in status))
            assert not invoke(exe, op="list", cache=tmp)
            print(
                "PASS live index id/clock, smart admission, export priority, exact lookup, disable, clear"
            )
        finally:
            engine.close()
            client.close()


if __name__ == "__main__":
    main()
