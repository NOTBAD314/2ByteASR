import copy
import json
from types import SimpleNamespace

import pytest
from twobyteasr.caption_design.art_medium import drawing, timing
from tests.old_drafts import materials
from twobyteasr.caption_design.atelier_direction import apply_patch
from twobyteasr.caption_design.motion_artwork import ArtSession
from twobyteasr.caption_design.design_task_budget import DesignTaskBudget


def sample():
    row=drawing(dict(kind='swash',variant=2,seed=52), 'ink')
    return dict(layers=[row],style=materials({},'ink','草木',96,row),score=timing({},row))


def test_print_layer_patch_is_atomic_and_locks_are_enforced():
    state=sample()
    original=copy.deepcopy(state)
    edits=[dict(target='L1',set={'width':1.1}),
           dict(target='lettering',set={'spacing':10}),
           dict(target='timing',set={'build':1060})]
    result=apply_patch(state,edits,[],'open')
    assert result['style']['spacing']==10
    assert result['score']['build']==1060
    assert result['layers'][0]['width']==1.1
    for target in ['lettering','timing','L1']:
        with pytest.raises(ValueError):
            apply_patch(state,edits,[target],'ink')
    with pytest.raises(ValueError):
        apply_patch(state,[dict(target='lettering',set={'accent':'#333777'})],['L1'],'ink')
    assert state==original


@pytest.mark.parametrize('target,changes',[
    ('L1',{'medium':'pop'}), ('L1',{'kind':'tube'}), ('add',{'kind':'tube'}),
    ('L1',{'width':99}),('L1',{'width':1}), ('L1',{'spread':float('nan')}),
    ('lettering',{'spacing':'url(file://test)'}), ('lettering',{'light':'not RGB'}),
    ('timing',{'ignition':True}), ('timing',{'exit':'scatter'}),
])
def test_invalid_print_patch_is_rejected(target,changes):
    with pytest.raises(ValueError):
        apply_patch(sample(),[dict(target=target,set=changes)],[],'ink')


def test_optional_medium_and_invalid_wrapped_object(tmp_path):
    data=[{'ideas':[dict(name='丙',design='原始设计示例，必须保持完整的形式。',medium='pop'),
                    dict(name='丁',design='另一种创意概念，检查字段必须合法。',medium=['x'])]},
          {'style':None},{'style':{'stress':1}}]
    def complete(*a,**kw):
        return json.dumps(data.pop(0))
    session=ArtSession(SimpleNamespace(complete=complete),'短标题','创意',tmp_path,
                       DesignTaskBudget(120,2),lambda:False,lambda *a:None)
    ideas=session.plan(1)
    assert [set(i) for i in ideas]==[{'name','design'}]*len(ideas)      # an answer that still names a medium is read without it
    assert session.ask('lettering','',lambda o:o['style'].get('stress'))==1
    assert len(session.budget.repairs)==1
