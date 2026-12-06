"""Isolated OpenFX V1 discovery and CPU RGBA8 Filter host. No binary is loaded in Studio."""
from __future__ import annotations

import atexit
import ctypes as ct
import json
import math
import multiprocessing as mp
import struct
from threading import RLock
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
import stat
import sys

STANDARD = Path(r'C:\Program Files\Common Files\OFX\Plugins')
MAX_RESPONSE = 1024 * 1024
SCALAR_TYPES = {'Double','Integer','Boolean','Choice'}
LAYOUT_TYPES = {'Page','Group','PushButton'}
MAX_PIXELS = 4096*4096


def directories(custom=()):
    return tuple(dict.fromkeys([STANDARD, *(Path(folder).expanduser().absolute() for folder in custom if folder)]))


def discover(custom=(), extensions=('.ofx',), limit=2048):
    """List regular files only. Do not enter junctions, alien bundle architectures or linked directories."""
    found = {}
    visited = 0
    def linked(path):
        try:
            return path.is_symlink() or bool(getattr(path.lstat(),'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        except OSError:
            return True
    for root in directories(custom):
        if not root.is_dir() or linked(root):
            continue
        for base, dirs, files in os.walk(root, followlinks=False):
            visited += 1
            if visited > 8192:
                raise ValueError('插件目录过多，请缩小扫描范围')
            base = Path(base)
            dirs[:] = sorted(d for d in dirs if not linked(base/d) and len((base/d).relative_to(root).parts)<=10)
            if base.name.lower()=='contents' and base.parent.name.lower().endswith('.ofx.bundle') and sys.platform=='win32':
                dirs[:] = [d for d in dirs if d.lower()=='win64']
            for name in sorted(files):
                candidate = base/name
                if candidate.suffix.lower() in extensions and not linked(candidate) and candidate.is_file():
                    found[candidate.resolve()] = None
                    if len(found)>limit:
                        raise ValueError('插件过多，请缩小扫描范围')
    return tuple(found)


Ptr, Int, Str = ct.c_void_p, ct.c_int, ct.c_char_p
PtrOut = ct.POINTER(Ptr)


class PluginABI(ct.Structure):
    _fields_ = [('api',Str),('version',Int),('identifier',Str),('major',ct.c_uint),('minor',ct.c_uint),('set_host',Ptr),('entry',Ptr)]


class HostABI(ct.Structure):
    _fields_ = [('properties',Ptr),('fetch',Ptr)]


class _Descriptor:
    def __init__(self):
        self.keep, self.props, self.params, self.clips = [], {}, {}, {}
        self.images, self.values = {}, {}; self.bounds = (0, 0, 0, 0); self.time = 0.
        self.effect = self.handle({b'OfxPropType':[b'OfxTypeImageEffect'], b'OfxImageEffectPropSupportedContexts':[]})
        self.pset = self.handle({})
        self.hostprops = self.handle({b'OfxPropType':[b'OfxTypeImageEffectHost'], b'OfxPropName':[b'2ByteASR'], b'OfxPropLabel':[b'2ByteASR RGBA Filter host'], b'OfxImageEffectHostPropIsBackground':[1], b'OfxImageEffectPropSupportedContexts':[b'OfxImageEffectContextFilter'],b'OfxImageEffectPropSupportedPixelDepths':[b'OfxBitDepthByte'],b'OfxImageEffectPropSupportedComponents':[b'OfxImageComponentRGBA']})
        self.suites = {b'OfxPropertySuite': self.property_suite(), b'OfxImageEffectSuite': self.effect_suite(), b'OfxParameterSuite': self.param_suite()}
        fetch = self.callback(Ptr,(Ptr,Str,Int),lambda host,name,version:self.suites.get(name) if version==1 else None, None)
        self.host = HostABI(self.hostprops,fetch)

    def handle(self,props):
        handle = len(self.props)+1
        self.props[handle] = props
        return handle

    def callback(self,result,args,fn,error=1):
        def wrapped(*values):
            try:
                return fn(*values)
            except Exception:
                return error
        callback = ct.CFUNCTYPE(result,*args)(wrapped)
        self.keep.append(callback)
        return ct.cast(callback,Ptr).value

    def suite(self,slots):
        table = (Ptr*len(slots))(*slots)
        self.keep.append(table)
        return ct.addressof(table)

    def property_suite(self):
        def callback(kind,batch,reading):
            atype = ct.POINTER(kind) if reading or batch else kind
            def access(handle,name,index,argument):
                if handle not in self.props or not name or len(name)>256 or not 0<=index<1024:
                    return 9
                props = self.props[handle]
                values = props.get(name,[])
                if reading and name not in props:
                    return 3
                for slot in (range(index) if batch else [index]):
                    if reading:
                        if slot>=len(values):
                            return 10
                        value = values[slot]
                        if kind is Str and not isinstance(value,bytes):
                            return 11
                        argument[slot if batch else 0] = value
                    else:
                        value = argument[slot] if batch else argument
                        if len(values)<=slot:
                            values.extend([0]*(slot+1-len(values)))
                        if len(props)>1024:
                            return 8
                        values[slot] = value
                        props[name] = values
                return 0
            return self.callback(Int,(Ptr,Str,Int,atype),access)
        slots = [callback(kind,batch,reading) for reading in (False,True) for batch in (False,True) for kind in (Ptr,Str,ct.c_double,Int)]
        def reset(handle,name):
            self.props[handle].pop(name,None)
            return 0
        def dimension(handle,name,out):
            if name not in self.props[handle]:
                return 3
            out[0] = len(self.props[handle][name]); return 0
        return self.suite(slots+[self.callback(Int,(Ptr,Str),reset),self.callback(Int,(Ptr,Str,ct.POINTER(Int)),dimension)])

    def pointer(self,handle,out):
        if not handle or not out:
            return 9
        out[0] = handle
        return 0

    def effect_suite(self):
        def clip(effect,name,out):
            if len(self.clips)>=32:
                return 8
            self.clips[name] = self.handle({b'OfxPropName':[name]})
            return self.pointer(self.clips[name],out)
        def find(effect, name, out, props):
            handle = self.clips.get(name)
            if props and handle: props[0] = handle
            return self.pointer(handle, out)
        def image(clip_handle, time, region, out):
            return self.pointer(self.images.get(clip_handle), out) if abs(time-self.time)<1e-5 else 1
        def rod(clip_handle, time, out):
            if clip_handle not in self.images or not out: return 9
            for index, value in enumerate(self.bounds): out[index] = value
            return 0
        cb = self.callback
        unavailable = cb(Int, (), lambda:4)
        return self.suite([cb(Int,(Ptr,PtrOut),self.pointer),cb(Int,(Ptr,PtrOut),lambda handle,out:self.pointer(self.pset,out)),
            cb(Int,(Ptr,Str,PtrOut),clip),cb(Int,(Ptr,Str,PtrOut,PtrOut),find),cb(Int,(Ptr,PtrOut),self.pointer),
            cb(Int,(Ptr,ct.c_double,Ptr,PtrOut),image),cb(Int,(Ptr,),lambda image:0),
            cb(Int,(Ptr,ct.c_double,ct.POINTER(ct.c_double)),rod),cb(Int,(Ptr,),lambda effect:0)]+[unavailable]*4)

    def param_suite(self):
        def define(pset,kind,name,out):
            if pset!=self.pset or len(self.params)>=256 or not name or len(name)>256:
                return 11
            self.params[name] = self.handle({b'OfxPropName':[name],b'OfxParamPropType':[kind]})
            return self.pointer(self.params[name],out) if out else 0
        def find(pset,name,out,props):
            handle = self.params.get(name)
            if props and handle:
                props[0]=handle
            return self.pointer(handle,out)
        unavailable = self.callback(Int,(),lambda:4)
        def get(handle, out):
            if not out or handle not in self.values: return 9
            kind, value = self.values[handle]
            ct.cast(out,ct.POINTER(ct.c_double if kind=='Double' else Int))[0] = value
            return 0
        return self.suite([self.callback(Int,(Ptr,Str,Str,PtrOut),define),self.callback(Int,(Ptr,Str,PtrOut,PtrOut),find),
            self.callback(Int,(Ptr,PtrOut),self.pointer),self.callback(Int,(Ptr,PtrOut),self.pointer),
            self.callback(Int,(Ptr,Ptr),get),self.callback(Int,(Ptr,ct.c_double,Ptr),lambda handle,time,out:get(handle,out))]+[unavailable]*12)

    def describe(self,plugin,*,retain=False):
        def text(value):
            return value.decode('utf8','replace')[:512] if isinstance(value,bytes) else value
        result = dict(id=text(plugin.identifier),api=text(plugin.api),api_version=plugin.version,version=[plugin.major,plugin.minor],parameters=[],render=False)
        if plugin.api!=b'OfxImageEffectPluginAPI' or plugin.version!=1 or not plugin.set_host or not plugin.entry:
            return dict(result,status='unsupported')
        ct.CFUNCTYPE(None,ct.POINTER(HostABI))(plugin.set_host)(ct.byref(self.host))
        entry = ct.CFUNCTYPE(Int,Str,Ptr,Ptr,Ptr)(plugin.entry)
        status = entry(b'OfxActionLoad',None,None,None)
        if status not in {0,14}:
            return dict(result,status='partial',detail=f'Load: {status}')
        try:
            status = entry(b'OfxActionDescribe',self.effect,None,None)
            props=self.props[self.effect]
            contexts = props.get(b'OfxImageEffectPropSupportedContexts',[])
            result.update(label=text(props.get(b'OfxPropLabel',[plugin.identifier])[0]),contexts=[text(v) for v in contexts])
            context = next((item for item in (b'OfxImageEffectContextFilter',b'OfxImageEffectContextGeneral') if item in contexts),None)
            if status!=0 or not context:
                return dict(result,status='partial',detail=f'Describe: {status}; filter/general context required')
            arguments = self.handle({b'OfxImageEffectPropContext':[context]})
            status=entry(b'OfxImageEffectActionDescribeInContext',self.effect,arguments,None)
            for name,handle in self.params.items():
                values=self.props[handle]
                param=dict(name=text(name),type=text(values[b'OfxParamPropType'][0]))
                for key,prop in [('label','OfxPropLabel'),('default','OfxParamPropDefault'),('min','OfxParamPropMin'),('max','OfxParamPropMax'),('animates','OfxParamPropAnimates'),('options','OfxParamPropChoiceOption')]:
                    if prop.encode() in values:
                        param[key]=[text(v) for v in values[prop.encode()]]
                result['parameters'].append(param)
            reasons=[]
            if context!=b'OfxImageEffectContextFilter': reasons.append('需要 Filter 上下文')
            if set(self.clips)!={b'Source',b'Output'}: reasons.append('需要 Source 和 Output 两路标准剪辑')
            depths=props.get(b'OfxImageEffectPropSupportedPixelDepths',[])
            if depths and b'OfxBitDepthByte' not in depths: reasons.append('不支持 8 位 RGBA')
            if any(self.props[handle].get(b'OfxImageEffectPropSupportedComponents') and b'OfxImageComponentRGBA' not in self.props[handle][b'OfxImageEffectPropSupportedComponents'] for handle in self.clips.values()): reasons.append('剪辑不支持 RGBA')
            if any(scope.get(b'OfxImageEffectPropTemporalClipAccess',[0])[0] for scope in [props, *(self.props[handle] for handle in self.clips.values())]): reasons.append('需要跨帧访问')
            if any(param['type'].removeprefix('OfxParamType') not in SCALAR_TYPES|LAYOUT_TYPES for param in result['parameters']): reasons.append('含不支持的参数类型')
            result.update(render=status==0 and not reasons,render_detail='；'.join(reasons))
            if retain and result['render']: self.action=entry
            return dict(result,status='described' if status==0 else 'partial',detail=f'DescribeInContext: {status}')
        finally:
            if not getattr(self,'action',None): entry(b'OfxActionUnload',None,None,None)


def _plugins(binary):
    library = ct.CDLL(str(binary))
    count, get = library.OfxGetNumberOfPlugins, library.OfxGetPlugin
    count.argtypes, count.restype = [], Int
    get.argtypes, get.restype = [Int], ct.POINTER(PluginABI)
    total=count()
    if not 0<=total<=128:
        raise ValueError('无效的 OFX 插件数量')
    for index in range(total):
        pointer=get(index)
        if not pointer:
            raise ValueError('无效的 OFX 插件描述符')
        yield library, pointer.contents


def _inspect(binary):
    return [_Descriptor().describe(plugin) for library,plugin in _plugins(binary)]


def _describe_worker(pipe, binary, expected):
    if os.name == 'nt':
        ct.windll.kernel32.SetErrorMode(0x8003)
    try:
        if fingerprint(binary) != expected:
            raise ValueError('插件文件已改变')
        encoded = json.dumps(dict(status='ok', plugins=_inspect(binary)), allow_nan=False).encode('utf8')
        if len(encoded) > MAX_RESPONSE:
            raise ValueError('探测结果超过大小上限')
    except Exception as exc:
        encoded = json.dumps(dict(status='error', plugins=[], error=str(exc)[:500])).encode('utf8')
    try:
        pipe.send_bytes(encoded)
    except (EOFError, OSError):
        pass
    finally:
        pipe.close()


def probe(binary, timeout=4.):
    """User-initiated discovery. Spawn a worker; never deserialize Python objects from native code."""
    binary = Path(binary).resolve(strict=True)
    if binary.suffix.lower() != '.ofx' or not binary.is_file():
        raise ValueError('请选择扫描到的 .ofx 二进制')
    digest = fingerprint(binary)
    context = mp.get_context('spawn')
    reader, writer = context.Pipe(duplex=False)
    child = context.Process(target=_describe_worker, args=(writer, binary, digest), daemon=True)
    try:
        child.start()
        writer.close()
        if not reader.poll(timeout):
            return dict(status='timeout', plugins=[], error='原生探测超时，工作进程已停止')
        result = json.loads(reader.recv_bytes(MAX_RESPONSE))
        if not isinstance(result, dict) or not isinstance(result.get('plugins'), list) or result.get('status') not in {'ok', 'error'}:
            raise ValueError('无效的探测结果')
        if digest != fingerprint(binary):
            raise ValueError('探测期间插件文件已改变')
        for item in result['plugins']:
            if not isinstance(item, dict):
                raise ValueError('无效的插件描述符')
            item['sha256'] = digest
        return result
    except (EOFError, OSError, TypeError, ValueError) as exc:
        return dict(status='error', plugins=[], error=str(exc)[:500] or '原生探测进程异常退出')
    finally:
        reader.close()
        writer.close()
        if child.pid is not None:
            child.join(.1)
            if child.is_alive():
                child.kill()
                child.join(1.)
            if not child.is_alive():
                child.close()


@lru_cache(maxsize=64)
def _digest(path, signature):
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(262144), b''):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path):
    path = Path(path).resolve(strict=True)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 512*1024**2 or path.suffix.lower() != '.ofx':
        raise ValueError('不是受支持大小的 .ofx 文件')
    return _digest(path, (info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size))


