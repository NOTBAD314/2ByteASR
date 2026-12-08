"""Clip-local source-space mask, segmentation, tracking and Studio acceptance."""
from dataclasses import replace
import json

import numpy as np
import pytest
from PIL import Image

from twobyteasr.timeline.object_masks import (EFFECT_KEY, Key, ObjectMask, Shape, effect_patch,
                                             mask_command, raster, style_alpha)


def test_geometry_pixel_centres_and_pen_handles():
    size = (80, 60)
    expected = np.zeros(size[::-1], np.uint8)
    expected[15:45, 20:60] = 255
    rect = Shape.box('rect', (.75, .75, .25, .25))
    np.testing.assert_array_equal(raster(rect, size), expected)
    rows, cols = np.ogrid[:60, :80]
    ellipse = Shape.box('ellipse', rect.coords)
    np.testing.assert_array_equal(raster(ellipse, size) > 0,
                                  ((cols-39.5)/20)**2 + ((rows-29.5)/15)**2 <= 1)
    pen = Shape.pen([(.2,.5,.2,.5,.2,.05), (.8,.5,.8,.05,.8,.5), (.5,.85,.5,.85,.5,.85)])
    plane = raster(pen, size)
    assert plane[20,40] == 255 and plane[7,40] == 0 and plane[49,20] == 0
    np.testing.assert_array_equal(plane, raster(Shape.from_dict(json.loads(json.dumps(pen.to_dict()))), size))
    assert style_alpha(expected, expand=2)[13,18] == 255 and style_alpha(expected, expand=-2)[16,21] == 0
    soft = style_alpha(expected, feather=2)
    assert 0 < soft[30,18] < soft[30,21] < 255
    np.testing.assert_array_equal(style_alpha(expected, 2, 0, True), 255-soft)


@pytest.mark.parametrize('bitmap', [False, True])
def test_keyframe_round_trip_and_motion(bitmap):
    size = (100, 40)
    start, end = [Shape.box('rect', (left,.25,left+.2,.75)) for left in (.1,.7)]
    if bitmap:
        start, end = (Shape.bitmap(raster(shape,size)) for shape in (start,end))
    mask = ObjectMask.new(40, start).with_keys([Key(120,end,False), Key(40,end,False)])
    restored = ObjectMask.from_dict(json.loads(json.dumps(mask.to_dict())))
    assert restored == mask and restored.keys[0].manual
    assert Image.fromarray(restored.alpha(80,size)).getbbox() == (40,10,60,30)
    assert not restored.alpha(1000,size).any()
    legacy = mask.to_dict()
    for field in ('start_ms','end_ms','range_locked'):
        legacy.pop(field)
    np.testing.assert_array_equal(ObjectMask.from_dict(legacy).alpha(1000,size), raster(end,size))
    rgb = np.random.default_rng(5).integers(0,255,(40,100,3),np.uint8)
    for use in ('mosaic','grade','foreground'):
        patch = effect_patch(rgb,replace(mask,use=use),80)
        assert patch[20,50,3] == 255 and patch[20,25,3] == 0
        if use == 'grade':
            assert np.ptp(patch[20,50,:3]) == 0
        elif use == 'foreground':
            np.testing.assert_array_equal(patch[:,:,:3], rgb)
        else:
            assert np.any(patch[20,50,:3] != rgb[20,50])


def test_undo_resolves_clip_and_preserves_unrelated_effects(tmp_path):
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    project = SubtitleProject(media=StudioMedia(str(tmp_path/'clip.mp4'), 'clip', 1000, 'clip', width=100,height=40))
    project.validate()
    track = project.video_tracks[0]
    clip = track.clips[0]
    mask = ObjectMask.new(100, Shape.box('rect', (.1,.1,.3,.3)))
    stack = QUndoStack()
    tracked = mask.with_keys([Key(ms, mask.keys[0].shape, False) for ms in (200,300,400)])
    for value in (mask, replace(mask,invert=True), tracked, None):
        stack.push(mask_command(project, track.id, clip.id, mask.id, value, 'test'))
    assert stack.count() == 4 and EFFECT_KEY not in clip.effects
    clip.effects['unrelated'] = 'keep'
    for value in (tracked, replace(mask,invert=True), mask, None):
        stack.undo()
        assert clip.effects.get(EFFECT_KEY, []) == ([value.to_dict()] if value else [])
        assert clip.effects['unrelated'] == 'keep'


