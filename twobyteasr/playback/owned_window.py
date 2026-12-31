"""Private Windows child of the preview canvas, created in the player process."""
import ctypes as c
from ctypes import wintypes as w
import os
import struct

V, I = c.c_void_p, c.c_int
L = c.c_ssize_t


def function(api, name, result, *args):
    f = getattr(api, name)
    f.argtypes = args
    f.restype = result
    return f


class PreviewChild:
    def __init__(self, parent):
        user = c.WinDLL('user32', use_last_error=True)
        gdi = c.WinDLL('gdi32', use_last_error=True)
        self.user = user
        self.parent = parent
        self.front = None
        self.msg = w.MSG()
        self.get = function(user, 'GetDC', V, V)
        self.release = function(user, 'ReleaseDC', I, V, V)
        self.copy = function(gdi, 'StretchDIBits', I, V, *([I]*8), V, V, I, w.DWORD)
        self.rect = function(user, 'GetClientRect', I, V, c.POINTER(w.RECT))
        self.show = function(user, 'ShowWindow', I, V, I)
        self.place = function(user, 'SetWindowPos', I, V, V, I, I, I, I, w.UINT)
        self.peek = function(user, 'PeekMessageW', I, V, V, I, I, I)
        self.dispatch = function(user, 'DispatchMessageW', L, V)
        self.validate = function(user, 'ValidateRect', I, V, V)
        self.call = function(user, 'CallWindowProcW', L, V, V, w.UINT, w.WPARAM, w.LPARAM)
        self.destroy = function(user, 'DestroyWindow', I, V)
        self.subclass = function(user, 'SetWindowLongPtrW', V, V, I, V)
        owner = w.DWORD()
        function(user, 'GetWindowThreadProcessId', w.DWORD, V, V)(parent, c.byref(owner))
        if not parent or owner.value != os.getppid():
            raise RuntimeError('preview canvas owner changed')
        function(user, 'SetThreadDpiAwarenessContext', V, V)(-4)
        create = function(user, 'CreateWindowExW', V, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                          I, I, I, I, V, V, V, V)
        self.hwnd = create(0x08000000, 'STATIC', '', 0x4c000000, 0,0,1,1,parent,None,None,None)
        if not self.hwnd:
            raise c.WinError(c.get_last_error())
        self.callback = c.WINFUNCTYPE(L, V, w.UINT, w.WPARAM, w.LPARAM)(self.proc)
        self.old = self.subclass(self.hwnd, -4, self.callback)
        if not self.old:
            raise c.WinError(c.get_last_error())
        self.size = (0,0)
        self.count = 0

    def proc(self, hwnd, msg, a, b):
        if msg == 0x84:   # WM_NCHITTEST
            return -1
        if msg == 20:     # WM_ERASEBKGND
            return 1
        if msg == 15 and self.front:
            self.paint()
            self.validate(hwnd, None)
            return 0
        return self.call(self.old, hwnd, msg, a, b)

    def pump(self):
        while self.peek(c.byref(self.msg),None,0,0,1):
            self.dispatch(c.byref(self.msg))
        r = w.RECT()
        if not self.rect(self.parent, c.byref(r)):
            raise RuntimeError('preview canvas closed')
        size = max(1,r.right), max(1,r.bottom)
        if self.size != size:
            self.size = size
            self.place(self.hwnd,None,0,0,*size,0x14)
        return size

    def paint(self):
        ptr, w0, h0, header = self.front
        dc = self.get(self.hwnd)
        if not dc:
            return False
        try:
            return self.copy(dc,0,0,*self.size,0,0,w0,h0,ptr,header,0,0xcc0020) > 0
        finally:
            self.release(self.hwnd,dc)

    def publish(self, ptr, width, height):
        header = struct.pack('<IiiHHIIiiII',40,width,-height,1,32,0,0,0,0,0,0)
        self.front = ptr, width, height, header
        if not self.count:
            self.show(self.hwnd, 4)
        if self.paint():
            self.count += 1

    def close(self):
        self.subclass(self.hwnd, -4, self.old)
        self.destroy(self.hwnd)