def _trust_key(path, digest):
    from .shader_plugins import search_roots
    path = Path(path).resolve(strict=True)
    if not any(path.is_relative_to(folder.resolve()) for folder in directories(search_roots())):
        raise ValueError('插件不在当前启用的目录中')
    if not isinstance(digest,str) or fingerprint(path) != digest:
        raise ValueError('OpenFX 文件已变更，请重新核对来源及探测')
    return 'trusted/' + sha256(os.path.normcase(str(path)).encode('utf8')).hexdigest() + '/' + digest


def grant_trust(path, digest):
    """Called only by the explicit local trust dialog. Never import grants from projects."""
    from .shader_plugins import plugin_settings
    settings = plugin_settings(); settings.setValue(_trust_key(path, digest), True); settings.sync()
    if settings.status() != settings.Status.NoError: raise ValueError('无法保存本机插件授权')


def _parameters(descriptor, supplied):
    if not isinstance(supplied,dict): raise ValueError('无效的 OFX 参数表')
    values = {}
    for param in descriptor['parameters']:
        name, kind = param['name'], param['type'].removeprefix('OfxParamType')
        if kind in LAYOUT_TYPES: continue
        value = float(supplied.get(name, (param.get('default') or [0])[0]))
        if kind not in SCALAR_TYPES or not math.isfinite(value): raise ValueError('不支持的 OFX 参数: '+name)
        if kind!='Double' and (not value.is_integer() or not -2**31 <= value < 2**31): raise ValueError('需要整型 OFX 参数: '+name)
        if param.get('min') and value < param['min'][0] or param.get('max') and value > param['max'][0]: raise ValueError('OFX 参数越界: '+name)
        if kind=='Boolean' and value not in (0,1) or kind=='Choice' and param.get('options') and not 0 <= value < len(param['options']): raise ValueError('无效的 OFX 选项: '+name)
        values[name] = value if kind=='Double' else int(value)
    if supplied.keys() - values.keys(): raise ValueError('包含此滤镜未声明的 OFX 参数')
    return values