def moving_scene(index):
    rows,cols = np.ogrid[:88,:144]
    cx,cy = 39+index*4, 35+index*2
    target = ((cols-cx)/(14+index*.65))**2 + ((rows-cy)/(11+index*.45))**2 < 1
    target &= ~((cols>cx+3)&(rows<cy-2))
    other = ((cols-117)/10)**2 + ((rows-61)/12)**2 < 1
    rgb = np.empty((88,144,3),np.uint8)
    rgb[:] = (31,46,72)
    rgb[:,:,1] += ((cols+rows)%9).astype(np.uint8)
    rgb[target|other] = (202,73,37)
    rgb[target & ((cols-cx)%9<3)] = (234,115,50)
    return rgb,target


def iou(predicted, truth):
    return np.count_nonzero((predicted>127)&truth)/np.count_nonzero((predicted>127)|truth)


@pytest.mark.parametrize('points,box', [([(46,39,1),(116,62,0)],None), ([],(70,62,26,18)),
                                         ([(48,39,1),(116,62,0)],(22,17,80,65))])
def test_local_iou(points,box,tmp_path):
    from twobyteasr.media.smart_object_mask import Segmenter
    rgb,target = moving_scene(2)
    result = Segmenter([tmp_path]).segment(rgb,points,box)
    assert result.backend=='local' and iou(result.alpha,target)>.93
    assert not result.alpha[62,116] and result.alpha[39,48]>240


def test_negative_point_removes_adjoining_object():
    from twobyteasr.media.smart_object_mask import local_segment
    rgb,target = moving_scene(0)
    rgb[32:40,50:65] = (193,101,82)
    points = [(39,35,True)]
    positive = local_segment(rgb,points)
    refined = local_segment(rgb,points+[(58,36,False)])
    assert positive[36,58]>128 and refined[36,58]<20 and refined[35,39]>240


