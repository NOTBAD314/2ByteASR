"""Isolated, live-preview recipe editor. Accept applies a single undo step."""
import math
from copy import deepcopy

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSlider, QTabWidget, QVBoxLayout, QWidget)

from .cover_blend_styles import BLENDS
from .cover_filters import FILTERS
from .cover_render import CoverRenderer, read_image_bytes
from .cover_widgets import style_tool_dialog


def _combo(choices, current, callback):
    box = QComboBox()
    for key,label in choices:
        box.addItem(label,key)
    box.setCurrentIndex(max(0,box.findData(current)))
    box.currentIndexChanged.connect(callback)
    return box


def _spin(low,high,value,callback,decimals=0):
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(low,high)
    box.setValue(value)
    box.valueChanged.connect(callback)
    return box


class ColorButton(QPushButton):
    def __init__(self,value,callback):
        super().__init__()
        self.color = QColor(value)
        self.callback = callback
        self.refresh()
        self.clicked.connect(self.choose)

    def refresh(self):
        self.setText(self.color.name(QColor.HexArgb if self.color.alpha()<255 else QColor.HexRgb))
        self.setStyleSheet('color:%s;background-color:%s;padding:4px;' % (
            '#111' if self.color.lightness()>140 else 'white',self.color.name()))

    def choose(self):
        color = QColorDialog.getColor(self.color,self,'选择颜色',QColorDialog.ShowAlphaChannel|QColorDialog.DontUseNativeDialog)
        if color.isValid():
            self.color = color
            self.refresh()
            self.callback()


