"""Discovery never executes native code; interchange and shaders use real formats/frames."""
import json
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.plugins import shader_plugins as shaders


def test_isf_manifest_reload_and_bounds(tmp_path):
    body = 'void main(){ gl_FragColor=IMG_NORM_PIXEL(inputImage,isf_FragNormCoord); }'
    fragment = tmp_path / 'community.fs'
    fragment.write_text('/* {"ISFVSN":"2","ID":"id1"} */'+body)
    assert shaders.load_shader(fragment).id == 'id1'
    manifest = tmp_path / 'community.json'
    manifest.write_text(json.dumps(dict(ID='community', fragment=fragment.name)))
    first = shaders.load_shader(manifest)
    fragment.write_text(body.replace(');',')*.5;'))
    assert first.digest != shaders.load_shader(manifest).digest
    manifest.write_text(json.dumps(dict(fragment=fragment.name,PASSES=[{}])))
    with pytest.raises(ValueError):
        shaders.load_shader(manifest)


def test_gpu_pixels_all_six_and_recovery(tmp_path):
    frame = np.array([[[14,32,70],[41,0,251]],[[10,20,30],[255,0,0]]],dtype='u1')
    with shaders.ShaderSession() as session:
        for plugin in shaders.BUILTINS:
            np.testing.assert_allclose(session.render(frame,plugin,{'amount':0}),frame,atol=1)
        np.testing.assert_allclose(session.render(frame,shaders.BUILTINS[1]),255-frame,atol=1)
        path = tmp_path/'simple.fs'
        path.write_text('/* {"ISFVSN":"2"} */ void main(){gl_FragColor=vec4(TIME,0.,1.,1.);}')
        out = session.render(frame,shaders.load_shader(path),seconds=.5)
        assert tuple(out[0,0]) in {(127,0,255),(128,0,255)}
        path.write_text('void main(){ syntax error; }')
        with pytest.raises((RuntimeError,ValueError)):
            session.render(frame,shaders.load_shader(path))
        assert session.render(frame,shaders.BUILTINS[0]).shape == frame.shape


@pytest.mark.parametrize('opaque', [True, False])
def test_chain_preserves_filter_order_and_alpha(opaque):
    frame = np.random.default_rng(73).integers(0, 256, (12, 15, 4), dtype='u1')
    if opaque:
        frame[...,3] = 255
    grade = {'version':1, 'exposure':-.4}
    filters = [(shaders.BUILTINS[1], {}, 0), (shaders.BUILTINS[3], {}, 0)]
    with shaders.ShaderSession() as session:
        reference = session.grade(frame, grade)
        for args in filters:
            reference = session.render(reference, *args)
        np.testing.assert_array_equal(session.chain(frame, grade, filters), reference)


def test_native_inventory_and_broken_probe(tmp_path,monkeypatch):
    from twobyteasr.plugins import openfx_host as host
    assert str(host.STANDARD).replace('\\','/')=='C:/Program Files/Common Files/OFX/Plugins'
    root=tmp_path/'standard'; extra=tmp_path/'custom'; extra.mkdir()
    monkeypatch.setattr(host,'STANDARD',root)
    binary=root/'fixture.ofx.bundle'/'Contents'/'Win64'/'fixture.ofx'
    binary.parent.mkdir(parents=True); binary.write_bytes(b'not a library')
    other=extra/'other.ofx'; other.touch()
    assert set(host.discover([extra,root]))=={binary,other}
    assert host.probe(binary)['status']=='error'
    assert host.probe(binary,timeout=.001)['status']=='timeout'
    assert host.discover([extra])