def native_record(path, descriptor, params, fps):
    if not descriptor or not descriptor.get('render'):
        raise ValueError('仅支持探测，无法渲染：'+str((descriptor or {}).get('render_detail') or '未通过 Filter 能力检查'))
    return dict(path=str(Path(path).resolve(strict=True)),id=descriptor['id'],sha256=descriptor['sha256'],
                params=_parameters(descriptor,params or {}),fps=float(fps))


class _Instance(_Descriptor):
    def start(self, record, width, height):
        path = Path(record['path'])
        if fingerprint(path)!=record['sha256']: raise ValueError('插件版本不符')
        for library, plugin in _plugins(path):
            if plugin.identifier and plugin.identifier.decode('utf8','replace')==record['id']:
                self.library = library
                descriptor = self.describe(plugin, retain=True)
                break
        else: raise ValueError('找不到已挂载的 Filter')
        if not descriptor.get('render'): raise ValueError(descriptor.get('render_detail') or '不支持原生渲染')
        values = _parameters(descriptor, record['params']); fps = record['fps']
        for param in descriptor['parameters']:
            if param['name'] in values:
                self.values[self.params[param['name'].encode()]] = param['type'].removeprefix('OfxParamType'), values[param['name']]
        self.bounds = (0,0,width,height)
        self.props[self.effect].update({b'OfxPropType':[b'OfxTypeImageEffectInstance'],b'OfxPropInstanceData':[None],
            b'OfxImageEffectPropContext':[b'OfxImageEffectContextFilter'],b'OfxImageEffectPropProjectSize':[float(width),float(height)],
            b'OfxImageEffectPropProjectOffset':[0.,0.],b'OfxImageEffectPropProjectExtent':[float(width),float(height)],
            b'OfxImageEffectPropProjectPixelAspectRatio':[1.],b'OfxImageEffectPropFrameRate':[fps]})
        image_format = {b'OfxImageEffectPropPixelDepth':[b'OfxBitDepthByte'],b'OfxImageEffectPropComponents':[b'OfxImageComponentRGBA'],
            b'OfxImageEffectPropPreMultiplication':[b'OfxImageAlphaUnPremultiplied'],b'OfxImagePropPixelAspectRatio':[1.]}
        for handle in self.clips.values():
            self.props[handle].update(image_format)
            self.props[handle].update({b'OfxImageClipPropConnected':[1],b'OfxImageEffectPropFrameRate':[fps],
                b'OfxImageClipPropUnmappedPixelDepth':[b'OfxBitDepthByte'],b'OfxImageClipPropUnmappedComponents':[b'OfxImageComponentRGBA'],
                b'OfxImageClipPropFieldOrder':[b'OfxFieldNone']})
            self.images[handle]=self.handle(dict(image_format))
            self.props[self.images[handle]].update({b'OfxPropType':[b'OfxTypeImage'],b'OfxImageEffectPropRenderScale':[1.,1.],
                b'OfxImagePropBounds':list(self.bounds),b'OfxImagePropRegionOfDefinition':list(self.bounds),
                b'OfxImagePropRowBytes':[width*4],b'OfxImagePropField':[b'OfxFieldNone']})
        self.args=self.handle({b'OfxPropTime':[0.],b'OfxImageEffectPropRenderWindow':list(self.bounds),b'OfxImageEffectPropRenderScale':[1.,1.],
             b'OfxImageEffectPropFieldToRender':[b'OfxFieldNone'],b'OfxImageEffectPropSequentialRenderStatus':[0],
             b'OfxImageEffectPropInteractiveRenderStatus':[0],b'OfxImageEffectPropFrameStep':[1.]})
        self.invoke(b'OfxActionCreateInstance'); self.created = True

    def invoke(self, action, args=None, *, optional=True):
        status = self.action(action,self.effect,args,None)
        if status!=0 and not (optional and status==14): raise ValueError(f'{action.decode()}: OpenFX {status}')

    def render(self, frame, time):
        import numpy as np
        source = np.ascontiguousarray(frame[::-1]); output = np.zeros_like(source)
        self.time = time; self.props[self.args].update({b'OfxPropTime':[time],b'OfxImageEffectPropFrameRange':[time,time]})
        for name, buf in ((b'Source',source),(b'Output',output)):
            image = self.props[self.images[self.clips[name]]]; image[b'OfxImagePropData']=[buf.ctypes.data]
            image[b'OfxImagePropUniqueIdentifier']=[str(time).encode()+name]
        self.invoke(b'OfxImageEffectActionBeginSequenceRender',self.args)
        try: self.invoke(b'OfxImageEffectActionRender',self.args,optional=False)
        finally: self.invoke(b'OfxImageEffectActionEndSequenceRender',self.args)
        frame[:] = output[::-1]

    def close(self):
        try:
            if getattr(self,'created',False): self.invoke(b'OfxActionDestroyInstance')
        finally:
            if getattr(self,'action',None): self.action(b'OfxActionUnload',None,None,None)


