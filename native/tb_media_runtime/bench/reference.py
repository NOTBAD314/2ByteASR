"""Compare actual preview grabs with isolated output textures before encoding.

This pass explicitly reads back reference frames. Never derive stream timings
or zero-copy counters from it. Usage: reference.py SCENE_DIR NEW_DIR
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
SAMPLES = [0, 30, 137, 138, 180, 239, 240, 282, 303, 317, 318, 419, 420, 434, 435, 588, 599]


def main(scene, out, *, reuse=False):
    if "tmp" not in out.parts or not __debug__:
        raise SystemExit("Use an isolated directory below tmp with assertions enabled")
    out.mkdir(exist_ok=reuse, parents=True)
    os.environ.update(
        TWOBYTEASR_TEST_ROOT=str(out / "local"), TWOBYTEASR_MEDIA_RUNTIME="1", QT_QPA_PLATFORM="offscreen"
    )
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.playback.native_media_runtime import artifact_dir, compile_edl, Playback
    from twobyteasr.playback.native_plan import encode

    _app = QApplication.instance() or QApplication([])
    project = SubtitleProject.from_dict(json.loads((scene / "project.json").read_text("utf-8")))
    edl = encode(compile_edl(project))
    if reuse:
        manifest = json.loads((out / "job.json").read_text("utf-8"))
        assert manifest["edl"] == edl
    else:
        revision = hashlib.sha256((scene / "project.json").read_bytes()).hexdigest()
        manifest = dict(
            version=1,
            frames=600,
            bitrate=60_000_000,
            ffmpeg="ffmpeg",
            edl=edl,
            revision_key="sha256:" + revision,
            revision=int(revision[:16], 16),
            references=SAMPLES,
        )
        with (out / "job.json").open("x", encoding="utf-8") as fp:
            json.dump(manifest, fp, ensure_ascii=False)
        with (out / "worker.log").open("wb") as fp:
            subprocess.run(
                [artifact_dir() / "tb_media_export.exe", out / "job.json"],
                stdout=fp,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=150,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
    traces = [json.loads(line) for line in (out / "frames.jsonl").read_text("utf-8").splitlines()]
    assert len(traces) == 600 and all(t["stamp"]["frame"] == i for i, t in enumerate(traces))
    checks = []
    runtime = Playback("ffmpeg")
    try:
        runtime.load_plan(edl)
        for i in reversed(manifest["references"]):
            generation = runtime.seek_ms(i * 1000 / 60)
            stop = time.monotonic() + 12
            while time.monotonic() < stop:
                state = runtime.poll_state()
                if state["error"]:
                    raise RuntimeError(state["error"])
                if state["ready"] and state["presented_epoch"] == generation:
                    break
                time.sleep(0.005)
            assert (
                state["ready"] and state["presented_epoch"] == generation and state["presented_frame"] == i
            ), state
            w, h, bgra = runtime.grab_frame()
            assert (w, h) == (3840, 2160) and state["cpu_uploads"] == 0
            preview = np.frombuffer(bgra, np.uint8)
            export = np.fromfile(out / f"reference-{i}.bgra", np.uint8)
            assert preview.size == export.size == 3840 * 2160 * 4
            lost, batch = runtime.drain_traces()
            assert not lost and batch
            last = batch[-1]
            assert last["stamp"]["frame"] == i
            stamp = lambda t: [(x["clip"], x["pts_us"]) for x in t["stamp"]["sources"]]
            error = np.abs(preview.astype(np.int16) - export)
            check = dict(
                index=i,
                sha256=hashlib.sha256(bgra).hexdigest(),
                expected=hashlib.sha256(export.tobytes()).hexdigest(),
                different=int(np.count_nonzero(error)),
                maximum=int(error.max()),
                mean=float(error.mean()),
                source_pts_match=stamp(last) == stamp(traces[i]),
                phases_match=last["stamp"]["captions"] == traces[i]["stamp"]["captions"],
                preview=last,
                export=traces[i],
            )
            if i in (30, 303, 420):
                clean = runtime.grab_frame(video_only=True)[2]
                check["clean_grab_changed"] = clean != bgra
                assert (clean != bgra) == (i != 420)
            if 420 <= i < 435:
                assert not preview.reshape(-1, 4)[:, :3].any()
            print(i, check["different"], check["maximum"], check["source_pts_match"], flush=True)
            checks.append(check)
            (out / "comparisons.json").write_text(json.dumps(checks, ensure_ascii=False, indent=1), "utf-8")
    finally:
        runtime.close()
    assert all(c["different"] == 0 and c["source_pts_match"] and c["phases_match"] for c in checks), (
        "preview/export mismatch"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), reuse="--reuse" in sys.argv)
