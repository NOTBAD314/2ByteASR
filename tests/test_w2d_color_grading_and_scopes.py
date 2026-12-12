import itertools
import shutil
import subprocess
import time

import numpy as np
import pytest

from twobyteasr.playback import color_grading_engine as color


def sample_cube(path):
    entries = [f'{red*green} {green*blue} {blue*red}' for blue, green, red in itertools.product((0,1), repeat=3)]
    path.write_text('TITLE "cross terms"\nLUT_3D_SIZE 2\n' + '\n'.join(entries))
    return color.load_cube(path)[0]


def test_identity_exposure_alpha_and_time():
    frame = np.array([[[32,64,128,77]]], 'u1')
    assert np.array_equal(color.grade_frame(frame), frame)
    spec = {'keyframes': {'exposure': [[0,0],[2000,2]]}}
    assert color.grade_frame(frame, spec, 1000).tolist() == [[[64,128,255,77]]]
    assert frame.tolist() == [[[32,64,128,77]]]


@pytest.mark.parametrize('name,value,expected', [('lift',[.2,0,0],102), ('gamma',[2,1,1],128),
                                                  ('gain',[2,1,1],128), ('offset',[.1,0,0],90)])
def test_wheel_channels(name, value, expected):
    pixel = np.full((1,1,3), 64, 'u1')
    out = color.grade_frame(pixel, {name:value})[0,0]
    assert abs(int(out[0])-expected) <= 1 and list(out[1:]) == [64,64]


def test_six_sectors_achromatic_curves():
    primaries = np.array([[[255,0,0],[255,255,0],[0,255,0],[0,255,255],[0,0,255],[255,0,255],[70,70,70]]], 'u1')
    for index, name in enumerate(color.HUES):
        result = color.grade_frame(primaries, {'hsl': {name:[60,0,0]}})
        expected = primaries.copy()
        expected[0,index] = primaries[0,(index+1)%6]
        assert np.array_equal(result, expected)
    assert color.grade_frame(primaries, {'hsl':{'red':[0,-1,0]}})[0,0].tolist() == [128]*3
    assert color.grade_frame(primaries, {'hsl':{'blue':[0,0,.5]}})[0,4].tolist() == [128,128,255]
    assert color.grade_frame(primaries, {'curves':{'green':[[0,1],[1,0]]}})[0,0].tolist() == [255,255,0]


@pytest.mark.parametrize('name', list(color.BASIC))
def test_every_basic_control_changes_pixels(name):
    original = np.array([[[42,90,173],[171,139,221]]], 'u1')
    assert not np.array_equal(color.grade_frame(original,{name:.6}), original)


def test_cube_trilinear_strength_and_domain(tmp_path):
    path = tmp_path/'cross.cube'
    ref = sample_cube(path)
    frame = np.array([[[64,128,192]]], 'u1')
    assert color.grade_frame(frame, {'lut':ref}).tolist() == [[[32,96,48]]]
    assert color.grade_frame(frame, {'lut':dict(ref,strength=.5)}).tolist() == [[[48,112,120]]]
    path.write_text('DOMAIN_MIN .25 .25 .25\nDOMAIN_MAX .75 .75 .75\n'+path.read_text())
    with pytest.raises(ValueError,match='已改变'):
        color.grade_frame(frame, {'lut':ref})
    _, cube = color.load_cube(path)
    assert np.allclose(cube.sample(np.array([[.5,.5,.5],[1,1,1]], 'f4')), [[.25]*3,[1]*3])
    with pytest.raises(ValueError):
        color.parse_cube('LUT_3D_SIZE 2\n'+'0 0 nan\n'*8)


def test_scope_counts_and_axis_direction():
    frame = np.array([[[0,0,0],[255,255,255]], [[255,0,0],[0,0,255]]], 'u1')
    waveform = color.waveform(frame, 2, 11)
    assert waveform.shape == (11,2) and waveform.sum() == 4
    assert waveform[10,0] and waveform[0,1] and waveform[8,0] and waveform[9,1]
    assert not hasattr(color, 'scope_data'), '2026-12-10 (user): no vectorscope is computed any more'


