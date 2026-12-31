import pytest
from twobyteasr.caption_design.art_medium import drawing, timing
from tests.old_drafts import materials
from twobyteasr.caption_design.print_score import compile_print

@pytest.mark.parametrize('medium,kind',[('voxel','cube'),('pop','bolt')])
def test_industrial_titles(medium,kind):
    row=drawing(dict(kind=kind),medium)
    style=materials(dict(titleFace='slant'),medium,'天地',96,row)
    assert style['face']=='black'
    doc=compile_print(dict(name='test',design='test'),row,style,timing({},row))
    assert doc.appearance['fontWeight']==900
    if medium=='voxel':
        assert 'ax-mass' in doc.cue_html
        tracks=doc.motion_spec['tracks']
        assert not any(t['phase']!='resolve' and t['selector'] in ('.ax-bloom','.ax-detail','.ax-accent','.ax-main') for t in tracks)
        assert all('clipPath' not in t['from'] for t in tracks)
        assert any(t['selector']=='.ax-companion' and t['phase']=='resolve' and 'rotation' in t['to'] for t in tracks)
