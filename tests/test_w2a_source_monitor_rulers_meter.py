"""Wave 2-A workbench tests. All media and settings are disposable fixtures."""
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_studio_source_monitor_ui import page as workbench
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def project_at(path, duration=6000):
    project = SubtitleProject(StudioMedia(str(path), path.name, duration, 'fixture', 320, 180))
    project.validate()
    return project


@pytest.mark.parametrize(('kind', 'second', 'last'), [('matte', '', (255, 0, 0)), ('matte', '#0000ff', (0, 0, 255)),
                                                       ('adjustment', '', (0, 0, 0, 0))])
def test_generator_media_and_one_undo(app, tmp_path, kind, second, last):
    project = project_at(tmp_path / 'primary.mp4')
    stack = QUndoStack(); count = len(project.media_pool)
    spec = GeneratorSpec(kind, '#ff0000', second, width=64, height=32)
    cmd = CreateGeneratorCommand(project, spec, 100, directory=tmp_path); stack.push(cmd)
    assert len(project.media_pool) == count+1 and stack.count() == 1
    import av
    with av.open(cmd.asset.canonical_source) as media:
        assert media.duration == spec.duration_ms * 1000
        pixels = next(media.decode(video=0)).to_ndarray(format='rgba')
        assert tuple(pixels[10, 63]) == (last if kind == 'adjustment' else (*last, 255))
        if kind == 'matte': assert tuple(pixels[10, 0]) == (255, 0, 0, 255)
    instance = next(c for t in project.video_tracks for c in t.clips if c.asset_id == cmd.asset.asset_id)
    assert (instance.timeline_in_ms, instance.timeline_out_ms) == (100, 5100)
    stack.undo(); assert len(project.media_pool) == count
    assert not any(c.asset_id == cmd.asset.asset_id for t in project.video_tracks for c in t.clips)
    stack.redo(); assert len(project.media_pool) == count+1


def test_guides_drag_edit_lock_snap_and_restore(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtWidgets import QMenu
    from twobyteasr.studio.canvas_rulers_guides import CanvasRulers
    project = project_at(tmp_path/'test.mp4')
    host = QWidget(); host.resize(401, 201); host.show()
    rulers = CanvasRulers(host); rulers.bind(project); app.processEvents()
    assert rulers.isHidden()  # 2026-12-04: off until asked for
    rulers.set_requested(True, remember=False); app.processEvents()
    left = Qt.MouseButton.LeftButton
    for start, end in ((QPoint(95, 4), QPoint(94, 60)), (QPoint(4, 85), QPoint(140, 85))):
        QTest.mousePress(rulers, left, pos=start); QTest.mouseMove(rulers, end); QTest.mouseRelease(rulers, left, pos=end)
    assert [(g.axis, g.fraction) for g in rulers.guides] == [('y', .3), ('x', .35)]
    assert rulers.snap(143, 61, 400, 200) == (140, 60)
    assert rulers.snap(148, 90, 400, 200) == (148, 90)
    assert rulers.snap(202, 98, 400, 200) == (200, 100)
    rulers.percent = True
    QTest.mouseDClick(rulers, left, pos=QPoint(140, 85)); pos = QPoint(100, 85)
    card = rulers._editor  # the app's own small card, not the Windows input box
    assert card is not None and card.field.text() == '35' and card.unit.text() == '%'
    card.field.setText('25'); card.accept(); app.processEvents()
    assert rulers.guides[1].fraction == .25 and rulers._editor is None
    menu_event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, rulers.mapToGlobal(pos))
    choice = ['锁定']
    class TestMenu:
        def __init__(self, parent): self.native = QMenu(parent)
        def addAction(self, title): return self.native.addAction(title)
        def addSeparator(self): return self.native.addSeparator()
        def exec(self, *_): return next(action for action in self.native.actions() if action.text() == choice[0])
    monkeypatch.setattr('twobyteasr.design.studio_theme.create_studio_menu', TestMenu)
    rulers.contextMenuEvent(menu_event)
    QTest.mousePress(rulers, left, pos=pos); QTest.mouseRelease(rulers, left, pos=QPoint(200, 85))
    assert rulers.guides[1].locked and rulers.guides[1].fraction == .25
    choice[0] = '解锁'; rulers.contextMenuEvent(menu_event); choice[0] = '删除这条参考线'
    rulers.contextMenuEvent(menu_event); assert len(rulers.guides) == 1
    for name in ('中心', 'B站安全区', '抖音安全框', '中心'): rulers.preset(name)
    saved = [(g.key, g.fraction) for g in rulers.guides]; assert len(saved) == 9
    rulers.bind(None); rulers.bind(project); assert [(g.key, g.fraction) for g in rulers.guides] == saved
    host.close()



