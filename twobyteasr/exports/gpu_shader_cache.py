"""Reuse compiled device programs. Encoders write only to private job directories."""
from hashlib import blake2s
import filecmp
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile

FILE = re.compile(r'program-[0-9a-f]{16}\Z')
LIMIT = 32 * 1024**2


def _directory(ffmpeg):
    from ..projects.studio_project import studio_data_root
    binary = Path(ffmpeg).resolve()
    key = blake2s(f'{binary}:{binary.stat().st_size}:{binary.stat().st_mtime_ns}'.encode(),digest_size=8).hexdigest()
    return studio_data_root()/'cache'/'gpu-shaders'/key


def private_prefix(ffmpeg, hook):
    # libplacebo appends its own device/program hash to this prefix.
    private = Path(hook).with_suffix('.spv')
    try:
        private.mkdir()
        cache = _directory(ffmpeg)
        if cache.is_dir():
            used = 0
            for file in sorted(cache.glob('program-*'),key=lambda f:f.stat().st_mtime_ns,reverse=True):
                if not FILE.fullmatch(file.name):
                    continue
                size = file.stat().st_size
                if size > 2*1024**2 or used+size > LIMIT:
                    continue
                shutil.copy2(file, private/file.name)
                used += size
        return private/'program-'
    except OSError:
        return None


def retain_programs(ffmpeg, folder):
    try:
        cache = _directory(ffmpeg)
        for private in Path(folder).glob('*.spv'):
            for source in private.glob('program-*'):
                dest = cache/source.name
                if not FILE.fullmatch(source.name) or not 0<source.stat().st_size<=2*1024**2:
                    continue
                if dest.is_file() and filecmp.cmp(source,dest,shallow=False):
                    continue
                cache.mkdir(parents=True,exist_ok=True)
                with NamedTemporaryFile(dir=cache,delete=False) as tmp:
                    staged=Path(tmp.name)
                try:
                    shutil.copyfile(source,staged)
                    os.replace(staged,dest)
                finally:
                    staged.unlink(missing_ok=True)
        if cache.is_dir():
            used=0
            for file in sorted(cache.glob('program-*'),key=lambda f:f.stat().st_mtime_ns,reverse=True):
                if FILE.fullmatch(file.name):
                    used+=file.stat().st_size
                    if used>LIMIT:
                        file.unlink(missing_ok=True)
    except OSError:
        pass  # Program caching is optional; validated video is already complete.
