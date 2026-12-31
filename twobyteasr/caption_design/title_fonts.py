"""Whole-line title font selection from verified, application-owned faces."""
import base64
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import tempfile
import zlib

from ..runtime_paths import detect_install_root, get_runtime_paths

BUNDLED = {
    'Zhuque Fangsong': ('ZhuqueFangsong-Regular.woff2', 'woff2'),
    'ZCOOL XiaoWei': ('ZCOOLXiaoWei-Regular.woff2', 'woff2'),
    'Ma Shan Zheng': ('MaShanZheng-Regular.woff2', 'woff2'),
    'Zhi Mang Xing': ('ZhiMangXing-Regular.woff2', 'woff2'),
    'Orbitron': ('Orbitron-Variable.ttf', 'truetype'),
    'Oxanium': ('Oxanium-Variable.ttf', 'truetype'),
}
WENKAI = 'LXGW WenKai'
OPTIONAL = 'LXGWWenKai-Regular.ttf'
KEYS = dict(zhuque='Zhuque Fangsong', wenkai=WENKAI, xiaowei='ZCOOL XiaoWei',
            mashan='Ma Shan Zheng', zhimang='Zhi Mang Xing', orbitron='Orbitron',
            oxanium='Oxanium')
WENKAI_SHA = '2d73eea94ad808999d90c0000c239a84a33b09d4bc6ab6c5b8bbf1eda8a7fc8b'
WENKAI_URL = 'https://github.com/lxgw/LxgwWenKai/releases/download/v1.530/' + OPTIONAL
SIZE = 25_928_940


@lru_cache(maxsize=1)
def manifest():
    path = detect_install_root()/'assets/fonts/TitleFonts-SOURCE.json'
    return json.loads(path.read_bytes())


def wenkai_path():
    return get_runtime_paths().cache_root/'title-fonts'/WENKAI_SHA/OPTIONAL


@lru_cache(maxsize=2)
def _valid(path, modified, changed):
    return hashlib.sha256(path.read_bytes()).hexdigest() == WENKAI_SHA


def wenkai_installed():
    path = wenkai_path()
    try:
        info = path.stat()
        return info.st_size == SIZE and _valid(path, info.st_mtime_ns, info.st_ctime_ns)
    except OSError:
        return False


def install_wenkai(cancel_check=None):
    """Only call on explicit user request, in a worker. Never fetch at render time."""
    import requests
    from ..storage.storage_service import register_cache, safe_path
    path = wenkai_path()
    if not safe_path(path, [get_runtime_paths().cache_root]):
        raise ValueError('字体缓存路径不可用')
    if wenkai_installed():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    temp = None
    try:
        with requests.get(WENKAI_URL, stream=True, timeout=(6, 15), auth=lambda request: request) as r:   # no login from .netrc
            r.raise_for_status()
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                for block in r.iter_content(chunk_size=131072):
                    if cancel_check and cancel_check():
                        raise InterruptedError('已取消下载字体')
                    if out.tell() + len(block) > SIZE:
                        raise ValueError('字体文件超过预期大小')
                    digest.update(block)
                    out.write(block)
        if digest.hexdigest() != WENKAI_SHA:
            raise ValueError('霞鹜文楷下载不完整或校验失败')
        if cancel_check and cancel_check():
            raise InterruptedError('已取消下载字体')
        temp.replace(path)
        if not register_cache(path, 'download', producer='title-fonts'):
            path.unlink(missing_ok=True)
            raise OSError('字体缓存登记失败')
    finally:
        if temp:
            temp.unlink(missing_ok=True)
    return path


def wenkai_asset():
    """One job-local source shared by all cues. Never persist a machine-specific URL."""
    data = wenkai_path().read_bytes()
    if hashlib.sha256(data).hexdigest() != WENKAI_SHA:
        raise ValueError('字体缓存校验失败')
    return dict(family=WENKAI, weight=400, style='normal', sha256=WENKAI_SHA,
                source='data:font/ttf;base64,'+base64.b64encode(data).decode('ascii'))


@lru_cache(maxsize=18)
def coverage_for(family):
    """Bit vectors were derived from the exact released Unicode cmap by fontTools."""
    from .web_theme_fonts import FONT_FILES
    filename = OPTIONAL if family == WENKAI else FONT_FILES[family][0]
    bits = zlib.decompress(base64.b64decode(manifest()[filename]['coverage']))
    return frozenset(i*8 + b for i, byte in enumerate(bits) if byte
                     for b in range(8) if byte & (1 << b))


def families_for(key):
    from .precision_paint import FACES
    from .web_theme_fonts import FONT_FILES
    name = KEYS.get(key, FACES.get(key, key))
    if name not in FONT_FILES and name != WENKAI:
        raise ValueError('未知标题字体')
    if name in ('Zhuque Fangsong', 'ZCOOL XiaoWei', 'Source Han Serif SC', WENKAI):
        order = ('ZCOOL XiaoWei', WENKAI, 'Source Han Serif SC')
    elif name in ('Ma Shan Zheng', 'Zhi Mang Xing'):
        order = ('Ma Shan Zheng', 'Zhi Mang Xing', WENKAI, 'Source Han Serif SC')
    elif name == 'Source Han Sans SC Heavy':
        order = ('Source Han Sans SC',)
    else:
        order = ('Smiley Sans', 'Source Han Sans SC Heavy', 'Source Han Sans SC')
    return tuple(face for face in dict.fromkeys((name, *order))
                 if face != WENKAI or wenkai_installed())


def family_for(key, text):
    from .web_theme_marks import split_marked
    plain = split_marked(str(text or ''))[0]
    needed = {ord(c) for c in plain if not c.isspace()}
    for family in families_for(key):
        if needed.issubset(coverage_for(family)):
            return family
    raise ValueError('没有能完整显示整句的标题字体，请检查生僻字或特殊符号')


def resolve_theme(theme, text):
    """Preserve the saved design. Resolve again when the actual cue changes."""
    appearance = theme.get('appearance') or {}
    current = str(appearance.get('fontFamily', '')).split(',')[0].strip().strip('"\'')
    if current not in KEYS.values():
        return theme
    chosen = family_for(current, text)
    if chosen == current:
        return theme
    return dict(theme, appearance=dict(appearance, fontFamily=chosen))
