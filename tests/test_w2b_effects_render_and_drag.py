"""Exercise Studio's native drop/undo path, Bunny receipts and decoded delivery pixels."""
from dataclasses import replace
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic, sleep
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QPushButton

from twobyteasr.acceptance.video_transition_looks_audit import make_fixture
from twobyteasr.app import bunny_tools
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.playback import video_effects_engine as engine
from twobyteasr.playback.video_effects_catalog import CATALOG
from twobyteasr.projects.studio_project import VideoTrack, load_project, save_project
from twobyteasr.studio.effects_library_ui import ROLE, Target, clip_for, entries, new_adjustment
from twobyteasr.timeline.studio_transitions import set_transition


def wait_for(predicate, seconds=8, diagnostic=None):
    deadline = monotonic() + seconds
    while not predicate() and monotonic() < deadline:
        QApplication.processEvents(); sleep(.01)
    assert predicate(), diagnostic() if diagnostic else 'timed out waiting for Studio'


@pytest.fixture(scope='module')
def sample(tmp_path_factory):
    folder = tmp_path_factory.mktemp('studio-input')
    ffmpeg = Path(shutil.which('ffmpeg'))
    from twobyteasr.system.platform_media import ffmpeg_tool
    with pytest.MonkeyPatch.context() as env:
        if not ffmpeg_tool('ffprobe').is_file():
            install = tmp_path_factory.mktemp('test-install'); tools = install/'tools/ffmpeg/bin'
            tools.mkdir(parents=True)
            for source in (ffmpeg, Path(shutil.which('ffprobe'))):
                try:
                    os.link(source,tools/source.name)
                except OSError:
                    shutil.copy2(source,tools/source.name)
            env.setenv('2BYTEASR_INSTALL_ROOT',str(install))
        yield make_fixture(folder, ffmpeg), ffmpeg


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def studio(sample, app):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    try:
        page.resize(1520, 960); page.show(); page.activateWindow()
        ready = []
        page.open_project(sample[0], skip_dirty_guard=True, on_ready=lambda:ready.append(True))
        wait_for(lambda: ready and page.project is not None, 18)
        page.video.set_paused(True); page.volume_slider.setValue(0)
        page.timeline.set_visible_window(0, 10000)
        page._show_context_panel_now(True)
        from twobyteasr.studio.tool_panel_pages import show_effects_library
        show_effects_library(page)  # 2026-12-03: the library lives inside 动效
        wait_for(lambda: getattr(page, 'effects_library', None) and page.effects_library.isVisible())
        yield page
    finally:
        page.undo_stack.setClean(); page.close_page(); page.close(); QTest.qWait(150)


def select(page, target):
    timeline = page.timeline
    timeline.selected_video_track_id, timeline.selected_video_clip_id = target.track, target.clip
    timeline.selected_segment_ids = {target.clip}; timeline.selected_transition_id = ''
    timeline.video_clip_selected.emit(target.track, target.clip)


def drop(page, key, track, at_ms):
    timeline, browser = page.timeline, page.effects_library
    browser.set_kind(CATALOG[key].kind)  # 2026-12-03: 画面效果 and 过渡 are separate 动效 segments
    browser.query.setText(key)
    item = next(browser.cards.item(index) for index in range(browser.cards.count()) if browser.cards.item(index).data(ROLE) == key)
    mime = browser.cards.mimeData([item])
    point = QPoint(round(timeline._time_to_x(at_ms)), round(timeline._video_track_rect(track).center().y()))
    args = Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
    for event in (QDragEnterEvent(QPoint(2, 2), *args), QDragMoveEvent(point, *args), QDropEvent(QPointF(point), *args)):
        QApplication.sendEvent(timeline, event)
    return event.isAccepted()


def undo(page):
    before = page.undo_stack.index()
    page.timeline.setFocus()
    QTest.keyClick(page.timeline, Qt.Key_Z, Qt.ControlModifier)
    wait_for(lambda: page.undo_stack.index() == before - 1, 1)


