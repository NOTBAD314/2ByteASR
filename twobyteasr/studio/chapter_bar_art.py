"""The drawings an AI design brings for the 章节进度条 (2026-12-15).

The model writes small SVG drawings (the track, its played side, the playhead, the plate). This
module keeps only shapes and gradients of them, draws them once into PNG files under the user's
data folder, and the look then uses the bar's ordinary picture settings: the preview, every export
and an older app version draw those pictures the way they draw a picture the user picked.

The answer is untrusted text. It is parsed, and a new document is written from the elements,
attributes and numbers allowed here; scripts, text, pictures, links, styles and entities are never
copied. The source is kept beside the picture so a later request can change a design.
"""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from xml.etree import ElementTree

from ..playback.chapter_progress_bar import DRAWN

MAX_CHARS = 14_000            # one drawing as the model wrote it
MAX_ELEMENTS = 700            # written elements
MAX_DRAWN = 3_000             # with every <use> counted as what it repeats
MAX_DEPTH = 12
MAX_NUMBER = 100_000.
LONGEST, SMALLEST = 4096, 8   # px of a finished picture

_SHAPES = {'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon', 'path'}
_GRADIENTS = {'linearGradient', 'radialGradient'}
_ELEMENTS = _SHAPES | _GRADIENTS | {'svg', 'g', 'defs', 'stop', 'use'}
_PAINTS = {'fill': 'fill-opacity', 'stroke': 'stroke-opacity', 'stop-color': 'stop-opacity'}
_WORDS = {'fill-rule': ('nonzero', 'evenodd'), 'stroke-linecap': ('butt', 'round', 'square'),
          'stroke-linejoin': ('miter', 'round', 'bevel'), 'gradientUnits': ('userSpaceOnUse', 'objectBoundingBox'),
          'spreadMethod': ('pad', 'reflect', 'repeat')}
_NUMBERS = {'x', 'y', 'width', 'height', 'cx', 'cy', 'r', 'rx', 'ry', 'x1', 'y1', 'x2', 'y2', 'fx', 'fy', 'offset',
            'opacity', 'fill-opacity', 'stroke-opacity', 'stop-opacity', 'stroke-width', 'stroke-miterlimit'}
_NUMBER = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d{1,2})?')
_ONE_NUMBER = re.compile(_NUMBER.pattern + r'(?:px|%)?\Z')
_PATH = re.compile(r'[MmZzLlHhVvCcSsQqTtAa0-9eE+\-.,\s]*\Z')
_POINTS = re.compile(r'[0-9eE+\-.,\s]*\Z')
_TRANSFORM = re.compile(r'(?:\s*(?:matrix|translate|scale|rotate|skewX|skewY)\s*\([0-9eE+\-.,\s]*\)[\s,]*)*\Z')
_HEX = re.compile(r'#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\Z')
_FUNCTION = re.compile(r'(rgb|hsl)a?\(([0-9.,%/\s\-]{3,48}|[0-9.,%/\s\-]*deg[0-9.,%/\s]*)\)\Z')
_REFERENCE = re.compile(r'url\(\s*["\']?#([\w.\-]{1,40})["\']?\s*\)\Z')
_NAME = re.compile(r'[\w.\-]{1,40}\Z')


class ArtError(ValueError):
    """A drawing that cannot be used; the message says why, in words the model can act on."""


def _small(text) -> bool:
    return all(math.isfinite(float(number)) and abs(float(number)) <= MAX_NUMBER for number in _NUMBER.findall(text))


def _local(name) -> str:
    return str(name).rsplit('}', 1)[-1].rsplit(':', 1)[-1]


def _colour(value) -> tuple[str, float] | None:
    """(#rrggbb, opacity) of a CSS colour. Qt draws rgba() and hsl() black and reads #rrggbbaa as #aarrggbb."""
    from PySide6.QtGui import QColor
    if _HEX.match(value):
        digits = value[1:] if len(value) > 5 else ''.join(digit * 2 for digit in value[1:])
        return f'#{digits[:6]}', int(digits[6:] or 'ff', 16) / 255
    found = _FUNCTION.match(value.lower())
    if found:
        parts = [(float(number), unit) for number, unit in re.findall(r'(-?\d+\.?\d*|-?\.\d+)(%?)', found.group(2))]
        if len(parts) not in (3, 4):
            return None
        share = lambda part, whole: max(0., min(1., part[0] / (100. if part[1] else whole)))
        if found.group(1) == 'rgb':
            colour = QColor.fromRgbF(*(share(part, 255.) for part in parts[:3]))
        else:
            colour = QColor.fromHslF((parts[0][0] % 360) / 360., share(parts[1], 100.), share(parts[2], 100.))
        return colour.name(), share(parts[3], 1.) if len(parts) == 4 else 1.
    if value.isalpha() and value.lower() != 'transparent' and QColor.isValidColorName(value):
        return QColor(value).name(), 1.
    return None


