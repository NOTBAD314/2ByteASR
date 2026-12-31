import pytest
from twobyteasr.caption_design.art_medium import drawing, timing
from tests.old_drafts import materials
from twobyteasr.caption_design.print_score import compile_print


@pytest.mark.parametrize('medium,kind', [('pixel','wand'),('tide','chapeau'),('pop','tube'),('ink','edge'),('voxel','cube')])
def test_hold_keeps_physical_decorations_stationary(medium,kind):
    row=drawing(dict(kind=kind,seed=56,variant=2),medium)
    style=materials({},medium,'回声',96,row)
    doc=compile_print(dict(name='落位',design='落位'),row,style,timing({},row))
    for t in doc.motion_spec['tracks']:
        if t['phase']=='breathe' and t['selector'] in {
            '.ax-print','.ax-actor','.ax-wing','.ax-detail','.ax-companion','.ax-main','.ax-accent'}:
            assert not {'rotation','x','y','scaleX','scaleY'}.intersection(t['to'])
    if medium=='tide':
        assert '.ax-caustic' in {t['selector'] for t in doc.motion_spec['tracks']}
