"""A small Direct3D 11 device for ``effect_shaders`` plans (2026-12-09; GPU process only).

Direct3D rather than the OpenGL 3.3 of ``plugins/shader_plugins``: it is part of Windows, it works in
virtual machines whose graphics card is shared (Hyper-V offers those no OpenGL above 1.1, measured on
the development machine), and without a usable card Windows brings its own fast software renderer
(WARP). Plain COM calls through ctypes: no extra package to install or to bundle.
"""
from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_byte, c_char_p, c_float, c_int, c_long, c_size_t, c_uint, c_void_p, c_wchar

from .effect_shaders import VERTEX, fragment

RGBA8, RGBA32F, BGRA8, R8, R32F = 28, 2, 87, 61, 41
PIXEL_BYTES = {RGBA8: 4, BGRA8: 4, RGBA32F: 16, R8: 1, R32F: 4}


class _TextureDesc(ctypes.Structure):
    _fields_ = [(n, c_uint) for n in ('width', 'height', 'mips', 'array', 'format', 'samples', 'quality', 'usage',
                                      'bind', 'cpu', 'misc')]


class _BufferDesc(ctypes.Structure):
    _fields_ = [(n, c_uint) for n in ('bytes', 'usage', 'bind', 'cpu', 'misc', 'stride')]


class _Sampler(ctypes.Structure):
    _fields_ = [('filter', c_uint), ('u', c_uint), ('v', c_uint), ('w', c_uint), ('bias', c_float), ('anisotropy', c_uint),
                ('comparison', c_uint), ('border', c_float * 4), ('low', c_float), ('high', c_float)]


class _Viewport(ctypes.Structure):
    _fields_ = [(n, c_float) for n in ('x', 'y', 'width', 'height', 'near', 'far')]


class _Mapped(ctypes.Structure):
    _fields_ = [('data', c_void_p), ('row', c_uint), ('depth', c_uint)]


class _AdapterDesc(ctypes.Structure):
    _fields_ = [('name', c_wchar * 128), ('vendor', c_uint), ('device', c_uint), ('subsystem', c_uint), ('revision', c_uint),
                ('video', c_size_t), ('system', c_size_t), ('shared', c_size_t), ('luid', c_uint * 2), ('flags', c_uint)]


def _call(thing, index, *arguments, types=None, result=c_long):
    """Method ``index`` of a COM object's table."""
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
    kinds = types or [type(a) if isinstance(a, ctypes._SimpleCData) else c_void_p for a in arguments]
    answer = ctypes.WINFUNCTYPE(result, c_void_p, *kinds)(table[index])(thing, *arguments)
    if result is c_long and answer < 0:
        raise OSError(f'Direct3D call {index} failed: {answer & 0xffffffff:#010x}')
    return answer


def _release(thing):
    if thing:
        _call(thing, 2, result=c_uint)


def _compile(source, target):
    compiler = ctypes.WinDLL('d3dcompiler_47.dll')
    compiler.D3DCompile.argtypes = [c_char_p, c_size_t, c_char_p, c_void_p, c_void_p, c_char_p, c_char_p, c_uint, c_uint,
                                    c_void_p, c_void_p]
    compiler.D3DCompile.restype = c_long
    text, code, errors = source.encode(), c_void_p(), c_void_p()
    status = compiler.D3DCompile(text, len(text), None, None, None, b'main', target, 0, 0, byref(code), byref(errors))

    def content(blob):
        place, length = _call(blob, 3, result=c_void_p), _call(blob, 4, result=c_size_t)
        data = ctypes.string_at(place, length)
        _release(blob)
        return data
    message = content(errors).decode('utf8', 'replace') if errors else ''
    if status < 0:
        raise RuntimeError(message or f'shader compiler {status & 0xffffffff:#010x}')
    return content(code)


def _adapters():
    """The machine's real graphics cards, the one with the most memory of its own first."""
    factory = c_void_p()
    identity = (c_byte * 16).from_buffer_copy(bytes.fromhex('78ae0a776ff2ba4da829253c83d1b387'))      # IDXGIFactory1
    if ctypes.WinDLL('dxgi.dll').CreateDXGIFactory1(byref(identity), byref(factory)) < 0:
        return []
    found, index = [], 0
    while index < 16:
        adapter = c_void_p()
        try:
            _call(factory, 12, c_uint(index), byref(adapter))
        except OSError:
            break
        index += 1
        about = _AdapterDesc()
        _call(adapter, 10, byref(about))
        if about.flags & 2:                                           # Windows' own software adapter
            _release(adapter)
        else:
            found.append((about.video, about.name, adapter))
    _release(factory)
    return sorted(found, key=lambda row: -row[0])