def _worker(pipe, name, shape, record):
    import numpy as np
    from multiprocessing.shared_memory import SharedMemory
    if os.name=='nt': ct.windll.kernel32.SetErrorMode(0x8003)
    segment = None; frame = None; instance = _Instance()
    try:
        segment=SharedMemory(name=name); frame=np.ndarray(shape,dtype='u1',buffer=segment.buf)
        instance.start(record,shape[1],shape[0]); pipe.send_bytes(b'Y')
        while True:
            request=pipe.recv_bytes(8)
            if not request: break
            time, = struct.unpack('<d',request); instance.render(frame,time); pipe.send_bytes(b'Y')
    except (EOFError,BrokenPipeError): pass
    except Exception as exc:
        try: pipe.send_bytes(b'E'+str(exc).encode('utf8','replace')[:1000])
        except OSError: pass
    finally:
        instance.close(); del frame
        if segment is not None: segment.close()
        pipe.close()


class _Session:
    def __init__(self, shape, record):
        from multiprocessing.shared_memory import SharedMemory
        import numpy as np
        context = mp.get_context('spawn'); self.pipe, child = context.Pipe()
        self.segment = SharedMemory(create=True,size=math.prod(shape)); self.frame=np.ndarray(shape,dtype='u1',buffer=self.segment.buf)
        self.process=context.Process(target=_worker,args=(child,self.segment.name,shape,record),daemon=True)
        try:
            self.process.start(); child.close(); self.ack(6.)
        except BaseException:
            child.close(); self.close(); raise

    def ack(self, timeout):
        if not self.pipe.poll(timeout): raise ValueError('OpenFX 工作进程超时，已停止')
        response=self.pipe.recv_bytes(1024)
        if response!=b'Y': raise ValueError('OpenFX 工作进程失败：'+response[1:].decode('utf8','replace'))

    def render(self, frame, time):
        self.frame[:]=frame; self.pipe.send_bytes(struct.pack('<d',time)); self.ack(3.)
        return self.frame.copy()

    def close(self):
        if self.process.pid is not None:
            try: self.pipe.send_bytes(b'')
            except OSError: pass
            self.process.join(.2)
            if self.process.is_alive(): self.process.kill(); self.process.join(1.)
            if not self.process.is_alive(): self.process.close()
        self.pipe.close(); del self.frame; self.segment.close(); self.segment.unlink()