def test_native_browser_drop_save_and_undo(studio, tmp_path):
    page = studio; browser = page.effects_library
    assert browser.cards.count() == sum(preset.kind == 'effect' for preset in CATALOG.values())
    browser.set_kind(None); assert browser.cards.count() == len(CATALOG)
    QTest.mouseClick(browser.category,Qt.LeftButton,pos=browser.category.tabRect(1).center())
    assert 0 < browser.cards.count() < len(CATALOG)
    QTest.mouseClick(browser.category,Qt.LeftButton,pos=browser.category.tabRect(0).center())
    browser.query.setText('glitch'); assert browser.cards.count() > 1
    hovered = browser.cards.item(1)
    browser.cards.scrollToItem(hovered); QApplication.processEvents()
    viewport = browser.cards.viewport(); point = browser.cards.visualItemRect(hovered).center()
    assert viewport.rect().contains(point) and browser.cards.itemAt(point) is hovered
    QApplication.sendEvent(viewport,QMouseEvent(QEvent.MouseMove,QPointF(point),QPointF(viewport.mapToGlobal(point)),
                                               Qt.NoButton,Qt.NoButton,Qt.NoModifier))
    wait_for(lambda: browser.preview_id == hovered.data(ROLE))
    initial = browser.preview.pixmap().toImage()
    wait_for(lambda: browser.preview.pixmap().toImage() != initial)
    target = Target('V2', 'red-1'); seam = Target('V2', 'red-1', 'blue')
    baseline = page.undo_stack.index()
    assert not drop(page, 'impact_push', 'V2', 1400)
    assert not drop(page, 'jpeg_glitch', 'V1', 1400)
    assert page.undo_stack.index() == baseline
    assert drop(page, 'jpeg_glitch', 'V2', 1200)
    assert entries(page.project, target)[0]['id'] == 'jpeg_glitch'
    assert page.undo_stack.index() == baseline+1
    undo(page); assert not entries(page.project, target)
    page.undo_stack.redo(); identity = entries(page.project,target)[0]['instance']
    page._seek(1.5); wait_for(lambda: page.timeline.playhead_ms == 1500)
    browser.inspect(target, identity)
    form = browser.scroll.widget()
    editor = form.findChild(QDoubleSpinBox, 'fxParam_amount'); editor.setValue(.25)
    QTest.mouseClick(form.findChild(QPushButton,'fxKey_amount'),Qt.LeftButton)
    assert entries(page.project,target)[0]['keyframes']['amount'] == [[.5,.25]]
    assert drop(page, 'impact_push', 'V2', 3000)
    assert entries(page.project,seam)[0]['id'] == 'impact_push'
    undo(page); assert not entries(page.project,seam)
    page.undo_stack.redo(); select(page,target)
    adjustment = new_adjustment(page)
    assert drop(page,'furikake',adjustment.track,1200)
    assert entries(page.project,adjustment)[0]['id'] == 'furikake'
    undo(page); assert not entries(page.project, adjustment)
    page.undo_stack.redo()
    saved = load_project(save_project(page.project, tmp_path/'edited.2byteproj'))
    for destination in (target,seam,adjustment):
        assert entries(saved,destination) == entries(page.project,destination)
    carrier = clip_for(saved,adjustment)[1]
    assert not carrier.audio_enabled and carrier.effects['fxLayer'] == 'adjustment'
    layers = page._multitrack_preview_layers(3000)
    stages = [layer['transition_fx']['catalog'] for layer in layers if layer.get('transition_fx',{}).get('catalog')]
    assert sorted(stage['incoming'] for stage in stages if 'look' in stage) == [False,True]
    assert any(layer.get('transition_fx',{}).get('catalog',{}).get('adjustment') for layer in page._multitrack_preview_layers(1200))
    if location := os.environ.get('W2B_SCREENSHOT_DIR'):
        Path(location).mkdir(exist_ok=True, parents=True)
        browser.query.setText(''); browser.inspect(target, identity); QTest.qWait(170)
        assert page.grab().save(str(Path(location)/'studio.png'))
        assert browser.grab().save(str(Path(location)/'panel.png'))


