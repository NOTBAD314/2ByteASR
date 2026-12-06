"""Workbench pixels, portable recipes, geometry and native widget routes."""
import io
import zipfile
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.cover.cover_blend_styles import BLENDS, pil_image, qt_image, style_glyphs
from twobyteasr.cover.cover_canvas import CoverSession, CoverView
from twobyteasr.cover.cover_document import CoverDocument
from twobyteasr.cover.cover_render import CoverRenderer


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def png(image):
    stream = io.BytesIO()
    image.save(stream, 'PNG')
    return stream.getvalue()


def image_layer(doc, color, size=(32, 32), background=False):
    return doc.add_image(png(Image.new('RGBA', size, color)), 'layer.png', size, background=background)


@pytest.mark.parametrize('mode,expected', [('normal',(192,96,40)),('multiply',(48,60,35)),
    ('screen',(208,196,229)),('overlay',(96,137,203)),('softlight',(96,145,205)),
    ('hardlight',(161,120,70)),('lighten',(192,160,224)),('darken',(64,96,40))])
def test_blend_pixels_and_view_cache(app, mode, expected):
    doc = CoverDocument(width=32, height=32)
    image_layer(doc, (64,160,224,255))
    top = image_layer(doc, (192,96,40,255))
    top.style['blend_mode'] = mode
    view = CoverView(CoverSession(doc))
    image = CoverRenderer().render(doc)
    actual = image.pixelColor(16,16).getRgb()[:3]
    assert max(abs(a-b) for a,b in zip(actual,expected)) <= 2
    assert view.composite() == image
    view.resize(280,200)
    view.show()
    try:
        app.processEvents()
        view.set_zoom(1)
        view.centerOn(16,16)
        capture = view.viewport().grab()
        probe = view.mapFromScene(QPointF(16,16))*capture.devicePixelRatio()
        assert capture.toImage().pixelColor(probe) == image.pixelColor(16,16)
    finally:
        view.close()
    top.opacity = .5
    assert CoverRenderer().render(doc).pixelColor(16,16) != image.pixelColor(16,16)


def test_effect_bands_gradient_shadow_glow_and_warp(app):
    mask = Image.new('RGBA', (96,80))
    mask.paste('white',(23,16,70,49))
    effects = dict(fill=dict(type='linear',color='#ff0000',end='#0000ff'),
        strokes=[dict(width=2,color='white'),dict(width=3,color='black'),
                 dict(width=2,color='lime',align='inner')],
        shadow=dict(color='yellow',angle=90,distance=12,blur=0,spread=0,opacity=.5))
    image = pil_image(style_glyphs(qt_image(mask), {'effects':effects}))
    assert image.getpixel((21,30)) == (255,255,255,255)
    assert image.getpixel((18,30)) == (0,0,0,255)
    assert image.getpixel((23,30)) == (0,255,0,255)
    assert image.getpixel((26,30))[0] > image.getpixel((66,30))[0]
    assert image.getpixel((43,58))[3] in (127,128)
    effects.update(arc=8,skew=14,glow=dict(color='cyan',radius=5,strength=2))
    effects['fill']['type'] = 'radial'
    effects['strokes'][0].update(type='linear',end='magenta',align='center')
    changed = pil_image(style_glyphs(qt_image(mask), {'effects':effects}))
    assert changed.getpixel((45,5))[3] > 0 and changed.tobytes() != image.tobytes()


def test_legacy_document_untouched_with_opt_in_styles(tmp_path, app):
    doc = CoverDocument(width=320,height=180)
    image_layer(doc,'#143050',background=True)
    text = doc.add_text('旧版封面')
    original = CoverRenderer().render(doc)
    filename = tmp_path/'old.2bytecover'
    doc.save(filename)
    with zipfile.ZipFile(filename) as archive:
        assert json.loads(archive.read('document.json'))['version'] == 1
    restored = CoverDocument.load(filename)
    assert restored.signature() == doc.signature() and CoverRenderer().render(restored) == original
    restored.layer(text.id).style['effects'] = {'fill':{'type':'linear','color':'red','end':'yellow'}}
    assert CoverRenderer().render(restored) != original


