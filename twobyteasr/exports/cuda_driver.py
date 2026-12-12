"""The small part of the NVIDIA driver API the CUDA effect export needs, through ctypes.

Nothing here installs anything: ``nvcuda.dll`` comes with the NVIDIA display
driver. Every failure raises ``CudaUnavailable``; the export then takes the CPU
route.

Two bridges to PyAV (FFmpeg) live here as well:

- ``device_capsule`` lends a device buffer to ``VideoFrame.from_dlpack`` and gets
  it back when FFmpeg frees the frame (the encoder keeps a few in flight).
- ``share_frames_context`` gives the NVENC encoder the hardware frames context
  of the frames it will receive. PyAV has no setter for
  ``AVCodecContext.hw_frames_ctx``; its offset is found in a decoder context
  that FFmpeg filled itself (the one field pointing at an ``AVHWFramesContext``),
  every read goes through ReadProcessMemory, and the encoder's field must still
  be empty before it is written once.
"""
import ctypes as C
import glob
from pathlib import Path
import sys
import threading

CU_CTX_SCHED_BLOCKING_SYNC = 4      # the flags FFmpeg's CUDA device asks of the primary context
CU_STREAM_NON_BLOCKING = 1


class CudaUnavailable(RuntimeError):
    pass


class Driver:
    """One retained primary context of device 0."""
    _shared = None
    _lock = threading.Lock()

    @classmethod
    def shared(cls):
        with cls._lock:
            if cls._shared is None:
                cls._shared = cls()
            return cls._shared

    def __init__(self):
        if sys.platform != 'win32':
            raise CudaUnavailable('the CUDA effect export is built for Windows')
        try:
            self.cu = C.WinDLL('nvcuda.dll')
        except OSError as error:
            raise CudaUnavailable(f'NVIDIA driver library missing: {error}') from None
        # Short calls that never wait keep the GIL: handing it back and forth between the export
        # threads costs more than the call.
        self.quick = C.PyDLL('nvcuda.dll')
        self.check(self.cu.cuInit(0), 'cuInit')
        self.device = C.c_int()
        self.check(self.cu.cuDeviceGet(C.byref(self.device), 0), 'cuDeviceGet')
        flags, active = C.c_uint(), C.c_int()
        self.check(self.cu.cuDevicePrimaryCtxGetState(self.device, C.byref(flags), C.byref(active)), 'state')
        if active.value and flags.value != CU_CTX_SCHED_BLOCKING_SYNC:
            raise CudaUnavailable('another component holds the CUDA context with other flags')
        if not active.value:
            self.check(self.cu.cuDevicePrimaryCtxSetFlags_v2(self.device, CU_CTX_SCHED_BLOCKING_SYNC), 'flags')
        self.context = C.c_void_p()
        self.check(self.cu.cuDevicePrimaryCtxRetain(C.byref(self.context), self.device), 'retain')
        self.modules = {}

    def check(self, result, what):
        if result:
            name = C.c_char_p()
            self.cu.cuGetErrorName(result, C.byref(name))
            raise CudaUnavailable(f'{what}: {name.value.decode() if name.value else result}')

    def push(self):
        self.check(self.cu.cuCtxPushCurrent_v2(self.context), 'cuCtxPushCurrent')

    def pop(self):
        popped = C.c_void_p()
        self.cu.cuCtxPopCurrent_v2(C.byref(popped))

    def functions(self, ptx, names):
        """Load the PTX once per process (the driver JIT-compiles it for this card)."""
        with self._lock:
            module = self.modules.get(ptx)
            if module is None:
                module = C.c_void_p()
                self.push()         # any thread may load it (the export's warm-up does)
                try:
                    self.check(self.cu.cuModuleLoadData(C.byref(module), C.c_char_p(ptx.encode('ascii') + b'\0')),
                               'cuModuleLoadData')
                finally:
                    self.pop()
                self.modules[ptx] = module
        result = {}
        for name in names:
            function = C.c_void_p()
            self.check(self.cu.cuModuleGetFunction(C.byref(function), module, name.encode()), name)
            result[name] = function
        return result

    def alloc(self, size):
        pointer = C.c_uint64()
        self.check(self.cu.cuMemAlloc_v2(C.byref(pointer), C.c_size_t(max(1, int(size)))), 'cuMemAlloc')
        return pointer.value

    def free(self, pointer):
        if pointer:
            self.cu.cuMemFree_v2(C.c_uint64(pointer))

    def upload(self, pointer, array):
        import numpy as np
        data = np.ascontiguousarray(array)
        self.check(self.quick.cuMemcpyHtoD_v2(C.c_uint64(pointer), data.ctypes.data_as(C.c_void_p),
                                           C.c_size_t(data.nbytes)), 'cuMemcpyHtoD')

    def download(self, pointer, array):
        self.check(self.cu.cuMemcpyDtoH_v2(array.ctypes.data_as(C.c_void_p), C.c_uint64(pointer),
                                           C.c_size_t(array.nbytes)), 'cuMemcpyDtoH')
        return array

    def stream(self):
        """A stream that does not wait for other streams (each export lane has one)."""
        handle = C.c_void_p()
        self.check(self.cu.cuStreamCreate(C.byref(handle), CU_STREAM_NON_BLOCKING), 'cuStreamCreate')
        return handle

    def destroy_stream(self, handle):
        if handle:
            self.cu.cuStreamDestroy_v2(handle)

    def launch(self, function, width, height, *args, block=(32, 8), stream=None):
        Launch(self, function, width, height, args, block=block, stream=stream).run()

    def synchronize(self, stream=None):
        self.check(self.cu.cuStreamSynchronize(stream), 'cuStreamSynchronize')


