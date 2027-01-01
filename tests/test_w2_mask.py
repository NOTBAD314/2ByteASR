"""Compare the ROI path to the original full-frame PIL operation, including hidden RGB."""
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image
from PySide6.QtGui import QImage

from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape, region_patch
from twobyteasr.playback.masked_picture import adjustment_result


def _image(seed, size, fmt=QImage.Format_RGBA8888):
    data = np.random.default_rng(seed).integers(0, 256, (*size[::-1], 4), np.uint8)
    return QImage(data.data, *size, size[0]*4, QImage.Format_RGBA8888).copy().convertToFormat(fmt)


def _rgba(image):
    image = image.convertToFormat(QImage.Format_RGBA8888)
    return Image.frombuffer('RGBA', (image.width(), image.height()), image.constBits(),
                            'raw', 'RGBA', image.bytesPerLine(), 1).copy()


def _reference(source, graded, masks, ms, frame_height):
    base = _rgba(source)
    picture = _rgba(graded.scaled(*base.size))
    scale = source.height()/frame_height if frame_height else 1.
    coverage = np.zeros(base.size[::-1], np.uint8)
    for mask in masks:
        if mask.active_at(ms) and mask.use == 'adjust':
            mask = replace(mask, feather=mask.feather*scale, expand=round(mask.expand*scale))
            np.maximum(coverage, mask.alpha(ms, base.size), out=coverage)
    base.paste(picture, mask=Image.fromarray(coverage))
    for mask in masks:
        if mask.active_at(ms) and mask.use in ('mosaic', 'blur'):
            mask = replace(mask, feather=mask.feather*scale, expand=round(mask.expand*scale))
            bounds, patch = region_patch(picture, mask, ms)
            if patch is not None:
                alpha = patch.getchannel('A')
                patch.putalpha(picture.crop(bounds).getchannel('A'))
                base.paste(patch, bounds[:2], alpha)
    return base


SHAPE = Shape.box('ellipse', (.12, .38, .68, .95))
RECT = Shape.box('rect', (.47, .13, .94, .78))
FAR = Shape.box('rect', (1.11, 1.24, 1.41, 1.52))
BITMAP = Shape.bitmap(np.random.default_rng(3).integers(0, 256, (31, 24), np.uint8))
A = ObjectMask('a', (Key(0, SHAPE),), 'adjust', feather=4.5, expand=1, end_ms=100)
B = ObjectMask('b', (Key(5, RECT),), 'adjust', feather=2, expand=-2, start_ms=5, end_ms=90)
MOVING = replace(B, keys=(Key(5, SHAPE), Key(70, RECT)))


@pytest.mark.parametrize('masks', [
    (A,), (A, B), (A, MOVING), (replace(A, invert=True), B),
    (replace(A, invert=True), replace(B, invert=True)),
    (replace(A, invert=True), replace(B, keys=(Key(0, FAR),), invert=True)),
    (replace(A, keys=(Key(0, FAR),)),), (replace(B, keys=(Key(0, BITMAP),), invert=True),),
    (replace(B, use='blur'),), (A, replace(B, use='mosaic', invert=True)),
    (replace(A, use='mosaic'), replace(B, use='blur'), MOVING),
])
@pytest.mark.parametrize('fmt,frame_height', [(QImage.Format_RGBA8888, None),
                                             (QImage.Format_ARGB32_Premultiplied, 181)])
def test_roi_exact_rgba_at_boundaries_with_changing_sources(masks, fmt, frame_height):
    records = [m.to_dict() for m in masks]
    size = (151, 107)
    for ms in (0, 4, 5, 32, 69, 70, 89, 90, 100, 42):
        source = _image(ms, size, fmt)
        graded = _image(ms + 10, (89, 49) if frame_height else size, fmt)
        old_a, old_b = source.copy(), graded.copy()
        expected = _reference(source, graded, masks, ms, frame_height)
        actual = adjustment_result(source, graded, records, ms, frame_height)
        np.testing.assert_array_equal(_rgba(actual), expected)
        assert source == old_a and graded == old_b


def test_absent_and_inactive_have_distinct_meanings():
    source, graded = _image(4, (27, 18)), _image(2, (27, 18))
    assert adjustment_result(source, graded, [], 120) is graded
    assert adjustment_result(source, graded, [replace(A, use='none').to_dict()], 5) is graded
    assert adjustment_result(source, graded, [A.to_dict()], 120) == source


def test_reuses_static_union_without_reusing_frames_or_old_mask(monkeypatch):
    calls = []
    original = ObjectMask.region_alpha

    def region(mask, *args, **kwargs):
        calls.append(mask.id)
        return original(mask, *args, **kwargs)

    monkeypatch.setattr(ObjectMask, 'region_alpha', region)
    monkeypatch.setattr(ObjectMask, 'alpha', lambda *_: pytest.fail('whole plane allocated'))
    source, graded = _image(4, (267, 182)), _image(2, (267, 182))
    records = [A.to_dict(), B.to_dict()]
    first = adjustment_result(source, graded, records, 15)
    assert first != adjustment_result(graded, source, records, 20)
    assert calls == ['a', 'b']
    changed = [replace(A, invert=True).to_dict(), B.to_dict()]
    assert first != adjustment_result(source, graded, changed, 20)
    assert first != adjustment_result(source, graded, records, 15, 360)
    assert first == adjustment_result(source, graded, records, 15)


def test_moving_scratch_is_private_and_cannot_overwrite_static_union():
    from twobyteasr.playback import masked_picture as module

    size = (600, 360)
    source, graded = _image(17, size), _image(23, size)
    records = [A.to_dict(), B.to_dict(), replace(MOVING, id='c', start_ms=30, end_ms=68).to_dict()]
    first = adjustment_result(source, graded, records, 15)
    adjustment_result(source, graded, records, 32)
    scratch = module._matte.scratch
    adjustment_result(source, graded, records, 33)
    assert np.shares_memory(scratch, module._matte.scratch)
    assert first == adjustment_result(source, graded, records, 74)
    assert not np.shares_memory(module._matte.value[1], scratch)


def test_inverted_union_uses_only_the_intersection_and_clips_normal_regions():
    from twobyteasr.timeline.object_masks import union_region

    source = np.array([[4, 15], [68, 191]], np.uint8)
    bounds, coverage, outside = union_region([((2, 4, 4, 6), source, 255), ((3, 5, 5, 7), source, 255),
                                              ((2, 4, 4, 6), source, 0)])
    assert bounds == (3, 5, 4, 6) and outside == 255
    np.testing.assert_array_equal(coverage, [[191]])
