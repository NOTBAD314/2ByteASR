import json
import copy

from PIL import Image
import pytest
from twobyteasr.caption_design import vision_review as vr


def settings(service='deepseek', model='deepseek-flash'):
    from twobyteasr.providers import llm_config as cfg
    s={'models':{'polish_api_key':'test-credential','group_api_key':'test-credential'}}
    cfg.activate_ai_service(s,service,unified=True)
    cfg.update_active_profile(s,model=model)
    return s


def test_vision_default_and_explicit_veto(monkeypatch):
    s=settings()
    assert vr.vision_status(s)['enabled']
    s['models']['ai_design_vision_mode']='off'
    assert not vr.vision_status(s)['enabled']
    pure=settings(model='deepseek-v4-pro')
    assert not vr.vision_status(pure)['enabled']
    assert '仅启用结构与像素检查' in vr.vision_status(pure)['message']


def test_secondary_service_cannot_reuse_primary_key(monkeypatch):
    from twobyteasr.providers import llm_config as cfg
    monkeypatch.setattr(cfg,'read_scoped_api_key',lambda *_:('',''))
    s=settings()
    s['models'].update(ai_design_vision_service='openai',ai_design_vision_model='gpt-4.1-mini')
    original=copy.deepcopy(s)
    assert not vr.vision_status(s)['available'] and s==original


def test_reference_limit_and_scrub(tmp_path):
    src=tmp_path/'private-name.png'
    from PIL.PngImagePlugin import PngInfo
    info=PngInfo()
    info.add_text('comment','sensitive-EXIF')
    Image.new('RGB',(1240,1024),'green').save(src,pnginfo=info)
    cards=vr.read_references([str(src)])
    assert max(cards[0].size)<=1024 and not cards[0].info
    with pytest.raises(ValueError):vr.read_references([str(src)]*3)
    src.write_bytes(b'damaged')
    with pytest.raises(ValueError):vr.read_references([str(src)])


def test_no_unverified_visual_verdict():
    good=dict(code='42461',evidence=['左页绘制过程有暗色双弧','右侧字形边缘能辨认'],verdict='pass',
              scores=dict(subject=88,originality=84,type=86,light=82,motion=90),issues=[],changes=[])
    assert vr.judge(good,'42461')['accepted']
    with pytest.raises(ValueError):vr.judge(good,'92382')
    assert not vr.judge(dict(good,scores=dict(good['scores'],subject=53)),'42461')['accepted']
    assert not vr.judge(dict(good,issues=['与主题冲突']),'42461')['accepted']


def test_color_blind_duplicate_motif():
    first=[dict(kind=k,ink='light',fill='deep') for k in ('fin','gem','dial','arc','ticks')]
    second=[dict(r,ink='energy') for r in first]
    assert vr.similarity(vr.signature(first),vr.signature(second))>.9
    assert vr.similarity(vr.signature(first),vr.signature([dict(kind='branch')]))<.35