@pytest.fixture
def stereo_fixture(tmp_path):
    import numpy as np
    import wave
    from twobyteasr.studio.live_audio_meter import RATE
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    ffmpeg = studio_ffmpeg_path()
    if not ffmpeg.is_file(): pytest.skip('Local FFmpeg not available')
    seconds = 4; phase = np.sin(np.arange(RATE*seconds)*2*np.pi*1000/RATE)
    pcm = np.column_stack((phase*.12, phase*.03))
    starts = (16382, 40000, 150001); lengths = (5, 1, 3)
    for idx, (first, length) in enumerate(zip(starts,lengths)):
        pcm[first:first+length, idx%2] = .999 if idx%2==0 else -.999
    source = tmp_path/'stereo.wav'
    with wave.open(str(source),'wb') as handle:
        handle.setparams((2,2,RATE,0,'NONE','')); handle.writeframes((pcm*32767).round().astype('<i2').tobytes())
    project = project_at(source, seconds*1000); project.media_pool[0].audio_metadata['has_audio'] = True
    return project, ffmpeg, source, starts, lengths


def test_pcm_threshold_across_buffers_and_peak_latch(app):
    import numpy as np
    from twobyteasr.studio.live_audio_meter import CLIP, ClipIndex, PeakDisplay
    indexed = ClipIndex(); equal = np.float32(CLIP); below = np.nextafter(equal, np.float32(0))
    indexed.feed(np.array([[below,0],[equal,0]],dtype='f4')); indexed.feed(np.array([[0,-equal],[0,0],[0,-1]],dtype='f4'))
    assert list(indexed.starts) == [1,4] and list(indexed.ends) == [3,5]
    display = PeakDisplay(); display.sample((equal,.25), -20., -22., now=1.)
    assert display.clipped and display.peaks[1] == pytest.approx(-12.0412,abs=.001)
    display.sample((.125,.125), -21., -22., now=1.6); assert display.hold[0] > -1
    display.sample((.125,.125), -22., -22., now=2.1); assert display.hold[0] < -18 and display.clipped
    display.show(); QTest.mouseClick(display, Qt.MouseButton.LeftButton); assert not display.clipped; display.close()


def ebu_reference(ffmpeg, file):
    import re, subprocess
    result = subprocess.run([str(ffmpeg),'-hide_banner','-nostdin','-i',str(file),'-af','ebur128=peak=true','-f','null','-'],
                            capture_output=True,timeout=8,check=True).stderr.decode('utf-8','replace')
    return tuple(float(re.findall(pattern,result)[-1]) for pattern in
                 (r'\bS:\s*([-\d.]+)',r'\bI:\s*([-\d.]+) LUFS',r'Peak:\s*([-\d.]+) dBFS'))


def test_project_mix_lufs_and_60hz_windows(stereo_fixture):
    import queue
    from twobyteasr.studio.live_audio_meter import freeze_mix, stream_meter, Task
    project, ffmpeg, source, _, _ = stereo_fixture
    records = queue.SimpleQueue(); stream_meter(ffmpeg,freeze_mix(project),0.,Task(),records)
    frames = [records.get_nowait() for _ in range(records.qsize())]; assert len(frames)==240
    assert [row[0] for row in frames[:4]]==[0,17,33,50]
    assert frames[0][1][0]/frames[0][1][1] == pytest.approx(4.,abs=.015)
    short, integrated, _ = ebu_reference(ffmpeg,source)
    assert frames[-1][2:] == pytest.approx((short,integrated),abs=.15)


def test_full_scan_true_peak_and_nondestructive_undo(app, stereo_fixture, tmp_path):
    import hashlib, json, os
    from twobyteasr.studio.live_audio_meter import ApplyLimitedMaster, RATE, Task, freeze_mix, render_limited, scan_mix
    project, ffmpeg, source, starts, lengths = stereo_fixture
    digest = hashlib.sha256(source.read_bytes()).hexdigest(); project.studio_state['project_gain_db'] = 4.
    project.video_tracks[0].soloed = True; project.studio_state['audio_solo_track_ids'] = ['V1']
    mix = freeze_mix(project); events = scan_mix(ffmpeg,mix,Task())
    assert list(events.starts)==list(starts); assert list(events.ends)==[s+n for s,n in zip(starts,lengths)]
    assert events.frames == 4*RATE and max(events.peaks)>1.5
    path, peak = render_limited(ffmpeg,mix,tmp_path/'output',Task()); independent = ebu_reference(ffmpeg,path)
    assert peak<=-1. and independent[2]<=-1. and not list(path.parent.glob('*.part.wav'))
    stack = QUndoStack(); command = ApplyLimitedMaster(project,path,mix[0]); stack.push(command)
    assert {seg['source_path'] for seg in freeze_mix(project)[1]} == {str(path)}
    assert not list(scan_mix(ffmpeg,freeze_mix(project),Task()).starts)
    stack.undo(); assert freeze_mix(project)==mix and hashlib.sha256(source.read_bytes()).hexdigest()==digest
    assert project.video_tracks[0].soloed and project.studio_state['audio_solo_track_ids'] == ['V1']
    assert project.studio_state['project_gain_db'] == 4.
    stack.redo(); assert {seg['source_path'] for seg in freeze_mix(project)[1]}=={str(path)}
    if folder := os.environ.get('W2A_EVIDENCE'):
        (Path(folder)/'audio-metrics.json').write_text(json.dumps(dict(frames=events.frames, starts=list(events.starts),
            peak_dbtp=peak, independent_peak=independent[2], source_reference=ebu_reference(ffmpeg,source),
            tested_frames_per_second=60, source_unchanged=True),indent=2),encoding='utf-8')

