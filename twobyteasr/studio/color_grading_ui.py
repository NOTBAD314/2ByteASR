"""Color page of the right tool panel and reversible clip/adjustment commands."""
from __future__ import annotations

import colorsys
import math
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QConicalGradient, QImage, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget)

from ..playback import color_grading_engine as color
from ..playback import matte_paint
from .asset_card_look import paint_card
from .edged_controls import (LIP, CentreSlider, EdgedFrame, EdgedPushButton, EdgedToolButton, SignedSpinBox,
                             edged_sheet)

# 2026-12-20 (user: the rows were thin and hard to make out; approved draft 8, knob made smaller on
# the user's word): sizes of the page's rows and buttons.
ROW_PITCH, VALUE_HEIGHT, VALUE_WIDTH, CAPTION_WIDTH = 27, 24, 62, 78
SCOPE_HEIGHT, SECTION_HEAD, CARD_RADIUS, BUTTON_RADIUS = 90, 30, 11, 10
BUTTON_FACE, SMALL_FACE = 36, 30

BASIC_NAMES = ('色温','色调','曝光 EV','对比度','高光','阴影','白场','黑场','自然饱和度','饱和度')
HUE_NAMES = ('红','黄','绿','青','蓝','品红')
WHEEL_NAMES = ('暗部 Lift','中间调 Gamma','亮部 Gain','偏移 Offset')


def selected_clip(page):
    if not getattr(page, 'project', None): raise ValueError('请先打开工程')
    timeline = page.timeline
    selected = set(timeline.selected_segment_ids) | {timeline.selected_video_clip_id}
    matches = [(track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id in selected]
    if len(matches) != 1: raise ValueError('请在时间线上选择一个视频片段')
    return matches[0]


def color_target(page):
    """The clip the colour page and the Looks studio work on: the selected one, else the main picture at the playhead.

    2026-12-15 (user): the page is opened to grade what is on the monitor. With nothing selected its
    controls stood dead and "打开 Looks 工作室" did nothing at all. Films go before pictures, and made
    layers (text, shapes, adjustment) are graded only when they are selected.
    """
    try:
        return selected_clip(page)
    except ValueError as refusal:
        if not getattr(page, 'project', None): raise
        reason = refusal
    from ..media.animated_gif import is_frame_image
    from ..playback.playback_plan import playback_plan
    from ..timeline.studio_media_pool import asset_has_video
    plan = playback_plan(page.project)
    shown = [(track, clip, asset) for track, clip in plan.video_at(int(getattr(page.timeline, 'playhead_ms', 0)))
             if (asset := plan.assets.get(clip.asset_id)) is not None and asset_has_video(asset)
             and not (asset.video_metadata or {}).get('generator')]
    if not shown: raise reason
    track, clip, _ = next((row for row in shown if not is_frame_image(row[2].canonical_source)), shown[0])
    return track, clip


def _clip_by_identity(page, identity):
    project = getattr(page, 'project', None)
    if not project or id(project) != identity[0]: return None
    for track in project.video_tracks:
        if track.id != identity[1]: continue
        for clip in track.clips:
            if clip.id == identity[2]: return track, clip
    return None


def stored_grade(draft):
    """What the clip keeps for a draft: the normalised grade, or {} when it changes nothing."""
    grade = color.grade_spec(draft or {})
    return grade if len(grade) > 1 else {}


def apply_effects(page, updates, target='clip', expected=None, label='应用调色', clear_source=False):
    from ..projects.studio_project import VideoTrack, VideoTransform
    from ..timeline.studio_clip_edit import video_track_locked
    from .studio_transition_ui import _push
    if expected:
        # 2026-12-05: changes write themselves a moment after the drag ends; by then the
        # selection may have moved on, so the clip is found by the identity it was edited under.
        found = _clip_by_identity(page, expected)
        if found is None: raise ValueError('选择已改变，未挂载')
        track, clip = found
    else:
        track, clip = selected_clip(page)
    if target not in ('clip', 'adjustment'): raise ValueError('未知挂载目标')
    if video_track_locked(page.project, track): raise ValueError('视频轨道已锁定')
    if target == 'clip' and all(clip.effects.get(key) == val for key,val in updates.items()):
        raise ValueError('效果没有变化')
    cid = clip.id; tid = track.id
    def mutate(project):
        row = next(t for t in project.video_tracks if t.id == tid)
        original = next(c for c in row.clips if c.id == cid)
        if target == 'adjustment':
            key = uuid4().hex
            carrier = replace(original, id='c-'+key, effects={color.ADJUSTMENT:True}, audio_enabled=False, transform=VideoTransform())
            project.video_tracks.append(VideoTrack('t-'+key, '调色调整层', clips=[carrier], z_index=max((t.z_index for t in project.video_tracks), default=0)+1))
            if clear_source:
                for name in updates: original.effects.pop(name, None)
        else:
            carrier = original
        for name, value in updates.items():
            if value is None: carrier.effects.pop(name, None)
            else: carrier.effects[name] = deepcopy(value)
    if not _push(page, mutate, label): raise ValueError(page.save_state.text() or '未写入工程')
    return clip.id


def bind_color_routes(page):
    if getattr(page, '_color_bound', False): return
    color.install_preview_painter()
    from ..projects.caption_canvas import picture_size
    previous_layers = page._multitrack_preview_layers
    page._multitrack_preview_layers = lambda stamp: color.decorate_layers(
        previous_layers(stamp), stamp, (picture_size(page.project) or (0, 0))[1])
    page._color_bound = True


def _theme(key=None):
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(key or theme_key())


def _icon(name, color):
    try:
        from ..design.themed_icons import colored_icon
        return colored_icon(name, color)
    except Exception:  # icon font missing: the button keeps its text/tooltip
        from PySide6.QtGui import QIcon
        return QIcon()


class ColorWheel(QWidget):
    changed = Signal(object)
    def __init__(self, key, size=88):
        super().__init__(); self.key = key; self.neutral, self.low, self.high = color.WHEELS[key]
        self.value = [self.neutral]*3; self.setFixedSize(size, size)
        self.center_color = QColor('#e9e5ec'); self.ring_color = QColor('#19151c')
        self.setToolTip('拖动色轮添加色偏，双击复位；下方数值调整明度'); self.setAccessibleName(key+' 色轮')

    def set_colors(self, center, ring):
        self.center_color = QColor(center); self.ring_color = QColor(ring); self.update()

    def disk(self):
        radius = max(1., min(self.width(), self.height())/2-1)
        return QPointF(self.width()/2,self.height()/2), radius

    def paintEvent(self, event):
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing)
        center,radius = self.disk(); grad = QConicalGradient(center,0)
        for index in range(7): grad.setColorAt(index/6,QColor.fromHsvF(index%6/6,.68,1.))
        painter.setPen(Qt.NoPen); painter.setBrush(grad); painter.drawEllipse(center,radius,radius)
        fade=QRadialGradient(center,radius); inner=QColor(self.center_color); clear=QColor(self.center_color); clear.setAlpha(0)
        fade.setColorAt(0,inner); fade.setColorAt(.66,clear); fade.setColorAt(1,clear)
        painter.setBrush(fade); painter.drawEllipse(center,radius,radius)
        hue=colorsys.rgb_to_hsv(*(v-min(self.value) for v in self.value))[0]*math.tau
        reach=min(1.,(max(self.value)-min(self.value))/self.span())*radius*.9
        marker=center+QPointF(math.cos(hue)*reach,-math.sin(hue)*reach)
        painter.setBrush(Qt.white); painter.setPen(QPen(self.ring_color,2)); painter.drawEllipse(marker,5,5); painter.end()

    def span(self): return min(1., (self.high-self.low)/2)

    def choose(self,event):
        center,radius = self.disk(); delta = event.position()-center
        angle = math.atan2(-delta.y(),delta.x())%math.tau/math.tau
        reach=min(1., math.hypot(delta.x(),delta.y())/radius)*self.span(); rgb=colorsys.hsv_to_rgb(angle,1,1)
        self.set_values([sum(self.value)/3 + (v-sum(rgb)/3)*reach for v in rgb]); self.changed.emit(list(self.value))

    def set_values(self,values):
        self.value=[max(self.low,min(self.high,float(v))) for v in values]; self.update()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton: self.choose(event)
    def mouseMoveEvent(self,event):
        if event.buttons() & Qt.LeftButton: self.choose(event)
    def mouseDoubleClickEvent(self,event):
        self.set_values([self.neutral]*3); self.changed.emit(list(self.value))