def test_bunny_native_actions(studio):
    page = studio; target = Target('V2','red-1'); select(page,target)
    window = SimpleNamespace(pages=SimpleNamespace(currentWidget=lambda:page,widget=lambda index:None),
                             built_page=lambda name:page if name=='studio' else None)
    tools = bunny_tools._tools()
    assert 'jpeg_glitch' in tools['search_video_fx'].run(window,{'query':'JPEG Glitch'})
    assert tools['open_fx_library'].run(window,{'query':'Furikake'}) and page.effects_library.query.text()=='Furikake'
    apply = tools['apply_video_fx']; assert apply.edit
    for text, expected in [('给当前片段挂上 JPEG Glitch','jpeg_glitch'),('文字生长','text_grow'),
                           ('重力反弹','physics_3d'),('动漫贴纸','furikake'),('Jlitch','jlitch')]:
        select(page,target)
        message,record = apply.run(window,{'name':text})
        assert expected in message and entries(page.project,target)[0]['id'] == expected
        assert record and bunny_tools.undo_records([record])[0] == 1 and not entries(page.project,target)
    assert drop(page,'impact_push','V2',3000)
    message,record = apply.run(window,{'name':'换成 Film Impact Whip 转场'})
    assert 'impact_whip' in message and entries(page.project,Target('V2','red-1','blue'))[0]['id']=='impact_whip'
    assert bunny_tools.undo_records([record])[0] == 1
    select(page,target); adjustment = new_adjustment(page)
    message,record = apply.run(window,{'name':'Furikake','target':'adjustment'})
    assert adjustment.clip in message and entries(page.project,adjustment)[0]['id']=='furikake'
    assert bunny_tools.undo_records([record])[0] == 1


