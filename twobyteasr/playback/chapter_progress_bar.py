"""章节进度条: a segmented progress bar laid over the picture that moves with playback.

2026-12-09 (user): the project carries one setting, ``project.studio_state['chapter_bar']``
(absent: no bar, which is what every older project and older app version means). The preview
compositor (``video_composition_worker``, ``video_compositor``) and the export raster
(``video_export._compose_frames``, ``effect_frames``) all call ``paint_on`` here, after the clips
and before the captions, so what is exported is what was previewed.

Lengths are pixels of a 1080-line picture and scale with the picture's height; times are
project (timeline) milliseconds. An animated playhead picture (GIF, WebP) picks its frame from
the same project time, so a frame shows the same picture in the preview and in the export.

2026-12-09 (user, second round): whole looks, not only sizes and colours. Segment shapes, stripe /
outline fills, a glow, a plate colour, pictures for the unplayed and played parts, a text or emoji
playhead and the app's own 兔白 picture (``builtin:bunny``). Every new key has a default that
draws exactly what the bar drew before, so a project saved earlier looks the same.

2026-12-15 (user): an AI design draws its own track, played side, playhead and plate
(``studio/chapter_bar_art``). They are ordinary picture settings here; ``plate_image`` and
``title_outline`` are new, and an app that does not know them draws the rest of the look.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import OrderedDict
import json
import math
from pathlib import Path
import threading
import time
import uuid

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QImageReader, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF, QRadialGradient)

KEY = 'chapter_bar'
POSITIONS = ('bottom', 'top', 'custom')
TITLE_MODES = ('above', 'inside', 'current', 'none')
PLAYHEADS = ('dot', 'line', 'capsule', 'triangle', 'image', 'text', 'none')
SHAPES = ('round', 'slant', 'arrow', 'beads')
FILLS = ('solid', 'stripes', 'outline')
IMAGE_FITS = ('stretch', 'tile')
IMAGE_KEYS = ('playhead_image', 'track_image', 'played_image', 'plate_image')
DRAWN = 'art-'          # how the pictures an AI design drew are named (``studio/chapter_bar_art``)
# Pictures that come with the app: stored by name, so a project opens the same on any machine.
BUILTIN_IMAGES = {'builtin:bunny': ('assets', 'mascot', 'bunny', 'bunny_face.png')}
PLATES = ('none', 'tint', 'glass')
IMAGE_FILTER = '图片 (*.png *.webp *.gif)'
DEFAULT_FONT = 'Source Han Sans SC'
DEFAULT = dict(
    enabled=False, chapters=[],
    position='bottom', edge=40, y=90, margin=64, height=10, radius=5, gap=6,
    plate='tint', plate_opacity=35, shadow=True,
    track='#ffffff', track_opacity=30, played='#ff5c8a', played_end='', current='#ffd166',
    title_mode='above', title_size=26, title_font='', title_color='#ffffff',
    playhead='dot', playhead_color='#ffffff', playhead_size=22, playhead_offset=0, playhead_image='',
    shape='round', fill='solid', outline='', outline_width=2, glow=0, plate_color='#000000',
    track_image='', played_image='', image_fit='stretch', playhead_text='★', look='',
    plate_image='', title_outline='',
    avoid_captions=False,
)
# What a look sets; where the bar sits (and its chapters) stays the user's.
# 2026-12-10 (章节向导): ``avoid_captions`` — the wizard keeps the bar clear of the captions by
# choosing ``edge`` / ``y`` (``chapter_bar_placement``); drawing never reads it, so the preview and
# every export draw the same stored place. Each chapter may carry a one-line ``summary`` (shown in
# the wizard only). Both are optional: an older project (and an older app saving one) means neither.
PLACE_KEYS = ('enabled', 'chapters', 'position', 'edge', 'y', 'margin', 'avoid_captions')
LOOK_KEYS = tuple(key for key in DEFAULT if key not in PLACE_KEYS)
SUMMARY_LIMIT = 80
# name: (low, high) in the setting's own unit
_RANGES = dict(edge=(0, 400), y=(0, 100), margin=(0, 600), height=(2, 80), radius=(0, 40), gap=(0, 60),
               plate_opacity=(0, 100), track_opacity=(0, 100), title_size=(10, 120), playhead_size=(6, 200),
               playhead_offset=(-300, 300), outline_width=(0, 12), glow=(0, 100))
_COLORS = ('track', 'played', 'current', 'title_color', 'playhead_color', 'plate_color')


def _number(value, fallback, low, high):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if number != number:            # NaN
        return fallback
    return max(low, min(high, round(number, 3)))


def _colour(value, fallback):
    value = str(value or '')
    return value if value and QColor.isValidColorName(value) else fallback


def clean_chapters(rows) -> list[dict]:
    """Sorted, non-overlapping chapters with whole-millisecond bounds; empty or broken rows go."""
    chapters = []
    for row in rows if isinstance(rows, (list, tuple)) else ():
        if not isinstance(row, dict):
            continue
        try:
            start, end = int(round(float(row.get('start_ms', 0)))), int(round(float(row.get('end_ms', 0))))
        except (TypeError, ValueError):
            continue
        start = max(0, start)
        if end <= start:
            continue
        chapter = dict(id=str(row.get('id') or uuid.uuid4().hex[:12]), start_ms=start, end_ms=end,
                       title=str(row.get('title') or ''))
        if row.get('color') and QColor.isValidColorName(str(row['color'])):
            chapter['color'] = str(row['color'])
        summary = ' '.join(str(row.get('summary') or '').split())[:SUMMARY_LIMIT]
        if summary:
            chapter['summary'] = summary
        chapters.append(chapter)
    chapters.sort(key=lambda chapter: (chapter['start_ms'], chapter['end_ms']))
    kept = []
    for chapter in chapters:
        if kept and chapter['start_ms'] < kept[-1]['end_ms']:
            chapter['start_ms'] = kept[-1]['end_ms']
            if chapter['end_ms'] <= chapter['start_ms']:
                continue
        kept.append(chapter)
    return kept


def normalized(value) -> dict:
    """A complete setting from whatever a project file holds; anything odd falls back to the default."""
    value = value if isinstance(value, dict) else {}
    setting = dict(DEFAULT)
    setting['enabled'] = bool(value.get('enabled', False))
    setting['chapters'] = clean_chapters(value.get('chapters'))
    for name, choices in (('position', POSITIONS), ('title_mode', TITLE_MODES), ('playhead', PLAYHEADS),
                          ('plate', PLATES), ('shape', SHAPES), ('fill', FILLS), ('image_fit', IMAGE_FITS)):
        setting[name] = value.get(name) if value.get(name) in choices else DEFAULT[name]
    for name, (low, high) in _RANGES.items():
        setting[name] = _number(value.get(name), DEFAULT[name], low, high)
    for name in _COLORS:
        setting[name] = _colour(value.get(name), DEFAULT[name])
    setting['played_end'] = _colour(value.get('played_end'), '')
    setting['outline'] = _colour(value.get('outline'), '')
    setting['title_outline'] = _colour(value.get('title_outline'), '')
    setting['shadow'] = bool(value.get('shadow', DEFAULT['shadow']))
    setting['avoid_captions'] = bool(value.get('avoid_captions', False))
    setting['title_font'] = str(value.get('title_font') or '')
    for name in IMAGE_KEYS:
        setting[name] = str(value.get(name) or '')
    text = str(value.get('playhead_text') if value.get('playhead_text') is not None else DEFAULT['playhead_text'])
    setting['playhead_text'] = text.strip()[:8] or DEFAULT['playhead_text']
    setting['look'] = str(value.get('look') or '')[:60]
    return setting


def image_path(value) -> Path | None:
    """The file behind a picture setting: a path, or one of the app's own pictures by name."""
    value = str(value or '')
    if not value:
        return None
    if value in BUILTIN_IMAGES:
        return _install_root().joinpath(*BUILTIN_IMAGES[value])
    return Path(value)


