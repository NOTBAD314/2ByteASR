"""Wave 3-C: desktop pixels are an explicit gate, never an offscreen fallback."""
import ctypes
import base64
import io
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont, ImageGrab
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def wait_for(predicate, timeout=7):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(.015)
    return False


def desktop_pixels(widget):
    from ctypes import wintypes
    client, origin = wintypes.RECT(), wintypes.POINT()
    hwnd = wintypes.HWND(int(widget.winId()))
    assert ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(client))
    assert ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(origin))
    bounds = (origin.x, origin.y, origin.x+client.right, origin.y+client.bottom)
    try:
        return ImageGrab.grab(bounds, include_layered_windows=True, all_screens=True).convert('RGB')
    except OSError:
        import io
        graph = (f'gfxcapture=monitor_idx=0:capture_cursor=0,hwdownload,format=bgra,'
                 f'crop={client.right}:{client.bottom}:{origin.x}:{origin.y}')
        shot = subprocess.run([shutil.which('ffmpeg'),'-v','error','-f','lavfi','-i',graph,'-frames:v','1',
                               '-f','image2pipe','-c:v','png','pipe:1'], capture_output=True, timeout=6, check=True)
        return Image.open(io.BytesIO(shot.stdout)).convert('RGB')


def text_chart(directory):
    chart = Image.new('RGB', (1920, 1080), '#183945'); draw = ImageDraw.Draw(chart)
    draw.rectangle((0, 0, 959, 204), fill='#18b456'); draw.rectangle((960, 0, 1920, 204), fill='#a65b19')
    for row, size in enumerate((52, 42, 36, 30, 26, 22, 20, 18, 16)):
        font = ImageFont.truetype('C:/Windows/Fonts/msjh.ttc', size)
        draw.text((80, 230+row*84), '调查员：穿过北港，寻找 08 号灯塔。  QUEST 08 / NORTH GATE', font=font, fill='#f2f1df')
    dialogue = ImageFont.truetype('C:/Windows/Fonts/msjh.ttc', 24)
    draw.text((960, 993), '守灯人：北港就在这里。请看第 08 号坐标。', font=dialogue, anchor='ma', fill='#f2f1df')
    png, video = directory/'chart.png', directory/'dialogue.flv'; chart.save(png)
    subprocess.run([shutil.which('ffmpeg'), '-v','error','-y','-loop','1','-i',str(png),'-f','lavfi','-i',
                    'anullsrc=r=48000:cl=stereo','-t','2','-r','25','-threads','2','-c:v','libx264',
                    '-preset','veryfast','-crf','12','-pix_fmt','yuv420p','-c:a','aac',str(video)], check=True, timeout=15)
    return video