class CurveEditor(QWidget):
    changed=Signal()
    def __init__(self):
        super().__init__(); self.channel='red'; self.curves={}; self.drag=None; self.histogram=None
        self.background=QColor('#0e0c10'); self.grid=QColor('#342d3a')
        self.setMinimumSize(135,90); self.setFixedHeight(168); self.setToolTip('单击插入、拖动控制点；右键删除内点')
        self.setAccessibleName('RGB 曲线编辑器')
    def set_colors(self,background,grid): self.background=QColor(background); self.grid=QColor(grid); self.update()
    def points(self): return self.curves.setdefault(self.channel,[[0.,0.],[1.,1.]])
    def box(self): return QRectF(self.rect()).adjusted(8,8,-8,-8)
    def position(self,point):
        box=self.box(); return QPointF(box.left()+point[0]*box.width(),box.bottom()-point[1]*box.height())
    def coords(self,event):
        box=self.box(); pos=event.position()
        return [max(0.,min(1.,(pos.x()-box.left())/box.width())),max(0.,min(1.,(box.bottom()-pos.y())/box.height()))]
    def paintEvent(self,event):
        painter=QPainter(self); painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen); painter.setBrush(self.background); painter.drawRoundedRect(QRectF(self.rect()),6,6)
        painter.setPen(QPen(self.grid,1))
        for step in range(5):
            delta=step/4; painter.drawLine(self.position([delta,0]),self.position([delta,1])); painter.drawLine(self.position([0,delta]),self.position([1,delta]))
        colors=dict(red='#fc797a',green='#79dfa1',blue='#75aaff')
        if self.histogram is not None:
            # 2026-12-05 (user): the curve shows that channel's levels behind it.
            row=np.asarray(self.histogram[color.CHANNELS.index(self.channel)],dtype='f8');box=self.box()
            peak=max(1.,float(np.percentile(row[1:-1],99.5))*1.05);path=QPainterPath(QPointF(box.left(),box.bottom()))
            for index,value in enumerate(row):
                path.lineTo(box.left()+box.width()*index/(len(row)-1),box.bottom()-box.height()*min(1.,value/peak)*.9)
            path.lineTo(box.right(),box.bottom());path.closeSubpath()
            fill=QColor(colors[self.channel]);fill.setAlpha(46);painter.setPen(Qt.NoPen);painter.setBrush(fill);painter.drawPath(path)
        painter.setPen(QPen(QColor(colors[self.channel]),2))
        pts=[self.position(pt) for pt in self.points()]
        for a,b in zip(pts,pts[1:]): painter.drawLine(a,b)
        painter.setBrush(QColor(colors[self.channel]));
        for pt in pts: painter.drawEllipse(pt,3,3)
        painter.end()
    def mousePressEvent(self,event):
        pts=self.points(); near=min(range(len(pts)),key=lambda i:(self.position(pts[i])-event.position()).manhattanLength())
        hit=(self.position(pts[near])-event.position()).manhattanLength()<12
        if event.button()==Qt.RightButton:
            if hit and 0<near<len(pts)-1: pts.pop(near); self.update(); self.changed.emit()
            return
        if not hit:
            pt=self.coords(event)
            if not .001<pt[0]<.999 or any(abs(a[0]-pt[0])<.001 for a in pts) or len(pts)>=256:return
            pts.append(pt);pts.sort();near=pts.index(pt);self.changed.emit()
        self.drag=near; self.update()
    def mouseMoveEvent(self,event):
        if self.drag is None:return
        pts=self.points(); index=self.drag; xx,yy=self.coords(event)
        if index==0 or index==len(pts)-1:xx=pts[index][0]
        else:xx=max(pts[index-1][0]+.00001,min(pts[index+1][0]-.00001,xx))
        pts[index]=[xx,yy];self.update();self.changed.emit()
    def mouseReleaseEvent(self,event): self.drag=None


class Scopes(QWidget):
    """Luma waveform of the sampled frame."""
    def __init__(self):
        super().__init__(); self.image=None; self.setMinimumSize(125,87)
        self.background=QColor('#0c1210'); self.grid=QColor(153,179,190,90)
    def set_colors(self,background,grid):
        self.background=QColor(background); self.grid=QColor(grid); self.grid.setAlpha(150); self.update()
    def set_data(self,counts):
        density=np.log1p(counts); value=np.uint8(np.clip(density/max(.01,density.max())*255,0,255))
        channels=(value*.37,value*.98,value*.74)
        self.image=color.rgba_image(np.stack([*channels,np.full_like(value,255)],axis=2).astype('u1'));self.update()
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen);painter.setBrush(self.background);painter.drawRoundedRect(QRectF(self.rect()),CARD_RADIUS,CARD_RADIUS)
        box=QRectF(self.rect()).adjusted(4,4,-4,-4)
        if isinstance(self.image,QImage):
            painter.setCompositionMode(QPainter.CompositionMode_Plus);painter.drawImage(box,self.image)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setPen(QPen(self.grid,1));painter.setBrush(Qt.NoBrush)
        for step in range(1,4):
            yy=box.top()+box.height()*step/4;painter.drawLine(QPointF(box.left(),yy),QPointF(box.right(),yy))
        painter.end()


class Histogram(Scopes):
    """RGB histogram of the sampled frame: three additive filled channels."""
    def __init__(self):
        super().__init__(); self.counts=None
    def set_data(self,counts):
        self.counts=None if counts is None else np.asarray(counts,dtype='f8'); self.update()
    def paintEvent(self,event):
        super().paintEvent(event)
        if self.counts is None:return
        from PySide6.QtGui import QPainterPath
        painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing);box=QRectF(self.rect()).adjusted(4,6,-4,-4)
        # Scale by the inner bins so a black border (bin 0) does not flatten the rest.
        peak=max(1.,float(np.percentile(self.counts[:,1:-1],99.5))*1.05)
        painter.setCompositionMode(QPainter.CompositionMode_Plus);painter.setPen(Qt.NoPen)
        for row,name in enumerate(('#e05555','#4fc46f','#4f7fe0')):
            path=QPainterPath(QPointF(box.left(),box.bottom()));bins=len(self.counts[row])
            for index,value in enumerate(self.counts[row]):
                path.lineTo(box.left()+box.width()*index/(bins-1),box.bottom()-box.height()*min(1.,value/peak))
            path.lineTo(box.right(),box.bottom());path.closeSubpath()
            fill=QColor(name);fill.setAlpha(170);painter.setBrush(fill);painter.drawPath(path)
        painter.end()