_ROOT: list[Path] = []


def _install_root() -> Path:
    if not _ROOT:
        from ..runtime_paths import detect_install_root
        _ROOT.append(detect_install_root())
    return _ROOT[0]


def image_missing(value) -> bool:
    path = image_path(value)
    return path is not None and not path.is_file()


def of_project(project) -> dict:
    state = getattr(project, 'studio_state', None) or {}
    return normalized(state.get(KEY))


def shows(setting) -> bool:
    """False when there is nothing to draw: callers keep their fast paths."""
    return bool(setting) and bool(setting.get('enabled')) and bool(setting.get('chapters'))


def for_graph(graph):
    """The export graph's bar (``video_export.capture_video_graph``), or None."""
    setting = normalized((graph or {}).get(KEY))
    return setting if shows(setting) else None


def follow_film(state, moved_to):
    """Chapters go with the film: ``moved_to(ms)`` is where an edit takes a moment. One that is left without a length goes."""
    setting = state.get(KEY)
    chapters = clean_chapters(setting.get('chapters')) if isinstance(setting, dict) else []
    after = [dict(row, start_ms=moved_to(row['start_ms']), end_ms=moved_to(row['end_ms'])) for row in chapters]
    if after != chapters:
        state[KEY] = dict(setting, chapters=[row for row in after if row['start_ms'] < row['end_ms']])


# ---- chapters from the timeline

def from_markers(markers, duration_ms) -> list[dict]:
    """A chapter starts at every timeline marker; before the first one there is an opening chapter."""
    times = sorted({int(marker.time_ms): marker for marker in markers if 0 <= int(marker.time_ms) < duration_ms}.items())
    if not times or duration_ms <= 0:
        return []
    bounds = [(time, marker.label or '') for time, marker in times]
    if bounds[0][0] > 0:
        bounds.insert(0, (0, '开场'))
    chapters = []
    for index, (start, label) in enumerate(bounds):
        end = bounds[index + 1][0] if index + 1 < len(bounds) else int(duration_ms)
        chapters.append(dict(id=uuid.uuid4().hex[:12], start_ms=start, end_ms=end,
                             title=label if label and label != '标记' else f'第 {index + 1} 章'))
    return clean_chapters(chapters)


def from_cuts(cut_ms, duration_ms) -> list[dict]:
    """One chapter per piece between the main track's cuts."""
    points = sorted({0, *(int(time) for time in cut_ms if 0 < int(time) < duration_ms)})
    if duration_ms <= 0:
        return []
    return clean_chapters([dict(id=uuid.uuid4().hex[:12], start_ms=start,
                                end_ms=points[index + 1] if index + 1 < len(points) else int(duration_ms),
                                title=f'第 {index + 1} 章') for index, start in enumerate(points)])