_sessions = {}
_render_lock = RLock()


def shutdown():
    with _render_lock:
        while _sessions: _sessions.popitem()[1].close()


atexit.register(shutdown)


def render_approved(frame, record, local_ms):
    """Only render a locally approved binary; a project alone can never grant execution."""
    from .shader_plugins import plugin_settings
    if frame.dtype!='uint8' or frame.ndim!=3 or frame.shape[2]!=4 or not 0 < frame.shape[0]*frame.shape[1] <= MAX_PIXELS: raise ValueError('OpenFX 需要受支持大小的 RGBA8 帧')
    if not isinstance(record,dict) or not isinstance(record.get('params'),dict) or len(record['params'])>256: raise ValueError('无效的 OpenFX 记录')
    spec = {key:record[key] for key in ('path','id','sha256','params','fps')}
    if not isinstance(spec['id'],str) or len(spec['id'])>512 or not 0 < float(spec['fps']) <= 240: raise ValueError('无效的 OpenFX 标识或帧率')
    spec['fps']=float(spec['fps']); key = _trust_key(spec['path'],spec['sha256'])
    if not plugin_settings().value(key,False,type=bool): raise ValueError('该 OpenFX 文件尚未在本机授权')
    signature=(frame.shape,json.dumps(spec,sort_keys=True,allow_nan=False)); time=float(local_ms)*spec['fps']/1000
    if len(signature[1])>32768 or not math.isfinite(time): raise ValueError('无效的 OpenFX 参数或时间')
    with _render_lock:
        try:
            if signature not in _sessions:
                if len(_sessions)>=2: _sessions.pop(next(iter(_sessions))).close()
                _sessions[signature]=_Session(frame.shape,spec)
            return _sessions[signature].render(frame,time)
        except (EOFError,BrokenPipeError,OSError,ValueError) as exc:
            broken=_sessions.pop(signature,None)
            if broken is not None: broken.close()
            raise ValueError(f'OpenFX 渲染未完成：{exc}') from exc
