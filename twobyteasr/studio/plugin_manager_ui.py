"""Studio's local plugin catalog, reversible mounts and cuts-only timeline exchange."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QVBoxLayout, QWidget)

from ..exports import premiere_interop as nle
from ..playback import color_grading_engine as color
from ..plugins import openfx_host as ofx, shader_plugins as shaders
from .color_grading_ui import apply_effects, selected_clip

TYPES = {'.ofx':'OpenFX', '.json':'GLSL / ISF', '.fs':'GLSL / ISF', '.glsl':'GLSL / ISF',
         '.frag':'GLSL / ISF', '.cube':'3D LUT', '.prfpset':'Premiere 预设'}


@dataclass(frozen=True)
class Entry:
    id: str
    kind: str
    name: str
    path: Path | None = None
    payload: object = None
    warning: str = ''


def read_bounded(path):
    with Path(path).open('rb') as stream:
        data = stream.read(nle.MAX_BYTES + 1)
    if len(data) > nle.MAX_BYTES:
        raise ValueError('文件过大')
    return data


def catalog(custom=None):
    entries = [Entry(plugin.id, 'GLSL / ISF', plugin.label, payload=plugin) for plugin in shaders.BUILTINS]
    roots = shaders.search_roots() if custom is None else custom
    paths = ofx.discover(roots, tuple(TYPES))
    fragments = set()
    for path in sorted(paths, key=lambda item: (item.suffix.lower() != '.json', str(item).casefold())):
        suffix = path.suffix.lower(); kind = TYPES[suffix]
        key = 'file.' + sha256(str(path).encode('utf8')).hexdigest()[:24]
        try:
            if kind == 'GLSL / ISF':
                if path in fragments: continue
                if suffix == '.json':
                    import json
                    if path.stat().st_size > shaders.MAX_SOURCE: continue
                    meta = json.loads(path.read_text(encoding='utf-8-sig'))
                    if not isinstance(meta, dict) or 'fragment' not in meta: continue
                plugin = shaders.load_shader(path)
                entries.append(Entry(key, kind, plugin.label, path, plugin))
                if suffix == '.json': fragments.add((path.parent / meta['fragment']).resolve())
            elif suffix == '.prfpset':
                for index, preset in enumerate(nle.premiere_presets(read_bounded(path))):
                    entries.append(Entry(f'{key}.{index}', kind, preset.name, path, preset,
                                         '未映射：'+'；'.join(preset.unsupported) if preset.unsupported else ''))
            else:
                entries.append(Entry(key, kind, path.stem, path))
        except (ValueError, OSError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            entries.append(Entry(key, kind, path.name, path, warning=str(exc)[:500]))
    return entries


def mount_entry(page, entry, target='clip', params=None, strength=1., descriptor=None):
    track, clip = selected_clip(page)
    expected = id(page.project), track.id, clip.id
    effects = clip.effects if target == 'clip' else {}
    grade = deepcopy(effects.get(color.GRADE) or {})
    label = entry.name
    if entry.kind == '3D LUT':
        record, _ = color.load_cube(entry.path)
        grade['lut'] = dict(record, strength=color.number(strength, 0., 1.)); updates = {color.GRADE:color.grade_spec(grade)}
    elif entry.kind == 'GLSL / ISF':
        if not entry.payload: raise ValueError(entry.warning or '无可用的着色器')
        stack = list(effects.get(color.SHADER) or [])
        if len(stack) >= 16: raise ValueError('一个片段最多挂载 16 个着色器')
        record = shaders.shader_record(entry.payload, params, entry.path)
        shaders.resolve_record(record)
        updates = {color.SHADER:stack+[record]}
    elif entry.kind == 'Premiere 预设':
        preset = entry.payload
        if not preset or not preset.mapped: raise ValueError(entry.warning or '没有可映射的调色参数')
        keys = grade.get('keyframes', {}).copy()
        for name in preset.mapped:
            grade.pop(name, None); keys.pop(name, None)
        keys.update(preset.grade.get('keyframes', {})); grade.update(preset.grade); grade['keyframes'] = keys
        updates = {color.GRADE:color.grade_spec(grade)}
    elif entry.kind == 'OpenFX':
        if not descriptor or descriptor.get('status') != 'described': raise ValueError('请在插件中心确认并探测受信任的 OpenFX 插件，再选择描述符')
        label = str(descriptor.get('label') or descriptor['id'])
        import numpy as np
        records = list(effects.get(color.NATIVE) or [])
        if len(records)>=8: raise ValueError('一个片段最多挂载 8 个原生滤镜')
        record = ofx.native_record(entry.path,descriptor,params,project_rate(page.project))
        ofx.render_approved(np.zeros((16,16,4),dtype='u1'),record,0)
        updates = {color.NATIVE:records+[record]}
    else: raise ValueError('不支持该插件类型')
    apply_effects(page,updates,target,expected,'挂载 '+label)
    result = '已挂载 '+label+(' 到调整图层' if target=='adjustment' else ' 到片段 '+clip.id)
    if entry.kind == 'OpenFX': result += '（隔离 RGBA8 渲染已验证）'
    return result + ('；'+entry.warning if entry.warning else '')


def project_rate(project):
    primary = next((asset for asset in project.media_pool if asset.canonical_source == project.media.path), None)
    primary = primary or next((asset for asset in project.media_pool if asset.video_metadata.get('fps')), None)
    rate = Fraction(str((primary.video_metadata.get('fps') if primary else None) or 25))
    if not 0 < rate <= 240: raise ValueError('不支持的工程帧率')
    for nominal in (24,30,60,120):
        if abs(float(rate)-nominal*1000/1001)<.002: return Fraction(nominal*1000,1001)
    return Fraction(str(rate)).limit_denominator(1001)


def project_sequence(project):
    fps = project_rate(project); cuts = []; assets = {asset.asset_id:asset for asset in project.media_pool}
    frame = lambda ms: round(Fraction(ms,1000)*fps)
    tracks = sorted((track for track in project.video_tracks if track.enabled and not track.muted),key=lambda track:track.z_index)
    if any(track.soloed for track in tracks): tracks = [track for track in tracks if track.soloed]
    for index, track in enumerate(tracks,1):
        for clip in track.clips:
            if not clip.enabled or clip.effects.get(color.ADJUSTMENT): continue
            if clip.playback_rate != 1.: raise ValueError('不支持变速片段；没有输出不正确的切点')
            asset = assets[clip.asset_id]; start = frame(clip.timeline_in_ms)
            cuts.append(nle.Cut(asset.display_name or Path(asset.canonical_source).name, asset.canonical_source,
                                start, frame(clip.source_in_ms), frame(clip.timeline_out_ms)-start,index))
    return nle.Sequence(project.media.display_name or 'Studio',fps,tuple(cuts))


def import_sequence(page, sequence):
    from ..projects.studio_project import VideoClip, VideoTrack
    from .studio_transition_ui import _push
    if not page.project or not sequence.cuts: raise ValueError('需要已打开的工程和至少一个视频片段')
    def canonical(source): return Path(source).resolve()
    assets = {}
    for asset in page.project.media_pool: assets.setdefault(canonical(asset.canonical_source),[]).append(asset)
    rows = {}; millis = lambda frame: round(frame*1000/sequence.fps)
    for cut in sequence.cuts:
        matches = assets.get(canonical(cut.source),[])
        if len(matches)!=1: raise ValueError('素材不在工程或匹配不唯一，请先导入或重新链接：'+cut.source)
        source = matches[0]; source_end = millis(cut.source_in+cut.duration)
        if source.duration_ms and source_end > source.duration_ms+1: raise ValueError('剪点超出素材时长：'+cut.name)
        rows.setdefault(cut.track,[]).append(VideoClip('nle-'+uuid4().hex,source.asset_id,millis(cut.source_in),source_end,
                                                   millis(cut.start),millis(cut.start+cut.duration),audio_enabled=False))
    def mutate(project):
        base = max((track.z_index for track in project.video_tracks),default=0)
        for index, clips in sorted(rows.items()):
            project.video_tracks.append(VideoTrack('nle-'+uuid4().hex,f'{sequence.name} · V{index}',clips=clips,z_index=base+index))
    if not _push(page,mutate,'导入视频剪点到新轨'):raise ValueError(page.save_state.text())
    return len(sequence.cuts)


class PluginManager(QDialog):
    def __init__(self,page):
        super().__init__(page); self.page=page; self.setWindowTitle('插件中心'); self.resize(840,520)
        self.setObjectName('pluginWorkbench')
        self.setStyleSheet('''QDialog#pluginWorkbench {background:#1d242c;color:#e6edf3;}
            #pluginWorkbench QLabel {color:#e6edf3;}
            #pluginWorkbench QLineEdit, #pluginWorkbench QComboBox, #pluginWorkbench QDoubleSpinBox,
            #pluginWorkbench QListWidget {color:#e6edf3;background:#10171e;border:1px solid #566573;padding:3px;}
            #pluginWorkbench QListWidget::item:selected {color:#fff;background:#31567b;}
            #pluginWorkbench QPushButton {color:#e6edf3;background:#303d4a;border:1px solid #586b7d;padding:4px 9px;}
            #pluginWorkbench QPushButton:focus {border:1px solid #8ddbd2;}
            #pluginWorkbench QPushButton:hover {background:#3b5162;}''')
        self.entries=[]; self.descriptors={}; self.values={}; self.lookup={}
        outer=QVBoxLayout(self); head=QHBoxLayout(); outer.addLayout(head)
        title=QLabel('插件中心  /  PLUGINS');title.setStyleSheet('font-size:20px;font-weight:600');head.addWidget(title);head.addStretch()
        self.filter=QLineEdit();self.filter.setPlaceholderText('按名称、类型或 ID 搜索');head.addWidget(self.filter)
        self.dirs=QComboBox(); self.dirs.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.dirs.setMinimumContentsLength(22)
        dirs=QHBoxLayout();outer.addLayout(dirs);dirs.addWidget(QLabel('扫描目录'));dirs.addWidget(self.dirs,1)
        def button(layout,text,slot):
            item=QPushButton(text);item.clicked.connect(slot);layout.addWidget(item);return item
        button(dirs,'添加目录…',self.add_directory);button(dirs,'移除目录',self.remove_directory);button(dirs,'重新扫描',self.reload)
        body=QHBoxLayout();outer.addLayout(body,1);self.table=QListWidget();body.addWidget(self.table,2)
        right=QVBoxLayout();body.addLayout(right,3);self.detail=QLabel();self.detail.setWordWrap(True);self.detail.setTextFormat(Qt.PlainText);self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse);right.addWidget(self.detail)
        self.choices=QComboBox();right.addWidget(self.choices);self.probe_button=button(right,'隔离探测原生参数…',self.probe)
        self.controls=QFormLayout();right.addLayout(self.controls);right.addStretch();self.state=QLabel();self.state.setTextFormat(Qt.PlainText);self.state.setWordWrap(True);right.addWidget(self.state)
        foot=QHBoxLayout();outer.addLayout(foot);button(foot,'导入剪点…',lambda:self.exchange(False));button(foot,'导出剪点…',lambda:self.exchange(True));foot.addStretch()
        button(foot,'撤销',lambda:page.undo_stack.undo());button(foot,'挂到调整图层',lambda:self.mount('adjustment'));button(foot,'应用到片段',lambda:self.mount('clip'))
        self.filter.textChanged.connect(self.populate);self.table.currentItemChanged.connect(self.describe);self.choices.currentIndexChanged.connect(self.show_native)
        self.reload()

    def reload(self):
        previous=self.current();self.descriptors.clear();self.dirs.clear();self.dirs.addItems([str(root) for root in ofx.directories(shaders.search_roots())]);self.entries=[]
        try:self.entries=catalog();self.state.setText(f'{len(self.entries)} 项；扫描不会执行原生插件')
        except (ValueError,OSError) as exc:self.state.setText(str(exc))
        self.lookup={entry.id:entry for entry in self.entries};self.populate()
        if previous and previous.id in self.lookup:self.select(previous.id)
    def populate(self,*_):
        self.table.clear();needle=self.filter.text().casefold()
        for entry in self.entries:
            if needle not in (entry.kind+' '+entry.name+' '+entry.id).casefold():continue
            item=QListWidgetItem(entry.kind+'   ·   '+entry.name);item.setData(Qt.UserRole,entry.id);self.table.addItem(item)
        if self.table.count():self.table.setCurrentRow(0)
    def select(self,entry_id):
        if entry_id not in self.lookup: raise ValueError('未找到已扫描的插件或预设')
        self.filter.clear()
        for index in range(self.table.count()):
            if self.table.item(index).data(Qt.UserRole)==entry_id:self.table.setCurrentRow(index);return
    def current(self):
        item=self.table.currentItem();return self.lookup.get(item.data(Qt.UserRole)) if item else None
    def save_dirs(self,roots):
        if len(roots)>32:raise ValueError('最多添加 32 个目录')
        settings=shaders.plugin_settings();settings.setValue('directories',[str(root) for root in roots]);settings.sync()
        if settings.status()!=settings.Status.NoError:self.state.setText('目录设置未保存');return
        self.reload()
    def add_directory(self):
        folder=QFileDialog.getExistingDirectory(self,'添加受信任的插件目录')
        if folder:self.save_dirs(list(dict.fromkeys((*shaders.search_roots(),Path(folder).resolve()))))
    def remove_directory(self):
        if self.dirs.currentIndex()<1:self.state.setText('标准 OpenFX 目录始终保留');return
        self.save_dirs([root for root in shaders.search_roots() if str(root)!=self.dirs.currentText()])
    def describe(self,*_):
        while self.controls.rowCount():self.controls.removeRow(0)
        self.values={};self.choices.clear();entry=self.current();native=bool(entry and entry.kind=='OpenFX')
        self.probe_button.setVisible(native);self.choices.setVisible(native)
        if not entry:self.detail.setText('没有匹配项');return
        location=str(entry.path or '内置实时效果')
        info=[entry.name,entry.kind,location.replace(chr(92),chr(92)+chr(8203)).replace('/','/'+chr(8203))]
        self.detail.setToolTip(location)
        if entry.warning:info.append(entry.warning)
        if native:
            info.append('原生探测有崩溃和超时隔离，没有操作系统权限沙箱。仅对可信来源探测。')
            for record in self.descriptors.get(entry.id,[]):self.choices.addItem(record.get('label') or record['id'],record)
        if entry.kind=='Premiere 预设' and entry.payload:info.append('可映射：'+', '.join(entry.payload.mapped))
        self.detail.setText('\n'.join(info)); controls=[]
        if entry.kind=='GLSL / ISF' and entry.payload:controls=entry.payload.inputs
        if entry.kind=='3D LUT':controls=[('strength',0,1,1)]
        for name,low,high,default in controls:
            spin=QDoubleSpinBox();spin.setRange(low,high);spin.setDecimals(3);spin.setSingleStep(.05);spin.setValue(default);self.controls.addRow('LUT 强度' if entry.kind=='3D LUT' else name,spin);self.values[name]=spin
        if native and self.choices.count():self.show_native()
    def show_native(self,*_):
        data=self.choices.currentData()
        if not data:return
        while self.controls.rowCount():self.controls.removeRow(0)
        self.values={}
        self.state.setText('可挂载：隔离 RGBA8 Filter（挂载前会试渲染）' if data.get('render') else '仅探测：'+str(data.get('render_detail') or data.get('detail') or data['status']))
        if not data.get('render'):return
        for param in data['parameters']:
            kind=param['type'].removeprefix('OfxParamType')
            if kind not in ofx.SCALAR_TYPES:continue
            default=float((param.get('default') or [0])[0]);low=float((param.get('min') or [min(-10000.,default)])[0]);high=float((param.get('max') or [max(10000.,default)])[0])
            if kind=='Boolean':low,high=0,1
            if kind=='Choice' and param.get('options'):low,high=0,len(param['options'])-1
            spin=QDoubleSpinBox();spin.setDecimals(5 if kind=='Double' else 0);spin.setRange(low,high);spin.setSingleStep(.05 if kind=='Double' else 1);spin.setValue(default)
            if param.get('options'):spin.setToolTip('；'.join(f'{index}: {value}' for index,value in enumerate(param['options'])))
            self.controls.addRow(str((param.get('label') or [param['name']])[0]),spin);self.values[param['name']]=spin
    def probe(self):
        entry=self.current()
        if not entry or entry.kind!='OpenFX':return
        if QMessageBox.question(self,'信任来源？','探测并授权此版本在本机工程中渲染。子进程有当前用户的文件权限，只允许可信来源：'+str(entry.path)+'。继续？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        try:
            result=ofx.probe(entry.path)
            self.descriptors[entry.id]=result['plugins']
            compatible=next((record for record in result['plugins'] if record.get('render')),None)
            if compatible:ofx.grant_trust(entry.path,compatible['sha256'])
            self.describe();self.state.setText(result.get('error') or self.state.text() or result['status'])
        except (OSError,ValueError) as exc:self.state.setText(str(exc))
    def mount(self,target):
        try:
            entry=self.current()
            if not entry:raise ValueError('请先选择插件或预设')
            values={key:spin.value() for key,spin in self.values.items()};strength=values.pop('strength',1.) if entry.kind=='3D LUT' else 1.
            self.state.setText(mount_entry(self.page,entry,target,values,strength,self.choices.currentData()))
        except (OSError,ValueError,TypeError,KeyError) as exc:self.state.setText(str(exc))
    def exchange(self,export):
        if not self.page.project:self.state.setText('请先打开工程');return
        filters='Premiere XML (*.xml);;Final Cut Pro XML (*.fcpxml);;CMX EDL (*.edl)'
        picker=QFileDialog.getSaveFileName if export else QFileDialog.getOpenFileName
        filename,selected=picker(self,'仅视频切点；不含音频、字幕、效果。导入只追加新轨。','',filters)
        if not filename:return
        try:
            path=Path(filename)
            if export and not path.suffix:path=path.with_suffix('.'+selected.split('*.')[1].split(')')[0])
            suffix=path.suffix.lower()
            if export:
                from ..storage.atomic_files import write_bytes_atomic
                converters={'.xml':nle.to_xmeml,'.fcpxml':nle.to_fcpxml,'.edl':nle.to_edl}
                if suffix not in converters:raise ValueError('未知交换格式')
                data=converters[suffix](project_sequence(self.page.project));write_bytes_atomic(path,data);message='已导出视频剪点：'+str(path)
            else:
                data=read_bounded(path)
                if suffix=='.edl':
                    try:seq=nle.from_edl(data)
                    except ValueError as exc:
                        if '帧率' not in str(exc):raise
                        seq=nle.from_edl(data,project_rate(self.page.project))
                elif suffix in {'.xml','.fcpxml'}:seq=nle.from_fcpxml(data) if nle._xml(data).tag=='fcpxml' else nle.from_xmeml(data)
                else:raise ValueError('未知交换格式')
                message=f'已将 {import_sequence(self.page,seq)} 个视频剪点导入新轨，可撤销'
            self.state.setText(message)
        except (ValueError,OSError,KeyError,TypeError) as exc:self.state.setText(str(exc))


def open_plugins(page):
    panel=getattr(page,'_color_plugin_manager',None)
    if panel is None:panel=page._color_plugin_manager=PluginManager(page)
    panel.show();panel.raise_();panel.activateWindow();return panel