def main_track_cuts(project) -> list[int]:
    """Where clips start and end on the bottom enabled video track (V1 in the usual layout)."""
    tracks = [track for track in getattr(project, 'video_tracks', ()) if track.enabled and track.clips]
    if not tracks:
        return []
    base = min(tracks, key=lambda track: (track.z_index, str(track.id)))
    times = set()
    for clip in base.clips:
        if clip.enabled:
            times.update((int(clip.timeline_in_ms), int(clip.timeline_out_ms)))
    return sorted(times)


# ---- geometry

def has_skin(setting) -> bool:
    """The bar itself is a picture (not only its playhead or its plate)."""
    return bool(setting.get('track_image') or setting.get('played_image'))


class Layout:
    """Where every part goes on a ``width`` x ``height`` picture (also used for hit testing)."""

    def __init__(self, setting, width, height):
        self.setting, self.width, self.height = setting, float(width), float(height)
        scale = self.scale = max(1e-3, self.height / 1080.)
        chapters = setting['chapters']
        self.t0 = chapters[0]['start_ms']
        self.t1 = max(chapter['end_ms'] for chapter in chapters)
        margin = min(setting['margin'] * scale, self.width * .45)
        self.x0, self.x1 = margin, max(margin + 1., self.width - margin)
        self.thickness = max(1., setting['height'] * scale)
        mode = setting['title_mode']
        self.font_px = max(6., setting['title_size'] * scale)
        title_room = self.font_px * 1.5 if mode in ('above', 'current') else 0.
        # The chapter playing is a fifth taller each way; on a thick drawn bar that reached into the titles.
        self.title_lift = max(0., self.thickness * .2 - 4 * scale) if title_room and has_skin(setting) else 0.
        title_room += self.title_lift
        if setting['position'] == 'top':
            top = setting['edge'] * scale + title_room
        elif setting['position'] == 'custom':
            top = self.height * setting['y'] / 100. - self.thickness / 2
        else:
            top = self.height - setting['edge'] * scale - self.thickness
        self.top = max(0., min(self.height - self.thickness, top))
        self.middle = self.top + self.thickness / 2
        gap = setting['gap'] * scale
        self.segments = []
        for index, chapter in enumerate(chapters):
            left, right = self.x_at(chapter['start_ms']), self.x_at(chapter['end_ms'])
            if index > 0 and chapters[index - 1]['end_ms'] >= chapter['start_ms']:
                left += gap / 2
            if index + 1 < len(chapters) and chapters[index + 1]['start_ms'] <= chapter['end_ms']:
                right -= gap / 2
            if right - left < 1.:
                middle = (left + right) / 2
                left, right = middle - .5, middle + .5
            self.segments.append((chapter, left, right))
        self.title_room = title_room

    def x_at(self, time_ms) -> float:
        span = max(1, self.t1 - self.t0)
        return self.x0 + (min(max(time_ms, self.t0), self.t1) - self.t0) / span * (self.x1 - self.x0)

    def current(self, time_ms):
        """Index of the chapter playing at ``time_ms``, or None between or outside chapters."""
        starts = [chapter['start_ms'] for chapter, _, _ in self.segments]
        index = bisect_right(starts, time_ms) - 1
        if index >= 0 and time_ms < self.segments[index][0]['end_ms']:
            return index
        return None

    def bounds(self) -> QRectF:
        """The area the bar can paint (plate, titles and playhead included)."""
        scale, setting = self.scale, self.setting
        reach = max(self.thickness * .9, setting['playhead_size'] * scale * 1.2 + abs(setting['playhead_offset']) * scale)
        pad = 24 * scale            # the plate's own margin and its shadow's widest stroke
        top = min(self.top - self.title_room, self.middle - reach) - pad
        bottom = max(self.top + self.thickness, self.middle + reach) + pad
        return QRectF(self.x0 - pad - reach, top, self.x1 - self.x0 + 2 * (pad + reach), bottom - top)

    def boundary_at(self, x, slack) -> int | None:
        """The chapter whose right edge (shared with the next chapter) is within ``slack`` of ``x``."""
        for index in range(len(self.segments) - 1):
            if abs(self.x_at(self.segments[index][0]['end_ms']) - x) <= slack:
                return index
        return None


# ---- the playhead picture

_FRAMES: dict[tuple[str, float], tuple[list[tuple[int, QImage]], int]] = {}
_FRAMES_LOCK = threading.Lock()


_IDENTITIES: dict[str, tuple[float, tuple | None]] = {}


def _identity(path):
    """(resolved path, modified time) of a picture, asked of the disk at most once a second: on every
    frame it cost 2-5 ms on a network drive (2026-12-09). A replaced file still shows within a second."""
    text, now = str(path), time.monotonic()
    found = _IDENTITIES.get(text)
    if found is not None and now - found[0] < 1.:
        return found[1]
    file = Path(text)
    try:
        key = (str(file.resolve()), file.stat().st_mtime)
    except OSError:
        key = None
    if len(_IDENTITIES) > 64:
        _IDENTITIES.clear()
    _IDENTITIES[text] = (now, key)
    return key


