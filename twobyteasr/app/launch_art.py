"""The pictures of the launch screen's timeline: covers of recent projects, the drawings that stand in for
a missing one, the track signs and 兔白 (2026-12-21).

Everything is a ``QImage`` made once for the size it is drawn at: the helper process that draws the launch
screen (``launch_motion``) has no QGuiApplication, so no pixmaps and no fonts. No application imports at
module level: it runs before the heavy imports.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

# ---- 兔白 ---------------------------------------------------------------------------
HOOK = (274.0, 22.0)                 # where the playhead holds her key ring, on her picture
FEET = (282.0, 660.0)
EAR_DEGREES = 15.0


def bunny_folder() -> Path:
    from ..runtime_paths import detect_install_root
    return detect_install_root() / 'assets' / 'mascot' / 'bunny'


class Bunny:
    """She in six pictures (``scripts/build_launch_bunny.py``), her ears free to swing."""

    def __init__(self, folder: Path, device_height: float):
        from PySide6.QtCore import QRect, QSize, Qt
        from PySide6.QtGui import QImage
        data = json.loads((folder / 'launch.json').read_text('utf-8'))
        sheet = QImage(str(folder / 'launch.png'))
        if sheet.isNull():
            raise OSError(str(folder / 'launch.png'))
        self.size = tuple(data['size'])
        self.pivots = data['pivots']
        self.parts = {}
        factor = min(1.0, device_height / self.size[1])
        for name, part in data['parts'].items():
            image = sheet.copy(QRect(*part['sheet']))
            if factor < 1.0:
                image = image.scaled(QSize(max(1, round(image.width() * factor)), max(1, round(image.height() * factor))),
                                     Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            self.parts[name] = (image, (*part['at'], *part['sheet'][2:]))

    def picture(self, width: float, height: float, ratio: float):
        """Her at rest, ``width`` x ``height`` logical px: what the last frame of the launch screen shows."""
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage, QPainter
        image = QImage(round(width * ratio), round(height * ratio), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.scale(ratio, ratio)
            self.draw(painter, FEET[0] * height / self.size[1], FEET[1] * height / self.size[1], height)
        image.setDevicePixelRatio(ratio)
        return image

    def draw(self, painter, x: float, y: float, height: float, *, hold=FEET, angle: float = 0.0, ears: float = 0.0,
             blink: bool = False, mouth: bool = False, stretch: float = 0.0) -> None:
        """Her point ``hold`` at (x, y); ``angle`` in radians, ``ears`` -1..1, ``stretch`` < 0 squashes her."""
        from PySide6.QtCore import QRectF
        scale = height / self.size[1]
        painter.save()
        painter.translate(x, y)
        painter.rotate(math.degrees(angle))
        painter.scale(scale * (1 - stretch), scale * (1 + stretch))
        painter.translate(-hold[0], -hold[1])

        def part(name):
            image, place = self.parts[name]
            painter.drawImage(QRectF(*place), image)

        part('back')
        for side in ('left', 'right'):
            px, py = self.pivots[side]
            painter.save()
            painter.translate(px, py)
            painter.rotate(max(-1.0, min(1.0, ears)) * EAR_DEGREES)
            painter.translate(-px, -py)
            part(side)
            painter.restore()
        part('front')
        if blink:
            part('blink')
        if mouth:
            part('open')
        painter.restore()


# ---- covers ---------------------------------------------------------------------------
CELL = (480, 270)                    # one kept cover
MOST = 5                             # the timeline has five pictures
KEPT, KEPT_OF = 'covers.jpg', 'covers.json'
STUDIO_FOLDER = 'SubtitleStudioPreview'         # projects.studio_project.STUDIO_DATA_DIRNAME, a heavy import


def cover_of(record: dict) -> Path | None:
    """The cover the project library shows for ``record``; None when there is none."""
    value = str(record.get('path') or '')
    if not value:
        return None
    project = Path(value)
    canonical = project.parent / 'preview' / 'project-cover.jpg'
    if canonical.is_file():
        return canonical
    text = str(record.get('cover_path') or '')
    if not text:
        return None
    cover = Path(text) if Path(text).is_absolute() else project.parent / text
    return cover if cover.is_file() else None


def recent_records(settings: Path) -> list:
    try:
        payload = json.loads(settings.read_text('utf-8'))
        rows = payload.get('recent_projects', []) if isinstance(payload, dict) else []
    except (OSError, ValueError, TypeError):
        return []
    return [row for row in rows if isinstance(row, dict)]


def settings_file() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / STUDIO_FOLDER / 'settings.json'


def _on_this_computer(path: str) -> bool:
    """A drive that answers at once; a network folder may keep the start waiting."""
    import ctypes
    root = os.path.splitdrive(path)[0]
    return bool(root) and not root.startswith('\\\\') and ctypes.windll.kernel32.GetDriveTypeW(root + '\\') == 3


def read_cover(path: Path):
    """``path`` filling one cell, or a null image."""
    from PySide6.QtCore import QRect, QSize, Qt
    from PySide6.QtGui import QImage, QImageReader
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size, cell = reader.size(), QSize(*CELL)
    if size.isValid():
        reader.setScaledSize(size.scaled(cell, Qt.AspectRatioMode.KeepAspectRatioByExpanding))
    image = reader.read()
    if image.isNull():
        return QImage()
    if not size.isValid():
        image = image.scaled(cell, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    at = QRect((image.width() - cell.width()) // 2, (image.height() - cell.height()) // 2, cell.width(), cell.height())
    return image.copy(at).convertToFormat(QImage.Format.Format_RGB32)


def _strip(images):
    from PySide6.QtGui import QImage, QPainter
    strip = QImage(CELL[0] * len(images), CELL[1], QImage.Format.Format_RGB32)
    with QPainter(strip) as painter:
        for index, image in enumerate(images):
            painter.drawImage(index * CELL[0], 0, image)
    return strip


def split(strip) -> list:
    from PySide6.QtCore import QRect
    if strip.isNull() or strip.height() != CELL[1]:
        return []
    return [strip.copy(QRect(index * CELL[0], 0, *CELL)) for index in range(min(MOST, strip.width() // CELL[0]))]


def keep(directory: Path, settings: Path | None = None) -> int:
    """Keep small copies of the last projects' covers for the next start; how many. Any thread."""
    found, seen = [], set()
    for record in recent_records(settings or settings_file()):
        try:
            path = cover_of(record)
            state = path.stat() if path else None
        except OSError:
            continue
        if path is None or str(path).lower() in seen:
            continue
        seen.add(str(path).lower())
        found.append((path, [str(path), state.st_mtime_ns, state.st_size]))
        if len(found) == MOST:
            break
    of = [stamp for _path, stamp in found]
    try:
        if json.loads((directory / KEPT_OF).read_text('utf-8')) == of and (not of or (directory / KEPT).is_file()):
            return len(of)
    except (OSError, ValueError):
        pass
    images = [image for image in (read_cover(path) for path, _stamp in found) if not image.isNull()]
    directory.mkdir(parents=True, exist_ok=True)
    if images:
        part = directory / 'covers.tmp.jpg'
        if not _strip(images).save(str(part), 'JPG', 88):
            return 0
        os.replace(part, directory / KEPT)
    else:
        (directory / KEPT).unlink(missing_ok=True)
    part = directory / 'covers.tmp.json'
    part.write_text(json.dumps(of), 'utf-8')
    os.replace(part, directory / KEPT_OF)
    return len(images)


