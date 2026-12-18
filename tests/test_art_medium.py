from pathlib import Path
import pytest
from twobyteasr.caption_design.art_medium import drawing, select_medium, materials


def test_negative_overrides_both_brief_and_plan():
    for sample in ['不要像素','拒绝水墨','无体素','不要涂鸦','不含水波']:
        mode=select_medium(dict(subject=sample[2:]),{})
        assert select_medium(dict(subject=sample,visual_brief={'notes':sample}),dict(medium=mode)) is None


def test_invalid_study_is_not_a_source_of_arbitrary_html():
    with pytest.raises(ValueError):
        drawing(dict(kind='javascript:'),'pop')


def test_uniform_non_path_graphics_cannot_bypass_inspection():
    import io
    from PIL import Image, ImageDraw
    from twobyteasr.caption_design.silhouette_check import inspect_frame
    im=Image.new('RGBA',(640,360))
    ink=ImageDraw.Draw(im)
    ink.rectangle((210,145,423,218),fill='#858585')
    ink.rectangle((222,246,410,268),fill='#efefef')
    buf=io.BytesIO();im.save(buf,format='PNG')
    check=inspect_frame(buf.getvalue(),[dict(role='focus',kind='tube',medium='pop')],'crown','pop')
    assert 'flat_panel' in check['flags']


def test_composed_history_checks_next_proposal_and_persists_reason(monkeypatch,tmp_path):
    import json
    from types import SimpleNamespace
    from twobyteasr.caption_design import art_medium,web_theme,silhouette_check
    from twobyteasr.rendering import renderer_service
    rows=[[dict(kind=k,seed=2+i)] for i,k in enumerate(['flask','rune'])]
    job=SimpleNamespace(context={'text':'测试'},folder=tmp_path,preview={},
        print_choices=[(i,i,r) for i,r in enumerate(rows)],progress=lambda *_:None,
        budget=SimpleNamespace(check=lambda c:None),cancel=lambda:False)
    root=tmp_path/'silhouettes'
    root.mkdir()
    (root/'checks.json').write_text(json.dumps(dict(selected=1,attempts=[dict(name='a'),dict(name='b')])))
    session=SimpleNamespace(live_set=lambda *_args,**_kw:None,
        live_pause=lambda **kw:b'pixel',close=lambda:None)
    monkeypatch.setattr(renderer_service,'LiveRendererSession',lambda service:session)
    monkeypatch.setattr(web_theme,'theme_archive_html',lambda *a,**kw:'html')
    def evaluate(png,layers,*args,**kw):
        return dict(flags=['duplicate'] if layers==rows[0] else [],issues=[],metrics={})
    monkeypatch.setattr(silhouette_check,'inspect_frame',evaluate)
    compiler=lambda _,r,*a:SimpleNamespace(to_dict=lambda:{},selected=r)
    result=art_medium._final_proof(job,{},rows[0],dict(medium='pixel',atmosphere={}),{},compiler)
    assert job.context['layers']==result.selected==rows[1]
    receipt=json.loads((root/'checks.json').read_bytes())
    assert receipt['initial']==1 and receipt['selected']==2
    assert receipt['proofs'][0]['flags']==['duplicate']


def test_storyboard_measures_real_director_timing():
    from twobyteasr.caption_design.art_medium import timing
    plan=dict(storyboard=[dict(build=1230, direction='left'),dict(ignition=.43),dict(pulseMs=1221),dict(resolve=757)])
    out=timing(plan,{})
    assert (out['build'],out['direction'],out['resolve'],out['pulseMs'])==(1230,-1,757,1221)


def test_rejected_composition_routes_to_geometry_without_changing_timing(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from twobyteasr.caption_design import art_medium as am, focus_design
    from twobyteasr.caption_design.design_task_budget import DesignTaskBudget
    job=SimpleNamespace(folder=tmp_path,context={},budget=DesignTaskBudget(90,1),
                        cancel=lambda:False,progress=lambda *a:None,preview={})
    visits=[]
    def check(job,idea,rows,style,score,compiler):
        visits.append((job.folder,rows[0]['kind'],score['direction']))
        if len(visits)==1:raise am.RecomposeRequired('duplicate')
        return rows[0]['kind']
    def drawing(job,idea,medium):
        assert job.folder!=tmp_path and job.context['avoid_compositions']
        return [dict(kind='flask',seed=8)]
    job.print_choices=[(0,0,[dict(kind='rune',seed=7)])]
    monkeypatch.setattr(focus_design,'choose_geometry',drawing)
    monkeypatch.setattr(am,'_final_proof',check)
    result=am.prove_or_rebuild(job,{},job.print_choices[0][2],dict(medium='pixel'),
                              dict(direction=1),None)
    assert result=='flask' and job.folder==tmp_path
    assert not job.budget.can_repair() and len(visits)==2
    assert 'avoid_compositions' not in job.context