def _value(name, value) -> str | None:
    """``value`` when it is one this attribute may have, else None."""
    value = ' '.join(str(value).split())
    if name in _PAINTS:
        found = _REFERENCE.match(value)
        if found and name != 'stop-color':
            return f'url(#{found.group(1)})'
        return value if value == 'inherit' or _colour(value) else 'none'       # unreadable: nothing, not black
    if name in _WORDS:
        return value if value in _WORDS[name] else None
    if name in _NUMBERS:
        return value if _ONE_NUMBER.match(value) and _small(value) else None
    if name == 'id':
        return value if _NAME.match(value) else None
    pattern = {'d': _PATH, 'points': _POINTS, 'transform': _TRANSFORM, 'gradientTransform': _TRANSFORM}.get(name)
    return value if pattern is not None and pattern.match(value) and _small(value) else None


def _attributes(element) -> dict:
    given = {}
    for key, value in element.attrib.items():
        key = _local(key)
        if key == 'style':          # models write declarations here too: the same names, the same checks
            for part in str(value).split(';'):
                name, _colon, worth = part.partition(':')
                given.setdefault(name.strip(), worth.strip())
        else:
            given[key] = value
    kept = {key: checked for key, value in given.items() if (checked := _value(key, value)) is not None}
    for key, opacity in _PAINTS.items():
        found = _colour(kept.get(key, ''))
        if key == 'stop-color' and kept.get(key) == 'none':
            kept.update({key: '#000000', opacity: '0'})
        elif found:
            kept[key] = found[0]
            if found[1] < 1.:
                stated = kept.get(opacity, '1')
                before = float(_NUMBER.match(stated).group()) / (100. if stated.endswith('%') else 1.)
                kept[opacity] = f'{before * found[1]:.4g}'
    return kept


def checked(source) -> tuple[str, float, float]:
    """(a new SVG document with only what is allowed, its viewBox width, height); ArtError otherwise."""
    text = re.sub(r'<!--.*?-->', '', str(source or ''), flags=re.S).strip()
    start, end = text.find('<svg'), text.rfind('</svg>')
    if start < 0 or end < start:
        raise ArtError('不是一个完整的 <svg>…</svg>')
    text = text[start:end + 6]
    if len(text) > MAX_CHARS:
        raise ArtError(f'太长：{len(text)} 个字符，最多 {MAX_CHARS}')
    if '<!' in text or '<?' in text:
        raise ArtError('不能有 DOCTYPE、实体或处理指令')
    if 'xlink:' in text and 'xmlns:xlink' not in text:
        text = text.replace('<svg', '<svg xmlns:xlink="http://www.w3.org/1999/xlink"', 1)
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise ArtError(f'不是合法的 XML：{exc}') from exc
    box = [float(number) for number in _NUMBER.findall(root.get('viewBox') or '')]
    if len(box) != 4:
        size = [_NUMBER.match(str(root.get(name) or '')) for name in ('width', 'height')]
        if not all(size):
            raise ArtError('缺少 viewBox')
        box = [0., 0., *(float(found.group()) for found in size)]
    left, top, width, height = box
    if not all(math.isfinite(number) and abs(number) <= MAX_NUMBER for number in box) or width <= 0 or height <= 0:
        raise ArtError('viewBox 的宽高要是正数')

    count, named = 0, {}

    def copy(element, parent, depth):
        """``element`` under ``parent``; returns (shapes it holds, the ids it repeats)."""
        nonlocal count
        name = _local(element.tag) if isinstance(element.tag, str) else ''
        if name not in _ELEMENTS or name == 'svg':
            return 0, []
        count += 1
        if count > MAX_ELEMENTS or depth > MAX_DEPTH:
            raise ArtError(f'图形太多或嵌套太深：最多 {MAX_ELEMENTS} 个、{MAX_DEPTH} 层')
        attributes = _attributes(element)
        shapes, repeats = int(name in _SHAPES), []
        if name == 'use':
            target = next((str(value) for key, value in element.attrib.items() if _local(key) == 'href'), '')
            if not re.match(r'#[\w.\-]{1,40}\Z', target):
                return 0, []            # only this document's own shapes
            attributes['xlink:href'] = target
            repeats.append(target[1:])
        made = ElementTree.SubElement(parent, name, attributes)
        for child in element:
            more, again = copy(child, made, depth + 1)
            shapes, repeats = shapes + more, repeats + again
        if attributes.get('id'):
            named[attributes['id']] = shapes, repeats
        return shapes, repeats

    def drawn(name, inside=()):
        """How many shapes repeating ``name`` draws, repeats of repeats included."""
        if name in inside or len(inside) > 3:
            raise ArtError('<use> 套得太深，或者引用了自己')
        shapes, repeats = named.get(name, (0, []))
        for again in repeats:
            shapes += drawn(again, (*inside, name))
            if shapes > MAX_DRAWN:
                break
        return shapes

    look = {key: value for key, value in _attributes(root).items()
            if key not in ('id', 'x', 'y', 'width', 'height', 'transform')}
    clean = ElementTree.Element('svg', {
        'xmlns': 'http://www.w3.org/2000/svg', 'xmlns:xlink': 'http://www.w3.org/1999/xlink',
        'viewBox': f'{left:g} {top:g} {width:g} {height:g}', **look})
    named[''] = 0, []
    for child in root:
        shapes, repeats = copy(child, clean, 1)
        named[''] = named[''][0] + shapes, named[''][1] + repeats
    total = drawn('')
    if not total:
        raise ArtError('里面没有能画的图形（只能用 rect、circle、ellipse、line、polyline、polygon、path）')
    if total > MAX_DRAWN:
        raise ArtError(f'重复后图形太多：最多 {MAX_DRAWN} 个')
    return ElementTree.tostring(clean, encoding='unicode'), width, height