def is_chart(image):
    red, green, blue = image.getpixel((image.width//4, image.height//8))
    return green > red + 70 and green > blue + 44


def stable_desktop_frame(widget, predicate, size=None):
    frames = []
    def sample():
        shot = desktop_pixels(widget)
        if not predicate(shot) or (size and shot.size != size):
            frames.clear()
            return False
        if not frames or frames[-1].size != shot.size:
            frames[:] = [shot]
            return False
        frames.append(shot)
        return len(frames) >= 3
    assert wait_for(sample), 'no stable matching pixels on the real desktop'
    return frames[-1]


def is_dialogue_crop(image):
    rgb = np.asarray(image, dtype=int)
    return (not is_chart(image) and (np.abs(rgb-[22,55,70]).max(axis=2)<15).mean() > .45
            and (rgb.min(axis=2)>160).mean() > .002)


def clarity(image):
    gray = np.asarray(image.convert('L'), dtype=np.float64)
    height, width = gray.shape
    roi = gray[height*21//100:height*91//100, width//25:width*78//100]
    lap = roi[1:-1,:-2]+roi[1:-1,2:]+roi[:-2,1:-1]+roi[2:,1:-1]-4*roi[1:-1,1:-1]
    return float(lap.var())


@pytest.mark.skipif(not os.environ.get('W3C_DESKTOP'), reason='requires opt-in to the real Windows desktop')
def test_windows_native_desktop(tmp_path):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_source_monitor import open_source_monitor
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.design.theme_manager import apply_application_theme

    app = QApplication.instance() or QApplication([]); assert app.platformName() == 'windows'
    evidence = Path(os.environ['W3C_DESKTOP']); evidence.mkdir(exist_ok=True, parents=True)
    phase = os.environ.get('W3C_PHASE', 'after'); video = text_chart(tmp_path)
    project = SubtitleProject(StudioMedia(str(video), video.name, 2000, 'hd-chart', 1920, 1080)); project.validate()
    project.media_pool[0].video_metadata.update(width=1920, height=1080, fps=25, has_video=True)
    project.media_pool[0].audio_metadata['has_audio'] = True
    project_path = save_project(project, tmp_path/'hd.2byteproj'); apply_application_theme(app)
    page = SubtitleStudioPage(); box = app.primaryScreen().availableGeometry()
    page.resize(min(1500, box.width()-40), min(910, box.height()-90)); page.move(box.topLeft()+QPoint(12, 12))
    page.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
    page.show(); page.raise_(); page.activateWindow(); assert QTest.qWaitForWindowExposed(page, 2500)
    def act(name):  # 2026-12-03: the ruler switches live in the transport bar's 标尺 panel
        page.canvas_guides.actions[name].trigger(); app.processEvents()
    try:
        page.open_project(project_path); assert wait_for(lambda: page.project is not None)
        monitor = page.source_monitor; open_source_monitor(page, page.project.media_pool[0].asset_id)
        def loaded():
            try: return monitor.controller and monitor.controller.get_property('video-params')
            except RuntimeError: return False
        assert wait_for(loaded), monitor.status.text()
        props = {key:monitor.controller.get_property(key) for key in
                 ('path','video-params','video-out-params','osd-dimensions','current-vo','vf','scale','dscale','correct-downscaling')}
        props.update(surface_visible=monitor.surface.isVisible(), page_hwnd=int(page.winId()), surface_hwnd=int(monitor.surface.winId()),
                     foreground=ctypes.windll.user32.GetForegroundWindow(), geometry=str(monitor.surface.mapToGlobal(QPoint(0,0))))
        (evidence/f'ipc-{phase}.json').write_text(json.dumps(props,indent=2,ensure_ascii=False),encoding='utf8')
        assert wait_for(lambda: is_chart(desktop_pixels(monitor.surface))), str(props)
        source = desktop_pixels(monitor.surface); source.save(evidence/f'source-{phase}.png')
        props.update(size=source.size, dpr=monitor.surface.devicePixelRatioF(), laplacian=clarity(source))
        (evidence/f'source-{phase}.json').write_text(json.dumps(props, indent=2, ensure_ascii=False), encoding='utf8')
        assert props['video-params']['w'] == 1920 and props['video-params']['h'] == 1080
        if phase == 'before':
            return
        if phase == 'after':
            controller = monitor.controller
            assert props['current-vo'] == 'gpu-next' and props['dscale'] == 'lanczos'
            QTest.qWait(400)
            controller._send(['set_property','dscale','hermite'])
            controller._send(['set_property','dscale-antiring',0]); QTest.qWait(250)
            previous = stable_desktop_frame(monitor.surface, is_chart)
            controller._send(['set_property','dscale','lanczos'])
            controller._send(['set_property','dscale-antiring',.15]); QTest.qWait(250)
            improved = stable_desktop_frame(monitor.surface, is_chart, size=previous.size)
            assert previous.size == improved.size and is_chart(previous) and is_chart(improved)
            previous.save(evidence/'source-fit-hermite.png'); improved.save(evidence/'source-fit-lanczos.png')
            comparison = dict(size=previous.size, dpr=props['dpr'], old=clarity(previous), new=clarity(improved))
            (evidence/'clarity-ab.json').write_text(json.dumps(comparison,indent=2),encoding='utf8')
            assert comparison['new'] > comparison['old'] * 1.1, comparison
            QTest.mouseClick(monitor.pixel_view, Qt.MouseButton.LeftButton)
            assert wait_for(lambda: controller.get_property('video-unscaled') in ('yes', True))
            stable_desktop_frame(monitor.surface, is_dialogue_crop, size=previous.size).save(evidence/'source-native-1to1.png')
            QTest.mouseClick(monitor.pixel_view, Qt.MouseButton.LeftButton)
            assert wait_for(lambda: is_chart(desktop_pixels(monitor.surface)))
        assert wait_for(lambda: is_chart(desktop_pixels(page.video))), 'sequence mpv not showing chart on desktop'
        act('中心'); QTest.qWait(180)
        from ctypes import wintypes
        from twobyteasr.studio.native_video_region import Win32RegionApi
        host = int(page.video.winId())
        child = Win32RegionApi().find_child(host, page.video.controller._process.pid)
        assert child and ctypes.windll.user32.SetWindowPos(wintypes.HWND(child), None, 0, 0, 0, 0, 0x0013)
        QTest.qWait(180)
        shot = desktop_pixels(page.video); shot.save(evidence/f'rulers-{phase}.png')
        pixels = np.array(shot).astype(int); strip = pixels[shot.height//4:shot.height*3//4, shot.width//2-4:shot.width//2+5]
        visible = float(((strip[:,:,0]>210)&(strip[:,:,1]<130)&(strip[:,:,2]>150)).any(axis=1).mean())
        assert visible > .85
        assert is_chart(shot)
        (evidence/'rulers-after.json').write_text(json.dumps(dict(raised_mpv_child=True,
            visible_center_fraction=visible), indent=2), encoding='utf8')
        overlay = page.canvas_guides
        assert overlay.isWindow() and overlay.isVisible()
        dpr = overlay.devicePixelRatioF()
        ticks = pixels[:round(overlay.gutter*dpr), round(overlay.gutter*dpr):]
        assert ((ticks.min(axis=2)>130).any(axis=0)).sum() > 18, 'missing real ruler graduations'
        left = Qt.MouseButton.LeftButton
        QTest.mouseClick(page.ruler_button, left); assert wait_for(overlay.menu.isVisible); overlay.menu.close()
        act('shown'); assert not overlay.isVisible()
        act('percent'); assert overlay.percent and overlay.isVisible()
        act('中心'); assert not overlay.preset_active('中心')
        for label in ('B站安全区', '抖音安全框'):
            act('shown'); act(label)
            assert overlay.isVisible() and overlay.preset_active(label)
            QTest.qWait(120); safe = np.asarray(desktop_pixels(page.video)).astype(int)
            assert ((safe[:,:,0]<110)&(safe[:,:,1]>195)&(safe[:,:,2]>195)).sum() > shot.width
            act(label); assert not overlay.preset_active(label)
        for start, end in ((QPoint(45,4),QPoint(45,55)), (QPoint(4,65),QPoint(75,65))):
            QTest.mousePress(overlay, left, pos=start); QTest.mouseMove(overlay,end); QTest.mouseRelease(overlay,left,pos=end)
        assert [line.axis for line in overlay.guides] == ['y','x']
        act('snap'); assert not overlay.magnet
        act('snap'); assert overlay.magnet
        page.move(page.pos()+QPoint(11,9)); page.resize(page.width()-22,page.height()-12)
        assert wait_for(lambda: overlay.geometry().topLeft() == page.video.mapToGlobal(QPoint()) and overlay.size()==page.video.size())
        page.showMinimized(); assert wait_for(lambda: not overlay.isVisible())
        page.showNormal(); assert wait_for(overlay.isVisible)
        page.video.parentWidget().hide(); assert wait_for(lambda: not overlay.isVisible())
    finally:
        page.close_page(); page.hide(); QTest.qWait(350); page.deleteLater(); app.processEvents()


@pytest.fixture(scope='module')
def scene_film(tmp_path_factory):
    from twobyteasr.providers.nex_multimodal import media_tool
    directory = tmp_path_factory.mktemp('eight-scenes')
    font_file = Path(os.environ.get('WINDIR', ''))/'Fonts/msyh.ttc'
    font = ImageFont.truetype(str(font_file), 21) if font_file.exists() else ImageFont.load_default()
    for index, color in enumerate(('#194046', '#64738a', '#765438', '#922a47', '#385f75', '#624876', '#268260', '#493d55')):
        image = Image.new('RGB', (320, 180), color)
        draw = ImageDraw.Draw(image)
        draw.rectangle((9, 103, 310, 168), fill='#141c27')
        draw.text((20, 111), '地点：北港' if font_file.exists() else 'North Gate', font=font, fill='white')
        draw.text((20, 142), f'NORTH GATE    /    SCENE 0{index+1}', fill='#e2cb76')
        image.save(directory/f'scene-{index:02}.png')
    film = directory/'north-gate.mp4'
    subprocess.run([media_tool('ffmpeg'), '-nostdin', '-v', 'error', '-framerate', '1/8', '-i',
                    str(directory/'scene-%02d.png'), '-vf', 'fps=2', '-t', '64', '-pix_fmt', 'yuv420p',
                    '-c:v', 'libx264', '-threads', '2', str(film)], check=True, capture_output=True, timeout=15)
    return film


def test_long_selection_deduplicates_batches_and_preserves_dense_cues(scene_film, tmp_path):
    from twobyteasr.providers import nex_multimodal as nex
    from twobyteasr.recognition import visual_context as vc
    from twobyteasr.studio import visual_context_ui as ui
    spans = (vc.PictureSpan('clip', str(scene_film), 10_000, 74_000, 0, 64_000),)
    scope = ui._Scope(10_000, 74_000, spans, vc.media_stamp(spans))
    cues = [vc.CueSnapshot(f'line-{index}', f'北港 {index}', 10_000+index*160, 10_140+index*160) for index in range(33)]
    cues.append(vc.CueSnapshot('tail', '终点北港', 68_000, 71_000))
    anchors, batch = ui.prepare_analysis(scope, cues, tmp_path, True, 2000, Event(), lambda _: None)
    try:
        assert isinstance(batch, nex.SheetBatch) and len(batch.entries) == 3
        assert [frame.time_ms for frame in anchors.frames] == list(range(10_000, 74_000, 8000))
        assert all(frame.last_ms > frame.time_ms for frame in anchors.frames)
        assert {cue.id for cue in anchors.cues} == {cue.id for cue in cues}
        assert [len(part.cues) for part, _ in batch.entries] == [24, 9, 1]
        for part, stored in batch.entries:
            request = stored.load()
            assert 0 < len(request.body) == stored.size <= 10*1024*1024
            assert request.frame_times == tuple(frame.time_ms for frame in part.frames)
            contents = json.loads(request.body)['messages'][0]['content']
            assert [item['type'] for item in contents] == ['text', 'image_url']
            assert 'terms' in contents[0]['text'] and nex.clock(part.frames[-1].time_ms) in contents[0]['text']
            header, data = contents[1]['image_url']['url'].split(',', 1)
            assert header == 'data:image/jpeg;base64'
            with Image.open(io.BytesIO(base64.b64decode(data, validate=True))) as sheet:
                sheet.load()
                assert sheet.width >= 640 and sheet.format == 'JPEG'
        stored = batch.entries[-1][1]
        stored.path.write_bytes(b'X'+stored.load().body[1:])
        with pytest.raises(ValueError, match='不一致'):
            stored.load()
        with pytest.raises(nex.RequestBudgetError):
            batch.add(anchors, nex.PreparedRequest(b'x'*(nex.MAX_BODY_BYTES+1), 'sheet'))
    finally:
        batch.close()
    assert not list(tmp_path.glob('nex-send-*'))


@pytest.mark.parametrize('mode', ['cancel','failure','stale'])
def test_batch_stops_before_next_send(tmp_path, mode):
    from twobyteasr.providers import nex_multimodal as nex
    from twobyteasr.recognition import visual_context as vc
    from twobyteasr.recognition.visual_ocr import ScanCancelled
    from twobyteasr.studio import visual_context_ui as ui
    batch, stop, sent = nex.SheetBatch(tmp_path), Event(), []
    part = vc.CloudScope((), ())
    for index in range(3):
        batch.add(part, nex.PreparedRequest(str(index).encode(), 'sheet'))
    def authorize(_):
        if mode == 'stale' and sent:
            raise ValueError('目的地已变化')
    def complete(packet):
        sent.append(packet.body)
        if mode == 'cancel':
            stop.set()
        if mode == 'failure' and len(sent) == 2:
            raise RuntimeError('模拟传输失败')
        return '{"terms": []}'
    args = (SimpleNamespace(complete=complete), part, batch, stop, lambda _: None, authorize)
    if mode == 'cancel':
        with pytest.raises(ScanCancelled):
            ui.send_analysis(*args)
        assert sent == [b'0']
    else:
        *_, note = ui.send_analysis(*args)
        assert sent == ([b'0', b'1'] if mode == 'failure' else [b'0'])
        assert '1/3' in note and '后续未发送' in note
    assert not list(tmp_path.glob('nex-send-*'))


def test_whole_film_panel_key_consent_and_evidence(scene_film, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMenu, QMessageBox
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack
    from twobyteasr.providers import llm_config, nex_multimodal as nex
    from twobyteasr.recognition import visual_ocr as ocr
    from twobyteasr.studio import visual_context_ui as ui
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    apply_application_theme(app)
    endpoint = 'https://nex-fixture.invalid/v1'
    configured, calls, key_reads, setup, seek, confirmations = [], [], [], [], [], []
    settings = {'models': {'qwen_asr_api_provider':'mosi_moss_pro', 'qwen_asr_api_url':endpoint}}
    monkeypatch.setattr(ui, '_settings', lambda: settings)
    def read_key(provider, base):
        key_reads.append((provider, base))
        return ('not-a-live-key' if configured else '', 'test')
    monkeypatch.setattr(llm_config, 'read_asr_api_key', read_key)
    def complete(client, packet):
        assert client.endpoint == endpoint+'/chat/completions' and client._key == 'not-a-live-key'
        calls.append((packet.frame_times, len(packet.body)))
        term = dict(term='北港', evidence='地点：北港', frame='F01', confidence=.93)
        return json.dumps(dict(terms=[term, term, dict(term, frame='F99'), dict(term, confidence=2),
                                      dict(term, term='误读', evidence='无关内容')]), ensure_ascii=False)
    monkeypatch.setattr(nex.NexMultimodalClient, 'complete', complete)
    from twobyteasr.recognition import visual_ocr_runtime
    monkeypatch.setattr(visual_ocr_runtime, 'status', lambda: 'unsupported')     # no first-use download question
    monkeypatch.setattr(ocr, 'select_backend', lambda _: SimpleNamespace(cache_id='fixture-card', name='fixture OCR',
                        languages=('zh',), recognize=lambda *_: (ocr.OcrLine('地点：北港', .91),), close=lambda: None))
    project = SubtitleProject(StudioMedia(str(scene_film), duration_ms=64_000),
        cues=[StudioCue('p1', 0, 1600, '我去了北岗'), StudioCue('p2', 49_000, 51_000, '离开北岗')],
        render_settings={'_cue_domain': 'timeline'})
    project.media_pool = [MediaAsset('film', str(scene_film), duration_ms=64_000)]
    project.video_tracks = [VideoTrack('V1', '主画面', clips=[VideoClip('full', 'film', 0,64_000,0,64_000)])]
    page = SubtitleStudioPage(); page.project, page.project_path = project, tmp_path/'evidence.2byteproj'
    page.timeline.set_project(project)
    monkeypatch.setattr(page, '_seek', seek.append)
    def open_setup(provider, kind):
        setup.append((provider, kind)); configured.append(True)
    monkeypatch.setattr(page, '_open_api_setup_guide', open_setup, raising=False)
    menu = page.findChild(QMenu, 'cueAiMenu')
    panel = ui.VisualContextDialog(page, cache=tmp_path/'cache')
    use_desktop = bool(os.environ.get('W3C_DESKTOP'))
    if use_desktop:
        assert app.platformName() == 'windows'
        screen = app.primaryScreen().availableGeometry()
        panel.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        panel.resize(min(screen.width()-36, 940), min(screen.height()-60, 600))
        panel.move(screen.topLeft()+QPoint(12,12))
    panel.show(); panel.raise_(); panel.activateWindow()
    assert QTest.qWaitForWindowExposed(panel, 2000)
    timer = QTimer(panel)
    decision = [QMessageBox.StandardButton.Cancel]
    def answer_modal():
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox) and box.windowTitle() == '确认发送给 Nex-N2.6':
            confirmations.append((box.text(), box.defaultButton() == box.button(QMessageBox.StandardButton.Cancel), len(calls)))
            box.button(decision[0]).click()
    timer.timeout.connect(answer_modal); timer.start(30)
    left = Qt.MouseButton.LeftButton
    try:
        menu.aboutToShow.emit(); assert '未配置' in page.ai_visual_nex_action.caption and '未配置' in panel.key_state.text()
        panel.start.setValue(4); panel.end.setValue(11)
        panel.scope_box.setCurrentIndex(1)
        assert not panel.start.isEnabled() and (panel.start.value(), panel.end.value()) == (0, 64)
        panel.scope_box.setCurrentIndex(0)
        assert panel.start.isEnabled() and (panel.start.value(), panel.end.value()) == (4, 11)
        panel.scope_box.setCurrentIndex(1); panel.media.setCurrentIndex(1)
        QTest.mouseClick(panel.deep, left)
        assert panel.stop is None and '未发送' in panel.status.text() and not calls
        QTest.mouseClick(panel.key_setup, left); menu.aboutToShow.emit()
        assert setup == [('mosi_moss_pro','asr')] and '已就绪' in page.ai_visual_nex_action.caption
        # 2026-12-08: the header shows the short state; the sentence is its tooltip
        assert panel.key_state.text() == 'Nex 已就绪' and '复用 MOSS Key' in panel.key_state.toolTip()
        assert not panel.key_setup.isVisibleTo(panel)
        page.ai_visual_moss_setup_action.trigger(); assert setup[-1] == ('mosi_moss_pro','asr') and len(setup) == 2
        QTest.mouseClick(panel.deep, left); assert wait_for(lambda: panel.stop is None, 12)
        assert not calls and len(confirmations) == 1 and not list(panel.cache.glob('nex-send-*'))
        decision[0] = QMessageBox.StandardButton.Yes
        QTest.mouseClick(panel.deep, left); assert wait_for(lambda: panel.stop is None, 12)
        assert len(confirmations) == 2 and all(default and sent == 0 and '分 2 个请求' in text and endpoint in text
                                               for text, default, sent in confirmations)
        assert len(calls) == 2 and f'共 {sum(size for _, size in calls):,} 字节' in confirmations[-1][0]
        assert all(0 < size <= nex.MAX_BODY_BYTES for _, size in calls)
        assert {pair for pair in key_reads} == {('mosi_moss_pro',endpoint)}
        assert [row.term for row in panel.terms] == ['北港'] and panel.terms[0].observations == 2
        assert [hit.frame.time_ms for hit in panel.terms[0].hits] == [0, 48_000]
        assert '2/2' in panel.status.text() and not list(panel.cache.glob('nex-send-*'))
        QTest.mouseClick(panel.scan, left); assert wait_for(lambda: panel.stop is None, 12)
        panel.tabs.setCurrentIndex(2)
        listing = panel.lists[2]; listing.setCurrentRow(0)
        item = listing.item(0); card = panel.terms[0]
        assert listing.count() == 1 and card.observations == 8 and len(card.hits) == 10
        assert not item.icon().isNull() and all(tag in item.text() for tag in ('北港','8 次','本地 OCR','Nex-N2.6','93%'))
        which = next(index for index, hit in enumerate(card.hits) if hit.source == 'Nex-N2.6' and hit.frame.time_ms == 48_000)
        panel.occurrences.setCurrentIndex(which); panel.occurrences.activated.emit(which)
        assert '00:00:48.000' in panel.detail_meta.text() and 'Nex-N2.6' in panel.detail_meta.text()
        assert '地点：北港' in panel.detail.text() and not panel.image.pixmap().isNull()
        assert wait_for(lambda: panel.image.pixmap().deviceIndependentSize().height() <= panel.image.contentsRect().height()+1)
        QTest.mouseClick(panel.jump, left); assert seek == [48.0]
        assert [cue.text for cue in project.cues] == ['我去了北岗','离开北岗'] and page.undo_stack.count() == 0
        if use_desktop:
            QTest.qWait(200)
            directory = Path(os.environ['W3C_DESKTOP']); directory.mkdir(parents=True, exist_ok=True)
            picture = desktop_pixels(panel)
            assert (np.max(np.abs(np.asarray(picture, dtype=int)-[38,130,96]), axis=2) < 12).sum() > 100
            picture.save(directory/'nex-evidence-cards.png')
            receipt = dict(mode='offline_fixture_no_http', clip_ms=64_000, batches=[dict(frames=times, bytes=size)
                           for times, size in calls], ocr_fixture_distinct_frames=card.observations, jump_ms=48_000)
            (directory/'nex-local-batches.json').write_text(json.dumps(receipt, indent=2), encoding='utf8')
        def change_destination(client, packet):
            response = complete(client, packet)
            settings['models']['qwen_asr_api_url'] = 'https://changed.invalid/v1'
            return response
        monkeypatch.setattr(nex.NexMultimodalClient, 'complete', change_destination)
        QTest.mouseClick(panel.deep, left); assert wait_for(lambda: panel.stop is None, 12)
        assert len(calls) == 3 and '1/2' in panel.status.text() and '后续未发送' in panel.status.text()
        assert not list(panel.cache.glob('nex-send-*'))
    finally:
        timer.stop(); panel.close(); page.close_page(); page.close(); page.deleteLater(); QTest.qWait(150)