def playhead_frames(path):
    """[(start_ms, picture)] and the loop length of a PNG / WebP / GIF; ([], 0) when unreadable."""
    key = _identity(path)
    if key is None:
        return [], 0
    file = Path(path)
    with _FRAMES_LOCK:
        if key in _FRAMES:
            return _FRAMES[key]
    reader = QImageReader(str(file))
    reader.setDecideFormatFromContent(True)
    frames, clock = [], 0
    while len(frames) < 600:
        image = reader.read()
        if image.isNull():
            break
        frames.append((clock, image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)))
        clock += max(20, reader.nextImageDelay() or 100)
        if not reader.supportsAnimation() or not reader.canRead():
            break
    result = (frames, clock if len(frames) > 1 else 0)
    with _FRAMES_LOCK:
        if len(_FRAMES) > 16:
            _FRAMES.clear()
        _FRAMES[key] = result
    return result


_SCALED: OrderedDict = OrderedDict()
_SCALED_LOCK = threading.Lock()
_SCALED_BYTES = 48 << 20


def _scaled(picture: QImage, wide, tall) -> QImage:
    """``picture`` at the size it is drawn, made once: scaling a large picture on every frame took
    12 ms (2026-12-09, measured with the 兔白 picture), more than a 60 fps frame has."""
    size = (max(1, round(wide)), max(1, round(tall)))
    key = (picture.cacheKey(), *size)
    with _SCALED_LOCK:
        found = _SCALED.get(key)
        if found is not None:
            _SCALED.move_to_end(key)
            return found
    made = picture.scaled(*size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    with _SCALED_LOCK:
        _SCALED[key] = made
        total = sum(image.sizeInBytes() for image in _SCALED.values())
        while len(_SCALED) > 1 and total > _SCALED_BYTES:
            _old, dropped = _SCALED.popitem(last=False)
            total -= dropped.sizeInBytes()
    return made


def playhead_picture(path, time_ms):
    frames, loop = playhead_frames(path)
    if not frames:
        return None
    if loop <= 0:
        return frames[0][1]
    phase = int(time_ms) % loop
    return frames[bisect_right([start for start, _ in frames], phase) - 1][1]


# ---- painting

_FONTS_READY = []


def _font(setting, pixels) -> QFont:
    if not _FONTS_READY:
        try:
            from ..design.font_warmup import register_bundled_fonts
            register_bundled_fonts()
        except Exception:  # noqa: BLE001 - a system font draws the titles then
            pass
        _FONTS_READY.append(True)
    font = QFont(setting['title_font'] or DEFAULT_FONT)
    font.setPixelSize(max(6, round(pixels)))
    font.setWeight(QFont.Weight.Medium)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def _with_alpha(colour, percent) -> QColor:
    colour = QColor(colour)
    colour.setAlphaF(max(0., min(1., colour.alphaF() * percent / 100.)))
    return colour


def _rounded(rect: QRectF, radius) -> QPainterPath:
    path = QPainterPath()
    radius = max(0., min(radius, rect.height() / 2, rect.width() / 2))
    path.addRoundedRect(rect, radius, radius)
    return path


def _soft_shadow(painter, path: QPainterPath, scale, strength=.32):
    """A blurred-looking shadow from a few widening translucent copies (identical on every machine)."""
    painter.save()
    shifted = path.translated(0, 2.2 * scale)
    steps = 5
    for step in range(steps, 0, -1):
        # Wide strokes first; where they overlap near the edge the shadow is darker.
        outline = QPen(QColor(0, 0, 0, round(255 * strength / (steps + 2))), step * 3.2 * scale)
        outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(shifted, outline)
    painter.fillPath(shifted, QColor(0, 0, 0, round(255 * strength * .7)))
    painter.restore()


def _plate_path(layout, setting):
    scale = layout.scale
    pad = 14 * scale
    top = layout.top - layout.title_room - pad * .7
    if setting['title_mode'] == 'inside':
        top = layout.top - pad
    bottom = layout.top + layout.thickness + pad
    if setting['playhead'] == 'triangle':
        bottom += setting['playhead_size'] * scale * .7 + 2 * scale
    rect = QRectF(layout.x0 - pad, top, layout.x1 - layout.x0 + 2 * pad, bottom - top)
    return rect, _rounded(rect, min(rect.height() / 2, 18 * scale + setting['radius'] * scale))


def _plate_glass(painter, canvas, layout, setting):
    """Frosted glass: the picture behind the plate, shrunk and blown up again (a cheap blur). Every frame."""
    if canvas is None or canvas.isNull():
        return
    rect, path = _plate_path(layout, setting)
    area = rect.toAlignedRect().intersected(canvas.rect())
    if area.isEmpty():
        return
    small = canvas.copy(area).scaled(max(1, area.width() // 12), max(1, area.height() // 12),
                                     Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter.save()
    painter.setClipPath(path)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(QRectF(area), small)
    painter.restore()


def _plate_face(painter, layout, setting, shadow):
    """The plate except the glass's live picture: its shadow (``shadow``) or its face (tint, shine, border)."""
    scale = layout.scale
    rect, path = _plate_path(layout, setting)
    if shadow:
        if setting['shadow']:
            _soft_shadow(painter, path, scale)
        return
    opacity = setting['plate_opacity']
    if setting['plate'] == 'glass':
        painter.fillPath(path, QColor(255, 255, 255, round(2.2 * opacity)))
        shine = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        shine.setColorAt(0, QColor(255, 255, 255, 46))
        shine.setColorAt(.5, QColor(255, 255, 255, 8))
        shine.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillPath(path, QBrush(shine))
        painter.strokePath(path, QPen(QColor(255, 255, 255, 70), max(1., 1.2 * scale)))
    elif setting['plate'] == 'tint':
        tint = QColor(setting['plate_color'])
        tint.setAlpha(round(2.55 * opacity))
        painter.fillPath(path, tint)


def _plate_art(painter, layout, setting):
    """A drawn plate: its two ends (each as wide as the picture is tall) keep their shape, the middle stretches."""
    picture = _picture_of(setting['plate_image'])
    if picture is None or picture.width() <= 0 or picture.height() <= 0:
        return
    rect, _path = _plate_path(layout, setting)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    unit = rect.height() / picture.height()
    if picture.width() <= 2 * picture.height() or rect.width() <= 2 * rect.height():
        painter.drawImage(rect, _scaled(picture, rect.width(), rect.height()))
    else:
        whole = _scaled(picture, picture.width() * unit, rect.height())
        end, tall = min(whole.height(), whole.width() // 2 - 1), whole.height()
        left, right = round(rect.left()), round(rect.right())
        top, height = round(rect.top()), round(rect.height())
        for at, wide, source in ((left, height, QRectF(0, 0, end, tall)),
                                 (left + height, right - left - 2 * height, QRectF(end, 0, whole.width() - 2 * end, tall)),
                                 (right - height, height, QRectF(whole.width() - end, 0, end, tall))):
            painter.drawImage(QRectF(at, top, wide, height), whole, source)
    painter.restore()


def _played_brush(setting, layout, chapter):
    if chapter.get('color'):
        return QBrush(QColor(chapter['color']))
    if setting['played_end']:
        gradient = QLinearGradient(QPointF(layout.x0, 0), QPointF(layout.x1, 0))
        gradient.setColorAt(0, QColor(setting['played']))
        gradient.setColorAt(1, QColor(setting['played_end']))
        return QBrush(gradient)
    return QBrush(QColor(setting['played']))


def _text(painter, rect: QRectF, text, font, colour, align, scale, opacity=1., outline=''):
    metrics = QFontMetricsF(font)
    shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0., rect.width()))
    if not shown:
        return
    painter.save()
    painter.setFont(font)
    painter.setOpacity(opacity)
    if outline:
        centred = bool(align & Qt.AlignmentFlag.AlignHCenter)
        x = rect.center().x() - metrics.horizontalAdvance(shown) / 2 if centred else rect.left()
        y = (rect.center().y() + (metrics.ascent() - metrics.descent()) / 2 if centred
             else rect.bottom() - metrics.descent())
        letters = QPainterPath()
        letters.addText(QPointF(x, y), font, shown)
        edge = QPen(QColor(outline), max(1.5, font.pixelSize() * .18))
        edge.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(letters, edge)
        painter.fillPath(letters, QColor(colour))
        painter.restore()
        return
    painter.setPen(QColor(0, 0, 0, 150))
    painter.drawText(rect.translated(0, max(1., 1.4 * scale)), align, shown)
    painter.setPen(QColor(colour))
    painter.drawText(rect, align, shown)
    painter.restore()


def _titles(painter, layout, setting, current):
    mode = setting['title_mode']
    if mode == 'none':
        return
    scale = layout.scale
    font = _font(setting, layout.font_px)
    colour, edge = setting['title_color'], setting['title_outline']
    if mode == 'inside':
        inside = QFont(font)
        inside.setPixelSize(max(6, round(min(layout.font_px, layout.thickness * .78))))
        for index, (chapter, left, right) in enumerate(layout.segments):
            box = QRectF(left + 6 * scale, layout.top, right - left - 12 * scale, layout.thickness)
            _text(painter, box, chapter['title'], inside, colour, Qt.AlignmentFlag.AlignCenter, scale, outline=edge)
        return
    line = QRectF(0, layout.top - layout.title_room, 0, layout.title_room - layout.title_lift - 4 * scale)
    if mode == 'current':
        if current is None:
            return
        chapter, left, right = layout.segments[current]
        width = QFontMetricsF(font).horizontalAdvance(chapter['title']) + 2 * scale
        width = min(width, layout.x1 - layout.x0)
        middle = (left + right) / 2
        left = max(layout.x0, min(layout.x1 - width, middle - width / 2))
        _text(painter, QRectF(left, line.top(), width, line.height()), chapter['title'], font, colour,
              Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, scale, outline=edge)
        return
    for index, (chapter, left, right) in enumerate(layout.segments):
        box = QRectF(left, line.top(), right - left, line.height())
        _text(painter, box, chapter['title'], font, colour, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
              scale, 1. if index == current else .72, edge)


def _playhead(painter, layout, setting, x, time_ms):
    kind = setting['playhead']
    if kind == 'none':
        return
    scale = layout.scale
    size = setting['playhead_size'] * scale
    y = layout.middle + setting['playhead_offset'] * scale
    colour = QColor(setting['playhead_color'])
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    if kind == 'dot':
        glow = QRadialGradient(QPointF(x, y), size)
        glow.setColorAt(0, _with_alpha(colour, 70))
        glow.setColorAt(.45, _with_alpha(colour, 28))
        glow.setColorAt(1, _with_alpha(colour, 0))
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(QPointF(x, y), size, size)
        painter.setBrush(colour)
        painter.drawEllipse(QPointF(x, y), size * .32, size * .32)
    elif kind == 'line':
        width = max(2., 4 * scale)
        rect = QRectF(x - width / 2, y - size / 2, width, size)
        _soft_shadow(painter, _rounded(rect, width / 2), scale, .25)
        painter.setBrush(colour)
        painter.drawRoundedRect(rect, width / 2, width / 2)
    elif kind == 'capsule':
        rect = QRectF(x - size * .75, y - size * .31, size * 1.5, size * .62)
        path = _rounded(rect, rect.height() / 2)
        _soft_shadow(painter, path, scale, .3)
        painter.fillPath(path, colour)
        painter.strokePath(path, QPen(colour.darker(160), max(1., 1.4 * scale)))
    elif kind == 'triangle':
        # Under the bar, pointing up at it: the titles above stay readable.
        apex = layout.top + layout.thickness + 2 * scale + setting['playhead_offset'] * scale
        shape = QPolygonF([QPointF(x - size / 2, apex + size * .7), QPointF(x + size / 2, apex + size * .7),
                           QPointF(x, apex)])
        path = QPainterPath()
        path.addPolygon(shape)
        path.closeSubpath()
        _soft_shadow(painter, path, scale, .3)
        painter.fillPath(path, colour)
    elif kind == 'image':
        source = image_path(setting['playhead_image'])
        picture = playhead_picture(source, time_ms) if source is not None else None
        if picture is not None and picture.height() > 0:
            tall = size
            wide = tall * picture.width() / picture.height()
            scaled = _scaled(picture, wide, tall)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(QRectF(x - wide / 2, y - tall / 2, wide, tall), scaled)
        else:
            painter.setBrush(colour)
            painter.drawEllipse(QPointF(x, y), size * .32, size * .32)
    elif kind == 'text':
        # A character or an emoji (colour emoji keep their own colours; the pen colours the rest).
        font = QFont()
        font.setFamilies([_font(setting, size).family(), 'Segoe UI Emoji', 'Apple Color Emoji', 'Noto Color Emoji'])
        font.setPixelSize(max(6, round(size)))
        font.setWeight(QFont.Weight.Bold)
        box = QRectF(x - size * 1.25, y - size * .75, size * 2.5, size * 1.5)
        painter.setFont(font)
        painter.setPen(QColor(0, 0, 0, 140))
        painter.drawText(box.translated(0, max(1., 1.6 * scale)), Qt.AlignmentFlag.AlignCenter, setting['playhead_text'])
        painter.setPen(colour)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, setting['playhead_text'])
    painter.restore()


def _track(painter, layout, setting, current):
    """The chapters in their unplayed colours (the one playing highlighted and a little thicker)."""
    scale = layout.scale
    if setting['shadow'] and setting['plate'] == 'none':
        whole = QPainterPath()
        for index in range(len(layout.segments)):
            whole.addPath(_segment(layout, setting, index, None))
        _soft_shadow(painter, whole, scale, .28)
    track = _with_alpha(setting['track'], setting['track_opacity'])
    highlight = _with_alpha(setting['current'], max(45, setting['track_opacity']))
    picture = _picture_of(setting['track_image'])
    for index in range(len(layout.segments)):
        path = _segment(layout, setting, index, current)
        colour = highlight if index == current else track
        if picture is not None:
            _fill_picture(painter, path, picture, layout, setting,
                          _with_alpha(setting['current'], 35) if index == current else None,
                          layout.segments[index][1:] if _drawn(setting['track_image']) else None)
        elif setting['fill'] == 'outline':
            strong = _with_alpha(setting['current'] if index == current else setting['track'],
                                 max(70, setting['track_opacity']))
            painter.strokePath(path, QPen(strong, max(1., 2 * scale)))
        else:
            painter.fillPath(path, colour)
        _outline(painter, path, setting, scale)


def _segment(layout, setting, index, current) -> QPainterPath:
    _chapter, left, right = layout.segments[index]
    grow = layout.thickness * .2 if index == current else 0.
    top, bottom = layout.top - grow, layout.top + layout.thickness + grow
    shape, tall, middle = setting.get('shape', 'round'), bottom - top, (top + bottom) / 2
    if shape == 'beads':
        path = QPainterPath()
        radius = tall / 2
        step = max(tall * 1.5, tall + 1.)
        count = max(1, int((right - left - tall) // step) + 1)
        first = (left + right) / 2 - (count - 1) * step / 2
        for bead in range(count):
            path.addEllipse(QPointF(first + bead * step, middle), radius, radius)
        return path
    if shape == 'slant':
        lean = min(tall * .55, (right - left) / 2)
        points = ((left + lean, top), (right, top), (right - lean, bottom), (left, bottom))
    elif shape == 'arrow':
        tip = min(tall * .5, (right - left) / 2)
        notch = tip if index > 0 else 0.
        points = ((left, top), (right - tip, top), (right, middle), (right - tip, bottom), (left, bottom),
                  (left + notch, middle))
    else:
        sharp = not setting['radius'] and has_skin(setting)     # a drawing with square corners keeps them
        return _rounded(QRectF(left, top, right - left, tall), 0. if sharp else setting['radius'] * layout.scale + grow)
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in points]))
    path.closeSubpath()
    return path


