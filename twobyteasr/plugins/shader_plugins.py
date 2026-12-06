"""Single-pass GLSL 330 / ISF 2 filters. GPU programs run in a disposable render process."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import re
import sys

import numpy as np

ID = re.compile(r'[a-zA-Z_][a-zA-Z_0-9]*\Z')
MAX_SOURCE = 256 * 1024
MAX_PIXELS = 4096 * 4096


@dataclass(frozen=True)
class Plugin:
    id: str
    label: str
    source: str
    inputs: tuple
    image_name: str = 'inputImage'

    @property
    def digest(self):
        return sha256(json.dumps([self.source,self.inputs,self.image_name],ensure_ascii=False).encode()).hexdigest()

    def parameters(self, overrides=None):
        overrides = overrides or {}
        if set(overrides) - {entry[0] for entry in self.inputs}:
            raise ValueError('未知着色器参数')
        result = {}
        for name, low, high, default in self.inputs:
            value = float(overrides.get(name, default))
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f'着色器参数 {name} 超出范围')
            result[name] = value
        return result


def _read(path):
    if path.stat().st_size > MAX_SOURCE:
        raise ValueError('着色器文件过大')
    return path.read_text(encoding='utf-8-sig')


def _parse(meta, source, fallback):
    if meta.get('PASSES') or meta.get('IMPORTED') or meta.get('PERSISTENT_BUFFERS'):
        raise ValueError('仅支持单通道、无外部纹理的 ISF 图像滤镜')
    inputs, image_names, names = [], [], set()
    entries = meta.get('INPUTS', [{'NAME':'inputImage','TYPE':'image'}])
    if not isinstance(entries, list) or len(entries) > 32:
        raise ValueError('着色器输入数量无效')
    for entry in entries:
        name, kind = entry['NAME'], entry['TYPE']
        if not ID.fullmatch(name) or name in names or name in {'TIME','RENDERSIZE','isf_FragNormCoord','PASSINDEX'} or name.startswith('gl_'):
            raise ValueError('着色器输入名无效或重复')
        names.add(name)
        if kind == 'image':
            image_names.append(name)
        elif kind == 'float':
            low, high, default = (float(entry.get(key,value)) for key,value in [('MIN',0),('MAX',1),('DEFAULT',0)])
            if not all(map(math.isfinite,(low,high,default))) or not low <= default <= high:
                raise ValueError('无效的着色器参数范围')
            inputs.append((name, low, high, default))
        else:
            raise ValueError(f'不支持此 ISF 输入类型：{kind}')
    if len(image_names) != 1 or not re.search(r'\bvoid\s+main\s*\(', source) or re.search(r'^\s*#\s*(include|extension)',source,re.M):
        raise ValueError('需要一个输入图像、main 和自包含的片段程序')
    source = re.sub(r'^\s*#version\s+330(?:\s+core)?\s*$', '', source, count=1, flags=re.M)
    plugin_id = str(meta.get('ID',fallback))
    if not plugin_id or len(plugin_id)>160:
        raise ValueError('着色器 ID 无效')
    return Plugin(plugin_id,str(meta.get('LABEL',meta.get('DESCRIPTION',fallback)))[:200],source,tuple(inputs),image_names[0])


def load_shader(path):
    """Read afresh on reload. JSON: ID, LABEL, fragment, ISF INPUTS; .fs may embed ISF JSON."""
    path = Path(path).resolve(strict=True)
    text = _read(path)
    if path.suffix.lower() == '.json':
        meta = json.loads(text)
        fragment = (path.parent / meta['fragment']).resolve(strict=True)
        if not fragment.is_relative_to(path.parent) or fragment.suffix.lower() not in {'.fs','.frag','.glsl'}:
            raise ValueError('片段着色器必须位于清单目录内')
        source = _read(fragment)
    elif path.suffix.lower() in {'.fs','.frag','.glsl'}:
        header = re.match(r'\s*/\*\s*(\{.*?\})\s*\*/', text, re.S)
        meta, source = (json.loads(header[1]),text[header.end():]) if header else ({},text)
    else:
        raise ValueError('未知着色器格式')
    return _parse(meta, source, path.stem)


def _builtin(key, label, body):
    source = 'void main(){vec2 uv=isf_FragNormCoord;vec4 c=IMG_NORM_PIXEL(inputImage,uv);'+body+';gl_FragColor=c;}'
    return Plugin('studio.'+key,label,source,(('amount',0.,1.,1.),))


BUILTINS = tuple(_builtin(*entry) for entry in (
    ('mono','黑白银幕','c.rgb=mix(c.rgb,vec3(dot(c.rgb,vec3(.2126,.7152,.0722))),amount)'),
    ('negative','彩色负片','c.rgb=mix(c.rgb,1.-c.rgb,amount)'),
    ('sepia','褐色老片','c.rgb=mix(c.rgb,vec3(dot(c.rgb,vec3(.393,.769,.189)),dot(c.rgb,vec3(.349,.686,.168)),dot(c.rgb,vec3(.272,.534,.131))),amount)'),
    ('vignette','镜头暗角','c.rgb*=1.-amount*smoothstep(.18,.72,length(uv-.5))*.85'),
    ('poster','色阶海报','c.rgb=mix(c.rgb,floor(c.rgb*5.+.5)/5.,amount)'),
    ('split','色差偏移','c.r=IMG_NORM_PIXEL(inputImage,clamp(uv+vec2(3.*amount/RENDERSIZE.x,0),0.,1.)).r')))


_GRADE_PROGRAM = Plugin('studio.grade.internal', 'RGB grade', '''
uniform sampler2D controls;
uniform sampler3D cubeMap;
uniform ivec3 knotCounts;
uniform vec3 cubeLow, cubeHigh;
uniform float sat, vibrance, strength;
uniform int adjustHue;
float curve(float value, int row, int count){
    if(count==0) return value;
    int left=0, right=count-1;
    for(int step=0;step<8 && right-left>1;step++){
        int middle=(left+right)/2;
        if(value<texelFetch(controls,ivec2(middle,row),0).r) right=middle; else left=middle;
    }
    vec2 start=texelFetch(controls,ivec2(left,row),0).rg, finish=texelFetch(controls,ivec2(right,row),0).rg;
    return mix(start.y,finish.y,clamp((value-start.x)/(finish.x-start.x),0.,1.));
}
vec3 hsl(vec3 rgb){
    float high=max(rgb.r,max(rgb.g,rgb.b)),low=min(rgb.r,min(rgb.g,rgb.b));
    float chroma=high-low,light=(high+low)*.5,safe=max(chroma,1.e-7);
    float hue=mod(rgb.r==high?(rgb.g-rgb.b)/safe:(rgb.g==high?2.+(rgb.b-rgb.r)/safe:4.+(rgb.r-rgb.g)/safe),6.);
    int sector=int(hue)%6;
    vec3 weight=mix(texelFetch(controls,ivec2(sector,4),0).rgb,texelFetch(controls,ivec2((sector+1)%6,4),0).rgb,fract(hue));
    float saturation=clamp(chroma/max(1.-abs(2.*light-1.),1.e-7)*(1.+weight.y),0.,1.);
    hue=mod(hue+weight.x/60.,6.);
    light=clamp(light+(weight.z<0.?light:1.-light)*weight.z*float(chroma>1.e-7),0.,1.);
    vec3 phase=mod(2.*hue+vec3(0.,8.,4.),12.);
    return light-saturation*min(light,1.-light)*clamp(min(phase-3.,9.-phase),-1.,1.);
}
vec3 lutPlane(ivec3 base, vec2 weight){
    vec3 lower=mix(texelFetch(cubeMap,base,0).rgb,texelFetch(cubeMap,base+ivec3(1,0,0),0).rgb,weight.x);
    vec3 upper=mix(texelFetch(cubeMap,base+ivec3(0,1,0),0).rgb,texelFetch(cubeMap,base+ivec3(1,1,0),0).rgb,weight.x);
    return mix(lower,upper,weight.y);
}
void main(){
    vec4 src=texelFetch(inputImage,ivec2(gl_FragCoord.xy),0);
    ivec3 code=ivec3(round(src.rgb*255.));
    vec3 rgb=vec3(texelFetch(controls,ivec2(code.r,0),0).r,texelFetch(controls,ivec2(code.g,0),0).g,texelFetch(controls,ivec2(code.b,0),0).b);
    if(sat!=0. || vibrance!=0.){
        float luma=dot(rgb,vec3(.2126,.7152,.0722));
        float spread=max(rgb.r,max(rgb.g,rgb.b))-min(rgb.r,min(rgb.g,rgb.b));
        rgb=clamp(luma+(rgb-luma)*(1.+sat)*(1.+vibrance*(1.-spread)),0.,1.);
    }
    if(adjustHue!=0) rgb=hsl(rgb);
    rgb=vec3(curve(rgb.r,1,knotCounts.r),curve(rgb.g,2,knotCounts.g),curve(rgb.b,3,knotCounts.b));
    if(strength!=0.){
        int size=textureSize(cubeMap,0).x;
        vec3 coords=clamp((rgb-cubeLow)/(cubeHigh-cubeLow),0.,1.)*float(size-1);
        ivec3 base=min(ivec3(coords),ivec3(size-2)); vec3 weight=coords-vec3(base);
        rgb=mix(rgb,mix(lutPlane(base,weight.xy),lutPlane(base+ivec3(0,0,1),weight.xy),weight.z),strength);
    }
    gl_FragColor=vec4(clamp(rgb,0.,1.),src.a);
}''', ())


class _GradingGL:
    """Upload straight-alpha byte pixels, float curves and the original red-fastest 3D table."""
    def __init__(self, renderer):
        import ctypes as ct
        from PySide6.QtOpenGL import QOpenGLTexture
        self.renderer = renderer
        self.gl = renderer.gl
        def proc(name, argtypes):
            address = renderer.context.getProcAddress(name.encode())
            if not address:
                raise RuntimeError('OpenGL 缺少 '+name)
            return getattr(ct, 'WINFUNCTYPE', ct.CFUNCTYPE)(None, *argtypes)(address)
        integer, enum, pointer = ct.c_int, ct.c_uint, ct.c_void_p
        self.upload2 = proc('glTexImage2D', [enum,integer,integer,integer,integer,integer,enum,enum,pointer])
        self.update2 = proc('glTexSubImage2D', [enum,integer,integer,integer,integer,integer,enum,enum,pointer])
        self.input_shape = None
        self.upload3 = proc('glTexImage3D', [enum,integer,integer,integer,integer,integer,integer,enum,enum,pointer])
        self.download = proc('glReadPixels', [integer,integer,integer,integer,enum,enum,pointer])
        self.textures = [QOpenGLTexture(target) for target in (QOpenGLTexture.Target2D,QOpenGLTexture.Target2D,QOpenGLTexture.Target3D)]
        for unit, texture in enumerate(self.textures):
            if not texture.create(): raise RuntimeError('无法创建调色纹理')
            texture.bind(unit)
            texture.setMinMagFilters(QOpenGLTexture.Nearest,QOpenGLTexture.Nearest)
            texture.setWrapMode(QOpenGLTexture.ClampToEdge)
        self.control_key = self.cube_key = self.target = self.shape = None
        self.program = renderer.program(_GRADE_PROGRAM)

    def render(self, frame, spec, *, readback=True):
        from PySide6.QtOpenGL import QOpenGLFramebufferObject
        from ..playback.color_grading_engine import CHANNELS, grade_controls, load_cube
        height, width, channels = frame.shape
        if self.shape != (width, height):
            self.target = QOpenGLFramebufferObject(width, height)
            self.shape = (width, height)
        if not self.target.bind() or not self.program.bind(): raise RuntimeError('无法绑定 GPU 调色目标')
        uniforms = self.program.uniformLocation
        gl = self.gl
        try:
            for unit, texture in enumerate(self.textures): texture.bind(unit)
            gl.glPixelStorei(0x0CF5, 1); gl.glPixelStorei(0x0D05, 1)
            gl.glDisable(0x0BD0)
            layout = 0x1907 if channels==3 else 0x1908
            gl.glActiveTexture(0x84C0)
            if frame.shape != self.input_shape:
                self.upload2(0x0DE1,0,0x8051 if channels==3 else 0x8058,width,height,0,layout,0x1401,frame.ctypes.data)
                self.input_shape = frame.shape
            else:
                self.update2(0x0DE1,0,0,0,width,height,layout,0x1401,frame.ctypes.data)
            control_key = json.dumps(spec,sort_keys=True)
            if control_key != self.control_key:
                gl.glActiveTexture(0x84C1)
                self.upload2(0x0DE1,0,0x8815,256,5,0,0x1907,0x1406,grade_controls(control_key).ctypes.data)
                self.control_key = control_key
            lut = spec.get('lut',{})
            strength = lut.get('strength',0.)
            if strength:
                cube = load_cube(lut['path'], lut['sha256'])[1]
                if self.cube_key != lut['sha256']:
                    size=len(cube.table); gl.glActiveTexture(0x84C2)
                    self.upload3(0x806F,0,0x8815,size,size,size,0,0x1907,0x1406,cube.table.ctypes.data)
                    self.cube_key = lut['sha256']
                gl.glUniform3f(uniforms('cubeLow'),*cube.lower); gl.glUniform3f(uniforms('cubeHigh'),*cube.upper)
            for unit, name in enumerate(('inputImage','controls','cubeMap')): gl.glUniform1i(uniforms(name),unit)
            gl.glUniform3i(uniforms('knotCounts'),*(len(spec.get('curves',{}).get(name,())) for name in CHANNELS))
            gl.glUniform1i(uniforms('adjustHue'),int(bool(spec.get('hsl'))))
            for name, value in [('sat',spec.get('saturation',0)),('vibrance',spec.get('vibrance',0)),('strength',strength)]:
                gl.glUniform1f(uniforms(name),value)
            gl.glViewport(0,0,width,height); gl.glDrawArrays(4,0,3)
            if readback:
                self.download(0,0,width,height,layout,0x1401,frame.ctypes.data)
            error = gl.glGetError()
            if error: raise RuntimeError(f'OpenGL 调色失败 (0x{error:04x})')
        finally:
            self.target.release()
            gl.glActiveTexture(0x84C0)


class _GL:
    def __init__(self):
        from PySide6.QtGui import QGuiApplication, QOpenGLContext, QOffscreenSurface, QSurfaceFormat
        from PySide6.QtOpenGL import QOpenGLVertexArrayObject
        self.app = QGuiApplication.instance() or QGuiApplication([])
        self.context = QOpenGLContext()
        fmt = QSurfaceFormat()
        fmt.setVersion(3,3)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
        self.context.setFormat(fmt)
        if not self.context.create():
            raise RuntimeError('无法建立 OpenGL 3.3 上下文')
        self.surface = QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        if not self.context.makeCurrent(self.surface):
            raise RuntimeError('无法绑定离屏 OpenGL 表面')
        self.gl = self.context.functions()
        self.vao = QOpenGLVertexArrayObject()
        if not self.vao.create():
            raise RuntimeError('无法建立顶点数组')
        self.vao.bind()
        self.programs = {}
        self.filter_targets = []
        self.filter_shape = None
        self.filter_input = None

    def program(self, plugin):
        from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram
        key = plugin.digest
        if key in self.programs:
            return self.programs[key]
        program = QOpenGLShaderProgram()
        vertex = '#version 330 core\nout vec2 isf_FragNormCoord;void main(){vec2 v=vec2((gl_VertexID<<1)&2,gl_VertexID&2);isf_FragNormCoord=v;gl_Position=vec4(v*2.-1.,0,1);}'
        fragment = ('#version 330 core\nin vec2 isf_FragNormCoord;out vec4 studioColor;\n#define gl_FragColor studioColor\n'
                    '#define IMG_NORM_PIXEL(img,xy) texture(img,xy)\n#define IMG_PIXEL(img,xy) texture(img,(xy)/RENDERSIZE)\n'
                    '#define IMG_THIS_PIXEL(img) texture(img,isf_FragNormCoord)\n#define IMG_THIS_NORM_PIXEL(img) texture(img,isf_FragNormCoord)\n'
                    '#define PASSINDEX 0\nuniform float TIME;uniform vec2 RENDERSIZE;\n'
                    f'uniform sampler2D {plugin.image_name};\n'+''.join(f'uniform float {name};\n' for name,*_ in plugin.inputs)+plugin.source)
        if not program.addShaderFromSourceCode(QOpenGLShader.Vertex,vertex) or not program.addShaderFromSourceCode(QOpenGLShader.Fragment,fragment) or not program.link():
            raise ValueError('GLSL 编译失败：'+program.log()[:1000])
        if len(self.programs)>=16:
            self.programs.pop(next(iter(self.programs)))
        self.programs[key] = program
        return program

    def render(self, frame, plugin, params, seconds):
        from PySide6.QtGui import QImage, QVector2D
        from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLTexture
        height, width, channels = frame.shape
        return self.chain(frame, [(plugin, params, seconds)])

    def chain(self, frame, filters, source=None):
        from PySide6.QtGui import QImage
        from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLTexture
        height, width, channels = frame.shape
        if (width, height) != self.filter_shape:
            self.filter_targets = [QOpenGLFramebufferObject(width, height) for _ in range(2)]
            self.filter_input = QOpenGLTexture(QOpenGLTexture.Target2D)
            self.filter_input.setSize(width, height)
            self.filter_input.setFormat(QOpenGLTexture.RGBA8_UNorm)
            self.filter_input.setMipLevels(1)
            self.filter_input.allocateStorage()
            self.filter_input.setMinMagFilters(QOpenGLTexture.Linear, QOpenGLTexture.Linear)
            self.filter_input.setWrapMode(QOpenGLTexture.ClampToEdge)
            self.filter_shape = (width, height)
        if source is None:
            image = QImage(frame.data,width,height,frame.strides[0],
                           QImage.Format_RGB888 if channels == 3 else QImage.Format_RGBA8888)
            image = image.convertToFormat(QImage.Format_RGBA8888).mirrored()
            self.filter_input.setData(QOpenGLTexture.RGBA, QOpenGLTexture.UInt8, image.constBits())
            source = self.filter_input.textureId()
        for i, (plugin, params, seconds) in enumerate(filters):
            target = self.filter_targets[i % 2]
            if not target.bind():
                raise RuntimeError('着色器帧缓冲不可用')
            try:
                self.gl.glActiveTexture(0x84C0)
                self.gl.glBindTexture(0x0DE1, source)
                self.gl.glTexParameteri(0x0DE1, 0x2801, 0x2601)
                self.gl.glTexParameteri(0x0DE1, 0x2800, 0x2601)
                self.gl.glTexParameteri(0x0DE1, 0x2802, 0x812F)
                self.gl.glTexParameteri(0x0DE1, 0x2803, 0x812F)
                program = self.program(plugin)
                if not program.bind():
                    raise RuntimeError('无法绑定着色器程序')
                self.gl.glUniform1i(program.uniformLocation(plugin.image_name),0)
                self.gl.glUniform2f(program.uniformLocation('RENDERSIZE'),width,height)
                self.gl.glUniform1f(program.uniformLocation('TIME'),float(seconds))
                for name, value in plugin.parameters(params).items():
                    self.gl.glUniform1f(program.uniformLocation(name),float(value))
                self.gl.glViewport(0,0,width,height)
                self.gl.glDrawArrays(4,0,3)
                source = target.texture()
            finally:
                target.release()
        image = target.toImage().convertToFormat(QImage.Format_RGBA8888)
        return np.frombuffer(image.constBits(),'u1').reshape(height,width,4)[...,:channels].copy()


def _worker(pipe):
    if sys.platform == 'win32':
        os.environ['QT_QPA_PLATFORM'] = 'windows'
    from multiprocessing.shared_memory import SharedMemory
    segment = grading = None
    try:
        renderer = _GL()
        pipe.send((True,None))
        while (request := pipe.recv()) is not None:
            try:
                if isinstance(request[0], str) and request[0] in {'grade', 'filter', 'chain'}:
                    operation, name, shape, *args = request
                    if segment is None or segment.name != name:
                        if segment is not None: segment.close()
                        segment = SharedMemory(name=name)
                    pixels = np.ndarray(shape, dtype='u1', buffer=segment.buf)
                    if operation == 'grade':
                        if grading is None: grading = _GradingGL(renderer)
                        grading.render(pixels, args[0])
                    elif operation == 'chain':
                        spec, filters = args
                        source = None
                        translucent = pixels.shape[2] == 4 and (
                            pixels[...,3].min() != 255 or any(plugin not in BUILTINS for plugin, _, _ in filters))
                        if spec:
                            if grading is None:
                                grading = _GradingGL(renderer)
                            if translucent:
                                grading.render(pixels, spec)
                            else:
                                grading.render(np.ascontiguousarray(pixels[::-1]), spec, readback=False)
                                source = grading.target.texture()
                        if translucent:
                            # Qt's straight-alpha conversion between passes is
                            # observable under translucent edges. Preserve it.
                            for plugin, params, seconds in filters:
                                pixels[:] = renderer.render(pixels, plugin, params, seconds)
                        else:
                            pixels[:] = renderer.chain(pixels, filters, source)
                    else:
                        pixels[:] = renderer.render(pixels, *args)
                    del pixels
                    pipe.send((True,None))
                else:
                    pipe.send((True,renderer.render(*request)))
            except Exception as exc:
                pipe.send((False,str(exc)[:1500]))
    except (EOFError,BrokenPipeError):
        pass
    except Exception as exc:
        try: pipe.send((False,str(exc)[:1500]))
        except OSError: pass
    finally:
        if segment is not None: segment.close()
        pipe.close()


class ShaderSession:
    """Keeps one context and compiled programs across frames. A lost worker never succeeds silently."""
    def __init__(self, timeout=6.):
        self.timeout = timeout
        self.process = self.pipe = self.segment = None

    def _receive(self):
        if not self.pipe.poll(self.timeout):
            self.close(force=True)
            raise TimeoutError('着色器超时，已停止渲染进程')
        try:
            success, result = self.pipe.recv()
        except (EOFError,OSError) as exc:
            self.close(force=True)
            raise RuntimeError('着色器渲染进程退出') from exc
        if not success:
            raise ValueError(result)
        return result

    def render(self, frame, plugin, params=None, seconds=0.):
        if frame.ndim!=3 or frame.dtype!=np.uint8 or frame.shape[2] not in (3,4) or not 0<frame.shape[0]*frame.shape[1]<=MAX_PIXELS:
            raise ValueError('着色器帧格式或尺寸无效')
        params = plugin.parameters(params)
        return self._shared_render('filter', frame, plugin, params, seconds)

    def chain(self, frame, spec, filters):
        if not 1 <= len(filters) <= 16:
            raise ValueError('无效的着色器数量')
        return self._shared_render('chain', frame, spec, filters)

    def grade(self, frame, spec):
        return self._shared_render('grade', frame, spec)

    def _shared_render(self, operation, frame, *args):
        from multiprocessing.shared_memory import SharedMemory
        if frame.ndim!=3 or frame.shape[2] not in (3,4) or frame.dtype!=np.uint8 or not 0<frame.shape[0]*frame.shape[1]<=MAX_PIXELS:
            raise ValueError('不支持的 GPU 调色帧格式或尺寸')
        self._start()
        if self.segment is None or self.segment.size < frame.nbytes:
            if self.segment is not None:
                self.segment.close(); self.segment.unlink()
            self.segment = SharedMemory(create=True,size=frame.nbytes)
        pixels = np.ndarray(frame.shape, dtype='u1', buffer=self.segment.buf)
        pixels[:] = frame
        try:
            self.pipe.send((operation, self.segment.name, frame.shape, *args))
            self._receive()
            return pixels.copy()
        except (EOFError, OSError):
            self.close(force=True)
            raise

    def _start(self):
        if self.process is None:
            ctx = mp.get_context('spawn')
            self.pipe, child = ctx.Pipe()
            self.process = ctx.Process(target=_worker,args=(child,),daemon=True)
            self.process.start()
            child.close()
            try:
                self._receive()
            except Exception:
                self.close(force=True)
                raise

    def close(self, force=False):
        if self.process is not None:
            if self.process.is_alive() and not force:
                try:
                    self.pipe.send(None)
                except (BrokenPipeError,OSError):
                    pass
                self.process.join(.3)
            if self.process.is_alive():
                self.process.kill()
            self.process.join(1)
            self.pipe.close()
            self.pipe = self.process = None
        if self.segment is not None:
            self.segment.close(); self.segment.unlink(); self.segment = None

    def __enter__(self):
        return self

    def __exit__(self,*unused):
        self.close()


def plugin_settings():
    from PySide6.QtCore import QSettings
    from ..runtime_paths import user_data_root
    return QSettings(str(user_data_root() / 'studio-plugin-directories.ini'), QSettings.IniFormat)


def search_roots():
    """Directories explicitly enabled in this Studio installation, never supplied by a project."""
    values = plugin_settings().value('directories', [], type=list)
    return tuple(Path(str(value)).resolve() for value in values)


def shader_record(plugin, params=None, path=None):
    return dict(id=plugin.id, sha256=plugin.digest, params=plugin.parameters(params), path=str(path or ''))


def resolve_record(record):
    from .openfx_host import STANDARD
    if record.get('path'):
        path = Path(record['path']).resolve(strict=True)
        if not any(path.is_relative_to(root) for root in (*search_roots(), STANDARD.resolve())):
            raise ValueError('着色器不在已授权目录中，请在插件中心添加目录')
        plugin = load_shader(path)
    else:
        plugin = next((item for item in BUILTINS if item.id == record['id']), None)
    if not plugin or plugin.id != record['id'] or plugin.digest != record.get('sha256'):
        raise ValueError('着色器缺失或已修改，请重新挂载')
    return plugin
