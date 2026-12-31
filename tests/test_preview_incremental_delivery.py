"""Exercise the full existing edit/damage/cancel scenario with preview enabled."""
from pathlib import Path

import av

from tests import test_delta_export as delta
from twobyteasr.exports import export_preview


def test_incremental_visible_repair_and_cancel(tmp_path, monkeypatch):
    original = delta.make_job
    observers = []

    def visible(*args, **kwargs):
        job = original(*args, **kwargs)
        job.preview_callback = lambda frame: None
        return job

    class Transport:
        def __init__(self, callback, origin, *, job, **options):
            assert export_preview.preview_enabled(job)
            self.name = Path(job.output_path).stem
            self.url = str(tmp_path / f"observer-{len(observers)}.nut")
            observers.append((self.name, self.url))

        def close(self):
            pass

    monkeypatch.setattr(delta, "make_job", visible)
    monkeypatch.setattr(export_preview, "ExportPreview", Transport)
    delta.test_equivalence_and_damage(tmp_path)
    emitted = {}
    for name, url in observers:
        if Path(url).exists():
            with av.open(url) as stream:
                frames = list(stream.decode(video=0))
                assert frames and all(f.format.name == "bgra" for f in frames)
                emitted[name] = [f.pts * f.time_base for f in frames]
    print("preview", emitted)
    assert len(emitted) == 4  # cold, independent, damaged index, changed quality
    assert len({tuple(stamps) for stamps in emitted.values()}) == 1
