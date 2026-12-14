"""Texture atlases: the pictures of a Spine ``.atlas`` or of a folder, and pictures packed into atlas pages.

``from_spine(path)``, ``from_folder(folders)`` give ``Pictures``: ``get(name)`` is one picture at its original size,
the way it was drawn (turned back, the trimmed clear edge put back), (h, w, 4) uint8 RGBA with straight alpha, or None.
The ``.atlas`` text is read in both its forms: ``xy`` / ``size`` / ``orig`` / ``offset`` (up to 3.8) and ``bounds`` /
``offsets`` (4.0 on). What the format says and this relies on: a region's width and height are those before it was
turned; ``rotate: true`` (90) means it lies in the page turned counter-clockwise; the offset is counted from the left
and from the bottom of the original picture.

``pack(pictures)`` lays pictures on pages, none turned or trimmed; ``spine_text`` writes the ``.atlas`` for them.

What cannot be read raises ``layers.CannotImport``, a sentence for the user.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import Path

import numpy as np
from PIL import Image

from ..i18n import tr
from .layers import CannotImport

MAX_PIXELS = 100_000_000            # of one page or picture
PICTURE_SUFFIXES = ('.png', '.webp', '.jpg', '.jpeg')
_ENTRY = re.compile(r'\s*([A-Za-z]+)\s*:(.*)')


def open_picture(path: Path) -> np.ndarray:
    """(h, w, 4) uint8 RGBA. CannotImport when it is no picture or far too large."""
    try:
        with Image.open(path) as image:
            if image.width * image.height > MAX_PIXELS:
                raise CannotImport(tr('图片 {name} 太大了', name=Path(path).name))
            return np.asarray(image.convert('RGBA')).copy()
    except CannotImport:
        raise
    except Exception as exc:
        raise CannotImport(tr('图片 {name} 读不出来', name=Path(path).name)) from exc


def straight(rgba: np.ndarray) -> np.ndarray:
    """A premultiplied picture with its colours divided by their alpha again."""
    alpha = rgba[:, :, 3:].astype(np.float32)
    colour = np.divide(rgba[:, :, :3] * 255., alpha, out=np.zeros(rgba.shape[:2] + (3,), np.float32), where=alpha > 0)
    return np.concatenate([np.minimum(colour + .5, 255).astype(np.uint8), rgba[:, :, 3:]], axis=2)


def _premultiplied(rgba: np.ndarray) -> bool:
    """Whether a page of an old atlas, which does not say it, looks premultiplied: on no half-clear pixel is a colour
    above the alpha, and on some it goes right up to it."""
    half = rgba[(rgba[:, :, 3] > 4) & (rgba[:, :, 3] < 248)]
    if len(half) < 64:
        return False
    peak, alpha = half[:, :3].max(axis=1).astype(int), half[:, 3].astype(int)
    return bool((peak <= alpha + 1).all() and np.mean(peak >= alpha * .85) > .02)


class Pictures:
    """Pictures by name. ``cut`` makes one the first time it is asked for."""

    def __init__(self, cuts: Mapping[str, object]):
        self._cuts = dict(cuts)
        self._made: dict[str, np.ndarray | None] = {}

    def __contains__(self, name) -> bool:
        return name in self._cuts

    def get(self, name: str) -> np.ndarray | None:
        if name not in self._made:
            cut = self._cuts.get(name)
            self._made[name] = None if cut is None else cut()
        return self._made[name]


# ---------------------------------------------------------------- Spine's text form

def _numbers(text: str) -> list[float]:
    return [float(part) for part in text.split(',') if part.strip()]


def parse(text: str) -> list[dict]:
    """[{'file', 'entries': {...}, 'regions': [{'name', **entries}]}] of an ``.atlas``; entries are texts."""
    pages, page, region = [], None, None
    for line in text.replace('﻿', '').splitlines():
        if not line.strip():
            page = region = None
            continue
        entry = _ENTRY.fullmatch(line)
        if entry is None:
            if page is None:
                page = {'file': line.strip(), 'entries': {}, 'regions': []}
                pages.append(page)
            else:
                region = {'name': line.strip()}
                page['regions'].append(region)
        elif page is not None:
            (page['entries'] if region is None else region)[entry[1].lower()] = entry[2].strip()
    return pages


def _turned(region: dict) -> int:
    said = region.get('rotate', 'false').lower()
    return 90 if said == 'true' else 0 if said in ('', 'false') else int(float(said)) % 360


def _box(region: dict) -> tuple:
    """(x, y, width, height), (from the left, from the bottom, original width, original height)."""
    if 'bounds' in region:
        x, y, width, height = _numbers(region['bounds'])
    else:
        (x, y), (width, height) = _numbers(region.get('xy', '0,0')), _numbers(region.get('size', '0,0'))
    if 'offsets' in region:
        left, bottom, whole_width, whole_height = _numbers(region['offsets'])
    else:
        left, bottom = _numbers(region.get('offset', '0,0'))
        whole_width, whole_height = _numbers(region.get('orig', f'{width},{height}'))
    return tuple(map(round, (x, y, width, height))), tuple(map(round, (left, bottom, whole_width, whole_height)))


def cut_out(page: np.ndarray, box, whole, turned: int = 0) -> np.ndarray:
    """One region of ``page`` as it was drawn. ``turned``: by how many degrees counter-clockwise it lies there."""
    x, y, width, height = box
    left, bottom, whole_width, whole_height = whole
    wide, high = (height, width) if turned in (90, 270) else (width, height)
    piece = page[max(y, 0):y + high, max(x, 0):x + wide]
    if turned:
        piece = np.rot90(piece, -(turned // 90))
    if not piece.size:
        return np.zeros((1, 1, 4), np.uint8)
    if (left, bottom) == (0, 0) and piece.shape[:2] == (whole_height, whole_width):
        return piece.copy()
    out = np.zeros((max(whole_height, 1), max(whole_width, 1), 4), np.uint8)
    top = max(whole_height - bottom - height, 0)
    piece = piece[:max(out.shape[0] - top, 0), :max(out.shape[1] - left, 0)]
    out[top:top + piece.shape[0], left:left + piece.shape[1]] = piece
    return out


def from_spine(path) -> Pictures:
    path = Path(path)
    try:
        pages = parse(path.read_text(encoding='utf-8', errors='replace'))
    except OSError as exc:
        raise CannotImport(tr('图集 {name} 读不出来', name=path.name)) from exc
    cuts = {}
    for page in pages:
        file = path.parent / page['file']
        if not file.is_file():
            file = path.parent / Path(page['file'].replace('\\', '/')).name
        if not file.is_file():
            raise CannotImport(tr('找不到图集里写的图片 {name}，请把它放在工程文件旁边', name=page['file']))
        known: list[np.ndarray] = []
        said = page['entries'].get('pma', '').lower() == 'true'
        guess = 'pma' not in page['entries'] and not any('bounds' in region for region in page['regions'])

        def pixels(file=file, known=known, said=said, guess=guess):
            if not known:
                picture = open_picture(file)
                known.append(straight(picture) if said or guess and _premultiplied(picture) else picture)
            return known[0]
        for region in page['regions']:
            try:
                (box, whole), turned = _box(region), _turned(region)
            except ValueError as exc:
                raise CannotImport(tr('图集 {name} 读不出来', name=path.name)) from exc
            name, index = region['name'], region.get('index', '-1')
            if index not in ('-1', ''):
                cuts.setdefault(f'{name}_{index}', lambda b=box, w=whole, t=turned, p=pixels: cut_out(p(), b, w, t))
            cuts.setdefault(name, lambda b=box, w=whole, t=turned, p=pixels: cut_out(p(), b, w, t))
    return Pictures(cuts)


def from_folder(folders: Iterable[Path]) -> Pictures:
    """The loose pictures below each folder, by their path in it without the ending; an earlier folder comes first."""
    cuts = {}
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        for file in sorted(folder.rglob('*'))[:5000]:
            if file.suffix.lower() in PICTURE_SUFFIXES and file.is_file():
                cuts.setdefault(file.relative_to(folder).with_suffix('').as_posix(), lambda file=file: open_picture(file))
    return Pictures(cuts)


# ---------------------------------------------------------------- packing

def pack(pictures: Mapping[str, np.ndarray], *, side: int = 2048, gap: int = 2) -> tuple[list[np.ndarray], dict]:
    """(pages, {name: (page number, x, y)}). Tall ones first, on shelves; a picture wider or higher than ``side`` makes
    its page as large as it needs. Around each picture its edge colours go on for ``gap`` pixels, all clear, so that a
    player that blends straight colours does not darken the edges."""
    order = sorted(pictures, key=lambda name: (-pictures[name].shape[0], -pictures[name].shape[1], name))
    side = max([side] + [max(pictures[name].shape[:2]) + 2 * gap for name in order])
    places, pages = {}, []                          # pages: [x, y, height of the shelf, right edge, bottom edge]
    for name in order:
        height, width = (length + 2 * gap for length in pictures[name].shape[:2])
        for number, page in enumerate(pages):
            x, y, shelf = page[:3]
            if x + width > side:
                x, y, shelf = 0, y + shelf, 0
            if y + height <= side:
                break
        else:
            number, page, (x, y, shelf) = len(pages), [0, 0, 0, 0, 0], (0, 0, 0)
            pages.append(page)
        page[:] = x + width, y, max(shelf, height), max(page[3], x + width), max(page[4], y + height)
        places[name] = number, x + gap, y + gap
    out = [np.zeros((page[4], page[3], 4), np.uint8) for page in pages]
    for name, (number, x, y) in places.items():
        height, width = pictures[name].shape[:2]
        framed = np.pad(pictures[name], ((gap, gap), (gap, gap), (0, 0)), mode='edge')
        framed[:gap, :, 3] = framed[height + gap:, :, 3] = framed[:, :gap, 3] = framed[:, width + gap:, 3] = 0
        out[number][y - gap:y + height + gap, x - gap:x + width + gap] = framed
    return out, places


def spine_text(files: list[str], pages: list[np.ndarray], places: Mapping, pictures: Mapping[str, np.ndarray]) -> str:
    """The ``.atlas`` (4.0's form) of ``pack``'s pages, written to ``files``."""
    lines = []
    for number, file in enumerate(files):
        height, width = pages[number].shape[:2]
        lines += ([''] if lines else []) + [file, f'size:{width},{height}', 'filter:Linear,Linear', 'pma:false']
        for name, (page, x, y) in places.items():
            if page == number:
                high, wide = pictures[name].shape[:2]
                lines += [name, f'bounds:{x},{y},{wide},{high}']
    return '\n'.join(lines) + '\n'
