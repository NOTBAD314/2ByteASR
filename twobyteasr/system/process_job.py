"""Windows request-owned process trees, including descendants after root exit."""
import ctypes
from contextlib import ExitStack
import threading
import time
from ctypes import wintypes


_APP_JOB = None
_APP_JOB_LOCK = threading.Lock()


def end_with_this_program(process):
    """The child goes when this program goes, also when it is killed. For children nobody else owns."""
    global _APP_JOB
    with _APP_JOB_LOCK:
        if _APP_JOB is None:
            _APP_JOB = _kill_on_close_job()
        api, handle = _APP_JOB
    if handle:
        api.AssignProcessToJobObject(handle, wintypes.HANDLE(int(process._handle)))


def _kill_on_close_job():
    """One job object held open for as long as the program runs; Windows ends its members when it is closed."""
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    api.CreateJobObjectW.restype = wintypes.HANDLE
    api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = api.CreateJobObjectW(None, None)
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; LimitFlags is the third field (after two 8-byte times).
    size = 144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112
    limits = ctypes.create_string_buffer(size)
    wintypes.DWORD.from_buffer(limits, 16).value = 0x2000      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if handle and not api.SetInformationJobObject(handle, 9, limits, size):
        api.CloseHandle(handle)
        handle = None
    return api, handle


class RequestProcessJob:
    """Attach while suspended, then resume; never capture another request's PID."""
    def __init__(self, process, memory_mb=None):
        """``memory_mb``: what the whole tree may use together; past it an allocation fails."""
        self.handle=None
        self._closing = threading.Lock()
        self.api=ctypes.WinDLL('kernel32',use_last_error=True)
        api=self.api
        api.CreateJobObjectW.argtypes=[ctypes.c_void_p,wintypes.LPCWSTR]
        api.CreateJobObjectW.restype=wintypes.HANDLE
        api.SetInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
        api.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE]
        api.TerminateJobObject.argtypes=[wintypes.HANDLE,wintypes.UINT]
        api.QueryInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD,ctypes.c_void_p]
        api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenProcess.restype = wintypes.HANDLE
        api.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        api.WaitForSingleObject.restype = wintypes.DWORD
        api.CloseHandle.argtypes=[wintypes.HANDLE]
        class Basic(ctypes.Structure):
            _fields_=[('process_time',ctypes.c_longlong),('job_time',ctypes.c_longlong),
                ('flags',wintypes.DWORD),('minimum',ctypes.c_size_t),('maximum',ctypes.c_size_t),
                ('active_limit',wintypes.DWORD),('affinity',ctypes.c_size_t),
                ('priority',wintypes.DWORD),('scheduling',wintypes.DWORD)]
        class Extended(ctypes.Structure):
            _fields_=[('basic',Basic),('io',ctypes.c_ulonglong*6),('process_memory',ctypes.c_size_t),
                ('job_memory',ctypes.c_size_t),('peak_process_memory',ctypes.c_size_t),('peak_job_memory',ctypes.c_size_t)]
        self.handle=api.CreateJobObjectW(None,None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info=Extended();info.basic.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if memory_mb:
                info.basic.flags|=0x200  # JOB_OBJECT_LIMIT_JOB_MEMORY
                info.job_memory=int(memory_mb)<<20
            if not api.SetInformationJobObject(self.handle,9,ctypes.byref(info),ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not api.AssignProcessToJobObject(self.handle,wintypes.HANDLE(int(process._handle))):
                raise ctypes.WinError(ctypes.get_last_error())
            resume=ctypes.WinDLL('ntdll').NtResumeProcess
            resume.argtypes=[wintypes.HANDLE];resume.restype=ctypes.c_long
            if resume(wintypes.HANDLE(int(process._handle))) < 0:
                raise OSError('Unable to resume the owned CLI process')
        except BaseException:
            api.CloseHandle(self.handle);self.handle=None
            raise

    def _member_handles(self, stack, until):
        """Pin only current members of this Job, with query and wait rights."""
        capacity = 16
        while True:
            # JOBOBJECT_BASIC_PROCESS_ID_LIST: two DWORDs, then ULONG_PTR[].
            buf = ctypes.create_string_buffer(8 + capacity * ctypes.sizeof(ctypes.c_size_t))
            if self.api.QueryInformationJobObject(self.handle, 3, buf, len(buf), None):
                break
            error = ctypes.get_last_error()
            if error != 234 or capacity >= 65536 or time.monotonic() >= until:  # ERROR_MORE_DATA
                raise ctypes.WinError(error)
            capacity *= 2
        count = wintypes.DWORD.from_buffer(buf, 4).value
        handles = []
        for pid in (ctypes.c_size_t * count).from_buffer(buf, 8):
            handle = self.api.OpenProcess(0x100000 | 0x1000, False, pid)
            if not handle:
                error = ctypes.get_last_error()
                if error == 87:  # ERROR_INVALID_PARAMETER: process has already gone
                    continue
                raise ctypes.WinError(error)
            stack.callback(self.api.CloseHandle, handle)
            member = wintypes.BOOL()
            if not self.api.IsProcessInJob(handle, self.handle, ctypes.byref(member)):
                raise ctypes.WinError(ctypes.get_last_error())
            if member.value:  # a PID may have been recycled before OpenProcess
                handles.append(handle)
        return handles

    def close(self,timeout=3):
        until = time.monotonic() + timeout
        if not self._closing.acquire(timeout=max(0, timeout)):
            raise TimeoutError('Job cleanup already in progress')
        try:
            if not self.handle:
                return
            with ExitStack() as stack:
                try:
                    handles = self._member_handles(stack, until)
                finally:
                    # Terminate by the original Job only, even if enumeration failed.
                    if not self.api.TerminateJobObject(self.handle, 0):
                        raise ctypes.WinError(ctypes.get_last_error())
                # ActiveProcesses can reach zero before the process objects
                # signal. Use the same deadline for all waits and accounting.
                for handle in handles:
                    remaining = max(0, int((until - time.monotonic()) * 1000))
                    result = self.api.WaitForSingleObject(handle, remaining)
                    if result == 258:
                        raise TimeoutError('Owned process has not exited')
                    if result:
                        raise ctypes.WinError(ctypes.get_last_error())
                self._wait_empty(until)
        finally:
            self._closing.release()

    def _wait_empty(self, until):
        class Accounting(ctypes.Structure):
            _fields_=[('times',ctypes.c_longlong*4),('page_faults',wintypes.DWORD),
                ('total',wintypes.DWORD),('active',wintypes.DWORD),('terminated',wintypes.DWORD)]
        while True:
            info=Accounting()
            if not self.api.QueryInformationJobObject(self.handle,1,ctypes.byref(info),ctypes.sizeof(info),None):
                raise ctypes.WinError(ctypes.get_last_error())
            if not info.active:
                self.api.CloseHandle(self.handle);self.handle=None
                return
            if time.monotonic()>=until:
                raise TimeoutError('CLI descendants have not finished; keep request resources')
            time.sleep(.01)

    def __del__(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
