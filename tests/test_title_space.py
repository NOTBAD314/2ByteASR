from twobyteasr.caption_design.art_medium import drawing, timing
from tests.old_drafts import materials
from twobyteasr.caption_design.print_score import compile_print
import pytest


@pytest.mark.parametrize('mode,kind,chosen',[
    ('pixel','wand','altar'),('voxel','cube','ground'),('tide','chapeau','corner'),
    ('pop','tube','ripped'),('ink','edge','scroll')])
def test_title_is_a_spatial_actor(mode,kind,chosen):
    raw=dict(kind=kind,composition=chosen,side='right',seed=19)
    row=drawing(raw,mode)
    look=materials({},mode,'回声试片',96,row)
    d=compile_print(dict(name='test',design='test'),row,look,timing({},row))
    assert 'ax-layout-'+chosen in d.cue_html
    for param in ('width', 'spread'):
        adjusted=compile_print(dict(name='test',design='test'),dict(row,**{param:1.1}),look,timing({},row))
        assert adjusted.cue_html!=d.cue_html, param
    assert len(d.motion_spec['tracks'])<=128
    if mode in ('pixel','voxel'):
        assert 'ax-grid' in d.cue_html and '--ax-ink:' in d.cue_css
        if mode=='pixel':
            assert all(t['ease'].startswith('steps(') for t in d.motion_spec['tracks'])
        else:
            assert any(t['selector']=='.ax-actor' and t['ease']=='power1.in' for t in d.motion_spec['tracks'])
    if mode=='pop':
        assert 'ax-raster' in d.cue_html and 'ax-tape' in d.cue_html


def test_source_palette_has_minor_gilded_strokes():
    from PIL import Image
    from twobyteasr.caption_design.reference_palette import swatches
    im=Image.new('RGB',(90,90),'#123375')
    im.paste('#FFCA43',(10,5,11,11))
    assert '#FFCA43' in swatches(im)