def test_ofx_v1_native_describe_filter_parameter(tmp_path,monkeypatch):
    import os
    import shutil
    import subprocess
    from twobyteasr.plugins.openfx_host import probe
    source=tmp_path/'fixture.c'; binary=tmp_path/'fixture.ofx'
    source.write_text('''
#include <string.h>
#ifdef _WIN32
#define PUBLIC __declspec(dllexport)
#else
#define PUBLIC __attribute__((visibility("default")))
#endif
typedef int (*Action)(const char*,void*,void*,void*);
typedef struct {void *props; void **(*fetch)(void*,const char*,int);} Host;
static Host *host;
static void setHost(Host *value){host=value;}
static int action(const char *action,void *effect,void *in,void *out){
 void **prop=host->fetch(host->props,"OfxPropertySuite",1),**fx=host->fetch(host->props,"OfxImageEffectSuite",1),**par=host->fetch(host->props,"OfxParameterSuite",1);
 int (*get)(void*,void**); int (*str)(void*,const char*,int,const char*)=(void*)prop[1]; void *handle=0,*param=0;
 if(!strcmp(action,"OfxActionDescribe")){get=(void*)fx[0];get(effect,&handle);str(handle,"OfxPropLabel",0,"Test Filter");return str(handle,"OfxImageEffectPropSupportedContexts",0,"OfxImageEffectContextFilter");}
 if(!strcmp(action,"OfxImageEffectActionDescribeInContext")){
  int (*clip)(void*,const char*,void**)=(void*)fx[2]; int (*def)(void*,const char*,const char*,void**)=(void*)par[0]; int (*val)(void*,const char*,int,double)=(void*)prop[2];
  clip(effect,"Source",&handle);clip(effect,"Output",&handle);get=(void*)fx[1];get(effect,&handle);def(handle,"OfxParamTypeDouble","exposure",&param);return val(param,"OfxParamPropDefault",0,0.5);}
 if(!strcmp(action,"OfxImageEffectActionRender")){
  int (*findClip)(void*,const char*,void**,void**)=(void*)fx[3];int (*getImage)(void*,double,void*,void**)=(void*)fx[5];
  int (*ptr)(void*,const char*,int,void**)=(void*)prop[8];int (*real)(void*,const char*,int,double*)=(void*)prop[10];int (*getInt)(void*,const char*,int,int*)=(void*)prop[11];
  int (*findParam)(void*,const char*,void**,void**)=(void*)par[1];int (*getValue)(void*,...)=(void*)par[4];
  int (*release)(void*)=(void*)fx[6];double time=0,value=0;int width,height,row,iy,ix;void *src,*dst,*simg,*dimg,*pset;unsigned char *s,*d;
  if(real(in,"OfxPropTime",0,&time)||findClip(effect,"Source",&src,0)||findClip(effect,"Output",&dst,0)||getImage(src,time,0,&simg)||getImage(dst,time,0,&dimg))return 1;
  if(ptr(simg,"OfxImagePropData",0,(void**)&s)||ptr(dimg,"OfxImagePropData",0,(void**)&d)||getInt(simg,"OfxImagePropRowBytes",0,&row)||getInt(simg,"OfxImagePropBounds",2,&width)||getInt(simg,"OfxImagePropBounds",3,&height))return 1;
  get=(void*)fx[1];if(get(effect,&pset)||findParam(pset,"exposure",&param,0)||getValue(param,&value))return 1;
  if(value<0)return 1;
  for(iy=0;iy<height;iy++)for(ix=0;ix<width;ix++){int i=iy*row+ix*4;d[i]=255-s[i];d[i+1]=s[i+1]+iy;d[i+2]=(unsigned char)(100*value+time);d[i+3]=s[i+3];}
  release(simg);release(dimg);return 0;}
 return 0;}
static struct {const char *api;int version;const char *id;unsigned major,minor;void (*set)(Host*);Action entry;} plugin={"OfxImageEffectPluginAPI",1,"org.example.test",1,2,setHost,action};
PUBLIC int OfxGetNumberOfPlugins(void){return 1;}
PUBLIC void* OfxGetPlugin(int index){return index==0?&plugin:0;}
''',encoding='ascii')
    if os.name=='nt':
        tools=Path(os.environ.get('ProgramFiles(x86)',r'C:\Program Files (x86)'))/'Microsoft Visual Studio'
        env=next(tools.glob('*/*/VC/Auxiliary/Build/vcvars64.bat'),None)
        if not env:
            pytest.skip('MSVC fixture compiler unavailable')
        script=tmp_path/'build.cmd'; script.write_text(f'@call "{env}" >nul\n@cl /nologo /LD fixture.c /link /OUT:fixture.ofx\n',encoding='ascii')
        command=['cmd','/d','/c',str(script)]
    elif shutil.which('cc'):
        command=['cc','-shared','-fPIC',str(source),'-o',str(binary)]
    else:
        pytest.skip('fixture compiler unavailable')
    subprocess.run(command,cwd=tmp_path,check=True,capture_output=True,timeout=35)
    result=probe(binary)
    assert result['status']=='ok',result
    entry=result['plugins'][0]
    assert (entry['id'],entry['label'],entry['status'],entry['version'])==('org.example.test','Test Filter','described',[1,2])
    assert entry['parameters']==[dict(name='exposure',type='OfxParamTypeDouble',default=[.5])]
    from twobyteasr.plugins import openfx_host as host
    from twobyteasr.playback import color_grading_engine as color
    from PySide6.QtCore import QSettings
    monkeypatch.setattr(shaders,'plugin_settings',lambda:QSettings(str(tmp_path/'trust.ini'),QSettings.IniFormat))
    monkeypatch.setattr(shaders,'search_roots',lambda:())
    assert entry['render']
    record=host.native_record(binary,entry,{'exposure':.25},25)
    with pytest.raises(ValueError,match='目录'):host.grant_trust(binary,record['sha256'])
    monkeypatch.setattr(shaders,'search_roots',lambda:(tmp_path,))
    frame=np.arange(24,dtype='u1').reshape(2,3,4);expected=frame.copy()
    expected[:,:,0]=255-frame[:,:,0];expected[0,:,1]+=1;expected[:,:,2]=35
    with pytest.raises(ValueError,match='尚未'):host.render_approved(frame,record,400)
    host.grant_trust(binary,record['sha256'])
    try:
        np.testing.assert_array_equal(host.render_approved(frame,record,400),expected)
        expected[:,:,2]=50
        np.testing.assert_array_equal(color.rgba_array(color.color_image(color.rgba_image(frame),{color.NATIVE:[record]},1000)),expected)
        with pytest.raises(ValueError,match='渲染未完成'):host.render_approved(frame,dict(record,params={'exposure':-1}),0)
        with pytest.raises(ValueError,match='变更'):host.render_approved(frame,dict(record,sha256='0'*64),0)
        with pytest.raises(ValueError,match='未声明'):host.native_record(binary,entry,{'unknown':1},25)
        from types import SimpleNamespace
        from PySide6.QtWidgets import QApplication
        from twobyteasr.app import bunny_chat,bunny_tools
        from twobyteasr.projects.studio_project import MediaAsset,StudioMedia,SubtitleProject,VideoClip,VideoTrack
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        from twobyteasr.timeline.studio_edit_sequence import ensure_edit_sequence,sequence_of
        app=QApplication.instance() or QApplication([]);page=SubtitleStudioPage();path=str(tmp_path/'identity.mov')
        project=SubtitleProject(media=StudioMedia(path,width=16,height=16,duration_ms=400),
            media_pool=[MediaAsset('a',path,duration_ms=400,video_metadata={'fps':25})],
            video_tracks=[VideoTrack('v','V1',clips=[VideoClip('clip','a',0,400,0,400)])])
        page.project=project;page.project_path=tmp_path/'native.2byteproj';ensure_edit_sequence(project);sequence_of(project).video_track_locked=False
        page.cue_model.set_project(project);page.timeline.set_project(project)
        page.timeline.selected_video_track_id='v';page.timeline.selected_video_clip_id='clip';page.timeline.selected_segment_ids={'clip'}
        monkeypatch.setattr(bunny_chat,'current_page',lambda win:'字幕工作台');window=SimpleNamespace(built_page=lambda name:page);tools=bunny_tools._tools()
        manager=None
        try:
            tools['open_studio_plugin'].run(window,{});manager=page._color_plugin_manager
            item=next(item for item in manager.entries if item.path==binary);manager.select(item.id)
            with pytest.raises(bunny_tools.ToolError):tools['mount_studio_plugin'].run(window,{'id':item.id})
            from PySide6.QtWidgets import QMessageBox
            monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.Yes)
            manager.probe();assert manager.values['exposure'].value()==.5
            assert 'org.example.test' in tools['open_studio_plugin'].run(window,{'id':item.id})
            message,receipt=tools['mount_studio_plugin'].run(window,{'id':item.id,'params':{'exposure':.25}})
            assert receipt.steps==1 and '渲染已验证' in message
            def stored():return page.project.video_tracks[0].clips[0].effects.get(color.NATIVE)
            assert stored()==[record];page.undo_stack.undo();assert not stored();page.undo_stack.redo();assert stored()==[record]
        finally:
            if manager:manager.hide()
            page.close_page();page.close();page.deleteLater();app.processEvents()
    finally:host.shutdown()


