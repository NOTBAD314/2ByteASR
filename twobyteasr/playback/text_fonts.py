"""Which font file a text layer means, and handing its bytes to the kernel (2026-12-11, motion workbench M2).

A document names a font by family and style; ``file``, ``index`` and ``sha256`` only help to find the same
one again. ``face(font)`` looks in this order: that file if it still holds the font, the fonts shipped with
the app, the store of imported fonts, then the installed ones (``font_metadata``, the list the subtitle
styles use). A font that is nowhere is drawn with Source Han Sans and ``note`` says so; the document keeps
the user's choice.

The kernel never looks at the system's fonts: it gets bytes registered under ``<sha256>:<face number>``, so
a font is the same font in the preview, in the export and in a cache key. Web fonts (WOFF, WOFF2) are
unpacked once by the kernel into ``<studio data>/text-fonts/<sha256 of the unpacked font>.ttf|otf``;
nothing is deleted from there, since projects refer to its files.

Safe on any thread. No Qt. The Studio asks for one thing more (``watch``): on its GUI thread a font that was
not read yet is not read there (the first look hashes the file, lists the shipped fonts and hands the bytes to
the kernel); ``require`` starts a worker instead and raises ``NotReady``, the layer shows nothing for that
moment, and the watcher is told when the words can be drawn.
"""
from __future__ import annotations

import os
import struct
import threading
import uuid
import weakref
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..caption_style import font_metadata

WEB = {b'wOFF', b'wOF2'}
SUFFIXES = ('.ttf', '.otf', '.ttc', '.otc', '.woff', '.woff2')
MAX_BYTES = 128 * 1024 * 1024
_ROOT = Path(__file__).resolve().parents[2]
_lock = threading.RLock()

# Tried, in this order, for characters neither the layer's font nor Source Han Sans has.
_SYSTEM_FALLBACK = (('segoeui.ttf', 'arial.ttf', 'malgun.ttf', 'LeelawUI.ttf', 'Nirmala.ttc', 'Nirmala.ttf', 'seguisym.ttf',
                     'seguiemj.ttf') if os.name == 'nt' else
                    ('Supplemental/Arial Unicode.ttf', 'AppleSDGothicNeo.ttc', 'Apple Symbols.ttf'))


@dataclass(frozen=True)
class Face:
    file: str
    index: int
    family: str                     # as shown to the user
    style: str
    weight: int
    key: str                        # what the kernel knows it by
    note: str = ''                  # a sentence for the card when this is not the font asked for


def _kernel(call):
    from . import content_layer
    return content_layer.module(call)


def _digest(path) -> str:
    from ..rendering.caption_asset_identity import file_digest
    return file_digest(path)


def _faces(path) -> tuple:
    try:
        return font_metadata.read_faces(str(path))
    except (OSError, KeyError, IndexError, ValueError, struct.error):
        return ()


def _made(meta, note='') -> Face:
    return Face(meta.file, meta.index, meta.display_family or meta.family, meta.style, meta.weight,
                f'{_digest(meta.file)}:{meta.index}', note)


def store() -> Path:
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'text-fonts'


# ---------------------------------------------------------------- web fonts

def unpacked(path) -> Path:
    """The ``.ttf`` / ``.otf`` / ``.ttc`` behind ``path``: itself, or a web font unpacked into the store.
    ``ValueError`` in plain words for a file that is no usable font."""
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('字体文件太大')
    with open(path, 'rb') as stream:
        head = stream.read(4)
    if head not in WEB:
        return path
    return _unpacked(str(path), path.stat().st_size, path.stat().st_mtime_ns)


@lru_cache(maxsize=256)
def _unpacked(path, _size, _changed) -> Path:
    import hashlib
    kernel = _kernel('font_to_sfnt')
    if kernel is None:
        raise ValueError('缺少动效内核，网页字体（WOFF）解不开')
    data = kernel.font_to_sfnt(Path(path).read_bytes())
    target = store() / (hashlib.sha256(data).hexdigest() + {b'OTTO': '.otf', b'ttcf': '.ttc'}.get(data[:4], '.ttf'))
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(uuid.uuid4().hex + '.tmp')
        try:
            temporary.write_bytes(data)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target


# ---------------------------------------------------------------- finding a font

@lru_cache(maxsize=1)
def bundled_faces() -> tuple:
    """Faces shipped with the app; a web font counts only when no unpacked file has the same face."""
    plain, web = [], []
    for path in sorted((_ROOT / 'assets/fonts').glob('*')):
        if path.suffix.lower() in SUFFIXES:
            (web if path.suffix.lower() in ('.woff', '.woff2') else plain).append(path)
    faces = [face for path in plain for face in _faces(path)]
    for path in web:
        try:
            unpacked_faces = _faces(unpacked(path))
        except (OSError, ValueError):
            continue
        faces += [face for face in unpacked_faces if not any(face.postscript == have.postscript for have in faces)]
    return tuple(faces)


