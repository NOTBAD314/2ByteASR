import copy
import json
import pytest
from PIL import Image
from twobyteasr.caption_design import vision_review as vr
from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
from twobyteasr.caption_design.design_task_budget import DesignTaskBudget


def setup():
    from twobyteasr.providers import llm_config as cfg
    settings={'models':{'polish_api_key':'fake','group_api_key':'fake'}}
    cfg.activate_ai_service(settings,'deepseek',unified=True)
    cfg.update_active_profile(settings,model='deepseek-v4-pro')
    settings['models'].update(ai_design_vision_mode='off',ai_design_reference_mode='auto')
    return settings


def test_separate_visual_reader():
    s=setup()
    before=copy.deepcopy(s)
    assert vr.reference_status(s)['model']=='deepseek-flash'
    assert vr.reference_status(s)['enabled'] and not vr.vision_status(s)['enabled']
    assert s==before
    s['models']['ai_design_reference_mode']='off'
    assert not vr.reference_status(s)['enabled']


def test_paste_priority_and_metadata_boundary(monkeypatch,tmp_path):
    s=setup()
    paths=[]
    for i in range(3):
        p=tmp_path/f'private{i}.png'
        im=Image.new('RGB',(480,320),'#0e1633')
        im.paste('#1961f3',(70,32,240,260))
        im.paste('#f7ad23',(240,32,286,260))
        im.save(p);paths.append(str(p))
    s['models']['ai_design_reference_images']=paths
    seen=[]
    def extract(settings,subject,images,*args,**kwargs):
        seen.append(len(images))
        assert vr.vision_status(settings)['model']=='deepseek-flash'
        return dict(observations=['test'],must_keep=['test'],avoid=[])
    monkeypatch.setattr(vr,'extract_reference',extract)
    ledger=ThemeLedger(tmp_path/'ledger','Test')
    report=dict(sources=[dict(verified=True,title='public')])
    brief=vr.prepare_brief(s,'Test',report,ledger,DesignTaskBudget(90,2),lambda:False,lambda _:None)
    assert seen==[3]
    assert 'png' not in json.dumps(brief) and 'private' not in str(brief)
    assert len(report['thumbnails'])==3 and all(t['origin']=='user' for t in report['thumbnails'])
    assert '#F7AD23' in report['thumbnails'][0]['palette']
    assert report['pixels_seen'] and brief['visual_palette']
    with pytest.raises(ValueError):vr.read_references(paths+[paths[0]])


def test_local_only_brief_can_be_resumed():
    from types import SimpleNamespace
    from twobyteasr.caption_design.caption_reference_search import prompt_evidence
    assert prompt_evidence(SimpleNamespace(value={'reference_search':{'reference_purpose':'shape'}}))['sources']==[]


def test_transient_publication_failure_only_retries_verified_targets(monkeypatch):
    from twobyteasr.caption_design import subject_facts, visual_research as research
    seen={}
    def fetch(url,timeout):
        seen[url]=seen.get(url,0)+1
        if not url.startswith(research._ARTICLES):raise ConnectionError()
        if seen[url]==1:raise TimeoutError()
        if url.startswith(subject_facts.ZH_WIKI):raise ValueError('not a public page')
        return '<p>《山海旅人》是一款像素画风的冒险游戏，画面以水墨和暖色灯笼为特点。</p>'.encode()
    monkeypatch.setattr(research,'_fetch',fetch)
    assert research.research('山海旅人风格')['confidence']=='high'
    articles={url:n for url,n in seen.items() if url.startswith(research._ARTICLES)}
    assert len(articles)==2 and set(articles.values())=={2}, 'a late page is asked once more, a missing one is not'