from fractions import Fraction
from twobyteasr.exports import premiere_interop as nle


@pytest.mark.parametrize('writer,reader',[(nle.to_xmeml,nle.from_xmeml),(nle.to_fcpxml,nle.from_fcpxml),(nle.to_edl,nle.from_edl)])
def test_frame_exact_interchange(writer,reader):
    cuts=(nle.Cut('首段','G:/素材/A & B.mov',12,23,130),nle.Cut('复用','G:/素材/A & B.mov',160,1,42))
    if writer!=nle.to_edl:cuts+=(nle.Cut('上层','G:/素材/B.mov',122,48,69,2),)
    sequence=nle.Sequence('剪辑测试',Fraction(30000,1001),cuts)
    assert reader(writer(sequence))==sequence


def test_external_edl_df_and_unsupported():
    edl='TITLE: External\nFCM: DROP FRAME\n001 AX V C 00:01:00;02 00:01:01;02 00:00:00;00 00:00:01;00'
    cut=nle.from_edl(edl,Fraction(30000,1001)).cuts[0]
    assert (cut.start,cut.source_in,cut.duration)==(0,1800,30)
    with pytest.raises(ValueError):nle.from_edl(edl)
    with pytest.raises(ValueError):nle.from_edl(edl.replace('V C','V D'),Fraction(30000,1001))
    with pytest.raises(ValueError):nle.to_edl(nle.Sequence('name',24,(nle.Cut('a','b',0,0,1,2),)))
    with pytest.raises(ValueError):nle.from_xmeml('<!DOCTYPE xmeml SYSTEM "bad"><xmeml/>')
    with pytest.raises(ValueError):nle.from_fcpxml('<!DOCTYPE fcpxml [<!ENTITY x "test">]><fcpxml/>')