class Sequence:
    def __init__(self,count=10):
        from twobyteasr.media.smart_object_mask import Frame
        self.frames = [Frame(index*80,moving_scene(index)[0]) for index in range(count)]

    def at(self,ms):
        return self.frames[ms//80]

    def walk(self,anchor,direction,low,high,cancel):
        for frame in self.frames[::direction]:
            if low<=frame.ms<high and (frame.ms-anchor)*direction>0 and not cancel():
                yield frame


@pytest.mark.parametrize('direction,indices',[('forward',range(5,10)),('backward',range(4)),('both',[0,1,2,3,5,6,7,8,9])])
def test_tracking_centres_size_and_contours(direction,indices):
    from twobyteasr.media.smart_object_mask import propagate
    source = Sequence()
    mask = ObjectMask.new(320,Shape.bitmap(moving_scene(4)[1]*np.uint8(255)))
    progress = []
    result = propagate(source,320,mask,direction,0,800,progress=lambda count,ms:progress.append((count,ms)))
    assert not result.lost and not result.cancelled and len(progress)==len(indices)
    assert [key.ms for key in result.keys]==[index*80 for index in indices]
    for key in result.keys:
        target = moving_scene(key.ms//80)[1]
        actual = raster(key.shape,(144,88))
        expected = Image.fromarray(target).getbbox()
        delta = np.asarray(Image.fromarray(actual>127).getbbox())-expected
        assert np.max(abs((delta[:2]+delta[2:])/2))<=1.5
        assert np.max(abs(delta[2:]-delta[:2]))<=3 and iou(actual,target)>.86


def test_pause_reseed_and_lost_frames():
    from twobyteasr.media.smart_object_mask import Frame, propagate
    source = Sequence()
    mask = ObjectMask.new(0,Shape.bitmap(moving_scene(0)[1]*np.uint8(255)))
    stamps = []
    partial = propagate(source,0,mask,'both',0,800,cancel=lambda:len(stamps)>=3,
                        progress=lambda count,ms:stamps.append(ms))
    assert partial.cancelled and [key.ms for key in partial.keys]==[80,160,240]
    rgb,truth = moving_scene(3)
    truth[:40] = False
    corrected = Key(240,Shape.bitmap(truth*np.uint8(255)))
    edited = mask.with_keys(partial.keys).with_keys([corrected])
    resumed = propagate(source,240,edited,'both',80,480)
    updated = edited.with_keys(resumed.keys)
    assert not resumed.lost and [key.ms for key in resumed.keys]==[80,160,320,400]
    assert next(key for key in updated.keys if key.ms==240)==corrected
    for ms in (160,320):
        cut = updated.alpha(ms,(144,88))>127
        assert cut.sum() < moving_scene(ms//80)[1].sum()*.72
        assert abs(np.where(cut)[1].mean()-np.where(truth)[1].mean()-(ms-240)/80*4)<2
    # A sustained disappearance stops at the first rejected frame; a single
    # blank is handled separately by the trimmed-media regressions.
    for i in range(5, 8):
        source.frames[i] = Frame(i*80,np.zeros_like(rgb))
    lost = propagate(source,240,edited,'forward',0,800)
    assert lost.lost==(400,) and [key.ms for key in lost.keys]==[320]


@pytest.mark.parametrize('family',['SAM','MobileSAM','FastSAM'])
def test_onnx_prompt_contract_and_lease(tmp_path,family):
    from types import SimpleNamespace as Meta
    from twobyteasr.media.smart_object_mask import Segmenter
    from twobyteasr.system.vram_scheduler import VramScheduler
    directory = tmp_path/family
    if family == 'MobileSAM':
        directory = directory/'onnx'
    directory.mkdir(parents=True)
    files = ['FastSAM-s.onnx'] if family=='FastSAM' else ['image_encoder.onnx','mask_decoder.onnx']
    if family == 'MobileSAM':
        files = ['encoder.onnx','mobile_sam_mask_decoder.onnx']
    for name in files:
        (directory/name).touch()
    scheduler = VramScheduler(8000)
    inputs = []
    class Session:
        def __init__(self,file,providers):
            assert scheduler.snapshot()['active'] and providers[0]=='CUDAExecutionProvider'
            self.decoder = 'decoder' in file

        def get_inputs(self):
            names = ['point_coords','point_labels','image_embeddings','mask_input','has_mask_input','orig_im_size'] if self.decoder else ['image']
            return [Meta(name=name,type='tensor(float)',shape=[1,3,64,64] if name=='image' else [1,1,16,16]) for name in names]

        def get_outputs(self):
            return [Meta(name='masks'),Meta(name='iou_predictions')]

        def run(self,out,feed):
            assert scheduler.snapshot()['active']
            inputs.append(feed)
            if family=='FastSAM':
                proto = -np.ones((1,2,16,16),np.float32)
                proto[0,0,6:10,4:8] = 1
                return [np.array([[[24,32,16,16,.91,1,0]]],np.float32).transpose(0,2,1),proto]
            if not self.decoder:
                return [np.ones((1,256,4,4),np.float32)]
            output = -np.ones((1,2,32,64),np.float32)
            output[0,1,8:24,16:32] = 1
            return [output,np.array([[.2,.92]],np.float32)]
    runtime = Meta(InferenceSession=Session,get_available_providers=lambda:['CUDAExecutionProvider','CPUExecutionProvider'])
    engine = Segmenter([tmp_path],runtime,scheduler)
    result = engine.segment(np.zeros((32,64,3),np.uint8),[(22,16,1),(40,8,0)],(14,6,34,26))
    assert result.backend==family, result.diagnostic
    assert not scheduler.snapshot()['active'] and result.alpha[16,22]==255 and result.alpha[8,40]==0
    assert inputs[0]['image'].shape==(1,3,64,64)
    if family!='FastSAM':
        np.testing.assert_array_equal(inputs[1]['point_labels'], [[1,0,2,3]])
        np.testing.assert_array_equal(inputs[1]['point_coords'], [[[22,16],[40,8],[14,6],[34,26]]])
        np.testing.assert_array_equal(inputs[1]['orig_im_size'],[32,64])
    runtime.InferenceSession = lambda *args,**kwargs: (_ for _ in ()).throw(RuntimeError('broken model'))
    image,target = moving_scene(0)
    fallback = engine.segment(image,box=(22,20,58,51))
    assert fallback.backend=='local' and 'broken model' in fallback.diagnostic and iou(fallback.alpha,target)>.93


@pytest.fixture
def movie(tmp_path):
    import av
    path = tmp_path / 'moving-target.mkv'
    with av.open(str(path), 'w') as container:
        stream = container.add_stream('ffv1', rate=10)
        stream.width, stream.height, stream.pix_fmt = 144, 88, 'bgr0'
        for index in range(9):
            frame = av.VideoFrame.from_ndarray(moving_scene(index)[0], format='rgb24')
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return path


def test_actual_video_pts_and_reverse_boundaries(movie):
    from twobyteasr.media.smart_object_mask import VideoFrames
    source = VideoFrames(movie)
    frame = source.at(345)
    assert frame.ms == 300
    np.testing.assert_array_equal(frame.rgb, moving_scene(3)[0])
    assert [item.ms for item in source.preview_window(345)] == [300,400,500]
    assert [item.ms for item in source.preview_window(400, max_frames=2)] == [400,500]
    for sign, expected in [(1,[400,500,600,700]),(-1,[200,100])]:
        assert [item.ms for item in source.walk(frame.ms, sign, 40, 800, lambda: False)] == expected


def await_gui(predicate, diagnostic='', seconds=4):
    from time import monotonic
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    deadline = monotonic()+seconds
    while monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        QTest.qWait(12)
    assert predicate(), diagnostic() if callable(diagnostic) else diagnostic


@pytest.fixture
def studio_masks(movie, tmp_path, monkeypatch):
    import os
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 900, 'mask-clip', width=144, height=88),
                              cues=[StudioCue('cue', 0, 900, '对象蒙版测试')])
    project.styles[0].position_x, project.styles[0].position_y = 395,391
    project.render_settings.update(play_res_x=1440, play_res_y=880)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=144, height=88, fps=10)
    path = save_project(project, tmp_path/'wave2.2byteproj')
    if not os.getenv('W2E_MASK_WINDOW_CAPTURE'):
        monkeypatch.setattr(MpvCanvas, 'load', lambda *_args, **_kwargs: None)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page, '_generate_waveform', lambda *_args, **_kwargs: None)
    try:
        page.resize(1520, 900)
        page.show()
        opened = []
        page.open_project(path, on_ready=lambda: opened.append(True))
        await_gui(lambda: opened and page.object_mask_button.isVisible(),
                  lambda: (page._project_view_state, getattr(page, '_readiness', None) and
                           (page._readiness.loading.state, page._readiness._failed_stage(),
                            page._readiness.profile.get('error'), page._readiness.completed)),
                  seconds=18 if os.getenv('W2E_MASK_WINDOW_CAPTURE') else 4)
        page.object_mask_button.click()
        control = page.video.object_masks
        await_gui(lambda: control.frame is not None and control.frame.ms==0 and control.canvas.isVisible(),
                  lambda: (control.panel.status.text(), control.target_token, control.desired, control.layers))
        yield page, control
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def on_canvas(control, col, row):
    from PySide6.QtCore import QPointF
    local, matrix = control.mapping()
    return matrix.map(QPointF(local.left()+col*local.width()/144, local.top()+row*local.height()/88)).toPoint()