def test_best_reviewed_round_kept_when_later_draft_regresses(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from twobyteasr.caption_design import motion_artwork
    from twobyteasr.caption_design.design_task_budget import DesignTaskBudget
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    from tests.test_precision_score import scene
    docs=[scene('bridge'),scene('crown'),scene('halo')]
    ledger=ThemeLedger(tmp_path/'test','test')
    job=SimpleNamespace(context={'subject':'test','layers':[dict(kind='branch')]},
                        budget=DesignTaskBudget(210,2),cancel=lambda:False)
    seen=[]
    def inspect(settings,job,doc,*args):
        seen.append(doc.id)
        return dict(score=[58,76,71][len(seen)-1],scores={'subject':78},accepted=False,
                    changes=['加大内外层明暗差'],issues=['字轮廓混在装饰中'],evidence=['1','2'])
    monkeypatch.setattr(vr,'_critique',inspect)
    monkeypatch.setattr(motion_artwork,'revise_scene',lambda *a:docs[len(seen)])
    best=vr.choose_round(job,docs[0],{},settings(),ledger,tmp_path,lambda _:None)
    assert best is docs[1] and len(job.budget.repairs)==2
    assert ledger.value['vision_result']['selected_round']==2
    assert not ledger.value['vision_result']['accepted']


def test_unverified_does_not_retry_or_pass(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.caption_design.design_task_budget import DesignTaskBudget
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    from tests.test_precision_score import scene
    doc=scene()
    ledger=ThemeLedger(tmp_path/'test','test')
    job=SimpleNamespace(context={'subject':'test'},budget=DesignTaskBudget(210),cancel=lambda:False)
    def bad(*args):raise ValueError('invalid board')
    monkeypatch.setattr(vr,'_critique',bad)
    assert vr.choose_round(job,doc,{},settings(),ledger,tmp_path,lambda _:None) is doc
    result=ledger.value['vision_result']
    assert not result['accepted'] and result['status']=='unverified' and not job.budget.repairs


def test_neutral_board_has_no_media_and_unique_challenge():
    frames=[Image.new('RGBA',(640,360),(255,20,80,0)) for _ in range(3)]
    for i,frame in enumerate(frames):
        frame.putpixel((70+i,80),(255,0,0,255))
    b,code=vr.board_from_frames(frames)
    assert len(code)==5 and code.isdigit()
    assert b.getpixel((0,60))==(21,24,32) and b.getpixel((0,260))==(244,243,238)
    assert b.size==(952,814)


def test_two_references_both_require_correct_pixel_codes(monkeypatch,tmp_path):
    codes=iter(('23456','34567','45678','56789'))
    monkeypatch.setattr(vr,'stamp',lambda image:(image,next(codes)))
    obj=dict(code='23456',observations=['沿着折角亮起'],must_keep=['明暗'],avoid=[])
    monkeypatch.setattr(vr,'_call',lambda *a:obj)
    imgs=[Image.new('RGB',(100,100))]*2
    with pytest.raises(ValueError):
        vr.extract_reference({},'窗格',imgs,tmp_path,None,None)
    obj['code']='45678,56789'
    assert vr.extract_reference({},'窗格',imgs,tmp_path,None,None)['must_keep']==['明暗']


def test_replacement_and_target_change_fail_before_upload(tmp_path,monkeypatch):
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    f=tmp_path/'one.png'
    Image.new('RGB',(42,53),'blue').save(f)
    s=settings()
    s['models'].update(ai_design_reference_images=[str(f)],ai_design_reference_hashes=['a'*64])
    monkeypatch.setattr(vr,'_call',lambda *a:pytest.fail('no upload'))
    ledger=ThemeLedger(tmp_path/'ledger','窗格')
    with pytest.raises(ValueError,match='变化'):
        vr.prepare_brief(s,'窗格',{},ledger,None,None,lambda _:None)
    s['models']['ai_design_vision_target']='old-endpoint'
    with pytest.raises(ValueError,match='地址'):
        vr.prepare_brief(s,'窗格',{},ledger,None,None,lambda _:None)


def test_unusable_replacement_does_not_displace_usable_round(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.caption_design import motion_artwork
    from twobyteasr.caption_design.design_task_budget import DesignTaskBudget
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    from tests.test_precision_score import scene
    job=SimpleNamespace(context={'subject':'日落','text':'暮色'},budget=DesignTaskBudget(200,1),
                        cancel=lambda:False)
    docs=[scene('halo'),scene('crown')]
    ledger=ThemeLedger(tmp_path/'abc','日落')
    def inspect(s,j,doc,*args):
        return dict(accepted=doc is docs[1],score=95 if doc is docs[1] else 66,scores={'subject':84},
                    issues=['构图单薄'],changes=['调整留白'],evidence=['a','b'])
    monkeypatch.setattr(vr,'_critique',inspect)
    monkeypatch.setattr(vr,'_can_replace',lambda *a:False)
    monkeypatch.setattr(motion_artwork,'revise_scene',lambda *a:docs[1])
    assert vr.choose_round(job,docs[0],{},settings(),ledger,tmp_path,lambda _:None) is docs[0]
    assert not ledger.value['vision_result']['rounds'][1]['technical_valid']


def test_nontechnical_filter_keeps_deliberate_hybrids():
    from twobyteasr.caption_design.visual_vocabulary import curate
    rows=[dict(kind=k) for k in ('path','dial','ticks','branch','gem')]
    score=dict(parts=[dict(i=i) for i in range(5)])
    selected,timing,dropped=curate(dict(subject='古典花丝'),rows,score)
    assert [r['kind'] for r in selected]==['path','branch']
    assert [r['i'] for r in timing['parts']]==[0,1]
    assert curate(dict(subject='机械钟表与古典花丝'),rows,score)[0]==rows


def test_grouped_text_and_local_field_transform():
    from twobyteasr.caption_design.precision_vector import vector_layers
    rows=[dict(kind='compound',x=x,y=0,r=36,clip=f'M{x-30} -20L{x+30} -20L{x+30} 20L{x-30} 20Z') for x in (-43,43)]
    rows+=[dict(kind='matrix',bits=['101 101','010 010','101 101'],pitch=7)]
    svg,_=vector_layers(rows,{'light':'#ffffff'})
    assert 'skewY(' in svg and 'translate(43 0)' in svg
    with pytest.raises(ValueError):
        vector_layers([dict(kind='matrix',bits=['bad 011'])],{'light':'#ffffff'})


def test_unknown_service_cannot_get_an_image_on_failed_probe(tmp_path,monkeypatch):
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    monkeypatch.setattr(vr,'vision_status',lambda _:dict(enabled=True,needs_probe=True))
    f=tmp_path/'private.png'
    Image.new('RGB',(23,29),'orange').save(f)
    s=settings()
    s['models'].update(ai_design_reference_images=[str(f)])
    ledger=ThemeLedger(tmp_path/'led','封面')
    calls=[]
    def reject(settings,phase,prompt,images,*args):
        calls.append(phase)
        assert images[0].size!=(23,29)
        return {'code':'wrong'}
    monkeypatch.setattr(vr,'_call',reject)
    with pytest.raises(ValueError,match='未发送参考图'):
        vr.prepare_brief(s,'封面',{},ledger,None,None,lambda _:None)
    assert calls==['probe']
