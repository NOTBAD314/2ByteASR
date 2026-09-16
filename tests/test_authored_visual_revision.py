import copy,json
from types import SimpleNamespace
import pytest
from tests.test_caption_creative_pipeline import authored,candidates
from twobyteasr.authored_visual_revision import revise_candidate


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
