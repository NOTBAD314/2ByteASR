"""Read OpenType identity without Qt, locale guesses or an optional dependency."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import struct


@dataclass(frozen=True)
class FontMetadata:
    file: str
    index: int
    family: str
    style: str
    full_name: str
    postscript: str
    weight: int
    aliases: tuple[str, ...]
    units_per_em: int = 1000
    win_ascent: int = 1000
    win_descent: int = 0


@lru_cache(maxsize=1024)
def read_faces(filename: str) -> tuple[FontMetadata, ...]:
    data = Path(filename).read_bytes()
    u16 = lambda at: struct.unpack_from('>H', data, at)[0]
    u32 = lambda at: struct.unpack_from('>I', data, at)[0]
    offsets = [u32(12 + i * 4) for i in range(u32(8))] if data[:4] == b'ttcf' else [0]
    faces = []
    for index, offset in enumerate(offsets):
        tables = {}
        for i in range(u16(offset + 4)):
            at = offset + 12 + i * 16
            tables[data[at:at + 4]] = u32(at + 8)
        names = {}; aliases = set()
        start = tables[b'name']; strings = start + u16(start + 4)
        for i in range(u16(start + 2)):
            platform, encoding, language, kind, length, pos = struct.unpack_from('>6H', data, start + 6 + i * 12)
            if kind not in (1, 2, 4, 6, 16, 17):
                continue
            try:
                text = data[strings + pos:strings + pos + length].decode('utf-16-be' if platform in (0, 3) else 'mac_roman')
            except UnicodeError:
                continue
            if kind in (1, 4, 6, 16): aliases.add(text)
            if kind not in names or language == 0x409: names[kind] = text
        faces.append(FontMetadata(str(Path(filename).resolve()), index,
            names.get(16, names.get(1, '')), names.get(17, names.get(2, '')),
            names.get(4, names.get(1, '')), names.get(6, ''),
            u16(tables[b'OS/2'] + 4) if b'OS/2' in tables else 400, tuple(sorted(aliases)),
            u16(tables[b'head'] + 18),
            u16(tables[b'OS/2'] + 74) if b'OS/2' in tables else u16(tables[b'hhea'] + 4),
            u16(tables[b'OS/2'] + 76) if b'OS/2' in tables else -struct.unpack_from('>h', data, tables[b'hhea'] + 6)[0]))
    return tuple(faces)


@lru_cache(maxsize=1)
def local_faces() -> tuple[FontMetadata, ...]:
    """Bundled bytes first; installed files supply their localized aliases too."""
    import os
    paths = list((Path(__file__).resolve().parents[1] / 'assets/fonts').glob('*.otf'))
    paths += list((Path(__file__).resolve().parents[1] / 'assets/fonts').glob('*.ttf'))
    if os.name == 'nt':
        import winreg
        key_path = r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, key_path) as key:
                    for i in range(winreg.QueryInfoKey(key)[1]):
                        value = Path(str(winreg.EnumValue(key, i)[1]))
                        if not value.is_absolute(): value = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' / value
                        paths.append(value)
            except OSError:
                pass
    found = []
    for path in dict.fromkeys(paths):
        try: found.extend(read_faces(str(path)))
        except (OSError, KeyError, struct.error, ValueError): pass
    return tuple(found)


@lru_cache(maxsize=512)
def resolve_local_face(family: str, weight: int = 0, style: str = '', bold: bool = False,
                       filename: str = '', index: int = 0) -> tuple[FontMetadata, str]:
    faces = local_faces()
    if filename:
        try:
            explicit = read_faces(filename)[index]
            return explicit, ''
        except (OSError, IndexError, KeyError, struct.error):
            pass
    candidates = [face for face in faces if family.casefold() in {name.casefold() for name in face.aliases}]
    reason = ''
    if candidates:
        # A legacy full face name already unambiguously identifies Heavy.
        # bold=False means no synthetic bold, not a request for Medium/400.
        requested = weight or (candidates[0].weight if len({f.weight for f in candidates}) == 1 else (700 if bold else 400))
        exact = [face for face in candidates if not style or face.style.casefold() == style.casefold()]
        chosen = min(exact or candidates, key=lambda face: abs(face.weight - requested))
        if (style and not exact) or (weight and chosen.weight != weight):
            reason = f'缺失字体字面：{family} / {style or requested}；临时使用 {chosen.full_name} ({chosen.weight})'
        return chosen, reason
    chosen = next(face for face in faces if face.family == 'Source Han Sans SC' and face.weight == 500)
    return chosen, f'缺失字体：{family}；临时使用 {chosen.full_name}，原始选择保留'


def restore_legacy_heavy_identity(style):
    """Only fill absent identity when a real full face alias proves Heavy/900.

    An explicit weight/style/file or a generic family is never migrated. This
    does not infer a face from the word Heavy, and never persists a fallback.
    """
    if style.font_weight or style.font_style_name or style.font_file:
        return
    family = style.font_family.casefold()
    matches = [f for f in local_faces() if family in {a.casefold() for a in f.aliases}
               and family != f.family.casefold()]
    if matches and {(f.style, f.weight) for f in matches} == {('Heavy', 900)}:
        style.font_style_name = 'Heavy'
        style.font_weight = 900
