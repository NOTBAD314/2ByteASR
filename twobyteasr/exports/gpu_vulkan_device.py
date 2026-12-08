"""Which Vulkan device the GPU effect route may use.

The shader route decodes and filters on a Vulkan device and hands the frames to
CUDA and NVENC, so that device has to be the NVIDIA card. Vulkan numbers devices
in the system's own order: on a computer that also has integrated graphics,
number 0 can be the other adapter, and inside some virtual machines the NVIDIA
driver offers no Vulkan device at all. FFmpeg can only be told a number or a
name, so the listing it prints is read once per program run.

A computer whose display adapters are all NVIDIA keeps number 0 without the
half-second listing.
"""
import os
import re
import subprocess
import threading
from pathlib import Path

_LOCK = threading.Lock()
_PROBED = {}     # FFmpeg identity -> (index or None, device names)
_ROW = re.compile(r'^\s*(?:\[[^\]]*\]\s*)*(\d+): (.+?) \([^()]*\) \(0x[0-9a-fA-F]+\)\s*$')
_NVIDIA = ('nvidia', 'geforce', 'quadro', 'tesla', 'titan')


def parse_listing(text):
    """Device names by index from FFmpeg's verbose "GPU listing"."""
    names, listing = [], False
    for line in str(text).splitlines():
        if 'GPU listing' in line:
            names, listing = [], True
            continue
        row = _ROW.match(line) if listing else None
        if row and int(row[1]) == len(names):
            names.append(row[2].strip())
        elif listing and names:
            listing = False
    return names


def is_nvidia(name):
    lowered = str(name).lower()
    return any(word in lowered for word in _NVIDIA)


def nvidia_index(names):
    return next((index for index, name in enumerate(names) if is_nvidia(name)), None)


def _identity(ffmpeg):
    binary = Path(ffmpeg).resolve()
    try:
        return str(binary), binary.stat().st_mtime_ns
    except OSError:
        return str(binary), 0


def only_nvidia_adapters():
    """True when Windows lists display adapters and every one of them is NVIDIA."""
    if os.name != 'nt':
        return False
    import ctypes
    from ctypes import wintypes

    class DisplayDevice(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('DeviceName', wintypes.WCHAR*32), ('DeviceString', wintypes.WCHAR*128),
                    ('StateFlags', wintypes.DWORD), ('DeviceID', wintypes.WCHAR*128), ('DeviceKey', wintypes.WCHAR*128)]
    names = set()
    try:
        for number in range(64):
            device = DisplayDevice()
            device.cb = ctypes.sizeof(DisplayDevice)
            if not ctypes.windll.user32.EnumDisplayDevicesW(None, number, ctypes.byref(device), 0):
                break
            names.add(device.DeviceString)
    except (OSError, AttributeError):
        return False
    return bool(names) and all(is_nvidia(name) for name in names)


def listed_devices(ffmpeg, *, timeout=6):
    from ..system.processes import run_hidden_subprocess
    try:
        result = run_hidden_subprocess(
            [str(Path(ffmpeg).resolve()), '-hide_banner', '-loglevel', 'verbose', '-init_hw_device', 'vulkan=probe:0',
             '-f', 'lavfi', '-i', 'nullsrc=s=16x16:d=0.04', '-frames:v', '1', '-f', 'null', '-'],
            purpose='Vulkan device listing for GPU effects', capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return []
    text = b'\n'.join(part for part in (result.stderr, result.stdout) if part)
    return parse_listing(text.decode('utf-8', 'replace'))


def probe(ffmpeg):
    """Read the listing (once per FFmpeg binary) and return the NVIDIA device's number, or None."""
    key = _identity(ffmpeg)
    with _LOCK:
        if key not in _PROBED:
            names = listed_devices(ffmpeg)
            _PROBED[key] = (nvidia_index(names), names)
            from .export_run_log import note_export
            note_export('vulkan_devices', dict(names=names, selected=_PROBED[key][0]))
        return _PROBED[key][0]


def vulkan_index(ffmpeg):
    """Number for ``-init_hw_device vulkan=fx:N``; None when the NVIDIA card has no Vulkan device."""
    key = _identity(ffmpeg)
    with _LOCK:
        if key in _PROBED:
            return _PROBED[key][0]
    if only_nvidia_adapters():
        return 0
    return probe(ffmpeg)


def relearn(ffmpeg, used_index):
    """After a failed start: True when the listing names another device worth one retry."""
    key = _identity(ffmpeg)
    with _LOCK:
        known = key in _PROBED
    if known:
        return False
    found = probe(ffmpeg)
    return found is not None and found != used_index


def failure_notice(error):
    """Plain words for the export page when the GPU effect route started and failed."""
    first = next((line.strip() for line in str(error).splitlines() if line.strip()), '')
    first = re.sub(r'^(?:\[[^\]]*\]\s*)+', '', first)[:160]
    return '显卡特效路线没有启动成功，已改用 CPU 逐帧合成，速度会慢很多。' + (f'原因：{first}' if first else '')


def missing_reason(ffmpeg):
    """Plain words for the export page when the listing has no NVIDIA device; '' otherwise."""
    with _LOCK:
        state = _PROBED.get(_identity(ffmpeg))
    if not state or state[0] is not None:
        return ''
    if not state[1]:
        return '这台电脑没有可用的 Vulkan 设备，关键帧、蒙版和调色改用 CPU 逐帧合成，速度会慢很多。'
    return ('这台电脑的 NVIDIA 显卡没有提供 Vulkan 设备（虚拟机里常见），'
            '关键帧、蒙版和调色改用 CPU 逐帧合成，速度会慢很多。')