def stored_faces() -> tuple:
    folder = store()
    try:
        return _listed_faces(str(folder), folder.stat().st_mtime_ns)
    except OSError:
        return ()


@lru_cache(maxsize=4)
def _listed_faces(folder, _changed) -> tuple:
    """The folder is listed once per change of it: the card asks for the faces on every refresh."""
    paths = sorted(path for path in Path(folder).glob('*') if path.suffix in ('.ttf', '.otf', '.ttc'))
    return tuple(face for path in paths for face in _faces(path))


def _named(faces, family, style):
    family, style = family.casefold(), style.casefold()
    found = [face for face in faces if family in {name.casefold() for name in (*face.aliases, face.display_family)}]
    if style:
        found = [face for face in found if style in (face.style.casefold(), face.display_style.casefold())] or found
    return min(found, key=lambda face: abs(face.weight - 400), default=None)


def face(font) -> Face:
    """The face a document's FONT means on this machine."""
    return _face(font['family'], font['style'], font['file'], font['index'], font['sha256'])


def _lacks(family, style, used):
    from ..i18n import tr
    return tr('{family} 没有 {style} 字重，先用它的 {used}', family=family, style=style, used=used)


@lru_cache(maxsize=512)
def _face(family, style, file, index, sha256) -> Face:
    if file:
        faces = _faces(file)
        if index < len(faces) and (_digest(file) == sha256 or family.casefold() in
                                   {name.casefold() for name in (*faces[index].aliases, faces[index].display_family)}):
            return _made(faces[index])
        kept = store() / Path(file).name                # a project from another computer, with the same imported font
        faces = _faces(kept) if kept.is_file() else ()
        if index < len(faces):
            return _made(faces[index])
    for faces in (bundled_faces(), stored_faces()):
        found = _named(faces, family, style)
        if found is not None:
            exact = not style or style.casefold() in (found.style.casefold(), found.display_style.casefold())
            return _made(found, '' if exact else _lacks(family, style, found.style))
    found, reason = font_metadata.resolve_local_face(family, style=style)
    return _made(found, reason)


def font_of(meta) -> dict:
    """The document's FONT for a face (a ``FontMetadata``). A font shipped with the app is named without its
    path, which differs from one installation to the next."""
    from ..timeline.content_text import clean_font
    shipped = Path(meta.file).is_relative_to(_ROOT / 'assets')
    return clean_font(dict(family=meta.display_family or meta.family, style=meta.style, file='' if shipped else meta.file,
                           index=meta.index, sha256='' if shipped else _digest(meta.file)))


def import_font(path) -> list[dict]:
    """FONTs for every face of a font file the user picked. The file is copied into the store, so the layer
    keeps its font when the download folder is emptied."""
    import shutil
    source = unpacked(path)
    if not _faces(source):
        raise ValueError('这个文件不是能用的字体')
    if source.parent != store():
        target = store() / (_digest(source) + {'.otf': '.otf', '.ttc': '.ttc', '.otc': '.ttc'}.get(source.suffix.lower(), '.ttf'))
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(uuid.uuid4().hex + '.tmp')
            shutil.copyfile(source, temporary)
            os.replace(temporary, target)
        source = target
    fonts = [font_of(meta) for meta in _faces(source)]
    kernel = _kernel('register_font')
    if kernel is not None:
        for font in fonts:
            registered_key(font)                        # a font the kernel cannot read says so here, not later
    return fonts


def forget() -> None:
    """Look everything up again (a font was installed or imported)."""
    _face.cache_clear()
    _fallback.cache_clear()
    bundled_faces.cache_clear()


# ---------------------------------------------------------------- characters the font lacks

def _usual(character) -> bool:
    """Characters Source Han Sans SC certainly has: no need to ask the files."""
    code = ord(character)
    return code < 0x180 or 0x2010 <= code <= 0x2027 or 0x3000 <= code <= 0x30ff or 0x4e00 <= code <= 0x9fa5 or 0xff01 <= code <= 0xff5e


