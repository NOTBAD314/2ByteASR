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
from contextlib import contextmanager
import ctypes as C
import glob
from pathlib import Path
import sys
import threading

CU_CTX_SCHED_BLOCKING_SYNC = 4      # the flags FFmpeg's CUDA device asks of the primary context
CU_STREAM_NON_BLOCKING = 1
CU_EVENT_DISABLE_TIMING = 2


class CudaUnavailable(RuntimeError):
    pass


class Driver:
    """A context of device 0: the retained primary one (``shared``), or one of its own (``own``)."""
    _shared = None
    _lock = threading.Lock()
    _late = []          # contexts of their own that a thread or something of FFmpeg still used when they were closed

    @classmethod
    def shared(cls):
        with cls._lock:
            if cls._shared is None:
                cls._shared = cls()
            return cls._shared

    @classmethod
    def own(cls):
        """A new context, not current on any thread; ``close`` ends it. The driver lets one thread at a time into a context, also
        for NVDEC and NVENC, so lanes that share one keep the encoder from ever being busy all the time."""
        with cls._lock:
            late, cls._late = cls._late, []
        for driver in late:
            driver.close()
        return cls(own=True)

    def __init__(self, own=False):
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
        self.modules = {}
        self.barrier = None
        self.context = C.c_void_p()
        self.owned = own
        self.devices = []       # FFmpeg's names for a context of its own (``watch``)
        self.users = 0          # threads inside ``current``
        if own:
            self.check(self.cu.cuCtxCreate_v2(C.byref(self.context), CU_CTX_SCHED_BLOCKING_SYNC, self.device), 'cuCtxCreate')
            self.pop()          # it is current on the thread that made it
            return
        flags, active = C.c_uint(), C.c_int()
        self.check(self.cu.cuDevicePrimaryCtxGetState(self.device, C.byref(flags), C.byref(active)), 'state')
        if active.value and flags.value != CU_CTX_SCHED_BLOCKING_SYNC:
            raise CudaUnavailable('another component holds the CUDA context with other flags')
        if not active.value:
            self.check(self.cu.cuDevicePrimaryCtxSetFlags_v2(self.device, CU_CTX_SCHED_BLOCKING_SYNC), 'flags')
        self.check(self.cu.cuDevicePrimaryCtxRetain(C.byref(self.context), self.device), 'retain')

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

    @contextmanager
    def current(self):
        with self._lock:
            self.users += 1
        try:
            self.push()
            try:
                yield self
            finally:
                self.pop()
        finally:
            with self._lock:
                self.users -= 1

    def watch(self, codec_context):
        """Keep a count of everything FFmpeg has in this context: a decoder, its pictures and an encoder all hold the device of
        ``codec_context``. One that is let go after the context has ended takes the whole program with it."""
        if self.owned:
            memory, avutil = _Memory(), _libav('avutil')
            avutil.av_buffer_ref.restype, avutil.av_buffer_ref.argtypes = C.c_void_p, [C.c_void_p]
            address = _codec_address(memory, codec_context)
            found = memory.fields(address, 2048, 'AVHWDeviceContext')
            reference = avutil.av_buffer_ref(memory.pointer(address + found[0])) if found else None
            if not reference:
                raise CudaUnavailable('hw_device_ctx field not identified')
            self.devices.append(reference)

    def close(self):
        """End a context of its own. One that is still used, by a reader stuck in a slow file or by a picture nobody let go, stays
        until the next ``own``, and says so by returning False."""
        if not self.owned or not self.context:
            return True
        avutil = _libav('avutil') if self.devices else None
        while self.devices and avutil.av_buffer_get_ref_count(C.c_void_p(self.devices[-1])) == 1:
            avutil.av_buffer_unref(C.byref(C.c_void_p(self.devices.pop())))
        with self._lock:
            if self.users or self.devices:
                self._late.append(self)
                return False
        context, self.context = self.context, None
        self.modules, self.barrier = {}, None
        self.check(self.cu.cuCtxDestroy_v2(context), 'cuCtxDestroy')
        return True

    def functions(self, ptx, names):
        """Load the PTX once per context (the driver JIT-compiles it for this card)."""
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
        library = self.quick if data.nbytes < 256*1024 else self.cu     # a whole painted picture must not hold the GIL
        self.check(library.cuMemcpyHtoD_v2(C.c_uint64(pointer), data.ctypes.data_as(C.c_void_p),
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

    def fence(self, stream):
        """``stream`` waits, on the card, for everything the default stream has been given so far.

        FFmpeg copies each NVDEC picture on the default stream and returns before the copy is done; a
        non-blocking stream does not wait for that by itself. The calling thread does not wait. A later
        ``fence`` from another lane only moves the event forward, so one event serves them all."""
        if self.barrier is None:
            with self._lock:
                if self.barrier is None:
                    event = C.c_void_p()
                    self.check(self.cu.cuEventCreate(C.byref(event), CU_EVENT_DISABLE_TIMING), 'cuEventCreate')
                    self.barrier = event
        self.check(self.quick.cuEventRecord(self.barrier, None), 'cuEventRecord')
        self.check(self.quick.cuStreamWaitEvent(stream, self.barrier, 0), 'cuStreamWaitEvent')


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


def take_back(capsules):
    """FFmpeg renames a capsule it accepts. One still called ``dltensor`` was refused, and nobody else will return it."""
    valid, pointer = C.pythonapi.PyCapsule_IsValid, C.pythonapi.PyCapsule_GetPointer
    valid.argtypes, valid.restype = [C.py_object, C.c_char_p], C.c_int
    pointer.argtypes, pointer.restype = [C.py_object, C.c_char_p], C.c_void_p
    for capsule in capsules:
        if valid(capsule, b'dltensor'):
            _returned(C.cast(pointer(capsule, b'dltensor'), C.POINTER(_DLManagedTensor)))


def lend_picture(pointer, width, height, pitch, on_return, cuda_context):
    """The NV12 picture at ``pointer`` as a frame NVENC reads in place; ``on_return`` runs once, also when FFmpeg refuses it."""
    import av
    sheets = []
    try:
        sheets.append(device_capsule(pointer, height, width, pitch, on_return))
        sheets.append(device_capsule(pointer + pitch * height, height // 2, width, pitch))
        return av.VideoFrame.from_dlpack(tuple(sheets), format='nv12', width=width, height=height, cuda_context=cuda_context)
    except BaseException:
        take_back(sheets)
        raise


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


def _codec_address(memory, context):
    """The AVCodecContext of a PyAV codec context."""
    avcodec = _libav('avcodec')
    avcodec.avcodec_get_class.restype = C.c_void_p
    address = _cython_pointer(memory, context)
    if not address or memory.pointer(address) != avcodec.avcodec_get_class():
        raise CudaUnavailable('PyAV codec context layout not recognised')
    return address


def share_frames_context(decoder_context, encoder_context, frame, *, own=False):
    """Give ``encoder_context`` (not yet opened) a reference to ``frame``'s hw_frames_ctx, or to the decoder's: NVENC opens its session in
    the CUDA context that one names, and a frame from DLPack can only name the primary one."""
    memory = _Memory()
    avutil = _libav('avutil')
    avutil.av_buffer_ref.restype = C.c_void_p
    avutil.av_buffer_ref.argtypes = [C.c_void_p]
    decoder, encoder = _codec_address(memory, decoder_context), _codec_address(memory, encoder_context)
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
    reference = avutil.av_buffer_ref(memory.pointer(decoder + offset if own else frame_address + frame_refs[0]))
    if not reference:
        raise CudaUnavailable('av_buffer_ref failed')
    C.c_uint64.from_address(encoder + offset).value = reference
