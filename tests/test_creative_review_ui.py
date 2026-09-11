"""A real Studio controller must not present an unreviewed authored triple."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from tests.test_studio_style_controller import _page,_finish
from tests.test_caption_creative_pipeline import authored

def test_unreviewed_pixels_hold_selection_and_application(tmp_path,monkeypatch):
    app,page=_page(tmp_path,monkeypatch)
    try:
        ledger,result=authored(tmp_path/'ledger')
        page.ai_prompt.setPlainText('Balatro 三个不同构图')
        page._ai_request_generation+=1
        controller=page._theme_drafts();controller.begin(page._ai_request_generation,'a')
        controller.design=dict(schema_version=4,brief=result.brief,concepts=result.concepts,selected_concept_id='')
        controller._concepts_ready(controller.operation,{c:'not-shown.png' for c in 'ABC'})
        assert controller.phase=='VISUAL_REVIEW'
        assert not hasattr(controller,'_concept_dialog')
        assert not controller.auto_apply and not controller.design['selected_concept_id']
        assert not page.ai_apply_button.isEnabled() and not page.ai_retry_theme_code_button.isEnabled()
    finally:_finish(page)
