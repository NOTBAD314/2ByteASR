"""Benchmark the production queue checkpoint on a copied project (not the whole UI)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("copy", type=Path, help="Project copy under tmp, with evidence sidecars")
    parser.add_argument("--runs", type=int, choices=range(1, 6), default=3)
    args = parser.parse_args()
    source = args.copy.resolve()
    if "tmp" not in source.parts or not source.is_file():
        parser.error("A copy under tmp is required")
    with tempfile.TemporaryDirectory(dir=source.parent) as folder:
        os.environ["TWOBYTEASR_TEST_ROOT"] = folder
        from twobyteasr.test_isolation import install
        install()
        import psutil
        from PySide6.QtWidgets import QApplication
        from twobyteasr.projects.studio_project import load_project, detached_snapshot_payload
        from twobyteasr.exports.export_timeline import export_project_snapshot
        from twobyteasr.exports import studio_render_queue as queue
        from twobyteasr.exports.studio_render import RenderJob
        app = QApplication([])
        project = load_project(source, apply_annotations=False)
        data = detached_snapshot_payload(export_project_snapshot(project, check_integrity=False))
        results = []
        for index in range(args.runs):
            job = RenderJob("demo", "", "test.mp4", export_project_data=data)
            # The foreground job already serializes once for its revision in both versions.
            if hasattr(queue, "RenderSnapshot"):
                job._render_snapshot = queue.RenderSnapshot(data)
                encoded = job._render_snapshot.encoded
            else:
                encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
            digest = hashlib.sha256(encoded).hexdigest()
            store = queue.RenderQueueStore(Path(folder) / "trial.json")
            jobs = queue.StudioRenderQueue("ffmpeg", store=store)
            start = time.perf_counter()
            handle = jobs.adopt(job, threading.Event(), progress={"stage": "encode", "percent": "20"})
            elapsed_ms = (time.perf_counter() - start) * 1000
            jobs.stop()
            results.append(dict(ms=round(elapsed_ms, 3), bytes=store.path.stat().st_size,
                                peak=getattr(psutil.Process().memory_info(), "peak_wset", None)))
            if index == args.runs - 1:
                restored = store.load(recover=False)[0]
                assert restored.id == handle.id and restored.progress["percent"] == "20"
                check = json.dumps(restored.job.export_project_data, ensure_ascii=False,
                                   sort_keys=True, separators=(",", ":")).encode()
                assert hashlib.sha256(check).hexdigest() == digest
            store.path.unlink()
        print(json.dumps(dict(cues=len(data["cues"]), snapshot_bytes=len(encoded), checks=results)))


if __name__ == "__main__":
    main()
