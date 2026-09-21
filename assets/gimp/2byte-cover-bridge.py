#!/usr/bin/env python3
"""2ByteASR's private GIMP 3 persistent plug-in (GPL-3.0-or-later).

Runs in the official runtime's Python/GI, never the application's Python.
All PDB calls run on the GLib main thread. No network listener or eval endpoint.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
import uuid

import gi
gi.require_version('Gimp', '3.0')
gi.require_version('Gegl', '0.4')
from gi.repository import Gimp, Gegl, Gio, GLib

PARASITE = '2byte-cover-slot-v1'
DOC_TAG = '2byte-cover-document-v1'


def atomic_json(path, value):
    temp = path.with_suffix('.tmp')
    with temp.open('w', encoding='utf8') as f:
        json.dump(value, f, ensure_ascii=False)
        f.flush(); os.fsync(f.fileno())
    os.replace(temp, path)


def tag(item, name, value):
    data=value.encode('utf8')
    item.attach_parasite(Gimp.Parasite.new(name, Gimp.PARASITE_PERSISTENT, [b if b<128 else b-256 for b in data]))


def read_tag(item, name):
    p = item.get_parasite(name)
    return bytes(b & 255 for b in p.get_data()).decode('utf8') if p else ''


def layers(image):
    def visit(items):
        for item in items:
            yield item
            if item.is_group():
                yield from visit(item.get_children())
    return list(visit(image.get_layers()))


class Bridge:
    def __init__(self, plugin):
        self.plugin = plugin
        self.root = Path(os.environ['TWOBYTE_COVER_SESSION']).resolve()
        self.config = json.loads((self.root/'session.json').read_text(encoding='utf8'))
        self.token = self.config['token']; self.session = self.config['session']
        self.docs = {}; self.completed = set(); self.active = False
        self.counter = 0

    def path(self, name):
        # Only host-staged files and private outputs are reachable via IPC.
        path = (self.root/name).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError('文件超出本次会话范围')
        return path

    def emit(self, kind, **data):
        self.counter += 1
        atomic_json(self.root/'events'/f'{self.counter:010d}.json',
                    dict(session=self.session, token=self.token, event=kind, time=time.time(), **data))

    def document(self, key):
        image = self.docs.get(key)
        if image is None or not image.is_valid():
            raise ValueError('文档已关闭；未写入任何目标文件')
        return image

    def describe(self, key):
        image = self.document(key)
        file = image.get_file()
        return dict(document=key, image_id=image.get_id(), width=image.get_width(), height=image.get_height(),
                    dirty=image.is_dirty(), file=file.get_path() if file else '',
                    layers=[dict(id=read_tag(l, PARASITE), native_id=l.get_id(), name=l.get_name(),
                                 text=l.get_text() if l.is_text_layer() else None,
                                 font=l.get_font().get_name() if l.is_text_layer() else '',
                                 group=l.is_group(), visible=l.get_visible(), opacity=l.get_opacity(),
                                 locked=l.get_lock_content(), position_locked=l.get_lock_position(),
                                 width=l.get_width(), height=l.get_height(), offsets=list(l.get_offsets())[1:],
                                 filters=[f.get_name() for f in l.get_filters()]) for l in layers(image)])

    def ensure_ids(self, image):
        seen = set()
        for l in layers(image):
            key = read_tag(l, PARASITE)
            if not key or key in seen:
                key = uuid.uuid4().hex; tag(l, PARASITE, key)
            seen.add(key)

    def build_model(self, model):
        image = Gimp.Image.new(int(model['width']), int(model['height']), Gimp.ImageBaseType.RGB)
        image.undo_disable()
        try:
            for row in model['layers']:
                if row['kind'] == 'text':
                    style = row.get('style', {})
                    family = style.get('family', 'Source Han Sans SC')
                    face = (family+' '+style.get('font_style', 'Heavy')).strip()
                    font = Gimp.Font.get_by_name(face)
                    if not font:
                        font = Gimp.Font.get_by_name('Source Han Sans SC Heavy')
                        self.emit('font-substitution', requested=face, actual=font.get_name())
                    layer = Gimp.TextLayer.new(image, row['text'], font, float(style.get('size', 96)), Gimp.Unit.pixel())
                    image.insert_layer(layer, None, 0)
                    layer.set_color(Gegl.Color.new(style.get('color', '#ffffff')))
                    layer.set_justification({'left':Gimp.TextJustification.LEFT,'center':Gimp.TextJustification.CENTER,'right':Gimp.TextJustification.RIGHT}.get(style.get('alignment'),Gimp.TextJustification.LEFT))
                    if style.get('stroke', 0):
                        layer.set_outline(Gimp.TextOutline.STROKE_FILL)
                        layer.set_outline_width(float(style['stroke']), Gimp.Unit.pixel())
                        layer.set_outline_color(Gegl.Color.new(style.get('stroke_color', '#152c28')))
                    if style.get('shadow'):
                        shadow = Gimp.DrawableFilter.new(layer, 'gegl:dropshadow', '标题阴影')
                        c = shadow.get_config()
                        for source, dest, default in [('shadow_x','x',4),('shadow_y','y',6),('shadow_blur','radius',8)]:
                            c.set_property(dest, float(style.get(source, default)))
                        color = style.get('shadow_color', '#b0000000')
                        if len(color) == 9: color = '#'+color[3:]+color[1:3]  # Qt ARGB -> CSS RGBA
                        c.set_property('color', Gegl.Color.new(color))
                        shadow.update(); layer.append_filter(shadow)
                    tag(layer, '2byte-cover-original-text-v1', json.dumps(row,ensure_ascii=False))
                else:
                    layer = Gimp.file_load_layer(Gimp.RunMode.NONINTERACTIVE, image, Gio.File.new_for_path(str(self.path(row['file']))))
                    image.insert_layer(layer, None, 0)
                    layer.scale(max(1,round(row['width'])), max(1,round(row['height'])), False)
                tag(layer, PARASITE, row['id'])
                layer.set_name(row['name']); layer.set_offsets(round(row['x']), round(row['y']))
                layer.set_visible(row.get('visible', True)); layer.set_opacity(float(row.get('opacity', 1))*100)
                layer.set_lock_content(row.get('locked', False)); layer.set_lock_position(row.get('locked', False))
        except Exception:
            image.delete(); raise
        finally:
            if image.is_valid(): image.undo_enable()
        return image

    def run(self, req):
        op, key = req['op'], req['document']
        if op in ('open-model', 'open-file'):
            if key in self.docs: raise ValueError('文档 ID 已打开')
            if op == 'open-model':
                image = self.build_model(json.loads(self.path(req['file']).read_text(encoding='utf8')))
            else:
                image = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(str(self.path(req['file']))))
                if not image: raise ValueError('GIMP 未能读取文件')
            self.ensure_ids(image); tag(image, DOC_TAG, key)
            self.docs[key] = image
            Gimp.Display.new(image); Gimp.displays_flush()
            return self.describe(key)
        image = self.document(key)
        if op == 'describe': return self.describe(key)
        if op == 'title':
            layer = next((l for l in layers(image) if read_tag(l,PARASITE)==req['slot']),None)
            if layer is None or not layer.is_text_layer(): raise ValueError('主标题槽位不是可编辑文字，请在槽位设置中选择文字层')
            image.undo_group_start()
            try: layer.set_text(req['text'])
            finally: image.undo_group_end()
            Gimp.displays_flush(); return self.describe(key)
        if op == 'snapshot':
            self.ensure_ids(image)
            copy = image.duplicate()
            try:
                out = self.path(req['output'])
                if out.suffix.lower() != '.xcf': raise ValueError('快照只允许 XCF')
                if not Gimp.file_save(Gimp.RunMode.NONINTERACTIVE, copy, Gio.File.new_for_path(str(out))):
                    raise RuntimeError('XCF 保存失败')
                # Reopen in this very runtime, not just a file-time / signature check.
                verified = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(str(out)))
                if verified is None: raise RuntimeError('XCF 写入后无法重开')
                verified.delete()
                return dict(file=req['output'],sha256=hashlib.sha256(out.read_bytes()).hexdigest(),state=self.describe(key))
            finally: copy.delete()
        if op == 'export':
            fmt=req['format']; name={'png':'file-png-export','jpg':'file-jpeg-export','psd':'file-psd-export'}[fmt]
            out=self.path(req['output']); copy=image.duplicate()
            try:
                proc=Gimp.get_pdb().lookup_procedure(name); cfg=proc.create_config()
                cfg.set_property('run-mode',Gimp.RunMode.NONINTERACTIVE);cfg.set_property('image',copy)
                cfg.set_property('file',Gio.File.new_for_path(str(out)))
                result=proc.run(cfg)
                if result.index(0) != Gimp.PDBStatusType.SUCCESS: raise RuntimeError(str(result.index(0)))
                return dict(file=req['output'],sha256=hashlib.sha256(out.read_bytes()).hexdigest())
            finally: copy.delete()
        raise ValueError('未知操作')

    def tick(self):
        if self.active: return True
        self.active=True
        try:
            for path in sorted((self.root/'requests').glob('*.json')):
                req=json.loads(path.read_text(encoding='utf8'))
                request=req.get('request','')
                if request in self.completed: continue
                if req.get('token') != self.token or req.get('session') != self.session: continue
                self.completed.add(request)
                start=time.perf_counter()
                try:
                    result=self.run(req)
                    self.emit('result',request=request,document=req['document'],ok=True,result=result,seconds=time.perf_counter()-start)
                except Exception:
                    self.emit('result',request=request,document=req.get('document'),ok=False,error=traceback.format_exc())
                break  # One command per GLib turn; never interleave saves.
        except Exception:
            self.emit('bridge-error', error=traceback.format_exc())
        finally: self.active=False
        return True


class CoverPlugin(Gimp.PlugIn):
    def do_set_i18n(self, name):
        return False, None, None

    def do_query_procedures(self):
        return ['extension-2byte-cover-session']

    def do_create_procedure(self, name):
        p=Gimp.Procedure.new(self,name,Gimp.PDBProcType.PERSISTENT,self.start,None)
        p.set_documentation('2ByteASR private local document bridge','No network. Only the current private session directory.',name)
        p.set_attribution('2ByteASR','2ByteASR','2026')
        return p

    def start(self, procedure, config, data):
        if not os.environ.get('TWOBYTE_COVER_SESSION'):
            procedure.persistent_ready()
            return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS,None)
        bridge=Bridge(self)
        procedure.persistent_ready(); self.persistent_enable()
        bridge.emit('ready',version=Gimp.version(),pid=os.getpid())
        GLib.timeout_add(200,bridge.tick)
        GLib.MainLoop().run()
        return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS,None)


Gimp.main(CoverPlugin.__gtype__,sys.argv)