def test_workbench_headed_source_pixels(app, tmp_path):
    import json
    import os
    import shutil
    import subprocess
    import time
    import ctypes
    from ctypes import wintypes
    from scripts.capture_process_window import print_window
    from PySide6.QtCore import QRect
    from twobyteasr.app.bunny_errands import BunnyErrands
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio.studio_source_monitor import open_source_monitor
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_media_pool import add_media_asset

    if app.platformName() != 'windows':
        pytest.skip('explicit Windows desktop run required for native mpv pixels')
    ffmpeg = shutil.which('ffmpeg')
    assert ffmpeg, 'requires real ffmpeg and mpv'
    evidence = Path(os.environ.get('W2A_EVIDENCE', tmp_path)); evidence.mkdir(exist_ok=True)
    files = []
    for label, size, color in [('landscape', '320x180', '0x16c060'), ('portrait', '180x320', '0xe04494')]:
        source = tmp_path / (label + '.mp4'); files.append(source)
        subprocess.run([ffmpeg,'-v','error','-f','lavfi','-i',f'color=c={color}:s={size}:r=30:d=4',
                        '-f','lavfi','-i','sine=frequency=437:sample_rate=48000:duration=4',
                        '-threads','1','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest',str(source)],
                       check=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    project = project_at(files[0], 4000)
    project.media_pool[0].video_metadata.update(width=320,height=180,fps=30,has_video=True)
    project.media_pool[0].audio_metadata['has_audio'] = True
    add_media_asset(project, files[1], fingerprint='portrait',duration_ms=4000,
                    video_metadata=dict(has_video=True,width=180,height=320,fps=30),audio_metadata=dict(has_audio=True))
    path = save_project(project, tmp_path/'layout.2byteproj')
    from twobyteasr.design.theme_manager import apply_application_theme
    apply_application_theme(app)
    page = SubtitleStudioPage(); screen = app.primaryScreen(); available = screen.availableGeometry()
    page.resize(min(1500,available.width()-30),min(920,available.height()-65)); page.move(available.topLeft()+QPoint(8,12))
    page.show(); page.raise_(); page.activateWindow(); QTest.qWaitForWindowExposed(page,2000)
    records = {}
    try:
        page.open_project(path)
        deadline = time.monotonic()+8
        while page.project is None and time.monotonic()<deadline: QTest.qWait(40)
        assert page.project is not None, "Studio did not bind the temporary project"
        panel = page.media_pool_panel
        page.context_stack.setCurrentWidget(page.context_drawer)
        page.context_drawer.setCurrentIndex(page.media_pool_tab_index)
        # 2026-12-03 (合并版 ③): one tool row inside the 素材 page; the type,
        # bin and colour rows left the panel top (they live in menus now).
        direct = [panel.search, panel.filter_button, panel.thumbnail_button, panel.list_button, panel.plus_button]
        def tray_visible():
            return [widget.isVisible() and page.context_panel.rect().contains(
                QRect(widget.mapTo(page.context_panel, QPoint()), widget.size())) for widget in direct]
        deadline = time.monotonic() + 5
        while not all(tray_visible()) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert page.context_drawer.currentIndex() == page.media_pool_tab_index
        assert all(tray_visible())
        monitor = page.source_monitor
        class Guard:
            def _studio(self): return page
            _source_controls = BunnyErrands._source_controls
        guard = Guard()
        for label in ('landscape','portrait'):
            asset = next(item for item in page.project.media_pool if item.display_name == label+'.mp4')
            open_source_monitor(page,asset.asset_id); monitor.set_boundary('in_ms',500); monitor.set_boundary('out_ms',3200)
            monitor.nudge_buttons['in_ms',1].click(); monitor.nudge_buttons['out_ms',-1].click()
            assert monitor.range_ms() == (533,3167); monitor.nudge_buttons['in_ms',-1].click(); monitor.nudge_buttons['out_ms',1].click()
            assert monitor.range_ms() == (500,3200)
            end = time.monotonic()+3
            while True:
                QTest.qWait(60)
                hwnd = int(page.winId()); frame = wintypes.RECT(); client = wintypes.POINT()
                ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(frame)); ctypes.windll.user32.ClientToScreen(hwnd,ctypes.byref(client))
                shot = print_window(hwnd,(frame.left,frame.top,frame.right,frame.bottom))
                origin = monitor.surface.mapTo(page,QPoint()); scale = page.devicePixelRatioF(); samples = []
                for ypos in (4,monitor.surface.height()//2,monitor.surface.height()-5):
                    at = origin + QPoint(monitor.surface.width()//2, ypos)
                    samples.append(shot.getpixel((round(at.x()*scale)+client.x-frame.left,round(at.y()*scale)+client.y-frame.top)))
                matches = all((green > red+45 if label=='landscape' else red > green+45) for red,green,blue in samples)
                if matches or time.monotonic()>=end: break
            desktop_match = False
            if ctypes.windll.user32.GetForegroundWindow() == hwnd:
                from PIL import ImageGrab
                panel_origin = monitor.mapTo(page, QPoint()); scale = page.devicePixelRatioF()
                left = client.x + round(panel_origin.x()*scale); top = client.y + round(panel_origin.y()*scale)
                box = (left, top, left+round(monitor.width()*scale), top+round(monitor.height()*scale))
                corners = ((box[0]+4, box[1]+4), (box[2]-4, box[3]-4))
                if all(ctypes.windll.user32.GetAncestor(ctypes.windll.user32.WindowFromPoint(wintypes.POINT(x,y)), 2) == hwnd for x,y in corners):
                    desktop = ImageGrab.grab(bbox=box, all_screens=True).convert('RGB')
                    relative = monitor.surface.mapTo(monitor, QPoint())
                    probes = [desktop.getpixel((round((relative.x()+monitor.surface.width()/2)*scale),round((relative.y()+offset)*scale)))
                              for offset in (4,monitor.surface.height()//2,monitor.surface.height()-5)]
                    desktop_match = all((green > red+45 if label=='landscape' else red > green+45) for red,green,blue in probes)
                    if desktop_match: desktop.save(evidence/('desktop-source-'+label+'.png'))
            monitor.grab().save(str(evidence/('qt-layout-'+label+'.png')))
            page.grab().save(str(evidence/('qt-workbench-'+label+'.png')))
            if matches: shot.save(evidence/('source-'+label+'.png'))
            mpv_path = evidence/('mpv-window-'+label+'.png')
            monitor.controller.screenshot_to_file(mpv_path, mode='window')
            with Image.open(mpv_path) as rendered:
                rgb = rendered.convert('RGB'); native_size = rgb.size
                native = [rgb.getpixel((rgb.width//2, ypos)) for ypos in (3,rgb.height//2,rgb.height-4)]
            origin = monitor.surface.mapTo(monitor, QPoint()); scale = monitor.devicePixelRatioF()
            with Image.open(evidence/('qt-layout-'+label+'.png')) as layout:
                composed = layout.convert('RGB')
                frame_size = (round(monitor.surface.width()*scale), round(monitor.surface.height()*scale))
                region = (round(origin.x()*scale), round(origin.y()*scale))
                composed.paste(rgb.resize(frame_size, Image.Resampling.BILINEAR), region)
                composed.save(evidence/('planes-aligned-'+label+'.png'))
            desk = monitor.content; controls = [monitor.in_edit,monitor.out_edit,*monitor.point_buttons.values(),
                *monitor.nudge_buttons.values(),*monitor.transport_buttons,*monitor.mode_buttons.values(),monitor.ruler,monitor.video_target,monitor.audio_target]
            # The ±1 nudges and the pill timecodes fold away in the narrower transport tiers.
            controls = [control for control in controls if not control.isHidden()]
            bounds = [QRect(control.mapTo(monitor,QPoint()),control.size()) for control in controls]
            # 2026-12-08: 兔白 is no longer masked against the monitor; she keeps her spots off the
            # picture and the desk instead, so every control lies inside one of her keep-out areas.
            kept_out = [QRect(widget.mapTo(page,QPoint()),widget.size()) for widget in guard._source_controls()]
            excluded = [any(area.contains(control.mapTo(page,control.rect().center())) for area in kept_out) for control in controls]
            delta = monitor.visual.mapTo(monitor,QPoint()).y()
            gap = desk.mapTo(monitor,QPoint()).y() - delta - monitor.visual.height()
            records[label] = dict(window=[page.width(),page.height()],panel=[monitor.width(),monitor.height()],
                video=[monitor.visual.width(),monitor.visual.height()],top=delta,gap=gap,pixels=samples,
                side_margins=[origin.x(), monitor.width()-origin.x()-monitor.surface.width()],
                geometry={name:[item.x(),item.y(),item.width(),item.height(),item.mapTo(monitor,QPoint()).x(),item.mapTo(monitor,QPoint()).y()]
                          for name,item in [('row',monitor.picture_row),('stack',monitor.visual),('surface',monitor.surface)]},
                matches=matches,desktop_match=desktop_match,mpv_size=native_size,mpv_samples=native,
                inside=[control.isVisible() and monitor.rect().contains(rect) for control,rect in zip(controls,bounds)],
                guarded=excluded, pool_tools_direct=tray_visible(), ready=bool(monitor.controller),status=monitor.status.text(),
                ruler=page.canvas_guides.isVisible(),meter=page.live_audio_meter.display.isVisible())
        (evidence/'headed.json').write_text(json.dumps(records,indent=2,ensure_ascii=False),encoding='utf-8')
        for label, rec in records.items():
            assert all((green > red+45 if label=='landscape' else red > green+45) for red,green,blue in rec['mpv_samples']), rec
            if os.getenv('W2A_REQUIRE_DESKTOP'): assert rec['matches'] or rec['desktop_match'], rec
            # 2026-12-10: the size grip sits between the picture and the desk.
            assert 0 <= rec['top'] < 50 and 0 <= rec['gap'] <= 6 + monitor.size_grip.height(), rec
            assert abs(rec['side_margins'][0]-rec['side_margins'][1]) <= 2, rec
            assert all(rec['inside']) and all(rec['guarded']) and all(rec['pool_tools_direct']) and rec['ruler'] and rec['meter'], rec
            width,height = rec['video']; reference = 16/9 if label=='landscape' else 9/16
            assert abs(width/height-reference) < .035
    finally:
        page.close_page(); page.hide(); QTest.qWait(300); page.deleteLater(); app.processEvents()



def test_pool_menus_bins_tags_scrub_and_generator_undo(app, workbench, monkeypatch):
    """2026-12-03 (合并版 ③): type / bin filters sit behind one icon; bins,
    tags and generated layers come from the right-click 新建 ▸ menu."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QColor, QMouseEvent
    from PySide6.QtWidgets import QColorDialog, QInputDialog
    panel = workbench.media_pool_panel; view = panel.assets; stack = workbench.undo_stack
    def items():
        return {panel.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole+1).display_name: panel.proxy.index(row, 0)
                for row in range(panel.proxy.rowCount())}
    def entries(menu):
        return {action.text(): action for action in menu.actions() if action.text() and not action.isSeparator()}
    filters = []
    monkeypatch.setattr(type(panel), '_popup', staticmethod(lambda menu, button: filters.append(menu)))
    panel.filter_button.click(); kinds = entries(filters[-1])
    assert ['全部类型', '视频', '音频', '图片', '调整图层', '色块'] == list(kinds)[:6]
    kinds['音频'].trigger(); assert set(items()) == {'song.wav'}
    assert panel.filter_button.property('filterActive') and '音频' in panel.filter_button.toolTip()
    view.setCurrentIndex(items()['song.wav']); asset_id = panel.selected_asset_id()
    asset = items()['song.wav'].data(Qt.ItemDataRole.UserRole+1)
    card_menu = panel.build_context_menu(asset); menu = entries(card_menu)
    assert {'加到时间线（播放头处）', '预览 / 选段', '重新定位…', '标签色', '移至分箱', '新建', '导入素材…',
            '移除未使用的素材'} <= set(menu)
    assert set(entries(panel.build_context_menu(None))) == {
        '新建', '导入素材…', '移除未使用的素材', '个人音效…', '导入 Lottie 动画…',
        '从其他工程引用…', '工程依赖、归档与重新链接…'}
    monkeypatch.setattr(QInputDialog, 'getText', lambda *args: ('配乐', True))
    entries(menu['移至分箱'].menu())['新建分箱并移入…'].trigger()
    assert panel.bins.count() == 2 and panel.proxy.organization['members'][asset_id]
    held = panel.build_context_menu(asset)
    first_tag = next(iter(entries(entries(held)['标签色'].menu()).values()))
    first_tag.trigger(); assert panel.proxy.organization['tags'][asset_id] == first_tag.icon().pixmap(4, 4).toImage().pixelColor(1, 1).name()
    # 2026-12-08: 其他颜色… opens the 样式 page's colour popup, not the Windows colour box.
    from twobyteasr.caption_style import studio_fill_editors
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args, **kwargs: QColor())
    monkeypatch.setattr(studio_fill_editors, 'pick_colour', lambda *args, **kwargs: QColor('#ff8833'))
    held = panel.build_context_menu(asset)
    entries(entries(held)['标签色'].menu())['其他颜色…'].trigger()
    assert panel.proxy.organization['tags'][asset_id] == '#ff8833'
    stack.undo(); assert panel.proxy.organization['tags'][asset_id] != '#ff8833'
    stack.redo()
    panel.filter_button.click(); entries(filters[-1])['全部类型'].trigger()
    panel.filter_button.click(); entries(filters[-1])['配乐'].trigger(); assert set(items()) == {'song.wav'}
    panel.filter_button.click(); entries(filters[-1])['全部分箱'].trigger()
    panel.filter_button.click(); entries(filters[-1])['视频'].trigger(); assert 'clip.mp4' in items()
    index = items()['clip.mp4']; asset = index.data(Qt.ItemDataRole.UserRole+1); view.doItemsLayout(); rect = view.visualRect(index)
    sampled = []; old_index = stack.index()
    for fraction in (.2, .7):
        point = QPoint(rect.left()+round(rect.width()*fraction), rect.center().y()); local = QPointF(point)
        event = QMouseEvent(QEvent.Type.MouseMove, local, QPointF(view.viewport().mapToGlobal(point)),
                            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(view.viewport(), event); sampled.append(view.sample_time(asset))
    assert 500 < sampled[0] < 1200 and 2400 < sampled[1] < 3200 and stack.index() == old_index
    for kind, label, name in [('adjustment', '调整图层', '调整图层'), ('matte', '渐变…', '渐变色块')]:
        panel.filter_button.click(); entries(filters[-1])[('调整图层' if kind == 'adjustment' else '色块')].trigger()
        before = stack.index()
        held = panel.build_context_menu(None)
        entries(entries(held)['新建'].menu())[label].trigger()
        assert stack.index() == before+1 and name in items()
        stack.undo(); assert name not in items(); stack.redo(); assert name in items()
    panel.plus_button.click(); plus = entries(filters[-1])
    assert {'导入素材…', '调整图层', '色块…', '渐变…', '分箱…'} <= set(plus)


def test_cue_list_meter_strip_toggle_menu_and_memory(app, workbench, monkeypatch):
    """2026-12-03 (合并版 ③): the meter is a slim strip right of the cue rows."""
    from PySide6.QtCore import QSettings
    from twobyteasr.studio.live_audio_meter import METER_VISIBLE_KEY, VerticalPeakDisplay
    page = workbench; meter = page.live_audio_meter
    QApplication.processEvents()
    assert isinstance(meter.display, VerticalPeakDisplay) and meter.compact
    assert page.cue_table_row.indexOf(meter) == 1 and meter.isVisible() and meter.width() <= 26
    row = page.cue_search_row
    assert row.indexOf(page.cue_meter_button) == row.indexOf(page.cue_filter_button)+1
    assert page.cue_meter_button.isChecked()
    menu = {action.text(): action for action in meter.build_menu().actions() if action.text()}
    assert list(menu) == ['隐藏响度表', '扫描全片爆音', '−1 dBTP 限幅', '爆音位置']
    assert not menu['爆音位置'].menu().actions()[0].isEnabled()
    jobs = []; monkeypatch.setattr(meter, 'start_job', jobs.append)
    menu = {action.text(): action for action in meter.build_menu().actions() if action.text()}
    menu['扫描全片爆音'].trigger(); menu['−1 dBTP 限幅'].trigger(); assert jobs == ['scan', 'repair']
    width = page.cue_table.width()
    menu['隐藏响度表'].trigger(); QApplication.processEvents()
    assert not meter.isVisible() and not page.cue_meter_button.isChecked() and not meter.metering
    assert page.cue_table.width() > width
    assert str(QSettings('2ByteASR', '2ByteASR').value(METER_VISIBLE_KEY)).lower() == 'false'
    meter.transport(False); assert not meter.stale.isActive()  # hidden: records are ignored
    meter.transport(True)
    page.cue_meter_button.click(); QApplication.processEvents()
    assert meter.isVisible() and meter.metering
    assert str(QSettings('2ByteASR', '2ByteASR').value(METER_VISIBLE_KEY)).lower() == 'true'


def test_audio_panel_live_clock_scan_and_marker(app, stereo_fixture, tmp_path, monkeypatch):
    import json
    import os
    import time
    from PySide6.QtCore import QObject, Signal
    from twobyteasr.studio.live_audio_meter import LiveAudioPanel, RATE
    project, _, _, starts, _ = stereo_fixture
    class Video(QObject):
        playback_state_changed = Signal(bool)
    class Timeline(QWidget):
        TRACK_HEADER_WIDTH = 80; RULER_HEIGHT = 25
        visible_start_ms = 0; visible_duration_ms = 4000; playhead_ms = 0
        def _time_to_x(self, ms): return self.TRACK_HEADER_WIDTH + ms/10
        def _x_to_time(self, x): return (x-self.TRACK_HEADER_WIDTH)*10
    class Host(QWidget):
        def _seek(self, seconds, *, accurate): self.destination = (seconds, accurate)
    host = Host(); host.video = Video(host); host.timeline = Timeline(host); host.timeline.resize(500,60)
    host.undo_stack = QUndoStack(host); panel = LiveAudioPanel(host); host.show(); panel.show(); panel.bind(project)
    def wait_for(predicate):
        deadline = time.monotonic()+6
        while not predicate() and time.monotonic()<deadline: app.processEvents(); time.sleep(.003)
        assert predicate()
    try:
        panel.scan.click(); wait_for(lambda: panel.active_job is None)
        assert list(panel.model.indexed.starts) == list(starts) and panel.markers.isVisible()
        panel.events.activated.emit(1); assert host.destination == (starts[1]/RATE, True)
        marker_x = round(host.timeline._time_to_x(starts[2]/RATE*1000))-panel.markers.x()
        QTest.mouseClick(panel.markers,Qt.MouseButton.LeftButton,pos=QPoint(marker_x,3)); assert host.destination == (starts[2]/RATE,True)
        # 2026-12-06: live levels come from the audio endpoint's meter
        # records; playing starts no FFmpeg (tests/test_zero_process_live_meter.py).
        host.video.playback_state_changed.emit(False); assert panel.playing
        host.video.playback_state_changed.emit(True); assert not panel.stale.isActive()
        panel.repair.click(); wait_for(lambda: panel.active_job is None); assert host.undo_stack.count() == 1
        host.undo_stack.undo(); assert '限幅' not in ' '.join(track.name for track in project.audio_tracks)
        evidence = Path(os.environ.get('W2A_EVIDENCE',tmp_path)); (evidence/'meter-ui.json').write_text(json.dumps(dict(live_source='audio_endpoint_meter')),encoding='utf-8')
    finally:
        panel.shutdown(); panel.close(); host.close(); app.processEvents()



def test_source_desk_three_clicks_and_drag_selected_range(app, workbench, monkeypatch):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    from tests.test_studio_source_monitor_ui import _lane_point
    from twobyteasr.studio import studio_source_monitor
    panel = workbench.media_pool_panel
    monitor = workbench.source_monitor
    stack = workbench.undo_stack
    monkeypatch.setattr(monitor, '_load_current', lambda: None)
    index = next(panel.proxy.index(row, 0) for row in range(panel.proxy.rowCount())
                 if panel.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole + 1).display_name == 'clip.mp4')
    asset = index.data(Qt.ItemDataRole.UserRole + 1)
    panel.assets.doItemsLayout()
    # 2026-12-10 (user): a single click previews in the source monitor (a double click adds at the playhead).
    viewport, spot = panel.assets.viewport(), panel.assets.visualRect(index).center()
    for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                          (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(viewport, QMouseEvent(kind, QPointF(spot), QPointF(viewport.mapToGlobal(spot)),
                                                     Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    assert stack.index() == stack.count() and not [c for t in workbench.project.video_tracks for c in t.clips
                                                   if c.asset_id == asset.asset_id]
    assert workbench.source_tabs.currentWidget() is monitor and monitor.asset_id == asset.asset_id
    monitor.set_boundary('in_ms', 500); monitor.set_boundary('out_ms', 2500)
    def clips(tracks):
        return [clip for track in tracks for clip in track.clips if clip.asset_id == asset.asset_id]
    for mode in ('av', 'video', 'audio'):
        workbench.timeline.playhead_ms = 5300
        before = stack.index(); monitor.mode_buttons[mode].click()
        assert stack.index() == before + 1, monitor.status.text()
        pictures = clips(workbench.project.video_tracks); sounds = clips(workbench.project.audio_tracks)
        assert (len(pictures), len(sounds)) == (int(mode != 'audio'), int(mode != 'video'))
        assert all((clip.source_in_ms, clip.timeline_in_ms, clip.timeline_out_ms) == (500, 5300, 7300)
                   for clip in pictures + sounds)
        stack.undo()
        assert not clips(workbench.project.video_tracks) and not clips(workbench.project.audio_tracks)
    delivered = []
    class DropOnV2:
        def __init__(self, owner): self.owner = owner
        def setMimeData(self, mime): self.mime = mime
        def exec(self, operation):
            assert operation == Qt.DropAction.CopyAction
            selection = studio_source_monitor.selection_from_mime(workbench.project, self.mime)
            timeline = workbench.timeline
            point = timeline.mapFrom(workbench, _lane_point(workbench, 'video', 'V2', 9000))
            options = operation, self.mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
            events = (QDragEnterEvent(point, *options), QDragMoveEvent(point, *options),
                      QDropEvent(QPointF(point), *options))
            for event in events: QApplication.sendEvent(timeline, event)
            delivered.append((selection, all(event.isAccepted() for event in events)))
    monkeypatch.setattr(studio_source_monitor, 'QDrag', DropOnV2)
    monitor.start_drag(monitor.mode_buttons['video'], 'video')
    selection, accepted = delivered[0]
    assert accepted and (selection.mode, selection.source_in_ms, selection.source_out_ms) == ('video', 500, 2500)
    track = next(track for track in workbench.project.video_tracks if track.id == 'V2')
    assert len(track.clips) == 1 and track.clips[0].asset_id == asset.asset_id
    assert track.clips[0].source_in_ms == 500 and abs(track.clips[0].timeline_in_ms - 9000) < 400
    stack.undo(); assert not clips(workbench.project.video_tracks)


def test_workbench_guide_adapters_snap_caption_and_compositor(app, workbench, monkeypatch):
    from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker
    from PySide6.QtGui import QMouseEvent, QTransform
    from twobyteasr.playback.transform_gizmo import Hit
    from twobyteasr.studio.canvas_rulers_guides import Guide
    rulers = workbench.canvas_guides
    rulers.set_requested(True, remember=False)  # off by default since 2026-12-04
    rulers.guides[:] = [Guide('x', .32)]; rulers.show(); rulers.redraw()
    overlay = workbench.position_overlay
    target = (round(.32 * overlay.play_res_x), round(.5 * overlay.play_res_y))
    probe = tuple(value + 1 for value in target)
    monkeypatch.setattr(overlay, '_video_point', lambda point: probe)
    overlay._origin_position = (0, 0); overlay._drag_origin = QPoint()
    overlay._snap_enabled = True; assert overlay._dragged_video_position(QPoint()) == target
    overlay._snap_enabled = False; assert overlay._dragged_video_position(QPoint()) == probe
    scene = workbench.video_compositor
    layer = {'clip_id': 'guide-test', 'track_id': 'V2', 'transform': {}}
    monkeypatch.setattr(scene, '_layers', [layer]); monkeypatch.setattr(scene, '_selected_clip_id', 'guide-test')
    values = {'position_x': .32 - 1 / scene.width(), 'position_y': .5 - 1 / scene.height()}
    start = QPointF(25, 25)
    monkeypatch.setattr(scene, '_drag', {'clip_id': 'guide-test', 'track_id': 'V2', 'hit': Hit('move'),
                                        'start': start, 'transform': values,
                                        'frame': (QRectF(-50, -50, 100, 100), QTransform())})
    with QSignalBlocker(scene):
        for modifier, wanted in ((Qt.KeyboardModifier.NoModifier, (.32, .5)),
                                 (Qt.KeyboardModifier.AltModifier, tuple(values.values()))):
            event = QMouseEvent(QEvent.Type.MouseMove, start, start, Qt.MouseButton.NoButton,
                                Qt.MouseButton.LeftButton, modifier)
            QApplication.sendEvent(scene, event)
            assert tuple(layer['transform'][key] for key in ('position_x', 'position_y')) == pytest.approx(wanted)
    rulers.shortcut.activated.emit(); assert rulers.isHidden()
    rulers.shortcut.activated.emit(); assert not rulers.isHidden()

def test_generated_layers_export_transparency_and_cut_points(app, tmp_path, monkeypatch):
    import av
    from twobyteasr.exports.export_timeline import write_export_ass
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    from twobyteasr.system.processes import run_hidden_subprocess
    ffmpeg = studio_ffmpeg_path().resolve()
    if not ffmpeg.is_file(): pytest.skip('Local FFmpeg not available')
    if ffmpeg.parent.name == 'bin' and ffmpeg.parents[2].name == 'tools':
        monkeypatch.setenv('2BYTEASR_INSTALL_ROOT', str(ffmpeg.parents[3]))
    primary = tmp_path / 'red.mp4'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=160x90:r=25:d=1.2',
        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1.2', '-c:v', 'libx264', '-threads', '2',
        '-c:a', 'aac', str(primary)], purpose='generated layer export test', check=True, timeout=10)
    project = SubtitleProject(media=StudioMedia(str(primary), duration_ms=1200, width=160, height=90)); project.validate()
    stack = QUndoStack()
    for spec, start in ((GeneratorSpec('matte', '#0000ff', width=160, height=90, duration_ms=320), 320),
                        (GeneratorSpec('adjustment', width=160, height=90, duration_ms=800), 200)):
        stack.push(CreateGeneratorCommand(project, spec, start, directory=tmp_path))
    captions = tmp_path / 'empty.ass'; write_export_ass(project, captions, fps=25)
    assert len(project.video_tracks) == 3
    job = RenderJob(str(primary), str(captions), str(tmp_path / 'layers.mp4'),
                    RenderSettings(encoder='libx264', width=160, height=90, fps=25, audio_codec='aac', preset='ultrafast'),
                    duration_seconds=1.2, video_graph=capture_video_graph(project))
    run_render_job(ffmpeg, job)
    with av.open(job.output_path) as container:
        assert container.streams.audio
        colors = [frame.to_ndarray(format='rgb24')[45, 80].tolist() for frame in container.decode(video=0)]
    assert len(colors) == 30
    for index, (red, green, blue) in enumerate(colors):
        assert (blue > red + 100 if 8 <= index < 16 else red > blue + 100), (index, colors[index])


def test_transport_toggles_start_no_meter_process(app,stereo_fixture,monkeypatch):
    """2026-12-06: replaces the FFmpeg cool-down test; no live process exists."""
    from PySide6.QtCore import QObject,Signal
    from twobyteasr.studio import live_audio_meter as m
    class V(QObject):
        playback_state_changed=Signal(bool)
    host=QWidget();host.video=V(host);host.timeline=QWidget(host)
    host.timeline.playhead_ms=100
    panel=m.LiveAudioPanel(host)
    panel.project=stereo_fixture[0]
    calls=[]
    monkeypatch.setattr(m,'stream_meter',lambda *args:calls.append(1))
    monkeypatch.setattr(m.Task,'process',lambda *args,**kwargs:calls.append(2))
    try:
        for _ in range(15):panel.transport(False)
        for _ in range(10):
            panel.transport(True);panel.transport(False)
        app.processEvents()
        assert calls==[] and panel.active_job is None
    finally:
        panel.shutdown();host.close()