def _paint_layers(layers, selected, draft, look, stamp, size, *, until_selected=False):
    """(the canvas, the selected layer's graded picture before its look).

    ``until_selected``: only that picture is wanted, so nothing is painted that it does not need.
    """
    from ..exports.frame_export import decode_frame
    from ..exports.video_export import paint_layer
    from ..playback import layer_crop
    from ..playback import puppet_layer
    from ..playback import content_layer
    from ..playback.adjustment_transform import is_adjustment
    from ..playback.layer_shutter import frame_of, with_motion
    from ..playback.video_compositor import apply_chroma_key, layer_geometry, redacted_frame
    from .looks_widgets import LookPicture
    width,height=size
    canvas=QImage(width,height,QImage.Format_ARGB32_Premultiplied);canvas.fill(Qt.black);painter=QPainter(canvas)
    picture=None
    # A stack with a 3D layer is drawn by the shared composer, as in the monitor and the export.
    from ..playback import space_composer
    space=_SPACE.frame(width,height,opaque=True) if space_composer.wants(layers) else None
    mattes=_MATTES.frame(layers,size,size,stamp)        # 轨道遮罩; None without any
    def settle():
        """Draw the layers handed over so far; what follows reads the picture."""
        if space is not None:
            painter.end();space.finish(canvas);painter.begin(canvas);painter.setRenderHint(QPainter.SmoothPixmapTransform)
    def before_look(image,effects,local_ms,layer):
        graded=color.color_image(image,{color.GRADE:effects.get(color.GRADE)},local_ms)
        return LookPicture(color.rgba_array(graded),local_ms,effects.get('object_masks'),layer['source_ms'])
    below=any(layer['clip_id']==selected and is_adjustment(layer['effects']) for layer in layers)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    try:
        for layer,as_matte in (mattes.passes(layers,idle=True) if mattes is not None else ((layer,False) for layer in layers)):
            chosen=layer['clip_id']==selected
            if until_selected and not chosen and not below:continue
            effects=dict(layer['effects']); local_ms=max(0,stamp-layer['timeline_in_ms']); fx=layer.get('transition_fx')
            if chosen:effects.update({color.GRADE:draft,color.LOOKS:look})
            motion=(fx or {}).get('motion')
            if fx and fx.get('color_pass'):
                prior=fx['prior']
                fx=with_motion(prior,motion,effects) if motion and (prior or not is_adjustment(effects)) else prior
            if chosen and is_adjustment(effects):
                settle()
                picture=before_look(canvas.copy(),effects,local_ms,layer)
                if until_selected:break
                if fx and (fx.get('catalog') or {}).get('adjustment'):
                    fx=dict(fx,catalog=dict({key:value for key,value in fx['catalog'].items() if key!='color_effects'},
                                            color_local_ms=local_ms,**({'color_effects':effects} if color.changes_color(effects) else {})))
            if effects.get(color.ADJUSTMENT) and effects.get('fxLayer') != 'adjustment':
                settle()
                def adjust():
                    color.adjustment(painter,effects,local_ms,(layer.get('transform') or {}).get('opacity',1.), source_ms=layer['source_ms'],
                                     geometry=layer_geometry(width,height,dict(layer,effects=effects),width,height),motion=motion)
                if mattes is not None:mattes.limit(painter,layer,adjust)
                else:adjust()
                continue
            image,_=decode_frame(layer['source_path'],Fraction(layer['source_ms'],1000))
            view = content_layer.viewport(effects, *layer_geometry(width,height,layer,image.width(),image.height()), width,height)
            if view is not None:
                layer = dict(layer, vector_view=view, picture_size=(image.width(),image.height()))
            image=content_layer.layer_picture(image,effects,layer['source_ms'],purpose='preview',frame_ms=frame_of(layer),view=view)
            image=puppet_layer.layer_picture(image,effects,layer['source_ms'],purpose='preview')
            image=redacted_frame(image,effects,layer['source_ms'],layer.get('source_w',0),layer.get('source_h',0))
            chroma=effects.get('chromaKey') or {}
            if chroma.get('enabled') and not puppet_layer.video_texture(effects):image=apply_chroma_key(image,chroma)
            if view is None and not puppet_layer.video_texture(effects):
                image=image.scaled(width,height,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            image=layer_crop.picture(image,dict(layer,effects=effects))
            if chosen and picture is None:
                picture=before_look(image,effects,local_ms,layer)
                if until_selected:break
            image=color.color_image(image,effects,local_ms,layer['source_ms'])
            paint_layer(painter,width,height,image,dict(layer,effects=dict(effects,chromaKey={}),crop_applied=True),fx,
                        space=space,source_ms=layer['source_ms'],mattes=mattes,as_matte=as_matte)
        settle()
    finally:painter.end()
    return canvas,picture


def _space_composer():
    from ..playback import space_composer
    return space_composer.Composer('snapshot', wait=False)


class _Lazy:
    """The snapshot painter's composer, made when a 3D layer first needs it."""
    def __init__(self): self._made=None
    def frame(self,*arguments,**named):
        if self._made is None:self._made=_space_composer()
        return self._made.frame(*arguments,**named)


_SPACE=_Lazy()
_MATTES=matte_paint.Mattes('snapshot',wait=False)


def _unified_snapshot(layers, selected, draft, stamp, size):
    """Measure the actual W8 raster, leaving the selected source for the Looks thumbnail."""
    from ..exports.frame_export import decode_frame
    from ..playback import layer_crop, unified_render
    from ..playback.render_frame_ir import deferred_effects
    from ..playback.unified_planes import location, pack, stream_metadata
    from ..playback.video_decode_worker import sdr_matrix
    from .looks_widgets import LookPicture
    rows, images, picture = [], [], None
    for row in layers:
        source = row.get('render_source') or row
        effects = dict(source.get('effects') or {})
        if row['clip_id'] == selected:
            effects.update({color.GRADE: draft, color.LOOKS: None})
        if deferred_effects(effects):
            return None
        raw = dict(source, effects=effects)
        if raw.get('keyframe_source'):
            raw['keyframe_source'] = raw['keyframe_source'][0], effects
        rows.append(dict(row, render_source=raw))
    for row in rows:
        def capture(frame, sar):
            info = dict(matrix=sdr_matrix(frame.colorspace, frame.height), full=frame.color_range == 2,
                        chroma_location=location(stream_metadata(row['source_path'])))
            row.update(unified_render.source_colour(row, info))
            row['render_planes'] = pack(frame, sar)
        target = unified_render.demand(row, stamp)
        when = Fraction(str(row['source_ms'] if target is None else target))/1000
        image, _ = decode_frame(row['source_path'], when, capture_source=capture)
        if row.get('render_planes') is None:
            row.pop('render_planes', None)
        images.append(image)
        if row['clip_id'] == selected:
            local = max(0, stamp-row['timeline_in_ms'])
            graded = color.color_image(layer_crop.picture(image, row), {color.GRADE: draft}, local)
            picture = LookPicture(color.rgba_array(graded), local, None, row['source_ms'])
    at = unified_render.preview_stamp(stamp, rows[0].get('render_fps'))
    canvas = unified_render.preview(None, 'scopes', size, at, rows, images)
    return (canvas, picture) if canvas is not None else None


def preview_snapshot(layers, selected, draft, stamp, aspect, look=None):
    size=(max(2,round(300*aspect)),300) if aspect<1 else (480,max(2,round(480/aspect)))
    from ..playback import unified_render
    result = None
    if unified_render.enabled() and layers and not color.has_look({color.LOOKS: look}):
        try:
            result = _unified_snapshot(layers, selected, draft, stamp, size)
        except Exception as error:
            unified_render.log.info('unified_wgpu scopes fallback: %s', error)
    canvas,picture=result or _paint_layers(layers,selected,draft,look,stamp,size)
    pixels=color.rgba_array(canvas)
    wave=color.waveform(pixels,192,192)
    histogram=np.stack([np.bincount(pixels[...,channel].ravel(),minlength=256) for channel in range(3)])
    return canvas,(wave,histogram,picture)


def look_picture(layers, selected, draft, stamp, aspect, longest=1280):
    """The selected layer's graded picture for the Looks studio, at most ``longest`` pixels long."""
    size=(max(2,round(longest*aspect)),longest) if aspect<1 else (longest,max(2,round(longest/aspect)))
    return _paint_layers(layers,selected,draft,None,stamp,size,until_selected=True)[1]


# 2026-12-03 (W3E 合并版 ③): the grading workbench is a narrow page of the
# right tool panel (~440 px). One scope at a time on top, the four wheels in
# one row, the other controls in collapsible sections whose header shows a
# short summary while collapsed. Before this it was a 1130×710 QDialog.
BASIC_SHORT = ('色温','色调','曝光','对比度','高光','阴影','白场','黑场','自然饱和度','饱和度')
WHEEL_SHORT = ('Lift','Gamma','Gain','Offset')
# 2026-12-10 (user): the vectorscope was unreadable to them and is gone; a mode asked for that no
# longer exists (e.g. 'vector') shows the waveform.
SCOPE_MODES = (('wave','波形'),('histogram','直方图'))
CHANNEL_NAMES = ('红','绿','蓝')
IDENTITY_CURVE = [[0.,0.],[1.,1.]]


def summaries(spec):
    """Collapsed-header summaries for each section, from a draft spec."""
    spec=spec or {}
    changed=[f'{name} {spec[key]:+.2f}' for key,name in zip(color.BASIC,BASIC_SHORT) if abs(spec.get(key,0.) or 0.)>=.005]
    basic=(' · '.join(changed[:2])+(f' 等 {len(changed)} 项' if len(changed)>2 else '')) if changed else '未调整'
    wheels=[name for (key,(neutral,_,_)),name in zip(color.WHEELS.items(),WHEEL_SHORT)
            if any(abs(float(v)-neutral)>=.005 for v in (spec.get(key) or [neutral]*3))]
    hsl=[name for hue,name in zip(color.HUES,HUE_NAMES) if any(abs(float(v))>=.005 for v in (spec.get('hsl') or {}).get(hue,[0,0,0]))]
    curves=[name for channel,name in zip(color.CHANNELS,CHANNEL_NAMES)
            if (spec.get('curves') or {}).get(channel,IDENTITY_CURVE) not in (IDENTITY_CURVE,[])]
    lut=spec.get('lut') or {}
    return dict(wheels=' · '.join(wheels)+' 已调' if wheels else '未调整', basic=basic, looks='未套用',
                hsl=' · '.join(hsl)+' 已调' if hsl else '未调整',
                curves=' · '.join(curves)+' 已调' if curves else '未调整',
                lut=f"{Path(lut['path']).name} · {round(lut.get('strength',1)*100)}%" if lut.get('path') else '未加载')


class Section(QWidget):
    """A collapsible block: full-width header (chevron, title, summary) over a body.

    2026-12-20 (user): each block is one card, with a fine edge and a darker lower edge, so a group
    reads apart from the scope above it and the buttons below."""
    toggled=Signal(bool)
    def __init__(self, key, title, body, expanded=False):
        super().__init__(); self.key=key; self.body=body; self.icon_color='#a69ba6'; self.card_colours=None
        layout=QVBoxLayout(self); layout.setContentsMargins(1,1,1,1+LIP); layout.setSpacing(0)
        self.header=QPushButton(); self.header.setObjectName('colorSectionHeader'); self.header.setCheckable(True)
        self.header.setCursor(Qt.PointingHandCursor); self.header.setFixedHeight(SECTION_HEAD); self.header.setAccessibleName(title)
        row=QHBoxLayout(self.header); row.setContentsMargins(11,0,11,0); row.setSpacing(8)
        self.arrow=QLabel(); self.arrow.setFixedSize(12,12); self.title=QLabel(title); self.title.setObjectName('colorSectionTitle')
        self.summary=QLabel(); self.summary.setObjectName('colorSectionSummary')
        for label in (self.arrow,self.title,self.summary): label.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.arrow); row.addWidget(self.title); row.addStretch(1); row.addWidget(self.summary)
        layout.addWidget(self.header); layout.addWidget(body)
        self.header.setChecked(expanded); self.header.toggled.connect(self._toggled); self._toggled(expanded)
    def set_card_colours(self,colours): self.card_colours=colours; self.update()
    def card_rect(self): return QRectF(self.rect()).adjusted(0,0,0,-LIP)
    def paintEvent(self,event):
        if self.card_colours is None: return
        painter=QPainter(self); paint_card(painter,self.card_rect(),self.card_colours,radius=CARD_RADIUS); painter.end()
    def is_expanded(self): return self.header.isChecked()
    def set_expanded(self,on): self.header.setChecked(bool(on))
    def _toggled(self,on):
        self.body.setVisible(on); self.summary.setVisible(not on); self._arrow(); self.toggled.emit(on)
    def _arrow(self):
        icon=_icon('fa5s.chevron-down' if self.is_expanded() else 'fa5s.chevron-right',self.icon_color)
        self.arrow.setPixmap(icon.pixmap(10,10))
    def set_icon_color(self,value): self.icon_color=value; self._arrow()
    def set_summary(self,text):
        self.summary.setText(self.summary.fontMetrics().elidedText(text,Qt.ElideRight,230)); self.summary.setToolTip(text)
        self.header.setAccessibleDescription(text)
    def summary_text(self): return self.summary.toolTip()


