"""Choosing a font for a text layer (2026-12-11, motion workbench M2).

``TextFontCombo`` is the app's font list (``caption_style/studio_font_combo``) with two things a text layer
needs: the fonts of the layer's own store (imported files are not installed, so the system's list does not
have them) and a first row 「导入字体…」. The helpers below turn a family into its faces and tell what a
face can do: its variable axes (``fvar``) and the OpenType features worth a switch (``GSUB`` / ``GPOS``),
read from the file's tables, so the card offers only what the font has.
"""
from __future__ import annotations

import struct
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QStyle

from ..caption_style import font_metadata
from ..caption_style.font_picker_preview import FontPreviewRequest
from ..caption_style.studio_font_combo import FontFamilyDelegate, LazyFontComboBox
from ..i18n import tr
from ..playback import text_fonts

FILES = '*.ttf *.otf *.ttc *.otc *.woff *.woff2'
# the features offered, in this order: tag -> (what the button says, its value when the document says nothing)
FEATURES = {'liga': ('连字', 1), 'dlig': ('花式连字', 0), 'tnum': ('等宽数字', 0), 'onum': ('旧式数字', 0),
            'zero': ('斜线零', 0), 'frac': ('分数', 0), 'smcp': ('小大写', 0), 'palt': ('紧排标点和假名', 0),
            'ss01': ('字形一', 0), 'ss02': ('字形二', 0), 'ss03': ('字形三', 0)}
AXES = {'wght': '字重', 'wdth': '字宽', 'slnt': '倾斜', 'ital': '斜体', 'opsz': '视觉字号', 'GRAD': '笔画'}


# ---------------------------------------------------------------- the faces of a family

def _all_faces():
    """Shipped, imported, then installed faces; the installed ones only once they were read (a worker does)."""
    faces = [*text_fonts.bundled_faces(), *text_fonts.stored_faces()]
    if font_metadata.local_faces_ready():
        faces += font_metadata.local_faces()
    return faces


def faces_of(family):
    """The faces of ``family``, lightest first, one per style."""
    wanted, found = family.casefold(), {}
    for face in _all_faces():
        if wanted in {name.casefold() for name in (*face.aliases, face.display_family, face.family)}:
            found.setdefault(face.style.casefold(), face)
    return sorted(found.values(), key=lambda face: (face.weight, face.style))


def face_for(family, weight=400, style=''):
    """The face of ``family`` to take when it is picked: the named style, else the nearest weight; None: no such font."""
    faces = faces_of(family)
    named = [face for face in faces if style and style.casefold() in (face.style.casefold(), face.display_style.casefold())]
    return min(named or faces, key=lambda face: abs(face.weight - weight), default=None)


# ---------------------------------------------------------------- what a face can do

def _tables(stream, index):
    head = stream.read(12)
    offset = 0
    if head[:4] == b'ttcf':
        stream.seek(12 + 4 * index)
        offset = struct.unpack('>I', stream.read(4))[0]
    stream.seek(offset + 4)
    count = struct.unpack('>H', stream.read(2))[0]
    stream.seek(offset + 12)
    rows = stream.read(16 * count)
    return {rows[at:at + 4]: struct.unpack_from('>II', rows, at + 8) for at in range(0, len(rows), 16)}


@lru_cache(maxsize=128)
def abilities(file, index):
    """((tag, least, default, most), ...) of the variable axes and the feature tags of ``FEATURES`` the face has."""
    axes, tags = [], set()
    try:
        with open(file, 'rb') as stream:
            tables = _tables(stream, index)
            if b'fvar' in tables:
                stream.seek(tables[b'fvar'][0])
                data = stream.read(tables[b'fvar'][1])
                at, _two, count, size = struct.unpack_from('>4H', data, 4)
                for number in range(count):
                    tag, low, default, high, flags = struct.unpack_from('>4s3iH', data, at + number * size)
                    if not flags & 1 and high > low:            # bit 0: an axis the font asks to hide
                        axes.append((tag.decode('ascii', 'replace'), low / 65536, default / 65536, high / 65536))
            for name in (b'GSUB', b'GPOS'):
                if name not in tables:
                    continue
                start = tables[name][0]
                stream.seek(start + 6)
                features = start + struct.unpack('>H', stream.read(2))[0]
                stream.seek(features)
                count = struct.unpack('>H', stream.read(2))[0]
                rows = stream.read(6 * count)
                tags |= {rows[at:at + 4].decode('ascii', 'replace') for at in range(0, len(rows), 6)}
    except (OSError, struct.error, IndexError):
        pass
    return tuple(axes), tuple(tag for tag in FEATURES if tag in tags)


# ---------------------------------------------------------------- the list

class _Rows(FontFamilyDelegate):
    """The font rows; the first one, 「导入字体…」, is an action and is drawn as plain words."""

    def paint(self, painter, option, index):
        if index.data(Qt.ItemDataRole.UserRole) != 'import':
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        hot = bool(option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver))
        painter.setBrush(option.palette.color(QPalette.ColorRole.AlternateBase if hot else QPalette.ColorRole.Base))
        painter.drawRect(option.rect)
        painter.setPen(option.palette.color(QPalette.ColorRole.Link))
        painter.drawText(QRectF(option.rect).adjusted(10, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         index.data(Qt.ItemDataRole.DisplayRole))
        painter.restore()


class TextFontCombo(LazyFontComboBox):
    importRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.imported = {}                      # family -> its first face in the store
        self.view().setItemDelegate(_Rows(self, self.view()))
        self.setEditable(True)

    def import_label(self):
        return '＋ ' + tr('导入字体…')

    def _load_full_font_list(self):
        super()._load_full_font_list()
        self.imported = {}
        for face in (*text_fonts.stored_faces(), *text_fonts.bundled_faces()):
            self.imported.setdefault(face.display_family or face.family, face)
        known = {name.casefold() for name in self._all_families}
        for family in self.imported:
            if family.casefold() not in known:
                self._all_families.append(family)
        self._all_families.sort(key=str.casefold)

    def fonts_changed(self):
        """A font was imported: the next look at the list has it."""
        self._fonts_loaded = False

    def preview_request_for(self, family, *, current=False):
        face = self.imported.get(family)
        if face is not None and not (current and family.casefold() == self._preview_request.family.casefold()):
            return FontPreviewRequest(family, face.weight, face.style, False, face.file, face.index)
        return super().preview_request_for(family, current=current)

    def _rebuild_items(self, filter_text, keep_popup=False):
        super()._rebuild_items(filter_text, keep_popup)
        if not str(filter_text).strip():
            blocked, text = self.blockSignals(True), self.currentText()
            self.insertItem(0, self.import_label(), 'import')
            self.setEditText(text)
            self.blockSignals(blocked)

    def commit_family(self, family):
        if str(family).strip() == self.import_label():
            if self.view().isVisible():
                self.hidePopup()
            self.setEditText(self._committed_family)
            self.importRequested.emit()
            return
        super().commit_family(family)
