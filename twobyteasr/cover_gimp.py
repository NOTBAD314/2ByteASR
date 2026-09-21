"""Private local GIMP process and correlated file-queue transport.

The editor has no remote page, socket or arbitrary-code RPC. Assets are staged;
only the host publishes operation results to a user-selected destination.
"""
from __future__ import annotations
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid

from PySide6.QtCore import QObject, QTimer, Signal
from .cover_psd import atomic_bytes

GIMP_VERSION = '3.2.6'


def runtime_root():
    root = Path(__file__).resolve().parents[1]
    candidates = [root/'tools'/f'gimp-{GIMP_VERSION}']
    # Bundled runtime is deliberately preferred over an unverified personal install.
    for path in candidates:
        if (path/'bin/gimp-3.exe').is_file() and (path/'bin/python.exe').is_file():
            return path
    raise RuntimeError('缺少已验证的 GIMP 3.2.6 运行时；请使用包含 tools/gimp-3.2.6 的完整安装包。')


def seed_profile(profile, runtime):
    profile.mkdir(parents=True, exist_ok=True)
    if not (profile/'gimprc').exists():
        (profile/'gimprc').write_text(
            '(config-version "3.2.6")\n(language "zh_CN")\n(check-updates no)\n'
            '(show-welcome-dialog no)\n(theme-color-scheme dark)\n', encoding='utf8')
    if not (profile/'sessionrc').exists():
        # Only the application-owned initial layout; GIMP retains later user edits.
        session=(runtime/'etc/gimp/3.0/sessionrc').read_text(encoding='utf8')
        session=session.replace('(size 800 600)','(size 1440 900)').replace('(position 0 0)','(position 80 80)')
        session=session.replace('(right-docks-width "205")','(right-docks-width "270")')
        session=session.replace('(position 336)','(position 200)')
        (profile/'sessionrc').write_text(session, encoding='utf8')
    resource=Path(__file__).resolve().parents[1]
    fonts=profile/'fonts'; fonts.mkdir(exist_ok=True)
    for name in ('SourceHanSansSC-Heavy.otf','LICENSE.txt'):
        src=resource/'assets/fonts'/name; dst=fonts/name
        if not dst.exists() or dst.stat().st_size != src.stat().st_size: shutil.copy2(src,dst)
    plugin_dir=profile/'plug-ins/2byte-cover-bridge';plugin_dir.mkdir(parents=True,exist_ok=True)
    shutil.copy2(resource/'assets/gimp/2byte-cover-bridge.py',plugin_dir/'2byte-cover-bridge.py')