def _outline(painter, path, setting, scale):
    if setting.get('outline') and setting.get('outline_width', 0) > 0:
        pen = QPen(QColor(setting['outline']), max(.8, setting['outline_width'] * scale))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(path, pen)


def _picture_of(value):
    """The first frame of a skin picture, or None (no picture, or one that cannot be read)."""
    path = image_path(value)
    if path is None:
        return None
    frames, _loop = playhead_frames(path)
    return frames[0][1] if frames else None


def _drawn(value) -> bool:
    return Path(str(value or '')).name.startswith(DRAWN)


def _fill_picture(painter, path, picture, layout, setting, tint=None, whole=None):
    """``picture`` inside ``path``: stretched over the whole bar (one strip cut into the chapters) or
    repeated at the bar's height. ``tint`` colours the picture only, not the see-through parts of it;
    ``whole`` (left, right) of the chapter: its tiles begin there, and none is cut in two when a
    stretch of at most an eighth does it."""
    if picture.width() <= 0 or picture.height() <= 0:
        return
    if tint is not None:
        area = path.boundingRect().toAlignedRect()
        layer = QImage(area.size(), QImage.Format.Format_ARGB32_Premultiplied)
        layer.fill(Qt.GlobalColor.transparent)
        inner = QPainter(layer)
        inner.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        inner.translate(-area.left(), -area.top())
        _fill_picture(inner, path, picture, layout, setting, whole=whole)
        inner.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        inner.fillRect(area, tint)
        inner.end()
        painter.drawImage(area.topLeft(), layer)
        return
    painter.save()
    painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    top, tall = layout.top - layout.thickness * .2, layout.thickness * 1.4
    if setting['image_fit'] == 'tile':
        wide = max(2. * layout.scale, tall * picture.width() / picture.height())
        x, end, drawn = layout.x0, layout.x1, 0
        if whole is not None:
            x, end = whole
            fitted = (end - x) / max(1, round((end - x) / wide))
            if abs(fitted / wide - 1) <= .125:
                wide = fitted
            end -= .01
        tile = _scaled(picture, wide, tall)
        while x < end and drawn < 4000:
            # On whole pixels: tiles that meet inside a pixel showed the picture behind as a thin line.
            painter.drawImage(QRectF(round(x), round(top), round(x + wide) - round(x), round(tall)), tile)
            x, drawn = x + wide, drawn + 1
    else:
        wide = layout.x1 - layout.x0
        painter.drawImage(QRectF(layout.x0, top, wide, tall), _scaled(picture, wide, tall))
    painter.restore()


