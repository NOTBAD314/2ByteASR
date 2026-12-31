"""Exact sharing of animated caption pixels during one GPU window."""
from fractions import Fraction
from io import BytesIO

import pytest
from PIL import Image

from twobyteasr.exports import gpu_caption_tiles, gpu_effect_shader
from twobyteasr.exports.native_frame_windows import NativeRouteUnavailable
from twobyteasr.system import processes


def png(size, xy, block, color):
    image = Image.new("RGBA", size)
    x, y = xy
    image.paste(color, (x, y, x + block[0], y + block[1]))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def read_tiles(monkeypatch, frames, size, *, status=0):
    class Pipe:
        stdout = BytesIO(b"".join(frames))

        def poll(self):
            return status

        def wait(self, timeout):
            return status

    monkeypatch.setattr(processes, "popen_hidden_subprocess", lambda *args, **kwargs: Pipe())
    monkeypatch.setattr(gpu_caption_tiles, "samples", lambda *args: list(range(len(frames))))
    return gpu_caption_tiles.tiles("ffmpeg", "move.ass", "ass=move.ass", Fraction(1),
                                   Fraction(30), len(frames), *size, None)


def test_translation_shares_pixels_only_and_keeps_every_placement(monkeypatch):
    size = (12, 8)
    color = (20, 40, 60, 113)
    frames = [png(size, pos, (2, 3), color) for pos in [(0, 0), (1, 1), (1, 1)]]
    frames += [png(size, (1, 1), (2, 3), c) for c in [(21, 40, 60, 113), (21, 40, 60, 114)]]
    frames += [png(size, (1, 1), (3, 2), (21, 40, 60, 114)), png(size, (0, 0), (1, 1), (0, 0, 0, 0))]
    items = read_tiles(monkeypatch, frames, size)
    assert items[-1] is None
    assert [item[0] for item in items[:-1]] == [(0, 0)] + [(1, 1)] * 5
    for item, frame in zip(items[:-1], frames):
        image = Image.open(BytesIO(frame))
        tile = item[1]
        roi = image.crop(image.getchannel("A").getbbox())
        assert tile.shape == (roi.height, roi.width, 4)
        assert not tile.flags.writeable and tile.tobytes() == roi.tobytes()
    assert items[0][1] is items[1][1] is items[2][1]
    assert len({id(item[1]) for item in items[:-1]}) == 4
    assert read_tiles(monkeypatch, frames[:1], size)[0][1] is not items[0][1]


def test_real_pixel_budget_and_atlas_limit(monkeypatch):
    size = (1024, 1024)
    frames = [png(size, (0, 0), size, (i, 0, 0, 255)) for i in range(7)]
    with pytest.raises(NativeRouteUnavailable, match="window budget"):
        read_tiles(monkeypatch, frames, size)
    items = read_tiles(monkeypatch, [frames[0]] + frames[:6], size)
    assert len(items) == 7 and items[0][1] is items[1][1]
    atlas = gpu_effect_shader.Tiles(4)
    with pytest.raises(NativeRouteUnavailable, match="atlas"):
        for image in items[1:]:
            atlas.put(image[1])


@pytest.mark.parametrize("failure", ["bad_header", "truncated", "exit"])
def test_corrupt_repeat_still_rejects_window(monkeypatch, failure):
    size = (8, 8)
    frame = png(size, (0, 0), size, (1, 2, 3, 255))
    tail = {"bad_header": b"wrong", "truncated": frame[:-1], "exit": frame}[failure]
    with pytest.raises(NativeRouteUnavailable):
        read_tiles(monkeypatch, [frame, frame, tail], size, status=int(failure == "exit"))
