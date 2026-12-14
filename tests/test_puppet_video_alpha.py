"""A bend pin must carry its own alpha from the source video into the stage margin."""
import time
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from tests.layer_parity import FILM_PAINTERS, all_painters, assert_same, clip, graph_of, paused, playing, write_movie
from tests.puppet_fakes import installed
from twobyteasr.acceptance.mp13_alpha import sample
from twobyteasr.playback import puppet_layer
from twobyteasr.puppet import engine_process, picture, store
from twobyteasr.puppet.engine_renderer import EngineRenderer


def test_bend_pin_pulls_video_cutout_past_mask(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    node = engine_process.node_binary()
    if not node:
        pytest.skip("source engine requires Node")
    root = Path(__file__).resolve().parents[1] / "puppet"
    monkeypatch.setattr(store, "library_root", lambda: tmp_path/"library")
    monkeypatch.setattr(engine_process, "start", lambda **_: engine_process.Engine._launch(node, root/"engine"/"index.ts", root))
    rgb, effects = sample()
    image = QImage(rgb.data, 480, 270, 480*3, QImage.Format_RGB888).convertToFormat(QImage.Format_ARGB32)
    movie = write_movie(tmp_path/"cutout.mkv", picture=lambda _: rgb)
    project = graph_of(movie, [clip("arm", effects)])
    with installed(EngineRenderer):
        (w, h, buf), _ = puppet_layer.frame_bytes(((480, 270, image.constBits()), {}), effects, 400)
        pixels = np.frombuffer(buf, np.uint8).reshape(h, w, 4)
        assert np.count_nonzero(pixels[:, 605:, 3] > 200) > 400
        assert not np.any(pixels[..., :2][pixels[..., 3] > 0])
        puppet_layer.layer_picture(image, effects, 400)
        until = time.monotonic()+5
        while picture.lane_state("preview") != "ready" and time.monotonic() < until:
            app.processEvents()
            time.sleep(.01)
        frames = all_painters(project, 400, FILM_PAINTERS)
        frames["masked_paused"] = paused(project, 400, masked=True)
        frames["masked_playing"] = playing(project, 400, masked=True)
        assert_same(frames)
        for name, frame in frames.items():
            assert np.count_nonzero(frame[:, 410:, 0] > 200) > 100, name
            assert not np.any(frame[..., 1:]), name


def test_binding_preserves_original_mask_keys(tmp_path, monkeypatch):
    from tests.test_puppet_make import staged
    from twobyteasr.studio import puppet_make, puppet_entry
    from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
    from PIL import Image
    monkeypatch.setattr(store, "library_root", lambda: tmp_path/"library")
    movie = write_movie(tmp_path/"masked.mkv")
    still = tmp_path/"still.png"
    Image.new("RGBA", (120, 100), "white").save(still)
    project = staged(movie, still)
    clip_in = project.video_tracks[0].clips[0]
    record = ObjectMask("arm", (Key(0, Shape.box("rect", (.2, .2, .8, .8))),), use="cutout",
                        feather=4., end_ms=1000).to_dict()
    clip_in.effects["object_masks"] = [record]
    command = puppet_make.make_command(project, clip_in.id, puppet_make.prepare((str(movie), 0), "video"))
    command.redo()
    assert puppet_entry.located(project, clip_in.id)[1].effects["object_masks"] == [record]
    command.undo()
    assert puppet_entry.located(project, clip_in.id)[1].effects["object_masks"] == [record]


def test_soft_cutout_and_chroma_are_each_applied_once(tmp_path, monkeypatch):
    from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
    monkeypatch.setattr(store, "library_root", lambda: tmp_path/"library")
    monkeypatch.setattr(picture, "puppet_picture", lambda pixels, *_args, **_kw: pixels)
    bgra = np.full((80, 80, 4), [0, 255, 110, 128], np.uint8)
    mask = ObjectMask("arm", (Key(0, Shape.bitmap(np.full((80, 80), 128, np.uint8))),), use="cutout")
    effects = dict(puppet=dict(video=True), object_masks=[mask.to_dict()],
                   chromaKey=dict(enabled=True, color="#00FF00", similarity=.15, smoothness=.2, spillSuppression=False))
    src = QImage(bgra.data, 80, 80, 320, QImage.Format_ARGB32)
    result = puppet_layer.layer_picture(src, effects, 400)
    assert 30 <= result.pixelColor(60, 60).alpha() <= 33
    assert src.pixelColor(40, 40).alpha() == 128