def _glow(painter, path, colour, scale, strength):
    """A neon halo: widening translucent strokes of the played colour (no offset, unlike a shadow)."""
    painter.save()
    steps = 6
    for step in range(steps, 0, -1):
        halo = QColor(colour)
        halo.setAlpha(round(255 * strength / (steps + 1)))
        pen = QPen(halo, step * 2.6 * scale)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(path, pen)
    painter.restore()


def _stripes(painter, path, layout):
    """Diagonal light stripes over a played segment (fixed to the bar, so they do not crawl)."""
    painter.save()
    painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
    period = max(6 * layout.scale, layout.thickness * 1.2)
    top, bottom = layout.top - layout.thickness, layout.top + 2 * layout.thickness
    lean = bottom - top
    x = layout.x0 - lean
    while x < layout.x1 + period:
        band = QPolygonF([QPointF(x, bottom), QPointF(x + period / 2, bottom), QPointF(x + period / 2 + lean, top),
                          QPointF(x + lean, top)])
        stripe = QPainterPath()
        stripe.addPolygon(band)
        painter.fillPath(stripe, QColor(255, 255, 255, 64))
        x += period
    painter.restore()


def _played(painter, layout, setting, current):
    """Every chapter in its played colour; a frame shows it up to the playhead."""
    scale = layout.scale
    picture = _picture_of(setting['played_image'])
    for index, (chapter, left, right) in enumerate(layout.segments):
        path = _segment(layout, setting, index, current)
        if setting.get('glow', 0) > 0:
            _glow(painter, path, QColor(chapter.get('color') or setting['played']), scale, setting['glow'] / 100.)
        if picture is not None:
            _fill_picture(painter, path, picture, layout, setting,
                          whole=(left, right) if _drawn(setting['played_image']) else None)
        else:
            painter.fillPath(path, _played_brush(setting, layout, chapter))
        if setting.get('fill') == 'stripes':
            _stripes(painter, path, layout)
        _outline(painter, path, setting, scale)


