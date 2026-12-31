"""The Windows version for ``platform``, without starting a command prompt (2026-12-23).

``platform.platform()`` and ``platform.uname()`` run ``cmd /c ver`` (twice, one after the other) the first
time they are asked. The start of the program waited for both: 50-80 ms on a warm machine, more when
cmd.exe has to come from the disk. The registry holds the same three numbers.
"""
from __future__ import annotations

import platform
import sys

_KEY = r'SOFTWARE\Microsoft\Windows NT\CurrentVersion'


def registry_version() -> str:
    """``10.0.26100`` as ``ver`` prints it, or '' when the registry does not say."""
    if sys.platform != 'win32':
        return ''
    import winreg
    try:
        with winreg.OpenKeyEx(winreg.HKEY_LOCAL_MACHINE, _KEY) as key:
            major = winreg.QueryValueEx(key, 'CurrentMajorVersionNumber')[0]
            minor = winreg.QueryValueEx(key, 'CurrentMinorVersionNumber')[0]
            build = winreg.QueryValueEx(key, 'CurrentBuildNumber')[0]
        return f'{int(major)}.{int(minor)}.{int(build)}'
    except (OSError, TypeError, ValueError):
        return ''


def answer_platform_from_registry() -> bool:
    """From here on ``platform`` reads the registry instead of running ``ver``. False: left as it was."""
    if not hasattr(platform, '_syscmd_ver'):
        return False
    version = registry_version()
    if not version:
        return False

    def syscmd_ver(system='', release='', version_='', supported_platforms=('win32', 'win16', 'dos')):
        return ('Microsoft Windows', release, version) if sys.platform in supported_platforms else (system, release, version_)

    platform._syscmd_ver = syscmd_ver
    return True


__all__ = ['answer_platform_from_registry', 'registry_version']
