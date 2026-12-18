import pytest
from twobyteasr.caption_design.art_medium import drawing,materials,timing
from twobyteasr.caption_design.print_score import compile_print

@pytest.mark.parametrize('mode,kind',[('pop','tube'),('voxel','cube')])
@pytest.mark.parametrize('span',[850,1150,1480])
def test_landing_and_release(mode,kind,span):
    row=drawing(dict(kind=kind),mode)
    doc=compile_print(dict(name='test',design='test'),row,materials({},mode,'过载',96,row),timing(dict(build=span),row))
    tracks=doc.motion_spec['tracks']
    def start(s):
        return min(t['start'] for t in tracks if t['selector']==s and t['phase']=='build')*span
    lead,body,follow=(('.ax-wing','.ax-actor','.mg-title') if mode=='voxel' else ('.ax-tape','.ax-main','.mg-type'))
    assert start(lead)==0
    assert 80<=start(body)<=180
    assert 39.9<=start(follow)-start(body)<=80.1
    assert any(t['phase']=='resolve' and t['ease']=='power3.in' for t in tracks)
    if mode=='voxel':
        impact=next(t['end'] for t in tracks if t['phase']=='resolve' and t['selector']=='.ax-companion' and t['to'].get('rotation')==49)
        assert impact==next(t['start'] for t in tracks if t['phase']=='resolve' and t['selector']=='.mg-main .wt-w')


def test_guidance_and_flash_rejection():
    from twobyteasr.caption_design.motion_choreography import audit, guidance
    assert '80–180' in guidance()
    t=[dict(selector=sel,phase='build',start=start,ease='power1.in',
            **{'from':{'opacity':1},'to':{'opacity':1}})
       for sel,start in [('.ax-wing',0),('.ax-actor',.12),('.mg-title',.18)]]
    with pytest.raises(ValueError,match='首拍'):
        audit(t,'voxel',1000)