def test_preset_real_adobe_object_refs_and_omissions():
    data='''<PremiereData><TreeItem ObjectID="5"><TreeItemBase><Data ObjectRef="6"/><Name>Warm</Name></TreeItemBase></TreeItem>
<FilterPresetItem ObjectID="6"><FilterPresets><FilterPreset Index="0" ObjectRef="7"/></FilterPresets></FilterPresetItem>
<FilterPreset ObjectID="7"><FilterMatchName>AE.ADBE Lumetri</FilterMatchName><AnchorInPoint>254016000000</AnchorInPoint><Component ObjectRef="8"/></FilterPreset>
<VideoFilterComponent ObjectID="8"><Component><Params><Param ObjectRef="9"/><Param ObjectRef="10"/><Param ObjectRef="11"/></Params></Component></VideoFilterComponent>
<VideoComponentParam ObjectID="9"><Name>Exposure</Name><CurrentValue>1.</CurrentValue><Keyframes>254016000000,0.,0;508032000000,2.,0;</Keyframes></VideoComponentParam>
<VideoComponentParam ObjectID="10"><Name>Saturation</Name><CurrentValue>125.</CurrentValue></VideoComponentParam>
<VideoComponentParam ObjectID="11"><Name>Unmapped</Name></VideoComponentParam></PremiereData>'''
    preset,=nle.premiere_presets(data)
    assert (preset.name,preset.grade['exposure'],preset.grade['saturation'],preset.unsupported)==('Warm',1,.25,('Unmapped',))
    assert preset.grade['keyframes']['exposure']==[[0,0],[1000,2]]
    unrelated,=nle.premiere_presets(data.replace('AE.ADBE Lumetri','AE.ADBE Spherize'))
    assert not unrelated.mapped and unrelated.unsupported==('AE.ADBE Spherize',)
