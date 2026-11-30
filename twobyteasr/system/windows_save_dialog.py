"""Open the native Windows Explorer-style save dialog from a worker."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
from pathlib import Path


class _OpenFileName(C.Structure):
    _fields_ = [
        ('lStructSize', W.DWORD), ('hwndOwner', W.HWND), ('hInstance', W.HINSTANCE),
        ('lpstrFilter', W.LPCWSTR), ('lpstrCustomFilter', W.LPWSTR), ('nMaxCustFilter', W.DWORD),
        ('nFilterIndex', W.DWORD), ('lpstrFile', W.LPWSTR), ('nMaxFile', W.DWORD),
        ('lpstrFileTitle', W.LPWSTR), ('nMaxFileTitle', W.DWORD), ('lpstrInitialDir', W.LPCWSTR),
        ('lpstrTitle', W.LPCWSTR), ('Flags', W.DWORD), ('nFileOffset', W.WORD),
        ('nFileExtension', W.WORD), ('lpstrDefExt', W.LPCWSTR), ('lCustData', W.LPARAM),
        ('lpfnHook', C.c_void_p), ('lpTemplateName', W.LPCWSTR), ('pvReserved', C.c_void_p),
        ('dwReserved', W.DWORD), ('FlagsEx', W.DWORD),
    ]


_OVERWRITE_PROMPT = 0x00000002
_HIDE_READ_ONLY = 0x00000004
_NO_CHANGE_DIRECTORY = 0x00000008
_PATH_MUST_EXIST = 0x00000800
_EXPLORER = 0x00080000


def can_restore_focus(*owners: int) -> bool:
    """Leave the user's focus alone if they switched to a different window."""
    user = C.WinDLL('user32')
    user.GetForegroundWindow.argtypes = ()
    user.GetForegroundWindow.restype = W.HWND
    foreground = user.GetForegroundWindow()
    return not foreground or foreground in owners


def save_file(owner: int, target: Path, title: str, label: str, pattern: str) -> str | None:
    """Return the selected file, or None when the native dialog is dismissed."""
    common = C.WinDLL('comdlg32')
    common.GetSaveFileNameW.argtypes = (C.POINTER(_OpenFileName),)
    common.GetSaveFileNameW.restype = W.BOOL
    common.CommDlgExtendedError.argtypes = ()
    common.CommDlgExtendedError.restype = W.DWORD

    filename = C.create_unicode_buffer(str(target), 32768)
    filters = C.create_unicode_buffer(f'{label}\0{pattern}\0\0')
    options = _OpenFileName()
    options.lStructSize = C.sizeof(options)
    options.hwndOwner = owner
    options.lpstrFilter = C.cast(filters, W.LPCWSTR)
    options.nFilterIndex = 1
    options.lpstrFile = C.cast(filename, W.LPWSTR)
    options.nMaxFile = len(filename)
    options.lpstrInitialDir = str(target.parent)
    options.lpstrTitle = title
    options.lpstrDefExt = target.suffix[1:]
    options.Flags = _EXPLORER | _PATH_MUST_EXIST | _OVERWRITE_PROMPT | _NO_CHANGE_DIRECTORY | _HIDE_READ_ONLY

    ole = C.WinDLL('ole32')
    ole.CoInitializeEx.argtypes = (C.c_void_p, W.DWORD)
    ole.CoInitializeEx.restype = C.c_long
    ole.CoUninitialize.argtypes = ()
    ole.CoUninitialize.restype = None
    result = ole.CoInitializeEx(None, 2)
    if result < 0:
        raise OSError(f'CoInitializeEx (0x{result & 0xffffffff:08x})')
    try:
        if common.GetSaveFileNameW(C.byref(options)):
            return filename.value
        error = common.CommDlgExtendedError()
        if error:
            raise OSError(f'GetSaveFileNameW (0x{error:04x})')
        return None
    finally:
        ole.CoUninitialize()