@pytest.mark.parametrize('handle',range(8))
def test_free_transform_local_axes_shift_alt(handle):
    from twobyteasr.cover.cover_geometry import AXES, free_transform, rotate
    box = QRectF(100,50,100,60)
    axis_x,axis_y = AXES[handle]
    start = box.center()+rotate(QPointF(axis_x*50,axis_y*30),31)
    point = start+rotate(QPointF(axis_x*20,axis_y*7),31)
    resized,angle = free_transform(box,31,handle,start,point)
    assert resized.width() == pytest.approx(120 if axis_x else 100)
    assert resized.height() == pytest.approx(67 if axis_y else 60)
    anchor = resized.center()+rotate(QPointF(-axis_x*resized.width()/2,-axis_y*resized.height()/2),angle)
    assert (anchor-(box.center()*2-start)).manhattanLength() < 1e-7
    symmetric,_ = free_transform(box,31,handle,start,point,True,True)
    assert symmetric.center() == box.center() and symmetric.width()/symmetric.height() == pytest.approx(5/3)


def test_smart_canvas_safe_neighbors_and_equal_spacing():
    from twobyteasr.cover.cover_geometry import snap_rect
    canvas = QRectF(0,0,1000,500)
    neighbors = [QRectF(100,100,50,40),QRectF(190,100,50,40)]
    for box,expected in [(QRectF(476,245,50,10),(-1,0)),(QRectF(49,24,20,20),(1,1)),
                         (QRectF(151,150,23,23),(-1,0)),(QRectF(282,100,50,40),(-2,0))]:
        offset,guides = snap_rect(box,canvas,neighbors,4)
        assert (offset.x(),offset.y()) == expected and guides
    offset,guides = snap_rect(QRectF(282,100,50,40),canvas,neighbors,4)
    assert any(kind=='gap' for _,kind,_ in guides)


def test_outer_rotation_handle_moves_around_center_and_undoes(app):
    doc = CoverDocument(width=400,height=240)
    layer = image_layer(doc,'orange',(100,60)); layer.x,layer.y = 120,80
    session = CoverSession(doc); session.selected = {layer.id}
    view = CoverView(session); view.resize(640,400); view.show()
    try:
        app.processEvents(); view.set_zoom(1); view.centerOn(200,120); view.setFocus()
        QTest.keyClick(view,Qt.Key_T,Qt.ControlModifier)
        item = view.items_by_id[layer.id]
        center = item.sceneBoundingRect().center()
        start = view.item_handles(item)[8]
        stop = center+QPointF(center.y()-start.y(),0)
        QTest.mousePress(view.viewport(),Qt.LeftButton,Qt.ShiftModifier,view.mapFromScene(start))
        QTest.mouseMove(view.viewport(),view.mapFromScene(stop))
        QTest.mouseRelease(view.viewport(),Qt.LeftButton,Qt.ShiftModifier,view.mapFromScene(stop))
        assert session.document.layer(layer.id).style.get('rotation',0)==pytest.approx(90)
        assert item.sceneBoundingRect().center()==center and session.undo.count()==1
        session.undo.undo(); assert session.document.layer(layer.id).style.get('rotation',0)==0
    finally:
        view.close()


def test_canvas_ps_keys_group_clone_and_history(app):
    doc = CoverDocument(width=400,height=240)
    first = image_layer(doc,'navy',(100,60)); first.x,first.y = 20,30
    second = image_layer(doc,'green',(50,40)); second.x = 220
    session = CoverSession(doc); view = CoverView(session); view.resize(700,450); view.show()
    app.processEvents(); view.fit_canvas(); session.selected = {first.id,second.id}; session.group_selected()
    session.selected = {first.id}; view.sync_document(); view.setFocus()
    session.set_group_flag({first.id},'locked',True)
    assert all(layer.locked for layer in session.document.layers)
    session.undo.undo(); QTest.keyClick(view,Qt.Key_Right)
    assert session.document.layer(second.id).x == 221
    QTest.keyClick(view,Qt.Key_J,Qt.ControlModifier)
    assert len(session.selected)==2 and len(session.document.layers)==4
    assert session.document.layers[1].x == session.document.layers[0].x
    assert session.document.layers[1].style['group'] != session.document.layers[0].style['group']
    session.undo.setIndex(1); assert len(session.document.layers)==2
    session.selected={first.id}; view.sync_document(); QTest.keyClick(view,Qt.Key_T,Qt.ControlModifier)
    assert view.free_mode and len(view.item_handles(view.items_by_id[first.id]))==9
    QTest.keyClick(view,Qt.Key_1,Qt.ControlModifier); assert view.transform().m11()==1
    QTest.keyClick(view,Qt.Key_0,Qt.ControlModifier); assert view.auto_fit
    QTest.keyPress(view,Qt.Key_Space); assert view.space_down
    QTest.mousePress(view.viewport(),Qt.LeftButton,pos=QPoint(100,100)); assert view.pan_point is not None
    QTest.mouseRelease(view.viewport(),Qt.LeftButton,pos=QPoint(110,105)); QTest.keyRelease(view,Qt.Key_Space)
    assert not view.space_down and view.pan_point is None
    item = view.items_by_id[first.id]; center = view.mapFromScene(item.sceneBoundingRect().center()); end=center+QPoint(35,20)
    QTest.mousePress(view.viewport(),Qt.LeftButton,Qt.AltModifier,center)
    QTest.mouseMove(view.viewport(),end); QTest.mouseRelease(view.viewport(),Qt.LeftButton,Qt.AltModifier,end)
    assert len(session.document.layers)==4 and len(session.selected)==2
    QTest.keyClick(view,Qt.Key_Delete); assert len(session.document.layers)==2
    view.close()