class RecipeDialog(QDialog):
    def __init__(self,editor,layer,grade=False):
        super().__init__(editor)
        self.setWindowTitle('图像调色与景深' if grade else '图层混合与样式')
        style_tool_dialog(self,'coverRecipeDialog')
        self.resize(810,485)
        self.document = editor.session.document.snapshot()
        self.layer = self.document.layer(layer.id)
        self.grade = grade
        self.original = deepcopy(layer.style)
        self.renderer = CoverRenderer()
        for asset,raw in self.document.assets.items():
            source = editor.view.renderer.images.get(asset)
            if source is None:
                try:
                    source = read_image_bytes(raw)
                except ValueError:
                    continue
            reduced = source.scaled(640,640,Qt.KeepAspectRatio,Qt.SmoothTransformation) if max(source.width(),source.height())>640 else source
            self.renderer.remember_image(asset,reduced)
            self.renderer.pixel_scales[asset] = reduced.width()/source.width()
        self.timer = QTimer(self,singleShot=True,interval=60)
        self.timer.timeout.connect(self.preview)
        layout = QVBoxLayout(self)
        head = QLabel(layer.name+'   /   '+('非破坏调色' if grade else '图层外观'))
        head.setStyleSheet('font-size:17px;font-weight:600;')
        layout.addWidget(head)
        body = QHBoxLayout()
        layout.addLayout(body,1)
        self.photo = QLabel(alignment=Qt.AlignCenter)
        self.photo.setMinimumSize(250,160)
        self.photo.setStyleSheet('background:#25312f;')
        body.addWidget(self.photo,1)
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(335)
        body.addWidget(self.tabs,1)
        self.controls = {}
        if grade:
            self.grade_fields()
        else:
            self.style_fields()
        footer = QHBoxLayout()
        layout.addLayout(footer)
        footer.addWidget(QLabel('缩略预览 · 原素材不变'))
        footer.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('应用')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        self.preview()

    def tab(self,label):
        area = QScrollArea()
        area.setWidgetResizable(True)
        page = QWidget()
        page.setObjectName('coverFieldsPage')
        form = QFormLayout(page)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        area.setWidget(page)
        self.tabs.addTab(area,label)
        return form

    def changed(self,*_):
        self.timer.start()

    def slider(self,form,key,label,low,high,value,scale=1):
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0,0,0,0)
        slider = QSlider(Qt.Horizontal)
        slider.setObjectName('coverSlider_'+key)
        slider.setRange(int(low*scale),int(high*scale))
        slider.setValue(round(value*scale))
        spin = _spin(low,high,value,self.changed,1 if scale>1 else 0)
        slider.valueChanged.connect(lambda val:spin.setValue(val/scale))
        spin.valueChanged.connect(lambda val:slider.setValue(round(val*scale)))
        line.addWidget(slider,1)
        line.addWidget(spin)
        form.addRow(label,row)
        self.controls[key] = spin

    def grade_fields(self):
        form = self.tab('调色与景深')
        for key,(label,low,high) in FILTERS.items():
            self.slider(form,key,label,low,high,self.original.get('filters',{}).get(key,0),10 if key=='exposure' else 1)
        reset = QPushButton('恢复中性调色')
        reset.clicked.connect(lambda:[spin.setValue(0) for spin in self.controls.values()])
        form.addRow(reset)

    def paint_fields(self,form,spec,default):
        kind = _combo([('solid','纯色'),('linear','线性渐变'),('radial','径向渐变')],spec.get('type'),self.changed)
        color = ColorButton(spec.get('color',default),self.changed)
        end = ColorButton(spec.get('end','#ffffff'),self.changed)
        angle = _spin(-180,180,spec.get('angle',0),self.changed)
        for label,control in [('填色方式',kind),('起始色',color),('终止色',end),('渐变角度 °',angle)]:
            form.addRow(label,control)
        def enable():
            end.setEnabled(kind.currentData()!='solid')
            angle.setEnabled(kind.currentData()=='linear')
        kind.currentIndexChanged.connect(enable)
        enable()
        return lambda:dict(type=kind.currentData(),color=color.text(),end=end.text(),angle=angle.value())

    def style_fields(self):
        form = self.tab('混合')
        self.blend = _combo([(key,label+' / '+mode.replace('SourceOver','Normal')) for key,(label,mode) in BLENDS.items()],
                            self.original.get('blend_mode','normal'),self.changed)
        form.addRow('混合模式',self.blend)
        self.slider(form,'opacity','不透明度 %',0,100,self.layer.opacity*100)
        effects = self.original.get('effects') or {}
        self.advanced = QCheckBox('启用多重图层样式')
        self.advanced.setChecked(bool(effects))
        self.advanced.toggled.connect(self.changed)
        form.addRow(self.advanced)
        if self.layer.kind=='text':
            fill = self.tab('文字')
            self.fill = self.paint_fields(fill,effects.get('fill',{}),self.original.get('color','#ffffff'))
            self.slider(fill,'arc','弧形 px',-96,96,effects.get('arc',0))
            self.slider(fill,'skew','倾斜 °',-35,35,effects.get('skew',0))
        strokes = effects.get('strokes',[])
        self.strokes = []
        for index,default in enumerate(('#ffffff','#151723','#ffbd43')):
            tab = self.tab('描边 '+str(index+1))
            spec = strokes[index] if index<len(strokes) else {}
            width = _spin(0,48,spec.get('width',self.original.get('stroke',0) if index==0 and not effects else 0),self.changed)
            align = _combo([('outer','外侧'),('center','居中'),('inner','内侧')],spec.get('align','outer'),self.changed)
            tab.addRow('宽度 px（0 关闭）',width)
            tab.addRow('对齐',align)
            self.strokes.append((width,align,self.paint_fields(tab,spec,default)))
        shade = self.tab('阴影与发光')
        self.shadow = QCheckBox('投影（模糊为 0 即硬阴影）')
        shadow = effects.get('shadow',{})
        legacy_shadow = not effects and self.original.get('shadow',False)
        self.shadow.setChecked(bool(shadow) or legacy_shadow)
        self.shadow.toggled.connect(self.changed)
        shade.addRow(self.shadow)
        self.shadow_color = ColorButton(shadow.get('color',self.original.get('shadow_color','#101010')),self.changed)
        shade.addRow('阴影色',self.shadow_color)
        dx,dy = self.original.get('shadow_x',4),self.original.get('shadow_y',6)
        for key,label,limit,initial in [('angle','角度 °',180,math.degrees(math.atan2(dy,dx))),('distance','距离 px',128,math.hypot(dx,dy)),
                                        ('blur','模糊 px',48,self.original.get('shadow_blur',8)),('spread','扩散 px',48,0),('opacity','投影浓度 %',100,100)]:
            self.slider(shade,'shadow_'+key,label,-180 if key=='angle' else 0,limit,
                        100*shadow.get(key,1) if key=='opacity' else shadow.get(key,initial))
        glow = effects.get('glow',{})
        self.glow = QCheckBox('外发光')
        self.glow.setChecked(bool(glow))
        self.glow.toggled.connect(self.changed)
        shade.addRow(self.glow)
        self.glow_color = ColorButton(glow.get('color','#ffc647'),self.changed)
        shade.addRow('发光色',self.glow_color)
        self.slider(shade,'radius','半径 px',0,48,glow.get('radius',8))
        self.slider(shade,'strength','强度 ×',0,4,glow.get('strength',1),10)
        self.advanced.toggled.connect(self.enable_tabs)
        self.enable_tabs(self.advanced.isChecked())

    def enable_tabs(self,enabled):
        for index in range(1,self.tabs.count()):
            self.tabs.setTabEnabled(index,enabled)

    def recipe(self):
        style = deepcopy(self.original)
        val = lambda key:self.controls[key].value()
        if self.grade:
            filters = {key:val(key) for key in FILTERS if val(key)}
            style.pop('filters',None)
            if filters:
                style['filters'] = filters
            return style,self.layer.opacity
        style.pop('blend_mode',None)
        if self.blend.currentData()!='normal':
            style['blend_mode'] = self.blend.currentData()
        style.pop('effects',None)
        if self.advanced.isChecked():
            effects = {'strokes':[dict(paint(),align=align.currentData(),width=width.value())
                                  for width,align,paint in self.strokes if width.value()]}
            if self.layer.kind=='text':
                effects.update(fill=self.fill(),arc=val('arc'),skew=val('skew'))
            if self.shadow.isChecked():
                effects['shadow'] = dict(color=self.shadow_color.text(),angle=val('shadow_angle'),distance=val('shadow_distance'),
                                         blur=val('shadow_blur'),spread=val('shadow_spread'),opacity=val('shadow_opacity')/100)
            if self.glow.isChecked():
                effects['glow'] = dict(color=self.glow_color.text(),radius=val('radius'),strength=val('strength'))
            style['effects'] = effects
        return style,val('opacity')/100

    def preview(self):
        self.layer.style,self.layer.opacity = self.recipe()
        try:
            image = self.renderer.render(self.document,max_side=420)
            self.photo.setPixmap(QPixmap.fromImage(image).scaled(340,270,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        except (OSError,ValueError,MemoryError) as exc:
            self.photo.setText(str(exc))