def covers(directory: Path) -> list:
    """The kept covers. The first start of a version that keeps them looks at the projects itself."""
    from PySide6.QtGui import QImage
    if (directory / KEPT_OF).is_file():
        path = directory / KEPT
        return split(QImage(str(path))) if path.is_file() else []
    found = []
    for record in recent_records(settings_file()):
        try:
            if _on_this_computer(str(record.get('path') or '')) and (path := cover_of(record)):
                image = read_cover(path)
                if not image.isNull():
                    found.append(image)
        except OSError:
            continue
        if len(found) == MOST:
            break
    return found


def save_covers(images, folder: str) -> None:
    if images:
        _strip(images).save(os.path.join(folder, 'covers.bmp'), 'BMP')


def load_covers(folder: str) -> list:
    from PySide6.QtGui import QImage
    path = os.path.join(folder, 'covers.bmp')
    return split(QImage(path)) if os.path.isfile(path) else []


# ---- drawings that stand in for a cover ---------------------------------------------------
def scene(kind: int, width: int, height: int, colors: dict):
    """A flat little shot in the theme's colours: 0 hills, 1 a town, 2 the sea at night, 3 rays."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
    image = QImage(max(1, width), max(1, height), QImage.Format.Format_ARGB32_Premultiplied)
    wide = 100.0 * width / max(1, height)
    c = {name: QColor(colors[name]) for name in ('pale', 'theme', 'rose', 'first', 'deep', 'dusk')}
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(height / 100.0, height / 100.0)
        painter.setPen(Qt.PenStyle.NoPen)

        def round_hill(x, y, rx, ry, colour):
            painter.setBrush(colour)
            painter.drawEllipse(QPointF(x, y), rx, ry)

        ground = {0: 'pale', 1: 'rose', 2: 'deep', 3: 'theme'}[kind]
        painter.fillRect(QRectF(0, 0, wide + 1, 101), c[ground])
        if kind == 0:
            round_hill(wide * .74, 34, 17, 17, c['rose'])
            round_hill(wide * .2, 112, wide * .42, 44, c['theme'])
            round_hill(wide * .82, 122, wide * .48, 50, c['deep'])
        elif kind == 1:
            for index in range(math.ceil(wide / 15) + 1):
                tall = 26 + (index * 37) % 41
                left = index * 15 - 6
                painter.fillRect(QRectF(left, 100 - tall, 13.5, tall), c['first'] if index % 2 else c['dusk'])
                for row in range(tall // 11 - 1):
                    for side in range(2):
                        if (index * 7 + row * 3 + side) % 3:
                            painter.fillRect(QRectF(left + 3 + side * 5, 106 - tall + row * 11, 2.6, 4.6), c['pale'])
        elif kind == 2:
            round_hill(wide * .24, 30, 13, 13, c['pale'])
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for row in range(4):
                wave = QPainterPath()
                x = -10.0
                while x <= wide + 10:
                    point = QPointF(x, 62 + row * 12 + math.sin(x * .12 + row * 1.7) * 3)
                    wave.moveTo(point) if x == -10.0 else wave.lineTo(point)
                    x += 3
                line = QColor(c['theme'])
                line.setAlphaF(.95 - row * .12)
                painter.setPen(QPen(line, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawPath(wave)
        else:
            light = QColor(c['pale'])
            light.setAlphaF(.28)
            painter.setBrush(light)
            for index in range(7):
                painter.save()
                painter.translate(wide / 2, 50)
                painter.rotate(index * 360 / 7 + 9)
                ray = QPainterPath()
                ray.moveTo(0, 0)
                ray.lineTo(wide, -wide * .2)
                ray.lineTo(wide, wide * .2)
                painter.drawPath(ray)
                painter.restore()
    return image


def filled(image, width: int, height: int):
    """``image`` filling exactly ``width`` x ``height`` pixels."""
    from PySide6.QtCore import QRect, QSize, Qt
    size = QSize(max(1, width), max(1, height))
    big = image.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    return big.copy(QRect((big.width() - size.width()) // 2, (big.height() - size.height()) // 2, size.width(), size.height()))


def rounded(image, radius: float):
    """``image`` with round corners (``radius`` in its pixels)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QBrush, QImage, QPainter
    out = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    with QPainter(out) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(image))
        painter.drawRoundedRect(QRectF(out.rect()), radius, radius)
    return out


