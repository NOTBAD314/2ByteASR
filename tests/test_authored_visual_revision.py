import copy,json
from pathlib import Path
from types import SimpleNamespace
import pytest
from tests.test_caption_creative_pipeline import authored,candidates
from twobyteasr.authored_visual_revision import revise_candidate


def test_local_revision_restores_frozen_font_without_changing_geometry():
    from twobyteasr.authored_visual_revision import preserve_typography
    before='.a{font-size:52px;font-family:"Cubic";width:800px}'
    proposed='.a{font-size:72px;font-family:"Cubic";width:400px}'
    fixed,changes=preserve_typography(before,proposed)
    assert fixed=='.a{font-size:52px;font-family:"Cubic";width:400px}'
    assert len(changes)==1 and changes[0]['proposed']=='72px'
    with pytest.raises(ValueError):preserve_typography(before,'.a{width:400px}')


def test_full_redo_changes_art_direction_preserves_peers_and_real_provenance(tmp_path,monkeypatch):
    from twobyteasr.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.provider_service import GLOBAL_PROVIDER_SERVICE
    from twobyteasr.authored_visual_revision import redesign_candidate,saved_payload
    from twobyteasr.caption_creative_pipeline import ThemeLedger
    prior,result=authored(tmp_path/'prior');prior.raw_response(json.dumps({'candidates':candidates()}),'test','test')
    fresh=copy.deepcopy(candidates()[0]);fresh['name']='全新方向';fresh['generated_source']['name']='全新作品'
    fresh['generated_source']['cueCss']+=' .new-art{color:#FFFFFF}'
    fresh['generated_source']['appearance']['fontSize']=88
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY,'selection',lambda *a,**k:SimpleNamespace(provider='test',model='test'))
    class Client:
        def complete(self,messages,**kwargs):
            assert kwargs['operation_kind']=='generate'
            return json.dumps({'candidate':fresh})
        def invocation_trace(self):return {'request_id':'new-real-request'}
    monkeypatch.setattr(GLOBAL_PROVIDER_SERVICE,'client_for_stage',lambda *a,**k:Client())
    revised=redesign_candidate(prior.root/'ledger.json','A','整体重做',{},ledger_root=tmp_path/'new',request_id='test')
    assert revised.concepts[0]['name']=='全新方向'
    assert revised.concepts[0]['authored_theme']['appearance']['fontSize']==88
    assert revised.concepts[1:]==[dict(c,ledger_path=str(tmp_path/'new/ledger.json')) for c in result.concepts[1:]]
    ledger=ThemeLedger.open(tmp_path/'new/ledger.json')
    assert json.loads(Path(ledger.value['raw_response']['path']).read_text())=={'candidate':fresh}
    assert saved_payload(ledger)['candidates'][0]==fresh
    assert ledger.value['creative_redo']['budget_kind']=='generation'


@pytest.mark.parametrize('font_change',[False,True])
def test_revision_preserves_peers_and_rejects_unrelated_font(tmp_path,monkeypatch,font_change):
    from twobyteasr.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.provider_service import GLOBAL_PROVIDER_SERVICE
    prior,result=authored(tmp_path/'prior');prior.raw_response(json.dumps({'candidates':candidates()}),'test','test')
    source=copy.deepcopy(prior.value['candidates'][0]['generated_source'])
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY,'selection',lambda *a,**k:SimpleNamespace(provider='test',model='test'))
    class Client:
        def complete(self,messages,**kwargs):
            assert kwargs['operation_kind']=='visual_feedback'
            return json.dumps({'cueCss':source['cueCss']+('.local-fix{font-size:12px}' if font_change else '.local-fix{padding:1px}')})
        def invocation_trace(self):return {}
    monkeypatch.setattr(GLOBAL_PROVIDER_SERVICE,'client_for_stage',lambda *a,**k:Client())
    invoke=lambda:revise_candidate(prior.root/'ledger.json','A','调整留白',{},ledger_root=tmp_path/'new',request_id='test')
    if font_change:
        with pytest.raises(ValueError,match='字体'):invoke()
    else:
        revised=invoke()
        assert revised.concepts[1:]==[dict(c,ledger_path=str(tmp_path/'new/ledger.json')) for c in result.concepts[1:]]
        assert revised.concepts[0]['authored_theme']['cueHtml']==source['cueHtml']