def draw(document, width, height):
    """The checked document as a ``width`` x ``height`` picture; ArtError when nothing can be seen on it."""
    from PySide6.QtCore import QByteArray, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    renderer = QSvgRenderer(QByteArray(document.encode('utf-8')))
    if not renderer.isValid():
        raise ArtError('SVG 画不出来')
    renderer.setAspectRatioMode(Qt.AspectRatioMode.IgnoreAspectRatio)
    picture = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, width, height))
    painter.end()
    small = picture.scaled(64, 16, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if not any(small.pixelColor(x, y).alpha() > 24 for y in range(16) for x in range(64)):
        raise ArtError('画出来几乎是空的')
    return picture


def keep(source, folder, size) -> str:
    """``source`` checked, drawn and saved under ``folder``: the path of its PNG (named by its content).

    ``size(width, height)`` turns the viewBox into the picture's pixels."""
    document, width, height = checked(source)
    wide, tall = (max(SMALLEST, min(LONGEST, round(side))) for side in size(width, height))
    name = hashlib.sha1(f'{wide}x{tall}\n{document}'.encode('utf-8')).hexdigest()[:20]
    path = Path(folder) / f'{DRAWN}{name}.png'
    if not path.is_file():
        picture = draw(document, wide, tall)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.with_suffix('.svg').write_text(document, encoding='utf-8', newline='\n')
            part = path.with_suffix('.part')
            if not picture.save(str(part), 'PNG'):
                raise ArtError('图案存不下来')
            part.replace(path)
        except OSError as exc:
            raise ArtError(f'图案存不下来：{type(exc).__name__}') from exc
    return str(path)


def see_through(path) -> bool:
    """Whether parts of a kept picture let the film show (its own outline, not a filled strip)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    picture = QImage(str(path)).scaled(96, 12, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
    # The middle part only: the top and bottom sevenths are cut away outside the chapter playing.
    return any(picture.pixelColor(x, y).alpha() < 200 for y in range(2, 10) for x in range(96))


def is_art(path) -> bool:
    """A picture an AI design drew (not one the user picked)."""
    return bool(path) and Path(str(path)).name.startswith(DRAWN)


def source_of(path) -> str:
    """The SVG behind an AI picture, '' for any other picture."""
    if not is_art(path):
        return ''
    try:
        text = Path(str(path)).with_suffix('.svg').read_text(encoding='utf-8')
        return checked(text)[0]
    except (OSError, ValueError):
        return ''
