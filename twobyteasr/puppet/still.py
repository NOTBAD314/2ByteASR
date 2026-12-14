"""The still of a puppet document: its picture on the document's stage, as a PNG file.

A puppet clip's media is this file. It has the stage's margins, so that the engine's frames, which cover
the stage, take its place exactly, and it is what the clip shows whenever the engine does not draw.

The file is named after everything it is drawn from, so one document gives one name on every computer and
a still that is gone can be drawn again from the document, which travels with the project.

A document of one picture, as ``document.new_document`` makes it, is that picture on the stage; a layered one is its
layers at rest, put over one another as the engine draws them while nothing moves (``layers.flattened``). Pins, chains
and bones do not matter here.
"""
from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Mapping
from pathlib import Path

from PIL import Image

from ..storage.atomic_files import write_bytes_atomic
from ..timeline.picture_padding import Padding
from . import store

VERSION = 1             # goes up when the same document would be drawn differently


def sheet(document: Mapping) -> Padding:
    """The margins the document's stage leaves around its canvas."""
    canvas, stage = document['canvas'], document['stage']
    width, height, left, top = canvas['width'], canvas['height'], -stage['x'], -stage['y']
    return Padding(width, height, left, top, stage['width']-left-width, stage['height']-top-height)


def _one_picture(document: Mapping) -> bool:
    parts, canvas = document['parts'], document['canvas']
    return (len(parts) == 1 and list(parts[0]['rect']) == [0, 0, canvas['width'], canvas['height']]
            and parts[0].get('opacity', 1) == 1 and not document.get('keyforms'))


def _write_layers(document: Mapping, folder: Path) -> Path:
    from . import layers
    pad = sheet(document)
    told = [VERSION, 'layers', pad.shown, *(document.get(section) for section in (
        'canvas', 'stage', 'textures', 'parts', 'parameters', 'keyforms')),
            [mesh for mesh in document['meshes'] if mesh['vertices']]]
    path = Path(folder)/(hashlib.sha256(json.dumps(told, sort_keys=True).encode('ascii')).hexdigest()+'.png')
    if _whole(path, pad.shown):
        return path
    encoded = io.BytesIO()
    Image.fromarray(layers.flattened(document, layers.stored_textures(document))).save(encoded, 'PNG', compress_level=1)
    return write_bytes_atomic(path, encoded.getvalue())


def write_still(document: Mapping, folder: Path) -> Path:
    """The document's still in ``folder``, drawn unless it is there already, whole. Seconds for a large picture."""
    if not _one_picture(document):
        return _write_layers(document, folder)
    pad, part = sheet(document), document['parts'][0]
    texture = next(item['sha256'] for item in document['textures'] if item['id'] == part['texture'])
    place = pad.left+part['origin'][0], pad.top+part['origin'][1]
    told = json.dumps([VERSION, pad.size, pad.shown, texture, place])
    path = Path(folder)/(hashlib.sha256(told.encode('ascii')).hexdigest()+'.png')
    if _whole(path, pad.shown):
        return path
    drawn = Image.new('RGBA', pad.size)
    with Image.open(store.texture_path(texture)) as picture:
        drawn.paste(picture.convert('RGBA'), place)
    if pad.shown != pad.size:
        # The app would make it smaller on reading. Whole sheet to whole sheet, as ``picture_padding``
        # reckons, so nothing moves. A filter without negative parts: the others brighten the picture's rim.
        drawn = drawn.resize(pad.shown, Image.Resampling.HAMMING)
    encoded = io.BytesIO()
    drawn.save(encoded, 'PNG', compress_level=1)        # seconds faster than the default on a large photo
    return write_bytes_atomic(path, encoded.getvalue())


def _whole(path, size) -> bool:
    """Whether the file is a picture of this size and nothing in it is damaged or missing."""
    try:
        with Image.open(path) as image:
            found = image.size
            image.verify()
    except (OSError, SyntaxError, ValueError):      # a damaged PNG is a SyntaxError to Pillow
        return False
    return found == size