def test_ffmpeg_bridge_pixels(tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('FFmpeg 不可用')
    settings = {'exposure':.3,'saturation':-.4,'lut':sample_cube(tmp_path/'cross.cube')}
    color.write_ffmpeg_cube(tmp_path/'grade.cube', settings, 33)
    frame = np.random.default_rng(39).integers(32,180, (16,20,3), dtype='u1')
    out = subprocess.run([ffmpeg, '-v','error','-f','rawvideo','-s','20x16','-pix_fmt','rgb24','-i','pipe:0',
        '-vf','lut3d=file=grade.cube:interp=trilinear','-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],
        cwd=tmp_path,input=frame.tobytes(),capture_output=True,timeout=15,check=True)
    actual = np.frombuffer(out.stdout,'u1').reshape(frame.shape)
    assert np.abs(actual.astype(int)-color.grade_frame(frame,settings)).max() <= 2


def test_1080p_render_budget(tmp_path):
    frame = np.random.default_rng(2).integers(0,256,(1080,1920,3),dtype='u1')
    settings = {'exposure':.35,'contrast':.2,'gamma':[1.05,1.,.95]}
    color.grade_frame(frame[:1],settings)
    samples = []
    for repeat in range(3):
        start = time.perf_counter()
        result = color.grade_frame(frame,settings)
        samples.append((time.perf_counter()-start)*1000)
    print(f'1080p RGB primary median: {np.median(samples):.1f} ms')
    assert result.shape == frame.shape and np.median(samples) < 120
    mixed = dict(settings, saturation=-.15, vibrance=.25, hsl={'red':[15.,-.2,.05]},
                 curves={'blue':[[0.,0.],[.5,.6],[1.,1.]]}, lut=sample_cube(tmp_path/'cross.cube'))
    begin = time.perf_counter()
    composite = color.grade_frame(frame, mixed, backend='opengl')
    cold = (time.perf_counter()-begin)*1000
    samples.clear()
    for repeat in range(5):
        begin = time.perf_counter()
        composite = color.grade_frame(frame, mixed)
        samples.append((time.perf_counter()-begin)*1000)
    print(f'1080p RGB HSL/curves/LUT: first {cold:.1f} ms; warm median {np.median(samples):.1f} ms')
    expected = color.grade_frame(frame[::97,::153], mixed, backend='numpy')
    np.testing.assert_allclose(composite[::97,::153], expected, atol=1)
    assert np.median(samples) < 100


def test_gpu_unavailable_keeps_exact_cpu_output(monkeypatch):
    attempts = []
    def unavailable():
        attempts.append(1)
        raise RuntimeError('没有 OpenGL 3.3')
    monkeypatch.setattr(color, '_shader_service', unavailable)
    monkeypatch.setattr(color, '_gpu_retry_after', 0.)
    frame = np.broadcast_to(np.array([181,122,74,87],'u1'), (256,257,4))
    settings = dict(vibrance=-.3,hsl={'yellow':[23,.35,-.1]})
    reference = color.grade_frame(frame,settings,backend='numpy')
    for repeat in range(2):
        np.testing.assert_array_equal(color.grade_frame(frame,settings),reference)
    assert len(attempts)==1


def test_gpu_parity_odd_rgba_domain_and_animated_controls(tmp_path):
    frame = np.random.default_rng(31).integers(0,256,(61,97,4),dtype='u1')
    frame[0,:4,:3] = [[17,17,17],[191,134,99],[0,0,0],[255,255,255]]
    before = frame.copy()
    path = tmp_path/'domain.cube'; sample_cube(path)
    path.write_text(path.read_text().replace('LUT_3D_SIZE 2','DOMAIN_MIN .12 -.2 0\nDOMAIN_MAX .9 1.02 .85\nLUT_3D_SIZE 2'))
    lut = dict(color.load_cube(path)[0],strength=.57)
    settings = dict(temperature=-.1,tint=.05, shadows=.1, highlights=.1,blacks=.07,whites=-.12,
                    lift=[.01,.02,0],gain=[1.01,.94,1.1],gamma=[.9,.8,1.05],offset=[0.,.02,-.04],
                    curves={'red':[[0,0],[.31,.45],[.33,.25],[1,1]],'blue':[[0,.1],[1,1]]},lut=lut,
                    keyframes={'exposure':[[0,-.2],[500,.1]]},saturation=.2,vibrance=.33,
                    hsl={hue:[idx*9-15,idx*.07-.12,idx*.07-.13] for idx,hue in enumerate(color.HUES)})
    for stamp in (0,250,500):
        expected = color.grade_frame(frame,settings,stamp,backend='numpy')
        actual = color.grade_frame(frame,settings,stamp,backend='opengl')
        np.testing.assert_allclose(actual[:,:,:3],expected[:,:,:3],atol=1)
        np.testing.assert_array_equal(actual[:,:,3],frame[:,:,3])
    np.testing.assert_array_equal(frame,before)


@pytest.fixture
def tiny_project(tmp_path):
    import av
    from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
    source = tmp_path/'color-bars.mkv'
    colors = np.array([[174,55,52],[204,149,54],[65,154,83],[43,142,163],[90,78,160],[30,65,91]],dtype='u1')
    pixels = np.tile(colors[np.arange(64)*6//64], (48,1,1))
    with av.open(str(source),'w',format='matroska') as mux:
        stream=mux.add_stream('ffv1',rate=25);stream.width=64;stream.height=48;stream.pix_fmt='bgra'
        from fractions import Fraction
        tone=mux.add_stream('pcm_s16le',rate=48000);tone.layout='mono'
        for index in range(10):
            for packet in stream.encode(av.VideoFrame.from_ndarray(pixels,format='rgb24')): mux.mux(packet)
            samples=(8192*np.sin(2*np.pi*440*(np.arange(1920)+index*1920)/48000)).astype('int16')
            audio=av.AudioFrame.from_ndarray(samples[None,:],format='s16',layout='mono');audio.sample_rate=48000
            audio.pts=index*1920;audio.time_base=Fraction(1,48000)
            for packet in tone.encode(audio):mux.mux(packet)
        for packet in stream.encode(): mux.mux(packet)
        for packet in tone.encode():mux.mux(packet)
    project=SubtitleProject(media=StudioMedia(str(source),width=64,height=48,duration_ms=400),
        media_pool=[MediaAsset('asset',str(source),duration_ms=400,video_metadata=dict(width=64,height=48,fps=25,has_video=True,has_audio=True),audio_metadata={'has_audio':True})],
        video_tracks=[VideoTrack('v','V1',clips=[VideoClip('clip','asset',0,400,0,400)])])
    project.validate()
    return project,pixels


def test_range_export_keeps_audio_subtitles_and_frame_pixels(tiny_project,tmp_path,monkeypatch):
    from dataclasses import replace
    import av
    from twobyteasr.exports.studio_render import RenderJob,RenderSettings
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import VideoTrack
    project,pixels=tiny_project; primary=project.video_tracks[0].clips[0]
    first = {'exposure':1.}; second={'saturation':-1.}; primary.effects={color.GRADE:first}
    carrier=replace(primary,id='adjust',source_in_ms=200,timeline_in_ms=200,audio_enabled=False,effects={color.ADJUSTMENT:True,color.GRADE:second})
    project.video_tracks.append(VideoTrack('top','调整',clips=[carrier],z_index=1)); graph=capture_video_graph(project)
    ffmpeg=shutil.which('ffmpeg');assert ffmpeg
    job=RenderJob(project.media.path,'retained.ass',str(tmp_path/'out.mp4'),RenderSettings(width=64,height=48,fps=25),
                  start_seconds=.08,duration_seconds=.24,video_graph=graph,audio_graph={'unchanged':True})
    from pathlib import Path
    from io import BytesIO
    from twobyteasr.exports.effect_stream import prepared_effect_job
    from twobyteasr.exports.video_export import composed_stream_feeder
    progress = []
    with prepared_effect_job(ffmpeg,job,cancelled=None,progress=progress.append) as prepared:
        assert prepared.audio_graph is job.audio_graph and prepared.ass_path==job.ass_path
        assert prepared.video_graph['audio_mix']==graph['audio_mix'] and prepared.start_seconds==.08
        assert not color.graph_has_color(prepared.video_graph) and color.graph_has_color(graph)
        data=BytesIO()
        composed_stream_feeder(prepared)(data)
        frames=np.frombuffer(data.getbuffer(),np.uint8).reshape(-1,48,64,4)[:,:,:,2::-1]
    assert len(frames)==6 and progress[-1]['frame']=='6'
    for index,actual in enumerate(frames):
        expected=color.grade_frame(pixels,first)
        if index>=3: expected=color.grade_frame(expected,second)
        np.testing.assert_allclose(actual,expected,atol=1)
    with pytest.raises(InterruptedError):
        with prepared_effect_job(ffmpeg,job,cancelled=lambda:True,progress=None) as prepared:
            composed_stream_feeder(prepared)(BytesIO())
    assert set(tmp_path.glob('*.mkv')) == {Path(project.media.path)}


def test_studio_color_plugin_routes(tiny_project,tmp_path,monkeypatch):
    import os
    from pathlib import Path
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication,QPushButton
    from PySide6.QtTest import QTest
    from twobyteasr.app import bunny_chat,bunny_tools
    from twobyteasr.plugins import shader_plugins as shaders
    from twobyteasr.projects.studio_project import save_project,load_project
    from twobyteasr.studio import plugin_manager_ui as plugins
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_edit_sequence import ensure_edit_sequence,sequence_of
    app=QApplication.instance() or QApplication([]);page=SubtitleStudioPage();project,pixels=tiny_project
    page.project=project;page.project_path=tmp_path/'sample.2byteproj';ensure_edit_sequence(project)
    sequence_of(project).video_track_locked=False
    page.cue_model.set_project(project);page.timeline.set_project(project)
    def select(): page.timeline.selected_video_track_id='v';page.timeline.selected_video_clip_id='clip';page.timeline.selected_segment_ids={'clip'}
    def effects(): return page.project.video_tracks[0].clips[0].effects
    def screenshot(widget,name):
        folder=os.environ.get('W2D_QA_DIR')
        if folder:
            assert app.platformName()=='windows' and widget.winId()
            assert widget.grab().save(str(Path(folder)/name))
    monkeypatch.setattr(shaders,'search_roots',lambda:(tmp_path,)); sample_cube(tmp_path/'Cross.cube')
    monkeypatch.setattr(bunny_chat,'current_page',lambda win:'字幕工作台');window=SimpleNamespace(built_page=lambda name:page)
    tools=bunny_tools._tools();select();page.show()
    page.workspace_splitter.show()  # no project was opened; the 调色 page lives in the workspace
    try:
        page.show_tool_panel('color');app.processEvents();panel=page._color_panel  # 2026-12-03: 调色 is a tool panel page
        assert panel.isVisible() and not panel.isWindow() and list(panel.sections)==['basic','wheels','looks','curves','hsl','lut']
        assert len(panel.wheels)==4 and len(panel.basic)==10 and len(panel.hues)==6
        panel.basic['exposure'][1].setValue(1.); assert not effects().get(color.GRADE)
        for _ in range(70):
            panel.tick();QTest.qWait(30)
            pix=panel.snapshot
            if pix is not None and max(pix.pixelColor(pix.width()-3,pix.height()//2).getRgb()[:3])>165:break
        assert pix is not None and not pix.isNull(),panel.status.text()
        np.testing.assert_allclose(pix.pixelColor(pix.width()-3,pix.height()//2).getRgb()[:3],color.grade_frame(pixels,{'exposure':1.})[24,63],atol=1)
        assert panel.wave.image and panel.histogram.counts.shape==(3,256)
        assert panel.sections['basic'].summary_text()=='曝光 +1.00'
        screenshot(panel,'color-workbench.png')
        qa=os.environ.get('W3E_COLOR_QA_DIR')
        if qa:
            panel.apply_theme('grape');page._color_window.resize(440,620);app.processEvents()
            assert panel.width()==440 and panel.grab().save(str(Path(qa)/'color-page-collapsed.png'))
            panel.sections['basic'].set_expanded(True);app.processEvents()
            assert panel.grab().save(str(Path(qa)/'color-page-basic-open.png'))
            panel.sections['basic'].set_expanded(False);panel.set_scope_mode('histogram');app.processEvents()
            assert panel.grab().save(str(Path(qa)/'color-page-histogram.png'));panel.set_scope_mode('wave')
        panel.apply('clip');assert effects()[color.GRADE]['exposure']==1,panel.status.text()
        assert page._multitrack_preview_layers(80)[0]['transition_fx']['color_pass']
        panel.history(False);assert color.GRADE not in effects();panel.history(True);assert color.GRADE in effects()
        select();panel.refresh_target();panel.populate({'saturation':-1});panel.apply('adjustment')
        assert page.project.video_tracks[-1].clips[0].effects[color.ADJUSTMENT],panel.status.text()
        assert not page.project.video_tracks[-1].clips[0].audio_enabled
        saved=tmp_path/'saved.2byteproj';save_project(page.project,saved);assert load_project(saved).video_tracks[-1].clips[0].effects[color.GRADE]['saturation']==-1
        panel.history(False);assert len(page.project.video_tracks)==1; panel.hide();select()
        plugins.open_plugins(page);app.processEvents();manager=page._color_plugin_manager  # 2026-12-03: 插件中心 lives in 「•••」
        entry=next(item for item in manager.entries if item.kind=='3D LUT');shader=shaders.BUILTINS[0]
        assert tools['apply_color_lut'].edit and tools['mount_studio_plugin'].edit
        assert entry.id in tools['list_studio_plugins'].run(window,{'query':'Cross'})
        assert entry.name in tools['open_studio_plugin'].run(window,{'id':entry.id})
        app.processEvents();assert manager.values['strength'].isVisible()
        screenshot(manager,'plugin-center.png')
        message,record=tools['apply_color_lut'].run(window,{'id':entry.id,'strength':.5})
        assert entry.name in message and record.steps==1 and effects()[color.GRADE]['lut']['strength']==.5
        select();message,record=tools['mount_studio_plugin'].run(window,{'id':shader.id});assert record.steps==1 and effects()[color.SHADER]
        with pytest.raises(bunny_tools.ToolError):tools['mount_studio_plugin'].run(window,{'id':'does-not-exist'})
        select();assert tools['open_color_panel'].run(window,{}) and panel.isVisible()
        from fractions import Fraction
        cuts=plugins.project_sequence(page.project);assert cuts.fps==25 and len(cuts.cuts)==1
        assert plugins.import_sequence(page,cuts)==1 and len(page.project.video_tracks)==2
        assert not page.project.video_tracks[-1].clips[0].audio_enabled
        panel.history(False);assert len(page.project.video_tracks)==1
        page.project.media_pool[0].video_metadata['fps']=29.97
        assert plugins.project_rate(page.project)==Fraction(30000,1001)
    finally:
        for name in ('_color_window','_color_panel','_color_plugin_manager'):
            dialog=getattr(page,name,None)
            if dialog:dialog.hide()
        page.close_page();page.close();page.deleteLater();app.processEvents()


def test_workbench_export_button_encodes_grade(tiny_project,tmp_path,monkeypatch):
    import av
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.exports.studio_render import RenderSettings,run_render_job
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app=QApplication.instance() or QApplication([])
    import os
    from pathlib import Path
    from twobyteasr.media.media_availability import shutdown_probe_worker
    from twobyteasr.runtime_paths import INSTALL_ROOT_ENV
    from twobyteasr.system.platform_media import executable_name
    probe = shutil.which('ffprobe'); assert probe
    install = tmp_path/'media-tools'; probe_path = install/'tools'/'ffmpeg'/'bin'/executable_name('ffprobe')
    probe_path.parent.mkdir(parents=True)
    try: os.link(probe, probe_path)
    except OSError: shutil.copy2(probe, probe_path)
    shutdown_probe_worker(); monkeypatch.setenv(INSTALL_ROOT_ENV,str(install))
    monkeypatch.setattr(StudioExportWorkspace,'_populate_encoders',lambda self:None)
    page=SubtitleStudioPage();project,pixels=tiny_project
    project.video_tracks[0].clips[0].effects[color.GRADE]={'exposure':1.}
    from twobyteasr.projects.studio_project import StudioCue
    project.cues.append(StudioCue('test-title',80,240,'COLOR'));project.validate()
    page.project=project;page.project_path=tmp_path/'render.2byteproj'
    page._preview_timer.stop();page._initial_preview_timer.stop()
    try:
        page.studio_render_button.click();workspace=page.export_workspace
        assert workspace is not None and "_job" not in vars(workspace)
        ffmpeg=shutil.which('ffmpeg');assert ffmpeg;workspace.ffmpeg=ffmpeg
        output=tmp_path/'graded.mp4'
        job=workspace._job(output,RenderSettings(width=64,height=48,fps=25,audio_codec='aac',encoder='libx264',quality=0,preset='ultrafast'))
        assert 'color_plate' not in job.export_context and job.ass_path
        assert run_render_job(ffmpeg,job)==output
        with av.open(str(output)) as mux:
            assert mux.streams.video[0].codec_context.name=='h264'
            frames=[frame.to_ndarray(format='rgb24') for frame in mux.decode(video=0)]
        assert len(frames)==10
        positions=[5,16,27,38,49,60]; expected=color.grade_frame(pixels,{'exposure':1.})[24,positions]
        for frame in (frames[0],frames[-1]):np.testing.assert_allclose(frame[24,positions],expected,atol=5)
        assert np.max(np.abs(frames[3].astype('int16')-frames[0]))>8, '字幕时间内应出现新像素'
        with av.open(str(output)) as mux:
            audio=mux.streams.audio[0];samples=np.concatenate([frame.to_ndarray()[0] for frame in mux.decode(audio)],axis=-1)
            rate=audio.codec_context.sample_rate
        signal=samples[round(rate*.07):round(rate*.32)]
        frequency=np.argmax(abs(np.fft.rfft(signal*np.hanning(len(signal)))))*rate/len(signal)
        assert np.std(signal)>.02 and abs(frequency-440)<5
    finally:
        shutdown_probe_worker()
        if page.export_workspace is not None:page._close_export_workspace()
        page.close_page();page.close();page.deleteLater();app.processEvents()


def test_normal_playback_worker_raster(tiny_project):
    import threading
    from types import SimpleNamespace
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    project,pixels=tiny_project; path=project.media.path
    bgra=np.empty((48,64,4),dtype='u1');bgra[:,:,:3]=pixels[:,:,::-1];bgra[:,:,3]=255
    frame=SimpleNamespace(generation=1,path=path,pts_ms=80,requested_ms=80,epoch=0,codec_decoded_at=0.,
        decoded_at=0.,received_at=0.,published_at=0.,write_started_at=0.,costs={},pixels=bgra.tobytes(),width=64,height=48)
    lower={'exposure':1.};upper={'saturation':-1.};ready=threading.Event();results=[]
    def publish(image, rect, context):
        if len(context['layers'])==2:
            results.append(color.rgba_array(image)[:,:,:3].copy());ready.set()
    color.install_preview_painter();worker=VideoCompositionWorker(publish)
    try:
        layers=color.decorate_layers([dict(clip_id=key,path=path,generation=1,transform={},effects=fx,timeline_in_ms=0)
            for key,fx in [('base',{color.GRADE:lower}),('adjust',{color.ADJUSTMENT:True,color.GRADE:upper})]],80)
        worker.configure(dict(size=(64,48),display_rect=(0,0,64,48),base=True,layers=layers,project_ms=80))
        worker.receive('base',frame);worker.receive('adjust',frame);assert ready.wait(3)
        np.testing.assert_array_equal(results[-1],color.grade_frame(color.grade_frame(pixels,lower),upper))
    finally:
        worker.close();worker.thread.join(2);assert not worker.thread.is_alive()


def test_color_summaries_describe_collapsed_sections():
    from twobyteasr.studio.color_grading_ui import summaries
    empty=summaries({})
    assert empty==dict(wheels='未调整',basic='未调整',looks='未套用',hsl='未调整',curves='未调整',lut='未加载')
    spec={'exposure':.3,'contrast':.1,'gain':[1.2,1,1],'hsl':{'blue':[0,.2,0]},
          'curves':{'green':[[0,0],[.5,.6],[1,1]]},'lut':{'path':'C:/looks/Teal.cube','strength':.57}}
    got=summaries(spec)
    assert got['basic']=='曝光 +0.30 · 对比度 +0.10' and got['wheels']=='Gain 已调'
    assert got['hsl']=='蓝 已调' and got['curves']=='绿 已调' and got['lut']=='Teal.cube · 57%'
    assert summaries({'exposure':.3,'contrast':.1,'saturation':-.5})['basic']=='曝光 +0.30 · 对比度 +0.10 等 3 项'


def test_color_page_is_an_embeddable_tool_panel_page():
    from types import SimpleNamespace
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication,QTabWidget,QWidget
    from twobyteasr.studio import color_grading_ui as grading
    app=QApplication.instance() or QApplication([])
    page=SimpleNamespace(project=None,undo_stack=QUndoStack(),
                         timeline=SimpleNamespace(playhead_ms=0,selected_segment_ids=set(),selected_video_clip_id=None))
    tabs=QTabWidget();panel=grading.GradingPanel(page);other=QWidget()
    tabs.addTab(other,'样式');tabs.addTab(panel,'调色');tabs.resize(440,640)
    assert page._color_panel is panel and not panel.isWindow()
    try:
        tabs.show();tabs.setCurrentWidget(panel);app.processEvents()
        assert panel.timer.isActive() and panel.target.text()=='请先打开工程'
        # 2026-12-05: 基础校正, 色轮 and Looks open; the rest collapsed with a summary.
        assert [s.is_expanded() for s in panel.sections.values()]==[True,True,True,False,False,False]
        assert panel.sections['lut'].summary.isVisible() and not panel.sections['wheels'].summary.isVisible()
        assert panel.scope_mode()=='wave' and panel.scope_stack.currentWidget() is panel.wave
        # 2026-12-10 (user): 矢量 is gone; 波形 and 直方图 stay, and an old 'vector' choice shows the waveform.
        assert [button.text() for button in panel.scope_buttons.values()]==['波形','直方图'] and panel.scope_stack.count()==2
        assert not hasattr(panel,'vector')
        panel.scope_buttons['histogram'].click();assert panel.scope_stack.currentWidget() is panel.histogram
        panel.set_scope_mode('vector');assert panel.scope_mode()=='wave' and panel.scope_stack.currentWidget() is panel.wave
        panel.pin.click();app.processEvents()
        assert panel.content_layout.indexOf(panel.scope_box)==0 and panel.outer.indexOf(panel.scope_box)<0
        panel.pin.click();assert panel.outer.indexOf(panel.scope_box)==1
        panel.basic['exposure'][1].setValue(.3)
        assert panel.draft['exposure']==.3 and panel.sections['basic'].body.isVisible()
        tabs.setCurrentWidget(other);app.processEvents();assert not panel.timer.isActive()
        calls=[]
        page.show_tool_panel=lambda key:(calls.append(key),tabs.setCurrentWidget(panel))
        assert grading.open_color_panel(page) is panel and calls==['color'] and panel.timer.isActive()
    finally:
        tabs.hide();tabs.deleteLater();app.processEvents()
