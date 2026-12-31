"""A still uses two caches. Both have to agree after relink or row damage."""
from contextlib import closing
import io
import json
import os
import sqlite3

from PIL import Image
import pytest

from twobyteasr.media.animated_gif import GifFrames, prepare_gif, still_tile


def _frame(source, at=0):
    with closing(GifFrames(source)) as reader:
        return reader.frame_at(at)


@pytest.mark.parametrize("tile", [True, False])
def test_still_replaced_at_the_same_reported_time(tmp_path, tile):
    red, blue, reference = (tmp_path / f"{n}.bmp" for n in ("a", "b", "expected"))
    for path, color in ((red, "red"), (blue, "blue"), (reference, "blue")):
        Image.new("RGB", (128, 72), color).save(path)
    read = still_tile if tile else lambda p: _frame(p)[0]
    prior = read(red)
    info = red.stat()
    os.replace(blue, red)
    os.utime(red, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert (red.stat().st_size, red.stat().st_mtime_ns) == (info.st_size, info.st_mtime_ns)
    new, empty = read(red), read(reference)
    print("BGRA", tile, list(prior[2][:4]), list(new[2][:4]), list(empty[2][:4]))
    agrees = prior != empty and new == empty
    assert agrees, "new BGRA must equal the independent still"


@pytest.mark.parametrize("damage", ["replace-png", "change-clock", "missing-row", "empty-metadata"])
def test_animation_recovers_a_changed_cell_or_header(tmp_path, damage):
    source = tmp_path / "two.gif"
    Image.new("RGB", (80, 44), "red").save(source, save_all=True, duration=[120, 260],
        append_images=[Image.new("RGB", (80, 44), "blue")], loop=0)
    cache, _ = prepare_gif(source)
    before = [_frame(source, ms) for ms in (0, 119, 120, 379, 380)]
    info = cache.stat()
    with closing(sqlite3.connect(cache)) as db:
        if damage == "replace-png":
            stream = io.BytesIO()
            Image.new("RGBA", (80, 44), "green").save(stream, "PNG")
            db.execute("update frames set png=? where id=1", (stream.getvalue(),))
        elif damage == "change-clock":
            old = json.loads(db.execute("select json from metadata").fetchone()[0])
            old.update(frame_starts_ms=[0, 160], frame_durations_ms=[160, 220])
            db.execute("update metadata set json=?", (json.dumps(old),))
        elif damage == "missing-row":
            db.execute("delete from frames where id=0")
        else:
            db.execute("delete from metadata")
        db.commit()
    os.utime(cache, ns=(info.st_atime_ns, info.st_mtime_ns))
    after = [_frame(source, ms) for ms in (0, 119, 120, 379, 380)]
    assert [entry[3] for entry in before] == [0, 0, 1, 1, 0]
    print("GIF", damage, [x[3] for x in after], [list(x[0][2][:3]) for x in after])
    agrees = after == before
    assert agrees, "all frame times and bytes must recover"


def test_next_generation_uses_the_current_still_without_a_worker_restart(tmp_path):
    import time
    from twobyteasr.playback.video_decode_pipe import VideoDecodePipe
    path, change = tmp_path / "one.bmp", tmp_path / "blue.bmp"
    for file, color in ((path, "red"), (change, "blue")):
        Image.new("RGB", (128, 72), color).save(file)
    worker = VideoDecodePipe(max_size=(128, 72))
    def read(generation):
        epoch = worker.request(str(path), 0, generation, True, 1.)
        deadline = time.monotonic() + 9
        while time.monotonic() < deadline:
            frame = worker.take_frame()
            if frame is not None:
                assert frame.epoch == epoch and frame.generation == generation and frame.pts_ms == 0
                return bytes(frame.pixels)[:4], worker.snapshot()
            time.sleep(.02)
        raise AssertionError(worker.snapshot())
    try:
        first, old = read(7)
        info = path.stat()
        os.replace(change, path)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        latest, new = read(8)
        print("pipe", list(first), list(latest), old.get("opens"), new.get("opens"), flush=True)
        assert new["starts"] == old["starts"] == 1
        assert first == bytes((0, 0, 255, 255)) and latest == bytes((255, 0, 0, 255))
    finally:
        assert worker.close(timeout=3)