@lru_cache(maxsize=256)
def _fallback(heavy, rare) -> tuple:
    """Faces tried in turn. Source Han Sans first, heavy beside a heavy font; then, for each rare character it
    lacks, the first usual system font that has it."""
    styles = ('Heavy', 'Medium') if heavy else ('Medium', 'Heavy')
    chain = [found for style in styles if (found := _named(bundled_faces(), 'Source Han Sans SC', style)) is not None]
    rest = [char for char in rare if not any(font_metadata.has_character(face.file, face.index, char) for face in chain)]
    folder = (Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' if os.name == 'nt' else Path('/System/Library/Fonts'))
    for name in _SYSTEM_FALLBACK if rest else ():
        faces = _faces(folder / name) if (folder / name).is_file() else ()
        if faces and any(font_metadata.has_character(faces[0].file, 0, char) for char in rest):
            chain.append(faces[0])
            rest = [char for char in rest if not font_metadata.has_character(faces[0].file, 0, char)]
    return tuple(_made(meta) for meta in chain)


def fallback(layer) -> tuple:
    doc = layer['doc']
    rare = ''.join(sorted({char for char in doc['text'] if not _usual(char) and not char.isspace()}))
    return _fallback(face(doc['style']['font']).weight >= 700, rare)


# ---------------------------------------------------------------- the kernel's side

def _registered(found: Face) -> str:
    """The face's key, its bytes handed to the kernel if they are not there yet."""
    kernel = _kernel('register_font')
    if kernel is not None and not kernel.font_registered(found.key):
        with _lock:
            if not kernel.font_registered(found.key):
                kernel.register_font(found.key, Path(found.file).read_bytes(), found.index)
    return found.key


def face_key(font) -> str:
    return face(font).key


def registered_key(font) -> str:
    return _registered(face(font))


def fallback_keys(layer) -> tuple:
    return tuple(found.key for found in fallback(layer))


def registered_fallback(layer) -> tuple:
    return tuple(_registered(found) for found in fallback(layer))


# ---------------------------------------------------------------- reading them away from the GUI thread

class NotReady(RuntimeError):
    """The fonts of a layer are being read on a worker; its picture comes a moment later."""
    quiet = True                    # content_layer: nothing went wrong, so nothing to log


_ready: set = set()                 # fonts read, hashed and handed to the kernel in this process
_reading: set = set()
_watcher = None                     # (GUI thread id, weak method called on the worker when fonts are ready)


def _name(font) -> tuple:
    return font['family'], font['style'], font['file'], font['index'], font['sha256']


def watch(told) -> None:
    """``told()`` (a bound method, kept weakly; called on a worker) when fonts asked for on this thread are
    ready. From now on this thread never reads a font that was not read before."""
    global _watcher
    _watcher = threading.get_ident(), weakref.WeakMethod(told)


def unwatch(told) -> None:
    global _watcher
    if _watcher is not None and _watcher[1]() in (None, told):
        _watcher = None


def _read(fonts) -> None:
    for font in fonts:
        try:
            registered_key(font)
            for heavy in (False, True):
                for found in _fallback(heavy, ''):
                    _registered(found)
        except Exception:           # said again, with its reason, by whoever draws with it
            pass
        with _lock:
            _ready.add(_name(font))
            _reading.discard(_name(font))


def prepare(fonts, done=None) -> bool:
    """Read ``fonts`` on a worker and call ``done()`` there; False (and nothing started) when all are ready."""
    with _lock:
        wanted = [font for font in fonts if _name(font) not in _ready]
        if not wanted:
            return False
        _reading.update(_name(font) for font in wanted)

    def work():
        _read(wanted)
        if done is not None:
            done()
    threading.Thread(target=work, daemon=True, name='text-fonts').start()
    return True


def read_ahead(effects) -> bool:
    """Read the fonts of a film's titles (every clip's ``effects``) on a worker before the first one is due. The first
    look at any font lists all the shipped ones, half a second: the first title used to hold up what was playing.
    True when a worker was started."""
    from ..timeline.content_text import fonts_of, layer_of
    fonts = {_name(font): font for each in effects if (layer := layer_of(each)) is not None for font in fonts_of(layer)}
    with _lock:
        wanted = [font for name, font in fonts.items() if name not in _ready and name not in _reading]
    return bool(wanted) and prepare(wanted)


def ready(layer) -> bool:
    from ..timeline.content_text import fonts_of
    return all(_name(font) in _ready for font in fonts_of(layer))


def _tell() -> None:
    told = _watcher[1]() if _watcher is not None else None
    if told is not None:
        told()


def require(layer) -> None:
    """On the watched GUI thread: ``NotReady`` until the layer's fonts were read (a worker is started)."""
    if _watcher is None or _watcher[0] != threading.get_ident():
        return
    if _watcher[1]() is None:
        unwatch(None)
        return
    if ready(layer):
        return
    from ..timeline.content_text import fonts_of
    with _lock:
        wanted = [font for font in fonts_of(layer) if _name(font) not in _ready and _name(font) not in _reading]
    if wanted:
        prepare(wanted, _tell)
    raise NotReady('字体正在读取')


def notes(layer) -> list[str]:
    """What the card says about fonts this machine lacks, each once."""
    from ..timeline.content_text import fonts_of
    return list(dict.fromkeys(note for font in fonts_of(layer) if (note := face(font).note)))