class GimpSession(QObject):
    ready=Signal()
    state=Signal(dict)
    event=Signal(dict)
    failed=Signal(str)

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace=Path(workspace);self.id=uuid.uuid4().hex;self.token=uuid.uuid4().hex+uuid.uuid4().hex
        self.root=self.workspace/'gimp-sessions'/self.id
        for folder in ('requests','events','inputs','outputs','capabilities'):
            (self.root/folder).mkdir(parents=True,exist_ok=True)
        self.queue=deque();self.pending=None;self.seen=set();self.sequence=0
        self.is_ready=False;self.process=None;self.log=None;self.started=time.monotonic();self.metrics=[]
        self.timer=QTimer(self);self.timer.setInterval(150);self.timer.timeout.connect(self.poll)
        self.dead=False

    def start(self):
        runtime=runtime_root()
        profile=self.workspace/'gimp-profile-3.2'
        seed_profile(profile,runtime)
        atomic_bytes(self.root/'session.json',json.dumps(dict(session=self.id,token=self.token)).encode())
        env=os.environ.copy()
        env.update(GIMP3_DIRECTORY=str(profile.resolve()),GIMP3_CACHEDIR=str((self.workspace/'gimp-cache').resolve()),
                   GIMP3_TEMPDIR=str((self.root/'outputs').resolve()),GIMP3_LOCALEDIR=str(runtime/'share/locale'),
                   TWOBYTE_COVER_SESSION=str(self.root.resolve()),LANG='zh_CN.UTF-8',LANGUAGE='zh_CN',
                   XDG_DATA_HOME=str(self.workspace/'gimp-private-data'),XDG_CONFIG_HOME=str(self.workspace/'gimp-private-config'),
                   XDG_CACHE_HOME=str(self.workspace/'gimp-cache'))
        # Remove application/dev overrides; GIMP must discover its bundled Python/GI.
        for key in ('PYTHONHOME','PYTHONPATH','QT_PLUGIN_PATH','QT_QPA_PLATFORM','QT_SCALE_FACTOR','MSYSTEM','SHELL',
                    'LC_ALL','LC_CTYPE','LC_MESSAGES'):
            env.pop(key,None)
        self.log=(self.root/'runtime.log').open('ab')
        self.process=subprocess.Popen([str(runtime/'bin/gimp-3.exe'),'--new-instance','--no-splash','--console-messages'],
                                      env=env,cwd=str(runtime),stdout=self.log,stderr=subprocess.STDOUT)
        self.timer.start()

    def stage(self, data, suffix):
        suffix=suffix if suffix in ('.png','.jpg','.webp','.psd','.xcf','.json','.otf','.ttf') else '.bin'
        name='inputs/'+uuid.uuid4().hex+suffix
        atomic_bytes(self.root/name,data)
        return name

    def stage_model(self, document):
        model=document.manifest()
        for layer in model['layers']:
            if layer['kind']=='image':
                layer['file']=self.stage(document.assets[layer['asset']],'.png')
        return self.stage(json.dumps(model,ensure_ascii=False).encode('utf8'),'.json')

    def request(self, op, document, callback=None, error=None, **payload):
        request=uuid.uuid4().hex
        message=dict(op=op,document=document,request=request,session=self.id,token=self.token,**payload)
        self.queue.append((message,callback,error));self.dispatch()
        return request

    def dispatch(self):
        if not self.is_ready or self.pending or not self.queue or self.dead:return
        self.pending=(*self.queue.popleft(),time.monotonic())
        self.sequence+=1
        atomic_bytes(self.root/'requests'/f'{self.sequence:010d}.json',json.dumps(self.pending[0],ensure_ascii=False).encode('utf8'))

    def poll(self):
        try:
            for path in sorted((self.root/'events').glob('*.json')):
                if path.name in self.seen:continue
                event=json.loads(path.read_text(encoding='utf8'))
                self.seen.add(path.name)
                if event.get('session')!=self.id or event.get('token')!=self.token:continue
                if event['event']=='ready':
                    if event['version'] != GIMP_VERSION:raise RuntimeError('GIMP 版本不符：'+event['version'])
                    self.is_ready=True
                    self.metrics.append(dict(action='gimp-ready',seconds=time.monotonic()-self.started))
                    self.ready.emit();self.dispatch()
                elif event['event']=='result':
                    if not self.pending:continue
                    req,callback,error,started=self.pending
                    if event.get('request')!=req['request'] or event.get('document')!=req['document']:continue
                    self.pending=None
                    self.metrics.append(dict(action=req['op'],document=req['document'],seconds=time.monotonic()-started))
                    if event.get('ok'):
                        if callback:callback(event['result'])
                    elif error:error(event.get('error','GIMP 操作失败'))
                    else:self.failed.emit(event.get('error','GIMP 操作失败'))
                    self.dispatch()
                else:self.event.emit(event)
            if self.process and self.process.poll() is not None and not self.dead:
                self.dead=True;self.is_ready=False;self.timer.stop()
                self.failed.emit('GIMP 已退出。已落盘的工程和各文档草稿仍保留，可重新打开。')
            elif not self.is_ready and time.monotonic()-self.started>120 and not self.dead:
                self.dead=True;self.failed.emit('GIMP 启动超过 120 秒；未自动重启或关闭文档。可检查运行日志后重试。')
            elif self.pending and time.monotonic()-self.pending[3]>120:
                # Keep association and pending operation. A late result remains valid;
                # no next save is sent into an unknown state.
                if not getattr(self,'_warned_timeout',False):
                    self._warned_timeout=True;self.failed.emit('GIMP 操作仍在等待，尚未报告保存成功；未重试或关闭当前文档。')
        except (OSError,ValueError,RuntimeError) as exc:self.failed.emit(str(exc))

    def output_bytes(self, result):
        path=(self.root/result['file']).resolve()
        if not path.is_relative_to((self.root/'outputs').resolve()):raise ValueError('返回路径不在会话输出目录')
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=result['sha256']:raise ValueError('GIMP 返回文件校验不匹配')
        return data