def track_sign(painter, name: str, x: float, y: float, colour, hole) -> None:
    """The sign in front of a track, 26 wide, its middle at (x, y): captions, pictures or sound."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPainterPath, QPen
    painter.save()
    painter.translate(x, y)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    if name == 'sound':
        body = QPainterPath()
        body.addRoundedRect(QRectF(-13, -4.5, 7, 9), 1.5, 1.5)
        horn = QPainterPath()
        horn.moveTo(-8, -4)
        horn.lineTo(-1, -10)
        horn.lineTo(-1, 10)
        horn.lineTo(-8, 4)
        painter.drawPath(body.united(horn))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(colour, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for radius in (5.0, 10.0):
            painter.drawArc(QRectF(-radius + 1, -radius, 2 * radius, 2 * radius), -48 * 16, 96 * 16)
        painter.restore()
        return
    painter.drawRoundedRect(QRectF(-13, -10, 26, 20), 3.5, 3.5)
    if name == 'picture':
        painter.setBrush(hole)
        for side in (-10.6, 7.6):
            for row in (-7.2, -1.5, 4.2):
                painter.drawRoundedRect(QRectF(side, row, 3, 3), .8, .8)
        painter.drawRoundedRect(QRectF(-5.6, -7.2, 11.2, 6), 1, 1)
        painter.drawRoundedRect(QRectF(-5.6, 1.2, 11.2, 6), 1, 1)
    else:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(hole, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for middle in (-5.2, 4.8):
            painter.drawArc(QRectF(middle - 3.4, -3.8, 7.2, 7.6), 50 * 16, 260 * 16)
    painter.restore()


__all__ = ['Bunny', 'CELL', 'FEET', 'HOOK', 'bunny_folder', 'cover_of', 'covers', 'filled', 'keep', 'load_covers',
           'rounded', 'save_covers', 'scene', 'track_sign']
