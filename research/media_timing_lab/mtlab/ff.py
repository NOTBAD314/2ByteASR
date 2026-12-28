"""Finding and running FFmpeg, FFprobe and mpv. No shell, no window, and every failure says why."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import subprocess

HIDDEN = {'creationflags': 0x08000000} if os.name == 'nt' else {}


class ToolError(RuntimeError):
    """A media tool failed. The command and the end of its messages are kept."""

    def __init__(self, command, code, text):
        self.command, self.code, self.text = command, code, text
        super().__init__(f'{Path(str(command[0])).name} exited with {code}: {text.strip()[-600:]}')


@lru_cache(maxsize=None)
def tool(name: str) -> str:
    """``MTLAB_FFMPEG``/``MTLAB_FFPROBE``/``MTLAB_MPV`` if set, otherwise whatever is on PATH."""
    chosen = os.environ.get(f'MTLAB_{name.upper()}')
    if not chosen and name == 'ffprobe' and os.environ.get('MTLAB_FFMPEG'):
        beside = Path(os.environ['MTLAB_FFMPEG']).with_name('ffprobe' + ('.exe' if os.name == 'nt' else ''))
        chosen = str(beside) if beside.exists() else None
    found = chosen or shutil.which(name)
    if not found:
        raise FileNotFoundError(f'找不到 {name}；請放進 PATH，或設定環境變數 MTLAB_{name.upper()}')
    return found


def run(command, *, data: bytes | None = None, timeout: float = 300) -> bytes:
    done = subprocess.run([str(c) for c in command], input=data, stdin=None if data is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, **HIDDEN)
    if done.returncode:
        raise ToolError(command, done.returncode, done.stderr.decode('utf8', 'replace'))
    return done.stdout


def ffmpeg(*args, data=None, timeout=300) -> bytes:
    return run([tool('ffmpeg'), '-hide_banner', '-nostdin' if data is None else '-hide_banner', '-v', 'error', '-y',
                *args], data=data, timeout=timeout)


@lru_cache(maxsize=None)
def version(name: str = 'ffmpeg') -> str:
    flag = '--version' if name == 'mpv' else '-version'
    return run([tool(name), flag]).decode('utf8', 'replace').splitlines()[0]


def major() -> int:
    """FFmpeg's main version; a build from the development branch has no number and counts as new."""
    found = re.search(r'version n?(\d+)\.', version('ffmpeg'))
    return int(found[1]) if found else 99


def graph_file(path) -> list:
    """The option that reads a filter graph from a file; its old name is gone in the versions the product ships."""
    return ['-/filter_complex' if major() >= 7 else '-filter_complex_script', path]


@lru_cache(maxsize=None)
def usable_encoder(name: str) -> str:
    """Empty when the encoder really works here, otherwise the reason. Being listed is not enough."""
    kind = 'a' if name in ('aac', 'libopus', 'libmp3lame', 'flac', 'libfdk_aac', 'aac_mf') or name.startswith('pcm') else 'v'
    source = ('sine=d=0.2' if kind == 'a' else 'testsrc2=s=320x180:r=30:d=0.2')
    try:
        ffmpeg('-f', 'lavfi', '-i', source, *(() if kind == 'a' else ('-pix_fmt', 'yuv420p')),
               f'-c:{kind}', name, '-f', 'null', '-', timeout=60)
        return ''
    except ToolError as error:
        lines = [line.split('] ', 1)[-1] for line in error.text.splitlines() if line.strip()]
        return (lines or ['沒有訊息'])[0][:200]              # the first complaint is the cause, the rest follow from it
    except (OSError, subprocess.TimeoutExpired) as error:
        return str(error)[:200]
