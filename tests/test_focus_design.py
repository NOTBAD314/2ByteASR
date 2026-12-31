"""Shapes, their names and the notes kept about a subject; no genre decides what may be drawn."""
from io import BytesIO
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest
from twobyteasr.caption_design import focus_design as fd


def test_history_is_shared_by_studio_and_the_concurrent_children(tmp_path):
    from twobyteasr.caption_design.silhouette_check import inspect_frame
    from twobyteasr.caption_design.vision_review import _fingerprints, _remember
    folder=tmp_path/'theme-drafts'
    folder.mkdir()
    for task in ('once','twice'):
        root=folder/task/'creative'
        assert fd.history_folder(root)==folder
        assert fd.history_folder(root/'jobs/B',True)==folder
    assert fd.theme_key('TEST - TITLE 风格')==fd.theme_key('test title风格')
    im=Image.new('RGBA',(640,360))
    ImageDraw.Draw(im).polygon([(230,191),(320,77),(410,185),(325,130)],fill='white')
    buf=BytesIO()
    im.save(buf,format='PNG')
    mask=inspect_frame(buf.getvalue(),[],'crown')['fingerprint']
    job=SimpleNamespace(context=dict(subject='科幻风格',layers=[]))
    assert _remember(folder,job,mask) and _remember(folder,job,mask)
    assert len(_fingerprints(folder))==1


def test_ink_is_bounded_and_shapes_remain_general():
    from twobyteasr.caption_design.precision_vector import free_path
    points=fd._polar_pen({'rays':[[0,0,260,22],[62,32,162,14,48,.44]]})
    d=fd._pen(points)
    assert d.count('M')==2 and free_path(d)==d
    for data in ([],[[0,25,100,5]]*8,[[0,float('nan'),100,4]],[[0,0,190,9999]]):
        with pytest.raises(ValueError):fd._polar_pen({'rays':data})