class Device:
    def __init__(self, software=False):
        create = ctypes.WinDLL('d3d11.dll').D3D11CreateDevice
        create.argtypes = [c_void_p, c_uint, c_void_p, c_uint, c_void_p, c_uint, c_uint, c_void_p, c_void_p, c_void_p]
        create.restype = c_long
        self.device, self.context = c_void_p(), c_void_p()
        levels = (c_uint * 1)(0xb000)                                 # feature level 11.0
        self.name = ''
        choices = [] if software else _adapters()
        for _memory, name, adapter in choices:
            if not self.name and create(adapter, 0, None, 0, levels, 1, 7, byref(self.device), None, byref(self.context)) >= 0:
                self.name = name
            _release(adapter)
        if not self.name:
            if create(None, 5, None, 0, levels, 1, 7, byref(self.device), None, byref(self.context)) < 0:
                raise RuntimeError('Direct3D 11 is not available')
            self.name = 'WARP'
        self.programs, self.free, self.staging = {}, {}, {}
        vertex, code = c_void_p(), _compile(VERTEX, b'vs_4_0')
        _call(self.device, 12, code, c_size_t(len(code)), None, byref(vertex), types=[c_char_p, c_size_t, c_void_p, c_void_p])
        self._set(11, vertex, None, c_uint(0))
        self._set(24, c_uint(4))                                      # triangles
        sampler = c_void_p()
        _call(self.device, 23, byref(_Sampler(0x15, 3, 3, 3, 0., 1, 1, (c_float * 4)(), 0., 3e38)), byref(sampler))
        self._set(10, c_uint(0), c_uint(1), byref(sampler))
        self.numbers = c_void_p()
        _call(self.device, 3, byref(_BufferDesc(112, 0, 4, 0, 0, 0)), None, byref(self.numbers))
        self._set(16, c_uint(0), c_uint(1), byref(self.numbers))

    def _set(self, index, *arguments):
        _call(self.context, index, *arguments, result=None)

    def _program(self, name):
        shader = self.programs.get(name)
        if shader is None:
            code, shader = _compile(fragment(name), b'ps_5_0'), c_void_p()
            _call(self.device, 15, code, c_size_t(len(code)), None, byref(shader), types=[c_char_p, c_size_t, c_void_p, c_void_p])
            self.programs[name] = shader
        return shader

    def _texture(self, width, height, kind):
        """(texture, shader view, target view) of this shape, reused between pictures."""
        waiting = self.free.setdefault((width, height, kind), [])
        if waiting:
            return waiting.pop()
        texture, view, target = c_void_p(), c_void_p(), c_void_p()
        _call(self.device, 5, byref(_TextureDesc(width, height, 1, 1, kind, 1, 0, 0, 0x28, 0, 0)), None, byref(texture))
        _call(self.device, 7, texture, None, byref(view))
        _call(self.device, 9, texture, None, byref(target))
        return texture, view, target

    def _give_back(self, used):
        for shape, item in used:
            self.free.setdefault(shape, []).append(item)
        if sum(len(items) for items in self.free.values()) > 96:      # the window was resized a few times
            for items in self.free.values():
                for item in items:
                    for part in reversed(item):
                        _release(part)
            self.free.clear()

    def _upload(self, address, width, height, kind):
        item = self._texture(width, height, kind)
        self._set(48, item[0], c_uint(0), None, c_void_p(address), c_uint(width * PIXEL_BYTES[kind]), c_uint(0))
        return item

    def _read(self, address, texture, width, height):
        staging = self.staging.get((width, height))
        if staging is None:
            for old in self.staging.values():
                _release(old)
            staging = c_void_p()
            _call(self.device, 5, byref(_TextureDesc(width, height, 1, 1, BGRA8, 1, 0, 3, 0, 0x20000, 0)), None, byref(staging))
            self.staging = {(width, height): staging}
        self._set(47, staging, texture)
        mapped = _Mapped()
        _call(self.context, 14, staging, c_uint(0), c_uint(1), c_uint(0), byref(mapped))
        try:
            packed = width * 4
            if mapped.row == packed:
                ctypes.memmove(address, mapped.data, packed * height)
            else:
                for row in range(height):
                    ctypes.memmove(address + row * packed, mapped.data + row * mapped.row, packed)
        finally:
            self._set(15, staging, c_uint(0))

    def execute(self, address, size, passes, tables, final):
        """Draw ``passes`` on the picture at ``address`` and write the result back there."""
        used, slots = [], {}
        nothing = (c_void_p * 4)()
        try:
            slots['in'] = self._upload(address, *size, BGRA8)
            used.append(((*size, BGRA8), slots['in']))
            for name, (offset, height, width, channels, letter) in tables.items():
                kind = {('f', 1): R32F, ('f', 4): RGBA32F, ('u', 1): R8, ('u', 4): RGBA8, ('b', 4): BGRA8}[letter, channels]
                slots[name] = self._upload(address + offset, width, height, kind)
                used.append(((width, height, kind), slots[name]))
            for program, numbers, src, aux, aux2, base, (width, height), real, blend, out in passes:
                kind = RGBA32F if real else BGRA8
                target = self._texture(width, height, kind)
                used.append(((width, height, kind), target))
                values = (c_float * 28)(*numbers, *([0.] * (24 - len(numbers))), width, height, blend, 0.)
                self._set(48, self.numbers, c_uint(0), None, byref(values), c_uint(0), c_uint(0))
                self._set(8, c_uint(0), c_uint(4), byref(nothing))     # nothing is read and written at once
                self._set(33, c_uint(1), byref(target[2]), None)
                self._set(8, c_uint(0), c_uint(4), byref((c_void_p * 4)(
                    *(slots[slot][1] if slot else None for slot in (src, aux, aux2, base)))))
                self._set(44, c_uint(1), byref(_Viewport(0., 0., width, height, 0., 1.)))
                self._set(9, self._program(program), None, c_uint(0))
                self._set(13, c_uint(3), c_uint(0))
                slots[out] = target
            self._read(address, slots[final[0]][0], *final[1])
        finally:
            self._give_back(used)
