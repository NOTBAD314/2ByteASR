"""Font identities shared by Studio shaping and ASS, without changing authored text."""
from __future__ import annotations

from functools import lru_cache
from unicodedata import category, name

from .font_metadata import FontMetadata, has_character, resolve_local_face


def qt_family(face: FontMetadata, *, register_if_missing=True) -> str:
    """OpenType full/PostScript names are not necessarily Qt family names.

    On Windows, DirectWrite/libass knows the full name 'pomo'; Qt's native
    font database indexes the same file as SJpomo / 三极泼墨体. Hand Qt the
    registered family and separately set the style/weight.
    """
    from PySide6.QtCore import QThread
    from PySide6.QtGui import QGuiApplication
    names = (face.display_family, face.family, face.full_name, *face.aliases)
    default = next((alias for alias in names if alias), face.full_name)
    if not isinstance(QGuiApplication.instance(), QGuiApplication):
        return default
    registered = _existing_qt_family(names)
    if registered:
        return registered
    if register_if_missing and QThread.currentThread() == QGuiApplication.instance().thread():
        aliases = _register(face.file)
        if aliases:
            _existing_qt_family.cache_clear()
        # Use the exact family where a font collection registered several.
        for alias in names:
            if alias and alias in aliases:
                return alias
    return default


@lru_cache(maxsize=512)
def _existing_qt_family(names):
    from PySide6.QtGui import QFontDatabase
    return next((alias for alias in names if alias and QFontDatabase.hasFamily(alias)), '')


@lru_cache(maxsize=256)
def _register(filename):
    from PySide6.QtCore import QThread
    from PySide6.QtGui import QFontDatabase, QGuiApplication
    app = QGuiApplication.instance()
    if app is None or QThread.currentThread() != app.thread():
        return ()
    ident = QFontDatabase.addApplicationFont(filename)
    return tuple(QFontDatabase.applicationFontFamilies(ident)) if ident >= 0 else ()


def font_metadata_from_snapshot(snapshot):
    caption = getattr(snapshot, 'resolved_caption', None)
    if caption is None:
        return None
    import json
    raw = json.loads(caption.font_face_json)
    return FontMetadata(**raw) if raw.get('file') else None


def qt_caption_font(style, face=None):
    from PySide6.QtGui import QFont
    if face is None:
        face = resolve_local_face(style.font_family, style.font_weight, style.font_style_name,
                                  style.bold, style.font_file, style.font_face_index)[0]
    font = QFont(qt_family(face))
    font.setStyleName(face.style)
    return font


_JOINERS = frozenset("'-.’–")


@lru_cache(maxsize=8192)
def latin_ranges(text):
    """Latin letters, their combining marks and digits within the same token.

    AA80, 3D and v1.3 follow English; standalone 80 and Chinese punctuation
    follow the primary font. Apostrophes, hyphens and dots only follow
    English inside a word. Han, kana, Hangul and emoji are never reassigned.
    """
    out = []
    start = None
    last = 0
    latin = False
    for i, char in enumerate(text + '\n'):
        letter = char.isalpha() and 'LATIN' in name(char, '')
        digit = '0' <= char <= '9'
        if letter or digit:
            if start is None:
                start = i
            latin |= letter
            last = i + 1
        elif start is not None and (char in _JOINERS or (last == i and category(char).startswith('M') and char not in '\ufe0f\u20e3')):
            # Let a combining mark stick to its preceding letter, not get
            # absorbed as punctuation or cut off from its grapheme.
            if category(char).startswith('M'):
                last = i + 1
        else:
            if start is not None and latin:
                out.append((start, last))
            start, latin = None, False
    return tuple(out)


def supported_latin_ranges(text, face):
    # Keep an incomplete Latin token in the primary face, instead of
    # scattering an accent or numeral across unrelated fallback fonts.
    return [(a,b) for a,b in latin_ranges(text)
            if all(has_character(face.file, face.index, char) for char in text[a:b])]


def latin_marks(text, style):
    family = style.latin_font_family
    if not family or not latin_ranges(text):
        return []
    face, warning = resolve_local_face(family, bold=bool(style.bold))
    if warning.startswith('缺失字体'):
        # Do not silently substitute a second face: use the primary.
        return []
    return [dict(start=a, end=b, font=face.full_name) for a,b in supported_latin_ranges(text, face)]


def effective_text_marks(cue, caption):
    from .text_marks import layer_marks, remap_caption_marks
    # Hand-styled ranges and the speaker prefix take priority over auto runs.
    explicit = layer_marks(cue)
    return latin_marks(caption.text, caption.style) + (
        remap_caption_marks(cue.text, caption, explicit) if explicit else []
    )
