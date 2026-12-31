"""The editable mask stays in source space on top of the whole recording."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPointF, QRectF, QSize

from twobyteasr.caption_style.dual_view import parameters
from twobyteasr.playback.video_compositor import layer_geometry
from twobyteasr.studio.object_mask_ui import MaskCanvas, MaskController
from twobyteasr.timeline.object_masks import ObjectMask, Shape


@pytest.mark.parametrize('width,height', [(295, 524), (608, 1080), (1080, 1920)])
@pytest.mark.parametrize('source', [(640, 360), (1920, 1080), (800, 600)])
def test_dual_view_guide_and_pointer_use_the_full_source_view(width, height, source):
    mask = ObjectMask.new(0, Shape.box('rect', (.73, .6, .98, .97)), 1000)
    effects = dict(dual_view=dict(mask=mask.id, size=[1080, 1920], version=1),
                   object_masks=[mask.to_dict()])
    layer = dict(clip_id='a', transform={'fit_mode': 'stretch'}, effects=effects,
                 source_w=source[0], source_h=source[1], source_ms=500)
    owner = SimpleNamespace(canvas=QSize(width, height), target=None)
    mapping = MaskController.mapping(owner, layer)
    local, transform = mapping
    top = parameters(effects, source, 500)['views'][0]['target']
    x, y, w, h = [p*d/s for p, d, s in zip(top, (width, height)*2, (1080, 1920)*2)]
    assert transform.mapRect(local).getRect() == pytest.approx((x, y, w, h))
    canvas = SimpleNamespace(owner=SimpleNamespace(mapping=lambda: mapping))
    for u, v in ((.1, .05), (.85, .87), (.5, .5)):
        point = QPointF(x+u*w, y+v*h)
        assert MaskCanvas.normalized(canvas, point) == pytest.approx((u, v))
    assert MaskCanvas.normalized(canvas, QPointF(width/2, height/2)) is None


def test_other_video_mask_placement_is_unchanged():
    layer = dict(clip_id='a', source_w=640, source_h=360,
                 transform={'scale_x': 1.25, 'position_x': .31, 'rotation': 5}, effects={})
    owner = SimpleNamespace(canvas=QSize(608, 1080), target=None)
    assert MaskController.mapping(owner, layer) == layer_geometry(608, 1080, layer, 640, 360)
