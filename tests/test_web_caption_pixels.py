"""Browser pixels, not an encodable transparent movie, are the HTML contract."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import pytest
from PIL import Image, ImageFont
from twobyteasr.advanced_renderer import compile_composition_data
from twobyteasr.renderer_service import RendererJob, RendererService
from twobyteasr.studio_project import SubtitleProject, StudioMedia, StudioCue, SubtitleStyle
from twobyteasr.style_recipe import StyleRecipe
from twobyteasr.web_theme import theme_archive_html, effective_appearance

ROOT=Path(__file__).resolve().parents[1]
TEXTS=['一二三四五六七','一二三四五六七八九十甲乙丙丁戊',
       '这是怎么做到的居然还能继续上传吗','字幕测试 Aa123，Hello！']


@pytest.fixture(scope='module')
def renderer():
    if not (ROOT/'renderer/node_modules').exists(): pytest.skip('production browser required')
    service=RendererService(ROOT/'renderer')
    yield service
    service.shutdown()


def fixture(text):
    theme=dict(name='No authored root sizing',palette={'primary':'#FFFFFF','text':'#FFFFFF'},stageHtml='',stageCss='',cueHtml='<div class="lettering">{{text}}</div>',
       cueCss='.lettering{position:absolute;left:50%;bottom:100px;transform:translateX(-50%);width:1799.2px;text-align:center;font-family:var(--wt-font);font-weight:var(--wt-weight);font-size:var(--wt-size);line-height:1.12;color:white}',
       appearance=dict(fontFamily='Source Han Sans SC Heavy',fontWeight=900,fontSize=90,bold=False,strokeWidth=0,letterSpacing=0))
    style=SubtitleStyle('default','Heavy',font_family='Source Han Sans SC Heavy',font_size=90,font_weight=900,outline_width=0,shadow=0)
    p=SubtitleProject(media=StudioMedia('fixture.mp4',width=1920,height=1080,duration_ms=2000),
        styles=[style],cues=[StudioCue('c',0,1000,text)])
    p.style_recipes['default']=StyleRecipe('test',engine='remotion',web_theme=theme).to_dict()
    p.validate()
    return p,theme


@pytest.mark.parametrize('text',TEXTS)
def test_live_and_remotion_keep_authored_face_size_and_single_line(tmp_path,renderer,text):
    p,theme=fixture(text);before=deepcopy(p.to_dict())
    props=compile_composition_data(p,width=1920,height=1080,fps=60,start_seconds=0,duration_seconds=2)
    job=RendererJob(str(tmp_path/'remotion.png'),props,30,job_kind='diagnostic')
    renderer.submit([job],timeout=90).result(100).require_job(job)
    actual=Image.open(job.output).getchannel('A').getbbox()
    assert actual is not None
    expected=ImageFont.truetype(str(ROOT/'assets/fonts/SourceHanSansSC-Heavy.otf'),90).getmask(text).getbbox()
    assert abs(actual[2]-actual[0]-(expected[2]-expected[0]))<=3
    assert actual[3]-actual[1]<100 and 800<actual[1]<1080
    renderer.live_set(theme_archive_html(theme,sample_text=text,duration_seconds=1,auto_replay=False),width=1920,height=1080)
    png=renderer.live_frame(cue_ms=500,stage_ms=500,timeout=15)
    live=Image.open(BytesIO(png)).getchannel('A').getbbox()
    assert live is not None and max(abs(a-b) for a,b in zip(live,actual))<=2
    assert p.to_dict()==before


def test_entire_cue_and_smaller_preview_keep_geometry(tmp_path,renderer):
    p,theme=fixture(TEXTS[1])
    for width,height,frame in [(1920,1080,0),(1920,1080,59),(1920,1080,60),(960,540,30)]:
        props=compile_composition_data(p,width=width,height=height,fps=60,start_seconds=0,duration_seconds=2)
        assert props['cues'][0]['visual']['webTheme']['appearance']['fontSize']==90
        job=RendererJob(str(tmp_path/f'{width}-{frame}.png'),props,frame,job_kind='diagnostic')
        renderer.submit([job],timeout=90).result(100).require_job(job)
        box=Image.open(job.output).getchannel('A').getbbox()
        if frame==60: assert box is None
        else:
            assert box is not None
            assert abs((box[2]-box[0])-1345*width/1920)<=3
    # A genuinely narrow authored well reports overflow; it never changes 90px.
    theme['cueCss']=theme['cueCss'].replace('1799.2px','700px')
    renderer.live_set(theme_archive_html(theme,sample_text=TEXTS[1],duration_seconds=1,auto_replay=False),width=1920,height=1080)
    image=Image.open(BytesIO(renderer.live_frame(cue_ms=500,stage_ms=500,timeout=15)))
    # Overflow may be clipped by the VIDEO edge; inspect the authored size,
    # not a cropped raster extent, to prove that no auto-fit took place.
    box=image.getchannel('A').getbbox();assert box[2]-box[0]>1000
    diagnostic=renderer._live_request({'type':'live_diagnostics'},timeout=15)['diagnostics']
    assert all(run['fontSize']=='90px' for run in diagnostic['semantic_text_runs'])


def test_theme_own_font_does_not_inherit_another_faces_weight():
    look=effective_appearance({'appearance':{'fontFamily':'Source Han Sans SC Heavy','bold':False}})
    assert look['fontWeight']==900
    other=effective_appearance({'appearance':{'fontFamily':'Microsoft YaHei UI','bold':True}},
        {'fontFamily':'Source Han Sans SC Heavy','fontWeight':900})
    assert other['fontWeight']==700


def test_production_preflight_rejects_transparent_caption(tmp_path):
    from twobyteasr.web_caption_preflight import preflight_web_captions
    p,theme=fixture('字幕必须可见')
    theme['cueCss'] += '.lettering{opacity:0}'
    p.style_recipes['default']=StyleRecipe('invisible',engine='remotion',web_theme=theme).to_dict()
    props=compile_composition_data(p,width=1920,height=1080,fps=60,start_seconds=0,duration_seconds=2)
    with pytest.raises(RuntimeError,match='HTML_EMPTY_LAYER'):
        preflight_web_captions(props,ROOT/'renderer',tmp_path)