class Launch:
    """A kernel with its argument block built once: per frame ``set`` changes a few values, ``run`` queues it."""
    def __init__(self, driver, function, width, height, args, *, block=(32, 8), stream=None):
        self.driver, self.function, self.block, self.stream = driver, function, block, stream
        self.holders = [_holder(value) for value in args]
        self.params = (C.c_void_p * len(self.holders))(*[C.cast(C.pointer(h), C.c_void_p) for h in self.holders])
        self.grid = (-(-int(width) // block[0]), -(-int(height) // block[1]))

    def set(self, index, value):
        if isinstance(value, C.Structure):
            self.holders[index] = value
            self.params[index] = C.cast(C.pointer(value), C.c_void_p)
        else:
            self.holders[index].value = value.address if isinstance(value, Pointer) else int(value)

    def run(self):
        self.driver.check(self.driver.quick.cuLaunchKernel(
            self.function, self.grid[0], self.grid[1], 1, self.block[0], self.block[1], 1, 0, self.stream,
            self.params, None), 'cuLaunchKernel')


def _holder(value):
    if isinstance(value, (C._SimpleCData, C.Structure)):
        return value
    if isinstance(value, Pointer):
        return C.c_uint64(value.address)
    return C.c_int(int(value))


class Pointer:
    """A device address passed to a kernel as a 64-bit pointer (0 = NULL)."""
    __slots__ = ('address',)

    def __init__(self, address):
        self.address = int(address or 0)


class Buffers:
    """Device allocations of one export, all freed together."""
    def __init__(self, driver):
        self.driver = driver
        self.pointers = []

    def alloc(self, size):
        pointer = self.driver.alloc(size)
        self.pointers.append(pointer)
        return pointer

    def upload(self, array):
        pointer = self.alloc(array.nbytes)
        self.driver.upload(pointer, array)
        return pointer

    def release(self, pointer):
        if pointer in self.pointers:
            self.pointers.remove(pointer)
            self.driver.free(pointer)

    def close(self):
        for pointer in self.pointers:
            self.driver.free(pointer)
        self.pointers.clear()


# ------------------------------------------------------------------ DLPack producer
class _DLDevice(C.Structure):
    _fields_ = [('device_type', C.c_int32), ('device_id', C.c_int32)]


class _DLDataType(C.Structure):
    _fields_ = [('code', C.c_uint8), ('bits', C.c_uint8), ('lanes', C.c_uint16)]


class _DLTensor(C.Structure):
    _fields_ = [('data', C.c_void_p), ('device', _DLDevice), ('ndim', C.c_int32), ('dtype', _DLDataType),
                ('shape', C.POINTER(C.c_int64)), ('strides', C.POINTER(C.c_int64)), ('byte_offset', C.c_uint64)]


class _DLManagedTensor(C.Structure):
    pass


_DELETER = C.CFUNCTYPE(None, C.POINTER(_DLManagedTensor))
_DLManagedTensor._fields_ = [('dl_tensor', _DLTensor), ('manager_ctx', C.c_void_p), ('deleter', _DELETER)]
_KDLCUDA = 2
_lent = {}
_lent_lock = threading.Lock()


@_DELETER
def _returned(managed):
    with _lent_lock:
        item = _lent.pop(C.cast(managed, C.c_void_p).value, None)
    if item is not None and item[1] is not None:
        item[1]()


def device_capsule(pointer, rows, columns, pitch, on_return=None):
    """A uint8 (rows, columns) DLPack capsule over device memory; ``on_return`` runs when FFmpeg lets go."""
    C.pythonapi.PyCapsule_New.restype = C.py_object
    C.pythonapi.PyCapsule_New.argtypes = [C.c_void_p, C.c_char_p, C.c_void_p]
    shape = (C.c_int64 * 2)(rows, columns)
    strides = (C.c_int64 * 2)(pitch, 1)
    managed = _DLManagedTensor()
    managed.dl_tensor = _DLTensor(C.c_void_p(pointer), _DLDevice(_KDLCUDA, 0), 2, _DLDataType(1, 8, 1),
                                  shape, strides, 0)
    managed.deleter = _returned
    address = C.addressof(managed)
    with _lent_lock:
        _lent[address] = ((managed, shape, strides), on_return)
    return C.pythonapi.PyCapsule_New(C.c_void_p(address), b'dltensor', None)


def lent_count():
    with _lent_lock:
        return len(_lent)


# ------------------------------------------------------------------ PyAV hw_frames_ctx bridge
class _Memory:
    def __init__(self):
        kernel = C.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = C.c_void_p
        kernel.ReadProcessMemory.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_size_t, C.POINTER(C.c_size_t)]
        self.kernel = kernel
        self.process = kernel.GetCurrentProcess()

    def read(self, address, size=8):
        if not address or address < 0x10000 or address > 0x7FFFFFFFFFFF:
            return None
        buffer = C.create_string_buffer(size)
        got = C.c_size_t()
        if not self.kernel.ReadProcessMemory(self.process, C.c_void_p(address), buffer, size, C.byref(got)) \
                or got.value != size:
            return None
        return buffer.raw

    def pointer(self, address):
        raw = self.read(address)
        return None if raw is None else int.from_bytes(raw, 'little')

    def class_name(self, address):
        """AVClass* at ``address`` -> its class_name."""
        klass = self.pointer(address)
        name = self.pointer(klass) if klass else None
        raw = self.read(name, 24) if name else None
        return raw.split(b'\0')[0].decode('ascii', 'replace') if raw else None

    def buffer_class(self, ref):
        """AVBufferRef {AVBuffer *buffer; uint8_t *data; ...}: class of the object in data."""
        data = self.pointer(ref + 8) if ref else None
        return self.class_name(data) if data else None

    def fields(self, base, size, wanted):
        return [offset for offset in range(0, size, 8)
                if (ref := self.pointer(base + offset)) and self.buffer_class(ref) == wanted]


def _libav(prefix):
    import av
    folder = Path(av.__file__).resolve().parent.parent / 'av.libs'
    names = glob.glob(str(folder / f'{prefix}-*.dll'))
    if len(names) != 1:
        raise CudaUnavailable(f'PyAV {prefix} library not found')
    return C.CDLL(names[0])


def _cython_pointer(memory, obj):
    """The first cdef field (after PyObject_HEAD and the vtable pointer) of a PyAV object."""
    return memory.pointer(id(obj) + 24)


def share_frames_context(decoder_context, encoder_context, frame):
    """Give ``encoder_context`` (not yet opened) a reference to ``frame``'s hw_frames_ctx."""
    memory = _Memory()
    avcodec, avutil = _libav('avcodec'), _libav('avutil')
    avcodec.avcodec_get_class.restype = C.c_void_p
    avutil.av_buffer_ref.restype = C.c_void_p
    avutil.av_buffer_ref.argtypes = [C.c_void_p]
    codec_class = avcodec.avcodec_get_class()

    def codec(context):
        address = _cython_pointer(memory, context)
        if not address or memory.pointer(address) != codec_class:
            raise CudaUnavailable('PyAV codec context layout not recognised')
        return address
    decoder, encoder = codec(decoder_context), codec(encoder_context)
    # The scans read a little past each structure (their sizes are not public), where a
    # neighbouring object can hold the same kind of field: the structure's own comes first.
    found = memory.fields(decoder, 2048, 'AVHWFramesContext')
    if not found:
        raise CudaUnavailable('hw_frames_ctx field not identified')
    offset = found[0]
    frame_address = _cython_pointer(memory, frame)
    if not frame_address or memory.pointer(frame_address) != frame.planes[0].buffer_ptr:
        raise CudaUnavailable('PyAV frame layout not recognised')
    frame_refs = memory.fields(frame_address, 1024, 'AVHWFramesContext')
    if not frame_refs or frame_refs[0] >= 512:
        raise CudaUnavailable('frame hw_frames_ctx not identified')
    if memory.pointer(encoder + offset) != 0:
        raise CudaUnavailable('encoder hw_frames_ctx is not empty')
    reference = avutil.av_buffer_ref(memory.pointer(frame_address + frame_refs[0]))
    if not reference:
        raise CudaUnavailable('av_buffer_ref failed')
    C.c_uint64.from_address(encoder + offset).value = reference