class _Bar:
    """The bar on one picture size. What only changes from one chapter to the next is drawn once
    into pictures, so a frame is a handful of drawImage calls: in the preview's composition thread
    each Qt call from Python has to win the interpreter lock back from the busy GUI thread."""

    PHASES = 4      # sub-pixel positions of the playhead picture

    def __init__(self, setting, width, height):
        self.setting = setting
        self.layout = Layout(setting, width, height)
        self.box = self.layout.bounds().toAlignedRect()
        self.lock = threading.Lock()
        self.chapters = OrderedDict()   # current index -> (behind, under, played, over)
        self.heads = {}

    def _picture(self, draw):
        image = QImage(self.box.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.translate(-self.box.left(), -self.box.top())
        draw(painter)
        painter.end()
        return image

    def pictures(self, current):
        with self.lock:
            found = self.chapters.get(current)
            if found is not None:
                self.chapters.move_to_end(current)
                return found
        layout, setting = self.layout, self.setting
        plate = setting['plate']
        inside = setting['title_mode'] == 'inside'

        def under(painter):
            if plate == 'tint':
                _plate_face(painter, layout, setting, shadow=True)
            if plate != 'none':
                _plate_face(painter, layout, setting, shadow=False)
            if setting['plate_image']:
                _plate_art(painter, layout, setting)
            _track(painter, layout, setting, current)
            if not inside:
                _titles(painter, layout, setting, current)

        behind = self._picture(lambda painter: _plate_face(painter, layout, setting, shadow=True)) \
            if plate == 'glass' and setting['shadow'] else None
        over = self._picture(lambda painter: _titles(painter, layout, setting, current)) if inside else None
        found = (behind, self._picture(under), self._picture(lambda painter: _played(painter, layout, setting, current)),
                 over)
        with self.lock:
            self.chapters[current] = found
            while len(self.chapters) > 2:
                self.chapters.popitem(last=False)
        return found

    def head(self, x):
        """The playhead picture nearest to ``x`` and where its left edge goes (shapes only)."""
        layout, setting = self.layout, self.setting
        reach = math.ceil(setting['playhead_size'] * layout.scale * 1.25 + 12 * layout.scale + 2)
        whole, phase = divmod(round(x * self.PHASES), self.PHASES)
        with self.lock:
            picture = self.heads.get(phase)
        if picture is None:
            image = QImage(2 * reach, self.box.height(), QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.translate(0, -self.box.top())
            _playhead(painter, layout, setting, reach + phase / self.PHASES, 0)
            painter.end()
            picture = image
            with self.lock:
                self.heads[phase] = picture
        return picture, QPointF(whole - reach, self.box.top())


_BARS: OrderedDict = OrderedDict()
_BARS_LOCK = threading.Lock()


def _bar(setting, width, height) -> _Bar:
    key = (json.dumps(setting, sort_keys=True, ensure_ascii=False), int(width), int(height))
    with _BARS_LOCK:
        bar = _BARS.get(key)
        if bar is not None:
            _BARS.move_to_end(key)
            return bar
    bar = _Bar(setting, width, height)
    with _BARS_LOCK:
        bar = _BARS.setdefault(key, bar)
        while len(_BARS) > 4:
            _BARS.popitem(last=False)
    return bar


def paint(painter: QPainter, width, height, setting, time_ms, canvas: QImage | None = None, *, cache=True) -> None:
    """Draw the bar for ``time_ms`` (project milliseconds) on a ``width`` x ``height`` picture.

    ``canvas`` is the picture under the painter, read by the glass plate; ``setting`` must be normalized.
    ``cache=False`` (look thumbnails) leaves the playing bar's cached pictures alone.
    """
    if not shows(setting):
        return
    bar = _bar(setting, width, height) if cache else _Bar(setting, width, height)
    layout = bar.layout
    current = layout.current(time_ms)
    behind, under, played, over = bar.pictures(current)
    corner = QPointF(bar.box.topLeft())
    painter.save()
    if behind is not None:
        painter.drawImage(corner, behind)
    if setting['plate'] == 'glass':
        _plate_glass(painter, canvas, layout, setting)
    painter.drawImage(corner, under)
    progress = layout.x_at(time_ms)
    whole = math.floor(progress)
    box = bar.box
    if whole > box.left():
        painter.setClipRect(QRect(box.left(), box.top(), whole - box.left(), box.height()))
        painter.drawImage(corner, played)
    if progress > whole:
        # The column the playhead is in, as much as it is played.
        painter.setClipRect(QRect(whole, box.top(), 1, box.height()))
        painter.setOpacity(progress - whole)
        painter.drawImage(corner, played)
        painter.setOpacity(1.)
    painter.setClipping(False)
    if over is not None:
        painter.drawImage(corner, over)
    kind = setting['playhead']
    if kind == 'image':
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _playhead(painter, layout, setting, progress, time_ms)
    elif kind != 'none':
        picture, at = bar.head(progress)
        painter.drawImage(at, picture)
    painter.restore()


def paint_on(image: QImage, setting, time_ms, *, origin=(0, 0), size=None) -> None:
    """Paint the bar onto ``image`` once the clips are on it.

    ``origin``/``size``: where ``image`` sits on the whole picture, when it holds only part of it.
    """
    if image is None or image.isNull() or not shows(setting):
        return
    width, height = size or (image.width(), image.height())
    painter = QPainter(image)
    try:
        if origin != (0, 0):
            painter.translate(-origin[0], -origin[1])
        paint(painter, width, height, setting, time_ms, canvas=image if origin == (0, 0) else None)
    finally:
        painter.end()
