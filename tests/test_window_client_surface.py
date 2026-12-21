"""Native resize requests must not diverge from the Qt-painted client."""
import ctypes
from ctypes import wintypes as W
from types import SimpleNamespace
import pytest
from twobyteasr.app import window_constraints as bounds


class WINDOWPOS(ctypes.Structure):
    _fields_ = [('hwnd',W.HWND),('after',W.HWND),('x',ctypes.c_int),('y',ctypes.c_int),
                ('cx',ctypes.c_int),('cy',ctypes.c_int),('flags',W.UINT)]


def widget(*, maximum=False, fullscreen=False, minimized=False):
    return SimpleNamespace(isMaximized=lambda:maximum,isFullScreen=lambda:fullscreen,isMinimized=lambda:minimized)


@pytest.mark.parametrize('message,expected', [(0x0085,0),(0x0086,1)])
def test_client_owned_frame_handles_native_activation_paint_without_geometry_changes(monkeypatch,message,expected):
    from twobyteasr.app import window_native_frame as frame
    w=widget();w._native_frame_active=True
    monkeypatch.setattr(bounds,'existing_native_handle',lambda *a,**k:123)
    assert frame.handle_message(w,message,0,0,hwnd=123)==expected
    w.isMinimized=lambda:True
    assert frame.handle_message(w,message,0,0,hwnd=123) is None


def test_normal_resize_keeps_requested_client_extent_without_qt_native_reexpansion():
    pos=WINDOWPOS(1,0,50,40,1680,1138,0)
    assert bounds.native_windowpos(widget(),ctypes.addressof(pos))
    assert (pos.x,pos.y,pos.cx,pos.cy)==(50,40,1680,1138)


@pytest.mark.parametrize('flags,x,minimized',[(1,0,False),(0,-32000,False),(0,0,True)])
def test_non_sizing_and_minimized_messages_remain_owned_by_qt(flags,x,minimized):
    pos=WINDOWPOS(1,0,x,0,100,100,flags)
    assert not bounds.native_windowpos(widget(maximum=True,minimized=minimized),ctypes.addressof(pos))


@pytest.mark.parametrize('fullscreen,height',[(False,3390),(True,3440)])
def test_maximum_and_fullscreen_use_distinct_physical_monitor_bounds(monkeypatch,fullscreen,height):
    class MONITORINFO(ctypes.Structure):
        _fields_=[('cbSize',W.DWORD),('rcMonitor',W.RECT),('rcWork',W.RECT),('dwFlags',W.DWORD)]
    def monitor(_rect,_flags): return 7
    def get_info(_monitor,pointer):
        value=ctypes.cast(pointer,ctypes.POINTER(MONITORINFO)).contents
        value.rcMonitor=W.RECT(-1440,-521,0,2919)
        value.rcWork=W.RECT(-1440,-521,0,2869)
        return 1
    monkeypatch.setattr(bounds,'_user32',lambda:SimpleNamespace(MONITORINFO=MONITORINFO,
        MonitorFromRect=monitor,GetMonitorInfoW=get_info))
    pos=WINDOWPOS(1,0,-1400,-500,1800,3600,0)
    assert bounds.native_windowpos(widget(maximum=not fullscreen,fullscreen=fullscreen),ctypes.addressof(pos))
    assert (pos.x,pos.y,pos.cx,pos.cy)==(-1440,-521,1440,height)