class _WheelScrollsPage(QObject):
    """Wheel over a slider, number or colour wheel goes to the page's scroll bar instead."""
    def __init__(self,scroll):
        super().__init__(scroll);self.scroll=scroll
    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.Wheel:
            QApplication.sendEvent(self.scroll.verticalScrollBar(),event);return True
        return False


class GradingPanel(QWidget):
    """Color page for the right tool panel; `open_color_panel` hosts it in a window when there is no panel."""
    def __init__(self,page,parent=None):
        super().__init__(parent);self.page=page;self.busy=False;self._theme_key=None;self._theme_look=None;self._pin_colors=None
        self.setObjectName('colorWorkbench');self.setAttribute(Qt.WA_StyledBackground,True);self.setWindowTitle('调色')
        if getattr(page,'_color_panel',None) is None:
            try:page._color_panel=self
            except AttributeError:pass
        self.identity=None;self.prior=None;self.draft={};self.spec_revision=0;self.last=None;self.pending=None;self.generation=0
        self.snapshot=None
        pool=self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='color-scopes')
        self.destroyed.connect(lambda *_:pool.shutdown(wait=False,cancel_futures=True))
        self.outer=outer=QVBoxLayout(self);outer.setContentsMargins(10,0,10,0);outer.setSpacing(0)
        head=QHBoxLayout();head.setContentsMargins(2,6,2,0);head.setSpacing(8);outer.addLayout(head)
        # 2026-12-20: the track (V1) is a filled badge before the clip's name.
        self.track_badge=QLabel();self.track_badge.setObjectName('colorTrackBadge');self.track_badge.hide();head.addWidget(self.track_badge)
        self.target=QLabel();self.target.setObjectName('colorTarget');self.target.setMaximumWidth(380);head.addWidget(self.target);head.addStretch(1)
        self.scope_box=self._build_scopes();outer.addWidget(self.scope_box)
        # 2026-12-31 (user: a frame inside a frame): the groups lie on the page itself, with no tray round them.
        self.scroll=QScrollArea();self.scroll.setObjectName('colorTray');self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);outer.addWidget(self.scroll,1)
        content=QWidget();content.setObjectName('colorContent');self.scroll.setWidget(content)
        self.content_layout=QVBoxLayout(content);self.content_layout.setContentsMargins(0,2,0,2);self.content_layout.setSpacing(8)
        self.sections={}
        # 2026-12-05 (user): 基础校正 first, then 色轮, both open; Looks right after them.
        for key,title,body,expanded in (('basic','基础校正',self._build_basic(),True),('wheels','色轮',self._build_wheels(),True),
                                         ('looks','Looks',self._build_looks(),True),('curves','RGB 曲线',self._build_curves(),False),
                                         ('hsl','六色 HSL',QWidget(),False),('lut','3D LUT',self._build_lut(),False)):
            section=self.sections[key]=Section(key,title,body,expanded);self.content_layout.addWidget(section)
        self._hues = None
        self.sections['hsl'].toggled.connect(lambda shown: shown and self._ensure_hsl())
        self.content_layout.addStretch(1)
        outer.addWidget(self._build_footer())
        self.timer=QTimer(self);self.timer.setInterval(110);self.timer.timeout.connect(self.tick)
        # 2026-12-05 (user): no 应用到片段 — the picture follows the controls at once and the
        # change writes itself to the clip shortly after the mouse is released (one undo step per drag).
        self.commit_timer=QTimer(self);self.commit_timer.setSingleShot(True);self.commit_timer.setInterval(260)
        self.commit_timer.timeout.connect(self.commit_live)
        self.apply_theme();self.refresh_summaries()
        # 2026-12-06 (user): the wheel over a value scrolls the page; it never changes the value.
        self.wheel_guard=_WheelScrollsPage(self.scroll)
        for widget in content.findChildren(QWidget):
            if isinstance(widget,(QSlider,QDoubleSpinBox,ColorWheel)):widget.installEventFilter(self.wheel_guard)

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange,QEvent.Type.PaletteChange) and getattr(self,'_theme_key',None) and self._theme_look!=self._look_now():
            self.apply_theme()     # the theme changed while the page is open

    # ----- construction -------------------------------------------------
    def _build_scopes(self):
        box=QFrame();box.setObjectName('colorScopeBox');layout=QVBoxLayout(box);layout.setContentsMargins(0,4,0,6);layout.setSpacing(6)
        row=QHBoxLayout();row.setSpacing(6);layout.addLayout(row)
        seg=self.scope_seg=EdgedFrame();seg.setObjectName('colorSeg');seg_row=QHBoxLayout(seg);seg_row.setContentsMargins(3,3,3,3+LIP);seg_row.setSpacing(2)
        self.scope_group=QButtonGroup(self);self.scope_buttons={}
        for index,(key,label) in enumerate(SCOPE_MODES):
            button=QToolButton();button.setText(label);button.setCheckable(True);button.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            button.setFixedHeight(28);button.setCursor(Qt.PointingHandCursor);button.setAccessibleName(label+' 示波器')
            self.scope_group.addButton(button,index);self.scope_buttons[key]=button;seg_row.addWidget(button)
        row.addWidget(seg,1)
        self.pin=EdgedToolButton();self.pin.setObjectName('colorPin');self.pin.setCheckable(True);self.pin.setChecked(True)
        self.pin.setFixedSize(38,34+LIP);self.pin.setCursor(Qt.PointingHandCursor)
        self.pin.setToolTip('固定示波器：开时示波器留在顶部，关时随下方内容滚动');self.pin.setAccessibleName('固定示波器')
        self.pin.toggled.connect(self.set_pinned);row.addWidget(self.pin)
        self.scope_stack=QStackedWidget();self.scope_stack.setFixedHeight(SCOPE_HEIGHT)
        self.scope_stack.setToolTip('示波器按当前画面取样，非广播电平认证')
        self.wave=Scopes();self.histogram=Histogram()
        for widget in (self.wave,self.histogram):self.scope_stack.addWidget(widget)
        layout.addWidget(self.scope_stack)
        self.scope_group.idToggled.connect(lambda index,on:on and self.scope_stack.setCurrentIndex(index))
        self.scope_buttons['wave'].setChecked(True)
        return box

    def _build_wheels(self):
        body=QWidget();grid=QGridLayout(body);grid.setContentsMargins(10,0,10,10);grid.setHorizontalSpacing(8);grid.setVerticalSpacing(6)
        self.wheels={}
        for i,(key,label) in enumerate(zip(color.WHEELS,WHEEL_NAMES)):
            wheel=ColorWheel(key);spin=self.spin(wheel.low,wheel.high);spin.setValue(wheel.neutral);spin.setAccessibleName(label+' 明度')
            spin.setFixedWidth(VALUE_WIDTH);caption=QLabel(label);caption.setObjectName('colorCaption')
            self.wheels[key]=(wheel,spin);grid.addWidget(caption,0,i,alignment=Qt.AlignCenter);grid.addWidget(wheel,1,i,alignment=Qt.AlignCenter)
            grid.addWidget(spin,2,i,alignment=Qt.AlignCenter);grid.setColumnStretch(i,1)
            wheel.changed.connect(lambda _,key=key:self.wheel_changed(key));spin.valueChanged.connect(lambda v,key=key:self.luma_changed(key,v))
        return body

    def _build_basic(self):
        # 2026-12-20: a row is 27 px (the value box and the gap under it), so a screen shows no fewer rows than before.
        body=QWidget();grid=QGridLayout(body);grid.setContentsMargins(12,0,12,8);grid.setHorizontalSpacing(10);grid.setVerticalSpacing(ROW_PITCH-VALUE_HEIGHT);self.basic={}
        for i,((key,(low,high)),label) in enumerate(zip(color.BASIC.items(),BASIC_NAMES)):
            slide=CentreSlider();slide.setRange(int(low*100),int(high*100));spin=self.spin(low,high);spin.setFixedWidth(VALUE_WIDTH);self.basic[key]=(slide,spin)
            caption=QLabel(label);caption.setObjectName('colorRowName');caption.setFixedWidth(CAPTION_WIDTH)
            slide.setAccessibleName(label);spin.setAccessibleName(label+' 数值');grid.addWidget(caption,i,0);grid.addWidget(slide,i,1);grid.addWidget(spin,i,2)
            slide.valueChanged.connect(lambda v,s=spin:s.setValue(v/100));spin.valueChanged.connect(lambda v,s=slide:s.setValue(round(v*100)))
            spin.valueChanged.connect(lambda v,key=key:self.set_parameter(key,v))
        grid.setColumnStretch(1,1);return body

    def _build_looks(self):
        from .looks_panel import LooksSection
        self.looks=LooksSection();self.looks.changed.connect(self.touched)
        self.looks.import_wanted.connect(self.choose_lut);self.looks.studio_wanted.connect(self.open_studio)
        return self.looks

    @property
    def hues(self):
        self._ensure_hsl()
        return self._hues

    def _ensure_hsl(self):
        if self._hues is not None:
            return
        body = self.sections['hsl'].body
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        editor = self._build_hsl()
        layout.addWidget(editor)
        busy, self.busy = self.busy, True
        try:
            for hue, spins in self._hues.items():
                for spin, value in zip(spins, self.draft.get('hsl', {}).get(hue, [0]*3)):
                    spin.installEventFilter(self.wheel_guard)
                    spin.setValue(value)
        finally:
            self.busy = busy

    def _build_hsl(self):
        body=QWidget();grid=QGridLayout(body);grid.setContentsMargins(12,0,12,10);grid.setHorizontalSpacing(6);grid.setVerticalSpacing(5);self._hues={}
        for j,name in enumerate(('色相 °','饱和度','亮度')):
            caption=QLabel(name);caption.setObjectName('colorMuted');grid.addWidget(caption,0,j+1,alignment=Qt.AlignCenter);grid.setColumnStretch(j+1,1)
        for i,(hue,label) in enumerate(zip(color.HUES,HUE_NAMES),1):
            caption=QLabel(label);caption.setObjectName('colorRowName');caption.setFixedWidth(40);grid.addWidget(caption,i,0);self.hues[hue]=[]
            for j,(low,high) in enumerate(((-180,180),(-1,1),(-1,1))):
                spin=self.spin(low,high,0 if not j else 2);spin.setAccessibleName(label+('色相','饱和度','亮度')[j]);grid.addWidget(spin,i,j+1);self.hues[hue].append(spin)
                spin.valueChanged.connect(lambda _,hue=hue:self.hue_changed(hue))
        return body

    def _build_curves(self):
        body=QWidget();layout=QVBoxLayout(body);layout.setContentsMargins(12,0,12,10);layout.setSpacing(8)
        seg=self.channel_seg=EdgedFrame();seg.setObjectName('colorSeg');row=QHBoxLayout(seg);row.setContentsMargins(3,3,3,3+LIP);row.setSpacing(2)
        self.channel=QButtonGroup(self)
        for index,label in enumerate(('红 R','绿 G','蓝 B')):
            button=QToolButton();button.setText(label);button.setCheckable(True);button.setFixedHeight(24);button.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            button.setAccessibleName(label+' 曲线');self.channel.addButton(button,index);row.addWidget(button)
        self.channel.button(0).setChecked(True);self.channel.idClicked.connect(self.change_channel)
        self.curve=CurveEditor();self.curve.changed.connect(self.curve_changed)
        layout.addWidget(seg);layout.addWidget(self.curve);return body

    def _build_lut(self):
        body=QWidget();layout=QVBoxLayout(body);layout.setContentsMargins(12,0,12,10);layout.setSpacing(8)
        row=QHBoxLayout();row.setSpacing(6);layout.addLayout(row)
        imp=self.lut_import=EdgedPushButton('导入 .cube…');imp.clicked.connect(self.choose_lut);row.addWidget(imp)
        self.lut_label=QLabel('未加载');self.lut_label.setObjectName('colorCaption');self.lut_label.setMinimumWidth(40)
        self.lut_label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);row.addWidget(self.lut_label,1)
        clear=self.lut_clear=EdgedPushButton('移除');clear.setToolTip('移除 LUT');clear.setAccessibleName('移除 LUT');clear.clicked.connect(self.clear_lut);row.addWidget(clear)
        for button in (imp,clear):button.setObjectName('colorEdgedSmall')
        row=QHBoxLayout();row.setSpacing(8);layout.addLayout(row);caption=QLabel('强度');caption.setObjectName('colorCaption');row.addWidget(caption)
        self.strength=CentreSlider();self.strength.setRange(0,100);self.strength.setValue(100);self.strength.setAccessibleName('LUT 强度');row.addWidget(self.strength,1)
        self.strength_value=QLabel('100%');self.strength_value.setObjectName('colorCaption');self.strength_value.setFixedWidth(40)
        self.strength_value.setAlignment(Qt.AlignRight|Qt.AlignVCenter);row.addWidget(self.strength_value)
        self.strength.valueChanged.connect(self.lut_strength);return body

    def _build_footer(self):
        footer=QFrame();footer.setObjectName('colorFooter');layout=QVBoxLayout(footer);layout.setContentsMargins(0,6,0,6);layout.setSpacing(4)
        row=QHBoxLayout();row.setSpacing(6);layout.addLayout(row)
        # 2026-12-20: 复位, 撤销 and 重做 together on the left, 挂到调整图层 on the right; each has an edge and a lower edge.
        self.reset_button=EdgedPushButton('复位');self.reset_button.setToolTip('清除这个片段的调色（可撤销）')
        self.reset_button.clicked.connect(self.reset_draft);row.addWidget(self.reset_button)
        self.undo_button=EdgedToolButton();self.redo_button=EdgedToolButton()
        for button,tip,redo in ((self.undo_button,'撤销',False),(self.redo_button,'重做',True)):
            button.setObjectName('colorEdged');button.setToolTip(tip);button.setAccessibleName(tip);button.setFixedSize(BUTTON_FACE,BUTTON_FACE+LIP)
            button.clicked.connect(lambda _=False,redo=redo:self.history(redo));row.addWidget(button)
        row.addStretch(1)
        stack=getattr(self.page,'undo_stack',None)
        if stack is not None and hasattr(stack,'canUndoChanged'):
            self.undo_button.setEnabled(stack.canUndo());self.redo_button.setEnabled(stack.canRedo())
            stack.canUndoChanged.connect(self.undo_button.setEnabled);stack.canRedoChanged.connect(self.redo_button.setEnabled)
        self.adjust_button=EdgedPushButton('挂到调整图层');self.adjust_button.setToolTip('把当前调色做成一条调整图层，影响下方所有轨道')
        self.adjust_button.clicked.connect(lambda:self.apply('adjustment'));row.addWidget(self.adjust_button)
        for button in (self.reset_button,self.adjust_button):
            button.setObjectName('colorEdged');button.setCursor(Qt.PointingHandCursor)
        self.status=QLabel('改动即时生效并写入片段，可撤销');self.status.setObjectName('colorStatus');self.status.setWordWrap(True);layout.addWidget(self.status)
        return footer

    # ----- theme ----------------------------------------------------------
    def _look_now(self):
        from ..design.tray_colours import tray_colours
        theme=_theme();return theme.key,tray_colours(theme)
    def apply_theme(self,key=None):
        from ..design.tray_colours import tray_colours
        from ..design.typography import MONO_FONT_STACK
        from ..design.ui_theme import contrast_ratio
        theme=_theme(key);self._theme_key=theme.key;c=tray_colours(theme);self._theme_look=(theme.key,c)
        on_accent=getattr(theme,'text_on_accent','') or '#ffffff';accent_text=getattr(theme,'accent_text','') or theme.accent
        badge=theme.role_colors['primary'];badge_ink='#ffffff' if contrast_ratio('#ffffff',badge)>=3.2 else theme.app_background
        page='QWidget#colorWorkbench'
        # 2026-12-20 (user: the rows were thin and hard to make out). Every colour is the theme's own
        # (design.tray_colours); only the scope's picture keeps its dark ground.
        self.setStyleSheet(f'''
{page} {{background:{c.window};color:{theme.text};font-size:12px}}
{page} QLabel {{color:{theme.text_secondary};background:transparent}}
{page} QWidget#colorContent, {page} QFrame#colorScopeBox {{background:transparent}}
{page} QScrollArea#colorTray {{background:transparent;border:none}}
{page} QScrollArea#colorTray > QWidget#qt_scrollarea_viewport {{background:transparent}}
{page} QLabel#colorTrackBadge {{background:{badge};color:{badge_ink};border-radius:5px;padding:3px 6px;font-size:13px;font-weight:700}}
{page} QLabel#colorTarget {{color:{theme.text_secondary};font-size:13px}}
{page} QLabel#colorCaption {{color:{theme.text_secondary}}}
{page} QLabel#colorRowName {{color:{theme.text};font-size:14px;font-weight:700}}
{page} QLabel#colorMuted, {page} QLabel#colorStatus {{color:{theme.text_muted};font-size:11px}}
{page} QLabel#colorSectionTitle {{color:{theme.text};font-size:15px;font-weight:700}}
{page} QLabel#colorSectionSummary {{color:{theme.text_muted};font-size:11px}}
{page} QFrame#colorSeg {{background:transparent;border:none}}
{page} QFrame#colorSeg QToolButton {{border:none;border-radius:8px;background:transparent;color:{theme.text_secondary};font-size:13px;font-weight:700;padding:0 8px}}
{page} QFrame#colorSeg QToolButton:hover {{color:{theme.text}}}
{page} QFrame#colorSeg QToolButton:checked {{background:{theme.accent};color:{on_accent}}}
{page} QToolButton#colorIconButton {{border:none;border-radius:8px;background:transparent;min-width:30px;min-height:30px;max-width:30px;max-height:30px}}
{page} QToolButton#colorIconButton:hover {{background:{c.button}}}
{page} QToolButton#colorIconButton:checked {{background:{theme.accent_soft}}}
{page} QFrame#colorFooter {{border:none;background:transparent}}
{page} QPushButton {{background:{c.button};color:{theme.text};border:1px solid {c.button_line};border-radius:{BUTTON_RADIUS}px;padding:0 10px;min-height:28px;font-size:13px}}
{page} QPushButton:hover {{border-color:{theme.text_muted}}}
{page} QPushButton#colorPrimary {{background:{theme.accent};color:{on_accent};border-color:{c.accent_deep};font-weight:700;padding:0 16px}}
{page} QPushButton#colorPrimary:hover {{background:{theme.accent_hover}}}
{page} QPushButton#colorSectionHeader {{background:transparent;border:none;border-radius:0;padding:0;min-height:{SECTION_HEAD}px}}
{edged_sheet(page+' QPushButton#colorEdged',c,radius=BUTTON_RADIUS)}
{page} QPushButton#colorEdged {{padding:0 12px;font-size:13px;font-weight:700;min-height:{BUTTON_FACE-2}px;max-height:{BUTTON_FACE-2}px}}
{edged_sheet(page+' QPushButton#colorEdgedSmall',c,radius=9)}
{page} QPushButton#colorEdgedSmall {{padding:0 10px;font-size:13px;min-height:{SMALL_FACE-2}px;max-height:{SMALL_FACE-2}px}}
{edged_sheet(page+' QToolButton#colorEdged',c,radius=BUTTON_RADIUS)}
{edged_sheet(page+' QToolButton#colorPin',c,radius=BUTTON_RADIUS)}
{page} QToolButton#colorPin:checked {{background:{c.button};border-color:{c.button_line}}}
{page} QDoubleSpinBox {{background:{c.button};border:1px solid {c.button_line};border-radius:9px;color:{theme.text};padding:0 2px;min-height:{VALUE_HEIGHT-2}px;max-height:{VALUE_HEIGHT-2}px;font-family:{MONO_FONT_STACK};font-size:13px}}
{page} QDoubleSpinBox:focus {{border-color:{theme.accent}}}
{page} QSlider::groove:horizontal {{height:8px;background:{c.track};border-radius:4px}}
{page} QSlider::sub-page:horizontal {{background:{theme.accent};border-radius:4px}}
{page} QSlider::handle:horizontal {{width:12px;height:12px;margin:-4px 0;border-radius:8px;background:#ffffff;border:2px solid {theme.accent}}}
''')
        self._pin_colors=(accent_text,theme.text_muted)
        self.pin.setIcon(_icon('fa5s.thumbtack',accent_text if self.pin.isChecked() else theme.text_muted))
        self.undo_button.setIcon(_icon('fa5s.undo',theme.text));self.redo_button.setIcon(_icon('fa5s.redo',theme.text))
        self.reset_button.setIcon(_icon('fa5s.sync-alt',theme.text));self.adjust_button.setIcon(_icon('fa5s.layer-group',theme.text))
        for button in (self.pin,self.undo_button,self.redo_button,self.reset_button,self.adjust_button,self.lut_import,self.lut_clear):
            button.set_lip(c.lip,9 if button in (self.lut_import,self.lut_clear) else BUTTON_RADIUS)
        for seg in (self.scope_seg,self.channel_seg):seg.set_look(c.capsule,c.capsule_line,c.lip,CARD_RADIUS)
        for slider in self.findChildren(CentreSlider):slider.set_colours(c,theme.border_strong)
        for wheel,_ in self.wheels.values():wheel.set_colors(theme.text,theme.app_background)
        self.curve.set_colors(theme.media,theme.border)
        for scope in (self.wave,self.histogram):scope.set_colors(theme.media,theme.border_strong)
        for section in self.sections.values():section.set_icon_color(theme.text_secondary);section.set_card_colours(c)
        self.looks.apply_theme(theme,_icon)

    # ----- draft editing ----------------------------------------------------
    @staticmethod
    def spin(low,high,decimals=2):
        # 2026-12-20: the box shows the sign of its number (+0.36, −0.24); the value itself is as before.
        spin=SignedSpinBox();spin.setDecimals(decimals);spin.setRange(low,high);spin.setSingleStep(.05 if decimals else 1.);spin.setKeyboardTracking(False)
        spin.setButtonSymbols(QDoubleSpinBox.NoButtons);spin.setAlignment(Qt.AlignCenter);return spin
    def touched(self,live=True):
        self.spec_revision+=1;self.refresh_summaries()
        if live:self.preview_live();self.commit_timer.start()
    def refresh_summaries(self):
        if not getattr(self,'sections',None):return
        for key,text in summaries(self.draft).items():self.sections[key].set_summary(text)
        self.sections['looks'].set_summary(self.looks.summary())
    def stored(self):
        """What the clip keeps of this page: the grade and the look, None for each that changes nothing."""
        from .looks_panel import stored_look
        return {color.GRADE:stored_grade(self.draft) or None,color.LOOKS:stored_look(self.looks.spec)}

    # ----- live write ---------------------------------------------------------
    def _overrides(self):
        overrides=getattr(self.page,'_video_effects_preview_overrides',None)
        return overrides if isinstance(overrides,dict) else None
    def preview_live(self):
        """Show the draft on the main canvas before it is written (same route as keyframe drags)."""
        overrides=self._overrides()
        if overrides is None or not self.identity:return
        clip_id=self.identity[2];overrides[clip_id]={**overrides.get(clip_id,{}),**self.stored()}
        self._sync_canvas()
    def clear_preview(self,identity=None):
        overrides=self._overrides();identity=identity or self.identity
        if overrides is None or not identity:return
        entry=overrides.get(identity[2])
        if entry and color.GRADE in entry:
            entry={key:value for key,value in entry.items() if key not in (color.GRADE,color.LOOKS)}
            if entry:overrides[identity[2]]=entry
            else:overrides.pop(identity[2],None)
    def _sync_canvas(self):
        sync=getattr(self.page,'_sync_video_compositor',None);timeline=getattr(self.page,'timeline',None)
        if callable(sync) and timeline is not None:
            try:sync(int(getattr(timeline,'playhead_ms',0)))
            except (RuntimeError,ValueError,KeyError,AttributeError):pass
    def commit_live(self):
        """Write the draft to the clip it was made for; waits while a mouse button is still down."""
        if QApplication.mouseButtons()!=Qt.NoButton:self.commit_timer.start();return
        self.commit_timer.stop();identity=self.identity
        if not identity:return
        try:
            apply_effects(self.page,self.stored(),'clip',identity,label='调色')
            self.status.setText('改动即时生效并写入片段，可撤销')
        except (ValueError,OSError) as exc:
            if str(exc)!='效果没有变化':self.status.setText(str(exc))
        finally:
            self.clear_preview(identity);self.last=None
        self.refresh_target()
    def flush(self):
        if self.commit_timer.isActive():self.commit_timer.stop();self.commit_live()

    # ----- looks ----------------------------------------------------------------
    def open_studio(self):
        from . import looks_studio_dialog
        self.flush();looks_studio_dialog.open_looks_studio(self.page)
    def set_parameter(self,key,value):
        if not self.busy:self.draft[key]=value;self.touched()
    def wheel_changed(self,key):
        if self.busy:return
        wheel,spin=self.wheels[key];self.busy=True;spin.setValue(sum(wheel.value)/3);self.busy=False;self.set_parameter(key,list(wheel.value))
    def luma_changed(self,key,value):
        if self.busy:return
        wheel=self.wheels[key][0];mean=sum(wheel.value)/3;wheel.set_values([v+value-mean for v in wheel.value]);self.set_parameter(key,list(wheel.value))
    def hue_changed(self,hue):
        if not self.busy:self.draft.setdefault('hsl',{})[hue]=[s.value() for s in self.hues[hue]];self.touched()
    def change_channel(self,index):
        self.curve.channel=color.CHANNELS[index];self.curve.drag=None;self.curve.update()
        button=self.channel.button(index)
        if button and not button.isChecked():button.setChecked(True)
    def curve_changed(self):self.set_parameter('curves',deepcopy(self.curve.curves))
    def choose_lut(self):
        path=QFileDialog.getOpenFileName(self,'导入 3D LUT','','3D LUT (*.cube)')[0]
        if path:
            try:self.load_lut(path)
            except (OSError,ValueError) as exc:self.status.setText(str(exc))
    def load_lut(self,path):
        record,_=color.load_cube(path);self.draft['lut']=record;self.strength.setValue(100);self.lut_label.setText(Path(path).name);self.touched()
    def clear_lut(self):self.draft.pop('lut',None);self.lut_label.setText('未加载');self.touched()
    def lut_strength(self,value):
        self.strength_value.setText(f'{value}%')
        if not self.busy and 'lut' in self.draft:self.draft['lut']['strength']=value/100;self.touched()
    def reset_draft(self):
        self.looks.set_spec(None);self.populate({});self.commit_timer.stop();self.commit_live()
    def populate(self,spec):
        self.busy=True;self.draft=deepcopy(spec)
        try:
            for key,(_,spin) in self.basic.items():spin.setValue(spec.get(key,0.))
            for key,(wheel,spin) in self.wheels.items():
                values=spec.get(key,[wheel.neutral]*3);wheel.set_values(values);spin.setValue(sum(values)/3)
            for hue,spins in (self._hues or {}).items():
                for spin,value in zip(spins,spec.get('hsl',{}).get(hue,[0]*3)):spin.setValue(value)
            self.curve.curves=deepcopy(spec.get('curves',{}));self.curve.update();lut=spec.get('lut') or {}
            self.lut_label.setText(Path(lut['path']).name if lut else '未加载');self.strength.setValue(round(lut.get('strength',1)*100))
        finally:self.busy=False;self.touched(live=False)

    # ----- project ------------------------------------------------------------
    def history(self,redo):
        if self.page.project:
            self.flush()
            (self.page.undo_stack.redo if redo else self.page.undo_stack.undo)();self.last=None;self.refresh_target()
    def clip_label(self,track,clip):
        asset=next((item for item in getattr(self.page.project,'media_pool',None) or () if item.asset_id==clip.asset_id),None)
        name=(asset and (asset.display_name or Path(asset.canonical_source or '').name)) or clip.id[:18]
        return f'{track.name}  ·  {name}'
    def refresh_target(self):
        try:track,clip=color_target(self.page)
        except ValueError as exc:
            self.track_badge.hide();self.target.setText(str(exc));self.target.setToolTip('');self.identity=None;return ''
        identity=(id(self.page.project),track.id,clip.id)
        if identity!=self.identity and self.commit_timer.isActive():self.flush()
        current={key:clip.effects.get(key) or None for key in (color.GRADE,color.LOOKS)}
        if identity!=self.identity or (current!=self.prior and current!=self.stored()):
            if identity!=self.identity:self.clear_preview()
            self.identity=identity;self.prior=deepcopy(current)
            self.looks.set_spec(current[color.LOOKS]);self.populate(current[color.GRADE] or {})
        elif current!=self.prior:
            self.prior=deepcopy(current)
        text=self.clip_label(track,clip);self.target.setToolTip(text);name=text.split('  ·  ',1)[-1]
        self.track_badge.setText(self.track_badge.fontMetrics().elidedText(track.name,Qt.ElideRight,96));self.track_badge.setVisible(bool(track.name))
        self.target.setText(self.target.fontMetrics().elidedText(name if track.name else text,Qt.ElideMiddle,max(80,self.target.maximumWidth()-24)));return clip.id
    def apply(self,target):
        if target=='clip':
            if not self.identity:self.status.setText('播放头处没有画面，请在时间线上选择一个视频片段');return
            self.commit_timer.stop();self.commit_live();return
        try:
            if not self.identity:raise ValueError('播放头处没有画面，请在时间线上选择一个视频片段')
            self.commit_timer.stop();values={key:value for key,value in self.stored().items() if value}
            if not values:raise ValueError('草稿没有调色变化')
            # The grade was already written to the clip as it was made: move it onto the new layer.
            apply_effects(self.page,values,target,self.identity,label='挂到调整图层',clear_source=True)
            self.clear_preview();self.status.setText('已挂到调整图层，可撤销');self.last=None;self.refresh_target()
        except (ValueError,OSError) as exc:self.status.setText(str(exc))

    # ----- scopes ---------------------------------------------------------------
    def set_pinned(self,pinned):
        """Pinned: the scope stays above the scrolling sections. Unpinned: it scrolls away with them."""
        current=self.outer if self.outer.indexOf(self.scope_box)>=0 else self.content_layout
        current.removeWidget(self.scope_box)
        if pinned:self.outer.insertWidget(self.outer.indexOf(self.scroll),self.scope_box)
        else:self.content_layout.insertWidget(0,self.scope_box)
        self.scope_box.show()
        if self._pin_colors:self.pin.setIcon(_icon('fa5s.thumbtack',self._pin_colors[0] if pinned else self._pin_colors[1]))
    def scope_mode(self):return SCOPE_MODES[max(0,self.scope_group.checkedId())][0]
    def set_scope_mode(self,key):(self.scope_buttons.get(key) or self.scope_buttons['wave']).setChecked(True)
    def present(self,result):
        image,(wave,histogram,picture)=result;self.snapshot=image
        self.wave.set_data(wave);self.histogram.set_data(histogram)
        self.curve.histogram=histogram;self.curve.update()
        self.looks.set_picture(picture)
    def blank(self):
        self.snapshot=None;self.wave.image=None;self.histogram.set_data(None);self.wave.update()
        self.curve.histogram=None;self.curve.update();self.looks.set_picture(None)
    def tick(self):
        selected=self.refresh_target();stamp=int(getattr(self.page.timeline,'playhead_ms',0));project=self.page.project
        tag=(id(project),selected,self.spec_revision,stamp,self.page.undo_stack.index(),self.generation)
        if self.pending:
            future,prior=self.pending
            if not future.done():return
            self.pending=None
            if prior[:3]==tag[:3] and prior[4:]==tag[4:]:
                try:self.present(future.result())
                except (OSError,RuntimeError,TypeError,ValueError,KeyError) as exc:self.blank();self.status.setText(str(exc))
        if self.last==tag:return
        self.last=tag
        if not project:self.blank();return
        try:
            layers=self.page._multitrack_preview_layers(stamp)
            if not layers:self.blank();return
            from ..playback import puppet_layer
            self._puppet_shown=any(puppet_layer.has_puppet(layer.get('effects')) for layer in layers)
            if self._puppet_shown:puppet_layer.watch(self._puppet_recovered)
            aspect=min(4.,max(.25,(project.media.width or 16)/(project.media.height or 9)))
            self.pending=(self.pool.submit(preview_snapshot,deepcopy(layers),selected,color.grade_spec(self.draft),stamp,aspect,
                                           deepcopy(self.looks.spec)),tag)
        except (ValueError,OSError,RuntimeError) as exc:self.blank();self.status.setText(str(exc))
    _puppet_shown=False     # the last snapshot asked for has a layer bound to a puppet
    def _puppet_recovered(self):
        """The preview painter is ready again (``puppet_layer.watch``): the timer takes the snapshot once more,
        puppet drawn; a snapshot still being taken is dropped, as it may show the source."""
        if self._puppet_shown and self.isVisible():self.generation+=1;self.last=None
    def showEvent(self,event):
        super().showEvent(event)
        if self._theme_look!=self._look_now():self.apply_theme()
        self.generation+=1;self.last=None;self.timer.start();self.tick()
    def hideEvent(self,event):self.flush();self.clear_preview();self.timer.stop();self.generation+=1;super().hideEvent(event)


def _standalone_window(page):
    """Fallback host when the page has no tool panel: the same page in a narrow window."""
    window=getattr(page,'_color_window',None)
    if window is None:
        window=page._color_window=QDialog(page);window.setWindowTitle('调色');window.resize(460,780)
        layout=QVBoxLayout(window);layout.setContentsMargins(0,0,0,0)
        panel=getattr(page,'_color_panel',None)
        if panel is None or panel.parent() is not None:panel=page._color_panel=GradingPanel(page)
        layout.addWidget(panel)
    return window


def open_color_panel(page):
    """Show the color page: inside the right tool panel when the page has one, else in a window."""
    show=getattr(page,'show_tool_panel',None)
    if callable(show):
        result=show('color')
        panel=getattr(page,'_color_panel',None) or (result if isinstance(result,GradingPanel) else None)
        if panel is not None:return panel
    window=_standalone_window(page);panel=page._color_panel
    panel.show();window.show();window.raise_();window.activateWindow();return panel
