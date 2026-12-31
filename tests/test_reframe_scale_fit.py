"""A half-pixel pan must not turn into a zoom. A real zoom must still be supported."""
from PIL import Image, ImageDraw
import numpy as np
import pytest


@pytest.mark.parametrize("scale", [1.0, 1.04, .96])
def test_zoom_evidence_uses_the_foreground_in_source_space(scale):
    from twobyteasr.media.smart_object_mask import _translation_fits_better

    tile = Image.new("L", (100, 80), 42)
    draw = ImageDraw.Draw(tile)
    draw.ellipse((13, 8, 86, 71), fill=196)
    draw.rectangle((24, 31, 36, 39), fill=25)
    draw.rectangle((62, 31, 74, 39), fill=25)
    draw.rectangle((37, 49, 63, 54), fill=95)
    before = np.full((128, 180), 42, np.float32)
    before[24:104, 40:140] = np.asarray(tile)
    alpha = np.zeros_like(before, dtype=np.uint8)
    alpha[24:104, 40:140] = 255
    after = np.full_like(before, 42)
    width = round(100 * scale)
    x = 40 + 2 + (100 - width) // 2
    after[24:104, x:x+width] = np.asarray(tile.resize((width, 80), Image.Resampling.BILINEAR))
    after = (after + np.roll(after, -1, axis=1)) * .5
    candidate = (1.04, 1.) if scale == 1 else (scale, 1.)
    prefer_pan = _translation_fits_better(before, after, alpha, (40, 24, 140, 104), (1.5, 0.), candidate)
    assert bool(prefer_pan) == (scale == 1)