def test_monitor_paints_applied_clip_and_adjustment(studio):
    page = studio; target = Target('V2','red-1'); timestamp = 1200
    assert drop(page,'solid_color',target.track,timestamp)
    select(page,target); adjustment = new_adjustment(page)
    assert drop(page,'invert',adjustment.track,timestamp)
    page._seek(timestamp/1000); scene = page.video_compositor
    def ready():
        active = {row['clip_id']:row for row in scene._layers}
        for identity in (target.clip,adjustment.clip):
            runtime = scene._players.get(identity)
            if identity not in active or runtime is None or runtime.image is None or runtime.image.isNull():
                return False
            if abs(int(runtime.pts_ms)-int(active[identity]['source_ms'])) > 50:
                return False
        return abs(scene._project_ms-timestamp) <= 34
    def diagnostic():
        return {'composes_base':scene._composes_base,'monitor_ms':scene._project_ms,
                'timeline_ms':page.timeline.playhead_ms,'expected':(target.clip,adjustment.clip),
                'layers':[(row['clip_id'],row['source_ms']) for row in scene._layers],
                'frames':[(key,player.pts_ms,player.image is not None and not player.image.isNull())
                          for key,player in scene._players.items()]}
    wait_for(ready,5,diagnostic)
    scene._render_composition()
    image = scene._rendered_frames[0]
    color = CATALOG['solid_color'].defaults()['color']
    expected = engine.render_effect('invert',Image.new('RGBA',(2,2),color)).getpixel((0,0))
    assert image.pixelColor(image.width()//2,image.height()//2).getRgb() == expected
    if location := os.environ.get('W2B_SCREENSHOT_DIR'):
        Path(location).mkdir(parents=True,exist_ok=True)
        assert image.save(str(Path(location)/'monitor.png'))


def test_studio_export_button_and_persisted_queue_render_pixels(studio, sample, tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
    from twobyteasr.projects.project_range import set_range

    page, ffmpeg = studio, sample[1]
    assert drop(page, 'solid_color', 'V2', 2100)
    set_range(page.project, 2000, 2200)
    QTest.mouseClick(page.studio_render_button, Qt.LeftButton)
    wait_for(lambda: page.export_workspace is not None, 4)
    workspace = page.export_workspace
    store = RenderQueueStore(tmp_path/'queue.json')
    queue = StudioRenderQueue(ffmpeg, store=store)
    try:
        workspace.directory.setText(str(tmp_path)); workspace.filename.setText('ui-queue')
        workspace.filename_prefix.clear(); workspace.filename_suffix.clear()
        settings = RenderSettings(encoder='libx264', width=320, height=180, fps=10,
                                  preset='ultrafast', quality=12, audio_codec='none')
        monkeypatch.setattr(workspace, '_render_settings', lambda: settings)
        monkeypatch.setattr(studio_export_ui, 'get_render_queue', lambda _ffmpeg: queue)
        assert workspace.queue_button.isEnabled()
        QTest.mouseClick(workspace.queue_button, Qt.LeftButton)
        wait_for(lambda: queue.jobs(), 5)
        assert queue.jobs(), workspace.status.text()
        wait_for(lambda: queue.jobs()[0].status in ('Completed', 'Failed'), 14)
        saved = store.load(recover=False)[0]
        assert saved.status == 'Completed', saved.error
        assert engine.needs_fx_graph(saved.job.video_graph)
        assert 'fx_plate' not in saved.job.export_context
        assert saved.job.start_seconds == 2 and saved.job.duration_seconds == pytest.approx(.2)
        output = Path(saved.job.output_path)
        assert output == tmp_path/'ui-queue.mp4' and output.is_file()
        decoded = subprocess.run([str(ffmpeg), '-v', 'error', '-i', str(output), '-vf',
            'crop=2:2:(iw-2)/2:(ih-2)/2', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
            check=True, capture_output=True, timeout=10).stdout
        pixels = np.frombuffer(decoded, np.uint8).reshape(2, 2, 2, 3).astype(int)
        color = Image.new('RGB', (1, 1), CATALOG['solid_color'].defaults()['color']).getpixel((0, 0))
        assert np.abs(pixels - color).max() < 7
    finally:
        queue.stop(cancel_current=True, timeout=5)
        page._close_export_workspace()


def test_portrait_follow_source_delivers_landscape_without_changing_the_project(studio, sample, tmp_path):
    from twobyteasr.projects.project_range import set_range
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoClip
    from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract

    page, ffmpeg = studio, sample[1]
    source = tmp_path/'vertical.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
        'testsrc2=s=180x320:r=10:d=1', '-c:v', 'libx264', '-preset', 'ultrafast', str(source)],
        capture_output=True, check=True, timeout=10)
    project = SubtitleProject(media=StudioMedia(path=str(source), width=180, height=320, duration_ms=1000))
    project.validate()
    ref = project.media_pool[0]
    ref.offline = False; ref.video_metadata = dict(width=180, height=320, fps=10, has_video=True)
    ref.audio_metadata = dict(has_audio=False)
    project.video_tracks[0].enabled = False
    project.video_tracks.append(VideoTrack('V2', '竖屏', z_index=1, clips=[VideoClip('vert', ref.asset_id, 0, 1000, 0, 1000)]))
    sync_linked_av_contract(project)
    ready = []
    page.open_project(save_project(project, tmp_path/'vert.2byteproj'), skip_dirty_guard=True, on_ready=lambda:ready.append(True))
    wait_for(lambda: ready and page.project is not None, 12)
    page.video.set_paused(True)
    target = Target('V2','vert'); select(page,target)
    assert drop(page, 'portrait_blur', 'V2', 400)
    set_range(page.project, 0, 200)
    QTest.mouseClick(page.studio_render_button, Qt.LeftButton)
    wait_for(lambda: page.export_workspace is not None, 4)
    workspace = page.export_workspace
    try:
        output = tmp_path/'landscape.mp4'
        requested = RenderSettings(encoder='libx264', preset='ultrafast', quality=12, audio_codec='none', fps=10)
        explicit = replace(requested, width=180, height=320)
        graph = capture_video_graph(page.project)
        assert engine.portrait_output_settings(explicit, graph) is explicit
        graph['video_tracks'][-1]['clips'][0]['effects']['fxStack'][0]['enabled'] = False
        assert engine.portrait_output_settings(requested, graph) is requested
        job = workspace._job(output, settings=requested)
        assert job.export_context['caption_canvas']['output'] == [320, 180]
        assert (page.project.media.width, page.project.media.height) == (180, 320)
        assert (requested.width, requested.height) == (0, 0)
        run_render_job(str(ffmpeg), job)
        def first_rgb(path, size):
            data = subprocess.run([str(ffmpeg), '-v', 'error', '-i', str(path), '-frames:v', '1',
                '-sws_flags', 'bilinear+accurate_rnd+full_chroma_int', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True, timeout=10).stdout
            assert len(data) == size[0]*size[1]*3
            return Image.frombytes('RGB', size, data)
        actual = np.asarray(first_rgb(output, (320,180))).astype(float)
        expected = np.asarray(engine.render_effect('portrait_blur', first_rgb(source,(180,320))).convert('RGB')).astype(float)
        assert actual[:, :80].max() > 180 and np.abs(actual-expected).mean() < 8
        assert 'fx_plate' not in job.export_context

        import av
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QTransform
        from twobyteasr.playback.video_decode_worker import display_bgra
        with av.open(str(source)) as container:
            width, height, data = display_bgra(next(container.decode(video=0)), 1, (180,320))
        decoded = QImage(data,width,height,width*4,QImage.Format.Format_ARGB32)
        preview_layer = next(layer for layer in page._multitrack_preview_layers(0) if layer['clip_id']=='vert')
        stage = preview_layer['transition_fx']['catalog']
        result, _, _ = engine.paint_source(None,(320,180),decoded,QRectF(),QTransform(),stage)
        preview_pixels = np.asarray(engine.from_qimage(result).convert('RGB')).astype(float)
        assert np.abs(preview_pixels-expected).mean() < 1
        irregular = np.asarray(engine.from_qimage(decoded)).copy()
        irregular[:,-4:] = (40,80,50,113); irregular[::2,-2:] = (0,0,0,255)
        result, _, _ = engine.paint_source(None,(320,180),engine.to_qimage(Image.fromarray(irregular)),
                                            QRectF(),QTransform(),stage)
        assert np.abs(np.asarray(engine.from_qimage(result).convert('RGB')).astype(float)-expected).mean() < 1
        for protected in ({'redactions':[{}]}, {'chromaKey':{'enabled':True}}):
            stage = engine.stage_effects(dict(fxStack=[{'id':'portrait_blur'},{'id':'datamosh'}], **protected),
                                         (0,1000), [], {}, 0, source=source)['catalog']
            assert not {'portrait_source','history'}.intersection(stage)
    finally:
        page._close_export_workspace()


def test_decode_trimmed_export_against_shared_pixels(app,sample,tmp_path):
    path, ffmpeg = sample; project = load_project(path)
    left, right = (clip_for(project,Target('V2',key))[1] for key in ('red-1','blue'))
    colors = '#e21923','#1657d2'
    for clip,color in zip((left,right),colors):
        clip.effects = {'fxStack':[{'id':'solid_color','params':{'color':color}}]}
    carrier = replace(left,id='adjust',source_in_ms=0,source_out_ms=6000,timeline_in_ms=0,timeline_out_ms=6000,
                      audio_enabled=False,effects={'fxLayer':'adjustment','fxStack':[{'id':'invert'}]})
    project.video_tracks.append(VideoTrack('V3','adjustment',[carrier],z_index=2))
    record = set_transition(project,'video','V2','red-1','blue','seam',500)
    record['look'] = {'id':'impact_push','params':{},'keyframes':{}}
    graph = capture_video_graph(project)
    job = RenderJob(str(path.parent/'red.mp4'),'',str(tmp_path/'delivered.mp4'),RenderSettings(encoder='libx264',
        width=160,height=90,fps=10,preset='ultrafast',quality=12,audio_codec='none'),start_seconds=2.8,
        duration_seconds=.4,video_graph=graph)
    from io import BytesIO
    from twobyteasr.exports.effect_stream import prepared_effect_job
    from twobyteasr.exports.video_export import composed_stream_feeder
    progress = []
    with prepared_effect_job(ffmpeg,job,cancelled=None,progress=progress.append) as prepared:
        assert prepared.video_graph['audio_mix']==graph['audio_mix']
        stream=BytesIO()
        composed_stream_feeder(prepared)(stream)
        plate=np.frombuffer(stream.getbuffer(),np.uint8).reshape(-1,90,160,4)[:,:,:,2::-1].astype(float)
    assert progress[-1]['frame']=='4' and len(job.video_graph['video_tracks'])==3
    def frames(filename):
        raw = subprocess.run([str(ffmpeg),'-v','error','-i',str(filename),'-f','rawvideo','-pix_fmt','rgb24','-'],
                             capture_output=True,check=True,timeout=10).stdout
        return np.frombuffer(raw,np.uint8).reshape(-1,90,160,3).astype(float)
    first,second = (Image.new('RGBA',(160,90),color) for color in colors)
    expected = np.stack([np.asarray(engine.render_effect('invert',engine.render_transition('impact_push',first,second,phase)))[:,:,:3]
                         for phase in (.1,.3,.5,.7)])
    assert np.abs(plate-expected).mean(axis=(1,2,3)).max() < 4
    run_render_job(str(ffmpeg),job)
    delivery = frames(job.output_path)
    assert delivery.shape == plate.shape and np.abs(delivery-plate).mean(axis=(1,2,3)).max() < 5