def drag(control, start, finish, while_dragging=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    canvas = control.canvas
    QTest.mousePress(canvas, Qt.LeftButton, pos=on_canvas(control,*start))
    QTest.mouseMove(canvas, on_canvas(control,*finish))
    if while_dragging:
        while_dragging()
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=on_canvas(control,*finish))


def test_studio_direct_controls_live_box_points_save_and_undo(studio_masks, tmp_path):
    import os
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.projects.studio_project_controller import load_project, save_project
    from twobyteasr.studio.object_mask_ui import FOREGROUND_SLOT, GUIDE_SLOT
    page, control = studio_masks
    buttons = control.panel.controls
    # 2026-12-06: the shapes are the timeline tool's (Alt) and the picture's; the panel lists masks.
    assert control.tool == 'box' and buttons['box'].isChecked()
    assert not any(buttons[key].isVisible() for key in ('rect','ellipse','pen','box','positive','negative','mosaic','grade',
                                                        'foreground','both','forward','backward'))
    assert all(not control.canvas.dock.buttons['shape_' + key].isHidden() for key in ('box','rect','ellipse','pen'))
    initial = page.undo_stack.index()
    stamp = control.frame.ms
    rgb, truth = moving_scene(stamp//100)
    left,top,right,bottom = Image.fromarray(truth).getbbox()
    buttons['box'].click()
    def live():
        await_gui(lambda: control.canvas.draft_alpha is not None, 'no contour before mouse release')
        assert iou(control.canvas.draft_alpha, truth) > .93 and page.undo_stack.index() == initial
    drag(control,(left-4,top-4),(right+4,bottom+4),live)
    await_gui(lambda: page.undo_stack.index()==initial+1, control.panel.status.text)
    mask = control.current()
    assert mask and mask.keys[0].ms == stamp and iou(mask.alpha(stamp,(144,88)),truth)>.93
    assert GUIDE_SLOT in control.rasters
    # With a mask chosen its 追踪 and 用途 sections are both open.
    await_gui(lambda: buttons['both'].isVisible() and buttons['reselect'].isVisible())
    assert not buttons['rect'].isVisible() and not buttons['positive'].isVisible()
    # 2026-12-08 (draft C): 用途 and 边缘 are pages of the card.
    for tab, visible_controls in (('use', ('mosaic','grade','foreground','extract')), ('edge', ('feather','expand','edge'))):
        control.panel.tabs[tab].click()
        await_gui(lambda: all(buttons[key].isVisible() for key in visible_controls))
    for button,point in [(Qt.LeftButton,(39+stamp//100*4,35+stamp//100*2)),(Qt.RightButton,(117,61))]:
        QTest.mouseClick(control.canvas,button,pos=on_canvas(control,*point))
        await_gui(lambda: control.seg_job is None, control.panel.status.text)
    assert [point[2] for point in control.canvas.points]==[1,0]
    assert control.current().id==mask.id and iou(control.current().alpha(stamp,(144,88)),truth)>.93
    buttons['feather'].setValue(4)
    assert control.current().feather==4
    QTest.keyClick(control.canvas,Qt.Key_Z,Qt.ControlModifier)
    assert control.current().feather==0
    buttons['foreground'].click()
    await_gui(lambda: FOREGROUND_SLOT in control.rasters, control.panel.status.text)
    patch = control.rasters[FOREGROUND_SLOT]
    centre = on_canvas(control,39+stamp//100*4,35+stamp//100*2)
    assert patch.pixelColor(centre).alpha()>245 and patch.pixelColor(on_canvas(control,117,61)).alpha()==0
    assert patch.pixelColor(centre).red()>195
    if capture := os.getenv('W2E_MASK_WINDOW_CAPTURE'):
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        page.raise_()
        page.activateWindow()
        QTest.qWait(250)
        assert page.video.controller.running
        player_capture = Path(capture).with_name('player-mask.png')
        page.video.controller.screenshot_to_file(player_capture, mode='window')
        assert page.grab().save(capture)
        receiver = QApplication.widgetAt(control.canvas.mapToGlobal(centre))
        assert receiver is control.canvas, receiver
    expected = control.current()
    saved = save_project(page.project,tmp_path/'round-trip.2byteproj')
    restored = load_project(saved).video_tracks[0].clips[0]
    assert ObjectMask.from_dict(restored.effects[EFFECT_KEY][0])==expected
    page.object_mask_button.click()
    await_gui(lambda: FOREGROUND_SLOT in control.rasters and GUIDE_SLOT not in control.rasters)
    if capture:
        def caption_pixels(filename):
            QTest.qWait(200)
            output = Path(capture).with_name(filename)
            page.video.controller.screenshot_to_file(output, mode='window')
            with Image.open(output) as screenshot:
                white = np.asarray(screenshot.convert('RGB')).min(axis=2) > 195
                width, height = screenshot.size
            scale = min(width/144, height/88)
            fit = round(144*scale), round(88*scale)
            target = Image.new('L', (width,height))
            target.paste(Image.fromarray(truth.astype(np.uint8)*255).resize(fit,Image.Resampling.NEAREST),
                         ((width-fit[0])//2, (height-fit[1])//2))
            inside = np.asarray(target)>127
            return np.count_nonzero(white & inside), np.count_nonzero(white & ~inside)
        covered, outside = caption_pixels('foreground-over-caption.png')
        page.undo_stack.undo()
        await_gui(lambda: FOREGROUND_SLOT not in control.rasters)
        plain, plain_outside = caption_pixels('caption-without-cutout.png')
        assert plain > 40 and covered < plain*.15, (covered,plain)
        assert outside > 15 and abs(outside-plain_outside) < max(18,plain_outside*.2)


def test_studio_draw_pen_delete_and_one_step_geometry(studio_masks):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    page, control = studio_masks
    buttons = control.panel.controls
    for tool in ('rect','ellipse','pen'):
        initial = page.undo_stack.index()
        buttons['new'].click()
        buttons[tool].click()
        if tool=='pen':
            for point,handle in [((23,18),(29,12)),((67,27),(70,32)),((31,57),(25,55))]:
                drag(control,point,handle)
            QTest.keyClick(control.canvas,Qt.Key_Return)
        else:
            drag(control,(23,18),(67,57))
        assert page.undo_stack.index()==initial+1 and control.current().keys[0].shape.kind==tool
    snapshot = control.masks()
    buttons['delete'].click()
    assert len(control.masks())==2
    QTest.keyClick(control.canvas,Qt.Key_Z,Qt.ControlModifier)
    assert control.masks()==snapshot


def test_pause_correct_and_resume_as_two_undoable_batches(studio_masks, monkeypatch):
    import threading
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.studio import object_mask_ui as mask_ui
    page, control = studio_masks
    controls = control.panel.controls
    first = Shape.bitmap(moving_scene(0)[1].astype('uint8')*255)
    control.commit_shape(first)
    # 2026-12-04: tracking writes a key every 3 frames by default; this test is about pausing,
    # correcting one frame and resuming, so it asks for every frame.
    control.panel.step_box.setCurrentIndex(control.panel.step_box.findData(1))
    initial = page.undo_stack.index()
    reached, release = threading.Event(), threading.Event()
    original = mask_ui.propagate

    def stop_after_two(*args, progress, **kwargs):
        def report(count, stamp):
            progress(count, stamp)
            if count == 2:
                reached.set()
                assert release.wait(4)
        return original(*args, progress=report, **kwargs)

    monkeypatch.setattr(mask_ui, 'propagate', stop_after_two)
    controls['forward'].click()
    try:
        # The window shows the newest tracked frame a few times a second, not once per frame.
        await_gui(lambda: reached.is_set() and control.frame.ms == 200, control.panel.status.text)
        assert control.tracking and page.timeline.playhead_ms == control.frame.ms == 200
        assert control.track_span == (0,200,200) and '200 ms' in control.panel.status.text()
        assert control.live_frame[1].ms == 200 and mask_ui.GUIDE_SLOT in control.rasters
        controls['pause'].click()
    finally:
        release.set()
    await_gui(lambda: control.tracking is None and control.frame is not None and control.frame.ms == 200,
              lambda: (control.panel.status.text(), page.timeline.playhead_ms, control.target_token))
    paused = control.current()
    assert paused.end_ms == 300 and '停在 200 ms' in control.panel.status.text()
    assert [(key.ms,key.manual) for key in paused.keys] == [(0,True),(100,False),(200,False)]
    assert page.undo_stack.index() == initial+1
    QTest.keyClick(control.canvas,Qt.Key_Z,Qt.ControlModifier)
    assert control.current().keys == paused.keys[:1]
    page.undo_stack.redo()
    assert control.current() == paused
    controls['rect'].click()
    drag(control,(42,35),(52,44))
    corrected = control.current()
    assert corrected.keys[-1].ms == 200 and corrected.keys[-1].manual
    monkeypatch.setattr(mask_ui, 'propagate', original)
    controls['both'].click()
    await_gui(lambda: control.tracking is None, control.panel.status.text)
    resumed = control.current()
    assert [key.ms for key in resumed.keys] == list(range(0,900,100))
    assert resumed.keys[0] == paused.keys[0] and resumed.keys[2] == corrected.keys[-1]
    for stamp in (100,300):
        box = Image.fromarray(resumed.alpha(stamp,(144,88))).getbbox()
        assert 6 <= box[2]-box[0] <= 18 and 5 <= box[3]-box[1] <= 17
    assert page.undo_stack.index() == initial+3
    for expected in (corrected, paused):
        QTest.keyClick(control.canvas,Qt.Key_Z,Qt.ControlModifier)
        assert control.current() == expected


@pytest.mark.parametrize('use',['grade','mosaic'])
def test_playing_compositor_applies_picture_mask_at_source_pts(use):
    import threading
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    from twobyteasr.studio.object_mask_ui import MaskFrameWorker
    rgb = np.random.default_rng(61).integers(0,255,(88,144,3),dtype='uint8')
    bgra = np.dstack((rgb[:,:,::-1], np.full(rgb.shape[:2],255,np.uint8)))
    mask = replace(ObjectMask.new(0,Shape.box('rect',(.2,.2,.5,.5))), use=use)
    mask = mask.with_keys([Key(500,Shape.box('rect',(.6,.6,.9,.9)))])
    received, delivered = [], threading.Event()

    def publish(image, rect, context):
        received.append((image.copy(),context))
        delivered.set()

    worker = MaskFrameWorker(publish)
    try:
        layer = dict(clip_id='clip',path='video',generation=1,transform={},effects={EFFECT_KEY:[mask.to_dict()]})
        worker.configure(dict(size=(144,88),display_rect=(0,0,144,88),base=False,project_ms=500,layers=[layer]))
        worker.receive('clip',PipeFrame(1,1,'video',0,0,144,88,memoryview(bgra.tobytes())))
        assert delivered.wait(3)
        image,context = received[-1]
        assert context['project_ms'] == 500 and context['layers'][0]['pts_ms'] == 0
        expected = effect_patch(rgb,mask,0)
        assert image.pixelColor(46,31).getRgb()[:3] == tuple(expected[31,46,:3]) != tuple(rgb[31,46])
        assert image.pixelColor(110,61).getRgb()[:3] == tuple(rgb[61,110])
    finally:
        worker.close()
        worker.thread.join(1)