def textured(size=(96,64)):
    rows,columns = np.indices((size[1],size[0]))
    return Image.fromarray(np.stack(((columns*12+rows*5)%220+10,(rows*18+columns*7)%170+20,
                                     ((rows//3+columns//4)%2)*120+40),axis=-1).astype('uint8'))


@pytest.mark.parametrize('key,value',[('exposure',1),('contrast',50),('saturation',-95),('temperature',70),
                                      ('vignette',85),('blur',4),('sharpen',80)])
def test_filters_are_reversible_and_source_space(app,key,value):
    from twobyteasr.cover.cover_filters import apply_filters
    source = qt_image(textured()); original = source.copy()
    assert apply_filters(source,{}) is source
    adjusted = apply_filters(source,{key:value})
    assert adjusted != original and source == original
    assert pil_image(adjusted).getchannel('A').getextrema() == (255,255)
    if key=='exposure':
        assert adjusted.pixelColor(8,8).red()==min(255,2*source.pixelColor(8,8).red())
    if key=='vignette':
        assert adjusted.pixelColor(0,0).red()<source.pixelColor(0,0).red()


@pytest.mark.parametrize('tool',['mosaic','smear'])
def test_brush_gesture_pixel_scope_undo_and_reopen(app,tmp_path,tool):
    from twobyteasr.cover.cover_filters import apply_filters
    doc = CoverDocument(width=96,height=64)
    image = textured(); raw = png(image); layer = doc.add_image(raw,'scene.png',image.size,background=True)
    session = CoverSession(doc); view = CoverView(session); view.resize(540,350); view.show(); app.processEvents(); view.fit_canvas()
    session.selected = {layer.id}; view.sync_document(); view.brush = tool; view.brush_size=9
    QTest.keyClick(view,Qt.Key_BracketRight); assert view.brush_size>9
    QTest.keyClick(view,Qt.Key_BracketLeft)
    start = view.mapFromScene(QPointF(40,32)); stop = view.mapFromScene(QPointF(56,32))
    QTest.mousePress(view.viewport(),Qt.LeftButton,pos=start); QTest.mouseMove(view.viewport(),stop)
    app.processEvents(); QTest.mouseRelease(view.viewport(),Qt.LeftButton,pos=stop)
    strokes = session.document.layer(layer.id).style['retouch']; assert len(strokes)==1 and strokes[0]['tool']==tool
    result = view.composite()
    assert result == apply_filters(qt_image(image),{},strokes)
    pixels = np.array(pil_image(result))[:,:,:3]; initial = np.array(image)
    assert (pixels[28:36,42:53]!=initial[28:36,42:53]).any() and (pixels[:10]==initial[:10]).all()
    assert doc.assets[layer.asset]==raw
    dest = tmp_path/'brush.2bytecover'; session.document.save(dest)
    assert CoverRenderer().render(CoverDocument.load(dest))==result
    QTest.keyClick(view,Qt.Key_Escape); assert not view.brush
    session.undo.undo(); assert view.composite()==qt_image(image)
    view.close()


def test_subject_fallback_transparency_registration_and_history(app):
    from twobyteasr.cover.cover_matting import create_foreground,extract_subject,png_bytes
    original = Image.new('RGB',(96,64),'#17c666'); ImageDraw.Draw(original).ellipse((25,4,79,62),fill='#ef3529')
    foreground,method = extract_subject(original)
    assert '内置回退' in method and '连通' in method
    assert foreground.getpixel((1,1))[3]==0 and foreground.getpixel((45,32))[3]==255
    assert extract_subject(foreground)[1]=='沿用素材透明通道'
    assert '中心羽化' in extract_subject(Image.new('RGB',(40,30),'gray'))[1]
    doc = CoverDocument(width=192,height=128)
    base = doc.add_image(png(original),'shot.png',original.size,background=True)
    base.style.update(filters={'blur':8,'temperature':5},rotation=4,group='g',blend_mode='multiply')
    text = doc.add_text('TITLE'); session = CoverSession(doc)
    session.edit('cutout',lambda changed:create_foreground(changed,base.id,png_bytes(foreground)))
    front = session.document.layers[-1]
    assert session.document.layers[-2].id==text.id and front.asset!=base.asset
    assert (front.x,front.y,front.width,front.height)==(base.x,base.y,base.width,base.height)
    assert front.style=={'filters':{'temperature':5},'rotation':4} and base.style['filters']['blur']==8
    session.undo.undo(); assert len(session.document.layers)==2
    session.undo.redo(); assert session.document.layers[-1].id==front.id


def test_model_discovery_preprocessing_and_failure_path(app,tmp_path):
    from types import SimpleNamespace
    from twobyteasr.cover.cover_matting import discover_models,extract_subject
    for name in ('BiRefNet-general.onnx','RMBG-1.4/onnx/model.onnx','u2net/u2netp.onnx','unknown.onnx'):
        path = tmp_path/name; path.parent.mkdir(parents=True,exist_ok=True); path.touch()
    models = discover_models([tmp_path,tmp_path]); assert [model.family for model in models]==['BiRefNet','RMBG-1.4','U2Net']
    image = Image.new('RGB',(74,53),'red')
    class Session:
        def get_inputs(self): return [SimpleNamespace(name='rgb',shape=[1,3,48,64])]
        def get_outputs(self): return [SimpleNamespace(name='mask')]
        def run(self,outputs,inputs):
            tensor = inputs['rgb']; assert outputs==['mask'] and tensor.shape==(1,3,48,64) and tensor.dtype==np.float32
            red = tensor[0,0,0,0]; assert red==pytest.approx(.5 if model.family=='RMBG-1.4' else (1-.485)/.229)
            mask = np.zeros((1,1,48,64),dtype='float32'); mask[:,:,8:32,12:56]=1
            return [mask]
    for model in models:
        extracted,how = extract_subject(image,[model],lambda _:Session())
        assert model.family in how and 'ONNX' in how and extracted.size==image.size
        assert extracted.getpixel((35,24))[3]==255 and extracted.getpixel((0,0))[3]==0
    def broken(_): raise ValueError('invalid graph')
    assert 'ValueError' in extract_subject(image,models,broken)[1]


def test_actual_video_strip_laplacian_and_exact_pts(app,tmp_path):
    import av
    from twobyteasr.cover.cover_frame_picker import FramePicker,full_frame,sample_frames,sharpness_score
    pattern = textured(); blurred = pattern.filter(ImageFilter.GaussianBlur(4))
    assert sharpness_score(pattern)>10*sharpness_score(blurred)
    video = tmp_path/'motion.mp4'
    with av.open(str(video),mode='w') as container:
        stream = container.add_stream('mpeg4',rate=6); stream.width,stream.height=pattern.size; stream.pix_fmt='yuv420p'
        for index in range(6):
            for packet in stream.encode(av.VideoFrame.from_image(pattern if index==3 else blurred)):
                container.mux(packet)
        for packet in stream.encode(): container.mux(packet)
    candidates = sample_frames(video,6); assert len(candidates)==6
    picker = FramePicker(video,candidates); choice = picker.current
    assert choice.seconds==pytest.approx(.5) and choice.score==max(item.score for item in candidates)
    assert full_frame(video,choice.pts).tobytes()==choice.image.tobytes()
    picker.strip.setCurrentRow(0); assert picker.current.seconds==0
    picker.close()


def test_dialog_is_draft_and_photo_styles_extend_outside_source(app):
    from twobyteasr.cover.cover_editor import CoverEditor
    from twobyteasr.cover.cover_style_panel import RecipeDialog
    doc=CoverDocument(width=128,height=96); photo=image_layer(doc,'#ff9020',(32,32)); editor=CoverEditor(doc)
    try:
        grade=RecipeDialog(editor,photo,True); grade.controls['temperature'].setValue(30); grade.preview()
        style,opacity=grade.recipe(); assert style['filters']=={'temperature':30} and opacity==1 and not photo.style
        grade.reject()
        effects=RecipeDialog(editor,photo); effects.advanced.setChecked(True); effects.preview()
        assert effects.tabs.count()>=4 and not photo.style; effects.reject()
        photo.style['effects']={'strokes':[{'color':'white','width':4,'align':'outer'}]}
        image=CoverRenderer().render(doc); assert image.pixelColor(46,45).getRgb()==(255,255,255,255)
        assert image.pixelColor(56,45).getRgb()==(255,144,32,255)
        assert image.pixelColor(40,45).alpha()==0
    finally:
        editor.hide(); editor.deleteLater()


def test_non_normal_jpeg_uses_composite_before_flattening(app):
    doc=CoverDocument(width=32,height=32,background='#806040',jpeg_background='white')
    layer=image_layer(doc,'#c08040'); layer.style['blend_mode']='multiply'
    renderer=CoverRenderer(); assert renderer.render(doc).pixelColor(10,10)==renderer.render(doc,jpeg=True).pixelColor(10,10)


def test_control_wheel_keeps_cursor_anchor_and_transform_exits_brush(app):
    from PySide6.QtGui import QWheelEvent
    doc = CoverDocument(width=960,height=540)
    view = CoverView(CoverSession(doc))
    try:
        view.resize(640,420); view.show(); app.processEvents(); view.set_zoom(1)
        view.centerOn(480,270)
        point = QPoint(216,166)
        before = view.mapToScene(point)
        event = QWheelEvent(QPointF(point),QPointF(view.viewport().mapToGlobal(point)),QPoint(),QPoint(0,60),
                            Qt.NoButton,Qt.ControlModifier,Qt.NoScrollPhase,False)
        QApplication.sendEvent(view.viewport(),event)
        assert view.transform().m11() == pytest.approx(1.2**.5)
        assert (view.mapToScene(point)-before).manhattanLength() < 2
        view.brush = 'mosaic'; QTest.keyClick(view,Qt.Key_T,Qt.ControlModifier)
        assert view.free_mode and view.brush is None and view.brush_drag is None
    finally:
        view.close(); view.deleteLater()


def test_missing_video_does_not_start_job_or_replace_background(app,tmp_path):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QLabel
    from twobyteasr.cover.cover_pro_tools import select_video
    doc = CoverDocument(width=96,height=64)
    image_layer(doc,'navy',background=True)
    editor = SimpleNamespace(session=CoverSession(doc),status=QLabel())
    original = doc.signature()
    select_video(editor,str(tmp_path/'missing.mp4'))
    assert editor.session.document.signature()==original and editor.session.undo.count()==0
    assert '底图保持不变' in editor.status.text()


def test_screen_pixel_respects_black_and_denied_capture(app,monkeypatch):
    from PySide6.QtGui import QColor
    from twobyteasr.cover import cover_pro_tools as tools
    from types import SimpleNamespace
    point = app.primaryScreen().geometry().center()
    monkeypatch.setattr(tools,'sys',SimpleNamespace(platform='win32'))
    monkeypatch.setattr(tools,'_windows_screen_pixel',lambda screen,position:QColor('black'))
    assert tools.sample_screen(point)==QColor('black')
    monkeypatch.setattr(tools,'_windows_screen_pixel',lambda screen,position:QColor())
    monkeypatch.setattr(tools,'QApplication',SimpleNamespace(widgetAt=lambda point:None,topLevelAt=lambda point:None))
    assert not tools.sample_screen(point).isValid()


@pytest.mark.parametrize('theme_key', ['grape', 'paper'])
def test_tool_dialog_labels_contrast_on_rendered_surface(app, theme_key):
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget
    from twobyteasr.cover.cover_widgets import style_tool_dialog
    from twobyteasr.design.ui_theme import contrast_ratio, theme_definition

    parent = QWidget()
    parent.theme = theme_definition(theme_key)
    dialog = QDialog(parent)
    style_tool_dialog(dialog, 'coverContrastProbe')
    label = QLabel('Frame')
    layout = QVBoxLayout(dialog)
    layout.addWidget(label)
    dialog.resize(190, 90)
    dialog.show()
    try:
        app.processEvents()
        background = dialog.grab().toImage().pixelColor(2, 2).name()
        ink = label.palette().color(QPalette.WindowText).name()
        assert background == parent.theme.surface.lower()
        assert contrast_ratio(ink, background) >= 4.5
    finally:
        dialog.close()
        parent.close()
