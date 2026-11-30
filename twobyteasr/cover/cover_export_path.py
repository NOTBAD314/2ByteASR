"""Default names for the Windows shell save dialog."""
from pathlib import Path
import re

from ..i18n import tr


_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_IMAGE_SUFFIX = re.compile(r'(?:\.(?:png|jpe?g))+\Z', re.IGNORECASE)
_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])\Z', re.IGNORECASE)


def _units(value: str) -> int:
    return len(value.encode('utf-16-le', errors='surrogatepass')) // 2


def _stem(value: str) -> str:
    cleaned = _INVALID.sub('_', value).rstrip(' .')
    return _IMAGE_SUFFIX.sub('', cleaned).rstrip(' .')


def suggested_export_path(directory: str, project_name: str, source_name: str = '', *, suffix='.png') -> Path:
    # Native dialogs and other Windows programs still encounter MAX_PATH.
    # Leave room for the separator, terminator and a complete file name.
    folder = Path(directory)
    if 258 - _units(str(folder)) < 16:
        folder = Path.home() / 'Pictures'
    limit = max(1, min(255, 258 - _units(str(folder))) - _units(suffix))
    stem = _stem(project_name) or _stem(source_name) or '我的封面'
    characters = []
    for char in stem:
        width = _units(char)
        if width > limit:
            break
        characters.append(char)
        limit -= width
    stem = ''.join(characters).rstrip(' .') or '_'
    if _DEVICE.fullmatch(stem.partition('.')[0].rstrip(' ')):
        stem = '_' + (stem if limit else stem[1:])
    return folder / (stem + suffix)


def checked_export_path(directory: str, name: str, suffix: str) -> Path:
    folder = Path(directory)
    if not folder.is_absolute():
        raise ValueError(tr('请输入完整的保存位置，或选择一个文件夹。'))
    if not name.strip() or _INVALID.search(name) or name.endswith((' ', '.')):
        raise ValueError(tr('请输入有效的文件名。'))
    if _DEVICE.fullmatch(name.partition('.')[0].rstrip(' ')):
        raise ValueError(tr('这个文件名由 Windows 保留，请换一个。'))
    allowed = ('.png',) if suffix == '.png' else ('.jpg', '.jpeg')
    if not name.lower().endswith(allowed):
        name += suffix
    target = folder / name
    if _units(name) > 255 or _units(str(target)) >= 260:
        raise ValueError(tr('文件路径太长，请缩短文件名或选择较近的文件夹。'))
    return target
